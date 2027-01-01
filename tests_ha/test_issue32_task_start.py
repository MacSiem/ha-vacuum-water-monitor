"""Issue 32 inside Home Assistant: a Dreame X50 Ultra task start keeps the balance.

Registry and entity names follow the reporting output in the issue. States are
synthetic. Every state change goes through the integration's event ticker.
"""
from __future__ import annotations

import time

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .test_ha_runtime import DOMAIN, _settle

VACUUM = "vacuum.saubi"
LOCKED = ("select.saubi_cleangenius", "select.saubi_cleangenius_mode",
          "select.saubi_auto_rewashing", "select.saubi_auto_recleaning")
IDLE = {
    "sensor.saubi_state": ("state", "charging_completed", {}),
    "sensor.saubi_cleaned_area": ("cleaned_area", "45", {"unit_of_measurement": "m²"}),
    "sensor.saubi_cleaning_time": ("cleaning_time", "50", {"unit_of_measurement": "min"}),
    "sensor.saubi_mop_pad": ("mop_pad", "installed", {}),
    "sensor.saubi_error": ("error", "no_error", {}),
    "sensor.saubi_self_wash_base_status": ("self_wash_base_status", "idle", {}),
    "select.saubi_washing_mode": ("washing_mode", "standard", {}),
    "select.saubi_self_clean_frequency": ("self_clean_frequency", "by_area", {}),
    "number.saubi_self_clean_area": ("self_clean_area", "20", {"min": 10, "max": 35}),
    "number.saubi_self_clean_time": ("self_clean_time", "25", {"min": 10, "max": 50}),
    "select.saubi_water_temperature": ("water_temperature", "normal", {}),
    "number.saubi_wetness_level": ("wetness_level", "16", {"min": 1, "max": 32}),
    "select.saubi_cleaning_route": ("cleaning_route", "standard", {}),
    "select.saubi_auto_rewashing": ("auto_rewashing", "in_deep_mode", {}),
    "select.saubi_auto_recleaning": ("auto_recleaning", "in_deep_mode", {}),
    "select.saubi_cleangenius": ("cleangenius", "routine_cleaning", {}),
    "select.saubi_cleangenius_mode": ("cleangenius_mode", "vacuum_and_mop", {}),
    "switch.saubi_smart_mop_washing": ("smart_mop_washing", "on", {}),
    "switch.saubi_auto_water_refilling": ("auto_water_refilling", "off", {}),
    "switch.saubi_customized_cleaning": ("customized_cleaning", "off", {}),
    "switch.saubi_mop_washing_with_detergent": ("mop_washing_with_detergent", "off", {}),
    "switch.saubi_mopping_with_detergent": ("mopping_with_detergent", "off", {}),
    "switch.saubi_auto_mount_mop": ("auto_mount_mop", "on", {}),
    "sensor.saubi_clean_water_tank_status": ("clean_water_tank_status", "installed", {}),
    "sensor.saubi_dirty_water_tank_status": ("dirty_water_tank_status", "installed", {}),
    "sensor.saubi_low_water_warning": ("low_water_warning", "no_warning", {}),
    "sensor.saubi_drainage_status": ("drainage_status", "idle", {}),
    "sensor.saubi_station_drainage_status": ("station_drainage_status", "idle", {}),
    "select.saubi_cleaning_mode": ("cleaning_mode", "sweeping_and_mopping", {}),
    "select.saubi_mop_pad_humidity": ("mop_pad_humidity", "moist", {}),
}


async def _setup_x50(hass: HomeAssistant):
    dreame = MockConfigEntry(domain="dreame_vacuum", title="Synthetic Dreame")
    dreame.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=dreame.entry_id, identifiers={("dreame_vacuum", "saubi")},
        manufacturer="Dreametech™", model="dreame.vacuum.r2538z", name="Saubi")
    registry = er.async_get(hass)
    registry.async_get_or_create("vacuum", "dreame_vacuum", "saubi", device_id=device.id,
                                 suggested_object_id="saubi", config_entry=dreame)
    for entity_id, (key, value, attributes) in IDLE.items():
        domain, object_id = entity_id.split(".")
        registry.async_get_or_create(domain, "dreame_vacuum", object_id, device_id=device.id,
                                     suggested_object_id=object_id, translation_key=key, config_entry=dreame)
        hass.states.async_set(entity_id, value, attributes)
    hass.states.async_set(VACUUM, "docked", {"friendly_name": "Saubi"})
    entry = MockConfigEntry(domain=DOMAIN, title="Vacuum Water Monitor", data={}, options={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    storage = hass.data[DOMAIN]["storage"]
    # Synthetic whole-cycle rate: the X50 profile publishes none. The reporter
    # mapped the station tank status sensors by hand.
    await storage.async_set_settings({"configured_devices": [{
        "vacuum_entity": VACUUM, "usage_ml_per_m2": {"default": 10},
        "dock_clean_water_sensor": "sensor.saubi_clean_water_tank_status",
        "dock_dirty_water_sensor": "sensor.saubi_dirty_water_tank_status"}]})
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    storage = hass.data[DOMAIN]["storage"]
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await hass.data[DOMAIN]["ticker"].run(None)
    await hass.data[DOMAIN]["ticker"].run(None)
    return storage


async def _set(hass: HomeAssistant, entity_id: str, value: str) -> None:
    old = hass.states.get(entity_id)
    hass.states.async_set(entity_id, value, dict(old.attributes) if old else {})
    await _settle(hass)


async def _tank(storage):
    return (await storage.async_get_state())["tank_states"][VACUUM]


def _known(hass: HomeAssistant, storage_state) -> bool:
    from custom_components.ha_vacuum_water_monitor.sensor_calculations import (
        apply_custom_calibration, build_vacuum_devices, estimate_water_state)
    from custom_components.ha_vacuum_water_monitor.discovery import descriptors_from_hass

    settings = storage_state["settings"]
    device = next(apply_custom_calibration(d, settings) for d in build_vacuum_devices(
        settings, {}, descriptors_from_hass(hass)) if d["vacuum_entity"] == VACUUM)
    return estimate_water_state(device, storage_state["tank_states"][VACUUM], settings)["remaining_ml"] is not None


@pytest.mark.parametrize("order", ["vacuum_then_selects", "selects_then_vacuum", "prewash_vacuum_docked"])
@pytest.mark.parametrize("cleaning_mode_locked", [True, False])
async def test_x50_task_start_keeps_the_balance(hass: HomeAssistant, order, cleaning_mode_locked) -> None:
    storage = await _setup_x50(hass)
    state = await storage.async_get_state()
    assert state["tank_states"][VACUUM]["used_ml"] == 0 and _known(hass, state)
    locked = LOCKED + (("select.saubi_cleaning_mode",) if cleaning_mode_locked else ())
    if order == "vacuum_then_selects":
        await _set(hass, VACUUM, "cleaning")
        await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
        for entity_id in locked:
            await _set(hass, entity_id, "unavailable")
    elif order == "selects_then_vacuum":
        for entity_id in locked:
            await _set(hass, entity_id, "unavailable")
        await _set(hass, VACUUM, "cleaning")
        await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
    else:
        for entity_id in locked:
            await _set(hass, entity_id, "unavailable")
        await _set(hass, "sensor.saubi_self_wash_base_status", "washing")
        await _set(hass, "sensor.saubi_state", "washing")
        state = await storage.async_get_state()
        assert _known(hass, state), state["tank_states"][VACUUM].get("last_accounting_interruption")
        await _set(hass, "sensor.saubi_self_wash_base_status", "idle")
        await _set(hass, VACUUM, "cleaning")
        await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
    for area in ("0", "1", "3", "5"):
        await _set(hass, "sensor.saubi_cleaned_area", area)
    state = await storage.async_get_state()
    tank = state["tank_states"][VACUUM]
    assert not tank.get("accounting_incomplete"), tank.get("last_accounting_interruption")
    assert _known(hass, state)
    assert tank["used_ml"] == pytest.approx(50)
    assert tank["last_consumption_context"]["settings"]["cleaning_mode"] == "sweeping_and_mopping"
    assert tank["last_consumption_context"]["observed_settings"]["cleangenius"]["value"] == "routine_cleaning"


async def test_x50_settings_lost_long_before_the_task_still_withhold(hass: HomeAssistant, monkeypatch) -> None:
    from custom_components.ha_vacuum_water_monitor import tick

    storage = await _setup_x50(hass)
    for entity_id in LOCKED:
        await _set(hass, entity_id, "unavailable")
    # The pre-run readings are older than the observation window by the time
    # the task starts, as after a long data gap.
    real_tick = tick.tick_device

    def later(hass_, device, state, *, now_ts=None):
        now = now_ts if now_ts is not None else int(time.time() * 1000)
        return real_tick(hass_, device, state, now_ts=now + 600_000)

    monkeypatch.setattr(tick, "tick_device", later)
    await _set(hass, VACUUM, "cleaning")
    await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
    await _set(hass, "sensor.saubi_cleaned_area", "0")
    await _set(hass, "sensor.saubi_cleaned_area", "2")
    state = await storage.async_get_state()
    # H7 (5.20.0): _setup_x50 configures an explicit Dreame user rate (not a
    # physical volume sensor), so unavailable controls degrade instead of
    # erasing the water level: 2 m2 * 10 ml/m2 = 20 ml, learning disabled.
    assert _known(hass, state)
    tank = state["tank_states"][VACUUM]
    assert not tank.get("accounting_incomplete")
    assert tank.get("cycle_degraded_setting") is True
    assert "observed_setting_unavailable" in (tank.get("cycle_degraded_reasons") or [])
    assert tank.get("session_accounting_valid") is False
    assert tank.get("used_ml") == pytest.approx(20.0)


# beta.4 diagnostics (issue 32): with CleanGenius on, Dreame also reports the
# wetness, route, customized cleaning and wash controls without a value while
# the robot is docked. Only the four task-lock selects carry readings.
HIDDEN_BY_CLEANGENIUS = (
    "number.saubi_wetness_level", "select.saubi_cleaning_route", "switch.saubi_customized_cleaning",
    "select.saubi_washing_mode", "select.saubi_self_clean_frequency", "number.saubi_self_clean_area",
    "number.saubi_self_clean_time", "select.saubi_water_temperature")


@pytest.mark.parametrize("order", ["vacuum_then_selects", "selects_then_vacuum", "prewash_vacuum_docked"])
@pytest.mark.parametrize("cleaning_mode_locked", [True, False])
async def test_x50_task_start_with_cleangenius_hidden_controls(hass: HomeAssistant, order, cleaning_mode_locked) -> None:
    storage = await _setup_x50(hass)
    for entity_id in HIDDEN_BY_CLEANGENIUS:
        await _set(hass, entity_id, "unavailable")
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await _settle(hass)
    state = await storage.async_get_state()
    assert not state["tank_states"][VACUUM].get("accounting_incomplete") and _known(hass, state)
    locked = LOCKED + (("select.saubi_cleaning_mode",) if cleaning_mode_locked else ())
    if order == "vacuum_then_selects":
        await _set(hass, VACUUM, "cleaning")
        await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
        for entity_id in locked:
            await _set(hass, entity_id, "unavailable")
    elif order == "selects_then_vacuum":
        for entity_id in locked:
            await _set(hass, entity_id, "unavailable")
        await _set(hass, VACUUM, "cleaning")
        await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
    else:
        for entity_id in locked:
            await _set(hass, entity_id, "unavailable")
        await _set(hass, "sensor.saubi_self_wash_base_status", "washing")
        await _set(hass, "sensor.saubi_state", "washing")
        state = await storage.async_get_state()
        assert _known(hass, state), state["tank_states"][VACUUM].get("last_accounting_interruption")
        await _set(hass, "sensor.saubi_self_wash_base_status", "idle")
        await _set(hass, VACUUM, "cleaning")
        await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
    for area in ("0", "1", "3", "5"):
        await _set(hass, "sensor.saubi_cleaned_area", area)
    state = await storage.async_get_state()
    tank = state["tank_states"][VACUUM]
    assert not tank.get("accounting_incomplete"), tank.get("last_accounting_interruption")
    assert _known(hass, state)
    assert tank["used_ml"] == pytest.approx(50)


async def test_x50_hidden_controls_without_cleangenius_still_withhold(hass: HomeAssistant) -> None:
    storage = await _setup_x50(hass)
    await _set(hass, "select.saubi_cleangenius", "off")
    for entity_id in HIDDEN_BY_CLEANGENIUS:
        await _set(hass, entity_id, "unavailable")
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await _settle(hass)
    await _set(hass, VACUUM, "cleaning")
    await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
    for area in ("0", "2"):
        await _set(hass, "sensor.saubi_cleaned_area", area)
    tank = await _tank(storage)
    # H7 (5.20.0): _setup_x50 configures an explicit Dreame user rate (not a
    # physical volume sensor), so unavailable controls degrade instead of
    # erasing the water level: 2 m2 * 10 ml/m2 = 20 ml, learning disabled.
    assert not tank.get("accounting_incomplete")
    assert tank.get("cycle_degraded_setting") is True
    assert "observed_setting_unavailable" in (tank.get("cycle_degraded_reasons") or [])
    assert tank.get("session_accounting_valid") is False
    assert tank.get("used_ml") == pytest.approx(20.0)


async def test_x50_hidden_control_that_returns_mid_task_then_drops_withholds(hass: HomeAssistant) -> None:
    storage = await _setup_x50(hass)
    for entity_id in HIDDEN_BY_CLEANGENIUS:
        await _set(hass, entity_id, "unavailable")
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await _settle(hass)
    await _set(hass, VACUUM, "cleaning")
    await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
    await _set(hass, "sensor.saubi_cleaned_area", "0")
    await _set(hass, "number.saubi_wetness_level", "16")
    await _set(hass, "number.saubi_wetness_level", "unavailable")
    await _set(hass, "sensor.saubi_cleaned_area", "2")
    tank = await _tank(storage)
    # PR #49 (base e21909d) includes wetness_level in _DREAME_MOP_CONTROLS, so
    # dropping back to unavailable while locked controls are unavailable caches
    # '16' and marks the current reset unverified rather than pausing.
    assert not tank.get("accounting_incomplete")
    assert tank.get("dreame_lock_unverified_reset") == tank["last_reset_ts"]
    assert tank.get("used_ml") == pytest.approx(20.0)


@pytest.mark.parametrize("dock_minutes", [1, 5, 60])
@pytest.mark.parametrize("order", ["vacuum_then_selects", "selects_then_vacuum"])
async def test_x50_cleangenius_turned_on_a_while_before_the_task(hass: HomeAssistant, monkeypatch, dock_minutes, order) -> None:
    """The controls CleanGenius hides had readings, then stay unavailable at the dock for a while."""
    from custom_components.ha_vacuum_water_monitor import tick

    storage = await _setup_x50(hass)
    offset = {"ms": 0}
    real_tick = tick.tick_device

    def shifted(hass_, device, state, *, now_ts=None):
        now = now_ts if now_ts is not None else int(time.time() * 1000)
        return real_tick(hass_, device, state, now_ts=now + offset["ms"])

    monkeypatch.setattr(tick, "tick_device", shifted)
    for entity_id in HIDDEN_BY_CLEANGENIUS:
        await _set(hass, entity_id, "unavailable")
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await _settle(hass)
    # Periodic dock updates every minute while the robot waits.
    for minute in range(dock_minutes):
        offset["ms"] += 60_000
        await _set(hass, "sensor.saubi_error", "no_error" if minute % 2 else "none")
    offset["ms"] += 5_000
    if order == "vacuum_then_selects":
        await _set(hass, VACUUM, "cleaning")
        await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
        for entity_id in LOCKED:
            await _set(hass, entity_id, "unavailable")
    else:
        for entity_id in LOCKED:
            await _set(hass, entity_id, "unavailable")
        offset["ms"] += 3_000
        await _set(hass, VACUUM, "cleaning")
        await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
    for area in ("0", "1", "3", "5"):
        offset["ms"] += 20_000
        await _set(hass, "sensor.saubi_cleaned_area", area)
    state = await storage.async_get_state()
    tank = state["tank_states"][VACUUM]
    assert not tank.get("accounting_incomplete"), tank.get("last_accounting_interruption")
    assert tank["used_ml"] == pytest.approx(50)


async def test_x50_task_started_right_after_a_refill_keeps_the_balance(hass: HomeAssistant) -> None:
    """Refill at the dock, then start at once: the previous run's area is the baseline, not exposure."""
    storage = await _setup_x50(hass)
    await _set(hass, "sensor.saubi_cleaned_area", "5")
    tank = await _tank(storage)
    # The setup refill is older than the duplicate-report window.
    await storage.async_set_tank_state(VACUUM, {**tank, "last_reset_ts": tank["last_reset_ts"] - 3_600_000})
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await _set(hass, VACUUM, "cleaning")
    await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
    for area in ("0", "1", "3", "5"):
        await _set(hass, "sensor.saubi_cleaned_area", area)
    state = await storage.async_get_state()
    tank = state["tank_states"][VACUUM]
    assert not tank.get("accounting_incomplete"), tank.get("last_accounting_interruption")
    assert tank["used_ml"] == pytest.approx(50) and _known(hass, state)


def _shift_ticks(monkeypatch):
    from custom_components.ha_vacuum_water_monitor import tick

    offset = {"ms": 0}
    real_tick = tick.tick_device

    def shifted(hass_, device, state, *, now_ts=None):
        now = now_ts if now_ts is not None else int(time.time() * 1000)
        return real_tick(hass_, device, state, now_ts=now + offset["ms"])

    monkeypatch.setattr(tick, "tick_device", shifted)
    return offset


async def _start(hass: HomeAssistant, order: str, locked) -> None:
    if order == "vacuum_then_selects":
        await _set(hass, VACUUM, "cleaning")
        await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
        for entity_id in locked:
            await _set(hass, entity_id, "unavailable")
    else:
        for entity_id in locked:
            await _set(hass, entity_id, "unavailable")
        await _set(hass, VACUUM, "cleaning")
        await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")


@pytest.mark.parametrize("dock", ["station_drying", "area_counter_moved"])
@pytest.mark.parametrize("order", ["vacuum_then_selects", "selects_then_vacuum"])
async def test_x50_hidden_controls_survive_an_unsettled_dock(hass: HomeAssistant, monkeypatch, dock, order) -> None:
    """Replay finding: a dock observation that is not 'settled' must not forget the hidden controls."""
    storage = await _setup_x50(hass)
    offset = _shift_ticks(monkeypatch)
    await _set(hass, "sensor.saubi_cleaned_area", "5")
    for entity_id in HIDDEN_BY_CLEANGENIUS:
        await _set(hass, entity_id, "unavailable")
    for minute in range(4):
        offset["ms"] += 60_000
        await _set(hass, "sensor.saubi_error", "no_error" if minute % 2 else "none")
    if dock == "station_drying":
        await _set(hass, "sensor.saubi_self_wash_base_status", "drying")
        offset["ms"] += 60_000
        await _set(hass, "sensor.saubi_error", "no_error")
        await _set(hass, "sensor.saubi_self_wash_base_status", "idle")
    else:
        await _set(hass, "sensor.saubi_cleaned_area", "0")
        await _set(hass, "sensor.saubi_cleaned_area", "5")
    # Refilled just before the task (the setup refill is moved out of the
    # duplicate-report window; the new one onto the shifted clock).
    tank = await _tank(storage)
    await storage.async_set_tank_state(VACUUM, {**tank, "last_reset_ts": tank["last_reset_ts"] - 3_600_000})
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await _settle(hass)
    tank = await _tank(storage)
    await storage.async_set_tank_state(VACUUM, {**tank, "last_reset_ts": tank["last_reset_ts"] + offset["ms"]})
    await _start(hass, order, LOCKED)
    for area in ("0", "1", "3", "5"):
        offset["ms"] += 20_000
        await _set(hass, "sensor.saubi_cleaned_area", area)
    state = await storage.async_get_state()
    tank = state["tank_states"][VACUUM]
    assert not tank.get("accounting_incomplete"), tank.get("last_accounting_interruption")
    assert tank["used_ml"] == pytest.approx(50) and _known(hass, state)


@pytest.mark.parametrize("order", ["vacuum_then_selects", "selects_then_vacuum"])
async def test_x50_second_task_soon_after_the_first(hass: HomeAssistant, order) -> None:
    """Replay finding: a task started within two minutes of the previous one does not inherit its lock."""
    storage = await _setup_x50(hass)
    locked = LOCKED + ("select.saubi_cleaning_mode",)
    for run in range(2):
        await _set(hass, "sensor.saubi_cleaned_area", "5")
        before = (await _tank(storage))["used_ml"]
        await _start(hass, order, locked)
        for area in ("0", "1", "3", "5"):
            await _set(hass, "sensor.saubi_cleaned_area", area)
        await _set(hass, VACUUM, "docked")
        await _set(hass, "sensor.saubi_state", "charging")
        for entity_id in locked:
            await _set(hass, entity_id, IDLE[entity_id][1])
        await _set(hass, "sensor.saubi_state", "charging_completed")
        state = await storage.async_get_state()
        tank = state["tank_states"][VACUUM]
        assert not tank.get("accounting_incomplete"), (run, tank.get("last_accounting_interruption"))
        assert tank["used_ml"] - before == pytest.approx(50) and _known(hass, state)
        assert not (tank.get("dreame_locked_settings") or {}).get("pending")


@pytest.mark.parametrize("hidden", [True, False])
@pytest.mark.parametrize("phase", ["washing", "adding_water"])
async def test_x50_task_starting_with_a_station_phase(hass: HomeAssistant, monkeypatch, phase, hidden) -> None:
    """Replay finding: the station reports adding_water before the robot leaves; that starts the lock too."""
    storage = await _setup_x50(hass)
    offset = _shift_ticks(monkeypatch)
    await _set(hass, "sensor.saubi_cleaned_area", "5")
    for entity_id in HIDDEN_BY_CLEANGENIUS if hidden else ():
        await _set(hass, entity_id, "unavailable")
    for minute in range(4):
        offset["ms"] += 60_000
        await _set(hass, "sensor.saubi_error", "no_error" if minute % 2 else "none")
    tank = await _tank(storage)
    await storage.async_set_tank_state(VACUUM, {**tank, "last_reset_ts": tank["last_reset_ts"] - 3_600_000})
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await _settle(hass)
    tank = await _tank(storage)
    await storage.async_set_tank_state(VACUUM, {**tank, "last_reset_ts": tank["last_reset_ts"] + offset["ms"]})
    for entity_id in LOCKED:
        await _set(hass, entity_id, "unavailable")
    await _set(hass, "sensor.saubi_self_wash_base_status", phase)
    await _set(hass, "sensor.saubi_state", "washing" if phase == "washing" else "clean_add_water")
    state = await storage.async_get_state()
    assert _known(hass, state), state["tank_states"][VACUUM].get("last_accounting_interruption")
    await _set(hass, "sensor.saubi_self_wash_base_status", "idle")
    await _set(hass, VACUUM, "cleaning")
    await _set(hass, "sensor.saubi_state", "sweeping_and_mopping")
    for area in ("0", "1", "3", "5"):
        offset["ms"] += 20_000
        await _set(hass, "sensor.saubi_cleaned_area", area)
    state = await storage.async_get_state()
    tank = state["tank_states"][VACUUM]
    assert not tank.get("accounting_incomplete"), tank.get("last_accounting_interruption")
    assert tank["used_ml"] == pytest.approx(50) and _known(hass, state)
