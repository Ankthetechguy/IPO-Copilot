"""Evaluation of the full round-3 pack: python -m bench.bench_pack  -> prints JSON and writes out/evaluation.json"""
import json, time, os
from ipo_copilot.pack import load_pack
from ipo_copilot.engine import run_engine
from ipo_copilot.reconcile import reconcile
from ipo_copilot.exceptions2 import build_exceptions

P4 = ["Q1 FY27 (3M to 30-Jun-26)", "FY26", "FY25", "FY24"]


def ok(a, b, tol=0.005):
    if isinstance(a, str): return str(b) == a
    try: return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError): return False


def run():
    t0 = time.time(); P = load_pack(log=lambda *a: None); t1 = time.time()
    R = run_engine(P, {"version": 1, "overrides": {}, "resolutions": {}, "approvals": {}, "comments": [], "history": [], "bank_inputs": {}, "policy_version_confirmed": False})
    recon = reconcile(P, R); ex = build_exceptions(P, R, recon); t2 = time.time()
    # 1. RHP gold (unchanged hand-verified set from round 2)
    recs = P["extras"]["rhp_extractor"].records
    idx = {(r.field_id, r.period): r for r in recs}
    g = json.load(open("bench/gold.json", encoding="utf-8")); rows = []
    for fid, s in g["series"].items():
        for p, gv in zip(P4, s["v"]):
            r = idx.get((fid, p)); rows.append((fid, p, gv, r and r.value, s["page"], r and r.printed_page))
    for fid, s in g["single"].items():
        r = idx.get((fid, s["period"])); rows.append((fid, s["period"], s["v"], r and r.value, s["page"], r and r.printed_page))
    rhp_val = sum(ok(gv, v, 1e-6) for _, _, gv, v, _, _ in rows); cited = [(gp, rp) for *_, gp, rp in rows if gp is not None]
    # 2. other sources
    gp = json.load(open("bench/gold_pack.json", encoding="utf-8"))
    fi = {(f.doc_id, f.concept, f.period): f for f in P["facts"]}
    per_doc, errs = {}, []
    for doc, c, per, gv in gp["facts"]:
        f = fi.get((doc, c, per)); good = f is not None and ok(gv, f.value)
        d = per_doc.setdefault(doc, [0, 0]); d[0] += good; d[1] += 1
        if not good: errs.append({"doc": doc, "concept": c, "gold": gv, "got": f and f.value})
    # 3. conflicts
    got = {(c["concept"], c["period"]) for c in P["conflicts"]}; exp = {tuple(x) for x in gp["conflicts"]}
    # 4. reconciliation
    found = {r["item"] for r in recon if r["classification"] != "Match"}
    calcs = R["calcs"] + R["metrics"]
    res = {
        "rhp": {"gold_values": len(rows), "correct": rhp_val, "citations": len(cited), "citations_correct": sum(a == b for a, b in cited)},
        "other_sources": {"gold_values": len(gp["facts"]), "correct": sum(v[0] for v in per_doc.values()),
                          "by_document": {k: f"{v[0]}/{v[1]}" for k, v in per_doc.items()}, "errors": errs},
        "facts_with_page_reference_pct": round(100 * sum(1 for f in P["facts"] if f.page) / len(P["facts"]), 1),
        "conflicts": {"expected": len(exp), "detected": len(got & exp), "missed": sorted(map(list, exp - got)), "unexpected": sorted(map(list, got - exp))},
        "sample_note_issues": {"expected": len(gp["sample_issues"]), "found": len(found & set(gp["sample_issues"])), "missed": sorted(set(gp["sample_issues"]) - found)},
        "calculations": {"total": len(calcs), "checked_vs_official": sum(c["check_vs_disclosed"] in ("Match", "Mismatch") for c in calcs),
                         "match": sum(c["check_vs_disclosed"] == "Match" for c in calcs), "mismatch": sum(c["check_vs_disclosed"] == "Mismatch" for c in calcs)},
        "policy": {"rules": len(R["policy"]), "clause_grounded": sum(1 for p in R["policy"] if p.get("grounded")),
                   "status": {s: sum(p["status"] == s for p in R["policy"]) for s in sorted({p["status"] for p in R["policy"]})}},
        "anchor_rows_amount_check": R["anchor"]["value_check"],
        "exceptions": {"total": len(ex), "by_type": {t: sum(e["type"] == t for e in ex) for t in sorted({e["type"] for e in ex})}},
        "latency_s": {"ingest_extract_warm": round(t1 - t0, 2), "engine_reconcile_exceptions": round(t2 - t1, 2)},
    }
    return res


if __name__ == "__main__":
    r = run(); os.makedirs("out", exist_ok=True)
    json.dump(r, open("out/evaluation.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(json.dumps(r, indent=1, ensure_ascii=False))
