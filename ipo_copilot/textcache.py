"""pdftotext -layout with an on-disk cache keyed by file hash, so the identical pack can be re-run on a machine
without Poppler (e.g. a Windows laptop) and give byte-identical text. Cache stays local (it holds document text)."""
import hashlib, json, os, subprocess

CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "cache", "text")


def layout_pages(path):
    os.makedirs(CACHE, exist_ok=True)
    sha = hashlib.sha256(open(path, "rb").read()).hexdigest()
    cp = os.path.join(CACHE, sha[:16] + ".json")
    if os.path.exists(cp):
        return json.load(open(cp, encoding="utf-8"))
    try:
        t = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", check=True).stdout
    except FileNotFoundError:
        raise RuntimeError("Poppler 'pdftotext' not found and no cached text for this file. Install Poppler or copy data/cache from the build machine.")
    p = t.split("\f")
    p = p[:-1] if p and not p[-1].strip() else p
    json.dump(p, open(cp, "w", encoding="utf-8"), ensure_ascii=False)
    return p
