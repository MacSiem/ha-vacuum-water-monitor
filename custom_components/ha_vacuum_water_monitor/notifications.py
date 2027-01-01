"""Native water notifications, out of the box (5.16.0).

Without a blueprint or YAML each robot gets a Home Assistant notification when
its cautious water level reaches the warning or critical threshold and when the
tank is confirmed empty. Optionally the same text goes to chosen phones
(notify.mobile_app_*). Each event is sent once per tank: the memory is kept in
the Store, so a restart or an unavailable sensor never repeats it. A confirmed
full refill re-arms the events; any refill removes the HA notification.

The dock's dirty-water tank (5.18.0) has its own notification, sent once until
the user presses Emptied or the robot reports the tank as fine again.
"""
from __future__ import annotations

import asyncio
import logging
import math
import time
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later

from . import dirty_tank
from .const import DOMAIN, signal_vacuum_water_updated
from .entity import vacuum_display_name
from .estimation import is_assumed_full_after_empty
from .sensor_calculations import build_vacuum_devices, estimate_water_state, filter_active_devices, water_level_alert
from .storage import VacuumWaterStorage, notification_settings

_LOGGER = logging.getLogger(__name__)

# Higher events imply the lower ones: empty after critical, never warning after critical.
EVENT_ORDER = ("warning", "critical", "empty")
TEST_NOTIFICATION_ID = f"{DOMAIN}_notification_test"
# "Full or not in place" is also true while someone empties the tank.
DIRTY_FAULT_SECONDS = 300

TEXT = {
    "en": {
        "warning": ("Refill the water soon: {name}", "{name}: about {range} of clean water left. Refill the tank soon."),
        "critical": ("Refill the water now: {name}", "{name}: only about {range} of clean water left. Refill the tank before the next mopping."),
        "empty": ("Water tank empty: {name}", "{name}: the clean-water tank is empty. Refill it and press Refilled."),
        "unknown": ("Water level unknown: {name}", "{name}: the remaining water is unknown. Open the water card and confirm the tank."),
        "dirty_warning": ("Dirty-water tank almost full: {name}", "{name}: the dirty-water tank is about {percent}% full (estimate). Empty it soon and press Emptied."),
        "dirty_estimated_full": ("Empty the dirty-water tank: {name}", "{name}: the dirty-water tank should be full (estimate). Empty it and press Emptied."),
        "dirty_full": ("Empty the dirty-water tank: {name}", "{name}: the robot reports that the dirty-water tank is full. Empty it."),
        "dirty_check": ("Check the dirty-water tank: {name}", "{name}: the robot reports that the dirty-water tank is full or not in place. Empty it and put it back."),
        "test": ("Vacuum Water Monitor: test", "Test notification. Water reminders for your robots will look like this."),
    },
    "pl": {
        "warning": ("Wkrótce dolej wodę: {name}", "{name}: zostało około {range} czystej wody. Wkrótce dolej wodę do zbiornika."),
        "critical": ("Dolej wodę teraz: {name}", "{name}: zostało tylko około {range} czystej wody. Dolej wodę przed następnym mopowaniem."),
        "empty": ("Zbiornik wody pusty: {name}", "{name}: zbiornik czystej wody jest pusty. Napełnij go i naciśnij Dolano."),
        "unknown": ("Poziom wody nieznany: {name}", "{name}: pozostała ilość wody jest nieznana. Otwórz kartę wody i potwierdź zbiornik."),
        "dirty_warning": ("Zbiornik brudnej wody prawie pełny: {name}", "{name}: zbiornik brudnej wody jest pełny w około {percent}% (szacunek). Wkrótce go opróżnij i naciśnij Opróżniony."),
        "dirty_estimated_full": ("Opróżnij zbiornik brudnej wody: {name}", "{name}: zbiornik brudnej wody powinien być pełny (szacunek). Opróżnij go i naciśnij Opróżniony."),
        "dirty_full": ("Opróżnij zbiornik brudnej wody: {name}", "{name}: robot zgłasza, że zbiornik brudnej wody jest pełny. Opróżnij go."),
        "dirty_check": ("Sprawdź zbiornik brudnej wody: {name}", "{name}: robot zgłasza, że zbiornik brudnej wody jest pełny albo nie jest włożony. Opróżnij go i włóż z powrotem."),
        "test": ("Vacuum Water Monitor: test", "Powiadomienie testowe. Tak będą wyglądać przypomnienia o wodzie dla robotów."),
    },
    "it": {
        "warning": ("Rabbocca presto l'acqua: {name}", "{name}: restano circa {range} di acqua pulita. Rabbocca presto il serbatoio."),
        "critical": ("Rabbocca subito l'acqua: {name}", "{name}: restano solo circa {range} di acqua pulita. Rabbocca il serbatoio prima del prossimo lavaggio."),
        "empty": ("Serbatoio dell'acqua vuoto: {name}", "{name}: il serbatoio dell'acqua pulita è vuoto. Riempilo e premi Riempito."),
        "unknown": ("Livello dell'acqua sconosciuto: {name}", "{name}: l'acqua rimasta è sconosciuta. Apri la scheda dell'acqua e conferma il serbatoio."),
        "dirty_warning": ("Serbatoio dell'acqua sporca quasi pieno: {name}", "{name}: il serbatoio dell'acqua sporca è pieno circa al {percent}% (stima). Svuotalo presto e premi Svuotato."),
        "dirty_estimated_full": ("Svuota il serbatoio dell'acqua sporca: {name}", "{name}: il serbatoio dell'acqua sporca dovrebbe essere pieno (stima). Svuotalo e premi Svuotato."),
        "dirty_full": ("Svuota il serbatoio dell'acqua sporca: {name}", "{name}: il robot segnala che il serbatoio dell'acqua sporca è pieno. Svuotalo."),
        "dirty_check": ("Controlla il serbatoio dell'acqua sporca: {name}", "{name}: il robot segnala che il serbatoio dell'acqua sporca è pieno o non inserito. Svuotalo e rimettilo al suo posto."),
        "test": ("Vacuum Water Monitor: test", "Notifica di prova. I promemoria sull'acqua dei tuoi robot avranno questo aspetto."),
    },
}


def _lang(hass: HomeAssistant) -> str:
    """pl and it have their own texts; every other language reads English."""
    code = str(getattr(hass.config, "language", "") or "").lower()
    return next((lang for lang in ("pl", "it") if code.startswith(lang)), "en")


def notification_id(vacuum_entity: str) -> str:
    return f"{DOMAIN}_water_{vacuum_entity.replace('.', '_')}"


def dirty_notification_id(vacuum_entity: str) -> str:
    return f"{DOMAIN}_dirty_{vacuum_entity.replace('.', '_')}"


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


def _active_devices(hass: HomeAssistant, settings: dict[str, Any], tank_states: dict[str, Any]) -> list[dict[str, Any]]:
    from .tick import list_vacuums

    try:
        discovered = list_vacuums(hass)
    except Exception:  # noqa: BLE001 - same fallback as the sensors
        discovered = []
    known = {str(item.get("entity_id")) for item in discovered if isinstance(item, dict) and item.get("entity_id")}
    return filter_active_devices(build_vacuum_devices(settings, tank_states, discovered), known, tank_states)


def robot_estimates(hass: HomeAssistant, settings: dict[str, Any],
                    tank_states: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    """(device, tank_state, estimate) per tracked robot, the same view the sensors show."""
    from .external_counter import apply_external_view, project_auxiliary, project_external_counter

    result = []
    for device in _active_devices(hass, settings, tank_states):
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
        self._recheck: Any = None
        self._disconnect: Any = None

    @callback
    def connect(self, entry_id: str) -> None:
        self._disconnect = async_dispatcher_connect(
            self.hass, signal_vacuum_water_updated(entry_id), self.schedule)

    @callback
    def unsub(self) -> None:
        """Stop listening; safe to call more than once."""
        disconnect, self._disconnect = self._disconnect, None
        if disconnect is not None:
            disconnect()
        self._cancel_recheck()

    @callback
    def _cancel_recheck(self) -> None:
        cancel, self._recheck = self._recheck, None
        if cancel is not None:
            cancel()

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
            self._cancel_recheck()
            memory = await self.storage.async_get_notification_state()
            tanks = state.get("tank_states") or {}
            for device in _active_devices(self.hass, settings, tanks):
                if not isinstance(device.get("vacuum_entity"), str):
                    continue
                report = dirty_tank.report(self.hass, device, tanks.get(device["vacuum_entity"]), settings)
                if report is not None:
                    await self._evaluate_dirty(device, report, config, memory)

    async def _evaluate_dirty(self, device, report, config, memory) -> None:
        """The dirty tank: one reminder when almost full and one when full."""
        vacuum = device["vacuum_entity"]
        before = memory.get(vacuum) if isinstance(memory.get(vacuum), dict) else {}
        sent = list(before.get("dirty_sent") or [])
        emptied, status = report["emptied_ts"], report["status"]
        new_cycle = bool(emptied) and emptied != before.get("dirty_cycle")
        if new_cycle:
            # A fault the robot still shows right after Emptied is not news.
            sent = [item for item in sent if item == "robot" and report["source"] == "robot"]
        elif report["source"] == "robot" and status == "ok":
            sent = []
        elif (report["source"] == "estimate" and "robot" in sent
              and dirty_tank.errors_readable(self.hass, device)):
            sent.remove("robot")  # the robot's fault is over
        cleared = bool(before.get("dirty_sent")) and (new_cycle or not sent)
        text = None
        if report["source"] == "robot" and status in ("full", "full_or_missing") and "robot" not in sent:
            waited = time.time() - (report["since_ts"] or 0) / 1000
            if status == "full_or_missing" and waited < DIRTY_FAULT_SECONDS:
                self._schedule_recheck(DIRTY_FAULT_SECONDS - max(0, waited) + 1)
            else:
                text = None if "full" in sent else "dirty_full" if status == "full" else "dirty_check"
                sent.append("robot")
        elif report["source"] == "estimate" and status == "full" and "full" not in sent:
            text = None if "robot" in sent else "dirty_estimated_full"
            sent += [item for item in ("warning", "full") if item not in sent]
        elif report["source"] == "estimate" and status == "nearly_full" and not sent:
            text = "dirty_warning"
            sent.append("warning")
        if cleared:
            from homeassistant.components import persistent_notification

            persistent_notification.async_dismiss(self.hass, dirty_notification_id(vacuum))
        if sent != (before.get("dirty_sent") or []) or emptied != before.get("dirty_cycle"):
            await self.storage.async_set_notification_state(
                vacuum, {"cycle": None, "reset_ts": None, "sent": [], **before,
                         "dirty_cycle": emptied, "dirty_sent": sent})
        event = "dirty_warning" if text == "dirty_warning" else "dirty_full"
        if text and config["events"].get(event):
            title, message = TEXT[_lang(self.hass)][text]
            values = {"name": vacuum_display_name(self.hass, vacuum), "percent": report["percent"]}
            await self._deliver(title.format(**values), message.format(**values), config,
                                dirty_notification_id(vacuum))

    @callback
    def _schedule_recheck(self, delay: float) -> None:
        @callback
        def again(_now: Any) -> None:
            self._recheck = None
            self.schedule()

        if self._recheck is None:
            self._recheck = async_call_later(self.hass, delay, again)

    async def _evaluate_robot(self, device, tank_state, estimate, settings, config, memory) -> None:
        vacuum = device["vacuum_entity"]
        before = memory.get(vacuum) if isinstance(memory.get(vacuum), dict) else None
        record = dict(before or {"cycle": None, "reset_ts": None, "sent": []})
        reset_ts = tank_state.get("last_reset_ts") or None
        assumed_full = is_assumed_full_after_empty(tank_state)
        confirmed = bool(
            tank_state.get("initialized")
            and (
                (tank_state.get("refill_full_unconfirmed") is not True
                 and tank_state.get("cycle_full_confirmed") is not False)
                or assumed_full
            )
        )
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
    notifier.connect(entry_id)
    notifier.schedule()
    return notifier
