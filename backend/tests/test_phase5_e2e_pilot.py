"""End-to-end pilot verification suite (Phase 5).

Tests the complete user journey:
  Create organization -> Create case -> Upload PDF/DOCX/TXT -> Extract ->
  Extract facts -> Detect potential contradictions & non-contradictions ->
  Ask cited AI questions (+ abstention) -> Review findings -> Export PDF/MD/JSON.

Also verifies:
  - Security headers (CSP, Permissions-Policy, nosniff, DENY, Request-ID)
  - Processing failure recovery (stale 'running' job & failed job retry)
  - Ops metrics RBAC (admin only)
  - SQLite online backup integrity
"""

from datetime import datetime, timedelta, timezone
import hashlib
import io
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

_tmp_dir = tempfile.mkdtemp(prefix="evidenceiq_p5_")
_db_path = Path(_tmp_dir, "test_p5.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_db_path.as_posix()}"
os.environ["LOCAL_STORAGE_ROOT"] = Path(_tmp_dir, "storage").as_posix()
os.environ["STORAGE_BACKEND"] = "local"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-with-at-least-32-characters-phase5"
os.environ["AUTH_MODE"] = "local"
os.environ["JOB_WORKER_ENABLED"] = "false"
os.environ["EXTERNAL_AI_ENABLED"] = "false"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docx import Document as DocxDocument  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import pymupdf  # noqa: E402
import pytest  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine, init_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.entities import ProcessingJob  # noqa: E402
from app.workers.job_worker import process_next_queued_job  # noqa: E402


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{_db_path.as_posix()}")
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", Path(_tmp_dir, "storage").as_posix())
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("JOB_WORKER_ENABLED", "false")
    monkeypatch.setenv("EXTERNAL_AI_ENABLED", "false")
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


def _make_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        p = doc.new_page()
        p.insert_text((50, 72), text)
    raw = doc.tobytes()
    doc.close()
    return raw


def _make_docx(paragraphs: list[str]) -> bytes:
    d = DocxDocument()
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_full_end_to_end_pilot_workflow(client: TestClient):
    # 1. Create organization
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Apex Pilot Forensics",
            "full_name": "Pilot Lead",
            "email": "lead@apex-pilot.com",
            "password": "StrongPassword!99",
        },
    )
    assert reg.status_code == 201, reg.text
    owner_token = reg.json()["access_token"]
    org_id = reg.json()["active_organization"]["id"]

    # Security headers & X-Request-ID present on responses
    assert reg.headers.get("X-Content-Type-Options") == "nosniff"
    assert reg.headers.get("X-Frame-Options") == "DENY"
    assert reg.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "default-src 'none'" in (reg.headers.get("Content-Security-Policy") or "")
    assert "camera=()" in (reg.headers.get("Permissions-Policy") or "")
    assert reg.headers.get("X-Request-ID")

    # 2. Create case
    case_resp = client.post(
        "/api/v1/cases",
        headers=_auth(owner_token),
        json={
            "case_number": "PILOT-2026-001",
            "title": "Vendor Billing Integrity Pilot",
            "description": "End-to-end controlled pilot verification case.",
            "classification": "restricted",
            "allow_external_ai": False,
        },
    )
    assert case_resp.status_code == 201
    case_id = case_resp.json()["id"]

    # 3. Upload PDF, DOCX, TXT evidence files
    pdf_bytes = _make_pdf([
        "Invoice INV-9001 issued by Horizon Tech for $25,000 on 2026-10-05.",
        "Director Elena Alvarez approved INV-9001 on 2026-10-05 in Room 2A.",
    ])
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    docx_bytes = _make_docx([
        "Audit finding: Invoice INV-9001 totaled $31,500 on 2026-10-05.",
        "Separate Invoice INV-9002 issued by Horizon Tech for $8,200 on 2026-10-12.",
    ])
    txt_bytes = b"Ledger entry confirms Invoice INV-9001 paid for $25,000 on 2026-10-05.\n"

    uploaded_ids = []
    for fname, raw, mime in (
        ("invoice_9001.pdf", pdf_bytes, "application/pdf"),
        (
            "audit_review.docx",
            docx_bytes,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        ("ledger.txt", txt_bytes, "text/plain"),
    ):
        u = client.post(
            f"/api/v1/cases/{case_id}/documents",
            headers=_auth(owner_token),
            files={"file": (fname, raw, mime)},
        )
        assert u.status_code == 201, u.text
        uploaded_ids.append(u.json()["id"])
        job = process_next_queued_job()
        assert job is not None and job.status == "succeeded"

    # 4. Extract facts & detect potential contradictions
    analyze = client.post(f"/api/v1/cases/{case_id}/analyze", headers=_auth(owner_token))
    assert analyze.status_code == 200, analyze.text
    assert analyze.json()["facts_extracted"] >= 4

    findings = client.get(f"/api/v1/cases/{case_id}/findings", headers=_auth(owner_token)).json()
    contradictions = [f for f in findings if f["classification"] == "genuine_contradiction"]
    assert any("25,000" in c["title"] and "31,500" in c["title"] for c in contradictions)
    assert not any("INV-9002" in c["title"] for c in contradictions)

    # 5. Ask cited AI question (+ ungrounded abstention)
    sess_id = client.post(
        f"/api/v1/cases/{case_id}/chat/sessions",
        headers=_auth(owner_token),
        json={"title": "Pilot Q&A"},
    ).json()["id"]
    ans = client.post(
        f"/api/v1/cases/{case_id}/chat/sessions/{sess_id}/messages",
        headers=_auth(owner_token),
        json={"question": "What amount was reported for Invoice INV-9001?"},
    ).json()
    assert ans["abstained"] is False
    assert len(ans["citations"]) >= 1
    assert all(c["verified_in_source"] is True for c in ans["citations"])

    abstain = client.post(
        f"/api/v1/cases/{case_id}/chat/sessions/{sess_id}/messages",
        headers=_auth(owner_token),
        json={"question": "What was the satellite launch trajectory in 1998?"},
    ).json()
    assert abstain["abstained"] is True
    assert abstain["citations"] == []

    # 6. Review finding (append-only) & add investigator note
    target_finding_id = contradictions[0]["id"]
    rev = client.post(
        f"/api/v1/cases/{case_id}/findings/{target_finding_id}/reviews",
        headers=_auth(owner_token),
        json={
            "decision": "escalated",
            "rationale": "Escalate $6,500 variance on INV-9001 to Controller for bank reconciliation.",
        },
    )
    assert rev.status_code == 201
    assert rev.json()["new_status"] == "escalated"

    note = client.post(
        f"/api/v1/cases/{case_id}/notes",
        headers=_auth(owner_token),
        json={
            "content": "Verified original invoice PDF hash prior to escalation.",
            "linked_document_id": uploaded_ids[0],
            "page_number": 1,
        },
    )
    assert note.status_code == 201

    # 7. Export PDF, Markdown, and JSON reports
    pdf_rep = client.get(f"/api/v1/cases/{case_id}/reports/export?format=pdf", headers=_auth(owner_token))
    assert pdf_rep.status_code == 200
    assert pdf_rep.headers["content-type"] == "application/pdf"
    assert pdf_rep.content.startswith(b"%PDF-")

    # Parse generated PDF back to verify key forensic content is actually rendered
    pdf_doc = pymupdf.open(stream=pdf_rep.content, filetype="pdf")
    full_pdf_text = "\n".join(page.get_text("text") for page in pdf_doc)
    pdf_doc.close()
    assert "PILOT-2026-001" in full_pdf_text
    assert "NOT PROVEN FACTS" in full_pdf_text.upper()
    assert "invoice_9001.pdf" in full_pdf_text
    assert pdf_sha[:24] in full_pdf_text
    assert "escalated" in full_pdf_text.lower()
    assert "Controller" in full_pdf_text

    md_rep = client.get(f"/api/v1/cases/{case_id}/reports/export?format=markdown", headers=_auth(owner_token))
    assert md_rep.status_code == 200
    assert pdf_sha in md_rep.text
    assert "POTENTIAL FINDINGS ONLY" in md_rep.text.upper()

    json_rep = client.get(f"/api/v1/cases/{case_id}/reports/export?format=json", headers=_auth(owner_token))
    assert json_rep.status_code == 200
    jdata = json_rep.json()
    assert jdata["case"]["case_number"] == "PILOT-2026-001"
    assert jdata["summary"]["document_count"] == 3
    assert jdata["summary"]["reviewed_findings"] >= 1
    assert any(d["sha256_hash"] == pdf_sha for d in jdata["evidence_manifest"])

    # 8. Audit event history contains report.exported + full custody lifecycle
    audits = client.get(f"/api/v1/organizations/{org_id}/audit-events?limit=100", headers=_auth(owner_token)).json()
    actions = {a["action"] for a in audits}
    assert {
        "org.registered",
        "case.created",
        "document.uploaded",
        "document.extracted",
        "case.intelligence_analyzed",
        "chat.question_answered",
        "finding.reviewed",
        "case.note_added",
        "report.exported",
    }.issubset(actions)

    # 9. Cross-org user cannot export Case report
    other_tok = client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Outside Corp",
            "full_name": "Outsider",
            "email": "out@outside-corp.com",
            "password": "OtherPassword!99",
        },
    ).json()["access_token"]
    assert client.get(f"/api/v1/cases/{case_id}/reports/export?format=pdf", headers=_auth(other_tok)).status_code == 404


def test_stale_job_recovery_failed_retry_metrics_and_sqlite_backup(client: TestClient):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Recovery Test Org",
            "full_name": "Ops Owner",
            "email": "ops@recovery-test.com",
            "password": "StrongPassword!99",
        },
    ).json()
    owner_token = reg["access_token"]
    org_id = reg["active_organization"]["id"]

    case_id = client.post(
        "/api/v1/cases",
        headers=_auth(owner_token),
        json={"case_number": "REC-001", "title": "Failure Recovery Test"},
    ).json()["id"]

    up = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(owner_token),
        files={"file": ("recover_me.txt", b"Recovered extraction content.", "text/plain")},
    ).json()
    job_id = up["latest_job"]["id"]

    # Simulate worker crash leaving job stuck in 'running' 10 minutes ago
    with SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        job.status = "running"
        job.started_at = datetime.now(timezone.utc) - timedelta(minutes=10)
        db.commit()

    rec = client.post("/api/v1/ops/recover-stale-jobs", headers=_auth(owner_token))
    assert rec.status_code == 200
    assert rec.json()["recovered_jobs"] == 1

    # Recovered job now succeeds cleanly
    done_job = process_next_queued_job()
    assert done_job is not None and done_job.status == "succeeded"

    # Simulate failed job -> explicit retry endpoint resets & completes it
    with SessionLocal() as db:
        job = db.get(ProcessingJob, job_id)
        job.status = "dead_letter"
        job.attempts = 3
        job.last_error = "Simulated transient failure"
        db.commit()

    retried = client.post(f"/api/v1/cases/{case_id}/jobs/{job_id}/retry", headers=_auth(owner_token))
    assert retried.status_code == 200
    assert retried.json()["status"] == "queued"
    assert retried.json()["attempts"] == 0
    assert process_next_queued_job().status == "succeeded"

    # Ops metrics allowed for owner, denied for viewer
    m_ok = client.get("/api/v1/ops/metrics", headers=_auth(owner_token))
    assert m_ok.status_code == 200
    assert m_ok.json()["database"]["healthy"] is True
    assert m_ok.json()["organization_scope_counts"]["documents"] == 1

    client.post(
        f"/api/v1/organizations/{org_id}/members",
        headers=_auth(owner_token),
        json={
            "email": "viewer@recovery-test.com",
            "full_name": "Viewer",
            "password": "ViewerPassword!12",
            "role": "viewer",
        },
    )
    viewer_tok = client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@recovery-test.com", "password": "ViewerPassword!12"},
    ).json()["access_token"]
    assert client.get("/api/v1/ops/metrics", headers=_auth(viewer_tok)).status_code == 403
    assert client.post("/api/v1/ops/recover-stale-jobs", headers=_auth(viewer_tok)).status_code == 403

    # Verify SQLite online backup produces readable, consistent snapshot
    backup_file = Path(_tmp_dir, "backup_verify.db")
    live_db_path = engine.url.database
    src = sqlite3.connect(str(live_db_path))
    dst = sqlite3.connect(str(backup_file))
    src.backup(dst)
    dst.close()
    src.close()

    chk = sqlite3.connect(str(backup_file))
    count = chk.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    chk.close()
    assert count == 1
