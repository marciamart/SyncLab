"""Gera a figura explicativa dos experimentos E1 e E2 (diagrama minimalista).

Saídas em results/summary/:
  figura_avaliacao.pdf  (vetorial, para o LaTeX: \\includegraphics{figura_avaliacao.pdf})
  figura_avaliacao.png  (visualização)

Uso: py -3 figura_avaliacao.py
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = Path(__file__).resolve().parents[1] / "results" / "summary"

INK = "#1f2937"
MUTED = "#6b7280"
LINE = "#9ca3af"
ACCENT = "#1d4ed8"
ACCENT_BG = "#eef2ff"
BOX_BG = "#ffffff"

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Segoe UI", "Arial", "DejaVu Sans"],
    "pdf.fonttype": 42,  # texto selecionável/editável no PDF
})


def box(ax, x, y, w, h, title, sub=None, accent=False, dashed=False):
    ax.add_patch(FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0,rounding_size=1.2",
        linewidth=1.3 if accent else 1.0,
        edgecolor=ACCENT if accent else LINE,
        facecolor=ACCENT_BG if accent else BOX_BG,
        linestyle=(0, (3, 2)) if dashed else "solid",
        zorder=2,
    ))
    cx, cy = x + w / 2, y + h / 2
    if sub:
        ax.text(cx, cy + 1.35, title, ha="center", va="center", fontsize=10.5,
                color=ACCENT if accent else INK, weight="semibold", zorder=3)
        ax.text(cx, cy - 1.75, sub, ha="center", va="center", fontsize=8.2,
                color=MUTED, zorder=3, linespacing=1.35)
    else:
        ax.text(cx, cy, title, ha="center", va="center", fontsize=10.5,
                color=ACCENT if accent else INK, weight="semibold", zorder=3)


def arrow(ax, x1, y1, x2, y2, dashed=False, rad=0.0):
    ax.add_patch(FancyArrowPatch(
        (x1, y1), (x2, y2),
        arrowstyle="-|>", mutation_scale=11, linewidth=1.1, color=MUTED,
        linestyle=(0, (3, 2)) if dashed else "solid",
        connectionstyle=f"arc3,rad={rad}", shrinkA=0, shrinkB=0, zorder=1,
    ))


def pill(ax, x, y, text):
    ax.text(x, y, text, ha="center", va="center", fontsize=8.5, color=ACCENT, weight="semibold",
            bbox=dict(boxstyle="round,pad=0.28,rounding_size=0.8", fc="white", ec=ACCENT, lw=0.9),
            zorder=4)


def header(ax, x, y, tag, title):
    ax.text(x, y, tag, ha="left", va="center", fontsize=12, color=ACCENT, weight="bold")
    ax.text(x + 4.6, y, title, ha="left", va="center", fontsize=10.5, color=INK)


def main() -> None:
    fig, ax = plt.subplots(figsize=(11, 5.6))
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 57)
    ax.axis("off")

    # ------------------------------------------------------------------ E1
    header(ax, 1, 54, "E1", "Resolvedor de pacotes")
    yc = 41
    box(ax, 1, yc - 5.5, 15, 11, "Benchmark", "34 nomes\n4 categorias")
    box(ax, 23, yc + 1.2, 17, 8.5, "Com busca", "catálogo · busca · LLM")
    box(ax, 23, yc - 9.7, 17, 8.5, "Só LLM", "sem busca")
    arrow(ax, 16, yc, 23, yc + 5.45)
    arrow(ax, 16, yc, 23, yc - 5.45)
    pill(ax, 44, yc, "×3")
    box(ax, 48, yc - 5.5, 16, 11, "Verificação", "o pacote existe\nno Chocolatey?")
    arrow(ax, 40, yc + 5.45, 48, yc)
    arrow(ax, 40, yc - 5.45, 48, yc)
    box(ax, 72, yc - 7, 27, 14, "Métricas",
        "acurácia · alucinação\nrecusa · consistência · tempo", accent=True)
    arrow(ax, 64, yc, 72, yc)

    ax.plot([1, 99], [27.2, 27.2], color="#e5e7eb", lw=1, zorder=0)

    # ------------------------------------------------------------------ E2
    header(ax, 1, 24, "E2", "Sincronização nas máquinas virtuais")
    yc = 13.5
    box(ax, 1, yc - 5.5, 12.5, 11, "Checkpoint", "pos-onboarding")
    box(ax, 18, yc - 5.5, 11, 11, "N VMs", "N = 1, 2, 3")
    box(ax, 33.5, yc - 5.5, 13, 11, "SyncLab", "API → Ansible\n(SSH)")
    box(ax, 51, yc + 0.8, 14, 6.4, "1ª execução")
    box(ax, 51, yc - 7.2, 14, 6.4, "Reexecução")
    box(ax, 72, yc - 7, 27, 14, "Métricas",
        "sucesso · tempo\nescalabilidade · idempotência", accent=True)
    arrow(ax, 13.5, yc, 18, yc)
    arrow(ax, 29, yc, 33.5, yc)
    arrow(ax, 46.5, yc, 51, yc + 4)
    arrow(ax, 58, yc + 0.8, 58, yc - 0.8, dashed=True)
    ax.text(59, yc, "sem restaurar", ha="left", va="center", fontsize=7.5, color=MUTED, style="italic")
    arrow(ax, 65, yc + 4, 72, yc + 1.5)
    arrow(ax, 65, yc - 4, 72, yc - 1.5)

    # laço das repetições: da reexecução de volta ao checkpoint
    ax.plot([58, 58, 7.25], [yc - 7.2, 2.2, 2.2], color=LINE, lw=1.0, zorder=1)
    arrow(ax, 7.25, 2.2, 7.25, yc - 5.5)
    pill(ax, 32.5, 2.2, "×5 por N")

    OUT.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT / "figura_avaliacao.pdf", bbox_inches="tight", pad_inches=0.05)
    fig.savefig(OUT / "figura_avaliacao.png", dpi=220, bbox_inches="tight", pad_inches=0.05,
                facecolor="white")
    print(f"gravado: {OUT / 'figura_avaliacao.pdf'}")
    print(f"gravado: {OUT / 'figura_avaliacao.png'}")


if __name__ == "__main__":
    main()
