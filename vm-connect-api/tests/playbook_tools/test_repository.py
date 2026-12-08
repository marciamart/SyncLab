from __future__ import annotations

import sqlite3

import pytest

from app.auth.security import utcnow
from app.database import get_connection
from app.playbook_tools.repository import (
    FixedToolError,
    PlaybookToolsRepository,
    ReorderValidationError,
    ToolDuplicateError,
    ToolNotFoundError,
)
from app.playbook_tools.schemas import (
    EnvVarScope,
    InstallMethod,
    PlaybookEnvVarCreate,
    PlaybookEnvVarUpdate,
    PlaybookToolCreate,
    PlaybookToolReorderItem,
    PlaybookToolUpdate,
)


def _create_user(conn: sqlite3.Connection, siape: str = "99999") -> int:
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO users(nome, siape, password_hash, created_at) VALUES(?,?,?,?)",
        (f"Tester {siape}", siape, "hash", utcnow().isoformat()),
    )
    conn.commit()
    user_id = cur.lastrowid
    assert isinstance(user_id, int) and user_id > 0
    return user_id


class TestPlaybookSeed:
    def test_seed_cria_chocolatey_e_java_para_usuario_novo(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        # playbook_sqlite fixture garantiu DB_PATH temporário com todas tabelas
        user_id = _create_user(playbook_sqlite)
        # Sem passar connection externa -> evita BEGIN aninhado
        repo = PlaybookToolsRepository()

        repo.upsert_default_seed_for_user(user_id)

        tools = repo.list_tools(user_id)
        assert len(tools) == 2
        assert tools[0].name == "chocolatey"
        assert tools[0].fixed is True
        assert tools[0].order == 0
        assert tools[0].enabled is True
        assert tools[1].name == "openjdk19"
        assert tools[1].fixed is False
        assert tools[1].order == 1

    def test_seed_e_idempotente_chamando_duas_vezes(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()

        repo.upsert_default_seed_for_user(user_id)
        repo.upsert_default_seed_for_user(user_id)

        tools = repo.list_tools(user_id)
        assert len(tools) == 2


class TestPlaybookRepositoryCRUD:
    def test_create_tool_manual_com_env_vars(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)

        body = PlaybookToolCreate(
            name="nodejs",
            display_name="Node.js 22",
            description="LTS",
            version="22.11.0",
            install_method=InstallMethod.MSI,
            download_url="https://nodejs.org/dist/v22.11.0/node-v22.11.0-x64.msi",
            install_path=r"C:\Program Files\nodejs",
            binary_path=r"C:\Program Files\nodejs\node.exe",
            env_vars=[
                PlaybookEnvVarCreate(
                    name="NODE_HOME",
                    value=r"C:\Program Files\nodejs",
                    scope=EnvVarScope.MACHINE,
                    add_to_path=False,
                )
            ],
        )
        created = repo.create_tool(user_id, body)

        assert created.id.startswith("pt_")
        assert created.install_method == InstallMethod.MSI
        assert created.order == 2
        assert len(created.env_vars) == 1
        assert created.env_vars[0].name == "NODE_HOME"

        loaded = repo.get_tool(user_id, created.id)
        assert loaded.id == created.id
        assert len(loaded.env_vars) == 1

    def test_get_tool_outro_usuario_retorna_none_404(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        u1 = _create_user(playbook_sqlite, siape="10000")
        u2 = _create_user(playbook_sqlite, siape="10001")
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(u1)

        u1_tools = repo.list_tools(u1)
        # get_tool é seguro: consulta WHERE id=? AND user_id=?, então usuário
        # diferente recebe None (estilo 404 / não pertence a ele).
        assert repo.get_tool(u2, u1_tools[0].id) is None

    def test_update_tool_parcial_substitui_env_vars(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)
        java = [t for t in repo.list_tools(user_id) if t.name.startswith("openjdk")][0]

        patch = PlaybookToolUpdate(
            version="19.0.3",
            description="Atualizado via teste",
            env_vars=[
                PlaybookEnvVarUpdate(
                    name="JAVA_HOME_V2",
                    value=r"C:\Java\v2",
                    scope=EnvVarScope.USER,
                    add_to_path=True,
                )
            ],
        )
        updated = repo.update_tool(user_id, java.id, patch)

        assert updated.version == "19.0.3"
        assert updated.description == "Atualizado via teste"
        assert len(updated.env_vars) == 1
        assert updated.env_vars[0].name == "JAVA_HOME_V2"
        assert updated.env_vars[0].scope == EnvVarScope.USER
        assert updated.env_vars[0].add_to_path is True

    def test_delete_fixed_levanta_fixed_tool_error(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)
        choco = repo.list_tools(user_id)[0]

        with pytest.raises(FixedToolError):
            repo.delete_tool(user_id, choco.id)

    def test_delete_java_nao_fixa_ok_e_env_vars_apagadas_por_cascade(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)
        java = repo.list_tools(user_id)[1]
        assert len(java.env_vars) >= 1

        repo.delete_tool(user_id, java.id)

        # get_tool retorna None para item deletado (design atual)
        assert repo.get_tool(user_id, java.id) is None
        # FK CASCADE deleta env_vars — usamos get_connection pois repositório
        # agora não compartilha a connection da fixture
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT COUNT(*) FROM playbook_tool_env_vars WHERE tool_id = ?",
                (java.id,),
            )
            assert cur.fetchone()[0] == 0
        finally:
            conn.close()


class TestPlaybookReorder:
    def test_reorder_valido_3_ferramentas(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)
        body = PlaybookToolCreate(
            name="git",
            display_name="Git",
            install_method=InstallMethod.EXE,
            download_url="https://example/git.exe",
            install_path=r"C:\Program Files\Git",
            binary_path=r"C:\Program Files\Git\cmd\git.exe",
        )
        repo.create_tool(user_id, body)
        tools = repo.list_tools(user_id)
        assert len(tools) == 3
        # ordem atual: choco 0, java 1, git 2
        # invertemos java e git (choco permanece 0)
        items = [
            PlaybookToolReorderItem(tool_id=tools[0].id, new_order=0),
            PlaybookToolReorderItem(tool_id=tools[2].id, new_order=1),  # git agora 1
            PlaybookToolReorderItem(tool_id=tools[1].id, new_order=2),  # java agora 2
        ]
        reordered = repo.reorder_tools(user_id, items)
        assert reordered[0].id == tools[0].id
        assert reordered[0].order == 0
        assert reordered[1].id == tools[2].id
        assert reordered[1].name == "git"
        assert reordered[1].order == 1
        assert reordered[2].id == tools[1].id
        assert reordered[2].name.startswith("openjdk")
        assert reordered[2].order == 2

    def test_reorder_tentar_mover_chocolatey_fora_zero_levanta(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)
        tools = repo.list_tools(user_id)

        with pytest.raises(ReorderValidationError):
            items = [
                PlaybookToolReorderItem(tool_id=tools[1].id, new_order=0),
                PlaybookToolReorderItem(tool_id=tools[0].id, new_order=1),
            ]
            repo.reorder_tools(user_id, items)

    def test_reorder_com_gap_levanta(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)
        tools = repo.list_tools(user_id)
        # pula new_order=1 -> gap
        with pytest.raises(ReorderValidationError):
            items = [
                PlaybookToolReorderItem(tool_id=tools[0].id, new_order=0),
                PlaybookToolReorderItem(tool_id=tools[1].id, new_order=5),
            ]
            repo.reorder_tools(user_id, items)


class TestMarkResolvingPending:
    def test_create_pending_e_mark_resolving(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)

        pending = repo.create_pending_resolve_tool(
            user_id=user_id,
            raw_input="Python 3.11",
            slug="python-3-11",
        )
        assert pending.resolving is True
        assert pending.name == "python-3-11"
        assert pending.order == 2  # depois de choco(0) + java(1)
        # choco e java existem + pending = 3
        assert len(repo.list_tools(user_id)) == 3

        repo.mark_resolving(user_id, pending.id, flag=False)
        loaded = repo.get_tool(user_id, pending.id)
        assert loaded.resolving is False
        assert loaded.sandbox_attempts == 1
        assert loaded.last_resolved_at is not None

    def test_duplicata_slug_levanta(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)

        repo.create_pending_resolve_tool(user_id, "Python 3.11", "python-3-11")
        with pytest.raises(ToolDuplicateError):
            repo.create_pending_resolve_tool(user_id, "Python 3.11.2", "python-3-11")


class TestToggleFixed:
    def test_toggle_desativar_chocolatey_fixed_levanta(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)
        choco = repo.list_tools(user_id)[0]
        with pytest.raises(FixedToolError):
            repo.toggle_tool(user_id, choco.id, enabled=False)

    def test_toggle_java_ok(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)
        java = repo.list_tools(user_id)[1]
        updated = repo.toggle_tool(user_id, java.id, enabled=False)
        assert updated.enabled is False


class TestResetDefaults:
    def test_reset_remove_nao_fixos_e_recria_java(
        self,
        playbook_sqlite: sqlite3.Connection,
    ) -> None:
        user_id = _create_user(playbook_sqlite)
        repo = PlaybookToolsRepository()
        repo.upsert_default_seed_for_user(user_id)
        # adicionamos 2 ferramentas extras
        for name, display in [("git", "Git"), ("node", "Node.js")]:
            body = PlaybookToolCreate(
                name=name,
                display_name=display,
                install_method=InstallMethod.ZIP,
                download_url=f"https://example/{name}.zip",
                install_path=f"C:\\{name}",
                binary_path=f"C:\\{name}\\{name}.exe",
            )
            repo.create_tool(user_id, body)
        assert len(repo.list_tools(user_id)) == 4

        result = repo.reset_to_defaults(user_id)
        assert len(result) == 2
        assert result[0].name == "chocolatey"
        assert result[1].name == "openjdk19"
