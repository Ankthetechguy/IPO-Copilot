"""Regression tests for the round-3 pack: python -m pytest -q tests"""
import os, pytest
pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(os.path.dirname(__file__), "..", "config", "policy_rules.json"))
                                or len(os.listdir(os.path.join(os.path.dirname(__file__), "..", "data", "inputs"))) < 13,
                                reason="needs the bank's round-3 pack in data/inputs (not included in the public copy)")
from ipo_copilot.pack import load_pack
from ipo_copilot.engine import run_engine
from ipo_copilot.reconcile import reconcile
from ipo_copilot.exceptions2 import build_exceptions

CLEAN = {"version": 1, "overrides": {}, "resolutions": {}, "approvals": {}, "comments": [], "history": [], "bank_inputs": {}, "policy_version_confirmed": False}


@pytest.fixture(scope="module")
def run():
    P = load_pack(log=lambda *a: None)
    R = run_engine(P, dict(CLEAN))
    return P, R


def metric(R, name):
    return next(m for m in R["metrics"] if m["metric"] == name)


def test_every_fact_is_cited(run):
    P, _ = run
    assert all(f.page for f in P["facts"])


def test_published_figures_reproduced(run):
    _, R = run
    assert round(metric(R, "P/E at upper band")["result"], 2) == 78.83
    assert round(metric(R, "Market cap at upper band")["result"], 2) == 4009.75
    assert not [c for c in R["calcs"] + R["metrics"] if c["check_vs_disclosed"] == "Mismatch"]


def test_conflicts_raised_not_chosen(run):
    P, _ = run
    keys = {(c["concept"], c["period"]) for c in P["conflicts"]}
    assert ("pat_fy26_cr", "FY26") in keys and ("existing_cme_cr", "Offer") in keys
    assert all(c["status"] == "Open" for c in P["conflicts"])


def test_headroom_and_policy(run):
    _, R = run
    assert round(R["limits"][0]["headroom_cr"], 2) == 20.20
    assert all(p.get("grounded") for p in R["policy"])
    assert "BLOCKED" in R["conclusion"]


def test_reviewer_override_flows_through(run):
    P, _ = run
    st = dict(CLEAN, bank_inputs={"proposed_investment_cr": {"value": 500.0}})
    R = run_engine(P, st)
    assert round(R["limits"][0]["headroom_cr"], 2) == 115.20


def test_confidential_never_llm(run):
    P, _ = run
    for d in P["docs"]:
        if d["confidentiality"].startswith("Confidential"):
            assert not d["llm_allowed"]


def test_no_personal_data_in_outputs(run):
    P, R = run
    ex = build_exceptions(P, R, reconcile(P, R))
    assert any(e["type"] == "Data protection" for e in ex)
    assert all("address" not in str(b).lower() for b in R["sections"]["board"]["items"])
