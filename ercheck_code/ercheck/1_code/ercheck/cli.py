"""Command line interface: python -m ercheck -h"""
from __future__ import annotations

import argparse
import json
import os

from .model import apply_fixes, load_diagram, save_diagram, save_json

METHODS = {}


def _register():
    from .validators.rules import RuleValidator, NaiveRuleValidator
    METHODS["m1"] = RuleValidator            # sample-aware (default)
    METHODS["m1-naive"] = NaiveRuleValidator  # fixed thresholds, for the comparison
    # M2 and M3 are optional; everything else works without them
    try:
        from .validators.ml import MLValidator
        METHODS["m2"] = MLValidator      # needs a trained model: see `ml-train`
    except ImportError:
        pass
    try:
        from .validators.llm import LLMValidator, CombinedValidator
        METHODS["m3"] = LLMValidator     # needs an API key or a local model
        METHODS["combined"] = CombinedValidator
    except ImportError:
        pass


def cmd_make_toy(a):
    from .toy import make_toy
    for p in make_toy(a.out, a.seed):
        print(p)


def cmd_convert(a):
    from .convert import convert_all
    files = convert_all(a.input, a.out, a.min_relationships)
    print(f"wrote {len(files)} clean diagrams to {a.out}")


def cmd_build(a):
    from .inject import build_dataset
    man = build_dataset(a.clean, a.out, a.per_db, a.max_errors, a.clean_ratio, a.seed)
    print(f"manifest: {man}")


def _validator(a):
    _register()
    if a.method not in METHODS:
        raise SystemExit(f"unknown or unavailable method {a.method!r}; available: {', '.join(METHODS)}")
    cls = METHODS[a.method]
    return cls(sample_rows=a.sample_rows, seed=a.seed)


def cmd_validate(a):
    from .validators.base import run_validator
    v = _validator(a)
    if a.diagram:
        rep = v.validate(load_diagram(a.diagram, a.db))
        print(json.dumps(rep, indent=2))
        if a.out:
            save_json(rep, a.out)
        return
    n = run_validator(v, a.cases, a.out, a.limit)
    print(f"{v.name}: wrote {n} reports to {a.out}")


def cmd_evaluate(a):
    from .evaluate import evaluate, summary_markdown
    ids = None
    if a.ids:
        with open(a.ids) as f:
            ids = {line.strip() for line in f if line.strip()}
    out = evaluate(a.cases, a.reports, a.out, ids)
    print(summary_markdown(out))
    if a.out:
        print(f"details in {a.out}/ (metrics.json, per_type.csv, per_case.csv, summary.md)")


def cmd_sweep(a):
    """Run a method at several data sample sizes and evaluate each run."""
    import csv
    from .evaluate import evaluate
    from .validators.base import run_validator
    from .model import ERROR_TYPES
    _register()
    rows = []
    for size in a.sizes:
        label = "full" if size == 0 else str(size)
        rdir = os.path.join(a.out, f"{a.method}_rows_{label}")
        v = METHODS[a.method](sample_rows=size or None, seed=a.seed)
        run_validator(v, a.cases, rdir, a.limit)
        res = next(iter(evaluate(a.cases, [rdir])["results"].values()))
        row = {"method": v.name, "sample_rows": label,
               "diagram_accuracy": round(res["diagram"]["accuracy"], 4),
               "false_alarm_rate": round(res["diagram"]["false_alarm_rate"], 4),
               "finding_precision": round(res["finding"]["precision"], 4),
               "finding_recall": round(res["finding"]["recall"], 4),
               "finding_f1": round(res["finding"]["f1"], 4),
               "mean_runtime_sec": round(res["runtime_sec"]["mean"], 5)}
        for t in ERROR_TYPES:
            row[f"f1_{t}"] = round(res["per_type"][t]["f1"], 4)
        rows.append(row)
        print(f"  rows={label}: finding F1 {row['finding_f1']:.3f}, false alarms {row['false_alarm_rate']:.3f}")
    path = os.path.join(a.out, f"sweep_{a.method}.csv")
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {path}")


def cmd_plot(a):
    from .plots import make_all
    for p in make_all(a.metrics, a.sweeps or [], a.out):
        print(p)


def cmd_llm_experiments(a):
    from .llm_experiments import run
    print(run(a.cases, a.out, a.per_source, a.variants, a.estimate))


def cmd_ml_crossval(a):
    from .validators.ml import crossval
    crossval(a.cases, a.out, a.threshold, a.sample_rows, a.seed)
    print(f"M2 reports in {a.out}")


def cmd_ml_train(a):
    from .validators.ml import train_and_save
    train_and_save(a.cases, a.model, a.sample_rows, a.seed)
    print(f"saved model to {a.model}  (use: ERCHECK_M2_MODEL={a.model} python -m ercheck validate --method m2 ...)")


def cmd_render(a):
    from .render import render
    for p in render(a.diagram, a.out, a.report, a.method, a.repaired, a.keys_only, a.jar, a.db,
                    a.focus):
        print(p)


def cmd_get_plantuml(a):
    from .render import get_plantuml
    print(f"downloaded {get_plantuml()}")


def cmd_demo(a):
    v = _validator(a)
    d = load_diagram(a.diagram, a.db)
    rep = v.validate(d)
    print(f"\nDiagram {d['id']}: {len(d['entities'])} entities, {len(d['relationships'])} relationships")
    print(f"Method {rep['method']}  ({rep['runtime_sec'] * 1000:.1f} ms)\n")
    if rep["valid"]:
        print("  VALID - the diagram agrees with the data.\n")
    for i, f in enumerate(rep["findings"], 1):
        print(f"  [{i}] {f['type']}  @ {f['target']}  (confidence {f['confidence']:.2f})")
        print(f"      evidence: {f['evidence']}")
        if f.get("fix"):
            fx = {k: v for k, v in f["fix"].items() if k != "relationship" or isinstance(v, str)}
            print(f"      fix:      {json.dumps(fx)}")
        print()
    if a.repaired and not rep["valid"]:
        rd = apply_fixes(d, rep)
        save_diagram(rd, a.repaired)
        print(f"repaired diagram written to {a.repaired}")


def cmd_quickstart(a):
    """Toy data end to end: make DBs, convert, inject, validate with M1, evaluate."""
    root = a.out
    ns = argparse.Namespace
    cmd_make_toy(ns(out=os.path.join(root, "dbs"), seed=411))
    cmd_convert(ns(input=os.path.join(root, "dbs"), out=os.path.join(root, "clean"), min_relationships=1))
    cmd_build(ns(clean=os.path.join(root, "clean"), out=root, per_db=a.per_db, max_errors=3,
                 clean_ratio=0.2, seed=0))
    cmd_validate(ns(method="m1", sample_rows=None, seed=0, diagram=None,
                    cases=os.path.join(root, "cases"), out=os.path.join(root, "reports", "m1"), limit=None))
    cmd_evaluate(ns(cases=os.path.join(root, "cases"), reports=[os.path.join(root, "reports", "m1")],
                    out=os.path.join(root, "results")))


def main(argv=None):
    p = argparse.ArgumentParser(prog="ercheck", description="Data-aware validation of ER diagrams")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("make-toy", help="generate the toy SQLite databases")
    s.add_argument("--out", default="toy_data/dbs")
    s.add_argument("--seed", type=int, default=411)
    s.set_defaults(fn=cmd_make_toy)

    s = sub.add_parser("convert", help="SQLite DB(s) -> clean ER diagrams")
    s.add_argument("input", help="a .sqlite/.db file, a folder of them, or Spider's database/ folder")
    s.add_argument("--out", required=True)
    s.add_argument("--min-relationships", type=int, default=1)
    s.set_defaults(fn=cmd_convert)

    s = sub.add_parser("build-dataset", help="inject labelled errors into clean diagrams")
    s.add_argument("--clean", required=True, help="folder of clean diagrams")
    s.add_argument("--out", required=True)
    s.add_argument("--per-db", type=int, default=40, help="test cases per database")
    s.add_argument("--max-errors", type=int, default=3, help="max errors per diagram")
    s.add_argument("--clean-ratio", type=float, default=0.2, help="share of untouched diagrams")
    s.add_argument("--seed", type=int, default=0)
    s.set_defaults(fn=cmd_build)

    for name, fn, hlp in (("validate", cmd_validate, "run a method on one diagram or a case folder"),
                          ("demo", cmd_demo, "human-readable check of one diagram")):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("--method", default="m1")
        s.add_argument("--sample-rows", type=int, default=None,
                       help="use at most N random rows per table (data-size experiment)")
        s.add_argument("--seed", type=int, default=0)
        s.add_argument("--db", help="database for a diagram without an \"' ercheck: data=\" line")
        if name == "validate":
            s.add_argument("--diagram", help="a single diagram file")
            s.add_argument("--cases", help="a folder of *.puml diagrams")
            s.add_argument("--out", help="report folder (or file with --diagram)")
            s.add_argument("--limit", type=int)
        else:
            s.add_argument("diagram")
            s.add_argument("--repaired", help="write the auto-repaired diagram here")
        s.set_defaults(fn=fn)

    s = sub.add_parser("evaluate", help="score report folders against the labels")
    s.add_argument("--cases", required=True)
    s.add_argument("--reports", nargs="+", required=True, help="one folder per method")
    s.add_argument("--out", help="folder for metrics.json, csv files and summary.md")
    s.add_argument("--ids", help="file with one diagram id per line: score only those")
    s.set_defaults(fn=cmd_evaluate)

    s = sub.add_parser("llm-experiments", help="M3: run all LLM variants + combined methods on one subset")
    s.add_argument("--cases", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--per-source", type=int, default=10, help="cases per database (10 x 10 DBs = 100)")
    s.add_argument("--variants", nargs="*", help="subset of: base prompt_v1 text_format rows10 rows100")
    s.add_argument("--estimate", action="store_true", help="no API calls: count tokens, estimate cost")
    s.set_defaults(fn=cmd_llm_experiments)

    s = sub.add_parser("sweep", help="data-size experiment: run a method at several sample sizes")
    s.add_argument("--method", default="m1")
    s.add_argument("--cases", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--sizes", type=int, nargs="+", default=[10, 25, 50, 100, 250, 1000, 0],
                   help="rows per table; 0 = all data")
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--limit", type=int)
    s.set_defaults(fn=cmd_sweep)

    s = sub.add_parser("ml-crossval", help="M2: leave-one-database-out training + reports")
    s.add_argument("--cases", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--threshold", type=float, default=0.5)
    s.add_argument("--sample-rows", type=int, default=None)
    s.add_argument("--seed", type=int, default=0)
    s.set_defaults(fn=cmd_ml_crossval)

    s = sub.add_parser("ml-train", help="M2: train on all cases and save the model")
    s.add_argument("--cases", required=True)
    s.add_argument("--model", default="m2_model.pkl")
    s.add_argument("--sample-rows", type=int, default=None)
    s.add_argument("--seed", type=int, default=0)
    s.set_defaults(fn=cmd_ml_train)

    s = sub.add_parser("render", help="draw a diagram (PNG/SVG) with errors in red and fixes in green")
    s.add_argument("diagram")
    s.add_argument("--out", required=True, help="e.g. pics/case5.png or .svg")
    s.add_argument("--method", help="run this method and highlight its findings (e.g. m1)")
    s.add_argument("--report", help="or highlight the findings of an existing report file")
    s.add_argument("--repaired", action="store_true", help="also draw the auto-repaired diagram")
    s.add_argument("--keys-only", action="store_true", help="hide non-key attributes (large schemas)")
    s.add_argument("--focus", action="store_true",
                   help="draw only the entities the findings are about (compact figure)")
    s.add_argument("--jar", help="path to plantuml.jar (default tools/plantuml.jar or $PLANTUML_JAR)")
    s.add_argument("--db", help="database, if the diagram has no data line")
    s.set_defaults(fn=cmd_render)

    s = sub.add_parser("get-plantuml", help="download plantuml.jar into tools/ (needed only for render)")
    s.set_defaults(fn=cmd_get_plantuml)

    s = sub.add_parser("plot", help="make paper/poster figures")
    s.add_argument("--metrics", help="metrics.json from evaluate")
    s.add_argument("--sweeps", nargs="*", help="sweep_<method>.csv files (one line per method)")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_plot)

    s = sub.add_parser("quickstart", help="toy data end to end (make, convert, inject, M1, evaluate)")
    s.add_argument("--out", default="quickstart")
    s.add_argument("--per-db", type=int, default=30)
    s.set_defaults(fn=cmd_quickstart)

    a = p.parse_args(argv)
    if a.cmd == "validate" and not a.diagram and not (a.cases and a.out):
        p.error("validate needs --diagram, or both --cases and --out")
    try:
        a.fn(a)
    except ModuleNotFoundError as ex:  # e.g. M2/M3 module not added yet
        if ex.name and ex.name.startswith("ercheck."):
            raise SystemExit(f"{a.cmd}: needs {ex.name}, which is not in this copy of the project")
        raise


if __name__ == "__main__":
    main()
