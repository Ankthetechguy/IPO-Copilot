"""Bank-format outputs: IPO Working (.xlsx with live formulas over a cited Inputs sheet), IC note draft (.docx in the
layout of the bank's previous note), exception report (.csv) and audit log (.jsonl)."""
import csv, json, datetime
from dataclasses import asdict
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

F = "Arial"; NAVY = "14213D"
HDR = PatternFill("solid", fgColor=NAVY)
BLUE = Font(name=F, color="0000FF", size=10); BLACK = Font(name=F, size=10); BOLD = Font(name=F, size=10, bold=True)
GREEN = Font(name=F, color="008000", size=10)
FILL = {"Pass": "D9F2E6", "Within limit": "D9F2E6", "Match": "D9F2E6", "Resolved": "D9F2E6", "Closed": "E8EEF7",
        "Fail": "F8D7DA", "BREACH": "F8D7DA", "Mismatch": "F8D7DA", "High": "F8D7DA",
        "Conditional": "FFF3CD", "Manual review": "FFF3CD", "Medium": "FFF3CD", "Open": "FFF3CD",
        "Configured": "E8EEF7", "Routing": "E8EEF7", "Low": "E8EEF7", "Info": "E8EEF7"}
PEER_NAMES = {"Paras": "Paras Defence and Space Technologies Ltd", "Data": "Data Patterns (India) Ltd", "Astra": "Astra Microwave Products Ltd",
              "Zen": "Zen Technologies Ltd", "Bharat": "Bharat Electronics Ltd"}
class N:
    """Number wrapper for report text: formats like a number, prints '—' when the value was not found."""
    def __init__(self, v): self.v = v.v if isinstance(v, N) else v
    def __format__(self, spec):
        if self.v is None: return "—"
        try: return format(self.v, spec)
        except (ValueError, TypeError): return str(self.v)
    def __str__(self): return "—" if self.v is None else str(self.v)
    def _op(self, o, f):
        o = o.v if isinstance(o, N) else o
        return N(None if self.v is None or o is None else f(self.v, o))
    def __truediv__(self, o): return self._op(o, lambda a, b: a / b if b else None)
    def __mul__(self, o): return self._op(o, lambda a, b: a * b)
    def __sub__(self, o): return self._op(o, lambda a, b: a - b)
    def __add__(self, o): return self._op(o, lambda a, b: a + b)
    def __bool__(self): return bool(self.v)


def NN(d): return {k: (N(v) if isinstance(v, (int, float)) or v is None else v) for k, v in d.items()}


def slug(R):
    s_ = (R.get("profile", {}).get("symbol") or R.get("profile", {}).get("issuer", "IPO")).split()[0]
    return "".join(c for c in s_.title() if c.isalnum()) or "IPO"


THIN = Side(style="thin", color="D0D4DC")


def hdr(ws, row, cols, start=1):
    for i, c in enumerate(cols, start):
        x = ws.cell(row=row, column=i, value=c)
        x.font = Font(name=F, bold=True, color="FFFFFF", size=10); x.fill = HDR
        x.alignment = Alignment(wrap_text=True, vertical="center")


def table(ws, cols, rows, widths, status_col=None, start_row=1):
    hdr(ws, start_row, cols)
    for r, row in enumerate(rows, start_row + 1):
        for c, v in enumerate(row, 1):
            x = ws.cell(row=r, column=c, value=v); x.font = BLACK
            x.alignment = Alignment(wrap_text=True, vertical="top"); x.border = Border(bottom=THIN)
        if status_col is not None:
            v = str(row[status_col])
            for k, col in FILL.items():
                if v.startswith(k):
                    ws.cell(row=r, column=status_col + 1).fill = PatternFill("solid", fgColor=col); break
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(row=start_row + 1, column=1)


def write_working(path, pack, R, recon, exceptions):
    wb = Workbook(); I = R["I"]
    # ------------------------------------------------------------------ Inputs (single source of truth for formulas)
    inp = wb.active; inp.title = "Inputs"
    inp["A1"] = "Inputs – every value with its source. Blue = from documents; orange fill = reviewer / bank input to confirm."
    inp["A1"].font = Font(name=F, bold=True, size=11)
    hdr(inp, 3, ["Key", "Input", "Value", "Unit", "Source", "Page / cell", "Note"])
    rows = []
    def iv(key, label, concept, unit, period="Offer", bank=None):
        if bank:
            v, p = R["inputs_view"][bank]
        else:
            v, p = I.get(concept, period)
        rows.append((key, label, v, unit, p["source"], str(p.get("page", "")), p.get("note", "")))
    iv("price_low", "Price band – lower", "price_band_low", "₹/share"); iv("price_high", "Price band – upper", "price_band_high", "₹/share")
    iv("face_value", "Face value", "face_value", "₹"); iv("lot", "Lot size", "lot_size", "shares"); iv("emp_discount", "Employee discount", "emp_discount", "₹/share")
    iv("ofs", "Offer for sale", "ofs_shares", "shares"); iv("emp_res", "Employee reservation", "emp_reservation", "shares")
    iv("anchor", "Anchor allocation", "anchor_shares", "shares"); iv("pre_shares", "Shares pre-issue", "pre_shares", "shares")
    iv("post_shares", "Shares post-issue", "post_shares", "shares"); iv("max_qib", "Maximum QIB bid", "max_qib_bid_shares", "shares")
    def rpg(fid, per):
        r = R["B"].rec(fid, per)
        return f"p.{r.printed_page}" if r is not None and r.printed_page else "not found"
    d10 = lambda x: x / 10 if x is not None else None
    L_ = R.get("period_labels", {}); fy0 = L_.get("FY26", "FY26")
    rows.append(("eps", f"Diluted EPS {fy0}", R["B"].v("eps_diluted", "FY26"), "₹", "RHP", rpg("eps_diluted", "FY26"), ""))
    rows.append(("nav", f"NAV per share {fy0}", R["B"].v("nav@disc", "FY26"), "₹", "RHP", rpg("nav@disc", "FY26"), ""))
    rows.append(("pat26", f"PAT {fy0}", d10(R["B"].v("pat", "FY26")), "₹ crore", "RHP", rpg("pat", "FY26"), "RHP prevails over other sources (priority 1)"))
    rows.append(("rev26", f"Revenue {fy0}", d10(R["B"].v("revenue", "FY26")), "₹ crore", "RHP", rpg("revenue", "FY26"), ""))
    rows.append(("promoter_pre", "Promoter & group shares pre-issue", R["B"].v("promoter_shares", "Pre-offer"), "shares", "RHP", rpg("promoter_shares", "Pre-offer"), ""))
    promo_sold = sum(r.value for r in R["B"].startswith("offered|") if r.notes in ("Promoter", "Promoter Group"))
    rows.append(("promoter_sold", "Shares sold by promoter group", promo_sold, "shares", "RHP", "cover", ""))
    iv("application", "Proposed application", None, "₹ crore", bank="application_cr")
    iv("networth", "Bank net worth (previous audited)", None, "₹ crore", bank="networth_cr")
    iv("paidup", "Bank paid-up capital & reserves", None, "₹ crore", bank="paidup_reserves_cr")
    iv("mainboard", "Existing mainboard IPO exposure", None, "₹ crore", bank="mainboard_exposure_cr")
    iv("cme", "Existing capital-market exposure", "existing_cme_cr", "₹ crore")
    iv("gmp", "Grey market premium (unofficial)", None, "₹/share", bank="gmp")
    ref = {}
    for r, row in enumerate(rows, 4):
        for c, v in enumerate(row, 1):
            x = inp.cell(row=r, column=c, value=v); x.font = BLACK; x.alignment = Alignment(wrap_text=True, vertical="top")
        val = inp.cell(row=r, column=3)
        if "Pre-filled" in str(row[4]) or "Reviewer" in str(row[4]):
            val.fill = PatternFill("solid", fgColor="FFE8CC"); val.font = BLACK
        else:
            val.font = BLUE
        if isinstance(row[2], float) and row[2] < 1000: val.number_format = "#,##0.00"
        elif isinstance(row[2], (int, float)): val.number_format = "#,##0.00" if isinstance(row[2], float) else "#,##0"
        ref[row[0]] = f"Inputs!$C${r}"
    for i, w in enumerate([14, 36, 16, 10, 30, 14, 60], 1):
        inp.column_dimensions[get_column_letter(i)].width = w
    inp.freeze_panes = "A4"
    # ------------------------------------------------------------------ IPO Summary (bank layout, live formulas)
    ws = wb.create_sheet("IPO Summary", 0)
    ws["A1"] = f"IPO Working – {R['profile']['issuer']}" + (f" ({R['profile']['symbol']})" if R['profile'].get('symbol') else ""); ws["A1"].font = Font(name=F, bold=True, size=13)
    ws["A2"] = "Prototype output for reviewer validation. Figures in ₹ crore unless stated. Black = formula; green = link to Inputs."
    ws["A2"].font = Font(name=F, italic=True, size=9)
    lines = [
        ("Issue", None, None),
        ("Price band – lower (₹)", f"={ref['price_low']}", "0"), ("Price band – upper (₹)", f"={ref['price_high']}", "0"),
        ("Lot size (shares)", f"={ref['lot']}", "0"), ("Face value (₹)", f"={ref['face_value']}", "0"),
        ("Offer for sale (shares)", f"={ref['ofs']}", "#,##0"), ("Employee reservation (shares)", f"={ref['emp_res']}", "#,##0"),
        ("Employee discount (₹)", f"={ref['emp_discount']}", "0"),
        ("Offer size at upper band", f"=({ref['ofs']}*{ref['price_high']}-{ref['emp_res']}*{ref['emp_discount']})/10^7", "#,##0.00"),
        ("Offer size at lower band", f"=({ref['ofs']}*{ref['price_low']}-{ref['emp_res']}*{ref['emp_discount']})/10^7", "#,##0.00"),
        ("Fresh issue", "=0", "#,##0.00"),
        ("Valuation", None, None),
        ("Post-issue shares", f"={ref['post_shares']}", "#,##0"),
        ("Market cap at upper band", f"={ref['post_shares']}*{ref['price_high']}/10^7", "#,##0.00"),
        ("Market cap at lower band", f"={ref['post_shares']}*{ref['price_low']}/10^7", "#,##0.00"),
        ("Diluted EPS FY26 (₹, RHP)", f"={ref['eps']}", "0.00"),
        ("P/E at upper band (x)", f"={ref['price_high']}/{ref['eps']}", "0.00"),
        ("P/E at lower band (x)", f"={ref['price_low']}/{ref['eps']}", "0.00"),
        ("Price to book at upper band (x)", f"={ref['price_high']}/{ref['nav']}", "0.00"),
        ("Market cap to sales (x)", "={mcap_up}/" + ref["rev26"], "0.00"),
        ("Stop-loss price (5% below acquisition)", f"={ref['price_high']}*0.95", "0.00"),
        ("Stop-loss per share (₹)", f"={ref['price_high']}*5%", "0.00"),
        ("Shareholding", None, None),
        ("Promoter & group pre-issue (%)", f"={ref['promoter_pre']}/{ref['pre_shares']}", "0.00%"),
        ("Promoter & group post-issue (%)", f"=({ref['promoter_pre']}-{ref['promoter_sold']})/{ref['post_shares']}", "0.00%"),
        ("Free float – offer ÷ post-issue (%)", f"={ref['ofs']}/{ref['post_shares']}", "0.00%"),
        ("Free float – excl. anchor lock-in (%)", f"=({ref['ofs']}-{ref['anchor']})/{ref['post_shares']}", "0.00%"),
        ("Application", None, None),
        ("Proposed application", f"={ref['application']}", "#,##0.00"),
        ("Application shares (rounded to lot)", f"=ROUNDDOWN({ref['application']}*10^7/{ref['price_high']}/{ref['lot']},0)*{ref['lot']}", "#,##0"),
        ("Within maximum QIB bid?", "=IF({app_sh}<="+ref["max_qib"]+",\"Yes\",\"No\")", "@"),
        ("1% of post-issue capital (shares)", f"={ref['post_shares']}*1%", "#,##0"),
        ("Oversubscription needed for holding < 1% (x)", "={app_sh}/{one_pct}", "0.00"),
        ("Oversubscription needed for allotment ≤ ₹50 cr (x)", "={app}/50", "0.00"),
    ]
    rowof = {lab: 4 + i for i, (lab, _, _) in enumerate(lines)}
    K = {"mcap_up": f"B{rowof['Market cap at upper band']}", "app": f"B{rowof['Proposed application']}",
         "app_sh": f"B{rowof['Application shares (rounded to lot)']}", "one_pct": f"B{rowof['1% of post-issue capital (shares)']}"}
    lines = [(l, (f.replace("{mcap_up}", K["mcap_up"]).replace("{app_sh}", K["app_sh"]).replace("{one_pct}", K["one_pct"]).replace("{app}", K["app"]) if f else f), fm) for l, f, fm in lines]
    r = 4
    for lab, fml, fmt in lines:
        a = ws.cell(row=r, column=1, value=lab)
        if fml is None:
            a.font = Font(name=F, bold=True, color="FFFFFF", size=10); a.fill = HDR; ws.cell(row=r, column=2).fill = HDR
        else:
            a.font = BLACK; b = ws.cell(row=r, column=2, value=fml); b.number_format = fmt
            b.font = GREEN if fml.startswith("=Inputs") or fml.startswith("=" + "Inputs") else BLACK
        r += 1
    # scenario table
    r += 1
    ws.cell(row=r, column=1, value="Allotment scenarios (QIB oversubscription)").font = Font(name=F, bold=True, size=11); r += 1
    hdr(ws, r, ["Oversubscription (x)", "Allotment (₹ cr)", "Allotment (shares, lot-rounded)", "% of post-issue", "Holding < 1%?", "Allotment ≤ ₹50 cr?", "Gain at GMP (₹ cr, indicative)"])
    r0 = r + 1
    for i, x in enumerate((10, 15, 25, 50, 75, 100)):
        rr = r0 + i
        ws.cell(row=rr, column=1, value=x)
        ws.cell(row=rr, column=2, value=f"=${K['app'][0]}${K['app'][1:]}/A{rr}").number_format = "#,##0.00"
        ws.cell(row=rr, column=3, value=f"=ROUNDDOWN(${K['app_sh'][0]}${K['app_sh'][1:]}/A{rr}/{ref['lot']},0)*{ref['lot']}").number_format = "#,##0"
        ws.cell(row=rr, column=4, value=f"=C{rr}/{ref['post_shares']}").number_format = "0.00%"
        ws.cell(row=rr, column=5, value=f"=IF(D{rr}<1%,\"Yes\",\"No\")")
        ws.cell(row=rr, column=6, value=f"=IF(B{rr}<=50,\"Yes\",\"No\")")
        ws.cell(row=rr, column=7, value=f"=C{rr}*{ref['gmp']}/10^7").number_format = "#,##0.00"
    r = r0 + 7
    ws.cell(row=r, column=1, value="GMP is an unofficial market indicator shown with source and caveat; not relied on for any policy test.").font = Font(name=F, italic=True, size=9)
    r += 2
    ws.cell(row=r, column=1, value="Limits").font = Font(name=F, bold=True, size=11); r += 1
    hdr(ws, r, ["Limit", "Basis", "Cap (₹ cr)", "Existing (₹ cr)", "Application (₹ cr)", "Post (₹ cr)", "Headroom (₹ cr)", "Status"])
    defs = [("Internal – all IPO investments", "15% of net worth", f"={ref['networth']}*15%", f"={ref['mainboard']}"),
            ("Internal – single IPO", "10% of net worth", f"={ref['networth']}*10%", "=0"),
            ("Regulatory – aggregate equity", "20% of paid-up capital & reserves", f"={ref['paidup']}*20%", f"={ref['cme']}"),
            ("Regulatory – single entity", "10% of paid-up capital & reserves", f"={ref['paidup']}*10%", "=0")]
    for i, (n, b, cap, exi) in enumerate(defs):
        rr = r + 1 + i
        ws.cell(row=rr, column=1, value=n); ws.cell(row=rr, column=2, value=b)
        ws.cell(row=rr, column=3, value=cap).number_format = "#,##0.00"; ws.cell(row=rr, column=4, value=exi).number_format = "#,##0.00"
        ws.cell(row=rr, column=5, value=f"=$B${K['app'][1:]}").number_format = "#,##0.00"
        ws.cell(row=rr, column=6, value=f"=D{rr}+E{rr}").number_format = "#,##0.00"
        ws.cell(row=rr, column=7, value=f"=C{rr}-F{rr}").number_format = "#,##0.00"
        ws.cell(row=rr, column=8, value=f"=IF(F{rr}<=C{rr},\"Within limit\",\"BREACH\")")
    for i, w in enumerate([46, 22, 22, 16, 16, 16, 18, 14], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    # ------------------------------------------------------------------ evidence sheets
    B = R["B"]
    def sheet(title, cols, rows, widths, sc=None):
        s = wb.create_sheet(title); table(s, cols, rows, widths, sc); return s
    P4 = ["Q1 FY27 (3M to 30-Jun-26)", "FY26", "FY25", "FY24"]
    order = [("revenue", "Revenue from operations"), ("other_income", "Other income"), ("total_income", "Total income"),
             ("total_expenses", "Total expenses"), ("finance_costs", "Finance costs"), ("da", "Depreciation & amortisation"),
             ("pbt_pre_exc", "PBT before exceptional"), ("pat", "PAT"), ("eps_basic", "Basic EPS (₹)"), ("eps_diluted", "Diluted EPS (₹)"),
             ("share_capital", "Equity share capital"), ("total_equity", "Total equity"), ("lt_borrow", "Long-term borrowings"),
             ("st_borrow", "Short-term borrowings"), ("cash", "Cash and bank balances"), ("other_bank", "Other bank balances"),
             ("inventories", "Inventories"), ("receivables", "Trade receivables"), ("tca", "Total current assets"), ("tcl", "Total current liabilities"),
             ("total_assets", "Total assets")]
    rows = []
    for fid, lab in order:
        rec = B.rec(fid, "FY26")
        rows.append([lab] + [(B.v(fid, p) / 10 if B.v(fid, p) is not None and "eps" not in fid else B.v(fid, p)) for p in P4] + [f"RHP p.{rec.printed_page}" if rec else "—"])
    s = sheet("Financials", ["₹ crore (EPS in ₹)"] + [R.get("period_labels", {}).get(p, p) for p in P4] + ["Source"], rows, [32, 14, 14, 14, 14, 16])
    for row in s.iter_rows(min_row=2, min_col=2, max_col=5):
        for c in row:
            c.font = BLUE; c.number_format = '#,##0.00;(#,##0.00);"-"'
    S = R["sections"]
    if S.get("kpi"):
        k = S["kpi"]; base = s.max_row + 2
        s.cell(row=base, column=1, value=f"KPIs disclosed in RHP {k['page']}").font = BOLD
        for j, lab in enumerate(["ROCE %", "ROE %", "Gross margin %", "Revenue growth %", "Working-capital days"], 1):
            s.cell(row=base + j, column=1, value=lab)
            for c, v in enumerate(k.get(lab) or [], 2):
                s.cell(row=base + j, column=c, value=v).font = BLUE
        if S.get("ocf"):
            j = base + 7; s.cell(row=j, column=1, value=f"Net cash from operations (₹ crore) – RHP {S['ocf']['page']}")
            for c, v in enumerate(S["ocf"]["values"], 2):
                s.cell(row=j, column=c, value=v / 10).font = BLUE
    cl = R["calcs"] + R["metrics"]
    sheet("Calculations", ["Metric", "Period", "Formula", "Inputs and sources", "Result (unrounded)", "Unit", "Disclosed / official", "Check", "Status", "Note"],
          [[c["metric"], c["period"], c["formula"], c["inputs"], c["result"], c["unit"], c.get("disclosed"), c["check_vs_disclosed"], c["status"], c["note"]] for c in cl],
          [32, 14, 38, 60, 16, 9, 14, 10, 18, 40], 7)
    a = R["anchor"]
    s = sheet("Anchor", ["#", "Investor", "Category", "Shares", "Price (₹)", "Amount (₹ cr)", "% of anchor book", "Formula check"],
              [[x["sno"], x["name"], x["category"], x["shares"], x["price"], x["amount_rs"] / 1e7, x["shares"] / a["total_shares"],
                "OK" if abs(x["shares"] * x["price"] - x["amount_rs"]) < 1 else "Mismatch"] for x in a["rows"]], [5, 52, 22, 12, 10, 14, 14, 12])
    for row in s.iter_rows(min_row=2, min_col=7, max_col=7):
        for c in row: c.number_format = "0.00%"
    n = s.max_row + 2
    pc_ = lambda x: x / 100 if x is not None else None
    for i, (lab, v) in enumerate([("Investors", a["investors"]), ("Total shares", a["total_shares"]), ("Total value (₹ cr)", a["total_value_cr"]),
                                  ("Top-5 concentration", pc_(a["top5_pct"])), ("Top-10 concentration", pc_(a["top10_pct"])),
                                  (f"Mutual-fund share ({a['mf_schemes']} schemes)", pc_(a["mf_pct"])), ("Domestic institutional share", pc_(a["domestic_institutional_pct"]))]):
        s.cell(row=n + i, column=2, value=lab).font = BOLD; c = s.cell(row=n + i, column=4, value=v)
        if isinstance(v, float) and v < 1: c.number_format = "0.00%"
    sheet("Policy_Checks", ["ID", "Rule", "Threshold", "Policy clause", "Clause text (OCR)", "Actual", "Status", "Reviewer note"],
          [[p["id"], p["rule"], p["threshold"], p["clause"], (p["clause_excerpt"] or "")[:300], p["actual"], p["status"], p["note"]] for p in R["policy"]],
          [6, 30, 30, 18, 50, 46, 14, 40], 6)
    pc = wb["Policy_Checks"]; pc.cell(row=pc.max_row + 2, column=1, value=R["conclusion"]).font = Font(name=F, bold=True, color="B45309")
    sheet("Exceptions", ["ID", "Type", "Severity", "Item", "Detail", "Source", "Action", "Status", "Resolution"],
          [[e["id"], e["type"], e["severity"], e["field"], e["detail"], e["source"], e["action"], e["status"], e["resolution"]] for e in exceptions],
          [8, 22, 9, 26, 70, 26, 30, 10, 30], 2)
    sheet("Conflicts", ["Item", "Period", "Kind", "Values by source (priority)", "Suggested (hierarchy)", "Note", "Status"],
          [[c["label"], c["period"], c["kind"], "; ".join(f"{v['doc_id']} (P{v['priority']}) {v['value']} [{v['page']}]" for v in c["values"]),
            f"{c['suggested_doc']}: {c['suggested_value']}", c["note"], "Resolved" if f"{c['concept']}|{c['period']}" in R['state']['resolutions'] else "Open"]
           for c in pack["conflicts"]], [30, 12, 20, 70, 22, 50, 10], 6)
    sheet("Reconciliation", ["Item", "Previous note / working", "System", "System source", "Classification", "Explanation", "Where"],
          [[x["item"], x["sample_value"], x["system_value"], x["system_source"], x["classification"], x["explanation"], x["where"]] for x in recon],
          [30, 34, 30, 34, 22, 70, 26], 4)
    sheet("Sources", ["Doc ID", "File", "Type", "Priority", "Owner", "Classification", "Sent to LLM?", "Version / access", "SHA-256", "Facts"],
          [[d["id"], d["file"], d["doc_type"], d["priority"], d["owner"], d["confidentiality"], "Allowed" if d["llm_allowed"] else "Never (local only)",
            d.get("access_ts") or d.get("version_date") or "", d.get("sha256", ""), d.get("facts", "")] for d in pack["docs"]],
          [16, 34, 36, 8, 26, 16, 16, 18, 66, 7])
    sheet("Audit_Log", ["Timestamp (UTC)", "Actor", "Action", "Object", "Before", "After", "Reason / reference", "Version"],
          [[a.ts, a.actor, a.action, a.object_id, str(a.before) if a.before is not None else "", str(a.after) if a.after is not None else "", a.reason, a.version]
           for a in pack["reg"].audit], [22, 18, 16, 40, 16, 30, 50, 8])
    wb.save(path)


# ====================================================================== IC note
def _shade(cell, hex_):
    tcPr = cell._tc.get_or_add_tcPr(); sh = OxmlElement("w:shd")
    sh.set(qn("w:val"), "clear"); sh.set(qn("w:color"), "auto"); sh.set(qn("w:fill"), hex_); tcPr.append(sh)


def write_note(path, pack, R, exceptions, narrative=None):
    d = Document(); I = R["I"]; S = R["sections"]; B = R["B"]
    st = d.styles["Normal"]; st.font.name = F; st.font.size = Pt(10)
    for sec in d.sections:
        sec.left_margin = sec.right_margin = Cm(1.8); sec.top_margin = sec.bottom_margin = Cm(1.6)
    def tag(p, t):
        r = p.add_run(f"[{t}] "); r.font.size = Pt(7.5); r.font.bold = True
        r.font.color.rgb = RGBColor(0xB4, 0x53, 0x09) if t != "REVIEWER" else RGBColor(0x0F, 0x76, 0x6E)
    def para(text, t=None, cite=None, bold=False):
        p = d.add_paragraph()
        if t: tag(p, t)
        r = p.add_run(text); r.bold = bold
        if cite:
            c = p.add_run(f"  ({cite})"); c.font.size = Pt(8); c.font.color.rgb = RGBColor(0x4A, 0x55, 0x68)
        return p
    def h(text):
        p = d.add_heading(text, level=2)
        for r in p.runs: r.font.name = F; r.font.color.rgb = RGBColor(0x14, 0x21, 0x3D); r.font.size = Pt(12)
    def tbl(rows, widths=None, header=True):
        t = d.add_table(rows=0, cols=len(rows[0])); t.style = "Table Grid"; t.autofit = False
        for i, row in enumerate(rows):
            cells = t.add_row().cells
            for j, v in enumerate(row):
                cells[j].text = "" if v is None else str(v)
                for p in cells[j].paragraphs:
                    for r in p.runs:
                        r.font.size = Pt(8.5); r.font.name = F
                        if header and i == 0: r.font.bold = True; r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                if header and i == 0: _shade(cells[j], NAVY)
        if widths:
            for j, w in enumerate(widths): t.columns[j].width = Cm(w)
            for row in t.rows:
                for j, w in enumerate(widths): row.cells[j].width = Cm(w)
        d.add_paragraph()
        return t
    v = lambda c, p="Offer": N(I.get(c, p)[0])
    hi, lo = v("price_band_high"), v("price_band_low")
    from collections import defaultdict
    M = defaultdict(lambda: N(None), {m["metric"]: N(m["result"]) for m in R["metrics"]})
    PF = R["profile"]; PL = R.get("period_labels", {}); lab = lambda p: PL.get(p, p)
    Bv = lambda f, p: N(B.v(f, p))
    def rpg(fid, per):
        r = B.rec(fid, per)
        return f"RHP p.{r.printed_page}" if r is not None and r.printed_page else "RHP"
    t = d.add_heading("Investment Committee Note – DRAFT", 0)
    for r in t.runs: r.font.name = F; r.font.size = Pt(18)
    tbl([["Date", PF.get("note_date_text") or ""], ["To", "Investment Committee"], ["From", "Treasury Front Office – DCM (prepared with IPO Copilot)"],
         ["Subject", f"Approval for investment in IPO of {PF['issuer']}"]], [4, 13], header=False)
    para("Labels: [FACT] extracted with source · [CALC] deterministic calculation · [NARRATIVE] AI-drafted, to be edited · [REVIEWER] reviewer judgement. "
         "This draft supports, and does not make, the investment decision.").runs[0].font.size = Pt(8)
    h("Executive summary")
    gmp, pg = R["inputs_view"]["gmp"]
    rows = [["Particular", "Detail", "Source"],
            ["Issuer", PF["issuer"] + (f" (NSE: {PF['symbol']})" if PF.get("symbol") else ""), "RHP cover"],
            ["CIN", PF.get("cin") or "—", "RHP cover"],
            ["Incorporated", (S.get("incorporation") or {}).get("date", "—"), f"RHP {(S.get('incorporation') or {}).get('page', '')}"],
            ["Promoters", (PF.get("promoters") or "—").title().replace(" And ", ", "), "RHP cover"],
            ["Issue", f"{PF.get('offer_type') or 'Offer'}: offer for sale of {v('ofs_shares'):,} shares; employee reservation {v('emp_reservation'):,} shares at ₹{v('emp_discount'):.0f} discount", "NSE / RHP"],
            ["Price band / lot", f"₹{lo:.0f} – ₹{hi:.0f} per share; lot {v('lot_size')} shares", "NSE issue information p.2; price-band ad"],
            ["Offer size", f"₹{M['Offer size at upper band']:,.2f} cr at upper band (₹{M['Offer size at lower band']:,.2f} cr at lower)", "[CALC] matches price-band ad"],
            ["Market cap", f"₹{M['Market cap at upper band']:,.2f} cr at upper band", "[CALC] matches price-band ad"],
            ["EPS & P/E", f"Diluted EPS {lab('FY26')} ₹{Bv('eps_diluted', 'FY26'):.2f}; P/E {M['P/E at upper band']:.2f}x / {M['P/E at lower band']:.2f}x", f"{rpg('eps_diluted', 'FY26')}; [CALC]"],
            ["Issue period", f"{PF.get('issue_open') or '—'} – {PF.get('issue_close') or '—'}" + (f" (anchor {PF['anchor_date']})" if PF.get("anchor_date") else ""), "NSE"],
            ["Lead managers / registrar", f"{PF.get('brlms') or '—'} / {PF.get('registrar') or '—'}", "NSE"],
            ["Listing", PF.get("listing") or "—", "RHP cover"],
            ["Compliance status", R["conclusion"], "[CALC] Policy engine"]]
    tbl(rows, [4, 10, 4])
    h("Objects of the issue")
    para(S.get("objects", {}).get("text", ""), "FACT", f"RHP {S.get('objects', {}).get('page', '')}")
    h("Business overview")
    para(S.get("overview", {}).get("text", ""), "FACT", f"RHP {S.get('overview', {}).get('page', '')}")
    if narrative and narrative.get("business"):
        para(narrative["business"], "NARRATIVE")
    h("Competitive strengths")
    for x in S.get("strengths", []):
        para(x["text"], "FACT", f"RHP {x['page']}")
    h("Key business strategies")
    for x in S.get("strategies", []):
        para(x["text"], "FACT", f"RHP {x['page']}")
    h("Board of directors")
    tbl([["Name", "Designation"]] + [[b["name"], b["designation"]] for b in S.get("board", {}).get("items", [])], [7, 10])
    para(f"Source: RHP {S.get('board', {}).get('page', '')}. Addresses and other personal details are deliberately omitted.", "FACT")
    h("Key financials (₹ crore)")
    P4 = ["Q1 FY27 (3M to 30-Jun-26)", "FY26", "FY25", "FY24"]
    def cr(fid, p): x = B.v(fid, p); return f"{x / 10:,.2f}" if x is not None else "—"
    ocf = (S.get("ocf") or {}).get("values") or [None] * 4
    calc = {(c["metric"], c["period"]): c["result"] for c in R["calcs"]}
    def pc(m, p): x = calc.get((m, p)); return f"{x:.2f}%" if x is not None else "—"
    kpi = S.get("kpi", {})
    rows = [["Particulars"] + [lab(p) for p in P4],
            ["Equity share capital"] + [cr("share_capital", p) for p in P4],
            ["Total equity"] + [cr("total_equity", p) for p in P4],
            ["Revenue from operations"] + [cr("revenue", p) for p in P4],
            ["EBITDA [CALC]"] + [f"{calc.get(('EBITDA', p)) / 10:,.2f}" if calc.get(("EBITDA", p)) is not None else "—" for p in P4],
            ["EBITDA margin [CALC]"] + [pc("EBITDA margin", p) for p in P4],
            ["PAT"] + [cr("pat", p) for p in P4],
            ["PAT margin (on total income) [CALC]"] + [pc("PAT margin (on total income – RHP definition)", p) for p in P4],
            ["ROCE % (RHP KPI)"] + [f"{x:.2f}%" if x is not None else "—" for x in (kpi.get("ROCE %") or [None] * 4)],
            ["RoNW % [CALC]"] + [pc("RoNW", p) for p in P4],
            ["Debt to equity (x) [CALC]"] + [f"{calc.get(('Debt to equity', p)):.2f}" if calc.get(("Debt to equity", p)) is not None else "—" for p in P4],
            ["Net cash from operations"] + [f"{x / 10:,.2f}" if x is not None else "—" for x in ocf]]
    tbl(rows, [6, 2.7, 2.7, 2.7, 2.7])
    basis = B.v("basis_of_prep", "All")
    para(f"Interim period ({lab(P4[0])}) not annualised." + (f" {basis} – growth across the change is not like-for-like." if basis else ""), "FACT", rpg("revenue", "FY26"))
    h("Valuation and peer comparison")
    para(f"P/E at upper band {M['P/E at upper band']:.2f}x vs peer median {M['Peer median P/E']:.2f}x ({M['Premium / (discount) to peer median']:+.2f}%) and "
         f"industry average {Bv('ind_pe_avg@disc', 'As on RHP date'):.2f}x ({M['Premium / (discount) to peer average']:+.2f}%). EV/EBITDA {M['EV / EBITDA at upper band']:.2f}x; "
         f"price to book {M['Price to book at upper band']:.2f}x; market cap to sales {M['Market cap to sales at upper band']:.2f}x.", "CALC")
    peers = [r for r in B.startswith("peer_pe|")]
    tbl([["Company", "P/E (x)"]] + [[f"{PF['issuer']} (upper band)", f"{M['P/E at upper band']:.2f}"]] + [[PEER_NAMES.get(r.field_id.split("|")[1], r.field_id.split("|")[1]) if R.get("known_pack") else r.field_id.split("|")[1], f"{N(r.value):.2f}"] for r in peers],
        [9, 3])
    para("Peer set and P/E as disclosed in the RHP ‘Basis for Offer Price’ section.", "FACT", f"RHP p.{peers[0].printed_page}" if peers else "RHP")
    h("Anchor assessment")
    a = NN(R["anchor"])
    if not R["anchor"].get("investors"):
        para("No anchor allocation filing supplied.", "FACT")
    else:
      para(f"{a['investors']} anchor investors were allotted {a['total_shares']:,} shares at ₹{v('anchor_price'):,.0f} (₹{a['total_value_cr']:,.2f} cr). Mutual funds took "
         f"{a['mf_pct']:.2f}% through {a['mf_schemes']} schemes; domestic institutions (MF + insurers) {a['domestic_institutional_pct']:.2f}%. "
         f"Top-5 investors hold {a['top5_pct']:.2f}% and top-10 {a['top10_pct']:.2f}% of the anchor book. {a['value_check']}.", "CALC",
         "Anchor letter" + (f" dated {PF['anchor_date']}" if PF.get("anchor_date") else ""))
      tbl([["Category", "Investors", "Shares", "Share of book"]] + [[k, x["investors"], f"{x['shares']:,}", f"{N(x['pct']):.2f}%"] for k, x in a["by_category"].items()], [6, 3, 4, 4])
    h("Limits and current exposure (₹ crore)")
    tbl([["Limit", "Cap", "Existing", "Application", "Post", "Headroom", "Status"]] +
        [[l["limit"], f"{N(l['cap_cr']):,.2f}", f"{N(l['existing_cr'] or 0):,.2f}", f"{N(l['proposed_cr']):,.2f}", f"{N(l['post_cr']):,.2f}", f"{N(l['headroom_cr']):,.2f}", l["status"]] for l in R["limits"]],
        [5.2, 2, 2, 2.2, 2, 2, 2.2])
    ce, pce = R["inputs_view"]["existing_cme_cr"]
    para(f"Existing capital-market exposure used: ₹{N(ce):,.2f} cr ({pce['source']}). Bank net worth and capital figures are bank-internal inputs to be confirmed by the reviewer.", "FACT")
    h("Proposal and allotment scenarios")
    para(f"Application ₹{N(R['inputs_view']['application_cr'][0]):,.2f} cr = {N(R['app_shares']):,} shares at ₹{hi:.0f} (multiple of {v('lot_size')}); maximum QIB bid "
         f"{v('max_qib_bid_shares'):,} shares. Stop-loss: ₹{N(R['stop_loss_price']):.2f} below which the position is reviewed.", "CALC")
    yn = lambda x: "—" if x is None else ("Yes" if x else "No")
    tbl([["Oversubscription", "Allotment (₹ cr)", "Shares", "% post-issue", "Holding test", "Concentration test"]] +
        [[f"{s_['oversubscription_x']}x", f"{N(s_['allotment_cr']):,.2f}", f"{N(s_['allotment_shares']):,}", f"{N(s_['holding_pct']):.2f}%", yn(s_["holding_ok"]),
          yn(s_["concentration_ok"])] for s_ in R["scenarios"]], [3, 3, 3, 3, 3, 3])
    if gmp is not None:
        para(f"Grey market premium ₹{gmp} per share is an unofficial indicator ({pg['source']}); not relied on for any test.", "FACT", pg["source"])
    h("Investment Policy compliance")
    tbl([["ID", "Rule", "Actual", "Status", "Clause"]] + [[p["id"], p["rule"], p["actual"], p["status"], p["clause"]] for p in R["policy"]], [1.2, 4.5, 7.5, 2.2, 2.8])
    para(R["conclusion"], "CALC")
    h("Key risks and observations")
    for e in exceptions:
        if e["type"] == "Risk observation":
            para(f"{e['field']}: {e['detail']}", "FACT", e["source"])
    if narrative and narrative.get("risks"):
        para(narrative["risks"], "NARRATIVE")
    h("Open exceptions for the reviewer")
    op = [e for e in exceptions if e["status"] == "Open" and e["severity"] in ("High", "Medium")]
    tbl([["ID", "Type", "Item", "Action"]] + [[e["id"], e["type"], e["field"], e["action"]] for e in op], [1.5, 4, 6, 6])
    h("Recommendation")
    p = para("Recommendation, amount and rationale to be entered by the reviewer. The system does not recommend investing or not investing.", "REVIEWER")
    tbl([["Recommended by", "Checked by (TMO / Market Risk)", "Approved by"], ["", "", ""]], [6, 6, 6])
    d.save(path)


def write_csv_jsonl(outdir, pack, exceptions, name="IPO"):
    with open(f"{outdir}/Exception_Report_{name}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(exceptions[0].keys())); w.writeheader(); w.writerows(exceptions)
    with open(f"{outdir}/Audit_Trail_{name}.jsonl", "w", encoding="utf-8") as f:
        for a in pack["reg"].audit:
            f.write(json.dumps(asdict(a), ensure_ascii=False, default=str) + "\n")
