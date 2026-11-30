# Handoff: M3, the LLM method, and the combined method (Teammate 3)


> **Update 11/23: diagrams are now PlantUML files.** At the professor's request the
> diagrams are no longer our own JSON format: every diagram is a standard
> PlantUML Chen ER diagram (`*.puml`, see `FORMATS.md` §1), which any PlantUML
> viewer draws. Your code still receives the same Python dict from
> `load_diagram()`, so the only change is the file name (`<id>.puml` instead of
> `<id>.diagram.json`); relationship ids are now their diagram names (e.g.
> `Track_AlbumId`). Use the new zip; if you already changed files, copy your
> edits into `ercheck/validators/{ml,llm}.py` of the new version.
> For M3 this is good news: the prompt now contains the PlantUML diagram itself,
> which reads like a real ER diagram to the model.

## Your job in one sentence
Build a validator that sends each diagram plus sample data to a language model
**automatically through its API**, turns the answer into a standard report, then
combine it with M1 into the method we expect to be best.

## Get running (10 minutes, no API key needed yet)
```bash
pip install -r requirements.txt
python -m ercheck quickstart                                  # checks your setup
python -m ercheck validate --method m3 --cases dataset/cases --out /tmp/m3 --limit 3
```
With no provider set, M3 runs in **dry-run** mode: it writes the exact prompts to
`.llm_cache/*.prompt.txt` without calling anything. Read one; that's what the model sees.
`dataset/` comes from `ercheck_dataset_results.zip`. Read `FORMATS.md` and the
"Six error types" table in `README.md` first.

## Choose a model and run everything (budget: under $10 total)

Recommended: **Claude Haiku 5.5** (`claude-haiku-5-5`, $0.10 / $0.50 per million
input/output tokens) for all variants, plus **Claude Sonnet 5.5**
(`claude-sonnet-5-5`, $2 / $10) as the "strong model" comparison. Our prompts
are 2,200–6,400 tokens. Measured estimates (`--estimate`, no API calls):

| Run | Haiku 5.5 | Sonnet 5.5 |
|---|---|---|
| All 5 variants on the 100-case subset | about $0.30 | about $6 |
| Base variant on all 400 cases | about $0.21 | about $4.24 |

```bash
export ANTHROPIC_API_KEY=sk-...          # never commit or share this
export ERCHECK_LLM_PROVIDER=anthropic ERCHECK_LLM_MODEL=claude-haiku-5-5
export ERCHECK_PRICE_IN=0.10 ERCHECK_PRICE_OUT=0.50

# 0) check cost first (no calls)
python -m ercheck llm-experiments --cases dataset/cases --out dataset/llm_haiku --per-source 10 --estimate
# 1) smoke test: 2 cases per database, base variant only
python -m ercheck llm-experiments --cases dataset/cases --out dataset/llm_haiku --per-source 2 --variants base
# 2) all variants + both combined methods on the 100-case subset -> llm_variants.md (paper table)
python -m ercheck llm-experiments --cases dataset/cases --out dataset/llm_haiku --per-source 10
# 3) best variant on all 400 cases, then compare with M1 and M2
python -m ercheck validate --method m3 --cases dataset/cases --out dataset/reports/m3
python -m ercheck validate --method combined --cases dataset/cases --out dataset/reports/combined
python -m ercheck evaluate --cases dataset/cases --reports dataset/reports/m1 dataset/reports/m2 dataset/reports/m3 dataset/reports/combined --out dataset/results
```
Repeat step 2 with `ERCHECK_LLM_MODEL=claude-sonnet-5-5 ERCHECK_PRICE_IN=2 ERCHECK_PRICE_OUT=10`
and `--out dataset/llm_sonnet` for the cheap-vs-strong comparison. Answers are
cached, so rerunning never pays twice. Other providers: OpenAI
(`ERCHECK_LLM_PROVIDER=openai`) or a free local model with Ollama
(`ERCHECK_LLM_PROVIDER=ollama`, `ERCHECK_LLM_MODEL=llama3.1:8b`).

## What already works (starter kit, `ercheck/validators/llm.py`)
* **Prompt v2 (default):** error definitions, a step-by-step checklist, one
  worked example, the PlantUML diagram, and 30 reproducible sample rows per
  table (with each table's total size, so the model knows it sees a sample).
  `ERCHECK_LLM_PROMPT=v1` gives the definitions-only prompt for comparison.
* **API calls:** Claude, OpenAI or Ollama through plain HTTP, temperature 0, retries.
* **Parsing:** pulls the JSON answer out, **drops hallucinated findings** (an
  unknown relationship or entity; counted in each report's `dropped` field), and
  adds standard fixes.
* **Combined methods** (`--method combined`, `ERCHECK_COMBINE=missing|new-objects`):
  `missing` = all M1 findings + the LLM's missing-relationship findings M1 didn't
  report; `new-objects` = all M1 findings + any LLM finding about an object M1
  said nothing about.
* **`llm-experiments`:** runs every variant and both combined methods on the
  same balanced 100-case subset (10 per database) and writes `llm_variants.md`
  (F1, missing-relationship F1, false alarms, hallucinations dropped, tokens, cost).

## Your tasks (this is your contribution, so own it)

| # | Task | Due |
|---|---|---|
| 1 | Get an Anthropic API key (console.anthropic.com, add about $10 credit); run step 0 (estimate) and step 1 (smoke test); read 3–4 answers in `dataset/llm_haiku/cache/` | Wed 11/25 |
| 2 | Step 2 with Haiku and with Sonnet: the variants table (`llm_variants.md`) | Sun 11/29 |
| 3 | Step 3: best variant + combined method on all 400 cases; one `evaluate` with M1, M2, M3, combined | Tue 12/01 |
| 4 | Error analysis: pick 3 cases where the LLM beat M1 (e.g. `ReportsTo` -> Employee) and 3 where it failed or made things up. These are your Discussion examples and booth stories | Wed 12/02 |
| 5 | Optional: try one prompt improvement of your own (`DEFINITIONS` / `CHECKLIST` in `llm.py`) and add it as a variant in `llm_experiments.py` | Wed 12/02 |
| 6 | Poster draft (Thu 12/03) and paper sections 1 (Intro), 2.3 (LLM method), your Results part, and References | Mon 12/07 |

Use `ERCHECK_LLM_CACHE=.llm_cache_<variant>` per variant so they don't mix, and a
different `--out` folder per variant.

## Rules for a fair comparison (graders will ask)
* The model sees only the diagram and sample rows, never `*.label.json` (the answer key).
* Same 400 cases and the same `evaluate` command as M1 and M2.
* Temperature 0 and cached answers make the results repeatable; say so in the paper.

## What we expect (your hypothesis to test)
M1 misses references whose names don't match (`ReportsTo` → Employee,
`dest` → airport, `manager_id` → employee). An LLM should understand those. It
will likely be worse at exact counting and will sometimes invent errors. That's
why the combined method should be the best overall.

## Questions to be ready for at the booth
* Isn't this just asking ChatGPT? (No: it's an automated pipeline with fixed prompts, structured output, hallucination filtering, and it's benchmarked on 400 labeled cases.)
* How do you stop it making things up? (Target validation; temperature 0; the combined method only trusts it where rules are blind.)
* What does it cost per diagram?
