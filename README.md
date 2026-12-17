# IPO Copilot – Round 3 prototype

AU Small Finance Bank hackathon · Problem statement 2 (IPO note and investment working automation) · Reference case: Tonbo Imaging India Ltd.

**AI reads. Code calculates. Humans decide.** The prototype reads the full source pack (RHP, NSE circulars, price-band ads, anchor letter, rating rationale, Investment Policy extract, treasury exposure slides, portal snapshots, the bank's previous note and working), cites every value to its page, raises conflicts instead of choosing silently, calculates and tests policy deterministically, and drafts the IC note and IPO working in the bank's format for a reviewer to check, correct, approve and regenerate.

## Run it locally (Windows / macOS / Linux, Python 3.10+) – the full version

```
pip install -r requirements.txt
python -m app.server            # opens the reviewer workbench at http://127.0.0.1:8000
```

Put the source pack in `data/inputs/` **with any file names**, or add the files from the Documents screen in the browser. Each document's type is detected from its content (RHP, NSE notices, price-band ads, anchor letter, rating rationale, policy extract, treasury slides, portal snapshots, previous note and working) and can be changed in the UI. The review starts automatically when an RHP is present.

Command line alternative: `python run_all.py out --inputs <folder> [--note-date YYYY-MM-DD]`. Evaluation: `python -m bench.bench_pack`.
On Windows use `python -X utf8 ...` if your console is not UTF-8. Poppler and Tesseract are needed only for documents that are not already in `data/cache` (scanned pages are OCR'd locally on first use).

## Hosted demo (Railway) – public documents only

The same app runs as a hosted demo with `IPO_MODE=hosted`: a password page, a clear warning that it is a third-party server, an "I understand" checkbox before any upload, a one-click **sample IPO** (public Tonbo documents in `sample/`), per-visitor temporary workspaces deleted after `WORKSPACE_TTL_MIN` minutes, and **illustrative example policy rules** (`config/policy_rules_example.json`) – a bank's real policy is never placed on the hosted server.

Deploy: push this repo to GitHub → Railway → New project → Deploy from GitHub repo (it uses the `Dockerfile`, which installs Tesseract and Poppler) → Variables: `APP_PASSWORD` (required), `WORKSPACE_TTL_MIN=120` (optional), `GEMINI_API_KEY` (optional; enables "read the RHP with Gemini") → Settings → Networking → Generate domain.

## Results (full pack)

| | |
|---|---|
| RHP values vs gold | 104/104, citations 102/102 |
| Other sources vs gold | 54/54 |
| Calculations matching published figures | 34/34 |
| Conflicts found | 11/11 |
| Policy rules grounded to clause pages | 17/17 |
| Issues found in the bank's previous note/working | 11/11 |
| Time (cached / first run) | ~3-5 s / ~5 min (local OCR) |

## Layout

```
ipo_copilot/   readers, OCR, policy grounding, engine, reconciliation, exceptions, outputs
app/           FastAPI reviewer workbench (local only)
config/        source templates (priority, owner, classification, LLM permission), bank policy rules, example rules for the hosted demo
sample/        public documents of the reference IPO and their OCR cache (hosted demo)
bench/         gold sets and evaluation
docs/          technical note, evaluation report, demo script
data/inputs    the bank's pack  -- CONFIDENTIAL, never commit
data/cache     OCR / text cache -- contains document text, never commit
```

## Data handling

Confidential files (policy extract, treasury slides, previous note and working) are processed only on the local machine and are never sent to any AI service. Directors' addresses and an unrelated staff sheet in the sample working are not extracted. See `docs/TECHNICAL_NOTE.md` §4–5 for the controls and the register of external models, APIs and libraries.
