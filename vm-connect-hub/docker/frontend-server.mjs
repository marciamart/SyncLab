import http from "node:http";
import { createReadStream, existsSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { Readable } from "node:stream";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");
const distDir = path.join(rootDir, "dist");
const clientDir = path.join(distDir, "client");
const serverDir = path.join(distDir, "server");

// Carrega entry do TanStack Start (worker-style: { fetch(req, env, ctx) })
const serverIndex = path.join(serverDir, "index.js");
if (!existsSync(serverIndex)) {
  console.error("[frontend-server] server/index.js not found:", serverIndex);
  process.exit(1);
}

let entryFetch = null;
try {
  const mod = await import(pathToFileURL(serverIndex).href);
  // dist/server/index.js exporta a2 = default = workerEntry = { fetch }
  const workerEntry = mod?.a2 ?? mod?.default ?? mod?.workerEntry ?? null;
  if (workerEntry && typeof workerEntry?.fetch === "function") {
    entryFetch = workerEntry.fetch.bind(workerEntry);
  } else if (typeof mod?.fetch === "function") {
    entryFetch = mod.fetch.bind(mod);
  } else {
    // fallback: procura no worker-entry direto
    const workerFile = (await import("node:fs"))
      .readdirSync(path.join(serverDir, "assets"))
      .find((f) => f.startsWith("worker-entry-") && f.endsWith(".js"));
    if (workerFile) {
      const wMod = await import(pathToFileURL(path.join(serverDir, "assets", workerFile)).href);
      const wEntry =
        wMod?.a2 ??
        wMod?.default ??
        wMod?.workerEntry ??
        (typeof wMod === "function" ? { fetch: wMod } : null);
      if (wEntry && typeof wEntry?.fetch === "function") {
        entryFetch = wEntry.fetch.bind(wEntry);
      }
    }
  }
} catch (err) {
  console.error("[frontend-server] failed to load TanStack Start entry:", err);
}
if (!entryFetch) {
  console.error("[frontend-server] could not resolve worker-style fetch() entry from", serverIndex);
  process.exit(1);
}

const BACKEND_HOST = process.env.SYNC_BACKEND_HOST || "synclab-backend";
const BACKEND_PORT = parseInt(process.env.SYNC_BACKEND_PORT || "8000", 10);

const BARE_BACKEND_PREFIXES = ["/docs", "/openapi.json", "/health", "/redoc"];

function pathNeedsBackend(urlRaw) {
  if (!urlRaw) return "none";
  const u = urlRaw.split("?")[0];
  if (u.startsWith("/api/")) return "as-is";
  for (const p of BARE_BACKEND_PREFIXES) {
    if (u === p || u.startsWith(p + "/") || u.startsWith(p + "?")) return "as-is";
  }
  return "none";
}

function buildNodeRequestOptions(url) {
  return {
    host: BACKEND_HOST,
    port: BACKEND_PORT,
    path: url,
    method: "GET",
  };
}

function proxyRequest(req, res) {
  const options = {
    host: BACKEND_HOST,
    port: BACKEND_PORT,
    path: req.url,
    method: req.method,
    headers: {
      ...req.headers,
      host: `${BACKEND_HOST}:${BACKEND_PORT}`,
      connection: "close",
    },
    timeout: 600_000,
  };
  const upstream = http.request(options, (upRes) => {
    res.writeHead(upRes.statusCode || 502, upRes.headers);
    upRes.pipe(res);
  });
  upstream.on("timeout", () => upstream.destroy(new Error("proxy timeout")));
  upstream.on("error", (err) => {
    res.writeHead(502, { "Content-Type": "text/plain; charset=utf-8" });
    res.end(`Falha ao conectar no backend: ${err.message}`);
  });
  req.pipe(upstream);
}

function contentTypeByPath(p) {
  const ext = path.extname(p).toLowerCase();
  switch (ext) {
    case ".js":
    case ".mjs":
      return "application/javascript; charset=utf-8";
    case ".css":
      return "text/css; charset=utf-8";
    case ".json":
      return "application/json; charset=utf-8";
    case ".svg":
      return "image/svg+xml";
    case ".html":
      return "text/html; charset=utf-8";
    case ".png":
      return "image/png";
    case ".jpg":
    case ".jpeg":
      return "image/jpeg";
    case ".woff2":
      return "font/woff2";
    case ".ico":
      return "image/x-icon";
    default:
      return "application/octet-stream";
  }
}

function tryStatic(req, res) {
  const raw = (req.url || "/").split("?")[0];
  if (raw === "/" || raw === "") return false; // deixa a rota "/" passar pro SSR
  const safe = raw;
  const filePath = path.normalize(path.join(clientDir, safe));
  if (!filePath.startsWith(clientDir)) return false;
  if (!existsSync(filePath)) return false;
  const st = statSync(filePath);
  if (!st.isFile()) return false;

  res.writeHead(200, {
    "Content-Type": contentTypeByPath(filePath),
    "Cache-Control": safe.startsWith("/assets/")
      ? "public, max-age=2592000, immutable"
      : "public, max-age=0",
  });
  createReadStream(filePath).pipe(res);
  return true;
}

const STATIC_PREFIXES = ["/node_modules/"];
function isStaticLike(url) {
  return STATIC_PREFIXES.some((p) => url.startsWith(p));
}

async function readNodeBody(req) {
  return new Promise((resolve, reject) => {
    if (req.method === "GET" || req.method === "HEAD" || req.method === "OPTIONS") {
      return resolve(null);
    }
    const chunks = [];
    req.on("data", (c) => chunks.push(c));
    req.on("end", () => resolve(Buffer.concat(chunks)));
    req.on("error", reject);
  });
}

function protocolFor(req) {
  const xfp = req.headers["x-forwarded-proto"];
  if (xfp) return String(xfp).split(",")[0].trim();
  return "http";
}

function buildWebRequest(req) {
  const proto = protocolFor(req);
  const host = req.headers["x-forwarded-host"] || req.headers["host"] || "localhost";
  const url = `${proto}://${host}${req.url}`;
  const init = {
    method: req.method,
    headers: buildWebHeaders(req.headers),
  };
  if (req.method !== "GET" && req.method !== "HEAD" && req.method !== "OPTIONS") {
    // Ler corpo apenas se necessário
  }
  // Node 18+: Readable.fromWeb + duplex stream pode simplificar. Usamos buffer por compatibilidade.
  const bodyBuf = readFileSync_safe(req);
  if (bodyBuf && bodyBuf.length > 0) {
    init.body = bodyBuf;
    if (!init.headers.has("content-length")) {
      init.headers.set("content-length", String(bodyBuf.length));
    }
  }
  // duplex não necessário no Node ao passar Buffer.
  return new Request(url, init);
}

function buildWebHeaders(nodeHeaders) {
  const h = new Headers();
  for (const [key, values] of Object.entries(nodeHeaders)) {
    if (values == null) continue;
    if (Array.isArray(values)) values.forEach((v) => h.append(key, String(v)));
    else h.set(key, String(values));
  }
  return h;
}

function readFileSync_safe(req) {
  // já usamos via await abaixo; este é um stub só para a chamada síncrona acima não explodir.
  return null;
}

async function sendWebResponse(nodeRes, webRes) {
  nodeRes.statusCode = webRes.status;
  for (const [k, v] of webRes.headers.entries()) {
    if (k.toLowerCase() === "content-length") continue;
    try {
      nodeRes.setHeader(k, v);
    } catch (_) {}
  }
  if (webRes.body == null) {
    return nodeRes.end();
  }
  const stream = Readable.fromWeb(webRes.body);
  stream.on("error", (err) => {
    try {
      nodeRes.destroy(err);
    } catch (_) {}
  });
  stream.pipe(nodeRes);
}

async function handleBySSR(req, res) {
  const body = await readNodeBody(req);
  const proto = protocolFor(req);
  const host = req.headers["x-forwarded-host"] || req.headers["host"] || "localhost";
  const url = `${proto}://${host}${req.url}`;
  const init = {
    method: req.method,
    headers: buildWebHeaders(req.headers),
  };
  if (body && body.length > 0) {
    init.body = body;
    if (!init.headers.has("content-length")) {
      init.headers.set("content-length", String(body.length));
    }
  }

  let webReq;
  try {
    webReq = new Request(url, init);
  } catch (err) {
    console.error("[frontend-server] failed to build web Request:", err);
    res.writeHead(500);
    return res.end("Internal Server Error");
  }

  const env = {
    ASSETS: { directory: clientDir },
  };
  const ctx = {
    waitUntil(p) {
      Promise.resolve(p).catch((e) => console.error("[frontend-server] ctx.waitUntil error:", e));
    },
    passThroughOnException() {},
  };

  try {
    const webRes = await entryFetch(webReq, env, ctx);
    await sendWebResponse(res, webRes);
  } catch (err) {
    console.error("[frontend-server] entry.fetch error:", err);
    res.writeHead(500, { "Content-Type": "text/plain; charset=utf-8" });
    res.end("Internal Server Error");
  }
}

const server = http.createServer(async (req, res) => {
  const url = req.url || "/";

  const backendRoute = pathNeedsBackend(url);
  if (backendRoute === "as-is") {
    return proxyRequest(req, res);
  }

  if (tryStatic(req, res)) return;
  if (isStaticLike(url)) {
    res.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
    return res.end("Static asset not found");
  }

  await handleBySSR(req, res);
});

const PORT = parseInt(process.env.PORT || "3000", 10);
server.listen(PORT, "0.0.0.0", () => {
  console.log(
    `[frontend-server] SyncLab UI (SSR TanStack Start) em http://0.0.0.0:${PORT} (proxy /api -> ${BACKEND_HOST}:${BACKEND_PORT})`,
  );
});
