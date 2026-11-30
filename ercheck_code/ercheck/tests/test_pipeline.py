"""End-to-end tests on the toy databases (python -m pytest -q)."""
import copy
import os

import pytest

from ercheck.convert import convert_all
from ercheck.evaluate import evaluate
from ercheck.inject import build_dataset
from ercheck.model import apply_fix, load_diagram, relationship
from ercheck.toy import make_toy
from ercheck.validators.base import run_validator
from ercheck.validators.rules import RuleValidator, name_score


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    root = tmp_path_factory.mktemp("ws")
    make_toy(str(root / "dbs"))
    convert_all(str(root / "dbs"), str(root / "clean"))
    build_dataset(str(root / "clean"), str(root), per_db=15, seed=1)
    run_validator(RuleValidator(), str(root / "cases"), str(root / "reports"))
    return root


def test_convert_finds_junction_weak_and_self_reference(ws):
    d = load_diagram(str(ws / "clean" / "company.puml"))
    kinds = {r["id"]: r["kind"] for r in d["relationships"]}
    assert kinds["works_on"] == "junction"
    assert next(e for e in d["entities"] if e["name"] == "dependent")["weak"]
    mgr = relationship(d, "employee_manager_id")
    assert [e["entity"] for e in mgr["ends"]] == ["employee", "employee"]


def test_clean_diagrams_are_valid(ws):
    v = RuleValidator()
    for f in os.listdir(ws / "clean"):
        rep = v.validate(str(ws / "clean" / f))
        assert rep["valid"], (f, rep["findings"])


def test_every_case_has_label(ws):
    cases = os.listdir(ws / "cases")
    diagrams = {c.split(".")[0] for c in cases if c.endswith(".puml")}
    labels = {c.split(".")[0] for c in cases if c.endswith(".label.json")}
    assert diagrams == labels and len(diagrams) == 7 * 15


def test_m1_scores(ws):
    res = evaluate(str(ws / "cases"), [str(ws / "reports")])["results"]["M1-rules"]
    assert res["diagram"]["false_alarm_rate"] == 0.0
    assert res["finding"]["precision"] > 0.95
    assert res["finding"]["recall"] > 0.85
    for t in ("CARDINALITY_TOO_STRICT", "INVALID_PRIMARY_KEY", "WRONG_REFERENCE"):
        assert res["per_type"][t]["f1"] > 0.95 or res["per_type"][t]["support"] == 0


def test_fix_roundtrip(ws):
    d = load_diagram(str(ws / "clean" / "library.puml"))
    r = d["relationships"][0]
    before = copy.deepcopy(r["ends"])
    assert apply_fix(d, {"op": "swap_cardinality", "relationship": r["id"]})
    assert apply_fix(d, {"op": "swap_cardinality", "relationship": r["id"]})
    assert r["ends"] == before


def test_name_score():
    assert name_score("ArtistId", "ArtistId", "Artist") == 1.0
    assert name_score("original_language_id", "language_id", "language") > 0.5
    assert name_score("rental_duration", "rental_id", "rental") == 0.0


def test_sample_aware_m1_has_no_false_alarms_on_samples(ws):
    """With 50 sampled rows per table, correct diagrams must stay valid
    (the fixed-threshold version flags almost all of them)."""
    from ercheck.validators.rules import NaiveRuleValidator
    aware, naive = RuleValidator(sample_rows=50), NaiveRuleValidator(sample_rows=50)
    clean = [str(ws / "clean" / f) for f in sorted(os.listdir(ws / "clean"))]
    assert all(aware.validate(f)["valid"] for f in clean)
    assert sum(not naive.validate(f)["valid"] for f in clean) >= len(clean) // 2
