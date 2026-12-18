import io
import json
import logging
import pytest
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select

import timez.api.app as api_module
from timez.api.app import create_app
from timez.api.models import MfaRecoveryCode, Membership, SecurityEvent, User, WorkspaceInvite


SECRET = "test-secret-that-is-at-least-thirty-two-characters"


def _client(tmp_path):
    app = create_app(f"sqlite:///{tmp_path / 'api.db'}", jwt_secret=SECRET)
    return TestClient(app)


def _register_and_login(client, email="one@example.com"):
    response = client.post(
        "/v1/auth/register",
        json={"email": email, "password": "a-very-long-test-password"},
    )
    assert response.status_code == 201
    token = client.post(
        "/v1/auth/token",
        json={"email": email, "password": "a-very-long-test-password"},
    )
    assert token.status_code == 200
    return {"Authorization": f"Bearer {token.json()['access_token']}"}


def test_auth_workspace_and_tenant_scoped_projects(tmp_path):
    with _client(tmp_path) as client:
        headers = _register_and_login(client)
        created = client.post("/v1/workspaces", json={"name": "Engineering"}, headers=headers)
        assert created.status_code == 201
        workspace_id = created.json()["id"]
        project = client.post(f"/v1/workspaces/{workspace_id}/projects",
                              json={"name": "TimeZ"}, headers=headers)
        assert project.status_code == 201
        projects = client.get(
            f"/v1/workspaces/{workspace_id}/projects", headers=headers
        ).json()
        assert len(projects) == 1


def test_workspace_isolation_and_auth_required(tmp_path):
    with _client(tmp_path) as client:
        first = _register_and_login(client, "first@example.com")
        second = _register_and_login(client, "second@example.com")
        workspace = client.post("/v1/workspaces", json={"name": "Private"}, headers=first).json()
        denied = client.get(f"/v1/workspaces/{workspace['id']}/projects", headers=second)
        assert denied.status_code == 404
        assert client.get("/v1/me").status_code == 401


def test_forecast_is_persisted_and_scoped_to_workspace(tmp_path):
    with _client(tmp_path) as client:
        headers = _register_and_login(client)
        workspace = client.post(
            "/v1/workspaces", json={"name": "Workspace"}, headers=headers
        ).json()
        project = client.post(f"/v1/workspaces/{workspace['id']}/projects",
                              json={"name": "Project"}, headers=headers).json()
        forecast = client.post(
            f"/v1/workspaces/{workspace['id']}/projects/{project['id']}/forecasts",
            json={"tasks": [{"name": "api", "optimistic_hours": 1,
                             "likely_hours": 2, "pessimistic_hours": 3}]}, headers=headers,
        )
        assert forecast.status_code == 201
        assert forecast.json()["estimate"]["expected_hours"] == 2
        assert len(client.get(
            f"/v1/workspaces/{workspace['id']}/projects/{project['id']}/forecasts",
            headers=headers,
        ).json()) == 1


def test_duplicate_email_and_bad_password_are_rejected(tmp_path):
    with _client(tmp_path) as client:
        _register_and_login(client)
        duplicate = client.post("/v1/auth/register", json={
            "email": "one@example.com", "password": "a-very-long-test-password"
        })
        assert duplicate.status_code == 409
        invalid = client.post("/v1/auth/token", json={
            "email": "one@example.com", "password": "wrong-password"
        })
        assert invalid.status_code == 401


def test_forecast_cannot_cross_workspace_project_boundary(tmp_path):
    with _client(tmp_path) as client:
        headers = _register_and_login(client)
        workspace_a = client.post("/v1/workspaces", json={"name": "A"}, headers=headers).json()
        workspace_b = client.post("/v1/workspaces", json={"name": "B"}, headers=headers).json()
        project_a = client.post(
            f"/v1/workspaces/{workspace_a['id']}/projects",
            json={"name": "Private project"}, headers=headers,
        ).json()
        response = client.post(
            f"/v1/workspaces/{workspace_b['id']}/projects/{project_a['id']}/forecasts",
            json={"tasks": [{"name": "api", "optimistic_hours": 1,
                             "likely_hours": 2, "pessimistic_hours": 3}]}, headers=headers,
        )
        assert response.status_code == 404


def test_production_mode_does_not_create_schema_automatically(tmp_path, monkeypatch):
    app = create_app(f"sqlite:///{tmp_path / 'production.db'}", jwt_secret=SECRET,
                     create_schema=False)
    with TestClient(app):
        assert not inspect(app.state.engine).has_table("users")


def test_alembic_upgrade_creates_hosted_schema(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    database_url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("TIMEZ_API_DATABASE_URL", database_url)
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(database_url)
    try:
        names = inspect(engine).get_table_names()
        expected = {
            "users", "workspaces", "workspace_memberships", "workspace_projects",
            "workspace_forecasts", "workspace_audit_events", "workspace_actuals",
            "auth_sessions", "refresh_tokens", "login_attempts", "workspace_invites",
            "security_events", "email_action_tokens", "mfa_recovery_codes",
        }
        assert expected.issubset(names)
    finally:
        engine.dispose()


def test_production_requires_postgres_and_strong_jwt_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_ENV", "production")
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        create_app(f"sqlite:///{tmp_path / 'unsafe.db'}", jwt_secret=SECRET)
    with pytest.raises(RuntimeError, match="Alembic"):
        create_app("postgresql+psycopg://timez:unused@localhost/timez",
                   jwt_secret=SECRET, create_schema=True)
    with pytest.raises(RuntimeError, match="TIMEZ_JWT_SECRET"):
        create_app("postgresql+psycopg://timez:unused@localhost/timez",
                   jwt_secret="too-short")


def test_workspace_audit_records_resource_creation(tmp_path):
    with _client(tmp_path) as client:
        headers = _register_and_login(client)
        workspace = client.post(
            "/v1/workspaces", json={"name": "Audited"}, headers=headers
        ).json()
        project = client.post(
            f"/v1/workspaces/{workspace['id']}/projects",
            json={"name": "Audit project"}, headers=headers,
        ).json()
        forecast = client.post(
            f"/v1/workspaces/{workspace['id']}/projects/{project['id']}/forecasts",
            json={"tasks": [{"name": "api", "optimistic_hours": 1,
                             "likely_hours": 2, "pessimistic_hours": 3}]}, headers=headers,
        )
        assert forecast.status_code == 201
        events = client.get(
            f"/v1/workspaces/{workspace['id']}/audit-events", headers=headers
        )
        assert events.status_code == 200
        actions = {event["action"] for event in events.json()}
        assert actions == {"workspace.created", "project.created", "forecast.created"}


def test_audit_events_are_not_visible_to_non_members(tmp_path):
    with _client(tmp_path) as client:
        owner = _register_and_login(client, "owner@example.com")
        outsider = _register_and_login(client, "outsider@example.com")
        workspace = client.post(
            "/v1/workspaces", json={"name": "Private audit"}, headers=owner
        ).json()
        response = client.get(
            f"/v1/workspaces/{workspace['id']}/audit-events", headers=outsider
        )
        assert response.status_code == 404


def test_workspace_audit_feed_is_owner_only(tmp_path):
    with _client(tmp_path) as client:
        owner = _register_and_login(client, "audit-owner@example.com")
        member = _register_and_login(client, "audit-member@example.com")
        workspace = client.post(
            "/v1/workspaces", json={"name": "Role protected"}, headers=owner
        ).json()
        with client.app.state.session_factory() as db:
            member_id = db.scalar(
                select(User.id).where(User.email == "audit-member@example.com")
            )
            db.add(Membership(
                workspace_id=workspace["id"], user_id=member_id, role="member"
            ))
            db.commit()
        response = client.get(
            f"/v1/workspaces/{workspace['id']}/audit-events", headers=member
        )
        assert response.status_code == 403


def test_tampered_access_token_is_rejected(tmp_path):
    with _client(tmp_path) as client:
        headers = _register_and_login(client)
        token = headers["Authorization"].split()[1]
        parts = token.split(".")
        parts[2] = ("A" if parts[2][0] != "A" else "B") + parts[2][1:]
        tampered = {"Authorization": f"Bearer {'.'.join(parts)}"}
        assert client.get("/v1/me", headers=tampered).status_code == 401


def test_actuals_and_workspace_calibration_are_forecast_linked(tmp_path):
    with _client(tmp_path) as client:
        headers = _register_and_login(client)
        workspace = client.post(
            "/v1/workspaces", json={"name": "Execution"}, headers=headers
        ).json()
        project = client.post(
            f"/v1/workspaces/{workspace['id']}/projects",
            json={"name": "Actuals project"}, headers=headers,
        ).json()
        forecast = client.post(
            f"/v1/workspaces/{workspace['id']}/projects/{project['id']}/forecasts",
            json={"tasks": [{"name": "api", "optimistic_hours": 1,
                             "likely_hours": 2, "pessimistic_hours": 3}]}, headers=headers,
        ).json()
        base = (
            f"/v1/workspaces/{workspace['id']}/projects/{project['id']}"
            f"/forecasts/{forecast['id']}"
        )
        recorded = client.post(
            f"{base}/actuals",
            json={"task_name": "api", "actual_hours": 2.5,
                  "evidence_ref": "commit:abc123", "notes": "Reviewed"},
            headers=headers,
        )
        assert recorded.status_code == 201
        assert recorded.json()["actual_hours"] == 2.5
        corrected = client.post(
            f"{base}/actuals",
            json={"task_name": "api", "actual_hours": 3.0,
                  "evidence_ref": "commit:def456", "notes": "Final verified effort"},
            headers=headers,
        )
        assert corrected.status_code == 201
        assert len(client.get(f"{base}/actuals", headers=headers).json()) == 2
        calibration = client.get(
            f"/v1/workspaces/{workspace['id']}/calibration", headers=headers
        )
        assert calibration.status_code == 200
        assert calibration.json()["sample_count"] == 1
        assert calibration.json()["mean_absolute_percentage_error"] == 0.5
        assert calibration.json()["evidence_completeness_score"] == 1.0


def test_actual_record_rejects_unforecasted_task_and_negative_hours(tmp_path):
    with _client(tmp_path) as client:
        headers = _register_and_login(client)
        workspace = client.post(
            "/v1/workspaces", json={"name": "Validation"}, headers=headers
        ).json()
        project = client.post(
            f"/v1/workspaces/{workspace['id']}/projects",
            json={"name": "Validation project"}, headers=headers,
        ).json()
        forecast = client.post(
            f"/v1/workspaces/{workspace['id']}/projects/{project['id']}/forecasts",
            json={"tasks": [{"name": "api", "optimistic_hours": 1,
                             "likely_hours": 2, "pessimistic_hours": 3}]}, headers=headers,
        ).json()
        base = (
            f"/v1/workspaces/{workspace['id']}/projects/{project['id']}"
            f"/forecasts/{forecast['id']}/actuals"
        )
        unknown = client.post(
            base, json={"task_name": "not-in-forecast", "actual_hours": 2},
            headers=headers,
        )
        negative = client.post(
            base, json={"task_name": "api", "actual_hours": -1}, headers=headers,
        )
        assert unknown.status_code == 422
        assert negative.status_code == 422


def test_dashboard_is_served_by_hosted_api(tmp_path):
    with _client(tmp_path) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "Engineering intelligence" in response.text
        assert client.get("/app.js").status_code == 200


def test_forecast_api_rejects_invalid_task_shapes(tmp_path):
    with _client(tmp_path) as client:
        headers = _register_and_login(client)
        workspace = client.post(
            "/v1/workspaces", json={"name": "Strict input"}, headers=headers
        ).json()
        project = client.post(
            f"/v1/workspaces/{workspace['id']}/projects",
            json={"name": "Schema project"}, headers=headers,
        ).json()
        url = f"/v1/workspaces/{workspace['id']}/projects/{project['id']}/forecasts"
        extra = client.post(url, json={"tasks": [{"name": "api", "optimistic_hours": 1,
            "likely_hours": 2, "pessimistic_hours": 3, "unexpected": "value"}]}, headers=headers)
        invalid_risk = client.post(url, json={"tasks": [{"name": "api", "optimistic_hours": 1,
            "likely_hours": 2, "pessimistic_hours": 3, "risk": 2}]}, headers=headers)
        assert extra.status_code == 422
        assert invalid_risk.status_code == 422


def test_calibration_supports_forecast_tasks_with_dependencies(tmp_path):
    with _client(tmp_path) as client:
        headers = _register_and_login(client)
        workspace = client.post(
            "/v1/workspaces", json={"name": "Dependencies"}, headers=headers
        ).json()
        project = client.post(
            f"/v1/workspaces/{workspace['id']}/projects",
            json={"name": "Dependency project"}, headers=headers,
        ).json()
        forecast = client.post(
            f"/v1/workspaces/{workspace['id']}/projects/{project['id']}/forecasts",
            json={"tasks": [
                {"name": "setup", "optimistic_hours": 1, "likely_hours": 2,
                 "pessimistic_hours": 3},
                {"name": "api", "optimistic_hours": 2, "likely_hours": 4,
                 "pessimistic_hours": 8, "dependencies": ["setup"]},
            ]}, headers=headers,
        )
        assert forecast.status_code == 201
        response = client.post(
            f"/v1/workspaces/{workspace['id']}/projects/{project['id']}"
            f"/forecasts/{forecast.json()['id']}/actuals",
            json={"task_name": "api", "actual_hours": 4.5}, headers=headers,
        )
        assert response.status_code == 201
        calibration = client.get(
            f"/v1/workspaces/{workspace['id']}/calibration", headers=headers
        )
        assert calibration.status_code == 200
        assert calibration.json()["sample_count"] == 1


def test_refresh_rotation_and_reuse_revokes_the_session(tmp_path):
    with _client(tmp_path) as client:
        _register_and_login(client)
        login = client.post(
            "/v1/auth/token",
            json={"email": "one@example.com", "password": "a-very-long-test-password"},
        ).json()
        rotated = client.post(
            "/v1/auth/refresh", json={"refresh_token": login["refresh_token"]}
        )
        assert rotated.status_code == 200
        assert rotated.json()["refresh_token"] != login["refresh_token"]
        reused = client.post(
            "/v1/auth/refresh", json={"refresh_token": login["refresh_token"]}
        )
        assert reused.status_code == 401
        headers = {"Authorization": f"Bearer {rotated.json()['access_token']}"}
        assert client.get("/v1/me", headers=headers).status_code == 401


def test_logout_revokes_access_and_refresh_tokens(tmp_path):
    with _client(tmp_path) as client:
        _register_and_login(client)
        pair = client.post(
            "/v1/auth/token",
            json={"email": "one@example.com", "password": "a-very-long-test-password"},
        ).json()
        headers = {"Authorization": f"Bearer {pair['access_token']}"}
        assert client.post("/v1/auth/logout", headers=headers).status_code == 204
        assert client.get("/v1/me", headers=headers).status_code == 401
        assert client.post(
            "/v1/auth/refresh", json={"refresh_token": pair["refresh_token"]}
        ).status_code == 401


def test_login_rate_limit_is_enforced(tmp_path):
    with _client(tmp_path) as client:
        response = client.post(
            "/v1/auth/register",
            json={"email": "throttle@example.com", "password": "a-very-long-test-password"},
        )
        assert response.status_code == 201
        for _ in range(5):
            failed = client.post(
                "/v1/auth/token",
                json={"email": "throttle@example.com", "password": "wrong-password"},
            )
            assert failed.status_code == 401
        limited = client.post(
            "/v1/auth/token",
            json={"email": "throttle@example.com", "password": "wrong-password"},
        )
        assert limited.status_code == 429
        assert limited.headers["retry-after"] == "900"
        with client.app.state.session_factory() as db:
            throttled = db.scalars(
                select(SecurityEvent).where(SecurityEvent.event_type == "login.throttled")
            ).all()
            assert len(throttled) == 1
            assert throttled[0].user_id is not None
            assert throttled[0].details == {"reason": "rate_limit"}


def test_workspace_invites_and_role_permissions(tmp_path):
    with _client(tmp_path) as client:
        owner = _register_and_login(client, "owner@example.com")
        admin = _register_and_login(client, "admin@example.com")
        workspace = client.post(
            "/v1/workspaces", json={"name": "Governed"}, headers=owner
        ).json()
        invite = client.post(
            f"/v1/workspaces/{workspace['id']}/invites",
            json={"email": "admin@example.com", "role": "admin"}, headers=owner,
        )
        assert invite.status_code == 201
        duplicate_invite = client.post(
            f"/v1/workspaces/{workspace['id']}/invites",
            json={"email": "admin@example.com", "role": "member"}, headers=owner,
        )
        assert duplicate_invite.status_code == 409
        listed_invites = client.get(
            f"/v1/workspaces/{workspace['id']}/invites", headers=owner
        )
        assert listed_invites.status_code == 200
        assert listed_invites.json()[0]["token"] is None
        listed_members = client.get(
            f"/v1/workspaces/{workspace['id']}/members", headers=owner
        )
        assert listed_members.status_code == 200
        assert {item["role"] for item in listed_members.json()} == {"owner"}
        accepted = client.post(
            "/v1/invites/accept", json={"token": invite.json()["token"]}, headers=admin
        )
        assert accepted.status_code == 200
        assert accepted.json()["role"] == "admin"
        project = client.post(
            f"/v1/workspaces/{workspace['id']}/projects",
            json={"name": "Admin-created"}, headers=admin,
        )
        assert project.status_code == 201
        denied_invite = client.post(
            f"/v1/workspaces/{workspace['id']}/invites",
            json={"email": "other@example.com", "role": "admin"}, headers=admin,
        )
        assert denied_invite.status_code == 403
        changed = client.patch(
            f"/v1/workspaces/{workspace['id']}/members/{accepted.json()['user_id']}",
            json={"role": "member"}, headers=owner,
        )
        assert changed.status_code == 200
        denied_create = client.post(
            f"/v1/workspaces/{workspace['id']}/projects",
            json={"name": "Member-denied"}, headers=admin,
        )
        assert denied_create.status_code == 403
        assert client.delete(
            f"/v1/workspaces/{workspace['id']}/members/{accepted.json()['user_id']}",
            headers=owner,
        ).status_code == 204


def test_invite_email_must_match_authenticated_user(tmp_path):
    with _client(tmp_path) as client:
        owner = _register_and_login(client, "invite-owner@example.com")
        other = _register_and_login(client, "other-user@example.com")
        workspace = client.post(
            "/v1/workspaces", json={"name": "Invite match"}, headers=owner
        ).json()
        invite = client.post(
            f"/v1/workspaces/{workspace['id']}/invites",
            json={"email": "intended@example.com", "role": "member"}, headers=owner,
        ).json()
        denied = client.post(
            "/v1/invites/accept", json={"token": invite["token"]}, headers=other
        )
        assert denied.status_code == 403


def test_security_headers_and_request_body_limit(tmp_path):
    with _client(tmp_path) as client:
        health = client.get("/health")
        assert health.headers["x-content-type-options"] == "nosniff"
        assert health.headers["x-frame-options"] == "DENY"
        assert "default-src 'self'" in health.headers["content-security-policy"]
        oversized = client.post(
            "/v1/auth/register", content=b"x" * 1_048_577,
            headers={"Content-Type": "application/json"},
        )
        assert oversized.status_code == 413


def test_production_requires_allowed_hosts(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_ENV", "production")
    monkeypatch.setenv(
        "TIMEZ_MFA_ENCRYPTION_KEY", "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
    )
    monkeypatch.delenv("TIMEZ_ALLOWED_HOSTS", raising=False)
    with pytest.raises(RuntimeError, match="TIMEZ_ALLOWED_HOSTS"):
        create_app(
            "postgresql+psycopg://timez:unused@localhost/timez",
            jwt_secret=SECRET, create_schema=False,
        )


def test_revoked_invite_cannot_be_accepted(tmp_path):
    with _client(tmp_path) as client:
        owner = _register_and_login(client, "revoke-owner@example.com")
        member = _register_and_login(client, "revoke-member@example.com")
        workspace = client.post(
            "/v1/workspaces", json={"name": "Revocation"}, headers=owner
        ).json()
        invite = client.post(
            f"/v1/workspaces/{workspace['id']}/invites",
            json={"email": "revoke-member@example.com", "role": "member"}, headers=owner,
        ).json()
        revoked = client.delete(
            f"/v1/workspaces/{workspace['id']}/invites/{invite['id']}", headers=owner
        )
        assert revoked.status_code == 204
        accepted = client.post(
            "/v1/invites/accept", json={"token": invite["token"]}, headers=member
        )
        assert accepted.status_code == 409
        events = client.get(
            f"/v1/workspaces/{workspace['id']}/audit-events", headers=owner
        ).json()
        assert any(event["action"] == "invite.revoked" for event in events)


def test_expired_invite_is_revoked_before_reissue(tmp_path):
    with _client(tmp_path) as client:
        owner = _register_and_login(client, "expired-owner@example.com")
        workspace = client.post(
            "/v1/workspaces", json={"name": "Expired invite"}, headers=owner
        ).json()
        first = client.post(
            f"/v1/workspaces/{workspace['id']}/invites",
            json={"email": "new-member@example.com", "role": "member"}, headers=owner,
        )
        assert first.status_code == 201
        with client.app.state.session_factory() as db:
            invite = db.get(WorkspaceInvite, first.json()["id"])
            invite.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
            db.commit()
        second = client.post(
            f"/v1/workspaces/{workspace['id']}/invites",
            json={"email": "new-member@example.com", "role": "member"}, headers=owner,
        )
        assert second.status_code == 201
        with client.app.state.session_factory() as db:
            previous = db.get(WorkspaceInvite, first.json()["id"])
            assert previous.revoked_at is not None


def test_readiness_request_ids_and_structured_request_logs(tmp_path):
    app = create_app(f"sqlite:///{tmp_path / 'ready.db'}", jwt_secret=SECRET)
    logger = logging.getLogger("timez.api")
    capture = io.StringIO()
    handler = logging.StreamHandler(capture)
    logger.addHandler(handler)
    try:
        with TestClient(app) as client:
            ready = client.get("/ready")
            assert ready.status_code == 200
            assert ready.json()["status"] == "ready"
            request_id = ready.headers["x-request-id"]
            assert len(request_id) == 32
            assert ready.headers["x-content-type-options"] == "nosniff"
            records = [json.loads(line) for line in capture.getvalue().splitlines() if line]
            record = next(item for item in records if item["request_id"] == request_id)
            assert record["event"] == "http.request"
            assert record["route"] == "/ready"
            assert record["status_code"] == 200
            assert record["duration_ms"] >= 0
    finally:
        logger.removeHandler(handler)

def test_readiness_returns_503_when_database_is_unavailable(tmp_path, monkeypatch):
    app = create_app(f"sqlite:///{tmp_path / 'not-ready.db'}", jwt_secret=SECRET)
    with TestClient(app) as client:
        def unavailable():
            raise RuntimeError("database credentials must not leak")

        monkeypatch.setattr(app.state.engine, "connect", unavailable)
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json() == {"detail": "Service is not ready"}
        assert response.headers["x-request-id"]
        assert response.headers["x-frame-options"] == "DENY"
        assert client.get("/health").status_code == 200


def test_unhandled_api_errors_return_generic_body_and_request_id(tmp_path):
    app = create_app(f"sqlite:///{tmp_path / 'errors.db'}", jwt_secret=SECRET)

    def crash():
        raise RuntimeError("private database connection details")

    app.add_api_route("/test-crash", crash, methods=["GET"])
    app.router.routes.insert(0, app.router.routes.pop())
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/test-crash")
        assert response.status_code == 500
        assert response.json() == {"detail": "Internal server error"}
        assert response.headers["x-request-id"]
        assert response.headers["x-content-type-options"] == "nosniff"


def test_session_center_lists_and_revokes_only_own_sessions(tmp_path):
    with _client(tmp_path) as client:
        client.post(
            "/v1/auth/register",
            json={"email": "sessions@example.com", "password": "a-very-long-test-password"},
        )
        first = client.post(
            "/v1/auth/token",
            json={"email": "sessions@example.com", "password": "a-very-long-test-password"},
        ).json()
        second = client.post(
            "/v1/auth/token",
            json={"email": "sessions@example.com", "password": "a-very-long-test-password"},
        ).json()
        first_headers = {"Authorization": f"Bearer {first['access_token']}"}
        second_headers = {"Authorization": f"Bearer {second['access_token']}"}
        listed = client.get("/v1/me/sessions", headers=first_headers)
        assert listed.status_code == 200
        sessions = listed.json()
        assert len(sessions) == 2
        current = next(item for item in sessions if item["is_current"])
        other = next(item for item in sessions if not item["is_current"])
        assert current["revoked_at"] is None
        revoked = client.delete(
            f"/v1/me/sessions/{other['id']}", headers=first_headers
        )
        assert revoked.status_code == 204
        assert client.get("/v1/me", headers=second_headers).status_code == 401
        refreshed = client.post(
            "/v1/auth/refresh", json={"refresh_token": second["refresh_token"]}
        )
        assert refreshed.status_code == 401
        events = client.get("/v1/me/security-events", headers=first_headers)
        assert events.status_code == 200
        event_types = {item["event_type"] for item in events.json()}
        assert {"account.registered", "login.succeeded", "session.revoked"} <= event_types
        assert all("ip_hash" not in item and "subject_hash" not in item for item in events.json())
        assert client.post("/v1/auth/logout-all", headers=first_headers).status_code == 204
        assert client.get("/v1/me", headers=first_headers).status_code == 401
        with client.app.state.session_factory() as db:
            assert db.scalar(
                select(SecurityEvent.id).where(
                    SecurityEvent.event_type == "sessions.revoked_all"
                )
            ) is not None


def test_failed_login_is_visible_without_exposing_identifiers(tmp_path):
    with _client(tmp_path) as client:
        headers = _register_and_login(client, "security-events@example.com")
        failed = client.post(
            "/v1/auth/token",
            json={"email": "security-events@example.com", "password": "wrong-password"},
        )
        assert failed.status_code == 401
        events = client.get("/v1/me/security-events", headers=headers)
        assert events.status_code == 200
        failure = next(item for item in events.json() if item["event_type"] == "login.failed")
        assert failure["details"] == {"reason": "invalid_credentials"}
        assert "subject_hash" not in failure
        assert "ip_hash" not in failure


def test_session_center_is_user_scoped(tmp_path):
    with _client(tmp_path) as client:
        first = _register_and_login(client, "first-security@example.com")
        second = _register_and_login(client, "second-security@example.com")
        first_sessions = client.get("/v1/me/sessions", headers=first).json()
        second_sessions = client.get("/v1/me/sessions", headers=second).json()
        first_ids = {item["id"] for item in first_sessions}
        second_ids = {item["id"] for item in second_sessions}
        assert first_ids.isdisjoint(second_ids)
        foreign_id = next(iter(second_ids))
        assert client.delete(
            f"/v1/me/sessions/{foreign_id}", headers=first
        ).status_code == 404
        first_events = client.get("/v1/me/security-events", headers=first).json()
        second_events = client.get("/v1/me/security-events", headers=second).json()
        expected_events = {"account.registered", "login.succeeded"}
        assert {item["event_type"] for item in first_events} == expected_events
        assert {item["event_type"] for item in second_events} == expected_events
        assert client.post("/v1/auth/logout-all", headers=first).status_code == 204
        assert client.get("/v1/me", headers=second).status_code == 200


def test_production_email_verification_and_password_recovery(tmp_path, monkeypatch):
    app = create_app(f"sqlite:///{tmp_path / 'email-flow.db'}", jwt_secret=SECRET)
    sent = []

    def fake_send(recipient, subject, body):
        sent.append((recipient, subject, body))

    monkeypatch.setattr(api_module, "_send_email", fake_send)
    monkeypatch.setenv("TIMEZ_ENV", "production")
    monkeypatch.setenv("TIMEZ_PUBLIC_URL", "https://timez.example.test")
    monkeypatch.setenv("TIMEZ_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("TIMEZ_SMTP_FROM", "TimeZ <no-reply@example.test>")

    with TestClient(app) as client:
        registered = client.post(
            "/v1/auth/register",
            json={"email": "verified@example.com", "password": "a-very-long-test-password"},
        )
        assert registered.status_code == 201
        assert registered.json()["email_verified"] is False
        assert len(sent) == 1
        verify_token = sent[-1][2].rsplit("#verify_email=", 1)[1].strip()
        blocked = client.post(
            "/v1/auth/token",
            json={"email": "verified@example.com", "password": "a-very-long-test-password"},
        )
        assert blocked.status_code == 401
        verified = client.post("/v1/auth/verify-email", json={"token": verify_token})
        assert verified.status_code == 200
        assert verified.json()["email_verified"] is True
        assert client.post(
            "/v1/auth/verify-email", json={"token": verify_token}
        ).status_code == 400

        login = client.post(
            "/v1/auth/token",
            json={"email": "verified@example.com", "password": "a-very-long-test-password"},
        )
        assert login.status_code == 200
        old_pair = login.json()
        reset_requested = client.post(
            "/v1/auth/forgot-password", json={"email": "verified@example.com"}
        )
        assert reset_requested.status_code == 202
        reset_token = sent[-1][2].rsplit("#reset_password=", 1)[1].strip()
        reset = client.post(
            "/v1/auth/reset-password",
            json={"token": reset_token, "password": "a-new-long-test-password"},
        )
        assert reset.status_code == 204
        assert client.post(
            "/v1/auth/reset-password",
            json={"token": reset_token, "password": "another-new-long-password"},
        ).status_code == 400
        old_headers = {"Authorization": f"Bearer {old_pair['access_token']}"}
        assert client.get("/v1/me", headers=old_headers).status_code == 401
        assert client.post(
            "/v1/auth/refresh", json={"refresh_token": old_pair["refresh_token"]}
        ).status_code == 401
        assert client.post(
            "/v1/auth/token",
            json={"email": "verified@example.com", "password": "a-very-long-test-password"},
        ).status_code == 401
        new_login = client.post(
            "/v1/auth/token",
            json={"email": "verified@example.com", "password": "a-new-long-test-password"},
        )
        assert new_login.status_code == 200
        headers = {"Authorization": f"Bearer {new_login.json()['access_token']}"}
        events = client.get("/v1/me/security-events", headers=headers).json()
        event_types = {item["event_type"] for item in events}
        assert {"email.verified", "password_reset.completed"} <= event_types


def test_email_recovery_responses_do_not_disclose_account_existence(tmp_path, monkeypatch):
    app = create_app(f"sqlite:///{tmp_path / 'recovery-enumeration.db'}", jwt_secret=SECRET)
    sent = []
    monkeypatch.setattr(api_module, "_send_email", lambda *args: sent.append(args))
    monkeypatch.setenv("TIMEZ_ENV", "production")
    monkeypatch.setenv("TIMEZ_PUBLIC_URL", "https://timez.example.test")
    monkeypatch.setenv("TIMEZ_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("TIMEZ_SMTP_FROM", "TimeZ <no-reply@example.test>")
    with TestClient(app) as client:
        existing = client.post(
            "/v1/auth/register",
            json={"email": "known@example.com", "password": "a-very-long-test-password"},
        )
        assert existing.status_code == 201
        existing_response = client.post(
            "/v1/auth/forgot-password", json={"email": "known@example.com"}
        )
        unknown_response = client.post(
            "/v1/auth/forgot-password", json={"email": "unknown@example.com"}
        )
        assert existing_response.status_code == unknown_response.status_code == 202
        assert existing_response.json() == unknown_response.json() == {"status": "accepted"}
        assert len(sent) == 2


def test_resend_verification_rotates_one_time_token(tmp_path, monkeypatch):
    app = create_app(f"sqlite:///{tmp_path / 'resend-verification.db'}", jwt_secret=SECRET)
    sent = []
    monkeypatch.setattr(api_module, "_send_email", lambda *args: sent.append(args))
    monkeypatch.setenv("TIMEZ_ENV", "production")
    monkeypatch.setenv("TIMEZ_PUBLIC_URL", "https://timez.example.test")
    monkeypatch.setenv("TIMEZ_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("TIMEZ_SMTP_FROM", "TimeZ <no-reply@example.test>")
    with TestClient(app) as client:
        client.post(
            "/v1/auth/register",
            json={"email": "resend@example.com", "password": "a-very-long-test-password"},
        )
        first = sent[-1][2].rsplit("#verify_email=", 1)[1].strip()
        response = client.post(
            "/v1/auth/resend-verification", json={"email": "resend@example.com"}
        )
        assert response.status_code == 202
        second = sent[-1][2].rsplit("#verify_email=", 1)[1].strip()
        assert first != second
        assert client.post("/v1/auth/verify-email", json={"token": first}).status_code == 400
        assert client.post("/v1/auth/verify-email", json={"token": second}).status_code == 200


def test_production_requires_tls_email_delivery(tmp_path, monkeypatch):
    monkeypatch.setenv("TIMEZ_ENV", "production")
    monkeypatch.setenv(
        "TIMEZ_MFA_ENCRYPTION_KEY", "MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA="
    )
    monkeypatch.setenv("TIMEZ_ALLOWED_HOSTS", "timez.example.test,localhost")
    monkeypatch.setenv("TIMEZ_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("TIMEZ_SMTP_FROM", "no-reply@example.test")
    monkeypatch.setenv("TIMEZ_PUBLIC_URL", "https://timez.example.test")
    monkeypatch.setenv("TIMEZ_SMTP_STARTTLS", "0")
    monkeypatch.delenv("TIMEZ_SMTP_USE_SSL", raising=False)
    with pytest.raises(RuntimeError, match="requires SMTP TLS"):
        create_app(
            "postgresql+psycopg://timez:unused@localhost/timez",
            jwt_secret=SECRET, create_schema=False,
        )


def test_registration_email_delivery_is_rate_limited(tmp_path):
    with _client(tmp_path) as client:
        payload = {"email": "register-limit@example.com", "password": "a-very-long-test-password"}
        assert client.post("/v1/auth/register", json=payload).status_code == 201
        assert client.post("/v1/auth/register", json=payload).status_code == 409
        assert client.post("/v1/auth/register", json=payload).status_code == 409
        limited = client.post("/v1/auth/register", json=payload)
        assert limited.status_code == 429
        assert limited.headers["retry-after"] == "3600"


def test_browser_session_uses_httponly_cookies_and_csrf(tmp_path):
    with _client(tmp_path) as client:
        registered = client.post(
            "/v1/auth/register",
            json={"email": "browser@example.com", "password": "a-very-long-test-password"},
        )
        assert registered.status_code == 201
        login = client.post(
            "/v1/auth/cookie/login",
            json={"email": "browser@example.com", "password": "a-very-long-test-password"},
            headers={"Origin": "http://testserver"},
        )
        assert login.status_code == 200
        assert login.json() == {"status": "authenticated"}
        cookie_headers = login.headers.get_list("set-cookie")
        access_cookie = next(item for item in cookie_headers if item.startswith("timez_access="))
        refresh_cookie = next(item for item in cookie_headers if item.startswith("timez_refresh="))
        csrf_cookie = next(item for item in cookie_headers if item.startswith("timez_csrf="))
        assert "httponly" in access_cookie.lower()
        assert "httponly" in refresh_cookie.lower()
        assert "samesite=strict" in access_cookie.lower()
        assert "httponly" not in csrf_cookie.lower()
        assert client.get("/v1/me").status_code == 200

        denied = client.post(
            "/v1/workspaces", json={"name": "CSRF denied"},
            headers={"Origin": "http://testserver"},
        )
        assert denied.status_code == 403
        csrf = client.cookies.get("timez_csrf")
        headers = {"Origin": "http://testserver", "X-TimeZ-CSRF": csrf}
        workspace = client.post(
            "/v1/workspaces", json={"name": "Browser workspace"}, headers=headers
        )
        assert workspace.status_code == 201

        old_refresh = client.cookies.get("timez_refresh")
        refreshed = client.post("/v1/auth/cookie/refresh", headers=headers)
        assert refreshed.status_code == 200
        assert client.cookies.get("timez_refresh") != old_refresh
        assert client.get("/v1/me").status_code == 200
        stale_csrf = client.post("/v1/auth/cookie/logout", headers=headers)
        assert stale_csrf.status_code == 403
        headers["X-TimeZ-CSRF"] = client.cookies.get("timez_csrf")

        logout = client.post("/v1/auth/cookie/logout", headers=headers)
        assert logout.status_code == 204
        assert client.get("/v1/me").status_code == 401
        assert client.cookies.get("timez_access") is None
        assert client.cookies.get("timez_refresh") is None
        assert client.cookies.get("timez_csrf") is None


def test_browser_login_rejects_cross_origin_requests(tmp_path):
    with _client(tmp_path) as client:
        client.post(
            "/v1/auth/register",
            json={"email": "origin@example.com", "password": "a-very-long-test-password"},
        )
        response = client.post(
            "/v1/auth/cookie/login",
            json={"email": "origin@example.com", "password": "a-very-long-test-password"},
            headers={"Origin": "https://attacker.example"},
        )
        assert response.status_code == 403
        malformed = client.post(
            "/v1/auth/cookie/login",
            json={"email": "origin@example.com", "password": "a-very-long-test-password"},
            headers={"Origin": "http://testserver:invalid"},
        )
        assert malformed.status_code == 403
        assert client.cookies.get("timez_access") is None


def test_browser_session_rejects_cross_site_mutations(tmp_path):
    with _client(tmp_path) as client:
        client.post(
            "/v1/auth/register",
            json={"email": "csrf@example.com", "password": "a-very-long-test-password"},
        )
        login = client.post(
            "/v1/auth/cookie/login",
            json={"email": "csrf@example.com", "password": "a-very-long-test-password"},
            headers={"Origin": "http://testserver"},
        )
        assert login.status_code == 200
        csrf = client.cookies.get("timez_csrf")
        denied = client.post(
            "/v1/auth/logout-all",
            headers={"Origin": "https://attacker.example", "X-TimeZ-CSRF": csrf},
        )
        assert denied.status_code == 403
        missing_header = client.post(
            "/v1/auth/logout-all", headers={"Origin": "http://testserver"}
        )
        assert missing_header.status_code == 403
        assert client.get("/v1/me").status_code == 200


def test_browser_session_cookies_are_secure_in_production(tmp_path, monkeypatch):
    app = create_app(f"sqlite:///{tmp_path / 'secure-cookies.db'}", jwt_secret=SECRET)
    with TestClient(app, base_url="https://testserver") as client:
        client.post(
            "/v1/auth/register",
            json={"email": "secure-browser@example.com", "password": "a-very-long-test-password"},
        )
        monkeypatch.setenv("TIMEZ_ENV", "production")
        login = client.post(
            "/v1/auth/cookie/login",
            json={
                "email": "secure-browser@example.com",
                "password": "a-very-long-test-password",
            },
            headers={"Origin": "https://testserver"},
        )
        assert login.status_code == 200
        cookies = login.headers.get_list("set-cookie")
        assert len(cookies) == 3
        assert all("secure" in cookie.lower() for cookie in cookies)
        assert all("samesite=strict" in cookie.lower() for cookie in cookies)
        assert client.get("/v1/me").status_code == 200


def test_totp_mfa_enrollment_login_and_one_time_recovery_codes(tmp_path):
    with _client(tmp_path) as client:
        password = "a-very-long-test-password"
        headers = _register_and_login(client, "mfa@example.com")
        enrollment = client.post(
            "/v1/me/mfa/enroll", json={"password": password}, headers=headers
        )
        assert enrollment.status_code == 200
        secret = enrollment.json()["secret"]
        assert enrollment.json()["otpauth_uri"].startswith("otpauth://totp/TimeZ%3A")
        with client.app.state.session_factory() as db:
            user = db.scalar(select(User).where(User.email == "mfa@example.com"))
            assert user.mfa_secret_encrypted != secret
            assert user.mfa_enabled_at is None

        step = int(datetime.now(timezone.utc).timestamp()) // 30
        setup_code = api_module._totp_code(secret, step)
        enabled = client.post(
            "/v1/me/mfa/enable",
            json={"password": password, "code": setup_code}, headers=headers,
        )
        assert enabled.status_code == 200
        recovery_codes = enabled.json()["recovery_codes"]
        assert len(recovery_codes) == 10
        assert all(len(code.replace("-", "")) == 32 for code in recovery_codes)
        assert client.get("/v1/me", headers=headers).json()["mfa_enabled"] is True
        with client.app.state.session_factory() as db:
            assert db.scalar(
                select(func.count(MfaRecoveryCode.id)).where(
                    MfaRecoveryCode.user_id == user.id,
                    MfaRecoveryCode.used_at.is_(None),
                )
            ) == 10

        replay = client.post(
            "/v1/auth/token", json={"email": "mfa@example.com", "password": password,
                                     "totp_code": setup_code},
        )
        assert replay.status_code == 401
        future_code = api_module._totp_code(secret, step + 1)
        totp_login = client.post(
            "/v1/auth/token", json={"email": "mfa@example.com", "password": password,
                                     "totp_code": future_code},
        )
        assert totp_login.status_code == 200
        recovery_login = client.post(
            "/v1/auth/token", json={"email": "mfa@example.com", "password": password,
                                     "totp_code": recovery_codes[0]},
        )
        assert recovery_login.status_code == 200
        reused_recovery = client.post(
            "/v1/auth/token", json={"email": "mfa@example.com", "password": password,
                                     "totp_code": recovery_codes[0]},
        )
        assert reused_recovery.status_code == 401

        disabled = client.post(
            "/v1/me/mfa/disable",
            json={"password": password, "code": recovery_codes[1]}, headers=headers,
        )
        assert disabled.status_code == 200
        assert client.get("/v1/me", headers=headers).json()["mfa_enabled"] is False
        password_login = client.post(
            "/v1/auth/token", json={"email": "mfa@example.com", "password": password},
        )
        assert password_login.status_code == 200


def test_totp_mfa_enrollment_expiry_and_recovery_code_rotation(tmp_path):
    with _client(tmp_path) as client:
        password = "a-very-long-test-password"
        headers = _register_and_login(client, "mfa-rotation@example.com")
        enrollment = client.post(
            "/v1/me/mfa/enroll", json={"password": password}, headers=headers
        ).json()
        with client.app.state.session_factory() as db:
            user = db.scalar(select(User).where(User.email == "mfa-rotation@example.com"))
            user.mfa_pending_at = datetime.now(timezone.utc) - timedelta(minutes=16)
            db.commit()
        expired = client.post(
            "/v1/me/mfa/enable",
            json={"password": password, "code": api_module._totp_code(
                enrollment["secret"], int(datetime.now(timezone.utc).timestamp()) // 30
            )},
            headers=headers,
        )
        assert expired.status_code == 400

        enrollment = client.post(
            "/v1/me/mfa/enroll", json={"password": password}, headers=headers
        ).json()
        step = int(datetime.now(timezone.utc).timestamp()) // 30
        enabled = client.post(
            "/v1/me/mfa/enable",
            json={"password": password, "code": api_module._totp_code(enrollment["secret"], step)},
            headers=headers,
        )
        assert enabled.status_code == 200
        old_codes = enabled.json()["recovery_codes"]
        rotated = client.post(
            "/v1/me/mfa/recovery-codes",
            json={"password": password,
                  "code": api_module._totp_code(enrollment["secret"], step + 1)},
            headers=headers,
        )
        assert rotated.status_code == 200
        new_codes = rotated.json()["recovery_codes"]
        assert len(new_codes) == 10
        old_login = client.post(
            "/v1/auth/token", json={"email": "mfa-rotation@example.com",
                                     "password": password, "totp_code": old_codes[0]},
        )
        assert old_login.status_code == 401
        new_login = client.post(
            "/v1/auth/token", json={"email": "mfa-rotation@example.com",
                                     "password": password, "totp_code": new_codes[0]},
        )
        assert new_login.status_code == 200


def test_totp_implementation_matches_rfc6238_sha1_vector():
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert api_module._totp_code(secret, 1) == "287082"


def test_production_requires_a_valid_mfa_encryption_key(monkeypatch):
    monkeypatch.setenv("TIMEZ_ENV", "production")
    monkeypatch.delenv("TIMEZ_MFA_ENCRYPTION_KEY", raising=False)
    database_url = "postgresql+psycopg://timez:unused@localhost/timez"
    with pytest.raises(RuntimeError, match="TIMEZ_MFA_ENCRYPTION_KEY"):
        create_app(database_url, jwt_secret=SECRET, create_schema=False)
    monkeypatch.setenv("TIMEZ_MFA_ENCRYPTION_KEY", "not-a-fernet-key")
    with pytest.raises(RuntimeError, match="valid Fernet key"):
        create_app(database_url, jwt_secret=SECRET, create_schema=False)


def test_invite_email_delivery_hides_raw_token_and_resend_rotates_token(tmp_path, monkeypatch):
    sent_messages = []

    def fake_send(recipient, subject, body):
        sent_messages.append((recipient, subject, body))

    monkeypatch.setattr(api_module, "_send_email", fake_send)
    with _client(tmp_path) as client:
        owner = _register_and_login(client, "invite-sender@example.com")
        invited = _register_and_login(client, "invitee@example.com")
        workspace = client.post(
            "/v1/workspaces", json={"name": "Email invitations"}, headers=owner
        ).json()
        created = client.post(
            f"/v1/workspaces/{workspace['id']}/invites",
            json={"email": "invitee@example.com", "role": "member"}, headers=owner,
        )
        assert created.status_code == 201
        assert created.json()["delivery_status"] == "sent"
        assert created.json()["token"] is None
        assert sent_messages[-1][0] == "invitee@example.com"
        assert "Invitation to join Email invitations" in sent_messages[-1][1]
        assert "accept_invite=" in sent_messages[-1][2]
        invite_id = created.json()["id"]
        link = next(
            line.split("Accept the invitation: ", 1)[1]
            for line in sent_messages[-1][2].splitlines()
            if line.startswith("Accept the invitation: ")
        )
        first_token = parse_qs(urlsplit(link).fragment)["accept_invite"][0]
        listed = client.get(
            f"/v1/workspaces/{workspace['id']}/invites", headers=owner
        ).json()
        assert listed[0]["delivery_status"] == "sent"
        assert listed[0]["token"] is None

        resent = client.post(
            f"/v1/workspaces/{workspace['id']}/invites/{invite_id}/resend",
            headers=owner,
        )
        assert resent.status_code == 200
        assert resent.json()["delivery_status"] == "sent"
        assert resent.json()["token"] is None
        link = next(
            line.split("Accept the invitation: ", 1)[1]
            for line in sent_messages[-1][2].splitlines()
            if line.startswith("Accept the invitation: ")
        )
        second_token = parse_qs(urlsplit(link).fragment)["accept_invite"][0]
        assert second_token != first_token
        old_token = client.post(
            "/v1/invites/accept", json={"token": first_token}, headers=invited
        )
        assert old_token.status_code == 404
        accepted = client.post(
            "/v1/invites/accept", json={"token": second_token}, headers=invited
        )
        assert accepted.status_code == 200


def test_invite_email_failure_returns_manual_token_once(tmp_path, monkeypatch):
    def failed_send(*_args):
        raise RuntimeError("SMTP is unavailable")

    monkeypatch.setattr(api_module, "_send_email", failed_send)
    with _client(tmp_path) as client:
        owner = _register_and_login(client, "manual-sender@example.com")
        workspace = client.post(
            "/v1/workspaces", json={"name": "Manual invitation"}, headers=owner
        ).json()
        invite = client.post(
            f"/v1/workspaces/{workspace['id']}/invites",
            json={"email": "manual-target@example.com", "role": "member"}, headers=owner,
        )
        assert invite.status_code == 201
        assert invite.json()["delivery_status"] == "manual"
        assert invite.json()["token"]
        listed = client.get(
            f"/v1/workspaces/{workspace['id']}/invites", headers=owner
        ).json()
        assert listed[0]["delivery_status"] == "manual"
        assert listed[0]["token"] is None
