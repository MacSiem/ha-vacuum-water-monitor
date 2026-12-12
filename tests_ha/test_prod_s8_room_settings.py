"""PROD 12.12.2026 inside Home Assistant: an S8 MaxV Ultra changes its room
settings during a run and the water balance stays known.

Roborock-shaped registry (native roborock integration, model a97) with a
cleaning_mode select as on the PROD robot. States are synthetic and follow the
PROD record: refill, a run with cleaning_mode=mop / mop_intensity=intense /
mop_mode=standard, the robot's own change to vac_and_mop (15:21:11) and to
standard (15:21:20) 1 s after an area update, 17.8 m² more and three washes.
Every state change goes through the integration's event ticker; the tick clock
advances like the PROD timestamps.
"""
from __future__ import annotations

import time

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .test_ha_runtime import DOMAIN, VACUUM, _settle, _setup

MODE = "select.robot_cleaning_mode"


async def _setup_s8(hass: HomeAssistant):
    from custom_components.ha_vacuum_water_monitor import tick

    clock = {"now": int(time.time() * 1000)}
    real_tick = tick.tick_device

    def at_clock(hass_, device, state, *, now_ts=None):
        return real_tick(hass_, device, state, now_ts=clock["now"])

    storage = await _setup(hass)
    roborock = hass.config_entries.async_entries("roborock")[0]
    registry = er.async_get(hass)
    device_id = registry.async_get(VACUUM).device_id
    registry.async_get_or_create("select", "roborock", "robot_cleaning_mode", device_id=device_id,
                                 suggested_object_id="robot_cleaning_mode", translation_key="cleaning_mode",
                                 config_entry=roborock)
    hass.states.async_set(MODE, "mop")
    await hass.config_entries.async_reload(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
    await hass.async_block_till_done()
    storage = hass.data[DOMAIN]["storage"]
    tick.tick_device = at_clock
    return storage, clock, real_tick


def _robot(hass, status, vacuum, area, mode, intensity):
    hass.states.async_set(VACUUM, vacuum, {"status": status, "friendly_name": "Robot"})
    hass.states.async_set("sensor.robot_status", status)
    hass.states.async_set("sensor.robot_cleaning_area", str(area), {"unit_of_measurement": "m²"})
    hass.states.async_set("select.robot_mop_intensity", intensity)
    hass.states.async_set(MODE, mode)


def _estimate(hass, stored):
    from custom_components.ha_vacuum_water_monitor.discovery import descriptors_from_hass
    from custom_components.ha_vacuum_water_monitor.sensor_calculations import (
        apply_custom_calibration, build_vacuum_devices, estimate_water_state)

    settings = stored["settings"]
    device = next(apply_custom_calibration(d, settings) for d in build_vacuum_devices(
        settings, stored["tank_states"], descriptors_from_hass(hass)) if d["vacuum_entity"] == VACUUM)
    return estimate_water_state(device, stored["tank_states"][VACUUM], settings)


@pytest.mark.parametrize("together", [False, True], ids=["prod_timing", "same_update"])
async def test_room_settings_change_mid_run_keeps_a_known_decreasing_balance(hass: HomeAssistant, together) -> None:
    from custom_components.ha_vacuum_water_monitor import tick

    storage, clock, real_tick = await _setup_s8(hass)
    try:
        await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
        await _settle(hass)
        remaining = []

        async def step(seconds, status, vacuum, area, mode, intensity, *, settle=True):
            clock["now"] += seconds * 1000
            _robot(hass, status, vacuum, area, mode, intensity)
            if settle:
                await _settle(hass)
                stored = await storage.async_get_state()
                tank = stored["tank_states"][VACUUM]
                assert not tank.get("accounting_incomplete"), tank.get("last_accounting_interruption")
                estimate = _estimate(hass, stored)
                assert estimate["remaining_ml"] is not None, estimate
                remaining.append(estimate["remaining_ml"])

        await step(60, "cleaning", "cleaning", 0, "mop", "intense")
        for area in (0.1, 0.2, 0.3, 0.5, 0.6):
            await step(16, "cleaning", "cleaning", area, "mop", "intense")
        if together:
            # The area update and the new mode reach HA within one debounce window.
            await step(15, "cleaning", "cleaning", 0.9, "mop", "intense", settle=False)
            await step(1, "cleaning", "cleaning", 0.9, "vac_and_mop", "intense")
        else:
            await step(15, "cleaning", "cleaning", 0.9, "mop", "intense")
            await step(1, "cleaning", "cleaning", 0.9, "vac_and_mop", "intense")
        tank = (await storage.async_get_state())["tank_states"][VACUUM]
        if together:
            assert tank["last_accounting_reason"] == "setting_change_upper_bound"
            assert tank["last_setting_crossing"]["quantity"] == pytest.approx(0.3)
        else:
            assert tank["last_accounting_reason"] == "accounting_context_changed"
            assert "last_setting_crossing" not in tank
        await step(9, "cleaning", "cleaning", 0.9, "vac_and_mop", "standard")
        area = 0.9
        for index, tenth in enumerate([*range(16, 187, 5), 187]):
            area = tenth / 10
            await step(16, "cleaning", "cleaning", area, "vac_and_mop", "standard")
            if index in (8, 22):
                await step(16, "going_to_wash_the_mop", "cleaning", area, "vac_and_mop", "standard")
                await step(30, "washing_the_mop", "cleaning", area, "vac_and_mop", "standard")
                await step(70, "cleaning", "cleaning", area, "vac_and_mop", "standard")
        await step(16, "returning_home", "returning", area, "vac_and_mop", "standard")
        await step(60, "washing_the_mop", "docked", area, "vac_and_mop", "standard")
        await step(90, "charging", "docked", area, "vac_and_mop", "standard")
        assert remaining == sorted(remaining, reverse=True)
        tank = (await storage.async_get_state())["tank_states"][VACUUM]
        assert "last_accounting_interruption" not in tank
        # S8 owner estimate: standard route 6 ml/m², intense x1.3, 150 ml per wash.
        assert tank["cycle_action_totals"]["mop_wash"] == pytest.approx(450)
        assert tank["cycle_action_totals"]["floor_mopping"] == pytest.approx(0.9 * 7.8 + 17.8 * 6.0, abs=0.05)
        assert remaining[-1] == pytest.approx(4000 - tank["used_ml"], abs=0.5)
        entity = next(e.entity_id for e in er.async_get(hass).entities.values()
                      if e.platform == DOMAIN and e.unique_id.endswith("_vacuum_robot_water_remaining"))
        assert hass.states.get(entity).state not in ("unknown", "unavailable")
    finally:
        tick.tick_device = real_tick
