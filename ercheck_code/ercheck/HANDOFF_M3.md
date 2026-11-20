# Handoff: M3, the LLM method, and the combined method (Teammate 3)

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

## Choose a model (decide by Sat 11/21)

| Option | Setup | Cost |
|---|---|---|
| Claude | `ERCHECK_LLM_PROVIDER=anthropic`, `ANTHROPIC_API_KEY=...`, `ERCHECK_LLM_MODEL=claude-haiku-5-5` (or a stronger one) | paid, check current price |
| OpenAI | `ERCHECK_LLM_PROVIDER=openai`, `OPENAI_API_KEY=...`, `ERCHECK_LLM_MODEL=...` | paid, check current price |
| Free local model | install Ollama, `ollama pull llama3.1:8b`, `ERCHECK_LLM_PROVIDER=ollama`, `ERCHECK_LLM_MODEL=llama3.1:8b` | free, slower |

A prompt is about 1,600–7,500 tokens (Sakila is the largest), so 400 diagrams come to about two million input
tokens. Set `ERCHECK_PRICE_IN` / `ERCHECK_PRICE_OUT` (USD per million tokens,
from the provider's pricing page) and every report records its cost. **Start
with `--limit 20`.** Answers are cached in `.llm_cache/`, so reruns are free.
Never commit or share your API key.

```bash
export ERCHECK_LLM_PROVIDER=anthropic ERCHECK_LLM_MODEL=claude-haiku-5-5 ANTHROPIC_API_KEY=sk-...
python -m ercheck validate --method m3 --cases dataset/cases --out dataset/reports/m3 --limit 20
python -m ercheck evaluate --cases dataset/cases --reports dataset/reports/m1 dataset/reports/m3
```
(`evaluate` scores only the cases that have reports, so `--limit` runs are fine for testing.)

## What already works (starter kit, `ercheck/validators/llm.py`)
* **Prompt:** error definitions, target format, the diagram as text, and 30
  reproducible sample rows per table.
* **API calls:** Claude, OpenAI or Ollama through plain HTTP, temperature 0, retries.
* **Parsing:** pulls the JSON answer out, **drops hallucinated findings** (an
  unknown relationship or entity; counted in each report's `dropped` field), and
  adds standard fixes.
* **Combined method** (`--method combined`): all M1 findings plus the LLM's
  missing-relationship findings that M1 didn't report.

## Your tasks (this is your contribution, so own it)

| # | Task | Due |
|---|---|---|
| 1 | Pick a provider and model; run 20 cases; read the answers in `.llm_cache/` | Sat 11/21 |
| 2 | Improve the prompt (`DEFINITIONS`): add a worked example, ask it to check each relationship step by step. Keep notes of each version and its score (that's a paper table) | Wed 11/25 |
| 3 | Full 400-case run with your best prompt | Sun 11/29 |
| 4 | Variants to compare (pick 2–3): diagram as `json` vs `text` (`ERCHECK_LLM_FORMAT`); 10 / 30 / 100 sample rows (`ERCHECK_LLM_ROWS`); cheap vs strong model | Wed 12/02 |
| 5 | Combined method: run it, then try a better strategy (e.g. let the LLM veto M1's findings when data is sampled). Report fix accuracy | Wed 12/02 |
| 6 | Hallucination rate (sum of `dropped`) and total cost: one small table | Wed 12/02 |
| 7 | Poster draft (Thu 12/03) and paper sections 1 (Intro), 2.3 (LLM method), your Results part, and References | Mon 12/07 |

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
