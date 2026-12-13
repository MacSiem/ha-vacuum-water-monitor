"""A tick that lands while Home Assistant stops is not an integration error.

The storage refuses writes while Core stops (it cannot confirm them). A state
change in flight during a restart used to log that refusal as an ERROR with a
traceback (min-from5144 replay, Core 2025.1.4).
"""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.core import CoreState, HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .test_ha_runtime import DOMAIN, VACUUM, _robot_states, _settle, _setup


async def test_tick_during_stop_is_not_logged_as_an_error(hass: HomeAssistant, caplog) -> None:
    await _setup(hass)
    await _settle(hass)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await _settle(hass)
    caplog.clear()
    caplog.set_level(logging.DEBUG, logger="custom_components.ha_vacuum_water_monitor")
    hass.set_state(CoreState.stopping)
    try:
        _robot_states(hass, status="cleaning", vacuum="cleaning", area="0")
        await _settle(hass)
        _robot_states(hass, status="cleaning", vacuum="cleaning", area="3")
        await _settle(hass)
        # The 60 s heartbeat writes without a save delay.
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
        await hass.async_block_till_done()
    finally:
        hass.set_state(CoreState.running)
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR and "Water state tick failed" in r.getMessage()]
    assert errors == []
    assert any("while Home Assistant stops" in r.getMessage() for r in caplog.records), "the skip is still visible at debug level"


async def _tick_with_failing_write(hass: HomeAssistant, caplog, monkeypatch, state: CoreState) -> list:
    from homeassistant.helpers.storage import Store
    from homeassistant.util.file import WriteError

    await _setup(hass)
    await _settle(hass)
    await hass.services.async_call(DOMAIN, "mark_refilled", {"entity_id": VACUUM}, blocking=True)
    await _settle(hass)
    caplog.clear()
    caplog.set_level(logging.DEBUG, logger="custom_components.ha_vacuum_water_monitor")

    async def failed_write(*_args, **_kwargs):
        raise WriteError("synthetic disk error")

    hass.set_state(state)
    try:
        with monkeypatch.context() as fault:
            fault.setattr(Store, "_async_write_data", failed_write)
            _robot_states(hass, status="cleaning", vacuum="cleaning", area="0")
            await _settle(hass)
            _robot_states(hass, status="cleaning", vacuum="cleaning", area="3")
            await _settle(hass)
            async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=61))
            await hass.async_block_till_done()
    finally:
        hass.set_state(CoreState.running)
    return [r for r in caplog.records if r.levelno >= logging.ERROR and "Water state tick failed" in r.getMessage()]


async def test_tick_during_final_write_is_not_logged_as_an_error(hass: HomeAssistant, caplog, monkeypatch) -> None:
    """FINAL_WRITE is the last stage of the same stop: a write that fails then is not an integration error.

    Home Assistant's storage helper reports the disk error itself; VWM keeps the last
    confirmed state and only notes the skipped tick at debug level.
    """
    errors = await _tick_with_failing_write(hass, caplog, monkeypatch, CoreState.final_write)
    assert errors == []
    assert any("while Home Assistant stops" in r.getMessage() for r in caplog.records)


async def test_failed_write_while_running_is_still_an_error(hass: HomeAssistant, caplog, monkeypatch) -> None:
    errors = await _tick_with_failing_write(hass, caplog, monkeypatch, CoreState.running)
    assert errors, "a write failure outside shutdown must stay visible as an error"
