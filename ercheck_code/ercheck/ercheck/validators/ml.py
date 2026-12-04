"""M2: machine-learning validator (STARTER KIT - owner: Teammate 2).

Idea: instead of hand-written thresholds (M1), LEARN when a diagram object is
wrong from data-profile features.

1. Candidates.  Every place an error could be is a candidate:
     "end"    each relationship end      -> NONE / CARDINALITY_TOO_STRICT / PARTICIPATION_TOO_STRICT
     "rel"    each relationship          -> NONE / CARDINALITY_REVERSED / WRONG_REFERENCE
     "entity" each entity                -> NONE / INVALID_PRIMARY_KEY
     "link"   unmapped column -> entity  -> NONE / MISSING_RELATIONSHIP
2. Features.  Numbers describing what the diagram declares and what the data
   shows (ratios, so they still make sense on sampled data).
3. Model.  One classifier per candidate kind (gradient boosting by default).
4. Evaluation.  Cross-validation BY DATABASE: every case is predicted by a
   model that never saw its database (no leakage).

Run:
    python -m ercheck ml-crossval --cases dataset/cases --out dataset/reports/m2
    python -m ercheck evaluate --cases dataset/cases --reports dataset/reports/m1 dataset/reports/m2 --out dataset/results

TODO (Teammate 2) - this is where your contribution is:
  * add / improve features (see feature functions; e.g. value-range overlap,
    column-name embeddings, type info) and report which matter (feature importance)
  * try other models (random forest, logistic regression, XGBoost/LightGBM, a GNN) (Done)
  * tune the decision threshold (precision vs recall) (Done)
  * train on SAMPLED data (--sample-rows) for the data-size experiment
  * better fixes for INVALID_PRIMARY_KEY / WRONG_REFERENCE / MISSING_RELATIONSHIP (Done* not better just implemented from m1)
"""
from __future__ import annotations

import pandas as pd
import math
import os
import pickle
import sys
from sklearn import metrics
from sklearn.inspection import permutation_importance
from collections import defaultdict

from ..data import DataSource, rel_stats
from ..inject import affinity, col_type
from ..model import (finding, load_diagram, load_json, rel_id, save_json,
                     target_end, target_entity, target_link, target_rel, new_report)
from .base import Validator
from .rules import key_name_score, name_score

KINDS = {
    "end": ["NONE", "CARDINALITY_TOO_STRICT", "PARTICIPATION_TOO_STRICT"],
    "rel": ["NONE", "CARDINALITY_REVERSED", "WRONG_REFERENCE"],
    "entity": ["NONE", "INVALID_PRIMARY_KEY"],
    "link": ["NONE", "MISSING_RELATIONSHIP"],
}


def _log(x):
    return math.log1p(max(0, x))


# ------------------------------------------------------------- candidates
def candidates(d: dict, ds: DataSource) -> list[dict]:
    """[{kind, target, features: {...}, fix: {...} or None}, ...] for one diagram."""
    out = []
    ents = {e["name"]: e for e in d["entities"]}

    # entities -------------------------------------------------------
    for e in d["entities"]:
        pk = e["primary_key"]
        if not pk:
            continue
        n = ds.row_count(e["table"])
        vals = ds.values(e["table"], pk)
        nulls = sum(1 for v in vals if None in v)
        distinct = len({v for v in vals if None not in v})
        referenced_as = [end["ref"] for r in d["relationships"] for i, end in enumerate(r["ends"])
                         if end["entity"] == e["name"] and not (r["kind"] == "foreign_key" and i == 0)]
        out.append({"kind": "entity", "target": target_entity(e["name"]), "features": {
            "pk_distinct_ratio": distinct / n if n else 1.0,
            "pk_null_ratio": nulls / n if n else 0.0,
            "pk_n_cols": len(pk),
            "pk_name_score": max(key_name_score(c, e["name"]) for c in pk),
            "pk_is_first_col": float(e["attributes"][0]["name"] == pk[0]) if e["attributes"] else 0.0,
            "pk_int": float(all(col_type(e, c) == "int" for c in pk)),
            "pk_matches_incoming_ref": float(any(ref == pk for ref in referenced_as)) if referenced_as else 0.5,
            "n_incoming": len(referenced_as),
            "weak": float(e.get("weak", False)),
            "rows_log": _log(n),
        }, "fix": None})

    # relationships and their ends ----------------------------------
    for r in d["relationships"]:
        st = rel_stats(ds, d, r)
        if None in st:
            continue
        fk = r["kind"] == "foreign_key"
        e0, e1 = r["ends"]
        for i, end in enumerate(r["ends"]):
            s = st[i]
            other = st[1 - i]
            null_ratio = 0.0
            n_rows = ds.row_count(r["table"])
            if n_rows:
                vals = ds.values(r["table"], end["via"])
                null_ratio = sum(1 for v in vals if None in v) / n_rows
            out.append({"kind": "end", "target": target_end(r["id"], i), "features": {
                "decl_max_n": float(end["max"] == "N"),
                "decl_min_1": float(end["min"] == 1),
                "obs_max_log": _log(s["obs_max"]),
                "frac_over_one": s["n_over_one"] / s["n_keys"] if s["n_keys"] else 0.0,
                "coverage": s["coverage"],
                "missing_ratio": s["n_missing"] / s["n_keys"] if s["n_keys"] else 0.0,
                "containment": s["containment"],
                "keys_log": _log(s["n_keys"]),
                "instances_log": _log(s["instances"]),
                "via_null_ratio": null_ratio,
                "fk_own_side": float(fk and i == 0),
                "junction": float(not fk),
                "other_decl_max_n": float(r["ends"][1 - i]["max"] == "N"),
                "other_obs_max_log": _log(other["obs_max"]),
            }, "fix": None, "rel": r["id"], "end": i})
        # relationship-level
        alt_cont, alt_name = 0.0, 0.0
        vals1 = ds.distinct(r["table"], e1["via"])
        for e in d["entities"]:
            if e["name"] == e1["entity"] or len(e["primary_key"]) != len(e1["via"]) or not vals1:
                continue
            keys = ds.distinct(e["table"], e["primary_key"])
            if keys:
                c = len(vals1 & keys) / len(vals1)
                if c > alt_cont:
                    alt_cont = c
                    alt_name = max(name_score(v, k, e["name"]) for v, k in zip(e1["via"], e["primary_key"]))
        out.append({"kind": "rel", "target": target_rel(r["id"]), "features": {
            "fk": float(fk),
            "e0_decl_max_n": float(e0["max"] == "N"),
            "e1_decl_max_n": float(e1["max"] == "N"),
            "e0_obs_max_log": _log(st[0]["obs_max"]),
            "e1_obs_max_log": _log(st[1]["obs_max"]),
            "e1_containment": st[1]["containment"],
            "e0_containment": st[0]["containment"],
            "e1_name_score": max(name_score(v, k, e1["entity"]) for v, k in zip(e1["via"], e1["ref"])),
            "best_alt_containment": alt_cont,
            "best_alt_name_score": alt_name,
            "ref_is_pk": float(e1["ref"] == ents.get(e1["entity"], {}).get("primary_key")),
        }, "fix": None, "rel": r["id"]})

    # links: unmapped column -> single-key entity ---------------------
    mapped = {(r["table"], c) for r in d["relationships"] for end in r["ends"] for c in end["via"]}
    targets = [e for e in d["entities"] if len(e["primary_key"]) == 1]
    for c_ent in d["entities"]:
        t = c_ent["table"]
        n_rows = ds.row_count(t)
        for a in c_ent["attributes"]:
            col = a["name"]
            if (t, col) in mapped or c_ent["primary_key"] == [col]:
                continue
            vals = ds.distinct(t, [col])
            if len(vals) < 2:
                continue
            for p in targets:
                k = p["primary_key"][0]
                if p["name"] == c_ent["name"] and k == col:
                    continue
                ta, tb = affinity(a["type"]), col_type(p, k)
                if ta != tb and "num" not in (ta, tb):
                    continue
                keys = ds.distinct(p["table"], [k])
                if not keys:
                    continue
                cont = len(vals & keys) / len(vals)
                if cont < 0.8:  # cheap pre-filter; TODO: tuner
                    continue
                out.append({"kind": "link", "target": target_link(c_ent["name"], [col], p["name"]),
                            "features": {
                                "containment": cont,
                                "name_score": name_score(col, k, p["name"]),
                                "col_ends_id": float(bool(col.lower().endswith(("id", "_no", "code", "key")))),
                                "distinct_log": _log(len(vals)),
                                "distinct_ratio_rows": len(vals) / n_rows if n_rows else 0.0,
                                "parent_coverage": len(vals & keys) / len(keys),
                                "parent_keys_log": _log(len(keys)),
                                "self_ref": float(p["name"] == c_ent["name"]),
                                "int": float(ta == "int"),
                                "col_in_pk": float(col in c_ent["primary_key"]),
                            }, "fix": None, "child": c_ent["name"], "col": col, "parent": p["name"], "key": k})
    return out

#TODO add features?
FEATURES = {}  # kind -> ordered feature names (filled on first use). 


def vectorize(cands: list[dict], kind: str) -> list[list[float]]:
    if kind not in FEATURES:
        FEATURES[kind] = sorted(next(c for c in cands if c["kind"] == kind)["features"])
    return [[c["features"][f] for f in FEATURES[kind]] for c in cands]


# ------------------------------------------------------------------ fixes
def make_fix(c: dict, etype: str, d: dict, ds: DataSource) -> dict | None:
    if etype == "CARDINALITY_TOO_STRICT":
        return {"op": "set_max", "relationship": c["rel"], "end": c["end"], "value": "N"}
    if etype == "PARTICIPATION_TOO_STRICT":
        return {"op": "set_min", "relationship": c["rel"], "end": c["end"], "value": 0}
    if etype == "CARDINALITY_REVERSED":
        return {"op": "swap_cardinality", "relationship": c["rel"]}
    if etype == "MISSING_RELATIONSHIP":
        child = next(e for e in d["entities"] if e["name"] == c["child"])
        own = child["primary_key"] or ["rowid"]
        return {"op": "add_relationship", "relationship": {
            "id": rel_id(child["table"], [c["col"]]), "name": f"{child['table']}_{c['col']}",
            "kind": "foreign_key", "identifying": False, "table": child["table"], "attributes": [],
            "ends": [{"entity": child["name"], "min": 0, "max": "1", "via": own, "ref": own},
                     {"entity": c["parent"], "min": 0, "max": "N", "via": [c["col"]], "ref": [c["key"]]}]}}
    # TODO (Teammate 2): fixes for WRONG_REFERENCE and INVALID_PRIMARY_KEY.
    # Simple option: reuse M1's helpers (RuleValidator._best_reference / _candidate_key).
    if etype in ("WRONG_REFERENCE", "INVALID_PRIMARY_KEY"):
        from .rules import RuleValidator
        m2 = RuleValidator()
        if etype == "WRONG_REFERENCE":
            r = next(r for r in d["relationships"] if r["id"] == c["rel"])
            st = rel_stats(ds, d, r)
            i = min(range(2), key=lambda i: st[i]["containment"])
            best = m2._best_reference(d, ds, r, i)
            if best:
                return {"op": "set_reference", "relationship": r["id"], "end": i,
                        "entity": best["entity"], "ref": best["ref"]}
        else:
            e = next(e for e in d["entities"] if e["name"] == c["target"].split(":", 1)[1])
            cols = m2._candidate_key(d, ds, e)
            if cols:
                return {"op": "set_primary_key", "entity": e["name"], "columns": cols}

    return None


# ---------------------------------------------------------------- training
def candidates_cached(d, ds, gold):
    cs = candidates(d, ds)
    for c in cs:
        y = gold.get(c["target"], "NONE")
        c["y"] = y if y in KINDS[c["kind"]] else "NONE"
    return cs


def new_model():
    """TODO (Teammate 2): try other models here and compare."""
    from sklearn.ensemble import HistGradientBoostingClassifier

    # from sklearn.pipeline import make_pipeline; from sklearn.preprocessing import StandardScaler; from sklearn.neural_network import MLPClassifier
    # modhehecnn = MLPClassifier(hidden_layer_sizes=(64, 32), alpha=1e-3, early_stopping=True, validation_fraction=0.15, n_iter_no_change=15, max_iter=500, random_state=0)

    from sklearn.ensemble import RandomForestClassifier
    modheherf = RandomForestClassifier(n_estimators=300, max_depth=None, min_samples_split=4, min_samples_leaf=2, max_features="sqrt", class_weight="balanced_subsample",n_jobs=-1, random_state=0)

    modhehe = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.1, early_stopping=True, n_iter_no_change=10, random_state=0, l2_regularization=1.0)

    return modhehe


def fit(train_items) -> dict:
    models = {}
    for kind, classes in KINDS.items():
        cs = [c for it in train_items for c in it["cands"] if c["kind"] == kind]
        if not cs:
            continue
        ys = [c["y"] for c in cs]
        if len(set(ys)) < 2:  # nothing to learn: always NONE
            models[kind] = None
            continue
        m = new_model()
        m.fit(vectorize(cs, kind), ys)
        models[kind] = m
    return models


def predict_report(models: dict, item: dict, threshold: float, name: str) -> dict:
    import time
    t0 = time.perf_counter()
    rep = new_report(item["id"], name)
    by_kind = defaultdict(list)
    for c in item["cands"]:
        by_kind[c["kind"]].append(c)
    for kind, cs in by_kind.items():
        m = models.get(kind)
        if m is None:
            continue
        probs = m.predict_proba(vectorize(cs, kind))
        classes = list(m.classes_)
        for c, pr in zip(cs, probs):
            best = max((p, cl) for p, cl in zip(pr, classes) if cl != "NONE")
            if best[0] >= threshold:
                etype = best[1]
                rep["findings"].append(finding(etype, c["target"], f"model probability {best[0]:.2f}",
                                               make_fix(c, etype, item["diagram"], item["ds"]), best[0]))
    rep["valid"] = not rep["findings"]
    rep["runtime_sec"] = round(time.perf_counter() - t0, 5)
    return rep


def crossval(cases_dir: str, out_dir: str, threshold: float = 0.5, sample_rows=None, seed=0,
             name: str = "M2-ml") -> None:
    """Leave-one-database-out: train on all other databases, predict this one."""
    items = collect_all(cases_dir, sample_rows, seed)
    sources = sorted({it["source"] for it in items})
    os.makedirs(out_dir, exist_ok=True)
    for s in sources:
        train = [it for it in items if it["source"] != s]
        test = [it for it in items if it["source"] == s]
        models = fit(train)
        for it in test:
            save_json(predict_report(models, it, threshold, name),
                      os.path.join(out_dir, f"{it['id']}.report.json"))
        print(f"  fold {s}: trained on {len(train)} cases, predicted {len(test)}", file=sys.stderr)


def collect_all(cases_dir, sample_rows=None, seed=0):
    from glob import glob
    from ..model import data_path
    cache, items = {}, []
    files = sorted(glob(os.path.join(cases_dir, "*.diagram.json")))
    for i, f in enumerate(files, 1):
        d = load_diagram(f)
        lab = load_json(f.replace(".diagram.json", ".label.json"))
        gold = {e["target"]: e["type"] for e in lab["errors"]}
        p = data_path(d)
        if p not in cache:
            cache[p] = DataSource(p, sample_rows, seed)
        items.append({"id": d["id"], "source": lab["source"], "diagram": d, "ds": cache[p],
                      "cands": candidates_cached(d, cache[p], gold)})
        if i % 100 == 0:
            print(f"  features: {i}/{len(files)}", file=sys.stderr)
    return items


def train_and_save(cases_dir: str, model_path: str, sample_rows=None, seed=0) -> None:
    """Train on ALL cases (for the booth demo / new diagrams), save to a file."""
    models = fit(collect_all(cases_dir, sample_rows, seed))
    with open(model_path, "wb") as f:
        pickle.dump({"models": models, "features": FEATURES}, f)


class MLValidator(Validator):
    """Use a saved model on new diagrams: `validate --method m2` (set ERCHECK_M2_MODEL)."""
    name = "M2-ml"

    def __init__(self, model_path: str | None = None, threshold: float = 0.5, **kw):
        super().__init__(**kw)
        path = model_path or os.environ.get("ERCHECK_M2_MODEL", "m2_model.pkl")
        with open(path, "rb") as f:
            saved = pickle.load(f)
        self.models = saved["models"]
        FEATURES.update(saved["features"])
        self.threshold = threshold

    def check(self, d, ds):
        item = {"id": d["id"], "diagram": d, "ds": ds, "cands": candidates(d, ds)}
        return predict_report(self.models, item, self.threshold, self.name)["findings"]


import numpy as np


def feature_importance(cases_dir, sample_rows=None, seed=0, n_repeats=5,
                       scoring="f1_macro", out_csv=None):
    """Permutation importance per candidate kind, on held-out databases."""
    items = collect_all(cases_dir, sample_rows, seed)
    sources = sorted({it["source"] for it in items})
    rows = []
    for s in sources:
        train = [it for it in items if it["source"] != s]
        test = [it for it in items if it["source"] == s]
        models = fit(train)
        for kind, m in models.items():
            if m is None:
                continue
            cs = [c for it in test for c in it["cands"] if c["kind"] == kind]
            if not cs:
                continue
            y = [c["y"] for c in cs]
            if len(set(y)) < 2:   # only NONE in this fold -> nothing to measure
                continue
            X = np.array(vectorize(cs, kind))
            res = permutation_importance(m, X, y, n_repeats=n_repeats,
                                         random_state=seed, scoring=scoring, n_jobs=-1)
            for f, mu in zip(FEATURES[kind], res.importances_mean):
                rows.append({"kind": kind, "fold": s, "feature": f, "importance": mu})
        print(f"  importance fold {s} done", file=sys.stderr)

    df = pd.DataFrame(rows)
    summary = (df.groupby(["kind", "feature"])["importance"]
                 .agg(["mean", "std"]).reset_index()
                 .sort_values(["kind", "mean"], ascending=[True, False]))
    for kind, g in summary.groupby("kind"):
        print(f"\n=== {kind} ===")
        print(g.head(10).to_string(index=False))
    if out_csv:
        summary.to_csv(out_csv, index=False)
    return summary


if __name__ == "__main__":
    cases = sys.argv[1] if len(sys.argv) > 1 else "dataset/cases"
    feature_importance(cases, out_csv="dataset/results/m2_feature_importance.csv")