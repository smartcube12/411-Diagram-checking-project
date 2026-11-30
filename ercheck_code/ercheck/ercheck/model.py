"""Shared helpers: loading/saving diagrams, labels, reports and fixes.

In memory a diagram is a dict with "entities" and "relationships". Every
relationship end has min/max plus the columns that tie it to the data:
via = columns in the relationship's table, ref = the entity's key columns.
"""
from __future__ import annotations

import copy
import json
import os

DIAGRAM_EXT = ".puml"
LABEL_FORMAT = "ercheck-label/1"
REPORT_FORMAT = "ercheck-report/1"

ERROR_TYPES = [
    "CARDINALITY_TOO_STRICT",
    "CARDINALITY_REVERSED",
    "PARTICIPATION_TOO_STRICT",
    "INVALID_PRIMARY_KEY",
    "MISSING_RELATIONSHIP",
    "WRONG_REFERENCE",
]


def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(obj: dict, path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def load_diagram(path: str, db_path: str | None = None, warn=None) -> dict:
    """Read a PlantUML Chen diagram and bind it to its database."""
    from .plantuml import load
    return load(path, db_path, warn)


def save_diagram(d: dict, path: str, db_path: str | None = None) -> None:
    """Write a diagram as PlantUML Chen (the data path is stored relative to it)."""
    from .plantuml import save
    save(d, path, db_path)


def diagram_files(folder: str) -> list[str]:
    import glob
    return sorted(glob.glob(os.path.join(folder, "*" + DIAGRAM_EXT)))


def label_path(diagram_file: str) -> str:
    return diagram_file[: -len(DIAGRAM_EXT)] + ".label.json"


def data_path(d: dict) -> str:
    """Absolute path of the diagram's SQLite file."""
    return d["data"]["path"]


def set_data_path(d: dict, db_path: str, diagram_path: str | None = None) -> None:
    d["data"] = {"type": "sqlite", "path": os.path.abspath(db_path)}


def entity(d: dict, name: str) -> dict | None:
    for e in d["entities"]:
        if e["name"] == name:
            return e
    return None


def relationship(d: dict, rid: str) -> dict | None:
    for r in d["relationships"]:
        if r["id"] == rid:
            return r
    return None


def rel_id(table: str, cols: list[str] | None = None) -> str:
    """Name (= id) of the relationship stored as table[cols]: <Table>_<col>."""
    from .plantuml import ident
    return ident("_".join([table] + list(cols or [])))


def target_end(rid: str, end: int) -> str:
    return f"rel:{rid}:end{end}"


def target_rel(rid: str) -> str:
    return f"rel:{rid}"


def target_entity(name: str) -> str:
    return f"entity:{name}"


def target_link(child: str, cols: list[str], parent: str) -> str:
    return f"link:{child}({','.join(cols)})->{parent}"


def target_object(target: str) -> str:
    """The diagram object a target is about ('rel:R1', 'entity:X', 'link:...')."""
    parts = target.split(":")
    if parts[0] == "rel":
        return ":".join(parts[:2])
    return target


def apply_fix(d: dict, fix: dict) -> bool:
    """Apply one fix operation in place. Returns False if it could not apply."""
    op = fix.get("op")
    try:
        if op in ("set_max", "set_min"):
            r = relationship(d, fix["relationship"])
            key = "max" if op == "set_max" else "min"
            val = str(fix["value"]) if key == "max" else int(fix["value"])
            r["ends"][int(fix["end"])][key] = val
        elif op == "swap_cardinality":
            r = relationship(d, fix["relationship"])
            a, b = r["ends"]
            a["max"], b["max"] = b["max"], a["max"]
        elif op == "set_primary_key":
            e = entity(d, fix["entity"])
            old, e["primary_key"] = e["primary_key"], list(fix["columns"])
            for r in d["relationships"]:  # the entity's own key mapping follows
                own = r["ends"][0]
                if r["kind"] == "foreign_key" and own["entity"] == e["name"] and own["via"] == old:
                    own["via"], own["ref"] = list(fix["columns"]), list(fix["columns"])
        elif op == "add_relationship":
            rel = copy.deepcopy(fix["relationship"])
            if relationship(d, rel["id"]) is None:
                d["relationships"].append(rel)
        elif op == "set_reference":
            r = relationship(d, fix["relationship"])
            end = r["ends"][int(fix["end"])]
            end["entity"] = fix["entity"]
            end["ref"] = list(fix["ref"])
        else:
            return False
    except (KeyError, TypeError, AttributeError, IndexError, ValueError):
        return False
    return True


def apply_fixes(d: dict, report: dict) -> dict:
    out = copy.deepcopy(d)
    for f in report.get("findings", []):
        if f.get("fix"):
            apply_fix(out, f["fix"])
    return out


def new_report(diagram_id: str, method: str) -> dict:
    return {
        "format": REPORT_FORMAT,
        "diagram_id": diagram_id,
        "method": method,
        "valid": True,
        "runtime_sec": 0.0,
        "cost_usd": 0.0,
        "findings": [],
    }


def finding(etype: str, target: str, evidence: str, fix: dict | None = None,
            confidence: float = 1.0) -> dict:
    assert etype in ERROR_TYPES, etype
    f = {"type": etype, "target": target, "confidence": round(float(confidence), 4),
         "evidence": evidence}
    if fix:
        f["fix"] = fix
    return f
