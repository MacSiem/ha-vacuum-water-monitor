"""5.14.2: a manual sidebar panel never stops the integration and is pointed out once."""
from homeassistant.components import frontend, panel_custom
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from .test_ha_runtime import DOMAIN, _setup


async def _manual_panel(hass: HomeAssistant, url_path: str, name: str = "ha-vacuum-water-monitor") -> None:
    assert await async_setup_component(hass, "panel_custom", {})
    await panel_custom.async_register_panel(
        hass, frontend_url_path=url_path, webcomponent_name=name, sidebar_title="Vacuum Water",
        sidebar_icon="mdi:water-outline", js_url=f"/{DOMAIN}/ha-vacuum-water-monitor.js?v=5.14.1",
    )


async def test_taken_sidebar_address_does_not_break_setup(hass: HomeAssistant) -> None:
    await _manual_panel(hass, "vacuum-water-monitor")
    storage = await _setup(hass)
    assert storage is not None
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    assert entry.state.value == "loaded"
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "panel_path_taken")
    assert issue is not None and issue.translation_placeholders == {"url_path": "vacuum-water-monitor"}
    # The manual panel stays and is not removed by unloading the integration.
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert "vacuum-water-monitor" in hass.data[frontend.DATA_PANELS]


async def test_manual_duplicate_panel_raises_one_repairs_issue(hass: HomeAssistant) -> None:
    await _manual_panel(hass, "ha-vacuum-water-monitor")
    await _setup(hass)
    hass.bus.async_fire("homeassistant_started")
    await hass.async_block_till_done()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, "duplicate_panel")
    assert issue is not None
    assert issue.translation_placeholders["panels"] == "/ha-vacuum-water-monitor"
    assert ir.async_get(hass).async_get_issue(DOMAIN, "panel_path_taken") is None


async def test_clean_install_has_one_panel_and_no_panel_issue(hass: HomeAssistant) -> None:
    await _setup(hass)
    hass.bus.async_fire("homeassistant_started")
    await hass.async_block_till_done()
    ours = [p for p in hass.data[frontend.DATA_PANELS].values()
            if (p.config or {}).get("_panel_custom", {}).get("name") in ("vwm-standalone-panel", "ha-vacuum-water-monitor")]
    assert len(ours) == 1
    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, "duplicate_panel") is None
    assert registry.async_get_issue(DOMAIN, "panel_path_taken") is None
