"""CRUD of projects, tasks and modes, including ownership and integrity rules."""

from tests.conftest import login, register

API = "/api/v1"


def test_project_and_task_crud(client, auth):
    project = client.post(f"{API}/projects", headers=auth, json={"name": "АРК", "color": "#123ABC"}).json()
    task = client.post(
        f"{API}/tasks", headers=auth, json={"title": "ER-діаграма", "project_id": project["id"], "priority": 1}
    ).json()
    assert task["status"] == "todo"

    updated = client.patch(f"{API}/tasks/{task['id']}", headers=auth, json={"status": "in_progress"}).json()
    assert updated["status"] == "in_progress" and updated["priority"] == 1

    listed = client.get(f"{API}/tasks", headers=auth, params={"project_id": project["id"], "status": "in_progress"})
    assert listed.json()["total"] == 1

    # deleting a project keeps its tasks (ON DELETE SET NULL)
    assert client.delete(f"{API}/projects/{project['id']}", headers=auth).status_code == 204
    assert client.get(f"{API}/tasks/{task['id']}", headers=auth).json()["project_id"] is None

    assert client.delete(f"{API}/tasks/{task['id']}", headers=auth).status_code == 204
    assert client.get(f"{API}/tasks/{task['id']}", headers=auth).status_code == 404


def test_validation_rules(client, auth):
    assert client.post(f"{API}/projects", headers=auth, json={"name": "X", "color": "red"}).status_code == 422
    assert client.post(f"{API}/tasks", headers=auth, json={"title": "T", "priority": 7}).status_code == 422
    client.post(f"{API}/projects", headers=auth, json={"name": "Дубль"})
    duplicate = client.post(f"{API}/projects", headers=auth, json={"name": "Дубль"})
    assert duplicate.status_code == 409  # UNIQUE(user_id, name) enforced by PostgreSQL


def test_users_cannot_see_each_other(client, auth):
    task = client.post(f"{API}/tasks", headers=auth, json={"title": "Приватна"}).json()
    register(client, "other@example.com")
    other = login(client, "other@example.com")
    assert client.get(f"{API}/tasks/{task['id']}", headers=other).status_code == 404
    assert client.get(f"{API}/tasks", headers=other).json()["total"] == 0
    foreign_project = client.post(f"{API}/projects", headers=other, json={"name": "Чужий"}).json()
    response = client.post(f"{API}/tasks", headers=auth, json={"title": "T", "project_id": foreign_project["id"]})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_reference"


def test_mode_crud_and_protection(client, auth):
    mode = client.post(
        f"{API}/modes",
        headers=auth,
        json={"name": "Спорт", "mode_type": "work", "duration_seconds": 1800, "led_color": "#00FF00"},
    )
    assert mode.status_code == 201
    mode_id = mode.json()["id"]
    client.post(f"{API}/sessions", headers=auth, json={"mode_id": mode_id, "started_at": "2026-11-23T10:00:00Z"})
    response = client.delete(f"{API}/modes/{mode_id}", headers=auth)
    assert response.status_code == 409 and response.json()["error"]["code"] == "mode_in_use"


def test_pagination(client, auth):
    for i in range(5):
        client.post(f"{API}/tasks", headers=auth, json={"title": f"Задача {i}"})
    page = client.get(f"{API}/tasks", headers=auth, params={"limit": 2, "offset": 2}).json()
    assert page["total"] == 5 and len(page["items"]) == 2 and page["offset"] == 2
