"""IPO Copilot – reviewer workbench.

Local (default):   python -m app.server            -> http://127.0.0.1:8000   (pack in data/inputs, nothing leaves the machine)
Hosted demo:       IPO_MODE=hosted APP_PASSWORD=... uvicorn app.server:app --host 0.0.0.0 --port $PORT
                   Each browser session gets its own temporary workspace, deleted after WORKSPACE_TTL_MIN minutes.
"""
import os, io, csv, json, glob, shutil, subprocess, datetime, threading, hashlib, secrets, time, re, traceback
from dataclasses import asdict
from fastapi import FastAPI, HTTPException, Body, Request, UploadFile, File
from fastapi.responses import HTMLResponse, FileResponse, Response, RedirectResponse
import fitz  # PyMuPDF

from ipo_copilot.pack import load_pack, plan_pack
from ipo_copilot.engine import run_engine
from ipo_copilot.reconcile import reconcile
from ipo_copilot.exceptions2 import build_exceptions
from ipo_copilot.classify import TYPES
import run_all

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODE = os.environ.get("IPO_MODE", "local")
HOSTED = MODE == "hosted"
PASSWORD = os.environ.get("APP_PASSWORD", "")
TTL_MIN = int(os.environ.get("WORKSPACE_TTL_MIN", "120"))
MAX_FILE_MB, MAX_TOTAL_MB = int(os.environ.get("MAX_FILE_MB", "60")), int(os.environ.get("MAX_TOTAL_MB", "200"))
ALLOWED = {".pdf", ".docx", ".xlsx", ".xlsm", ".pptx"}
GEMINI = bool(os.environ.get("GEMINI_API_KEY"))
SAMPLE = os.path.join(ROOT, "sample", "public_pack")
PAGES = os.path.join(ROOT, "data", "cache", "pages")
WS_ROOT = os.environ.get("WORKSPACE_DIR", "/tmp/ipo_copilot_ws")
os.makedirs(PAGES, exist_ok=True)
app = FastAPI(title="IPO Copilot reviewer")
WS = {}            # session id -> workspace dict
GLOCK = threading.Lock()
EXAMPLE_BANK = {"proposed_investment_cr": 500.0, "bank_networth_cr": 20000.0, "bank_paidup_reserves_cr": 20000.0,
                "mainboard_exposure_cr": 1350.0}


def now():
    return datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds")


def new_state():
    return {"version": 1, "overrides": {}, "resolutions": {}, "approvals": {}, "comments": [], "history": [], "bank_inputs": {},
            "policy_version_confirmed": False, "exception_status": {}}


# ------------------------------------------------------------------ workspaces
def make_ws(sid):
    if HOSTED:
        base = os.path.join(WS_ROOT, sid)
        d = {"sid": sid, "inputs": os.path.join(base, "inputs"), "out": os.path.join(base, "out"), "state": os.path.join(base, "state.json"), "base": base}
    else:
        d = {"sid": sid, "inputs": os.path.join(ROOT, "data", "inputs"), "out": os.path.join(ROOT, "out", "app"),
             "state": os.path.join(ROOT, "data", "state.json"), "base": None}
    os.makedirs(d["inputs"], exist_ok=True); os.makedirs(d["out"], exist_ok=True)
    d.update(pack=None, loaded_at=None, lock=threading.Lock(), job=None, touched=time.time(), sample=False)
    return d


def ws_of(request: Request):
    sid = request.cookies.get("ipo_ws") if HOSTED else "local"
    with GLOCK:
        if not sid or sid not in WS:
            if HOSTED and not sid:
                raise HTTPException(401, "no session")
            WS[sid] = make_ws(sid)
        w = WS[sid]; w["touched"] = time.time()
    return w


def load_state(w):
    try:
        st = json.load(open(w["state"], encoding="utf-8"))
        for k, v in new_state().items(): st.setdefault(k, v)
        return st
    except Exception:
        return new_state()


def save_state(w, st):
    json.dump(st, open(w["state"], "w", encoding="utf-8"), indent=1, ensure_ascii=False, default=str)


def janitor():
    while True:
        time.sleep(300)
        if not HOSTED: continue
        cut = time.time() - TTL_MIN * 60
        with GLOCK:
            for sid in [s for s, w in WS.items() if w["touched"] < cut]:
                shutil.rmtree(WS[sid]["base"], ignore_errors=True); WS.pop(sid, None)
        for d in glob.glob(os.path.join(WS_ROOT, "*")):  # orphans after a restart
            if os.path.getmtime(d) < cut and os.path.basename(d) not in WS:
                shutil.rmtree(d, ignore_errors=True)


threading.Thread(target=janitor, daemon=True).start()


def seed_caches():
    """Ship OCR / layout caches of the public sample so the demo runs in seconds on a small server."""
    src = os.path.join(ROOT, "sample", "cache")
    if os.path.isdir(src):
        for sub in os.listdir(src):
            dst = os.path.join(ROOT, "data", "cache", sub); os.makedirs(dst, exist_ok=True)
            for f in glob.glob(os.path.join(src, sub, "*")):
                t = os.path.join(dst, os.path.basename(f))
                if not os.path.exists(t): shutil.copy(f, t)


seed_caches()


# ------------------------------------------------------------------ auth (hosted only)
@app.middleware("http")
async def gate(request: Request, call_next):
    if HOSTED:
        p = request.url.path
        if p not in ("/login", "/health") and PASSWORD and request.cookies.get("ipo_auth") != hashlib.sha256(PASSWORD.encode()).hexdigest():
            return RedirectResponse("/login") if not p.startswith("/api") else Response("login required", 401)
        resp = await call_next(request)
        if not request.cookies.get("ipo_ws") and p == "/":
            resp.set_cookie("ipo_ws", secrets.token_urlsafe(16), httponly=True, samesite="lax", max_age=TTL_MIN * 60)
        return resp
    return await call_next(request)


LOGIN = """<!doctype html><html><head><meta name=viewport content="width=device-width,initial-scale=1"><title>IPO Copilot</title>
<style>body{margin:0;height:100vh;display:grid;place-items:center;background:#14213D;font-family:Inter,Segoe UI,system-ui,sans-serif}
.b{background:#fff;border-radius:14px;padding:30px 32px;width:min(380px,90vw);box-shadow:0 20px 60px rgba(0,0,0,.3)}
h1{font-size:19px;margin:0 0 4px}p{color:#5b6476;font-size:13.5px;margin:0 0 18px}input{width:100%;padding:10px 12px;border:1px solid #d9dde5;border-radius:9px;font:inherit;box-sizing:border-box}
button{margin-top:12px;width:100%;padding:10px;border:0;border-radius:9px;background:#0F766E;color:#fff;font-weight:600;font:inherit;cursor:pointer}.e{color:#B42318;font-size:13px;margin-top:8px}</style></head>
<body><form class=b method=post action=/login><h1>IPO Copilot</h1><p>AI reads · Code calculates · Humans decide<br>Demo access for the AU Small Finance Bank hackathon panel.</p>
<input type=password name=pw placeholder="Access password" autofocus>__ERR__<button>Enter</button></form></body></html>"""


@app.get("/login", response_class=HTMLResponse)
def login_page():
    return LOGIN.replace("__ERR__", "")


@app.post("/login")
async def login(request: Request):
    form = await request.form()
    if form.get("pw") == PASSWORD:
        r = RedirectResponse("/", status_code=303)
        r.set_cookie("ipo_auth", hashlib.sha256(PASSWORD.encode()).hexdigest(), httponly=True, samesite="lax", max_age=12 * 3600)
        return r
    return HTMLResponse(LOGIN.replace("__ERR__", "<div class=e>Wrong password</div>"), status_code=401)


@app.get("/health")
def health():
    return {"ok": True, "mode": MODE}


def jsonable(x):
    return json.loads(json.dumps(x, default=lambda o: asdict(o) if hasattr(o, "__dataclass_fields__") else str(o)))


def audit(st, user, action, obj, before, after, reason):
    st["history"].append({"ts": now(), "user": user or "Reviewer", "action": action, "object": obj,
                          "before": before, "after": after, "reason": reason, "version": st["version"]})


# ------------------------------------------------------------------ documents: upload, classify, process
@app.get("/api/session")
def session(request: Request):
    w = ws_of(request)
    files = []
    try:
        _, plan = plan_pack(w["inputs"], log=lambda *a: None)
        for d in plan:
            if d.get("path"):
                files.append({"file": d["file"], "reader": d["reader"], "label": d["classified_as"], "confidence": d["class_confidence"],
                              "reason": d["class_reason"], "id": d["id"], "size_mb": round(os.path.getsize(d["path"]) / 1e6, 1),
                              "confidential": not d.get("llm_allowed", False)})
    except Exception as e:
        files = []
    job = w["job"]
    return {"mode": MODE, "hosted": HOSTED, "gemini_available": GEMINI, "ttl_min": TTL_MIN, "files": files, "types": TYPES,
            "processed": w["pack"] is not None, "sample": w["sample"], "has_rhp": any(f["reader"] == "rhp" for f in files),
            "job": {k: job[k] for k in ("status", "log", "error", "started", "seconds")} if job else None,
            "limits": {"file_mb": MAX_FILE_MB, "total_mb": MAX_TOTAL_MB}}


@app.post("/api/upload")
async def upload(request: Request, files: list[UploadFile] = File(...)):
    w = ws_of(request)
    used = sum(os.path.getsize(f) for f in glob.glob(os.path.join(w["inputs"], "*")))
    saved = []
    for f in files:
        name = re.sub(r"[^\w.\- ()]", "_", os.path.basename(f.filename or "file"))[:120]
        ext = os.path.splitext(name)[1].lower()
        if ext not in ALLOWED:
            raise HTTPException(400, f"{name}: only PDF, Word, Excel and PowerPoint files are accepted")
        data = await f.read()
        if len(data) > MAX_FILE_MB * 1e6:
            raise HTTPException(400, f"{name}: larger than {MAX_FILE_MB} MB")
        used += len(data)
        if used > MAX_TOTAL_MB * 1e6:
            raise HTTPException(400, f"Upload limit of {MAX_TOTAL_MB} MB reached")
        open(os.path.join(w["inputs"], name), "wb").write(data); saved.append(name)
    w["pack"] = None; w["sample"] = False
    return {"saved": saved}


@app.post("/api/set_type")
def set_type(request: Request, b: dict = Body(...)):
    w = ws_of(request); tf = os.path.join(w["inputs"], "_types.json")
    ov = json.load(open(tf, encoding="utf-8")) if os.path.exists(tf) else {}
    if b["reader"] not in TYPES: raise HTTPException(400, "unknown type")
    ov[os.path.basename(b["file"])] = b["reader"]; json.dump(ov, open(tf, "w", encoding="utf-8"))
    w["pack"] = None
    return {"ok": True}


@app.post("/api/delete_file")
def delete_file(request: Request, b: dict = Body(...)):
    w = ws_of(request)
    if not HOSTED and not b.get("confirm_local"):
        raise HTTPException(400, "In the local version remove files from data/inputs yourself")
    p = os.path.join(w["inputs"], os.path.basename(b["file"]))
    if os.path.exists(p): os.remove(p)
    w["pack"] = None
    return {"ok": True}


@app.post("/api/clear")
def clear(request: Request):
    w = ws_of(request)
    if not HOSTED: raise HTTPException(400, "Not available in the local version")
    shutil.rmtree(w["base"], ignore_errors=True)
    with GLOCK: WS[w["sid"]] = make_ws(w["sid"])
    return {"ok": True}


@app.post("/api/sample")
def load_sample(request: Request):
    w = ws_of(request)
    if not HOSTED: raise HTTPException(400, "The sample is for the hosted demo; the local version uses data/inputs")
    if not os.path.isdir(SAMPLE): raise HTTPException(404, "Sample pack not installed")
    for f in glob.glob(os.path.join(w["inputs"], "*")): os.remove(f)
    for f in glob.glob(os.path.join(SAMPLE, "*")): shutil.copy(f, w["inputs"])
    st = new_state()
    for k, v in EXAMPLE_BANK.items():
        st["bank_inputs"][k] = {"value": v, "reason": "Example bank figure for the demo – replace with real figures", "user": "Demo", "ts": now()}
    st["overrides"]["existing_cme_cr|Offer"] = {"value": 1000.0, "reason": "Example bank figure for the demo – replace with real figures", "user": "Demo", "ts": now()}
    save_state(w, st); w["pack"] = None; w["sample"] = True
    return {"ok": True}


def run_job(w, note_date, reader):
    job = w["job"]
    try:
        rules = None
        if HOSTED:
            rules = os.path.join(ROOT, "config", "policy_rules_example.json")
        P = load_pack(reader=reader, log=lambda m: job["log"].append(m.strip()), inp=w["inputs"], note_date=note_date or None, rules_path=rules)
        if "rhp_extractor" not in P["extras"]:
            raise RuntimeError("No Red Herring Prospectus found. Upload the RHP (or set a file's type to RHP) and process again.")
        w["pack"] = P; w["loaded_at"] = now()
        job.update(status="done", seconds=round(time.time() - job["t0"], 1))
    except Exception as e:
        job.update(status="error", error=str(e)[:400], seconds=round(time.time() - job["t0"], 1))
        traceback.print_exc()


@app.post("/api/process")
def process(request: Request, b: dict = Body(default={})):
    w = ws_of(request)
    if w["job"] and w["job"]["status"] == "running":
        return {"status": "running"}
    reader = "gemini" if b.get("use_gemini") and GEMINI else "locator"
    w["job"] = {"status": "running", "log": [], "error": None, "started": now(), "t0": time.time(), "seconds": None}
    threading.Thread(target=run_job, args=(w, b.get("note_date"), reader), daemon=True).start()
    return {"status": "running"}


def need_pack(w):
    if w["pack"] is None:
        if not HOSTED and os.listdir(w["inputs"]):
            run_job_sync(w)
        if w["pack"] is None:
            raise HTTPException(409, "No processed pack yet")
    return w["pack"]


def run_job_sync(w):
    w["job"] = {"status": "running", "log": [], "error": None, "started": now(), "t0": time.time(), "seconds": None}
    run_job(w, None, "locator")


# ------------------------------------------------------------------ page evidence
def doc_file(w, doc_id):
    P = need_pack(w)
    d = next((d for d in P["docs"] if d["id"] == doc_id), None)
    if not d or not d.get("file"): raise HTTPException(404, "unknown document")
    return P, d, os.path.join(w["inputs"], d["file"])


def pdf_index(P, doc_id, page):
    if str(page).lower().startswith("pdf"):
        try: return max(int(str(page).split()[-1]) - 1, 0)
        except Exception: return 0
    try:
        n = int(str(page).lower().replace("p.", "").strip().split()[0])
    except Exception:
        return 0
    if doc_id == "RHP":
        printed = P["reg"].docs.get("RHP", {}).get("printed", [])
        if n in printed: return printed.index(n)
    return max(n - 1, 0)


@app.get("/api/page/{doc_id}")
def page_image(request: Request, doc_id: str, page: str = "p.1", q: str = ""):
    w = ws_of(request); P, d, path = doc_file(w, doc_id)
    if not path.lower().endswith(".pdf"): raise HTTPException(415, "not a PDF")
    i = pdf_index(P, doc_id, page)
    key = hashlib.sha1(f"{d['sha256']}|{i}|{q}".encode()).hexdigest()[:20]
    png = os.path.join(PAGES, key + ".png")
    if not os.path.exists(png):
        doc = fitz.open(path); i = min(i, len(doc) - 1); pg = doc[i]
        if q:
            words = [x for x in q.replace("…", " ").split() if len(x) > 2][:8]
            for n in (8, 5, 3, 2):
                hits = pg.search_for(" ".join(words[:n])) if len(words) >= n else []
                if hits:
                    for h in hits: pg.add_highlight_annot(h)
                    break
        pg.get_pixmap(dpi=110).save(png)
    return FileResponse(png, media_type="image/png")


# ------------------------------------------------------------------ main model
@app.get("/api/model")
def model(request: Request):
    w = ws_of(request)
    with w["lock"]:
        P = need_pack(w); st = load_state(w)
        try:
            R = run_engine(P, st)
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(422, f"This document set could not be analysed ({type(e).__name__}: {str(e)[:160]}). "
                                     "The readers are tuned to the standard SEBI RHP layout; please send this RHP to the team.")
        try: recon = reconcile(P, R)
        except Exception: traceback.print_exc(); recon = []
        try: ex = build_exceptions(P, R, recon)
        except Exception as e:
            traceback.print_exc()
            ex = [{"id": "EX-ERR", "key": "err|exceptions", "type": "Processing error", "severity": "High", "field": "Exception register",
                   "detail": f"Could not be built ({type(e).__name__})", "source": "System", "action": "Review manually", "status": "Open", "resolution": "", "resolved_by": ""}]
    I = R["I"]; PL = R.get("period_labels", {}); lab = lambda p: PL.get(p, p)
    groups = {}
    for f in P["facts"]:
        groups.setdefault((f.concept, f.period), []).append(f)
    fields = []
    conf = {(c["concept"], c["period"]): c for c in P["conflicts"]}
    for (concept, period), fs in groups.items():
        if all(f.doc_id.startswith("SAMPLE") for f in fs): continue
        v, prov = I.get(concept, period)
        fields.append({"concept": concept, "period": period, "label": fs[0].label, "value": v, "unit": fs[0].unit,
                       "source": prov["source"], "page": prov.get("page", ""), "note": prov.get("note", ""),
                       "conflict": (concept, period) in conf, "overridden": f"{concept}|{period}" in st["overrides"],
                       "candidates": [{"doc_id": f.doc_id, "value": f.value, "page": f.page, "excerpt": f.excerpt, "method": f.method,
                                       "confidence": f.confidence, "note": f.note, "as_of": f.as_of} for f in fs]})
    pri = P["priority"]
    fields.sort(key=lambda x: (not x["conflict"], min(pri.get(c["doc_id"], 9) for c in x["candidates"]), x["label"]))
    rhp = [{"field_id": r.field_id, "field": r.field, "category": r.category, "period": lab(r.period), "value": r.value, "unit": r.unit,
            "page": f"p.{r.printed_page}" if r.printed_page else (f"PDF p.{r.pdf_page}" if r.pdf_page else "—"), "excerpt": r.excerpt,
            "confidence": r.confidence, "status": r.status, "method": r.method} for r in P["extras"]["rhp_extractor"].records]
    sections = ["Executive summary", "Business & strengths", "Financials", "Valuation & peers", "Anchor", "Limits & exposure",
                "Policy compliance", "Risks & exceptions"]
    allc = R["calcs"] + R["metrics"]
    summary = {
        "version": st["version"], "loaded_at": w["loaded_at"], "seconds": P.get("seconds"), "profile": R["profile"],
        "docs": sum(1 for d in P["docs"] if d.get("file")), "facts": len(P["facts"]) + sum(1 for r in rhp if r["value"] is not None),
        "not_found": sum(1 for r in rhp if r["status"].startswith("Missing")),
        "conflicts_open": sum(1 for c in P["conflicts"] if f"{c['concept']}|{c['period']}" not in st["resolutions"]),
        "conflicts": len(P["conflicts"]), "exceptions_open": sum(e["status"] == "Open" for e in ex), "exceptions": len(ex),
        "high_open": sum(e["status"] == "Open" and e["severity"] == "High" for e in ex),
        "policy": {s: sum(p["status"] == s for p in R["policy"]) for s in sorted({p["status"] for p in R["policy"]})},
        "conclusion": R["conclusion"], "policy_version_confirmed": st.get("policy_version_confirmed", False),
        "policy_supplied": any(d["id"] == "POLICY" and d.get("file") for d in P["docs"]),
        "approved": sum(1 for s in sections if s in st["approvals"]), "sections": len(sections),
        "calc_checks": sum(1 for c in allc if c["check_vs_disclosed"] == "Match"), "calc_mismatch": sum(1 for c in allc if c["check_vs_disclosed"] == "Mismatch"),
        "hosted": HOSTED, "sample": w["sample"], "known_pack": P.get("known_pack"), "note_date": P.get("note_date"),
        "price_low": I.get("price_band_low")[0], "price_high": I.get("price_band_high")[0], "lot": I.get("lot_size")[0],
        "hold_max": next((r.get("max_pct") for r in P["extras"].get("policy", {}).get("rules", []) if r["kind"] == "holding"), 1),
        "conc_cr": next((r.get("limit_cr") for r in P["extras"].get("policy", {}).get("rules", []) if r["kind"] == "concentration"), 50),
        "example_rules": bool(P["extras"].get("policy", {}).get("example")),
    }
    outputs = sorted([os.path.basename(p) for p in glob.glob(os.path.join(w["out"], "*")) if not p.endswith(".json")])
    bank = {k: {"value": v, **p} for k, (v, p) in R["inputs_view"].items()}
    return jsonable({"summary": summary, "docs": [{k: d[k] for k in d if k not in ("pages", "path")} for d in P["docs"]], "fields": fields, "rhp": rhp,
                     "conflicts": P["conflicts"], "metrics": R["metrics"], "calcs": R["calcs"], "limits": R["limits"], "policy": R["policy"],
                     "scenarios": R["scenarios"], "anchor": R["anchor"], "free_float": R["free_float"],
                     "recon": recon, "exceptions": ex, "bank": bank, "sections": sections, "approvals": st["approvals"],
                     "history": st["history"][::-1], "audit_ingest": [asdict(a) for a in P["reg"].audit][-60:], "outputs": outputs,
                     "app_shares": R["app_shares"], "stop_loss": R["stop_loss_price"], "x_hold": R.get("x_hold"), "x_conc": R.get("x_conc")})


# ------------------------------------------------------------------ reviewer actions (each is audited)
def mutate(request, fn):
    w = ws_of(request)
    with w["lock"]:
        st = load_state(w); out = fn(st); save_state(w, st)
    return out or {"ok": True}


@app.post("/api/resolve")
def resolve(request: Request, b: dict = Body(...)):
    if not b.get("reason"): raise HTTPException(400, "A rationale is required")
    def fn(st):
        k = f"{b['concept']}|{b['period']}"; before = st["resolutions"].get(k)
        st["resolutions"][k] = {"doc_id": b["doc_id"], "value": b["value"], "page": b.get("page", ""), "reason": b["reason"], "user": b.get("user"), "ts": now()}
        audit(st, b.get("user"), "Resolve conflict", k, before and before["value"], f"{b['value']} ({b['doc_id']} {b.get('page', '')})", b["reason"])
    return mutate(request, fn)


@app.post("/api/override")
def override(request: Request, b: dict = Body(...)):
    if not b.get("reason"): raise HTTPException(400, "A reason is required")
    def fn(st):
        k = f"{b['concept']}|{b['period']}"; before = st["overrides"].get(k, {}).get("value")
        if b.get("clear"):
            st["overrides"].pop(k, None); audit(st, b.get("user"), "Clear override", k, before, None, b["reason"])
        else:
            try: v = float(str(b["value"]).replace(",", ""))
            except ValueError: v = b["value"]
            st["overrides"][k] = {"value": v, "reason": b["reason"], "user": b.get("user"), "ts": now()}
            audit(st, b.get("user"), "Override value", k, before, v, b["reason"])
    return mutate(request, fn)


BANK_KEYS = {"application_cr": "proposed_investment_cr", "networth_cr": "bank_networth_cr",
             "paidup_reserves_cr": "bank_paidup_reserves_cr", "mainboard_exposure_cr": "mainboard_exposure_cr", "gmp": "gmp_note"}


@app.post("/api/bank_input")
def bank_input(request: Request, b: dict = Body(...)):
    key = BANK_KEYS.get(b["key"], b["key"])
    def fn(st):
        before = st["bank_inputs"].get(key, {}).get("value"); v = float(str(b["value"]).replace(",", ""))
        st["bank_inputs"][key] = {"value": v, "reason": b.get("reason", ""), "user": b.get("user"), "ts": now()}
        audit(st, b.get("user"), "Bank input", key, before, v, b.get("reason", ""))
    return mutate(request, fn)


@app.post("/api/policy_version")
def policy_version(request: Request, b: dict = Body(...)):
    if not b.get("reason"): raise HTTPException(400, "State the version/approval reference")
    def fn(st):
        before = st.get("policy_version_confirmed")
        st["policy_version_confirmed"] = bool(b["confirmed"]); st["policy_version_ref"] = b["reason"]
        audit(st, b.get("user"), "Policy version", "Investment Policy extract", before, bool(b["confirmed"]), b["reason"])
    return mutate(request, fn)


@app.post("/api/exception")
def exception_status(request: Request, b: dict = Body(...)):
    def fn(st):
        before = st["exception_status"].get(b["key"], {}).get("status", "Open")
        st["exception_status"][b["key"]] = {"status": b["status"], "note": b.get("note", ""), "user": b.get("user") or "Reviewer", "ts": now()}
        audit(st, b.get("user"), "Exception " + b["status"].lower(), b["key"], before, b["status"], b.get("note", ""))
    return mutate(request, fn)


@app.post("/api/approve")
def approve(request: Request, b: dict = Body(...)):
    def fn(st):
        if b.get("revoke"):
            st["approvals"].pop(b["section"], None); audit(st, b.get("user"), "Revoke approval", b["section"], "Approved", None, b.get("note", ""))
        else:
            st["approvals"][b["section"]] = {"user": b.get("user") or "Reviewer", "note": b.get("note", ""), "ts": now(), "version": st["version"]}
            audit(st, b.get("user"), "Approve section", b["section"], None, "Approved", b.get("note", ""))
    return mutate(request, fn)


@app.post("/api/regenerate")
def regenerate(request: Request, b: dict = Body(default={})):
    w = ws_of(request)
    with w["lock"]:
        P = need_pack(w); st = load_state(w); st["version"] += 1
        audit(st, b.get("user"), "Regenerate outputs", f"v{st['version']}", st["version"] - 1, st["version"], b.get("note", "")); save_state(w, st)
        *_, summary = run_all.run(w["out"], pack=P, log=lambda *a: None, state=st)
        rc = glob.glob("/root/.claude/skills/synced/*/xlsx/scripts/recalc.py")
        if rc:
            try: subprocess.run(["python3", rc[0], summary["files"]["working"], "60"], capture_output=True, timeout=90)
            except Exception: pass
    return summary


@app.post("/api/reset")
def reset(request: Request):
    w = ws_of(request)
    with w["lock"]:
        if os.path.exists(w["state"]):
            shutil.copy(w["state"], w["state"] + f".{datetime.datetime.now():%Y%m%d%H%M%S}.bak"); os.remove(w["state"])
        if w["sample"]:
            st = new_state()
            for k, v in EXAMPLE_BANK.items():
                st["bank_inputs"][k] = {"value": v, "reason": "Example bank figure for the demo – replace with real figures", "user": "Demo", "ts": now()}
            st["overrides"]["existing_cme_cr|Offer"] = {"value": 1000.0, "reason": "Example bank figure for the demo – replace with real figures", "user": "Demo", "ts": now()}
            save_state(w, st)
    return {"ok": True}


@app.get("/api/download/{name}")
def download(request: Request, name: str):
    w = ws_of(request); p = os.path.join(w["out"], os.path.basename(name))
    if not os.path.exists(p): raise HTTPException(404)
    return FileResponse(p, filename=os.path.basename(p))


@app.get("/api/audit.csv")
def audit_csv(request: Request):
    w = ws_of(request); P = need_pack(w); st = load_state(w); buf = io.StringIO(); wr = csv.writer(buf)
    wr.writerow(["timestamp", "actor", "action", "object", "before", "after", "reason", "version"])
    for a in P["reg"].audit:
        wr.writerow([a.ts, a.actor, a.action, a.object_id, a.before, a.after, a.reason, a.version])
    for h in st["history"]:
        wr.writerow([h["ts"], h["user"], h["action"], h["object"], h["before"], h["after"], h["reason"], h["version"]])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=Audit_Trail.csv"})


@app.get("/", response_class=HTMLResponse)
def index():
    return open(os.path.join(os.path.dirname(__file__), "static", "index.html"), encoding="utf-8").read()


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8000"))
    host = "0.0.0.0" if HOSTED else "127.0.0.1"
    print(f"IPO Copilot reviewer ({MODE}) → http://127.0.0.1:{port}")
    uvicorn.run(app, host=host, port=port, log_level="warning")
