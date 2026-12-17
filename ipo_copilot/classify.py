"""Work out what each uploaded file is from its content, so files can have any name.
Text PDFs are read directly; scanned PDFs get a quick low-resolution OCR of page 1 (cached). The result is a
reader key (matching config/sources.json) plus a confidence and the reason, shown to the reviewer, who can change it."""
import os, re, json, hashlib, subprocess, tempfile, glob, datetime

CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "cache", "classify")
TYPES = {  # reader key -> label shown in the UI
    "rhp": "Red Herring Prospectus", "nse_info": "Exchange issue information", "nse_postanchor": "Exchange security parameters (post-anchor)",
    "price_ad": "Price-band advertisement", "price_ad_other": "Price-band advertisement (other edition)", "anchor": "Anchor allocation filing",
    "rating": "Rating rationale", "policy": "Investment Policy extract", "cme": "Capital-market exposure summary",
    "snap_chittorgarh": "Public snapshot – Chittorgarh", "snap_ipomatrix": "Public snapshot – IPO Matrix", "snapshot": "Public snapshot – other site",
    "sample_note": "Previous IC note (template)", "sample_working": "Previous IPO working (template)", "none": "Unrecognised – kept as evidence only",
}


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def _pdf_text(path, pages=3):
    try:
        from .textcache import layout_pages
        p = layout_pages(path)
        return len(p), " ".join(" ".join(p[:pages]).split()), " ".join(" ".join(p).split())
    except Exception:
        import fitz
        d = fitz.open(path); t = [pg.get_text() for pg in d]
        return len(t), " ".join(" ".join(t[:pages]).split()), " ".join(" ".join(t).split())


def _quick_ocr(path, h):
    os.makedirs(CACHE, exist_ok=True)
    cp = os.path.join(CACHE, h[:16] + ".txt")
    if os.path.exists(cp):
        return open(cp, encoding="utf-8").read()
    txt = ""
    try:
        with tempfile.TemporaryDirectory() as td:
            subprocess.run(["pdftoppm", "-r", "100", "-f", "1", "-l", "2", "-gray", path, os.path.join(td, "p")], check=True, capture_output=True)
            for img in sorted(glob.glob(os.path.join(td, "p*"))):
                txt += subprocess.run(["tesseract", img, "-", "--psm", "3"], capture_output=True, text=True).stdout + "\n"
    except Exception:
        try:  # no Poppler/Tesseract: fall back to the full OCR cache if this exact file was seen before
            from .ocr import ocr_pdf
            txt = " ".join(p["text"] for p in ocr_pdf(path)[:2])
        except Exception:
            txt = ""
    open(cp, "w", encoding="utf-8").write(txt)
    return txt


def latin_ratio(t):
    w = re.findall(r"[A-Za-z]{3,}", t)
    return len(" ".join(w)) / max(len(t), 1)


def classify(path):
    """-> dict(reader, label, confidence, reason, scanned, text_sample)"""
    ext = os.path.splitext(path)[1].lower(); h = sha(path)
    res = lambda r, c, why, **k: {"reader": r, "label": TYPES[r], "confidence": c, "reason": why, "sha256": h, **k}
    if ext == ".docx":
        import docx
        d = docx.Document(path)
        t = " ".join(p.text for p in d.paragraphs[:60]) + " ".join(c.text for tb in d.tables[:3] for r in tb.rows for c in r.cells)
        if re.search(r"investment committee|executive summary|recommend|IPO of", t, re.I):
            return res("sample_note", 0.9, "Word document with IC-note sections (executive summary / recommendation)")
        return res("none", 0.3, "Word document without IC-note markers")
    if ext in (".xlsx", ".xlsm"):
        import openpyxl
        names = openpyxl.load_workbook(path, read_only=True).sheetnames
        if any(re.search(r"ipo", n, re.I) for n in names):
            return res("sample_working", 0.9, f"Workbook with sheets {', '.join(n.strip() for n in names[:4])}")
        return res("none", 0.3, "Workbook without an IPO sheet")
    if ext == ".pptx":
        from pptx import Presentation
        t = " ".join(sh.text_frame.text for s in Presentation(path).slides for sh in s.shapes if sh.has_text_frame)
        if re.search(r"capital market|exposure", t, re.I):
            return res("cme", 0.9, "Slides mention capital-market limits / exposure")
        return res("none", 0.3, "Slides without exposure data")
    if ext != ".pdf":
        return res("none", 0.0, f"Unsupported file type {ext}")
    n, head, full = _pdf_text(path)
    scanned = len(head) < 300
    if scanned:
        head = " ".join(_quick_ocr(path, h).split())
    H = head.lower()
    if not scanned and n > 100 and re.search(r"(draft )?red herring prospectus", H):
        return res("rhp", 0.99, f"‘Red Herring Prospectus’ on the cover, {n} pages", scanned=False, pages=n,
                   draft=bool(re.search(r"draft red herring", H)))
    if re.search(r"issue information", H) and re.search(r"bid details|market watch|issue information - nse", H):
        return res("nse_info", 0.95, "NSE ‘Issue Information’ page", pages=n)
    if "security parameters" in H:
        return res("nse_postanchor", 0.95, "Exchange ‘Security Parameters’ circular", pages=n)
    if "rating rationale" in H:
        return res("rating", 0.95, "‘Rating Rationale’ heading", pages=n)
    if re.search(r"anchor investor", full.lower()) and re.search(r"allocat|allot", full.lower()) and n < 40 and not scanned:
        return res("anchor", 0.9, "Letter on allocation to anchor investors", pages=n)
    if scanned:
        if re.search(r"price band|public announcement|stock exchanges|icdr", H):
            eng = bool(re.search(r"financial ?express|business ?standard|economic ?times|livemint|\bmint\b|businessline|financialexpress", H.replace(" ", "") + " " + H))
            return res("price_ad", 0.85, "Scanned newspaper announcement (price band / ICDR wording)" + (" – English business daily" if eng else ""),
                       scanned=True, pages=n, english_paper=eng)
        if re.search(r"chittorgarh|ipo date, price, gmp", H):
            return res("snap_chittorgarh", 0.85, "Screenshot of Chittorgarh IPO page", scanned=True, pages=n)
        if re.search(r"ipo ?matrix", H):
            return res("snap_ipomatrix", 0.85, "Screenshot of IPO Matrix page", scanned=True, pages=n)
        if re.search(r"\bgmp\b|ipo details|subscription status", H):
            return res("snapshot", 0.7, "Screenshot of an IPO information website", scanned=True, pages=n)
        if re.search(r"investment|guideline|limit|bank|portfolio", H):
            return res("policy", 0.7, "Scanned policy pages (investment guidelines / limits)", scanned=True, pages=n)
    return res("none", 0.2, "No known document markers found", scanned=scanned, pages=n)


MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


def guess_dates(path, reader):
    """Best-effort version date / capture time for files we have not seen before."""
    out = {}
    if not path.lower().endswith(".pdf"):
        return out
    try:
        _, head, _ = _pdf_text(path, 1)
    except Exception:
        return out
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2}),\s*(\d{1,2}):(\d{2})\s*(AM|PM)", head)  # browser print header
    if m:
        mo, d, y, hh, mm, ap = m.groups(); hh = int(hh) % 12 + (12 if ap == "PM" else 0)
        out["access_ts"] = f"20{y}-{int(mo):02d}-{int(d):02d}T{hh:02d}:{mm}"
    m = re.search(rf"({MONTHS})\s+(\d{{1,2}}),\s*(20\d\d)", head, re.I)
    if m:
        try:
            out["version_date"] = datetime.datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%B %d %Y").date().isoformat()
        except ValueError:
            pass
    return out
