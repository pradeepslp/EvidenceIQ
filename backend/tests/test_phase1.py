"""Automated Phase 1 tests: health, DB, auth, roles, RBAC, tenant isolation, and cases."""

import os
from pathlib import Path
import sys
import tempfile

# Configure isolated temporary SQLite database before importing app modules
_tmp_dir = tempfile.mkdtemp(prefix="evidenceiq_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp_dir, 'test.db').as_posix()}"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-with-at-least-32-characters-12345"
os.environ["AUTH_MODE"] = "local"
os.environ["EXTERNAL_AI_ENABLED"] = "false"
os.environ["SUPABASE_URL"] = ""
os.environ["SUPABASE_ANON_KEY"] = ""
os.environ["SUPABASE_SERVICE_ROLE_KEY"] = ""

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
import pytest  # noqa: E402

from app.db.base import Base  # noqa: E402
from app.db.session import engine, init_db  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture(autouse=True)
def reset_database():
    Base.metadata.drop_all(bind=engine)
    init_db(engine)
    yield


@pytest.fixture
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


def _register(client: TestClient, org_name: str, full_name: str, email: str, password: str = "StrongPass!99"):
    return client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": org_name,
            "organization_description": f"Forensic unit for {org_name}",
            "full_name": full_name,
            "email": email,
            "password": password,
        },
    )


def _auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_health_and_database_connection(client: TestClient):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["database"]["status"] == "ok"
    assert "sqlite:connected" in data["database"]["detail"]
    assert data["external_ai_enabled"] is False
    # Security headers present
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"

    # Versioned health endpoint also works
    resp_v1 = client.get("/api/v1/health")
    assert resp_v1.status_code == 200
    assert resp_v1.json()["status"] == "ok"


def test_register_login_and_me(client: TestClient):
    reg = _register(client, "Acme Forensics", "Alice Lead", "alice@acme-forensics.com")
    assert reg.status_code == 201, reg.text
    body = reg.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "alice@acme-forensics.com"
    assert body["user"]["memberships"][0]["role"] == "owner"
    assert body["active_organization"]["ai_data_processing_approved"] is False

    # Duplicate email rejected
    dup = _register(client, "Another Org", "Alice Two", "ALICE@acme-forensics.com")
    assert dup.status_code == 409

    # Wrong password rejected
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@acme-forensics.com", "password": "wrong-password"},
    )
    assert bad_login.status_code == 401

    # Valid login succeeds
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "alice@acme-forensics.com", "password": "StrongPass!99"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]

    # /me requires valid token
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers=_auth_header("invalid.jwt.token")).status_code == 401

    me = client.get("/api/v1/auth/me", headers=_auth_header(token))
    assert me.status_code == 200
    assert me.json()["full_name"] == "Alice Lead"


def test_roles_member_management_and_case_authorization(client: TestClient):
    org_a = _register(client, "Sentinel Legal", "Owner A", "owner@sentinel-legal.com").json()
    org_b = _register(client, "Beacon Corp", "Owner B", "owner@beacon-corp.com").json()

    org_a_id = org_a["active_organization"]["id"]
    token_a = org_a["access_token"]
    token_b = org_b["access_token"]

    # Cross-org access to org A metadata & members is denied
    assert client.get(f"/api/v1/organizations/{org_a_id}", headers=_auth_header(token_b)).status_code == 403
    assert client.get(f"/api/v1/organizations/{org_a_id}/members", headers=_auth_header(token_b)).status_code == 403

    # Add an analyst and a viewer to Org A
    analyst_resp = client.post(
        f"/api/v1/organizations/{org_a_id}/members",
        headers=_auth_header(token_a),
        json={
            "email": "analyst@sentinel-legal.com",
            "full_name": "Sam Analyst",
            "password": "AnalystPass!123",
            "role": "analyst",
        },
    )
    assert analyst_resp.status_code == 201, analyst_resp.text
    analyst_user_id = analyst_resp.json()["user_id"]

    viewer_resp = client.post(
        f"/api/v1/organizations/{org_a_id}/members",
        headers=_auth_header(token_a),
        json={
            "email": "viewer@sentinel-legal.com",
            "full_name": "Pat Viewer",
            "password": "ViewerPass!123",
            "role": "viewer",
        },
    )
    assert viewer_resp.status_code == 201

    analyst_token = client.post(
        "/api/v1/auth/login",
        json={"email": "analyst@sentinel-legal.com", "password": "AnalystPass!123"},
    ).json()["access_token"]
    analyst_token = client.post(
        "/api/v1/auth/change-password",
        headers=_auth_header(analyst_token),
        json={
            "current_password": "AnalystPass!123",
            "new_password": "AnalystFinal!999",
            "confirm_password": "AnalystFinal!999",
        },
    ).json()["access_token"]
    viewer_token = client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@sentinel-legal.com", "password": "ViewerPass!123"},
    ).json()["access_token"]
    viewer_token = client.post(
        "/api/v1/auth/change-password",
        headers=_auth_header(viewer_token),
        json={
            "current_password": "ViewerPass!123",
            "new_password": "ViewerFinal!999",
            "confirm_password": "ViewerFinal!999",
        },
    ).json()["access_token"]

    # Non-admins cannot add org members or view audit logs
    assert (
        client.post(
            f"/api/v1/organizations/{org_a_id}/members",
            headers=_auth_header(analyst_token),
            json={
                "email": "x@sentinel-legal.com",
                "full_name": "No Perm",
                "password": "Password!123",
                "role": "viewer",
            },
        ).status_code
        == 403
    )
    assert client.get(f"/api/v1/organizations/{org_a_id}/audit-events", headers=_auth_header(viewer_token)).status_code == 403

    # Analyst/viewer cannot create cases (only owner/admin/lead_investigator)
    assert (
        client.post(
            "/api/v1/cases",
            headers=_auth_header(viewer_token),
            json={"case_number": "INV-001", "title": "Unauthorized Case"},
        ).status_code
        == 403
    )

    # Owner creates a case
    case_resp = client.post(
        "/api/v1/cases",
        headers=_auth_header(token_a),
        json={
            "case_number": "INV-2026-001",
            "title": "Vendor Invoice Discrepancy Investigation",
            "description": "Review Q3 procurement invoices against wire authorizations.",
            "classification": "restricted",
            "allow_external_ai": False,
        },
    )
    assert case_resp.status_code == 201, case_resp.text
    case_id = case_resp.json()["id"]
    assert case_resp.json()["case_number"] == "INV-2026-001"

    # Duplicate case number in same org rejected
    dup_case = client.post(
        "/api/v1/cases",
        headers=_auth_header(token_a),
        json={"case_number": "inv-2026-001", "title": "Duplicate Case"},
    )
    assert dup_case.status_code == 409

    # Cross-org user cannot see or fetch Case A (returns 404 to prevent enumeration)
    assert client.get(f"/api/v1/cases/{case_id}", headers=_auth_header(token_b)).status_code == 404
    assert client.get("/api/v1/cases", headers=_auth_header(token_b)).json() == []

    # Same-org analyst NOT yet assigned to case gets 403 and empty list
    assert client.get(f"/api/v1/cases/{case_id}", headers=_auth_header(analyst_token)).status_code == 403
    assert client.get("/api/v1/cases", headers=_auth_header(analyst_token)).json() == []

    # Assign analyst to case
    assign = client.post(
        f"/api/v1/cases/{case_id}/members",
        headers=_auth_header(token_a),
        json={"user_id": analyst_user_id, "role": "analyst"},
    )
    assert assign.status_code == 201

    # Now analyst can view the case, still cannot update case settings (lead/admin/owner only)
    assert client.get(f"/api/v1/cases/{case_id}", headers=_auth_header(analyst_token)).status_code == 200
    assert len(client.get("/api/v1/cases", headers=_auth_header(analyst_token)).json()) == 1
    assert (
        client.patch(
            f"/api/v1/cases/{case_id}",
            headers=_auth_header(analyst_token),
            json={"status": "closed"},
        ).status_code
        == 403
    )

    # Owner updates org AI governance and audits capture denials & changes
    gov = client.patch(
        f"/api/v1/organizations/{org_a_id}/ai-governance",
        headers=_auth_header(token_a),
        json={"ai_data_processing_approved": True, "ai_dpa_reference": "DPA-2026-042"},
    )
    assert gov.status_code == 200
    assert gov.json()["ai_data_processing_approved"] is True
    assert gov.json()["ai_dpa_reference"] == "DPA-2026-042"

    # Last owner cannot be demoted
    members = client.get(f"/api/v1/organizations/{org_a_id}/members", headers=_auth_header(token_a)).json()
    owner_mem = next(m for m in members if m["role"] == "owner")
    demote = client.patch(
        f"/api/v1/organizations/{org_a_id}/members/{owner_mem['membership_id']}",
        headers=_auth_header(token_a),
        json={"role": "admin"},
    )
    assert demote.status_code == 400

    # Audit events contain registration, case creation, member additions, governance update, and denied attempts
    audits = client.get(f"/api/v1/organizations/{org_a_id}/audit-events", headers=_auth_header(token_a)).json()
    actions = {a["action"] for a in audits}
    assert "org.registered" in actions
    assert "case.created" in actions
    assert "org.member_added" in actions
    assert "org.ai_governance_updated" in actions
    assert "authz.case_access_denied" in actions
