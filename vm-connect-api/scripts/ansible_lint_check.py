"""Validação de lint Ansible-style do playbook dinâmico gerado (sem precisar do ansible
binário instalado). Usa yaml.safe_load + checagens estruturais sobre tasks/modules."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml  # PyYAML já está no requirements

ROOT = Path(__file__).resolve().parents[1]  # vm-connect-api/
sys.path.insert(0, str(ROOT))

from app.playbook_tools.generator import DynamicPlaybookGenerator  # noqa: E402
from app.playbook_tools.schemas import (
    EnvVarScope,
    InstallMethod,
    PlaybookEnvVarCreate,
    PlaybookEnvVarResponse,
    PlaybookToolResponse,
)


def _chocolatey_fixo() -> PlaybookToolResponse:
    from app.playbook_tools.schemas import PlaybookToolResponse

    return PlaybookToolResponse(
        id="pt_choco",
        user_id=42,
        name="chocolatey",
        display_name="Chocolatey (Gerenciador de Pacotes)",
        description="Chocolatey package manager for Windows",
        version="2.3.0",
        install_method=InstallMethod.EXE,
        package_name=None,
        download_url="https://community.chocolatey.org/install.ps1",
        install_path=r"C:\ProgramData\chocolatey",
        binary_path=r"C:\ProgramData\chocolatey\bin\choco.exe",
        order=0,
        enabled=True,
        fixed=True,
        resolving=False,
        sandbox_attempts=0,
        last_resolved_at=None,
        created_at="2026-01-01T00:00:00",
        updated_at="2026-01-01T00:00:00",
        env_vars=[],
    )


def _make_tool(
    *,
    order: int,
    install_method: InstallMethod,
    package_name: str | None = None,
    download_url: str | None = None,
    install_path: str | None = None,
    env_vars: list[PlaybookEnvVarResponse] | None = None,
) -> PlaybookToolResponse:
    slug = install_method.value
    return PlaybookToolResponse(
        id=f"pt_{slug}_{order}",
        user_id=42,
        name=f"{slug}_{order}",
        display_name=f"Ferramenta {install_method.value}",
        description=f"Exemplo {install_method.value}",
        version="1.0.0",
        install_method=install_method,
        package_name=package_name,
        download_url=download_url,
        install_path=install_path,
        binary_path=install_path + r"\bin.exe" if install_path else r"C:\bin.exe",
        order=order,
        enabled=True,
        fixed=False,
        resolving=False,
        sandbox_attempts=0,
        last_resolved_at=None,
        created_at="2026-01-01T00:00:00",
        updated_at="2026-01-01T00:00:00",
        env_vars=env_vars or [],
    )


def _load_yaml_strict(text: str) -> list[dict[str, Any]]:
    """Faz yaml.safe_load e garante que é uma lista (lista de plays)."""
    docs = list(yaml.safe_load_all(text))
    assert len(docs) == 1, f"Esperava 1 doc YAML, encontrei {len(docs)}"
    plays = docs[0]
    assert isinstance(plays, list), f"Raiz do playbook deve ser lista, foi {type(plays)}"
    return plays  # type: ignore[return-value]


def _assert_known_module(task: dict[str, Any]) -> None:
    """Garante que a task contém pelo menos um módulo Ansible reconhecido."""
    known_modules = {
        # ansible.windows
        "ansible.windows.win_package",
        "ansible.windows.win_unzip",
        "ansible.windows.win_copy",
        "ansible.windows.win_shell",
        "ansible.windows.win_command",
        "ansible.windows.win_file",
        "ansible.windows.win_path",
        "ansible.windows.win_environment",
        "ansible.windows.win_regedit",
        "ansible.windows.win_ping",
        # ansible.builtin
        "ansible.builtin.raw",
        "ansible.builtin.set_fact",
        "ansible.builtin.debug",
        "ansible.builtin.stat",
        # community
        "community.windows.win_robocopy",
        "chocolatey.chocolatey.win_chocolatey",
    }
    task_keys = set(task.keys()) - {
        "name", "when", "register", "changed_when", "failed_when",
        "ignore_errors", "args", "loop", "with_items", "notify", "tags",
        "become", "become_method", "environment", "retries", "delay",
        "until", "no_log", "check_mode", "diff", "any_errors_fatal",
        "throttle", "timeout", "serial", "strategy", "delegate_to",
        "connection", "gather_facts", "hosts", "vars", "handlers",
        "tasks", "roles", "pre_tasks", "post_tasks",
    }
    found_modules = task_keys & known_modules
    if not found_modules:
        # Módulos que não estão explicitamente na lista (ex: ansible.* extra)
        # mas que têm formato de módulo <colecao>.<modulo>
        dotted = {k for k in task_keys if "." in k}
        assert dotted, (
            f"Tarefa '{task.get('name', '???')}' não contém módulo Ansible. "
            f"Chaves: {sorted(task_keys)}"
        )


def main() -> int:
    tmp = ROOT / "tmp_ansible_lint"
    tmp.mkdir(exist_ok=True)
    gen = DynamicPlaybookGenerator(playbooks_dir=tmp)
    tools = [
        _chocolatey_fixo(),
        _make_tool(
            order=1,
            install_method=InstallMethod.CHOCOLATEY,
            package_name="git",
        ),
        _make_tool(
            order=2,
            install_method=InstallMethod.MSI,
            download_url="https://example.invalid/sdk.msi",
            install_path=r"C:\Program Files\MySDK",
            env_vars=[
                PlaybookEnvVarResponse(
                    id="env_1",
                    tool_id="pt_msi_2",
                    name="MYSDK_HOME",
                    value=r"C:\Program Files\MySDK",
                    scope=EnvVarScope.MACHINE,
                    add_to_path=True,
                    created_at="2026-01-01T00:00:00",
                )
            ],
        ),
        _make_tool(
            order=3,
            install_method=InstallMethod.ZIP,
            download_url="https://example.invalid/tools.zip",
            install_path=r"C:\PortableTools",
        ),
        _make_tool(
            order=4,
            install_method=InstallMethod.EXE,
            download_url="https://example.invalid/setup.exe",
            install_path=r"C:\Program Files\EXEApp",
        ),
    ]
    rendered = gen.render_yaml_only(tools)

    # 1) Sintaxe YAML válida (safe_load_all não explode)
    plays = _load_yaml_strict(rendered.yaml_text)
    assert len(plays) >= 1, "Playbook precisa ter pelo menos 1 play."

    total_tasks = 0
    for play in plays:
        assert "hosts" in play, "Play sem campo 'hosts'."
        tasks = play.get("tasks")
        assert isinstance(tasks, list) and tasks, "Play sem tasks não-vazia."
        for task in tasks:
            total_tasks += 1
            assert isinstance(task, dict), f"Task não é dicionário: {type(task)}"
            # Ansible best practice: tasks nomeadas para debugging
            # (toleramos raras exceções como block/include, mas aqui esperamos nome)
            assert "name" in task, f"Task sem campo 'name': {task.keys()}"
            _assert_known_module(task)

    # 2) Rascunho em disco também deve parsear
    file_path = gen.generate_and_save(
        user_id=42,
        tools=tools,
        suffix="ansible_lint_check",
    )
    assert file_path.exists()
    plays_from_disk = _load_yaml_strict(file_path.read_text(encoding="utf-8"))
    assert len(plays_from_disk) == len(plays)

    print(
        f"OK lint YAML/Ansible-style: {len(plays)} play(s), "
        f"{total_tasks} task(s) nomeadas e com módulos válidos. "
        f"Arquivo salvo: {file_path}"
    )
    # Limpeza: deleta arquivo gerado
    try:
        file_path.unlink()
        tmp.rmdir()
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
