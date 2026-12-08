"""Testes dos parsers e cálculos da avaliação (não precisam de VMs nem rede)."""
from __future__ import annotations

import csv
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from lib.ansible_log import install_task_name, parse_recap, parse_tasks
from lib.common import BACKEND_DIR, append_rows

SAMPLE = BACKEND_DIR / "tests" / "data" / "sample_sync_stdout_2026-09-10.log"
HOST = "191daa56-8e7c-4907-9b38-13a9758a6b98"


def _sample() -> str:
    return SAMPLE.read_text(encoding="utf-8")


# ----------------------------------------------------------------- ansible_log
def test_recap_from_real_log() -> None:
    assert parse_recap(_sample()) == {
        HOST: {"ok": 6, "changed": 3, "unreachable": 0, "failed": 0, "skipped": 2, "rescued": 0, "ignored": 0}
    }


def test_tasks_from_real_log_match_recap() -> None:
    tasks = parse_tasks(_sample())
    by = {t.task: t.status for t in tasks}
    assert by["Instalar via Chocolatey: Blender 3D (blender)"] == "changed"
    assert by["03. Instalar Chocolatey (gerenciador de pacotes)"] == "skipped"
    # mesma contagem do PLAY RECAP (ok inclui changed)
    assert sum(t.status in ("ok", "changed") for t in tasks) == 6
    assert sum(t.status == "changed" for t in tasks) == 3
    assert sum(t.status == "skipped" for t in tasks) == 2


def test_failed_and_unreachable_lines() -> None:
    text = (
        "TASK [Instalar EXE: Foo] ****\n"
        'fatal: [h1]: FAILED! => {"changed": false, "msg": "boom"}\n'
        "...ignoring\n"
        "TASK [01. Ping] ****\n"
        'fatal: [h2]: UNREACHABLE! => {"changed": false, "msg": "timeout"}\n'
        "\nPLAY RECAP ****\n"
        "h1 : ok=1 changed=0 unreachable=0 failed=0 skipped=0 rescued=0 ignored=1\n"
        "h2 : ok=0 changed=0 unreachable=1 failed=0 skipped=0 rescued=0 ignored=0\n"
    )
    tasks = parse_tasks(text)
    assert (tasks[0].status, tasks[0].ignored, tasks[0].message) == ("failed", True, "boom")
    assert tasks[1].status == "unreachable"
    recap = parse_recap(text)
    assert recap["h1"]["ignored"] == 1 and recap["h2"]["unreachable"] == 1


def test_install_task_name_matches_backend() -> None:
    pytest.importorskip("fastapi")
    sys.path.insert(0, str(BACKEND_DIR))
    from app.sync.tool_outcomes import _install_task_name

    cases = [
        {"name": "chocolatey", "fixed": True, "install_method": "chocolatey", "display_name": "Chocolatey"},
        {"name": "blender", "fixed": False, "install_method": "chocolatey", "display_name": "Blender 3D", "package_name": "blender"},
        {"name": "mvn", "fixed": False, "install_method": "zip", "display_name": "Maven", "install_path": "C:\\Maven"},
        {"name": "7zip", "fixed": False, "install_method": "msi", "display_name": "7-Zip"},
        {"name": "git", "fixed": False, "install_method": "exe", "display_name": "Git"},
    ]
    for c in cases:
        obj = SimpleNamespace(**{"package_name": None, "install_path": None, **c})
        assert install_task_name(c) == _install_task_name(obj)


# ----------------------------------------------------------------- E1
def test_is_correct_rules() -> None:
    from e1_resolver import is_correct

    assert is_correct("vscode", "vscode|vscode.install", False)
    assert is_correct("VSCode", "vscode", False)
    assert not is_correct("eclipse", "openjdk|temurin", False)
    assert is_correct(None, "NONE", True)
    assert not is_correct("fakepkg", "NONE", False)
    assert is_correct("https://www.python.org/ftp/python/3.11.9/x.exe", "python|url:python.org/ftp/python", False)
    assert not is_correct(None, "python", True)


@pytest.mark.parametrize("answer, approved", [("s", True), ("SIM", True), ("n", False), ("", False)])
def test_interactive_review(tmp_path: Path, answer: str, approved: bool) -> None:
    from e1_resolver import benchmark_reviewed, review_benchmark_interactively

    status = tmp_path / "resolver_benchmark.status"
    status.write_text("PENDENTE DE REVISAO\n# comentario\n", encoding="utf-8")
    notas = tmp_path / "notas.md"
    bench = [{"tool_input": "Git", "categoria": "obvio", "pacote_esperado": "git|git.install"}]

    assert review_benchmark_interactively(bench, status_path=status, notas_path=notas, ask=lambda _: answer) is approved
    assert benchmark_reviewed(status) is approved
    assert "# comentario" in status.read_text(encoding="utf-8")   # comentários preservados
    assert notas.exists() is approved


# ----------------------------------------------------------------- E2
class _FakeAPI:
    def __init__(self, logs: str) -> None:
        self.logs = logs

    def sync_status(self, sync_id: str) -> dict:
        return {"logs": self.logs, "metrics": {"playbook_generation_s": 0.05, "ansible_s": 300.0}}


def _detail(tool_status: str) -> dict:
    return {
        "id": "run_x", "name": "E2 N=1 r1 reexecucao",
        "jobs": [{
            "sync_id": "s1", "machine_uuid": HOST, "hostname": "LAB-PC01", "status": "completed",
            "started_at": "2026-11-16T10:00:00+00:00", "finished_at": "2026-11-16T10:06:00+00:00",
            "tool_results": [
                {"name": "blender", "display_name": "Blender 3D", "status": tool_status, "duration_seconds": 120.0},
                {"name": "postgresql", "display_name": "PostgreSQL", "status": tool_status, "duration_seconds": 200.0},
            ],
        }],
        "skipped_machines": [],
    }


TOOLS = [
    {"name": "blender", "display_name": "Blender 3D", "install_method": "chocolatey", "package_name": "blender"},
    {"name": "postgresql", "display_name": "PostgreSQL", "install_method": "chocolatey", "package_name": "postgresql"},
]


def test_collect_builds_rows() -> None:
    from e2_sync import collect

    base = {"run_id": "r1", "experiment": "E2", "n_vms": 1, "repetition": 1, "execucao": "reexecucao"}
    row, tasks = collect(_FakeAPI(_sample()), _detail("already_installed"), TOOLS, dict(base))
    assert row["tempo_total_s"] == 360.0
    assert row["hosts_ok"] == 1 and row["hosts_falha"] == 0
    assert row["recap_changed"] == 3 and row["changed_tarefas_instalacao"] == 2
    assert row["ferramentas_ja_instaladas"] == 2
    assert row["idempotente_recap"] == "false"        # changed=3 no recap
    assert row["idempotente_ferramentas"] == "true"   # tudo já instalado
    assert row["tempo_geracao_playbook_s"] == 0.05
    assert {t["status"] for t in tasks} == {"changed"}
    assert {t["status_validacao"] for t in tasks} == {"already_installed"}


# ----------------------------------------------------------------- analyze
def _write_synthetic(raw: Path) -> None:
    from e1_resolver import COLUMNS as E1_COLS
    from e2_sync import RUN_COLUMNS, TASK_COLUMNS

    e1 = []
    for cond in ("com_busca", "so_llm"):
        for rep in (1, 2, 3):
            e1.append({"run_id": f"{cond}{rep}a", "condicao": cond, "tool_input": "Git", "categoria": "obvio",
                       "repetition": rep, "pacote_retornado": "git", "pacote_existe": "true", "correto": "true",
                       "recusou": "false", "tempo_ms": 1000 + rep, "tokens_entrada": 100, "tokens_saida": 50, "fonte": "llm_rag"})
            e1.append({"run_id": f"{cond}{rep}b", "condicao": cond, "tool_input": "Zzz", "categoria": "inexistente",
                       "repetition": rep, "pacote_retornado": "" if cond == "com_busca" else f"zzz{rep}",
                       "pacote_existe": "" if cond == "com_busca" else "false",
                       "correto": "true" if cond == "com_busca" else "false",
                       "recusou": "true" if cond == "com_busca" else "false", "tempo_ms": 500, "tokens_entrada": 0, "tokens_saida": 0})
    append_rows(raw / "e1_resolver.csv", E1_COLS, e1)

    runs, tasks = [], []
    for n in (1, 2):
        for rep in (1, 2):
            for ex, t in (("primeira", 600 * n + rep * 10), ("reexecucao", 60 * n)):
                rid = f"{n}{rep}{ex}"
                runs.append({"run_id": rid, "experiment": "E2", "n_vms": n, "repetition": rep, "execucao": ex,
                             "tempo_total_s": t, "tempo_geracao_playbook_s": 0.04, "hosts_ok": n, "hosts_falha": 0,
                             "hosts": n, "recap_changed": 3 if ex == "reexecucao" else 9, "recap_failed": 0,
                             "changed_tarefas_instalacao": 2, "idempotente_recap": "false" if ex == "reexecucao" else "",
                             "idempotente_ferramentas": "true" if ex == "reexecucao" else ""})
                for h in range(n):
                    for f, st in (("git", "installed"), ("vscode", "failed" if (h, rep) == (0, 1) else "installed")):
                        tasks.append({"run_id": rid, "host": f"LAB-PC0{h + 1}", "ferramenta": f, "status": "changed",
                                      "tempo_tarefa_s": 100, "mensagem_erro": "erro x" if st == "failed" else "",
                                      "execucao": ex, "status_validacao": st if ex == "primeira" else "already_installed"})
    append_rows(raw / "e2_sync_runs.csv", RUN_COLUMNS, runs)
    append_rows(raw / "e2_sync_tasks.csv", TASK_COLUMNS, tasks)


def test_analyze_generates_outputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import analyze

    raw, out = tmp_path / "raw", tmp_path / "summary"
    _write_synthetic(raw)
    monkeypatch.setattr(sys, "argv", ["analyze.py", "--raw", str(raw), "--out", str(out)])
    analyze.main()

    for name in ("e1_metricas.csv", "e1_resolvedor.tex", "e1_acuracia_alucinacao.pdf", "e2_tempo.tex",
                 "e2_escalabilidade.pdf", "e2_sucesso_ferramenta.tex", "e2_idempotencia.tex", "resumo.md"):
        assert (out / name).exists(), name

    with (out / "e1_metricas.csv").open(encoding="utf-8") as fh:
        m = {(r["condicao"], r["categoria"]): r for r in csv.DictReader(fh)}
    assert float(m[("com_busca", "inexistente")]["recusa_correta_inexistente"]) == 1.0
    assert float(m[("so_llm", "inexistente")]["alucinacao"]) == 1.0
    assert float(m[("so_llm", "inexistente")]["consistencia"]) == 0.0   # zzz1, zzz2, zzz3
    assert float(m[("com_busca", "obvio")]["consistencia"]) == 1.0

    tex = (out / "e2_sucesso_ferramenta.tex").read_text(encoding="utf-8")
    assert "\\toprule" in tex and "\\label{tab:e2-sucesso-ferramenta}" in tex
    assert "66,7\\%" in tex   # vscode: 4 de 6 tentativas (falha no host 1, rep 1, em N=1 e N=2)


def test_br_format() -> None:
    from analyze import br

    assert br(1234.5, 1) == "1.234,5"
    assert br(0.125, 1, pct=True) == "12,5\\%"
    assert br(float("nan")) == "--"
