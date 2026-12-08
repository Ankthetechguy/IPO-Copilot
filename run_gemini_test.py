"""One-command Gemini test: python run_gemini_test.py path/to/tonbo_rhp.pdf
Runs the full pipeline with the Gemini reader, scores it against the hand-verified gold set and writes
out/gemini/RESULT_TO_SHARE.json (no API key or document text inside - safe to share)."""
import sys, json, os, time
if len(sys.argv) < 2:
    sys.exit("usage: python run_gemini_test.py <rhp.pdf>")
if not os.environ.get("GEMINI_API_KEY"):
    sys.exit("GEMINI_API_KEY is not set. See README.md, step 3.")
import run
from bench.bench import score
from ipo_copilot.llm_reader import MODEL

out = "out/gemini"
os.makedirs(out, exist_ok=True)
t = time.time()
s, E, B, checks, calcs, policy, exc = run.main(sys.argv[1], out, reader="gemini")
b = score(out)
result = {
    "model": MODEL, "run_seconds_total": round(time.time() - t, 1),
    "gemini": s.get("llm_usage"),
    "value_accuracy_pct": b["value_accuracy_pct"], "values_correct": f"{b['values_correct']}/{b['gold_values']}",
    "citation_accuracy_pct": b["citation_accuracy_pct"], "citations_correct": f"{b['citations_correct']}/{b['citations_checked']}",
    "placeholders_not_fabricated": b["placeholders_not_fabricated"],
    "wrong_values": b["errors"],
    "unverified_citations_flagged": s["unverified_citations"],
    "validation_checks": s["checks"],
    "failed_checks": [c["check"] + " | " + c["period"] for c in checks if c["result"] == "Fail"],
    "ratios_vs_rhp": s["calc_vs_disclosed"],
    "wrong_values_caught_by_system": [e for e in b["errors"] if any(
        e["field"] in (x["detail"] + x["field"]) or str(e["got"]) in x["detail"] for x in exc
        if x["type"] in ("Unverified citation", "Arithmetic check failed", "Source conflict"))],
    "policy": s["policy"], "exceptions": s["exceptions"],
}
json.dump(result, open(f"{out}/RESULT_TO_SHARE.json", "w"), indent=1, ensure_ascii=False, default=str)
print(json.dumps(result, indent=1, ensure_ascii=False, default=str))
print(f"\nSaved {out}/RESULT_TO_SHARE.json - send this file back. Outputs are in {out}/")
