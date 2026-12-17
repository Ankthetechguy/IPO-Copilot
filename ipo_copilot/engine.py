"""Engine v2: resolve inputs (source hierarchy + reviewer overrides), compute every metric deterministically with
lineage, apply the grounded policy rules, reconcile against the bank's previous note/working, and assemble exceptions.
The LLM is never used here."""
import json, math, os, statistics, datetime
from .validate import run_validation
from .calc import run_calcs
from .rhp_sections import extract_sections

BASE = os.path.join(os.path.dirname(__file__), "..")
STATE = os.path.join(BASE, "data", "state.json")
DROP_OLD = ("Market cap at upper", "Break-even", "Implied P/E at break-even", "Max shares for bank holding",
            "Promoter & group holding post", "Public free float")


def load_state():
    if os.path.exists(STATE):
        return json.load(open(STATE, encoding="utf-8"))
    return {"version": 1, "overrides": {}, "resolutions": {}, "approvals": {}, "comments": [], "history": [],
            "bank_inputs": {}, "policy_version_confirmed": False}


def save_state(st):
    json.dump(st, open(STATE, "w", encoding="utf-8"), indent=1, ensure_ascii=False, default=str)


class Inputs:
    """concept -> value with provenance. Order: reviewer override > conflict resolution > highest-priority source."""
    def __init__(self, pack, state):
        self.pack, self.state = pack, state
        self.by = {}
        for f in pack["facts"]:
            self.by.setdefault((f.concept, f.period), []).append(f)
        self.conf_keys = {(c["concept"], c["period"]): c for c in pack["conflicts"]}

    def get(self, concept, period="Offer", exclude=("SAMPLE_NOTE", "SAMPLE_WORKING")):
        k = f"{concept}|{period}"
        ov = self.state["overrides"].get(k)
        if ov:
            return ov["value"], {"source": "Reviewer override", "page": "", "note": ov.get("reason", ""), "user": ov.get("user", "")}
        res = self.state["resolutions"].get(k)
        if res:
            return res["value"], {"source": f"{res['doc_id']} (selected by reviewer)", "page": res.get("page", ""), "note": res.get("reason", "")}
        fs = [f for f in self.by.get((concept, period), []) if f.doc_id not in exclude]
        if not fs:
            return None, {"source": "—", "page": "", "note": "not available"}
        f = sorted(fs, key=lambda f: (self.pack["priority"].get(f.doc_id, 9), -f.confidence))[0]
        open_conf = (concept, period) in self.conf_keys and k not in self.state["resolutions"]
        return f.value, {"source": f.doc_id, "page": f.page, "note": "conflict open – hierarchy value used provisionally" if open_conf else ""}

    def bank(self, key, default_concept=None):
        """Bank-internal inputs: reviewer-entered; pre-filled from the previous note and labelled as such."""
        b = self.state["bank_inputs"].get(key)
        if b is not None:
            return b["value"], {"source": "Reviewer input", "page": "", "note": b.get("reason", "")}
        fs = self.by.get((default_concept or key, "Offer"), [])
        f = next((x for x in fs if x.doc_id == "SAMPLE_NOTE"), None) or (fs[0] if fs else None)
        if f:
            return f.value, {"source": f"Pre-filled from {f.doc_id} – confirm", "page": f.page, "note": "Bank-internal figure: needs reviewer confirmation"}
        return None, {"source": "—", "page": "", "note": "not supplied"}


def run_engine(pack, state=None):
    st = state or load_state()
    I = Inputs(pack, st)
    E = pack["extras"]["rhp_extractor"]; reg = pack["reg"]
    step_errors = []
    def safe(name, fn, fallback):
        try:
            return fn()
        except Exception as e:  # a document the readers did not expect must not take the whole review down
            import traceback; traceback.print_exc()
            step_errors.append({"id": "EX-ERR", "type": "Processing error", "severity": "High", "field": name,
                                "detail": f"{name} could not be completed for this document ({type(e).__name__}); values from this step are missing and need manual review.",
                                "sources": "System", "suggested_action": "Review this area manually", "status": "Open"})
            return fallback()
    from .validate import Book
    B, checks, rhp_exceptions = safe("Cross-checks of RHP tables", lambda: run_validation(E, reg), lambda: (Book(E.records), [], []))
    rhp_exceptions = rhp_exceptions + step_errors
    calcs = safe("Ratio calculations", lambda: [c for c in run_calcs(B, reg) if not c["metric"].startswith(DROP_OLD)], lambda: [])
    sections = safe("RHP narrative sections", lambda: extract_sections(reg, pack["paths"]["RHP"]) if "RHP" in pack.get("paths", {}) else {}, lambda: {})
    rhp_exceptions += [e for e in step_errors if e not in rhp_exceptions]
    M = []  # new calculation records

    def rec(metric, period, formula, inputs, result, unit, disclosed=None, disclosed_src="", tol=0.01, note="", status="Computed"):
        chk = "—"
        if result is not None and disclosed is not None:
            chk = "Match" if abs(result - disclosed) <= tol else "Mismatch"
        M.append({"metric": metric, "period": period, "formula": formula,
                  "inputs": "; ".join(f"{n}={v} [{p['source']}{(' ' + str(p['page'])) if p.get('page') else ''}]" for n, v, p in inputs),
                  "result": result, "unit": unit, "disclosed": disclosed, "disclosed_source": disclosed_src,
                  "check_vs_disclosed": chk, "status": status if result is not None else "Blocked – missing input", "note": note})
        reg.log("calc-engine", "compute", f"{metric}|{period}", after=result, reason=formula)
        return result

    g = I.get
    def r2(x, n=2): return round(x, n) if isinstance(x, (int, float)) else None
    def d10(x): return x / 10 if isinstance(x, (int, float)) else None
    def pref(fid, per):
        r = B.rec(fid, per)
        return {"source": "RHP", "page": f"p.{r.printed_page}" if r is not None and r.printed_page else ""}
    sample = {f.concept: f.value for f in pack["facts"] if f.doc_id == "SAMPLE_WORKING"}
    note_date = pack.get("note_date") or pack["cfg"].get("note_date")
    rules = {r["kind"]: r for r in pack["extras"].get("policy", {"rules": []}).get("rules", [])}
    rp = lambda kind, key, dflt: (rules.get(kind) or {}).get(key, dflt)
    lo, plo = g("price_band_low"); hi, phi = g("price_band_high")
    eps, peps = B.v("eps_diluted", "FY26"), pref("eps_diluted", "FY26")
    post, ppost = g("post_shares"); ofs, pofs = g("ofs_shares"); emp, pemp = g("emp_reservation"); disc, pdisc = g("emp_discount")
    lot, plot = g("lot_size")
    ad = {f.concept: f.value for f in pack["facts"] if f.doc_id == "AD_FE"}
    # ---- valuation
    pe_u = rec("P/E at upper band", "FY26", "Upper price ÷ FY26 diluted EPS", [("price", hi, phi), ("EPS", eps, peps)],
               hi / eps if hi and eps and eps > 0 else None, "x", ad.get("pe_upper"), "Price-band ad p.1", 0.006,
               note="Not meaningful – loss-making (negative EPS)" if eps is not None and eps <= 0 else "")
    pe_l = rec("P/E at lower band", "FY26", "Lower price ÷ FY26 diluted EPS", [("price", lo, plo), ("EPS", eps, peps)],
               lo / eps if lo and eps and eps > 0 else None, "x", ad.get("pe_lower"), "Price-band ad p.1", 0.006,
               note="Not meaningful – loss-making (negative EPS)" if eps is not None and eps <= 0 else "")
    mc_u = rec("Market cap at upper band", "Offer", "Post-issue shares × upper price ÷ 10⁷", [("shares", post, ppost), ("price", hi, phi)],
               post * hi / 1e7 if post and hi else None, "₹ crore", ad.get("mcap_cr_upper"), "Price-band ad p.1", 0.01)
    mc_l = rec("Market cap at lower band", "Offer", "Post-issue shares × lower price ÷ 10⁷", [("shares", post, ppost), ("price", lo, plo)],
               post * lo / 1e7 if post and lo else None, "₹ crore", ad.get("mcap_cr_lower"), "Price-band ad p.1", 0.01)
    sz_u = rec("Offer size at upper band", "Offer", "(OFS shares × upper price − employee shares × discount) ÷ 10⁷",
               [("OFS", ofs, pofs), ("price", hi, phi), ("employee shares", emp, pemp), ("discount", disc, pdisc)],
               (ofs * hi - emp * disc) / 1e7 if all([ofs, hi, emp, disc]) else None, "₹ crore", ad.get("issue_size_cr_upper"), "Price-band ad p.1", 0.01)
    sz_l = rec("Offer size at lower band", "Offer", "(OFS shares × lower price − employee shares × discount) ÷ 10⁷",
               [("OFS", ofs, pofs), ("price", lo, plo), ("employee shares", emp, pemp), ("discount", disc, pdisc)],
               (ofs * lo - emp * disc) / 1e7 if all([ofs, lo, emp, disc]) else None, "₹ crore", ad.get("issue_size_cr_lower"), "Price-band ad p.1", 0.01)
    debt = (B.v("lt_borrow", "FY26") or 0) + (B.v("st_borrow", "FY26") or 0)
    cash = (B.v("cash", "FY26") or 0) + (B.v("other_bank", "FY26") or 0)
    ebitda26 = next((c["result"] for c in calcs if c["metric"] == "EBITDA" and c["period"] == "FY26"), None)
    rhp = pref("lt_borrow", "FY26")
    ev = rec("Enterprise value at upper band", "FY26", "Market cap + borrowings − cash and bank balances",
             [("mcap", r2(mc_u), {"source": "calc"}), ("debt ₹cr", debt / 10, rhp), ("cash ₹cr", cash / 10, rhp)],
             mc_u + debt / 10 - cash / 10 if mc_u else None, "₹ crore")
    rec("EV / EBITDA at upper band", "FY26", "Enterprise value ÷ FY26 EBITDA", [("EV", r2(ev), {"source": "calc"}), ("EBITDA ₹cr", d10(ebitda26), {"source": "calc"})],
        ev / (ebitda26 / 10) if ev and ebitda26 else None, "x")
    nav, pnav = B.v("nav@disc", "FY26"), pref("nav@disc", "FY26")
    rec("Price to book at upper band", "FY26", "Upper price ÷ FY26 NAV per share", [("price", hi, phi), ("NAV", nav, pnav)],
        hi / nav if hi and nav else None, "x", note="Sample working computes P/B on a different basis – see reconciliation")
    rev26 = B.v("revenue", "FY26")
    rec("Market cap to sales at upper band", "FY26", "Market cap ÷ FY26 revenue", [("mcap", r2(mc_u), {"source": "calc"}), ("revenue ₹cr", d10(rev26), pref("revenue", "FY26"))],
        mc_u / (rev26 / 10) if mc_u and rev26 else None, "x")
    peers = [r for r in B.startswith("peer_pe|")]
    pvals = [r.value for r in peers]
    med = rec("Peer median P/E", peers[0].period if peers else "—", "median(peer P/E)", [(r.field_id.split("|")[1], r.value, {"source": "RHP", "page": f"p.{r.printed_page}"}) for r in peers],
              statistics.median(pvals) if pvals else None, "x", note="Peers as disclosed in RHP 'Basis for Offer Price'; inclusion per issuer")
    rec("Premium / (discount) to peer median", "Offer", "P/E at upper band ÷ peer median − 1", [("P/E", r2(pe_u, 4), {"source": "calc"}), ("median", med, {"source": "calc"})],
        (pe_u / med - 1) * 100 if pe_u and med else None, "%")
    avg = B.v("ind_pe_avg@disc", "As on RHP date")
    rec("Premium / (discount) to peer average", "Offer", "P/E at upper band ÷ industry average − 1", [("P/E", r2(pe_u, 4), {"source": "calc"}), ("average", avg, pref("ind_pe_avg@disc", "As on RHP date"))],
        (pe_u / avg - 1) * 100 if pe_u and avg else None, "%")
    for f, nm in [("revenue", "Revenue CAGR FY24→FY26"), ("pat", "PAT CAGR FY24→FY26")]:
        a, b = B.v(f, "FY24"), B.v(f, "FY26")
        basis = B.v("basis_of_prep", "All")
        rec(nm, "FY24→FY26", "(FY26 ÷ FY24)^(1/2) − 1", [("FY26", b, pref(f, "FY26")), ("FY24", a, pref(f, "FY24"))],
            ((b / a) ** 0.5 - 1) * 100 if a and b and a > 0 and b > 0 else None, "%",
            note=("Not like-for-like: " + basis) if basis else "")
    # ---- anchor analytics
    anchors = pack["extras"].get("anchors", []); mfs = pack["extras"].get("mf_schemes", [])
    mf_names = {x["name"] for x in mfs}
    def cat(n):
        u = n.upper()
        if n in mf_names: return "Mutual fund"
        if "THE PRUDENTIAL ASSURANCE" in u: return "FPI"
        if "INSURANCE" in u: return "Insurance"
        if "PENSION INVESTMENT BOARD" in u: return "Pension fund (foreign)"
        if any(k in u for k in ("PTE", "PLC", "GOLDMAN", "BLACKROCK", "ALLIANZ", "GLOBAL FUNDS")): return "FPI"
        return "Other / AIF (to confirm)"
    for a in anchors:
        a["category"] = cat(a["name"])
    tot = sum(a["shares"] for a in anchors) or None
    srt = sorted(anchors, key=lambda a: -a["shares"])
    anc = {"investors": len(anchors), "total_shares": tot, "total_value_cr": sum(a["amount_rs"] for a in anchors) / 1e7 if anchors else None,
           "top5_pct": sum(a["shares"] for a in srt[:5]) / tot * 100 if tot else None,
           "top10_pct": sum(a["shares"] for a in srt[:10]) / tot * 100 if tot else None,
           "mf_schemes": len(mfs), "mf_pct": sum(a["shares"] for a in mfs) / tot * 100 if tot else None,
           "by_category": {}, "rows": anchors}
    for a in anchors:
        d = anc["by_category"].setdefault(a["category"], {"investors": 0, "shares": 0})
        d["investors"] += 1; d["shares"] += a["shares"]
    for k, d in anc["by_category"].items():
        d["pct"] = d["shares"] / tot * 100 if tot else None
        d["value_cr"] = sum(a["amount_rs"] for a in anchors if a["category"] == k) / 1e7
    ver = sum(1 for a in anchors if abs(a["shares"] * a["price"] - a["amount_rs"]) < 1)
    dom = sum(d["shares"] for k, d in anc["by_category"].items() if k in ("Mutual fund", "Insurance"))
    anc["domestic_institutional_pct"] = dom / tot * 100 if tot else None
    anc["value_check"] = f"{ver}/{len(anchors)} rows: shares × price = amount"
    letter_mf = g("anchor_mf_pct")[0]
    rec("Anchor – MF share (recomputed from scheme table)", "Offer", "Σ MF scheme shares ÷ total anchor shares",
        [("MF shares", sum(a["shares"] for a in mfs), {"source": "ANCHOR", "page": "MF table"}), ("total", tot, {"source": "ANCHOR", "page": "table"})],
        anc["mf_pct"], "%", letter_mf, "Anchor letter MF paragraph", 0.01)
    rec("Anchor – domestic institutional share", "Offer", "(MF + Indian insurers) ÷ total anchor shares", [("total", tot, {"source": "ANCHOR"})],
        anc["domestic_institutional_pct"], "%", note="Category from the letter's MF and insurance tables; others classified by name (reviewer to confirm)")
    rec("Anchor – top-5 concentration", "Offer", "Σ largest 5 allocations ÷ total", [("total", tot, {"source": "ANCHOR"})], anc["top5_pct"], "%")
    rec("Anchor – top-10 concentration", "Offer", "Σ largest 10 allocations ÷ total", [("total", tot, {"source": "ANCHOR"})], anc["top10_pct"], "%")
    # ---- application sizing and scenarios (bank inputs)
    app, papp = I.bank("proposed_investment_cr")
    nw, pnw = I.bank("bank_networth_cr"); prc, pprc = I.bank("bank_paidup_reserves_cr")
    mb, pmb = I.bank("mainboard_exposure_cr"); gmp, pgmp = I.bank("gmp_note")
    cme_val, pcme = g("existing_cme_cr")
    maxq, pmq = g("max_qib_bid_shares")
    app_sh = math.floor(app * 1e7 / hi / lot) * lot if app and hi and lot else None
    rec("Application – shares (rounded down to lot)", "Offer", "floor(application ÷ upper price ÷ lot) × lot",
        [("application ₹cr", app, papp), ("price", hi, phi), ("lot", lot, plot)], app_sh, "shares")
    rec("Application within maximum QIB bid", "Offer", "application shares ≤ max QIB bid", [("app shares", app_sh, {"source": "calc"}), ("max", maxq, pmq)],
        1.0 if app_sh and maxq and app_sh <= maxq else 0.0, "1 = yes")
    conc_cr = rp("concentration", "limit_cr", 50); hold_max = rp("holding", "max_pct", 1)
    one_pct = post * hold_max / 100 if post else None
    x_hold = app_sh / one_pct if app_sh and one_pct else None
    x_conc = app / conc_cr if app and conc_cr else None
    scen = []
    for x in (10, 15, 25, 50, 75, 100):
        alloc_cr = app / x if app else None
        sh = math.floor(app_sh / x / lot) * lot if app_sh else None
        scen.append({"oversubscription_x": x, "allotment_cr": alloc_cr, "allotment_shares": sh,
                     "holding_pct": sh / post * 100 if sh and post else None,
                     "holding_ok": sh < one_pct if sh and one_pct else None,
                     "concentration_ok": alloc_cr <= conc_cr if alloc_cr else None,
                     "gain_at_gmp_cr": sh * gmp / 1e7 if sh and gmp else None})
    sl_pct = rp("stoploss", "pct", 5)
    sl_price = hi * (1 - sl_pct / 100) if hi else None
    # ---- free float (policy definition: excl. promoters and lock-in shares)
    anchor_sh, _ = g("anchor_shares")
    ff_bank = ofs / post * 100 if ofs and post else None
    ff_strict = (ofs - anchor_sh) / post * 100 if ofs and post and anchor_sh else None
    rec("Free float – offer shares ÷ post-issue shares", "Post-issue", "OFS shares ÷ post-issue shares", [("OFS", ofs, pofs), ("post", post, ppost)], ff_bank, "%",
        r2(sample.get("free_float_pct"), 4), "Previous working" if "free_float_pct" in sample else "", 0.001, note="Method used in the bank's working")
    rec("Free float – excluding anchor lock-in", "Post-issue", "(OFS shares − anchor shares) ÷ post-issue shares",
        [("OFS", ofs, pofs), ("anchor", anchor_sh, g("anchor_shares")[1]), ("post", post, ppost)], ff_strict, "%",
        note="Conservative reading of 'excluding promoters holding and lock-in shares': anchor shares are locked in for 30/90 days; non-offered pre-issue shares assumed locked in")
    # ---- limits
    L = []
    def lim(rid, name, cap, existing, proposed, basis):
        if cap is None or proposed is None or existing is None:
            L.append({"id": rid, "limit": name, "basis": basis, "cap_cr": cap, "existing_cr": existing, "proposed_cr": proposed,
                      "post_cr": None, "headroom_cr": None, "utilisation_pct": None, "status": "Manual review – input missing"}); return
        post_e = (existing or 0) + proposed
        L.append({"id": rid, "limit": name, "basis": basis, "cap_cr": cap, "existing_cr": existing, "proposed_cr": proposed, "post_cr": post_e,
                  "headroom_cr": cap - post_e, "utilisation_pct": post_e / cap * 100, "status": "Within limit" if post_e <= cap else "BREACH"})
    p1, p2, p3, p4 = (rp("limit_total", "pct", 15), rp("limit_single", "pct", 10), rp("limit_reg_aggregate", "pct", 20), rp("limit_reg_single", "pct", 10))
    fm = lambda v: f"{v:g}"
    lim("L1", f"Internal – all IPO investments ({fm(p1)}% of net worth)", nw * p1 / 100 if nw else None, mb, app, f"{fm(p1)}% × ₹{nw:,.2f} cr net worth [{pnw['source']}]" if nw else "")
    lim("L2", f"Internal – single IPO ({fm(p2)}% of net worth)", nw * p2 / 100 if nw else None, 0, app, f"{fm(p2)}% × ₹{nw:,.2f} cr" if nw else "")
    lim("L3", f"Regulatory – aggregate equity ({fm(p3)}% of paid-up capital & reserves)", prc * p3 / 100 if prc else None, cme_val, app,
        f"{fm(p3)}% × ₹{prc:,.2f} cr; existing exposure from {pcme['source']} ({pcme['note'] or 'hierarchy value'})" if prc else "")
    lim("L4", f"Regulatory – single entity ({fm(p4)}% of paid-up capital & reserves)", prc * p4 / 100 if prc else None, 0, app, f"{fm(p4)}% × ₹{prc:,.2f} cr" if prc else "")
    # ---- policy rules
    pol = pack["extras"].get("policy", {"rules": []})
    rating, prt = g("rating")
    pat = {p: B.v("pat", p) for p in ("FY24", "FY25", "FY26")}
    inc = (sections.get("incorporation") or {}).get("date")
    try:
        inc_d = datetime.datetime.strptime(inc.replace(",", ""), "%B %d %Y").date() if inc else None
    except ValueError:
        inc_d = None
    nd = datetime.date.fromisoformat(note_date) if note_date else datetime.date.today()
    years = (nd - inc_d).days / 365.25 if inc_d else None
    stub = "Q1 FY27 (3M to 30-Jun-26)"; stub_pat = B.v("pat", stub)
    rating_date = g("rating_date")[0]
    res = []
    ORDER = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B", "C", "D"]
    for r in pol["rules"]:
        k = r["kind"]; status, actual, note = "Manual review", "", ""
        if k == "rating":
            if rating:
                grade = rating.split()[1].split("/")[0]; outlook = rating.split("/")[-1]
                mg = rp("rating", "min_grade", "BBB-")
                ok = grade in ORDER and ORDER.index(grade) <= ORDER.index(mg) and outlook.lower() == "stable"
                status, actual = ("Pass" if ok else "Fail"), f"{rating} ({prt['source']} {prt['page']}" + (f"; dated {rating_date}" if rating_date else "") + ")"
            else:
                actual = "No rating rationale supplied (RHP states whether a rating is required)"
        elif k == "mcap":
            status = "Pass" if mc_l and mc_l >= r["min_cr"] else ("Fail" if mc_l else "Manual review")
            actual = f"₹{mc_u:,.2f} cr at upper band; ₹{mc_l:,.2f} cr at lower band" if mc_u else ""
        elif k == "profit":
            if all(v is not None for v in pat.values()):
                status = "Pass" if all(v > 0 for v in pat.values()) else "Fail"
            actual = ", ".join(f"{p} ₹{v / 10:,.2f} cr" if v is not None else f"{p} not found" for p, v in pat.items())
            note = f"Latest interim period loss of ₹{-stub_pat / 10:,.2f} cr noted" if stub_pat is not None and stub_pat < 0 else ""
        elif k == "float":
            if ff_strict is not None:
                status = "Pass" if ff_strict >= r["min_pct"] else ("Conditional" if ff_bank and ff_bank >= r["min_pct"] else "Fail")
                actual = f"{ff_bank:.2f}% (offer ÷ post-issue) · {ff_strict:.2f}% excluding anchor lock-in"
                note = "Reviewer to confirm the definition applied"
            elif ff_bank is not None:
                actual = f"{ff_bank:.2f}% (offer ÷ post-issue); anchor lock-in not available"
        elif k == "holding":
            status = "Conditional"; actual = f"Holding < {hold_max:g}% only if QIB oversubscription > {x_hold:.2f}×" if x_hold else ""
            note = f"Full allotment of {app_sh:,} shares would be {app_sh / post * 100:.2f}% of post-issue capital" if app_sh else ""
        elif k == "concentration":
            status = "Conditional"; actual = f"Allotment ≤ ₹{conc_cr:g} cr only if oversubscription ≥ {x_conc:.2f}×" if x_conc else ""
            note = "Existing industry / group allotments not supplied – manual confirmation needed"
        elif k == "stoploss":
            status = "Configured"; actual = f"Stop-loss trigger ₹{sl_price:,.2f} (₹{hi - sl_price:.2f} below ₹{hi:.0f} acquisition price)" if hi else ""
        elif k.startswith("limit"):
            lid = {"limit_total": "L1", "limit_single": "L2", "limit_reg_aggregate": "L3", "limit_reg_single": "L4"}[k]
            l = next(x for x in L if x["id"] == lid)
            status = "Pass" if l["status"] == "Within limit" else ("Fail" if l["status"] == "BREACH" else "Manual review")
            actual = f"Post ₹{l['post_cr']:,.2f} cr vs cap ₹{l['cap_cr']:,.2f} cr; headroom ₹{l['headroom_cr']:,.2f} cr" if l["post_cr"] is not None else ""
        elif k == "track_record":
            if years is not None:
                status = "Pass" if years >= r["years"] else "Fail"
                actual = f"Incorporated {inc} (RHP {(sections.get('incorporation') or {}).get('page', '')}): {years:.1f} years to the note date"
        elif k == "listing":
            lv = B.v("listing", "As on RHP date")
            status, actual = ("Pass", f"Proposed listing: {lv} (RHP cover)") if lv else ("Manual review", "Listing statement not found")
        elif k == "approval":
            status = "Routing"; actual = r.get("threshold", "")
        elif k == "manual":
            actual = {"Q2": "RHP 'Outstanding Litigation' section to be reviewed", "Q3": "No default disclosed in the documents read; confirm",
                      "Q5": "Bank's client / vendor relationships not in the pack"}.get(r["id"], r.get("threshold", ""))
        res.append({"id": r["id"], "rule": r["rule"], "threshold": r["threshold"], "clause": r.get("clause"),
                    "clause_excerpt": r.get("clause_excerpt", ""), "clause_pdf_page": r.get("clause_pdf_page"), "grounded": r.get("grounded"), "actual": actual,
                    "status": status, "note": note})
    fails = [x for x in res if x["status"] == "Fail"]
    pending = [x for x in res if x["status"] in ("Manual review", "Conditional")]
    if fails and pol.get("no_extract"):
        conclusion = ("Automated conclusion BLOCKED: no Investment Policy extract supplied – " + ("EXAMPLE rules" if pol.get("example") else "configured rules") +
                      f" applied for illustration. Under these rules {len(fails)} rule(s) fail ({', '.join(x['id'] + ' ' + x['rule'] for x in fails)}); "
                      f"{len(pending)} item(s) conditional or for manual review.")
    elif fails:
        conclusion = f"NON-COMPLIANT: {len(fails)} rule(s) failed ({', '.join(x['id'] for x in fails)})."
    elif pol.get("no_extract"):
        conclusion = (("Automated conclusion BLOCKED: no Investment Policy extract supplied – EXAMPLE rules applied for illustration. " if pol.get("example") else
                       "Automated conclusion BLOCKED: no Investment Policy extract supplied – configured rules applied without clause evidence. ") +
                      f"{len(pending)} item(s) conditional or for manual review.")
    elif not st.get("policy_version_confirmed"):
        conclusion = (f"Automated conclusion BLOCKED: policy version/date not stated on the supplied extract. "
                      f"No breaches; {len(pending)} item(s) conditional or for manual review.")
    else:
        conclusion = f"No breaches. {len(pending)} item(s) conditional or for manual review before IC submission."
    def rv(fid, per="As on RHP date"):
        r = B.rec(fid, per)
        return r.value if r is not None else None
    name = g("company_name")[0] or (rv("issuer_name") or "").title().replace(" Limited", " Limited")
    def dtxt(iso):
        try: return datetime.date.fromisoformat(iso).strftime("%d %b %Y").lstrip("0")
        except Exception: return None
    profile = {"issuer": name or "Issuer (name not found)", "symbol": g("symbol")[0], "promoters": rv("promoters"),
               "issue_open": dtxt(g("issue_open")[0]), "issue_close": dtxt(g("issue_close")[0]), "anchor_date": dtxt(g("anchor_date")[0]),
               "brlms": g("brlms")[0], "registrar": g("registrar")[0], "listing": rv("listing"), "offer_type": rv("offer_type"),
               "cin": rv("cin"), "note_date": note_date, "note_date_text": datetime.date.fromisoformat(note_date).strftime("%d %B %Y").lstrip("0") if note_date else ""}
    PLAB = getattr(E, "period_labels", None) or {}
    if any(k != v for k, v in PLAB.items()):  # relabel internal period slots with the document's own labels
        import re as _re
        pat = _re.compile("|".join(_re.escape(k) for k in sorted(PLAB, key=len, reverse=True)))
        sub = lambda x: pat.sub(lambda m: PLAB[m.group(0)], x) if isinstance(x, str) else x
        for c in calcs + M:
            for k in ("metric", "period", "note", "formula"):
                c[k] = sub(c.get(k))
    return {"profile": profile, "period_labels": PLAB, "known_pack": pack.get("known_pack"), "I": I, "B": B, "checks": checks, "rhp_exceptions": rhp_exceptions, "calcs": calcs, "metrics": M,
            "sections": sections, "anchor": anc, "scenarios": scen, "limits": L, "policy": res, "conclusion": conclusion,
            "app_shares": app_sh, "x_hold": x_hold, "x_conc": x_conc, "stop_loss_price": sl_price,
            "free_float": {"bank_method": ff_bank, "strict": ff_strict}, "state": st,
            "inputs_view": {"application_cr": (app, papp), "networth_cr": (nw, pnw), "paidup_reserves_cr": (prc, pprc),
                            "mainboard_exposure_cr": (mb, pmb), "existing_cme_cr": (cme_val, pcme), "gmp": (gmp, pgmp)}}
