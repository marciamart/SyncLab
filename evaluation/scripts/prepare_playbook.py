"""Confere (e, com --apply, ajusta) o playbook do usuário da avaliação para
que as ferramentas habilitadas sejam exatamente as de config/tools_sync.json.

Depois grava um retrato do playbook em results/raw/ (YAML + impressão digital).
O e2_sync.py compara a impressão digital antes de cada lote e aborta se o
playbook mudou no meio da bateria.

Uso:
  python prepare_playbook.py            # só mostra as diferenças
  python prepare_playbook.py --apply    # adiciona/habilita/desabilita pela API
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from typing import Any

from lib.api import SyncLabAPI
from lib.common import RAW_DIR, iso, load_config, load_dotenv, load_json, log, utc_now

FINGERPRINT_FIELDS = ("name", "display_name", "install_method", "package_name", "download_url",
                      "install_path", "binary_path", "version", "order")


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def playbook_fingerprint(tools: list[dict[str, Any]]) -> str:
    enabled = sorted(
        ({k: t.get(k) for k in FINGERPRINT_FIELDS} for t in tools if t.get("enabled")),
        key=lambda t: (t.get("order") or 0, _norm(t.get("name"))),
    )
    blob = json.dumps(enabled, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _match(tool: dict[str, Any], item: dict[str, Any]) -> bool:
    """A ferramenta do playbook corresponde ao item se o name (slug) ou o
    package_name estiver na lista `aceitar`."""
    accepted = {_norm(a) for a in item.get("aceitar", [])}
    return bool(accepted & {_norm(tool.get("package_name")), _norm(tool.get("name"))} - {""})


def diff(tools: list[dict[str, Any]], wanted: list[dict[str, Any]]) -> dict[str, list]:
    missing, to_enable, ok = [], [], []
    matched_ids: set[str] = set()
    for item in wanted:
        hit = next((t for t in tools if not t.get("fixed") and _match(t, item)), None)
        if hit is None:
            missing.append(item)
            continue
        matched_ids.add(hit["id"])
        (ok if hit.get("enabled") else to_enable).append(hit)
    extras = [t for t in tools if t.get("enabled") and not t.get("fixed") and t["id"] not in matched_ids]
    return {"ok": ok, "missing": missing, "to_enable": to_enable, "extras": extras}


def _wait_resolved(api: SyncLabAPI, tool_id: str, timeout_s: int = 300) -> dict[str, Any] | None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        tool = next((t for t in api.playbook_tools() if t["id"] == tool_id), None)
        if tool is not None and not tool.get("resolving"):
            return tool
        time.sleep(3)
    return None


def apply(api: SyncLabAPI, d: dict[str, list]) -> bool:
    ok = True
    for item in d["missing"]:
        log(f"adicionando '{item['raw_input']}' pelo resolvedor...")
        resp = api.post("/api/v1/playbook/tools/resolve", json={"raw_input": item["raw_input"], "user_hints": []})
        if resp.status_code >= 400:
            log(f"  FALHA ({resp.status_code}): {resp.text[:200]}")
            ok = False
            continue
        tool = _wait_resolved(api, resp.json()["id"])
        if tool is None:
            log("  FALHA: resolução não terminou em 5 min")
            ok = False
        elif not _match(tool, item) or not tool.get("enabled"):
            log(
                f"  ATENÇÃO: resolvido como name={tool.get('name')!r} package_name={tool.get('package_name')!r} "
                f"enabled={tool.get('enabled')} (esperado um de {item['aceitar']}). "
                "Corrija no painel (Configurações) e rode de novo."
            )
            ok = False
        else:
            log(f"  ok: {tool.get('display_name')} ({tool.get('package_name')})")
    for tool in d["to_enable"]:
        api.patch(f"/api/v1/playbook/tools/{tool['id']}", json={"enabled": True}).raise_for_status()
        log(f"habilitada: {tool.get('display_name')}")
    for tool in d["extras"]:
        api.patch(f"/api/v1/playbook/tools/{tool['id']}", json={"enabled": False}).raise_for_status()
        log(f"desabilitada (fora da lista): {tool.get('display_name')}")
    return ok


def snapshot(api: SyncLabAPI) -> dict[str, Any]:
    tools = api.playbook_tools()
    fp = playbook_fingerprint(tools)
    preview = api.preview_yaml()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    (RAW_DIR / f"playbook_{fp}.yml").write_text(preview["playbook_yaml"], encoding="utf-8")
    info = {
        "fingerprint": fp,
        "gravado_em": iso(utc_now()),
        "total_tasks": preview.get("total_tasks"),
        "ferramentas": [
            {k: t.get(k) for k in ("name", "display_name", "install_method", "package_name", "version", "order")}
            for t in tools if t.get("enabled")
        ],
        "avisos": preview.get("warnings", []),
    }
    (RAW_DIR / "playbook_atual.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return info


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    load_dotenv()
    cfg = load_config()
    wanted = load_json("tools_sync.json")["ferramentas"]
    api = SyncLabAPI(cfg["api_url"])

    d = diff(api.playbook_tools(), wanted)
    print(f"ok: {len(d['ok'])}  faltando: {len(d['missing'])}  desabilitadas: {len(d['to_enable'])}  extras habilitadas: {len(d['extras'])}")
    for item in d["missing"]:
        print(f"  faltando     {item['raw_input']} (aceita: {', '.join(item['aceitar'])})")
    for t in d["to_enable"]:
        print(f"  desabilitada {t.get('display_name')} ({t.get('package_name')})")
    for t in d["extras"]:
        print(f"  extra        {t.get('display_name')} ({t.get('package_name')})")

    pending = d["missing"] or d["to_enable"] or d["extras"]
    if pending and not args.apply:
        log("playbook diferente de tools_sync.json. Rode com --apply para ajustar.")
        sys.exit(1)
    if pending and not apply(api, d):
        log("ajuste incompleto: corrija as pendências acima e rode novamente.")
        sys.exit(1)
    if pending:
        d = diff(api.playbook_tools(), wanted)
        if d["missing"] or d["to_enable"] or d["extras"]:
            log("o playbook ainda difere da lista após o ajuste.")
            sys.exit(1)

    info = snapshot(api)
    log(f"playbook congelado: fingerprint={info['fingerprint']} ({len(info['ferramentas'])} ferramentas habilitadas, "
        f"{info['total_tasks']} tasks)")


if __name__ == "__main__":
    main()
