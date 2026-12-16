"""5.16.0 (audit J1 P1-2, P2-1): water notifications out of the box.

No blueprint, no YAML: a warning creates one HA notification per robot; a chosen
phone gets the same text; each event once per tank (restart and an unavailable or
unknown level never repeat it); empty after warning is a second event; a confirmed
refill re-arms them and removes the HA notification.
"""
from __future__ import annotations

import time

from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from pytest_homeassistant_custom_component.common import async_mock_service

from .test_ha_runtime import DOMAIN, VACUUM, _setup

NOTIFICATION = f"{DOMAIN}_water_vacuum_robot"


async def _notifications(hass_ws_client, hass) -> dict:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "persistent_notification/get"})
    response = await client.receive_json()
    return {item["notification_id"]: item for item in response["result"]}


async def _tank(hass: HomeAssistant, storage, **values) -> None:
    current = (await storage.async_get_state())["tank_states"].get(VACUUM, {})
    await storage.async_set_tank_state(VACUUM, {**current, **values})
    entry_id = hass.config_entries.async_entries(DOMAIN)[0].entry_id
    async_dispatcher_send(hass, f"{DOMAIN}_{entry_id}_updated", {})
    await hass.async_block_till_done()


# What the tick stores once the dock (or The tank is empty now) anchors an empty tank.
EMPTY = {"water_empty_active": True, "water_anchor_kind": "empty", "used_ml": 3800}


def _full(used_ml: float) -> dict:
    return {"used_ml": used_ml, "initialized": True, "cycle_full_confirmed": True,
            "refill_full_unconfirmed": False, "water_empty_active": False,
            "last_reset_ts": 1_765_000_000_000, "last_reset_iso": "2025-12-06T05:46:40+00:00",
            "last_reset_source": "card", "accounting_incomplete": False}


async def test_warning_creates_an_ha_notification_without_configuration(hass, hass_ws_client) -> None:
    hass.config.language = "pl"
    storage = await _setup(hass)
    await _tank(hass, storage, **_full(500))
    assert NOTIFICATION not in await _notifications(hass_ws_client, hass)
    # The dock clears its alarm, then the new tank runs low again.
    await _tank(hass, storage, used_ml=2800, water_empty_active=False, water_empty_acknowledged=False,
                water_anchor_kind=None)  # cautious level 16 %: warning
    notes = await _notifications(hass_ws_client, hass)
    assert NOTIFICATION in notes
    assert "Robot" in notes[NOTIFICATION]["message"] and " L" in notes[NOTIFICATION]["message"]
    assert "Wkrótce dolej wodę" in notes[NOTIFICATION]["title"]
    assert "," in notes[NOTIFICATION]["message"]  # Polish decimal comma


async def test_phone_gets_it_once_across_restart_unavailable_and_unknown(hass, hass_ws_client) -> None:
    storage = await _setup(hass)
    calls = async_mock_service(hass, "notify", "mobile_app_pixel")
    await storage.async_set_notification_settings({"notify_services": ["mobile_app_pixel"]})
    await _tank(hass, storage, **_full(500))
    await _tank(hass, storage, used_ml=2800)
    assert len(calls) == 1
    assert calls[0].data["title"].startswith("Refill the water soon")
    # Restart (reload) with the same level.
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    storage = hass.data[DOMAIN]["storage"]
    await _tank(hass, storage, used_ml=2810)
    assert len(calls) == 1
    # The robot goes unavailable and comes back; the level becomes unknown and returns.
    hass.states.async_set(VACUUM, "unavailable")
    await _tank(hass, storage, accounting_incomplete=True)
    hass.states.async_set(VACUUM, "docked", {"friendly_name": "Robot"})
    await _tank(hass, storage, accounting_incomplete=False)
    assert len(calls) == 1
    # Critical is a new event; then empty is another one.
    await _tank(hass, storage, used_ml=3200)
    assert len(calls) == 2 and calls[1].data["title"].startswith("Refill the water now")
    await _tank(hass, storage, **EMPTY)
    assert len(calls) == 3 and calls[2].data["title"].startswith("Water tank empty")
    assert "empty" in (await _notifications(hass_ws_client, hass))[NOTIFICATION]["message"]


async def test_empty_after_warning_and_a_refill_rearms(hass, hass_ws_client) -> None:
    storage = await _setup(hass)
    calls = async_mock_service(hass, "notify", "mobile_app_pixel")
    await storage.async_set_notification_settings({"notify_services": ["mobile_app_pixel"]})
    await _tank(hass, storage, **_full(2800))
    assert len(calls) == 1
    await _tank(hass, storage, **EMPTY)
    assert len(calls) == 2
    now = int(time.time() * 1000)
    await storage.async_reset_tank(VACUUM, "2026-12-16T10:00:00+00:00", now, source="service")
    await _tank(hass, storage)
    assert NOTIFICATION not in await _notifications(hass_ws_client, hass)
    # The dock clears its alarm, then the new tank runs low again.
    await _tank(hass, storage, used_ml=2800, water_empty_active=False, water_empty_acknowledged=False,
                water_anchor_kind=None)
    assert len(calls) == 3 and calls[2].data["title"].startswith("Refill the water soon")
    assert NOTIFICATION in await _notifications(hass_ws_client, hass)


async def test_events_can_be_switched_off_and_test_reaches_the_phone(hass, hass_ws_client) -> None:
    storage = await _setup(hass)
    calls = async_mock_service(hass, "notify", "mobile_app_pixel")
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/set_notification_settings", "notifications": {
        "events": {"warning": False}, "persistent": False, "notify_services": ["mobile_app_pixel"]}})
    assert (await client.receive_json())["success"]
    await _tank(hass, storage, **_full(2800))
    assert not calls
    assert NOTIFICATION not in await _notifications(hass_ws_client, hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/send_test_notification"})
    result = (await client.receive_json())["result"]
    assert result["delivered"] == ["notify.mobile_app_pixel"]
    assert len(calls) == 1
    await client.send_json_auto_id({"type": f"{DOMAIN}/set_notification_settings",
                                    "notifications": {"notify_services": ["Bad name"]}})
    assert not (await client.receive_json())["success"]
