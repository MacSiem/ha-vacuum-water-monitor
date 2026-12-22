"""5.18.0: dashboard backups are pruned, and large ones are handled outside the event loop."""
from __future__ import annotations

import threading

from .test_ha_runtime import DOMAIN, _setup


async def _prepare(client, target, title):
    config = {"views": [{"title": title}]}
    await client.send_json_auto_id({"type": f"{DOMAIN}/dashboard_backup_prepare", "target": target,
                                    "before": config, "after": config})
    response = await client.receive_json()
    assert response["success"]
    return response["result"]["id"]


async def test_the_only_copy_of_a_dashboard_survives_many_newer_ones(hass, hass_ws_client, hass_storage):
    await _setup(hass)
    client = await hass_ws_client(hass)
    only = await _prepare(client, "holiday-home", "only")
    ids = [await _prepare(client, None, f"copy {index}") for index in range(30)]
    entries = hass_storage[f"{DOMAIN}.dashboard_backups"]["data"]["entries"]
    # The newest of each dashboard plus the ten newest others.
    assert set(entries) == {only, *ids[-11:]}
    await client.send_json_auto_id({"type": f"{DOMAIN}/dashboard_backup_get", "backup_id": only})
    assert (await client.receive_json())["result"]["before"] == {"views": [{"title": "only"}]}


def test_unreadable_entries_stay_and_do_not_replace_a_copy():
    from custom_components.ha_vacuum_water_monitor.dashboard_backup import prune_backups

    def entry(day, **extra):
        return {"user_id": "u", "target": None, "created": f"2026-12-{day:02d}T00:00:00+00:00",
                "before": {"views": []}, "after": {"views": []}, **extra}

    entries = {"old": entry(1), "broken": entry(9, created="?"), "text": "x", "newer_broken": entry(10, before=None)}
    assert prune_backups(entries, 0) == entries
    entries["new"] = entry(2)
    assert set(prune_backups(entries, 0)) == {"new", "broken", "text", "newer_broken"}
    # The clock was set back: the newest date wins, not the last written copy.
    assert set(prune_backups({"a": entry(5), "b": entry(3), "c": entry(4)}, 1)) == {"a", "c"}
    # Another person's copy of the same dashboard is a different subject.
    assert set(prune_backups({"a": entry(5), "b": entry(3, user_id="v")}, 0)) == {"a", "b"}


async def test_the_dashboard_is_encoded_outside_the_event_loop(hass, hass_ws_client, monkeypatch):
    from custom_components.ha_vacuum_water_monitor import dashboard_backup

    await _setup(hass)
    client = await hass_ws_client(hass)
    threads = []
    original = dashboard_backup.json.dumps

    class Json:
        loads = staticmethod(dashboard_backup.json.loads)

        @staticmethod
        def dumps(*args, **kwargs):
            threads.append(threading.current_thread() is threading.main_thread())
            return original(*args, **kwargs)

    monkeypatch.setattr(dashboard_backup, "json", Json)
    await _prepare(client, None, "x")
    assert threads == [False]
