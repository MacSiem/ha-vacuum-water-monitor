"""5.16.0 audit J2 (out of the box) and J4 (device/signal assignment) regression.

Synthetic registries shaped like each upstream integration (audit J2/J4, RED on
1498695): an unknown model gets the labelled generic prior, a reinstalled robot
integration keeps its history, a renamed lid sensor keeps refill detection.
"""
from __future__ import annotations

from datetime import timedelta
import json

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (MockConfigEntry, MockModule, async_fire_time_changed,
                                                          mock_integration)

DOMAIN = "ha_vacuum_water_monitor"
VAC = "vacuum.bot"


async def _settle(hass, seconds=3):
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def _step(hass, freezer, seconds=20):
    freezer.tick(timedelta(seconds=seconds))
    await _settle(hass, seconds)


def _robot(hass, platform, manufacturer, model, model_id, entities, *, uid="bot-1", entry=None, device_ident=None):
    upstream = entry or MockConfigEntry(domain=platform, title=platform)
    if entry is None:
        upstream.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=upstream.entry_id, identifiers={(platform, device_ident or uid)},
        manufacturer=manufacturer, model=model, model_id=model_id, name="Bot")
    reg = er.async_get(hass)
    reg.async_get_or_create("vacuum", platform, uid, device_id=device.id, suggested_object_id="bot",
                            config_entry=upstream)
    for domain, key, object_id, _state, _attrs in entities:
        reg.async_get_or_create(domain, platform, f"{uid}-{object_id}", device_id=device.id,
                                suggested_object_id=object_id, translation_key=key, config_entry=upstream)
    hass.states.async_set(VAC, "docked", {"friendly_name": "Bot"})
    for domain, _key, object_id, state, attrs in entities:
        hass.states.async_set(f"{domain}.{object_id}", state, attrs or {})
    return upstream, device


async def _vwm(hass):
    entry = MockConfigEntry(domain=DOMAIN, title="VWM", data={}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await _settle(hass)
    return hass.data[DOMAIN]["storage"]


async def _health(hass, client):
    # A fresh client per call: frozen-time jumps close an idle websocket.
    client = await hass.data["_vwm_audit_ws"](hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/health"})
    msg = await client.receive_json()
    return next((r for r in msg["result"]["robots"] if r["vacuum_entity"] == VAC), None)


def _remaining(hass):
    ent = next((e.entity_id for e in er.async_get(hass).entities.values()
                if e.platform == DOMAIN and e.unique_id.endswith("_water_remaining")), None)
    return hass.states.get(ent) if ent else None


def _issues(hass):
    return sorted(f"{i.translation_key}{'*' if i.is_fixable else ''}" for (d, _), i in ir.async_get(hass).issues.items()
                  if d == DOMAIN and i.active)


async def _snapshot(hass, client, label):
    report = await _health(hass, client) or {}
    state = _remaining(hass)
    rec = {"scenario": label,
           "profile": report.get("profile_key"), "integration": report.get("integration"),
           "tracks": report.get("tracks_water"), "capacity": report.get("capacity_ml"),
           "capacity_source": report.get("capacity_source"), "basis": report.get("estimate_basis"),
           "unc": report.get("uncertainty_percent"), "refill": report.get("refill_method"),
           "empty_button": report.get("manual_empty_button"), "can_calibrate": report.get("can_calibrate"),
           "checks": [c["id"] for c in report.get("checks", [])],
           "remaining": state.state if state else None,
           "reason": state.attributes.get("state_reason") if state else None,
           "source": state.attributes.get("source") if state else None,
           "issues": _issues(hass)}
    print("J2REC " + json.dumps(rec))
    return rec


async def _refill_and_run(hass, freezer, client, label, *, area=None, time_min=None, status=None, active="cleaning",
                          minutes=6, extra=None):
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _step(hass, freezer, 61)
    for entity, value in (extra or {}).items():
        hass.states.async_set(entity, value[0], value[1])
    hass.states.async_set(VAC, active, {"friendly_name": "Bot"})
    if status:
        hass.states.async_set(status[0], status[1])
    await _step(hass, freezer)
    for i in range(1, minutes + 1):
        if area:
            hass.states.async_set(area, str(2.0 * i), {"unit_of_measurement": "m²"})
        if time_min:
            hass.states.async_set(time_min, str(i), {"unit_of_measurement": "min"})
        hass.states.async_set(VAC, active, {"friendly_name": "Bot", "tick": i})
        await _step(hass, freezer, 60)
    hass.states.async_set(VAC, "docked", {"friendly_name": "Bot"})
    if status:
        hass.states.async_set(status[0], status[2])
    await _step(hass, freezer)
    await _step(hass, freezer, 61)
    return await _snapshot(hass, client, label + " after Refilled + 6 min / 12 m2")


# ------------------------------------------------------------------ J2


async def test_j2_ecovacs_t90_official(hass, hass_ws_client, freezer):
    _robot(hass, "ecovacs", "Ecovacs", "DEEBOT T90 PRO OMNI", "k2iwaq", [
        ("sensor", "stats_area", "bot_area", "0", {"unit_of_measurement": "m²"}),
        ("sensor", "stats_time", "bot_time", "0", {"unit_of_measurement": "min"}),
        ("select", "water_amount", "bot_water_amount", "medium", {"options": ["low", "medium", "high", "ultrahigh"]}),
        ("select", "work_mode", "bot_work_mode", "mop_and_vacuum", {"options": ["vacuum", "mop", "mop_and_vacuum", "mop_after_vacuum"]}),
        ("binary_sensor", "water_mop_attached", "bot_mop", "on", None),
        ("sensor", "station_state", "bot_station", "idle", None),
        ("sensor", "error", "bot_error", "0", None),
    ])
    await _vwm(hass)
    hass.data["_vwm_audit_ws"] = hass_ws_client
    client = None
    before = await _snapshot(hass, client, "ecovacs_t90 install")
    after = await _refill_and_run(hass, freezer, client, "ecovacs_t90", area="sensor.bot_area", time_min="sensor.bot_time")
    assert before["profile"] == "ecovacs_deebot_t90_pro_omni"
    assert after["remaining"] not in (None, "unknown", "unavailable") and float(after["remaining"]) < 100


async def test_j2_matter_generic_unknown_maker(hass, hass_ws_client, freezer):
    _robot(hass, "matter", "Narwal", "Freo Z Ultra", "9999", [
        ("sensor", "operational_state", "bot_status", "docked", None),
        ("select", "clean_mode", "bot_mode", "Mop", None),
        ("sensor", "operational_error", "bot_error", "no_error", None),
    ])
    await _vwm(hass)
    hass.data["_vwm_audit_ws"] = hass_ws_client
    client = None
    before = await _snapshot(hass, client, "matter_generic install")
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _step(hass, freezer, 61)
    after = await _snapshot(hass, client, "matter_generic after Refilled")
    # Goal: the user is told exactly what to do (tank size and/or a rate).
    assert before["checks"], "no guidance for an unknown Matter robot"
    assert before["basis"] == "generic_prior" and before["unc"] >= 65
    assert "unknown_capacity*" in before["issues"], before["issues"]


async def test_j2_roborock_unknown_model(hass, hass_ws_client, freezer):
    _robot(hass, "roborock", "Roborock", "roborock.vacuum.zz99", "zz99", [
        ("sensor", "status", "bot_status", "charging", None),
        ("sensor", "cleaning_area", "bot_area", "0", {"unit_of_measurement": "m²"}),
        ("select", "mop_mode", "bot_mop_mode", "standard", None),
        ("select", "mop_intensity", "bot_mop_intensity", "moderate", None),
        ("sensor", "dock_error", "bot_dock_error", "ok", None),
        ("binary_sensor", "mop_attached", "bot_mop", "on", None),
    ])
    await _vwm(hass)
    hass.data["_vwm_audit_ws"] = hass_ws_client
    client = None
    before = await _snapshot(hass, client, "roborock_unknown install")
    # The user follows the Repair: enter the tank size, then Refilled.
    entity = next(e.entity_id for e in er.async_get(hass).entities.values()
                  if e.platform == DOMAIN and e.unique_id.endswith("_tank_capacity"))
    await hass.services.async_call("number", "set_value", {"entity_id": entity, "value": 4000}, blocking=True)
    await _step(hass, freezer, 61)
    sized = await _snapshot(hass, client, "roborock_unknown tank size 4000")
    after = await _refill_and_run(hass, freezer, client, "roborock_unknown", area="sensor.bot_area",
                                  status=("sensor.bot_status", "cleaning", "charging"))
    assert after["remaining"] not in (None, "unknown", "unavailable") and float(after["remaining"]) < 100
    assert sized["can_calibrate"], "dock empty error not usable after the user entered the tank size"
    assert before["basis"] == "generic_prior" and "unknown_capacity*" in before["issues"]


async def test_j2_roborock_s5_max_no_dock(hass, hass_ws_client, freezer):
    _robot(hass, "roborock", "Roborock", "roborock.vacuum.s5e", "s5e", [
        ("sensor", "status", "bot_status", "charging", None),
        ("sensor", "cleaning_area", "bot_area", "0", {"unit_of_measurement": "m²"}),
        ("select", "mop_intensity", "bot_mop_intensity", "moderate", None),
        ("binary_sensor", "water_box_attached", "bot_box", "on", None),
        ("binary_sensor", "water_shortage", "bot_shortage", "off", None),
    ])
    await _vwm(hass)
    hass.data["_vwm_audit_ws"] = hass_ws_client
    client = None
    before = await _snapshot(hass, client, "roborock_s5max install")
    after = await _refill_and_run(hass, freezer, client, "roborock_s5max", area="sensor.bot_area",
                                  status=("sensor.bot_status", "cleaning", "charging"))
    assert before["capacity"] == 297
    assert after["remaining"] not in (None, "unknown", "unavailable") and float(after["remaining"]) < 100


async def test_j2_roborock_s8_out_of_the_box(hass, hass_ws_client, freezer):
    _robot(hass, "roborock", "Roborock", "roborock.vacuum.a97", "a97", [
        ("sensor", "status", "bot_status", "charging", None),
        ("sensor", "cleaning_area", "bot_area", "0", {"unit_of_measurement": "m²"}),
        ("select", "mop_mode", "bot_mop_mode", "standard", None),
        ("select", "mop_intensity", "bot_mop_intensity", "moderate", None),
        ("sensor", "dock_error", "bot_dock_error", "ok", None),
        ("binary_sensor", "mop_attached", "bot_mop", "on", None),
        ("binary_sensor", "clean_box_empty", "bot_clean_box", "off", None),
        ("binary_sensor", "water_shortage", "bot_shortage", "off", None),
    ])
    await _vwm(hass)
    hass.data["_vwm_audit_ws"] = hass_ws_client
    client = None
    before = await _snapshot(hass, client, "roborock_s8 install")
    after = await _refill_and_run(hass, freezer, client, "roborock_s8", area="sensor.bot_area",
                                  status=("sensor.bot_status", "cleaning", "charging"))
    assert before["refill"] == "dock_auto" and before["can_calibrate"]
    assert float(after["remaining"]) < 100


# ------------------------------------------------------------------ J4


S8_SIGNALS = [
    ("sensor", "status", "bot_status", "charging", None),
    ("sensor", "cleaning_area", "bot_area", "0", {"unit_of_measurement": "m²"}),
    ("select", "mop_mode", "bot_mop_mode", "standard", None),
    ("select", "mop_intensity", "bot_mop_intensity", "moderate", None),
    ("sensor", "dock_error", "bot_dock_error", "ok", None),
    ("binary_sensor", "mop_attached", "bot_mop", "on", None),
]


async def test_j4_reinstalling_the_robot_integration_keeps_history_and_calibration(hass, hass_ws_client, freezer):
    """Settings -> Devices & services -> Roborock -> Delete, then add Roborock again.

    Same robot, same unique_id and entity_id, new config entry. The tank balance,
    calibration, tank size and refill choices must stay with the robot."""
    mock_integration(hass, MockModule("roborock"))
    upstream, _ = _robot(hass, "roborock", "Roborock", "roborock.vacuum.a97", "a97", S8_SIGNALS)
    storage = await _vwm(hass)
    hass.data["_vwm_audit_ws"] = hass_ws_client
    client = None
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _step(hass, freezer, 61)
    tank = (await storage.async_get_state())["tank_states"][VAC]
    await storage.async_set_tank_state(VAC, {**tank, "used_ml": 1234.0, "calibration_factor": 1.2,
                                              "calibration_log_factors": [0.182322], "calibration_samples": 1})
    await _step(hass, freezer, 61)
    # The user removes the Roborock integration: its entities and device leave the registry.
    reg = er.async_get(hass)
    for e in list(reg.entities.values()):
        if e.config_entry_id == upstream.entry_id:
            reg.async_remove(e.entity_id)
    for d in list(dr.async_get(hass).devices.values()):
        if upstream.entry_id in d.config_entries:
            dr.async_get(hass).async_remove_device(d.id)
    await hass.config_entries.async_remove(upstream.entry_id)
    hass.states.async_remove(VAC)
    await _step(hass, freezer, 61)
    # ... and adds it again: a new config entry, same cloud device and unique ids.
    _robot(hass, "roborock", "Roborock", "roborock.vacuum.a97", "a97", S8_SIGNALS)
    await _step(hass, freezer, 61)
    await _step(hass, freezer, 61)
    state = await storage.async_get_state()
    after = state["tank_states"].get(VAC, {})
    rec = {"scenario": "reinstall roborock", "vac_used_ml": after.get("used_ml"),
           "vac_factor": after.get("calibration_factor"), "held": state.get("registry_identity_conflicts"),
           "remaining": getattr(_remaining(hass), "state", None), "issues": _issues(hass),
           "checks": [c["id"] for c in ((await _health(hass, client)) or {}).get("checks", [])]}
    print("J4REC " + json.dumps(rec))
    assert after.get("used_ml") == pytest.approx(1234.0), "history held after reinstalling the robot integration"
    assert after.get("calibration_factor") == pytest.approx(1.2)


async def test_j4_two_robots_same_model_are_tracked_separately(hass, hass_ws_client, freezer):
    upstream, _ = _robot(hass, "roborock", "Roborock", "roborock.vacuum.a97", "a97", S8_SIGNALS)
    reg = er.async_get(hass)
    dev2 = dr.async_get(hass).async_get_or_create(config_entry_id=upstream.entry_id,
        identifiers={("roborock", "bot-2")}, manufacturer="Roborock", model="roborock.vacuum.a97", model_id="a97",
        name="Bot 2")
    reg.async_get_or_create("vacuum", "roborock", "bot-2", device_id=dev2.id, suggested_object_id="bot2",
                            config_entry=upstream)
    for domain, key, object_id, st, attrs in S8_SIGNALS:
        reg.async_get_or_create(domain, "roborock", f"bot-2-{object_id}", device_id=dev2.id,
                                suggested_object_id=object_id.replace("bot_", "bot2_"), translation_key=key,
                                config_entry=upstream)
        hass.states.async_set(f"{domain}.{object_id.replace('bot_', 'bot2_')}", st, attrs or {})
    hass.states.async_set("vacuum.bot2", "docked")
    storage = await _vwm(hass)
    hass.data["_vwm_audit_ws"] = hass_ws_client
    client = None
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _step(hass, freezer, 61)
    state = await storage.async_get_state()
    report = await _health(hass, client)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/health"})
    robots = (await client.receive_json())["result"]["robots"]
    rec = {"scenario": "two robots", "robots": [(r["vacuum_entity"], r["initialized"], r.get("possible_duplicate_of"))
                                                for r in robots],
           "issues": _issues(hass)}
    print("J4REC " + json.dumps(rec))
    assert {r["vacuum_entity"] for r in robots} == {VAC, "vacuum.bot2"}
    assert state["tank_states"].get("vacuum.bot2", {}).get("initialized") is not True


@pytest.mark.parametrize("rename", [False, True], ids=["control_no_rename", "renamed"])
async def test_j4_renaming_the_bound_lid_sensor_keeps_refill_detection(hass, hass_ws_client, freezer, rename):
    """Settings -> Refilling binds an Aqara lid contact. The user later renames its entity_id
    (Settings -> Entities). Refill detection must follow the entity or the user must be told."""
    _robot(hass, "roborock", "Roborock", "roborock.vacuum.a97", "a97", S8_SIGNALS)
    zigbee = MockConfigEntry(domain="zha", title="zha")
    zigbee.add_to_hass(hass)
    reg = er.async_get(hass)
    reg.async_get_or_create("binary_sensor", "zha", "aqara-1", suggested_object_id="lid", config_entry=zigbee)
    hass.states.async_set("binary_sensor.lid", "off", {"device_class": "door"})
    storage = await _vwm(hass)
    hass.data["_vwm_audit_ws"] = hass_ws_client
    client = None
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/set_refill_settings", "vacuum_entity": VAC,
                                    "auto_refill": None, "button_entity": None, "lid_entity": "binary_sensor.lid"})
    res = await client.receive_json()
    print("J4REC set_refill_settings", json.dumps(res.get("success")), json.dumps(res.get("error")))
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _step(hass, freezer, 700)
    lid = "binary_sensor.lid"
    if rename:
        reg.async_update_entity("binary_sensor.lid", new_entity_id="binary_sensor.kitchen_dock_lid")
        hass.states.async_remove("binary_sensor.lid")
        lid = "binary_sensor.kitchen_dock_lid"
    hass.states.async_set(lid, "off", {"device_class": "door"})
    await _step(hass, freezer, 61)
    before = (await storage.async_get_state())["tank_states"][VAC]
    hass.states.async_set(lid, "on", {"device_class": "door"})
    await _step(hass, freezer, 30)
    hass.states.async_set(lid, "off", {"device_class": "door"})
    await _step(hass, freezer, 61)
    await _step(hass, freezer, 200)
    after = (await storage.async_get_state())["tank_states"][VAC]
    settings = await storage.async_get_settings()
    report = await _health(hass, client)
    rec = {"scenario": f"lid renamed={rename}", "bound": (settings.get("refill_settings") or {}).get(VAC),
           "refill_method": report.get("refill_method"), "checks": [c["id"] for c in report.get("checks", [])],
           "refills_before": len(before.get("refill_history") or []), "refills_after": len(after.get("refill_history") or [])}
    print("J4REC " + json.dumps(rec))
    followed = len(after.get("refill_history") or []) > len(before.get("refill_history") or [])
    warned = any(c in rec["checks"] for c in ("refill_signal_missing", "signal_unavailable", "refill_entity_missing"))
    assert followed or warned, "lid sensor rename silently disabled refill detection"


async def test_j4_counter_case_same_unique_id_while_old_entry_still_exists_is_held(hass, hass_ws_client, freezer):
    """Guard for the reinstall fix: the old config entry still exists (second account,
    disabled entry), the vacuum entity moves to another entry with the same platform and
    unique_id. HA cannot hold two registry entities with one (domain, platform, unique_id),
    so this is the closest ambiguous case: history must stay held, never merged."""
    upstream, _ = _robot(hass, "roborock", "Roborock", "roborock.vacuum.a97", "a97", S8_SIGNALS)
    storage = await _vwm(hass)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _step(hass, freezer, 61)
    tank = (await storage.async_get_state())["tank_states"][VAC]
    await storage.async_set_tank_state(VAC, {**tank, "used_ml": 1234.0})
    reg = er.async_get(hass)
    reg.async_remove(VAC)
    hass.states.async_remove(VAC)
    await _step(hass, freezer, 61)
    _robot(hass, "roborock", "Roborock", "roborock.vacuum.a97", "a97", [], uid="bot-1", device_ident="bot-1-b")
    await _step(hass, freezer, 61)
    state = await storage.async_get_state()
    assert hass.config_entries.async_get_entry(upstream.entry_id) is not None
    rec = {"scenario": "counter-case old entry alive", "vac_used_ml": state["tank_states"].get(VAC, {}).get("used_ml"),
           "held": state.get("registry_identity_conflicts")}
    print("J4REC " + json.dumps(rec))
    assert state["tank_states"].get(VAC, {}).get("used_ml") != 1234.0
