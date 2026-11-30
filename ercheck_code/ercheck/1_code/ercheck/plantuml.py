"""Read and write ER diagrams in PlantUML's Chen notation (@startchen).

Edge labels are (min,max), "look-here" style; plain 1/N labels also work and
get converted. bind() ties a parsed diagram to the database with the usual
ER-to-relational mapping rules (see FORMATS.md). The only extra line in a file
is the comment "' ercheck: data=<path>" pointing at the database.
"""
from __future__ import annotations

import os
import re

from .data import DataSource

KEYWORD = re.compile(r"<<\s*(\w+)\s*>>")


def ident(name: str) -> str:
    s = re.sub(r"\W", "_", str(name))
    return "_" + s if s[:1].isdigit() else s


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _decl(name: str, kind: str, stereo: str = "", color: str | None = None) -> str:
    i = ident(name)
    head = f'{kind} "{name}" as {i}' if i != name else f"{kind} {name}"
    return head + (f" <<{stereo}>>" if stereo else "") + (f" {color}" if color else "") + " {"


def _attr(name: str) -> str:
    return name if re.fullmatch(r"\w+", name) else f'"{name}"'


def write_plantuml(d: dict, data_rel: str | None = None, highlight: dict | None = None,
                   keys_only: bool = False, keep: set | None = None) -> str:
    """Model -> PlantUML Chen text.

    highlight: {"entities": {name: color}, "relationships": {id: color},
                "edges": {(id, end index): color}} to colour objects (render).
    keys_only: draw only key attributes (compact view for large schemas);
    keep: (entity, attribute) pairs still drawn when keys_only is set.
    """
    keep = keep or set()
    hl = highlight or {}
    he, hr, hx = hl.get("entities", {}), hl.get("relationships", {}), hl.get("edges", {})
    hidden = {}  # table -> FK columns shown as relationships, not attributes
    for r in d["relationships"]:
        if r["kind"] == "foreign_key":
            for end in r["ends"][1:]:
                hidden.setdefault(r["table"], set()).update(end["via"])
    out = ["@startchen"]
    if data_rel or d.get("data", {}).get("path"):
        out.append(f"' ercheck: data={data_rel or d['data']['path']}")
    if d.get("source") and d.get("source") != d.get("id"):
        out.append(f"' ercheck: source={d['source']}")
    for e in d["entities"]:
        out.append(_decl(e["name"], "entity", "weak" if e.get("weak") else "", he.get(e["name"])))
        pk = list(e["primary_key"])
        if len(pk) == 1:
            out.append(f"  {_attr(pk[0])} <<key>>")
        elif len(pk) > 1:
            out.append(f"  {ident(e['name'])}_key <<key>> {{")
            out += [f"    {_attr(c)}" for c in pk]
            out.append("  }")
        for a in e["attributes"]:
            n = a["name"]
            if n in pk or n in hidden.get(e["table"], ()):
                continue
            if keys_only and (e["name"], n) not in keep:
                continue
            out.append(f"  {_attr(n)}")
        out.append("}")
    for r in d["relationships"]:
        out.append(_decl(r["name"], "relationship", "identifying" if r.get("identifying") else "",
                         hr.get(r["id"])))
        if not keys_only:
            out += [f"  {_attr(a)}" for a in r.get("attributes", [])]
        out.append("}")
    for r in d["relationships"]:
        rid = ident(r["name"])
        for i, end in enumerate(r["ends"]):
            line = "=" if int(end["min"]) >= 1 else "-"
            color = hx.get((r["id"], i))
            out.append(f"{rid} {line}({end['min']},{end['max']}){line} {ident(end['entity'])}"
                       + (f" {color}" if color else ""))
    out.append("@endchen")
    return "\n".join(out) + "\n"


DECL = re.compile(r'^\s*(entity|relationship)\s+(?:"([^"]+)"\s+as\s+)?(\w+)\s*(.*?)\s*(\{)?\s*$')
EDGE = re.compile(r"^\s*(\w+)\s*([-=])(?:\((\d+)\s*,\s*([0-9NnMm*]+)\)|([1NnMm]))?([-=])\s*(\w+)\s*(?:#\S+)?\s*$")


def parse_plantuml(text: str) -> dict:
    """PlantUML Chen text -> unbound model (no table/column mapping yet)."""
    meta, ents, rels, edges = {}, {}, {}, []
    cur, stack = None, []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("@"):
            continue
        if line.startswith("'"):
            m = re.match(r"'\s*ercheck:\s*(\w+)\s*=\s*(.*)$", line)
            if m:
                meta[m.group(1)] = m.group(2).strip()
            continue
        if cur is None:
            m = DECL.match(line)
            if m:
                kind, display, iden, rest, brace = m.groups()
                stereo = {s.lower() for s in KEYWORD.findall(rest)}
                obj = {"ident": iden, "name": display or iden, "attrs": [], "keys": []}
                if kind == "entity":
                    obj["weak"] = "weak" in stereo
                    ents[iden] = obj
                else:
                    obj["identifying"] = "identifying" in stereo
                    rels[iden] = obj
                if brace:
                    cur, stack = obj, []
                continue
            m = EDGE.match(line)
            if m:
                a, l1, mn, mx, ratio, l2, b = m.groups()
                edges.append({"a": a, "b": b, "total": "=" in (l1, l2), "min": mn, "max": mx,
                              "ratio": ratio})
            continue
        # inside an entity / relationship block
        if line == "}":
            if stack:
                stack.pop()
            else:
                cur = None
            continue
        m = re.match(r'^("([^"]+)"|[\w]+)\s*(?::\s*[^<{]*)?(.*?)\s*(\{)?\s*$', line)
        if not m:
            continue
        name = m.group(2) or m.group(1)
        stereo = {s.lower() for s in KEYWORD.findall(m.group(3) or "")}
        if stack:  # child of a composite attribute
            stack[-1]["children"].append(name)
        else:
            node = {"name": name, "key": "key" in stereo, "children": []}
            cur["attrs"].append(node)
        if m.group(4):
            stack.append(node if not stack else {"children": stack[-1]["children"]})
    # entities
    entities = []
    for e in ents.values():
        key = next((a for a in e["attrs"] if a["key"]), None)
        pk = (key["children"] or [key["name"]]) if key else []
        shown = []
        for a in e["attrs"]:
            shown += a["children"] or [a["name"]]
        entities.append({"name": e["name"], "ident": e["ident"], "weak": e.get("weak", False),
                         "primary_key": pk, "shown": shown})
    ent_by_ident = {e["ident"]: e for e in entities}
    # relationships with their edges, in file order
    relationships = []
    for r in rels.values():
        mine = []
        for ed in edges:
            if ed["a"] == r["ident"] and ed["b"] in ent_by_ident:
                mine.append((ed, ed["b"]))
            elif ed["b"] == r["ident"] and ed["a"] in ent_by_ident:
                mine.append((ed, ed["a"]))
        ends = []
        for ed, ent in mine:
            ends.append({"entity": ent_by_ident[ent]["name"], "min": None, "max": None, "_ed": ed})
        for i, end in enumerate(ends):
            ed = end["_ed"]
            if ed["max"] is not None:  # (min,max): look-here
                end["min"] = 1 if int(ed["min"]) >= 1 else 0
                end["max"] = "1" if ed["max"] == "1" else "N"
            else:  # ratio label: look-across, take the other line's label
                other = ends[1 - i]["_ed"] if len(ends) == 2 else ed
                lab = (other["ratio"] or "N").upper()
                end["min"] = 1 if ed["total"] else 0
                end["max"] = "1" if lab == "1" else "N"
        for end in ends:
            end.pop("_ed")
        relationships.append({"id": r["ident"], "name": r["name"],
                              "identifying": r.get("identifying", False),
                              "attributes": [a["name"] for a in r["attrs"]], "ends": ends})
    return {"meta": meta, "entities": entities, "relationships": relationships}


_SCHEMA: dict = {}


def schema(db_path: str) -> dict:
    """Tables, columns and declared foreign keys of a database (cached)."""
    key = os.path.abspath(db_path)
    if key not in _SCHEMA:
        from .convert import resolved_foreign_keys
        ds = DataSource(db_path)
        tables = ds.tables()
        _SCHEMA[key] = {
            "tables": tables,
            "lookup": {_norm(t): t for t in tables},
            "columns": {t: ds.columns(t) for t in tables},
            "fks": resolved_foreign_keys(ds, tables),
        }
        ds.close()
    return _SCHEMA[key]


def bind(m: dict, db_path: str, warn=None) -> dict:
    """Unbound model + database -> full model with each end mapped to columns."""
    warn = warn or (lambda msg: None)
    sc = schema(db_path)
    entities = []
    for e in m["entities"]:
        table = sc["lookup"].get(_norm(e["name"]))
        if table is None:
            warn(f"entity {e['name']}: no table with that name, skipped")
            continue
        cols = sc["columns"][table]
        by_norm = {c[0].lower(): c[0] for c in cols}
        entities.append({
            "name": e["name"], "table": table, "weak": e["weak"],
            "attributes": [{"name": c[0], "type": c[1], "not_null": c[2] or c[3] > 0} for c in cols],
            "primary_key": [by_norm.get(k.lower(), k) for k in e["primary_key"]],
        })
    ents = {e["name"]: e for e in entities}
    ent_tables = {e["table"] for e in entities}
    used = set()
    rels = []
    for r in m["relationships"]:
        if len(r["ends"]) != 2 or any(end["entity"] not in ents for end in r["ends"]):
            warn(f"relationship {r['name']}: only binary relationships between known entities are checked")
            continue
        ends = [dict(end) for end in r["ends"]]
        jt = sc["lookup"].get(_norm(r["name"]))
        if jt and jt not in ent_tables:
            bound = _bind_junction(sc, jt, ends, ents)
            if bound is None:
                warn(f"relationship {r['name']}: cannot find the junction table's foreign keys")
                continue
            for end, (via, ref) in zip(ends, bound):
                end["via"], end["ref"] = via, ref
            rels.append({"id": r["id"], "name": r["name"], "kind": "junction", "identifying": r["identifying"],
                         "table": jt, "attributes": r["attributes"], "ends": ends})
            continue
        found = _bind_fk(sc, r, ends, ents, used)
        if found is None:
            warn(f"relationship {r['name']}: no foreign key links {ends[0]['entity']} and {ends[1]['entity']}")
            continue
        owner, cols, ref = found
        if owner == 1:
            ends.reverse()
        own_ent = ents[ends[0]["entity"]]
        used.add((own_ent["table"], tuple(cols)))
        own_key = own_ent["primary_key"] or ["rowid"]
        ends[0]["via"], ends[0]["ref"] = list(own_key), list(own_key)
        ends[1]["via"], ends[1]["ref"] = list(cols), list(ref)
        rels.append({"id": r["id"], "name": r["name"], "kind": "foreign_key", "identifying": r["identifying"],
                     "table": own_ent["table"], "attributes": r["attributes"], "ends": ends})
    return {"entities": entities, "relationships": rels}


def _bind_junction(sc, jt, ends, ents):
    avail = list(sc["fks"].get(jt, []))
    out = []
    for end in ends:
        e = ents[end["entity"]]
        fk = next((f for f in avail if f["parent"] == e["table"]), None)
        if fk:
            avail.remove(fk)
            out.append((fk["from"], fk["to"]))
            continue
        cols = {c[0].lower(): c[0] for c in sc["columns"][jt]}
        if e["primary_key"] and all(k.lower() in cols for k in e["primary_key"]):
            out.append(([cols[k.lower()] for k in e["primary_key"]], list(e["primary_key"])))
        else:
            return None
    return out


def _ref_for(sc, table, cols, other):
    fk = next((f for f in sc["fks"].get(table, []) if f["from"] == cols), None)
    if fk and fk["parent"] == other["table"]:
        return fk["to"]
    if len(other["primary_key"]) == len(cols):
        return list(other["primary_key"])
    return fk["to"] if fk else list(other["primary_key"])


def _bind_fk(sc, r, ends, ents, used):
    """-> (owner end index, FK columns, referenced columns) or None."""
    e = [ents[end["entity"]] for end in ends]
    rid = _norm(r["id"])
    # 1) the name says which column: <Table>_<column>
    for i in (0, 1):
        t = e[i]["table"]
        prefix = _norm(ident(t))
        if not rid.startswith(prefix):
            continue
        rest = rid[len(prefix):]
        for c in sc["columns"][t]:
            if _norm(c[0]) == rest:
                return i, [c[0]], _ref_for(sc, t, [c[0]], e[1 - i])
        for f in sc["fks"].get(t, []):
            if _norm("_".join(f["from"])) == rest:
                return i, list(f["from"]), _ref_for(sc, t, f["from"], e[1 - i])
    # 2) the declared foreign key between the two tables
    for i in (0, 1):
        t, other = e[i]["table"], e[1 - i]
        for f in sc["fks"].get(t, []):
            if f["parent"] == other["table"] and (t, tuple(f["from"])) not in used:
                return i, list(f["from"]), list(f["to"])
    # 3) a column named like the other entity's key
    for i in (0, 1):
        t, other = e[i]["table"], e[1 - i]
        names = {c[0].lower(): c[0] for c in sc["columns"][t]}
        pk = other["primary_key"]
        if pk and all(k.lower() in names for k in pk) and (t != other["table"]):
            cols = [names[k.lower()] for k in pk]
            if (t, tuple(cols)) not in used:
                return i, cols, list(pk)
    return None


def load(path: str, db_path: str | None = None, warn=None) -> dict:
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = parse_plantuml(text)
    base = os.path.dirname(os.path.abspath(path))
    if db_path is None:
        rel = m["meta"].get("data")
        if not rel:
            raise ValueError(f"{path}: no \"' ercheck: data=<db>\" line; pass the database with --db")
        db_path = rel if os.path.isabs(rel) else os.path.normpath(os.path.join(base, rel))
    bound = bind(m, db_path, warn)
    stem = os.path.basename(path)
    stem = stem[: -len(".puml")] if stem.endswith(".puml") else os.path.splitext(stem)[0]
    return {"id": stem, "source": m["meta"].get("source", stem.split("__")[0]),
            "data": {"type": "sqlite", "path": os.path.abspath(db_path)},
            "entities": bound["entities"], "relationships": bound["relationships"],
            "_path": os.path.abspath(path), "_text": text}


def save(d: dict, path: str, db_path: str | None = None) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    db = db_path or d["data"]["path"]
    rel = os.path.relpath(os.path.abspath(db), os.path.dirname(os.path.abspath(path)))
    with open(path, "w", encoding="utf-8") as f:
        f.write(write_plantuml(d, rel))
