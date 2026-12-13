"""The refill reminder blueprint fires on the cautious level, once per low tank."""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import shutil

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

ENTITY = "sensor.robot_water_remaining"
BLUEPRINT = Path(__file__).resolve().parents[1] / "blueprints/automation/ha_vacuum_water_monitor/refill_reminder.yaml"


async def _reminder(hass: HomeAssistant) -> list:
    target = Path(hass.config.path("blueprints/automation/ha_vacuum_water_monitor"))
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy(BLUEPRINT, target / "refill_reminder.yaml")
    fired: list = []
    hass.bus.async_listen("vwm_test_reminder", lambda event: fired.append(event))
    assert await async_setup_component(hass, "automation", {"automation": [{"id": "reminder", "use_blueprint": {
        "path": "ha_vacuum_water_monitor/refill_reminder.yaml",
        "input": {"water_remaining": ENTITY, "threshold": 20,
                  "reminder_actions": [{"event": "vwm_test_reminder"}]}}}]})
    await hass.async_block_till_done()
    return fired


def _set(hass: HomeAssistant, shown, low=None) -> None:
    attrs = {"unit_of_measurement": "%"}
    if low is not None:
        attrs["remaining_percent_low"] = low
    hass.states.async_set(ENTITY, str(shown), attrs)


async def _wait_minute(hass: HomeAssistant) -> None:
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=2))
    await hass.async_block_till_done()


async def test_reminder_comes_on_the_cautious_level_and_only_once(hass: HomeAssistant) -> None:
    _set(hass, 40, 33)
    fired = await _reminder(hass)
    _set(hass, 28, 18)  # shown 28 %, cautious 18 %: remind now, not at shown 20 %
    await _wait_minute(hass)
    assert len(fired) == 1
    _set(hass, 16, 6)  # shown crosses 20 % later: no second reminder
    await _wait_minute(hass)
    assert len(fired) == 1
    _set(hass, 100, 100)  # refilled
    await _wait_minute(hass)
    _set(hass, 27, 19)  # ran low again
    await _wait_minute(hass)
    assert len(fired) == 2


async def test_reminder_falls_back_to_the_shown_level_without_the_attribute(hass: HomeAssistant) -> None:
    _set(hass, 40)
    fired = await _reminder(hass)
    _set(hass, 25)
    await _wait_minute(hass)
    assert not fired
    _set(hass, 18)
    await _wait_minute(hass)
    assert len(fired) == 1
