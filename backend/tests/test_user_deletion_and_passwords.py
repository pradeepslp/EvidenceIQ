"""Automated tests for Owner-Only User Deletion & Password Management Enhancement.

Covers all 15 required scenarios:
  1. Owner can remove an Analyst.
  2. Owner can remove a Lead Investigator.
  3. Non-owner (including Admin, Lead Investigator, Analyst, Viewer) cannot remove any member via API.
  4. Owner cannot delete their own account.
  5. Last remaining Owner cannot be removed or demoted.
  6. Removed user immediately loses org access & active tokens are invalidated.
  7. Newly created user can log in with temporary password.
  8. Newly created user is marked must_change_password=True on login / /me.
  9. Newly created user is blocked (403) from dashboard/cases/org/evidence APIs before changing password.
 10. Newly created user can set a new strong password (rejects weak, mismatched, wrong-current, reused-temp).
 11. User can log in again with new password (old temp password rejected).
 12. Every authenticated user (regardless of role) can change their own password (old JWT invalidated).
 13. A user cannot change another user's password (extra user_id rejected with 422).
 14. Audit events generated accurately with zero passwords ever exposed.
 15. Cases, evidence, findings, and audit history remain intact after membership removal;
     additive multi-org safety preserves underlying user account.
"""

import os
from pathlib import Path
import sys
import tempfile

_tmp_dir = tempfile.mkdtemp(prefix="evidenceiq_user_mgmt_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_tmp_dir, 'test_um.db').as_posix()}"
os.environ["LOCAL_STORAGE_ROOT"] = Path(_tmp_dir, "storage").as_posix()
os.environ["STORAGE_BACKEND"] = "local"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-with-at-least-32-characters-usermgmt"
os.environ["AUTH_MODE"] = "local"
os.environ["JOB_WORKER_ENABLED"] = "false"
os.environ["EXTERNAL_AI_ENABLED"] = "false"

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402
import pytest  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.rate_limit import login_rate_limiter, password_change_limiter  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import SessionLocal, engine, init_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.entities import AuditEvent, Case, Document, OrganizationMembership, User  # noqa: E402
from app.workers.job_worker import process_next_queued_job  # noqa: E402


@pytest.fixture(autouse=True)
def reset_state(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{Path(_tmp_dir, 'test_um.db').as_posix()}")
    monkeypatch.setenv("LOCAL_STORAGE_ROOT", Path(_tmp_dir, "storage").as_posix())
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("JOB_WORKER_ENABLED", "false")
    get_settings.cache_clear()
    password_change_limiter.reset()
    login_rate_limiter.reset()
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


def _register_org(client: TestClient, org_name: str, full_name: str, email: str, password: str = "OwnerStrong!99"):
    r = client.post(
        "/api/v1/auth/register",
        json={
            "organization_name": org_name,
            "full_name": full_name,
            "email": email,
            "password": password,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _provision_member(client: TestClient, owner_token: str, org_id: str, name: str, email: str, temp_pw: str, role: str):
    r = client.post(
        f"/api/v1/organizations/{org_id}/members",
        headers=_auth(owner_token),
        json={"full_name": name, "email": email, "password": temp_pw, "role": role},
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_mandatory_password_change_and_self_service_password_security(client: TestClient):
    org = _register_org(client, "Cipher Forensics", "Alice Owner", "alice@cipher-forensics.com")
    org_id = org["active_organization"]["id"]
    owner_token = org["access_token"]

    temp_pw = "TempInit!2026"
    analyst = _provision_member(
        client, owner_token, org_id, "Sam Analyst", "sam@cipher-forensics.com", temp_pw, "analyst"
    )
    # Newly created user is marked must_change_password=True
    assert analyst["must_change_password"] is True

    # 7 & 8. Newly created user logs in with temporary password and sees must_change_password=True
    first_login = client.post(
        "/api/v1/auth/login",
        json={"email": "sam@cipher-forensics.com", "password": temp_pw},
    )
    assert first_login.status_code == 200
    assert first_login.json()["user"]["must_change_password"] is True
    temp_token = first_login.json()["access_token"]

    # /auth/me still works so frontend can display user info on mandatory Change Password screen
    me = client.get("/api/v1/auth/me", headers=_auth(temp_token))
    assert me.status_code == 200
    assert me.json()["must_change_password"] is True

    # 9. Backend BLOCKS access to dashboard/cases/org/members BEFORE password is changed!
    assert client.get("/api/v1/cases", headers=_auth(temp_token)).status_code == 403
    assert client.get(f"/api/v1/organizations/{org_id}", headers=_auth(temp_token)).status_code == 403
    assert client.get(f"/api/v1/organizations/{org_id}/members", headers=_auth(temp_token)).status_code == 403

    # Validation checks: wrong current password, mismatch, weak password, reuse of temp password
    assert (
        client.post(
            "/api/v1/auth/change-password",
            headers=_auth(temp_token),
            json={
                "current_password": "WrongTemp!2026",
                "new_password": "NewStrongPass!99",
                "confirm_password": "NewStrongPass!99",
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/auth/change-password",
            headers=_auth(temp_token),
            json={
                "current_password": temp_pw,
                "new_password": "NewStrongPass!99",
                "confirm_password": "DifferentPass!99",
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/auth/change-password",
            headers=_auth(temp_token),
            json={
                "current_password": temp_pw,
                "new_password": "shortweakpassword",  # missing upper, digit, special
                "confirm_password": "shortweakpassword",
            },
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/auth/change-password",
            headers=_auth(temp_token),
            json={
                "current_password": temp_pw,
                "new_password": temp_pw,
                "confirm_password": temp_pw,
            },
        ).status_code
        == 400
    )

    # 13. Cannot supply another user's user_id to change their password (extra="forbid" -> 422)
    assert (
        client.post(
            "/api/v1/auth/change-password",
            headers=_auth(temp_token),
            json={
                "user_id": org["user"]["id"],
                "current_password": temp_pw,
                "new_password": "HijackPassword!99",
                "confirm_password": "HijackPassword!99",
            },
        ).status_code
        == 422
    )

    # 10. Successful mandatory password change clears flag & returns fresh token
    new_pw = "PermanentStrong!42"
    changed = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(temp_token),
        json={
            "current_password": temp_pw,
            "new_password": new_pw,
            "confirm_password": new_pw,
        },
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["user"]["must_change_password"] is False
    assert changed.json()["user"]["password_changed_at"] is not None
    fresh_token = changed.json()["access_token"]

    # Old temporary JWT is immediately invalidated!
    assert client.get("/api/v1/auth/me", headers=_auth(temp_token)).status_code == 401
    # Fresh token now accesses workspace normally
    assert client.get("/api/v1/cases", headers=_auth(fresh_token)).status_code == 200

    # 11. Old temp password no longer works; new password succeeds
    assert (
        client.post("/api/v1/auth/login", json={"email": "sam@cipher-forensics.com", "password": temp_pw}).status_code
        == 401
    )
    relogin = client.post(
        "/api/v1/auth/login",
        json={"email": "sam@cipher-forensics.com", "password": new_pw},
    )
    assert relogin.status_code == 200
    assert relogin.json()["user"]["must_change_password"] is False
    sam_token = relogin.json()["access_token"]

    # 12. Any authenticated user can change their own password again anytime (self-service)
    newer_pw = "RotatedAgain!2027"
    self_change = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(sam_token),
        json={
            "current_password": new_pw,
            "new_password": newer_pw,
            "confirm_password": newer_pw,
        },
    )
    assert self_change.status_code == 200
    # Prior token invalidated
    assert client.get("/api/v1/auth/me", headers=_auth(sam_token)).status_code == 401

    # Owner can also change their own password via same endpoint
    owner_change = client.post(
        "/api/v1/auth/change-password",
        headers=_auth(owner_token),
        json={
            "current_password": "OwnerStrong!99",
            "new_password": "OwnerRotated!2027",
            "confirm_password": "OwnerRotated!2027",
        },
    )
    assert owner_change.status_code == 200
    owner_token = owner_change.json()["access_token"]

    # 14. Audit events recorded and ZERO plaintext passwords ever appear in audit metadata
    audits = client.get(
        f"/api/v1/organizations/{org_id}/audit-events?limit=100",
        headers=_auth(owner_token),
    ).json()
    actions = {a["action"] for a in audits}
    assert "auth.mandatory_password_changed" in actions
    assert "auth.password_changed" in actions
    assert "auth.password_change_failed" in actions
    serialized = str(audits)
    for secret in (temp_pw, new_pw, newer_pw, "OwnerStrong!99", "OwnerRotated!2027"):
        assert secret not in serialized, "Password leaked into audit event!"


def test_owner_only_user_deletion_preserves_records_and_revokes_access(client: TestClient):
    org = _register_org(client, "Sentinel Legal", "Olivia Owner", "olivia@sentinel-legal.com")
    org_id = org["active_organization"]["id"]
    owner_token = org["access_token"]

    # Provision Admin, Lead Investigator, Analyst, Viewer
    admin = _provision_member(client, owner_token, org_id, "Adam Admin", "adam@sentinel-legal.com", "AdminTemp!123", "admin")
    lead = _provision_member(client, owner_token, org_id, "Lana Lead", "lana@sentinel-legal.com", "LeadTemp!1234", "lead_investigator")
    analyst = _provision_member(client, owner_token, org_id, "Sam Analyst", "sam@sentinel-legal.com", "AnalystTemp!1", "analyst")
    viewer = _provision_member(client, owner_token, org_id, "Val Viewer", "val@sentinel-legal.com", "ViewerTemp!12", "viewer")

    # Complete mandatory password changes so all users hold active normal sessions
    def _activate(email: str, temp_pw: str, final_pw: str) -> str:
        t1 = client.post("/api/v1/auth/login", json={"email": email, "password": temp_pw}).json()["access_token"]
        return client.post(
            "/api/v1/auth/change-password",
            headers=_auth(t1),
            json={"current_password": temp_pw, "new_password": final_pw, "confirm_password": final_pw},
        ).json()["access_token"]

    admin_tok = _activate("adam@sentinel-legal.com", "AdminTemp!123", "AdminFinal!99")
    lead_tok = _activate("lana@sentinel-legal.com", "LeadTemp!1234", "LeadFinal!999")
    analyst_tok = _activate("sam@sentinel-legal.com", "AnalystTemp!1", "AnalystFinal!99")
    viewer_tok = _activate("val@sentinel-legal.com", "ViewerTemp!12", "ViewerFinal!99")

    # Lead creates a case and uploads evidence; assign Analyst to it
    case_id = client.post(
        "/api/v1/cases",
        headers=_auth(lead_tok),
        json={"case_number": "DEL-2026-01", "title": "Preserved Custody Case"},
    ).json()["id"]
    client.post(
        f"/api/v1/cases/{case_id}/members",
        headers=_auth(lead_tok),
        json={"user_id": analyst["user_id"], "role": "analyst"},
    )
    doc = client.post(
        f"/api/v1/cases/{case_id}/documents",
        headers=_auth(analyst_tok),
        files={"file": ("custody_record.txt", b"Invoice INV-8888 totaled $5,000.", "text/plain")},
    )
    assert doc.status_code == 201
    doc_id = doc.json()["id"]
    assert process_next_queued_job().status == "succeeded"

    # 3. Non-owners (including Admin!) CANNOT remove any member via direct API call
    for tok in (admin_tok, lead_tok, analyst_tok, viewer_tok):
        assert (
            client.delete(
                f"/api/v1/organizations/{org_id}/members/{analyst['membership_id']}",
                headers=_auth(tok),
            ).status_code
            == 403
        )

    # 4 & 5. Owner cannot delete their own account (and last remaining owner protected)
    members = client.get(f"/api/v1/organizations/{org_id}/members", headers=_auth(owner_token)).json()
    owner_mem = next(m for m in members if m["user_id"] == org["user"]["id"])
    self_del = client.delete(
        f"/api/v1/organizations/{org_id}/members/{owner_mem['membership_id']}",
        headers=_auth(owner_token),
    )
    assert self_del.status_code == 400
    assert "own account" in self_del.json()["detail"].lower()

    last_owner_demote = client.patch(
        f"/api/v1/organizations/{org_id}/members/{owner_mem['membership_id']}",
        headers=_auth(owner_token),
        json={"role": "admin"},
    )
    assert last_owner_demote.status_code == 400

    # 1. Owner removes Analyst
    rem_analyst = client.delete(
        f"/api/v1/organizations/{org_id}/members/{analyst['membership_id']}",
        headers=_auth(owner_token),
    )
    assert rem_analyst.status_code == 200, rem_analyst.text
    assert rem_analyst.json()["case_memberships_revoked"] == 1
    assert rem_analyst.json()["sessions_invalidated"] is True

    # 6. Removed Analyst immediately loses access to org, cases, docs, and reports!
    assert client.get(f"/api/v1/organizations/{org_id}", headers=_auth(analyst_tok)).status_code == 401
    assert client.get("/api/v1/cases", headers=_auth(analyst_tok)).status_code == 401
    assert client.get(f"/api/v1/cases/{case_id}/documents/{doc_id}", headers=_auth(analyst_tok)).status_code == 401
    assert client.get(f"/api/v1/cases/{case_id}/reports/export?format=pdf", headers=_auth(analyst_tok)).status_code == 401
    # Removed Analyst cannot log back in either (no active org membership)
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "sam@sentinel-legal.com", "password": "AnalystFinal!99"},
        ).status_code
        == 403
    )

    # 2. Owner removes Lead Investigator
    rem_lead = client.delete(
        f"/api/v1/organizations/{org_id}/members/{lead['membership_id']}",
        headers=_auth(owner_token),
    )
    assert rem_lead.status_code == 200
    assert client.get("/api/v1/cases", headers=_auth(lead_tok)).status_code == 401

    # 15. Cases, evidence, ownership FKs, underlying User rows, and audit history remain 100% intact!
    assert len(client.get("/api/v1/cases", headers=_auth(owner_token)).json()) == 1
    doc_check = client.get(f"/api/v1/cases/{case_id}/documents/{doc_id}", headers=_auth(owner_token))
    assert doc_check.status_code == 200
    assert doc_check.json()["uploaded_by"] == analyst["user_id"]

    with SessionLocal() as db:
        assert db.get(User, analyst["user_id"]) is not None
        assert db.get(User, lead["user_id"]) is not None
        assert db.get(Case, case_id).created_by == lead["user_id"]
        assert db.get(Document, doc_id).uploaded_by == analyst["user_id"]
        remaining_mems = db.query(OrganizationMembership).filter_by(organization_id=org_id).all()
        assert {m.user_id for m in remaining_mems} == {org["user"]["id"], admin["user_id"], viewer["user_id"]}
        removed_audits = db.query(AuditEvent).filter_by(organization_id=org_id, action="org.member_removed").all()
        assert len(removed_audits) == 2
        assert {a.metadata_json["removed_user_email"] for a in removed_audits} == {
            "sam@sentinel-legal.com",
            "lana@sentinel-legal.com",
        }


def test_last_owner_protection_with_second_owner_and_rate_limit(client: TestClient):
    org = _register_org(client, "Dual Owner Org", "Owner One", "one@dual-owner.com")
    org_id = org["active_organization"]["id"]
    owner1_tok = org["access_token"]

    owner2 = _provision_member(client, owner1_tok, org_id, "Owner Two", "two@dual-owner.com", "OwnerTwoTemp!1", "owner")
    # Owner 1 can remove Owner 2 when there are two owners (remaining Owner 1 is still protected!)
    assert (
        client.delete(
            f"/api/v1/organizations/{org_id}/members/{owner2['membership_id']}",
            headers=_auth(owner1_tok),
        ).status_code
        == 200
    )
    # Verify remaining Owner 1 cannot be demoted
    members = client.get(f"/api/v1/organizations/{org_id}/members", headers=_auth(owner1_tok)).json()
    assert len(members) == 1
    assert (
        client.patch(
            f"/api/v1/organizations/{org_id}/members/{members[0]['membership_id']}",
            headers=_auth(owner1_tok),
            json={"role": "admin"},
        ).status_code
        == 400
    )

    # Verify rate limiter enforces 429 after repeated failed password-change attempts
    statuses = []
    for _ in range(11):
        r = client.post(
            "/api/v1/auth/change-password",
            headers=_auth(owner1_tok),
            json={
                "current_password": "WrongPassword!1",
                "new_password": "NewStrongPass!99",
                "confirm_password": "NewStrongPass!99",
            },
        )
        statuses.append(r.status_code)
    assert 429 in statuses
