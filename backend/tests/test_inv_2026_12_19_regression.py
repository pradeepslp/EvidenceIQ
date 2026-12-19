"""Regression test suite for INV-2026-12-19 (Missing Ledger at Northstar Logistics).

Uses all five real test evidence documents in Evidence/:
  - Security Guard.txt (EVD-001)
  - Alex Morgan.txt (EVD-002)
  - CCTV Observation Report.txt (EVD-003)
  - Susan Lee.txt (EVD-004)
  - Inventory Discovery Report.txt (EVD-005)

Verifies ALL SIX expected forensic findings and eliminates every prior false positive.
"""

import os
from pathlib import Path
import sys
import tempfile

_tmp_dir = tempfile.mkdtemp(prefix="evidenceiq_inv1219_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp_dir, 'test_inv.db').as_posix()}"
os.environ["LOCAL_STORAGE_ROOT"] = Path(_tmp_dir, "storage").as_posix()
os.environ["STORAGE_BACKEND"] = "local"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-with-at-least-32-characters-inv1219"
os.environ["AUTH_MODE"] = "local"
os.environ["JOB_WORKER_ENABLED"] = "false"
os.environ["EXTERNAL_AI_ENABLED"] = "false"
os.environ["SUPABASE_URL"] = ""
os.environ["SUPABASE_ANON_KEY"] = ""
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = ""

REPO_ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = REPO_ROOT / "Evidence"
sys.path.insert(0, str(REPO_ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
import pymupdf  # noqa: E402
import pytest  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import engine, init_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.workers.job_worker import process_next_queued_job  # noqa: E402


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{Path(_tmp_dir, 'test_inv.db').as_posix()}")
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", Path(_tmp_dir, "storage").as_posix())
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("JOB_WORKER_ENABLED", "false")
    monkeypatch.setenv("EXTERNAL_AI_ENABLED", "false")
    monkeypatch.setenv("SUPABASE_URL", "")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "")
    get_settings.cache_clear()
    Base.metadata.drop_all(bind=engine)
    init_db(engine)
    yield


@pytest.fixture
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_inv_2026_12_19_accuracy_and_six_expected_findings(client: TestClient):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Northstar Internal Investigations",
            "full_name": "Lead Investigator",
            "email": "investigator@northstar-inv.com",
            "password": "StrongPassword!99",
        },
    ).json()
    token = reg["access_token"]

    case_id = client.post(
        "/api/v1/cases",
        headers=_auth(token),
        json={
            "case_number": "INV-2026-12-19",
            "title": "Missing Ledger at Northstar Logistics",
            "classification": "restricted",
            "allow_external_ai": False,
        },
    ).json()["id"]

    # Upload all 5 real evidence files
    for name in (
        "Security Guard.txt",
        "Alex Morgan.txt",
        "CCTV Observation Report.txt",
        "Susan Lee.txt",
        "Inventory Discovery Report.txt",
    ):
        raw = (EVIDENCE_DIR / name).read_bytes()
        r = client.post(
            f"/api/v1/cases/{case_id}/documents",
            headers=_auth(token),
            files={"file": (name, raw, "text/plain")},
        )
        assert r.status_code == 201, r.text
        job = process_next_queued_job()
        assert job is not None and job.status == "succeeded"

    res = client.post(f"/api/v1/cases/{case_id}/analyze", headers=_auth(token))
    assert res.status_code == 200, res.text

    facts = client.get(f"/api/v1/cases/{case_id}/facts", headers=_auth(token)).json()
    entities = client.get(f"/api/v1/cases/{case_id}/entities", headers=_auth(token)).json()
    findings = client.get(f"/api/v1/cases/{case_id}/findings", headers=_auth(token)).json()

    # --- A. Fact extraction hygiene ---
    # All excerpts verified verbatim
    for f in facts:
        assert f["source_excerpt"]["verified_in_source"] is True
        # No broken lowercase locations ("building at", "office at", "building carrying")
        assert f["location_text"] not in ("building at", "office at", "building carrying")
        # Header lines skipped
        assert not f["statement"].startswith(("Document ID:", "Date:", "Person:", "Witness:", "Role:"))

    # First-person speaker resolved correctly for Alex Morgan's departure (~16:30 on 2026-12-17)
    alex_exit_stmt = next(f for f in facts if "04:30 PM" in f["statement"])
    assert alex_exit_stmt["subject"] == "Alex Morgan"
    assert alex_exit_stmt["predicate"] == "exit"
    assert alex_exit_stmt["event_time_text"] == "2026-12-17 16:30 (~approx)"
    assert alex_exit_stmt["uncertainty_level"] == "approximate"

    # Exact CCTV exit time preserved WITHOUT approx marker
    cctv_exit_stmt = next(f for f in facts if "10:18 AM" in f["statement"])
    assert cctv_exit_stmt["subject"] == "Alex Morgan"
    assert cctv_exit_stmt["predicate"] == "exit"
    assert cctv_exit_stmt["event_time_text"] == "2026-12-17 10:18"
    assert cctv_exit_stmt["uncertainty_level"] == "stated"

    # Unawareness fact properly classified as 'unaware' (NOT factual denial!)
    unaware_stmt = next(f for f in facts if "not aware" in f["statement"].lower())
    assert unaware_stmt["predicate"] == "unaware"

    # --- B. Entity hygiene ---
    person_names = {e["canonical_name"] for e in entities if e["entity_type"] == "PERSON"}
    assert {"Alex Morgan", "Ravi Kumar", "Susan Lee", "Daniel Thomas"}.issubset(person_names)
    for junk in ("Main Entrance", "Finance Executive", "Accounts Manager", "Security Guard"):
        assert junk not in person_names, f"Non-person '{junk}' leaked into PERSON entities!"

    # --- C. Eliminate prior false positives ---
    assert not any(
        f["classification"] == "genuine_contradiction" and "statement_claim" in f["title"]
        for f in findings
    ), "Bogus unawareness vs missing-ledger contradiction must NOT appear!"
    assert not any(
        f["classification"] == "different_person"
        and "Susan Lee" in f["title"]
        and "Alex Morgan" in f["title"]
        for f in findings
    ), "Routine separate entries by Susan Lee and Alex Morgan must NOT be flagged!"

    # --- D. Verify ALL 6 Expected Forensic Findings ---
    # 1. Direct contradiction: Alex Morgan departure time (10:15/10:18 vs ~16:30)
    direct = [f for f in findings if f["classification"] == "genuine_contradiction"]
    assert any("Alex Morgan" in f["title"] and "departure/exit" in f["title"] and "16:30" in f["title"] for f in direct), (
        f"Expected Alex Morgan departure contradiction, got: {[f['title'] for f in direct]}"
    )

    # 2. Potential contradiction: Susan Lee sighting Alex at ~11:30 after 10:15/10:18 exit / no return
    potential = [f for f in findings if f["classification"] == "potential_contradiction"]
    assert any("Alex Morgan" in f["title"] and "11:30" in f["title"] for f in potential), (
        f"Expected Alex Morgan 11:30 sighting potential contradiction, got: {[f['title'] for f in potential]}"
    )

    # 3. Minor timing variation: Alex Morgan morning arrival (09:00 vs 09:03)
    minor = [f for f in findings if f["classification"] == "minor_timing_variation"]
    assert any("Alex Morgan" in f["title"] and "arrival/entry" in f["title"] and "3 min" in f["title"] for f in minor), (
        f"Expected Alex arrival minor timing variation, got: {[f['title'] for f in minor]}"
    )

    # 4. Minor timing variation / corroborated: Alex Morgan exit ~10:15 vs 10:18 (with black backpack!)
    assert any(
        "Alex Morgan" in f["title"]
        and "departure/exit" in f["title"]
        and "3 min" in f["title"]
        and "black backpack" in f["summary"].lower()
        for f in minor
    ), f"Expected Alex exit 10:15/10:18 corroboration with black backpack, got: {[f['title'] for f in minor]}"

    # 5. Minor timing variation: Susan Lee arrival ~11:00 vs 11:05
    assert any("Susan Lee" in f["title"] and "arrival/entry" in f["title"] and "5 min" in f["title"] for f in minor), (
        f"Expected Susan Lee arrival 5 min minor variation, got: {[f['title'] for f in minor]}"
    )

    # 6. Missing / insufficient evidence: unidentified cardholder + unclear CCTV contents
    missing = [f for f in findings if f["classification"] == "missing_evidence"]
    insufficient = [f for f in findings if f["classification"] == "insufficient_evidence"]
    unverified = [f for f in findings if f["classification"] == "unverified_observation"]
    assert any("cardholder" in f["title"].lower() for f in missing), (
        f"Expected missing_evidence for unidentified cardholder, got: {[f['title'] for f in missing]}"
    )
    assert any("contents" in f["title"].lower() for f in insufficient), (
        f"Expected insufficient_evidence for unclear CCTV bag/folder contents, got: {[f['title'] for f in insufficient]}"
    )
    assert any("carried items" in f["title"].lower() for f in unverified), (
        f"Expected unverified_observation for Alex's denied carrying claim vs CCTV limit, got: {[f['title'] for f in unverified]}"
    )

    # --- E. Every finding has valid source excerpts & PDF report matches validated findings ---
    for fn in findings:
        assert fn["is_potential_finding"] is True
        assert len(fn["supporting_document_ids"]) >= 1
        assert len(fn["page_references"]) >= 1
        assert fn["excerpt_a"] is not None and fn["excerpt_a"]["verified_in_source"] is True

    pdf_resp = client.get(f"/api/v1/cases/{case_id}/reports/export?format=pdf", headers=_auth(token))
    assert pdf_resp.status_code == 200
    pdf_doc = pymupdf.open(stream=pdf_resp.content, filetype="pdf")
    pdf_text = "\n".join(p.get_text("text") for p in pdf_doc)
    pdf_doc.close()
    assert "INV-2026-12-19" in pdf_text
    assert "16:30" in pdf_text
    assert "11:30" in pdf_text
    assert "cardholder" in pdf_text.lower()
    assert "black backpack" in pdf_text.lower()
