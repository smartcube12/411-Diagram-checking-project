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
    case = sorted(p for p in os.listdir(ws / "cases") if p.endswith(".puml"))[0]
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
    case = sorted(p for p in os.listdir(ws / "cases") if p.endswith(".puml"))[0]
    d = load_diagram(str(ws / "cases" / case))
    ds = DataSource(data_path(d))
    assert llm.build_prompt(d, ds, 20, "text") == llm.build_prompt(d, ds, 20, "text")


def test_llm_experiments_end_to_end_with_simulated_model(ws, monkeypatch, tmp_path):
    """The whole variants + combined pipeline, with a fake model that only
    makes up one finding per diagram and uses 1000 + 50 tokens per call."""
    from ercheck import llm_experiments

    def fake(prompt, provider, model):
        return json.dumps({"findings": [{"type": "WRONG_REFERENCE", "target": "rel:nope"}]}), 1000, 50

    monkeypatch.setattr(llm, "call_llm", fake)
    monkeypatch.setenv("ERCHECK_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ERCHECK_LLM_MODEL", "fake")
    monkeypatch.setenv("ERCHECK_PRICE_IN", "0.10")
    monkeypatch.setenv("ERCHECK_PRICE_OUT", "0.50")
    text = llm_experiments.run(str(ws / "cases"), str(tmp_path), per_source=2,
                               variants=["base", "rows10"])
    assert "M3-fake-base" in text and "Combined-missing" in text and "Combined-new-objects" in text
    import csv as _csv
    rows = {r["method"]: r for r in _csv.DictReader(open(tmp_path / "llm_variants.csv"))}
    assert int(rows["M3-fake-base"]["dropped"]) == 14          # one made-up finding per diagram
    assert abs(float(rows["M3-fake-base"]["cost"]) - 14 * (1000 * 0.10 + 50 * 0.50) / 1e6) < 1e-9
    # combined = M1 + nothing valid from the fake model, so it scores exactly like M1
    assert rows["Combined-missing"]["f1"] == rows["M1-rules"]["f1"]
