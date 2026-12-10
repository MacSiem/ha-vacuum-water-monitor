"""Serve the bundled card and keep exactly one source of it, without asking anyone.

The card can come from two places: the integration's own copy and a Dashboard
(HACS plugin) download in ``www/community/ha-vacuum-water-monitor``. The newer
copy serves the card; with the same version the integration's copy does. Only
resources at three exact paths are ever changed: the integration's own path,
``/hacsfiles/ha-vacuum-water-monitor/ha-vacuum-water-monitor.js`` and
``/local/community/ha-vacuum-water-monitor/ha-vacuum-water-monitor.js``. A copy
anywhere else belongs to the administrator and is left alone. YAML-managed
resources are never edited; there the integration only adds its module when no
listed copy can load. The sidebar panel imports the module the dashboards load.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from hashlib import sha256
import logging
import os
import re
from typing import Any
from uuid import uuid4

_LOGGER = logging.getLogger(__name__)

DOMAIN = "ha_vacuum_water_monitor"
CARD_FILENAME = "ha-vacuum-water-monitor.js"
PLUGIN_DIRECTORY = "ha-vacuum-water-monitor"
OWN_PATH = f"/{DOMAIN}/{CARD_FILENAME}"
HACS_PATH = f"/hacsfiles/{PLUGIN_DIRECTORY}/{CARD_FILENAME}"
COMMUNITY_PATH = f"/local/community/{PLUGIN_DIRECTORY}/{CARD_FILENAME}"
PLUGIN_PATHS = (HACS_PATH, COMMUNITY_PATH)
MANAGED_PATHS = (OWN_PATH, *PLUGIN_PATHS)
# Resource changes come in short bursts; one pass after the burst is enough,
# and it never runs inside the caller's own resource change.
RECONCILE_DELAY = 1.0
# YAML resources do not change at runtime, but the Dashboard download can be
# removed or downloaded again; its file is checked this often.
YAML_RECHECK_INTERVAL = timedelta(seconds=15)
# First line of the card: "/* HA Vacuum Water Monitor v5.14.3 — ..." (5.x) or
# "/* HA Tools split — ha-vacuum-water-monitor v4.1.3 ..." (the 4.x card).
# A pre-release keeps its suffix ("v5.15.0-beta.6"): it orders before the
# release and names its own browser cache entry.
_HEADER = re.compile(rb"(?:Vacuum Water Monitor|ha-vacuum-water-monitor) v(\d+\.\d+\.\d+(?:-[0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*)?)(?![0-9A-Za-z.-])")

INTEGRATION = "integration"
PLUGIN = "plugin"
DATA_CARD_SOURCE = "_card_source"


def card_resource_url(path: str, version: str, content: bytes) -> str:
    """Refresh the browser module whenever bundled card bytes change."""
    return f"{path}?v={version}&h={sha256(content).hexdigest()[:12]}"


def _version_tuple(version: str) -> tuple:
    """Semantic-version order: 5.15.0-beta.5 < 5.15.0-beta.6 < 5.15.0."""
    match = re.match(r"(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.]+))?", version or "")
    if not match:
        return ()
    major, minor, patch, pre = match.groups()
    if pre is None:
        return (int(major), int(minor), int(patch), 1, ())
    parts = tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in pre.split("."))
    return (int(major), int(minor), int(patch), 0, parts)


class CardSource:
    """State of the running card registration; one per Home Assistant run."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.closed = True
        self.version = ""
        self.own_url = OWN_PATH
        self.card_url = OWN_PATH
        self.extra_url: str | None = None
        self.pending: asyncio.Task | None = None
        self.unsubscribe: list = []
        self.panel: Any = None
        self.panel_path: str | None = None


def card_source(hass: Any) -> CardSource:
    bucket = hass.data.setdefault(DOMAIN, {})
    if DATA_CARD_SOURCE not in bucket:
        bucket[DATA_CARD_SOURCE] = CardSource()
    return bucket[DATA_CARD_SOURCE]


def _path(url: Any) -> str:
    return url.split("?", 1)[0] if isinstance(url, str) else ""


def _is_copy(url: Any) -> bool:
    return _path(url).rsplit("/", 1)[-1] == CARD_FILENAME


def _resources(hass: Any) -> Any | None:
    lovelace = hass.data.get("lovelace")
    if lovelace is None:
        return None
    return getattr(lovelace, "resources", None) or (
        lovelace.get("resources") if isinstance(lovelace, dict) else None
    )


def _mode(hass: Any) -> str | None:
    lovelace = hass.data.get("lovelace")
    if lovelace is None:
        return None
    for attribute in ("resource_mode", "mode"):
        value = getattr(lovelace, attribute, None)
        if value is not None:
            return value
    if isinstance(lovelace, dict):
        return lovelace.get("resource_mode") or lovelace.get("mode")
    return None


def _is_yaml(hass: Any, resources: Any) -> bool:
    # A collection that cannot create items is managed in YAML.
    return _mode(hass) == "yaml" or not hasattr(resources, "async_create_item")


async def _async_ensure_loaded(resources: Any) -> None:
    if not getattr(resources, "loaded", True):
        await resources.async_load()
        resources.loaded = True


def _components(hass: Any) -> Any:
    return getattr(getattr(hass, "config", None), "components", None) or ()


def _plugin_file(hass: Any) -> str:
    return hass.config.path("www", "community", PLUGIN_DIRECTORY, CARD_FILENAME)


def _read_plugin_version(path: str) -> str | None:
    """None when the Dashboard download is absent, "" when its version is unknown."""
    try:
        with open(path, "rb") as file:
            first = file.readline(512)
    except OSError:
        return None
    match = _HEADER.search(first)
    return match.group(1).decode("ascii") if match else ""


async def async_plugin_version(hass: Any) -> str | None:
    """Version in the first line of the Dashboard download's card file."""
    return await hass.async_add_executor_job(_read_plugin_version, _plugin_file(hass))


def _winner(state: CardSource, plugin_version: str | None) -> str:
    """The newer copy wins; the same (or an unreadable) version goes to the integration."""
    if plugin_version and _version_tuple(plugin_version) > _version_tuple(state.version):
        return PLUGIN
    return INTEGRATION


def _plugin_url(hass: Any, state: CardSource, plugin_version: str | None) -> str:
    # HACS serves /hacsfiles; Home Assistant's own catalog uses /local/community.
    # Either keeps managing a resource under its path on its next update.
    base = HACS_PATH if "hacs" in _components(hass) else COMMUNITY_PATH
    version = plugin_version or state.version
    return f"{base}?v={version}"


def _extra_urls(hass: Any) -> Any:
    from homeassistant.components import frontend

    extra_modules = hass.data.get(frontend.DATA_EXTRA_MODULE_URL)
    return getattr(extra_modules, "urls", extra_modules) or ()


def _foreign_copies(hass: Any, items: list[dict[str, Any]], state: CardSource) -> list[str]:
    """Copies the integration never changes: other paths and frontend extra modules."""
    urls = [url for url in _extra_urls(hass) if url != state.extra_url]
    urls.extend(item.get("url", "") for item in items if _path(item.get("url", "")) not in MANAGED_PATHS)
    return [url for url in urls if _is_copy(url)]


def _served_file(hass: Any, path: str) -> str | None:
    """The file behind a /local or /hacsfiles path, or None for any other path."""
    for prefix, base in (("/hacsfiles/", ("www", "community")), ("/local/", ("www",))):
        if path.startswith(prefix):
            return hass.config.path(*base, *path[len(prefix):].split("/"))
    return None


def _set_extra(hass: Any, state: CardSource, wanted: bool) -> str:
    """Add or remove only the module URL this runtime owns (YAML, or no resources)."""
    from homeassistant.components import frontend

    if wanted and not state.extra_url:
        state.extra_url = f"{state.own_url}&owner={uuid4().hex}"
        frontend.add_extra_js_url(hass, state.extra_url)
    elif not wanted and state.extra_url:
        if state.extra_url in _extra_urls(hass):
            frontend.remove_extra_js_url(hass, state.extra_url)
        state.extra_url = None
    state.card_url = state.extra_url or state.own_url
    return "extra_module" if state.extra_url else "existing_resource"


def _listed_copy_loads(url: str, files: dict[str, str | None]) -> bool:
    """A YAML copy loads when it is the integration's or its file is on disk."""
    if _path(url) == OWN_PATH:
        return True
    path = files.get(url)
    return path is None or os.path.isfile(path)


async def _async_reconcile_yaml(hass: Any, state: CardSource, resources: Any) -> str:
    """Never edit YAML; add the module only when no listed copy can load."""
    copies = [item.get("url", "") for item in resources.async_items() or ()
              if _is_copy(item.get("url", ""))]
    copies += _foreign_copies(hass, [], state)
    files = {url: _served_file(hass, _path(url)) for url in copies}
    working = await hass.async_add_executor_job(
        lambda: [url for url in copies if _listed_copy_loads(url, files)])
    if state.closed:
        return "unavailable"
    result = _set_extra(hass, state, not working)
    if working:
        managed = [url for url in working if _path(url) in MANAGED_PATHS]
        state.card_url = managed[0] if managed else working[0]
    if len(working) > 1:
        _LOGGER.debug("Vacuum Water Monitor card is listed more than once: %s", working)
    return result


async def _async_reconcile_storage(hass: Any, state: CardSource, resources: Any) -> str:
    plugin_version = await async_plugin_version(hass)
    if state.closed:
        return "unavailable"
    # In storage mode one resource serves the card, never an extra module.
    _set_extra(hass, state, False)
    items = list(resources.async_items())
    managed = [item for item in items if _path(item.get("url", "")) in MANAGED_PATHS]
    foreign = _foreign_copies(hass, items, state)
    if foreign:
        _LOGGER.debug("Vacuum Water Monitor card copies left as they are: %s", foreign)
    winner = _winner(state, plugin_version)
    if winner == PLUGIN:
        preferred = HACS_PATH if "hacs" in _components(hass) else COMMUNITY_PATH
        plugin_items = sorted((item for item in managed if _path(item["url"]) in PLUGIN_PATHS),
                              key=lambda item: _path(item["url"]) != preferred)
        if plugin_items:
            keep, target = plugin_items[0], plugin_items[0]["url"]  # HACS keeps managing it
        else:
            keep, target = (managed[0] if managed else None), _plugin_url(hass, state, plugin_version)
    else:
        own = [item for item in managed if _path(item["url"]) == OWN_PATH]
        keep, target = (own[0] if own else managed[0] if managed else None), state.own_url
    if keep is None and foreign:
        # The administrator's own copy loads the card; adding one would load it twice.
        state.card_url = foreign[0]
        return "foreign_resource"
    if keep is None:
        await resources.async_create_item({"res_type": "module", "url": target})
    elif keep.get("url") != target or keep.get("type", "module") != "module":
        # In place: the resource keeps its ID, so dashboards never lose the card.
        await resources.async_update_item(keep["id"], {"res_type": "module", "url": target})
    for item in managed:
        if keep is None or item["id"] != keep["id"]:
            await resources.async_delete_item(item["id"])
    state.card_url = target
    return winner


async def async_reconcile_card(hass: Any) -> str:
    """Make the card load from exactly one source; safe to call any number of times."""
    state = card_source(hass)
    async with state.lock:
        if state.closed:
            return "unavailable"
        resources = _resources(hass)
        if resources is None:
            result = _set_extra(hass, state, True)
        elif _is_yaml(hass, resources):
            result = await _async_reconcile_yaml(hass, state, resources)
        else:
            await _async_ensure_loaded(resources)
            if state.closed:
                return "unavailable"
            result = await _async_reconcile_storage(hass, state, resources)
        if result != "unavailable":
            _sync_panel(hass, state)
        return result


def _own_panel(hass: Any, state: CardSource) -> Any:
    """The sidebar panel this integration added, while it is still the registered one."""
    from homeassistant.components import frontend

    panel = state.panel
    if panel is None or state.panel_path is None:
        return None
    if (hass.data.get(frontend.DATA_PANELS) or {}).get(state.panel_path) is not panel:
        return None
    return panel


def _sync_panel(hass: Any, state: CardSource) -> None:
    """Let the sidebar panel import the card module the dashboards load."""
    panel = _own_panel(hass, state)
    config = getattr(panel, "config", None)
    if not isinstance(config, dict) or config.get("card_url") == state.card_url:
        return
    config["card_url"] = state.card_url
    hass.bus.async_fire("panels_updated")


def track_panel(hass: Any, path: str) -> None:
    """Remember the sidebar panel this integration registered at ``path``."""
    from homeassistant.components import frontend

    state = card_source(hass)
    state.panel_path = path
    state.panel = (hass.data.get(frontend.DATA_PANELS) or {}).get(path)


def untrack_panel(hass: Any) -> None:
    state = card_source(hass)
    state.panel = None
    state.panel_path = None


def card_url(hass: Any) -> str:
    """The URL the dashboards load the card from at the moment."""
    return card_source(hass).card_url


def _schedule(hass: Any, state: CardSource) -> None:
    if state.closed or state.pending is not None:
        return

    async def run() -> None:
        await asyncio.sleep(RECONCILE_DELAY)
        state.pending = None
        try:
            await async_reconcile_card(hass)
        except Exception:  # noqa: BLE001 - the next change or start tries again
            _LOGGER.warning("Vacuum Water Monitor card resource could not be updated", exc_info=True)

    state.pending = hass.async_create_background_task(run(), f"{DOMAIN} card source")


def _watch(hass: Any, state: CardSource) -> None:
    """Follow Dashboard downloads being removed, updated or downloaded again."""
    from homeassistant.core import callback
    from homeassistant.helpers.event import async_track_time_interval

    resources = _resources(hass)
    if resources is None:
        return
    if _is_yaml(hass, resources):
        @callback
        def recheck(_now: Any) -> None:
            _schedule(hass, state)

        state.unsubscribe.append(async_track_time_interval(hass, recheck, YAML_RECHECK_INTERVAL))
    elif hasattr(resources, "async_add_change_set_listener"):
        async def changed(_change_set: Any) -> None:
            # Never change resources inside the caller's notification (it may
            # still iterate them); the pass runs after the burst instead.
            _schedule(hass, state)

        state.unsubscribe.append(resources.async_add_change_set_listener(changed))


async def async_register_card(hass: Any, own_url: str, version: str) -> str:
    """Settle the card source now and follow later resource changes."""
    state = card_source(hass)
    await async_unregister_card(hass)
    state.own_url = own_url
    state.version = version
    state.card_url = own_url
    state.closed = False
    try:
        result = await async_reconcile_card(hass)
        _watch(hass, state)
    except BaseException:
        await async_unregister_card(hass)
        raise
    return result


async def async_unregister_card(hass: Any) -> None:
    """Stop following changes and remove the module this runtime added.

    Resources stay: unloading also happens on every restart and reload.
    """
    state = card_source(hass)
    state.closed = True
    while state.unsubscribe:
        state.unsubscribe.pop()()
    pending, state.pending = state.pending, None
    if pending is not None and not pending.done():
        pending.cancel()
    async with state.lock:
        _set_extra(hass, state, False)


async def async_hand_back_card(hass: Any) -> str | None:
    """Integration removed or disabled: hand its resource back to the Dashboard download.

    With the download on disk the integration's resource is pointed at it in
    place; without it the resource is removed, since its static path is gone
    after the next restart. Other resources are not touched; YAML is never edited.
    """
    state = card_source(hass)
    async with state.lock:
        resources = _resources(hass)
        if (resources is None or _is_yaml(hass, resources)
                or not hasattr(resources, "async_delete_item")):
            return None
        await _async_ensure_loaded(resources)
        items = list(resources.async_items())
        own = [item for item in items if _path(item.get("url", "")) == OWN_PATH]
        if not own:
            return None
        plugin_version = await async_plugin_version(hass)
        result = "removed"
        if plugin_version is not None and not any(_path(item.get("url", "")) in PLUGIN_PATHS for item in items):
            await resources.async_update_item(
                own[0]["id"], {"res_type": "module", "url": _plugin_url(hass, state, plugin_version)})
            own, result = own[1:], PLUGIN
        for item in own:
            await resources.async_delete_item(item["id"])
        return result
