"""Administration: system settings, roles, audit log, monitoring, export/import and backups."""

import json

from tests.conftest import register
from tests.test_devices_sessions import API


def test_settings_are_validated_audited_and_applied(client, admin_auth):
    settings = {s["key"]: s for s in client.get(f"{API}/admin/settings", headers=admin_auth).json()}
    assert settings["conflict_window_seconds"]["value"] == 5 and settings["llm_provider"]["value"] == "stub"

    bad = client.patch(f"{API}/admin/settings", headers=admin_auth, json={"conflict_window_seconds": 500})
    assert bad.status_code == 422 and bad.json()["error"]["details"][0]["field"] == "conflict_window_seconds"
    unknown = client.patch(f"{API}/admin/settings", headers=admin_auth, json={"colour": "red"})
    assert unknown.json()["error"]["code"] == "unknown_setting"

    ok = client.patch(f"{API}/admin/settings", headers=admin_auth, json={"registration_open": False})
    assert {s["key"]: s["value"] for s in ok.json()}["registration_open"] is False
    closed = client.post(
        f"{API}/auth/register", json={"email": "new@example.com", "password": "Str0ngPass!", "display_name": "New"}
    )
    assert closed.status_code == 403 and closed.json()["error"]["code"] == "registration_closed"

    logs = client.get(f"{API}/admin/audit-logs", headers=admin_auth, params={"action": "settings"}).json()
    assert logs["total"] == 1
    assert logs["items"][0]["details"] == {"registration_open": {"old": True, "new": False}}


def test_roles_and_self_protection(client, admin_auth, auth):
    users = {u["email"]: u for u in client.get(f"{API}/admin/users", headers=admin_auth).json()["items"]}
    admin_id, user_id = users["admin@example.com"]["id"], users["valera@example.com"]["id"]

    for change in ({"role": "user"}, {"is_active": False}):
        response = client.patch(f"{API}/admin/users/{admin_id}", headers=admin_auth, json=change)
        assert response.status_code == 409 and response.json()["error"]["code"] == "cannot_modify_self"
    assert client.delete(f"{API}/admin/users/{admin_id}", headers=admin_auth).status_code == 409

    promoted = client.patch(f"{API}/admin/users/{user_id}", headers=admin_auth, json={"role": "admin"})
    assert promoted.json()["role"] == "admin"
    assert client.get(f"{API}/admin/monitoring", headers=auth).status_code == 200  # new admin rights apply
    blocked = client.patch(f"{API}/admin/users/{user_id}", headers=admin_auth, json={"is_active": False})
    assert blocked.json()["is_active"] is False
    assert client.get(f"{API}/users/me", headers=auth).status_code == 401

    actions = [i["action"] for i in client.get(f"{API}/admin/audit-logs", headers=admin_auth).json()["items"]]
    assert actions.count("user.update") == 2


def test_monitoring_counts(client, admin_auth):
    register(client, "second@example.com")
    report = client.get(f"{API}/admin/monitoring", headers=admin_auth).json()
    assert report["users"]["total"] == 2 and report["users"]["admins"] == 1
    assert report["database_size_bytes"] > 0
    assert set(report) >= {"devices", "sessions", "events", "uptime_seconds"}


def test_export_and_import_restore_data(client, admin_auth, auth):
    project = client.post(f"{API}/projects", headers=auth, json={"name": "University"}).json()
    client.patch(f"{API}/admin/settings", headers=admin_auth, json={"streak_min_focus_minutes": 30})

    exported = client.get(f"{API}/admin/export", headers=admin_auth)
    assert exported.status_code == 200 and "attachment" in exported.headers["content-disposition"]
    document = exported.json()
    assert document["format"] == "focuscube-export" and len(document["data"]["projects"]) == 1

    client.delete(f"{API}/projects/{project['id']}", headers=auth)
    client.patch(f"{API}/admin/settings", headers=admin_auth, json={"streak_min_focus_minutes": 60})
    files = {"file": ("export.json", json.dumps(document), "application/json")}
    result = client.post(f"{API}/admin/import", headers=admin_auth, files=files)
    assert result.status_code == 200, result.text
    assert result.json()["imported"]["projects"] == 1

    assert client.get(f"{API}/projects/{project['id']}", headers=auth).status_code == 200
    settings = {s["key"]: s["value"] for s in client.get(f"{API}/admin/settings", headers=admin_auth).json()}
    assert settings["streak_min_focus_minutes"] == 30

    broken = client.post(
        f"{API}/admin/import", headers=admin_auth, files={"file": ("x.json", '{"format": "other"}', "application/json")}
    )
    assert broken.status_code == 422 and broken.json()["error"]["code"] == "invalid_import"


def test_settings_only_export_imports_without_touching_data(client, admin_auth, auth):
    client.patch(f"{API}/admin/settings", headers=admin_auth, json={"conflict_window_seconds": 7})
    document = client.get(f"{API}/admin/export", headers=admin_auth, params={"sections": "settings"}).json()
    assert "data" not in document

    client.patch(f"{API}/admin/settings", headers=admin_auth, json={"conflict_window_seconds": 20})
    project = client.post(f"{API}/projects", headers=auth, json={"name": "Kept"}).json()
    files = {"file": ("settings.json", json.dumps(document), "application/json")}
    result = client.post(f"{API}/admin/import", headers=admin_auth, files=files)  # sections taken from the file
    assert result.status_code == 200, result.text
    assert set(result.json()["imported"]) == {"system_settings"}

    settings = {s["key"]: s["value"] for s in client.get(f"{API}/admin/settings", headers=admin_auth).json()}
    assert settings["conflict_window_seconds"] == 7
    assert client.get(f"{API}/projects/{project['id']}", headers=auth).status_code == 200


def test_backups_create_download_restore(client, admin_auth, auth):
    project = client.post(f"{API}/projects", headers=auth, json={"name": "Freelance"}).json()
    backup = client.post(f"{API}/admin/backups", headers=admin_auth)
    assert backup.status_code == 201
    name = backup.json()["name"]
    assert [b["name"] for b in client.get(f"{API}/admin/backups", headers=admin_auth).json()] == [name]
    assert client.get(f"{API}/admin/backups/{name}", headers=admin_auth).json()["format"] == "focuscube-export"
    assert client.get(f"{API}/admin/backups/..%2Fetc%2Fpasswd", headers=admin_auth).status_code == 404

    client.delete(f"{API}/projects/{project['id']}", headers=auth)
    restored = client.post(f"{API}/admin/backups/{name}/restore", headers=admin_auth)
    assert restored.status_code == 200
    assert client.get(f"{API}/projects/{project['id']}", headers=auth).status_code == 200
    actions = {i["action"] for i in client.get(f"{API}/admin/audit-logs", headers=admin_auth).json()["items"]}
    assert {"backup.restore", "data.import"} <= actions


def test_regular_user_has_no_admin_access(client, auth):
    for path in ("/admin/settings", "/admin/audit-logs", "/admin/monitoring", "/admin/backups"):
        assert client.get(f"{API}{path}", headers=auth).status_code == 403
