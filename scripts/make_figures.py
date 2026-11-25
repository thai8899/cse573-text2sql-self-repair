#!/usr/bin/env python3
"""Generate report figures and LaTeX tables from the tracked result CSVs.

Inputs (verified summary counts, no raw logs needed):
    results/final_100_ablation.csv
    results/final_full_dev.csv

Outputs:
    results/figures/*.pdf, *.png      (vector PDF + PNG preview)
    report/figures/*.pdf              (copies used by the LaTeX report)
    report/tables/*.tex               (tables generated from the CSVs)

Usage:
    pip install matplotlib
    python scripts/make_figures.py

No experiment is rerun. All numbers are read from the CSV files, so the
report figures and tables cannot drift from the tracked summaries.
"""

import csv
import shutil
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
FIG_OUT = RESULTS / "figures"
REPORT_FIG = ROOT / "report" / "figures"
REPORT_TAB = ROOT / "report" / "tables"

# Categorical slots (fixed order): no planner, textual E-TRC, JSON planner.
NO_PLAN = "#2a78d6"
TEXT_PLAN = "#eb6834"
JSON_PLAN = "#1baf7a"
FAILED = "#d9d8d4"
# Decomposition colors are distinct from the planner colors above.
FIRST_PASS = "#6250d6"
AFTER_REPAIR = "#eda100"
INK = "#0b0b0b"
INK_2 = "#52514e"
GRID = "#e4e3df"

PLANNER_OF = {
    "A": "none", "B": "none", "E_NO_PLAN": "none",
    "C": "text", "D": "text", "E": "text",
    "C_JSON": "json", "E_JSON": "json",
}
COLOR_OF = {"none": NO_PLAN, "text": TEXT_PLAN, "json": JSON_PLAN}
LABEL_OF = {
    "none": "No planner",
    "text": "Textual E-TRC planner",
    "json": "JSON planner",
}

plt.rcParams.update({
    "font.family": "serif",
    "font.size": 9,
    "axes.edgecolor": INK_2,
    "axes.labelcolor": INK,
    "xtick.color": INK_2,
    "ytick.color": INK_2,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "pdf.fonttype": 42,
})


def read_csv(name):
    with open(RESULTS / name, newline="") as handle:
        return list(csv.DictReader(handle))


def style_axis(ax, ylabel, ymax=100):
    ax.set_ylim(0, ymax)
    ax.set_ylabel(ylabel)
    ax.yaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)


def label_bars(ax, bars, fmt="{:.0f}"):
    for bar in bars:
        height = bar.get_height()
        ax.annotate(fmt.format(height),
                    (bar.get_x() + bar.get_width() / 2, height),
                    xytext=(0, 2), textcoords="offset points",
                    ha="center", va="bottom", fontsize=8, color=INK)


def save(fig, stem):
    FIG_OUT.mkdir(parents=True, exist_ok=True)
    REPORT_FIG.mkdir(parents=True, exist_ok=True)
    pdf = FIG_OUT / f"{stem}.pdf"
    fig.savefig(pdf, bbox_inches="tight")
    fig.savefig(FIG_OUT / f"{stem}.png", bbox_inches="tight", dpi=200)
    shutil.copy(pdf, REPORT_FIG / pdf.name)
    plt.close(fig)
    print(f"wrote {pdf.relative_to(ROOT)}")


def legend_handles():
    from matplotlib.patches import Patch
    return [Patch(facecolor=COLOR_OF[k], label=LABEL_OF[k])
            for k in ("none", "text", "json")]


# ---------------------------------------------------------------------------
# Figure 2: controlled first-100 ablation
# ---------------------------------------------------------------------------

def fig_ablation(rows):
    modes = [r["mode"] for r in rows]
    acc = [float(r["execution_accuracy"]) for r in rows]
    colors = [COLOR_OF[PLANNER_OF[m]] for m in modes]
    fig, ax = plt.subplots(figsize=(6.4, 2.8))
    bars = ax.bar(range(len(modes)), acc, color=colors, width=0.66,
                  edgecolor="white", linewidth=1.0)
    label_bars(ax, bars)
    ax.set_xticks(range(len(modes)))
    ax.set_xticklabels(modes, rotation=20, ha="right")
    style_axis(ax, "Execution accuracy (%)")
    ax.set_xlabel("Configuration (first 100 Spider dev questions)")
    ax.legend(handles=legend_handles(), frameon=False, loc="upper left",
              fontsize=8)
    save(fig, "fig2_ablation_first100")


# ---------------------------------------------------------------------------
# Figure 3: planner representation comparison
# ---------------------------------------------------------------------------

def fig_representation(rows):
    acc = {r["mode"]: float(r["execution_accuracy"]) for r in rows}
    groups = ["Without SQL repair", "Full repair pipeline"]
    series = [
        ("none", [acc["B"], acc["E_NO_PLAN"]], ["B", "E_NO_PLAN"]),
        ("text", [acc["C"], acc["E"]], ["C", "E"]),
        ("json", [acc["C_JSON"], acc["E_JSON"]], ["C_JSON", "E_JSON"]),
    ]
    width = 0.26
    fig, ax = plt.subplots(figsize=(5.8, 2.9))
    for i, (key, values, names) in enumerate(series):
        xs = [g + (i - 1) * width for g in range(len(groups))]
        bars = ax.bar(xs, values, width=width, color=COLOR_OF[key],
                      edgecolor="white", linewidth=1.0, label=LABEL_OF[key])
        for bar, name in zip(bars, names):
            ax.annotate(f"{bar.get_height():.0f}\n{name}",
                        (bar.get_x() + bar.get_width() / 2, bar.get_height()),
                        xytext=(0, 2), textcoords="offset points",
                        ha="center", va="bottom", fontsize=7, color=INK)
    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels(groups)
    style_axis(ax, "Execution accuracy (%)")
    ax.legend(frameon=False, loc="upper left", fontsize=8)
    save(fig, "fig3_representation")


# ---------------------------------------------------------------------------
# Figure 4: full-development comparison (accuracy and runtime failures)
# ---------------------------------------------------------------------------

def fig_full_dev(rows):
    by = {r["mode"]: r for r in rows}
    modes = ["E_JSON", "E_NO_PLAN"]
    colors = [JSON_PLAN, NO_PLAN]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(6.0, 2.6))
    acc = [float(by[m]["execution_accuracy"]) for m in modes]
    bars = ax1.bar(modes, acc, color=colors, width=0.55)
    for bar, m in zip(bars, modes):
        ax1.annotate(f"{bar.get_height():.2f}%\n({by[m]['matches']}/1034)",
                     (bar.get_x() + bar.get_width() / 2, bar.get_height()),
                     xytext=(0, 2), textcoords="offset points",
                     ha="center", va="bottom", fontsize=8, color=INK)
    style_axis(ax1, "Execution accuracy (%)")
    ax1.set_title("(a) Execution accuracy", fontsize=9, color=INK)

    failures = [int(by[m]["runtime_failures"]) for m in modes]
    bars = ax2.bar(modes, failures, color=colors, width=0.55)
    label_bars(ax2, bars)
    style_axis(ax2, "Queries", ymax=160)
    ax2.set_title("(b) Runtime failures", fontsize=9, color=INK)
    fig.tight_layout()
    save(fig, "fig4_full_dev")


# ---------------------------------------------------------------------------
# Figure 5: success decomposition (full dev)
# ---------------------------------------------------------------------------

def fig_decomposition(rows):
    by = {r["mode"]: r for r in rows}
    modes = ["E_NO_PLAN", "E_JSON"]
    fig, ax = plt.subplots(figsize=(6.4, 1.9))
    for y, m in enumerate(modes):
        n = int(by[m]["evaluated"])
        fp = int(by[m]["first_pass"])
        rep = int(by[m]["repaired"])
        rest = n - fp - rep
        segments = [(fp, FIRST_PASS, "First-pass success"),
                    (rep, AFTER_REPAIR, "Success after repair"),
                    (rest, FAILED, "Not matched")]
        left = 0
        for value, color, label in segments:
            ax.barh(y, value, left=left, color=color, height=0.55,
                    edgecolor="white", linewidth=2.0,
                    label=label if y == 0 else None)
            text_color = "white" if color == FIRST_PASS else INK
            ax.text(left + value / 2, y, str(value), ha="center",
                    va="center", fontsize=8, color=text_color)
            left += value
    ax.set_yticks(range(len(modes)))
    ax.set_yticklabels(modes)
    ax.set_xlim(0, 1034)
    ax.set_xlabel("Spider dev questions (N = 1,034)")
    ax.xaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.invert_yaxis()
    ax.legend(frameon=False, ncol=3, fontsize=8, loc="upper center",
              bbox_to_anchor=(0.5, 1.35))
    save(fig, "fig5_decomposition")


# ---------------------------------------------------------------------------
# LaTeX tables generated from CSVs
# ---------------------------------------------------------------------------

def tex(mode):
    return mode.replace("_", r"\_")


def table_ablation(rows):
    lines = [
        r"\begin{tabular}{lrrrrrrrr}",
        r"\toprule",
        r"Mode & EX (\%) & First & Rep. & Det. & LLM & Runtime & Width & Valid plans \\",
        r"\midrule",
    ]
    for r in rows:
        valid = r["valid_final_plans"]
        valid = f"{valid}/100" if valid else "--"
        lines.append(
            f"{tex(r['mode'])} & {float(r['execution_accuracy']):.0f} & "
            f"{r['first_pass_successes']} & {r['repaired_successes']} & "
            f"{r['deterministic_repair_successes']} & {r['llm_repair_successes']} & "
            f"{r['runtime_failures']} & {r['column_width_mismatches']} & {valid} \\\\"
        )
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def table_full(rows):
    by = {r["mode"]: r for r in rows}
    a, b = by["E_JSON"], by["E_NO_PLAN"]

    def pct(x):
        return f"{100 * int(x) / 1034:.2f}"

    spec = [
        ("Evaluated questions", a["evaluated"], b["evaluated"]),
        ("Execution matches", a["matches"], b["matches"]),
        (r"Execution accuracy (\%)", a["execution_accuracy"], b["execution_accuracy"]),
        (r"First-pass successes (\% of 1,034)",
         f"{a['first_pass']} ({pct(a['first_pass'])})",
         f"{b['first_pass']} ({pct(b['first_pass'])})"),
        (r"Unique successes after repair (\%)",
         f"{a['repaired']} ({pct(a['repaired'])})",
         f"{b['repaired']} ({pct(b['repaired'])})"),
        (r"\quad involving deterministic repair$^\dagger$",
         a["deterministic_repair_successes"], b["deterministic_repair_successes"]),
        (r"\quad involving LLM repair$^\dagger$",
         a["llm_repair_successes"], b["llm_repair_successes"]),
        ("Runtime failures", a["runtime_failures"], b["runtime_failures"]),
        ("Column-width mismatches", a["width_mismatches"], b["width_mismatches"]),
        ("Valid final plans",
         f"{a['valid_final_plans']} ({pct(a['valid_final_plans'])}\\%)", "--"),
        ("Queries with plan repair", a["queries_with_plan_repair"], "--"),
    ]
    lines = [
        r"\begin{tabular}{lrr}",
        r"\toprule",
        r"Metric & E\_JSON & E\_NO\_PLAN \\",
        r"\midrule",
    ]
    for name, x, y in spec:
        lines.append(f"{name} & {x} & {y} \\\\")
    lines += [r"\bottomrule", r"\end{tabular}"]
    return "\n".join(lines) + "\n"


def main():
    ablation = read_csv("final_100_ablation.csv")
    full = read_csv("final_full_dev.csv")
    fig_ablation(ablation)
    fig_representation(ablation)
    fig_full_dev(full)
    fig_decomposition(full)

    REPORT_TAB.mkdir(parents=True, exist_ok=True)
    (REPORT_TAB / "ablation_first100.tex").write_text(table_ablation(ablation))
    (REPORT_TAB / "full_dev.tex").write_text(table_full(full))
    print("wrote report/tables/ablation_first100.tex, report/tables/full_dev.tex")


if __name__ == "__main__":
    main()
