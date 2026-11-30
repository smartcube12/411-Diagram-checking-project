ERCheck: checking ER diagrams against the data they describe
CSCE 811 final project (Defense line)
Team: [Your name], [Teammate 2], [Teammate 3]

ERCheck reads an ER diagram (PlantUML Chen notation, a .puml file) and the
SQLite database it describes, reports where the diagram disagrees with the
data (with evidence), and suggests a fix for each error. Three methods are
compared: M1 rules, M2 machine learning, M3 large language model.

------------------------------------------------------------------------
1. REQUIREMENTS
------------------------------------------------------------------------
- Python 3.9 or newer (tested with Python 3.13)
- Packages:   pip install -r requirements.txt
              (scipy, matplotlib, scikit-learn, pytest)
- Optional: Java, only for drawing diagrams as pictures (step 6)

Run every command from this folder (the one containing this README.txt).
Nothing needs to be downloaded: the toy data and the full dataset are included.

------------------------------------------------------------------------
2. WHAT IS IN THIS FOLDER
------------------------------------------------------------------------
ercheck/          source code (python -m ercheck -h lists all commands)
  validators/rules.py   M1 rule-based method
  validators/ml.py      M2 machine-learning method
  validators/llm.py     M3 LLM method and the combined method
tests/            automated tests
toy_data/         SMALL TOY DATA for checking that the program works
  dbs/            7 small SQLite databases
  clean/          their correct ER diagrams (.puml)
  cases/          35 test diagrams (.puml) + answer keys (.label.json)
dataset/          full experiment data: 10 databases, 400 test diagrams,
                  M1 reports, results tables (results/) and figures (figures/)
mini_poster/      mini poster slides (PDF)
README.md         longer documentation; FORMATS.md: input/output formats

------------------------------------------------------------------------
3. INPUT AND OUTPUT
------------------------------------------------------------------------
INPUT: an ER diagram in PlantUML Chen notation plus a SQLite database.
Example: toy_data/cases/library__0003.puml (part of it):

    @startchen
    ' ercheck: data=../dbs/library.sqlite      <- where the database is
    entity book {
      isbn <<key>>
      title
      ...
    }
    relationship book_author {
    }
    book_author =(1,N)= author
    book_author =(1,1)= book       <- says each book has exactly one author
    ...
    @endchen

(min,max) on each line = how many relationship instances ONE entity takes
part in. "=" is total participation, "-" partial. This diagram has one
planted error: in the data many books have several authors, so (1,1) on the
book side is wrong. The answer key is toy_data/cases/library__0003.label.json.

OUTPUT: a report (JSON) listing each error found: its type, where it is,
the evidence from the data, and a suggested fix. A repaired diagram can
also be written.

------------------------------------------------------------------------
4. CHECKING THAT IT WORKS (toy data, each step takes seconds)
------------------------------------------------------------------------
Step 1. Run the tests
    python -m pytest -q
Expected (last line):
    17 passed

Step 2. Check one toy diagram
    python -m ercheck demo toy_data/cases/library__0003.puml --repaired fixed.puml
Expected (the time will differ):
    Diagram library__0003: 6 entities, 5 relationships
    Method M1-rules  (14.4 ms)

      [1] CARDINALITY_TOO_STRICT  @ rel:book_author:end1  (confidence 0.92)
          evidence: 84 book entities take part more than once (e.g. 978-1000 in 3 instances) but max is 1
          fix:      {"op": "set_max", "relationship": "book_author", "end": 1, "value": "N"}

    repaired diagram written to fixed.puml
This is the planted error from the answer key. In fixed.puml the line now
reads  book_author =(1,N)= book.

Step 3. The same check, saved as a JSON report
    python -m ercheck validate --diagram toy_data/cases/library__0003.puml --out report.json
Expected report.json (runtime differs):
    {
      "format": "ercheck-report/1",
      "diagram_id": "library__0003",
      "method": "M1-rules",
      "valid": false,
      "runtime_sec": 0.01693,
      "cost_usd": 0.0,
      "findings": [
        {
          "type": "CARDINALITY_TOO_STRICT",
          "target": "rel:book_author:end1",
          "confidence": 0.92,
          "evidence": "84 book entities take part more than once (e.g. 978-1000 in 3 instances) but max is 1",
          "fix": {"op": "set_max", "relationship": "book_author", "end": 1, "value": "N"}
        }
      ]
    }

Step 4. A correct diagram gives no findings
    python -m ercheck demo toy_data/clean/library.puml
Expected (last line):
    VALID - the diagram agrees with the data.

Step 5. Whole pipeline on toy data (make databases, convert, plant errors,
        run M1, score it)
    python -m ercheck quickstart --out quickstart
Expected: 7 databases, 210 test diagrams, and this results row:
    | M1-rules | 0.990 | 0.994 | 0.000 | 1.000 | 0.934 | 0.966 | 0.918 | 0.828 | ... |
(columns: diagram accuracy, diagram F1, false-alarm rate, finding precision,
recall, F1, errors restored by fixes, diagrams fully repaired, mean time)

Step 6. (optional, needs Java) Draw the diagram, errors in red, fix in green
    python -m ercheck get-plantuml
    python -m ercheck render toy_data/cases/library__0003.puml --method m1 --repaired --out pics/library3.png
Expected: pics/library3_before.png and pics/library3_after.png

------------------------------------------------------------------------
5. REPRODUCING THE PAPER'S M1 RESULTS (full dataset)
------------------------------------------------------------------------
Score the included M1 reports (a few seconds):
    python -m ercheck evaluate --cases dataset/cases --reports dataset/reports/m1
Expected row:
    | M1-rules | 0.990 | 0.993 | 0.000 | 1.000 | 0.934 | 0.966 | 0.926 | 0.849 | ... |

Run M1 again from scratch on all 400 test diagrams (about one minute):
    python -m ercheck validate --method m1 --cases dataset/cases --out new_reports/m1

Sampled-data experiment (Figure 3 of the paper; several minutes per line):
    python -m ercheck sweep --method m1-naive --cases dataset/cases --out sweep
    python -m ercheck sweep --method m1 --cases dataset/cases --out sweep

------------------------------------------------------------------------
6. M2 (MACHINE LEARNING) AND M3 (LLM)
------------------------------------------------------------------------
[Teammates: check these commands against your final code and add your
expected results.]
M2, trained and tested by leaving one database out at a time (about 2 minutes):
    python -m ercheck ml-crossval --cases dataset/cases --out dataset/reports/m2
M3 needs an API key (see README.md, "M2 and M3"). Without one it runs in
dry-run mode and only writes the prompts it would send:
    python -m ercheck validate --method m3 --cases toy_data/cases --out m3_reports --limit 3
Compare all methods in one table:
    python -m ercheck evaluate --cases dataset/cases --reports dataset/reports/m1 dataset/reports/m2 dataset/reports/m3
