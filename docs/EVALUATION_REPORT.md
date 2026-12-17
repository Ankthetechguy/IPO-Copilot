---
title: "IPO Copilot – Evaluation report"
subtitle: "Reference case: Tonbo Imaging India Ltd · full round-3 source pack (13 files)"
author: "Ank Kala"
date: "December 2026"
---

# 1. Summary

| Measure | Result |
|---|---|
| RHP values against hand-verified gold set | **104 / 104** correct, **102 / 102** page citations correct |
| Values from the other 10 sources (NSE, ads, anchor letter, treasury slides, rating, portals, previous note / working) | **54 / 54** correct |
| Stored facts carrying a page / cell / slide reference | **100%** |
| Calculations checked against an official figure (ad, RHP, anchor letter) | **34 / 34** match, 0 mismatches (68 calculations in total) |
| Cross-source conflicts found (expected 11) | **11 / 11**, no false alarms |
| Policy rules located in the scanned policy extract | **17 / 17** with clause page and text |
| Known issues in the bank's previous note / working rediscovered | **11 / 11** |
| Anchor book rows where shares × price = amount | **43 / 43** |
| End-to-end time, cached pack | **≈3–5 s** (engine 0.2 s; outputs 0.7 s) |
| End-to-end time, first run of a new pack | ≈5 min on a 2-core VM, almost all local OCR; same 123 facts, 11 conflicts |

Reproduce with `python -m bench.bench_pack` (writes `out/evaluation.json`).

# 2. Method

- **Gold sets.** The RHP set (104 values, 102 with page numbers) was built in round 2 by reading the RHP directly. The 54 values from the other sources were checked against the page image of each document, not copied from the system's output.
- **Calculations.** Every metric is recomputed from cited inputs and compared with the figure the issuer or exchange published (price-band advertisement P/E, market cap and offer size; RHP EPS, NAV, KPIs; anchor letter totals). Tolerance is the published rounding.
- **Conflicts and reconciliation.** The expected list of disagreements was compiled by hand from the documents before scoring.
- **Latency.** Measured on a 2-core cloud VM without GPU.

# 3. Results in detail

## 3.1 Extraction by source

| Source | Method | Correct |
|---|---|---|
| RHP (554 pages) | layout text + section locators | 104 / 104 |
| NSE issue information, post-anchor parameters | text parser | 13 / 13 |
| Price-band advertisement (scanned) | local OCR | 9 / 9 |
| Anchor allocation letter | table parser | 7 / 7 |
| Treasury capital-market exposure slides | slide parser | 3 / 3 |
| CRISIL rating rationale | text parser | 7 / 7 |
| IPO Matrix, Chittorgarh snapshots (screenshots) | local OCR | 9 / 9 |
| Previous IC note, previous IPO working | docx / cell reader | 6 / 6 |

## 3.2 Conflicts the system raised

Revenue FY26 and FY25 (RHP vs CRISIL vs previous note); PAT FY26 and FY25 (RHP ₹50.88 / 72.76 cr vs CRISIL ₹52.90 / 77.36 cr – high severity); PAT margin (definition); P/E at both ends of the band (advertisement 78.83 / 74.89 vs previous note 78.81 / 74.87 – EPS basis); offer size at the lower band (employee discount not deducted in the previous working); anchor mutual-fund share (57.72% letter vs 54.98% portal, captured after the note date); existing capital-market exposure (treasury ₹902.71 cr vs previous note ₹2,345.66 cr – high); total subscription (two portals, both after the note date).

## 3.3 What the previous note and working got wrong or defined differently

Peer RoNW column repeats the EPS column; Astra Microwave basic EPS used as diluted; board table lists 7 of 9 directors with 6 wrong designations; equity share-capital row shifted by one year; P/E from a recomputed EPS (78.81 vs 78.83 published); free float 21.25% vs 14.88% excluding locked-in anchor shares, and 85.44% public in the same note; P/B of 2.65× from a net worth not in the RHP (7.25× on RHP NAV); lower-band offer size without the employee discount; profitability guideline text differs from the policy; 75 broken-reference cells in the "IPO working" sheet.

# 4. Speed

| Step | Cached pack | First run, new pack |
|---|---|---|
| Register, read and extract 13 files | 2.8–4.6 s | ≈306 s (local OCR of 40 scanned pages; the price-band advertisement alone ≈197 s) |
| Validate, calculate, policy, reconcile, exceptions | 0.2 s | 0.2 s |
| Write IC note, working, exception report, audit | 0.7 s | 0.7 s |
| Reviewer regenerate after a change | < 1 s | < 1 s |

A manual IPO working and note typically takes a credit analyst one to two working days; the system produces the cited draft in seconds and leaves the reviewer's time for judgement.

# 5. Failure cases found and how they are handled

| Failure | Effect if unhandled | Handling |
|---|---|---|
| OCR read "₹4,009.75" as "24,009.75" on a portal capture | 6× wrong market cap | Repaired only when an independent source confirms the value; logged as an OCR-uncertainty exception |
| Default OCR page mode missed the rating and market-cap rows of the policy table | Two rules unverifiable | Page-segmentation mode changed; all 17 clauses now located |
| Anchor letter has three tables with restarting serial numbers | MF share 54% instead of 57.72% | Tables split on serial restart; recomputed MF share must equal the letter's stated 57.72% |
| CRISIL figures differ from the RHP | Silent wrong PAT | Raised as a high-severity conflict; reviewer resolves with rationale |
| Portal data captured two months after the note date | Look-ahead bias | Flagged "after note date" and excluded |
| No version/date on the policy extract | Unsafe automated conclusion | Conclusion blocked until reviewer confirms the version |
| Bank figures exist only in the previous note | Stale inputs | Pre-filled, labelled "to confirm", listed as exceptions |
| Personal data in the pack (director addresses, an appraisal sheet) | Privacy leak | Never extracted; recorded as a data-protection action |

# 6. Limits of this evaluation

One reference case; the gold sets were built by the same person who built the system, so results may be optimistic on unseen RHPs. The next step is a regression set of the bank's past IPO notes, scored blind.
