"""Vacuum Water Monitor integration entry points."""

from __future__ import annotations

import asyncio
from copy import deepcopy
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

from aiohttp import web
from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import CoreState, Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_extract_entity_ids
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)

from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_CRITICAL_THRESHOLD,
    CONF_WARNING_THRESHOLD,
    DATA_FRONTEND_REGISTERED,
    DATA_STORAGE,
    DATA_TICK_UNSUB,
    DATA_TICKER,
    DEFAULT_TICK_INTERVAL_SECONDS,
    SERVICE_MARK_DIRTY_TANK_EMPTIED,
    SERVICE_MARK_REFILLED,
    DOMAIN,
    EVENT_STATE_CHANGED,
    VERSION,
    signal_vacuum_water_updated,
)
from .lifecycle import async_on_unload, async_run_cleanups
from .scheduler import EVENT_SAVE_DELAY_SECONDS, EventTicker
from .frontend_resource import (
    async_hand_back_card,
    async_register_card,
    async_unregister_card,
    card_resource_url,
    card_url as current_card_url,
    track_panel,
    untrack_panel,
)
from .robots import (
    ISSUE_SYNC_TICK_DELAY_SECONDS,
    async_clear_issues,
    async_mark_refilled,
    async_schedule_issue_sync,
)
from .storage import VacuumWaterStorage
from .tick import _only_tick_timestamp_changed, async_tick_water_state
from .websocket_api import _notify_store_updated, async_register_commands

_LOGGER = logging.getLogger(__name__)

_CARD_URL_PATH = f"/{DOMAIN}/ha-vacuum-water-monitor.js"
_PANEL_URL_PATH = "vacuum-water-monitor"
_ISSUE_PANEL_PATH_TAKEN = "panel_path_taken"
_ISSUE_DUPLICATE_PANEL = "duplicate_panel"
_CARD_FILENAME = "ha-vacuum-water-monitor.js"
_CARD_PACKAGE_DIR = "www"

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.SENSOR, Platform.NUMBER, Platform.SWITCH, Platform.BUTTON]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions and commands; without a loaded entry they answer "not loaded"."""
    hass.data.setdefault(DOMAIN, {})
    _async_register_services(hass)
    async_register_commands(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Vacuum Water Monitor from a config entry."""
    try:
        return await _async_setup_entry(hass, entry)
    except BaseException:
        # Undo what this attempt created: a retry starts clean and nothing keeps listening.
        for platform in PLATFORMS:
            try:
                await hass.config_entries.async_unload_platforms(entry, [platform])
            except ValueError:  # "Config entry was never loaded"
                _LOGGER.debug("Platform %s was not loaded", platform)
            except Exception:  # noqa: BLE001 - the setup error is the one to report
                _LOGGER.warning("Vacuum Water Monitor cleanup was incomplete", exc_info=True)
        try:
            await _async_teardown(hass)
        except Exception:  # noqa: BLE001
            _LOGGER.warning("Vacuum Water Monitor cleanup was incomplete", exc_info=True)
        raise


async def _async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    bucket = hass.data.setdefault(DOMAIN, {})
    storage = VacuumWaterStorage(hass)
    await storage.async_load()
    option_patch = {
        key: entry.options[key]
        for key in (CONF_WARNING_THRESHOLD, CONF_CRITICAL_THRESHOLD)
        if key in entry.options
    }
    if option_patch:
        await storage.async_set_settings(option_patch)
    bucket[DATA_STORAGE] = storage

    await storage.async_reconcile_registry(_vacuum_registry_identities(hass))
    stop_registry, registry_tasks = _listen_vacuum_registry(hass, storage)
    bucket["_registry_listener"] = (stop_registry, registry_tasks)
    async_on_unload(hass, entry, stop_registry)

    await _async_prune_ghost_devices(hass, storage)

    await _async_register_frontend(hass)
    await _async_register_standalone_panel(hass)
    await _async_notify_first_setup(hass, storage)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _async_start_tick(hass, storage, entry.entry_id)
    # 5.16.0: water notifications out of the box (no blueprint, no YAML).
    from .notifications import async_setup_notifications
    notifier = await async_setup_notifications(hass, entry.entry_id, storage)
    bucket["notifier"] = notifier
    async_on_unload(hass, entry, notifier.unsub)
    # Repairs wait for Home Assistant to finish starting (robots load late).
    async_schedule_issue_sync(hass)

    # Apply option changes immediately. Without this listener the OptionsFlow
    # wrote the new thresholds to the entry but nothing re-read them, so they
    # only took effect after a Home Assistant restart.
    async_on_unload(hass, entry, entry.add_update_listener(_async_options_updated))

    _LOGGER.debug("Vacuum Water Monitor set up (entry_id=%s)", entry.entry_id)
    return True


@callback
def _vacuum_registry_identities(hass: HomeAssistant) -> dict[str, list[str]]:
    """Snapshot authoritative registry identity, never names or model guesses."""
    result = {}
    for entity in er.async_get(hass).entities.values():
        if (entity.entity_id.startswith("vacuum.") and entity.platform and entity.unique_id):
            result[entity.entity_id] = [entity.platform, entity.unique_id, entity.config_entry_id or ""]
    return result


@callback
def _listen_vacuum_registry(hass: HomeAssistant, storage: VacuumWaterStorage):
    tasks = set()
    async def process(event: Event) -> None:
        old = event.data.get("old_entity_id")
        new = event.data.get("entity_id")
        if isinstance(old, str) and isinstance(new, str) and old.startswith("vacuum.") and new.startswith("vacuum."):
            ticker = hass.data.get(DOMAIN, {}).get(DATA_TICKER)
            renamed = (await ticker.run_serialized(lambda: storage.async_rename_vacuum(old, new))
                       if ticker is not None else await storage.async_rename_vacuum(old, new))
            if renamed:
                _notify_store_updated(hass, {"registry_rename": {"old": old, "new": new}})
                if ticker is not None:
                    await ticker.run(None)
        if isinstance(new, str) and new.startswith("vacuum."):
            ticker = hass.data.get(DOMAIN, {}).get(DATA_TICKER)
            async def reconcile() -> None:
                await storage.async_reconcile_registry(_vacuum_registry_identities(hass))
            if ticker is not None:
                await ticker.run_serialized(reconcile)
            else:
                await reconcile()
            if not old:
                _notify_store_updated(hass, {"registry_changed": True})

    def source_entities() -> set[str]:
        registry = er.async_get(hass)
        devices = {item.device_id for item in registry.entities.values()
                   if item.domain == "vacuum" and item.device_id and item.platform != DOMAIN}
        return {item.entity_id for item in registry.entities.values()
                if item.device_id in devices and item.platform != DOMAIN}

    known_sources = source_entities()
    source_dirty = False
    source_task = None

    async def refresh_sources() -> None:
        nonlocal source_dirty, source_task
        try:
            while source_dirty:
                source_dirty = False
                _notify_store_updated(hass, {"registry_changed": True})
                ticker = hass.data.get(DOMAIN, {}).get(DATA_TICKER)
                if ticker is not None:
                    await ticker.run(None)
        finally:
            source_task = None

    @callback
    def on_registry_update(event: Event) -> None:
        nonlocal known_sources, source_dirty, source_task
        entity_id = str(event.data.get("entity_id") or "")
        old_sources = known_sources
        known_sources = source_entities()
        renamed_from = event.data.get("old_entity_id")
        if (event.data.get("action") == "update" and isinstance(renamed_from, str)
                and not entity_id.startswith("vacuum.")):
            # A bound lid/button or hand-assigned signal was renamed: follow it.
            async def follow() -> None:
                if await storage.async_rename_bound_entity(renamed_from, entity_id):
                    _notify_store_updated(hass, {"settings": await storage.async_get_settings()})
                    ticker = hass.data.get(DOMAIN, {}).get(DATA_TICKER)
                    if ticker is not None:
                        await ticker.run(None)
            rename_task = hass.async_create_task(follow())
            tasks.add(rename_task)
            rename_task.add_done_callback(tasks.discard)
        if not entity_id.startswith("vacuum."):
            own = er.async_get(hass).async_get(entity_id)
            if own is not None and own.platform == DOMAIN:
                # Moving our entities fires registry events synchronously. Their
                # managers already perform that move; echoing it back here can
                # recursively reconcile and delete a live fallback mid-move.
                return
            if entity_id not in old_sources and entity_id not in known_sources:
                return
            source_dirty = True
            if source_task is None or source_task.done():
                source_task = hass.async_create_task(refresh_sources())
                tasks.add(source_task)
                source_task.add_done_callback(tasks.discard)
            return
        task = hass.async_create_task(process(event))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    unsubscribe = hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, on_registry_update)
    active = True
    @callback
    def stop() -> None:
        nonlocal active
        if active:
            active = False
            unsubscribe()
    return stop, tasks


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Re-apply changed options immediately (no restart required)."""
    bucket = hass.data.get(DOMAIN, {})
    storage = bucket.get(DATA_STORAGE)
    if storage is None:
        return
    option_patch = {
        key: entry.options[key]
        for key in (CONF_WARNING_THRESHOLD, CONF_CRITICAL_THRESHOLD)
        if key in entry.options
    }
    if option_patch:
        current = await storage.async_get_settings()
        if all(current.get(key) == value for key, value in option_patch.items()):
            return
        settings = await storage.async_set_settings(option_patch)
        _notify_store_updated(hass, {"settings": settings})
        _LOGGER.debug("Applied updated options: %s", sorted(option_patch))


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload the config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unload_ok:
        return False

    await _async_teardown(hass)
    if entry.disabled_by is not None:
        # Disabled: hand the card back to the Dashboard download (if any), as on removal.
        await _async_hand_back_card(hass)
    _LOGGER.debug("Vacuum Water Monitor unloaded (entry_id=%s)", entry.entry_id)
    return True


async def _async_teardown(hass: HomeAssistant) -> None:
    """Stop everything a (possibly partial) setup started. Actions and commands stay."""
    bucket = hass.data.get(DOMAIN, {})
    async_run_cleanups(hass)
    await async_unregister_card(hass)
    if bucket.pop("_standalone_panel_registered", False):
        from homeassistant.components import frontend
        frontend.async_remove_panel(hass, _PANEL_URL_PATH)
        untrack_panel(hass)
    if cancel_panel_check := bucket.pop("_panel_check_scheduled", None):
        cancel_panel_check()
    listener = bucket.pop("_registry_listener", None)
    if listener:
        stop, tasks = listener
        stop()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
    if unsub := bucket.pop(DATA_TICK_UNSUB, None):
        unsub()
    pending_community = list(bucket.pop("_community_submit_tasks", set()))
    for task in pending_community:
        if not task.done():
            task.cancel()
    if pending_community:
        await asyncio.gather(*pending_community, return_exceptions=True)
    bucket.pop("_active_storage", None)
    async_clear_issues(hass)
    bucket.pop(DATA_STORAGE, None)
    bucket.pop(DATA_TICKER, None)
    bucket.pop("notifier", None)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Hand the card back to the Dashboard download when the integration goes."""
    await _async_hand_back_card(hass)


async def _async_hand_back_card(hass: HomeAssistant) -> None:
    try:
        # With the Dashboard download on disk its resource takes over in place;
        # otherwise the integration's resource goes, since its path is gone after a restart.
        await async_hand_back_card(hass)
    except Exception:  # noqa: BLE001 - removal must not fail on a resource error
        _LOGGER.warning("Vacuum Water Monitor card resource could not be handed back", exc_info=True)


async def _async_prune_ghost_devices(
    hass: HomeAssistant, storage: VacuumWaterStorage
) -> None:
    """One-time cleanup of ghost vacuums (pre-5.1.6 card stub configs).

    Older card versions could persist a configured_device pointing at a brand
    profile's default entity id that never existed in this HA instance. Drop
    such entries — no matching entity AND no tank history — and remove their
    leftover device registry entries so users stop seeing a phantom "Vacuum"
    device (issue #1).
    """
    from homeassistant.helpers import device_registry as dr

    from .sensor_calculations import vacuum_slug
    from .tick import list_vacuums

    state = await storage.async_get_state()
    settings = state.get("settings") or {}
    tank_states = state.get("tank_states") or {}
    known = {vacuum["entity_id"] for vacuum in list_vacuums(hass)}

    def _is_ghost(item: object) -> bool:
        if not isinstance(item, dict):
            return True
        entity = str(item.get("vacuum_entity") or "")
        return bool(entity) and entity not in known and entity not in tank_states

    configured = settings.get("configured_devices") or []
    ghosts = [item for item in configured if _is_ghost(item)]
    if not ghosts:
        return

    kept = [item for item in configured if not _is_ghost(item)]
    ghost_entities = [
        str(item.get("vacuum_entity"))
        for item in ghosts
        if isinstance(item, dict) and item.get("vacuum_entity")
    ]
    _LOGGER.info(
        "Pruning ghost configured_devices with no HA entity: %s", ghost_entities
    )
    await storage.async_replace_settings_key("configured_devices", kept)

    registry = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(DOMAIN):
        # async_get_device(identifiers=...) is deprecated since HA 2026.9.
        ours = {identifier: device
                for device in dr.async_entries_for_config_entry(registry, entry.entry_id)
                for identifier in device.identifiers}
        for entity in ghost_entities:
            device = ours.get((DOMAIN, f"{entry.entry_id}_{vacuum_slug(entity)}"))
            if device:
                registry.async_remove_device(device.id)


class _LegacyPanelRedirect(HomeAssistantView):
    """Keep prior panel links usable without shadowing existing static files."""

    url = f"/{DOMAIN}"
    name = f"{DOMAIN}:legacy-panel"
    requires_auth = False

    async def get(self, request):
        raise web.HTTPFound(location=str(request.rel_url.with_path(f"/{_PANEL_URL_PATH}", keep_query=True)))


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the bundled card and settle which copy the dashboards load."""
    bucket = hass.data.setdefault(DOMAIN, {})
    card_dir = Path(__file__).parent / _CARD_PACKAGE_DIR
    card_path = card_dir / _CARD_FILENAME
    if not await hass.async_add_executor_job(card_path.is_file):
        _LOGGER.error("Bundled card file missing at %s", card_path)
        return

    # Register the two shipped files at their existing URLs, not a directory
    # prefix that captures the panel path itself. The old exact panel link can
    # then redirect without colliding with a static route.
    if not bucket.get("_legacy_panel_redirect_registered"):
        hass.http.register_view(_LegacyPanelRedirect)
        bucket["_legacy_panel_redirect_registered"] = True
    if not bucket.get(DATA_FRONTEND_REGISTERED):
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(_CARD_URL_PATH, str(card_path), cache_headers=False),
                StaticPathConfig(f"/{DOMAIN}/vwm-panel.js", str(card_dir / "vwm-panel.js"), cache_headers=False),
            ]
        )
        bucket[DATA_FRONTEND_REGISTERED] = True
    card_bytes = await hass.async_add_executor_job(card_path.read_bytes)
    card_url = card_resource_url(_CARD_URL_PATH, VERSION, card_bytes)
    # Exactly one copy loads: the newer of this one and a Dashboard (HACS
    # plugin) download, followed again whenever the resources change.
    registration = await async_register_card(hass, card_url, VERSION)
    _LOGGER.debug("Card source for %s: %s", _CARD_URL_PATH, registration)


async def _async_register_standalone_panel(hass: HomeAssistant) -> None:
    """Register our own on-demand panel independently of other HA Tools."""
    from homeassistant.components import panel_custom
    from homeassistant.setup import async_setup_component

    from homeassistant.components import frontend
    from homeassistant.helpers import issue_registry as ir
    from homeassistant.helpers.start import async_at_started

    bucket = hass.data.setdefault(DOMAIN, {})
    if bucket.get("_standalone_panel_registered"):
        return
    if _PANEL_URL_PATH in (hass.data.get(frontend.DATA_PANELS) or {}):
        # Another panel already uses our address. Registering over it raises
        # ValueError and would stop the whole integration from loading.
        _LOGGER.warning("Sidebar address /%s is already used by another panel; "
                        "the Vacuum Water Monitor panel is not added", _PANEL_URL_PATH)
        ir.async_create_issue(
            hass, DOMAIN, _ISSUE_PANEL_PATH_TAKEN, is_fixable=False, is_persistent=False,
            severity=ir.IssueSeverity.WARNING, translation_key=_ISSUE_PANEL_PATH_TAKEN,
            translation_placeholders={"url_path": _PANEL_URL_PATH},
        )
        return
    if not await async_setup_component(hass, "panel_custom", {}):
        _LOGGER.error("Could not set up the standalone panel")
        return
    await panel_custom.async_register_panel(
        hass, frontend_url_path=_PANEL_URL_PATH, webcomponent_name="vwm-standalone-panel",
        sidebar_title="Vacuum Water Monitor", sidebar_icon="mdi:water-percent",
        # Versioned like the card, so an update never keeps an old panel script.
        module_url=f"/{DOMAIN}/vwm-panel.js?v={VERSION}", require_admin=False,
        config={"card_url": current_card_url(hass)},
    )
    bucket["_standalone_panel_registered"] = True
    track_panel(hass, _PANEL_URL_PATH)
    ir.async_delete_issue(hass, DOMAIN, _ISSUE_PANEL_PATH_TAKEN)
    if not bucket.get("_panel_check_scheduled"):
        # YAML panels can load after this integration, so look once HA has started.
        bucket["_panel_check_scheduled"] = async_at_started(hass, _async_check_foreign_panels)


def _foreign_vwm_panels(hass: HomeAssistant) -> list[str]:
    """Sidebar panels, other than ours, that load a Vacuum Water Monitor script."""
    from homeassistant.components import frontend

    found: list[str] = []
    for url_path, panel in (hass.data.get(frontend.DATA_PANELS) or {}).items():
        custom = (getattr(panel, "config", None) or {}).get("_panel_custom") or {}
        if not isinstance(custom, dict):
            continue
        if url_path == _PANEL_URL_PATH and custom.get("name") == "vwm-standalone-panel":
            continue
        sources = " ".join(str(custom.get(key) or "") for key in ("module_url", "js_url"))
        if custom.get("name") in ("ha-vacuum-water-monitor", "vwm-standalone-panel") or f"/{DOMAIN}/" in sources:
            found.append(str(url_path))
    return sorted(found)


@callback
def _async_check_foreign_panels(hass: HomeAssistant) -> None:
    """Point out a manual panel that duplicates the built-in sidebar entry."""
    from homeassistant.helpers import issue_registry as ir

    if not (hass.data.get(DOMAIN) or {}).get("_standalone_panel_registered"):
        ir.async_delete_issue(hass, DOMAIN, _ISSUE_DUPLICATE_PANEL)
        return
    foreign = _foreign_vwm_panels(hass)
    if not foreign:
        ir.async_delete_issue(hass, DOMAIN, _ISSUE_DUPLICATE_PANEL)
        return
    ir.async_create_issue(
        hass, DOMAIN, _ISSUE_DUPLICATE_PANEL, is_fixable=False, is_persistent=False,
        severity=ir.IssueSeverity.WARNING, translation_key=_ISSUE_DUPLICATE_PANEL,
        translation_placeholders={"panels": ", ".join(f"/{path}" for path in foreign),
                                  "url_path": _PANEL_URL_PATH},
    )


async def _async_notify_first_setup(hass: HomeAssistant, storage: VacuumWaterStorage) -> None:
    """Offer the panel once; an explicit dismissal is not undone by reload."""
    from homeassistant.components import persistent_notification
    from homeassistant.setup import async_setup_component

    state = await storage.async_get_state()
    if state.get("settings", {}).get("standalone_intro_shown"):
        return
    if not await async_setup_component(hass, "persistent_notification", {}):
        _LOGGER.warning("Could not start the introduction notification")
        return
    persistent_notification.async_create(
        hass,
        "Open [Vacuum Water Monitor](/vacuum-water-monitor) to see your robots and add a card. "
        "Otwórz [Vacuum Water Monitor](/vacuum-water-monitor), aby zobaczyć roboty i dodać kartę.",
        title="Vacuum Water Monitor", notification_id="ha_vacuum_water_monitor_intro",
    )
    try:
        await storage.async_set_settings({"standalone_intro_shown": True})
    except OSError:
        _LOGGER.warning("Could not remember the standalone introduction")


def _card_view(state: dict[str, Any]) -> dict[str, Any]:
    """A robot's state without the heartbeat's own read times, which no card shows."""
    view = state
    lock = state.get("dreame_locked_settings")
    if isinstance(lock, dict):
        cleaned = {key: value for key, value in lock.items() if key not in {"times", "settled_ts"}}
        if isinstance(cleaned.get("dock_unavailable"), dict):
            cleaned["dock_unavailable"] = {
                key: ({k: v for k, v in item.items() if k != "ts"} if isinstance(item, dict) else item)
                for key, item in cleaned["dock_unavailable"].items()
            }
        view = {**view, "dreame_locked_settings": cleaned}
    shortcut = state.get("dreame_shortcut")
    if isinstance(shortcut, dict) and "ts" in shortcut:
        view = {**view, "dreame_shortcut": {k: v for k, v in shortcut.items() if k != "ts"}}
    return view


async def _async_maybe_submit_community(
    hass: HomeAssistant,
    storage: VacuumWaterStorage,
    changed: dict[str, Any],
) -> None:
    """Opportunistically submit opt-in weekly community summaries after a new accepted tank."""
    bucket = hass.data.setdefault(DOMAIN, {})
    lock = bucket.get("_community_submit_lock")
    if lock is None:
        lock = asyncio.Lock()
        bucket["_community_submit_lock"] = lock
    if lock.locked():
        return
    cur_task = asyncio.current_task()
    tasks = bucket.setdefault("_community_submit_tasks", set())
    if cur_task is not None:
        tasks.add(cur_task)
    try:
        async with lock:
            try:
                _active = hass.data.get(DOMAIN, {}).get("_active_storage") if isinstance(getattr(hass, "data", None), dict) else None
                if _active is not storage:
                    return
                internal = await storage.async_get_community_internal()
                if internal.get("consent_granted") is not True:
                    return
                from homeassistant.helpers.aiohttp_client import async_get_clientsession
                from .community_sharing import (
                    CONSENT_VERSION,
                    DEFAULT_JITTER_MAX_SECONDS,
                    async_submit_summary,
                    build_community_payload,
                    ensure_robot_credentials,
                    should_send_now,
                    update_cumulative_ledger,
                )
                from . import estimation
                from .sensor_calculations import apply_custom_calibration, build_vacuum_devices
                from .tick import list_vacuums

                if internal.get("consent_version") != CONSENT_VERSION:
                    return
                import time
                now_ts = time.time()

                def _is_active_storage() -> bool:
                    active = hass.data.get(DOMAIN, {}).get("_active_storage") if isinstance(getattr(hass, "data", None), dict) else None
                    return active is storage

                # L7: fold newly closed tanks into monotonic cumulative ledger even during
                # cooldown or when pre_learning/rejected (zero work when no new tank closed -> K11).
                ledger_updates: dict[str, dict[str, Any]] = {}
                for vac, cstate in changed.items():
                    if not isinstance(cstate, dict):
                        continue
                    hist = cstate.get("calibration_history")
                    if not isinstance(hist, list) or not hist:
                        continue
                    existing_rec = (internal.get("robots") or {}).get(vac) or {}
                    prev_ledger = existing_rec.get("cumulative")
                    seen_ts = set((prev_ledger or {}).get("seen_tank_ts") or [])
                    has_new_tank = any(
                        isinstance(h, dict)
                        and (h.get("ts") if h.get("ts") is not None else f"not_ts:{h.get('target_ml')}:{h.get('predicted_ml')}:{h.get('error_percent')}:{h.get('reason')}") not in seen_ts
                        for h in reversed(hist)
                    )
                    if has_new_tank:
                        updated = update_cumulative_ledger(
                            prev_ledger, cstate, consent_granted_ts=internal.get("consent_granted_ts")
                        )
                        if updated != (prev_ledger or update_cumulative_ledger(None, {}, consent_granted_ts=internal.get("consent_granted_ts"))):
                            ledger_updates[vac] = updated
                if ledger_updates:
                    start_gen_ledger = int(internal.get("state_generation") or 0)

                    def _persist_ledgers(st: dict[str, Any]) -> None:
                        if not _is_active_storage() or st.get("consent_granted") is not True:
                            return
                        if int(st.get("state_generation") or 0) != start_gen_ledger:
                            return
                        live_robots = st.setdefault("robots", {})
                        for _vac, _led in ledger_updates.items():
                            live_rec = dict(live_robots.get(_vac) or {})
                            live_rec["cumulative"] = _led
                            live_robots[_vac] = live_rec

                    await storage.async_update_community_internal(_persist_ledgers)
                    for _vac, _led in ledger_updates.items():
                        internal.setdefault("robots", {}).setdefault(_vac, {})["cumulative"] = _led

                # K11: check schedule using `changed` BEFORE copying state or building devices.
                due_vacuums: list[tuple[str, int]] = []
                for vac, cstate in changed.items():
                    if not isinstance(cstate, dict):
                        continue
                    confirmed_n = int(cstate.get("calibration_samples") or 0)
                    unconf = cstate.get("unconfirmed_calibration") if isinstance(cstate.get("unconfirmed_calibration"), dict) else {}
                    unconf_n = int(unconf.get("samples") or 0)
                    total_n = int(cstate.get("total_accepted_tanks") or 0)
                    ledger_n = int(((internal.get("robots") or {}).get(vac) or {}).get("cumulative", {}).get("tanks_total") or 0)
                    hist_n = len(cstate.get("calibration_history") or [])
                    accepted_count = max(total_n, confirmed_n if confirmed_n > 0 else (unconf_n if unconf_n >= 3 else 0))
                    event_count = max(accepted_count, ledger_n, hist_n)
                    if should_send_now(internal, vac, accepted_tank_count=event_count, now_ts=now_ts, app_version=VERSION):
                        due_vacuums.append((vac, event_count))
                if not due_vacuums:
                    return
                start_generation = int(internal.get("state_generation") or 0)
                stored = await storage.async_get_state()
                settings = stored.get("settings") or {}
                tanks = stored.get("tank_states") or {}
                devices = {d["vacuum_entity"]: d for d in build_vacuum_devices(settings, tanks, list_vacuums(hass))}
                session = async_get_clientsession(hass)
                updated_robots: dict[str, str] = {}
                stop_changed = False
                for vac, _due_count in due_vacuums:
                    tstate = tanks.get(vac) or {}
                    confirmed_n = int(tstate.get("calibration_samples") or 0)
                    unconf = tstate.get("unconfirmed_calibration") if isinstance(tstate.get("unconfirmed_calibration"), dict) else {}
                    unconf_n = int(unconf.get("samples") or 0)
                    total_n = int(tstate.get("total_accepted_tanks") or 0)
                    accepted_count = max(total_n, confirmed_n if confirmed_n > 0 else (unconf_n if unconf_n >= 3 else 0))
                    raw_dev = devices.get(vac)
                    if not raw_dev:
                        continue
                    eff = apply_custom_calibration(raw_dev, settings)
                    eff, _ = estimation.apply_learned_base_rate_guard(eff, tstate)
                    creds = dict(ensure_robot_credentials(internal, vac))
                    sent_cid = creds["contributor_id"]
                    sent_secret = creds["delete_secret"]
                    updated_ledger = update_cumulative_ledger(
                        creds.get("cumulative"), tstate, consent_granted_ts=internal.get("consent_granted_ts")
                    )
                    internal["robots"][vac]["cumulative"] = updated_ledger
                    event_count = max(accepted_count, int(updated_ledger.get("tanks_total") or 0), len(tstate.get("calibration_history") or []))
                    if not should_send_now(internal, vac, accepted_tank_count=event_count, now_ts=now_ts, app_version=VERSION):
                        continue
                    payload = build_community_payload(
                        eff, tstate, contributor_id=sent_cid, app_version=VERSION,
                        cumulative_ledger=updated_ledger,
                        consent_granted_ts=internal.get("consent_granted_ts"),
                    )

                    async def _still_allowed(_gen=start_generation) -> bool:
                        if not _is_active_storage():
                            return False
                        live = await storage.async_get_community_internal()
                        return (
                            _is_active_storage()
                            and live.get("consent_granted") is True
                            and live.get("consent_version") == CONSENT_VERSION
                            and int(live.get("state_generation") or 0) == _gen
                        )

                    async def _before_post(
                        _vac=vac, _cid=sent_cid, _sec=sent_secret, _gen=start_generation, _creds=creds
                    ) -> bool:
                        if not _is_active_storage():
                            return False
                        allowed = False

                        def _persist_creds(st: dict[str, Any]) -> None:
                            nonlocal allowed
                            if not _is_active_storage():
                                return
                            if st.get("consent_granted") is not True or st.get("consent_version") != CONSENT_VERSION:
                                return
                            if int(st.get("state_generation") or 0) != _gen:
                                return
                            live_robots = st.setdefault("robots", {})
                            if _vac in storage._retired_vacuum_ids:
                                return
                            existing = live_robots.get(_vac)
                            if existing is None and any(
                                isinstance(other, dict) and other.get("contributor_id") == _cid
                                for key, other in live_robots.items() if key != _vac
                            ):
                                return  # The entry was renamed while this task was preparing.
                            if isinstance(existing, dict) and (
                                existing.get("contributor_id") != _cid
                                or existing.get("contribution_blocked") is True
                            ):
                                return
                            live_rec = dict(existing or _creds)
                            if live_rec.get("contribution_blocked") is True:
                                return
                            live_rec["contributor_id"] = _cid
                            live_rec["delete_secret"] = _sec
                            live_rec["ever_attempted"] = True
                            live_rec["contribution_attempted"] = True
                            live_robots[_vac] = live_rec
                            allowed = True

                        await storage.async_update_community_internal(_persist_creds)
                        return allowed

                    res = await async_submit_summary(
                        session, payload, delete_secret=sent_secret,
                        internal=internal, vacuum_entity=vac, accepted_tank_count=event_count,
                        now_ts=now_ts, jitter_max_seconds=DEFAULT_JITTER_MAX_SECONDS,
                        is_still_allowed=_still_allowed,
                        before_post=_before_post,
                    )
                    if res.get("attempted"):
                        updated_robots[vac] = sent_cid
                        if res.get("reason") == "server_stopped" or res.get("sent"):
                            stop_changed = True
                if updated_robots or stop_changed:
                    def _persist(st: dict[str, Any]) -> None:
                        # J6/K3 race guard: never overwrite withdrawal/delete/reload performed mid-upload.
                        if not _is_active_storage():
                            return
                        if st.get("consent_granted") is not True:
                            return
                        if int(st.get("state_generation") or 0) != start_generation:
                            return
                        live_robots = st.setdefault("robots", {})
                        for vac, sent_cid in updated_robots.items():
                            target = vac
                            live_rec = live_robots.get(target)
                            if not isinstance(live_rec, dict) or live_rec.get("contributor_id") != sent_cid:
                                # A registry rename can finish during POST. Preserve
                                # its identity and update the renamed record in place.
                                matches = [key for key, record in live_robots.items()
                                           if isinstance(record, dict) and record.get("contributor_id") == sent_cid]
                                if len(matches) != 1:
                                    continue
                                target = matches[0]
                            new_rec = (internal.get("robots") or {}).get(vac)
                            if isinstance(new_rec, dict):
                                live_robots[target] = new_rec
                            sent_p = (internal.get("last_sent_payloads") or {}).get(vac)
                            if isinstance(sent_p, dict):
                                st.setdefault("last_sent_payloads", {})[target] = sent_p
                        if stop_changed:
                            st["server_stopped"] = internal.get("server_stopped") is True
                            st["server_stopped_ts"] = float(internal.get("server_stopped_ts") or 0.0)
                            if internal.get("last_sent_payload") is not None:
                                st["last_sent_payload"] = internal.get("last_sent_payload")
                            if internal.get("last_sent_week") is not None:
                                st["last_sent_week"] = internal.get("last_sent_week")
                    await storage.async_update_community_internal(_persist)
            except Exception as err:  # pragma: no cover - never disrupt water accounting
                _LOGGER.debug("Community sharing tick hook skipped: %s", err)
    finally:
        if cur_task is not None:
            tasks.discard(cur_task)


def _async_start_tick(
    hass: HomeAssistant, storage: VacuumWaterStorage, entry_id: str
) -> None:
    """Tick on bound entity changes, with a 60 s heartbeat as the fallback."""
    bucket = hass.data.setdefault(DOMAIN, {})
    if bucket.get(DATA_TICK_UNSUB):
        return
    subscription: dict[str, Any] = {"unsub": None}
    external_entities: set[str] = set()
    # What the cards were last told about each robot. A heartbeat pass that
    # only moved its own timestamp does not make every open card reload.
    announced: dict[str, dict[str, Any]] = {}

    def _publish(changed: dict[str, Any]) -> None:
        if changed:
            async_dispatcher_send(
                hass,
                signal_vacuum_water_updated(entry_id),
                {"tank_states": changed},
            )
            moved = [vacuum for vacuum, state in changed.items()
                     if vacuum not in announced or not _only_tick_timestamp_changed(
                         _card_view(announced[vacuum]), _card_view(state))]
            for vacuum, state in changed.items():
                announced[vacuum] = deepcopy(state)
            if moved:
                hass.bus.async_fire(EVENT_STATE_CHANGED, {"state_changed": True})
            async_schedule_issue_sync(hass, ISSUE_SYNC_TICK_DELAY_SECONDS)
            submit_task = hass.async_create_task(_async_maybe_submit_community(hass, storage, changed))
            submit_tasks = bucket.setdefault("_community_submit_tasks", set())
            submit_tasks.add(submit_task)
            submit_task.add_done_callback(submit_tasks.discard)

    @callback
    def _on_state_change(event: Event) -> None:
        data = event.data
        entity = data.get("entity_id")
        if entity in external_entities and data.get("old_state") != data.get("new_state"):
            async_dispatcher_send(hass, signal_vacuum_water_updated(entry_id), {})
            hass.bus.async_fire(EVENT_STATE_CHANGED, {"state_changed": True})
        ticker.handle_change(entity, data.get("old_state"), data.get("new_state"))

    def _rebind(devices: list[dict[str, Any]]) -> None:
        from .dirty_tank import signal_entities
        from .external_counter import source_entities
        external_entities.clear()
        external_entities.update(entity for device in devices for entity in source_entities(device))
        # The dirty tank's own signals: cards and automations see a change at once.
        external_entities.update(entity for device in devices for entity in signal_entities(device))
        if not ticker.update_bindings(devices) and subscription["unsub"] is not None:
            return
        if subscription["unsub"] is not None:
            subscription["unsub"]()
            subscription["unsub"] = None
        if ticker.entities:
            subscription["unsub"] = async_track_state_change_event(
                hass, sorted(ticker.entities), _on_state_change
            )

    async def _run(vacuums: set[str] | None) -> bool:
        try:
            changed = await async_tick_water_state(
                hass,
                storage,
                vacuum_entities=vacuums,
                delay_save_seconds=EVENT_SAVE_DELAY_SECONDS if vacuums is not None else None,
                on_devices=_rebind if vacuums is None else None,
            )
        except OSError as err:
            if hass.state in (CoreState.stopping, CoreState.final_write):
                # Storage refuses writes it cannot confirm while Core stops (also in
                # its FINAL_WRITE stage, where HA's storage reports a disk error
                # itself); the next start reads the last confirmed state. Not an error.
                _LOGGER.debug("Water state tick skipped while Home Assistant stops: %s", err)
                return False
            _LOGGER.exception("Water state tick failed: %s", err)
            return False
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("Water state tick failed: %s", err)
            return False
        _publish(changed)
        return True

    def _schedule(delay: float, action: Any) -> Any:
        # A plain function would run in the executor; the ticker must stay on the loop.
        @callback
        def _fire(now: Any) -> None:
            action(now)

        return async_call_later(hass, delay, _fire)

    ticker = EventTicker(
        run_tick=_run,
        schedule=_schedule,
        create_task=hass.async_create_task,
    )
    bucket[DATA_TICKER] = ticker

    async def _heartbeat(now=None) -> None:
        await ticker.run(None)

    cancel_interval = async_track_time_interval(
        hass, _heartbeat, timedelta(seconds=DEFAULT_TICK_INTERVAL_SECONDS)
    )

    def _unsubscribe() -> None:
        cancel_interval()
        ticker.cancel()
        if subscription["unsub"] is not None:
            subscription["unsub"]()
            subscription["unsub"] = None

    bucket[DATA_TICK_UNSUB] = _unsubscribe
    hass.async_create_task(_heartbeat())


def _async_register_services(hass: HomeAssistant) -> None:
    """Register the actions for automations, scripts and dashboards."""

    async def _handle(call: ServiceCall) -> None:
        from homeassistant.exceptions import Unauthorized
        from .feature_access import check_access, default_feature_access, reset_write_guard, set_write_guard
        from .robots import async_mark_dirty_emptied, resolve_balance_owner

        try:  # Home Assistant 2025.10+: (call); 2025.1-2025.9: (hass, call)
            extracted = await async_extract_entity_ids(call)
        except TypeError:
            extracted = await async_extract_entity_ids(hass, call)
        entity_ids = sorted(entity_id for entity_id in extracted if entity_id.startswith("vacuum."))
        if not entity_ids:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="select_vacuum")
        user_id = call.context.user_id
        storage: VacuumWaterStorage | None = hass.data.get(DOMAIN, {}).get(DATA_STORAGE)
        if storage is None:
            # Permissions first: only a caller who could use the action learns why it failed.
            if not await check_access(hass, user_id, "water", "execute", entity_ids,
                                      policy=default_feature_access()):
                raise Unauthorized()
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
        # Check both requested copies and resolved owners before any side effect.
        stored = await storage.async_get_state()
        owners = {resolve_balance_owner(hass, stored, entity_id) for entity_id in entity_ids}
        resources = set(entity_ids) | owners
        if not await check_access(hass, user_id, "water", "execute", resources):
            raise Unauthorized()
        mark = async_mark_refilled if call.service == SERVICE_MARK_REFILLED else async_mark_dirty_emptied
        token = set_write_guard(user_id, "water", resources, route_sources=entity_ids)
        try:
            for entity_id in sorted(owners):
                await mark(hass, entity_id, "service")
        finally:
            reset_write_guard(token)

    for service in (SERVICE_MARK_REFILLED, SERVICE_MARK_DIRTY_TANK_EMPTIED):
        hass.services.async_register(DOMAIN, service, _handle, schema=cv.make_entity_service_schema({}))
