"""Local OCR (Tesseract) with per-page confidence and an on-disk cache keyed by file hash.
Used for scanned or image-only inputs: the Investment Policy extract, price-band ads and portal snapshots.
Nothing is sent to an external service."""
import hashlib, json, os, subprocess, tempfile, csv, io

CACHE = os.path.join(os.path.dirname(__file__), "..", "data", "cache", "ocr")


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def ocr_pdf(path, dpi=220, lang="eng", psm=4):
    """Returns [{'page': n, 'text': str, 'confidence': mean word confidence 0-100}] and caches it."""
    os.makedirs(CACHE, exist_ok=True)
    key = f"{_sha(path)[:16]}_{dpi}_{lang}_{psm}.json"
    cpath = os.path.join(CACHE, key)
    if os.path.exists(cpath):
        return json.load(open(cpath, encoding="utf-8"))
    out = []
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(["pdftoppm", "-r", str(dpi), "-gray", "-png", path, os.path.join(td, "p")], check=True)
        pngs = sorted(f for f in os.listdir(td) if f.endswith(".png"))
        for i, f in enumerate(pngs, 1):
            img = os.path.join(td, f)
            txt = subprocess.run(["tesseract", img, "-", "--psm", str(psm), "-l", lang],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
            tsv = subprocess.run(["tesseract", img, "-", "--psm", str(psm), "-l", lang, "tsv"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
            confs = []
            for row in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
                try:
                    c = float(row.get("conf", -1))
                except ValueError:
                    continue
                if c >= 0 and (row.get("text") or "").strip():
                    confs.append(c)
            out.append({"page": i, "text": txt, "confidence": round(sum(confs) / len(confs), 1) if confs else 0.0})
    json.dump(out, open(cpath, "w", encoding="utf-8"), ensure_ascii=False)
    return out
