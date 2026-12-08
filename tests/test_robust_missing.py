"""Robustness: a fake reader that drops ~35% of values must still produce all outputs and raise exceptions, not crash."""
import os, random, re
import ipo_copilot.llm_reader as L
import tests.test_llm_plumbing as base   # builds truth and runs once
random.seed(7)
orig = base.fake_call
def lossy(prompt, key, retries=4):
    res, meta = orig(prompt, key)
    res["items"] = [it for it in res["items"] if random.random() > 0.35]
    return res, meta
L._call = lossy
import run
os.makedirs("out/llm_lossy", exist_ok=True)
s, *_ = run.main("data/tonbo_rhp.pdf", "out/llm_lossy", reader="gemini")
print("lossy run OK:", s["records"], "records,", s["exceptions"], "exceptions,", s["checks"])
