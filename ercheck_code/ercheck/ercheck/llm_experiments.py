"""Run the M3 (LLM) variants and the combined methods on one balanced subset
and write the comparison table for the paper.

    python -m ercheck llm-experiments --cases dataset/cases --out dataset/llm --per-source 10 --estimate
    python -m ercheck llm-experiments --cases dataset/cases --out dataset/llm --per-source 10

--estimate makes no API calls: it builds every prompt, counts tokens (about 4
characters per token) and prints the expected cost from ERCHECK_PRICE_IN / _OUT.
Without --estimate it calls the model set in ERCHECK_LLM_PROVIDER / _MODEL.
Answers are cached, so a rerun (or adding a variant) only pays for new prompts.
"""
from __future__ import annotations

import csv
import os
from collections import defaultdict

from .evaluate import evaluate
from .model import diagram_files
from .validators.base import run_validator
from .validators.llm import CombinedValidator, LLMValidator
from .validators.rules import RuleValidator

# name -> settings that differ from the base variant (PlantUML diagram, 30 rows, prompt v2)
VARIANTS = {
    "base": {},
    "prompt_v1": {"prompt": "v1"},
    "text_format": {"fmt": "text"},
    "rows10": {"rows": 10},
    "rows100": {"rows": 100},
}
COMBINED = ["missing", "new-objects"]


def subset_ids(cases_dir: str, per_source: int) -> list[str]:
    by_src = defaultdict(list)
    for f in diagram_files(cases_dir):
        cid = os.path.basename(f)[: -len(".puml")]
        by_src[cid.split("__")[0]].append(cid)
    return sorted(c for ids in by_src.values() for c in sorted(ids)[:per_source])


def run(cases_dir: str, out_dir: str, per_source: int = 10, variants: list[str] | None = None,
        estimate: bool = False, combined: bool = True) -> str:
    ids = subset_ids(cases_dir, per_source)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "subset_ids.txt"), "w") as f:
        f.write("\n".join(ids) + "\n")
    names = variants or list(VARIANTS)
    cache = os.path.join(out_dir, "cache")
    dirs = []
    m1_dir = os.path.join(out_dir, "M1-rules")
    run_validator(RuleValidator(), cases_dir, m1_dir, ids=set(ids))
    dirs.append(m1_dir)
    est_rows = []
    for name in names:
        kw = dict(VARIANTS[name], cache=cache, tag=name)
        if estimate:
            kw["provider"] = "dry-run"
        v = LLMValidator(**kw)
        d = os.path.join(out_dir, f"m3_{name}")
        run_validator(v, cases_dir, d, ids=set(ids))
        dirs.append(d)
        if estimate:
            est_rows.append((name, d))
    if combined and not estimate:
        for strat in COMBINED:
            v = CombinedValidator(strategy=strat, llm_kw={"cache": cache, "tag": "base"})
            d = os.path.join(out_dir, f"combined_{strat}")
            run_validator(v, cases_dir, d, ids=set(ids))
            dirs.append(d)
    if estimate:
        return _estimate(est_rows, len(ids), cases_dir, out_dir)
    res = evaluate(cases_dir, dirs, os.path.join(out_dir, "results"), ids=set(ids))["results"]
    return _table(res, len(ids), out_dir)


def _estimate(rows, n_subset, cases_dir, out_dir):
    import json
    p_in = float(os.environ.get("ERCHECK_PRICE_IN", "0"))
    p_out = float(os.environ.get("ERCHECK_PRICE_OUT", "0"))
    n_all = len(diagram_files(cases_dir))
    lines = ["| Variant | Input tokens per diagram | Subset input tokens | All-cases input tokens | "
             "Est. cost subset (USD) | Est. cost all cases (USD) |", "|---|---|---|---|---|---|"]
    for name, d in rows:
        toks = [json.load(open(os.path.join(d, f))).get("tokens_in", 0) for f in os.listdir(d)]
        per = sum(toks) / max(1, len(toks))
        out_tok = 400  # typical JSON answer length (assumption)
        c_sub = n_subset * (per * p_in + out_tok * p_out) / 1e6
        c_all = n_all * (per * p_in + out_tok * p_out) / 1e6
        lines.append(f"| {name} | {per:,.0f} | {per * n_subset:,.0f} | {per * n_all:,.0f} | "
                     f"{c_sub:.2f} | {c_all:.2f} |")
    note = ("" if p_in else "\nSet ERCHECK_PRICE_IN and ERCHECK_PRICE_OUT (USD per million tokens) "
            "to get cost figures.\n")
    text = "## Estimated LLM usage (no API calls made)\n\n" + "\n".join(lines) + "\n" + note
    with open(os.path.join(out_dir, "estimate.md"), "w") as f:
        f.write(text)
    return text


def _table(res, n, out_dir):
    head = ("| Method / variant | Finding P | Finding R | Finding F1 | Missing-rel. F1 | False-alarm rate "
            "| Hallucinated findings dropped | Input tokens | Cost (USD) | Cost per diagram |")
    lines = [f"## LLM variants and combined methods ({n} cases, same subset)", "", head,
             "|---|---|---|---|---|---|---|---|---|---|"]
    rows = []
    for m, r in res.items():
        row = {"method": m, "precision": r["finding"]["precision"], "recall": r["finding"]["recall"],
               "f1": r["finding"]["f1"], "missing_f1": r["per_type"]["MISSING_RELATIONSHIP"]["f1"],
               "false_alarm_rate": r["diagram"]["false_alarm_rate"],
               "dropped": r["llm"]["hallucinated_findings_dropped"], "tokens_in": r["llm"]["tokens_in"],
               "cost": r["cost_usd_total"], "cost_per_diagram": r["cost_usd_per_diagram"]}
        rows.append(row)
        lines.append(f"| {m} | {row['precision']:.3f} | {row['recall']:.3f} | {row['f1']:.3f} | "
                     f"{row['missing_f1']:.3f} | {row['false_alarm_rate']:.3f} | {row['dropped']} | "
                     f"{row['tokens_in']:,} | {row['cost']:.2f} | {row['cost_per_diagram']:.4f} |")
    with open(os.path.join(out_dir, "llm_variants.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    text = "\n".join(lines) + "\n"
    with open(os.path.join(out_dir, "llm_variants.md"), "w") as f:
        f.write(text)
    return text
