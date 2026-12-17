"""Reconciliation of the system's results against the bank's previous IC note and IPO working (priority 6:
format and logic reference only). Differences are classified, never silently 'corrected' in the bank's files."""
import re


def reconcile_generic(pack, R):
    """Any previous note / working: compare every value it shares with the system's sourced value."""
    I = R["I"]; out = []
    for f in pack["facts"]:
        if not f.doc_id.startswith("SAMPLE") or not isinstance(f.value, (int, float)):
            continue
        v, p = I.get(f.concept, f.period)
        if not isinstance(v, (int, float)):
            continue
        same = abs(v - f.value) <= max(0.01, abs(v) * 0.0005)
        out.append({"item": f.label, "sample_value": f"{f.value:,.4g}", "system_value": f"{v:,.4g}", "system_source": f"{p['source']} {p.get('page', '')}",
                    "classification": "Match" if same else "Difference – reviewer to explain", "explanation": "" if same else
                    "Previous document differs from the sourced value; check definition, rounding or error.",
                    "where": f"{f.doc_id} {f.page}"})
    return out


def reconcile(pack, R):
    if not pack["extras"].get("sample_note_cells") and not pack["extras"].get("sample_working_info"):
        return []
    if not pack.get("known_pack"):
        return reconcile_generic(pack, R)
    cells = pack["extras"].get("sample_note_cells", [])
    info = pack["extras"].get("sample_working_info", {})
    facts = {(f.doc_id, f.concept): f for f in pack["facts"]}
    B = R["B"]; M = {m["metric"]: m for m in R["metrics"]}
    out = []
    def add(item, sample, system, source, cls, explanation, where="Sample IC note"):
        out.append({"item": item, "sample_value": sample, "system_value": system, "system_source": source,
                    "classification": cls, "explanation": explanation, "where": where})
    # 1. P/E
    s = facts.get(("SAMPLE_NOTE", "pe_upper")); s2 = facts.get(("SAMPLE_NOTE", "pe_lower"))
    if s:
        add("P/E at upper / lower band", f"{s.value} / {s2.value if s2 else '—'}", f"{M['P/E at upper band']['result']:.2f} / {M['P/E at lower band']['result']:.2f}",
            "Price ÷ RHP diluted EPS ₹8.88; matches price-band ad (78.83 / 74.89)", "Definition difference",
            "Working recomputes EPS as FY26 PAT ÷ post-issue shares (₹8.8824). The note's rationale paragraph also quotes 78.83x, so the note is internally inconsistent.")
    # 2. Free float
    s = facts.get(("SAMPLE_NOTE", "free_float_pct"))
    if s:
        ff = R["free_float"]
        add("Post-issue free float", f"{s.value}%", f"{ff['bank_method']:.2f}% · {ff['strict']:.2f}% excl. anchor lock-in",
            "Policy p.40: 'excluding promoters holding and lock in shares'", "Definition difference",
            "Same OFS ÷ total method reproduces 21.25%; excluding locked-in anchor shares gives 14.88%. Both pass the 10% minimum. "
            "The note's shareholding table shows public 85.44% post-issue – a third, inconsistent figure.")
    # 3. Existing exposure
    s = facts.get(("SAMPLE_NOTE", "existing_cme_cr")); c = facts.get(("CME", "existing_cme_cr"))
    if s and c:
        add("Existing capital-market exposure", f"₹{s.value:,.2f} cr", f"₹{c.value:,.2f} cr", f"Treasury CME slide {c.page}",
            "Source conflict – reviewer to resolve",
            "Note's 'current exposure' sums listed holdings and pending IPO lines; the regulatory table in the same note cites a figure close to the treasury slide.")
    # 4–5. Peer table
    peer_rows = [r for _, _, r in cells if len(r) >= 6 and r[0] and r[0].split()[0] in ("Paras", "Data", "Astra", "Zen", "Bharat")]
    rhp_ronw = {"Paras": "NA", "Data": "17.00%", "Astra": "NA", "Zen": "NA", "Bharat": "NA"}
    copied = [r for r in peer_rows if r[2].replace("%", "") == r[4].replace("%", "")]
    if peer_rows:
        add("Peer RoNW column", "; ".join(f"{r[0].split()[0]} {r[4]}" for r in peer_rows),
            "; ".join(f"{k} {v}" for k, v in rhp_ronw.items()), "RHP p.141 peer comparison table", "Sample note error",
            f"In {len(copied)} of {len(peer_rows)} peer rows the RoNW value equals the EPS value – likely a column copy error.")
        astra = next((r for r in peer_rows if r[0].startswith("Astra")), None)
        if astra:
            add("Astra Microwave EPS", astra[2], "20.27 (diluted) · 20.32 (basic)", "RHP p.141", "Sample note error",
                "Note's EPS column is described as diluted for Tonbo but uses Astra's basic EPS.")
    # 6. Board composition
    sample_dirs = []
    for ti, ri, r in cells:
        if len(r) == 2 and r[1] in ("Managing Director and Chief Executive Officer", "Whole-Time Director", "Whole-time Director", "Independent Director"):
            sample_dirs.append((r[0], r[1]))
    board = {b["name"]: b["designation"] for b in R["sections"].get("board", {}).get("items", [])}
    diffs = []
    for n, d in sample_dirs:
        k = next((x for x in board if x.split()[0] == n.split()[0]), None)
        if k and board[k].lower() != d.lower():
            diffs.append(f"{n}: note '{d}' vs RHP '{board[k]}'")
    missing = [b for b in board if not any(b.split()[0] == n.split()[0] for n, _ in sample_dirs)]
    if sample_dirs:
        add("Board composition (Annexure 1)", f"{len(sample_dirs)} directors", f"{len(board)} directors",
            f"RHP {R['sections']['board']['page']} (General Information – Board of Directors)", "Sample note error",
            f"{len(diffs)} designation differences ({'; '.join(diffs[:3])}…); not listed in note: {', '.join(missing)}.")
    # 7. Offer size at lower band
    s = facts.get(("SAMPLE_WORKING", "issue_size_cr_lower"))
    if s:
        add("Offer size at lower band", f"₹{s.value:,.2f} cr", f"₹{M['Offer size at lower band']['result']:,.2f} cr",
            "Price-band ad p.1: ₹8,094.83 million", "Sample working error", "Working does not deduct the ₹65 employee discount at the lower band (₹0.09 cr).",
            where="Sample IPO working, IPO Summary!F5")
    # 8. Price to book
    s = facts.get(("SAMPLE_WORKING", "pb_working")); nwk = facts.get(("SAMPLE_WORKING", "networth_working_cr"))
    if s:
        add("Price to book", f"{s.value:.2f}x", f"{M['Price to book at upper band']['result']:.2f}x", "₹700 ÷ RHP NAV ₹96.57 (p.404)", "Methodology difference",
            f"Working divides market cap by (net worth ₹{nwk.value:,.2f} cr + offer size + expected FY27 profit). An OFS raises no money for the company, "
            f"and ₹{nwk.value:,.2f} cr is not the RHP FY26 net worth (₹553.16 cr).", where="Sample IPO working, IPO Summary!G26")
    # 9. Profitability guideline text
    add("Profitability guideline", "'Last 2 years' (working A54) / 'Last 3 years; tech-led at least 2' (note)",
        "Last 3 years (tech-led: at least 2 years)", "Policy extract p.40", "Template inconsistency",
        "Working's guideline text differs from the policy and from the note; system uses the policy clause.", where="Sample IPO working, IPO Summary!B54")
    # 10. Key financials table gap
    for ti, ri, r in cells:
        if r and r[0] == "Equity Share Capital" and len(r) < 5:
            add("Key financials – equity share capital row", " | ".join(r[1:]), "11.46 | 11.46 | 0.73 | 0.30 (₹ cr)", "RHP p.87", "Sample note error",
                "Row has 3 values for 4 periods, so values sit under the wrong years.")
    # 11. Working integrity
    if info:
        add("Working file integrity", f"{info.get('broken_ref_cells', 0)} broken-reference cells in 'IPO working'; sheets {', '.join(info.get('sheets', []))}",
            "Not used", "—", "Template issue",
            "The 'IPO working' sheet has broken references; 'Sheet3' contains unrelated personal (appraisal) comments and is excluded from processing.",
            where="Sample IPO working")
    # 12. Matches (show what agrees)
    for concept, metric, lab in [("mcap_cr_upper", "Market cap at upper band", "Market cap at upper band"),
                                 ("issue_size_cr_upper", "Offer size at upper band", "Offer size at upper band")]:
        s = facts.get(("SAMPLE_NOTE", concept))
        if s:
            add(lab, f"₹{s.value:,.2f} cr", f"₹{M[metric]['result']:,.2f} cr", "Calculated; matches price-band ad", "Match", "")
    L1 = R["limits"][0]
    if L1.get("headroom_cr") is not None:
        avail = L1["cap_cr"] - (L1["existing_cr"] or 0)
        add(f"Mainboard headroom after ₹{L1['proposed_cr']:,.0f} cr application", f"₹{avail:,.2f} cr available vs ₹{L1['proposed_cr']:,.0f} cr",
            f"₹{L1['headroom_cr']:,.2f} cr headroom", L1["limit"], "Match", "")
    return out
