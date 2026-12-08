"""Utilidades compartilhadas pelos scripts de avaliação: caminhos, config,
identificadores, horários UTC e gravação incremental de CSV."""
from __future__ import annotations

import csv
import json
import os
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

EVAL_DIR = Path(__file__).resolve().parents[2]
PROJECT_DIR = EVAL_DIR.parent
BACKEND_DIR = PROJECT_DIR / "vm-connect-api"
CONFIG_DIR = EVAL_DIR / "config"
RAW_DIR = EVAL_DIR / "results" / "raw"
SUMMARY_DIR = EVAL_DIR / "results" / "summary"


def load_config() -> dict[str, Any]:
    with (CONFIG_DIR / "eval_config.json").open(encoding="utf-8") as fh:
        return json.load(fh)


def load_json(name: str) -> Any:
    with (CONFIG_DIR / name).open(encoding="utf-8") as fh:
        return json.load(fh)


def load_dotenv(path: Path | None = None) -> None:
    """Carrega o .env da raiz do projeto sem sobrescrever variáveis já definidas
    (sem dependência externa). Remove aspas, como o backend faz."""
    path = path or PROJECT_DIR / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def new_run_id() -> str:
    return str(uuid.uuid4())


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def fmt_bool(value: Any) -> str:
    if value is None or value == "":
        return ""
    return "true" if bool(value) else "false"


def append_rows(path: Path, columns: list[str], rows: Iterable[dict[str, Any]]) -> None:
    """Anexa linhas ao CSV (cria com cabeçalho se não existir). CSV "cru":
    separador vírgula, ponto decimal, UTF-8 — para pandas/R. As tabelas em
    formato brasileiro saem do analyze.py."""
    rows = list(rows)
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        if new_file:
            writer.writeheader()
        for row in rows:
            writer.writerow({c: ("" if row.get(c) is None else row.get(c)) for c in columns})


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def git_info() -> dict[str, Any]:
    def _git(*args: str) -> str:
        try:
            return subprocess.run(
                ["git", *args], cwd=PROJECT_DIR, capture_output=True, text=True, timeout=15
            ).stdout.strip()
        except Exception:
            return ""

    return {
        "commit": _git("rev-parse", "HEAD"),
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
        "arvore_suja": bool(_git("status", "--porcelain")),
    }


def log(msg: str) -> None:
    print(f"[{utc_now().strftime('%H:%M:%S')}Z] {msg}", flush=True)
