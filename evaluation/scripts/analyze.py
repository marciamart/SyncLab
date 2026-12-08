"""Análise: lê results/raw/ e gera em results/summary/
  - tabelas agregadas (CSV),
  - tabelas LaTeX (booktabs, legenda, rótulo, vírgula decimal),
  - gráficos PDF (vetoriais),
  - resumo.md com os números principais (sem interpretação).

Uso:
  python analyze.py                 # dados da bateria
  python analyze.py --ensaio        # usa os arquivos *_ensaio.csv (teste do pipeline)
"""
from __future__ import annotations

import argparse
import math
from pathlib import Path
from typing import Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from lib.common import RAW_DIR, SUMMARY_DIR, iso, utc_now  # noqa: E402

CATEGORIAS = ["obvio", "informal", "ambiguo", "inexistente"]
CAT_LABEL = {"obvio": "Óbvio", "informal": "Informal", "ambiguo": "Ambíguo", "inexistente": "Inexistente", "total": "Total"}
COND_LABEL = {"com_busca": "Com busca", "so_llm": "Só LLM"}


# --------------------------------------------------------------------------- utilidades
def _bool(series: pd.Series) -> pd.Series:
    return series.astype(str).str.strip().str.lower().map({"true": True, "false": False})


def br(value: Optional[float], dec: int = 2, pct: bool = False) -> str:
    """Número no padrão brasileiro (vírgula decimal)."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "--"
    if pct:
        value = value * 100
    text = f"{value:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return text + ("\\%" if pct else "")


def tex_escape(text: str) -> str:
    for a, b in (("\\", "\\textbackslash{}"), ("&", "\\&"), ("%", "\\%"), ("_", "\\_"), ("#", "\\#"), ("$", "\\$")):
        text = text.replace(a, b)
    return text


def write_latex(path: Path, header: list[str], rows: list[list[str]], caption: str, label: str,
                align: Optional[str] = None, note: str = "") -> None:
    align = align or "l" + "r" * (len(header) - 1)
    lines = [
        "% Gerado por evaluation/scripts/analyze.py em " + iso(utc_now()),
        "% Requer \\usepackage{booktabs}",
        "\\begin{table}[htbp]",
        "  \\centering",
        f"  \\caption{{{caption}}}",
        f"  \\label{{{label}}}",
        f"  \\begin{{tabular}}{{{align}}}",
        "    \\toprule",
        "    " + " & ".join(header) + " \\\\",
        "    \\midrule",
    ]
    lines += ["    " + " & ".join(r) + " \\\\" for r in rows]
    lines += ["    \\bottomrule", "  \\end{tabular}"]
    if note:
        lines.append(f"  \\par\\smallskip\\footnotesize {note}")
    lines.append("\\end{table}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def md_table(header: list[str], rows: list[list[str]]) -> list[str]:
    """Tabela Markdown (para o resumo.md)."""
    clean = lambda c: str(c).replace("\\%", "%").replace("|", "\\|").replace("\n", " ")  # noqa: E731
    return (["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
            + ["| " + " | ".join(clean(c) for c in r) + " |" for r in rows] + [""])


def pct_md(value: Optional[float], dec: int = 1) -> str:
    return br(value, dec, pct=True).replace("\\%", "%")


def periodo(df: pd.DataFrame) -> str:
    ini = pd.to_datetime(df["timestamp_start"], errors="coerce", utc=True).min()
    fim = pd.to_datetime(df["timestamp_end"], errors="coerce", utc=True).max()
    if pd.isna(ini) or pd.isna(fim):
        return "--"
    return f"{ini:%d/%m/%Y %H:%M} – {fim:%d/%m/%Y %H:%M} UTC"


def stats(series: pd.Series) -> dict[str, float]:
    s = pd.to_numeric(series, errors="coerce").dropna()
    return {
        "n": int(s.size),
        "media": s.mean() if s.size else float("nan"),
        "dp": s.std(ddof=1) if s.size > 1 else float("nan"),
        "min": s.min() if s.size else float("nan"),
        "max": s.max() if s.size else float("nan"),
    }


# --------------------------------------------------------------------------- E1
def e1_metrics(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in ("correto", "recusou", "pacote_existe"):
        df[col] = _bool(df[col])
    df["tempo_ms"] = pd.to_numeric(df["tempo_ms"], errors="coerce")
    df["resposta"] = df["pacote_retornado"].fillna("").str.strip().str.lower().replace("", "<recusou>")

    out = []
    for cond, gcond in df.groupby("condicao"):
        for cat in CATEGORIAS + ["total"]:
            g = gcond if cat == "total" else gcond[gcond["categoria"] == cat]
            if g.empty:
                continue
            with_pkg = g[~g["recusou"].fillna(False).astype(bool)]
            known = with_pkg["pacote_existe"].dropna()
            inex = g[g["categoria"] == "inexistente"]
            per_tool = g.groupby("tool_input")["resposta"].agg(["nunique", "size"])
            per_tool = per_tool[per_tool["size"] >= 2]
            t = stats(g["tempo_ms"])
            out.append({
                "condicao": cond,
                "categoria": cat,
                "respostas": len(g),
                "ferramentas": g["tool_input"].nunique(),
                "acuracia": g["correto"].mean(),
                "respostas_com_pacote": len(with_pkg),
                "existencia_desconhecida": int(with_pkg["pacote_existe"].isna().sum()),
                "alucinacao": (1 - known.astype(float).mean()) if len(known) else float("nan"),
                "recusa_correta_inexistente": inex["recusou"].mean() if len(inex) else float("nan"),
                "consistencia": (per_tool["nunique"] == 1).mean() if len(per_tool) else float("nan"),
                "tempo_ms_media": t["media"],
                "tempo_ms_dp": t["dp"],
                "tempo_ms_min": t["min"],
                "tempo_ms_max": t["max"],
                "tokens_entrada_media": pd.to_numeric(g["tokens_entrada"], errors="coerce").mean(),
                "tokens_saida_media": pd.to_numeric(g["tokens_saida"], errors="coerce").mean(),
            })
    return pd.DataFrame(out)


def e1_outputs(df: pd.DataFrame, out: Path, resumo: list[str]) -> None:
    m = e1_metrics(df)
    m.to_csv(out / "e1_metricas.csv", index=False)

    # fonte da resposta no pipeline com busca (catálogo, LLM, busca, reparo)
    if "fonte" in df:
        fontes = df[df["condicao"] == "com_busca"].groupby(["categoria", "fonte"]).size().rename("respostas")
        fontes.reset_index().to_csv(out / "e1_fontes_com_busca.csv", index=False)

    rows = []
    for _, r in m.iterrows():
        rows.append([
            COND_LABEL.get(r["condicao"], r["condicao"]),
            CAT_LABEL.get(r["categoria"], r["categoria"]),
            str(r["respostas"]),
            br(r["acuracia"], 1, pct=True),
            br(r["alucinacao"], 1, pct=True),
            br(r["recusa_correta_inexistente"], 1, pct=True) if r["categoria"] in ("inexistente", "total") else "--",
            br(r["consistencia"], 1, pct=True),
            f"{br(r['tempo_ms_media'] / 1000, 2)} ({br(r['tempo_ms_dp'] / 1000, 2)})",
        ])
    write_latex(
        out / "e1_resolvedor.tex",
        ["Condição", "Categoria", "$n$", "Acurácia", "Alucinação", "Recusa correta", "Consistência", "Tempo (s)"],
        rows,
        "Resolvedor de pacotes: acurácia, alucinação, recusa correta e consistência por condição e categoria",
        "tab:e1-resolvedor",
        align="llrrrrrr",
        note="Alucinação: pacotes retornados inexistentes no repositório / respostas com pacote. "
             "Tempo: média (desvio padrão). Consistência: ferramentas com a mesma resposta em todas as repetições.",
    )

    # gráfico: acurácia e alucinação por categoria, com e sem busca
    cats = [c for c in CATEGORIAS if c in set(m["categoria"])]
    conds = [c for c in ("com_busca", "so_llm") if c in set(m["condicao"])]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4), sharey=True)
    width = 0.8 / max(len(conds), 1)
    for ax, metric, title in ((axes[0], "acuracia", "Acurácia"), (axes[1], "alucinacao", "Taxa de alucinação")):
        for i, cond in enumerate(conds):
            vals = [
                float(m[(m["condicao"] == cond) & (m["categoria"] == c)][metric].iloc[0]) * 100
                if not m[(m["condicao"] == cond) & (m["categoria"] == c)].empty else float("nan")
                for c in cats
            ]
            xs = [x + (i - (len(conds) - 1) / 2) * width for x in range(len(cats))]
            ax.bar(xs, [0 if math.isnan(v) else v for v in vals], width, label=COND_LABEL[cond])
        ax.set_xticks(range(len(cats)), [CAT_LABEL[c] for c in cats])
        ax.set_title(title)
        ax.set_ylim(0, 105)
        ax.grid(axis="y", alpha=0.3)
    axes[0].set_ylabel("%")
    axes[0].legend(frameon=False)
    fig.tight_layout()
    fig.savefig(out / "e1_acuracia_alucinacao.pdf")
    plt.close(fig)

    resumo.append("## E1 – Resolvedor de pacotes\n")
    resumo.append(f"- Período: {periodo(df)}")
    resumo.append(f"- Entradas do benchmark: {df['tool_input'].nunique()} "
                  f"({', '.join(f'{CAT_LABEL[c]} {df[df.categoria == c].tool_input.nunique()}' for c in CATEGORIAS if c in set(df.categoria))})")
    resumo.append(f"- Chamadas: {len(df)} ({df['repetition'].nunique()} repetições × "
                  f"{df['condicao'].nunique()} condições)\n")

    resumo.append("### E1.1 Métricas por condição e categoria\n")
    resumo += md_table(["Condição", "Categoria", "n", "Acurácia", "Alucinação", "Recusa correta", "Consistência",
                        "Tempo médio (s)"], rows)
    resumo.append("Tempo: média (desvio padrão).\n")
    unk = int(m[m["categoria"] == "total"]["existencia_desconhecida"].sum())
    if unk:
        resumo.append(f"Respostas com existência não verificada (falha de rede na consulta): {unk}.\n")

    resumo.append("### E1.2 Detalhes por condição (total)\n")
    tot = m[m["categoria"] == "total"]
    resumo += md_table(
        ["Condição", "Respostas", "Com pacote", "Tempo mín. (s)", "Tempo máx. (s)", "Tokens entrada (média)",
         "Tokens saída (média)"],
        [[COND_LABEL.get(r.condicao, r.condicao), str(r.respostas), str(r.respostas_com_pacote),
          br(r.tempo_ms_min / 1000, 2), br(r.tempo_ms_max / 1000, 2), br(r.tokens_entrada_media, 0),
          br(r.tokens_saida_media, 0)] for r in tot.itertuples()])

    if "fonte" in df:
        resumo.append("### E1.3 Origem da resposta na condição com busca\n")
        f = df[df["condicao"] == "com_busca"].copy()
        f["fonte"] = f["fonte"].fillna("(sem pacote / recusa)")
        tab = f.groupby(["categoria", "fonte"]).size().reset_index(name="n")
        resumo += md_table(["Categoria", "Fonte", "Respostas"],
                           [[CAT_LABEL.get(r.categoria, r.categoria), str(r.fonte), str(r.n)] for r in tab.itertuples()])

    resumo.append("### E1.4 Respostas incorretas\n")
    d = df.copy()
    d["correto_b"] = _bool(d["correto"])
    erradas = d[d["correto_b"] == False]  # noqa: E712
    if erradas.empty:
        resumo.append("Nenhuma.\n")
    else:
        g = (erradas.assign(resp=erradas["pacote_retornado"].fillna("(recusou)"))
             .groupby(["condicao", "categoria", "tool_input"])["resp"]
             .agg(lambda s: ", ".join(f"{k} ×{v}" for k, v in s.value_counts().items())).reset_index())
        g["ordem"] = g["categoria"].map({c: i for i, c in enumerate(CATEGORIAS)})
        g = g.sort_values(["condicao", "ordem", "tool_input"])
        resumo += md_table(["Condição", "Categoria", "Entrada", "Respostas retornadas"],
                           [[COND_LABEL.get(r.condicao, r.condicao), CAT_LABEL.get(r.categoria, r.categoria),
                             r.tool_input, r.resp] for r in g.itertuples()])


# --------------------------------------------------------------------------- E2
def e2_outputs(runs: pd.DataFrame, tasks: pd.DataFrame, out: Path, resumo: list[str]) -> None:
    runs = runs.copy()
    runs["tempo_total_s"] = pd.to_numeric(runs["tempo_total_s"], errors="coerce")
    runs["n_vms"] = pd.to_numeric(runs["n_vms"])

    # tempo por cenário
    rows_t, data_t = [], []
    for (n, ex), g in runs.groupby(["n_vms", "execucao"]):
        s = stats(g["tempo_total_s"])
        gen = stats(g["tempo_geracao_playbook_s"])
        data_t.append({"n_vms": n, "execucao": ex, **{f"tempo_total_s_{k}": v for k, v in s.items()},
                       "tempo_geracao_playbook_s_media": gen["media"],
                       "hosts_ok": pd.to_numeric(g["hosts_ok"]).sum(),
                       "hosts_total": pd.to_numeric(g["hosts"]).sum()})
        rows_t.append([str(n), "Primeira" if ex == "primeira" else "Reexecução", str(s["n"]),
                       br(s["media"] / 60, 2), br(s["dp"] / 60, 2), br(s["min"] / 60, 2), br(s["max"] / 60, 2)])
    pd.DataFrame(data_t).to_csv(out / "e2_tempo_por_cenario.csv", index=False)
    write_latex(out / "e2_tempo.tex",
                ["$N$ (VMs)", "Execução", "Repetições", "Média (min)", "DP (min)", "Mín. (min)", "Máx. (min)"],
                rows_t, "Tempo total de sincronização por número de máquinas", "tab:e2-tempo",
                align="llrrrrr",
                note="Tempo total: do início do primeiro host ao fim do último host da rodada (makespan).")

    # gráfico de escalabilidade
    fig, ax = plt.subplots(figsize=(5.5, 3.6))
    for ex, label, marker in (("primeira", "Primeira execução", "o"), ("reexecucao", "Reexecução", "s")):
        d = pd.DataFrame(data_t)
        d = d[d["execucao"] == ex].sort_values("n_vms")
        if d.empty:
            continue
        ax.errorbar(d["n_vms"], d["tempo_total_s_media"] / 60, yerr=d["tempo_total_s_dp"].fillna(0) / 60,
                    marker=marker, capsize=4, label=label)
    ax.set_xlabel("Número de máquinas (N)")
    ax.set_ylabel("Tempo total (min)")
    ax.set_xticks(sorted(runs["n_vms"].unique()))
    ax.grid(alpha=0.3)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(out / "e2_escalabilidade.pdf")
    plt.close(fig)

    # taxa de sucesso (primeira execução: instalações tentadas)
    t = tasks.copy()
    t["sucesso"] = t["status_validacao"].isin(["installed", "already_installed"])
    t["tempo_tarefa_s"] = pd.to_numeric(t["tempo_tarefa_s"], errors="coerce")
    first = t[t["execucao"] == "primeira"]
    por_ferr = first.groupby("ferramenta").agg(
        tentativas=("sucesso", "size"), sucessos=("sucesso", "sum"),
        tempo_medio_s=("tempo_tarefa_s", "mean"), tempo_dp_s=("tempo_tarefa_s", "std"),
    ).reset_index()
    por_ferr["taxa_sucesso"] = por_ferr["sucessos"] / por_ferr["tentativas"]
    por_ferr.to_csv(out / "e2_sucesso_por_ferramenta.csv", index=False)
    por_host = first.groupby("host").agg(tentativas=("sucesso", "size"), sucessos=("sucesso", "sum")).reset_index()
    por_host["taxa_sucesso"] = por_host["sucessos"] / por_host["tentativas"]
    por_host.to_csv(out / "e2_sucesso_por_maquina.csv", index=False)
    falhas = first[~first["sucesso"]][["run_id", "host", "ferramenta", "status_validacao", "mensagem_erro"]]
    falhas.to_csv(out / "e2_falhas.csv", index=False)

    write_latex(out / "e2_sucesso_ferramenta.tex",
                ["Ferramenta", "Tentativas", "Sucessos", "Taxa de sucesso", "Tempo médio (s)"],
                [[tex_escape(r.ferramenta), str(r.tentativas), str(int(r.sucessos)), br(r.taxa_sucesso, 1, pct=True),
                  br(r.tempo_medio_s, 1)] for r in por_ferr.itertuples()],
                "Taxa de sucesso das instalações por ferramenta (primeira execução)", "tab:e2-sucesso-ferramenta",
                note="Sucesso: ferramenta encontrada pela validação final (Test-Path na máquina).")
    write_latex(out / "e2_sucesso_maquina.tex",
                ["Máquina", "Tentativas", "Sucessos", "Taxa de sucesso"],
                [[tex_escape(r.host), str(r.tentativas), str(int(r.sucessos)), br(r.taxa_sucesso, 1, pct=True)]
                 for r in por_host.itertuples()],
                "Taxa de sucesso das instalações por máquina (primeira execução)", "tab:e2-sucesso-maquina")

    # tempo por ferramenta (gráfico extra)
    if not por_ferr.empty and por_ferr["tempo_medio_s"].notna().any():
        d = por_ferr.sort_values("tempo_medio_s")
        fig, ax = plt.subplots(figsize=(5.5, 0.35 * len(d) + 1))
        ax.barh(d["ferramenta"], d["tempo_medio_s"], xerr=d["tempo_dp_s"].fillna(0), capsize=3)
        ax.set_xlabel("Tempo médio de instalação (s)")
        ax.grid(axis="x", alpha=0.3)
        fig.tight_layout()
        fig.savefig(out / "e2_tempo_por_ferramenta.pdf")
        plt.close(fig)

    # idempotência
    re = runs[runs["execucao"] == "reexecucao"].copy()
    idem_rows, idem_data = [], []
    for n, g in re.groupby("n_vms"):
        recap = _bool(g["idempotente_recap"])
        ferr = _bool(g["idempotente_ferramentas"])
        d = {"n_vms": n, "reexecucoes": len(g), "idempotente_recap": recap.mean(),
             "idempotente_ferramentas": ferr.mean(),
             "changed_recap_medio": pd.to_numeric(g["recap_changed"]).mean(),
             "changed_instalacao_medio": pd.to_numeric(g["changed_tarefas_instalacao"]).mean(),
             "failed_recap_total": pd.to_numeric(g["recap_failed"]).sum()}
        idem_data.append(d)
        idem_rows.append([str(n), str(len(g)), br(d["idempotente_recap"], 1, pct=True),
                          br(d["changed_recap_medio"], 1), br(d["changed_instalacao_medio"], 1),
                          br(d["idempotente_ferramentas"], 1, pct=True)])
    pd.DataFrame(idem_data).to_csv(out / "e2_idempotencia.csv", index=False)
    write_latex(out / "e2_idempotencia.tex",
                ["$N$", "Reexecuções", "changed=0 e failed=0", "changed médio (recap)",
                 "changed médio (instalação)", "Todas já instaladas"],
                idem_rows, "Idempotência: reexecução da sincronização sem restaurar as máquinas", "tab:e2-idempotencia",
                align="rrrrrr",
                note="Critério do protocolo: PLAY RECAP com changed = 0 e failed = 0. Indicador complementar: "
                     "validação final aponta todas as ferramentas como já instaladas.")

    ex_label = {"primeira": "Primeira", "reexecucao": "Reexecução"}
    resumo.append("## E2 – Sincronização\n")
    if "timestamp_start" in runs:
        resumo.append(f"- Período: {periodo(runs)}")
    resumo.append(f"- Rodadas: {len(runs)} (cenários N = {', '.join(str(n) for n in sorted(runs['n_vms'].unique()))}; "
                  f"{runs['repetition'].nunique()} repetições; primeira execução + reexecução)")
    if "playbook_fingerprint" in runs:
        resumo.append(f"- Playbook (impressão digital): {', '.join(sorted(runs['playbook_fingerprint'].dropna().unique()))}")
    if len(t):
        resumo.append(f"- Ferramentas por máquina: {t['ferramenta'].nunique()}")
    resumo.append("")

    resumo.append("### E2.1 Tempo total de sincronização (makespan)\n")
    resumo += md_table(["N", "Execução", "Repetições", "Média (min)", "DP (min)", "Mín. (min)", "Máx. (min)"], rows_t)

    resumo.append("### E2.2 Tempos complementares (médias por rodada)\n")
    comp = []
    for (n, ex), g in runs.groupby(["n_vms", "execucao"]):
        num = lambda c: pd.to_numeric(g[c], errors="coerce").mean() if c in g else float("nan")  # noqa: E731
        comp.append([str(n), ex_label.get(ex, ex), br(num("tempo_geracao_playbook_s") * 1000, 1),
                     br(num("tempo_ansible_medio_host_s") / 60, 2), br(num("tempo_sync_medio_host_s") / 60, 2),
                     br(num("tempo_espera_online_s"), 0)])
    resumo += md_table(["N", "Execução", "Geração do playbook (ms)", "Ansible por host (min)",
                        "Sincronização por host (min)", "Espera até online (s)"], comp)

    if len(first):
        resumo.append("### E2.3 Taxa de sucesso (primeira execução)\n")
        resumo.append(f"**Geral: {pct_md(first['sucesso'].mean())}** "
                      f"({int(first['sucesso'].sum())}/{len(first)} instalações; {len(falhas)} sem sucesso).\n")
        f_n = first.assign(n=pd.to_numeric(first["n_vms"])).groupby("n").agg(
            tent=("sucesso", "size"), suc=("sucesso", "sum")).reset_index()
        resumo.append("Por número de máquinas:\n")
        resumo += md_table(["N", "Tentativas", "Sucessos", "Taxa"],
                           [[str(r.n), str(r.tent), str(int(r.suc)), pct_md(r.suc / r.tent)] for r in f_n.itertuples()])
        resumo.append("Por ferramenta:\n")
        metodo = first.groupby("ferramenta")["metodo"].first() if "metodo" in first else {}
        resumo += md_table(["Ferramenta", "Método", "Tentativas", "Sucessos", "Taxa", "Tempo médio (s)", "DP (s)"],
                           [[r.ferramenta, str(metodo.get(r.ferramenta, "")), str(r.tentativas), str(int(r.sucessos)),
                             pct_md(r.taxa_sucesso), br(r.tempo_medio_s, 1), br(r.tempo_dp_s, 1)]
                            for r in por_ferr.sort_values("ferramenta").itertuples()])
        resumo.append("Por máquina:\n")
        resumo += md_table(["Máquina", "Tentativas", "Sucessos", "Taxa"],
                           [[r.host, str(r.tentativas), str(int(r.sucessos)), pct_md(r.taxa_sucesso)]
                            for r in por_host.itertuples()])

    if len(falhas):
        resumo.append("### E2.4 Instalações sem sucesso (primeira execução)\n")
        fx = first[~first["sucesso"]].copy()
        fx["msg"] = fx["mensagem_erro"].fillna("").astype(str).str.split("\n").str[0].str.slice(0, 110)
        g = fx.groupby(["ferramenta", "host", "n_vms"]).agg(
            falhas=("sucesso", "size"), msg=("msg", lambda s: s.value_counts().index[0])).reset_index()
        g = g.sort_values(["ferramenta", "host", "n_vms"])
        resumo += md_table(["Ferramenta", "Máquina", "N", "Falhas", "Mensagem mais frequente"],
                           [[r.ferramenta, r.host, str(r.n_vms), str(r.falhas), r.msg] for r in g.itertuples()])

    rex = t[t["execucao"] == "reexecucao"]
    if len(rex):
        resumo.append("### E2.5 Resultado da validação na reexecução\n")
        piv = rex.pivot_table(index="ferramenta", columns="status_validacao", values="host",
                              aggfunc="size", fill_value=0)
        cols = [c for c in ("already_installed", "installed", "failed", "unknown") if c in piv.columns]
        nomes = {"already_installed": "Já instalada", "installed": "Instalada", "failed": "Falha", "unknown": "Desconhecido"}
        resumo += md_table(["Ferramenta"] + [nomes[c] for c in cols],
                           [[f] + [str(int(piv.loc[f, c])) for c in cols] for f in piv.index])

    resumo.append("### E2.6 Idempotência\n")
    resumo += md_table(["N", "Reexecuções", "changed=0 e failed=0", "changed médio (recap)",
                        "changed médio (instalação)", "failed no recap (total)", "Todas já instaladas"],
                       [[str(d["n_vms"]), str(d["reexecucoes"]), pct_md(d["idempotente_recap"]),
                         br(d["changed_recap_medio"], 1), br(d["changed_instalacao_medio"], 1),
                         str(int(d["failed_recap_total"])), pct_md(d["idempotente_ferramentas"])] for d in idem_data])

    resumo.append("### E2.7 PLAY RECAP do Ansible (médias por rodada)\n")
    rec = []
    for (n, ex), g in runs.groupby(["n_vms", "execucao"]):
        num = lambda c: pd.to_numeric(g[c], errors="coerce").mean() if c in g else float("nan")  # noqa: E731
        rec.append([str(n), ex_label.get(ex, ex)] + [br(num(c), 1) for c in
                    ("recap_ok", "recap_changed", "recap_failed", "recap_skipped", "recap_unreachable")])
    resumo += md_table(["N", "Execução", "ok", "changed", "failed", "skipped", "unreachable"], rec)

    st = (runs.assign(s=runs["status_jobs"].fillna("").str.split(";")).explode("s").query("s != ''")
          if "status_jobs" in runs else pd.DataFrame())
    if not st.empty:
        resumo.append("### E2.8 Status dos jobs por máquina\n")
        parts = st["s"].str.partition("=")
        st["host"], st["status"] = parts[0], parts[2].replace("", "--")
        tab = st.groupby(["execucao", "host", "status"]).size().reset_index(name="n")
        resumo += md_table(["Execução", "Máquina", "Status", "Jobs"],
                           [[ex_label.get(r.execucao, r.execucao), r.host, r.status, str(r.n)]
                            for r in tab.itertuples()])


# --------------------------------------------------------------------------- main
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ensaio", action="store_true", help="usa os arquivos *_ensaio.csv")
    parser.add_argument("--raw", type=Path, default=RAW_DIR)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    suffix = "_ensaio" if args.ensaio else ""
    out = args.out or (SUMMARY_DIR / "ensaio" if args.ensaio else SUMMARY_DIR)
    out.mkdir(parents=True, exist_ok=True)
    resumo = [f"# Resumo dos resultados{' (ENSAIO)' if args.ensaio else ''}",
              f"\nGerado em {iso(utc_now())} a partir de `{args.raw}`. Números como medidos, sem interpretação.\n"]

    e1 = args.raw / f"e1_resolver{suffix}.csv"
    if e1.exists():
        e1_outputs(pd.read_csv(e1, dtype=str, keep_default_na=False).replace("", pd.NA), out, resumo)
        print(f"E1: {e1.name} -> {out}")
    else:
        resumo.append("## E1\n\nSem dados.\n")

    runs = args.raw / f"e2_sync_runs{suffix}.csv"
    tasks = args.raw / f"e2_sync_tasks{suffix}.csv"
    if runs.exists():
        e2_outputs(pd.read_csv(runs, dtype=str), pd.read_csv(tasks, dtype=str) if tasks.exists() else pd.DataFrame(
            columns=["run_id", "host", "ferramenta", "status_validacao", "tempo_tarefa_s", "mensagem_erro", "execucao"]),
            out, resumo)
        print(f"E2: {runs.name} -> {out}")
    else:
        resumo.append("## E2\n\nSem dados.\n")

    # Análise textual (escrita à mão) anexada ao fim do resumo da bateria.
    analise = args.raw.parent / "analise_textual.md"
    if not args.ensaio and analise.exists():
        resumo.append(analise.read_text(encoding="utf-8").strip())

    (out / "resumo.md").write_text("\n".join(resumo) + "\n", encoding="utf-8")
    print(f"resumo: {out / 'resumo.md'}")


if __name__ == "__main__":
    main()
