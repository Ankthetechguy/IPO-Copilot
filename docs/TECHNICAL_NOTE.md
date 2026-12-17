---
title: "IPO Copilot – Technical note"
subtitle: "AU Small Finance Bank hackathon · Problem statement 2 · Round 3 prototype"
author: "Ank Kala"
date: "December 2026"
---

# 1. What the prototype does

IPO Copilot turns the IPO source pack into a draft Investment Committee (IC) note, an IPO working with live formulas, an exception report and an audit trail, and gives a reviewer a local web workbench to check every number against its source page, resolve conflicts, override values, approve sections and regenerate.

Design rule: **AI reads. Code calculates. Humans decide.** Language models (optional) only read public documents and must return a page reference for every value. All arithmetic, limit tests and policy tests are deterministic Python. The system never recommends investing and never executes anything.

# 2. Architecture

| Layer | Module | What it does |
|---|---|---|
| Source register | `classify.py`, `pack.py`, `config/sources.json` | Detects each file's type from its content (any file name; scanned files get a quick local OCR of page 1), then registers it with SHA-256, owner, classification, version date, capture time, priority (1–6) and whether an LLM may read it. The reviewer can change a detected type in the UI. A reader that fails flags its document instead of stopping the pack. |
| Readers | `extract.py` (RHP locator), `readers.py`, `ocr.py`, `textcache.py`, `rhp_sections.py`, `llm_reader.py` (optional) | Text-layer PDFs via Poppler layout text; scanned pages via local Tesseract OCR; tables via pdfplumber; slides via python-pptx; the previous note and working via python-docx / openpyxl. Every value is stored as a *Fact* with document, page, excerpt, method and confidence. |
| Policy grounding | `policy_clauses.py`, `config/policy_rules.json` | Each of the 17 rules is located in the scanned policy extract and carries the printed page and the OCR text of its clause. |
| Validation | `validate.py`, `facts.py` | Cross-footing of statements, EPS/NAV re-derivation, and cross-source comparison with tolerances. Disagreements become *conflicts* with the hierarchy's suggested value. |
| Engine | `engine.py` | Resolves each input (reviewer override › reviewer resolution › highest-priority source), calculates 68 metrics with lineage, limits and headroom, oversubscription scenarios, anchor analytics, free float (two definitions) and the 17 policy tests. |
| Reconciliation | `reconcile.py` | Re-derives the bank's previous note and working from sources and classifies each difference (definition, methodology, error, template). |
| Exceptions | `exceptions2.py` | One register for conflicts, missing or after-note-date data, bank inputs to confirm, policy items, OCR repairs, risk observations, data-protection actions and reconciliation differences. |
| Outputs | `outputs2.py`, `run_all.py` | IC note (.docx) in the bank's layout with FACT / CALC / NARRATIVE / REVIEWER labels and page citations; IPO working (.xlsx) whose summary sheet is formulas over a cited *Inputs* sheet; exception CSV; JSONL audit. |
| Workbench | `app/server.py`, `app/static/index.html` | FastAPI. Documents screen (upload, detected types, progress), evidence viewer that renders the cited page with the excerpt highlighted, conflicts, policy and limits, scenarios, reconciliation, exceptions, approvals, regenerate, audit export. Local mode binds to 127.0.0.1; hosted mode (`IPO_MODE=hosted`) adds a password, a third-party-server warning, per-visitor temporary workspaces and example policy rules. |

# 3. Source hierarchy and conflict handling

1 RHP → 2 official exchange / issuer / lead-manager update → 3 anchor filing → 4 Investment Policy and treasury data → 5 approved, time-stamped snapshot → 6 previous notes and workings (format and logic only). When two sources disagree beyond tolerance the system records a conflict with every value and page, suggests the higher-priority value, and leaves the decision to the reviewer, who must enter a rationale. Data captured after the note date (17 Oct 2026) is flagged and not used.

# 4. Security and data handling

| Requirement (bank Read Me §6 / problem statement) | How the prototype meets it |
|---|---|
| No confidential data to unapproved public AI services | `llm_allowed` is false for the policy extract, treasury slides, previous note and working; those are read only on the local machine. The default run uses no LLM at all. |
| Mask data not needed | Directors' home addresses are never extracted; a staff-appraisal sheet found in the sample working is skipped; neither appears in any output. |
| Every material fact has a source and page | 100% of stored facts carry a document and page / cell / slide reference; the note prints them beside each figure. |
| Deterministic, reproducible calculations | Pure Python; the Excel working recomputes the same figures with live formulas from a cited Inputs sheet. |
| Timestamp for changeable market data | Portal snapshots carry capture time; GMP is shown with source and a non-reliance caveat and is not used in any test. |
| No investment approval | Recommendation fields are left for the reviewer; the policy conclusion is blocked until the policy version is confirmed. |
| Audit trail | Ingestion, extraction and every reviewer action are logged with time, user, before / after and reason; exportable as CSV. |
| Secrets | The optional Gemini key is read from an environment variable only; nothing is committed. |

The local workbench binds to 127.0.0.1 only and makes no outbound calls.

**Hosted demo.** A separate deployment for the panel to try the product. It runs on a third-party cloud (Railway), so it is treated as an unapproved platform: the page warns visitors and asks them to confirm before any upload that they will use public documents only; it ships only public documents (the reference IPO's RHP, exchange notices, ads, anchor letter, rating rationale, portal snapshots); it never holds the bank's policy, treasury data or previous note – policy tests use clearly labelled example rules and example bank figures; each visitor's files live in a temporary workspace deleted after two hours; access is password-protected; Gemini is off unless the visitor switches it on, and then only reads the RHP.

# 5. External models, APIs, libraries and datasets used

| Component | Type | Use | Data sent outside the machine |
|---|---|---|---|
| Google Gemini API (gemini-3.6-flash), optional | External LLM API | Alternative reader for the public RHP only (round-2 benchmark) | Public RHP pages only, when enabled |
| Tesseract OCR 5 | Local library | Scanned policy extract, price-band ads, portal snapshots | None |
| Poppler (pdftotext, pdftoppm) | Local tools | PDF layout text and page images | None |
| PyMuPDF, pdfplumber | Python libraries | Page rendering, highlighting, table parsing | None |
| python-docx, openpyxl, python-pptx | Python libraries | Read the sample note / working / treasury slides; write outputs | None |
| FastAPI, Uvicorn | Python libraries | Local reviewer workbench | None |
| IPO Matrix, Chittorgarh page captures | Third-party data (supplied in pack) | Cross-check only; flagged as after the note date | None |

# 6. How to run (Windows, macOS or Linux)

```
pip install -r requirements.txt
python -m app.server               # workbench → http://127.0.0.1:8000 (any file names in data/inputs, or upload in the UI)
python run_all.py out --inputs <folder>   # command-line pipeline (≈3–5 s with the supplied cache)
python -m bench.bench_pack         # evaluation → out/evaluation.json
```

`data/cache` holds the OCR and layout text of the supplied pack keyed by file hash, so the same pack runs identically on a machine without Poppler or Tesseract. A new pack needs both installed (first run ≈5 minutes, mostly OCR).

# 7. Known limitations

- Scored on one reference case (Tonbo) and run on a second, unseen RHP (Swiggy) without errors. The readers follow the standard SEBI RHP structure and read period columns from the document, and values that are not found are marked "not found" rather than guessed, but other RHPs, exchange pages and portal layouts have not yet been tested. Portal-snapshot readers are site-specific.
- Bank-internal figures (net worth, capital funds, existing mainboard exposure, proposed amount) are not in any supplied bank source; they are pre-filled from the previous note and flagged for confirmation.
- GMP has no approved, dated source as of the note date.
- The policy extract shows no version or approval date; the automated conclusion stays blocked until a reviewer confirms it.
- Narrative sections are deliberately extractive (RHP text with citations); AI-drafted prose is optional and labelled NARRATIVE.

# 8. Path to production

Bank SSO and maker-checker roles; database instead of a JSON state file; connectors to the treasury limits system and approved market-data feeds; a bank-approved private LLM endpoint for narrative drafting; a regression pack of past IPO notes as a test set.
