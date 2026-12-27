"""5.18.0 (#26): the dock's dirty-water tank.

A robot that reports the tank is shown as it reports it. For the others the
clean water counted since Emptied is compared with the tank's known size and is
labelled as an estimate. Robots without a known dirty tank get nothing new.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from .test_516_audit_j2j4 import DOMAIN, VAC, _robot, _step, _vwm
from .test_5161_issue26 import T90, _run

NOTE = f"{DOMAIN}_dirty_vacuum_bot"
EMPTIED = {"type": f"{DOMAIN}/mark_dirty_emptied", "vacuum_entity": VAC}


async def _t90(hass, **settings):
    _robot(hass, "ecovacs", "Ecovacs", "DEEBOT T90 PRO OMNI", "k2iwaq", T90)
    storage = await _vwm(hass)
    if settings:
        await storage.async_set_settings(settings)
    return storage


async def _roborock(hass, dock_error="ok", dirty_box=None):
    signals = [("sensor", "dock_error", "bot_dock_error", dock_error, None)]
    if dirty_box is not None:
        signals.append(("binary_sensor", "dirty_box_full", "bot_dirty_box", dirty_box, None))
    _robot(hass, "roborock", "Roborock", "roborock.vacuum.a97", "a97", signals)
    return await _vwm(hass)


async def _call(client, payload):
    await client.send_json_auto_id(payload)
    return await client.receive_json()


async def _dirty(client):
    result = await _call(client, {"type": f"{DOMAIN}/health"})
    return next(r for r in result["result"]["robots"] if r["vacuum_entity"] == VAC)["dirty_tank"]


async def _tank(hass):
    return (await hass.data[DOMAIN]["storage"].async_get_state())["tank_states"].get(VAC, {})


async def _set(hass, **values):
    """Store values and announce them like a tick does."""
    storage = hass.data[DOMAIN]["storage"]
    await storage.async_set_tank_state(VAC, {**await _tank(hass), **values})
    await _announce(hass)


async def _announce(hass):
    entry_id = hass.config_entries.async_entries(DOMAIN)[0].entry_id
    async_dispatcher_send(hass, f"{DOMAIN}_{entry_id}_updated", {})
    await hass.async_block_till_done()


async def _count(hass, used_ml, emptied_ts=1_797_000_000_000, **extra):
    await _set(hass, dirty_tank={"emptied_ts": emptied_ts, "used_ml": used_ml, "source": "card",
                                 "incomplete": False, **extra})


def _entity(hass, key):
    return next((row.entity_id for row in er.async_get(hass).entities.values()
                 if row.platform == DOMAIN and row.unique_id.endswith(key)), None)


async def _notes(client):
    result = await _call(client, {"type": "persistent_notification/get"})
    return {item["notification_id"]: item for item in result["result"]}


async def test_t90_estimate_counts_the_water_used_since_emptied(hass, hass_ws_client, freezer):
    await _t90(hass)
    client = await hass_ws_client(hass)
    first = await _dirty(client)
    assert first["source"] == "estimate" and first["reason"] == "awaiting_emptied"
    assert first["capacity_ml"] == 2200 and first["capacity_source"] == "model"
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    answer = await _call(client, EMPTIED)
    assert answer["success"] and answer["result"]["undo"]["kind"] == "dirty_emptied"
    await _step(hass, freezer, 61)
    await _run(hass, freezer)
    await _run(hass, freezer, start=0.0, settle=True)
    tank = await _tank(hass)
    assert tank["used_ml"] == 200 and tank["dirty_tank"]["used_ml"] == 200
    state = hass.states.get(_entity(hass, "dirty_tank"))
    assert state.state == "ok"
    assert state.attributes["source"] == "estimate" and state.attributes["estimated_percent"] == 9
    # A refill of the clean tank does not empty the dirty one.
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    tank = await _tank(hass)
    assert tank["used_ml"] == 0 and tank["dirty_tank"]["used_ml"] == 200


async def test_the_clean_tank_is_counted_the_same_with_and_without_emptied(hass, hass_ws_client, freezer):
    await _t90(hass)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _step(hass, freezer, 61)
    await _run(hass, freezer, settle=True)
    tank = await _tank(hass)
    assert tank["used_ml"] == 100
    assert "dirty_tank" not in tank and "dirty_action_seq" not in tank


async def test_emptied_by_action_and_button_survives_a_restart(hass, hass_ws_client):
    await _t90(hass)
    await _count(hass, 1900)
    assert hass.states.get(_entity(hass, "dirty_tank")).state == "nearly_full"
    await hass.services.async_call(DOMAIN, "mark_dirty_tank_emptied", {"entity_id": VAC}, blocking=True)
    assert (await _tank(hass))["dirty_tank"]["used_ml"] == 0
    await _count(hass, 700)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert (await _tank(hass))["dirty_tank"]["used_ml"] == 700
    await hass.services.async_call("button", "press", {"entity_id": _entity(hass, "dirty_tank_emptied")}, blocking=True)
    tank = (await _tank(hass))["dirty_tank"]
    assert tank["used_ml"] == 0 and tank["source"] == "entity"


async def test_undo_restores_the_count_and_adds_the_water_used_since(hass, hass_ws_client):
    await _t90(hass)
    await _count(hass, 900)
    client = await hass_ws_client(hass)
    undo = (await _call(client, EMPTIED))["result"]["undo"]
    assert undo["seconds"] == 30
    # A second press for the same emptied tank records nothing and offers no undo.
    assert (await _call(client, EMPTIED))["result"]["undo"] is None
    # Water used and the clean tank refilled in the meantime stay as they are.
    current = await _tank(hass)
    await _set(hass, dirty_tank={**current["dirty_tank"], "used_ml": 40})
    await _call(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VAC})
    done = await _call(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VAC, "token": undo["token"]})
    assert done["success"] and done["result"]["undone"] == "dirty_emptied"
    tank = await _tank(hass)
    assert tank["dirty_tank"]["used_ml"] == 940 and tank["initialized"] is True and tank["used_ml"] == 0
    again = await _call(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VAC, "token": undo["token"]})
    assert not again["success"]


async def test_undo_of_refilled_leaves_the_dirty_tank_alone(hass, hass_ws_client):
    await _t90(hass)
    await _count(hass, 900)
    client = await hass_ws_client(hass)
    refill = (await _call(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VAC}))["result"]["undo"]
    await _call(client, EMPTIED)
    assert (await _call(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VAC,
                                 "token": refill["token"]}))["success"]
    assert (await _tank(hass))["dirty_tank"]["used_ml"] == 0


async def test_emptied_during_a_tick_is_not_overwritten(hass):
    storage = await _t90(hass)
    await _count(hass, 900)
    before = await _tank(hass)
    from custom_components.ha_vacuum_water_monitor import dirty_tank
    expected = {VAC: dirty_tank.action_seq(before)}
    await hass.services.async_call(DOMAIN, "mark_dirty_tank_emptied", {"entity_id": VAC}, blocking=True)
    await storage.async_set_tank_states({VAC: {**before, "used_ml": 5}}, expected_action_seq=expected)
    assert (await _tank(hass))["dirty_tank"]["used_ml"] == 0


async def test_an_unknown_size_is_never_guessed_and_can_be_entered(hass, hass_ws_client):
    _robot(hass, "ecovacs", "Ecovacs", "DEEBOT FUTURE 1", "zzz999", T90)
    await _vwm(hass)
    client = await hass_ws_client(hass)
    assert await _dirty(client) is None
    assert _entity(hass, "dirty_tank") is None and _entity(hass, "dirty_tank_emptied") is None
    with pytest.raises(ServiceValidationError) as error:
        await hass.services.async_call(DOMAIN, "mark_dirty_tank_emptied", {"entity_id": VAC}, blocking=True)
    assert error.value.translation_key == "dirty_capacity_unknown"
    refused = await _call(client, EMPTIED)
    assert refused["error"]["code"] == "dirty_capacity_unknown"
    assert "dirty_tank" not in await _tank(hass)
    saved = await _call(client, {"type": f"{DOMAIN}/set_device_options", "vacuum_entity": VAC,
                                 "options": {"dirty_capacity_ml": 3000}})
    assert saved["success"]
    await hass.async_block_till_done()
    report = await _dirty(client)
    assert report["capacity_ml"] == 3000 and report["capacity_source"] == "user_option"
    assert _entity(hass, "dirty_tank") and _entity(hass, "dirty_tank_emptied")


@pytest.mark.parametrize(("dock_error", "status"), [
    ("ok", "ok"), ("waste_water_tank_full", "full"), ("dirty_tank_latch_open", "missing"), ("unavailable", None)])
async def test_roborock_dock_error_is_shown_as_reported(hass, hass_ws_client, dock_error, status):
    await _roborock(hass, dock_error)
    report = await _dirty(await hass_ws_client(hass))
    assert report["source"] == "robot" and report["status"] == status
    assert report["percent"] is None and report["can_mark_emptied"] is False
    assert _entity(hass, "dirty_tank_emptied") is None
    with pytest.raises(ServiceValidationError) as error:
        await hass.services.async_call(DOMAIN, "mark_dirty_tank_emptied", {"entity_id": VAC}, blocking=True)
    assert error.value.translation_key == "dirty_reported_by_robot"


async def test_the_dirty_box_sensor_wins_and_updates_at_once(hass, hass_ws_client):
    await _roborock(hass, "ok", "off")
    entity = _entity(hass, "dirty_tank")
    assert hass.states.get(entity).state == "ok"
    hass.states.async_set("binary_sensor.bot_dirty_box", "on")
    await hass.async_block_till_done()
    assert hass.states.get(entity).state == "full_or_missing"
    assert hass.states.get(entity).attributes["source"] == "robot"


@pytest.mark.parametrize(("code", "status"), [("302", "full"), ("318", "full"), ("304", "missing"), ("323", "full_or_missing")])
async def test_an_ecovacs_error_is_shown_while_it_lasts(hass, hass_ws_client, code, status):
    await _t90(hass)
    await _count(hass, 300)
    client = await hass_ws_client(hass)
    hass.states.async_set("sensor.bot_error", code)
    report = await _dirty(client)
    assert (report["source"], report["status"]) == ("robot", status)
    assert report["can_mark_emptied"] is True
    hass.states.async_set("sensor.bot_error", "0")
    report = await _dirty(client)
    assert (report["source"], report["percent"]) == ("estimate", 13)


async def test_an_interrupted_count_says_so(hass, hass_ws_client):
    await _t90(hass)
    await _count(hass, 0, incomplete=True)
    client = await hass_ws_client(hass)
    report = await _dirty(client)
    assert report["status"] is None and report["reason"] == "usage_unknown"
    await _count(hass, 1100, incomplete=True)
    report = await _dirty(client)
    assert report["percent"] == 50 and report["incomplete"] is True


async def test_estimate_notifies_once_per_threshold_until_emptied(hass, hass_ws_client):
    hass.config.language = "it"
    storage = await _t90(hass)
    phone = async_mock_service(hass, "notify", "mobile_app_pixel")
    await storage.async_set_notification_settings({"notify_services": ["mobile_app_pixel"]})
    client = await hass_ws_client(hass)
    await _count(hass, 500)
    assert NOTE not in await _notes(client) and not phone
    await _count(hass, 1800)  # 81 %: the warning threshold is 20 % from full
    assert "quasi pieno" in (await _notes(client))[NOTE]["title"] and "81%" in phone[0].data["message"]
    await _count(hass, 1850)
    assert len(phone) == 1
    await _count(hass, 2300)
    assert len(phone) == 2 and "(stima)" in phone[1].data["message"] and "Svuotato" in phone[1].data["message"]
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(phone) == 2
    await hass.services.async_call(DOMAIN, "mark_dirty_tank_emptied", {"entity_id": VAC}, blocking=True)
    await hass.async_block_till_done()
    assert NOTE not in await _notes(client)
    cycle = (await _tank(hass))["dirty_tank"]["emptied_ts"]
    await _count(hass, 1800, emptied_ts=cycle)
    assert len(phone) == 3


async def test_switched_off_reminders_stay_off_for_the_dirty_tank(hass, hass_ws_client):
    storage = await _t90(hass)
    await storage.async_set_notification_settings({"events": {"warning": False, "critical": False, "empty": False}})
    await _count(hass, 2300)
    assert NOTE not in await _notes(await hass_ws_client(hass))


async def test_robot_report_notifies_once_and_returns_after_ok(hass, hass_ws_client):
    await _roborock(hass, "ok")
    client = await hass_ws_client(hass)
    assert NOTE not in await _notes(client)
    hass.states.async_set("sensor.bot_dock_error", "waste_water_tank_full")
    await hass.async_block_till_done()
    assert NOTE in await _notes(client)
    hass.states.async_set("sensor.bot_dock_error", "ok")
    await hass.async_block_till_done()
    assert NOTE not in await _notes(client)


async def test_full_or_missing_waits_five_minutes(hass, hass_ws_client, freezer):
    """The same signal is on while someone empties the tank."""
    await _roborock(hass, "ok", "off")
    client = await hass_ws_client(hass)
    hass.states.async_set("binary_sensor.bot_dirty_box", "on")
    await hass.async_block_till_done()
    assert NOTE not in await _notes(client)
    freezer.tick(timedelta(seconds=302))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert "not in place" in (await _notes(client))[NOTE]["message"]


async def test_a_damaged_count_is_dropped_and_the_balance_kept(hass, hass_storage):
    _robot(hass, "ecovacs", "Ecovacs", "DEEBOT T90 PRO OMNI", "k2iwaq", T90)
    hass_storage[DOMAIN] = {"version": 1, "minor_version": 2, "key": DOMAIN, "data": {
        "settings": {}, "tank_states": {VAC: {"used_ml": 1234, "initialized": True, "last_reset_ts": 5,
                                              "dirty_tank": {"emptied_ts": "yesterday", "used_ml": None}}}}}
    await _vwm(hass)
    tank = await _tank(hass)
    assert "dirty_tank" not in tank and tank["used_ml"] == 1234


async def test_emptied_excludes_held_water_from_previous_dirty_cycle(hass, freezer):
    await _t90(hass)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _step(hass, freezer, 61)
    await _run(hass, freezer, minutes=4)
    before = await _tank(hass)
    assert before["sequential_phase"]["pending_ml"] == 80
    await hass.services.async_call(DOMAIN, "mark_dirty_tank_emptied", {"entity_id": VAC}, blocking=True)
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert await hass.config_entries.async_reload(entry.entry_id)
    for _ in range(10):
        await _step(hass, freezer, 61)
    tank = await _tank(hass)
    assert tank["used_ml"] == 80
    assert tank["dirty_tank"]["used_ml"] == 0
    await _run(hass, freezer, minutes=5, settle=True)
    tank = await _tank(hass)
    assert tank["used_ml"] == 180
    assert tank["dirty_tank"]["used_ml"] == 100


async def test_undo_emptied_restores_held_water_to_previous_cycle(hass, hass_ws_client, freezer):
    await _t90(hass)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _count(hass, 900)
    await _step(hass, freezer, 61)
    await _run(hass, freezer, minutes=4)
    client = await hass_ws_client(hass)
    undo = (await _call(client, EMPTIED))["result"]["undo"]
    # Drying ends the pending phase immediately, before the undo expires.
    hass.states.async_set("sensor.bot_station", "drying")
    await _step(hass, freezer, 1)
    await hass.data[DOMAIN]["ticker"].run({VAC})
    tank = await _tank(hass)
    assert tank["used_ml"] == 80 and tank["dirty_tank"]["used_ml"] == 0
    result = await _call(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VAC,
                                  "token": undo["token"]})
    assert result["success"]
    assert (await _tank(hass))["dirty_tank"]["used_ml"] == 980


def test_held_boundaries_follow_phase_confirmation_and_timeout():
    from custom_components.ha_vacuum_water_monitor import dirty_tank, phase_detection

    state = {"dirty_tank": {"used_ml": 50, "phase_excluded": {"pending": 80, "candidate": 30}}}
    before = {"candidate": True}
    after = {"candidate": False, "phase": "wet", "source": "wash_after_exposure"}
    dirty_tank.phase_transition(state, before, after, 50)
    assert state["dirty_tank"]["used_ml"] == 20
    assert state["dirty_tank"]["phase_excluded"] == {"pending": 0, "candidate": 0}

    state = {"dirty_tank": {"used_ml": 0, "phase_excluded": {"pending": 80, "candidate": 30}}}
    dirty_tank.phase_transition(state, before, {"candidate": False, "phase": "unknown"}, 0)
    assert state["dirty_tank"]["phase_excluded"] == {"pending": 110, "candidate": 0}
    dirty_tank.add_water(state, 70)  # 140 ml total held, learned wet share 50%
    dirty_tank.phase_settled(state, 0.5)
    assert state["dirty_tank"]["used_ml"] == 15


async def test_undo_before_held_phase_settles(hass, hass_ws_client, freezer):
    await _t90(hass)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _count(hass, 900)
    await _step(hass, freezer, 61)
    await _run(hass, freezer, minutes=4)
    client = await hass_ws_client(hass)
    undo = (await _call(client, EMPTIED))["result"]["undo"]
    result = await _call(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VAC,
                                  "token": undo["token"]})
    assert result["success"]
    hass.states.async_set("sensor.bot_station", "drying")
    await _step(hass, freezer, 1)
    await hass.data[DOMAIN]["ticker"].run({VAC})
    tank = await _tank(hass)
    assert tank["used_ml"] == 80 and tank["dirty_tank"]["used_ml"] == 980


def test_refill_discards_old_phase_boundary():
    from custom_components.ha_vacuum_water_monitor import dirty_tank, refill

    state = {"sequential_phase": {"pending_ml": 80, "candidate_ml": 0},
             "dirty_tank": {"used_ml": 0, "phase_excluded": {"pending": 80, "candidate": 0}}}
    refill.apply_refill(state, 1000000, "service", rebaseline=True)
    assert state["dirty_tank"]["phase_excluded"] == {"pending": 0, "candidate": 0}
    dirty_tank.add_water(state, 100)
    dirty_tank.phase_settled(state, 1)
    assert state["dirty_tank"]["used_ml"] == 100


@pytest.mark.parametrize("change_cycle", [False, True])
async def test_refill_undo_restores_dirty_boundary_even_if_cycle_changes(hass, hass_ws_client, freezer, change_cycle):
    await _t90(hass)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _step(hass, freezer, 601)
    await _run(hass, freezer, minutes=4)
    client = await hass_ws_client(hass)
    assert (await _tank(hass))["sequential_phase"]["pending_ml"] == 80
    if not change_cycle:
        assert (await _call(client, EMPTIED))["success"]
    refill = (await _call(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VAC}))["result"]["undo"]
    if change_cycle:
        assert (await _call(client, EMPTIED))["success"]
    assert (await _call(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VAC,
                                "token": refill["token"]}))["success"]
    hass.states.async_set("sensor.bot_station", "drying")
    await _step(hass, freezer, 1)
    await hass.data[DOMAIN]["ticker"].run({VAC})
    tank = await _tank(hass)
    assert tank["used_ml"] == 80 and tank["dirty_tank"]["used_ml"] == 0


def test_damaged_phase_boundaries_are_sanitized():
    from custom_components.ha_vacuum_water_monitor import dirty_tank
    count = dirty_tank.sanitize({"emptied_ts": 1, "used_ml": 0,
        "phase_excluded": {"pending": "bad", "candidate": float("nan")},
        "undo_phase_excluded": {"pending": None, "candidate": -2},
        "phase_excluded_settled": "bad", "undo_phase_excluded_settled": float("inf")})
    state = {"dirty_tank": count}
    dirty_tank.phase_transition(state, {"candidate": True}, {"phase": "unknown"}, 0)
    dirty_tank.phase_settled(state, 1)
    assert state["dirty_tank"]["incomplete"] is True


async def test_refill_undo_then_dirty_undo_restores_previous_boundary(hass, hass_ws_client, freezer):
    await _t90(hass)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _count(hass, 900)
    await _step(hass, freezer, 601)
    await _run(hass, freezer, minutes=4)
    client = await hass_ws_client(hass)
    refill = (await _call(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VAC}))["result"]["undo"]
    emptied = (await _call(client, EMPTIED))["result"]["undo"]
    assert (await _call(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VAC,
                                "token": refill["token"]}))["success"]
    hass.states.async_set("sensor.bot_station", "drying")
    await _step(hass, freezer, 1)
    await hass.data[DOMAIN]["ticker"].run({VAC})
    assert (await _tank(hass))["dirty_tank"]["used_ml"] == 0
    assert (await _call(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VAC,
                                "token": emptied["token"]}))["success"]
    assert (await _tank(hass))["dirty_tank"]["used_ml"] == 980


@pytest.mark.parametrize("excluded,expected", [(0, 980), (30, 950)])
async def test_dirty_undo_then_refill_undo_preserves_previous_boundary(hass, hass_ws_client, freezer, excluded, expected):
    await _t90(hass)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VAC}, blocking=True)
    await _count(hass, 900, phase_excluded={"pending": excluded, "candidate": 0})
    await _step(hass, freezer, 601)
    await _run(hass, freezer, minutes=4)
    client = await hass_ws_client(hass)
    emptied = (await _call(client, EMPTIED))["result"]["undo"]
    refill = (await _call(client, {"type": f"{DOMAIN}/reset_tank", "vacuum_entity": VAC}))["result"]["undo"]
    assert (await _call(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VAC, "token": emptied["token"]}))["success"]
    assert (await _call(client, {"type": f"{DOMAIN}/undo_action", "vacuum_entity": VAC, "token": refill["token"]}))["success"]
    hass.states.async_set("sensor.bot_station", "drying")
    await _step(hass, freezer, 1)
    await hass.data[DOMAIN]["ticker"].run({VAC})
    assert (await _tank(hass))["dirty_tank"]["used_ml"] == expected
