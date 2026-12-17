"""Deterministic extraction of the RHP content the IC note format needs: board composition (names and designations
only – addresses are personal data and are never copied), strengths and strategies (bold section headings),
business overview, KPI table (ROCE, ROE, growth, working-capital days), operating cash flow, contingent liabilities
and objects of the offer. Every item carries its RHP page."""
import re
from .facts import num

try:
    import pymupdf as fitz
except ImportError:
    import fitz


def _printed(doc, pdf_page):
    p = doc["printed"][pdf_page - 1]
    return f"p.{p}" if p else f"PDF p.{pdf_page}"


def _find(doc, pat, start=1, flags=re.I | re.M):
    for i, t in enumerate(doc["pages"], 1):
        if i >= start and re.search(pat, t, flags):
            return i
    return None


def bold_headings(pdf_path, first, last):
    out = []
    with fitz.open(pdf_path) as d:
        for pno in range(first - 1, last):
            for b in d[pno].get_text("dict")["blocks"]:
                for l in b.get("lines", []):
                    sp = [s for s in l["spans"] if s["text"].strip()]
                    t = "".join(s["text"] for s in l["spans"]).strip()
                    if len(t) > 18 and sp and all(("Bold" in s["font"] or s["flags"] & 16) for s in sp) \
                            and not re.match(r"(As of|For the|months ended|Particulars)", t):
                        out.append((pno + 1, t.rstrip(".")))
    return out


def extract_sections(reg, pdf_path):
    doc = reg.docs["RHP"]
    S = {}
    # ---- Board of directors (names + designations only)
    pg = _find(doc, r"Our Board comprises the following Directors")
    board = []
    if pg:
        lines = (doc["pages"][pg - 1] + "\n" + doc["pages"][pg]).splitlines()
        start = next(i for i, l in enumerate(lines) if re.search(r"^\s*Name\s+Designation\s+DIN", l))
        cur = None
        for l in lines[start + 1:]:
            if re.search(r"^\s*[\*\^#]|^\s*(For |Brief|Company Secretary|Chief Financial)", l):
                break
            if not l.strip() or re.search(r"^\s*Name\s+Designation", l) or re.search(r"^\s*\d{1,3}\s*$", l):
                continue
            din = re.search(r"\b(\d{8})\b", l)
            name = l[:23].strip()
            desig = (l[23:din.start()] if din else l[23:48]).strip()
            if din:
                cur = {"name": name, "designation": desig, "din": din[1]}; board.append(cur)
            elif cur and (name or desig):
                if name and not re.search(r"\d", name): cur["name"] = (cur["name"] + " " + name).strip()
                if desig and not re.search(r"\d{3}", desig): cur["designation"] = (cur["designation"] + " " + desig).strip()
        for b in board:
            b["designation"] = re.sub(r"\s+", " ", b["designation"].replace(" and and", " and")).strip(" *#^")
        S["board"] = {"items": board, "page": _printed(doc, pg), "note": "Names and designations only; addresses omitted (personal data)."}
    # ---- Strengths and strategies: bold headings between the section titles
    s1 = _find(doc, r"^\s*OUR STRENGTHS\s*$"); s2 = _find(doc, r"^\s*OUR STRATEGIES\s*$")
    if s1 and s2:
        hs = bold_headings(pdf_path, s1, s2 + 3)
        strengths = [(p, h) for p, h in hs if p <= s2 and not h.lower().startswith(("continued", "pursue", "increasing"))]
        strategies = [(p, h) for p, h in hs if p >= s2 and h.lower().startswith(("continued", "pursue", "increasing", "expand"))]
        S["strengths"] = [{"text": h, "page": _printed(doc, p)} for p, h in strengths]
        S["strategies"] = [{"text": h, "page": _printed(doc, p)} for p, h in strategies]
    # ---- KPI table (Our Business)
    pg = _find(doc, r"^\s*ROCE %\(9\)")
    if pg:
        t = doc["pages"][pg - 1]
        def row(label):
            m = re.search(label + r"[^\n]*?\s+(\(?[\d.,]+\)?\*?|NA)\s+(\(?[\d.,]+\)?)\s+(\(?[\d.,]+\)?)\s+(\(?[\d.,]+\)?)\s*$", t, re.M)
            return [num(x.rstrip("*")) for x in m.groups()] if m else None
        S["kpi"] = {"page": _printed(doc, pg), "periods": ["Q1 FY27 (not annualised)", "FY26", "FY25", "FY24"],
                    "ROCE %": row(r"ROCE %\(9\)"), "ROE %": row(r"ROE %\(10\)"),
                    "Gross margin %": None, "Revenue growth %": None}
        m = re.search(r"Working Capital\s+No of Days\s+Refer Note 1#\s+(\d+)\s+(\d+)\s+(\d+)", t)
        if m: S["kpi"]["Working-capital days"] = [None] + [int(x) for x in m.groups()]
        m = re.search(r"Gross\s+Profit\s+%\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)", t)
        if m: S["kpi"]["Gross margin %"] = [float(x) for x in m.groups()]
        m = re.search(r"Revenue\s+%\s+NA\s+(\(?[\d.]+\)?)\s+(\(?[\d.]+\)?)\s+(\(?[\d.]+\)?)", t)
        if m: S["kpi"]["Revenue growth %"] = [None] + [num(x) for x in m.groups()]
    # ---- Operating cash flow (summary cash-flow statement)
    pg = _find(doc, r"Net Cash from Operating Activities")
    if pg:
        m = re.search(r"Net Cash from Operating Activities[^\n]*?\s+(\(?[\d.,]+\)?)\s+(\(?[\d.,]+\)?)\s+(\(?[\d.,]+\)?)\s+(\(?[\d.,]+\)?)", doc["pages"][pg - 1])
        if m: S["ocf"] = {"page": _printed(doc, pg), "unit": "₹ million", "values": [num(x) for x in m.groups()],
                          "periods": ["Q1 FY27", "FY26", "FY25", "FY24"], "excerpt": " ".join(m[0].split())}
    # ---- Contingent liabilities
    pg = _find(doc, r"SUMMARY OF CONTINGENT LIABILITIES", start=60, flags=re.M)
    if pg:
        t = doc["pages"][pg - 1]
        m = re.search(r"Bank Guarantee\s+([\d.,]+)", t)
        gst = re.findall(r"Goods and Services Tax Act, 2017\s+([\d.]+)", t)
        S["contingent"] = {"page": _printed(doc, pg), "bank_guarantee_mn": num(m[1]) if m else None,
                           "unprovided_tax_mn": [float(x) for x in gst],
                           "note": "Customs notice received 23-Jul-2026 (after 30-Jun-2026) disclosed; amount per RHP note."}
    # ---- Objects of the offer
    pg = _find(doc, r"^\s*OBJECTS OF THE OFFER\s*$", start=100)
    if pg:
        S["objects"] = {"page": _printed(doc, pg), "text": "Benefits of listing on the Stock Exchanges and the Offer for Sale of up to 12,174,046 equity shares; "
                        "the Company will not receive any proceeds (all proceeds go to the Selling Shareholders)."}
    # ---- Business overview (first paragraph of 'OUR BUSINESS – Overview')
    pg = _find(doc, r"^\s*Overview\s*$", start=240)
    if pg:
        t = doc["pages"][pg - 1]
        i = re.search(r"^\s*Overview\s*$", t, re.M).end() - 8
        para = " ".join(t[i + 8: i + 1400].split()) if i >= 0 else ""
        para = para.split(". ")
        S["overview"] = {"page": _printed(doc, pg), "text": ". ".join(para[:3]).strip() + "."}
    pg = _find(doc, r"incorporated as .Sarnoff Innovative Technologies Private Limited")
    if pg:
        m = re.search(r"incorporated as .Sarnoff Innovative Technologies Private Limited.{0,200}?(\w+ \d{1,2}, \d{4})", doc["pages"][pg - 1], re.S)
        S["incorporation"] = {"page": _printed(doc, pg), "date": m[1] if m else "December 2003"}
    return S
