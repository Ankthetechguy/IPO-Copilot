"""Load the whole input pack: register every document (checksum, classification, LLM permission), run its reader,
map RHP evidence records into the shared fact model, and detect cross-source conflicts."""
import json, os, time, hashlib
from .core import Registry, NOW
from .extract import run_extraction
from .facts import Fact, detect_conflicts
from . import readers as R
from .policy_clauses import ground_rules

BASE = os.path.join(os.path.dirname(__file__), "..")
P4 = ["Q1 FY27 (3M to 30-Jun-26)", "FY26", "FY25", "FY24"]
PERIOD_TAG = {"FY26": "fy26", "FY25": "fy25", "FY24": "fy24"}


def rhp_facts(E, as_of=None):
    """RHP evidence records -> shared concepts (₹ million -> ₹ crore)."""
    out, by = [], {}
    for r in E.records:
        by[(r.field_id, r.period)] = r
    def add(concept, label, rec, val, unit, period="Offer"):
        out.append(Fact(concept, label, val, unit, period, "RHP", f"p.{rec.printed_page}" if rec.printed_page else "cover",
                        rec.excerpt, rec.confidence, rec.method, str(rec.value), "", as_of or ""))
    for p in ("FY26", "FY25", "FY24"):
        for fid, c, lab in [("revenue", "revenue", "Revenue from operations"), ("pat", "pat", "PAT")]:
            rec = by.get((fid, p))
            if rec and rec.value is not None and c + "_" + PERIOD_TAG[p] + "_cr" in __import__("ipo_copilot.facts", fromlist=["CONCEPTS"]).CONCEPTS:
                add(f"{c}_{PERIOD_TAG[p]}_cr", f"{lab} {p}", rec, round(rec.value / 10, 4), "₹ crore", p)
    rec = by.get(("total_equity", "FY26"))
    if rec: add("networth_fy26_cr", "Net worth FY26", rec, rec.value / 10, "₹ crore", "FY26")
    rec = by.get(("pat_margin@disc", "FY26"))
    if rec: add("pat_margin_fy26", "PAT margin FY26", rec, rec.value, "%", "FY26")
    rec = by.get(("eps_diluted", "FY26"))
    if rec: add("eps_diluted_fy26", "Diluted EPS FY26", rec, rec.value, "₹")
    for fid, c in [("pre_shares", "pre_shares"), ("post_shares", "post_shares"), ("ofs_shares", "ofs_shares"), ("emp_reservation", "emp_reservation")]:
        rec = by.get((fid, "As on RHP date"))
        if rec and rec.value is not None: add(c, rec.field, rec, rec.value, "shares")
    rec = by.get(("face_value", "As on RHP date"))
    if rec: add("face_value", "Face value", rec, rec.value, "₹")
    rec = by.get(("promoter_pct@disc", "Pre-offer"))
    if rec: add("promoter_pre_pct", "Promoter pre-issue", rec, rec.value, "%")
    rec = by.get(("ind_pe_avg@disc", "As on RHP date"))
    if rec: add("industry_pe_avg", "Industry P/E average", rec, rec.value, "x")
    return out


def plan_pack(inp=None, type_overrides=None, log=print):
    """Decide what each file in the input folder is. Returns (cfg, docs) where docs carry id, file, reader and metadata."""
    from .classify import classify, guess_dates, TYPES
    cfg = json.load(open(os.path.join(BASE, "config", "sources.json"), encoding="utf-8"))
    inp = inp or os.path.join(BASE, "data", "inputs")
    tmpl = {d["reader"]: d for d in cfg["documents"]}
    known = {d["sha256"]: d for d in cfg["documents"] if d.get("sha256")}
    ov = dict(type_overrides or {})
    tf = os.path.join(inp, "_types.json")
    if os.path.exists(tf):
        ov = {**json.load(open(tf, encoding="utf-8")), **ov}
    files = sorted(f for f in os.listdir(inp) if not f.startswith((".", "_", "~$")) and os.path.isfile(os.path.join(inp, f)))
    plan = []
    for f in files:
        path = os.path.join(inp, f)
        c = classify(path)
        if f in ov and ov[f] in TYPES:
            c.update(reader=ov[f], label=TYPES[ov[f]], confidence=1.0, reason="Set by reviewer")
        plan.append((f, path, c))
    # two price-band ads: the English business daily is read, the other edition kept as evidence
    ads = [x for x in plan if x[2]["reader"] == "price_ad"]
    if len(ads) > 1:
        ads.sort(key=lambda x: (not x[2].get("english_paper"), x[0]))
        for x in ads[1:]:
            x[2].update(reader="price_ad_other", label=TYPES["price_ad_other"], reason=x[2]["reason"] + "; second edition – kept as evidence")
    docs, seen = [], {}
    for f, path, c in plan:
        r = c["reader"]
        k = known.get(c["sha256"])
        base = dict(k) if k and k["reader"] == r else dict(tmpl.get(r) or {
            "id": "OTHER", "doc_type": c["label"], "priority": 6 if r in ("none",) else 5, "owner": "Unknown – reviewer to confirm",
            "confidentiality": "Unclassified – treat as confidential", "version_date": None, "access_ts": None, "llm_allowed": False})
        if not k or k["reader"] != r:
            base.update({kk: vv for kk, vv in guess_dates(path, r).items()})
            if r in tmpl:
                for kk in ("version_date", "access_ts"):
                    base.setdefault(kk, None)
                if base.get("doc_type", "").endswith(")") and r in ("rating", "price_ad", "snap_ipomatrix", "snap_chittorgarh"):
                    base["doc_type"] = TYPES[r]
        base["reader"] = r
        did = base["id"]
        seen[did] = seen.get(did, 0) + 1
        if seen[did] > 1:
            did = f"{did}_{seen[did]}"; base["reader"] = "none" if r not in ("price_ad_other",) else r
        base.update(id=did, file=f, path=path, classified_as=c["label"], class_confidence=c["confidence"], class_reason=c["reason"],
                    sha256=c["sha256"])
        docs.append(base)
    present = {d["reader"] for d in docs}
    for r, t in tmpl.items():
        if r not in present and r not in ("price_ad_other",):
            docs.append({**t, "file": None, "path": None, "status": "Missing"})
    order = ["rhp", "nse_info", "nse_postanchor", "price_ad", "price_ad_other", "anchor", "rating", "cme", "policy",
             "snap_ipomatrix", "snap_chittorgarh", "snapshot", "sample_note", "sample_working", "none"]
    docs.sort(key=lambda d: order.index(d["reader"]) if d["reader"] in order else 99)
    return cfg, docs


def load_pack(reader="locator", log=print, inp=None, note_date=None, type_overrides=None, rules_path=None):
    t0 = time.time()
    cfg, plan = plan_pack(inp, type_overrides, log)
    reg = Registry()
    docs, facts, extras, timings, paths = [], [], {}, {}, {}
    prio = {d["id"]: d["priority"] for d in plan}
    known_pack = all(d.get("sha256") in {x.get("sha256") for x in json.load(open(os.path.join(BASE, "config", "sources.json"), encoding="utf-8"))["documents"]}
                     for d in plan if d.get("path"))
    rules_path = rules_path or os.environ.get("IPO_RULES") or os.path.join(BASE, "config", "policy_rules.json")
    if not os.path.exists(rules_path):  # public copy of the code ships example rules only
        rules_path = os.path.join(BASE, "config", "policy_rules_example.json")
    for d in plan:
        path = d.get("path")
        meta = {k: v for k, v in d.items() if k != "path"}
        if not path:
            reg.register_missing(d["id"], d["doc_type"], "File not uploaded"); meta["status"] = "Missing"; docs.append(meta); continue
        paths[d["id"]] = path
        meta["ingested_at"] = NOW(); meta["status"] = "Ingested"
        reg.log("system", "ingest", d["id"], after={"file": d["file"], "sha256": meta["sha256"][:12] + "…", "type": d["classified_as"],
                                                     "classification": d["confidentiality"], "llm_allowed": d["llm_allowed"]},
                reason=d["class_reason"])
        t = time.time()
        rd = d["reader"]
        try:
            if rd == "rhp":
                reg.ingest_pdf(path, "RHP", d["doc_type"], d.get("version_date"), d["owner"], d["confidentiality"])
                if reader == "gemini":
                    from .llm_reader import run_llm_extraction
                    E = run_llm_extraction(reg)
                else:
                    E = run_extraction(reg)
                extras["rhp_extractor"] = E
                facts += rhp_facts(E, d.get("version_date"))
                meta["pages"] = reg.docs["RHP"]["meta"].pages
            elif rd == "nse_info": facts += R.read_nse_info(path, d)
            elif rd == "nse_postanchor": facts += R.read_nse_postanchor(path, d)
            elif rd == "price_ad": facts += R.read_price_ad(path, d)
            elif rd == "anchor":
                f, anchors, mf = R.read_anchor(path, d); facts += f; extras["anchors"], extras["mf_schemes"] = anchors, mf
            elif rd == "rating": facts += R.read_rating(path, d)
            elif rd == "cme": facts += R.read_cme(path, d)
            elif rd == "policy":
                extras["policy"] = ground_rules(path, rules_path)
            elif rd in ("snap_ipomatrix", "snap_chittorgarh"):
                ref = {f.concept: f.value for f in sorted(facts, key=lambda f: -prio.get(f.doc_id, 9)) if f.doc_id in ("AD_FE", "RHP", "NSE_INFO", "NSE_POSTANCHOR") and isinstance(f.value, (int, float))}
                facts += (R.read_snap_ipomatrix if rd == "snap_ipomatrix" else R.read_snap_chittorgarh)(path, d, ref)
            elif rd == "sample_note":
                f, cells = R.read_sample_note(path, d); facts += f; extras["sample_note_cells"] = cells
            elif rd == "sample_working":
                f, info = R.read_sample_working(path, d); facts += f; extras["sample_working_info"] = info
        except Exception as e:  # a reader failure never stops the pack: the document is flagged for manual review
            meta["status"] = "Read error"; meta["error"] = f"{type(e).__name__}: {e}"[:300]
            reg.log("system", "read-error", d["id"], reason=meta["error"])
        timings[d["id"]] = round(time.time() - t, 2)
        meta["facts"] = sum(1 for x in facts if x.doc_id == d["id"])
        docs.append(meta)
        log(f"  {d['id']:<16} {meta['facts']:>3} facts  {timings[d['id']]:>6.2f}s  [{d['classified_as']}; {d['confidentiality']}{'' if d['llm_allowed'] else ', local only'}]")
    if "policy" not in extras:
        extras["policy"] = json.load(open(rules_path, encoding="utf-8"))
        extras["policy"]["no_extract"] = True
    # note date: explicit > known pack > issue opening date > today
    if not note_date:
        if known_pack and cfg.get("note_date"):
            note_date = cfg["note_date"]
        else:
            op = next((f.value for f in facts if f.concept == "issue_open"), None)
            note_date = op if isinstance(op, str) and len(op) == 10 else time.strftime("%Y-%m-%d")
    cfg["note_date"] = note_date
    for f in facts:
        reg.log(f"reader:{f.method}", "fact", f"{f.concept}|{f.period}|{f.doc_id}", after=f.value, reason=f"{f.page}")
    conflicts = detect_conflicts(facts, prio, cfg["note_date"])
    for c in conflicts:
        reg.log("validator", "conflict-raised", c["concept"], after=c["kind"], reason=c["label"])
    return {"cfg": cfg, "reg": reg, "docs": docs, "facts": facts, "conflicts": conflicts, "extras": extras, "paths": paths,
            "timings": timings, "seconds": round(time.time() - t0, 1), "priority": prio, "note_date": note_date, "known_pack": known_pack}
