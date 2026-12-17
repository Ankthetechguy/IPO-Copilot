"""Score a run against the hand-verified gold set: python -m bench.bench <outdir>"""
import json, sys
P = ["Q1 FY27 (3M to 30-Jun-26)", "FY26", "FY25", "FY24"]

def score(outdir):
    recs = json.load(open(f"{outdir}/field_records.json", encoding="utf-8"))
    idx = {(r["field_id"], r["period"]): r for r in recs}
    g = json.load(open("bench/gold.json", encoding="utf-8"))
    rows = []
    for fid, s in g["series"].items():
        for p, gv in zip(P, s["v"]):
            r = idx.get((fid, p))
            rows.append((fid, p, gv, r and r["value"], s["page"], r and r["printed_page"]))
    for fid, s in g["single"].items():
        r = idx.get((fid, s["period"]))
        rows.append((fid, s["period"], s["v"], r and r["value"], s["page"], r and r["printed_page"]))
    ok = lambda a, b: (a == b) if isinstance(a, str) else (b is not None and abs(float(a) - float(b)) < 1e-6)
    val_ok = sum(ok(gv, v) for _, _, gv, v, _, _ in rows)
    cited = [(gp, rp) for *_, gp, rp in rows if gp is not None]
    cite_ok = sum(gp == rp for gp, rp in cited)
    miss = [(f, any(r["field_id"] == f and r["status"].startswith("Missing") and r["value"] is None for r in recs)) for f in g["must_be_missing"]]
    with_source = sum(1 for r in recs if r["value"] is not None and r["pdf_page"])
    res = {"gold_values": len(rows), "values_correct": val_ok, "value_accuracy_pct": round(100 * val_ok / len(rows), 2),
           "citations_checked": len(cited), "citations_correct": cite_ok, "citation_accuracy_pct": round(100 * cite_ok / len(cited), 2),
           "placeholders_not_fabricated": f"{sum(m for _, m in miss)}/{len(miss)}",
           "extracted_values_with_source_page_pct": round(100 * with_source / sum(1 for r in recs if r["value"] is not None), 2),
           "errors": [dict(field=f, period=p, gold=gv, got=v) for f, p, gv, v, _, _ in rows if not ok(gv, v)]}
    return res

if __name__ == "__main__":
    print(json.dumps(score(sys.argv[1]), indent=1))
