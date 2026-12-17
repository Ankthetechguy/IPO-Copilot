"""Build the PUBLIC copy of the code (GitHub repo / Railway): no bank policy, no bank figures, no bank documents.
python tools/make_public.py <target folder>"""
import os, sys, shutil, json, fnmatch

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DST = os.path.abspath(sys.argv[1])
SKIP = ["data/inputs/*", "data/cache/*", "data/state.json*", "out/*", "*/__pycache__/*", ".pytest_cache/*", "*.pyc",
        "config/policy_rules.json",          # the bank's policy thresholds and clause wording
        "ipo_copilot/outputs.py", "ipo_copilot/policy.py", "docs/DEMO_SCRIPT.*", "docs/EVALUATION_REPORT.*", "docs/*.docx", "run.py", "run_gemini_test.py", ".git/*"]
CONFIDENTIAL_DOCS = {"CME", "POLICY", "SAMPLE_NOTE", "SAMPLE_WORKING"}

if os.path.exists(DST): shutil.rmtree(DST)
for root, dirs, files in os.walk(SRC):
    for f in files:
        rel = os.path.relpath(os.path.join(root, f), SRC).replace(os.sep, "/")
        if any(fnmatch.fnmatch(rel, p) for p in SKIP): continue
        os.makedirs(os.path.join(DST, os.path.dirname(rel)), exist_ok=True)
        shutil.copy2(os.path.join(SRC, rel), os.path.join(DST, rel))
os.makedirs(os.path.join(DST, "data", "inputs"), exist_ok=True)
open(os.path.join(DST, "data", "inputs", ".keep"), "w").close()
g = os.path.join(DST, "bench", "gold_pack.json")
d = json.load(open(g, encoding="utf-8"))
d["facts"] = [x for x in d["facts"] if x[0] not in CONFIDENTIAL_DOCS]
d["_note"] += " Public copy: values from bank-internal documents removed."
json.dump(d, open(g, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
s = os.path.join(DST, "config", "sources.json")
c = json.load(open(s, encoding="utf-8"))
for x in c["documents"]:
    if x["id"] in CONFIDENTIAL_DOCS: x.pop("sha256", None); x["file"] = None
json.dump(c, open(s, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
print("public copy written to", DST)
