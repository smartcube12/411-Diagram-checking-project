"""Score methods' reports against the answer keys.

A finding counts as correct only if its error type and its target both match a
label. Also reports diagram-level accuracy, the false-alarm rate on correct
diagrams, how many errors the suggested fixes restore, and runtime/cost.
"""
from __future__ import annotations

import csv
import glob
import json
import os
import statistics
from collections import Counter, defaultdict

from .model import ERROR_TYPES, apply_fixes, load_diagram, load_json, relationship, entity, target_object


def _prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


def _canon(d):
    ents = sorted((e["name"], tuple(e["primary_key"])) for e in d["entities"])
    rels = sorted((r["table"], tuple(tuple(x["via"]) for x in r["ends"]),
                   tuple((x["entity"], x["min"], x["max"], tuple(x["ref"])) for x in r["ends"]))
                  for r in d["relationships"])
    return ents, rels


def restored(err: dict, repaired: dict, clean: dict) -> bool:
    t, tgt = err["type"], err["target"]
    try:
        if t in ("CARDINALITY_TOO_STRICT", "PARTICIPATION_TOO_STRICT"):
            _, rid, endk = tgt.split(":")
            i = int(endk[3:])
            key = "max" if t == "CARDINALITY_TOO_STRICT" else "min"
            return relationship(repaired, rid)["ends"][i][key] == relationship(clean, rid)["ends"][i][key]
        if t == "CARDINALITY_REVERSED":
            rid = tgt.split(":")[1]
            return [e["max"] for e in relationship(repaired, rid)["ends"]] == \
                   [e["max"] for e in relationship(clean, rid)["ends"]]
        if t == "WRONG_REFERENCE":
            rid = tgt.split(":")[1]
            a, b = relationship(repaired, rid)["ends"][1], relationship(clean, rid)["ends"][1]
            return a["entity"] == b["entity"] and a["ref"] == b["ref"]
        if t == "INVALID_PRIMARY_KEY":
            name = tgt.split(":", 1)[1]
            return entity(repaired, name)["primary_key"] == entity(clean, name)["primary_key"]
        if t == "MISSING_RELATIONSHIP":
            orig = err["original"]["relationship"]
            for r in repaired["relationships"]:
                if (r["table"] == orig["table"] and r["ends"][1]["via"] == orig["ends"][1]["via"]
                        and r["ends"][1]["entity"] == orig["ends"][1]["entity"]):
                    return True
            return False
    except (TypeError, KeyError, IndexError, ValueError, AttributeError):
        return False
    return False


def evaluate(cases_dir: str, report_dirs: list[str], out_dir: str | None = None,
             ids: set | None = None) -> dict:
    """ids: score only these diagram ids (e.g. the subset an expensive method was run on)."""
    labels = {}
    for f in sorted(glob.glob(os.path.join(cases_dir, "*.label.json"))):
        lab = load_json(f)
        if ids is None or lab["diagram_id"] in ids:
            labels[lab["diagram_id"]] = (lab, f)
    clean_cache = {}
    results, per_case_rows, confusions = {}, [], {}

    for rdir in report_dirs:
        method = None
        c = Counter()
        tp_t, fp_t, fn_t = Counter(), Counter(), Counter()
        conf = defaultdict(Counter)
        runtimes, costs = [], []
        llm = Counter()
        fixed_ok = fixed_total = exact_ok = exact_total = loc_hit = 0
        missing_reports = 0
        for did, (lab, lpath) in labels.items():
            rpath = os.path.join(rdir, f"{did}.report.json")
            if not os.path.exists(rpath):
                missing_reports += 1
                continue
            rep = load_json(rpath)
            method = method or rep.get("method", os.path.basename(rdir.rstrip("/")))
            runtimes.append(rep.get("runtime_sec", 0.0))
            costs.append(rep.get("cost_usd", 0.0) or 0.0)
            for k in ("tokens_in", "tokens_out", "dropped"):
                llm[k] += rep.get(k, 0) or 0
            gold = {(e["type"], e["target"]) for e in lab["errors"]}
            pred = {(f["type"], f["target"]) for f in rep["findings"]}
            tp, fp, fn = gold & pred, pred - gold, gold - pred
            for t, _ in tp:
                tp_t[t] += 1
            for t, _ in fp:
                fp_t[t] += 1
            for t, _ in fn:
                fn_t[t] += 1
            pred_objs = defaultdict(list)
            for t, tg in pred:
                pred_objs[target_object(tg)].append(t)
            gold_objs = {target_object(tg) for _, tg in gold}
            for t, tg in gold:
                obj = target_object(tg)
                if obj in pred_objs:
                    loc_hit += 1
                    conf[t][t if t in pred_objs[obj] else sorted(pred_objs[obj])[0]] += 1
                else:
                    conf[t]["MISSED"] += 1
            for obj, ts in pred_objs.items():
                if obj not in gold_objs:
                    for t in ts:
                        conf["NONE"][t] += 1
            # diagram level
            truth, said = bool(gold), bool(pred)
            c["tp" if truth and said else "fp" if said else "fn" if truth else "tn"] += 1
            # repair
            if lab["errors"]:
                cp = os.path.normpath(os.path.join(os.path.dirname(lpath), lab["clean_diagram"]))
                if cp not in clean_cache:
                    clean_cache[cp] = load_diagram(cp)
                clean = clean_cache[cp]
                diag = load_diagram(os.path.join(cases_dir, f"{did}.puml"))
                repaired = apply_fixes(diag, rep)
                for e in lab["errors"]:
                    fixed_total += 1
                    fixed_ok += restored(e, repaired, clean)
                exact_total += 1
                exact_ok += _canon(repaired) == _canon(clean)
            per_case_rows.append({"method": method, "id": did, "source": lab["source"],
                                  "n_errors": len(gold), "tp": len(tp), "fp": len(fp),
                                  "fn": len(fn), "runtime_sec": rep.get("runtime_sec", 0.0)})
        TP, FP, FN = sum(tp_t.values()), sum(fp_t.values()), sum(fn_t.values())
        p, r, f = _prf(TP, FP, FN)
        dp, dr, df = _prf(c["tp"], c["fp"], c["fn"])
        n = sum(c.values())
        per_type = {}
        for t in ERROR_TYPES:
            tp_, fp_, fn_ = tp_t[t], fp_t[t], fn_t[t]
            pp, rr, ff = _prf(tp_, fp_, fn_)
            per_type[t] = {"tp": tp_, "fp": fp_, "fn": fn_, "support": tp_ + fn_,
                           "precision": pp, "recall": rr, "f1": ff}
        method = method or os.path.basename(rdir.rstrip("/"))
        results[method] = {
            "reports_dir": rdir,
            "n_diagrams": n,
            "missing_reports": missing_reports,
            "finding": {"tp": TP, "fp": FP, "fn": FN, "precision": p, "recall": r, "f1": f},
            "localization_recall": loc_hit / (TP + FN) if TP + FN else 0.0,
            "diagram": {**dict(c), "accuracy": (c["tp"] + c["tn"]) / n if n else 0.0,
                        "precision": dp, "recall": dr, "f1": df,
                        "false_alarm_rate": c["fp"] / (c["fp"] + c["tn"]) if c["fp"] + c["tn"] else 0.0},
            "repair": {"errors_restored": fixed_ok, "errors_total": fixed_total,
                       "restore_rate": fixed_ok / fixed_total if fixed_total else 0.0,
                       "exact_repair_rate": exact_ok / exact_total if exact_total else 0.0},
            "runtime_sec": {"mean": statistics.mean(runtimes) if runtimes else 0.0,
                            "median": statistics.median(runtimes) if runtimes else 0.0,
                            "total": sum(runtimes)},
            "cost_usd_total": sum(costs),
            "cost_usd_per_diagram": (sum(costs) / len(costs)) if costs else 0.0,
            "llm": {"tokens_in": llm["tokens_in"], "tokens_out": llm["tokens_out"],
                    "hallucinated_findings_dropped": llm["dropped"]},
            "per_type": per_type,
        }
        confusions[method] = {k: dict(v) for k, v in conf.items()}

    out = {"results": results, "confusion": confusions}
    if out_dir:
        write_outputs(out, per_case_rows, out_dir)
    return out


def write_outputs(out, per_case_rows, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "metrics.json"), "w") as f:
        json.dump(out, f, indent=2)
    with open(os.path.join(out_dir, "per_case.csv"), "w", newline="") as f:
        if per_case_rows:
            w = csv.DictWriter(f, fieldnames=list(per_case_rows[0]))
            w.writeheader()
            w.writerows(per_case_rows)
    with open(os.path.join(out_dir, "per_type.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["method", "error_type", "support", "tp", "fp", "fn", "precision", "recall", "f1"])
        for m, res in out["results"].items():
            for t, v in res["per_type"].items():
                w.writerow([m, t, v["support"], v["tp"], v["fp"], v["fn"],
                            f"{v['precision']:.3f}", f"{v['recall']:.3f}", f"{v['f1']:.3f}"])
    with open(os.path.join(out_dir, "summary.md"), "w") as f:
        f.write(summary_markdown(out))


def summary_markdown(out) -> str:
    R = out["results"]
    lines = ["## Overall comparison", "",
             "| Method | Diagram acc. | Diagram F1 | False-alarm rate | Finding P | Finding R | Finding F1 "
             "| Errors restored | Exact repair | Mean time (s) |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for m, r in R.items():
        lines.append(
            f"| {m} | {r['diagram']['accuracy']:.3f} | {r['diagram']['f1']:.3f} | "
            f"{r['diagram']['false_alarm_rate']:.3f} | {r['finding']['precision']:.3f} | "
            f"{r['finding']['recall']:.3f} | {r['finding']['f1']:.3f} | "
            f"{r['repair']['restore_rate']:.3f} | {r['repair']['exact_repair_rate']:.3f} | "
            f"{r['runtime_sec']['mean']:.4f} |")
    lines += ["", "## F1 by error type", "",
              "| Error type | Support | " + " | ".join(R) + " |",
              "|---|---|" + "---|" * len(R)]
    for t in ERROR_TYPES:
        sup = next(iter(R.values()))["per_type"][t]["support"] if R else 0
        lines.append(f"| {t} | {sup} | " +
                     " | ".join(f"{r['per_type'][t]['f1']:.3f}" for r in R.values()) + " |")
    return "\n".join(lines) + "\n"
