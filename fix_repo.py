"""Put the uploaded PlantUML version of ERCheck in the right places in the repo.

Run from the repository's top folder (the one containing ercheck_code/):
    python fix_repo.py            # shows what it will do, changes nothing
    python fix_repo.py --apply    # does it

Only files from our own uploads and the old JSON-format files are touched.
If a teammate changed ml.py or llm.py after 2:59 pm on 11/30, the script stops
without changing anything.
"""
import hashlib
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path.cwd()
CODE = ROOT / "ercheck_code" / "ercheck"
DSET = ROOT / "ercheck_dataset_results" / "ercheck"
NEW_CODE = CODE / "1_code"
NEW_TOY = CODE / "ercheck" / "2_toy_data" / "toy_data"
DATA_ZIP = DSET / "dataset" / "dataset_11-30.zip"

# teammates' files as they were in the 2:59 pm snapshot (line endings ignored)
EXPECTED = {
    CODE / "ercheck" / "validators" / "ml.py": "619fa4fcc320f7cbfca869f78db0247e58449264cd111b8872557bd1f4aa5664",
    CODE / "ercheck" / "validators" / "llm.py": "6040dc3242bdc0d8cee49dfee04e7d3e8f6278fc9e82a0abff103a333fd49d85",
}

# old JSON-format files that the new version replaces
OLD_TOY = ["cases/*.diagram.json", "cases/*.label.json", "clean/*.diagram.json", "manifest.csv"]
OLD_DATASET = ["cases/*.diagram.json", "cases/*.label.json", "clean/*.diagram.json", "reports/m1/*.report.json",
               "reports/m2/*.report.json", "results/*", "figures/*", "sweep/sweep_m1.csv", "manifest.csv",
               "dataset_stats.md", "dbs/*", "dataset_11-30.zip", "README_dataset.txt"]

GITIGNORE = """# Python
__pycache__/
*.pyc
.pytest_cache/

# secrets and local tools
.env
tools/plantuml.jar

# generated / temporary output
quickstart/
.llm_cache*/
*.pkl
dataset/sweep/*_rows_*/

# OS files
.DS_Store
Thumbs.db
"""


def sha(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def matching(folder, patterns):
    files = []
    for pat in patterns:
        files += [p for p in folder.glob(pat) if p.is_file()]
    return sorted(set(files))


def main():
    apply = "--apply" in sys.argv
    if not (CODE.is_dir() and DSET.is_dir()):
        sys.exit("Run this from the repo's top folder (the one that contains ercheck_code/).")
    if not NEW_CODE.is_dir() and (CODE / "ercheck" / "plantuml.py").exists():
        sys.exit("Looks like the repo is already fixed (no 1_code folder, plantuml.py present).")
    for needed in (NEW_CODE, NEW_TOY, DATA_ZIP):
        if not needed.exists():
            sys.exit(f"Missing {needed.relative_to(ROOT)}; did you `git pull` first?")

    changed = [p for p, h in EXPECTED.items() if p.exists() and sha(p) != h]
    if changed:
        print("STOPPED, nothing was changed. A teammate edited these files after 2:59 pm:")
        for p in changed:
            print("   ", p.relative_to(ROOT))
        sys.exit("Send these files to be merged into the new version before running this script.")

    old_toy = matching(CODE / "toy_data", OLD_TOY)
    old_data = matching(DSET / "dataset", OLD_DATASET)
    new_files = [p for p in NEW_CODE.rglob("*") if p.is_file()]
    print(f"1. Copy {len(new_files)} new code files from 1_code/ into ercheck_code/ercheck/ (replacing old ones)")
    print(f"2. Replace toy_data/: remove {len(old_toy)} old JSON files, add {sum(1 for p in NEW_TOY.rglob('*') if p.is_file())} new files")
    print("3. Remove the upload folders 1_code/ and ercheck/2_toy_data/")
    print(f"4. Replace the dataset: remove {len(old_data)} old files, unzip dataset_11-30.zip in their place")
    print("5. Add .gitignore")
    if not apply:
        print("\nNothing changed yet. Run again with --apply to do it.")
        return

    for src in new_files:
        dest = CODE / src.relative_to(NEW_CODE)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    for p in old_toy:
        p.unlink()
    for src in [p for p in NEW_TOY.rglob("*") if p.is_file()]:
        dest = CODE / "toy_data" / src.relative_to(NEW_TOY)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    shutil.rmtree(NEW_CODE)
    shutil.rmtree(CODE / "ercheck" / "2_toy_data")

    zip_bytes = DATA_ZIP.read_bytes()
    for p in old_data:
        p.unlink()
    for d in sorted((DSET / "dataset").rglob("*"), key=lambda x: -len(x.parts)):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    tmp = DSET / "_dataset_tmp.zip"
    tmp.write_bytes(zip_bytes)
    with zipfile.ZipFile(tmp) as z:
        z.extractall(DSET)  # the zip holds a top-level dataset/ folder
    tmp.unlink()
    (CODE / ".gitignore").write_text(GITIGNORE)

    left = [p for p in (DSET / "dataset").rglob("*.diagram.json")] + \
           [p for p in (CODE / "toy_data").rglob("*.diagram.json")]
    print(f"\nDone. Old JSON diagrams left: {len(left)} (should be 0).")
    print("Next: cd ercheck_code/ercheck && python -m pytest -q   (expect 16 passed, 1 skipped)")


if __name__ == "__main__":
    main()
