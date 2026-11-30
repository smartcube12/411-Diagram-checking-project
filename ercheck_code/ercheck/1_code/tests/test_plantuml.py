"""Tests for reading/writing PlantUML Chen diagrams."""
import os

import pytest

from ercheck.convert import convert_db
from ercheck.inject import _canon
from ercheck.model import load_diagram, relationship, save_diagram
from ercheck.plantuml import parse_plantuml
from ercheck.toy import make_toy
from ercheck.validators.rules import RuleValidator


@pytest.fixture(scope="module")
def dbs(tmp_path_factory):
    root = tmp_path_factory.mktemp("pu")
    return root, make_toy(str(root / "dbs"))


def test_every_toy_db_round_trips_through_plantuml(dbs):
    root, paths = dbs
    for p in paths:
        d = convert_db(p, warn=lambda m: None)
        out = root / f"{d['source']}.puml"
        save_diagram(d, str(out))
        back = load_diagram(str(out))
        assert _canon(back) == _canon(d), d["source"]


HAND_DRAWN = """@startchen
entity student {
  stud_id <<key>>
  name
}
entity department {
  dept_id <<key>>
  name
}
entity instructor {
  inst_id <<key>>
}
relationship MAJORS_IN {
}
relationship ADVISES {
}
MAJORS_IN =N= student
MAJORS_IN -1- department
ADVISES -N- student
ADVISES -1- instructor
@endchen
"""


def test_hand_drawn_diagram_with_ratio_labels(dbs, tmp_path):
    """Relationship names are free text; columns come from the declared foreign keys.
    Ratio labels (1:N) are look-across and are converted to (min,max)."""
    root, paths = dbs
    db = next(p for p in paths if p.endswith("university.sqlite"))
    f = tmp_path / "student.puml"
    f.write_text(HAND_DRAWN)
    d = load_diagram(str(f), db)
    r = relationship(d, "MAJORS_IN")
    assert r["table"] == "student" and r["ends"][1]["via"] == ["major_dept"]
    assert (r["ends"][0]["min"], r["ends"][0]["max"]) == (1, "1")   # every student, one dept
    assert (r["ends"][1]["min"], r["ends"][1]["max"]) == (0, "N")
    rep = RuleValidator().validate(d)
    found = {(x["type"], x["target"]) for x in rep["findings"]}
    # the data has students without a major, so "=" (total) is wrong
    assert ("PARTICIPATION_TOO_STRICT", "rel:MAJORS_IN:end0") in found


def test_missing_data_line_needs_db(tmp_path):
    f = tmp_path / "x.puml"
    f.write_text("@startchen\nentity A {\n  id <<key>>\n}\n@endchen\n")
    with pytest.raises(ValueError):
        load_diagram(str(f))


def test_parser_composite_key_and_alias():
    m = parse_plantuml('@startchen\nentity "Order Line" as Order_Line <<weak>> {\n'
                       '  k <<key>> {\n    order_id\n    line_no\n  }\n  qty\n}\n@endchen\n')
    e = m["entities"][0]
    assert e["name"] == "Order Line" and e["weak"] and e["primary_key"] == ["order_id", "line_no"]


def test_render_writes_highlighted_before_and_after(tmp_path):
    from ercheck.render import render
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    case = os.path.join(here, "toy_data", "cases", "library__0003.puml")
    render(case, str(tmp_path / "pic.png"), method="m1", repaired=True, keys_only=True)
    before = (tmp_path / "pic_before.puml").read_text()
    after = (tmp_path / "pic_after.puml").read_text()
    assert "#FFCDD2" in before and "#C8E6C9" in after
    assert "(1,1)" in before and "book_author" in after


def test_render_focus_draws_only_entities_in_findings(tmp_path):
    from ercheck.render import render
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    case = os.path.join(here, "dataset", "cases", "chinook__0005.puml")
    if not os.path.exists(case):
        pytest.skip("full dataset not present")
    render(case, str(tmp_path / "f.png"), method="m1", repaired=True, keys_only=True, focus=True)
    before = (tmp_path / "f_before.puml").read_text()
    assert "entity Album" in before and "  ArtistId" in before   # kept: a finding is about it
    assert "entity Track" not in before and "BillingCity" not in before
