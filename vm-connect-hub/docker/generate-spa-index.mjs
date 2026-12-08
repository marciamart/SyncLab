import fs from "node:fs";
import path from "node:path";

const dir = path.join(process.cwd(), "dist", "client");
const assetsDir = path.join(dir, "assets");
const assets = fs.readdirSync(assetsDir);

const findAsset = (re) => assets.find((f) => re.test(f));

const bundle = findAsset(/^index-[A-Za-z0-9_-]+\.js$/);
const router = findAsset(/^router-[A-Za-z0-9_-]+\.js$/);
const styles = findAsset(/^styles-[A-Za-z0-9_-]+\.css$/);

if (!bundle) {
  throw new Error("SPA bundle (index-*.js) not found under dist/client/assets");
}

const stylesLink = styles ? `<link rel="stylesheet" href="/assets/${styles}" />` : "";
const routerLink = router ? `    <link rel="modulepreload" href="/assets/${router}" />\n` : "";

const html = `<!doctype html>
<html lang="pt-BR">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>SyncLab</title>
    <link rel="modulepreload" href="/assets/${bundle}" />
${routerLink}${stylesLink ? `    ${stylesLink}\n` : ""}  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/assets/${bundle}"></script>
  </body>
</html>
`;

const outIndex = path.join(dir, "index.html");
fs.writeFileSync(outIndex, html);
fs.writeFileSync(path.join(dir, "404.html"), html);
console.log("wrote", outIndex);
