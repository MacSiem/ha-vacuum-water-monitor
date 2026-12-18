"""Native water notifications, out of the box (5.16.0).

Without a blueprint or YAML each robot gets a Home Assistant notification when
its cautious water level reaches the warning or critical threshold and when the
tank is confirmed empty. Optionally the same text goes to chosen phones
(notify.mobile_app_*). Each event is sent once per tank: the memory is kept in
the Store, so a restart or an unavailable sensor never repeats it. A confirmed
full refill re-arms the events; any refill removes the HA notification.
"""
from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, signal_vacuum_water_updated
from .entity import vacuum_display_name
from .sensor_calculations import build_vacuum_devices, estimate_water_state, filter_active_devices, water_level_alert
from .storage import VacuumWaterStorage, notification_settings

_LOGGER = logging.getLogger(__name__)

# Higher events imply the lower ones: empty after critical, never warning after critical.
EVENT_ORDER = ("warning", "critical", "empty")
TEST_NOTIFICATION_ID = f"{DOMAIN}_notification_test"

TEXT = {
    "en": {
        "warning": ("Refill the water soon: {name}", "{name}: about {range} of clean water left. Refill the tank soon."),
        "critical": ("Refill the water now: {name}", "{name}: only about {range} of clean water left. Refill the tank before the next mopping."),
        "empty": ("Water tank empty: {name}", "{name}: the clean-water tank is empty. Refill it and press Refilled."),
        "unknown": ("Water level unknown: {name}", "{name}: the remaining water is unknown. Open the water card and confirm the tank."),
        "test": ("Vacuum Water Monitor: test", "Test notification. Water reminders for your robots will look like this."),
    },
    "pl": {
        "warning": ("Wkrótce dolej wodę: {name}", "{name}: zostało około {range} czystej wody. Wkrótce dolej wodę do zbiornika."),
        "critical": ("Dolej wodę teraz: {name}", "{name}: zostało tylko około {range} czystej wody. Dolej wodę przed następnym mopowaniem."),
        "empty": ("Zbiornik wody pusty: {name}", "{name}: zbiornik czystej wody jest pusty. Napełnij go i naciśnij Dolano."),
        "unknown": ("Poziom wody nieznany: {name}", "{name}: pozostała ilość wody jest nieznana. Otwórz kartę wody i potwierdź zbiornik."),
        "test": ("Vacuum Water Monitor: test", "Powiadomienie testowe. Tak będą wyglądać przypomnienia o wodzie dla robotów."),
    },
    "it": {
        "warning": ("Rabbocca presto l'acqua: {name}", "{name}: restano circa {range} di acqua pulita. Rabbocca presto il serbatoio."),
        "critical": ("Rabbocca subito l'acqua: {name}", "{name}: restano solo circa {range} di acqua pulita. Rabbocca il serbatoio prima del prossimo lavaggio."),
        "empty": ("Serbatoio dell'acqua vuoto: {name}", "{name}: il serbatoio dell'acqua pulita è vuoto. Riempilo e premi Refilled."),
        "unknown": ("Livello dell'acqua sconosciuto: {name}", "{name}: l'acqua rimasta è sconosciuta. Apri la scheda dell'acqua e conferma il serbatoio."),
        "test": ("Vacuum Water Monitor: test", "Notifica di prova. I promemoria sull'acqua dei tuoi robot avranno questo aspetto."),
    },
}


def _lang(hass: HomeAssistant) -> str:
    """pl and it have their own texts; every other language reads English."""
    code = str(getattr(hass.config, "language", "") or "").lower()
    return next((lang for lang in ("pl", "it") if code.startswith(lang)), "en")


def notification_id(vacuum_entity: str) -> str:
    return f"{DOMAIN}_water_{vacuum_entity.replace('.', '_')}"


def _litres(tenths: int, lang: str) -> str:
    """Litres with one decimal (the card's format); exactly 0 is "0"."""
    text = "0" if tenths <= 0 else f"{tenths / 10:.1f}"
    return text.replace(".", ",") if lang in {"pl", "it"} else text


def water_range_text(estimate: dict[str, Any], lang: str) -> str:
    """The remaining water as the card shows it: cautious bound to estimate, in litres and %."""
    total = estimate.get("total_ml")
    remaining = estimate.get("remaining_ml")
    percent = estimate.get("remaining_percent")
    low_percent = estimate.get("remaining_percent_low", percent)
    if not isinstance(remaining, (int, float)) or not isinstance(total, (int, float)) or total <= 0:
        return f"{percent}%" if isinstance(percent, (int, float)) else "?"
    low = total * low_percent / 100 if isinstance(low_percent, (int, float)) else remaining
    # Rounded outwards to 0.1 L like the card: the range never narrows or collapses.
    low_tenths = max(0, math.floor(max(0.0, min(low, remaining)) / 100 + 1e-6))
    high_tenths = max(low_tenths, math.ceil(max(0.0, remaining) / 100 - 1e-6))
    lower, upper = _litres(low_tenths, lang), _litres(high_tenths, lang)
    litres = lower if low_tenths == high_tenths else f"{lower}–{upper}"
    shown = f" ({round(percent)}%)" if isinstance(percent, (int, float)) else ""
    return f"{litres} L{shown}"


def robot_estimates(hass: HomeAssistant, settings: dict[str, Any],
                    tank_states: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    """(device, tank_state, estimate) per tracked robot, the same view the sensors show."""
    from .external_counter import apply_external_view, project_auxiliary, project_external_counter

    from .tick import list_vacuums

    try:
        discovered = list_vacuums(hass)
    except Exception:  # noqa: BLE001 - same fallback as the sensors
        discovered = []
    known = {str(item.get("entity_id")) for item in discovered if isinstance(item, dict) and item.get("entity_id")}
    result = []
    for device in filter_active_devices(build_vacuum_devices(settings, tank_states, discovered), known, tank_states):
        vacuum = device.get("vacuum_entity")
        stored = tank_states.get(vacuum)
        if not isinstance(vacuum, str) or not isinstance(stored, dict):
            continue
        tank_state = VacuumWaterStorage.default_tank_state()
        tank_state.update(stored)
        external = project_external_counter(hass, device, settings)
        if external is not None:
            apply_external_view(tank_state, external)
        if device.get("last_reset_entity") or external is not None:
            tank_state["last_reset_iso"] = project_auxiliary(hass, device).get("last_reset")
        result.append((device, tank_state, estimate_water_state(device, tank_state, settings)))
    return result


def current_event(estimate: dict[str, Any], settings: dict[str, Any], tank_state: dict[str, Any]) -> str | None:
    """warning / critical / empty / unknown / None (nothing to say)."""
    level = water_level_alert(estimate, settings.get("warning_threshold"), settings.get("critical_threshold"))
    if level == "empty" and tank_state.get("water_empty_acknowledged"):
        return None  # refilled; only the dock's alarm is still showing
    if level in EVENT_ORDER:
        return level
    if level is None and tank_state.get("initialized") and estimate.get("total_ml"):
        return "unknown"
    return None


class WaterNotifier:
    """Evaluates every robot after each Store update; one pass at a time."""

    def __init__(self, hass: HomeAssistant, storage: VacuumWaterStorage) -> None:
        self.hass = hass
        self.storage = storage
        self._lock = asyncio.Lock()
        self._again = False
        self._task: asyncio.Task | None = None

    @callback
    def schedule(self, _payload: Any = None) -> None:
        if self._task is not None and not self._task.done():
            self._again = True
            return
        self._task = self.hass.async_create_task(self._run(), f"{DOMAIN}_notifications")

    async def _run(self) -> None:
        while True:
            self._again = False
            try:
                await self.async_evaluate()
            except Exception:  # noqa: BLE001 - a notification must never break tracking
                _LOGGER.exception("Water notification check failed")
            if not self._again:
                return

    async def async_evaluate(self) -> None:
        async with self._lock:
            state = await self.storage.async_get_state()
            settings = state.get("settings") or {}
            config = notification_settings(settings)
            memory = await self.storage.async_get_notification_state()
            for device, tank_state, estimate in robot_estimates(self.hass, settings, state.get("tank_states") or {}):
                await self._evaluate_robot(device, tank_state, estimate, settings, config, memory)

    async def _evaluate_robot(self, device, tank_state, estimate, settings, config, memory) -> None:
        vacuum = device["vacuum_entity"]
        before = memory.get(vacuum) if isinstance(memory.get(vacuum), dict) else None
        record = dict(before or {"cycle": None, "reset_ts": None, "sent": []})
        reset_ts = tank_state.get("last_reset_ts") or None
        confirmed = bool(tank_state.get("initialized") and tank_state.get("refill_full_unconfirmed") is not True
                         and tank_state.get("cycle_full_confirmed") is not False)
        cycle = reset_ts if confirmed else None
        if before is not None and reset_ts != record.get("reset_ts"):
            # Any refill makes the HA notification stale.
            self._dismiss(vacuum)
            record["sent"] = [item for item in (record.get("sent") or []) if item != "unknown"]
        if cycle is not None and cycle != record.get("cycle"):
            # A confirmed full tank re-arms every event.
            if before is not None and record.get("sent"):
                self._dismiss(vacuum)
            record["cycle"], record["sent"] = cycle, []
        record["reset_ts"] = reset_ts
        event = current_event(estimate, settings, tank_state)
        sent = list(record.get("sent") or [])
        to_send = None
        if event in EVENT_ORDER and event not in sent:
            # Mark this and every lower event: critical after warning is new, warning after critical is not.
            for item in EVENT_ORDER[:EVENT_ORDER.index(event) + 1]:
                if item not in sent:
                    sent.append(item)
            to_send = event
        elif event == "unknown" and "unknown" not in sent:
            sent.append("unknown")
            to_send = event
        record["sent"] = sent
        if record != before:
            await self.storage.async_set_notification_state(vacuum, record)
        if to_send and config["events"].get(to_send):
            await self._send(vacuum, to_send, estimate, config)

    def _texts(self, vacuum: str, event: str, estimate: dict[str, Any]) -> tuple[str, str]:
        lang = _lang(self.hass)
        title, message = TEXT[lang][event]
        name = vacuum_display_name(self.hass, vacuum)
        values = {"name": name, "range": water_range_text(estimate, lang)}
        return title.format(**values), message.format(**values)

    async def _send(self, vacuum: str, event: str, estimate: dict[str, Any], config: dict[str, Any]) -> None:
        title, message = self._texts(vacuum, event, estimate)
        await self._deliver(title, message, config, notification_id(vacuum))

    async def _deliver(self, title: str, message: str, config: dict[str, Any], persistent_id: str) -> list[str]:
        delivered = []
        if config.get("persistent"):
            from homeassistant.components import persistent_notification

            persistent_notification.async_create(self.hass, message, title=title, notification_id=persistent_id)
            delivered.append("persistent_notification")
        for service in config.get("notify_services") or []:
            if not self.hass.services.has_service("notify", service):
                _LOGGER.warning("Notify service notify.%s is not available", service)
                continue
            try:
                await self.hass.services.async_call("notify", service, {"title": title, "message": message},
                                                    blocking=True)
                delivered.append(f"notify.{service}")
            except Exception as err:  # noqa: BLE001 - one phone must not stop the others
                _LOGGER.warning("Could not send the water notification to notify.%s: %s", service, err)
        return delivered

    async def async_send_test(self) -> list[str]:
        state = await self.storage.async_get_state()
        config = notification_settings(state.get("settings") or {})
        title, message = TEXT[_lang(self.hass)]["test"]
        return await self._deliver(title, message, config, TEST_NOTIFICATION_ID)

    def _dismiss(self, vacuum: str) -> None:
        from homeassistant.components import persistent_notification

        persistent_notification.async_dismiss(self.hass, notification_id(vacuum))


async def async_setup_notifications(hass: HomeAssistant, entry_id: str, storage: VacuumWaterStorage) -> WaterNotifier:
    from homeassistant.setup import async_setup_component

    await async_setup_component(hass, "persistent_notification", {})
    notifier = WaterNotifier(hass, storage)
    unsub = async_dispatcher_connect(hass, signal_vacuum_water_updated(entry_id), notifier.schedule)
    notifier.unsub = unsub
    notifier.schedule()
    return notifier
