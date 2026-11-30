"""Draw diagrams with PlantUML: findings in red, fixes in green.

Needs Java and plantuml.jar (python -m ercheck get-plantuml downloads it).
Without the jar it still writes the colored .puml files.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import urllib.request

from .model import apply_fixes, load_diagram, load_json
from .plantuml import write_plantuml

JAR_URL = "https://github.com/plantuml/plantuml/releases/download/v1.2025.2/plantuml-1.2025.2.jar"
DEFAULT_JAR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "plantuml.jar")
RED = ("#FFCDD2", "#red")
GREEN = ("#C8E6C9", "#green")


def find_jar(jar: str | None = None) -> str | None:
    for p in (jar, os.environ.get("PLANTUML_JAR"), DEFAULT_JAR):
        if p and os.path.exists(p):
            return p
    return None


def get_plantuml(dest: str = DEFAULT_JAR) -> str:
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    urllib.request.urlretrieve(JAR_URL, dest)
    return dest


def highlight_for(findings: list[dict], colors=RED) -> dict:
    fill, line = colors
    hl = {"entities": {}, "relationships": {}, "edges": {}}
    for f in findings:
        t = f["target"]
        if t.startswith("rel:"):
            parts = t.split(":")
            rid = parts[1]
            hl["relationships"][rid] = fill
            ends = [int(parts[2][3:])] if len(parts) > 2 else [0, 1]
            for i in ends:
                hl["edges"][(rid, i)] = line
        elif t.startswith("entity:"):
            hl["entities"][t.split(":", 1)[1]] = fill
        elif t.startswith("link:"):
            m = re.fullmatch(r"link:(.+)\((.+)\)->(.+)", t)
            if m:
                hl["entities"][m.group(1)] = fill
                hl["entities"][m.group(3)] = fill
    return hl


def _fixed_highlight(report: dict) -> dict:
    hl = {"entities": {}, "relationships": {}, "edges": {}}
    fill, line = GREEN
    for f in report["findings"]:
        fx = f.get("fix")
        if not fx:
            continue
        if fx["op"] == "add_relationship":
            rid = fx["relationship"]["id"]
            hl["relationships"][rid] = fill
            hl["edges"][(rid, 0)] = hl["edges"][(rid, 1)] = line
        elif fx["op"] == "set_primary_key":
            hl["entities"][fx["entity"]] = fill
        else:
            rid = fx["relationship"]
            hl["relationships"][rid] = fill
            ends = [int(fx["end"])] if "end" in fx else [0, 1]
            for i in ends:
                hl["edges"][(rid, i)] = line
    return hl


def _draw(puml_path: str, fmt: str, jar: str | None) -> str | None:
    if not jar or not shutil.which("java"):
        return None
    subprocess.run(["java", "-jar", jar, f"-t{fmt}", puml_path], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    out = os.path.splitext(puml_path)[0] + f".{fmt}"
    return out if os.path.exists(out) else None


def _focus_entities(d: dict, findings: list[dict]) -> set:
    """Entities a set of findings is about (plus the entities their fixes point to)."""
    names = set()
    for f in findings:
        t = f["target"]
        if t.startswith("rel:"):
            r = next((r for r in d["relationships"] if r["id"] == t.split(":")[1]), None)
            if r:
                names.update(e["entity"] for e in r["ends"])
        elif t.startswith("entity:"):
            names.add(t.split(":", 1)[1])
        elif t.startswith("link:"):
            m = re.fullmatch(r"link:(.+)\((.+)\)->(.+)", t)
            if m:
                names.update((m.group(1), m.group(3)))
        fx = f.get("fix") or {}
        if fx.get("op") == "set_reference":
            names.add(fx["entity"])
    return names


def _subset(d: dict, names: set) -> dict:
    out = dict(d)
    out["entities"] = [e for e in d["entities"] if e["name"] in names]
    out["relationships"] = [r for r in d["relationships"]
                            if all(e["entity"] in names for e in r["ends"])]
    return out


def render(diagram: str, out: str, report: str | None = None, method: str | None = None,
           repaired: bool = False, keys_only: bool = False, jar: str | None = None,
           db: str | None = None, focus: bool = False) -> list[str]:
    d = load_diagram(diagram, db)
    rep = None
    if report:
        rep = load_json(report)
    elif method:
        from .cli import METHODS, _register
        _register()
        rep = METHODS[method]().validate(d)
    base, ext = os.path.splitext(out)
    fmt = (ext or ".png")[1:]
    jar = find_jar(jar)
    written = []
    views = [("before" if repaired else "", d, highlight_for(rep["findings"]) if rep else None)]
    if repaired and rep:
        views.append(("after", apply_fixes(d, rep), _fixed_highlight(rep)))
    if focus and rep and rep["findings"]:  # draw only the entities the findings are about
        names = _focus_entities(d, rep["findings"])
        views = [(tag, _subset(diag, names), hl) for tag, diag, hl in views]
    keep = set()  # attributes a finding is about stay visible in keys-only view
    for f in (rep or {}).get("findings", []):
        m = re.fullmatch(r"link:(.+)\((.+)\)->(.+)", f["target"])
        if m:
            keep.add((m.group(1), m.group(2)))
    for tag, diag, hl in views:
        p = f"{base}_{tag}.puml" if tag else f"{base}.puml"
        os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
        with open(p, "w") as f:
            f.write(write_plantuml(diag, None, hl, keys_only, keep).replace("' ercheck: data=", "' data: ", 1))
        written.append(p)
        img = _draw(p, fmt, jar)
        if img:
            written.append(img)
    if not jar:
        written.append("(no PlantUML jar: run `python -m ercheck get-plantuml`, or open the .puml files in any PlantUML viewer)")
    return written
