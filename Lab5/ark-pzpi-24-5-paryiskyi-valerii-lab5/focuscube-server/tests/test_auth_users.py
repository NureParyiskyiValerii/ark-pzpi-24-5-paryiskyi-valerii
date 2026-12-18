"""Authentication, profile, GDPR and localization of errors."""

from tests.conftest import PASSWORD, login, register

API = "/api/v1"


def test_register_creates_user_with_default_modes_and_consent(client):
    user = register(client)
    assert user["email"] == "valera@example.com"
    assert "password_hash" not in user
    headers = login(client)
    modes = client.get(f"{API}/modes", headers=headers).json()
    assert modes["total"] == 6
    consents = client.get(f"{API}/consents", headers=headers).json()
    assert consents[0]["consent_type"] == "data_processing"


def test_register_duplicate_email_is_conflict(client):
    register(client)
    response = client.post(
        f"{API}/auth/register", json={"email": "VALERA@example.com", "password": PASSWORD, "display_name": "x"}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "email_taken"


def test_register_validates_input(client):
    response = client.post(f"{API}/auth/register", json={"email": "bad", "password": "1", "display_name": ""})
    assert response.status_code == 422
    fields = {d["field"] for d in response.json()["error"]["details"]}
    assert {"body.email", "body.password", "body.display_name"} <= fields


def test_login_wrong_password_is_localized(client):
    register(client)
    response = client.post(
        f"{API}/auth/login",
        data={"username": "valera@example.com", "password": "nope-nope"},
        headers={"Accept-Language": "en-US,en;q=0.9"},
    )
    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Invalid email or password"
    response = client.post(f"{API}/auth/login", data={"username": "valera@example.com", "password": "nope-nope"})
    assert response.json()["error"]["message"] == "Невірна пошта або пароль"


def test_protected_endpoint_requires_token(client):
    assert client.get(f"{API}/users/me").status_code == 401
    assert client.get(f"{API}/users/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_update_profile_and_password(client, auth):
    response = client.patch(
        f"{API}/users/me",
        headers=auth,
        json={"locale": "en", "timezone": "America/New_York", "unit_system": "imperial"},
    )
    assert response.status_code == 200
    assert response.json()["unit_system"] == "imperial"
    assert client.patch(f"{API}/users/me", headers=auth, json={"timezone": "Mars/Base"}).status_code == 422
    client.patch(f"{API}/users/me", headers=auth, json={"password": "NewPassword123"})
    login(client, password="NewPassword123")


def test_export_and_delete_account(client, auth):
    client.post(f"{API}/tasks", headers=auth, json={"title": "Звіт ЛР2"})
    export = client.get(f"{API}/users/me/export", headers=auth).json()
    assert export["profile"]["email"] == "valera@example.com"
    assert "password_hash" not in export["profile"]
    assert export["tasks"][0]["title"] == "Звіт ЛР2"
    assert client.delete(f"{API}/users/me", headers=auth).status_code == 204
    assert client.get(f"{API}/users/me", headers=auth).status_code == 401


def test_consent_grant_and_revoke(client, auth):
    granted = client.post(f"{API}/consents", headers=auth, json={"consent_type": "llm_processing"})
    assert granted.status_code == 201
    again = client.post(f"{API}/consents", headers=auth, json={"consent_type": "llm_processing"})
    assert again.json()["id"] == granted.json()["id"]  # idempotent
    revoked = client.delete(f"{API}/consents/llm_processing", headers=auth)
    assert revoked.json()["revoked_at"] is not None
    assert client.delete(f"{API}/consents/llm_processing", headers=auth).status_code == 404


def test_admin_endpoints(client, auth, admin_auth):
    assert client.get(f"{API}/admin/users", headers=auth).status_code == 403
    users = client.get(f"{API}/admin/users", headers=admin_auth, params={"search": "valera"}).json()
    assert users["total"] == 1
    user_id = users["items"][0]["id"]
    blocked = client.patch(f"{API}/admin/users/{user_id}", headers=admin_auth, json={"is_active": False})
    assert blocked.json()["is_active"] is False
    assert client.get(f"{API}/users/me", headers=auth).status_code == 401


def test_health(client):
    assert client.get(f"{API}/health").json() == {"status": "ok", "database": "ok"}
