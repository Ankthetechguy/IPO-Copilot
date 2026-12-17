"""Validation: arithmetic cross-footing, cross-source agreement and comparability. Never picks a value silently."""
from collections import defaultdict

TOL = 0.02  # ₹ million rounding tolerance in the RHP

class Book:
    """Index of extracted records: book[field_id][period] -> record"""
    def __init__(self, records):
        self.r = defaultdict(dict)
        for x in records:
            self.r[x.field_id][x.period] = x
    def v(self, fid, per):
        rec = self.r.get(fid, {}).get(per)
        return None if rec is None else rec.value
    def rec(self, fid, per):
        return self.r.get(fid, {}).get(per)
    def periods(self, fid):
        return list(self.r.get(fid, {}).keys())
    def startswith(self, prefix):
        return [rec for fid, d in self.r.items() if fid.startswith(prefix) for rec in d.values()]


def _pg(B, fid, per):
    rec = B.rec(fid, per) or next(iter(B.r.get(fid, {}).values()), None)
    return rec.printed_page if rec else "—"


def run_validation(E, reg):
    B = Book(E.records)
    checks, exceptions = [], []
    P = ["Q1 FY27 (3M to 30-Jun-26)", "FY26", "FY25", "FY24"]

    def exc(kind, sev, field, detail, sources, action):
        e = {"id": f"EX-{len(exceptions)+1:03d}", "type": kind, "severity": sev, "field": field,
             "detail": detail, "sources": sources, "suggested_action": action, "status": "Open",
             "reviewer": "", "resolution": "", "resolved_at": ""}
        exceptions.append(e)
        reg.log("validator", "exception-raised", e["id"], after=kind, reason=detail)

    def check(name, per, lhs_fids, lhs, rhs_fid, rhs, tol=TOL):
        if lhs is None or rhs is None:
            ok = None
        else:
            ok = abs(lhs - rhs) <= tol
        checks.append({"check": name, "period": per, "computed": lhs, "reported": rhs,
                       "diff": None if ok is None else round(lhs - rhs, 4), "result": {True: "Pass", False: "Fail", None: "Not run"}[ok]})
        if ok:
            for f in lhs_fids + [rhs_fid]:
                rec = B.rec(f, per)
                if rec and rec.status == "Extracted":
                    rec.status = "Validated"
        elif ok is False:
            exc("Arithmetic check failed", "High", rhs_fid, f"{name} ({per}): computed {lhs:,.2f} vs reported {rhs:,.2f}",
                f"RHP p.{_pg(B, rhs_fid, per)}", "Re-extract the rows from the page image; reviewer to confirm")
        return ok

    s = lambda *xs: None if any(x is None for x in xs) else sum(xs)
    for p in P:
        v = lambda f: B.v(f, p)
        check("Revenue + other income = total income", p, ["revenue", "other_income"], s(v("revenue"), v("other_income")), "total_income", v("total_income"))
        comp = ["cost_materials", "inv_change", "employee_exp", "finance_costs", "da", "other_exp"]
        check("Sum of expense lines = total expenses", p, comp, s(*[v(c) for c in comp]), "total_expenses", v("total_expenses"))
        check("Total income − total expenses = PBT before exceptional", p, ["total_income", "total_expenses"],
              None if None in (v("total_income"), v("total_expenses")) else v("total_income") - v("total_expenses"), "pbt_pre_exc", v("pbt_pre_exc"))
        check("PBT before exceptional − exceptional = PBT", p, ["pbt_pre_exc", "exceptional"],
              None if None in (v("pbt_pre_exc"), v("exceptional")) else v("pbt_pre_exc") - v("exceptional"), "pbt", v("pbt"))
        check("Non-current + current assets = total assets", p, ["tnca", "tca"], s(v("tnca"), v("tca")), "total_assets", v("total_assets"))
        check("Equity + liabilities = total equity and liabilities", p, ["total_equity", "total_liab"], s(v("total_equity"), v("total_liab")), "total_eq_liab", v("total_eq_liab"))
        check("Balance sheet balances", p, ["total_assets"], v("total_assets"), "total_eq_liab", v("total_eq_liab"))
        check("Net worth (disclosed) = total equity", p, ["total_equity"], v("total_equity"), "networth@disc", B.v("networth@disc", p))
        # cross-source agreement: summary vs full restated statements
        for f in ["revenue", "total_income", "pat"]:
            a, b = v(f), B.v(f + "@restated", p)
            ok = check(f"Cross-source: {f} (summary vs restated statement)", p, [f], a, f + "@restated", b)
            if ok is False:
                exc("Source conflict", "High", f, f"{p}: summary {a} vs restated statement {b}",
                    "RHP Summary Financial Information vs Restated Financial Statements", "Reviewer selects value with rationale")

    pre = B.v("pre_shares", "As on RHP date")
    parts = [B.v("promoter_shares", "Pre-offer"), B.v("public_shares", "Pre-offer"), B.v("esop_trust_shares", "Pre-offer")]
    check("Promoter + public + employee trust = total shares", "Pre-offer", ["promoter_shares", "public_shares", "esop_trust_shares"],
          s(*parts), "pre_shares", pre, tol=0)
    offered = [r.value for r in B.startswith("offered|")]
    full = [r.value for r in B.startswith("offered_full|")]
    ofs = B.v("ofs_shares", "As on RHP date")
    check("Sum of shares offered (full seller list) = OFS size", "Offer", [], float(sum(full)), "ofs_shares", ofs, tol=0)
    if ofs is not None and offered and sum(offered) != ofs:
        exc("Source completeness", "Low", "Selling shareholders (cover table)",
            f"Cover table lists {len(offered)} sellers totalling {sum(offered):,} shares vs OFS of {ofs:,}; the full selling-shareholder list has "
            f"{len(full)} sellers and reconciles exactly.", "RHP cover vs p.458", "Use full list; no reviewer action needed")
    peers = [r.value for r in B.startswith("peer_pe|")]
    if peers:
        check("Average of peer P/Es = disclosed industry average", "As on RHP date", [], sum(peers) / len(peers), "ind_pe_avg@disc",
              B.v("ind_pe_avg@disc", "As on RHP date"), tol=0.01)
        check("Lowest peer P/E = disclosed industry low", "As on RHP date", [], min(peers), "ind_pe_low@disc",
              B.v("ind_pe_low@disc", "As on RHP date"), tol=0.01)
    sc = B.v("share_capital", "FY26"); fv = B.v("face_value", "As on RHP date")
    if sc and fv:
        check("Share capital ÷ face value = shares outstanding", "FY26", ["share_capital"], sc * 1e6 / fv, "pre_shares", pre, tol=5000)  # ₹0.01 mn rounding = ±5,000 shares

    # comparability and completeness exceptions (business rules, not arithmetic)
    bp = B.rec("basis_of_prep", "All")
    if bp and "standalone" in str(bp.value).lower() and "consolidated" in str(bp.value).lower():
        exc("Non-comparable periods", "Medium", "Revenue / PAT growth",
            "FY26 and Q1 FY27 are consolidated; FY25 and FY24 are standalone (column headers of the restated P&L). "
            "The summary section labels all years ‘consolidated’.", f"RHP p.{bp.printed_page}",
            "Growth across FY25→FY26 shown with a comparability flag; reviewer to confirm treatment")
    exc("Non-comparable periods", "Low", "Q1 FY27 ratios", "Three-month figures (RoNW, EPS) are not annualised and are not "
        "comparable with full-year figures.", "RHP p.404 note", "Excluded from growth and trend calculations")
    for rec in E.records:
        if rec.status == "Unverified citation":
            exc("Unverified citation", "High", rec.field, f"{rec.period}: value {rec.value} not found on cited p.{rec.printed_page}",
                f"RHP p.{rec.printed_page}", "Reviewer to confirm the value against the page image")
        if rec.status.startswith("Missing"):
            exc("Missing field", rec.status.split("-")[1], rec.field, rec.notes, f"RHP p.{rec.printed_page}" if rec.printed_page else "—",
                "Upload the required snapshot / document")
    for d_id, d in reg.docs.items():
        if d.get("missing"):
            exc("Missing input document", "Critical", d["doc_type"], d["why"], "—", "Upload approved document")
    pl = B.rec("pledge", "As on RHP date")
    if pl:
        exc("Risk observation", "Medium", "Pledged shares", f"{pl.value:,} shares (5.15%) held by a public shareholder are being "
            "released from pledge to meet lock-in.", f"RHP p.{pl.printed_page}", "Note in IC risk section")
    return B, checks, exceptions
