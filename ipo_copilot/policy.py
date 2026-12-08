"""Policy engine: rules come from a config file; each returns Pass / Fail / Conditional / Manual review / N/A."""
import json

def run_policy(B, calcs, reg, rules_path):
    cfg = json.load(open(rules_path))
    C = {(c["metric"], c["period"]): c for c in calcs}
    res = []

    def out(rule, actual, status, note):
        res.append({"id": rule["id"], "rule": rule["rule"], "clause": rule["clause"], "threshold": rule["threshold"],
                    "actual": actual, "status": status, "reviewer_note": note})
        reg.log("policy-engine", "check", rule["id"], after=status, reason=note)

    for r in cfg["rules"]:
        k = r["kind"]
        if k == "rating":
            out(r, "Not available", "Manual review", "RHP states a credit rating is not required for an OFS; Rating Rationale not supplied.")
        elif k == "mcap":
            be = C[("Break-even price for ₹2,000 crore market cap", "Offer")]["result"]
            out(r, "Blocked – price band [●]", "Manual review",
                f"Passes if the upper price band is at least ₹{be:,.2f} per share." if be else "Share count missing; cannot compute break-even price.")
        elif k == "profit3":
            vals = {p: B.v("pat", p) for p in ["FY24", "FY25", "FY26"]}
            if any(v is None for v in vals.values()):
                out(r, "PAT missing for a year", "Manual review", "Re-extract PAT before concluding.")
            else:
                ok = all(v > 0 for v in vals.values())
                q1 = B.v("pat", "Q1 FY27 (3M to 30-Jun-26)")
                note = f"Observation: Q1 FY27 (three months) loss of ₹{abs(q1):,.2f} mn." if q1 is not None and q1 < 0 else ""
                out(r, ", ".join(f"{p}: ₹{v:,.2f} mn" for p, v in vals.items()), "Pass" if ok else "Fail", note)
        elif k == "float":
            f = C[("Public free float post-offer", "Post-offer")]["result"]
            if f is None:
                out(r, "Input missing", "Manual review", "Shareholding inputs missing."); continue
            out(r, f"{f:.2f}%", "Pass" if f >= r["min_pct"] else "Fail",
                "Public = all holders except promoter group and employee trust; confirm definition against policy clause.")
        elif k == "holding":
            mx = C[("Max shares for bank holding < 1%", "Post-offer")]["result"]
            out(r, "Proposed allotment not supplied", "Manual review", f"Any allotment up to {mx:,} shares keeps holding below 1%." if mx else "Share count missing.")
        elif k == "concentration":
            out(r, "Capital Market Exposure summary not supplied", "Manual review", "Needs existing industry/group allotments.")
        elif k == "stoploss":
            out(r, "Post-listing rule", "N/A at appraisal", "Monitoring trigger configured for after acquisition.")
        elif k == "exposure":
            out(r, "Capital Market Exposure summary not supplied", "Manual review", "Utilisation and headroom computed once the summary is uploaded.")
    blocked = not cfg["verified"] or any(x["status"] == "Manual review" for x in res)
    conclusion = ("Automated conclusion BLOCKED: policy version unverified and "
                  f"{sum(x['status']=='Manual review' for x in res)} checks need inputs not yet supplied.") if blocked else "All checks complete."
    reg.log("policy-engine", "conclusion", "overall", after=conclusion)
    return res, conclusion, cfg
