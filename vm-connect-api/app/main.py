from __future__ import annotations

import logging
import os
import re
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import ValidationError

from app.auth.repository import UserRepository
from app.auth.router import router as auth_router
from app.bootstrap.keys import ensure_keys
from app.bootstrap.router import router as bootstrap_router
from app.database import init_db
from app.inventory.generator import write_inventory
from app.machines.router import router as machines_router
from app.playbook_tools.repository import PlaybookToolsRepository
from app.playbook_tools.router import router as playbook_router
from app.schemas import HealthResponse, ItemCreate, ItemResponse
from app.sync.router import router as sync_router
from app.test_runs.router import router as test_runs_router
from fastapi import HTTPException

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("vm_connect_api")
cors_logger = logging.getLogger("vm_connect_api.cors")

_DEFAULT_CORS_ORIGIN_PATTERN = (
    r"^https?://(localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(:\d+)?$"
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    ensure_keys()
    try:
        write_inventory()
    except Exception as exc:
        logger.warning("startup.inventory.refresh.failed error=%s", exc)

    # Garante seed de playbook padrão (Chocolatey + Java 19) para todos os usuários
    # cadastrados (incluindo os legados antes dessa feature existir).
    try:
        user_ids = UserRepository().list_all_user_ids()
        play_repo = PlaybookToolsRepository()
        seeded_users = 0
        for uid in user_ids:
            seeded = play_repo.upsert_default_seed_for_user(uid)
            if seeded:
                seeded_users += 1
        if user_ids:
            logger.info(
                "startup.playbook.seed completed users=%d",
                len(user_ids),
            )
    except Exception as exc:
        logger.warning("startup.playbook.seed.failed error=%s", exc)

    # Modo demonstração (gravação de vídeo): simula VMs/Ansible/Mini Agent.
    # Desligado por padrão; ver app/demo_mode.py e run-demo.ps1.
    from app.demo_mode import enable_demo_mode, is_demo_mode

    if is_demo_mode():
        try:
            enable_demo_mode()
        except Exception as exc:
            logger.exception("demo.mode.failed error=%s", exc)

    logger.info("api.started database=sqlite")
    yield


app = FastAPI(
    title="VM Connect API",
    version="0.2.0",
    description="API inicial em Python para servir o frontend vm-connect-hub.",
    lifespan=lifespan,
)


@app.middleware("http")
async def _log_cors_headers(request: Request, call_next):
    origin = request.headers.get("origin")
    if request.method == "OPTIONS" or origin:
        cors_logger.info(
            "cors.request method=%s path=%s origin=%s acr_method=%s acr_headers=%s",
            request.method,
            request.url.path,
            origin,
            request.headers.get("access-control-request-method"),
            request.headers.get("access-control-request-headers"),
        )
    response: Response = await call_next(request)
    return response


_CORS_ALLOW_ORIGIN_PATTERN = os.getenv(
    "CORS_ALLOW_ORIGIN_PATTERN", _DEFAULT_CORS_ORIGIN_PATTERN
)
_CORS_STATIC_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ALLOW_ORIGINS", "").split(",")
    if origin.strip()
] or [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

if re.fullmatch(r"^\^.*\$$", _CORS_ALLOW_ORIGIN_PATTERN or ""):
    _origin_regex = _CORS_ALLOW_ORIGIN_PATTERN
else:
    _origin_regex = _DEFAULT_CORS_ORIGIN_PATTERN

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_STATIC_ORIGINS,
    allow_origin_regex=_origin_regex,
    allow_credentials=True,
    allow_methods=["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"],
    allow_headers=[
        "Accept",
        "Accept-Language",
        "Authorization",
        "Content-Language",
        "Content-Type",
        "X-Requested-With",
    ],
    expose_headers=["Content-Disposition", "WWW-Authenticate"],
    max_age=600,
)

app.include_router(auth_router)
app.include_router(machines_router)
app.include_router(bootstrap_router)
app.include_router(sync_router)
app.include_router(playbook_router)
app.include_router(test_runs_router)


@app.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    return HealthResponse(status="ok", database="sqlite")


@app.get("/items", response_model=list[ItemResponse])
def list_items() -> list[ItemResponse]:
    from app.database import get_connection
    from datetime import datetime
    from app.auth.security import parse_datetime

    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT id, name, description, created_at
            FROM items
            ORDER BY id DESC
            """
        ).fetchall()

    items: list[ItemResponse] = []
    for row in rows:
        data = dict(row)
        created_at = parse_datetime(data["created_at"]) or datetime.utcnow()
        items.append(
            ItemResponse(
                id=int(data["id"]),
                name=str(data["name"]),
                description=data["description"],
                created_at=created_at,
            )
        )
    return items


@app.get("/items/{item_id}", response_model=ItemResponse)
def get_item(item_id: int) -> ItemResponse:
    from app.database import get_connection
    from datetime import datetime
    from app.auth.security import parse_datetime

    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT id, name, description, created_at
            FROM items
            WHERE id = ?
            """,
            (item_id,),
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item nao encontrado.")

    data = dict(row)
    created_at = parse_datetime(data["created_at"]) or datetime.utcnow()
    return ItemResponse(
        id=int(data["id"]),
        name=str(data["name"]),
        description=data["description"],
        created_at=created_at,
    )


@app.post("/items", response_model=ItemResponse, status_code=status.HTTP_201_CREATED)
def create_item(payload: ItemCreate) -> ItemResponse:
    from app.database import get_connection
    from datetime import datetime
    from app.auth.security import parse_datetime

    try:
        with get_connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO items (name, description)
                VALUES (?, ?)
                """,
                (payload.name, payload.description),
            )
            connection.commit()

            row = connection.execute(
                """
                SELECT id, name, description, created_at
                FROM items
                WHERE id = ?
                """,
                (cursor.lastrowid,),
            ).fetchone()
    except ValidationError:
        raise
    except Exception as exc:
        logger.exception("items.create.failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao criar item.",
        ) from exc

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Falha ao recuperar o item criado.",
        )

    data = dict(row)
    created_at = parse_datetime(data["created_at"]) or datetime.utcnow()
    return ItemResponse(
        id=int(data["id"]),
        name=str(data["name"]),
        description=data["description"],
        created_at=created_at,
    )
