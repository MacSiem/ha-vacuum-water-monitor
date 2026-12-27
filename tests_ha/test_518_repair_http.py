"""Exercise repair flows through Home Assistant's actual HTTP endpoint."""
from unittest.mock import AsyncMock

import pytest
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components.ha_vacuum_water_monitor import repairs

DOMAIN = "ha_vacuum_water_monitor"


@pytest.mark.parametrize(
    ("check", "step", "submission", "action", "expected"),
    [
        ("unknown_capacity", "init", {"capacity_ml": 2500}, "async_set_options", ("vacuum.robot", {"capacity_ml": 2500})),
        ("accounting_paused", "confirm", {}, "async_mark_refilled", ("vacuum.robot", "repair")),
        ("possible_duplicate", "init", {"next_step_id": "hide"}, "async_set_link", ("vacuum.robot", "vacuum.native")),
    ],
)
async def test_repair_http_flow(hass, hass_client, monkeypatch, check, step, submission, action, expected):
    assert await async_setup_component(hass, "repairs", {})
    class RepairPlatforms(dict):
        async def async_get_platform(self, domain):
            return self.get(domain)

    hass.data["repairs"]["platforms"] = RepairPlatforms({DOMAIN: repairs})
    monkeypatch.setattr(repairs, "async_reports", AsyncMock(return_value=[
        {"vacuum_entity": "vacuum.robot", "name": "Robot", "checks": []},
        {"vacuum_entity": "vacuum.native", "name": "Native", "checks": []},
    ]))
    apply = AsyncMock()
    monkeypatch.setattr(repairs, action, apply)
    ir.async_create_issue(hass, DOMAIN, check, is_fixable=True, severity=ir.IssueSeverity.WARNING,
                          translation_key=check, data={"check": check, "vacuum_entity": "vacuum.robot", "target": "vacuum.native"})
    client = await hass_client()
    response = await client.post("/api/repairs/issues/fix", json={"handler": DOMAIN, "issue_id": check})
    assert response.status == 200
    form = await response.json()
    assert form["step_id"] == step
    assert form["type"] == ("menu" if check == "possible_duplicate" else "form")
    apply.assert_not_awaited()
    response = await client.post(f"/api/repairs/issues/fix/{form['flow_id']}", json=submission)
    assert response.status == 200
    result = await response.json()
    assert result["type"] == "create_entry"
    apply.assert_awaited_once_with(hass, *expected)
    assert ir.async_get(hass).async_get_issue(DOMAIN, check) is None
