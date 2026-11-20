"""Tests for the M2 (ML) and M3 (LLM) starter kits.  Run:  python -m pytest -q"""
import json
import os

import pytest

from ercheck.convert import convert_all
from ercheck.evaluate import evaluate
from ercheck.inject import build_dataset
from ercheck.model import load_diagram
from ercheck.toy import make_toy
from ercheck.validators import llm
from ercheck.validators.ml import crossval


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    root = tmp_path_factory.mktemp("ws2")
    make_toy(str(root / "dbs"))
    convert_all(str(root / "dbs"), str(root / "clean"))
    build_dataset(str(root / "clean"), str(root), per_db=12, seed=3)
    return root


def test_m2_crossval_runs_and_beats_chance(ws):
    crossval(str(ws / "cases"), str(ws / "m2"))
    res = evaluate(str(ws / "cases"), [str(ws / "m2")])["results"]["M2-ml"]
    assert res["n_diagrams"] == 7 * 12
    assert res["finding"]["f1"] > 0.5


def test_m3_parses_answer_and_drops_hallucinations(ws, monkeypatch, tmp_path):
    case = sorted(p for p in os.listdir(ws / "cases") if p.endswith(".diagram.json"))[0]
    d = load_diagram(str(ws / "cases" / case))
    rid = d["relationships"][0]["id"]
    answer = {"findings": [
        {"type": "CARDINALITY_REVERSED", "target": f"rel:{rid}", "evidence": "x", "confidence": 0.9},
        {"type": "CARDINALITY_REVERSED", "target": "rel:R_does_not_exist", "evidence": "made up"},
        {"type": "NOT_A_TYPE", "target": f"rel:{rid}"},
    ]}
    monkeypatch.setenv("ERCHECK_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ERCHECK_LLM_MODEL", "test-model")
    monkeypatch.setenv("ERCHECK_LLM_CACHE", str(tmp_path))
    monkeypatch.setenv("ERCHECK_PRICE_IN", "1.0")
    monkeypatch.setattr(llm, "call_llm", lambda p, prov, m: ("Sure!\n" + json.dumps(answer), 1000, 100))
    rep = llm.LLMValidator().validate(d)
    assert [(f["type"], f["target"]) for f in rep["findings"]] == [("CARDINALITY_REVERSED", f"rel:{rid}")]
    assert rep["dropped"] == 2
    assert rep["findings"][0]["fix"] == {"op": "swap_cardinality", "relationship": rid}
    assert abs(rep["cost_usd"] - 0.001) < 1e-9
    # second run is served from the cache (no API call)
    monkeypatch.setattr(llm, "call_llm", lambda *a: (_ for _ in ()).throw(AssertionError("called")))
    assert llm.LLMValidator().validate(d)["findings"] == rep["findings"]


def test_prompt_is_reproducible(ws):
    from ercheck.data import DataSource
    from ercheck.model import data_path
    case = sorted(p for p in os.listdir(ws / "cases") if p.endswith(".diagram.json"))[0]
    d = load_diagram(str(ws / "cases" / case))
    ds = DataSource(data_path(d))
    assert llm.build_prompt(d, ds, 20, "text") == llm.build_prompt(d, ds, 20, "text")
