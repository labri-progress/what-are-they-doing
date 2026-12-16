#!/usr/bin/env python3
"""Simplified RQ5 pipeline: metrics_snapshots.csv -> the figures/tables used in the paper.

Self-contained replacement for the gitevo-agents/Notebook chain
(sonar_analysis.ipynb / slope_analysis.ipynb / growth_structure_analysis.ipynb).
Reads ONLY the flattened CSV produced by build_metrics_csv.py and writes:

  out/corpus_projects.csv            the 55-project corpus (one line per project)
  out/corpus_per_project.csv         per-project span/snapshots/sizes/growth
  out/table_corpus_context.csv/.tex  paper Table tab:corpus-context
  out/slope_records.csv              one row per project x metric (accumulation arm)
  out/table_quality_slopes.csv/.tex  paper Table tab:quality-slopes
  out/table_quality_levels.csv/.tex  levels companion to tab:quality-slopes
                                     (endpoint densities, corpus filter only, no gates)
  out/growth_accounting_ratios.csv   export behind Fig. fig:growth-accounting
  out/growth_indicator_table.csv     pooled first/last indicator table
  out/growth_indicators_per_project.csv
  out/figures/growth_accounting.pdf  paper figure (also .png)
  out/summary.txt                    headline numbers, for eyeballing vs the paper

Usage:
  python rq5_pipeline.py --csv ../data/code-quality/metrics_snapshots.csv --outdir out

Knobs are copied from slope_analysis.ipynb (cell slope-03/05/09/11) and
growth_structure_analysis.ipynb (cell growth-02/04/16), except MIN_SPAN_DAYS,
deliberately lowered 60 -> 50 (verdict-invariant; see levels-vs-slopes.md).
"""
import argparse
import math
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# ---- knobs (identical to the notebooks) -------------------------------------
MIN_PROJECT_LINES = 10_000   # NCLOC excl. .html/.css, last report
MAX_HTML_CSS_PCT = 10        # % NCLOC in .html/.css, last report
MIN_ACTIVITY_DAYS = 30       # first -> last report span
MIN_SNAPSHOTS = 8            # accumulation arm: min snapshots per project
MIN_SPAN_DAYS = 50           # accumulation arm: min observation span (days); was 60 in
                             # the notebooks/paper -- lowered to 50 (sensitivity: no
                             # verdict changes vs 60; only adds mavam-pi-web-providers,
                             # beads_viewer_rust, sqlmodel_rust -- see levels-vs-slopes.md)
MIN_LOG2_RANGE = 1.0         # accumulation arm: lines-added counter must >= double
ENDPOINT_SNAPS = 3           # growth endpoints: median of first/last N valid snapshots
X_CAP = 30.0                 # growth figure: clip ratios at x30

# (column, paper label, per_kloc) -- the 4 metrics of tab:quality-slopes
# code_smells_corrected = code_smells + deduped clippy additions on OK days,
# empty elsewhere (build_metrics_csv.py --clippy-dir merge; missing_clippy.md).
# Masked days drop out of this arm via slope_records()'s dropna; the other
# three metrics keep all snapshots. sqale_index stays uncorrected (tech debt
# is not recomputable without per-rule remediation effort) -- paper caveat.
METRIC_SPECS = [
    ("sqale_index", "Tech debt/kLoC", True),
    ("code_smells_corrected", "Code smells/kLoC (corrected)", True),
    ("cognitive_complexity", "Cognitive/kLoC", True),
    ("duplicated_lines_density", "Duplication %", False),
]

# growth-accounting figure quantities: (column, label, block)
FIG_QUANTITIES = [
    ("ncloc", "NCLOC", "scale"),
    ("files", "Files", "scale"),
    ("functions", "Functions", "scale"),
    ("median_file_size", "Median file size", "typical"),
    ("median_function_size", "Median function size", "typical"),
    ("max_file_size", "Max file size", "outlier"),
    ("max_function_size", "Max function size", "outlier"),
    ("pct_ncloc_gt_1000", "Code in files >1k lines (%)", "outlier"),
    ("pct_fn_lines_gt_100", "Code in functions >100 lines (%)", "outlier"),
]
BLOCK_LABELS = {"scale": "Scale", "typical": "Typical unit size", "outlier": "Outliers"}

BASE_COLS = {  # counts/sizes: first/last endpoint = median of first/last 3 valid (>0) values
    "files": True, "functions": True, "ncloc": True,
    "avg_file_size": True, "median_file_size": True, "p75_file_size": True,
    "p95_file_size": True, "avg_function_size": True, "median_function_size": True,
    "p25_function_size": True, "p75_function_size": True, "p95_function_size": True,
    "max_file_size": True, "max_function_size": True,
    "max_file_complexity": True, "max_file_cognitive_complexity": True,
    "top10_ncloc_pct": False, "pct_functions_gt_20": False, "pct_functions_gt_50": False,
    "pct_functions_gt_100": False, "pct_fn_lines_gt_20": False, "pct_fn_lines_gt_50": False,
    "pct_fn_lines_gt_100": False, "pct_files_gt_1000": False, "pct_ncloc_gt_1000": False,
}


# ---- statistics (verbatim from slope_analysis.ipynb) ------------------------
def theil_sen_slope(x, y):
    """Median of pairwise slopes; NaN when < 3 valid points or no x variation."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = ~(np.isnan(x) | np.isnan(y))
    x, y = x[ok], y[ok]
    n = len(x)
    if n < 3:
        return np.nan
    i, j = np.triu_indices(n, k=1)
    dx, dy = x[j] - x[i], y[j] - y[i]
    good = dx != 0
    return float(np.median(dy[good] / dx[good])) if good.any() else np.nan


def median_slope_ci(vals):
    """Exact order-statistic (sign-test inversion) CI for the median, coverage >= 95%."""
    a = np.sort(np.asarray(vals, float))
    n = len(a)
    if n == 0:
        return float("nan"), float("nan")
    k = 1
    while 1 - 2 * sum(math.comb(n, i) for i in range(k)) / 2 ** n >= 0.95:
        k += 1
    k -= 1
    return float(a[k - 1]), float(a[n - k])


def sign_test_p(vals):
    v = [t for t in vals if t != 0]
    n = len(v)
    if n == 0:
        return np.nan
    k = sum(t > 0 for t in v)
    tail = sum(math.comb(n, i) for i in range(min(k, n - k) + 1))
    return min(1.0, 2.0 * tail / 2 ** n)


def verdict_of(lo, hi):
    if lo > 0:
        return "worsening"
    if hi < 0:
        return "improving"
    return "no clear trend"


# ---- pipeline steps ----------------------------------------------------------
def load_and_filter(csv_path):
    snap = pd.read_csv(csv_path, parse_dates=["date"])
    data = {p: g.sort_values("date").reset_index(drop=True)
            for p, g in snap.groupby("project")}

    def keep(df):
        last = df.iloc[-1]
        span = (df["date"].max() - df["date"].min()).days
        return (last["ncloc_excl_html_css"] >= MIN_PROJECT_LINES
                and last["html_css_pct"] <= MAX_HTML_CSS_PCT
                and span >= MIN_ACTIVITY_DAYS)

    before = len(data)
    data = {p: d for p, d in data.items() if keep(d)}
    return snap, data, before


def corpus_table(data):
    """tab:corpus-context: span/snap counts over all snapshots; sizes over
    first/last valid (ncloc > 0) snapshot, per project."""
    rows = []
    for p, d in data.items():
        s = d[d["ncloc"] > 0]
        rows.append({
            "project": p,
            "span_days": (d["date"].max() - d["date"].min()).days,
            "snapshots": len(d),
            "first_kloc": s["ncloc"].iloc[0] / 1000,
            "last_kloc": s["ncloc"].iloc[-1] / 1000,
            "growth_x": s["ncloc"].iloc[-1] / s["ncloc"].iloc[0],
        })
    per_proj = pd.DataFrame(rows).set_index("project")

    def q5(s):
        s = s.dropna()
        return [s.min(), s.quantile(.25), s.median(), s.quantile(.75), s.max()]

    ctx = pd.DataFrame({
        "Observation span (days)": q5(per_proj["span_days"]),
        "Snapshots per project": q5(per_proj["snapshots"]),
        "Size at first observation (k lines)": q5(per_proj["first_kloc"]),
        "Size at last observation (k lines)": q5(per_proj["last_kloc"]),
        "Code growth during observation (x)": q5(per_proj["growth_x"]),
    }, index=["Min", "p25", "Median", "p75", "Max"]).T
    return per_proj, ctx


def slope_records(data):
    """Accumulation arm: per project x metric Theil-Sen slope of the per-kLoC
    rate vs log2(cumulative lines added). Gates: >=MIN_SNAPSHOTS snapshots,
    >=MIN_SPAN_DAYS days, log2 range >= MIN_LOG2_RANGE (counter at least
    doubles)."""
    recs = []
    for p, d in data.items():
        df = d.copy()
        df["log2_added"] = np.log2(df["git_churn_lines_added"].clip(lower=1))
        for col, label, per_kloc in METRIC_SPECS:
            if col not in df.columns:
                continue  # e.g. code_smells_corrected on a pre-clippy CSV
            sub = df.dropna(subset=[col])
            sub = sub[sub["ncloc"] > 0]
            if sub.empty:
                continue
            y = (sub[col] / sub["ncloc"] * 1000) if per_kloc else sub[col]
            x = sub["log2_added"]
            ok = ~(x.isna() | y.isna())
            x, y, sub = x[ok], y[ok], sub[ok]
            if (x.max() - x.min()) < MIN_LOG2_RANGE:
                continue
            span = (sub["date"].max() - sub["date"].min()).days
            if len(x) < MIN_SNAPSHOTS or span < MIN_SPAN_DAYS:
                continue
            slope = theil_sen_slope(x.to_numpy(), y.to_numpy())
            if np.isnan(slope):
                continue
            recs.append({"project": p, "metric": label, "slope": slope,
                         "n": len(x), "span_d": span,
                         "x_range": float(x.max() - x.min())})
    return pd.DataFrame(recs)


def quality_slopes_table(records):
    """tab:quality-slopes: median slope across projects, exact CI, % worse,
    sign-test p, verdict per the pre-committed rule."""
    rows = []
    for col, label, _ in METRIC_SPECS:
        g = records[records["metric"] == label]
        slopes = g["slope"].to_numpy()
        med = float(np.median(slopes))
        lo, hi = median_slope_ci(slopes)
        rows.append({
            "Quality metric": label,
            "n projects": len(g),
            "Median slope": med,
            "CI lo": lo, "CI hi": hi,
            "% worse": 100.0 * (g["slope"] > 0).mean(),
            "sign p": sign_test_p(slopes),
            "Trend": verdict_of(lo, hi),
        })
    return pd.DataFrame(rows)


def quality_levels_table(data):
    """Levels companion to tab:quality-slopes (levels-vs-slopes.md section 2):
    per metric, across ALL corpus projects (no slope gates -- two endpoint
    levels need no runway), the median level at first/last observation and the
    median last/first ratio. Levels use the same per-kLoC normalization as the
    slope arm (duplication stays a %); endpoints are the median of the
    first/last ENDPOINT_SNAPS valid snapshots per project, as in
    growth_accounting(). code_smells_corrected inherits the clippy merge:
    corrected on OK days, passthrough for non-rust, masked days drop out."""
    def endpoint_level(y, which, n=ENDPOINT_SNAPS):
        sub = y.tail(n) if which == "last" else y.head(n)
        return float(sub.median()) if len(sub) else np.nan

    rows = []
    for col, label, per_kloc in METRIC_SPECS:
        firsts, lasts = [], []
        for p, d in data.items():
            sub = d.dropna(subset=[col])
            sub = sub[sub["ncloc"] > 0]
            if sub.empty:
                continue
            y = (sub[col] / sub["ncloc"] * 1000) if per_kloc else sub[col]
            y = y.dropna()
            if y.empty:
                continue
            firsts.append(endpoint_level(y, "first"))
            lasts.append(endpoint_level(y, "last"))
        f = pd.Series(firsts); l = pd.Series(lasts)
        ok = f.notna() & l.notna()
        f, l = f[ok], l[ok]
        ratio = (l / f).replace([np.inf, -np.inf], np.nan).dropna()
        rows.append({
            "Quality metric": label,
            "n projects": len(f),
            "Level first (median)": f.median(),
            "Level last (median)": l.median(),
            "last/first (median)": ratio.median(),
            "% worsened": 100.0 * (l > f).mean() if len(f) else np.nan,
        })
    return pd.DataFrame(rows)


def growth_accounting(data):
    """growth-16: per-project paired last/first *valid* (>0) ratios for the 9
    figure quantities, plus the 3-snapshot-median endpoint indicator table."""
    snap55 = pd.concat(data.values())
    ratios, levels, rows = {}, {}, []
    for col, label, block in FIG_QUANTITIES:
        valid = snap55[snap55[col] > 0]
        f = valid.groupby("project")[col].first()
        l = valid.groupby("project")[col].last()
        r = (l / f).dropna()
        ratios[label] = r
        levels[label] = (f.median(), l.median())
        rows.append({"block": block, "indicator": label,
                     "level first (median)": f.median(), "level last (median)": l.median(),
                     "x median": r.median(), "x p25": r.quantile(.25), "x p75": r.quantile(.75),
                     "% rose": 100 * (r > 1).mean(), "n": len(r)})
    ratio_table = pd.DataFrame(rows)

    def endpoint(df, col, which, positive=True, n=ENDPOINT_SNAPS):
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        if positive:
            s = s[s > 0]
        sub = s.tail(n) if which == "last" else s.head(n)
        return float(sub.median()) if len(sub) else np.nan

    ind = pd.DataFrame({
        p: {f"{c}_{w}": endpoint(d, c, w, positive=pos)
            for c, pos in BASE_COLS.items() for w in ("first", "last")}
        for p, d in data.items()}).T
    ind.index.name = "project"

    indicators = []
    for c in BASE_COLS:
        f, l = ind[f"{c}_first"], ind[f"{c}_last"]
        ok = f.notna() & l.notna() & (f > 0) & (l > 0)
        f, l = f[ok], l[ok]
        indicators.append({"indicator": c, "first (median)": f.median(),
                           "last (median)": l.median(),
                           "% rose": 100 * (l > f).mean() if len(f) else np.nan, "n": len(f)})
    indicator_table = pd.DataFrame(indicators).set_index("indicator")

    # extremes at the last snapshot, for the prose
    last_snap = pd.concat([d.iloc[[-1]] for d in data.values()])
    extremes = {"max_file_size": last_snap["max_file_size"].max(),
                "max_function_size": last_snap["max_function_size"].max()}
    return ratio_table, ind, indicator_table, ratios, levels, extremes


def plot_growth_accounting(ratios, levels, out_pdf, out_png):
    LEVEL_FMT = {
        "NCLOC": lambda v: f"{v/1000:.1f}k lines", "Files": lambda v: f"{v:,.0f}",
        "Functions": lambda v: f"{v:,.0f}", "Median file size": lambda v: f"{v:,.0f} LOC",
        "Median function size": lambda v: f"{v:.0f} LOC", "Max file size": lambda v: f"{v:,.0f} LOC",
        "Max function size": lambda v: f"{v:,.0f} LOC",
        "Code in files >1k lines (%)": lambda v: f"{v:.0f}%",
        "Code in functions >100 lines (%)": lambda v: f"{v:.0f}%",
    }
    fig, axes = plt.subplots(3, 1, figsize=(8, 6.0), sharex=True,
                             gridspec_kw={"height_ratios": [3, 2, 4]})
    rng = np.random.default_rng(0)
    for ax, block in zip(axes, ["scale", "typical", "outlier"]):
        rows_b = list(reversed([(c, l) for c, l, b in FIG_QUANTITIES if b == block]))
        labels = []
        for y, (col, label) in enumerate(rows_b):
            r = ratios[label]
            yj = y + rng.uniform(-0.14, 0.14, len(r))
            ax.scatter(r.clip(upper=X_CAP), yj, s=9, alpha=.30, color="#4C72B0",
                       edgecolors="none", zorder=2)
            ax.hlines(y, r.quantile(.25), r.quantile(.75), color="0.35", linewidth=2.2, zorder=3)
            ax.plot([r.median()], [y], marker="D", color="#C44E52", markersize=6, zorder=4)
            fv, lv = levels[label]
            labels.append(f"{label}\n{LEVEL_FMT[label](fv)} -> {LEVEL_FMT[label](lv)}")
        ax.axvline(1, color="0.4", linewidth=0.8, linestyle="--", zorder=1)
        ax.set_yticks(range(len(rows_b)))
        ax.set_yticklabels(labels, fontsize=9, linespacing=1.5)
        ax.set_ylim(-0.7, len(rows_b) - 0.3)
        ax.set_title(BLOCK_LABELS[block], loc="left", fontsize=10, fontweight="bold",
                     color="0.25", pad=6)
        ax.grid(axis="x", alpha=.25)
        ax.spines["left"].set_visible(False)
        ax.tick_params(axis="y", length=0)
    axes[-1].set_xscale("log")
    axes[-1].set_xlim(1 / 3.2, X_CAP * 1.35)
    ticks = [0.5, 1, 2, 5, 10, 30]
    axes[-1].set_xticks(ticks)
    axes[-1].set_xticklabels([f"{t:g}x" for t in ticks])
    axes[-1].set_xlabel("Change during observation, last / first valid observation (log scale)")
    fig.tight_layout()
    fig.savefig(out_pdf, bbox_inches="tight")
    fig.savefig(out_png, dpi=150, bbox_inches="tight")
    plt.close(fig)


def tex_table(df, floatfmt="{:.2f}"):
    cols = list(df.columns)
    lines = [r"\begin{tabular}{@{}l" + "r" * (len(cols) - 1) + r"@{}}", r"\hline"]
    lines.append(" & ".join(str(c) for c in cols) + r" \\")
    lines.append(r"\hline")
    for idx, row in df.iterrows():
        cells = [str(idx)]
        for c in cols[1:]:
            v = row[c]
            cells.append(floatfmt.format(v) if isinstance(v, (int, float, np.floating)) else str(v))
        lines.append(" & ".join(cells) + r" \\")
    lines.append(r"\hline")
    lines.append(r"\end{tabular}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True, help="path to metrics_snapshots.csv")
    ap.add_argument("--outdir", default="out")
    args = ap.parse_args()
    out = Path(args.outdir)
    (out / "figures").mkdir(parents=True, exist_ok=True)

    summary = []
    def log(msg=""):
        print(msg)
        summary.append(msg)

    snap, data, before = load_and_filter(args.csv)
    n_snaps = sum(len(d) for d in data.values())
    log(f"input {args.csv}: {len(snap)} rows, {snap['project'].nunique()} projects, {len(snap.columns)} cols")
    if "code_smells_corrected" in snap.columns:
        cc = snap["code_smells_corrected"]
        log(f"clippy correction: code_smells_corrected non-null on {cc.notna().sum()} "
            f"of {len(snap)} snapshots; masked days drop out of the smells arm")
        for c in ("bugs_corrected", "sqale_debt_corrected"):
            if c in snap.columns:
                log(f"clippy correction: {c} non-null on "
                    f"{snap[c].notna().sum()} of {len(snap)} snapshots "
                    f"(same OK/N/A/masked semantics; not in METRIC_SPECS)")
    else:
        log("WARNING: code_smells_corrected missing -- CSV predates the clippy "
            "merge; smells arm will be empty")
    log(f"corpus filter: kept {len(data)} of {before} projects ({n_snaps} snapshots)  [paper: 55 projects, 2301 snapshots]")
    pd.Series(sorted(data), name="project").to_csv(out / "corpus_projects.csv", index=False)

    # 1. corpus-context table
    per_proj, ctx = corpus_table(data)
    per_proj.to_csv(out / "corpus_per_project.csv")
    ctx.to_csv(out / "table_corpus_context.csv")
    (out / "table_corpus_context.tex").write_text(tex_table(ctx) + "\n")
    log("\n[table_corpus_context] (paper: span 50/76/96/133/219, snaps 7/25/40/57/92, last k 11/29/91/183/854, growth 1.0/2.8/7.3/23/2038)")
    log(ctx.round(2).to_string())

    # 2. quality slopes
    records = slope_records(data)
    records.to_csv(out / "slope_records.csv", index=False)
    qt = quality_slopes_table(records)
    qt.to_csv(out / "table_quality_slopes.csv", index=False)
    (out / "table_quality_slopes.tex").write_text(tex_table(qt.set_index("Quality metric")) + "\n")
    log("\n[table_quality_slopes] (paper: debt -1.25 [-2.32,0] 34%, smells -0.21 [-0.57,-0.04] 28%, cognitive -3.22 [-4.96,0] 34%, dup +0.15 [0,+0.63] 60%, n=47)")
    log(qt.round(3).to_string(index=False))

    # 2b. quality levels (endpoint densities, no slope gates)
    ql = quality_levels_table(data)
    ql.to_csv(out / "table_quality_levels.csv", index=False)
    (out / "table_quality_levels.tex").write_text(tex_table(ql.set_index("Quality metric")) + "\n")
    log("[table_quality_levels] endpoint densities per kLoC (duplication as %), corpus filter only, no slope gates")
    log(ql.round(3).to_string(index=False))

    # 3. growth accounting
    ratio_table, ind, indicator_table, ratios, levels, extremes = growth_accounting(data)
    ratio_table.to_csv(out / "growth_accounting_ratios.csv", index=False)
    ind.to_csv(out / "growth_indicators_per_project.csv")
    indicator_table.to_csv(out / "growth_indicator_table.csv")
    plot_growth_accounting(ratios, levels, out / "figures/growth_accounting.pdf",
                           out / "figures/growth_accounting.png")
    log("\n[growth_accounting_ratios] (paper: NCLOC x7.3 median, files x6.4, functions x6.1; doubling ~33 days)")
    log(ratio_table.round(2).to_string(index=False))
    log(f"\nextremes: largest file {extremes['max_file_size']:,.0f} LOC, "
        f"largest function {extremes['max_function_size']:,.0f} lines "
        f"(paper: 129,000 / 27,700)")
    med_span = per_proj["span_days"].median()
    med_growth = per_proj["growth_x"].median()
    log(f"median span {med_span:.0f} d, median growth x{med_growth:.1f} -> "
        f"doubling every {med_span / math.log2(med_growth):.0f} days (paper: 33)")

    (out / "summary.txt").write_text("\n".join(summary) + "\n")
    log(f"\noutputs written to {out}/")


if __name__ == "__main__":
    main()
