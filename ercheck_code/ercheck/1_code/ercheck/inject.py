"""Plant known errors in correct diagrams to build the test set.

Only the diagram changes, never the data, and an error is only planted where
the data would actually show it.
"""
from __future__ import annotations

import copy
import csv
import os
import random
import sys

from .data import DataSource, rel_stats
from .model import (entity, load_diagram, relationship, save_diagram, save_json,
                    target_end, target_entity, target_link, target_rel, data_path, LABEL_FORMAT)


def affinity(decl: str) -> str:
    t = (decl or "").upper()
    if "INT" in t:
        return "int"
    if any(k in t for k in ("CHAR", "CLOB", "TEXT")):
        return "text"
    if any(k in t for k in ("REAL", "FLOA", "DOUB")):
        return "real"
    return "num"


def col_type(e: dict, col: str) -> str:
    for a in e["attributes"]:
        if a["name"] == col:
            return affinity(a["type"])
    return "int" if col == "rowid" else "num"


def candidates(ds: DataSource, d: dict) -> dict[str, list[dict]]:
    """Every data-revealable mutation of the clean diagram, grouped by error type."""
    c = {t: [] for t in ("CARDINALITY_TOO_STRICT", "CARDINALITY_REVERSED",
                         "PARTICIPATION_TOO_STRICT", "INVALID_PRIMARY_KEY",
                         "MISSING_RELATIONSHIP", "WRONG_REFERENCE")}
    for r in d["relationships"]:
        st = rel_stats(ds, d, r)
        if None in st:
            continue
        for i, end in enumerate(r["ends"]):
            if end["max"] == "N" and st[i]["obs_max"] > 1:
                c["CARDINALITY_TOO_STRICT"].append(
                    {"obj": r["id"], "target": target_end(r["id"], i), "rel": r["id"], "end": i})
            if end["min"] == 0 and st[i]["n_keys"] > 0 and st[i]["n_missing"] > 0:
                c["PARTICIPATION_TOO_STRICT"].append(
                    {"obj": r["id"], "target": target_end(r["id"], i), "rel": r["id"], "end": i})
        if r["kind"] != "foreign_key":
            continue
        e0, e1 = r["ends"]
        if e0["max"] == "1" and e1["max"] == "N":
            c["CARDINALITY_REVERSED"].append({"obj": r["id"], "target": target_rel(r["id"]), "rel": r["id"]})
        if (not r["identifying"] and len(e1["via"]) == 1 and st[1]["containment"] >= 0.95
                and st[1]["instances"] >= 2 and len(ds.distinct(r["table"], e1["via"])) >= 2):
            c["MISSING_RELATIONSHIP"].append({
                "obj": r["id"], "target": target_link(e0["entity"], e1["via"], e1["entity"]), "rel": r["id"]})
        # wrong reference: same key arity and type, but the FK values are not its keys
        parent = entity(d, e1["entity"])
        ptypes = [col_type(parent, k) for k in e1["ref"]]
        vals = ds.distinct(r["table"], e1["via"])
        for e2 in d["entities"]:
            if e2["name"] == e1["entity"] or len(e2["primary_key"]) != len(e1["ref"]):
                continue
            if [col_type(e2, k) for k in e2["primary_key"]] != ptypes:
                continue
            keys = ds.distinct(e2["table"], e2["primary_key"])
            if not keys or not vals:
                continue
            if len(vals & keys) / len(vals) < 0.5:
                c["WRONG_REFERENCE"].append({"obj": r["id"], "target": target_rel(r["id"]),
                                             "rel": r["id"], "entity": e2["name"],
                                             "ref": list(e2["primary_key"])})
    for e in d["entities"]:
        if not e["primary_key"] or ds.row_count(e["table"]) < 5:
            continue
        n = ds.row_count(e["table"])
        # FK columns of this table are excluded: making one the key would also
        # silently rewrite the FK relationship it belongs to.
        fk_cols = {c for r in d["relationships"] if r["table"] == e["table"]
                   for end in r["ends"][1:] for c in end["via"]}
        options = []
        for a in e["attributes"]:
            col = a["name"]
            if col in e["primary_key"]:
                continue
            if len(ds.distinct(e["table"], [col])) < n:
                options.append([col])
        if len(e["primary_key"]) > 1:  # drop one part of a composite key
            for k in e["primary_key"]:
                rest = [x for x in e["primary_key"] if x != k]
                if len(ds.distinct(e["table"], rest)) < n:
                    options.append(rest)
        for cols in options:
            if set(cols) & fk_cols:
                continue
            c["INVALID_PRIMARY_KEY"].append({"obj": "entity:" + e["name"],
                                             "target": target_entity(e["name"]),
                                             "entity": e["name"], "columns": cols})
    return c


def apply_mutation(d: dict, etype: str, m: dict) -> dict:
    """Mutate d in place; return the label entry."""
    if etype == "CARDINALITY_TOO_STRICT":
        end = relationship(d, m["rel"])["ends"][m["end"]]
        orig, end["max"] = end["max"], "1"
        return {"original": {"max": orig}, "mutated": {"max": "1"}}
    if etype == "PARTICIPATION_TOO_STRICT":
        end = relationship(d, m["rel"])["ends"][m["end"]]
        orig, end["min"] = end["min"], 1
        return {"original": {"min": orig}, "mutated": {"min": 1}}
    if etype == "CARDINALITY_REVERSED":
        a, b = relationship(d, m["rel"])["ends"]
        orig = [a["max"], b["max"]]
        a["max"], b["max"] = b["max"], a["max"]
        return {"original": {"max": orig}, "mutated": {"max": orig[::-1]}}
    if etype == "INVALID_PRIMARY_KEY":
        e = entity(d, m["entity"])
        orig, e["primary_key"] = e["primary_key"], list(m["columns"])
        # keep the diagram self-consistent: the entity's own key mapping follows
        for r in d["relationships"]:
            own = r["ends"][0]
            if r["kind"] == "foreign_key" and own["entity"] == e["name"] and own["via"] == orig:
                own["via"], own["ref"] = list(m["columns"]), list(m["columns"])
        return {"original": {"primary_key": orig}, "mutated": {"primary_key": m["columns"]}}
    if etype == "MISSING_RELATIONSHIP":
        r = relationship(d, m["rel"])
        d["relationships"].remove(r)
        return {"original": {"relationship": r}, "mutated": None}
    if etype == "WRONG_REFERENCE":
        end = relationship(d, m["rel"])["ends"][1]
        orig = {"entity": end["entity"], "ref": end["ref"]}
        end["entity"], end["ref"] = m["entity"], m["ref"]
        return {"original": orig, "mutated": {"entity": m["entity"], "ref": m["ref"]}}
    raise ValueError(etype)


def _signature(d):
    import json
    return json.dumps([d["entities"], d["relationships"]], sort_keys=True)


def build_cases(clean_path: str, out_dir: str, n_cases: int, max_errors: int = 3,
                clean_ratio: float = 0.2, seed: int = 0) -> list[dict]:
    clean = load_diagram(clean_path)
    ds = DataSource(data_path(clean))
    cand = candidates(ds, clean)
    ds.close()
    types = [t for t, v in cand.items() if v]
    rng = random.Random(seed)
    cases_dir = os.path.join(out_dir, "cases")
    seen, rows, skipped = set(), [], 0
    attempts = 0
    while len(rows) < n_cases and attempts < n_cases * 20:
        attempts += 1
        d = copy.deepcopy(clean)
        d.pop("_path", None)
        d.pop("_text", None)
        k = 0 if (rng.random() < clean_ratio or not types) else rng.randint(1, max_errors)
        errors, used = [], set()
        for _ in range(k):
            ok_types = [t for t in types if any(m["obj"] not in used for m in cand[t])]
            if not ok_types:
                break
            t = rng.choice(ok_types)
            m = rng.choice([m for m in cand[t] if m["obj"] not in used])
            used.add(m["obj"])
            info = apply_mutation(d, t, m)
            errors.append({"type": t, "target": m["target"], **info})
        sig = _signature(d)
        if sig in seen and errors:  # identical clean copies are allowed (false-alarm tests)
            continue
        cid = f"{clean['source']}__{len(rows):04d}"
        d["id"] = cid
        dpath = os.path.join(cases_dir, f"{cid}.puml")
        save_diagram(d, dpath)
        # the PlantUML file must read back as exactly the mutated design
        if _canon(load_diagram(dpath)) != _canon(d):
            os.remove(dpath)
            skipped += 1
            continue
        seen.add(sig)
        save_json({"format": LABEL_FORMAT, "diagram_id": cid, "source": clean["source"],
                   "clean_diagram": os.path.relpath(clean_path, cases_dir),
                   "errors": errors}, os.path.join(cases_dir, f"{cid}.label.json"))
        rows.append({"id": cid, "source": clean["source"], "n_errors": len(errors),
                     "types": ";".join(e["type"] for e in errors)})
    if skipped:
        print(f"  {clean['source']}: skipped {skipped} mutations that PlantUML cannot express", file=sys.stderr)
    return rows


def _canon(d):
    ents = sorted((e["name"], e["weak"], tuple(e["primary_key"])) for e in d["entities"])
    rels = sorted((r["id"], r["kind"], r["table"], r["identifying"], tuple(r["attributes"]),
                   tuple((x["entity"], int(x["min"]), str(x["max"]), tuple(x["via"]), tuple(x["ref"]))
                         for x in r["ends"])) for r in d["relationships"])
    return ents, rels


def build_dataset(clean_dir: str, out_dir: str, per_db: int = 40, max_errors: int = 3,
                  clean_ratio: float = 0.2, seed: int = 0) -> str:
    rows = []
    files = sorted(f for f in os.listdir(clean_dir) if f.endswith(".puml"))
    for i, f in enumerate(files):
        r = build_cases(os.path.join(clean_dir, f), out_dir, per_db, max_errors, clean_ratio, seed + i)
        print(f"  {f.split('.')[0]}: {len(r)} cases")
        rows += r
    write_stats(clean_dir, rows, os.path.join(out_dir, "dataset_stats.md"))
    man = os.path.join(out_dir, "manifest.csv")
    with open(man, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "source", "n_errors", "types"])
        w.writeheader()
        w.writerows(rows)
    return man


def write_stats(clean_dir: str, rows: list[dict], path: str) -> None:
    """Write a markdown table with per-database counts."""
    from collections import Counter
    short = ["TOO_STRICT", "REVERSED", "PARTICIPATION", "PRIMARY_KEY", "MISSING_REL", "WRONG_REF"]
    full = ["CARDINALITY_TOO_STRICT", "CARDINALITY_REVERSED", "PARTICIPATION_TOO_STRICT",
            "INVALID_PRIMARY_KEY", "MISSING_RELATIONSHIP", "WRONG_REFERENCE"]
    lines = ["| Source | Entities | Relationships | Cases | Clean | Errors | " + " | ".join(short) + " |",
             "|---|---|---|---|---|---|" + "---|" * len(short)]
    tot = Counter()
    for src in sorted({r["source"] for r in rows}):
        d = load_diagram(os.path.join(clean_dir, f"{src}.puml"))
        mine = [r for r in rows if r["source"] == src]
        c = Counter(t for r in mine for t in r["types"].split(";") if t)
        vals = [len(d["entities"]), len(d["relationships"]), len(mine),
                sum(1 for r in mine if r["n_errors"] == 0), sum(c.values())] + [c[t] for t in full]
        tot.update(dict(enumerate(vals)))
        lines.append(f"| {src} | " + " | ".join(map(str, vals)) + " |")
    lines.append("| **Total** | " + " | ".join(f"**{tot[i]}**" for i in range(5 + len(full))) + " |")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
