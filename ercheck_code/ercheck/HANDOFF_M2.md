# Handoff: M2, the machine-learning method (Teammate 2)


> **Update 11/23: diagrams are now PlantUML files.** At the professor's request the
> diagrams are no longer our own JSON format: every diagram is a standard
> PlantUML Chen ER diagram (`*.puml`, see `FORMATS.md` §1), which any PlantUML
> viewer draws. Your code still receives the same Python dict from
> `load_diagram()`, so the only change is the file name (`<id>.puml` instead of
> `<id>.diagram.json`); relationship ids are now their diagram names (e.g.
> `Track_AlbumId`). Use the new zip; if you already changed files, copy your
> edits into `ercheck/validators/{ml,llm}.py` of the new version.

## Your job in one sentence
Build a validator that **learns** when a diagram is wrong from features of the
data, compare it with M1 (rules) and M3 (LLM), and run the data-size experiment.

## Get running (10 minutes)
```bash
pip install -r requirements.txt            # matplotlib, pytest, scikit-learn
python -m ercheck quickstart               # toy pipeline, checks your setup
python -m ercheck ml-crossval --cases dataset/cases --out dataset/reports/m2
python -m ercheck evaluate --cases dataset/cases --reports dataset/reports/m1 dataset/reports/m2
```
`dataset/` comes from `ercheck_dataset_results.zip`: 400 test diagrams from 10
databases, plus M1's results. Read `FORMATS.md` (input/output) and the
"Six error types" table in `README.md` first.

## What already works (starter kit, `ercheck/validators/ml.py`)
* **Candidates:** every place an error could be (each relationship end, each
  relationship, each entity, each unmapped column paired with a possible target).
* **Features:** about 10 numbers per candidate (declared vs observed max, coverage,
  containment, name similarity, ...).
* **Model:** one gradient-boosting classifier per candidate kind.
* **Evaluation:** leave-one-database-out, so each case is predicted by a model
  that never saw its database.

Baseline result (your starting point, not your final number):

| Method | Finding F1 | False-alarm rate | Errors restored |
|---|---|---|---|
| M1-rules | 0.966 | 0.000 | 0.927 |
| M2-ml (baseline) | 0.867 | 0.228 | 0.590 |

## Your tasks (this is your contribution, so own it)

| # | Task | Due |
|---|---|---|
| 1 | Read the code; run the baseline; understand each feature | Sat 11/21 |
| 2 | Find the M2 weak spots: `evaluate --out` writes `per_type.csv` and `per_case.csv`. Missing relationships and false alarms are the obvious targets | Sun 11/22 |
| 3 | Improve features (e.g. value-range overlap, distinct ratio vs. parent size, column-name tokens). Report **feature importance** (paper figure) | Wed 11/25 |
| 4 | Try at least two other models (random forest, logistic regression; XGBoost or LightGBM optional) and tune the decision threshold (`--threshold`). This gives the "model comparison" table | Sat 11/28 |
| 5 | Add fixes for WRONG_REFERENCE and INVALID_PRIMARY_KEY (`make_fix`; you may reuse M1's helpers) | Sat 11/28 |
| 6 | **Data-size experiment** for all methods: `ml-crossval --sample-rows N` for N = 10, 25, 50, 100, 250, 1000, and train on sampled data too. M1's curve is already in `dataset/sweep/sweep_m1.csv`. Plot with `python -m ercheck plot --sweeps ...` | Thu 12/03 |
| 7 | Write paper sections 2.2 (ML method), your Results part, and Discussion (pros and cons) | Mon 12/07 |

## Rules for a fair comparison (graders will ask)
* Labels (`*.label.json`) are used **only** for training and scoring, never as input at prediction time.
* Always split by **database** (`source`), never by case. The 40 cases from one database are near-copies of each other.
* Report the same metrics as everyone: run `evaluate` with all report folders together.
* Runtime: the baseline times prediction only. Mention that, or include feature extraction time.

## Useful commands
```bash
python -m ercheck ml-crossval --cases dataset/cases --out dataset/reports/m2 --threshold 0.6
python -m ercheck ml-crossval --cases dataset/cases --out dataset/reports/m2_rows100 --sample-rows 100
python -m ercheck ml-train --cases dataset/cases --model m2_model.pkl      # for the booth demo
ERCHECK_M2_MODEL=m2_model.pkl python -m ercheck demo dataset/cases/chinook__0005.puml --method m2
python -m pytest -q
```

## Questions to be ready for at the booth
* Why does ML need labeled data, and where did ours come from? (The injector; that's also a weakness: it learns our injected error styles.)
* Why split by database?
* Which features matter most, and why does that make sense?
