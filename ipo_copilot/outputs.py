"""Generate IPO Working (.xlsx), IC note draft (.docx), exception report (.csv) and audit log (.jsonl)."""
import csv, json
from dataclasses import asdict
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from docx import Document as Docx
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH

P = ["Q1 FY27 (3M to 30-Jun-26)", "FY26", "FY25", "FY24"]
F = "Arial"
HDR = PatternFill("solid", fgColor="14213D")
BLUE, BLACK, GREEN = Font(name=F, color="0000FF", size=10), Font(name=F, size=10), Font(name=F, color="008000", size=10)
STATUS_FILL = {"Pass": "D9F2E6", "Match": "D9F2E6", "Validated": "D9F2E6", "Fail": "F8D7DA", "Mismatch": "F8D7DA",
               "Manual review": "FFF3CD", "Critical": "F8D7DA", "High": "F8D7DA", "Medium": "FFF3CD", "Low": "E8EEF7"}

def _hdr(ws, row, cols):
    for i, c in enumerate(cols, 1):
        cell = ws.cell(row=row, column=i, value=c)
        cell.font = Font(name=F, bold=True, color="FFFFFF", size=10)
        cell.fill = HDR
        cell.alignment = Alignment(wrap_text=True, vertical="center")

def _table(ws, cols, rows, widths=None, status_col=None):
    _hdr(ws, 1, cols)
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            cell = ws.cell(row=r, column=c, value=v)
            cell.font = BLACK
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        if status_col is not None:
            val = str(row[status_col])
            for k, col in STATUS_FILL.items():
                if val.startswith(k):
                    ws.cell(row=r, column=status_col + 1).fill = PatternFill("solid", fgColor=col)
                    break
    for i, w in enumerate(widths or [18] * len(cols), 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"

def write_xlsx(path, reg, E, B, checks, calcs, policy, conclusion, exceptions):
    wb = Workbook()
    # --- Summary
    ws = wb.active; ws.title = "Summary"
    v = lambda f, p="As on RHP date": B.v(f, p)
    rows = [("Issuer", v("issuer_name"), "RHP cover"), ("CIN", v("cin"), "RHP cover"),
            ("Promoters", v("promoters"), "RHP cover"), ("Offer type", v("offer_type"), "RHP p.106"),
            ("Offer for Sale (shares)", v("ofs_shares"), "RHP p.106"), ("Shares pre / post offer", v("pre_shares"), "RHP p.106"),
            ("Price band", "[●] – not yet supplied", "Missing – critical"), ("Listing", v("listing"), "RHP cover"),
            ("Policy conclusion", conclusion, "Policy engine"),
            ("Open exceptions", len(exceptions), "Exceptions sheet"),
            ("Legend", "Blue = extracted from source · Black = formula · Green = link to another sheet", "")]
    ws["A1"] = "IPO Working – Tonbo Imaging India Limited (PROTOTYPE OUTPUT – for review, not an investment decision)"
    ws["A1"].font = Font(name=F, bold=True, size=13)
    _hdr(ws, 3, ["Item", "Value", "Source"])
    for r, row in enumerate(rows, 4):
        for c, val in enumerate(row, 1):
            ws.cell(row=r, column=c, value=val).font = BLUE if c == 2 and r < 12 else BLACK
            ws.cell(row=r, column=c).alignment = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 26, 70, 22

    # --- Financials (inputs, blue) with page citations
    fin = wb.create_sheet("Financials")
    fin["A1"] = "Restated financials (₹ million; EPS in ₹) – extracted values in blue, each row cites its RHP page"
    fin["A1"].font = Font(name=F, bold=True, size=11)
    _hdr(fin, 2, ["Line item"] + P + ["Source (RHP printed page)"])
    order = ["revenue", "other_income", "total_income", "cost_materials", "inv_change", "employee_exp", "finance_costs", "da",
             "other_exp", "total_expenses", "pbt_pre_exc", "exceptional", "pbt", "pat", "eps_basic", "eps_diluted",
             "share_capital", "total_equity", "lt_borrow", "st_borrow", "cash", "other_bank", "inventories", "receivables",
             "tnca", "tca", "total_assets", "tcl", "total_liab", "total_eq_liab"]
    rowof = {}
    for i, fid in enumerate(order, 3):
        rec = B.rec(fid, "FY26") or next((B.rec(fid, p) for p in P if B.rec(fid, p)), None)
        fin.cell(row=i, column=1, value=rec.field if rec else fid).font = BLACK
        for j, p in enumerate(P, 2):
            c = fin.cell(row=i, column=j, value=B.v(fid, p)); c.font = BLUE
            c.number_format = '#,##0.00;(#,##0.00);"-"'
        fin.cell(row=i, column=6, value=f"p.{rec.printed_page} – {rec.section}" if rec else "NOT EXTRACTED – see Exceptions").font = BLACK
        rowof[fid] = i
    fin.column_dimensions["A"].width = 40
    for col in "BCDE": fin.column_dimensions[col].width = 16
    fin.column_dimensions["F"].width = 52
    fin.freeze_panes = "B3"

    # --- Analysis: live Excel formulas over the Financials sheet
    an = wb.create_sheet("Analysis")
    an["A1"] = "Financial analysis – live formulas over ‘Financials’ (recomputes if a reviewer corrects an input)"
    an["A1"].font = Font(name=F, bold=True, size=11)
    _hdr(an, 2, ["Metric"] + P + ["Formula (row logic)"])
    R = lambda fid, col: f"Financials!{col}{rowof[fid]}"
    metrics = [
        ("EBITDA (₹ mn)", lambda c: f"={R('pbt_pre_exc',c)}-{R('other_income',c)}+{R('finance_costs',c)}+{R('da',c)}", '#,##0.00;(#,##0.00)', "PBT pre-exceptional − other income + finance cost + D&A"),
        ("EBITDA margin", lambda c: f"=IFERROR(({R('pbt_pre_exc',c)}-{R('other_income',c)}+{R('finance_costs',c)}+{R('da',c)})/{R('revenue',c)},\"n/a\")", '0.00%', "EBITDA ÷ revenue"),
        ("PAT margin (on total income, RHP basis)", lambda c: f"=IFERROR({R('pat',c)}/{R('total_income',c)},\"n/a\")", '0.00%', "PAT ÷ total income"),
        ("PAT margin (on revenue)", lambda c: f"=IFERROR({R('pat',c)}/{R('revenue',c)},\"n/a\")", '0.00%', "PAT ÷ revenue"),
        ("Total debt (₹ mn)", lambda c: f"={R('lt_borrow',c)}+{R('st_borrow',c)}", '#,##0.00;(#,##0.00)', "LT + ST borrowings"),
        ("Debt to equity (x)", lambda c: f"=IFERROR(({R('lt_borrow',c)}+{R('st_borrow',c)})/{R('total_equity',c)},\"n/a\")", '0.00"x"', "Total debt ÷ total equity"),
        ("Net debt (₹ mn)", lambda c: f"={R('lt_borrow',c)}+{R('st_borrow',c)}-{R('cash',c)}-{R('other_bank',c)}", '#,##0.00;(#,##0.00)', "Debt − cash − other bank balances"),
        ("Current ratio (x)", lambda c: f"=IFERROR({R('tca',c)}/{R('tcl',c)},\"n/a\")", '0.00"x"', "Total current assets ÷ total current liabilities"),
    ]
    for i, (name, fn, fmt, logic) in enumerate(metrics, 3):
        an.cell(row=i, column=1, value=name).font = BLACK
        for j, col in enumerate("BCDE", 2):
            c = an.cell(row=i, column=j, value=fn(col)); c.font = BLACK; c.number_format = fmt
        an.cell(row=i, column=6, value=logic).font = BLACK
    # RoNW on average net worth (needs prior period) and growth
    r = 3 + len(metrics)
    an.cell(row=r, column=1, value="RoNW (on average net worth)").font = BLACK
    for col, prev in [("B", "C"), ("C", "D"), ("D", "E")]:
        c = an[f"{col}{r}"]; c.value = f"=IFERROR({R('pat',col)}/AVERAGE({R('total_equity',col)},{R('total_equity',prev)}),\"n/a\")"
        c.number_format = '0.00%'; c.font = BLACK
    an[f"E{r}"] = "needs FY23"; an[f"E{r}"].font = BLACK
    an.cell(row=r, column=6, value="PAT ÷ average(net worth current, previous); Q1 not annualised").font = BLACK
    r += 1
    an.cell(row=r, column=1, value="Revenue growth vs prior year").font = BLACK
    for col, prev in [("C", "D"), ("D", "E")]:
        c = an[f"{col}{r}"]; c.value = f"=IFERROR({R('revenue',col)}/{R('revenue',prev)}-1,\"n/a\")"; c.number_format = '0.00%'
    an.cell(row=r, column=6, value="⚠ FY25/FY24 standalone vs FY26 consolidated – see Exceptions").font = BLACK
    an.column_dimensions["A"].width = 38
    for col in "BCDE": an.column_dimensions[col].width = 16
    an.column_dimensions["F"].width = 62

    # --- Calculation lineage (engine output)
    cl = wb.create_sheet("Calc_Lineage")
    _table(cl, ["Metric", "Period", "Formula", "Inputs (field[period]=value, page)", "Result (unrounded)", "Unit", "Disclosed in RHP", "Check vs disclosed", "Status", "Note"],
           [[c["metric"], c["period"], c["formula"], c["inputs"], c["result"], c["unit"], c["disclosed"], c["check_vs_disclosed"], c["status"], c["note"]] for c in calcs],
           [30, 16, 40, 60, 18, 10, 14, 14, 24, 40], status_col=7)
    # --- Policy
    po = wb.create_sheet("Policy_Checks")
    _table(po, ["ID", "Rule", "Policy clause", "Threshold", "Actual", "Status", "Reviewer note"],
           [[x["id"], x["rule"], x["clause"], x["threshold"], x["actual"], x["status"], x["reviewer_note"]] for x in policy],
           [6, 34, 22, 26, 34, 16, 60], status_col=5)
    po.cell(row=len(policy) + 3, column=1, value=conclusion).font = Font(name=F, bold=True, color="B45309")
    # --- Exceptions
    ex = wb.create_sheet("Exceptions")
    _table(ex, ["ID", "Type", "Severity", "Field", "Detail", "Source", "Suggested action", "Status", "Reviewer", "Resolution", "Resolved at"],
           [[e[k] for k in ["id", "type", "severity", "field", "detail", "sources", "suggested_action", "status", "reviewer", "resolution", "resolved_at"]] for e in exceptions],
           [8, 22, 10, 24, 60, 22, 36, 10, 12, 30, 16], status_col=2)
    # --- Extracted fields
    fx = wb.create_sheet("Extracted_Fields")
    _table(fx, ["Field ID", "Field", "Category", "Period", "Value", "Unit", "Source file", "Printed page", "PDF page", "Section", "Source excerpt", "Confidence", "Status", "Notes"],
           [[r.field_id, r.field, r.category, r.period, r.value, r.unit, r.source_file, r.printed_page or ("cover" if r.pdf_page else "—"), r.pdf_page,
             r.section, r.excerpt, r.confidence, r.status, r.notes] for r in E.records],
           [22, 34, 20, 22, 16, 10, 16, 10, 9, 32, 70, 10, 16, 30], status_col=12)
    # --- Validation checks
    vc = wb.create_sheet("Validation_Checks")
    _table(vc, ["Check", "Period", "Computed", "Reported", "Difference", "Result"],
           [[c["check"], c["period"], c["computed"], c["reported"], c["diff"], c["result"]] for c in checks], [52, 24, 16, 16, 12, 10], status_col=5)
    # --- Sources & audit
    so = wb.create_sheet("Sources")
    rows = []
    for d_id, d in reg.docs.items():
        if d.get("missing"):
            rows.append([d_id, "—", d["doc_type"], "—", "—", "—", "NOT SUPPLIED", "—", d["why"]])
        else:
            m = d["meta"]; rows.append([m.doc_id, m.file_name, m.doc_type, m.version_date, m.source_owner, m.confidentiality, m.sha256, m.pages, m.ingested_at])
    _table(so, ["Doc ID", "File", "Type", "Version / date", "Source owner", "Confidentiality", "SHA-256", "Pages", "Ingested at (UTC) / reason"], rows,
           [10, 22, 28, 14, 24, 14, 66, 8, 40])
    au = wb.create_sheet("Audit_Log")
    _table(au, ["Timestamp (UTC)", "Actor", "Action", "Object", "Before", "After", "Reason / reference", "Version"],
           [[a.ts, a.actor, a.action, a.object_id, str(a.before) if a.before is not None else "", str(a.after) if a.after is not None else "", a.reason, a.version] for a in reg.audit],
           [22, 14, 18, 34, 14, 30, 50, 8])
    wb.save(path)


def write_csv_json(outdir, E, exceptions, reg):
    with open(f"{outdir}/exception_report.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(exceptions[0].keys())); w.writeheader(); w.writerows(exceptions)
    with open(f"{outdir}/audit_log.jsonl", "w", encoding="utf-8") as f:
        for a in reg.audit: f.write(json.dumps(asdict(a), ensure_ascii=False, default=str) + "\n")
    with open(f"{outdir}/field_records.json", "w", encoding="utf-8") as f:
        json.dump([asdict(r) for r in E.records], f, ensure_ascii=False, indent=1, default=str)


def write_docx(path, B, calcs, policy, conclusion, exceptions):
    d = Docx()
    st = d.styles["Normal"]; st.font.name = F; st.font.size = Pt(10.5)
    for s in d.sections: s.left_margin = s.right_margin = Cm(2)
    C = {(c["metric"], c["period"]): c for c in calcs}
    def h(t, lvl=1):
        p = d.add_heading(t, lvl)
        for r in p.runs: r.font.name = F; r.font.color.rgb = RGBColor(0x14, 0x21, 0x3D)
    def para(parts):
        p = d.add_paragraph()
        for text, kind in parts:
            r = p.add_run(text)
            if kind == "tag": r.font.size = Pt(8); r.font.bold = True; r.font.color.rgb = RGBColor(0xB4, 0x53, 0x09)
            if kind == "cite": r.font.size = Pt(8.5); r.font.color.rgb = RGBColor(0x4A, 0x55, 0x68)
        return p
    def table(cols, rows):
        t = d.add_table(rows=1, cols=len(cols)); t.style = "Light Grid Accent 1"
        for i, c in enumerate(cols): t.rows[0].cells[i].text = c
        for row in rows:
            cells = t.add_row().cells
            for i, v in enumerate(row): cells[i].text = "" if v is None else str(v)
        for row in t.rows:
            for c in row.cells:
                for p in c.paragraphs:
                    for r in p.runs: r.font.size = Pt(9); r.font.name = F
    v = lambda f, p="As on RHP date": B.v(f, p)
    pg = lambda f, p="As on RHP date": B.rec(f, p).printed_page if B.rec(f, p) else None
    def N(x, spec=",", suffix=""):
        return "[not extracted]" if x is None else (format(x, spec) + suffix)
    t = d.add_heading("Investment Committee Note – DRAFT", 0)
    para([("Tonbo Imaging India Limited · Initial Public Offering (Offer for Sale) · Prototype output generated by IPO Copilot for reviewer validation. "
           "This draft does not make or recommend an investment decision.", "")])
    para([("Labels: ", ""), ("[FACT]", "tag"), (" extracted with citation · ", ""), ("[CALC]", "tag"), (" deterministic calculation · ", ""),
          ("[NARRATIVE]", "tag"), (" AI-drafted text for reviewer edit · ", ""), ("[PENDING]", "tag"), (" input not supplied", "")])
    h("1. Executive summary")
    para([("[CALC] ", "tag"), (f"Policy status: {conclusion}", "")])
    para([("[NARRATIVE] ", "tag"), ("[Reviewer to complete after open exceptions are resolved. In production this paragraph is drafted by the LLM "
          "strictly from the cited facts and calculations below.]", "")])
    h("2. Issuer profile")
    para([("[FACT] ", "tag"), (f"{v('issuer_name')} (CIN {v('cin')}). Promoters: {str(v('promoters') or '[not extracted]').title()}. ", ""), ("(RHP cover page)", "cite")])
    h("3. Issue details")
    para([("[FACT] ", "tag"), (f"{v('offer_type')}: {N(v('ofs_shares'))} equity shares of face value ₹{N(v('face_value'), '.0f')}, including an employee "
          f"reservation of up to {N(v('emp_reservation'))} shares. Shares outstanding before and after the offer: {N(v('post_shares'))}. "
          f"Listing on {v('listing')}. ", ""), (f"(RHP p.{pg('ofs_shares')})", "cite")])
    para([("[PENDING] ", "tag"), ("Price band, offer size in ₹ and lot size: shown as [●] in the RHP; awaiting the dated price-band advertisement snapshot.", "")])
    h("4. Financial analysis")
    rows = []
    for name, fid, unit in [("Revenue from operations", "revenue", "₹ mn"), ("Total income", "total_income", "₹ mn"), ("PAT", "pat", "₹ mn"),
                            ("Total equity", "total_equity", "₹ mn"), ("Diluted EPS", "eps_diluted", "₹")]:
        rows.append([f"[FACT] {name} ({unit})"] + [N(v(fid, p), ",.2f") for p in P] + [f"p.{pg(fid, 'FY26')}"])
    for name, unit in [("EBITDA", "₹ mn"), ("EBITDA margin", "%"), ("Debt to equity", "x"), ("Net debt", "₹ mn")]:
        rows.append([f"[CALC] {name} ({unit})"] + [("—" if C[(name, p)]["result"] is None else f"{C[(name, p)]['result']:,.2f}") for p in P] + ["engine"])
    rows.append(["[CALC] RoNW (%)"] + [("—" if (("RoNW", p) not in C or C[("RoNW", p)]["result"] is None) else f"{C[('RoNW', p)]['result']:,.2f}") for p in P] + ["engine"])
    table(["Metric"] + ["Q1 FY27 (3M)", "FY26", "FY25", "FY24"] + ["Source"], rows)
    para([("Comparability: ", ""), ("FY26 and Q1 FY27 are consolidated; FY25 and FY24 are standalone. Q1 FY27 figures are not annualised.", "cite")])
    h("5. Valuation")
    be = C[("Break-even price for ₹2,000 crore market cap", "Offer")]["result"]
    pe = C[("Implied P/E at break-even price (FY26 diluted EPS)", "Offer")]["result"]
    para([("[FACT] ", "tag"), (f"Industry P/E (peer set, close 7-Oct-26): average {N(v('ind_pe_avg@disc'), '.2f', 'x')}, lowest {N(v('ind_pe_low@disc'), '.2f', 'x')}. ", ""),
          (f"(RHP p.{pg('ind_pe_avg@disc')})", "cite")])
    para([("[CALC] ", "tag"), (f"Price per share needed for a ₹2,000 crore market cap: ₹{N(be, ',.2f')}, implying {N(pe, '.1f', 'x')} FY26 diluted EPS. ", "")])
    para([("[PENDING] ", "tag"), ("Issue P/E, market cap and price-to-book at the price band.", "")])
    h("6. Anchor assessment")
    para([("[PENDING] ", "tag"), ("Anchor allocation file not supplied: anchor list, concentration and quality to be assessed on upload.", "")])
    h("7. Key risks and observations")
    for e in exceptions:
        if e["type"] in ("Risk observation", "Non-comparable periods"):
            para([("[FACT] ", "tag"), (e["detail"] + " ", ""), (f"({e['sources']})", "cite")])
    para([("[NARRATIVE] ", "tag"), ("[Strengths and risk summary drafted by the LLM from the RHP ‘Risk Factors’ and ‘Our Business’ sections, each statement cited.]", "")])
    h("8. Compliance status")
    table(["ID", "Rule", "Threshold", "Actual", "Status"], [[x["id"], x["rule"], x["threshold"], x["actual"], x["status"]] for x in policy])
    h("9. Recommendation (reviewer only)")
    para([("Recommendation: ______________________   Reviewer: ______________   Date: __________", "")])
    para([("The system does not populate this section.", "cite")])
    d.save(path)
