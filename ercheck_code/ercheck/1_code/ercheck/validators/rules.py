"""M1: rule-based checker.

Compares what the diagram declares with what the data shows: the most
instances one entity is in (max), entities that take no part (min), whether
FK values are keys of the linked entity, whether the declared key is unique,
and unmapped columns that look like foreign keys. Every finding comes with
evidence and a suggested fix.

If only a sample of each table is available, the reference and participation
checks use one-sided binomial tests against the sampling rate f instead of
fixed thresholds (see _ref_broken and _participation_violated). With the full
data f = 1 and they reduce to the plain rules. NaiveRuleValidator keeps the
fixed thresholds for comparison.
"""
from __future__ import annotations

import re

from scipy.stats import binom

from ..data import DataSource, rel_stats
from ..inject import affinity, col_type
from ..model import finding, rel_id, target_end, target_entity, target_link, target_rel
from .base import Validator


def _core(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _singular(s: str) -> str:
    for suf in ("ies", "es", "s"):
        if s.endswith(suf) and len(s) > len(suf) + 2:
            return s[: -len(suf)] + ("y" if suf == "ies" else "")
    return s


def _lcs(a: str, b: str) -> int:
    best = 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                best = max(best, cur[j])
        prev = cur
    return best


def _fmt(v) -> str:
    """Format a key tuple for messages: ('7',) -> 7, ('3', '7') -> (3, 7)."""
    if isinstance(v, tuple):
        return str(v[0]) if len(v) == 1 else "(" + ", ".join(map(str, v)) + ")"
    return str(v)


def name_score(col: str, key: str, ent: str) -> float:
    """How strongly a column name suggests it references ent.key (0..1)."""
    c, k, e = _core(col), _core(key), _singular(_core(ent))
    if c == k:
        return 1.0
    if len(k) > 2 and (c.endswith(k) or k.endswith(c)) and len(c) > 2:
        return 0.9
    if e and e in c:
        rest = c.replace(e, "", 1)
        # 'original_language_id' -> language is fine, 'rental_duration' -> rental is not
        if rest == "" or re.search(r"(id|no|code|key|ref|fk)$", rest):
            return 0.8
    stem = re.sub(r"(id|no|code|key|num)$", "", c)
    if len(stem) >= 3 and stem != c:  # only for id-like names such as 'dept_no'
        l = _lcs(stem, e)
        if l >= 3 and l / min(len(stem), len(e)) >= 0.75:
            return 0.6
    return 0.0


def key_name_score(col: str, ent: str) -> float:
    c, e = _core(col), _singular(_core(ent))
    if c in (e + "id", e + "no", e + "code", "id"):
        return 1.0
    if re.search(r"(id|no|code|key|num|tag|isbn)$", c):
        return 0.7
    return 0.0


class RuleValidator(Validator):
    name = "M1-rules"

    def __init__(self, containment: float = 0.9, ind_containment: float = 0.95,
                 name_threshold: float = 0.5, min_distinct: int = 2,
                 sample_aware: bool = True, alpha: float = 0.001, **kw):
        super().__init__(**kw)
        self.sample_aware = sample_aware
        self.alpha = alpha
        self.containment = containment
        self.ind_containment = ind_containment
        self.name_threshold = name_threshold
        self.min_distinct = min_distinct

    def check(self, d: dict, ds: DataSource) -> list[dict]:
        out = self._check_keys(d, ds)
        # an entity whose declared key is invalid is referenced through its repaired key
        keys = {e["name"]: e["primary_key"] for e in d["entities"]}
        for f in out:
            if f.get("fix"):
                keys[f["fix"]["entity"]] = f["fix"]["columns"]
            else:
                keys[f["target"].split(":", 1)[1]] = []
        for r in d["relationships"]:
            out += self._check_relationship(d, ds, r)
        out += self._find_missing(d, ds, keys)
        return out

    def _frac(self, ds, table):
        return ds.fraction(table) if self.sample_aware else 1.0

    def _ref_broken(self, ds, table, n_hit, n_vals):
        """Are the values (much) less often keys of `table` than sampling explains?"""
        if n_vals == 0:
            return False
        f = self._frac(ds, table)
        if f >= 0.999:
            return n_hit / n_vals < self.containment
        return n_vals >= 5 and binom.cdf(n_hit, n_vals, self.containment * f) < self.alpha

    def _ref_ok(self, ds, table, n_hit, n_vals, thr):
        """Do the values look like keys of `table` (allowing for sampling)?"""
        if n_vals == 0:
            return False
        f = self._frac(ds, table)
        if f >= 0.999:
            return n_hit / n_vals >= thr
        return n_hit / n_vals >= 0.5 * f and binom.cdf(n_hit, n_vals, thr * f) >= self.alpha

    def _participation_violated(self, ds, r, i, s):
        if s["n_missing"] == 0:
            return False
        own_fk_side = r["kind"] == "foreign_key" and i == 0  # NULL foreign keys: definite
        f = 1.0 if own_fk_side else self._frac(ds, r["table"])
        if f >= 0.999:
            return True
        return binom.sf(s["n_missing"] - 1, s["n_keys"], 1 - f) < self.alpha

    def _check_relationship(self, d, ds, r):
        st = rel_stats(ds, d, r)
        if None in st or st[0]["instances"] == 0:
            return []
        rid = r["id"]
        for i, end in enumerate(r["ends"]):
            etable = next((e["table"] for e in d["entities"] if e["name"] == end["entity"]), None)
            if (not (r["kind"] == "foreign_key" and i == 0)
                    and self._ref_broken(ds, etable, st[i]["n_hit"], st[i]["n_vals"])):
                fix = self._best_reference(d, ds, r, i)
                ev = (f"only {st[i]['containment']:.0%} of {r['table']}.{'+'.join(end['via'])} "
                      f"values are keys of {end['entity']}")
                if fix:
                    ev += f"; {fix['containment']:.0%} are keys of {fix['entity']}"
                    fix = {"op": "set_reference", "relationship": rid, "end": i,
                           "entity": fix["entity"], "ref": fix["ref"]}
                return [finding("WRONG_REFERENCE", target_rel(rid), ev, fix,
                                1 - st[i]["containment"])]
        out = []
        e0, e1 = r["ends"]
        reversed_ = (r["kind"] == "foreign_key" and e0["max"] == "N" and e1["max"] == "1"
                     and st[1]["obs_max"] > 1)
        if reversed_:
            out.append(finding(
                "CARDINALITY_REVERSED", target_rel(rid),
                f"{r['table']} holds the foreign key (each row references one {e1['entity']}), "
                f"but {e1['entity']} {_fmt(st[1]['worst'])} is referenced {st[1]['obs_max']} times; "
                f"the 1 and N sides are swapped",
                {"op": "swap_cardinality", "relationship": rid}))
        for i, end in enumerate(r["ends"]):
            s = st[i]
            fk_side = r["kind"] == "foreign_key" and i == 0  # max 1 by construction
            if not reversed_ and not fk_side and end["max"] == "1" and s["obs_max"] > 1:
                out.append(finding(
                    "CARDINALITY_TOO_STRICT", target_end(rid, i),
                    f"{s['n_over_one']} {end['entity']} entities take part more than once "
                    f"(e.g. {_fmt(s['worst'])} in {s['obs_max']} instances) but max is 1",
                    {"op": "set_max", "relationship": rid, "end": i, "value": "N"},
                    min(1.0, 0.5 + s["n_over_one"] / max(1, s["n_keys"]))))
            if end["min"] == 1 and self._participation_violated(ds, r, i, s):
                out.append(finding(
                    "PARTICIPATION_TOO_STRICT", target_end(rid, i),
                    f"{s['n_missing']} of {s['n_keys']} {end['entity']} entities "
                    f"take no part but participation is total",
                    {"op": "set_min", "relationship": rid, "end": i, "value": 0},
                    min(1.0, 0.5 + s["n_missing"] / max(1, s["n_keys"]))))
        return out

    def _best_reference(self, d, ds, r, i):
        end = r["ends"][i]
        vals = ds.distinct(r["table"], end["via"])
        best = None
        for e in d["entities"]:
            if e["name"] == end["entity"] or len(e["primary_key"]) != len(end["via"]):
                continue
            keys = ds.distinct(e["table"], e["primary_key"])
            if not keys or not vals:
                continue
            hit = len(vals & keys)
            c = hit / len(vals)
            # name evidence first, then fit (relative to sampling), then the tightest key set
            score = (max(name_score(v, k, e["name"]) for v, k in zip(end["via"], e["primary_key"])),
                     c / self._frac(ds, e["table"]), -len(keys))
            if self._ref_ok(ds, e["table"], hit, len(vals), self.containment) \
                    and (best is None or score > best[0]):
                best = (score, {"entity": e["name"], "ref": list(e["primary_key"]), "containment": c})
        return best[1] if best else None

    def _check_keys(self, d, ds):
        out = []
        for e in d["entities"]:
            pk = e["primary_key"]
            if not pk:
                continue
            n = ds.row_count(e["table"])
            vals = ds.values(e["table"], pk)
            nulls = sum(1 for v in vals if None in v)
            distinct = len({v for v in vals if None not in v})
            dups = (n - nulls) - distinct
            if dups == 0 and nulls == 0:
                continue
            fix_cols = self._candidate_key(d, ds, e)
            ev = f"key ({', '.join(pk)}) has {dups} duplicate and {nulls} null values in {n} rows"
            fix = None
            if fix_cols:
                ev += f"; ({', '.join(fix_cols)}) is unique"
                fix = {"op": "set_primary_key", "entity": e["name"], "columns": fix_cols}
            out.append(finding("INVALID_PRIMARY_KEY", target_entity(e["name"]), ev, fix,
                               min(1.0, 0.5 + (dups + nulls) / max(1, n))))
        return out

    def _is_key(self, ds, table, cols, n):
        vals = ds.values(table, cols)
        return all(None not in v for v in vals) and len(set(vals)) == n

    def _candidate_key(self, d, ds, e):
        t, n = e["table"], ds.row_count(e["table"])
        # 1) columns that other relationships use to reference this entity
        for r in d["relationships"]:
            for i, end in enumerate(r["ends"]):
                if end["entity"] != e["name"] or end["ref"] == e["primary_key"]:
                    continue
                if r["kind"] == "foreign_key" and i == 0:
                    continue
                if all(c in [a["name"] for a in e["attributes"]] for c in end["ref"]) \
                        and self._is_key(ds, t, end["ref"], n):
                    return list(end["ref"])
        cols = [a["name"] for a in e["attributes"]]
        fk_cols = {c for r in d["relationships"] for end in r["ends"][1:]
                   if r["table"] == t for c in end["via"]}

        def extend():  # declared key + one more column, FK columns first
            ranked = sorted(cols, key=lambda c: (-(c in fk_cols), -key_name_score(c, e["name"]),
                                                 cols.index(c)))
            for c in ranked:
                if c in e["primary_key"]:
                    continue
                cand = sorted(list(e["primary_key"]) + [c], key=cols.index)
                if self._is_key(ds, t, cand, n):
                    return cand
            return None

        # 2) weak entity: the key is the owner's key plus a partial key
        if e.get("weak") and e["primary_key"]:
            ext = extend()
            if ext:
                return ext
        # 3) single unique, non-null, id-like column (keys usually come first)
        singles = [c for c in cols if c not in fk_cols and self._is_key(ds, t, [c], n)]
        singles.sort(key=lambda c: (-key_name_score(c, e["name"]), cols.index(c)))
        if singles and key_name_score(singles[0], e["name"]) > 0:
            return [singles[0]]
        # 4) composite: extend the declared key; else any unique column
        if e["primary_key"]:
            ext = extend()
            if ext:
                return ext
        return [singles[0]] if singles else None

    def _find_missing(self, d, ds, keys):
        mapped = set()
        for r in d["relationships"]:
            for end in r["ends"]:
                for c in end["via"]:
                    mapped.add((r["table"], c))
        targets = [e for e in d["entities"] if len(keys[e["name"]]) == 1]
        out = []
        for c_ent in d["entities"]:
            t = c_ent["table"]
            for a in c_ent["attributes"]:
                col = a["name"]
                if (t, col) in mapped or col in (keys[c_ent["name"]] or c_ent["primary_key"]):
                    continue
                vals = ds.distinct(t, [col])
                if len(vals) < self.min_distinct:
                    continue
                best = None
                for p in targets:
                    k = keys[p["name"]][0]
                    if p["name"] == c_ent["name"] and k == col:
                        continue
                    ta, tb = affinity(a["type"]), col_type(p, k)
                    if ta != tb and "num" not in (ta, tb):
                        continue
                    s = name_score(col, k, p["name"])
                    if s < self.name_threshold:
                        continue
                    pkeys = ds.distinct(p["table"], [k])
                    hit = len(vals & pkeys)
                    cont = hit / len(vals)
                    if not self._ref_ok(ds, p["table"], hit, len(vals), self.ind_containment):
                        continue
                    score = (s, cont / self._frac(ds, p["table"]), -len(pkeys))
                    if best is None or score > best[0]:
                        best = (score, p, k, cont)
                if best:
                    _, p, k, cont = best
                    out.append(self._missing_finding(d, ds, c_ent, col, p, k, cont, best[0][0]))
        return out

    def _missing_finding(self, d, ds, c_ent, col, p, k, cont, s):
        own = c_ent["primary_key"] or ["rowid"]
        rel = {"id": rel_id(c_ent["table"], [col]), "name": f"{c_ent['table']}_{col}",
               "kind": "foreign_key", "identifying": False, "table": c_ent["table"],
               "attributes": [],
               "ends": [{"entity": c_ent["name"], "min": 0, "max": "1", "via": own, "ref": own},
                        {"entity": p["name"], "min": 0, "max": "N", "via": [col], "ref": [k]}]}
        st = rel_stats(ds, d, rel)
        if st[0] and st[1]:
            rel["ends"][0]["min"] = 1 if st[0]["n_missing"] == 0 else 0
            rel["ends"][1]["max"] = "N" if st[1]["obs_max"] > 1 else "1"
            rel["ends"][1]["min"] = 1 if st[1]["n_missing"] == 0 else 0
        return finding(
            "MISSING_RELATIONSHIP", target_link(c_ent["name"], [col], p["name"]),
            f"{cont:.0%} of {c_ent['table']}.{col} values are keys of {p['name']}.{k} "
            f"(name match {s:.1f}) but no relationship is drawn",
            {"op": "add_relationship", "relationship": rel}, round(0.5 * cont + 0.5 * s, 3))


class NaiveRuleValidator(RuleValidator):
    """M1 with fixed thresholds (no sampling correction), for comparison."""
    name = "M1-naive"

    def __init__(self, **kw):
        super().__init__(sample_aware=False, **kw)
