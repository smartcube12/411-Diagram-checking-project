"""SQLite access, plus the per-relationship counts the other modules use."""
from __future__ import annotations

import random
import re
import sqlite3
import zlib
from collections import defaultdict


def q(name: str) -> str:
    """Quote an SQLite identifier (handles spaces, e.g. "Order Details")."""
    return '"' + str(name).replace('"', '""') + '"'


def norm(v):
    """Normalise a value so 1, 1.0 and '1' compare equal across tables."""
    if v is None:
        return None
    if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v).strip()
    if _INTLIKE.match(s):
        return str(int(float(s)))
    return s


_INTLIKE = re.compile(r"^-?\d+(\.0+)?$")


class DataSource:
    """Wraps one SQLite database.

    sample_rows: if given, every table is replaced by a random sample of at
    most this many rows (each table sampled independently, like a real data
    extract). Used for the "how much data does each method need" experiment.
    """

    def __init__(self, path: str, sample_rows: int | None = None, seed: int = 0):
        self.path = path
        src = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        src.text_factory = lambda b: b.decode("utf-8", "replace")
        # keep the full table sizes so a sampled run can tell "missing because
        # of sampling" apart from "really missing"
        self.full_counts = {r[0]: src.execute(f"SELECT count(*) FROM {q(r[0])}").fetchone()[0]
                            for r in src.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                                 "AND name NOT LIKE 'sqlite_%'")}
        self.sampled = bool(sample_rows)
        if sample_rows:
            self.conn = self._sample(src, sample_rows, seed)
            src.close()
        else:
            self.conn = src
        self._distinct: dict = {}
        self._pairs: dict = {}
        self._count: dict = {}

    @staticmethod
    def _sample(src, n, seed):
        mem = sqlite3.connect(":memory:")
        mem.text_factory = src.text_factory
        rows = src.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        for name, sql in rows:
            try:
                mem.execute(sql)
            except sqlite3.Error:
                cols = [c[1] for c in src.execute(f"PRAGMA table_info({q(name)})")]
                mem.execute(f"CREATE TABLE {q(name)} ({', '.join(q(c) for c in cols)})")
            try:
                rowids = [r[0] for r in src.execute(f"SELECT rowid FROM {q(name)}")]
            except sqlite3.Error:
                continue
            rng = random.Random(seed * 1000003 + zlib.crc32(name.encode()))
            keep = rowids if len(rowids) <= n else rng.sample(rowids, n)
            cols = [c[1] for c in src.execute(f"PRAGMA table_info({q(name)})")]
            ph = ",".join("?" * len(cols))
            for i in range(0, len(keep), 500):
                chunk = keep[i:i + 500]
                data = src.execute(
                    f"SELECT {', '.join(q(c) for c in cols)} FROM {q(name)} "
                    f"WHERE rowid IN ({','.join('?' * len(chunk))})", chunk).fetchall()
                mem.executemany(f"INSERT INTO {q(name)} VALUES ({ph})", data)
        mem.commit()
        return mem

    def tables(self) -> list[str]:
        return [r[0] for r in self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]

    def columns(self, table: str) -> list[tuple]:
        """(name, declared type, not_null, pk_position) for each column."""
        return [(c[1], c[2] or "", bool(c[3]), c[5])
                for c in self.conn.execute(f"PRAGMA table_info({q(table)})")]

    def foreign_keys(self, table: str) -> list[dict]:
        groups = defaultdict(list)
        for row in self.conn.execute(f"PRAGMA foreign_key_list({q(table)})"):
            fid, seq, parent, frm, to = row[0], row[1], row[2], row[3], row[4]
            groups[fid].append((seq, parent, frm, to))
        out = []
        for fid in sorted(groups):
            items = sorted(groups[fid])
            out.append({"parent": items[0][1], "from": [i[2] for i in items],
                        "to": [i[3] for i in items]})
        return out

    def fraction(self, table: str | None) -> float:
        """Share of the table's rows present (1.0 for complete data)."""
        if not self.sampled or not table:
            return 1.0
        full = self.full_counts.get(table, 0)
        return min(1.0, self.row_count(table) / full) if full else 1.0

    def row_count(self, table: str) -> int:
        if table not in self._count:
            self._count[table] = self.conn.execute(f"SELECT count(*) FROM {q(table)}").fetchone()[0]
        return self._count[table]

    def _select(self, table, cols):
        sel = ", ".join(q(c) if c != "rowid" else "rowid" for c in cols)
        return self.conn.execute(f"SELECT {sel} FROM {q(table)}")

    def distinct(self, table: str, cols: list[str]) -> set:
        """Distinct non-null value tuples of cols."""
        key = (table, tuple(cols))
        if key not in self._distinct:
            s = set()
            for row in self._select(table, cols):
                if any(v is None for v in row):
                    continue
                s.add(tuple(norm(v) for v in row))
            self._distinct[key] = s
        return self._distinct[key]

    def values(self, table: str, cols: list[str]) -> list:
        """All value tuples (including nulls) of cols, in table order."""
        return [tuple(norm(v) for v in row) for row in self._select(table, cols)]

    def pairs(self, table: str, a: list[str], b: list[str]) -> set:
        """Distinct (a-tuple, b-tuple) pairs where both are fully non-null."""
        key = (table, tuple(a), tuple(b))
        if key not in self._pairs:
            s = set()
            na = len(a)
            for row in self._select(table, list(a) + list(b)):
                if any(v is None for v in row):
                    continue
                row = tuple(norm(v) for v in row)
                s.add((row[:na], row[na:]))
            self._pairs[key] = s
        return self._pairs[key]

    def close(self):
        self.conn.close()


def end_table(d: dict, end: dict) -> str | None:
    for e in d["entities"]:
        if e["name"] == end["entity"]:
            return e.get("table", e["name"])
    return None


def rel_stats(ds: DataSource, d: dict, rel: dict) -> list[dict]:
    """Observed behaviour of each end of a binary relationship.

    For end i returns:
      instances    number of relationship instances (distinct pairs)
      obs_max      most instances any one entity of end i takes part in
      n_over_one   how many entities of end i are in more than one instance
      worst        example value with the most instances
      coverage     share of end i's entities that take part (participation)
      n_missing    how many entities take no part
      containment  share of via values that are real keys of end i's entity
      n_keys       number of entities of end i
    """
    table = rel["table"]
    e0, e1 = rel["ends"]
    try:
        pairs = ds.pairs(table, e0["via"], e1["via"])
    except sqlite3.Error:
        return [None, None]
    out = []
    for i, end in enumerate((e0, e1)):
        per = defaultdict(set)
        for p in pairs:
            per[p[i]].add(p[1 - i])
        vals = set(per)
        if per:
            # ties go to the smallest value so the example in the evidence is stable
            worst = min(per, key=lambda k: (-len(per[k]), k))
            obs_max = len(per[worst])
        else:
            worst, obs_max = None, 0
        etable = end_table(d, end)
        try:
            keys = ds.distinct(etable, end["ref"]) if etable else set()
        except sqlite3.Error:
            keys = set()
        hit = vals & keys
        out.append({
            "instances": len(pairs),
            "obs_max": obs_max,
            "n_over_one": sum(1 for v in per.values() if len(v) > 1),
            "worst": worst,
            "coverage": (len(hit) / len(keys)) if keys else 1.0,
            "n_missing": len(keys - vals),
            "containment": (len(hit) / len(vals)) if vals else 1.0,
            "n_vals": len(vals),
            "n_hit": len(hit),
            "n_keys": len(keys),
        })
    return out
