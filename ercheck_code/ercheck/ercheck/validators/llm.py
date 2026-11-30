"""M3: LLM validator + combined method (STARTER KIT - owner: Teammate 3).

For each diagram the program builds a prompt (error definitions + the diagram +
a few sample rows per table), sends it to a language model through its API,
parses the JSON answer into a standard report, drops findings that point at
things that don't exist (hallucinations), and records tokens and cost.
No human in the loop, so it is an automated method like M1 and M2.

Configuration (environment variables):
    ERCHECK_LLM_PROVIDER   anthropic | openai | ollama | dry-run       (default dry-run)
    ERCHECK_LLM_MODEL      model name, e.g. claude-haiku-5-5, gpt-4o-mini, llama3.1:8b
    ANTHROPIC_API_KEY / OPENAI_API_KEY   your key (never commit it!)
    ERCHECK_LLM_BASE_URL   for openai-compatible servers (ollama default http://localhost:11434/v1)
    ERCHECK_LLM_ROWS       sample rows per table shown in the prompt   (default 30)
    ERCHECK_LLM_FORMAT     plantuml | text: how the diagram is written in the prompt (default plantuml:
                           the diagram file itself; text adds which table columns each end maps to)
    ERCHECK_PRICE_IN / ERCHECK_PRICE_OUT  USD per million input/output tokens (look up current prices)
    ERCHECK_LLM_CACHE      folder for cached answers (default .llm_cache); reruns are free

Run:
    python -m ercheck validate --method m3 --cases dataset/cases --out dataset/reports/m3 --limit 20
    python -m ercheck validate --method combined --cases dataset/cases --out dataset/reports/combined

`dry-run` writes the prompts to the cache folder without calling anything, so
you can read exactly what the model would see before spending money.

TODO (Teammate 3) - your contribution:
  * improve the prompt (definitions, a worked example, step-by-step instructions)
  * compare models (a cheap one vs a strong one; a free local one)
  * compare prompt variants: PlantUML diagram vs text with column mapping, 10 vs 30 vs 100 sample rows
  * measure hallucination rate (report["dropped"]) and cost per diagram
  * finish the combined method (CombinedValidator) and its fix accuracy
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import time
import zlib
import urllib.error
import urllib.request

from ..data import q
from ..model import ERROR_TYPES, entity, finding, relationship, rel_id
from .base import Validator

DEFINITIONS = """\
You check an ER diagram against sample data from the database it describes.
The diagram is PlantUML Chen notation. Each line "R -(min,max)- E" connects relationship R
to entity E. (min,max) is "look-here" notation: how many instances of R ONE entity E takes
part in. min 0 = partial (single line -), 1 = total (double line =); max 1 or N.
end0 is the FIRST line for a relationship in the diagram, end1 the second.
Entities map to tables of the same name. A relationship named after a table is an M:N
relationship stored in that table; a relationship named <Table>_<column> is stored as that
foreign-key column. <<key>> marks the primary key.

Report only these error types:
- CARDINALITY_TOO_STRICT: an end has max 1, but the data shows an entity taking part several times.
  target: rel:<relationship id>:end<0 or 1>
- CARDINALITY_REVERSED: in a foreign-key relationship the 1 and N sides are swapped
  (end0 owns the foreign key, so end0 should have max 1). target: rel:<relationship id>
- PARTICIPATION_TOO_STRICT: an end has min 1, but some entities take no part. target: rel:<id>:end<i>
- INVALID_PRIMARY_KEY: the declared key of an entity has duplicate or null values in the data.
  target: entity:<entity name>
- MISSING_RELATIONSHIP: a column clearly references another entity's key, but no relationship is drawn.
  target: link:<Entity>(<column>)-><ReferencedEntity>
- WRONG_REFERENCE: a relationship points at the wrong entity (its values are not that entity's keys).
  target: rel:<relationship id>

The diagram may be correct (no errors) or contain one or more errors.
Sample rows are only a sample: do not report an error unless the evidence is clear.

Answer with JSON only, no other text:
{"findings": [{"type": "...", "target": "...", "evidence": "short reason",
               "confidence": 0.0-1.0, "fix": {...optional...}}]}
Optional fixes: {"op":"set_reference","entity":"<correct entity>","ref":["<its key>"]} for WRONG_REFERENCE,
{"op":"set_primary_key","columns":["..."]} for INVALID_PRIMARY_KEY.
"""


# v2 adds a step-by-step checklist and one worked example (v1 = definitions only)
CHECKLIST = """\
Work through these checks silently, then output only the JSON:
1. For each relationship and each of its two lines, find the most instances one entity of
   that line takes part in (count in the sample data). More than one but max is 1 -> error.
2. Look for entities that take part in no instance. If min is 1 -> error. The sample may not
   contain every row (compare "showing" with "rows total"): for participation and
   reference problems, report only when the evidence is strong despite the sampling.
3. Check that each entity's <<key>> has no duplicate or empty values.
4. Check that each relationship's foreign-key values are keys of the entity it connects to.
5. Look for attributes that hold another entity's keys (by meaning and by values): they
   should have been drawn as relationships.
"""

EXAMPLE = """\
EXAMPLE (a different database, for illustration only)
DIAGRAM
@startchen
entity Dept {
  dept_id <<key>>
}
entity Emp {
  emp_id <<key>>
  name
  boss_id
}
relationship Emp_dept_id {
}
Emp_dept_id =(1,1)= Emp
Emp_dept_id =(1,1)= Dept
@endchen
SAMPLE DATA
TABLE Dept (3 rows total, showing 3)
dept_id
1
2
3
TABLE Emp (5 rows total, showing 5)
emp_id,name,dept_id,boss_id
1,Ann,1,
2,Bo,1,1
3,Cy,2,1
4,Di,2,2
5,Ed,,2
ANSWER
{"findings": [
 {"type": "CARDINALITY_TOO_STRICT", "target": "rel:Emp_dept_id:end1", "evidence": "Dept 1 has employees 1 and 2", "confidence": 0.95},
 {"type": "PARTICIPATION_TOO_STRICT", "target": "rel:Emp_dept_id:end1", "evidence": "Dept 3 has no employees", "confidence": 0.9},
 {"type": "PARTICIPATION_TOO_STRICT", "target": "rel:Emp_dept_id:end0", "evidence": "Ed has no department", "confidence": 0.95},
 {"type": "MISSING_RELATIONSHIP", "target": "link:Emp(boss_id)->Emp", "evidence": "boss_id holds emp_id values (the manager)", "confidence": 0.85}
]}
END OF EXAMPLE
"""


# ------------------------------------------------------------- prompt
def diagram_text(d: dict) -> str:
    lines = ["ENTITIES"]
    for e in d["entities"]:
        attrs = ", ".join(f"{a['name']}:{a['type'] or '?'}" for a in e["attributes"])
        weak = " (weak)" if e.get("weak") else ""
        lines.append(f"- {e['name']}{weak}  key=({', '.join(e['primary_key'])})  attributes: {attrs}")
    lines.append("RELATIONSHIPS")
    for r in d["relationships"]:
        e0, e1 = r["ends"]
        extra = f" attributes: {', '.join(r['attributes'])}" if r["attributes"] else ""
        lines.append(
            f"- {r['id']} [{r['kind']}, stored in table {r['table']}]{extra}\n"
            f"    end0: {e0['entity']} (min {e0['min']}, max {e0['max']})  via {r['table']}.{'+'.join(e0['via'])} -> {e0['entity']}.{'+'.join(e0['ref'])}\n"
            f"    end1: {e1['entity']} (min {e1['min']}, max {e1['max']})  via {r['table']}.{'+'.join(e1['via'])} -> {e1['entity']}.{'+'.join(e1['ref'])}")
    return "\n".join(lines)


def diagram_plantuml(d: dict) -> str:
    from ..plantuml import write_plantuml
    text = d.get("_text") or write_plantuml(d)
    return "\n".join(l for l in text.splitlines() if not l.strip().startswith("'"))


def sample_text(d: dict, ds, rows: int) -> str:
    tables = sorted({e["table"] for e in d["entities"]} | {r["table"] for r in d["relationships"]})
    out = []
    for t in tables:
        try:
            cols = [c[0] for c in ds.columns(t)]
            n = ds.row_count(t)
            # same rows every run (reproducible prompts, cache hits)
            rowids = [r[0] for r in ds.conn.execute(f"SELECT rowid FROM {q(t)}")]
            pick = sorted(random.Random(zlib.crc32(t.encode())).sample(rowids, min(rows, len(rowids))))
            data = [ds.conn.execute(f"SELECT * FROM {q(t)} WHERE rowid = ?", (rid,)).fetchone()
                    for rid in pick]
        except Exception:
            continue
        out.append(f"TABLE {t} ({n} rows total, showing {len(data)})")
        out.append(",".join(cols))
        for row in data:
            out.append(",".join("" if v is None else str(v)[:40].replace(",", ";") for v in row))
    return "\n".join(out)


def build_prompt(d: dict, ds, rows: int, fmt: str, version: str = "v2") -> str:
    diag = diagram_text(d) if fmt == "text" else diagram_plantuml(d)
    head = DEFINITIONS if version == "v1" else f"{DEFINITIONS}\n{CHECKLIST}\n{EXAMPLE}"
    return f"{head}\nYOUR TASK\nDIAGRAM\n{diag}\n\nSAMPLE DATA\n{sample_text(d, ds, rows)}\n"


# ---------------------------------------------------------- providers
def _post(url, headers, body, retries=3):
    data = json.dumps(body).encode()
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers={"content-type": "application/json", **headers})
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:300]
            if e.code in (429, 500, 502, 503, 529) and attempt < retries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(f"HTTP {e.code}: {msg}") from None
    raise RuntimeError("request failed")


def call_llm(prompt: str, provider: str, model: str) -> tuple[str, int, int]:
    """Returns (answer text, input tokens, output tokens)."""
    if provider == "anthropic":
        key = os.environ["ANTHROPIC_API_KEY"]
        r = _post("https://api.anthropic.com/v1/messages",
                  {"x-api-key": key, "anthropic-version": "2023-06-01"},
                  {"model": model, "max_tokens": 2000, "temperature": 0,
                   "messages": [{"role": "user", "content": prompt}]})
        text = "".join(b.get("text", "") for b in r["content"])
        return text, r["usage"]["input_tokens"], r["usage"]["output_tokens"]
    if provider in ("openai", "ollama"):
        base = os.environ.get("ERCHECK_LLM_BASE_URL",
                              "http://localhost:11434/v1" if provider == "ollama" else "https://api.openai.com/v1")
        headers = {"authorization": f"Bearer {os.environ.get('OPENAI_API_KEY', 'ollama')}"}
        r = _post(f"{base}/chat/completions", headers,
                  {"model": model, "temperature": 0, "messages": [{"role": "user", "content": prompt}]})
        u = r.get("usage", {})
        return r["choices"][0]["message"]["content"], u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
    raise ValueError(f"unknown provider {provider}")


# ------------------------------------------------------------ parsing
def extract_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"findings": []}
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"findings": []}


def target_exists(d: dict, etype: str, target: str) -> bool:
    """Reject hallucinated targets (objects that are not in the diagram)."""
    try:
        if etype in ("CARDINALITY_TOO_STRICT", "PARTICIPATION_TOO_STRICT"):
            _, rid, endk = target.split(":")
            return relationship(d, rid) is not None and endk in ("end0", "end1")
        if etype in ("CARDINALITY_REVERSED", "WRONG_REFERENCE"):
            kind, rid = target.split(":")
            return kind == "rel" and relationship(d, rid) is not None
        if etype == "INVALID_PRIMARY_KEY":
            return target.startswith("entity:") and entity(d, target.split(":", 1)[1]) is not None
        if etype == "MISSING_RELATIONSHIP":
            m = re.fullmatch(r"link:(.+)\((.+)\)->(.+)", target)
            if not m:
                return False
            child = entity(d, m.group(1))
            return (child is not None and entity(d, m.group(3)) is not None
                    and m.group(2) in [a["name"] for a in child["attributes"]])
    except ValueError:
        return False
    return False


def default_fix(d: dict, etype: str, target: str, llm_fix: dict | None) -> dict | None:
    llm_fix = llm_fix if isinstance(llm_fix, dict) else {}
    if etype in ("CARDINALITY_TOO_STRICT", "PARTICIPATION_TOO_STRICT"):
        _, rid, endk = target.split(":")
        if etype == "CARDINALITY_TOO_STRICT":
            return {"op": "set_max", "relationship": rid, "end": int(endk[3:]), "value": "N"}
        return {"op": "set_min", "relationship": rid, "end": int(endk[3:]), "value": 0}
    if etype == "CARDINALITY_REVERSED":
        return {"op": "swap_cardinality", "relationship": target.split(":")[1]}
    if etype == "WRONG_REFERENCE" and llm_fix.get("entity") and entity(d, llm_fix["entity"]):
        ref = llm_fix.get("ref") or entity(d, llm_fix["entity"])["primary_key"]
        return {"op": "set_reference", "relationship": target.split(":")[1], "end": 1,
                "entity": llm_fix["entity"], "ref": list(ref)}
    if etype == "INVALID_PRIMARY_KEY" and llm_fix.get("columns"):
        return {"op": "set_primary_key", "entity": target.split(":", 1)[1], "columns": list(llm_fix["columns"])}
    if etype == "MISSING_RELATIONSHIP":
        m = re.fullmatch(r"link:(.+)\((.+)\)->(.+)", target)
        child, col, parent = entity(d, m.group(1)), m.group(2), entity(d, m.group(3))
        own = child["primary_key"] or ["rowid"]
        if len(parent["primary_key"]) != 1:
            return None
        return {"op": "add_relationship", "relationship": {
            "id": rel_id(child["table"], [col]), "name": f"{child['table']}_{col}", "kind": "foreign_key",
            "identifying": False, "table": child["table"], "attributes": [],
            "ends": [{"entity": child["name"], "min": 0, "max": "1", "via": own, "ref": own},
                     {"entity": parent["name"], "min": 0, "max": "N", "via": [col],
                      "ref": list(parent["primary_key"])}]}}
    return None


# ---------------------------------------------------------- validator
class LLMValidator(Validator):
    name = "M3-llm"

    def __init__(self, provider=None, model=None, rows=None, fmt=None, prompt=None, cache=None,
                 tag: str = "", **kw):
        super().__init__(**kw)
        env = os.environ.get
        self.provider = provider or env("ERCHECK_LLM_PROVIDER", "dry-run")
        self.model = model or env("ERCHECK_LLM_MODEL", "")
        self.rows = int(rows or env("ERCHECK_LLM_ROWS", "30"))
        self.fmt = fmt or env("ERCHECK_LLM_FORMAT", "plantuml")
        self.prompt_version = prompt or env("ERCHECK_LLM_PROMPT", "v2")
        self.price_in = float(env("ERCHECK_PRICE_IN", "0"))
        self.price_out = float(env("ERCHECK_PRICE_OUT", "0"))
        self.cache = cache or env("ERCHECK_LLM_CACHE", ".llm_cache")
        if self.provider != "dry-run" and not self.model:
            raise SystemExit("set ERCHECK_LLM_MODEL (see HANDOFF_M3.md)")
        base = "M3-llm" if self.provider == "dry-run" else f"M3-{self.model}"
        self.name = base + (f"-{tag}" if tag else "")
        self.last = {}

    def check(self, d, ds):
        prompt = build_prompt(d, ds, self.rows, self.fmt, self.prompt_version)
        key = hashlib.sha256(f"{self.provider}|{self.model}|{prompt}".encode()).hexdigest()[:24]
        os.makedirs(self.cache, exist_ok=True)
        cpath = os.path.join(self.cache, f"{d['id']}_{key}.json")
        if os.path.exists(cpath):
            with open(cpath) as f:
                cached = json.load(f)
            text, tin, tout = cached["answer"], cached["in"], cached["out"]
        elif self.provider == "dry-run":
            with open(cpath.replace(".json", ".prompt.txt"), "w") as f:
                f.write(prompt)
            text, tin, tout = '{"findings": []}', len(prompt) // 4, 0
        else:
            text, tin, tout = call_llm(prompt, self.provider, self.model)
            with open(cpath, "w") as f:
                json.dump({"answer": text, "in": tin, "out": tout, "model": self.model}, f)
        self.last = {"tokens_in": tin, "tokens_out": tout,
                     "cost_usd": (tin * self.price_in + tout * self.price_out) / 1e6, "dropped": 0}
        findings, seen = [], set()
        for f in extract_json(text).get("findings", []):
            et, tg = str(f.get("type", "")), str(f.get("target", ""))
            if et not in ERROR_TYPES or not target_exists(d, et, tg) or (et, tg) in seen:
                self.last["dropped"] += 1
                continue
            seen.add((et, tg))
            conf = f.get("confidence", 0.5)
            try:
                conf = float(conf)
            except (TypeError, ValueError):
                conf = 0.5
            findings.append(finding(et, tg, str(f.get("evidence", ""))[:300],
                                    default_fix(d, et, tg, f.get("fix")), max(0.0, min(1.0, conf))))
        return findings

    def validate(self, diagram):
        rep = super().validate(diagram)
        rep.update({k: v for k, v in self.last.items()})
        return rep


class CombinedValidator(Validator):
    """M1's exact data checks + the LLM for what rules cannot see.

    Strategies (ERCHECK_COMBINE or strategy=...):
      missing  (default) every M1 finding, plus LLM MISSING_RELATIONSHIP findings
               M1 did not report: meaning-based links such as ReportsTo -> Employee.
      new-objects  every M1 finding, plus any LLM finding about a relationship or
               entity M1 said nothing about.
    """
    name = "Combined-M1+LLM"

    def __init__(self, strategy: str | None = None, tag: str = "", llm_kw: dict | None = None, **kw):
        super().__init__(**kw)
        from .rules import RuleValidator
        self.m1 = RuleValidator(**kw)
        self.llm = LLMValidator(**(llm_kw or {}), **kw)
        self.strategy = strategy or os.environ.get("ERCHECK_COMBINE", "missing")
        self.name = f"Combined-{self.strategy}" + (f"-{tag}" if tag else "")
        self.last = {}

    def check(self, d, ds):
        from ..model import target_object
        base = self.m1.check(d, ds)
        have = {(f["type"], f["target"]) for f in base}
        objs = {target_object(f["target"]) for f in base}
        llm = self.llm.check(d, ds)
        if self.strategy == "new-objects":
            extra = [f for f in llm if target_object(f["target"]) not in objs]
        else:
            extra = [f for f in llm
                     if f["type"] == "MISSING_RELATIONSHIP" and (f["type"], f["target"]) not in have]
        self.last = self.llm.last
        return base + extra

    def validate(self, diagram):
        rep = super().validate(diagram)
        rep.update(self.last)
        return rep
