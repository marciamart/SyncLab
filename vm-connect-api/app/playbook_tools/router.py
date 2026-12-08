from __future__ import annotations

import logging
import re
import threading
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.auth.router import require_authenticated_user
from app.playbook_tools.generator import (
    DynamicPlaybookGenerator,
    PlaybookGenerationError,
    get_dynamic_playbook_generator,
)
from app.playbook_tools.repository import (
    FixedToolError,
    PlaybookToolsRepository,
    ReorderValidationError,
    ToolDuplicateError,
    ToolNotFoundError,
    get_playbook_repo,
)
from app.playbook_tools.resolver_agent import ToolResolverAgent, get_tool_resolver_agent
from app.playbook_tools.schemas import (
    PlaybookToolCreate,
    PlaybookToolListResponse,
    PlaybookToolReorderRequest,
    PlaybookToolResolveRequest,
    PlaybookToolResponse,
    PlaybookToolUpdate,
    PlaybookYamlPreviewResponse,
)
from app.schemas import UserResponse

logger = logging.getLogger(__name__)

PlaybookRepoDependency = Annotated[PlaybookToolsRepository, Depends(get_playbook_repo)]
CurrentUserDependency = Annotated[UserResponse, Depends(require_authenticated_user)]
GeneratorDependency = Annotated[DynamicPlaybookGenerator, Depends(get_dynamic_playbook_generator)]
ResolverAgentDependency = Annotated[ToolResolverAgent, Depends(get_tool_resolver_agent)]

router = APIRouter(
    prefix="/api/v1/playbook",
    tags=["playbook"],
    responses={
        status.HTTP_400_BAD_REQUEST: {"description": "Requisicao invalida."},
        status.HTTP_401_UNAUTHORIZED: {"description": "Sessao invalida ou expirada."},
        status.HTTP_403_FORBIDDEN: {"description": "Acao proibida (ex: ferramenta fixa)."},
        status.HTTP_404_NOT_FOUND: {"description": "Ferramenta nao encontrada."},
        status.HTTP_409_CONFLICT: {"description": "Ferramenta duplicada para este usuario."},
        status.HTTP_422_UNPROCESSABLE_ENTITY: {"description": "Validacao Pydantic."},
        status.HTTP_500_INTERNAL_SERVER_ERROR: {"description": "Erro interno."},
    },
)

# ---------------------------------------------------------------- helpers


_SLUG_INVALID_CHARS = re.compile(r"[^a-z0-9_-]+")


def _slugify(raw: str) -> str:
    if not raw:
        return ""
    lowered = (
        raw.strip()
        .lower()
        .replace("á", "a").replace("à", "a").replace("ã", "a").replace("â", "a")
        .replace("é", "e").replace("ê", "e")
        .replace("í", "i")
        .replace("ó", "o").replace("ô", "o").replace("õ", "o")
        .replace("ú", "u")
        .replace("ç", "c")
        .replace("ñ", "n")
    )
    replaced = _SLUG_INVALID_CHARS.sub("-", lowered).strip("-")
    replaced = re.sub(r"-{2,}", "-", replaced)
    if len(replaced) > 63:
        replaced = replaced[:63].rstrip("-")
    if not replaced:
        return "tool"
    if not replaced[0].isalnum():
        replaced = "t-" + replaced
    return replaced


def _to_list_response(tools: list[PlaybookToolResponse]) -> PlaybookToolListResponse:
    orders = [t.order for t in tools]
    return PlaybookToolListResponse(
        tools=tools,
        total=len(tools),
        enabled=sum(1 for t in tools if t.enabled),
        fixed=sum(1 for t in tools if t.fixed),
        order_range_min=min(orders) if orders else 0,
        order_range_max=max(orders) if orders else 0,
    )


def _handle_playbook_domain_error(exc: Exception) -> None:
    """Converte erros de domínio do repositório em HTTPExceptions."""
    if isinstance(exc, ToolNotFoundError):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Ferramenta não encontrada.") from exc
    if isinstance(exc, ToolDuplicateError):
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc) or "Ferramenta duplicada.") from exc
    if isinstance(exc, FixedToolError):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=str(exc) or "Ação proibida em ferramenta fixa.") from exc
    if isinstance(exc, ReorderValidationError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc) or "Reordenação inválida.") from exc
    if isinstance(exc, PlaybookGenerationError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc) or "Playbook inválido.") from exc
    if isinstance(exc, HTTPException):
        raise
    raise


def _run_resolver_in_background(
    agent: ToolResolverAgent,
    tool_id: str,
    user_id: int,
    raw_input: str,
    user_hints: list[str],
) -> None:
    """Thread background: usa ToolResolverAgent completo (known_tools + LLM + sandbox)."""
    try:
        result = agent.resolve_and_save(
            tool_id=tool_id,
            user_id=user_id,
            raw_input=raw_input,
            user_hints=user_hints,
        )
        if result.resolved and result.winner is not None:
            logger.info(
                "playbook.resolve.ok tool=%s user=%s method=%s source=%s",
                tool_id,
                user_id,
                result.winner.install_method,
                result.winner.source,
            )
        else:
            logger.warning(
                "playbook.resolve.failed tool=%s user=%s tries=%d error=%s",
                tool_id,
                user_id,
                result.tries,
                result.final_error or "n/a",
            )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("playbook.resolve.thread.failed tool=%s user=%s", tool_id, user_id)
        try:
            agent._repo.mark_resolving(user_id, tool_id, flag=False)
            agent._repo.update_tool(
                user_id,
                tool_id,
                PlaybookToolUpdate(
                    enabled=False,
                    description=(
                        f"Não foi possível resolver automaticamente ({exc!s}). "
                        "Cadastre manualmente."
                    ),
                ),
            )
        except Exception:
            logger.exception("playbook.resolve.cleanup.failed tool=%s user=%s", tool_id, user_id)


# ---------------------------------------------------------------- endpoints


@router.get(
    "/tools",
    response_model=PlaybookToolListResponse,
    status_code=status.HTTP_200_OK,
    summary="Listar ferramentas do playbook do usuário",
    description=(
        "Retorna todas as ferramentas cadastradas pelo usuário autenticado, "
        "ordenadas por `order` ASC, com as env_vars aninhadas."
    ),
)
def list_tools(
    user: CurrentUserDependency,
    repo: PlaybookRepoDependency,
) -> PlaybookToolListResponse:
    try:
        tools = repo.list_tools(user.id, enabled_only=False)
    except Exception as exc:
        logger.exception("playbook.tools.list.failed user=%s", user.id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Erro ao listar playbook.") from exc
    return _to_list_response(tools)


@router.post(
    "/tools",
    response_model=PlaybookToolResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Criar ferramenta MANUALMENTE",
    description=(
        "Criação manual via modal. Todos os campos obrigatórios (package_name para "
        "chocolatey, download_url+install_path para zip/msi/exe, binary_path sempre) "
        "são validados pelo Pydantic antes de chegar aqui."
    ),
)
def create_tool(
    payload: PlaybookToolCreate,
    user: CurrentUserDependency,
    repo: PlaybookRepoDependency,
) -> PlaybookToolResponse:
    try:
        return repo.create_tool(user.id, payload)
    except Exception as exc:
        _handle_playbook_domain_error(exc)
        logger.exception("playbook.tools.create.failed user=%s", user.id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Erro ao criar ferramenta.") from exc


@router.post(
    "/tools/resolve",
    response_model=PlaybookToolResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Resolver ferramenta por nome bruto (Mini Agent)",
    description=(
        "Fluxo principal: usuário digita 'Python 3.11' + Enter. Criamos a ferramenta "
        "como `resolving=1` imediatamente e disparemos uma thread de background. "
        "Na Etapa 5 isso chamará LLM + sandbox; nesta etapa usamos look-up table "
        "determinística de ferramentas conhecidas."
    ),
)
def resolve_tool(
    payload: PlaybookToolResolveRequest,
    user: CurrentUserDependency,
    repo: PlaybookRepoDependency,
    agent: ResolverAgentDependency,
) -> PlaybookToolResponse:
    raw = (payload.raw_input or "").strip()
    if not raw:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Nome da ferramenta não pode ser vazio.")

    slug = _slugify(raw)
    if not slug:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Nome da ferramenta inválido.")

    if repo.has_tool_with_slug(user.id, slug):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=(
                f"Ferramenta '{raw}' já existe no seu playbook "
                f"(slug={slug})."
            ),
        )
    try:
        pending = repo.create_pending_resolve_tool(user.id, raw_input=raw, slug=slug)
    except Exception as exc:
        _handle_playbook_domain_error(exc)
        logger.exception("playbook.tools.resolve.pending.failed user=%s raw=%s", user.id, raw)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Erro ao criar a ferramenta para resolução.",
        ) from exc

    # Dispara thread background
    thread = threading.Thread(
        target=_run_resolver_in_background,
        args=(agent, pending.id, user.id, raw, list(payload.user_hints or [])),
        daemon=True,
        name=f"playbook-resolve-{pending.id}",
    )
    thread.start()
    return pending


@router.post(
    "/tools/{tool_id}/resolve",
    response_model=PlaybookToolResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Re-disparar Mini Agent em ferramenta existente",
    description="Incrementa sandbox_attempts e re-roda a mesma thread de resolução.",
)
def rerun_resolve_tool(
    tool_id: str,
    user: CurrentUserDependency,
    repo: PlaybookRepoDependency,
    agent: ResolverAgentDependency,
) -> PlaybookToolResponse:
    existing = repo.get_tool(user.id, tool_id)
    if existing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Ferramenta não encontrada.")
    if existing.fixed:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="Ferramenta fixa (Chocolatey) não precisa ser re-resolvida.",
        )
    try:
        repo.mark_resolving(user.id, tool_id, flag=True)
    except Exception as exc:
        _handle_playbook_domain_error(exc)
        logger.exception("playbook.tools.resolve.rerun.mark.failed user=%s tool=%s", user.id, tool_id)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Erro ao marcar resolução.",
        ) from exc
    raw = existing.display_name
    threading.Thread(
        target=_run_resolver_in_background,
        args=(agent, tool_id, user.id, raw, []),
        daemon=True,
        name=f"playbook-reresolve-{tool_id}",
    ).start()
    refreshed = repo.get_tool(user.id, tool_id)
    assert refreshed is not None
    return refreshed


@router.patch(
    "/tools/{tool_id}",
    response_model=PlaybookToolResponse,
    status_code=status.HTTP_200_OK,
    summary="Atualizar ferramenta (parcial)",
    description=(
        "Update parcial: só os campos enviados são atualizados. Envie `env_vars` "
        "(mesmo lista vazia) para substituir todas as variáveis de ambiente. "
        "Bloqueia alterações proibidas em ferramenta fixa."
    ),
)
def update_tool(
    tool_id: str,
    payload: PlaybookToolUpdate,
    user: CurrentUserDependency,
    repo: PlaybookRepoDependency,
) -> PlaybookToolResponse:
    if all(
        v is None
        for k, v in payload.model_dump().items()
        if k not in {"env_vars"}
    ) and payload.env_vars is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="Nenhum campo para atualizar foi enviado.",
        )
    try:
        return repo.update_tool(user.id, tool_id, payload)
    except Exception as exc:
        _handle_playbook_domain_error(exc)
        logger.exception("playbook.tools.update.failed user=%s tool=%s", user.id, tool_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Erro ao atualizar ferramenta.") from exc


@router.delete(
    "/tools/{tool_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remover ferramenta",
    description="Bloqueia se a ferramenta for fixa (Chocolatey). CASCADE remove env vars.",
)
def delete_tool(
    tool_id: str,
    user: CurrentUserDependency,
    repo: PlaybookRepoDependency,
) -> Response:
    try:
        removed = repo.delete_tool(user.id, tool_id)
    except Exception as exc:
        _handle_playbook_domain_error(exc)
        logger.exception("playbook.tools.delete.failed user=%s tool=%s", user.id, tool_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Erro ao remover ferramenta.") from exc
    if not removed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Ferramenta não encontrada.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/tools/reorder",
    response_model=PlaybookToolListResponse,
    status_code=status.HTTP_200_OK,
    summary="Atualizar ordem de execução em lote",
    description=(
        "Recebe a lista COMPLETA de (tool_id, new_order). Valida: mesma quantidade "
        "que tools do usuário, IDs correspondem, orders 0..N-1 sem gaps/duplicatas, "
        "e **Chocolatey fixed SEMPRE em ordem=0** (senão HTTP 400)."
    ),
)
def reorder_tools(
    payload: PlaybookToolReorderRequest,
    user: CurrentUserDependency,
    repo: PlaybookRepoDependency,
) -> PlaybookToolListResponse:
    try:
        reordered = repo.reorder_tools(user.id, payload.items)
    except Exception as exc:
        _handle_playbook_domain_error(exc)
        logger.exception("playbook.tools.reorder.failed user=%s", user.id)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Erro ao reordenar ferramentas.",
        ) from exc
    return _to_list_response(reordered)


@router.post(
    "/tools/preview-yaml",
    response_model=PlaybookYamlPreviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Gerar preview do playbook YAML sem side effects",
    description=(
        "Lê apenas as ferramentas com enabled=True do usuário, ordena por order, "
        "valida lista não-vazia + Chocolatey ordem 0, e gera o YAML DINÂMICO em "
        "memória igual ao que seria gravado em disco em uma sincronização real. "
        "NÃO grava arquivo nem roda Ansible."
    ),
)
def preview_yaml(
    user: CurrentUserDependency,
    repo: PlaybookRepoDependency,
    generator: GeneratorDependency,
) -> PlaybookYamlPreviewResponse:
    try:
        enabled_tools = repo.list_tools(user.id, enabled_only=True)
    except Exception as exc:
        logger.exception("playbook.tools.preview.load.failed user=%s", user.id)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Erro ao carregar ferramentas.",
        ) from exc
    try:
        generated = generator.render_yaml_only(enabled_tools)
    except Exception as exc:
        _handle_playbook_domain_error(exc)
        logger.exception("playbook.tools.preview.render.failed user=%s", user.id)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Erro ao gerar preview do playbook.",
        ) from exc
    all_tools = repo.list_tools(user.id, enabled_only=False)
    excluded = [t.display_name for t in all_tools if not t.enabled]
    return PlaybookYamlPreviewResponse(
        playbook_yaml=generated.yaml_text,
        total_tasks=int(generated.total_tasks),
        # O gerador devolve só os display_name; a resposta (e o front) espera
        # os objetos completos das ferramentas.
        tools_included=[t for t in enabled_tools if t.display_name in set(generated.tools_included)],
        tools_excluded_disabled=excluded,
        warnings=[str(w.message) for w in generated.warnings],
    )


@router.post(
    "/tools/reset-defaults",
    response_model=PlaybookToolListResponse,
    status_code=status.HTTP_200_OK,
    summary="Restaurar playbook ao padrão (Chocolatey + Java 19)",
    description=(
        "Apaga todas as ferramentas de `fixed=0` do usuário (deixa só o Chocolatey) "
        "e re-insere o Java 19 OpenJDK com a configuração padrão."
    ),
)
def reset_defaults(
    user: CurrentUserDependency,
    repo: PlaybookRepoDependency,
) -> PlaybookToolListResponse:
    try:
        result = repo.reset_to_defaults(user.id)
    except Exception as exc:
        _handle_playbook_domain_error(exc)
        logger.exception("playbook.tools.reset.failed user=%s", user.id)
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Erro ao restaurar playbook padrão.",
        ) from exc
    return _to_list_response(result)
