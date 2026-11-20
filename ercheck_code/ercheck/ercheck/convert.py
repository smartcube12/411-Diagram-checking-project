"""Convert an SQLite database into a clean ERCheck diagram.

Mapping rules (reverse engineering of the relational schema):
  * every table becomes an entity, except junction tables;
  * a junction table (primary key = exactly the union of two foreign keys)
    becomes an M:N relationship; its other columns become relationship attributes;
  * every other foreign key becomes a binary foreign_key relationship;
  * a table whose primary key strictly contains a foreign key is a weak entity,
    and that relationship is identifying.

Cardinalities are then calibrated against the data so the clean diagram is
consistent with it (the "reference design"): an end gets max N only when
some entity really takes part in several instances, and min 1 only when every
entity takes part. Injected errors are measured against this reference.

Works on a single .sqlite/.db file or a Spider-style folder
(database/<db_id>/<db_id>.sqlite).
"""
from __future__ import annotations

import glob
import os
import sys

from .data import DataSource, rel_stats
from .model import DIAGRAM_FORMAT, rel_id, save_diagram, set_data_path


def _resolve(name: str, lookup: dict) -> str | None:
    return lookup.get(name.lower()) if name else None


def convert_db(db_path: str, source: str | None = None, warn=print) -> dict:
    ds = DataSource(db_path)
    source = source or os.path.splitext(os.path.basename(db_path))[0]
    tables = ds.tables()
    lookup = {t.lower(): t for t in tables}

    cols = {t: ds.columns(t) for t in tables}
    colnames = {t: {c[0].lower(): c[0] for c in cols[t]} for t in tables}
    pk = {t: [c[0] for c in sorted((c for c in cols[t] if c[3] > 0), key=lambda c: c[3])]
          for t in tables}

    # ---- collect valid foreign keys
    fks = {}
    for t in tables:
        good = []
        for fk in ds.foreign_keys(t):
            parent = _resolve(fk["parent"], lookup)
            if parent is None:
                warn(f"  [{source}] skip FK {t}{fk['from']}: unknown table {fk['parent']}")
                continue
            frm = [colnames[t].get(c.lower()) for c in fk["from"]]
            to = fk["to"] if all(fk["to"]) else pk[parent]
            to = [colnames[parent].get(str(c).lower()) for c in to]
            if None in frm or None in to or len(frm) != len(to) or not to:
                warn(f"  [{source}] skip FK {t}{fk['from']}->{parent}{fk['to']}: bad columns")
                continue
            if frm in [g["from"] for g in good]:
                continue
            good.append({"parent": parent, "from": frm, "to": to})
        fks[t] = good

    # ---- junction tables
    junction = {}
    for t in tables:
        if len(fks[t]) == 2 and pk[t]:
            a, b = fks[t]
            if set(a["from"]) | set(b["from"]) == set(pk[t]) and not set(a["from"]) & set(b["from"]):
                junction[t] = (a, b)

    entities = []
    for t in tables:
        if t in junction:
            continue
        weak = any(set(fk["from"]) < set(pk[t]) for fk in fks[t])
        entities.append({
            "name": t,
            "table": t,
            "weak": weak,
            "attributes": [{"name": c[0], "type": c[1], "not_null": c[2] or c[3] > 0}
                           for c in cols[t]],
            "primary_key": pk[t],
        })
    names = {e["name"] for e in entities}

    rels = []
    for t in tables:
        if t in junction:
            a, b = junction[t]
            if a["parent"] not in names or b["parent"] not in names:
                continue
            used = set(a["from"]) | set(b["from"])
            rels.append({
                "id": rel_id(t),
                "name": t,
                "kind": "junction",
                "identifying": False,
                "table": t,
                "attributes": [c[0] for c in cols[t] if c[0] not in used],
                "ends": [
                    {"entity": a["parent"], "min": 0, "max": "N", "via": a["from"], "ref": a["to"]},
                    {"entity": b["parent"], "min": 0, "max": "N", "via": b["from"], "ref": b["to"]},
                ],
            })
            continue
        own_key = pk[t] or ["rowid"]
        for fk in fks[t]:
            if fk["parent"] not in names:
                continue
            rels.append({
                "id": rel_id(t, fk["from"]),
                "name": f"{t}_{'_'.join(fk['from'])}",
                "kind": "foreign_key",
                "identifying": set(fk["from"]) < set(pk[t]),
                "table": t,
                "attributes": [],
                "ends": [
                    {"entity": t, "min": 0, "max": "1", "via": own_key, "ref": own_key},
                    {"entity": fk["parent"], "min": 0, "max": "N", "via": fk["from"], "ref": fk["to"]},
                ],
            })

    d = {"format": DIAGRAM_FORMAT, "id": source, "source": source,
         "data": {"type": "sqlite", "path": os.path.abspath(db_path)},
         "entities": entities, "relationships": rels}
    calibrate(ds, d)
    ds.close()
    return d


def calibrate(ds: DataSource, d: dict) -> None:
    """Set each end's (min, max) to what the data supports."""
    for r in d["relationships"]:
        stats = rel_stats(ds, d, r)
        for i, (end, st) in enumerate(zip(r["ends"], stats)):
            if st is None:
                continue
            if r["kind"] == "foreign_key" and i == 0:
                end["max"] = "1"  # one FK value per row, by construction
            else:
                end["max"] = "N" if st["obs_max"] > 1 else "1"
            end["min"] = 1 if (st["n_keys"] > 0 and st["n_missing"] == 0) else 0


def find_databases(path: str) -> list[str]:
    """A single DB file, a folder of DB files, or a Spider database/ folder."""
    if os.path.isfile(path):
        return [path]
    found = []
    for ext in ("sqlite", "db", "sqlite3"):
        found += glob.glob(os.path.join(path, f"*.{ext}"))
        found += glob.glob(os.path.join(path, "*", f"*.{ext}"))  # Spider layout
    return sorted(set(found))


def convert_all(path: str, out_dir: str, min_relationships: int = 1) -> list[str]:
    written = []
    for db in find_databases(path):
        try:
            d = convert_db(db, warn=lambda m: print(m, file=sys.stderr))
        except Exception as ex:  # corrupt or unusual DB: skip, keep going
            print(f"  skip {db}: {ex}", file=sys.stderr)
            continue
        if len(d["relationships"]) < min_relationships:
            print(f"  skip {d['source']}: fewer than {min_relationships} relationships", file=sys.stderr)
            continue
        out = os.path.join(out_dir, f"{d['source']}.diagram.json")
        set_data_path(d, db, out)
        save_diagram(d, out)
        written.append(out)
        print(f"  {d['source']}: {len(d['entities'])} entities, {len(d['relationships'])} relationships")
    return written
