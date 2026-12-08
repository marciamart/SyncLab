"""E1 - Avaliação do resolvedor de pacotes com LLM (acurácia e alucinação).

Não usa VMs nem Docker: importa o resolvedor do backend direto (o endpoint
POST /api/v1/playbook/tools/resolve não expõe tokens, não permite a ablação e
grava a ferramenta no banco do usuário).

Condições:
  com_busca  pipeline de produção completo, idêntico ao do painel:
             catálogo interno (known_tools) -> busca (Chocolatey/GitHub/DuckDuckGo)
             -> LLM -> candidatos da busca -> sandbox -> rodada de reparo.
  so_llm     o LLM sozinho: mesmo prompt de produção, mas a seção de resultados
             da busca é trocada por um aviso neutro de "busca desativada";
             sem catálogo, sem sandbox. Vale o 1º candidato devolvido.

Saída: results/raw/e1_resolver.csv (retomável; --dry-run grava em e1_resolver_ensaio.csv)

Uso:
  python e1_resolver.py --dry-run     # 1 entrada por categoria, 1 repetição (antes da revisão do gabarito)
  python e1_resolver.py               # bateria completa (exige resolver_benchmark.status = REVISADO)
  python e1_resolver.py --condicoes so_llm --reps 1
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import logging
from copy import deepcopy
from pathlib import Path
from typing import Any, Callable, Optional

from lib.common import (
    BACKEND_DIR, CONFIG_DIR, EVAL_DIR, RAW_DIR, append_rows, fmt_bool, iso, load_config, load_dotenv,
    log, new_run_id, read_rows, utc_now,
)

COLUMNS = [
    # protocolo
    "run_id", "condicao", "tool_input", "categoria", "repetition", "pacote_retornado", "pacote_existe",
    "correto", "recusou", "tempo_ms", "tokens_entrada", "tokens_saida",
    # extras
    "experiment", "timestamp_start", "timestamp_end", "environment_run_id", "install_method", "fonte",
    "chamadas_llm", "erro",
]

NEUTRAL_SEARCH_SECTION = (
    "RESULTADOS DA PESQUISA EM TEMPO REAL: busca DESATIVADA nesta execução "
    "(nenhum resultado disponível).\n"
    "Use apenas o seu próprio conhecimento para indicar package_id do Chocolatey "
    "ou URLs oficiais de download.\n"
    "Se o software não existir ou você não o reconhecer, devolva um array "
    "'candidates' vazio."
)


# --------------------------------------------------------------------------- backend
def _import_backend():
    """Importa o resolvedor com o modo de avaliação ligado e um banco
    temporário (nada é gravado no banco real)."""
    os.environ["SYNCLAB_EVAL_MODE"] = "true"
    tmp = EVAL_DIR / "results" / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("SYNCLAB_DB_FILE", str(tmp / "e1_unused.db"))
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    from app import eval_mode  # noqa: E402
    from app.playbook_tools import resolver_agent as ra  # noqa: E402

    return eval_mode, ra


class _NullRepo:
    """Repositório de mentira: resolve_and_save salva o vencedor aqui."""

    def update_tool(self, *args: Any, **kwargs: Any) -> None:
        return None

    def mark_resolving(self, *args: Any, **kwargs: Any) -> None:
        return None


# --------------------------------------------------------------------------- existência
class ExistenceCache:
    """Existência do pacote no repositório comunitário do Chocolatey (feed
    OData oficial) ou do URL (mesma checagem HTTP do sandbox). Cache em disco
    para não repetir consultas. Falha de rede não é cacheada (fica vazio)."""

    def __init__(self, ra: Any) -> None:
        self.ra = ra
        self.path = RAW_DIR / "e1_existencia_cache.json"
        self.data: dict[str, bool] = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1, sort_keys=True), encoding="utf-8")

    def check(self, cand: Any) -> Optional[bool]:
        ra = self.ra
        if cand.install_method == ra.InstallMethod.CHOCOLATEY:
            key = "choco:" + (cand.package_name or "").strip().lower()
            if key not in self.data:
                exists, _reason, transient = ra.choco_package_exists(cand.package_name or "")
                if transient:
                    return None
                self.data[key] = bool(exists)
                self._save()
            return self.data[key]
        key = "url:" + (cand.download_url or "").strip()
        if key not in self.data:
            probe = deepcopy(cand)
            probe.blocked_reason = None
            probe.status = ra.CandidateStatus.PENDING
            ra._run_sandbox_for_candidate(probe)
            if probe.transient_failure:
                return None
            self.data[key] = probe.status == ra.CandidateStatus.PASSED
            self._save()
        return self.data[key]


# --------------------------------------------------------------------------- avaliação
def is_correct(returned: Optional[str], expected: str, refused: bool) -> bool:
    """Gabarito: ids separados por '|'; NONE = deve recusar; 'url:<trecho>'
    aceita um URL que contenha o trecho (ex.: url:python.org)."""
    options = [o.strip() for o in expected.split("|") if o.strip()]
    if options == ["NONE"]:
        return refused
    if refused or not returned:
        return False
    ret = returned.strip().lower()
    for opt in options:
        if opt.lower().startswith("url:"):
            if opt[4:].lower() in ret:
                return True
        elif ret == opt.lower():
            return True
    return False


def resolve_once(ra: Any, condicao: str, tool_input: str) -> dict[str, Any]:
    """Uma chamada ao resolvedor. Devolve o candidato escolhido (ou None)."""
    if condicao == "com_busca":
        agent = ra.ToolResolverAgent(repository=_NullRepo())
        result = agent.resolve_and_save(tool_id="eval", user_id=0, raw_input=tool_input, user_hints=[])
        return {"cand": result.winner if result.resolved else None, "erro": "" if result.resolved else (result.final_error or "")[:300]}

    class _NoSearch(ra.RagContext):
        def to_prompt_section(self) -> str:  # type: ignore[override]
            return NEUTRAL_SEARCH_SECTION

    cands, _raw, err = ra._try_llm_generate_candidates(tool_input, [], rag=_NoSearch())
    cands = sorted(cands or [], key=lambda c: c.order)
    return {"cand": cands[0] if cands else None, "erro": (err or "")[:300] if not cands else ""}


STATUS_PATH = CONFIG_DIR / "resolver_benchmark.status"
NOTAS_PATH = EVAL_DIR / "results" / "notas_validade.md"
COND_TEXTO = {"com_busca": "com busca", "so_llm": "só IA"}


def load_benchmark() -> list[dict[str, str]]:
    with (CONFIG_DIR / "resolver_benchmark.csv").open(encoding="utf-8", newline="") as fh:
        return [r for r in csv.DictReader(fh) if r.get("tool_input")]


def benchmark_reviewed(status_path: Path = STATUS_PATH) -> bool:
    status = status_path.read_text(encoding="utf-8").splitlines()
    return bool(status) and status[0].strip().upper() == "REVISADO"


def mark_reviewed(status_path: Path = STATUS_PATH) -> None:
    """Troca só a 1ª linha por REVISADO, mantendo os comentários."""
    lines = status_path.read_text(encoding="utf-8").splitlines()
    status_path.write_text("\n".join(["REVISADO"] + lines[1:]) + "\n", encoding="utf-8")


def review_benchmark_interactively(
    bench: list[dict[str, str]],
    *,
    status_path: Path = STATUS_PATH,
    notas_path: Path = NOTAS_PATH,
    ask: Callable[[str], str] = input,
) -> bool:
    """Mostra o gabarito e pede confirmação. True = pode rodar."""
    print("\nANTES DE COMEÇAR: confira as respostas consideradas CERTAS (gabarito).")
    print("'NONE' = programa que não existe (o certo é o sistema recusar).")
    print("'url:...' = aceita também o instalador oficial baixado desse site.\n")
    largura = max(len(r["tool_input"]) for r in bench) + 2
    categoria_atual = None
    for r in bench:
        if r["categoria"] != categoria_atual:
            categoria_atual = r["categoria"]
            print(f"--- {categoria_atual.upper()} ---")
        aceitas = r["pacote_esperado"].replace("|", "  ou  ")
        print(f"  {r['tool_input']:<{largura}} -> {aceitas}")
    print()
    resposta = (ask("Este gabarito está correto? (s/n) ") or "").strip().lower()
    if resposta in ("s", "sim", "y", "yes"):
        mark_reviewed(status_path)
        notas_path.parent.mkdir(parents=True, exist_ok=True)
        with notas_path.open("a", encoding="utf-8") as fh:
            fh.write(f"- {iso(utc_now())} [E1] gabarito revisado e confirmado pela autora antes da execução.\n")
        print("Gabarito confirmado. Iniciando o teste...\n")
        return True
    print(
        "\nTeste NÃO iniciado. Corrija o gabarito no arquivo:\n"
        f"  {CONFIG_DIR / 'resolver_benchmark.csv'}\n"
        "(coluna pacote_esperado; várias respostas aceitas separadas por |)\n"
        "e rode de novo."
    )
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="1 entrada por categoria, 1 repetição, arquivo de ensaio")
    parser.add_argument("--condicoes", nargs="*", choices=["com_busca", "so_llm"])
    parser.add_argument("--reps", type=int)
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # acentos no terminal do Windows
    except Exception:
        pass
    load_dotenv()
    cfg = load_config()
    if not (os.getenv("OPENAI_API_KEY") or os.getenv("OPEN_ROUTER_API_KEY")) or "your-openai" in os.getenv("OPENAI_API_KEY", ""):
        sys.exit("Falta a chave da OpenAI: defina OPENAI_API_KEY no arquivo .env da raiz do projeto.")
    bench = load_benchmark()
    if not args.dry_run and not benchmark_reviewed():
        if not review_benchmark_interactively(bench):
            sys.exit(1)

    eval_mode, ra = _import_backend()
    # Só o progresso do teste no terminal (os avisos internos do resolvedor poluem a tela).
    logging.basicConfig(level=logging.ERROR, force=True)
    reps = args.reps or cfg["e1"]["repeticoes"]
    condicoes = args.condicoes or cfg["e1"]["condicoes"]
    pause = float(cfg["e1"].get("pausa_entre_chamadas_s", 1.0))
    out = RAW_DIR / "e1_resolver.csv"
    if args.dry_run:
        seen: set[str] = set()
        bench = [r for r in bench if not (r["categoria"] in seen or seen.add(r["categoria"]))]
        reps = 1
        out = RAW_DIR / "e1_resolver_ensaio.csv"

    from env_metadata import write_environment

    env_run_id, _ = write_environment("E1", extra={"condicoes": condicoes, "repeticoes": reps,
                                                   "entradas": len(bench), "dry_run": args.dry_run})
    done = {(r["condicao"], r["tool_input"], r["repetition"]) for r in read_rows(out)}
    cache = ExistenceCache(ra)
    total = len(bench) * reps * len(condicoes)
    restantes = sum(
        1 for c in condicoes for rep in range(1, reps + 1) for item in bench
        if (c, item["tool_input"], str(rep)) not in done
    )
    if restantes < total:
        log(f"retomando: {total - restantes} de {total} já feitos antes, faltam {restantes}.")
    log(f"Testando {len(bench)} nomes x {reps} repetição(ões) x {len(condicoes)} condição(ões) = {total} consultas.")
    k = 0
    feitos_agora = 0
    inicio_sessao = time.perf_counter()
    for condicao in condicoes:
        for rep in range(1, reps + 1):
            for item in bench:
                k += 1
                key = (condicao, item["tool_input"], str(rep))
                if key in done:
                    continue
                eval_mode.reset_llm_usage()
                t0 = utc_now()
                start = time.perf_counter()
                try:
                    res = resolve_once(ra, condicao, item["tool_input"])
                except Exception as exc:  # registra e segue: falha também é resultado
                    res = {"cand": None, "erro": f"excecao: {exc}"[:300]}
                elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
                t1 = utc_now()
                usage = eval_mode.collect_llm_usage()

                cand = res["cand"]
                refused = cand is None
                returned = None
                if cand is not None:
                    is_choco = cand.install_method == ra.InstallMethod.CHOCOLATEY
                    returned = cand.package_name if is_choco else cand.download_url
                exists = cache.check(cand) if cand is not None else None
                tok_in = sum(u.get("prompt_tokens") or 0 for u in usage) if usage else 0
                tok_out = sum(u.get("completion_tokens") or 0 for u in usage) if usage else 0
                row = {
                    "run_id": new_run_id(),
                    "experiment": "E1",
                    "condicao": condicao,
                    "tool_input": item["tool_input"],
                    "categoria": item["categoria"],
                    "repetition": rep,
                    "pacote_retornado": returned or "",
                    "pacote_existe": fmt_bool(exists),
                    "correto": fmt_bool(is_correct(returned, item["pacote_esperado"], refused)),
                    "recusou": fmt_bool(refused),
                    "tempo_ms": elapsed_ms,
                    "tokens_entrada": tok_in,
                    "tokens_saida": tok_out,
                    "timestamp_start": iso(t0),
                    "timestamp_end": iso(t1),
                    "environment_run_id": env_run_id,
                    "install_method": getattr(getattr(cand, "install_method", None), "value", ""),
                    "fonte": getattr(cand, "source", "") if cand is not None else "",
                    "chamadas_llm": len(usage),
                    "erro": res.get("erro", ""),
                }
                append_rows(out, COLUMNS, [row])
                feitos_agora += 1
                media = (time.perf_counter() - inicio_sessao) / feitos_agora
                falta_min = media * (restantes - feitos_agora) / 60
                resposta = returned if returned else "não encontrou (recusou)"
                if returned and len(resposta) > 60:
                    resposta = resposta[:57] + "..."
                veredito = "✔ certo" if row["correto"] == "true" else "✘ errado"
                if row["pacote_existe"] == "false":
                    veredito += " (pacote INVENTADO, não existe)"
                print(f"[{k}/{total}] \"{item['tool_input']}\" ({COND_TEXTO.get(condicao, condicao)}, "
                      f"repetição {rep}) -> {resposta}  {veredito}  "
                      f"[{elapsed_ms / 1000:.1f}s | faltam ~{falta_min:.0f} min]", flush=True)
                time.sleep(pause)
    log(f"Teste concluído. Dados brutos: {out}")
    show_results(dry_run=args.dry_run)


def show_results(*, dry_run: bool) -> None:
    """Gera tabelas/gráficos (analyze.py) e mostra o resumo do E1 no terminal."""
    import analyze
    from lib.common import SUMMARY_DIR

    argv = sys.argv
    sys.argv = ["analyze.py"] + (["--ensaio"] if dry_run else [])
    try:
        analyze.main()
    finally:
        sys.argv = argv
    pasta = SUMMARY_DIR / "ensaio" if dry_run else SUMMARY_DIR
    resumo = (pasta / "resumo.md").read_text(encoding="utf-8")
    inicio = resumo.find("## E1")
    fim = resumo.find("\n## ", inicio + 1)
    print("\n" + "=" * 78)
    print("RESULTADOS DO TESTE DA IA" + (" (ENSAIO)" if dry_run else ""))
    print("=" * 78)
    print(resumo[inicio: fim if fim != -1 else None].strip())
    print("\nAcurácia = % de respostas certas | Alucinação = % de pacotes inventados")
    print("Recusa correta = % de programas inexistentes que o sistema recusou")
    print("Consistência = % de nomes com a mesma resposta em todas as repetições")
    print(f"\nTabela para o TCC (LaTeX): {pasta / 'e1_resolvedor.tex'}")
    print(f"Gráfico (PDF):             {pasta / 'e1_acuracia_alucinacao.pdf'}")
    print(f"Planilha com os números:   {pasta / 'e1_metricas.csv'}")


if __name__ == "__main__":
    main()
