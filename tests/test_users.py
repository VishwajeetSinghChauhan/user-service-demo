import asyncio
import httpx
import pytest
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.security import verify_password
from app.database import get_db
from app.main import app
from app.models.user import User


def _request(method: str, path: str, **kwargs) -> httpx.Response:
    async def _call() -> httpx.Response:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", timeout=5.0
        ) as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(asyncio.wait_for(_call(), timeout=10.0))


def test_health_ok(test_db_session: Session):
    res = _request("GET", "/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "healthy"
    assert body["service"] == "user-service"
    assert body["version"] == "0.1.2"
    assert body["database"] == "connected"


def test_health_unavailable_returns_503():
    class BrokenSession:
        def execute(self, *_args, **_kwargs):
            raise RuntimeError("Database unreachable")

    def broken_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = broken_db
    try:
        res = _request("GET", "/health")
        assert res.status_code == 503
        assert res.json()["database"] == "unavailable"
    finally:
        app.dependency_overrides.clear()


def test_production_mode_requires_postgresql():
    with pytest.raises(RuntimeError, match="DATABASE_URL is required"):
        _ = Settings(APP_ENV="production", DATABASE_URL=None).resolved_database_url

    with pytest.raises(RuntimeError, match="SQLite is disallowed"):
        _ = Settings(APP_ENV="production", DATABASE_URL="sqlite:///./local.db").resolved_database_url

    pg_url = Settings(
        APP_ENV="production",
        DATABASE_URL="postgresql://user:pass@postgres-service:5432/user_service_db",
    ).resolved_database_url
    assert pg_url.startswith("postgresql+psycopg://")


def test_register_user_success_and_argon2_hash(test_db_session: Session):
    payload = {
        "username": "  Jane_Doe ",
        "email": "Jane.Doe@Example.COM",
        "full_name": "Jane Doe",
        "password": "StrongPassword123",
    }
    res = _request("POST", "/api/v1/users", json=payload)
    assert res.status_code == 201, res.text
    data = res.json()

    assert data["id"] >= 1
    assert data["username"] == "jane_doe"
    assert data["email"] == "jane.doe@example.com"
    assert data["full_name"] == "Jane Doe"
    assert data["is_active"] is True
    assert "password_hash" not in data
    assert "password" not in data

    db_user = test_db_session.query(User).filter(User.id == data["id"]).first()
    assert db_user is not None
    assert db_user.password_hash.startswith("$argon2id$")
    assert verify_password("StrongPassword123", db_user.password_hash)


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"username": "ab", "email": "valid@example.com", "password": "StrongPassword123"},
        {"username": "bad user!", "email": "valid@example.com", "password": "StrongPassword123"},
        {"username": "valid_user", "email": "not-an-email", "password": "StrongPassword123"},
        {"username": "valid_user", "email": "valid@example.com", "password": "short"},
        {"username": "valid_user", "email": "valid@example.com", "password": "alllowercase123"},
        {"username": "valid_user", "email": "valid@example.com", "password": "NoDigitsHere"},
        {
            "username": "valid_user",
            "email": "valid@example.com",
            "password": "StrongPassword123",
            "role": "admin",
        },
    ],
)
def test_register_validation_errors(test_db_session: Session, bad_payload: dict):
    res = _request("POST", "/api/v1/users", json=bad_payload)
    assert res.status_code == 422


def test_register_duplicate_username_and_email_case_insensitive(test_db_session: Session):
    first = _request(
        "POST",
        "/api/v1/users",
        json={
            "username": "alice_dev",
            "email": "alice@example.com",
            "password": "AlicePassword123",
        },
    )
    assert first.status_code == 201

    dup_username = _request(
        "POST",
        "/api/v1/users",
        json={
            "username": "ALICE_DEV",
            "email": "different@example.com",
            "password": "AlicePassword123",
        },
    )
    assert dup_username.status_code == 409

    dup_email = _request(
        "POST",
        "/api/v1/users",
        json={
            "username": "another_user",
            "email": "ALICE@Example.com",
            "password": "AlicePassword123",
        },
    )
    assert dup_email.status_code == 409


def test_profile_privacy_owner_auth_and_internal_service(test_db_session: Session):
    u1 = _request(
        "POST",
        "/api/v1/users",
        json={
            "username": "owner_user",
            "email": "owner@example.com",
            "full_name": "Owner User",
            "password": "OwnerPassword123",
        },
    ).json()
    u2 = _request(
        "POST",
        "/api/v1/users",
        json={
            "username": "other_user",
            "email": "other@example.com",
            "full_name": "Other User",
            "password": "OtherPassword123",
        },
    ).json()

    # Unauthenticated request must NOT expose email or full_name
    pub_res = _request("GET", f"/api/v1/users/{u1['id']}")
    assert pub_res.status_code == 200
    pub_data = pub_res.json()
    assert pub_data["id"] == u1["id"]
    assert pub_data["username"] == "owner_user"
    assert pub_data["is_active"] is True
    assert "email" not in pub_data
    assert "full_name" not in pub_data
    assert "password_hash" not in pub_data

    # Authenticate u1
    login_res = _request(
        "POST",
        "/api/v1/auth/login",
        json={"username": "OWNER_USER", "password": "OwnerPassword123"},
    )
    assert login_res.status_code == 200
    token_u1 = login_res.json()["access_token"]

    # Owner receives private profile on /users/{id} and /users/me
    own_res = _request(
        "GET",
        f"/api/v1/users/{u1['id']}",
        headers={"Authorization": f"Bearer {token_u1}"},
    )
    assert own_res.status_code == 200
    assert own_res.json()["email"] == "owner@example.com"
    assert own_res.json()["full_name"] == "Owner User"
    assert "password_hash" not in own_res.json()

    me_res = _request("GET", "/api/v1/users/me", headers={"Authorization": f"Bearer {token_u1}"})
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "owner@example.com"

    # Another authenticated user sees only public non-PII profile for u1
    other_res = _request(
        "GET",
        f"/api/v1/users/{u2['id']}",
        headers={"Authorization": f"Bearer {token_u1}"},
    )
    assert other_res.status_code == 200
    assert "email" not in other_res.json()
    assert "full_name" not in other_res.json()

    # Internal sibling microservice token sees private profile
    int_res = _request(
        "GET",
        f"/api/v1/users/{u1['id']}",
        headers={"X-Internal-Service-Token": "test_only_internal_service_token_12345"},
    )
    assert int_res.status_code == 200
    assert int_res.json()["email"] == "owner@example.com"

    # Invalid credentials / tokens fail with 401
    assert (
        _request(
            "GET",
            f"/api/v1/users/{u1['id']}",
            headers={"X-Internal-Service-Token": "wrong_token"},
        ).status_code
        == 401
    )
    assert (
        _request(
            "GET",
            f"/api/v1/users/{u1['id']}",
            headers={"Authorization": "Bearer invalid.jwt.token"},
        ).status_code
        == 401
    )


def test_get_missing_user_returns_404(test_db_session: Session):
    res = _request("GET", "/api/v1/users/999999")
    assert res.status_code == 404


def test_metrics_endpoint_and_route_template_safety(test_db_session: Session):
    _request("GET", "/health")
    _request("GET", "/api/v1/users/987654")
    _request("GET", "/unknown/alice@secret.example/token123")

    res = _request("GET", "/metrics")
    assert res.status_code == 200
    body = res.text
    assert "http_requests_total" in body
    assert "http_request_duration_seconds_bucket" in body
    assert 'path="/health"' in body
    assert 'path="/api/v1/users/{user_id}"' in body
    assert 'path="unmatched"' in body
    assert "987654" not in body
    assert "alice@secret.example" not in body
    assert "token123" not in body
