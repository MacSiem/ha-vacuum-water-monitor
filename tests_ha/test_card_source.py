"""One card source in a real core: the newer copy wins, no repair, YAML never edited (5.14.3).

Scenarios of the Dashboard (HACS plugin) download next to the integration:
same version (T3), plugin newer (T3a), integration newer (T3b), Remove and
update of the download without a restart (T4/T5/T5a), disabling and removing
the integration (T6), reload, and YAML (T7/T7a).
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.components import frontend
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.ha_vacuum_water_monitor import frontend_resource as card
from custom_components.ha_vacuum_water_monitor.const import DOMAIN, VERSION

CARD = "ha-vacuum-water-monitor.js"
OWN_PATH = f"/{DOMAIN}/{CARD}"
HACS = f"/hacsfiles/ha-vacuum-water-monitor/{CARD}?hacstag=1"
COMMUNITY = f"/local/community/ha-vacuum-water-monitor/{CARD}"
UNRELATED = "/hacsfiles/other-card/other-card.js"
PANEL = "vacuum-water-monitor"


def _yaml_lovelace(resources):
    """YAML resources; Home Assistant before 2025.2 names the key ``mode``."""
    from homeassistant.components.lovelace import const as lovelace_const

    key = "resource_mode" if hasattr(lovelace_const, "CONF_RESOURCE_MODE") else "mode"
    return {"lovelace": {key: "yaml", "resources": resources}}


@pytest.fixture
def config_dir(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    yield tmp_path


@pytest.fixture(autouse=True)
def fast_reconcile():
    with patch.object(card, "RECONCILE_DELAY", 0):
        yield


def _plugin(hass, version):
    """Write or remove the Dashboard (HACS plugin) download, as HACS does."""
    path = Path(hass.config.path("www", "community", "ha-vacuum-water-monitor", CARD))
    if version is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"/* HA Vacuum Water Monitor v{version} — HACS integration bundled card */\n")


def _shift(delta):
    """A release newer (+1) or older (-1) than VERSION; a pre-release counts as older than its release."""
    major, minor, patch_ = (int(part) for part in VERSION.split("-")[0].split("."))
    if delta < 0 and patch_ == 0:
        return f"{major}.{minor - 1}.9"
    return f"{major}.{minor}.{patch_ + delta}"


def _own():
    data = (Path(card.__file__).parent / "www" / CARD).read_bytes()
    return card.card_resource_url(OWN_PATH, VERSION, data)


def _stored(hass_storage, *items):
    hass_storage["lovelace_resources"] = {"version": 1, "minor_version": 1, "key": "lovelace_resources",
                                          "data": {"items": [{"id": item_id, "type": "module", "url": url}
                                                             for item_id, url in items]}}


def _lovelace_resources(hass):
    # LovelaceData object since 2025.2, a plain dict before.
    lovelace = hass.data["lovelace"]
    return lovelace["resources"] if isinstance(lovelace, dict) else lovelace.resources


def _items(hass):
    return [(item["id"], item["url"]) for item in _lovelace_resources(hass).async_items()]


def _card_issues(hass):
    return [issue_id for (domain, issue_id) in ir.async_get(hass).issues
            if domain == DOMAIN and "resource" in issue_id]


def _extra_modules(hass):
    extra = hass.data.get(frontend.DATA_EXTRA_MODULE_URL)
    return [url for url in (getattr(extra, "urls", extra) or ()) if CARD in url]


def _panel_card(hass):
    panel = hass.data.get(frontend.DATA_PANELS, {}).get(PANEL)
    return panel and panel.config.get("card_url")


async def _setup(hass):
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "lovelace", {})
    entry = MockConfigEntry(domain=DOMAIN, title="Vacuum Water Monitor", data={}, options={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _settle(hass):
    # The reconcile runs as a background task after the change notification.
    for _ in range(3):
        await hass.async_block_till_done(wait_background_tasks=True)


async def test_same_version_download_is_switched_in_place_and_handed_back_on_removal(hass, config_dir, hass_storage):
    """T3: one resource, the integration's, with the ID HACS created; T6: removal hands it back."""
    _plugin(hass, VERSION)
    _stored(hass_storage, ("hacs", HACS), ("other", UNRELATED))
    entry = await _setup(hass)
    assert _items(hass) == [("hacs", _own()), ("other", UNRELATED)]
    assert _panel_card(hass) == _own()
    assert _extra_modules(hass) == [] and _card_issues(hass) == []
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert _items(hass) == [("hacs", f"{COMMUNITY}?v={VERSION}"), ("other", UNRELATED)]


async def test_newer_download_keeps_its_resource_and_serves_the_panel(hass, config_dir, hass_storage):
    """T3a: the newer copy wins; the HACS resource stays as HACS set it, the panel imports it."""
    _plugin(hass, _shift(1))
    _stored(hass_storage, ("own", _own()), ("hacs", HACS))
    await _setup(hass)
    assert _items(hass) == [("hacs", HACS)]
    assert _panel_card(hass) == HACS


async def test_newer_integration_switches_the_download_resource_in_place(hass, config_dir, hass_storage):
    """T3b: an older download (here the 4.x card) gives way to the integration, same ID."""
    path = Path(hass.config.path("www", "community", "ha-vacuum-water-monitor", CARD))
    path.parent.mkdir(parents=True)
    path.write_text("/* HA Tools split — ha-vacuum-water-monitor v4.1.3 (2026-05-12) — single-tool standalone repo */\n")
    _stored(hass_storage, ("hacs", f"{COMMUNITY}?v=4.1.4"))
    await _setup(hass)
    assert _items(hass) == [("hacs", _own())]


async def test_remove_and_update_of_the_download_without_restart(hass, config_dir, hass_storage):
    """T4/T5/T5a: the listener keeps exactly one resource while HACS removes or updates its entry."""
    _stored(hass_storage)
    await _setup(hass)
    resources = _lovelace_resources(hass)
    assert _items(hass) == [(_items(hass)[0][0], _own())]
    # Redownload of the same version: HACS adds its resource, one stays (tie: integration).
    _plugin(hass, VERSION)
    await resources.async_create_item({"res_type": "module", "url": HACS})
    await _settle(hass)
    assert [url for _, url in _items(hass)] == [_own()]
    # Update to a newer card: the download's resource wins.
    _plugin(hass, _shift(1))
    created = await resources.async_create_item({"res_type": "module", "url": HACS + "2"})
    await _settle(hass)
    assert _items(hass) == [(created["id"], HACS + "2")]
    assert _panel_card(hass) == HACS + "2"
    # Remove: HACS deletes its resource and files; the integration adds its own at once.
    _plugin(hass, None)
    await resources.async_delete_item(created["id"])
    await _settle(hass)
    assert [url for _, url in _items(hass)] == [_own()]
    assert _card_issues(hass) == []


async def test_disable_hands_back_and_enable_takes_over_again(hass, config_dir, hass_storage):
    """T6b: disabling gives the resource to the download in place; enabling takes it back."""
    _plugin(hass, "5.14.2")
    _stored(hass_storage, ("hacs", HACS))
    entry = await _setup(hass)
    assert _items(hass) == [("hacs", _own())]
    assert await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    await _settle(hass)
    assert _items(hass) == [("hacs", f"{COMMUNITY}?v=5.14.2")]
    assert await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    await _settle(hass)
    assert _items(hass) == [("hacs", _own())]


async def test_reload_keeps_one_resource_and_one_listener(hass, config_dir, hass_storage):
    _stored(hass_storage)
    entry = await _setup(hass)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await _settle(hass)
    assert [url for _, url in _items(hass)] == [_own()]
    assert len(card.card_source(hass).unsubscribe) == 1


async def test_restart_unload_keeps_the_resource(hass, config_dir, hass_storage):
    _plugin(hass, VERSION)
    _stored(hass_storage, ("hacs", HACS))
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await _settle(hass)
    assert _items(hass) == [("hacs", _own())], "an unload that is not a removal changes nothing"


async def test_yaml_with_listed_download_adds_no_module_until_its_file_goes(hass, config_dir):
    """T7: YAML is never edited; the integration's module only when no listed copy can load."""
    _plugin(hass, VERSION)
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "lovelace", _yaml_lovelace(
        [{"url": f"{COMMUNITY}?v=yaml", "type": "module"}]))
    entry = MockConfigEntry(domain=DOMAIN, title="Vacuum Water Monitor", data={}, options={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert _extra_modules(hass) == []
    assert _panel_card(hass) == f"{COMMUNITY}?v=yaml"
    _plugin(hass, None)
    async_fire_time_changed(hass, dt_util.utcnow() + card.YAML_RECHECK_INTERVAL)
    await _settle(hass)
    assert len(_extra_modules(hass)) == 1 and _extra_modules(hass)[0].startswith(_own())
    _plugin(hass, VERSION)
    async_fire_time_changed(hass, dt_util.utcnow() + 2 * card.YAML_RECHECK_INTERVAL)
    await _settle(hass)
    assert _extra_modules(hass) == []
    assert [item["url"] for item in _lovelace_resources(hass).async_items()] == [f"{COMMUNITY}?v=yaml"]


async def test_yaml_without_a_listed_copy_uses_the_module(hass, config_dir):
    """T7a: YAML without a card entry: the integration's module loads the card."""
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "lovelace", _yaml_lovelace([]))
    entry = MockConfigEntry(domain=DOMAIN, title="Vacuum Water Monitor", data={}, options={}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert len(_extra_modules(hass)) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert _extra_modules(hass) == []
