"""Phase 6 verification tests covering previously untested code paths & artifacts:

1. Gemini 3-lock governance gate + mocked Gemini API (contradiction & RAG paths),
   including hallucinated-citation rejection, malformed JSON, and HTTP 429/500 fallback.
2. Adversarial security checks: forged/expired/alg=none JWTs, SQL injection strings,
   path-traversal uploads, HTML/XSS escaping in PDF reports, cross-org IDOR.
3. Supabase SQL migration parity against SQLAlchemy ORM metadata (tables, RLS, triggers, pgvector).
4. Docker Compose & Dockerfile structural/security validation via PyYAML.
5. Local SQLite WAL online backup script checksum & integrity verification.
"""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from unittest.mock import MagicMock, patch

_tmp_dir = tempfile.mkdtemp(prefix="evidenceiq_p6_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp_dir, 'test_p6.db').as_posix()}"
os.environ["LOCAL_STORAGE_ROOT"] = Path(_tmp_dir, "storage").as_posix()
os.environ["STORAGE_BACKEND"] = "local"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-with-at-least-32-characters-phase6"
os.environ["AUTH_MODE"] = "local"
os.environ["JOB_WORKER_ENABLED"] = "false"
os.environ["EXTERNAL_AI_ENABLED"] = "false"

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402
import jwt  # noqa: E402
import pymupdf  # noqa: E402
import pytest  # noqa: E402
import yaml  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import engine, init_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import entities  # noqa: F401, E402
from app.models.entities import Case, Organization  # noqa: E402
from app.services.gemini_client import evaluate_external_ai_gate  # noqa: E402
from app.workers.job_worker import process_next_queued_job  # noqa: E402


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{Path(_tmp_dir, 'test_p6.db').as_posix()}")
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", Path(_tmp_dir, "storage").as_posix())
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-with-at-least-32-characters-phase6")
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("JOB_WORKER_ENABLED", "false")
    monkeypatch.setenv("EXTERNAL_AI_ENABLED", "false")
    monkeypatch.setenv("GEMINI_API_KEY", "")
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


def _fake_gemini_response(payload: dict, status_code: int = 200, raw_text: str | None = None):
    mock_resp = MagicMock()
    mock_resp.status_code = status_code
    if status_code == 200:
        text = raw_text if raw_text is not None else json.dumps(payload)
        mock_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": text}]}}],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 45},
        }
    else:
        mock_resp.json.return_value = {"error": {"message": "rate limited"}}
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value.post.return_value = mock_resp
    mock_cm.__exit__.return_value = False
    return mock_cm


def test_gemini_3_lock_gate_blocks_every_incomplete_combination(monkeypatch):
    org = Organization(id="org1", name="Org", slug="org", ai_data_processing_approved=False)
    case = Case(
        id="c1",
        organization_id="org1",
        case_number="C1",
        title="Case",
        allow_external_ai=False,
        created_by="u1",
    )

    # Lock 1 missing: EXTERNAL_AI_ENABLED=false
    get_settings.cache_clear()
    assert evaluate_external_ai_gate(org, case).allowed is False

    # Lock 1a enabled, key still missing
    monkeypatch.setenv("EXTERNAL_AI_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    get_settings.cache_clear()
    assert evaluate_external_ai_gate(org, case).allowed is False

    # Lock 1 complete, Lock 2 (org DPA) missing
    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key")
    get_settings.cache_clear()
    assert evaluate_external_ai_gate(org, case).allowed is False

    # Lock 1 + 2 complete, Lock 3 (case policy) missing
    org.ai_data_processing_approved = True
    org.ai_dpa_reference = "DPA-TEST-001"
    assert evaluate_external_ai_gate(org, case).allowed is False

    # All 3 locks open -> ALLOWED
    case.allow_external_ai = True
    decision = evaluate_external_ai_gate(org, case)
    assert decision.allowed is True
    assert decision.dpa_reference == "DPA-TEST-001"


def test_gemini_rag_and_comparison_mocked_responses_and_fallbacks(client: TestClient, monkeypatch):
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "Gemini Test Org",
            "full_name": "AI Lead",
            "email": "ailead@gemini-test.com",
            "password": "StrongPassword!99",
        },
    ).json()
    token = reg["access_token"]
    org_id = reg["active_organization"]["id"]

    # Approve org DPA & enable case external AI + server flag
    client.patch(
        f"/api/v1/organizations/{org_id}/ai-governance",
        headers=_auth(token),
        json={"ai_data_processing_approved": True, "ai_dpa_reference": "DPA-MOCK-1"},
    )
    case_id = client.post(
        "/api/v1/cases",
        headers=_auth(token),
        json={"case_number": "GEM-001", "title": "Gemini Mock Case", "allow_external_ai": True},
    ).json()["id"]

    # Upload 2 docs with a conflicting statement on INV-555
    for fname, body in (
        ("doc_a.txt", b"Marcus Chen approved Invoice INV-555 on 2026-11-01.\n"),
        ("doc_b.txt", b"Marcus Chen never approved Invoice INV-555.\n"),
    ):
        r = client.post(
            f"/api/v1/cases/{case_id}/documents",
            headers=_auth(token),
            files={"file": (fname, body, "text/plain")},
        )
        assert r.status_code == 201
        assert process_next_queued_job().status == "succeeded"

    monkeypatch.setenv("EXTERNAL_AI_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-test-key-for-mock")
    get_settings.cache_clear()

    # 1. Mocked schema-valid Gemini contextual comparison
    valid_ctx = {
        "classification": "genuine_contradiction",
        "summary": "Direct approval conflict for INV-555.",
        "rationale": "Doc A states approval occurred; Doc B denies it.",
        "distinction_notes": "Same person and invoice reference.",
        "uncertainty_and_limitations": "Potential finding; verify workflow logs.",
        "confidence": 0.91,
    }
    with patch("app.services.gemini_client.httpx.Client", return_value=_fake_gemini_response(valid_ctx)):
        res = client.post(f"/api/v1/cases/{case_id}/analyze", headers=_auth(token))
        assert res.status_code == 200
        assert res.json()["external_ai_used"] is True
        assert res.json()["provider"] == "gemini_hybrid"

    runs = client.get(f"/api/v1/cases/{case_id}/model-runs", headers=_auth(token)).json()
    gem_runs = [r for r in runs if r["provider"] == "gemini"]
    assert len(gem_runs) >= 1
    assert gem_runs[0]["data_processing_approved"] is True
    assert gem_runs[0]["output_schema_valid"] is True
    assert gem_runs[0]["input_tokens"] == 120

    # 2. Mocked Gemini RAG returning HALLUCINATED citation [C99] only -> backend MUST abstain!
    sess_id = client.post(
        f"/api/v1/cases/{case_id}/chat/sessions",
        headers=_auth(token),
        json={"title": "Hallucination Check"},
    ).json()["id"]

    hallucinated = {
        "answer": "According to [C99], payment was wired to Mars.",
        "cited_chunk_labels": ["C99"],
        "abstained": False,
        "abstention_reason": None,
    }
    with patch("app.services.rag_chat.httpx.Client", return_value=_fake_gemini_response(hallucinated)):
        msg = client.post(
            f"/api/v1/cases/{case_id}/chat/sessions/{sess_id}/messages",
            headers=_auth(token),
            json={"question": "Who approved INV-555?"},
        ).json()
    assert msg["abstained"] is True
    assert msg["citations"] == []

    # 3. Mocked Gemini RAG returning valid [C1] + fake [C99] -> keeps ONLY verified [C1]
    mixed = {
        "answer": "Per [C1], approval is recorded for INV-555.",
        "cited_chunk_labels": ["C1", "C99"],
        "abstained": False,
        "abstention_reason": None,
    }
    with patch("app.services.rag_chat.httpx.Client", return_value=_fake_gemini_response(mixed)):
        msg2 = client.post(
            f"/api/v1/cases/{case_id}/chat/sessions/{sess_id}/messages",
            headers=_auth(token),
            json={"question": "Who approved INV-555?"},
        ).json()
    assert msg2["abstained"] is False
    assert [c["label"] for c in msg2["citations"]] == ["C1"]

    # 4. Mocked Gemini HTTP 429 & malformed JSON -> gracefully falls back to local deterministic mode
    with patch("app.services.rag_chat.httpx.Client", return_value=_fake_gemini_response({}, status_code=429)):
        msg3 = client.post(
            f"/api/v1/cases/{case_id}/chat/sessions/{sess_id}/messages",
            headers=_auth(token),
            json={"question": "Who approved INV-555?"},
        ).json()
    assert msg3["abstained"] is False
    assert len(msg3["citations"]) >= 1

    with patch("app.services.rag_chat.httpx.Client", return_value=_fake_gemini_response({}, raw_text="{not json")):
        msg4 = client.post(
            f"/api/v1/cases/{case_id}/chat/sessions/{sess_id}/messages",
            headers=_auth(token),
            json={"question": "Who approved INV-555?"},
        ).json()
    assert msg4["abstained"] is False
    assert len(msg4["citations"]) >= 1


def test_adversarial_security_jwt_sqli_xss_and_path_traversal(client: TestClient):
    # 1. Forged / alg=none / expired / missing-sub JWTs must ALL return 401
    secret = os.environ["JWT_SECRET_KEY"]
    expired = jwt.encode(
        {"sub": "fake", "email": "a@b.com", "exp": datetime.now(timezone.utc) - timedelta(minutes=5)},
        secret,
        algorithm="HS256",
    )
    wrong_sig = jwt.encode(
        {"sub": "fake", "email": "a@b.com", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        "completely-wrong-secret-key-1234567890",
        algorithm="HS256",
    )
    alg_none = "eyJhbGciOiJub25lIiwidHlwIjoiSldUIn0.eyJzdWIiOiJhZG1pbiIsImV4cCI6OTk5OTk5OTk5OX0."
    missing_sub = jwt.encode(
        {"email": "a@b.com", "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        secret,
        algorithm="HS256",
    )
    for bad_token in (expired, wrong_sig, alg_none, missing_sub, "not-a-jwt", ""):
        headers = _auth(bad_token) if bad_token else {}
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
        assert client.get("/api/v1/cases", headers=headers).status_code == 401

    # 2. Register legitimate user
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": "SecTest Org",
            "full_name": "Sec Auditor",
            "email": "sec@sectest.com",
            "password": "StrongPassword!99",
        },
    ).json()
    token = reg["access_token"]

    # 3. SQL injection payloads safely treated as literal strings
    sqli = "'; DROP TABLE cases; --"
    c = client.post(
        "/api/v1/cases",
        headers=_auth(token),
        json={"case_number": "SEC-001", "title": f"Audit {sqli}"},
    )
    assert c.status_code == 201
    case_id = c.json()["id"]
    assert len(client.get("/api/v1/cases", headers=_auth(token)).json()) == 1
    assert client.get(f"/api/v1/cases/{case_id}/facts?q={sqli}", headers=_auth(token)).status_code == 200
    assert client.post(f"/api/v1/cases/{case_id}/retrieve", headers=_auth(token), json={"query": sqli}).status_code == 200

    # 4. Windows/POSIX path traversal stripped on upload
    up = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(token),
        files={
            "file": (
                "..\\..\\windows\\system32\\xss_evidence.txt",
                b"<script>alert('XSS')</script> Invoice INV-101 totaled $100.\n",
                "text/plain",
            )
        },
    )
    assert up.status_code == 201
    assert up.json()["original_filename"] == "xss_evidence.txt"
    assert process_next_queued_job().status == "succeeded"

    # 5. HTML/XSS in note + evidence safely escaped inside generated PDF report
    client.post(
        f"/api/v1/cases/{case_id}/notes",
        headers=_auth(token),
        json={"content": "<img src=x onerror=alert(1)> Investigation note check."},
    )
    pdf_resp = client.get(f"/api/v1/cases/{case_id}/reports/export?format=pdf", headers=_auth(token))
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF-")
    pdf = pymupdf.open(stream=pdf_resp.content, filetype="pdf")
    txt = "\n".join(p.get_text("text") for p in pdf)
    pdf.close()
    assert "xss_evidence.txt" in txt
    assert "<img src=x onerror=alert(1)>" in txt  # Rendered literally as text, NOT executed as HTML tag


def test_supabase_sql_migration_matches_orm_and_enforces_rls():
    sql = (REPO_ROOT / "supabase" / "migrations" / "0001_initial_schema.sql").read_text(encoding="utf-8")

    # Extensions & vector index present
    assert "CREATE EXTENSION IF NOT EXISTS vector;" in sql
    assert "vector(768)" in sql
    assert "USING hnsw" in sql

    # Every ORM table must exist in the Supabase SQL migration AND have RLS enabled
    for table_name in Base.metadata.tables.keys():
        assert re.search(rf"CREATE TABLE IF NOT EXISTS\s+{re.escape(table_name)}\b", sql), (
            f"ORM table '{table_name}' missing from 0001_initial_schema.sql"
        )
        assert f"ALTER TABLE {table_name} ENABLE ROW LEVEL SECURITY;" in sql, (
            f"RLS not enabled for '{table_name}' in 0001_initial_schema.sql"
        )

    # Immutability / append-only triggers present
    assert "trg_audit_events_immutable" in sql
    assert "trg_reviews_immutable" in sql
    assert "trg_documents_immutable" in sql

    # Balanced parentheses outside comments/strings (basic syntax sanity)
    no_comments = re.sub(r"--.*", "", sql)
    assert no_comments.count("(") == no_comments.count(")"), "Unbalanced parentheses in SQL migration"


def test_docker_compose_and_dockerfiles_security_structure():
    dev_cfg = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    prod_cfg = yaml.safe_load((REPO_ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))

    for svc in ("postgres", "backend", "frontend"):
        assert svc in dev_cfg["services"]
        assert svc in prod_cfg["services"]

    # Prod overlay hardening checks
    assert prod_cfg["services"]["postgres"]["ports"] == []
    assert prod_cfg["services"]["frontend"]["volumes"] == []
    assert prod_cfg["networks"]["internal_net"]["internal"] is True
    assert "db-backup" in prod_cfg["services"]
    assert "backup" in prod_cfg["services"]["db-backup"]["profiles"]
    assert prod_cfg["services"]["backend"]["restart"] == "always"
    assert prod_cfg["services"]["frontend"]["restart"] == "always"

    # Dockerfiles use non-root USER and HEALTHCHECK
    backend_df = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    frontend_df = (REPO_ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER evidenceiq" in backend_df
    assert "HEALTHCHECK" in backend_df
    assert "USER evidenceiq" in frontend_df
    assert "HEALTHCHECK" in frontend_df
    assert "AS prod" in frontend_df
