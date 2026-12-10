"""Card source reconcile: the newer copy wins, one source, no repair, YAML never edited.

Matrix: {storage, YAML} x {only the Dashboard download (P), only the integration
(I), P+I same version, P newer, I newer} x {Dashboard download removed, updated,
downloaded again} x {integration removed or disabled with and without the download}.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "custom_components/ha_vacuum_water_monitor/frontend_resource.py"
VERSION = "5.14.3"
CARD = "ha-vacuum-water-monitor.js"
OWN = "/ha_vacuum_water_monitor/" + CARD
HACS = "/hacsfiles/ha-vacuum-water-monitor/" + CARD
COMMUNITY = "/local/community/ha-vacuum-water-monitor/" + CARD
OTHER = "/hacsfiles/other-card/other-card.js"


class Resources:
    """ResourceStorageCollection stand-in that notifies listeners like HA does (awaited, in the caller)."""

    def __init__(self, items=()):
        self.items = list(items)
        self.loaded = True
        self.listeners = []
        self.next_id = 1
        self.calls = []

    def async_items(self):
        return [dict(item) for item in self.items]

    def async_add_change_set_listener(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    async def _notify(self):
        await asyncio.gather(*(listener([]) for listener in list(self.listeners)))

    async def async_load(self):
        self.calls.append("load")

    async def async_create_item(self, data):
        item = {"id": f"new{self.next_id}", "url": data["url"], "type": data["res_type"]}
        self.next_id += 1
        self.items.append(item)
        self.calls.append(("create", item["id"]))
        await self._notify()
        return dict(item)

    async def async_update_item(self, item_id, data):
        item = next(item for item in self.items if item["id"] == item_id)
        item.update(url=data["url"], type=data.get("res_type", item["type"]))
        self.calls.append(("update", item_id))
        await self._notify()
        return dict(item)

    async def async_delete_item(self, item_id):
        self.items[:] = [item for item in self.items if item["id"] != item_id]
        self.calls.append(("delete", item_id))
        await self._notify()


class YamlResources:
    """ResourceYAMLCollection stand-in: read only."""

    def __init__(self, urls=()):
        self.items = [{"id": f"y{index}", "url": url, "type": "module"} for index, url in enumerate(urls)]
        self.loaded = True

    def async_items(self):
        return [dict(item) for item in self.items]


class Panel:
    def __init__(self):
        self.config = {"_panel_custom": {"name": "vwm-standalone-panel", "module_url": "/ha_vacuum_water_monitor/vwm-panel.js"}}


class Harness:
    def __init__(self, test: unittest.TestCase) -> None:
        self.urls: set[str] = set()
        self.intervals: list = []
        self.tasks: list = []
        self.events: list = []
        self.config_dir = tempfile.TemporaryDirectory()
        test.addCleanup(self.config_dir.cleanup)
        frontend = types.ModuleType("homeassistant.components.frontend")
        frontend.DATA_EXTRA_MODULE_URL = "extra"
        frontend.DATA_PANELS = "panels"
        frontend.add_extra_js_url = lambda hass, url: self.urls.add(url)
        frontend.remove_extra_js_url = lambda hass, url: self.urls.remove(url)
        components = types.ModuleType("homeassistant.components")
        components.frontend = frontend
        core = types.ModuleType("homeassistant.core")
        core.callback = lambda func: func
        event = types.ModuleType("homeassistant.helpers.event")

        def track(hass, action, interval):
            self.intervals.append(action)
            return lambda: self.intervals.remove(action)

        event.async_track_time_interval = track
        helpers = types.ModuleType("homeassistant.helpers")
        helpers.event = event
        modules = {"homeassistant": types.ModuleType("homeassistant"), "homeassistant.components": components,
                   "homeassistant.components.frontend": frontend, "homeassistant.core": core,
                   "homeassistant.helpers": helpers, "homeassistant.helpers.event": event}
        patcher = patch.dict(sys.modules, modules)
        patcher.start()
        test.addCleanup(patcher.stop)
        spec = importlib.util.spec_from_file_location("vwm_frontend_resource_w3", MODULE)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.module.RECONCILE_DELAY = 0
        self.resources = Resources()
        self.own = self.module.card_resource_url(OWN, VERSION, b"card")

        async def executor(func, *args):
            return func(*args)

        def background(coro, name=None):
            task = asyncio.get_running_loop().create_task(coro)
            self.tasks.append(task)
            return task

        config = types.SimpleNamespace(components={"lovelace", "hacs"},
                                       path=lambda *parts: os.path.join(self.config_dir.name, *parts))
        self.hass = types.SimpleNamespace(
            data={"lovelace": types.SimpleNamespace(resources=self.resources, resource_mode="storage"),
                  "extra": self.urls, "panels": {}},
            bus=types.SimpleNamespace(async_fire=lambda event, data=None: self.events.append(event)),
            config=config, async_add_executor_job=executor, async_create_background_task=background,
        )

    def plugin(self, version, header=None):
        """Write (or with None remove) the Dashboard download, as HACS does."""
        path = os.path.join(self.config_dir.name, "www", "community", "ha-vacuum-water-monitor", CARD)
        if version is None:
            if os.path.exists(path):
                os.remove(path)
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        first = header or f"/* HA Vacuum Water Monitor v{version} — HACS integration bundled card */"
        Path(path).write_text(first + "\n(function(){})();\n", encoding="utf-8")

    def res(self, *pairs):
        self.resources.items[:] = [{"id": item_id, "type": "module", "url": url} for item_id, url in pairs]

    def urls_now(self):
        return [item["url"] for item in self.resources.items]

    def ids(self):
        return [item["id"] for item in self.resources.items]

    def yaml(self, *urls):
        self.resources = YamlResources(urls)
        self.hass.data["lovelace"] = types.SimpleNamespace(resources=self.resources, resource_mode="yaml")

    async def settle(self, test):
        for _ in range(50):
            pending = [task for task in self.tasks if not task.done()]
            if not pending:
                await asyncio.sleep(0)
                if not [task for task in self.tasks if not task.done()]:
                    return
            await asyncio.gather(*pending, return_exceptions=True)
        test.fail("reconcile did not settle (loop?)")

    async def start(self, test):
        result = await self.module.async_register_card(self.hass, self.own, VERSION)
        await self.settle(test)
        return result


class CardResourceUrlTests(unittest.TestCase):
    def test_changed_card_bytes_refresh_the_url_of_the_same_version(self):
        h = Harness(self)
        old = h.module.card_resource_url(OWN, "5.9.0", b"old card")
        self.assertEqual(old, h.module.card_resource_url(OWN, "5.9.0", b"old card"))
        self.assertNotEqual(old, h.module.card_resource_url(OWN, "5.9.0", b"new card"))
        self.assertTrue(old.startswith(OWN + "?v=5.9.0&h="))

    def test_plugin_header_versions_of_5x_and_4x_cards_are_read(self):
        h = Harness(self)
        h.plugin("5.15.0-beta.5")
        self.assertEqual(h.module._read_plugin_version(h.hass.config.path("www", "community", "ha-vacuum-water-monitor", CARD)), "5.15.0-beta.5")
        h.plugin("x", header="/* HA Tools split — ha-vacuum-water-monitor v4.1.3 (2026-05-12) — single-tool standalone repo */")
        self.assertEqual(h.module._read_plugin_version(h.hass.config.path("www", "community", "ha-vacuum-water-monitor", CARD)), "4.1.3")
        h.plugin("x", header="(function() {")
        self.assertEqual(h.module._read_plugin_version(h.hass.config.path("www", "community", "ha-vacuum-water-monitor", CARD)), "")
        h.plugin(None)
        self.assertIsNone(h.module._read_plugin_version(h.hass.config.path("www", "community", "ha-vacuum-water-monitor", CARD)))

    def test_shipped_dated_header_reads_as_the_manifest_version(self):
        import json
        h = Harness(self)
        root = Path(__file__).resolve().parents[1]
        version = json.loads((root / "custom_components/ha_vacuum_water_monitor/manifest.json").read_text())["version"]
        for card in (root / CARD, root / "custom_components/ha_vacuum_water_monitor/www" / CARD):
            first = card.read_text(encoding="utf-8").splitlines()[0]
            h.plugin("x", header=first)
            self.assertEqual(h.module._read_plugin_version(h.hass.config.path("www", "community", "ha-vacuum-water-monitor", CARD)), version, card)


class PreReleaseOrderTests(unittest.TestCase):
    def test_pre_releases_order_before_their_release_and_keep_their_url(self):
        h = Harness(self)
        key = h.module._version_tuple
        self.assertLess(key("5.15.0-beta.5"), key("5.15.0-beta.6"))
        self.assertLess(key("5.15.0-beta.6"), key("5.15.0"))
        self.assertLess(key("5.14.4"), key("5.15.0-beta.6"))
        self.assertLess(key("5.15.0-beta.9"), key("5.15.0-beta.10"))
        self.assertEqual(key("5.15.0"), key("5.15.0"))
        state = h.module.CardSource()
        state.version = "5.15.0-beta.6"
        self.assertEqual(h.module._winner(state, "5.15.0-beta.5"), h.module.INTEGRATION)
        self.assertEqual(h.module._winner(state, "5.15.0-beta.6"), h.module.INTEGRATION)
        self.assertEqual(h.module._winner(state, "5.15.0"), h.module.PLUGIN)
        self.assertEqual(h.module._winner(state, "5.14.4"), h.module.INTEGRATION)
        h.hass.config.components = {"lovelace"}
        self.assertEqual(h.module._plugin_url(h.hass, state, "5.15.0-beta.7"), COMMUNITY + "?v=5.15.0-beta.7")
        h.plugin("x", header="/* HA Vacuum Water Monitor v5.15.0-beta.6 — HACS integration bundled card */")
        self.assertEqual(h.module._read_plugin_version(h.hass.config.path("www", "community", "ha-vacuum-water-monitor", CARD)), "5.15.0-beta.6")


class ReconcileTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.h = Harness(self)
        self.m = self.h.module
        self.hass = self.h.hass
        self.own = self.h.own

    async def start(self):
        return await self.h.start(self)

    async def settle(self):
        await self.h.settle(self)

    # Storage mode ------------------------------------------------------------
    async def test_storage_only_integration_creates_exactly_one_resource(self):
        self.h.resources.loaded = False
        self.assertEqual(await self.start(), "integration")
        self.assertEqual(self.h.urls_now(), [self.own])
        self.assertEqual(self.h.resources.calls[0], "load")
        self.assertFalse(self.h.urls, "storage mode uses one resource, no extra module")
        self.assertEqual(await self.m.async_reconcile_card(self.hass), "integration")
        self.assertEqual(self.h.urls_now(), [self.own])

    async def test_storage_own_older_resource_is_updated_in_place_and_others_untouched(self):
        self.h.res(("own", OWN + "?v=5.14.2&h=abc"), ("dup", OWN + "?v=5.14.1"), ("other", OTHER))
        await self.start()
        self.assertEqual(self.h.resources.items, [{"id": "own", "type": "module", "url": self.own},
                                                  {"id": "other", "type": "module", "url": OTHER}])

    async def test_storage_plugin_only_same_version_is_switched_in_place(self):
        for path in (HACS + "?hacstag=1", COMMUNITY + "?v=1-v5.14.3"):
            self.h.plugin(VERSION)
            self.h.res(("plug", path), ("other", OTHER))
            self.assertEqual(await self.start(), "integration")
            self.assertEqual(self.h.resources.items[0], {"id": "plug", "type": "module", "url": self.own},
                             "same ID, integration URL: removing the Dashboard entry later does not touch it")
            self.assertEqual(self.h.urls_now()[1:], [OTHER])

    async def test_storage_tie_with_both_keeps_one_integration_resource(self):
        self.h.plugin(VERSION)
        self.h.res(("plug", HACS + "?hacstag=1"), ("own", self.own))
        self.assertEqual(await self.start(), "integration")
        self.assertEqual(self.h.ids(), ["own"])

    async def test_storage_plugin_newer_keeps_the_plugin_resource_and_drops_its_own(self):
        self.h.plugin("5.14.4")
        self.h.res(("own", self.own), ("plug", COMMUNITY + "?v=1-v5.14.4"))
        self.assertEqual(await self.start(), "plugin")
        self.assertEqual(self.h.resources.items, [{"id": "plug", "type": "module", "url": COMMUNITY + "?v=1-v5.14.4"}])
        self.assertEqual(self.m.card_url(self.hass), COMMUNITY + "?v=1-v5.14.4")

    async def test_storage_plugin_newer_switches_its_own_resource_to_the_plugin_in_place(self):
        self.h.plugin("5.15.0-beta.5")
        self.h.res(("own", self.own))
        self.assertEqual(await self.start(), "plugin")
        self.assertEqual(self.h.resources.items, [{"id": "own", "type": "module", "url": HACS + "?v=5.15.0-beta.5"}])
        self.hass.config.components = {"lovelace"}
        self.h.res(("own", self.own))
        await self.m.async_reconcile_card(self.hass)
        self.assertEqual(self.h.urls_now(), [COMMUNITY + "?v=5.15.0-beta.5"], "Home Assistant's catalog serves /local/community")

    async def test_storage_prefers_the_resource_of_the_running_catalog(self):
        self.h.plugin("5.15.0")
        self.h.res(("mp", COMMUNITY + "?v=1"), ("hacs", HACS + "?hacstag=1"))
        await self.start()
        self.assertEqual(self.h.ids(), ["hacs"])

    async def test_storage_integration_newer_switches_the_plugin_resource_in_place(self):
        for header in ("/* HA Vacuum Water Monitor v5.14.2 — HACS integration bundled card */",
                       "/* HA Tools split — ha-vacuum-water-monitor v4.1.3 (2026-05-12) — single-tool standalone repo */",
                       "(function() {"):
            self.h.plugin("x", header=header)
            self.h.res(("plug", COMMUNITY + "?v=1-v5.14.2"))
            self.assertEqual(await self.start(), "integration", header)
            self.assertEqual(self.h.resources.items, [{"id": "plug", "type": "module", "url": self.own}])

    async def test_storage_copy_at_another_path_is_never_touched(self):
        manual = "/local/vwm/" + CARD + "?v=manual"
        self.h.res(("manual", manual), ("other", OTHER))
        self.assertEqual(await self.start(), "foreign_resource")
        self.assertEqual(self.h.urls_now(), [manual, OTHER], "nothing added, nothing changed")
        self.h.res(("manual", manual), ("own", OWN + "?v=old"))
        await self.m.async_reconcile_card(self.hass)
        self.assertEqual(self.h.urls_now(), [manual, self.own], "own path updated, the manual copy left alone")

    async def test_storage_no_lovelace_resources_uses_the_extra_module(self):
        del self.hass.data["lovelace"]
        self.assertEqual(await self.start(), "extra_module")
        self.assertEqual(len(self.h.urls), 1)
        await self.m.async_unregister_card(self.hass)
        self.assertEqual(self.h.urls, set())

    # Listener: the Dashboard download changes while the integration runs -----
    async def test_listener_follows_plugin_remove_update_and_redownload(self):
        self.h.plugin(VERSION)
        self.h.res(("plug", HACS + "?hacstag=1"))
        await self.start()
        self.assertEqual(self.h.resources.items, [{"id": "plug", "type": "module", "url": self.own}])
        # HACS Remove deletes only its namespace; the switched resource survives.
        self.h.plugin(None)
        await self.settle()
        self.assertEqual(self.h.ids(), ["plug"])
        # HACS downloads again: adds its own resource next to ours -> one stays (tie: integration).
        self.h.plugin(VERSION)
        await self.h.resources.async_create_item({"res_type": "module", "url": HACS + "?hacstag=2"})
        await self.settle()
        self.assertEqual(self.h.resources.items, [{"id": "plug", "type": "module", "url": self.own}])
        # HACS updates to a newer card: its resource wins, ours goes.
        self.h.plugin("5.14.9")
        created = await self.h.resources.async_create_item({"res_type": "module", "url": HACS + "?hacstag=3"})
        await self.settle()
        self.assertEqual(self.h.resources.items, [{"id": created["id"], "type": "module", "url": HACS + "?hacstag=3"}])
        # HACS Remove of the newer card: its resource and file go, the integration adds its own at once.
        self.h.plugin(None)
        await self.h.resources.async_delete_item(created["id"])
        await self.settle()
        self.assertEqual(self.h.urls_now(), [self.own])

    async def test_unregister_stops_following_and_keeps_resources(self):
        await self.start()
        self.assertEqual(len(self.h.resources.listeners), 1)
        await self.m.async_unregister_card(self.hass)
        self.assertEqual(self.h.resources.listeners, [])
        self.assertEqual(self.h.urls_now(), [self.own], "restart/reload keeps the resource")
        self.assertEqual(await self.m.async_reconcile_card(self.hass), "unavailable")
        await self.start()
        self.assertEqual(len(self.h.resources.listeners), 1, "a reload follows changes again, once")

    # Hand back on removal or disable -------------------------------------------
    async def test_hand_back_points_the_resource_at_the_plugin_when_its_file_exists(self):
        self.h.plugin("5.14.2")
        self.h.res(("plug", HACS + "?hacstag=1"))
        await self.start()
        await self.m.async_unregister_card(self.hass)
        self.assertEqual(await self.m.async_hand_back_card(self.hass), "plugin")
        self.assertEqual(self.h.resources.items, [{"id": "plug", "type": "module", "url": HACS + "?v=5.14.2"}])

    async def test_hand_back_removes_the_resource_without_the_plugin_file(self):
        self.h.res(("own", self.own), ("other", OTHER))
        self.assertEqual(await self.m.async_hand_back_card(self.hass), "removed")
        self.assertEqual(self.h.urls_now(), [OTHER])

    async def test_hand_back_keeps_an_existing_plugin_resource_and_drops_its_own(self):
        self.h.plugin("5.14.2")
        self.h.res(("own", self.own), ("plug", COMMUNITY + "?v=1"))
        self.assertEqual(await self.m.async_hand_back_card(self.hass), "removed")
        self.assertEqual(self.h.ids(), ["plug"])

    async def test_hand_back_never_edits_yaml(self):
        self.h.plugin(VERSION)
        self.h.yaml(self.own)
        self.assertIsNone(await self.m.async_hand_back_card(self.hass))
        self.assertEqual(self.h.urls_now(), [self.own])

    # YAML mode -----------------------------------------------------------------
    async def test_yaml_with_a_listed_plugin_copy_on_disk_adds_nothing(self):
        self.h.plugin(VERSION)
        self.h.yaml(COMMUNITY + "?v=yaml", OTHER)
        self.assertEqual(await self.start(), "existing_resource")
        self.assertEqual(self.h.urls, set())
        self.assertEqual(self.m.card_url(self.hass), COMMUNITY + "?v=yaml")

    async def test_yaml_follows_the_plugin_file_without_editing_yaml(self):
        self.h.plugin(VERSION)
        self.h.yaml(COMMUNITY + "?v=yaml")
        await self.start()
        self.assertEqual(len(self.h.intervals), 1)
        self.h.plugin(None)
        self.h.intervals[0](None)
        await self.settle()
        self.assertEqual(len(self.h.urls), 1, "the listed file is gone: the integration adds its module")
        self.assertTrue(next(iter(self.h.urls)).startswith(self.own + "&owner="))
        self.h.plugin(VERSION)
        self.h.intervals[0](None)
        await self.settle()
        self.assertEqual(self.h.urls, set(), "the file is back: no second copy")
        self.assertEqual(self.h.urls_now(), [COMMUNITY + "?v=yaml"])

    async def test_yaml_without_a_listed_copy_adds_the_module_once(self):
        self.h.yaml(OTHER)
        self.assertEqual(await self.start(), "extra_module")
        self.assertEqual(await self.m.async_reconcile_card(self.hass), "extra_module")
        self.assertEqual(len(self.h.urls), 1)
        await self.m.async_unregister_card(self.hass)
        self.assertEqual(self.h.urls, set())
        self.assertEqual(self.h.intervals, [])

    async def test_yaml_listing_the_integration_copy_adds_nothing(self):
        self.h.yaml(self.own)
        self.assertEqual(await self.start(), "existing_resource")
        self.assertEqual(self.h.urls, set())

    # Panel ---------------------------------------------------------------------
    async def test_panel_loads_the_module_the_dashboards_load(self):
        panel = Panel()
        self.hass.data["panels"]["vacuum-water-monitor"] = panel
        self.m.track_panel(self.hass, "vacuum-water-monitor")
        await self.start()
        self.assertEqual(panel.config["card_url"], self.own)
        self.h.plugin("5.15.0")
        await self.h.resources.async_create_item({"res_type": "module", "url": HACS + "?hacstag=9"})
        await self.settle()
        self.assertEqual(panel.config["card_url"], HACS + "?hacstag=9")
        self.assertIn("panels_updated", self.h.events)
        # A panel registered by someone else at the same path is never changed.
        other = Panel()
        self.hass.data["panels"]["vacuum-water-monitor"] = other
        self.h.plugin(None)
        await self.h.resources.async_delete_item(self.h.ids()[0])
        await self.settle()
        self.assertNotIn("card_url", other.config)
        self.m.untrack_panel(self.hass)


if __name__ == "__main__":
    unittest.main()
