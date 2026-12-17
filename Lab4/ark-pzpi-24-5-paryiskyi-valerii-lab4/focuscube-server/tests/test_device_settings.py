"""Cube settings managed from the server and the config version the cube uses to notice changes."""

from tests.test_devices_sessions import API, pair_cube


def test_settings_defaults_partial_update_and_validation(client, auth):
    device_id, _ = pair_cube(client, auth)
    initial = client.get(f"{API}/devices/{device_id}/settings", headers=auth).json()
    assert initial["settings"]["led_brightness"] == 60 and initial["settings"]["long_press_ms"] == 1500

    changed = client.patch(f"{API}/devices/{device_id}/settings", headers=auth, json={"led_brightness": 20})
    assert changed.status_code == 200
    body = changed.json()
    assert body["settings"]["led_brightness"] == 20
    assert body["settings"]["buzzer_volume"] == 50  # untouched fields keep their values
    assert body["config_version"] != initial["config_version"]

    too_short = client.patch(f"{API}/devices/{device_id}/settings", headers=auth, json={"long_press_ms": 100})
    assert too_short.status_code == 422
    assert too_short.json()["error"]["details"][0]["field"].endswith("long_press_ms")


def test_config_version_follows_faces_modes_and_settings(client, auth):
    device_id, cube = pair_cube(client, auth)
    first = client.get(f"{API}/device/config", headers=cube).json()
    assert first["settings"]["sync_interval_s"] == 15
    # a new cube gets the standard modes on its faces right after pairing
    assert [f["mode"]["mode_type"] for f in first["faces"]] == [
        "work",
        "short_break",
        "long_break",
        "meeting",
        "study",
        "idle",
    ]

    modes = client.get(f"{API}/modes", headers=auth).json()["items"]
    client.put(f"{API}/devices/{device_id}/faces", headers=auth, json=[{"face_index": 1, "mode_id": modes[1]["id"]}])
    second = client.get(f"{API}/device/config", headers=cube).json()
    assert second["config_version"] != first["config_version"]
    assert len(second["faces"]) == 1 and second["faces"][0]["mode"]["id"] == modes[1]["id"]

    # editing a mode that is assigned to a face also changes what the cube must download
    client.patch(f"{API}/modes/{modes[1]['id']}", headers=auth, json={"duration_seconds": 1200})
    time_reply = client.get(f"{API}/device/time", headers=cube).json()
    assert time_reply["config_version"] not in (first["config_version"], second["config_version"])

    batch = {"events": [{"seq": 1, "event_type": "tap"}]}
    events_reply = client.post(f"{API}/device/events", headers=cube, json=batch).json()
    assert events_reply["config_version"] == time_reply["config_version"]


def test_other_users_cannot_touch_settings(client, auth, admin_auth):
    device_id, _ = pair_cube(client, auth)
    response = client.patch(f"{API}/devices/{device_id}/settings", headers=admin_auth, json={"buzzer_volume": 0})
    assert response.status_code == 404
