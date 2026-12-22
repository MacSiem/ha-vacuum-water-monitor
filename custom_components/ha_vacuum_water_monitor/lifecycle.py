"""Cleanup callbacks that also run after a failed setup.

Home Assistant 2025.2 runs ``async_on_unload`` callbacks after an unload, but not
when ``async_setup_entry`` raises an ordinary exception. Every listener is
therefore remembered here too; each callback runs once, whoever calls it first.
"""

from __future__ import annotations

from collections.abc import Callable
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
_CLEANUPS = "_cleanups"


@callback
def async_on_unload(hass: HomeAssistant, entry: ConfigEntry, func: Callable[[], Any]) -> None:
    """Run ``func`` once: on unload, or when the setup fails."""
    pending = hass.data.setdefault(DOMAIN, {}).setdefault(_CLEANUPS, [])

    @callback
    def once() -> None:
        if once in pending:
            pending.remove(once)
            func()

    pending.append(once)
    entry.async_on_unload(once)


@callback
def async_run_cleanups(hass: HomeAssistant) -> None:
    """Run what is left, newest first; one failing callback does not stop the others."""
    for once in list(reversed(hass.data.get(DOMAIN, {}).get(_CLEANUPS, []))):
        try:
            once()
        except Exception:  # noqa: BLE001 - the setup error is the one to report
            _LOGGER.warning("Vacuum Water Monitor cleanup was incomplete", exc_info=True)
