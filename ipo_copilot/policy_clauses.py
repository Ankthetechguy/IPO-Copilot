"""Ground every configured policy rule in the scanned policy extract: OCR locally, then find the clause text and its
printed page. A rule whose clause cannot be found is marked 'clause not in supplied extract' – its threshold then comes
from the problem statement and the automated conclusion is blocked (policy version uncertain)."""
import re, json
from .ocr import ocr_pdf


def _norm(s):
    return re.sub(r"[^a-z0-9%]", "", s.lower().replace("’", "'"))


def ground_rules(policy_pdf, rules_path):
    cfg = json.load(open(rules_path, encoding="utf-8"))
    pages = ocr_pdf(policy_pdf)
    norm_pages = []
    last_footer = None
    for p in pages:
        footers = [(m.start(), int(m.group(1))) for m in re.finditer(r"(\d{2})\s*[\|\[\]l]\s*Page", p["text"])]
        if not footers and last_footer:
            footers = [(len(p["text"]), last_footer + 1)]   # footer not legible: infer from the previous page
        if footers:
            last_footer = footers[-1][1]
        norm_pages.append((p, _norm(p["text"]), footers))
    out = []
    for r in cfg["rules"]:
        hit = None
        for phrase in r["search"]:
            key = _norm(phrase)
            for p, n, footers in norm_pages:
                i = n.find(key)
                if i >= 0:
                    raw = p["text"]; j = _norm_index(raw, phrase)
                    exc = " ".join(raw[max(0, j - 40): j + 300].split()) if j >= 0 else phrase
                    # printed page = first page footer that follows the clause on the scanned page
                    after = [num for pos, num in footers if pos > max(j, 0)]
                    before = [num for pos, num in footers if pos <= max(j, 0)]
                    printed = after[0] if after else (before[-1] + 1 if before else None)
                    label = f"Policy extract p.{printed}" if printed else f"Policy extract PDF p.{p['page']}"
                    hit = {"page": label, "pdf_page": p["page"], "excerpt": exc, "ocr_confidence": p["confidence"]}
                    break
            if hit:
                break
        r = dict(r)
        r["clause"] = hit["page"] if hit else "Not found in supplied extract"
        r["clause_excerpt"] = hit["excerpt"] if hit else ""
        r["grounded"] = bool(hit)
        r["clause_pdf_page"] = hit["pdf_page"] if hit else None
        r["ocr_confidence"] = hit["ocr_confidence"] if hit else None
        out.append(r)
    cfg["rules"] = out
    return cfg


def _norm_index(raw, phrase):
    """Approximate raw-text index of a phrase despite OCR noise (first 3 words)."""
    words = [w for w in re.findall(r"[A-Za-z0-9%]+", phrase)][:6]
    m = re.search(r"\W+".join(re.escape(w) for w in words), raw, re.I)
    return m.start() if m else -1
