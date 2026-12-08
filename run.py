"""IPO Copilot PoC runner: python run.py <rhp.pdf> <outdir> [--reader locator|gemini]"""
import sys, time, json, argparse
from ipo_copilot.core import Registry
from ipo_copilot.extract import run_extraction
from ipo_copilot.validate import run_validation
from ipo_copilot.calc import run_calcs
from ipo_copilot.policy import run_policy
from ipo_copilot import outputs

def main(rhp, outdir, reader="locator"):
    t0 = time.time(); timings = {}
    reg = Registry()
    reg.ingest_pdf(rhp, "RHP", "Red Herring Prospectus", "2026-10-10", "Issuer / BRLMs (public filing)", "Public")
    reg.register_missing("ANCHOR", "Anchor allocation file", "Not supplied to the prototype")
    reg.register_missing("POLICY", "Investment Policy extract (scanned)", "Not supplied; thresholds taken from problem statement")
    reg.register_missing("PRICEBAND", "Price-band advertisement snapshot", "Not supplied; RHP shows [●]")
    reg.register_missing("CME", "Capital Market Exposure summary", "Not supplied")
    reg.register_missing("RATING", "Rating rationale", "Not supplied")
    timings["ingest"] = time.time() - t0; t = time.time()
    if reader == "gemini":
        from ipo_copilot.llm_reader import run_llm_extraction, MODEL
        print(f"Reading with Gemini ({MODEL}) ...")
        E = run_llm_extraction(reg)
    else:
        E = run_extraction(reg)
    timings["extract"] = time.time() - t; t = time.time()
    B, checks, exceptions = run_validation(E, reg); timings["validate"] = time.time() - t; t = time.time()
    calcs = run_calcs(B, reg); timings["calc"] = time.time() - t; t = time.time()
    policy, conclusion, cfg = run_policy(B, calcs, reg, "config/policy_rules.json"); timings["policy"] = time.time() - t; t = time.time()
    outputs.write_xlsx(f"{outdir}/IPO_Working_Tonbo.xlsx", reg, E, B, checks, calcs, policy, conclusion, exceptions)
    outputs.write_docx(f"{outdir}/IC_Note_Draft_Tonbo.docx", B, calcs, policy, conclusion, exceptions)
    outputs.write_csv_json(outdir, E, exceptions, reg)
    timings["outputs"] = time.time() - t; timings["total"] = time.time() - t0
    summary = {"timings_s": {k: round(v, 2) for k, v in timings.items()},
               "records": len(E.records), "validated": sum(r.status == "Validated" for r in E.records),
               "missing": sum(r.status.startswith("Missing") for r in E.records),
               "checks": {k: sum(c["result"] == k for c in checks) for k in ["Pass", "Fail", "Not run"]},
               "calc_vs_disclosed": {k: sum(c["check_vs_disclosed"] == k for c in calcs) for k in ["Match", "Mismatch"]},
               "policy": {s: sum(p["status"] == s for p in policy) for s in sorted(set(p["status"] for p in policy))},
               "exceptions": len(exceptions), "conclusion": conclusion, "reader": reader,
               "llm_usage": getattr(E, "usage", None),
               "unverified_citations": sum(r.status == "Unverified citation" for r in E.records)}
    json.dump(summary, open(f"{outdir}/run_summary.json", "w"), indent=1, ensure_ascii=False)
    return summary, E, B, checks, calcs, policy, exceptions

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("rhp"); ap.add_argument("outdir"); ap.add_argument("--reader", default="locator", choices=["locator", "gemini"])
    a = ap.parse_args()
    import os; os.makedirs(a.outdir, exist_ok=True)
    s, *_ = main(a.rhp, a.outdir, a.reader)
    print(json.dumps(s, indent=1, ensure_ascii=False))
