"""Assemble the exception register from every stage: conflicts, missing or after-note-date data, OCR uncertainty,
bank inputs needing confirmation, policy items, risk observations and data-protection actions."""


def build_exceptions(pack, R, recon):
    st = R["state"]; ex = []
    def add(typ, sev, field, detail, source, action, key=None, status="Open"):
        k = key or f"{typ}|{field}"
        res = st.get("exception_status", {}).get(k)
        ex.append({"id": f"EX-{len(ex) + 1:03d}", "key": k, "type": typ, "severity": sev, "field": field, "detail": detail,
                   "source": source, "action": action, "status": res["status"] if res else status,
                   "resolution": res.get("note", "") if res else "", "resolved_by": res.get("user", "") if res else ""})
    for c in pack["conflicts"]:
        k = f"{c['concept']}|{c['period']}"
        resolved = k in st["resolutions"]
        vals = "; ".join(f"{v['doc_id']} {v['value']:,.4g}" if isinstance(v["value"], (int, float)) else f"{v['doc_id']} {v['value']}" for v in c["values"])
        add(c["kind"], c["severity"], c["label"], f"{vals}. {c['note']}".strip(), ", ".join(f"{v['doc_id']} {v['page']}" for v in c["values"]),
            "Reviewer selects value with rationale" if c["kind"] == "Source conflict" else "Reviewer confirms basis",
            key=f"conflict|{k}", status="Resolved" if resolved else "Open")
        if c["after_note_date"]:
            add("Data after note date", "Medium", c["label"], f"{', '.join(c['after_note_date'])} captured after the {R['profile'].get('note_date')} note date; excluded from the note.",
                ", ".join(c["after_note_date"]), "Do not use for this note")
    gm = [f for f in pack["facts"] if f.concept == "gmp"]
    gv, gp = R["inputs_view"]["gmp"]
    if gv is not None or gm: add("Missing approved snapshot", "Medium", "Grey market premium (GMP)",
        f"No approved, dated snapshot of GMP as of the note date." + (f" Pre-filled ₹{gv} from {gp['source']}." if gv is not None else "") +
        (f" Portal rows dated {', '.join(f.period for f in gm)}." if gm else ""), ", ".join(sorted({f.doc_id for f in gm})) or gp["source"],
        "Attach a dated InvestorGain/Chittorgarh GMP snapshot or confirm; shown with non-reliance caveat")
    for key, lab in [("networth_cr", "Bank net worth"), ("paidup_reserves_cr", "Bank paid-up capital & reserves"),
                     ("mainboard_exposure_cr", "Existing mainboard IPO exposure"), ("application_cr", "Proposed application")]:
        v, p = R["inputs_view"][key]
        if v is None:
            add("Bank input missing", "High", lab, "Bank-internal figure not in any supplied document; limits and sizing cannot be tested without it.",
                "—", "Reviewer enters the figure", key=f"bank|{key}")
        elif "Pre-filled" in p["source"]:
            add("Bank input to confirm", "Medium", lab, f"₹{v:,.2f} cr pre-filled from the previous IC note; not in any supplied bank source.",
                p["source"], "Reviewer confirms or enters the current figure", key=f"bank|{key}")
    if "no Investment Policy extract" in R["conclusion"]:
        add("Policy not supplied", "High", "Investment Policy extract", "No policy extract was uploaded; rules are applied without clause evidence"
            + (" and are illustrative EXAMPLES" if "EXAMPLE" in R["conclusion"] else "") + ". Results are not a compliance view.",
            "—", "Supply the approved policy extract (local version only)", key="policy|version")
    elif not st.get("policy_version_confirmed"):
        add("Policy version uncertain", "High", "Investment Policy extract", "Version/approval date is not shown on the supplied pages; automated compliance conclusion is blocked.",
            "POLICY", "Confirm the extract is the latest approved version", key="policy|version")
    for f in pack["facts"]:
        if f.method == "ocr" and f.note.startswith("repaired"):
            add("OCR uncertainty", "Low", f.label, f"{f.doc_id} {f.page}: {f.note}.", f"{f.doc_id} {f.page}", "Reviewer views page image")
    for p in R["policy"]:
        if p["status"] in ("Conditional", "Manual review"):
            add("Policy – " + p["status"].lower(), "Medium" if p["status"] == "Conditional" else "Low", f"{p['id']} {p['rule']}",
                f"{p['actual']} {p['note']}".strip(), p["clause"], "Reviewer note required before IC", key=f"policy|{p['id']}")
    S = R["sections"]; PL = R.get("period_labels", {}); lab = lambda p: PL.get(p, p)
    P4 = ["Q1 FY27 (3M to 30-Jun-26)", "FY26", "FY25", "FY24"]
    o = (S.get("ocf") or {}).get("values") or []
    neg = [(P4[i], x) for i, x in enumerate(o[:4]) if x is not None and x < 0]
    if neg:
        add("Risk observation", "Medium", "Operating cash flow", "Net cash from operations negative in " +
            ", ".join(f"{lab(p)} (₹{x / 10:,.2f} cr)" for p, x in neg) + ".", f"RHP {S['ocf']['page']}", "Include in IC risk section")
    w = (S.get("kpi") or {}).get("Working-capital days")
    if w and len(w) >= 4 and all(isinstance(x, (int, float)) for x in w[1:4]) and w[1] > 180:
        add("Risk observation", "Medium", "Working capital", f"Working-capital days {w[1]} ({lab('FY26')}) vs {w[2]} ({lab('FY25')}) and {w[3]} ({lab('FY24')}).",
            f"RHP {S['kpi']['page']}", "Include in IC risk section")
    c = S.get("contingent")
    if c and (c.get("bank_guarantee_mn") or c.get("unprovided_tax_mn")):
        add("Risk observation", "Low", "Contingent liabilities", f"Bank guarantees ₹{(c.get('bank_guarantee_mn') or 0) / 10:,.2f} cr; "
            f"unprovided tax disputes ₹{sum(c.get('unprovided_tax_mn') or []) / 10:,.2f} cr.", f"RHP {c['page']}", "Include in IC risk section")
    sp, sr = R["B"].v("pat", P4[0]), R["B"].v("revenue", P4[0])
    if sp is not None and sp < 0:
        rr = R["B"].rec("pat", P4[0])
        add("Risk observation", "Medium", f"Interim loss ({lab(P4[0])})", f"PAT loss ₹{-sp / 10:,.2f} cr on revenue ₹{(sr or 0) / 10:,.2f} cr in the interim period (not annualised).",
            f"RHP p.{rr.printed_page}" if rr is not None else "RHP", "Include in IC risk section")
    for e in R["rhp_exceptions"]:
        if e["type"] in ("Risk observation", "Processing error"):
            add(e["type"], e["severity"], e["field"], e["detail"], e["sources"], e["suggested_action"])
    add("Data protection", "Info", "Personal data", "Directors' residential addresses in the RHP are never extracted"
        + ("; an unrelated staff-appraisal sheet in the previous working was skipped" if pack["extras"].get("sample_working_info") else "") + ". Nothing of this kind is copied into any output.",
        "RHP board section" + ("; SAMPLE_WORKING" if pack["extras"].get("sample_working_info") else ""), "None – recorded for audit", status="Closed")
    for r in recon:
        if r["classification"] not in ("Match",):
            add("Reconciliation difference", "Low" if "Template" in r["classification"] else "Medium", r["item"],
                f"Previous note/working: {r['sample_value']} · System: {r['system_value']}. {r['explanation']}", r["where"], "Reviewer acknowledges")
    return ex
