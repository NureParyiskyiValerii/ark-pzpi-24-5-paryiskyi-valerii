"""Device pairing, cube faces, idempotent event ingestion and focus sessions."""

import uuid

API = "/api/v1"


def pair_cube(client, auth, hardware_id="AA:BB:CC:DD:EE:01") -> tuple[str, dict]:
    code = client.post(f"{API}/devices/pairing-codes", headers=auth).json()["code"]
    response = client.post(f"{API}/device/pair", json={"hardware_id": hardware_id, "code": code})
    assert response.status_code == 201, response.text
    body = response.json()
    return body["device_id"], {"X-Device-Token": body["device_token"]}


def test_pairing_flow_and_code_reuse(client, auth):
    code = client.post(f"{API}/devices/pairing-codes", headers=auth).json()["code"]
    first = client.post(f"{API}/device/pair", json={"hardware_id": "CUBE-001", "code": code})
    assert first.status_code == 201
    second = client.post(f"{API}/device/pair", json={"hardware_id": "CUBE-002", "code": code})
    assert second.status_code == 401  # one-time code
    devices = client.get(f"{API}/devices", headers=auth).json()
    assert devices["total"] == 1 and devices["items"][0]["status"] == "active"


def test_faces_configuration(client, auth):
    device_id, device_headers = pair_cube(client, auth)
    modes = client.get(f"{API}/modes", headers=auth).json()["items"]
    faces = [{"face_index": i + 1, "mode_id": m["id"]} for i, m in enumerate(modes[:6])]
    response = client.put(f"{API}/devices/{device_id}/faces", headers=auth, json=faces)
    assert response.status_code == 200 and len(response.json()) == 6

    config = client.get(f"{API}/device/config", headers=device_headers).json()
    assert [f["face_index"] for f in config["faces"]] == [1, 2, 3, 4, 5, 6]

    duplicate = [{"face_index": 1, "mode_id": modes[0]["id"]}, {"face_index": 1, "mode_id": modes[1]["id"]}]
    assert client.put(f"{API}/devices/{device_id}/faces", headers=auth, json=duplicate).status_code == 422


def test_event_batch_is_idempotent(client, auth):
    device_id, device_headers = pair_cube(client, auth)
    client.put(f"{API}/devices/{device_id}/faces", headers=auth, json=[])  # no faces assigned
    events = [
        {"seq": i, "event_type": "face_changed", "device_time": "2026-11-23T10:00:00Z", "payload": {"face": i % 6 + 1}}
        for i in range(1, 4)
    ]
    first = client.post(f"{API}/device/events", headers=device_headers, json={"events": events}).json()
    assert (first["accepted"], first["duplicates"], first["accepted_seq"]) == (3, 0, [1, 2, 3])
    assert {o["outcome"] for o in first["outcomes"]} == {"unmapped_face"}  # faces were cleared above

    # the connection dropped and the cube re-sends the same batch plus one new event
    events.append({"seq": 4, "event_type": "tap", "device_time": "2026-11-23T10:01:00Z"})
    second = client.post(f"{API}/device/events", headers=device_headers, json={"events": events}).json()
    assert (second["accepted"], second["duplicates"], second["accepted_seq"]) == (1, 3, [4])
    assert [o["seq"] for o in second["outcomes"]] == [4]  # only new events are interpreted

    stored = client.get(f"{API}/devices/{device_id}/events", headers=auth).json()
    assert stored["total"] == 4


def test_device_token_checks(client, auth, admin_auth):
    device_id, device_headers = pair_cube(client, auth)
    assert client.get(f"{API}/device/config").status_code == 401
    assert client.get(f"{API}/device/config", headers={"X-Device-Token": "fake"}).status_code == 401
    client.patch(f"{API}/admin/devices/{device_id}", headers=admin_auth, json={"status": "blocked"})
    assert client.get(f"{API}/device/config", headers=device_headers).status_code == 403
    client.patch(f"{API}/admin/devices/{device_id}", headers=admin_auth, json={"status": "active"})
    assert client.delete(f"{API}/devices/{device_id}", headers=auth).status_code == 204
    assert client.get(f"{API}/device/config", headers=device_headers).status_code == 401  # token revoked


def test_focus_session_with_client_uuid(client, auth):
    mode = client.get(f"{API}/modes", headers=auth).json()["items"][0]
    task = client.post(f"{API}/tasks", headers=auth, json={"title": "Код ЛР2"}).json()
    offline_id = str(uuid.uuid4())
    body = {
        "id": offline_id,
        "mode_id": mode["id"],
        "task_id": task["id"],
        "source": "mobile",
        "started_at": "2026-11-23T09:00:00Z",
    }
    created = client.post(f"{API}/sessions", headers=auth, json=body)
    assert created.status_code == 201
    session = created.json()
    assert session["id"] == offline_id
    assert session["planned_duration_seconds"] == mode["duration_seconds"]
    assert len(session["intervals"]) == 1

    assert client.post(f"{API}/sessions", headers=auth, json=body).status_code == 409  # same UUID twice

    finished = client.patch(
        f"{API}/sessions/{offline_id}", headers=auth, json={"state": "completed", "ended_at": "2026-11-23T09:25:00Z"}
    ).json()
    assert finished["state"] == "completed"
    history = client.get(
        f"{API}/sessions", headers=auth, params={"date_from": "2026-11-23T00:00:00Z", "task_id": task["id"]}
    ).json()
    assert history["total"] == 1

    bad = client.post(
        f"{API}/sessions",
        headers=auth,
        json={**body, "id": None, "started_at": "2026-11-23T10:00:00Z", "ended_at": "2026-11-23T09:00:00Z"},
    )
    assert bad.status_code == 422


def test_repository_crud_directly(db):
    """The data-access layer on its own: create, read, update, delete through the ORM."""
    from app.repositories import ProjectRepository, UserRepository

    user = UserRepository(db).create(email="repo@example.com", password_hash="x", display_name="Repo")
    projects = ProjectRepository(db)
    project = projects.create(user_id=user.id, name="Тест")
    assert projects.get(project.id).name == "Тест"
    projects.update(project, {"name": "Новий"})
    assert projects.get_owned(project.id, user.id).name == "Новий"
    rows, total = projects.list(filters=[projects.model.user_id == user.id])
    assert total == 1 and rows[0].id == project.id
    projects.delete(project)
    db.commit()
    assert projects.get(project.id) is None
