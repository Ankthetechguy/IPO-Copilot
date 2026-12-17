---
title: "IPO Copilot – 10-minute demo script"
subtitle: "Teams panel, screen share from laptop"
author: "Ank Kala"
date: "December 2026"
---

# Before the call (T-30 min)

1. `python -m app.server` → open http://127.0.0.1:8000 in Chrome, zoom 100%, close other tabs.
2. Reset to a clean state: `POST /api/reset` (or delete `data/state.json`) and reload the page. Reviewer name: your name.
3. Open in a second tab the previous IC note (sample) and keep `out/app` folder open in Explorer.
4. Teams: share the **Chrome window**, not the screen. Mute notifications. Have the deck PDF open as backup.

# Script

| Time | Screen | Say (in your own words) |
|---|---|---|
| 0:00–0:45 | Deck slide: problem + principle | "An analyst spends one to two days turning a 554-page RHP plus a dozen side documents into a working and an IC note. The risk isn't speed, it's an unverified number reaching the committee. My rule: AI reads, code calculates, humans decide." |
| 0:45–1:45 | **Documents** screen | "These are the 13 files the bank gave us, under their original names – the type of each is detected from its content. Each is hashed and labelled with owner, priority and whether any AI may see it. The policy extract, treasury slides and the previous note never leave this laptop." Point at the *after note date* tags on the portal captures. |
| 1:45–2:45 | **Overview** | "In about five seconds: 339 cited facts, 11 conflicts, 34 calculations that match published figures, and the headline: only **₹20.20 crore** of mainboard IPO headroom left after a ₹595 crore application." |
| 2:45–3:45 | **Fields & evidence** → click *AD_FE p.1* on P/E, then RHP p.89 | "Every value opens its source page. P/E 78.83 is computed by code from RHP EPS ₹8.88 and matches the price-band ad exactly." |
| 3:45–5:00 | **Conflicts** → PAT FY26 | "CRISIL says ₹52.90 crore, the RHP says ₹50.88. The system doesn't choose silently. It suggests the RHP by hierarchy, I pick it and write why." Type rationale → *Resolve*. Show the high-severity existing-exposure conflict: ₹902.71 cr (treasury) vs ₹2,345.66 cr (previous note). |
| 5:00–6:15 | **Policy & limits** | Show 17 rules each linked to the scanned clause (click R4, the drawer opens policy p.40). "Holding under 1% only if QIB is over 14.84× subscribed; allotment under ₹50 crore only above 11.9×." Show the banner: "The extract has no version date, so the conclusion is blocked until I confirm it." Confirm with a reference. |
| 6:15–7:00 | **Scenarios & anchor** | Oversubscription table; anchor book: 57.72% mutual funds through 25 schemes, recomputed and matching the letter; 43/43 rows add up. |
| 7:00–8:00 | **Previous note check** | "Re-deriving the bank's own sample note from sources found 11 differences: the peer RoNW column is a copy of EPS, 7 of 9 directors with wrong roles, P/B 2.65× on a net worth not in the RHP. This is the kind of error the tool exists to catch." |
| 8:00–9:00 | **Review & outputs** → approve two sections → *Regenerate* → open the .docx and .xlsx | "Every override and approval flows into a new version. The note follows the bank's layout with each figure tagged FACT, CALC or REVIEWER and its page. The working is live formulas over a cited Inputs sheet." |
| 9:00–9:40 | **Audit trail** → Export CSV | "Who changed what, when, before and after, and why." |
| 9:40–10:00 | Deck: results + next steps | "104/104 RHP values, 54/54 from the other sources, 34/34 calculations, 11/11 conflicts. Next: SSO and maker-checker, treasury-system connector, and a blind test on past notes." |

# Likely panel questions

- **What if the LLM hallucinates?** Default run uses no LLM. Where Gemini is enabled (public RHP only) every value must come with a page that the code re-checks; values without grounding are rejected.
- **Does confidential data go to Gemini?** No. `llm_allowed` is false for policy, treasury, previous note and working; they're parsed locally.
- **Another IPO?** Readers are rule-based per document type; a new RHP needs locator checks. Evaluated on one case; next step is a regression set.
- **Why is the conclusion blocked?** The supplied policy pages show no version or approval date. The bank must confirm the current version.
- **Where do net worth and current exposure come from?** Not in any supplied bank source, so they're pre-filled from the previous note and flagged "to confirm".
- **GMP?** No approved, dated source as of the note date; shown with a caveat, never used in a test.

# If something breaks

Restart the server (≈5 s). If the browser misbehaves, walk through the outputs in `out/app` and the deck backup slides.
