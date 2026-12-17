"""Full pipeline: python run_all.py [out_dir] [--reader locator|gemini]
Reads every input in data/inputs, runs engine v2 and writes the four outputs plus run.json for the reviewer app."""
import sys, os, json, time, argparse
from ipo_copilot.pack import load_pack
from ipo_copilot.engine import run_engine
from ipo_copilot.reconcile import reconcile
from ipo_copilot.exceptions2 import build_exceptions
from ipo_copilot import outputs2


def run(outdir="out", reader="locator", log=print, pack=None, inputs=None, note_date=None, state=None, rules_path=None):
    os.makedirs(outdir, exist_ok=True)
    t0 = time.time()
    P = pack or load_pack(reader=reader, log=log, inp=inputs, note_date=note_date, rules_path=rules_path)
    t1 = time.time()
    R = run_engine(P, state)
    recon = reconcile(P, R)
    ex = build_exceptions(P, R, recon)
    t2 = time.time()
    v = R["state"].get("version", 1)
    nm = outputs2.slug(R)
    files = {"working": f"{outdir}/IPO_Working_{nm}_v{v}.xlsx", "note": f"{outdir}/IC_Note_Draft_{nm}_v{v}.docx"}
    outputs2.write_working(files["working"], P, R, recon, ex)
    outputs2.write_note(files["note"], P, R, ex)
    outputs2.write_csv_jsonl(outdir, P, ex, nm)
    t3 = time.time()
    summary = {"version": v, "seconds": {"ingest_extract": round(t1 - t0, 1), "engine": round(t2 - t1, 2), "outputs": round(t3 - t2, 2), "total": round(t3 - t0, 1)},
               "facts": len(P["facts"]), "conflicts": len(P["conflicts"]), "exceptions": len(ex),
               "open_high": sum(e["status"] == "Open" and e["severity"] == "High" for e in ex),
               "policy": {s: sum(p["status"] == s for p in R["policy"]) for s in sorted({p["status"] for p in R["policy"]})},
               "conclusion": R["conclusion"], "files": files}
    json.dump(summary, open(f"{outdir}/run_summary.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    return P, R, recon, ex, summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("outdir", nargs="?", default="out"); ap.add_argument("--reader", default="locator")
    ap.add_argument("--inputs", default=None, help="folder with the source pack (any file names); default data/inputs")
    ap.add_argument("--note-date", default=None, help="YYYY-MM-DD; default: known pack date, else issue opening date")
    a = ap.parse_args()
    *_, s = run(a.outdir, a.reader, inputs=a.inputs, note_date=a.note_date)
    print(json.dumps(s, indent=1, ensure_ascii=False))
