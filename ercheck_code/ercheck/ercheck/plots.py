"""Paper / poster figures from evaluate and sweep outputs (static PNG, print-ready).

Colors: validated categorical palette, fixed slot per method (never cycled),
values written on the marks so identity never relies on color alone.
"""
from __future__ import annotations

import csv
import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from .model import ERROR_TYPES  # noqa: E402

SLOTS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300"]
INK, INK2, GRID = "#1f1f1e", "#5f5e5a", "#e6e5e0"
SHORT = {"CARDINALITY_TOO_STRICT": "Cardinality too strict",
         "CARDINALITY_REVERSED": "Cardinality reversed",
         "PARTICIPATION_TOO_STRICT": "Participation too strict",
         "INVALID_PRIMARY_KEY": "Invalid primary key",
         "MISSING_RELATIONSHIP": "Missing relationship",
         "WRONG_REFERENCE": "Wrong reference"}


def _style():
    plt.rcParams.update({
        "font.family": "serif", "font.serif": ["Times New Roman", "DejaVu Serif"],
        "font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": INK2,
        "xtick.color": INK2, "ytick.color": INK2, "axes.titlecolor": INK,
        "axes.titlesize": 10, "axes.spines.top": False, "axes.spines.right": False,
        "figure.dpi": 200, "savefig.bbox": "tight", "legend.frameon": False,
    })


def per_type_f1(metrics: dict, path: str):
    _style()
    R = metrics["results"]
    methods = list(R)
    n = len(methods)
    fig, ax = plt.subplots(figsize=(6.5, 0.55 * len(ERROR_TYPES) * max(1, n) ** 0.6 + 0.8))
    h = 0.8 / n
    for j, m in enumerate(methods):
        ys = [i + (j - (n - 1) / 2) * h for i in range(len(ERROR_TYPES))]
        vals = [R[m]["per_type"][t]["f1"] for t in ERROR_TYPES]
        ax.barh(ys, vals, height=h - 0.04, color=SLOTS[j % len(SLOTS)], label=m,
                edgecolor="white", linewidth=1)
        for y, v in zip(ys, vals):
            ax.text(v + 0.01, y, f"{v:.2f}", va="center", fontsize=7, color=INK2)
    ax.set_yticks(range(len(ERROR_TYPES)), [SHORT[t] for t in ERROR_TYPES])
    ax.invert_yaxis()
    ax.set_xlim(0, 1.1)
    ax.set_xlabel("F1 score (type and location must both match)")
    ax.xaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    ax.set_title("Detection F1 by error type", loc="left")
    if n > 1:
        ax.legend(loc="lower right", fontsize=8)
    fig.savefig(path)
    plt.close(fig)


def confusion(metrics: dict, method: str, path: str):
    _style()
    conf = metrics["confusion"][method]
    rows = [t for t in ERROR_TYPES if t in conf] + (["NONE"] if "NONE" in conf else [])
    cols = ERROR_TYPES + ["MISSED"]
    M = [[conf.get(r, {}).get(c, 0) for c in cols] for r in rows]
    fig, ax = plt.subplots(figsize=(6.5, 0.42 * len(rows) + 1.6))
    vmax = max(max(r) for r in M) or 1
    ax.imshow(M, cmap=matplotlib.colors.LinearSegmentedColormap.from_list(
        "b", ["#ffffff", "#cde2fb", "#3987e5", "#104281"]), vmin=0, vmax=vmax, aspect="auto")
    for i, r in enumerate(M):
        for j, v in enumerate(r):
            if v:
                ax.text(j, i, str(v), ha="center", va="center", fontsize=8,
                        color="white" if v > vmax * 0.55 else INK)
    lab = {**SHORT, "MISSED": "Missed", "NONE": "No error (false alarm)"}
    ax.set_xticks(range(len(cols)), [lab[c] for c in cols], rotation=30, ha="right")
    ax.set_yticks(range(len(rows)), [lab[r] for r in rows])
    ax.set_xlabel("Predicted (same relationship / entity)")
    ax.set_ylabel("Injected error")
    ax.set_title(f"{method}: what each injected error was reported as", loc="left")
    for s in ax.spines.values():
        s.set_visible(False)
    fig.savefig(path)
    plt.close(fig)


def sweep(csv_paths: list[str], path: str):
    _style()
    fig, axes = plt.subplots(1, 2, figsize=(6.8, 2.6), sharex=True)
    series = []
    for p in csv_paths:
        with open(p) as f:
            rows = list(csv.DictReader(f))
        series.append(rows)
    allx = sorted({int(r["sample_rows"]) for rows in series for r in rows if r["sample_rows"] != "full"})
    full_x = (allx[-1] * 4) if allx else 1
    for j, rows in enumerate(series):
        xs = [full_x if r["sample_rows"] == "full" else int(r["sample_rows"]) for r in rows]
        color = SLOTS[j % len(SLOTS)]
        name = rows[0]["method"]
        for ax, key in zip(axes, ("finding_f1", "false_alarm_rate")):
            ys = [float(r[key]) for r in rows]
            ax.plot(xs, ys, color=color, linewidth=2, marker="o", markersize=4.5,
                    markeredgecolor="white", markeredgewidth=1, label=name)
            if len(csv_paths) > 1:
                ax.annotate(name, (xs[-1], ys[-1]), xytext=(4, 0), textcoords="offset points",
                            fontsize=7, color=INK2, va="center")
    for ax, t in zip(axes, ("Finding F1 (higher is better)", "False-alarm rate on clean diagrams")):
        ax.set_xscale("log")
        ax.set_ylim(-0.03, 1.05)
        ax.set_title(t, loc="left", fontsize=9)
        ax.yaxis.grid(True, color=GRID, linewidth=0.6)
        ax.set_axisbelow(True)
        ticks = allx + [full_x]
        ax.set_xticks(ticks, [str(x) for x in allx] + ["all"])
        ax.minorticks_off()
        ax.set_xlabel("Rows sampled per table")
    if len(series) > 1:
        axes[0].legend(fontsize=7, loc="upper left")
    fig.savefig(path)
    plt.close(fig)


def runtime(metrics: dict, path: str):
    _style()
    R = metrics["results"]
    ms = list(R)
    vals = [R[m]["runtime_sec"]["mean"] * 1000 for m in ms]
    fig, ax = plt.subplots(figsize=(4.5, 0.45 * len(ms) + 0.9))
    ax.barh(range(len(ms)), vals, color=[SLOTS[i % len(SLOTS)] for i in range(len(ms))],
            height=0.6, edgecolor="white")
    for i, v in enumerate(vals):
        ax.text(v * 1.05, i, f"{v:.1f} ms", va="center", fontsize=8, color=INK2)
    ax.set_yticks(range(len(ms)), ms)
    ax.invert_yaxis()
    ax.set_xscale("log")
    ax.set_xlabel("Mean time per diagram (ms, log scale)")
    ax.set_title("Runtime per diagram", loc="left")
    ax.xaxis.grid(True, color=GRID, linewidth=0.6)
    ax.set_axisbelow(True)
    fig.savefig(path)
    plt.close(fig)


def make_all(metrics_path: str | None, sweep_csvs: list[str], out_dir: str) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    out = []
    if metrics_path:
        with open(metrics_path) as f:
            m = json.load(f)
        p = os.path.join(out_dir, "fig_f1_by_type.png")
        per_type_f1(m, p)
        out.append(p)
        for meth in m["confusion"]:
            p = os.path.join(out_dir, f"fig_confusion_{meth}.png")
            confusion(m, meth, p)
            out.append(p)
        p = os.path.join(out_dir, "fig_runtime.png")
        runtime(m, p)
        out.append(p)
    if sweep_csvs:
        p = os.path.join(out_dir, "fig_sample_size.png")
        sweep(sweep_csvs, p)
        out.append(p)
    return out
