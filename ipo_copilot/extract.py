"""Cited field extraction. In this PoC the reader is a deterministic locator (anchor heading -> row label ->
numeric columns). The production design swaps in an LLM reader that emits the same FieldRecord schema."""
import re
from .core import FieldRecord, numbers_in, parse_num

P4 = ["Q1 FY27 (3M to 30-Jun-26)", "FY26", "FY25", "FY24"]
SRC = "RHP.pdf"

def find_pages(doc, anchor, start=1, first_only=True):
    hits = [i + 1 for i, t in enumerate(doc["pages"]) if i + 1 >= start and re.search(anchor, t, re.I | re.S)]
    return hits[:1] if first_only else hits

def ex(line, width=150):
    return " ".join(line.split())[:width]

class Extractor:
    def __init__(self, reg, doc_id="RHP"):
        self.reg = reg
        self.doc = reg.docs[doc_id]
        self.records = []

    def add(self, **kw):
        kw.setdefault("source_file", getattr(self.doc.get("meta"), "file", None) or SRC)
        r = FieldRecord(**kw)
        self.records.append(r)
        self.reg.log("extractor", "extract", f"{r.field_id}|{r.period}", after=r.value,
                     reason=f"p.{r.printed_page} (pdf {r.pdf_page})")
        return r

    # ---- table row locator -------------------------------------------------------------
    def row(self, fid, name, cat, unit, anchor, label, section, periods=P4, span=2, start=1, idx=None, cols=None, ncols=None):
        pages = find_pages(self.doc, anchor, start)
        if not pages:
            return self.missing(fid, name, cat, unit, section, f"anchor not found: {anchor}")
        base = pages[0]
        cands = []
        for pg in range(base, base + span):
            for line in self.doc["pages"][pg - 1].splitlines():
                if re.search(label, line, re.I):
                    nums = [parse_num(t) for t in numbers_in(line[25:] if idx is None else line)]
                    nums = [n for n in nums if n is not None or True]
                    if len(nums) >= (ncols if cols and ncols else len(periods)):
                        cands.append((pg, line, nums))
        if not cands:
            return self.missing(fid, name, cat, unit, section, f"row '{label}' not found near p.{base}")
        pg, line, nums = cands[0]
        if cols and ncols:
            tail = nums[-ncols:]; vals = [tail[cols[p]] for p in periods]
        else:
            vals = nums[-len(periods):] if idx is None else [nums[i] for i in idx]
        conf = 0.98 if len(cands) == 1 else 0.85
        for per, v in zip(periods, vals):
            self.add(field_id=fid, field=name, category=cat, period=per, value=v, unit=unit,
                     pdf_page=pg, printed_page=self.doc["printed"][pg - 1], section=section,
                     excerpt=ex(line), confidence=conf, status="Extracted",
                     notes="" if len(cands) == 1 else f"{len(cands)} candidate rows; first taken")
        return vals

    # ---- regex locator for single values ------------------------------------------------
    def single(self, fid, name, cat, unit, pattern, section, period="As on RHP date", conv=None, start=1):
        for i, t in enumerate(self.doc["pages"]):
            if i + 1 < start:
                continue
            m = re.search(pattern, t, re.I | re.S)
            if m:
                raw = m.group(1)
                val = conv(raw) if conv else raw.strip()
                line = t[max(0, m.start() - 60): m.end() + 40]
                return self.add(field_id=fid, field=name, category=cat, period=period, value=val, unit=unit,
                                pdf_page=i + 1, printed_page=self.doc["printed"][i], section=section,
                                excerpt=ex(line), confidence=0.97, status="Extracted")
        return self.missing(fid, name, cat, unit, section, "pattern not found")

    def placeholder(self, fid, name, cat, unit, pattern, section, severity, why):
        """Field disclosed as [●] in the RHP: record evidence of the placeholder, never a value."""
        for i, t in enumerate(self.doc["pages"]):
            m = re.search(pattern, t, re.I | re.S)
            if m:
                return self.add(field_id=fid, field=name, category=cat, period="Offer", value=None, unit=unit,
                                pdf_page=i + 1, printed_page=self.doc["printed"][i], section=section,
                                excerpt=ex(t[max(0, m.start() - 40): m.end() + 60]), confidence=0.99,
                                status=f"Missing-{severity}", notes=why)
        return self.missing(fid, name, cat, unit, section, why, severity)

    def missing(self, fid, name, cat, unit, section, why, severity="Critical", source="—"):
        return self.add(field_id=fid, field=name, category=cat, period="—", value=None, unit=unit,
                        source_file=source, pdf_page=None, printed_page=None, section=section, excerpt="",
                        confidence=0.0, status=f"Missing-{severity}", notes=why)


def to_int(s):
    return int(s.replace(",", ""))

MON = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august", "september",
                                    "october", "november", "december"], 1)}


def detect_periods(E, anchor):
    """Read the column headers of a summary statement. Internal slots stay [stub, FY0, FY-1, FY-2]; the labels shown to people
    come from the document, and comparative interim columns (e.g. the same quarter of the previous year) are skipped.
    Returns (slots_present, labels, colmap, ncols)."""
    ident = {P4[0]: P4[0], "FY26": "FY26", "FY25": "FY25", "FY24": "FY24"}
    pg = find_pages(E.doc, anchor)
    if not pg:
        return P4, ident, None, None
    t = E.doc["pages"][pg[0] - 1]
    i = t.lower().find(anchor.lower()[:40]); lines = (t[i:] if i >= 0 else t).split("\n")
    head = []
    for l in lines[:14]:
        if re.match(r"^\s*(Income|Revenue|Assets|Non-current|Equity and|Particulars\s*$)", l, re.I) and head:
            break
        head.append(l)
    head = "\n".join(head)
    body = "\n".join(head.split("\n")[1:])  # skip the anchor sentence, which may list the dates itself
    dated = [m for m in re.findall(r"\b(January|February|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s*20\d\d", body, re.I)]
    nstub = max(len(re.findall(r"\b(?:three|six|nine|\d+)\s+months", head, re.I)), len(dated))
    stub = next(((m, d) for m, d in re.findall(r"(?:ended|as at)\s+(\w+)\s+(\d{1,2})", head, re.I) if m.lower() in MON and m.lower() != "march"), None)
    if not nstub and stub:
        nstub = len([1 for m, d in re.findall(r"as at\s+(\w+)\s+(\d{1,2})", head, re.I) if m.lower() in MON and m.lower() != "march"])
    if not nstub and stub and re.search(r"\bperiod\b", head, re.I):
        nstub = 1
    fiscal = [int(y) for y in re.findall(r"Fiscal\s*(20\d\d)", head, re.I)]
    years = [int(y) for y in re.findall(r"\b(20\d\d)\b", head)]
    if fiscal:
        fy = fiscal[:3]
    else:
        fy = []
        for y in years:
            if not fy or y == fy[-1] - 1: fy.append(y)
            elif len(fy) < 3: fy = [y]
            if len(fy) == 3: break
    if not fy:
        return P4, ident, None, None
    labels = {}
    if nstub and stub:
        m_ = re.search(rf"(?:ended|as at)\s+{stub[0]}\s+{stub[1]},?\s*(20\d\d)", head, re.I)
        sy = int(m_.group(1)) if m_ else max([y for y in years if y not in fy] or [fy[0]])
        mon = MON[stub[0].lower()]; months = (mon - 3) % 12 or 12
        fq = sy + 1 if mon > 3 else sy
        labels[P4[0]] = f"{months}M FY{fq % 100:02d} (to {int(stub[1]):02d}-{stub[0][:3].title()}-{sy % 100:02d})"
    else:
        nstub = 0; labels[P4[0]] = "—"
    for slot, y in zip(["FY26", "FY25", "FY24"], fy):
        labels[slot] = f"FY{y % 100:02d}"
    colmap = {P4[0]: 0} if nstub else {}
    for k, slot in enumerate(["FY26", "FY25", "FY24"][:len(fy)]):
        colmap[slot] = nstub + k
    ncols = nstub + len(fy)
    slots = [p for p in P4 if p in colmap]
    if labels == {P4[0]: "3M FY27 (to 30-Jun-26)", "FY26": "FY26", "FY25": "FY25", "FY24": "FY24"}:
        labels = ident  # reference case: keep the established labels
    return slots, labels, colmap, ncols


def run_extraction(reg):
    E = Extractor(reg)
    PL = r"Summary of restated consolidated statement of profit and loss"
    slots, E.period_labels, pl_cols, pl_n = detect_periods(E, PL)
    BS = r"Summary of restated consolidated statement of assets and liabilities"
    sec_pl, sec_bs = "Summary Financial Information – P&L", "Summary Financial Information – Assets & Liabilities"

    # Issuer / issue
    E.single("issuer_name", "Issuer name", "Issuer", "text", r"\n\s*([A-Z][A-Z0-9&.,'()\- ]{3,90}?LIMITED)\s*\n", "Cover page")
    E.single("cin", "Corporate Identity Number", "Issuer", "text", r"CORPORATE IDENTITY NUMBER:\s*(\S+)", "Cover page")
    E.single("promoters", "Promoters", "Issuer", "text", r"(?:OUR PROMOTERS?:\s*|(?=Our Company does not have an identifiable promoter))([^\n]+)", "Cover page",
             conv=lambda s: "No identifiable promoter" if "identifiable" in s.lower() else s)
    E.single("face_value", "Face value per share", "Issue", "₹", r"face value of ₹(\d+) each", "Cover page", conv=float)
    E.single("offer_type", "Offer type", "Issue", "text", r"(Fresh Issue of up to [\[\d]|Offer for Sale of [\d,]+ Equity Shares.*?by the Selling Shareholders)",
             "Capital Structure", conv=lambda s: "Fresh issue + offer for sale" if s.lower().startswith("fresh") else "100% Offer for Sale (no fresh issue)")
    E.single("ofs_shares", "Offer for Sale size", "Issue", "shares", r"Offer for Sale of (?:up to )?([\d,]+) Equity Shares", "Capital Structure", conv=to_int)
    E.single("emp_reservation", "Employee reservation", "Issue", "shares", r"Employee Reservation Portion of up to ([\d,]+) Equity", "Capital Structure", conv=to_int)
    E.single("pre_shares", "Equity shares before the Offer", "Issue", "shares",
             r"(?:PAID-UP SHARE CAPITAL BEFORE THE OFFER\s*\n\s*1\.\s+|Equity Shares outstanding prior to the Offer[^\d\n]*)([\d,]{6,}) Equity Shares", "Capital Structure", conv=to_int)
    E.single("post_shares", "Equity shares after the Offer", "Issue", "shares",
             r"PAID-UP SHARE CAPITAL AFTER THE OFFER\*?\s*\n\s*1\.\s+([\d,]+) Equity Shares", "Capital Structure", conv=to_int)
    E.single("listing", "Proposed listing", "Issue", "text", r"listed on the Stock Exchanges,? being (BSE\s+Limited.*?NSE”?\)?)", "Cover page",
             conv=lambda s: (lambda t: t + ")" * (t.count("(") - t.count(")")))(" ".join(s.replace("”", "").replace("“", "").split())))
    E.placeholder("price_band", "Price band", "Issue", "₹/share", r"price band \(₹\[●\]\)|Price Band of ₹\[●\]|lower end of the\s+price band \(₹\[●\]\)",
                  "Capital Structure", "Critical", "RHP shows [●]; needs dated price-band advertisement snapshot")
    E.placeholder("issue_size_inr", "Offer size in ₹", "Issue", "₹ million", r"aggregating to ₹\[●\]\s*million", "Cover page", "Critical",
                  "Depends on price band; not in RHP")

    # Financials – P&L (summary)
    rows = [("revenue", "Revenue from operations", r"^\s*Revenue from Operations\s"),
            ("other_income", "Other income", r"^\s*Other Income\s"),
            ("total_income", "Total income", r"^\s*Total Income\s"),
            ("cost_materials", "Cost of materials consumed", r"^\s*Cost of Materials Consumed"),
            ("inv_change", "Changes in inventories", r"^\s*Changes in Inventories"),
            ("employee_exp", "Employee benefits expense", r"^\s*Employee Benefits? Expenses?"),
            ("finance_costs", "Finance costs", r"^\s*Finance Costs"),
            ("da", "Depreciation and amortisation", r"^\s*Depreciation and Amortisation"),
            ("other_exp", "Other expenses", r"^\s*Other expenses"),
            ("total_expenses", "Total expenses", r"^\s*Total expenses"),
            ("pbt_pre_exc", "Profit before exceptional items and tax", r"^\s*(?:Restated\s+)?(?:Profit\s*/\s*\(Loss\)|Profit|Loss|\(Loss\)\s*/\s*Profit)\s+before exceptional"),
            ("exceptional", "Exceptional items", r"^\s*Exceptional items"),
            ("pbt", "Restated profit before tax", r"^\s*(?:Restated\s+)?(?:Profit\s*/\s*\(Loss\)|Profit|Loss|\(Loss\)\s*/\s*Profit)\s+before tax"),
            ("pat", "Restated profit after tax (PAT)", r"^\s*(?:Restated\s+)?(?:Profit\s*/\s*\(Loss\)|Profit|Loss|\(Loss\)\s*/\s*Profit)\s+for the (?:year|period)"),
            ("eps_basic", "Basic EPS", r"^\s*(?:-\s*)?Basic (?:earnings|\(loss\)|loss|EPS)"),
            ("eps_diluted", "Diluted EPS", r"^\s*(?:-\s*)?Diluted (?:earnings|\(loss\)|loss|EPS)")]
    for fid, name, lab in rows:
        E.row(fid, name, "Financials – P&L", "₹/share" if "eps" in fid else "₹ million", PL, lab, sec_pl, periods=slots, cols=pl_cols, ncols=pl_n)

    # Financials – balance sheet (summary, spans two pages)
    bs_slots, _, bs_cols, bs_n = detect_periods(E, BS)
    rows = [("share_capital", "Equity share capital", r"^\s*-?\s*Equity Share Capital"),
            ("total_equity", "Total equity (net worth)", r"^\s*Total Equity\s{3,}"),
            ("lt_borrow", "Long-term borrowings", r"^\s*-Long Term Borrowings"),
            ("st_borrow", "Short-term borrowings", r"^\s*-Short Term Borrowings"),
            ("cash", "Cash and bank balances", r"^\s*-?\s*Cash and (?:Bank Balances|cash equivalents)"),
            ("other_bank", "Other bank balances", r"^\s*-?\s*(?:Other Bank Balances|Bank balances other than)"),
            ("inventories", "Inventories", r"^\s*Inventories\s"),
            ("receivables", "Trade receivables", r"^\s*-?\s*Trade Receivables"),
            ("tnca", "Total non-current assets", r"^\s*Total Non-Current Assets"),
            ("tca", "Total current assets", r"^\s*Total Current Assets"),
            ("total_assets", "Total assets", r"^\s*Total Assets\s"),
            ("tcl", "Total current liabilities", r"^\s*Total Current Liabilities"),
            ("total_liab", "Total liabilities", r"^\s*Total Liabilities\s"),
            ("total_eq_liab", "Total equity and liabilities", r"^\s*Total Equity and Liabilities")]
    for fid, name, lab in rows:
        E.row(fid, name, "Financials – Balance sheet", "₹ million", BS, lab, sec_bs, span=3, periods=bs_slots, cols=bs_cols, ncols=bs_n)

    # Second source: full restated statement (used for cross-source validation)
    RS = r"RESTATED CONSOLIDATED STATEMENT OF PROFIT AND LOSS"
    for fid, name, lab in [("revenue@restated", "Revenue from operations", r"^\s*Revenue from Operations\s"),
                           ("total_income@restated", "Total income", r"^\s*Total Income\s"),
                           ("pat@restated", "Restated profit after tax (PAT)", r"^\s*Restated Profit / \(Loss\) for the period")]:
        E.row(fid, name, "Financials – cross-source", "₹ million", RS, lab, "Restated Consolidated Financial Statements", start=300)
    hdrs = find_pages(E.doc, RS, 300)
    hdr = hdrs[0] if hdrs else 1
    head = E.doc["pages"][hdr - 1][:1500]
    if hdrs and re.search(r"Consolidated\s+Standalone", head):
        E.add(field_id="basis_of_prep", field="Basis of preparation by period", category="Financials – cross-source",
              period="All", value="Columns mix consolidated and standalone statements (see RHP column headers)", unit="text",
              pdf_page=hdr, printed_page=E.doc["printed"][hdr - 1], section="Restated Consolidated Financial Statements",
              excerpt=ex(re.search(r"Consolidated\s+Standalone", head).group(0) + " (column headers)"), confidence=0.95,
              status="Extracted")

    # Disclosed (auditor-certified) ratios, used to verify our deterministic engine
    OF = r"details of accounting ratios derived from our Restated"
    for fid, name, unit, lab in [("ebitda@disc", "EBITDA (disclosed)", "₹ million", r"^\s*EBITDA \(in"),
                                 ("networth@disc", "Net worth (disclosed)", "₹ million", r"^\s*Net Worth \(in"),
                                 ("ronw@disc", "RoNW (disclosed)", "%", r"^\s*Return on Net Worth"),
                                 ("nav@disc", "NAV per share (disclosed)", "₹/share", r"^\s*Net Asset Value per Equity Share")]:
        E.row(fid, name, "Disclosed ratios", unit, OF, lab, "Other Financial Information", start=400)
    MD = r"Reconciliation of Restated Profit for the Year to EBITDA and EBITDA Margin"
    for fid, name, unit, lab in [("ebitda_margin@disc", "EBITDA margin (disclosed)", "%", r"^\s*EBITDA Margin"),
                                 ("pat_margin@disc", "PAT margin (disclosed)", "%", r"^\s*PAT Margin \(%\)"),
                                 ("net_debt@disc", "Net debt (disclosed)", "₹ million", r"^\s*Net Debt \(V"),
                                 ("avg_shf@disc", "Average shareholders’ fund (disclosed)", "₹ million", r"^\s*Average Shareholders"),
                                 ("nd_ebitda@disc", "Net debt to EBITDA (disclosed)", "x", r"^\s*Net Debt to EBITDA")]:
        E.row(fid, name, "Disclosed ratios", unit, MD, lab, "MD&A – Non-GAAP reconciliation", start=400)

    # Valuation – industry P/E and peers
    E.single("ind_pe_avg@disc", "Industry P/E – average (disclosed)", "Valuation", "x", r"P/E Ratio#\s+Lowest\s+[\d.]+\s+Average\s+([\d.]+)", "Basis for Offer Price", conv=float, start=140)
    E.single("ind_pe_low@disc", "Industry P/E – lowest (disclosed)", "Valuation", "x", r"P/E Ratio#\s+Lowest\s+([\d.]+)", "Basis for Offer Price", conv=float, start=140)
    pgs = find_pages(E.doc, r"Comparison of accounting ratios with listed industry peers\s*\n\s*Name of", 140)
    pg = pgs[0] if pgs else None
    for line in (E.doc["pages"][pg - 1].splitlines() if pg else []):
        m = re.match(r"^\s*(\S.*?)\s{2,}(Consolidated|Standalone)\s+(.*)$", line)
        if m and "Our" not in m.group(1):
            nums = [parse_num(t) for t in numbers_in(m.group(3))]
            if len(nums) >= 8:
                E.add(field_id=f"peer_pe|{m.group(1).strip()}", field=f"Peer P/E – {m.group(1).strip()}…", category="Valuation",
                      period="As disclosed in RHP", value=nums[3], unit="x", pdf_page=pg, printed_page=E.doc["printed"][pg - 1],
                      section="Basis for Offer Price – peers", excerpt=ex(line), confidence=0.9, status="Extracted",
                      notes="peer name continues on next lines")

    # Shareholding
    SP = r"Our shareholding pattern"
    E.row("promoter_shares", "Promoter & promoter group shares (pre-offer)", "Shareholding", "shares", SP, r"^\(A\)\s+Promoters",
          "Capital Structure – shareholding pattern", periods=["Pre-offer"], idx=[1], start=100)
    E.row("promoter_pct@disc", "Promoter & promoter group % (pre-offer, disclosed)", "Shareholding", "%", SP, r"^\(A\)\s+Promoters",
          "Capital Structure – shareholding pattern", periods=["Pre-offer"], idx=[5], start=100)
    E.row("public_shares", "Public shares (pre-offer)", "Shareholding", "shares", SP, r"^\(B\)\s+Public",
          "Capital Structure – shareholding pattern", periods=["Pre-offer"], idx=[1], start=100)
    E.row("esop_trust_shares", "Employee trust shares", "Shareholding", "shares", SP, r"^\(C2\)\s+Shares held",
          "Capital Structure – shareholding pattern", periods=["Pre-offer"], idx=[2], start=100)
    # Offered shares by promoter / promoter-group sellers (cover page table)
    cover = E.doc["pages"][0]
    for k, line in enumerate(cover.splitlines()):
        m = re.search(r"^\s*(.*?)\s+(Promoter Group|Promoter|Investor) Selling\s.*?Up to ([\d,]+)", line)
        if m:
            E.add(field_id=f"offered|{m.group(1).strip()}#{k}", field=f"Shares offered – {m.group(1).strip()}", category="Shareholding",
                  period="Offer", value=to_int(m.group(3)), unit="shares", pdf_page=1, printed_page=None,
                  section="Cover – Selling shareholders", excerpt=ex(line), confidence=0.95, status="Extracted",
                  notes=m.group(2))
    # Full seller list ("Authority for the Offer") - the cover table is a subset
    ap = find_pages(E.doc, r"Approvals from the Selling Shareholders", 400)
    if ap:
        for k, line in enumerate(E.doc["pages"][ap[0] - 1].splitlines()):
            m = re.search(r"^\s*(\S.*?)\s+Up to ([\d,]+) Equity Shares", line)
            if m:
                E.add(field_id=f"offered_full|{' '.join(m.group(1).split())}#{k}", field=f"Shares offered (full list) – {' '.join(m.group(1).split())}",
                      category="Shareholding", period="Offer", value=to_int(m.group(2)), unit="shares", pdf_page=ap[0],
                      printed_page=E.doc["printed"][ap[0] - 1], section="Other Regulatory Disclosures – Authority for the Offer",
                      excerpt=ex(line), confidence=0.95, status="Extracted")
    E.single("pledge", "Shares under pledge release (public holder)", "Risk", "shares",
             r"\*([\d,]+) Equity Shares constituting [\d.]+% of the paid up Equity Share capital.*?pledge",
             "Capital Structure – shareholding pattern", conv=to_int, start=100)
    E.single("rating_note", "Issuer credit rating", "Rating", "text",
             r"(credit rating is not required for the Offer)", "General Information", start=100,
             conv=lambda s: "Not in RHP – ‘" + s + "’")
    # Fallback: the "Summary of financial information" in the offer-document summary (present in every SEBI RHP)
    FB = r"following details are derived from the Restated"
    fb_slots, _, fb_cols, fb_n = detect_periods(E, FB)
    have = {r.field_id for r in E.records if r.value is not None}
    for fid, name, cat, unit, lab in [("eps_basic", "Basic EPS", "Financials – P&L", "₹/share", r"^\s*Basic (?:earnings|\(loss\)|loss|EPS)"),
                                      ("eps_diluted", "Diluted EPS", "Financials – P&L", "₹/share", r"^\s*Diluted (?:earnings|\(loss\)|loss|EPS)"),
                                      ("nav@disc", "NAV per share (disclosed)", "Disclosed ratios", "₹/share", r"^\s*Net Asset Value per Equity Share"),
                                      ("ronw@disc", "RoNW (disclosed)", "Disclosed ratios", "%", r"^\s*Return on Net Worth"),
                                      ("networth@disc", "Net worth (disclosed)", "Disclosed ratios", "₹ million", r"^\s*Net Worth\b"),
                                      ("pat", "Restated profit after tax (PAT)", "Financials – P&L", "₹ million", r"^\s*(?:Restated\s+)?(?:Profit|Loss)[^\n]{0,25}for the (?:year|period)")]:
        if fid in have or not fb_cols:
            continue
        E.records = [r for r in E.records if not (r.field_id == fid and r.value is None)]
        before = len(E.records)
        E.row(fid, name, cat, unit, FB, lab, "Summary of financial information", periods=fb_slots, cols=fb_cols, ncols=fb_n)
    return E
