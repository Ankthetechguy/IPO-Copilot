"""Offline test of the Gemini path: the API call is replaced by a fake model that answers from the locator's records,
with two deliberate mistakes injected, to prove grounding and validation catch them. Run: python -m tests.test_llm_plumbing"""
import os, re, json
import ipo_copilot.llm_reader as L
from ipo_copilot.core import Registry
from ipo_copilot.extract import run_extraction

reg0 = Registry(); reg0.ingest_pdf("data/tonbo_rhp.pdf", "RHP", "RHP", "", "", "Public")
truth = run_extraction(reg0).records

def fake_call(prompt, key, retries=4):
    fids = re.findall(r"^(\S+) \| ", prompt.split("Fields to extract")[1].split("Pages:")[0], re.M)
    items = []
    for r in truth:
        base = r.field_id.split("|")[0]
        if base in fids or base.replace("@restated", "@restated") in fids:
            name = r.field_id.split("|")[1].split("#")[0] if "|" in r.field_id else ""
            item = {"field_id": base, "period": r.period, "name": name, "seller_type": r.notes if base == "offered" else "",
                    "value_number": r.value if isinstance(r.value, (int, float)) else None,
                    "value_text": r.value if isinstance(r.value, str) else None,
                    "is_placeholder": r.value is None, "pdf_page": r.pdf_page or 1, "excerpt": r.excerpt.replace(" (column headers)", ""), "confidence": 0.95}
            # injected mistake 1: wrong digit (should be caught by grounding AND by cross-footing)
            if base == "other_income" and r.period == "FY26":
                item["value_number"] = 79.21
            # injected mistake 2: right value, wrong page cited (caught by grounding)
            if base == "da" and r.period == "FY25":
                item["pdf_page"] = 200
            items.append(item)
    return {"items": items}, {"promptTokenCount": len(prompt) // 4, "candidatesTokenCount": 500}

L._call = fake_call
os.environ.setdefault("GEMINI_API_KEY", "offline-test")
import run
os.makedirs("out/llm_mock", exist_ok=True)
s, E, B, checks, calcs, policy, exc = run.main("data/tonbo_rhp.pdf", "out/llm_mock", reader="gemini")
from bench.bench import score
b = score("out/llm_mock")
flagged = [e for e in exc if e["type"] in ("Unverified citation", "Arithmetic check failed")]
print(json.dumps({"value_accuracy_pct": b["value_accuracy_pct"], "errors": b["errors"], "unverified": s["unverified_citations"],
                  "checks": s["checks"], "flagged_exceptions": [e["detail"] for e in flagged]}, indent=1, ensure_ascii=False))
assert any("79.21" in e["detail"] for e in flagged), "wrong digit not caught"
assert any("Cited PDF page 200" in r.notes for r in E.records), "wrong page not caught"
assert s["unverified_citations"] == 2, f"expected exactly 2 unverified, got {s['unverified_citations']}"
print("OK: both injected reader mistakes were caught")
