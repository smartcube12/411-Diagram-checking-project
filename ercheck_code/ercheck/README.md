# ERCheck: data-aware validation of ER diagrams

CSCE 811 final project (Defense line). ERCheck decides whether an ER diagram
agrees with example data, reports **non-trivial design errors** with evidence,
and suggests a **fix** for each one. It also builds labelled test sets by
injecting known errors into real database designs, and scores any validation
method against them.

```
SQLite DB ──convert──> clean ER diagram ──build-dataset──> diagrams with injected errors + labels
                                                              │
                                    validate (M1 / M2 / M3) ──┴──> reports ──evaluate──> metrics, tables ──plot──> figures
```

## Requirements

* Python 3.9 or newer (standard library only for everything except plots)
* `matplotlib` for `plot`, `scikit-learn` for M2, `pytest` for the tests: `pip install -r requirements.txt`

No installation step: run commands from this folder with `python -m ercheck ...`.

## Quick start (toy data, about 2 seconds)

```bash
python -m ercheck quickstart --out quickstart
```

This makes the 7 toy databases, converts them to diagrams, injects errors into
210 test cases, runs M1 and prints the results table. Everything it writes is in
`quickstart/`.

Check one diagram in human-readable form:

```bash
python -m ercheck demo toy_data/cases/library__0003.diagram.json --repaired fixed.json
```

Expected output (a finding, its evidence, and the fix applied to `fixed.json`):

```
Diagram library__0003: 6 entities, 5 relationships
Method M1-rules  (15.1 ms)

  [1] CARDINALITY_TOO_STRICT  @ rel:R_book_author:end1  (confidence 0.92)
      evidence: 84 book entities take part more than once (e.g. ('978-1033',) in 3 instances) but max is 1
      fix:      {"op": "set_max", "relationship": "R_book_author", "end": 1, "value": "N"}
```

## Commands

| Command | What it does | Main options |
|---|---|---|
| `make-toy` | generate the toy SQLite databases | `--out DIR`, `--seed` |
| `convert INPUT` | SQLite file / folder / Spider `database/` folder → clean diagrams | `--out DIR`, `--min-relationships` |
| `build-dataset` | inject labelled errors into clean diagrams | `--clean DIR --out DIR`, `--per-db 40`, `--max-errors 3`, `--clean-ratio 0.2`, `--seed` |
| `validate` | run a method on one diagram or a folder of cases | `--method m1`, `--diagram FILE` or `--cases DIR --out DIR`, `--sample-rows N`, `--limit` |
| `demo FILE` | readable report for one diagram | `--method`, `--repaired OUT`, `--sample-rows` |
| `evaluate` | score report folders against the labels | `--cases DIR --reports DIR [DIR ...] --out DIR` |
| `sweep` | data-size experiment: run a method at several sample sizes | `--method`, `--cases`, `--out`, `--sizes 10 25 50 100 250 1000 0` (0 = all rows) |
| `plot` | make the paper/poster figures | `--metrics metrics.json`, `--sweeps sweep_*.csv ...`, `--out DIR` |
| `quickstart` | toy data end to end | `--out`, `--per-db` |

### Full experiment (what produced our results)

```bash
python -m ercheck convert dataset/dbs --out dataset/clean
python -m ercheck build-dataset --clean dataset/clean --out dataset --per-db 40
python -m ercheck validate --method m1 --cases dataset/cases --out dataset/reports/m1
python -m ercheck evaluate --cases dataset/cases --reports dataset/reports/m1 --out dataset/results
python -m ercheck sweep --method m1 --cases dataset/cases --out dataset/sweep
python -m ercheck plot --metrics dataset/results/metrics.json --sweeps dataset/sweep/sweep_m1.csv --out dataset/figures
```

To compare methods, pass several report folders:
`evaluate --reports dataset/reports/m1 dataset/reports/m2 dataset/reports/m3 ...`
and several sweep files to `plot --sweeps`.

### Adding Spider

Download Spider from its website and point `convert` at its `database/` folder. It
finds `database/<db_id>/<db_id>.sqlite` automatically and skips foreign keys
that point at missing tables or columns (Spider has some):

```bash
python -m ercheck convert spider/database --out dataset/clean --min-relationships 3
```

## Input and output

All formats are specified in **[FORMATS.md](FORMATS.md)**. In short:

* **Input:** a diagram JSON (entities, keys, relationships with (min, max)
  cardinality per end, and how each end maps to table columns) plus the SQLite
  file it points to.
* **Output:** a report JSON: `valid` true/false plus a list of findings, each
  with an error `type`, a `target` (which relationship/entity), `evidence`, a
  `confidence` and an optional `fix`.

### The six error types

| Type | Example |
|---|---|
| `CARDINALITY_TOO_STRICT` | Album–Track drawn as 1:1, but albums have many tracks |
| `CARDINALITY_REVERSED` | Loan–Book drawn with the N on the book side (FK direction wrong) |
| `PARTICIPATION_TOO_STRICT` | every Student "must" have an advisor, but 40 don't |
| `INVALID_PRIMARY_KEY` | `Title` declared as Album's key, but titles repeat |
| `MISSING_RELATIONSHIP` | `Album.ArtistId` always holds Artist keys, but no relationship is drawn |
| `WRONG_REFERENCE` | `InvoiceLine.InvoiceId` drawn as referencing Genre instead of Invoice |

The injector only creates an error when the data actually reveals it, and the
diagram stays well-formed and self-consistent (no symbol or format errors).

## Data

| Source | Kind | Entities | Relationships |
|---|---|---|---|
| Chinook (music store) | real sample DB | 10 | 10 |
| Northwind (trading company) | real sample DB | 10 | 10 |
| Sakila (DVD rental) | real sample DB | 14 | 20 |
| university, library, hospital, ecommerce, airline, sports, company | toy, hand-designed | 4–7 each | 5–9 each |

The toy schemas deliberately include self-references, 1:1 links, weak entities,
a composite foreign key, M:N junction tables, and small-number columns (year,
rating, quantity) that look like IDs.

## Method M1 (rule-based)

M1 profiles the data and compares it with the diagram: how many instances each
entity takes part in (max), whether every entity takes part (min), whether
foreign-key values are real keys of the referenced entity (containment), whether
the declared key is unique, and which unmapped columns always hold another
entity's keys and have a matching name (inclusion dependency + name similarity).
Parameters: `containment` (0.9), `ind_containment` (0.95), `name_threshold` (0.5),
`min_distinct` (2) in `ercheck/validators/rules.py`.

**Known weaknesses** (the comparison with M2/M3 is built around them):

1. It cannot use meaning: references whose column names don't match the table
   (`ReportsTo` → Employee, `manager_id` → employee, `dest` → airport) are missed.
2. It needs complete data: with sampled tables, valid references point at
   unsampled rows and the rules raise false alarms (see `fig_sample_size.png`).

## M2 (machine learning) and M3 (LLM): starter kits

Working baselines are included; see **HANDOFF_M2.md** and **HANDOFF_M3.md**.

```bash
python -m ercheck ml-crossval --cases dataset/cases --out dataset/reports/m2     # M2, leave-one-database-out
python -m ercheck validate --method m3 --cases dataset/cases --out dataset/reports/m3 --limit 20   # M3 (dry-run without a key)
python -m ercheck validate --method combined --cases dataset/cases --out dataset/reports/combined
```

## Adding another method

Option A: write a `Validator` subclass. `run_validator`, `sweep` and timing work for free:

```python
# ercheck/validators/llm.py
from ..model import finding
from .base import Validator

class LLMValidator(Validator):
    name = "M3-llm"
    def check(self, diagram, ds):           # ds: DataSource (ds.conn is a sqlite3 connection)
        ...                                  # build prompt, call the model, parse the answer
        return [finding("CARDINALITY_TOO_STRICT", "rel:R_track_albumid:end1",
                        "evidence text", fix={...}, confidence=0.8)]
```

Then register it in `ercheck/cli.py` (`_register`) as `m3` and run
`python -m ercheck validate --method m3 --cases dataset/cases --out dataset/reports/m3`.

Option B: write report JSON files your own way (any language), one per case,
into `dataset/reports/<method>/`. `evaluate` only reads files.

Rules for a fair comparison: the label files are the answers, so a method may
only read `*.diagram.json` files and the database; ML training must split by
`source` (whole databases), never by case.

## Tests

```bash
python -m pytest -q
```

## Project layout

```
ercheck/          the package (model, data, convert, toy, inject, validators/{rules,ml,llm}, evaluate, plots, cli)
toy_data/         toy databases, their clean diagrams, and a small labelled case set
tests/            end-to-end tests
FORMATS.md        shared file formats
HANDOFF_M2.md     Teammate 2's starting guide (ML)
HANDOFF_M3.md     Teammate 3's starting guide (LLM + combined)
```
