"""Gemini LLM reader.

Design: a cheap retrieval step picks the candidate pages for each group of fields (heading search), then Gemini reads
those pages and returns structured JSON in the same FieldRecord schema the rest of the pipeline uses. Every value is
then GROUNDED: the number must literally appear on the page Gemini cited, otherwise the record is marked
'Unverified citation' and raised as an exception. The LLM never calculates anything.

Needs: environment variable GEMINI_API_KEY. Optional: GEMINI_MODEL (default below).
"""
import json, os, re, time, urllib.request, urllib.error
from .core import FieldRecord
from .extract import find_pages, P4, SRC

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.6-flash")
URL = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"

PL = r"Summary of restated consolidated statement of profit and loss"
BS = r"Summary of restated consolidated statement of assets and liabilities"
RS = r"RESTATED CONSOLIDATED STATEMENT OF PROFIT AND LOSS"
OF = r"details of accounting ratios derived from our Restated"
MD = r"Reconciliation of Restated Profit for the Year to EBITDA and EBITDA Margin"
PE = r"P/E Ratio#\s+Lowest"
PEERS = r"Comparison of accounting ratios with listed industry peers\s*\n\s*Name of"
CAP = r"PAID-UP SHARE CAPITAL BEFORE THE OFFER"
SHP = r"Our shareholding pattern"
AUTH = r"Approvals from the Selling Shareholders"
RATING = r"credit rating is not required for the Offer"

ONE = ["As on RHP date"]
# (group name, [(anchor, start_page, pages_to_send)], fields: (field_id, description, unit, periods or None for lists))
GROUPS = [
    ("Summary P&L", [(PL, 1, 2)], [
        ("revenue", "Revenue from operations", "₹ million", P4), ("other_income", "Other income", "₹ million", P4),
        ("total_income", "Total income", "₹ million", P4), ("cost_materials", "Cost of materials consumed", "₹ million", P4),
        ("inv_change", "Changes in inventories of finished goods and WIP", "₹ million", P4),
        ("employee_exp", "Employee benefits expenses", "₹ million", P4), ("finance_costs", "Finance costs", "₹ million", P4),
        ("da", "Depreciation and amortisation expenses", "₹ million", P4), ("other_exp", "Other expenses", "₹ million", P4),
        ("total_expenses", "Total expenses", "₹ million", P4),
        ("pbt_pre_exc", "Profit/(loss) before exceptional and extraordinary items and tax", "₹ million", P4),
        ("exceptional", "Exceptional items (0 if shown as '-')", "₹ million", P4), ("pbt", "Restated profit before tax", "₹ million", P4),
        ("pat", "Restated profit for the year/period, net of tax", "₹ million", P4),
        ("eps_basic", "Basic earnings per share", "₹/share", P4), ("eps_diluted", "Diluted earnings per share", "₹/share", P4)]),
    ("Summary balance sheet", [(BS, 1, 3)], [
        ("share_capital", "Equity share capital", "₹ million", P4), ("total_equity", "Total equity", "₹ million", P4),
        ("lt_borrow", "Long-term borrowings (non-current)", "₹ million", P4), ("st_borrow", "Short-term borrowings (current)", "₹ million", P4),
        ("cash", "Cash and bank balances / cash and cash equivalents", "₹ million", P4), ("other_bank", "Other bank balances", "₹ million", P4),
        ("inventories", "Inventories", "₹ million", P4), ("receivables", "Trade receivables", "₹ million", P4),
        ("tnca", "Total non-current assets", "₹ million", P4), ("tca", "Total current assets", "₹ million", P4),
        ("total_assets", "Total assets", "₹ million", P4), ("tcl", "Total current liabilities", "₹ million", P4),
        ("total_liab", "Total liabilities", "₹ million", P4), ("total_eq_liab", "Total equity and liabilities", "₹ million", P4)]),
    ("Restated P&L (second source)", [(RS, 300, 1)], [
        ("revenue@restated", "Revenue from operations", "₹ million", P4), ("total_income@restated", "Total income", "₹ million", P4),
        ("pat@restated", "Restated profit/(loss) for the period/year", "₹ million", P4),
        ("basis_of_prep", "Text: for each period column, is it Consolidated or Standalone (read the column headers)", "text", ["All"])]),
    ("Disclosed ratios", [(OF, 400, 1), (MD, 400, 2)], [
        ("ebitda@disc", "EBITDA as disclosed", "₹ million", P4), ("networth@disc", "Net worth as disclosed", "₹ million", P4),
        ("ronw@disc", "Return on net worth (%) as disclosed", "%", P4), ("nav@disc", "Net asset value per equity share", "₹/share", P4),
        ("ebitda_margin@disc", "EBITDA margin (%)", "%", P4), ("pat_margin@disc", "PAT margin (%)", "%", P4),
        ("net_debt@disc", "Net debt", "₹ million", P4), ("avg_shf@disc", "Average shareholders' fund", "₹ million", P4),
        ("nd_ebitda@disc", "Net debt to EBITDA (times)", "x", P4)]),
    ("Valuation", [(PE, 140, 1), (PEERS, 140, 1)], [
        ("ind_pe_avg@disc", "Industry P/E ratio – Average", "x", ONE), ("ind_pe_low@disc", "Industry P/E ratio – Lowest", "x", ONE),
        ("peer_pe", "LIST: P/E ratio of each listed peer company (exclude our company); give the peer's name", "x", None)]),
    ("Capital structure", [(CAP, 100, 1), (SHP, 100, 1)], [
        ("offer_type", "Type of offer (fresh issue / offer for sale / both)", "text", ONE),
        ("pre_shares", "Number of equity shares in issued capital BEFORE the offer", "shares", ONE),
        ("post_shares", "Number of equity shares in issued capital AFTER the offer", "shares", ONE),
        ("ofs_shares", "Number of equity shares in the Offer for Sale", "shares", ONE),
        ("emp_reservation", "Employee reservation portion (shares)", "shares", ONE),
        ("promoter_shares", "Shares held by Promoter & Promoter Group, category (A)", "shares", ["Pre-offer"]),
        ("promoter_pct@disc", "% shareholding of Promoter & Promoter Group, category (A)", "%", ["Pre-offer"]),
        ("public_shares", "Shares held by Public, category (B)", "shares", ["Pre-offer"]),
        ("esop_trust_shares", "Shares held by employee benefit trust, category (C2)", "shares", ["Pre-offer"]),
        ("pledge", "Number of shares held by a public shareholder being released from pledge (footnote)", "shares", ONE)]),
    ("Cover page", [(r"CORPORATE IDENTITY NUMBER", 1, 3)], [
        ("issuer_name", "Issuer company name", "text", ONE), ("cin", "Corporate Identity Number", "text", ONE),
        ("promoters", "Names of the promoters", "text", ONE), ("face_value", "Face value per equity share in ₹", "₹", ONE),
        ("listing", "Exchanges where shares are proposed to be listed", "text", ONE),
        ("price_band", "Price band (₹ per share). If shown as [●], set is_placeholder=true and value null", "₹/share", ["Offer"]),
        ("issue_size_inr", "Offer size in ₹ million. If shown as [●], set is_placeholder=true and value null", "₹ million", ["Offer"]),
        ("offered", "LIST: every selling shareholder in the cover table with shares offered; seller_type = Promoter, Promoter Group or Investor", "shares", None)]),
    ("Full seller list", [(AUTH, 400, 1)], [
        ("offered_full", "LIST: every selling shareholder with number of shares offered", "shares", None)]),
    ("Rating", [(RATING, 100, 1)], [
        ("rating_note", "Text: what the document says about a credit rating for the offer", "text", ONE)]),
]

SCHEMA = {"type": "OBJECT", "properties": {"items": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "field_id": {"type": "STRING"}, "period": {"type": "STRING"}, "name": {"type": "STRING"},
    "seller_type": {"type": "STRING"}, "value_number": {"type": "NUMBER", "nullable": True},
    "value_text": {"type": "STRING", "nullable": True}, "is_placeholder": {"type": "BOOLEAN"},
    "pdf_page": {"type": "INTEGER"}, "excerpt": {"type": "STRING"}, "confidence": {"type": "NUMBER"}},
    "required": ["field_id", "period", "pdf_page", "excerpt", "confidence", "is_placeholder"]}}}, "required": ["items"]}

PROMPT = """You are a careful financial-document reader for a bank's IPO appraisal team.
Read ONLY the pages below from an Indian IPO Red Herring Prospectus. Extract the requested fields.

Rules:
- Copy numbers exactly as printed; do NOT calculate, convert units, round or infer anything.
- Numbers in brackets are negative: (237.48) -> -237.48. A dash '-' in a numeric cell means 0.
- Indian digit grouping (1,06,42,300) is the same number as 10642300: return the plain number.
- Period labels to use for multi-period tables, mapping the table's column headers:
  {periods}
- pdf_page = the number in the '=== PDF PAGE n ===' marker of the page where you read the value.
- excerpt = the exact row or sentence (max 160 characters) containing the value, copied from that page.
- If a value is shown as [●] or is genuinely absent, return value_number null, value_text null and is_placeholder true
  (for [●]) — never guess.
- For LIST fields, return one item per entry with field_id as given, 'name' filled, and period "{list_period}".
- confidence: 0 to 1, your confidence that value and page are both correct.

Fields to extract (field_id | description | unit | periods):
{fields}

Pages:
{pages}
"""

def _call(prompt, key, retries=4, use_schema=True):
    cfg = {"temperature": 0, "responseMimeType": "application/json"}
    if use_schema:
        cfg["responseSchema"] = SCHEMA
    body = json.dumps({"contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": cfg}).encode()
    req = urllib.request.Request(URL.format(m=MODEL), data=body, method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    for a in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                data = json.loads(r.read())
            text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"] if not p.get("thought"))
            text = text.strip().removeprefix("```json").removesuffix("```").strip()
            return json.loads(text), data.get("usageMetadata", {})
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:300]
            if e.code == 400 and use_schema and "schema" in msg.lower():
                return _call(prompt + "\nReturn JSON: {\"items\": [ ... ]} with the keys described above.", key, retries, use_schema=False)
            if e.code in (429, 500, 502, 503, 504) and a < retries - 1:
                time.sleep(8 * (a + 1)); continue
            raise RuntimeError(f"Gemini HTTP {e.code}: {msg}") from None
        except (urllib.error.URLError, TimeoutError, KeyError, json.JSONDecodeError) as e:
            if a < retries - 1:
                time.sleep(5 * (a + 1)); continue
            raise RuntimeError(f"Gemini call failed: {e}") from None

# ---------- grounding: the cited page must literally contain the value ----------
def _num_variants(v):
    if v is None:
        return []
    out = set()
    for dec in (2, 1, 0):
        if dec == 0 and abs(v - round(v)) > 1e-9:
            continue
        s = f"{abs(v):,.{dec}f}"
        out.add(s); out.add(s.replace(",", ""))
        n = f"{abs(v):.{dec}f}"; ip, _, fp = n.partition(".")   # Indian grouping 1,06,42,300
        if len(ip) > 3:
            head, tail = ip[:-3], ip[-3:]
            head = ",".join(re.findall(r"\d{1,2}", head[::-1]))[::-1] if head else ""
            out.add(f"{head},{tail}" + (f".{fp}" if fp else ""))
    return [o for o in out if o]

def grounded(page_text, rec_value):
    if rec_value is None:
        return True
    if isinstance(rec_value, str):
        words = [w for w in re.findall(r"[A-Za-z0-9]{4,}", rec_value)][:3]
        flat = " ".join(page_text.split()).lower()
        return all(w.lower() in flat for w in words) if words else True
    if abs(rec_value) < 1e-12:
        return True   # zero is printed as '-'
    flat = page_text.replace(" ", " ")
    return any(re.search(r"(?<![\d.,])" + re.escape(v) + r"(?![\d])", flat) for v in _num_variants(rec_value))


def norm_period(raw, allowed):
    """Map the model's period label onto the expected labels (it may say 'FY2026' or 'March 31, 2026')."""
    if raw in allowed or not allowed:
        return raw
    t = (raw or "").lower().replace(" ", "")
    rules = [("Q1 FY27 (3M to 30-Jun-26)", ("q1", "june30,2026", "30-jun-26", "3m", "june2026", "30june2026")),
             ("FY26", ("fy26", "fy2026", "2026")), ("FY25", ("fy25", "fy2025", "2025")), ("FY24", ("fy24", "fy2024", "2024"))]
    for label, keys in rules:
        if label in allowed and any(k in t for k in keys):
            return label
    return allowed[0] if len(allowed) == 1 else raw


def run_llm_extraction(reg, doc_id="RHP", log=print):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise SystemExit("Set GEMINI_API_KEY first (see README).")
    from .extract import Extractor
    E = Extractor(reg, doc_id)
    doc = E.doc
    usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "seconds": 0.0, "ungrounded": 0}
    for gname, anchors, fields in GROUPS:
        pages = []
        for anchor, start, span in anchors:
            hit = find_pages(doc, anchor, start)
            if hit:
                pages += [p for p in range(hit[0], min(hit[0] + span, len(doc["pages"]) + 1)) if p not in pages]
        if not pages:
            for fid, desc, unit, pers in fields:
                E.missing(fid, desc, gname, unit, gname, "retrieval found no candidate page")
            continue
        page_blob = "\n".join(f"=== PDF PAGE {p} (printed page {doc['printed'][p-1] or 'n/a'}) ===\n{doc['pages'][p-1]}" for p in pages)
        flist = "\n".join(f"{fid} | {desc} | {unit} | {', '.join(pers) if pers else 'LIST'}" for fid, desc, unit, pers in fields)
        prompt = PROMPT.format(periods="; ".join(f'"{p}"' for p in P4) + ' (Q1 FY27 is the three-month period ended 30 June 2026; FY26 = year ended 31 March 2026, etc.)',
                               list_period="Offer" if "seller" in gname.lower() or gname == "Cover page" else "Close 7-Oct-26",
                               fields=flist, pages=page_blob)
        t = time.time()
        res, meta = _call(prompt, key)
        usage["calls"] += 1; usage["seconds"] += time.time() - t
        usage["input_tokens"] += meta.get("promptTokenCount", 0); usage["output_tokens"] += meta.get("candidatesTokenCount", 0)
        log(f"  {gname}: {len(res.get('items', []))} items from PDF pages {pages} in {time.time()-t:.1f}s")
        meta_f = {fid: (desc, unit) for fid, desc, unit, _ in fields}
        seen = set()
        for k, it in enumerate(res.get("items", [])):
            fid = it["field_id"]
            if fid not in meta_f:
                continue
            desc, unit = meta_f[fid]
            val = it.get("value_number") if unit != "text" else it.get("value_text")
            if unit in ("shares",) and val is not None:
                val = int(round(val))
            pg = it.get("pdf_page")
            cited_unseen = pg not in pages   # model cited a page it was not shown: never silently corrected
            if cited_unseen:
                pg = pages[0]
            name = (it.get("name") or "").strip()
            if fid in ("peer_pe", "offered", "offered_full"):
                rid = f"{fid}|{name}" + (f"#{k}" if fid != "peer_pe" else "")
                field = f"{desc.split(':')[0]} – {name}"
            else:
                rid, field = fid, desc
            fper = next((pp for f_, _, _, pp in fields if f_ == fid), None)
            period = norm_period(it.get("period") or "", fper) if fper else (it.get("period") or "Offer")
            if (rid, period) in seen:
                continue
            seen.add((rid, period))
            status, notes = "Extracted", ""
            if it.get("is_placeholder") and val is None:
                status, notes = "Missing-Critical", "Shown as [●] in the RHP; not guessed by the reader"
            elif val is None:
                status, notes = "Missing-NonCritical", "Reader returned no value"
            elif cited_unseen:
                status, notes = "Unverified citation", f"Cited PDF page {it.get('pdf_page')} was not among the pages read"
                usage["ungrounded"] += 1
            elif not grounded(doc["pages"][pg - 1], val if unit != "text" else (it.get("excerpt") or "")):
                status, notes = "Unverified citation", "Value not found on the cited page"
                usage["ungrounded"] += 1
            r = FieldRecord(field_id=rid, field=field, category=gname, period=period, value=val, unit=unit, source_file=SRC,
                            pdf_page=pg, printed_page=doc["printed"][pg - 1], section=gname, excerpt=(it.get("excerpt") or "")[:160],
                            confidence=float(it.get("confidence") or 0), status=status, method=f"llm:{MODEL}",
                            notes=(it.get("seller_type") or notes) if fid == "offered" else notes)
            E.records.append(r)
            reg.log(f"llm-reader:{MODEL}", "extract", f"{rid}|{period}", after=val, reason=f"p.{r.printed_page} (pdf {pg}); {status}")
        # completeness: every expected field x period must come back, or it becomes a visible missing-field record
        for fid, desc, unit, pers in fields:
            if pers is None:
                if not any(r_id.startswith(fid + "|") for r_id, _ in seen):
                    E.missing(fid, desc, gname, unit, gname, "Reader returned no entries for this list")
                continue
            for per in pers:
                if (fid, per) not in seen:
                    E.add(field_id=fid, field=desc, category=gname, period=per, value=None, unit=unit, source_file=SRC,
                          pdf_page=None, printed_page=None, section=gname, excerpt="", confidence=0.0,
                          status="Missing-Critical", method=f"llm:{MODEL}", notes="Reader did not return this value")
    # the offer-type text is normalised for downstream wording only
    for r in E.records:
        if r.field_id == "offer_type" and isinstance(r.value, str) and "sale" in r.value.lower() and "fresh" not in r.value.lower():
            r.value = "100% Offer for Sale (no fresh issue)"
        if r.field_id == "listing" and isinstance(r.value, str):
            r.value = r.value.strip()
    E.usage = usage
    return E
