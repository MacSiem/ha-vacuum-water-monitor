"""5.16.0 (audit J1 P1-3, P2-1): the reminder blueprint does not repeat after unavailable/unknown and covers empty."""
from __future__ import annotations

from homeassistant.core import HomeAssistant

from .test_refill_reminder_cautious import ENTITY, _reminder, _set, _wait_minute


async def test_no_second_reminder_after_sensor_unavailable(hass: HomeAssistant) -> None:
    # Tank low, reminder sent. VWM sensor becomes unavailable (HA restart with the
    # vacuum integration loading late, identity inactive, integration reload) and
    # comes back with the same low level: the user should not get the reminder again.
    _set(hass, 40, 33)
    fired = await _reminder(hass)
    _set(hass, 28, 18)
    await _wait_minute(hass)
    assert len(fired) == 1
    hass.states.async_set(ENTITY, "unavailable", {"restored": True})
    await _wait_minute(hass)
    _set(hass, 28, 18)
    await _wait_minute(hass)
    assert len(fired) == 1, f"duplicate reminder after unavailable: {len(fired)}"


async def test_empty_after_low_gives_second_reminder(hass: HomeAssistant) -> None:
    # Low reminder at cautious 18 %; dock then reports empty: VWM shows 0 % and
    # drops remaining_percent_low. Document what the user receives.
    _set(hass, 40, 33)
    fired = await _reminder(hass)
    _set(hass, 28, 18)
    await _wait_minute(hass)
    _set(hass, 0)  # water_empty: no remaining_percent_low attribute
    await _wait_minute(hass)
    assert len(fired) == 2


async def test_empty_reminder_missing_when_shown_already_low(hass: HomeAssistant) -> None:
    # shown already under the threshold before the empty alarm: no empty notice at all.
    _set(hass, 40, 33)
    fired = await _reminder(hass)
    _set(hass, 16, 6)
    await _wait_minute(hass)
    assert len(fired) == 1
    _set(hass, 0)
    await _wait_minute(hass)
    assert len(fired) == 2, "empty tank produced no notification"


async def test_balance_unknown_flap_repeats_reminder(hass: HomeAssistant) -> None:
    # shortage/low anchor or unconfirmed refill makes the attribute disappear while
    # the level stays low; returning to the same low level repeats the reminder.
    _set(hass, 28, 18)
    fired = await _reminder(hass)
    _set(hass, 26, 16)
    await _wait_minute(hass)
    n = len(fired)
    hass.states.async_set(ENTITY, "unknown", {"unit_of_measurement": "%"})
    await _wait_minute(hass)
    _set(hass, 26, 16)
    await _wait_minute(hass)
    assert len(fired) == n, f"reminder repeated after unknown: {len(fired)} vs {n}"
