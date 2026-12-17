"""Unified fact model across all sources, normalised units, and the cross-source conflict engine."""
from dataclasses import dataclass, asdict, field
import re

@dataclass
class Fact:
    concept: str          # canonical id, e.g. 'pe_upper'
    label: str
    value: object         # normalised value (₹ crore for money unless unit says otherwise)
    unit: str
    period: str
    doc_id: str
    page: object          # printed page / slide / sheet!cell / 'p.3 (PDF)'
    excerpt: str
    confidence: float     # 0..1
    method: str           # text-parser | table-parser | ocr | locator | llm:<model> | cell
    raw: str = ""         # value as printed in the source, before normalisation
    note: str = ""
    as_of: str = ""       # date the value refers to / was captured


def num(s):
    """Parse '1,21,74,046', '(237.48)', '₹852.09' -> float. Returns None if not a number."""
    if s is None:
        return None
    t = str(s).strip().replace("₹", "").replace("Rs.", "").replace("Rs", "").replace(",", "").replace("%", "").strip()
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()").strip()
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


# Concepts whose values from different sources are compared. tol is absolute in the concept's unit.
CONCEPTS = {
    "price_band_low": ("Price band – lower (₹/share)", 0.001), "price_band_high": ("Price band – upper (₹/share)", 0.001),
    "lot_size": ("Lot size (shares)", 0), "face_value": ("Face value (₹)", 0), "emp_discount": ("Employee discount (₹/share)", 0),
    "issue_open": ("Issue opens", None), "issue_close": ("Issue closes", None),
    "ofs_shares": ("Offer for sale (shares)", 0), "emp_reservation": ("Employee reservation (shares)", 0),
    "anchor_shares": ("Anchor allocation (shares)", 0), "anchor_value_cr": ("Anchor allocation (₹ crore)", 0.01),
    "anchor_price": ("Anchor allocation price (₹)", 0.001), "anchor_mf_pct": ("Mutual-fund share of anchor book (%)", 0.05),
    "issue_size_cr_upper": ("Offer size at upper band (₹ crore)", 0.01), "issue_size_cr_lower": ("Offer size at lower band (₹ crore)", 0.01),
    "mcap_cr_upper": ("Post-issue market cap at upper band (₹ crore)", 0.01), "mcap_cr_lower": ("Post-issue market cap at lower band (₹ crore)", 0.01),
    "pe_upper": ("P/E at upper band (x)", 0.005), "pe_lower": ("P/E at lower band (x)", 0.005), "industry_pe_avg": ("Industry P/E average (x)", 0.005),
    "eps_diluted_fy26": ("Diluted EPS FY26 (₹)", 0.005),
    "revenue_fy26_cr": ("Revenue from operations FY26 (₹ crore)", 0.05), "revenue_fy25_cr": ("Revenue from operations FY25 (₹ crore)", 0.05),
    "pat_fy26_cr": ("PAT FY26 (₹ crore)", 0.05), "pat_fy25_cr": ("PAT FY25 (₹ crore)", 0.05), "pat_fy24_cr": ("PAT FY24 (₹ crore)", 0.05),
    "pat_margin_fy26": ("PAT margin FY26 (%)", 0.05),
    "networth_fy26_cr": ("Net worth FY26 (₹ crore)", 0.05),
    "promoter_pre_pct": ("Promoter & group holding pre-issue (%)", 0.05), "promoter_post_pct": ("Promoter & group holding post-issue (%)", 0.05),
    "pre_shares": ("Shares outstanding pre-issue", 0), "post_shares": ("Shares outstanding post-issue", 0),
    "rating": ("Issuer long-term rating", None),
    "subscription_total_x": ("Overall subscription (times)", 0.01),
    "existing_cme_cr": ("Bank's existing capital-market exposure (₹ crore)", 0.01),
    "free_float_pct": ("Post-issue free float (%)", 0.05),
    "brlms": ("Book-running lead managers", None), "registrar": ("Registrar", None),
    "max_qib_bid_shares": ("Maximum QIB bid (shares)", 0),
}

# Pairs whose difference is a known definition difference, not a data error
DEFINITION_NOTES = {
    "pe_upper": "Official P/E uses the RHP's diluted EPS of ₹8.88; the sample working recomputes EPS as PAT ÷ post-issue shares (₹8.8824).",
    "pe_lower": "Official P/E uses the RHP's diluted EPS of ₹8.88; the sample working recomputes EPS as PAT ÷ post-issue shares (₹8.8824).",
    "pat_margin_fy26": "RHP PAT margin = PAT ÷ total income; CRISIL uses PAT ÷ operating income on its own analytical basis.",
    "free_float_pct": "Policy: free float excludes promoter holding AND lock-in shares; sources apply different definitions.",
    "anchor_mf_pct": "The anchor letter counts 12 domestic MFs (25 schemes); portals may classify long-short/SIF schemes differently.",
    "subscription_total_x": "Portal figures captured after listing; they are after the note date and cannot support a 17-Oct note.",
    "existing_cme_cr": "Sample note's 'current exposure' lists IPO holdings incl. pending applications; the Treasury slide reports capital-market exposure as on 30-Sep-2026.",
}


def detect_conflicts(facts, priority, note_date):
    """Group facts by (concept, period) and raise a conflict when sources disagree beyond tolerance.
    The value from the highest-priority source is *suggested*, never auto-selected."""
    groups = {}
    for f in facts:
        if f.concept in CONCEPTS:
            groups.setdefault((f.concept, f.period), []).append(f)
    conflicts = []
    for (c, per), fs in groups.items():
        if len({f.doc_id for f in fs}) < 2:
            continue
        label, tol = CONCEPTS[c]
        def same(a, b):
            if isinstance(a.value, (int, float)) and isinstance(b.value, (int, float)) and tol is not None:
                return abs(a.value - b.value) <= tol + 1e-9
            return str(a.value).strip().lower() == str(b.value).strip().lower()
        base = sorted(fs, key=lambda f: (priority.get(f.doc_id, 9), -f.confidence))[0]
        disagree = [f for f in fs if not same(f, base)]
        if not disagree:
            continue
        diff = None
        if isinstance(base.value, (int, float)):
            diff = max(abs(f.value - base.value) for f in disagree if isinstance(f.value, (int, float)))
        after = [f for f in fs if f.as_of and f.as_of[:10] > note_date]
        kind = "Definition difference" if c in DEFINITION_NOTES else "Source conflict"
        sev = "High" if c in ("pat_fy26_cr", "pat_fy25_cr", "existing_cme_cr", "free_float_pct", "mcap_cr_upper") else "Medium"
        conflicts.append({
            "concept": c, "label": label, "period": per, "kind": kind, "severity": sev,
            "values": [{"doc_id": f.doc_id, "priority": priority.get(f.doc_id, 9), "value": f.value, "raw": f.raw, "page": f.page,
                        "excerpt": f.excerpt, "confidence": f.confidence, "as_of": f.as_of} for f in sorted(fs, key=lambda f: priority.get(f.doc_id, 9))],
            "suggested_doc": base.doc_id, "suggested_value": base.value, "max_abs_diff": diff,
            "note": DEFINITION_NOTES.get(c, ""),
            "after_note_date": [f.doc_id for f in after],
            "status": "Open", "resolution": None,
        })
    return conflicts
