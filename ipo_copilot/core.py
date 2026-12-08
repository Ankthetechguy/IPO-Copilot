"""IPO Copilot - proof of concept core: document registry, page index, evidence records."""
import hashlib, re, subprocess, datetime, json, os
from dataclasses import dataclass, field, asdict

NOW = lambda: datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")

@dataclass
class Document:
    doc_id: str
    file_name: str
    doc_type: str
    version_date: str
    source_owner: str
    confidentiality: str
    sha256: str
    pages: int
    ingested_at: str

@dataclass
class FieldRecord:
    field_id: str
    field: str
    category: str
    period: str
    value: object
    unit: str
    source_file: str
    pdf_page: int | None
    printed_page: int | None
    section: str
    excerpt: str
    confidence: float
    status: str            # Extracted | Validated | Missing-Critical | Missing-NonCritical | Conflict
    method: str = "locator"
    notes: str = ""

@dataclass
class AuditEvent:
    ts: str
    actor: str
    action: str
    object_id: str
    before: object
    after: object
    reason: str
    version: int


class Registry:
    def __init__(self):
        self.docs = {}
        self.audit = []
        self.version = 1

    def log(self, actor, action, object_id, before=None, after=None, reason=""):
        self.audit.append(AuditEvent(NOW(), actor, action, object_id, before, after, reason, self.version))

    def ingest_pdf(self, path, doc_id, doc_type, version_date, owner, confidentiality):
        raw = open(path, "rb").read()
        sha = hashlib.sha256(raw).hexdigest()
        pages = None
        if not os.environ.get("IPO_FORCE_PYMUPDF"):
            try:
                txt = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, check=True).stdout
                pages = txt.split("\f")
                if pages and not pages[-1].strip():
                    pages = pages[:-1]
                self.text_engine = "pdftotext"
            except (FileNotFoundError, subprocess.CalledProcessError):
                pages = None
        if pages is None:   # pure-Python fallback (e.g. Windows without Poppler)
            try:
                import pymupdf as fitz
            except ImportError:
                import fitz
            with fitz.open(path) as d:
                pages = [pg.get_text("text", sort=True) for pg in d]
            self.text_engine = "pymupdf"
        doc = Document(doc_id, os.path.basename(path), doc_type, version_date, owner, confidentiality,
                       sha, len(pages), NOW())
        self.docs[doc_id] = {"meta": doc, "pages": pages, "printed": [printed_page(p) for p in pages]}
        self.log("system", "ingest", doc_id, after={"sha256": sha[:16] + "…", "pages": len(pages)})
        return doc

    def register_missing(self, doc_id, doc_type, why):
        self.docs[doc_id] = {"meta": None, "missing": True, "doc_type": doc_type, "why": why}
        self.log("system", "input-missing", doc_id, reason=why)


def printed_page(text):
    ls = [l.strip() for l in text.splitlines() if l.strip()]
    for l in reversed(ls[-4:]):
        if re.fullmatch(r"\d{1,3}", l):
            return int(l)
    for l in ls[:3]:
        if re.fullmatch(r"\d{1,3}", l):
            return int(l)
    return None

NUM = r"\(?-?[\d,]+(?:\.\d+)?\)?|-(?=\s|$)|NA|\[●\]|\[\]"

def parse_num(tok):
    tok = tok.strip()
    if tok in ("-",):
        return 0.0
    if tok in ("NA", "[●]", "[]"):
        return None
    neg = tok.startswith("(") and tok.endswith(")")
    t = tok.strip("()").replace(",", "")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v

def numbers_in(line):
    # take the numeric tail of a table row
    toks = re.findall(NUM, line)
    return [t for t in toks if t.strip()]
