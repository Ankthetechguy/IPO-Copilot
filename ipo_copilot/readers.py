"""Deterministic readers for every non-RHP input. Each returns a list of Fact records with page/slide/cell evidence.
Confidential inputs (policy, exposure, sample note/working) are parsed locally only – never sent to an LLM."""
import re, subprocess
from .facts import Fact, num
from .ocr import ocr_pdf

MON = {"jan": "01", "feb": "02", "mar": "03", "apr": "04", "may": "05", "jun": "06", "jul": "07", "aug": "08",
       "sep": "09", "oct": "10", "nov": "11", "dec": "12"}


def pdf_pages(path):
    from .textcache import layout_pages
    return layout_pages(path)


def d_iso(s):
    """'15-Oct-2026' / 'October 15, 2026' / 'Oct 15, 2026' -> '2026-10-15'"""
    s = s.strip()
    m = re.match(r"(\d{1,2})-(\w{3})-(\d{4})", s)
    if m:
        return f"{m[3]}-{MON[m[2].lower()[:3]]}-{int(m[1]):02d}"
    m = re.match(r"(\w+)\s+(\d{1,2}),\s*(\d{4})", s)
    if m and m[1].lower()[:3] in MON:
        return f"{m[3]}-{MON[m[1].lower()[:3]]}-{int(m[2]):02d}"
    return s


def ex(text, m, w=70):
    return " ".join(text[max(0, m.start() - w): m.end() + w].split())[:220]


class Collector:
    def __init__(self, doc_id, as_of="", method="text-parser", conf=0.97):
        self.doc_id, self.as_of, self.method, self.conf, self.facts = doc_id, as_of, method, conf, []

    def add(self, concept, label, value, unit, page, excerpt, period="Offer", raw="", conf=None, note="", method=None):
        self.facts.append(Fact(concept, label, value, unit, period, self.doc_id, page, excerpt,
                               self.conf if conf is None else conf, method or self.method, raw or str(value), note, self.as_of))

    def find(self, pages, pattern, flags=re.I | re.S):
        for i, t in enumerate(pages, 1):
            m = re.search(pattern, t, flags)
            if m:
                return i, t, m
        return None, None, None


# ---------------------------------------------------------------- NSE issue information (web page print)
def read_nse_info(path, meta):
    P = pdf_pages(path); C = Collector("NSE_INFO", meta.get("access_ts") or "")
    g = lambda pat: C.find(P, pat)
    pg, t, m = g(r"Issue Period\s+(\d{2}-\w{3}-\d{4}) to (\d{2}-\w{3}-\d{4})")
    if m:
        C.add("issue_open", "Issue opens", d_iso(m[1]), "date", f"p.{pg}", ex(t, m)); C.add("issue_close", "Issue closes", d_iso(m[2]), "date", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Price Range\s+Rs\.\s*(\d+)\s+to\s+Rs\.\s*(\d+)")
    if m:
        C.add("price_band_low", "Price band – lower", float(m[1]), "₹/share", f"p.{pg}", ex(t, m), raw=m[1])
        C.add("price_band_high", "Price band – upper", float(m[2]), "₹/share", f"p.{pg}", ex(t, m), raw=m[2])
    pg, t, m = g(r"Discount\s+Rs\.\s*(\d+)\s+per equity share to Eligible Employees")
    if m: C.add("emp_discount", "Employee discount", float(m[1]), "₹/share", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Face Value\s+Rs\.\s*(\d+)")
    if m: C.add("face_value", "Face value", float(m[1]), "₹", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Bid Lot\s+(\d+)\s+Equity")
    if m: C.add("lot_size", "Lot size", int(m[1]), "shares", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Quantity for QIB\s+\"?([\d,]+)")
    if m: C.add("max_qib_bid_shares", "Maximum QIB bid", int(num(m[1])), "shares", f"p.{pg}", ex(t, m), raw=m[1])
    pg, t, m = g(r"Offer for Sale of up to ([\d,]+) Equity Shares")
    if m: C.add("ofs_shares", "Offer for sale", int(num(m[1])), "shares", f"p.{pg}", ex(t, m), raw=m[1])
    pg, t, m = g(r"Book Running Lead\s*(?:Managers?)?\s*\n?\s*([A-Z][^\n]{5,160}?(?:Limited|Ltd\.?))\s*\n")
    if m: C.add("brlms", "Book-running lead managers", " ".join(m[1].replace(" and ", "; ").split()), "text", f"p.{pg}", ex(t, m))
    return C.facts


# ---------------------------------------------------------------- NSE post-anchor security parameters
def read_nse_postanchor(path, meta):
    P = pdf_pages(path); C = Collector("NSE_POSTANCHOR", meta.get("version_date") or "")
    g = lambda pat: C.find(P, pat)
    pg, t, m = g(r"Offer for Sale of up to\s+([\d,]+)\s+Equity Shares \(including Employee Reservation Portion of up to\s+([\d,]+)\s+Equity Shares and Anchor reservation portion of\s+([\d,]+)")
    if m:
        C.add("ofs_shares", "Offer for sale", int(num(m[1])), "shares", f"p.{pg}", ex(t, m, 10), raw=m[1])
        C.add("emp_reservation", "Employee reservation", int(num(m[2])), "shares", f"p.{pg}", ex(t, m, 10), raw=m[2])
        C.add("anchor_shares", "Anchor allocation", int(num(m[3])), "shares", f"p.{pg}", ex(t, m, 10), raw=m[3])
    pg, t, m = g(r"Price Range\s+Rs\.\s*(\d+)\s+to\s+Rs\.\s*(\d+)")
    if m:
        C.add("price_band_low", "Price band – lower", float(m[1]), "₹/share", f"p.{pg}", ex(t, m))
        C.add("price_band_high", "Price band – upper", float(m[2]), "₹/share", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Security symbol\s+([A-Z0-9&\-]{2,20})")
    if m: C.add("symbol", "NSE symbol", m[1], "text", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Company Name\s+([^\n]{3,120}?(?:Limited|Ltd\.?))")
    if m: C.add("company_name", "Company name", " ".join(m[1].split()), "text", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Lot size\s+(\d+)\s+Equity")
    if m: C.add("lot_size", "Lot size", int(m[1]), "shares", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Face Value\s+Rs\.\s*(\d+)")
    if m: C.add("face_value", "Face value", float(m[1]), "₹", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Discount\s+Rs\.\s*(\d+)")
    if m: C.add("emp_discount", "Employee discount", float(m[1]), "₹/share", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Book Running Lead Managers?\s+([A-Z][^\n]{5,160}?(?:Limited|Ltd\.?))\s*\n")
    if m: C.add("brlms", "Book-running lead managers", " ".join(m[1].replace(" and ", "; ").split()), "text", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Registrar to (?:the )?Issue\s+([A-Z][^\n]{3,100}?(?:Limited|Ltd\.?|Private Limited))")
    if m: C.add("registrar", "Registrar", " ".join(m[1].split()), "text", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"Issue Period\s+(\d{2}-\w{3}-\d{4}) to (\d{2}-\w{3}-\d{4})")
    if m:
        C.add("issue_open", "Issue opens", d_iso(m[1]), "date", f"p.{pg}", ex(t, m)); C.add("issue_close", "Issue closes", d_iso(m[2]), "date", f"p.{pg}", ex(t, m))
    pg, t, m = g(r"QIB\s+([\d,]+) Equity shares\s+Rs\.\s*([\d,]+)")
    if m:
        C.add("max_qib_bid_shares", "Maximum QIB bid", int(num(m[1])), "shares", f"p.{pg}", ex(t, m))
        C.add("max_qib_bid_value_cr", "Maximum QIB bid value", num(m[2]) / 1e7, "₹ crore", f"p.{pg}", ex(t, m), raw=m[2])
    for lab, pat in [("qib_net_shares", r"Not more than\s+([\d,]+)\s"), ("nib_shares", r"Not less than\s+([\d,]+)\s+Equity\s"),
                     ("retail_shares", r"Not less than\s+([\d,]+)\s+21 Equity"), ("net_offer_ex_anchor_shares", r"Total Issue Size\s+([\d,]+)")]:
        pg, t, m = g(pat)
        if m: C.add(lab, lab.replace("_", " "), int(num(m[1])), "shares", f"p.{pg}", ex(t, m), raw=m[1])
    return C.facts


# ---------------------------------------------------------------- Price-band advertisement (scanned → local OCR)
def read_price_ad(path, meta):
    pages = ocr_pdf(path)
    P = [p["text"] for p in pages]
    C = Collector("AD_FE", meta.get("version_date") or "", method="ocr")
    def add(concept, label, val, unit, pg, t, m, raw=""):
        C.add(concept, label, val, unit, f"p.{pg}", ex(t, m), raw=raw or m[0], conf=round(pages[pg - 1]["confidence"] / 100, 2))
    pg, t, m = C.find(P, r"PRICE BAND:\s*\S?(\d{3}(?:\.\d+)?)\s*TO\s*\S?(\d{3}(?:\.\d+)?)")
    if m:
        add("price_band_low", "Price band – lower", float(m[1]), "₹/share", pg, t, m); add("price_band_high", "Price band – upper", float(m[2]), "₹/share", pg, t, m)
    pg, t, m = C.find(P, r"MINIMUM OF (\d+) EQUITY SHARES")
    if m: add("lot_size", "Lot size", int(m[1]), "shares", pg, t, m)
    pg, t, m = C.find(P, r"UPPER END OF THE PRICE BAND IS\s+([\d.]+)\s+TIMES AND AT THE LOWER END OF THE PRICE BAND IS\s+([\d.]+)\s+TIMES")
    if m:
        add("pe_upper", "P/E at upper band", float(m[1]), "x", pg, t, m); add("pe_lower", "P/E at lower band", float(m[2]), "x", pg, t, m)
    pg, t, m = C.find(P, r"AVERAGE INDUSTRY PEER GROUP P/E RATIO OF\s+([\d.]+)")
    if m: add("industry_pe_avg", "Industry P/E average", float(m[1]), "x", pg, t, m)
    pg, t, m = C.find(P, r"Offer for Sale\s+([\d,]{9,})\s*\|?\s*([\d,]+\.\d{2})\S*\s*\|?\s*([\d,]{9,})\s+([\d,]+\.\d{2})")
    if m:
        add("issue_size_cr_lower", "Offer size at lower band", num(m[2]) / 10, "₹ crore", pg, t, m, raw=f"₹{m[2]} million")
        add("issue_size_cr_upper", "Offer size at upper band", num(m[4]) / 10, "₹ crore", pg, t, m, raw=f"₹{m[4]} million")
    pg, t, m = C.find(P, r"Post-Offer market capitali[sz]ation of the Company\s*\|?\s*([\d,]{9,})\s*\|?\s*([\d,]+\.\d{2})\s*\|?\s*([\d,]{9,})\s*\|?\s*([\d,]+\.\d{2})")
    if m:
        add("mcap_cr_lower", "Market cap at lower band", num(m[2]) / 10, "₹ crore", pg, t, m, raw=f"₹{m[2]} million")
        add("mcap_cr_upper", "Market cap at upper band", num(m[4]) / 10, "₹ crore", pg, t, m, raw=f"₹{m[4]} million")
        add("post_shares", "Shares outstanding post-issue", int(num(m[3])), "shares", pg, t, m)
    pg, t, m = C.find(P, r"BID/OFFER OPENS ON\s*:\s*\w+,\s*(\w+ \d{1,2}, \d{4})")
    if m: add("issue_open", "Issue opens", d_iso(m[1]), "date", pg, t, m)
    pg, t, m = C.find(P, r"BID/OFFER CLOSES ON\s*:\s*\w+,\s*(\w+ \d{1,2}, \d{4})")
    if m: add("issue_close", "Issue closes", d_iso(m[1]), "date", pg, t, m)
    pg, t, m = C.find(P, r"ANCHOR INVESTOR BIDDING DATE\s*:\s*\w+,\s*(\w+ \d{1,2}, \d{4})")
    if m: add("anchor_date", "Anchor bidding date", d_iso(m[1]), "date", pg, t, m)
    return C.facts


# ---------------------------------------------------------------- Anchor allocation letter (table)
def read_anchor(path, meta):
    import pdfplumber
    C = Collector("ANCHOR", meta.get("version_date") or "", method="table-parser", conf=0.98)
    rows, seq = [], []
    with pdfplumber.open(path) as pdf:
        for pi, p in enumerate(pdf.pages, 1):
            for tb in p.extract_tables():
                for r in tb:
                    c = [(x or "").replace("\n", " ").strip() for x in r]
                    if len(c) >= 6 and re.fullmatch(r"\d+\.", c[0]) and re.fullmatch(r"[\d,]+", c[2]):
                        seq.append({"sno": int(c[0][:-1]), "name": " ".join(c[1].split()), "shares": int(num(c[2])),
                                    "pct": num(c[3]), "price": num(c[4]), "amount_rs": num(c[5]), "page": pi})
    # tables restart numbering: run 1 = all anchors, run 2 = MF schemes, run 3 = insurance companies
    runs, cur = [], []
    for r in seq:
        if r["sno"] == 1 and cur:
            runs.append(cur); cur = []
        cur.append(r)
    if cur: runs.append(cur)
    anchors = runs[0] if runs else []
    mf_schemes = runs[1] if len(runs) > 1 else []
    insurers = runs[2] if len(runs) > 2 else []
    text = "\n".join(pdf_pages(path))
    m = re.search(r"allocation of ([\d,]+) Equity Shares in aggregate, to Anchor Investors at the Anchor Investor\s+Allocation Price of ₹([\d.]+)", text, re.S)
    if m:
        C.add("anchor_shares", "Anchor allocation", int(num(m[1])), "shares", "p.1", ex(text, m, 20), raw=m[1])
        C.add("anchor_price", "Anchor allocation price", float(m[2]), "₹/share", "p.1", ex(text, m, 20), raw=m[2])
    m = re.search(r"TOTAL\s+([\d,]+)\s+100\.00%\s+([\d,\.]+)", text)
    if m:
        C.add("anchor_value_cr", "Anchor allocation", num(m[2]) / 1e7, "₹ crore", "total row", ex(text, m, 10), raw=f"₹{m[2]}")
    m = re.search(r"([\d,]+) Equity Shares \(i\.e\. ([\d.]+)%\s+of the total allocation to Anchor Investors\) were allocated to (\d+) domestic Mutual Funds applied through a total of (\d+)\s+schemes", text, re.S)
    if m:
        C.add("anchor_mf_pct", "Mutual-fund share of anchor book", float(m[2]), "%", "MF paragraph", ex(text, m, 5), raw=m[2] + "%")
        C.add("anchor_mf_count", "Domestic mutual funds in anchor", int(m[3]), "count", "MF paragraph", ex(text, m, 5))
        C.add("anchor_mf_schemes", "Mutual-fund schemes in anchor", int(m[4]), "count", "MF paragraph", ex(text, m, 5))
    C.add("anchor_investor_count", "Anchor investors", len(anchors), "count", "table", f"{len(anchors)} rows parsed from the allocation table")
    for a in anchors:
        a["listed_as"] = "MF scheme" if any(a["name"] == m["name"] for m in mf_schemes) else ("Insurance" if any(a["name"] == i["name"] for i in insurers) else "")
    return C.facts, anchors, mf_schemes


# ---------------------------------------------------------------- CRISIL rating rationale
def read_rating(path, meta):
    P = pdf_pages(path); C = Collector("RATING", meta.get("access_ts") or "")
    pg, t, m = C.find(P, r"Long Term Rating\s+Crisil\s+(BBB\+|BBB-|BBB|A\+|A-|A|AA\+|AA-|AA|AAA)/(Stable|Positive|Negative)")
    if m: C.add("rating", "Issuer long-term rating (bank facilities)", f"Crisil {m[1]}/{m[2]}", "text", f"p.{pg}", ex(t, m))
    pg, t, m = C.find(P, r"Rating Rationale\s+(\w+ \d{1,2}, \d{4})")
    if m: C.add("rating_date", "Rating date", d_iso(m[1]), "date", f"p.{pg}", ex(t, m))
    pg, t, m = C.find(P, r"Operating income\s+Rs crore\s+([\d.]+)\s+([\d.]+)")
    if m:
        C.add("revenue_fy26_cr", "Operating income FY26 (CRISIL)", float(m[1]), "₹ crore", f"p.{pg}", ex(t, m), period="FY26")
        C.add("revenue_fy25_cr", "Operating income FY25 (CRISIL)", float(m[2]), "₹ crore", f"p.{pg}", ex(t, m), period="FY25")
    pg, t, m = C.find(P, r"Reported profit after tax\s+Rs crore\s+([\d.]+)\s+([\d.]+)")
    if m:
        C.add("pat_fy26_cr", "PAT FY26 (CRISIL)", float(m[1]), "₹ crore", f"p.{pg}", ex(t, m), period="FY26")
        C.add("pat_fy25_cr", "PAT FY25 (CRISIL)", float(m[2]), "₹ crore", f"p.{pg}", ex(t, m), period="FY25")
    pg, t, m = C.find(P, r"PAT margins\s+%\s+([\d.]+)\s+([\d.]+)")
    if m: C.add("pat_margin_fy26", "PAT margin FY26 (CRISIL)", float(m[1]), "%", f"p.{pg}", ex(t, m), period="FY26")
    return C.facts


# ---------------------------------------------------------------- Capital market exposure (PowerPoint)
def read_cme(path, meta):
    from pptx import Presentation
    C = Collector("CME", meta.get("version_date") or "", method="slide-parser", conf=0.99)
    pres = Presentation(path)
    for si, s in enumerate(pres.slides, 1):
        for sh in s.shapes:
            txt = " ".join(sh.text_frame.text.split()) if sh.has_text_frame else ""
            m = re.search(r"Exposure as on (\w+ \d{1,2}, \d{4})\s+([\d,.]+)\s*Crore", txt)
            if m:
                C.add("existing_cme_cr", "Capital-market exposure", num(m[2]), "₹ crore", f"slide {si}", txt, raw=m[2] + " Crore", period="Offer")
                C.add("cme_as_of", "Exposure as on", d_iso(m[1]), "date", f"slide {si}", txt)
            if sh.has_table:
                for r in sh.table.rows:
                    cells = [" ".join(c.text.split()) for c in r.cells]
                    if cells and cells[1:2] == ["Capital Market Exposure"]:
                        C.add("cme_reg_limit", "Regulatory CME limit", cells[2], "text", f"slide {si}", " | ".join(cells))
                        C.add("cme_internal_limit", "Internal CME limit", cells[3], "text", f"slide {si}", " | ".join(cells))
                        mm = re.search(r"([\d.]+)%", cells[4])
                        if mm: C.add("cme_utilisation_pct", "CME utilisation (% of net worth)", float(mm[1]), "%", f"slide {si}", " | ".join(cells))
    return C.facts


# ---------------------------------------------------------------- Portal snapshots (print-to-PDF → local OCR)
def _ocr_collector(path, doc_id, meta):
    pages = ocr_pdf(path)
    return [p["text"] for p in pages], pages, Collector(doc_id, meta.get("access_ts") or "", method="ocr", conf=0.8)

CURRENCY_MISREADS = "2R%=FZ¥3"

def _money(raw, expected=None, tol=0.5):
    """OCR often reads '₹' as '2','R','%'… If the leading char is a likely misread and removing it matches an
    independent source within tolerance, repair it and say so; otherwise keep the raw value at low confidence."""
    v = num(raw)
    if expected is not None and raw and raw[0] in CURRENCY_MISREADS:
        v2 = num(raw[1:])
        if v2 is not None and abs(v2 - expected) <= tol and (v is None or abs(v - expected) > tol):
            return v2, f"repaired OCR currency symbol ('{raw[0]}' read for ₹), confirmed against another source"
    return v, ""

def read_snap_ipomatrix(path, meta, ref):
    P, pages, C = _ocr_collector(path, "SNAP_IPOMATRIX", meta)
    def add(concept, label, val, unit, pg, t, m, note="", conf=None, period="Offer", raw=""):
        C.add(concept, label, val, unit, f"p.{pg}", ex(t, m), raw=raw or m[0], note=note, period=period,
              conf=conf if conf is not None else round(pages[pg - 1]["confidence"] / 100, 2))
    pg, t, m = C.find(P, r"Market Cap at Offer Price\s+(\S+)\s*Cr")
    if m:
        v, note = _money(m[1], ref.get("mcap_cr_upper"))
        add("mcap_cr_upper", "Market cap at offer price", v, "₹ crore", pg, t, m, note, conf=0.75 if note else None)
    pg, t, m = C.find(P, r"Promoter and Promoter Group\s+([\d.]+)%\s+([\d.]+)%")
    if m:
        add("promoter_pre_pct", "Promoter pre-issue", float(m[1]), "%", pg, t, m); add("promoter_post_pct", "Promoter post-issue", float(m[2]), "%", pg, t, m)
    pg, t, m = C.find(P, r"(\d{2,3}\.\d{2})\s*x\s+\S*1,1?5\d\.00")
    if m: add("subscription_total_x", "Overall subscription", float(m[1]), "x", pg, t, m, note=f"Captured {(meta.get('access_ts') or 'date not stated')[:10]}")
    pg, t, m = C.find(P, r"lock-in for 30 days\s+([\d,]+) shares")
    if m: add("anchor_lockin_30d_shares", "Anchor shares locked 30 days", int(num(m[1])), "shares", pg, t, m)
    pg, t, m = C.find(P, r"lock-in for 90 days\s+([\d,]+) shares")
    if m: add("anchor_lockin_90d_shares", "Anchor shares locked 90 days", int(num(m[1])), "shares", pg, t, m)
    hi = ref.get("price_band_high")
    if hi:
        px = re.escape(f"{hi:.2f}")
        gm = re.findall(r"(\d{2}-\d{2}-20\d\d)[^\n]*\n?[^\n]*?" + px + r"\s+[R2₹%]?(\d{2,4})\b", "\n".join(P))
        for d, val in gm:
            dd = f"{d[6:10]}-{d[3:5]}-{d[0:2]}"
            C.add("gmp", "Grey market premium", float(val), "₹/share", "p.4", f"GMP {d}: {val}", period=dd, conf=0.6,
                  note="Unofficial market indicator – non-reliance caveat")
    return C.facts

def read_snap_chittorgarh(path, meta, ref):
    P, pages, C = _ocr_collector(path, "SNAP_CHITTORGARH", meta)
    def add(concept, label, val, unit, pg, t, m, note="", period="Offer", raw=""):
        C.add(concept, label, val, unit, f"p.{pg}", ex(t, m), raw=raw or m[0], note=note, period=period,
              conf=round(pages[pg - 1]["confidence"] / 100, 2))
    ofs = ref.get("ofs_shares")
    def ind(n):  # Indian digit grouping, e.g. 1,21,74,046
        s_ = str(int(n)); h, t_ = s_[:-3], s_[-3:]
        return (re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", h) + "," + t_) if h else t_
    pg, t, m = C.find(P, r"Total\s+([\d.]+)\s+" + re.escape(ind(ofs)) + r"\s+([\d,]+)") if ofs else (None, None, None)
    if m: add("subscription_total_x", "Overall subscription", float(m[1]), "x", pg, t, m, note=f"Captured {(meta.get('access_ts') or 'date not stated')[:10]}")
    pg, t, m = C.find(P, r"MUTUAL FUND\s+([\d.]+)\s+([\d.]+)")
    if m: add("anchor_mf_pct", "Mutual-fund share of anchor book", float(m[2]), "%", pg, t, m, note=f"MF amount ₹{m[1]} cr")
    pg, t, m = C.find(P, r"Promoter and Promoter Group\s+([\d.]+)%\s+([\d.]+)%")
    if m:
        add("promoter_pre_pct", "Promoter pre-issue", float(m[1]), "%", pg, t, m); add("promoter_post_pct", "Promoter post-issue", float(m[2]), "%", pg, t, m)
    pg, t, m = C.find(P, r"minimum of (\d+) shares")
    if m: add("lot_size", "Lot size", int(m[1]), "shares", pg, t, m)
    pg, t, m = C.find(P, r"Anchor Investor\s+([\d,]+)\s+29\.97%")
    if m: add("anchor_shares", "Anchor allocation", int(num(m[1])), "shares", pg, t, m)
    pg, t, m = C.find(P, r"Profit After Tax\s+(-?[\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)")
    if m:
        add("pat_fy26_cr", "PAT FY26 (portal)", float(m[2]), "₹ crore", pg, t, m, period="FY26")
        add("pat_fy25_cr", "PAT FY25 (portal)", float(m[3]), "₹ crore", pg, t, m, period="FY25")
        add("pat_fy24_cr", "PAT FY24 (portal)", float(m[4]), "₹ crore", pg, t, m, period="FY24")
    return C.facts


# ---------------------------------------------------------------- Bank's sample note and working (priority 6: format/logic only)
def read_sample_note(path, meta):
    from docx import Document
    C = Collector("SAMPLE_NOTE", meta.get("version_date") or "", method="docx-parser", conf=0.99)
    d = Document(path)
    cells = []
    for ti, tb in enumerate(d.tables, 1):
        for ri, r in enumerate(tb.rows):
            row = []
            for c in r.cells:
                t = " ".join(c.text.split())
                if not row or row[-1] != t:
                    row.append(t)
            cells.append((ti, ri, row))
    text = "\n".join(" | ".join(r) for _, _, r in cells) + "\n" + "\n".join(p.text for p in d.paragraphs)
    def f(concept, label, pat, unit, conv=num, period="Offer", grp=1):
        m = re.search(pat, text, re.I | re.S)
        if m:
            C.add(concept, label, conv(m[grp]), unit, "sample note", ex(text, m, 40), raw=m[grp], period=period)
    f("issue_size_cr_upper", "Total issue size", r"Total Issue Size:\s*₹\s*([\d.,]+)\s*Crs", "₹ crore")
    f("pe_upper", "P/E at upper band", r"P/E:\s*([\d.]+)\s*/", "x")
    f("pe_lower", "P/E at lower band", r"P/E:\s*[\d.]+\s*/\s*([\d.]+)", "x")
    f("mcap_cr_upper", "Post-issue market cap", r"Rs\s*([\d,.]+)\s*Crs at upper end", "₹ crore")
    f("free_float_pct", "Free float", r"Free Float of Equity Shares \| Minimum 10% post issue capital \| ([\d.]+)%", "%")
    f("rating", "Issuer long-term rating", r"Issuer Long term rating \| [^|]+\| (Crisil [^|\n]+?)\s*(?:\(|\||$)", "text", conv=lambda s: s.replace(" (Assigned)", "").strip())
    f("existing_cme_cr", "Current exposure (Direct CME row)", r"19,973 crs\) \| 3,994\.60 \| ([\d,.]+)", "₹ crore")
    f("promoter_pre_pct", "Promoter pre-issue", r"Promoter & Promoter Group\s*Pre-Issue\s*:\s*([\d.]+)%", "%")
    f("promoter_post_pct", "Promoter post-issue", r"Promoter & Promoter Group\s*Pre-Issue\s*:\s*[\d.]+%\s*Post-Issue:\s*([\d.]+)%", "%")
    f("pat_fy26_cr", "PAT FY26", r"PAT \| \(17\.73\) \| ([\d.]+)", "₹ crore", period="FY26")
    f("pat_fy25_cr", "PAT FY25", r"PAT \| \(17\.73\) \| [\d.]+ \| ([\d.]+)", "₹ crore", period="FY25")
    f("revenue_fy26_cr", "Revenue FY26", r"Revenue \| 36\.00 \| ([\d.]+)", "₹ crore", period="FY26")
    f("bank_networth_cr", "Bank net worth (for internal limits)", r"Networth \(([\d.,]+) crs\)", "₹ crore")
    f("bank_paidup_reserves_cr", "Bank paid-up capital & reserves", r"Paid-up capital & Reserves \(([\d,.]+) crs\)", "₹ crore")
    f("bank_capital_funds_cr", "Bank capital funds (Tier I + II)", r"10% of Rs ([\d,.]+) crs", "₹ crore")
    f("proposed_investment_cr", "Proposed investment", r"Present Investment proposal \| ([\d.,]+) Crs", "₹ crore")
    f("gmp_note", "Grey market premium used in note", r"premium of Rs ([\d.]+) \(", "₹/share")
    f("mainboard_exposure_cr", "Existing mainboard IPO exposure", r"Main Board IPO \| ([\d,.]+)", "₹ crore")
    return C.facts, cells


def read_sample_working(path, meta):
    import openpyxl
    C = Collector("SAMPLE_WORKING", meta.get("version_date") or "", method="cell", conf=0.99)
    wb = openpyxl.load_workbook(path, data_only=True); wf = openpyxl.load_workbook(path)
    ws, fs = wb["IPO Summary "], wf["IPO Summary "]
    def c(concept, label, cell, unit, scale=1, period="Offer"):
        v = ws[cell].value
        if isinstance(v, (int, float)):
            frm = fs[cell].value if isinstance(fs[cell].value, str) and fs[cell].value.startswith("=") else ""
            C.add(concept, label, v * scale, unit, f"IPO Summary!{cell}", f"{label} = {v}" + (f"  [{frm}]" if frm else ""), raw=str(v), period=period)
    c("issue_size_cr_upper", "Issue size", "B5", "₹ crore"); c("issue_size_cr_lower", "Issue size at lower price", "F5", "₹ crore")
    c("pe_upper", "P/E at upper band", "B21", "x"); c("pe_lower", "P/E at lower band", "B22", "x")
    c("eps_working", "EPS annualised FY26 (working)", "B20", "₹"); c("mcap_cr_upper", "Post-issue market cap", "B41", "₹ crore")
    c("free_float_pct", "Free float", "C56", "%", 100); c("gmp_note", "Grey market premium", "B25", "₹/share")
    c("existing_cme_cr", "Current exposure (Direct CME)", "D72", "₹ crore"); c("pb_working", "Price to book (working)", "G26", "x")
    c("pre_shares", "Pre-issue shares", "B39", "shares"); c("post_shares", "Post-issue shares", "B40", "shares")
    c("promoter_pre_pct", "Promoter pre-issue", "C63", "%", 100); c("promoter_post_pct", "Promoter post-issue", "C64", "%", 100)
    c("networth_working_cr", "Net worth used for P/B", "G21", "₹ crore")
    broken = sum(1 for row in wb["IPO working"].iter_rows() for x in row if isinstance(x.value, str) and x.value.startswith("#REF"))
    sheets = wb.sheetnames
    return C.facts, {"broken_ref_cells": broken, "sheets": sheets}
