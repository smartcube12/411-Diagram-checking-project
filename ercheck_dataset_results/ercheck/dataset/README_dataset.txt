The full dataset is stored as one zip file because the GitHub website can only
upload 100 files at a time (the dataset has about 2,500 files).

To use it: download dataset_11-30.zip, unzip it inside the project folder
ercheck_code/ercheck/ so that you get ercheck_code/ercheck/dataset/, then run
commands from ercheck_code/ercheck/, for example:

    python -m ercheck evaluate --cases dataset/cases --reports dataset/reports/m1 dataset/reports/m2

Contents: 10 SQLite databases (dbs/), correct diagrams (clean/), 400 test
diagrams with answer keys (cases/), M1, M1-naive and M2 reports (reports/),
results tables (results/), sweep results (sweep/) and figures (figures/).
