"""Automated Phase 2 tests: Evidence upload, validation, immutable storage, SHA-256, extraction, and RBAC."""

import hashlib
import io
import os
from pathlib import Path
import stat
import sys
import tempfile
import zipfile

# Isolated DB and private storage before importing app
_tmp_dir = tempfile.mkdtemp(prefix="evidenceiq_p2_")
_storage_dir = Path(_tmp_dir, "storage")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp_dir, 'test_p2.db').as_posix()}"
os.environ["LOCAL_STORAGE_ROOT"] = _storage_dir.as_posix()
os.environ["STORAGE_BACKEND"] = "local"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-with-at-least-32-characters-phase2"
os.environ["AUTH_MODE"] = "local"
os.environ["JOB_WORKER_ENABLED"] = "false"  # Drive jobs deterministically in tests
os.environ["MAX_UPLOAD_SIZE_MB"] = "1"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docx import Document as DocxDocument  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
import pymupdf  # noqa: E402
import pytest  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine, init_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.entities import Document  # noqa: E402
from app.services.storage import LocalImmutableStorage, StorageConflictError  # noqa: E402
from app.workers.job_worker import process_next_queued_job  # noqa: E402


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{Path(_tmp_dir, 'test_p2.db').as_posix()}")
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", _storage_dir.as_posix())
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "1")
    monkeypatch.setenv("JOB_WORKER_ENABLED", "false")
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


def _make_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((72, 72), "Page One: Invoice #INV-7781 issued by Northstar Supply for $42,500.")
    p2 = doc.new_page()
    p2.insert_text((72, 72), "Page Two: Wire transfer approved by Marcus Chen on 2026-08-14.")
    raw = doc.tobytes()
    doc.close()
    return raw


def _make_docx_bytes() -> bytes:
    d = DocxDocument()
    d.add_paragraph("Witness Interview Summary — Section A: Meeting occurred in Room 4B.")
    table = d.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Date"
    table.cell(0, 1).text = "Amount"
    table.cell(1, 0).text = "2026-08-14"
    table.cell(1, 1).text = "$42,500"
    d.add_page_break()
    d.add_paragraph("Section B: Custodian stated invoice was never discussed before September.")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _bootstrap_org_and_case(client: TestClient):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Meridian Forensics",
            "full_name": "Lead Owner",
            "email": "lead@meridian-forensics.com",
            "password": "StrongPassword!99",
        },
    )
    assert reg.status_code == 201, reg.text
    owner_token = reg.json()["access_token"]
    org_id = reg.json()["active_organization"]["id"]

    case_resp = client.post(
        "/api/v1/cases",
        headers=_auth(owner_token),
        json={
            "case_number": "FOR-2026-101",
            "title": "Procurement Wire Audit",
            "classification": "restricted",
            "allow_external_ai": False,
        },
    )
    assert case_resp.status_code == 201, case_resp.text
    case_id = case_resp.json()["id"]
    return org_id, owner_token, case_id


def test_pdf_docx_txt_upload_extraction_integrity_and_download(client: TestClient):
    org_id, token, case_id = _bootstrap_org_and_case(client)

    # 1. Upload real 2-page PDF
    pdf_bytes = _make_pdf_bytes()
    expected_pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    up_pdf = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(token),
        files={"file": ("../../../evil_path/invoice_bundle.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_pdf.status_code == 201, up_pdf.text
    pdf_doc = up_pdf.json()
    assert pdf_doc["original_filename"] == "invoice_bundle.pdf"  # path traversal stripped
    assert pdf_doc["sha256_hash"] == expected_pdf_sha
    assert pdf_doc["status"] == "queued"

    # Run queued extraction job
    job = process_next_queued_job()
    assert job is not None and job.status == "succeeded"

    # Confirm extracted metadata & page-level text
    pdf_after = client.get(f"/api/v1/cases/{case_id}/documents/{pdf_doc['id']}", headers=_auth(token)).json()
    assert pdf_after["status"] == "extracted"
    assert pdf_after["page_count"] == 2
    assert pdf_after["chunk_count"] >= 2

    pages = client.get(f"/api/v1/cases/{case_id}/documents/{pdf_doc['id']}/pages", headers=_auth(token)).json()
    assert len(pages) == 2
    assert pages[0]["page_number"] == 1
    assert "INV-7781" in pages[0]["text_content"]
    assert pages[1]["page_number"] == 2
    assert "Marcus Chen" in pages[1]["text_content"]

    # Download returns byte-for-byte identical original PDF
    dl = client.get(f"/api/v1/cases/{case_id}/documents/{pdf_doc['id']}/download", headers=_auth(token))
    assert dl.status_code == 200
    assert dl.content == pdf_bytes
    assert dl.headers.get("X-Evidence-SHA256") == expected_pdf_sha
    assert dl.headers.get("X-Content-Type-Options") == "nosniff"

    # Integrity verification passes
    ver = client.post(f"/api/v1/cases/{case_id}/documents/{pdf_doc['id']}/verify", headers=_auth(token))
    assert ver.status_code == 200
    assert ver.json()["verified"] is True
    assert ver.json()["actual_sha256"] == expected_pdf_sha

    # 2. Upload real DOCX with page break and table
    docx_bytes = _make_docx_bytes()
    up_docx = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(token),
        files={
            "file": (
                "interview_summary.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up_docx.status_code == 201, up_docx.text
    docx_id = up_docx.json()["id"]
    assert process_next_queued_job().status == "succeeded"

    docx_pages = client.get(f"/api/v1/cases/{case_id}/documents/{docx_id}/pages", headers=_auth(token)).json()
    assert len(docx_pages) == 2
    assert "Room 4B" in docx_pages[0]["text_content"]
    assert "$42,500" in docx_pages[0]["text_content"]  # table content preserved
    assert "never discussed before September" in docx_pages[1]["text_content"]

    # 3. Upload multi-page TXT with form feed separator
    txt_bytes = "Email log page 1: From alice@corp.com\fEmail log page 2: Reply confirming delivery.".encode("utf-8")
    up_txt = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(token),
        files={"file": ("email_log.txt", txt_bytes, "text/plain")},
    )
    assert up_txt.status_code == 201, up_txt.text
    txt_id = up_txt.json()["id"]
    assert process_next_queued_job().status == "succeeded"

    txt_pages = client.get(f"/api/v1/cases/{case_id}/documents/{txt_id}/pages", headers=_auth(token)).json()
    assert len(txt_pages) == 2
    assert "alice@corp.com" in txt_pages[0]["text_content"]
    assert "confirming delivery" in txt_pages[1]["text_content"]

    # 4. Retry extraction works idempotently without modifying original hash
    retry = client.post(f"/api/v1/cases/{case_id}/documents/{txt_id}/retry", headers=_auth(token))
    assert retry.status_code == 200
    assert retry.json()["status"] == "queued"
    assert process_next_queued_job().status == "succeeded"
    jobs = client.get(f"/api/v1/cases/{case_id}/documents/{txt_id}/jobs", headers=_auth(token)).json()
    assert len(jobs) == 2

    # 5. Audit log captures upload, extraction, download, verify, and retry
    audits = client.get(f"/api/v1/organizations/{org_id}/audit-events?limit=100", headers=_auth(token)).json()
    actions = {a["action"] for a in audits}
    assert {
        "document.uploaded",
        "document.extracted",
        "document.downloaded",
        "document.integrity_verified",
        "document.extraction_retried",
    }.issubset(actions)


def test_validation_rejects_bad_types_spoofed_bytes_and_oversized(client: TestClient):
    _org_id, token, case_id = _bootstrap_org_and_case(client)

    # Unsupported extension
    r1 = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(token),
        files={"file": ("script.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert r1.status_code == 400

    # Spoofed PDF (invalid header)
    r2 = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(token),
        files={"file": ("fake.pdf", b"not actually a pdf file", "application/pdf")},
    )
    assert r2.status_code == 400

    # Spoofed DOCX (ZIP missing word/document.xml)
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("hello.txt", "hi")
    r3 = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(token),
        files={"file": ("fake.docx", zbuf.getvalue(), "application/zip")},
    )
    assert r3.status_code == 400

    # Binary bytes disguised as .txt
    r4 = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(token),
        files={"file": ("binary.txt", b"abc\x00\x01\x02def", "text/plain")},
    )
    assert r4.status_code == 400

    # Empty file
    r5 = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(token),
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert r5.status_code == 400

    # Oversized (> 1 MB configured for tests)
    r6 = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(token),
        files={"file": ("huge.txt", b"A" * (1024 * 1024 + 10), "text/plain")},
    )
    assert r6.status_code == 400


def test_immutability_and_tamper_detection(client: TestClient):
    _org_id, token, case_id = _bootstrap_org_and_case(client)

    # Storage adapter itself refuses overwrite
    store = LocalImmutableStorage(str(_storage_dir))
    store.put_once("orgs/test/immutable.txt", b"original", "text/plain")
    with pytest.raises(StorageConflictError):
        store.put_once("orgs/test/immutable.txt", b"modified", "text/plain")

    # Upload real TXT and simulate out-of-band disk tampering -> integrity verify catches it
    up = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(token),
        files={"file": ("memo.txt", b"Original unmodified memo text.", "text/plain")},
    )
    assert up.status_code == 201
    doc_id = up.json()["id"]

    with SessionLocal() as db:
        doc = db.get(Document, doc_id)
        target = Path(get_settings().local_storage_root) / doc.storage_key
        os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
        target.write_bytes(b"TAMPERED memo text!")

    ver = client.post(f"/api/v1/cases/{case_id}/documents/{doc_id}/verify", headers=_auth(token))
    assert ver.status_code == 200
    assert ver.json()["verified"] is False
    assert ver.json()["expected_sha256"] != ver.json()["actual_sha256"]

    # Extraction job also refuses to process tampered evidence!
    failed_job = process_next_queued_job()
    assert failed_job is not None
    assert failed_job.status == "failed"
    assert "SHA-256 integrity mismatch" in (failed_job.last_error or "")


def test_document_permission_checks_and_tenant_isolation(client: TestClient):
    org_id, owner_token, case_id = _bootstrap_org_and_case(client)

    # Owner uploads a document
    doc_id = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(owner_token),
        files={"file": ("report.txt", b"Confidential findings summary.", "text/plain")},
    ).json()["id"]
    process_next_queued_job()

    # Add a viewer assigned to the case, and an unassigned analyst
    viewer_id = client.post(
        f"/api/v1/organizations/{org_id}/members",
        headers=_auth(owner_token),
        json={
            "email": "viewer@meridian-forensics.com",
            "full_name": "Case Viewer",
            "password": "ViewerPassword!12",
            "role": "viewer",
        },
    ).json()["user_id"]
    client.post(
        f"/api/v1/cases/{case_id}/members",
        headers=_auth(owner_token),
        json={"user_id": viewer_id, "role": "viewer"},
    )
    viewer_token = client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@meridian-forensics.com", "password": "ViewerPassword!12"},
    ).json()["access_token"]
    viewer_token = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(viewer_token),
        json={
            "current_password": "ViewerPassword!12",
            "new_password": "ViewerFinal!9999",
            "confirm_password": "ViewerFinal!9999",
        },
    ).json()["access_token"]

    client.post(
        f"/api/v1/organizations/{org_id}/members",
        headers=_auth(owner_token),
        json={
            "email": "unassigned@meridian-forensics.com",
            "full_name": "Unassigned Analyst",
            "password": "AnalystPassword!12",
            "role": "analyst",
        },
    )
    unassigned_token = client.post(
        "/api/v1/auth/login",
        json={"email": "unassigned@meridian-forensics.com", "password": "AnalystPassword!12"},
    ).json()["access_token"]
    unassigned_token = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(unassigned_token),
        json={
            "current_password": "AnalystPassword!12",
            "new_password": "AnalystFinal!999",
            "confirm_password": "AnalystFinal!999",
        },
    ).json()["access_token"]

    # Second org user
    other_org_token = client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Other Org",
            "full_name": "Other Owner",
            "email": "owner@other-org-legal.com",
            "password": "OtherPassword!12",
        },
    ).json()["access_token"]

    # Viewer CAN read, list pages, verify, and download
    assert client.get(f"/api/v1/cases/{case_id}/documents", headers=_auth(viewer_token)).status_code == 200
    assert client.get(f"/api/v1/cases/{case_id}/documents/{doc_id}/pages", headers=_auth(viewer_token)).status_code == 200
    assert client.post(f"/api/v1/cases/{case_id}/documents/{doc_id}/verify", headers=_auth(viewer_token)).status_code == 200
    assert client.get(f"/api/v1/cases/{case_id}/documents/{doc_id}/download", headers=_auth(viewer_token)).status_code == 200

    # Viewer CANNOT upload or retry extraction
    assert (
        client.post(
            f"/api/v1/cases/{case_id}/documents",
            headers=_auth(viewer_token),
            files={"file": ("blocked.txt", b"nope", "text/plain")},
        ).status_code
        == 403
    )
    assert client.post(f"/api/v1/cases/{case_id}/documents/{doc_id}/retry", headers=_auth(viewer_token)).status_code == 403

    # Unassigned same-org user gets 403 on all operations
    assert client.get(f"/api/v1/cases/{case_id}/documents", headers=_auth(unassigned_token)).status_code == 403
    assert client.get(f"/api/v1/cases/{case_id}/documents/{doc_id}/download", headers=_auth(unassigned_token)).status_code == 403

    # Cross-org user gets 404 (no resource existence leak)
    assert client.get(f"/api/v1/cases/{case_id}/documents", headers=_auth(other_org_token)).status_code == 404
    assert client.get(f"/api/v1/cases/{case_id}/documents/{doc_id}/download", headers=_auth(other_org_token)).status_code == 404
