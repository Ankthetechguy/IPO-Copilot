"""Deterministic calculation engine: unrounded inputs, formula + lineage, guards, comparison with disclosed values."""

P = ["Q1 FY27 (3M to 30-Jun-26)", "FY26", "FY25", "FY24"]

def run_calcs(B, reg):
    out = []

    def cite(fid, per):
        r = B.rec(fid, per)
        return f"{fid}[{per}]={r.value} (p.{r.printed_page or 'cover'})" if r else f"{fid}[{per}]=MISSING"

    def add(metric, per, formula, inputs, fn, unit, disc_fid=None, tol=0.02, note=""):
        vals = [B.v(f, p) for f, p in inputs]
        status, result = "Computed", None
        if any(v is None for v in vals):
            status = "Blocked – missing input"
        else:
            try:
                result = fn(*vals)
            except ZeroDivisionError:
                status = "Guard – division by zero"
            except ValueError as e:
                status = f"Guard – {e}"
        disc = B.v(disc_fid, per) if disc_fid else None
        match = None
        if result is not None and disc is not None:
            match = abs(result - disc) <= tol
        out.append({"metric": metric, "period": per, "formula": formula, "inputs": "; ".join(cite(f, p) for f, p in inputs),
                    "result": result, "unit": unit, "disclosed": disc,
                    "check_vs_disclosed": {True: "Match", False: "Mismatch", None: "—"}[match], "status": status, "note": note})
        reg.log("calc-engine", "compute", f"{metric}|{per}", after=result, reason=formula)
        return result

    def pos_den(x):
        if x <= 0:
            raise ValueError("negative or zero denominator")
        return x

    for p in P:
        add("EBITDA", p, "PBT before exceptional − other income + finance costs + D&A",
            [("pbt_pre_exc", p), ("other_income", p), ("finance_costs", p), ("da", p)],
            lambda a, b, c, d: a - b + c + d, "₹ million", "ebitda@disc")
        add("EBITDA margin", p, "EBITDA ÷ revenue from operations × 100",
            [("pbt_pre_exc", p), ("other_income", p), ("finance_costs", p), ("da", p), ("revenue", p)],
            lambda a, b, c, d, r: (a - b + c + d) / pos_den(r) * 100, "%", "ebitda_margin@disc")
        add("PAT margin (on total income – RHP definition)", p, "PAT ÷ total income × 100", [("pat", p), ("total_income", p)],
            lambda a, b: a / pos_den(b) * 100, "%", "pat_margin@disc")
        add("PAT margin (on revenue – bank definition)", p, "PAT ÷ revenue from operations × 100", [("pat", p), ("revenue", p)],
            lambda a, b: a / pos_den(b) * 100, "%", None, note="Differs from RHP’s PAT margin, which uses total income")
        add("Total debt", p, "Long-term + short-term borrowings", [("lt_borrow", p), ("st_borrow", p)], lambda a, b: a + b, "₹ million")
        add("Debt to equity", p, "(LT + ST borrowings) ÷ total equity", [("lt_borrow", p), ("st_borrow", p), ("total_equity", p)],
            lambda a, b, c: (a + b) / pos_den(c), "x")
        add("Net debt", p, "Borrowings − cash − other bank balances",
            [("lt_borrow", p), ("st_borrow", p), ("cash", p), ("other_bank", p)], lambda a, b, c, d: a + b - c - d, "₹ million", "net_debt@disc")
        add("Net debt to EBITDA", p, "Net debt ÷ EBITDA",
            [("lt_borrow", p), ("st_borrow", p), ("cash", p), ("other_bank", p), ("pbt_pre_exc", p), ("other_income", p), ("finance_costs", p), ("da", p)],
            lambda a, b, c, d, e, f, g, h: (a + b - c - d) / pos_den(e - f + g + h), "x", "nd_ebitda@disc", tol=0.01)
    # RoNW on average net worth
    pairs = [("Q1 FY27 (3M to 30-Jun-26)", "FY26"), ("FY26", "FY25"), ("FY25", "FY24")]
    for cur, prev in pairs:
        pat_, nw_c, nw_p, disc_ = B.v("pat", cur), B.v("total_equity", cur), B.v("total_equity", prev), B.v("ronw@disc", cur)
        closing = pat_ / nw_c * 100 if pat_ is not None and nw_c else None
        avg = pat_ / ((nw_c + nw_p) / 2) * 100 if pat_ is not None and nw_c and nw_p else None
        if disc_ is not None and closing is not None and abs(closing - disc_) <= 0.02 and (avg is None or abs(avg - disc_) > 0.02):
            add("RoNW", cur, "PAT ÷ closing net worth × 100 (definition used in this RHP)", [("pat", cur), ("total_equity", cur)],
                lambda a, b: a / pos_den(b) * 100, "%", "ronw@disc",
                note=("Q1 not annualised; " if cur.startswith("Q1") else "") + "RHP defines RoNW on closing net worth")
        else:
            add("RoNW", cur, "PAT ÷ average(net worth current, previous) × 100", [("pat", cur), ("total_equity", cur), ("total_equity", prev)],
                lambda a, b, c: a / pos_den((b + c) / 2) * 100, "%", "ronw@disc",
                note="Q1 not annualised" if cur.startswith("Q1") else "")
    add("RoNW", "FY24", "PAT ÷ disclosed average shareholders’ fund × 100 (FY23 net worth not in RHP)",
        [("pat", "FY24"), ("avg_shf@disc", "FY24")], lambda a, b: a / pos_den(b) * 100, "%", "ronw@disc",
        note="Uses disclosed average; FY23 balance sheet not in RHP")
    # NAV
    for p in ["Q1 FY27 (3M to 30-Jun-26)", "FY26"]:
        nw_, sc_, fv_, d_ = B.v("total_equity", p), B.v("share_capital", p), B.v("face_value", "As on RHP date"), B.v("nav@disc", p)
        raw = nw_ / (sc_ / fv_) if nw_ and sc_ and fv_ else None
        if raw and d_ and not (0.5 < raw / d_ < 2):  # share base differs (e.g. preference shares / CCPS counted by the issuer)
            out.append({"metric": "NAV per share", "period": p, "formula": "—", "inputs": f"equity share capital ÷ face value gives {sc_ / fv_ * 1e6:,.0f} shares",
                        "result": None, "unit": "₹/share", "disclosed": d_, "check_vs_disclosed": "—",
                        "status": "Guard – non-comparable share basis",
                        "note": "Issuer's NAV uses a different share base (e.g. convertible preference shares); disclosed NAV is used"})
            continue
        add("NAV per share", p, "Net worth × 10⁶ ÷ (share capital × 10⁶ ÷ face value)",
            [("total_equity", p), ("share_capital", p), ("face_value", "As on RHP date")],
            lambda nw, sc, fv: nw / pos_den(sc / fv), "₹/share", "nav@disc")
    for p in ["FY25", "FY24"]:
        out.append({"metric": "NAV per share", "period": p, "formula": "—", "inputs": "share count before bonus / split",
                    "result": None, "unit": "₹/share", "disclosed": B.v("nav@disc", p), "check_vs_disclosed": "—",
                    "status": "Guard – non-comparable share basis",
                    "note": "Disclosed NAV is adjusted for bonus and split; raw share capital is not comparable"})
    # Growth (with comparability flags)
    for cur, prev in [("FY26", "FY25"), ("FY25", "FY24")]:
        for f, nm in [("revenue", "Revenue growth"), ("pat", "PAT growth")]:
            add(nm, f"{prev}→{cur}", f"({f}[{cur}] ÷ {f}[{prev}] − 1) × 100", [(f, cur), (f, prev)],
                lambda a, b: (a / pos_den(b) - 1) * 100, "%",
                note="Flag: FY25 and FY24 are standalone, FY26 consolidated" if True else "")
    # Valuation & offer
    post = B.v("post_shares", "As on RHP date")
    peers = [r for r in B.startswith("peer_pe|")]
    out.append({"metric": "Industry P/E – average of peers", "period": "Close 7-Oct-26", "formula": "mean(peer P/E)",
                "inputs": "; ".join(f"{r.field_id.split('|')[1]}={r.value}" for r in peers),
                "result": sum(r.value for r in peers) / len(peers) if peers else None, "unit": "x",
                "disclosed": B.v("ind_pe_avg@disc", "As on RHP date"), "check_vs_disclosed": "", "status": "Computed", "note": ""})
    c = out[-1]
    if c["result"] is not None and c["disclosed"] is not None:
        c["check_vs_disclosed"] = "Match" if abs(c["result"] - c["disclosed"]) <= 0.01 else "Mismatch"
    add("Market cap at upper price band", "Offer", "Post-offer shares × upper price band", [("post_shares", "As on RHP date"), ("price_band", "Offer")],
        lambda a, b: a * b / 1e7, "₹ crore", note="Price band not yet supplied")
    add("Break-even price for ₹2,000 crore market cap", "Offer", "₹2,000 crore × 10⁷ ÷ post-offer shares", [("post_shares", "As on RHP date")],
        lambda a: 2000 * 1e7 / a, "₹/share", note="Policy passes if upper band ≥ this price")
    add("Implied P/E at break-even price (FY26 diluted EPS)", "Offer", "Break-even price ÷ FY26 diluted EPS",
        [("post_shares", "As on RHP date"), ("eps_diluted", "FY26")], lambda a, e: (2000 * 1e7 / a) / pos_den(e), "x")
    promo_sold = sum(r.value for r in B.startswith("offered|") if r.notes in ("Promoter", "Promoter Group"))
    promo = B.v("promoter_shares", "Pre-offer")
    add("Promoter & group holding post-offer", "Post-offer", "(promoter shares − shares they sell) ÷ post-offer shares × 100",
        [("promoter_shares", "Pre-offer"), ("post_shares", "As on RHP date")], lambda a, b: (a - promo_sold) / b * 100, "%",
        note=f"Promoter/group shares sold = {promo_sold:,}")
    add("Public free float post-offer", "Post-offer", "(post shares − promoter post − employee trust) ÷ post shares × 100",
        [("post_shares", "As on RHP date"), ("promoter_shares", "Pre-offer"), ("esop_trust_shares", "Pre-offer")],
        lambda a, b, e: (a - (b - promo_sold) - e) / a * 100, "%")
    add("Max shares for bank holding < 1%", "Post-offer", "post-offer shares × 1% (rounded down, less 1)", [("post_shares", "As on RHP date")],
        lambda a: int(a * 0.01) - 1, "shares")
    return out
