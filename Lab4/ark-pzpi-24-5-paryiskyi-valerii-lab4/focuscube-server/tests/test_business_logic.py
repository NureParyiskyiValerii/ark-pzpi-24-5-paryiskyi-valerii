"""Business logic through the API: cube events → state machine, conflict rule, clock sync, statistics, plans."""

from datetime import UTC, datetime, timedelta

from tests.test_devices_sessions import API, pair_cube

NOW = datetime.now(UTC).replace(microsecond=0)


def iso(dt: datetime) -> str:
    return dt.isoformat().replace("+00:00", "Z")


def configure_faces(client, auth, device_id: str) -> dict[str, str]:
    """Faces 1–6 get the default modes in order: Work, Short break, Long break, Meeting, Study, Idle."""
    modes = {m["name"]: m["id"] for m in client.get(f"{API}/modes", headers=auth).json()["items"]}
    order = ["Work", "Short break", "Long break", "Meeting", "Study", "Idle"]
    faces = [{"face_index": i + 1, "mode_id": modes[name]} for i, name in enumerate(order)]
    assert client.put(f"{API}/devices/{device_id}/faces", headers=auth, json=faces).status_code == 200
    return modes


def send(client, headers, *events):
    body = {
        "events": [
            {"seq": seq, "event_type": kind, "device_time": iso(at), "payload": payload}
            for seq, kind, at, payload in events
        ]
    }
    response = client.post(f"{API}/device/events", headers=headers, json=body)
    assert response.status_code == 200, response.text
    return [o["outcome"] for o in response.json()["outcomes"]]


def test_cube_drives_the_state_machine(client, auth):
    device_id, cube = pair_cube(client, auth)
    configure_faces(client, auth, device_id)
    t = NOW - timedelta(hours=2)
    outcomes = send(
        client,
        cube,
        (1, "face_changed", t, {"face": 1}),  # start Work
        (2, "tap", t + timedelta(minutes=10), {}),  # pause
        (3, "tap", t + timedelta(minutes=12), {}),  # resume
        (4, "face_changed", t + timedelta(minutes=30), {"face": 2}),  # Work done (28 of 25 min) → Short break
        (5, "face_changed", t + timedelta(minutes=35), {"face": 6}),  # Idle face ends the break
        (6, "tap", t + timedelta(minutes=36), {}),  # nothing to pause
    )
    assert outcomes == ["session_started", "paused", "running", "session_started", "session_finished", "no_session"]

    sessions = client.get(f"{API}/sessions", headers=auth).json()["items"]
    work, rest = sorted(sessions, key=lambda s: s["started_at"])
    assert (work["state"], rest["state"]) == ("completed", "completed")
    detail = client.get(f"{API}/sessions/{work['id']}", headers=auth).json()
    assert len(detail["intervals"]) == 2  # the pause split the session in two running intervals

    stats = client.get(f"{API}/stats/summary", headers=auth).json()  # last 7 local days
    assert stats["focus_seconds"] == 28 * 60
    assert stats["break_seconds"] == 5 * 60
    assert stats["pauses_total"] == 1


def test_short_session_switch_is_abandoned_and_stale_events_are_ignored(client, auth):
    device_id, cube = pair_cube(client, auth)
    configure_faces(client, auth, device_id)
    t = NOW - timedelta(hours=1)
    send(client, cube, (1, "face_changed", t, {"face": 1}), (2, "face_changed", t + timedelta(minutes=5), {"face": 2}))
    work = sorted(client.get(f"{API}/sessions", headers=auth).json()["items"], key=lambda s: s["started_at"])[0]
    assert work["state"] == "abandoned"  # 5 of 25 planned minutes is below the 90 % threshold
    # an event dated before the last change is stale and does not touch the session
    assert send(client, cube, (3, "tap", t + timedelta(minutes=1), {})) == ["stale"]


def test_physical_priority_conflict_rule(client, auth, admin_auth):
    device_id, cube = pair_cube(client, auth)
    configure_faces(client, auth, device_id)
    send(client, cube, (1, "face_changed", datetime.now(UTC), {"face": 1}))
    active = client.get(f"{API}/sessions/active", headers=auth).json()

    # the cube changed the session a moment ago → a command from the web client is rejected
    response = client.post(f"{API}/sessions/{active['id']}/pause", headers=auth)
    assert response.status_code == 409 and response.json()["error"]["code"] == "physical_priority"

    # an administrator closes the window → the same command is accepted
    client.patch(f"{API}/admin/settings", headers=admin_auth, json={"conflict_window_seconds": 0})
    response = client.post(f"{API}/sessions/{active['id']}/pause", headers=auth)
    assert response.status_code == 200 and response.json()["state"] == "paused"
    response = client.post(f"{API}/sessions/{active['id']}/pause", headers=auth)
    assert response.status_code == 409 and response.json()["error"]["code"] == "invalid_transition"


def test_late_cube_event_wins_within_the_window(client, auth):
    device_id, cube = pair_cube(client, auth)
    modes = configure_faces(client, auth, device_id)
    started = client.post(f"{API}/sessions/start", headers=auth, json={"mode_id": modes["Work"]}).json()
    client.post(f"{API}/sessions/{started['id']}/pause", headers=auth)
    # the tap happened 2 s before the web pause but arrived later: the physical action wins
    assert send(client, cube, (1, "tap", datetime.now(UTC) - timedelta(seconds=2), {})) == ["running"]


def test_clock_sync_corrects_event_time(client, auth):
    device_id, cube = pair_cube(client, auth)
    configure_faces(client, auth, device_id)
    device_clock = NOW - timedelta(seconds=90)  # the cube is 90 s behind the server
    samples = []
    for delay_ms in (40, 50, 300):
        t0 = device_clock
        t1 = NOW + timedelta(milliseconds=delay_ms / 2)
        t2 = t1 + timedelta(milliseconds=3)
        t3 = t0 + timedelta(milliseconds=delay_ms + 3)
        samples.append({"t0": iso(t0), "t1": iso(t1), "t2": iso(t2), "t3": iso(t3)})
    result = client.post(f"{API}/device/clock-sync", headers=cube, json={"samples": samples}).json()
    assert abs(result["offset_ms"] - 90_000) < 50 and result["samples_used"] == 1

    send(client, cube, (1, "face_changed", device_clock, {"face": 1}))
    session = client.get(f"{API}/sessions/active", headers=auth).json()
    started = datetime.fromisoformat(session["started_at"])
    assert abs((started - NOW).total_seconds()) < 1  # placed on the server time line


def test_stats_count_overlapping_sessions_once(client, auth):
    modes = {m["name"]: m["id"] for m in client.get(f"{API}/modes", headers=auth).json()["items"]}
    start = NOW - timedelta(hours=3)
    for offset, minutes in ((0, 30), (20, 30)):  # 0–30 and 20–50 overlap by 10 minutes
        begin = start + timedelta(minutes=offset)
        client.post(
            f"{API}/sessions",
            headers=auth,
            json={
                "mode_id": modes["Work"],
                "state": "completed",
                "started_at": iso(begin),
                "ended_at": iso(begin + timedelta(minutes=minutes)),
            },
        )
    sessions = client.get(f"{API}/sessions", headers=auth).json()["items"]
    for s in sessions:
        client.post(
            f"{API}/sessions/{s['id']}/intervals",
            headers=auth,
            json={"started_at": s["started_at"], "ended_at": s["ended_at"]},
        )
    stats = client.get(f"{API}/stats/summary", headers=auth).json()
    assert stats["naive_focus_seconds"] == 60 * 60
    assert stats["focus_seconds"] == 50 * 60
    assert stats["overlap_seconds"] == 10 * 60


def test_plan_requires_consent_and_confirmation(client, auth):
    task = client.post(
        f"{API}/tasks", headers=auth, json={"title": "Lab 3", "priority": 1, "estimated_minutes": 100}
    ).json()
    today = NOW.date()
    period = {"period_start": str(today), "period_end": str(today + timedelta(days=2))}
    response = client.post(f"{API}/plans/generate", headers=auth, json=period)
    assert response.status_code == 403 and response.json()["error"]["code"] == "consent_required"

    client.post(f"{API}/consents", headers=auth, json={"consent_type": "llm_processing"})
    plan = client.post(f"{API}/plans/generate", headers=auth, json=period).json()
    assert plan["status"] == "draft" and plan["model_name"] == "template"
    assert plan["plan"]["capacity_minutes"] == 120  # no history yet
    assert plan["plan"]["days"][0]["items"][0]["title"] == "Lab 3"
    assert plan["summary"].startswith("За період")  # the user's locale is Ukrainian

    accepted = client.post(f"{API}/plans/{plan['id']}/accept", headers=auth).json()
    assert accepted["status"] == "accepted"
    assert client.get(f"{API}/tasks/{task['id']}", headers=auth).json()["due_date"] == str(today)
    assert client.post(f"{API}/plans/{plan['id']}/reject", headers=auth).status_code == 409
