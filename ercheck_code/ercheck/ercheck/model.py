"""Diagram, label and report helpers shared by every ERCheck component.

See FORMATS.md for the specification of each file format.
"""
from __future__ import annotations

import copy
import json
import os
import re

DIAGRAM_FORMAT = "ercheck-diagram/1"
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


# --------------------------------------------------------------------- I/O
def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(obj: dict, path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def load_diagram(path: str) -> dict:
    d = load_json(path)
    if d.get("format") != DIAGRAM_FORMAT:
        raise ValueError(f"{path}: not an {DIAGRAM_FORMAT} file")
    d["_path"] = os.path.abspath(path)
    return d


def save_diagram(d: dict, path: str) -> None:
    save_json({k: v for k, v in d.items() if not k.startswith("_")}, path)


def data_path(d: dict) -> str:
    """Absolute path of the diagram's SQLite file."""
    p = d["data"]["path"]
    if os.path.isabs(p):
        return p
    base = os.path.dirname(d.get("_path", os.getcwd()))
    return os.path.normpath(os.path.join(base, p))


def set_data_path(d: dict, db_path: str, diagram_path: str) -> None:
    """Store db_path relative to where the diagram will be saved."""
    rel = os.path.relpath(os.path.abspath(db_path), os.path.dirname(os.path.abspath(diagram_path)))
    d["data"] = {"type": "sqlite", "path": rel}


# ---------------------------------------------------------------- lookups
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


def slug(*parts: str) -> str:
    s = "_".join(str(p) for p in parts)
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def rel_id(table: str, cols: list[str] | None = None) -> str:
    return "R_" + slug(table, *(cols or []))


# ---------------------------------------------------------------- targets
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


# ------------------------------------------------------------------- fixes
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


# --------------------------------------------------------------- reports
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
