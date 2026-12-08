# IPO Copilot

**AU Small Finance Bank Hackathon · Problem Statement 2: IPO Note and Investment Working Automation**

Evidence-first AI for the IPO Working and Investment Committee (IC) note.
**AI reads. Code calculates. Humans decide.**

- **AI reads:** Gemini extracts facts from the RHP. Every value carries its file, page, unit, period and the line it came from.
- **Code calculates:** deterministic Python computes every ratio and policy check, with formula and inputs shown. The LLM never does maths.
- **Humans decide:** conflicts and gaps become exceptions for a reviewer. The system never makes or recommends an investment decision.

## Results on the real Tonbo Imaging RHP (554 pages)

| Measure | Gemini reader | Rule-based reader |
|---|---|---|
| Hand-verified values extracted correctly | **104 / 104** | 104 / 104 |
| Page citations pointing to the right page | **102 / 102** | 102 / 102 |
| Values not found on the cited page (hallucinated citations) | **0** | — |
| Recomputed ratios matching the RHP's certified figures | **26 / 26** | 26 / 26 |
| Arithmetic and cross-source validation checks passing | **49 / 49** | 49 / 49 |
| `[●]` placeholders guessed | **0 of 2** | 0 of 2 |
| End-to-end time | 4.8 min (9 Gemini calls) | 2.2 s |

Ratios recomputed and matched: EBITDA, EBITDA margin, PAT margin, net debt, net debt to EBITDA, RoNW, NAV per share, and the industry P/E average.
The 104 gold values were verified by hand against the RHP pages ([`bench/gold.json`](bench/gold.json)).

## Generated outputs (open these first)

| Output | Rule-based run | Gemini run |
|---|---|---|
| IC note draft (PDF, view in browser) | [IC_Note_Draft_Tonbo.pdf](results/rule_based/IC_Note_Draft_Tonbo.pdf) | |
| IC note draft (Word) | [IC_Note_Draft_Tonbo.docx](results/rule_based/IC_Note_Draft_Tonbo.docx) | [IC_Note_Draft_Tonbo.docx](results/gemini/IC_Note_Draft_Tonbo.docx) |
| IPO Working (Excel, 10 sheets) | [IPO_Working_Tonbo.xlsx](results/rule_based/IPO_Working_Tonbo.xlsx) | [IPO_Working_Tonbo.xlsx](results/gemini/IPO_Working_Tonbo.xlsx) |
| Exception report | [exception_report.csv](results/rule_based/exception_report.csv) | [exception_report.csv](results/gemini/exception_report.csv) |
| Scores | [benchmark.json](results/rule_based/benchmark.json) | [benchmark.json](results/gemini/benchmark.json) |
| Run summary | [run_summary.json](results/rule_based/run_summary.json) | [run_summary.json](results/gemini/run_summary.json) |
| Every extracted value with its page | [field_records.json](results/rule_based/field_records.json) | |
| Audit log | [audit_log.jsonl](results/rule_based/audit_log.jsonl) | |

The IPO Working workbook contains: Summary, Financials (each row cites its page), Analysis (live Excel formulas),
Calc_Lineage, Policy_Checks, Exceptions, Extracted_Fields, Validation_Checks, Sources and Audit_Log.

## What the system told the reviewer about Tonbo

- Policy status: **automated conclusion blocked**. The policy version is unverified and 5 checks need inputs that were not supplied.
- Passes: profitable in FY24–FY26; public free float after the offer 82.11%.
- Market cap ≥ ₹2,000 crore passes only if the upper price band is at least ₹349.15 per share (the RHP shows the price as [●]).
- The bank's holding stays below 1% for any allotment up to 572,820 shares.
- Flags: Q1 FY27 three-month loss; 5.15% of shares being released from pledge; FY25/FY24 are standalone while FY26 is consolidated; the cover-page seller table lists 10 of the 13 sellers (the full list reconciles exactly).

## How it works

```
RHP PDF ─► ingest (checksum, page index) ─► reader (Gemini or rule-based) ─► evidence records
       ─► validation: page grounding · cross-footing · cross-source · comparability · completeness
       ─► calculation engine (Python, with lineage) ─► policy engine (rules file with clause refs)
       ─► IPO Working (.xlsx) · IC note draft (.docx) · exception report · audit log
```

**Page grounding:** every value Gemini returns must literally appear on the page it cited. If it does not, or Gemini cites
a page it was not shown, the value is marked "Unverified citation" and raised as an exception, never silently corrected.
[`tests/test_llm_plumbing.py`](tests/test_llm_plumbing.py) plants a wrong digit and a wrong page in the reader's output and checks both are caught.

## Run it yourself

```
pip install -r requirements.txt
# put the RHP at data/tonbo_rhp.pdf
python run.py data/tonbo_rhp.pdf out/rule_based              # rule-based reader, no API key
python -m bench.bench out/rule_based                          # score against the gold set

# Gemini reader (key stays in your terminal, never in a file)
#   PowerShell:  $env:GEMINI_API_KEY="your-key"
#   Mac/Linux:   export GEMINI_API_KEY="your-key"
python run_gemini_test.py data/tonbo_rhp.pdf                  # optional: GEMINI_MODEL (default gemini-3.6-flash)

python -m tests.test_llm_plumbing                             # offline test: injected reader mistakes are caught
```

## Limits of this prototype

- Tested on one RHP so far. Next: a second, unseen IPO.
- In the Gemini run, net debt to EBITDA was not returned (flagged as missing), and the standalone/consolidated column change was not reported. The rule-based reader caught it.
- The gold set was built by hand from the RHP; the bank's sample IPO Working and IC note were not available.
- Not available to the prototype: anchor allocation file, price-band advertisement, rating rationale, Investment Policy extract and Capital Market Exposure summary. The related checks are blocked, not guessed. Policy thresholds come from the problem statement.
- IC note narrative sections are placeholders; the reviewer screen is the main build-phase item.

---
Built by Ank Kala (Automation Specialist, Avisa healing and fitness) · solo entry
