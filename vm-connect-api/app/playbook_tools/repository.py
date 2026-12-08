from __future__ import annotations

import sqlite3
import uuid as _uuid_module
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterable, List, Optional, Sequence

from app.auth.security import parse_datetime, utcnow
from app.database import get_connection
from app.playbook_tools.schemas import (
    EnvVarScope,
    InstallMethod,
    PlaybookEnvVarCreate,
    PlaybookEnvVarResponse,
    PlaybookEnvVarUpdate,
    PlaybookToolCreate,
    PlaybookToolReorderItem,
    PlaybookToolResponse,
    PlaybookToolUpdate,
)


# ---------------------------------------------------------------- exceptions


class PlaybookToolsError(Exception):
    """Base para erros de domínio do módulo playbook_tools."""


class FixedToolError(PlaybookToolsError):
    """Operação proibida em ferramenta fixa (ex: Chocolatey)."""


class ToolNotFoundError(PlaybookToolsError):
    """Ferramenta não existe ou não pertence ao usuário."""


class ToolDuplicateError(PlaybookToolsError):
    """Slug duplicado para o mesmo usuário."""


class ReorderValidationError(PlaybookToolsError):
    """Lista de reordenação é inválida (gaps, duplicatas, Chocolatey fora da 0)."""


# ---------------------------------------------------------------- helpers compartilhados


class _noop_closing:
    def __init__(self, thing: Any) -> None:
        self._thing = thing

    def __enter__(self) -> Any:
        return self._thing

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


def _uuid(prefix: str = "pt") -> str:
    return f"{prefix}_{_uuid_module.uuid4().hex[:12]}"


def _safe_parse(value: Any, fallback: Optional[datetime] = None) -> Optional[datetime]:
    if value is None:
        return fallback
    if isinstance(value, datetime):
        return value
    parsed = parse_datetime(value)
    if isinstance(parsed, datetime):
        return parsed
    return fallback


def _env_from_row(row: dict[str, Any]) -> PlaybookEnvVarResponse:
    now = utcnow()
    return PlaybookEnvVarResponse(
        id=row["id"],
        tool_id=row["tool_id"],
        name=row["name"],
        value=row["value"],
        scope=EnvVarScope(row["scope"]),
        add_to_path=bool(row["add_to_path"]),
        created_at=_safe_parse(row["created_at"], fallback=now) or now,
    )


def _tool_from_row(row: dict[str, Any], env_vars: list[PlaybookEnvVarResponse]) -> PlaybookToolResponse:
    now = utcnow()
    return PlaybookToolResponse(
        id=row["id"],
        user_id=int(row["user_id"]),
        name=row["name"],
        display_name=row["display_name"],
        description=row["description"],
        version=row["version"],
        install_method=InstallMethod(row["install_method"]),
        package_name=row["package_name"],
        download_url=row["download_url"],
        install_path=row["install_path"],
        binary_path=row["binary_path"],
        enabled=bool(row["enabled"]),
        create_shortcut=bool(row["create_shortcut"]) if "create_shortcut" in row.keys() else True,
        order=int(row["order"]),
        fixed=bool(row["fixed"]),
        resolving=bool(row["resolving"]),
        sandbox_attempts=int(row["sandbox_attempts"] or 0),
        last_resolved_at=_safe_parse(row["last_resolved_at"]),
        created_at=_safe_parse(row["created_at"], fallback=now) or now,
        updated_at=_safe_parse(row["updated_at"], fallback=now) or now,
        env_vars=env_vars,
    )


@dataclass
class _PendingCreate:
    id: str
    user_id: int
    name: str
    display_name: str
    description: Optional[str]
    version: Optional[str]
    install_method: InstallMethod
    package_name: Optional[str]
    download_url: Optional[str]
    install_path: Optional[str]
    binary_path: str
    enabled: bool
    order: int
    fixed: bool
    resolving: bool


# ---------------------------------------------------------------- Repository


class PlaybookToolsRepository:
    def __init__(self, connection: Optional[sqlite3.Connection] = None) -> None:
        self._connection = connection

    # ------------------------------------------------------------ internals

    def _get_connection(self) -> sqlite3.Connection:
        return self._connection or get_connection()

    def _close_if_owned(self, connection: sqlite3.Connection) -> None:
        if self._connection is None:
            connection.close()

    def _next_order(self, connection: sqlite3.Connection, user_id: int) -> int:
        row = connection.execute(
            "SELECT COALESCE(MAX(\"order\"), -1) AS max_order FROM playbook_tools WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        return int((row["max_order"] if row else -1)) + 1

    def _list_env_vars(self, connection: sqlite3.Connection, tool_ids: Iterable[str]) -> dict[str, list[PlaybookEnvVarResponse]]:
        ids = list(tool_ids)
        if not ids:
            return {}
        placeholders = ", ".join(["?"] * len(ids))
        rows = connection.execute(
            f"SELECT * FROM playbook_tool_env_vars WHERE tool_id IN ({placeholders}) ORDER BY name ASC",
            ids,
        ).fetchall()
        grouped: dict[str, list[PlaybookEnvVarResponse]] = {}
        for raw in rows:
            d = dict(raw)
            grouped.setdefault(d["tool_id"], []).append(_env_from_row(d))
        return grouped

    # ------------------------------------------------------------ API pública

    def list_tools(self, user_id: int, enabled_only: bool = False) -> List[PlaybookToolResponse]:
        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            if enabled_only:
                rows = connection.execute(
                    "SELECT * FROM playbook_tools WHERE user_id = ? AND enabled = 1 ORDER BY \"order\" ASC",
                    (user_id,),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM playbook_tools WHERE user_id = ? ORDER BY \"order\" ASC",
                    (user_id,),
                ).fetchall()
            dicts = [dict(r) for r in rows]
            grouped_env = self._list_env_vars(connection, [d["id"] for d in dicts])
            return [_tool_from_row(d, grouped_env.get(d["id"], [])) for d in dicts]

    def get_tool(self, user_id: int, tool_id: str) -> Optional[PlaybookToolResponse]:
        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            row = connection.execute(
                "SELECT * FROM playbook_tools WHERE id = ? AND user_id = ? LIMIT 1",
                (tool_id, user_id),
            ).fetchone()
            if row is None:
                return None
            d = dict(row)
            grouped_env = self._list_env_vars(connection, [d["id"]])
            return _tool_from_row(d, grouped_env.get(d["id"], []))

    def has_tool_with_slug(self, user_id: int, slug: str) -> bool:
        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            row = connection.execute(
                "SELECT 1 AS flag FROM playbook_tools WHERE user_id = ? AND name = ? LIMIT 1",
                (user_id, slug),
            ).fetchone()
            return row is not None

    # ------------------------------------------------- create (manual + pending resolve)

    def create_tool(self, user_id: int, create: PlaybookToolCreate) -> PlaybookToolResponse:
        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            try:
                connection.execute("BEGIN")
                if self.has_tool_with_slug(user_id, create.name):
                    raise ToolDuplicateError(
                        f"Ferramenta com slug '{create.name}' já existe para o usuário {user_id}."
                    )

                if create.fixed and create.name != "chocolatey":
                    raise PlaybookToolsError("Apenas a ferramenta 'chocolatey' pode ser fixed=True.")

                order = create.order if create.order is not None else self._next_order(connection, user_id)
                tool_id = _uuid()
                now = utcnow().isoformat()

                connection.execute(
                    """
                    INSERT INTO playbook_tools
                        (id, user_id, name, display_name, description, version, install_method,
                         package_name, download_url, install_path, binary_path,
                         enabled, create_shortcut, "order", fixed, resolving, sandbox_attempts,
                         last_resolved_at, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, ?, ?, ?)
                    """,
                    (
                        tool_id,
                        user_id,
                        create.name,
                        create.display_name,
                        create.description,
                        create.version,
                        create.install_method.value,
                        create.package_name,
                        create.download_url,
                        create.install_path,
                        create.binary_path,
                        1 if create.enabled else 0,
                        1 if create.create_shortcut else 0,
                        order,
                        1 if create.fixed else 0,
                        None,
                        now,
                        now,
                    ),
                )

                for env in create.env_vars:
                    env_id = _uuid(prefix="env")
                    connection.execute(
                        """
                        INSERT INTO playbook_tool_env_vars
                            (id, tool_id, name, value, scope, add_to_path, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            env_id,
                            tool_id,
                            env.name,
                            env.value,
                            env.scope.value,
                            1 if env.add_to_path else 0,
                            now,
                        ),
                    )

                connection.execute("COMMIT")
            except ToolDuplicateError:
                connection.execute("ROLLBACK")
                raise
            except sqlite3.IntegrityError as exc:
                connection.execute("ROLLBACK")
                msg = str(exc).lower()
                if "unique" in msg and "user_id" in msg:
                    raise ToolDuplicateError(f"Ferramenta '{create.name}' duplicada.") from exc
                raise PlaybookToolsError(f"Erro de integridade SQLite: {exc}") from exc
            except Exception:
                connection.execute("ROLLBACK")
                raise

        tool = self.get_tool(user_id, tool_id)
        assert tool is not None
        return tool

    def create_pending_resolve_tool(
        self,
        user_id: int,
        raw_input: str,
        slug: str,
    ) -> PlaybookToolResponse:
        """Usado pelo endpoint /resolve: cria uma tool marcada como resolving=1.

        Campos mínimos apenas; o Mini Agent vai completar depois via update_tool().
        """
        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            connection.execute("BEGIN")
            try:
                if self.has_tool_with_slug(user_id, slug):
                    raise ToolDuplicateError(f"Ferramenta com slug '{slug}' já existe.")
                order = self._next_order(connection, user_id)
                tool_id = _uuid()
                now = utcnow().isoformat()
                display_name = raw_input.strip()[:128] or slug
                connection.execute(
                    """
                    INSERT INTO playbook_tools
                        (id, user_id, name, display_name, description, version, install_method,
                         package_name, download_url, install_path, binary_path,
                         enabled, "order", fixed, resolving, sandbox_attempts, last_resolved_at,
                         created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, ?, ?, ?)
                    """,
                    (
                        tool_id,
                        user_id,
                        slug,
                        display_name,
                        "Resolve pendente… Mini Agent trabalhando.",
                        None,
                        InstallMethod.ZIP.value,  # placeholder (será trocado depois)
                        None,
                        # Placeholders válidos para que o validator do modelo
                        # PlaybookToolResponse não rejeite (resolve=true apenas
                        # indica que os campos serão sobrescritos em breve).
                        "https://example.invalid/placeholder-resolving.zip",
                        r"C:\Temp\SyncLab\pending",
                        # Placeholder não é usado para validação final do playbook
                        # enquanto resolving=1 (generator exclui a tool do YAML).
                        r"C:\Windows\System32\cmd.exe",
                        1,
                        order,
                        0,
                        None,
                        now,
                        now,
                    ),
                )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

        tool = self.get_tool(user_id, tool_id)
        assert tool is not None
        return tool

    # ------------------------------------------------- update (parcial)

    def update_tool(self, user_id: int, tool_id: str, update: PlaybookToolUpdate) -> PlaybookToolResponse:
        existing = self.get_tool(user_id, tool_id)
        if existing is None:
            raise ToolNotFoundError(f"Ferramenta '{tool_id}' não encontrada.")

        if existing.fixed:
            self._validate_update_on_fixed(update)

        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            connection.execute("BEGIN")
            try:
                set_clauses: list[str] = []
                params: list[Any] = []

                def _set(field_sql: str, value: Any) -> None:
                    set_clauses.append(f"    {field_sql} = ?")
                    params.append(value)

                if update.display_name is not None:
                    _set("display_name", update.display_name)
                if update.description is not None:
                    _set("description", update.description)
                if update.version is not None:
                    _set("version", update.version)
                if update.install_method is not None:
                    _set("install_method", update.install_method.value)
                if update.package_name is not None:
                    _set("package_name", update.package_name)
                if update.download_url is not None:
                    _set("download_url", update.download_url)
                if update.install_path is not None:
                    _set("install_path", update.install_path)
                if update.binary_path is not None:
                    _set("binary_path", update.binary_path)
                if update.enabled is not None:
                    if existing.fixed and not update.enabled:
                        raise FixedToolError(
                            "Chocolatey (ferramenta fixa) não pode ser desativado. "
                            "Ele é pré-requisito de todas as outras instalações."
                        )
                    _set("enabled", 1 if update.enabled else 0)
                if update.create_shortcut is not None:
                    _set("create_shortcut", 1 if update.create_shortcut else 0)

                if set_clauses:
                    params.extend([tool_id, user_id])
                    sql = (
                        "UPDATE playbook_tools SET\n"
                        + ",\n".join(set_clauses)
                        + "\nWHERE id = ? AND user_id = ?"
                    )
                    connection.execute(sql, params)

                if update.env_vars is not None:
                    # Substituição total: delete tudo + insert nova lista
                    connection.execute(
                        "DELETE FROM playbook_tool_env_vars WHERE tool_id = ?",
                        (tool_id,),
                    )
                    now = utcnow().isoformat()
                    for env in update.env_vars:
                        env_id = _uuid(prefix="env")
                        connection.execute(
                            """
                            INSERT INTO playbook_tool_env_vars
                                (id, tool_id, name, value, scope, add_to_path, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                env_id,
                                tool_id,
                                env.name,
                                env.value,
                                env.scope.value,
                                1 if env.add_to_path else 0,
                                now,
                            ),
                        )

                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

        refreshed = self.get_tool(user_id, tool_id)
        assert refreshed is not None
        return refreshed

    @staticmethod
    def _validate_update_on_fixed(update: PlaybookToolUpdate) -> None:
        blocked_fields = {
            "install_method": update.install_method,
            "enabled": update.enabled,
        }
        violations = [name for name, v in blocked_fields.items() if v is not None]
        if violations:
            raise FixedToolError(
                f"Campo(s) bloqueado(s) em ferramenta fixa (Chocolatey): {', '.join(violations)}"
            )

    # ------------------------------------------------- delete / toggle

    def delete_tool(self, user_id: int, tool_id: str) -> bool:
        existing = self.get_tool(user_id, tool_id)
        if existing is None:
            raise ToolNotFoundError(f"Ferramenta '{tool_id}' não encontrada.")
        if existing.fixed:
            raise FixedToolError(
                "Ferramenta fixa (Chocolatey) não pode ser removida. "
                "Ela é pré-requisito de todas as outras instalações."
            )
        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            connection.execute(
                "DELETE FROM playbook_tools WHERE id = ? AND user_id = ? AND fixed = 0",
                (tool_id, user_id),
            )
            connection.commit()
            rows_deleted = connection.total_changes
        return bool(rows_deleted)

    def toggle_tool(self, user_id: int, tool_id: str, enabled: bool) -> PlaybookToolResponse:
        return self.update_tool(user_id, tool_id, PlaybookToolUpdate(enabled=enabled))

    # ------------------------------------------------- reorder (lote transacional)

    def reorder_tools(
        self, user_id: int, items: Sequence[PlaybookToolReorderItem]
    ) -> List[PlaybookToolResponse]:
        if not items:
            raise ReorderValidationError("Lista de reordenação vazia.")

        existing_tools = self.list_tools(user_id)
        if len(existing_tools) != len(items):
            raise ReorderValidationError(
                f"Informe TODAS as ferramentas do usuário para reordenar. "
                f"Esperado {len(existing_tools)}, recebido {len(items)}."
            )

        existing_ids = {t.id for t in existing_tools}
        incoming_ids = {it.tool_id for it in items}
        if existing_ids != incoming_ids:
            missing = existing_ids - incoming_ids
            extra = incoming_ids - existing_ids
            raise ReorderValidationError(
                f"IDs de ferramenta não correspondem. Faltando: {sorted(missing)}; Extra: {sorted(extra)}."
            )

        orders = sorted([it.new_order for it in items])
        expected = list(range(len(items)))
        if orders != expected:
            raise ReorderValidationError(
                f"Ordens inválidas: deve ser exatamente {expected} (sem gaps, sem duplicatas). "
                f"Recebido: {orders}."
            )

        # Regra sagrada: Chocolatey fixed SEMPRE em order 0
        order_by_id = {it.tool_id: it.new_order for it in items}
        for t in existing_tools:
            if t.fixed and t.name == "chocolatey" and order_by_id.get(t.id) != 0:
                raise ReorderValidationError(
                    "Chocolatey (ferramenta fixa) deve permanecer na ordem 0 (primeira posição)."
                )

        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            connection.execute("BEGIN")
            try:
                for it in items:
                    connection.execute(
                        'UPDATE playbook_tools SET "order" = ? WHERE id = ? AND user_id = ?',
                        (it.new_order, it.tool_id, user_id),
                    )
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

        return self.list_tools(user_id)

    # ------------------------------------------------- lifecycle resolução

    def mark_resolving(self, user_id: int, tool_id: str, flag: bool) -> None:
        existing = self.get_tool(user_id, tool_id)
        if existing is None:
            raise ToolNotFoundError(f"Ferramenta '{tool_id}' não encontrada.")

        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            if flag:
                connection.execute(
                    """
                    UPDATE playbook_tools
                    SET resolving = 1
                    WHERE id = ? AND user_id = ?
                    """,
                    (tool_id, user_id),
                )
            else:
                connection.execute(
                    """
                    UPDATE playbook_tools
                    SET resolving = 0,
                        sandbox_attempts = sandbox_attempts + 1,
                        last_resolved_at = ?
                    WHERE id = ? AND user_id = ?
                    """,
                    (utcnow().isoformat(), tool_id, user_id),
                )
            connection.commit()

    def increment_sandbox_attempt(self, user_id: int, tool_id: str) -> None:
        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            connection.execute(
                """
                UPDATE playbook_tools
                SET sandbox_attempts = sandbox_attempts + 1
                WHERE id = ? AND user_id = ?
                """,
                (tool_id, user_id),
            )
            connection.commit()

    # ------------------------------------------------- seed / reset (usuários novos/legados)

    def upsert_default_seed_for_user(self, user_id: int) -> List[PlaybookToolResponse]:
        """Idempotente: garante que o usuário tem o seed padrão.

        Regras:
        - Se Chocolatey (name='chocolatey', fixed=1) NÃO existir → Cria.
        - Se Java 19 OpenJDK (name='openjdk19', fixed=0) NÃO existir → Cria.
        - Se ambas já existirem → não faz nada e retorna a lista atual.

        Diferente de "só criar se vazio": essa função também cobre o cenário
        de reset_to_defaults(), que deleta tudo que não é fixed, e precisamos
        re-criar o Java 19 (que não é fixed, mas é default inicial).
        """
        current = self.list_tools(user_id)
        by_name = {t.name: t for t in current}

        if "chocolatey" in by_name and "openjdk19" in by_name:
            return current  # Nada a fazer

        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            connection.execute("BEGIN")
            try:
                # 1. Chocolatey (fixed, ordem 0)
                if "chocolatey" not in by_name:
                    choco = PlaybookToolCreate(
                        name="chocolatey",
                        display_name="Chocolatey",
                        install_method=InstallMethod.EXE,
                        binary_path="C:\\ProgramData\\chocolatey\\bin\\choco.exe",
                        description="Gerenciador de pacotes para Windows. Ferramenta fixa e obrigatória (pré-requisito de todas as outras instalações).",
                        version="2.2.2",
                        download_url="https://community.chocolatey.org/install.ps1",
                        install_path="C:\\ProgramData\\chocolatey",
                        enabled=True,
                        order=0,
                        fixed=True,
                        create_shortcut=False,  # gerenciador de pacotes, não um app pra abrir
                        env_vars=[],
                    )
                    self.create_tool(user_id, choco)

                # 2. Java 19 OpenJDK (ZIP portable, ordem 1)
                if "openjdk19" not in by_name:
                    # Recalcula order depois de ter criado o Chocolatey
                    java_order = 1
                    java = PlaybookToolCreate(
                        name="openjdk19",
                        display_name="Java 19 (OpenJDK HotSpot)",
                        install_method=InstallMethod.ZIP,
                        binary_path="C:\\Java\\jdk-19.0.2\\bin\\java.exe",
                        description="Kit de desenvolvimento Java 19. Instalado como ZIP portable por padrão.",
                        version="19.0.2",
                        download_url=(
                            "https://download.java.net/java/GA/jdk19.0.2/"
                            "fd0341f8c85248e5a1c2efcbd2acb54f/7/GPL/"
                            "openjdk-19.0.2_windows-x64_bin.zip"
                        ),
                        install_path="C:\\Java\\jdk-19.0.2",
                        enabled=True,
                        order=java_order,
                        fixed=False,
                        create_shortcut=False,  # runtime CLI, não tem interface pra abrir
                        env_vars=[
                            PlaybookEnvVarCreate(
                                name="JAVA_HOME",
                                value="C:\\Java\\jdk-19.0.2",
                                scope=EnvVarScope.MACHINE,
                                add_to_path=False,
                            ),
                        ],
                    )
                    self.create_tool(user_id, java)
                connection.execute("COMMIT")
            except Exception:
                connection.execute("ROLLBACK")
                raise

        return self.list_tools(user_id)

    def reset_to_defaults(self, user_id: int) -> List[PlaybookToolResponse]:
        """Apaga tudo que é fixed=0 do usuário e re-insere o seed. O Chocolatey permanece."""
        connection = self._get_connection()
        cm = closing(connection) if self._connection is None else _noop_closing(connection)
        with cm:
            connection.execute(
                "DELETE FROM playbook_tools WHERE user_id = ? AND fixed = 0",
                (user_id,),
            )
            connection.commit()
        return self.upsert_default_seed_for_user(user_id)


def get_playbook_repo() -> PlaybookToolsRepository:
    """Dependência FastAPI: Depends(get_playbook_repo)."""
    return PlaybookToolsRepository()
