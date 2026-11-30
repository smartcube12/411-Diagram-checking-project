"""Base class for the checking methods, and a helper that runs one over a folder.

A method subclasses Validator and implements check(diagram, ds), returning a
list of findings. validate() adds timing and builds the report.
"""
from __future__ import annotations

import os
import sys
import time

from ..data import DataSource
from ..model import data_path, diagram_files, load_diagram, new_report, save_json


class Validator:
    name = "base"

    def __init__(self, sample_rows: int | None = None, seed: int = 0, cache_data: bool = True):
        self.sample_rows = sample_rows
        self.seed = seed
        self.cache_data = cache_data
        self._ds_cache: dict = {}

    def check(self, diagram: dict, ds: DataSource) -> list[dict]:
        raise NotImplementedError

    def data(self, diagram: dict) -> DataSource:
        path = data_path(diagram)
        key = (path, self.sample_rows, self.seed)
        if not self.cache_data:
            return DataSource(path, self.sample_rows, self.seed)
        if key not in self._ds_cache:
            self._ds_cache[key] = DataSource(path, self.sample_rows, self.seed)
        return self._ds_cache[key]

    def validate(self, diagram: dict | str) -> dict:
        if isinstance(diagram, str):
            diagram = load_diagram(diagram)
        rep = new_report(diagram["id"], self.name)
        t0 = time.perf_counter()
        ds = self.data(diagram)
        rep["findings"] = self.check(diagram, ds)
        rep["runtime_sec"] = round(time.perf_counter() - t0, 5)
        rep["valid"] = not rep["findings"]
        if not self.cache_data:
            ds.close()
        return rep


def run_validator(v: Validator, cases_dir: str, out_dir: str, limit: int | None = None,
                  ids: set | None = None) -> int:
    files = diagram_files(cases_dir)
    if ids is not None:
        files = [f for f in files if os.path.basename(f)[: -len(".puml")] in ids]
    if limit:
        files = files[:limit]
    os.makedirs(out_dir, exist_ok=True)
    for i, f in enumerate(files, 1):
        rep = v.validate(f)
        save_json(rep, os.path.join(out_dir, f"{rep['diagram_id']}.report.json"))
        if i % 50 == 0 or i == len(files):
            print(f"  {v.name}: {i}/{len(files)}", file=sys.stderr)
    return len(files)
