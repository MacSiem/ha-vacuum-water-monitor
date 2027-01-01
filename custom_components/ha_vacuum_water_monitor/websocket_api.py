"""WebSocket API for Vacuum Water Monitor."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import DATA_STORAGE, DATA_TICKER, DOMAIN, EVENT_STATE_CHANGED, signal_vacuum_water_updated
from .storage import THRESHOLD_KEYS, VacuumWaterStorage
from .tick import list_vacuums
from .sensor_calculations import build_vacuum_devices, resolve_linked_programs
from .calibration import build_contribution_draft, select_recorded_cycle

_LOGGER = logging.getLogger(__name__)


def _request_entities(msg: dict[str, Any]) -> set[str]:
    """Find robot references in a public request without trusting a client scope."""
    result: set[str] = set()
    def scan(value):
        if isinstance(value, str):
            if value.startswith("entity:vacuum."):
                result.add(value[7:])
            elif value.startswith("vacuum."):
                result.add(value)
        elif isinstance(value, dict):
            for key, item in value.items():
                scan(key)
                scan(item)
        elif isinstance(value, list):
            for item in value:
                scan(item)
    scan(msg.get("vacuum_entity"))
    scan(msg.get("target"))
    scan(msg.get("patch"))
    patch = msg.get("patch") or {}
    if isinstance(patch, dict) and isinstance(patch.get("refill_config"), dict):
        result.update(key if key.startswith("vacuum.") else "vacuum." + key
                      for key in patch["refill_config"] if isinstance(key, str) and key)
    return result


def _request_source_entities(msg: dict[str, Any]) -> set[str]:
    """Collect actual source bindings for native HA read authorization."""
    import re
    result = set()
    def visit(value, binding=False):
        if isinstance(value, str):
            if binding and re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", value) and not value.startswith("vacuum."):
                result.add(value)
        elif isinstance(value, dict):
            for key, item in value.items():
                key = str(key)
                visit(item, binding or key.endswith(("_sensor", "_entity")) or key in
                      ("signal_overrides", "button_entity", "lid_entity", "signals", "water_used_input"))
        elif isinstance(value, list):
            for item in value:
                visit(item, binding)
    visit(msg.get("patch"))
    visit({key: msg.get(key) for key in ("button_entity", "lid_entity")})
    return result


def _observed_source_locator(hass, observation: dict[str, Any]) -> str | None:
    """Resolve a historical source by immutable registry id, never a reused alias."""
    from homeassistant.helpers import entity_registry as er
    import hashlib
    registry = er.async_get(hass)
    registry_id = observation.get("source_registry_id")
    if isinstance(registry_id, str) and registry_id:
        entry = registry.async_get(registry_id)
        expected = hashlib.sha256(("registry:" + registry_id).encode()).hexdigest()[:16]
        if entry is None or getattr(entry, "id", None) != registry_id or observation.get("source") != expected:
            return None
        return entry.entity_id
    entity = observation.get("source_entity")
    # A previous unregistered locator cannot prove identity after its name is
    # taken by a registered entity. Never transfer historical permissions.
    if not isinstance(entity, str) or registry.async_get(entity) is not None:
        return None
    return entity


def _redact_observed_sources(item: Any, can_read) -> Any:
    """Re-project stored source settings against the current HA principal."""
    if isinstance(item, list):
        return [_redact_observed_sources(child, can_read) for child in item]
    if not isinstance(item, dict):
        return item
    result = {}
    for key, value in item.items():
        if key == "observed_settings" and isinstance(value, dict):
            protected = {}
            for name, observation in value.items():
                entity = can_read(observation) if isinstance(observation, dict) else None
                if not entity:
                    protected[name] = {"value": None, "unit": None, "min": None, "max": None,
                                       "source": None, "source_registry_id": None,
                                       "source_entity": None, "restricted": True}
                else:
                    protected[name] = {**_redact_observed_sources(observation, can_read), "source_entity": entity}
            result[key] = protected
        else:
            result[key] = _redact_observed_sources(value, can_read)
    return result


def _shared_tank(state: dict[str, Any]) -> dict[str, Any]:
    """Live balance only, without a measurement bank or origin details."""
    fields = ("initialized", "used_ml", "accounting_incomplete", "water_empty_active", "last_reset_ts",
              "last_reset_iso", "last_water_volume_ml", "last_status", "external_counter", "external_metadata",
              "clean_tank_advisory", "cycle_assumed_full_after_empty", "last_reset_source", "cycle_full_confirmed")
    result = {key: state[key] for key in fields if key in state}
    result["refill_full_unconfirmed"] = (state.get("refill_full_unconfirmed") is True or
        (state.get("last_reset_source") in {"lid", "dock_cleared", "tank_reinserted"} and state.get("cycle_full_confirmed") is not True))
    rel = state.get("relative_empty_calibration")
    if isinstance(rel, dict) and isinstance(rel.get("target_units"), (int, float)):
        result["relative_empty_calibration"] = {
            "target_units": rel["target_units"],
            "samples": rel.get("samples", 0),
        }
    if isinstance(result.get("external_counter"), dict):
        result["external_counter"] = {k: v for k, v in result["external_counter"].items() if k != "last_session_ml"}
    if isinstance(result.get("external_metadata"), dict):
        result["external_metadata"] = {k: v for k, v in result["external_metadata"].items() if k != "last_session_ml"}
    physical = state.get("accounting_v2")
    if isinstance(physical, dict):
        result["accounting_v2"] = {key: physical[key] for key in ("status", "balances_ml") if key in physical}
    # Everyone who sees an unknown level is told since when and why; only the
    # time and the reason codes, no measurements or source details.
    interruption = state.get("last_accounting_interruption")
    if state.get("accounting_incomplete") and isinstance(interruption, dict):
        reasons = interruption.get("reasons")
        result["last_accounting_interruption"] = {
            "ts": interruption.get("ts") if isinstance(interruption.get("ts"), int) else None,
            "reasons": [r for r in reasons if isinstance(r, str)][:8] if isinstance(reasons, list) else []}
    return result


async def _filtered_result(hass, user_id, value):
    """Do not return another robot's stored state through aggregate endpoints."""
    from copy import deepcopy
    from .feature_access import check_access
    value = deepcopy(value)
    if not isinstance(value, dict):
        return value
    stored = await _storage(hass).async_get_state()
    policy = (stored.get("settings") or {}).get("feature_access", {"schema": 1, "features": {}})
    known = {v.get("entity_id") for v in list_vacuums(hass) if isinstance(v, dict)}
    known.update((stored.get("tank_states") or {}).keys())
    known.update(d.get("vacuum_entity") for key in ("configured_devices", "user_devices")
                 for d in (stored.get("settings", {}).get(key) or []) if isinstance(d, dict))
    links = (stored.get("settings") or {}).get("robot_links") or {}
    if isinstance(links, dict):
        known.update(entity for entity in links if isinstance(entity, str) and entity.startswith("vacuum."))
        known.update(target for target in links.values() if isinstance(target, str) and target.startswith("vacuum."))
    known.discard(None)
    allowed = {entity for entity in known if isinstance(entity, str)
               and await check_access(hass, user_id, "water", "read", (entity,), policy=policy)}
    measurements = {entity for entity in allowed
                    if await check_access(hass, user_id, "measurements", "read", (entity,), policy=policy)}
    settings_allowed = {entity for entity in allowed
                        if await check_access(hass, user_id, "settings", "read", (entity,), policy=policy)}
    user = await hass.auth.async_get_user(user_id) if (user_id and getattr(hass, "auth", None) is not None) else None
    def settings_filter(settings):
        if not isinstance(settings, dict):
            return settings
        settings.pop("feature_access", None)
        if not getattr(user, "is_admin", False):
            settings.pop("community_sharing", None)
        for key in ("configured_devices", "user_devices"):
            if isinstance(settings.get(key), list):
                settings[key] = [x if x.get("vacuum_entity") in settings_allowed else
                                 {field: x[field] for field in ("vacuum_entity", "name") if field in x}
                                 for x in settings[key] if isinstance(x, dict) and x.get("vacuum_entity") in allowed]
        keyed = ("refill_config", "refill_settings", "device_options", "sessions", "measurement_plans",
                 "local_measurements", "split_measurements", "consumption_calibrations", "signal_overrides", "robot_links")
        for key in keyed:
            if not isinstance(settings.get(key), dict):
                continue
            permitted = measurements if key in ("local_measurements", "split_measurements", "consumption_calibrations", "measurement_plans") else settings_allowed
            settings[key] = {k: v for k, v in settings[key].items() if
                (k if str(k).startswith("vacuum.") else "vacuum." + str(k)) in permitted
                and (key != "robot_links" or v == "distinct" or v in allowed)}
        if isinstance(settings.get("custom_calibration"), dict):
            settings["custom_calibration"] = {k: v for k, v in settings["custom_calibration"].items()
                if (str(k).removeprefix("entity:") in measurements if str(k).startswith(("vacuum.", "entity:vacuum."))
                    else bool(allowed) and allowed == measurements and allowed == known)}
        return settings
    if "settings" in value:
        value["settings"] = settings_filter(value["settings"])
    value.pop("entity_origins", None)
    value.pop("identity_unavailable_origins", None)
    if not getattr(user, "is_admin", False):
        value.pop("community_sharing", None)
    if isinstance(value.get("tank_states"), dict):
        value["tank_states"] = {k: v for k, v in value["tank_states"].items() if k in allowed}
    if isinstance(value.get("vacuum_aliases"), dict):
        from homeassistant.helpers import entity_registry as er
        registry = er.async_get(hass)
        value["vacuum_aliases"] = {old: target for old, target in value["vacuum_aliases"].items()
            if target in allowed and (old in allowed or (registry.async_get(old) is None and hass.states.get(old) is None))}
    if isinstance(value.get("tank_states"), dict):
        value["tank_states"] = {entity: (tank if entity in measurements else _shared_tank(tank))
                                for entity, tank in value["tank_states"].items()}
    # Re-check source ACL immediately before returning the per-user view: it
    # may have changed after the handler built the external projection.
    if isinstance(value.get("tank_states"), dict) and any(
            isinstance(t, dict) and (isinstance(t.get("external_counter"), dict) or isinstance(t.get("external_metadata"), dict)) for t in value["tank_states"].values()):
        from .external_counter import source_entities
        from .feature_access import check_native_read
        devices = build_vacuum_devices(stored.get("settings") or {}, stored.get("tank_states") or {}, list_vacuums(hass))
        for device in devices:
            sources = source_entities(device)
            tank = value["tank_states"].get(device.get("vacuum_entity"))
            if sources and isinstance(tank, dict) and not await check_native_read(hass, user_id, sources):
                if isinstance(tank.get("external_counter"), dict):
                    tank.update(used_ml=None, initialized=False, last_reset_iso=None)
                    tank["external_counter"] = {"used_ml": None, "remaining_ml": None, "remaining_sensor": True,
                                                "last_session_ml": None, "last_reset": None}
                if isinstance(tank.get("external_metadata"), dict):
                    tank["external_metadata"] = {"last_session_ml": None, "last_reset": None}
    if isinstance(value.get("state"), dict):
        owner = value.get("vacuum_entity")
        if owner not in allowed:
            value.pop("state")
        elif owner not in measurements:
            value["state"] = _shared_tank(value["state"])
    if not await check_access(hass, user_id, "settings", "read", policy=policy) and isinstance(value.get("settings"), dict):
        safe = {"configured_devices", "user_devices", "robot_links", "warning_threshold", "critical_threshold"}
        if await check_access(hass, user_id, "measurements", "read", policy=policy):
            safe.update({"local_measurements", "split_measurements", "consumption_calibrations", "measurement_plans", "custom_calibration",
                         "calibration_sharing", "sharing_intro_choice"})
        value["settings"] = {key: value["settings"][key] for key in safe if key in value["settings"]}
    for key in ("vacuums", "robots"):
        if isinstance(value.get(key), list):
            value[key] = [v for v in value[key] if isinstance(v, dict)
                          and (v.get("entity_id") or v.get("vacuum_entity")) in allowed]
    from .external_counter import source_entities
    from .feature_access import check_native_read
    configured = (build_vacuum_devices(stored.get("settings") or {}, stored.get("tank_states") or {}, list_vacuums(hass))
                  if value.get("robots") else [])
    external_sources = {d.get("vacuum_entity"): source_entities(d) for d in configured
                        if any(d.get(k) for k in ("water_used_input", "water_used_sensor", "water_sensor"))}
    for report in value.get("robots") or []:
        sources = external_sources.get(report.get("vacuum_entity"))
        if sources and not await check_native_read(hass, user_id, sources):
            report.update(remaining_percent=None, initialized=False, supply=None, checks=[], status="unknown")
        if report.get("vacuum_entity") not in measurements:
            for key in ("last_tank", "recent_errors_percent", "typical_error_percent", "calibration_factor", "calibration_samples"):
                report.pop(key, None)
            if isinstance(report.get("supply"), dict):
                for key in ("water_per_cleaning_ml", "water_per_day_ml", "basis_runs"):
                    report["supply"].pop(key, None)
        if report.get("vacuum_entity") not in settings_allowed:
            for key in ("capacity_source", "model_capacity_ml", "profile_key", "integration", "dirty_tank_setup"):
                report.pop(key, None)
    if isinstance(value.get("registry_identity_conflicts"), list):
        value["registry_identity_conflicts"] = [{k: v for k, v in item.items() if k != "entity_origin"}
            for item in value["registry_identity_conflicts"]
            if isinstance(item, dict) and item.get("entity_id") in allowed]
    if isinstance(value.get("ambiguous_vacuum_ids"), list):
        # A retired id can remain ambiguous after the other robot moves away.
        # The original owner still needs the warning even though that id is
        # no longer a currently discoverable vacuum.
        from . import _vacuum_registry_identities
        current_identities = _vacuum_registry_identities(hass)
        ambiguous_origins = ((_storage(hass)._data or {}).get("ambiguous_vacuum_identities") or {})
        principal = await hass.auth.async_get_user(user_id)
        value["ambiguous_vacuum_ids"] = [entity for entity in value["ambiguous_vacuum_ids"]
            if entity in allowed or (principal is not None and principal.is_admin)
            or (ambiguous_origins.get(entity) is not None and any(
                identity == ambiguous_origins[entity] and current in allowed
                for current, identity in current_identities.items()))]
    if isinstance(value.get("balance_links"), dict):
        value["balance_links"] = {k: v for k, v in value["balance_links"].items()
                                   if k in allowed and (v == "distinct" or v in allowed)}
    # A robot permission does not imply permission to read its source sensors.
    # Preserve the robot while suppressing unauthorized source entity IDs.
    import re
    from homeassistant.auth.permissions.const import POLICY_READ
    user = await hass.auth.async_get_user(user_id)
    def scrub_sources(item, binding=False):
        if isinstance(item, str) and binding and re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", item) and not item.startswith("vacuum."):
            return item if user is not None and user.permissions.check_entity(item, POLICY_READ) else None
        if isinstance(item, dict):
            return {key: scrub_sources(child, binding or str(key).endswith(("_sensor", "_entity")) or str(key) in
                    ("signal_overrides", "button_entity", "lid_entity", "signals", "water_used_input")) for key, child in item.items()}
        if isinstance(item, list):
            return [scrub_sources(child, binding) for child in item]
        return item
    def permitted_locator(observation):
        entity = _observed_source_locator(hass, observation)
        return entity if entity and user is not None and user.permissions.check_entity(entity, POLICY_READ) else None
    value = _redact_observed_sources(value, permitted_locator)
    return scrub_sources(value)


def _response_entity_ids(result: Any) -> set[str]:
    if not isinstance(result, dict):
        return set()
    found = set((result.get("tank_states") or {}).keys())
    for key in ("vacuums", "robots"):
        found.update(item.get("entity_id") or item.get("vacuum_entity")
                     for item in (result.get(key) or []) if isinstance(item, dict))
    settings = result.get("settings") or {}
    if isinstance(settings, dict):
        for key in ("configured_devices", "user_devices"):
            found.update(item.get("vacuum_entity") for item in (settings.get(key) or []) if isinstance(item, dict))
        for key in ("refill_config", "refill_settings", "device_options", "sessions", "measurement_plans",
                    "local_measurements", "split_measurements", "consumption_calibrations", "signal_overrides", "robot_links", "custom_calibration"):
            mapping = settings.get(key)
            if not isinstance(mapping, dict):
                continue
            for entity in mapping:
                if not isinstance(entity, str):
                    continue
                entity = entity.removeprefix("entity:")
                if key == "refill_config" and not entity.startswith("vacuum."):
                    entity = "vacuum." + entity
                if entity.startswith("vacuum."):
                    found.add(entity)
    if isinstance(result.get("vacuum_aliases"), dict):
        found.update(result["vacuum_aliases"].values())
    if isinstance(result.get("state"), dict):
        found.add(result.get("vacuum_entity"))
    return {entity for entity in found if isinstance(entity, str) and entity.startswith("vacuum.")}


def _hide_phone_names(result: Any) -> Any:
    """notify.mobile_app_* names are phone names: only administrators see them (5.18.0).

    Everyone else learns how many phones are chosen, never which ones.
    """
    if not isinstance(result, dict):
        return result
    result = dict(result)
    settings = result.get("settings")
    if isinstance(settings, dict) and isinstance(settings.get("notifications"), dict):
        result["settings"] = {**settings, "notifications": _without_phones(settings["notifications"])}
    if isinstance(result.get("notifications"), dict):
        result["notifications"] = _without_phones(result["notifications"])
    if isinstance(result.get("delivered"), list):
        phones = [item for item in result["delivered"] if str(item).startswith("notify.")]
        result["delivered"] = [item for item in result["delivered"] if item not in phones]
        result["phones_delivered"] = len(phones)
    return result


def _without_phones(notifications: dict[str, Any]) -> dict[str, Any]:
    chosen = notifications.get("notify_services")
    return {**{key: value for key, value in notifications.items() if key != "notify_services"},
            "phone_count": len(chosen) if isinstance(chosen, list) else 0}


def _keep_phones(hass: HomeAssistant, connection: Any, notifications: Any) -> Any:
    """Someone who cannot see the chosen phones cannot change them either."""
    if connection.user.is_admin or not isinstance(notifications, dict):
        return notifications
    stored = ((_storage(hass)._data or {}).get("settings") or {}).get("notifications") or {}
    chosen = stored.get("notify_services") if isinstance(stored, dict) else None
    clean = {key: value for key, value in notifications.items() if key != "phone_count"}
    return {**clean, "notify_services": list(chosen) if isinstance(chosen, list) else []}


def _authorize(feature: str, operation: str):
    """Recheck the real caller before read, before Store IO, and before reply."""
    from functools import wraps
    def decorate(handler):
        @wraps(handler)
        async def wrapped(hass, connection, msg):
            from .feature_access import check_access, check_native_read, reset_write_guard, set_write_guard
            user_id = getattr(getattr(connection, "user", None), "id", None)
            if user_id is None:
                connection.send_error(msg["id"], "unauthorized", "Access denied")
                return
            entities = _request_entities(msg)
            initial_settings = (await _storage(hass).async_get_state()).get("settings") or {}
            initial_policy = initial_settings.get("feature_access")
            if msg.get("type") == f"{DOMAIN}/refresh_bindings":
                # A scoped administrator-authorized user may retry an internal
                # refresh when at least one of their robots remains actionable.
                for device in list_vacuums(hass):
                    entity = device.get("entity_id")
                    if entity and await check_access(hass, user_id, "settings", "execute", (entity,)):
                        entities.add(entity)
                        break
            features = {feature}
            if msg.get("type") == f"{DOMAIN}/set_settings":
                patch = msg.get("patch") or {}
                measurement_keys = {"custom_calibration", "local_measurements", "split_measurements", "consumption_calibrations",
                                    "measurement_plans", "calibration_sharing", "sharing_intro_choice"}
                if set(patch) & measurement_keys:
                    features.add("measurements")
                    if not set(patch) - measurement_keys:
                        features.discard("settings")
            source_entities = _request_source_entities(msg)
            if not await check_native_read(hass, user_id, source_entities):
                connection.send_error(msg["id"], "unauthorized", "Access denied")
                return
            if msg.get("vacuum_entity"):
                from .robots import resolve_balance_owner
                entities.add(resolve_balance_owner(hass, await _storage(hass).async_get_state(), msg["vacuum_entity"]))
            if not all([await check_access(hass, user_id, item, operation, entities) for item in features]):
                connection.send_error(msg["id"], "unauthorized", "Access denied")
                return
            if msg.get("type") == f"{DOMAIN}/set_settings":
                user = await hass.auth.async_get_user(user_id)
                stored = await _storage(hass).async_get_state()
                policy = (stored.get("settings") or {}).get("feature_access") or {}
                if user is not None and not user.is_admin:
                    patch = msg.get("patch") or {}
                    scoped = {"configured_devices", "user_devices", "robot_links", "refill_config",
                              "refill_settings", "device_options", "sessions", "signal_overrides", "custom_calibration"}
                    calibration = patch.get("custom_calibration") or {}
                    for item in features:
                        rule = policy.get("features", {}).get(item, {}).get("execute", {})
                        if "entity_ids" in rule and (not msg.get("partial", False) or not entities or set(patch) - scoped or not isinstance(calibration, dict)
                                or any(not str(key).startswith(("vacuum.", "entity:vacuum.")) for key in calibration)):
                            connection.send_error(msg["id"], "unauthorized", "An entity-scoped rule cannot change global settings")
                            return
            class Buffered:
                def __init__(self, original):
                    self.original, self.response = original, None
                def __getattr__(self, name):
                    return getattr(self.original, name)
                def send_result(self, identity, result=None):
                    self.response = ("result", identity, result)
                def send_error(self, identity, code, message):
                    self.response = ("error", identity, code, message)
            buffered = Buffered(connection)
            route_sources = ((msg["vacuum_entity"],) if msg.get("type") in
                             (f"{DOMAIN}/reset_tank", f"{DOMAIN}/mark_empty", f"{DOMAIN}/undo_action",
                              f"{DOMAIN}/not_a_refill", f"{DOMAIN}/mark_dirty_emptied")
                             and msg.get("vacuum_entity") else ())
            token = set_write_guard(user_id, tuple(features), entities, read_entities=source_entities,
                                    route_sources=route_sources, fence_policy=True,
                                    policy_snapshot=initial_policy) if operation == "execute" else None
            try:
                await handler(hass, buffered, msg)
            finally:
                if token is not None:
                    reset_write_guard(token)
            if buffered.response is None:
                return
            if buffered.response[0] == "error":
                connection.send_error(*buffered.response[1:])
                return
            result = await _filtered_result(hass, user_id, buffered.response[2])
            latest = (await _storage(hass).async_get_state()).get("settings") or {}
            if latest.get("feature_access") != initial_policy:
                connection.send_error(msg["id"], "unauthorized", "Access changed; retry")
                return
            if (not all([await check_access(hass, user_id, item, operation, entities) for item in features])
                    or not await check_native_read(hass, user_id, source_entities)):
                connection.send_error(msg["id"], "unauthorized", "Access denied")
                return
            # One fresh principal and the current policy, then no intervening
            # await before sending the aggregate result. HA access can change
            # independently of the VWM policy during the earlier awaits.
            from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
            from .feature_access import default_feature_access, feature_access_allowed, policy_for_registry
            user = await hass.auth.async_get_user(user_id)
            raw_settings = (_storage(hass)._data or {}).get("settings") or {}
            current_policy = raw_settings.get("feature_access")
            if user is None or not user.is_active or current_policy != initial_policy:
                connection.send_error(msg["id"], "unauthorized", "Access changed; retry")
                return
            policy = current_policy if current_policy is not None else default_feature_access()
            try:
                policy = policy_for_registry(hass, policy)
                required = POLICY_CONTROL if operation == "execute" else POLICY_READ
                if any(not feature_access_allowed(policy, item, operation, user_id=user.id,
                           is_active=user.is_active, is_admin=user.is_admin, entity_id=entity)
                       or not user.permissions.check_entity(entity, required)
                       for item in features for entity in entities):
                    connection.send_error(msg["id"], "unauthorized", "Access changed; retry")
                    return
                response_sources = _request_source_entities({"patch": result})
                if any(not user.permissions.check_entity(entity, POLICY_READ) for entity in source_entities | response_sources):
                    connection.send_error(msg["id"], "unauthorized", "Access changed; retry")
                    return
                if any(not feature_access_allowed(policy, "water", "read", user_id=user.id,
                           is_active=user.is_active, is_admin=user.is_admin, entity_id=entity)
                       or not user.permissions.check_entity(entity, POLICY_READ)
                       for entity in _response_entity_ids(result)):
                    connection.send_error(msg["id"], "unauthorized", "Access changed; retry")
                    return
            except (ValueError, AttributeError, TypeError):
                connection.send_error(msg["id"], "unauthorized", "Access denied")
                return
            # Re-project private fields against the final principal, not the
            # earlier async filtering decisions. No await may follow this.
            def can_read(feature, entity):
                return (isinstance(entity, str)
                        and feature_access_allowed(policy, feature, "read", user_id=user.id,
                            is_active=user.is_active, is_admin=user.is_admin, entity_id=entity)
                        and user.permissions.check_entity(entity, POLICY_READ))
            if isinstance(result, dict):
                # Native source rights may change after async filtering. Fence
                # external values against the final principal without awaiting.
                tanks_for_acl = result.get("tank_states") or {}
                if result.get("robots") or any(isinstance(t, dict) and (isinstance(t.get("external_counter"), dict) or isinstance(t.get("external_metadata"), dict)) for t in tanks_for_acl.values()):
                    from .external_counter import source_entities
                    stored_now = _storage(hass)._data or {}
                    devices_now = build_vacuum_devices(stored_now.get("settings") or {}, stored_now.get("tank_states") or {}, list_vacuums(hass))
                    from .dirty_tank import signal_entities
                    for device in devices_now:
                        hidden = any(not user.permissions.check_entity(e, POLICY_READ) for e in signal_entities(device))
                        for report in (result.get("robots") or []) if hidden else []:
                            if report.get("vacuum_entity") == device.get("vacuum_entity"):
                                report["dirty_tank"] = None
                        sources = source_entities(device)
                        if not sources or all(user.permissions.check_entity(e, POLICY_READ) for e in sources):
                            continue
                        entity = device.get("vacuum_entity")
                        tank = tanks_for_acl.get(entity)
                        if isinstance(tank, dict) and isinstance(tank.get("external_counter"), dict):
                            tank.update(used_ml=None, initialized=False, last_reset_iso=None)
                            tank["external_counter"] = {"used_ml": None, "remaining_ml": None, "remaining_sensor": True,
                                                        "last_session_ml": None, "last_reset": None}
                        if isinstance(tank, dict) and isinstance(tank.get("external_metadata"), dict):
                            tank["external_metadata"] = {"last_session_ml": None, "last_reset": None}
                        if any(device.get(k) for k in ("water_used_input", "water_used_sensor", "water_sensor")):
                            for report in result.get("robots") or []:
                                if report.get("vacuum_entity") == entity:
                                    report.update(remaining_percent=None, initialized=False, supply=None, checks=[], status="unknown")
                if isinstance(result.get("ambiguous_vacuum_ids"), list) and not user.is_admin:
                    from . import _vacuum_registry_identities
                    identities = _vacuum_registry_identities(hass)
                    originals = ((_storage(hass)._data or {}).get("ambiguous_vacuum_identities") or {})
                    result["ambiguous_vacuum_ids"] = [entity for entity in result["ambiguous_vacuum_ids"]
                        if can_read("water", entity) or (originals.get(entity) is not None and any(
                            identity == originals[entity] and can_read("water", current)
                            for current, identity in identities.items()))]
                for key in ("vacuums", "robots"):
                    for item in result.get(key) or []:
                        if not isinstance(item, dict):
                            continue
                        for ref in ("balance_owner", "possible_duplicate_of"):
                            if item.get(ref) and not can_read("water", item[ref]):
                                item.pop(ref, None)
                        if isinstance(item.get("duplicate_entities"), list):
                            item["duplicate_entities"] = [ref for ref in item["duplicate_entities"] if can_read("water", ref)]
                        entity = item.get("vacuum_entity") or item.get("entity_id")
                        if key == "robots" and not can_read("measurements", entity):
                            for field in ("last_tank", "recent_errors_percent", "typical_error_percent", "calibration_factor", "calibration_samples"):
                                item.pop(field, None)
                            if isinstance(item.get("supply"), dict):
                                for field in ("water_per_cleaning_ml", "water_per_day_ml", "basis_runs"):
                                    item["supply"].pop(field, None)
                        if key == "robots" and not can_read("settings", entity):
                            for field in ("capacity_source", "model_capacity_ml", "profile_key", "integration", "dirty_tank_setup"):
                                item.pop(field, None)
                tanks = result.get("tank_states")
                if isinstance(tanks, dict):
                    result["tank_states"] = {entity: tank if can_read("measurements", entity) else _shared_tank(tank)
                                             for entity, tank in tanks.items()}
                owner = result.get("vacuum_entity") or msg.get("vacuum_entity")
                if msg.get("type") == f"{DOMAIN}/save_measurement" and not can_read("measurements", owner):
                    result.pop("calibration", None)
                    result.pop("split_calibration", None)
                    result.pop("sample_count", None)
                if isinstance(result.get("state"), dict) and not can_read("measurements", owner):
                    result["state"] = _shared_tank(result["state"])
                settings_result = result.get("settings")
                if isinstance(settings_result, dict):
                    if not feature_access_allowed(policy, "settings", "read", user_id=user.id,
                            is_active=user.is_active, is_admin=user.is_admin):
                        safe = {"configured_devices", "user_devices", "robot_links", "warning_threshold", "critical_threshold"}
                        if feature_access_allowed(policy, "measurements", "read", user_id=user.id,
                                is_active=user.is_active, is_admin=user.is_admin):
                            safe.update({"local_measurements", "split_measurements", "consumption_calibrations", "measurement_plans",
                                         "custom_calibration", "calibration_sharing", "sharing_intro_choice"})
                        result["settings"] = settings_result = {k: v for k, v in settings_result.items() if k in safe}
                    all_robots = {item.get("entity_id") for item in list_vacuums(hass) if isinstance(item, dict) and item.get("entity_id")}
                    all_robots.update(((_storage(hass)._data or {}).get("tank_states") or {}).keys())
                    can_read_default = bool(all_robots) and all(can_read("measurements", entity) for entity in all_robots)
                    for key in ("local_measurements", "split_measurements", "consumption_calibrations", "measurement_plans", "custom_calibration"):
                        mapping = settings_result.get(key)
                        if isinstance(mapping, dict):
                            settings_result[key] = {entity: data for entity, data in mapping.items()
                                if isinstance(entity, str) and (can_read("measurements", entity.removeprefix("entity:"))
                                    or (key == "custom_calibration" and entity == "default" and (user.is_admin or can_read_default)))}
                    for key in ("configured_devices", "user_devices"):
                        if isinstance(settings_result.get(key), list):
                            settings_result[key] = [item if can_read("settings", item.get("vacuum_entity")) else
                                {k: item[k] for k in ("vacuum_entity", "name") if k in item}
                                for item in settings_result[key] if isinstance(item, dict)]
                    for key in ("refill_config", "refill_settings", "device_options", "sessions", "signal_overrides", "robot_links"):
                        mapping = settings_result.get(key)
                        if isinstance(mapping, dict):
                            settings_result[key] = {entity: data for entity, data in mapping.items()
                                if can_read("settings", entity if str(entity).startswith("vacuum.") else "vacuum." + str(entity))}
            def permitted_locator(observation):
                entity = _observed_source_locator(hass, observation)
                return entity if entity and user.permissions.check_entity(entity, POLICY_READ) else None
            result = _redact_observed_sources(result, permitted_locator)
            connection.send_result(buffered.response[1], result if user.is_admin else _hide_phone_names(result))
        wrapped._vwm_access = (feature, operation)
        return wrapped
    return decorate


def _storage(hass: HomeAssistant) -> VacuumWaterStorage:
    storage = hass.data.get(DOMAIN, {}).get(DATA_STORAGE)
    if storage is None:  # unloaded while a request was running
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="not_loaded")
    return storage


def _entry_id(hass: HomeAssistant) -> str:
    entries = hass.config_entries.async_entries(DOMAIN)
    if entries:
        return entries[0].entry_id
    return DOMAIN


async def _refresh_bindings(hass: HomeAssistant) -> bool:
    """Adopt persisted signal/identity changes before acknowledging the write."""
    ticker = hass.data.get(DOMAIN, {}).get(DATA_TICKER)
    if ticker is None:
        return False
    from .feature_access import suspend_write_guard, reset_write_guard
    token = suspend_write_guard()
    try:
        return bool(await ticker.run(None))
    except Exception:  # The settings have already been saved.
        _LOGGER.exception("Settings saved, but signal bindings could not be refreshed")
        return False
    finally:
        reset_write_guard(token)


def _notify_store_updated(hass: HomeAssistant, payload: dict[str, Any]) -> None:
    async_dispatcher_send(
        hass, signal_vacuum_water_updated(_entry_id(hass)), payload
    )
    # HA custom events are broadcast outside our per-user authorization.
    # Publish only change markers; authorized clients fetch their own view.
    event = {}
    if "settings" in payload:
        event["settings_changed"] = True
    if "tank_states" in payload:
        event["state_changed"] = True
    if payload.get("registry_rename") or payload.get("registry_changed"):
        event["registry_changed"] = True
    if payload.get("feature_access_changed"):
        event["feature_access_changed"] = True
    hass.bus.async_fire(EVENT_STATE_CHANGED, event)
    from .robots import async_schedule_issue_sync

    async_schedule_issue_sync(hass)


# Household commands are available to every authenticated HA user. Threshold
# changes mirror the administrator permission of the integration's HA options.
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@websocket_api.async_response
async def _ws_subscribe(hass, connection, msg):
    """Stream sanitized changes only while the current caller may read them."""
    from .feature_access import check_access
    user_id = getattr(getattr(connection, "user", None), "id", None)
    if user_id is None or not await check_access(hass, user_id, "water", "read"):
        connection.send_error(msg["id"], "unauthorized", "Access denied")
        return
    active = True
    tasks = set()
    async def deliver(data):
        nonlocal active
        if not active or DATA_STORAGE not in hass.data.get(DOMAIN, {}):
            return
        before = ((await _storage(hass).async_get_state()).get("settings") or {}).get("feature_access")
        if not await check_access(hass, user_id, "water", "read"):
            connection.send_event(msg["id"], {"access_revoked": True})
            unsubscribe()
            return
        filtered = {key: True for key in ("state_changed", "settings_changed", "registry_changed", "feature_access_changed")
                    if data.get(key) is True}
        # The public state may include retained tanks whose vacuum is not
        # currently discovered. Include those same authorized identities in
        # the event; otherwise an ordinary settings update looks like a revoke.
        stored = await _storage(hass).async_get_state()
        visible = await _filtered_result(hass, user_id, {
            "vacuums": list_vacuums(hass),
            "tank_states": {entity: {} for entity in (stored.get("tank_states") or {})},
        })
        user = await hass.auth.async_get_user(user_id)
        after = ((_storage(hass)._data or {}).get("settings") or {}).get("feature_access")
        if not active or before != after:
            # The policy's own event will deliver a fresh marker or revocation.
            return
        from homeassistant.auth.permissions.const import POLICY_READ
        from .feature_access import default_feature_access, feature_access_allowed, policy_for_registry
        policy = after if after is not None else default_feature_access()
        try:
            policy = policy_for_registry(hass, policy)
            if user is None or not user.is_active or not feature_access_allowed(
                    policy, "water", "read", user_id=user.id, is_active=user.is_active, is_admin=user.is_admin):
                connection.send_event(msg["id"], {"access_revoked": True})
                unsubscribe()
                return
            identities = {item["entity_id"] for item in visible.get("vacuums", [])}
            identities.update(visible.get("tank_states", {}).keys())
            filtered["authorized_vacuums"] = sorted(entity for entity in identities
                if feature_access_allowed(policy, "water", "read", user_id=user.id, is_active=user.is_active,
                                          is_admin=user.is_admin, entity_id=entity)
                and user.permissions.check_entity(entity, POLICY_READ))
        except (ValueError, AttributeError, TypeError):
            connection.send_event(msg["id"], {"access_revoked": True})
            unsubscribe()
            return
        connection.send_event(msg["id"], {"data": filtered})
    @callback
    def forward(event):
        task = hass.async_create_task(deliver(dict(event.data)))
        tasks.add(task)
        task.add_done_callback(tasks.discard)
    stop = hass.bus.async_listen(EVENT_STATE_CHANGED, forward)
    def unsubscribe():
        nonlocal active
        if active:
            active = False
            stop()
    connection.subscriptions[msg["id"]] = unsubscribe
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get_feature_access"})
@websocket_api.async_response
async def _ws_get_feature_access(hass, connection, msg):
    from .feature_access import default_feature_access, effective_feature_capabilities, check_access
    user_id = connection.user.id
    user = await hass.auth.async_get_user(user_id)
    if user is None or not user.is_active:
        connection.send_error(msg["id"], "unauthorized", "Access denied")
        return
    settings = await _storage(hass).async_get_settings()
    policy = settings["feature_access"] if "feature_access" in settings else default_feature_access()
    try:
        resources = {}
        for device in list_vacuums(hass):
            entity = device.get("entity_id")
            if not isinstance(entity, str) or not await check_access(hass, user_id, "water", "visible", (entity,), policy=policy):
                continue
            resources[entity] = {feature: {operation: await check_access(hass, user_id, feature, operation, (entity,), policy=policy)
                                           for operation in ("visible", "read", "execute")}
                                 for feature in ("water", "settings", "measurements")}
        current = await _storage(hass).async_get_settings()
        if current.get("feature_access", default_feature_access()) != policy:
            connection.send_error(msg["id"], "feature_access_changed", "Access settings changed; retry")
            return
        user = await hass.auth.async_get_user(user_id)
        if user is None or not user.is_active:
            connection.send_error(msg["id"], "unauthorized", "Access denied")
            return
        latest_policy = ((_storage(hass)._data or {}).get("settings") or {}).get("feature_access", default_feature_access())
        if latest_policy != policy:
            connection.send_error(msg["id"], "feature_access_changed", "Access settings changed; retry")
            return
        from .feature_access import policy_for_registry
        effective_policy = policy_for_registry(hass, policy)
        caps = effective_feature_capabilities(effective_policy, user_id=user.id, is_active=user.is_active, is_admin=user.is_admin)
        # Native ACL can change while resource capabilities are being collected.
        # Recompute synchronously with the fresh principal before sending.
        from homeassistant.auth.permissions.const import POLICY_READ, POLICY_CONTROL
        from .feature_access import feature_access_allowed
        resources = {entity: {feature: {operation:
            feature_access_allowed(effective_policy, feature, operation, user_id=user.id, is_active=user.is_active,
                                   is_admin=user.is_admin, entity_id=entity)
            and user.permissions.check_entity(entity, POLICY_CONTROL if operation == "execute" else POLICY_READ)
            for operation in ("visible", "read", "execute")}
            for feature in ("water", "settings", "measurements")}
            for entity in resources
            if feature_access_allowed(effective_policy, "water", "visible", user_id=user.id, is_active=user.is_active,
                                      is_admin=user.is_admin, entity_id=entity)
            and user.permissions.check_entity(entity, POLICY_READ)}
    except (ValueError, AttributeError, TypeError):
        connection.send_error(msg["id"], "invalid_feature_access", "Access settings are invalid")
        return
    connection.send_result(msg["id"], {"capabilities": caps, "resources": resources,
                                       **({"policy": policy} if user.is_admin else {})})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/set_feature_access", vol.Required("policy"): dict})
@websocket_api.async_response
async def _ws_set_feature_access(hass, connection, msg):
    from .feature_access import validate_feature_access, set_write_guard, reset_write_guard
    user = await hass.auth.async_get_user(connection.user.id)
    if user is None or not user.is_active or not user.is_admin:
        connection.send_error(msg["id"], "unauthorized", "Administrator required")
        return
    try:
        policy = validate_feature_access(msg["policy"])
        from . import _vacuum_registry_identities
        current = _vacuum_registry_identities(hass)
        previous = (await _storage(hass).async_get_settings()).get("feature_access") or {"features": {}}
        for feature, operations in policy["features"].items():
            for operation, rule in operations.items():
                if "entity_ids" not in rule:
                    continue
                prior = previous.get("features", {}).get(feature, {}).get(operation, {})
                old_bindings = prior.get("entity_identities", {})
                bindings = {}
                for entity in rule["entity_ids"]:
                    identity = old_bindings.get(entity) or current.get(entity)
                    if identity is None:
                        raise ValueError("Missing registry identity")
                    bindings[entity] = identity
                rule["entity_identities"] = bindings
    except ValueError:
        connection.send_error(msg["id"], "invalid_feature_access", "Access settings are invalid")
        return
    token = set_write_guard(user.id, "settings", (), admin=True)
    try:
        settings = await _storage(hass).async_set_settings({"feature_access": policy})
    finally:
        reset_write_guard(token)
    _notify_store_updated(hass, {"settings": settings, "feature_access_changed": True})
    user = await hass.auth.async_get_user(connection.user.id)
    if user is None or not user.is_active or not user.is_admin:
        connection.send_error(msg["id"], "unauthorized", "Administrator required")
        return
    connection.send_result(msg["id"], {"policy": policy})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/list_vacuums"})
@websocket_api.async_response
@_authorize("water", "read")
async def _ws_list_vacuums(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return enriched HA vacuum descriptors."""
    stored = await _storage(hass).async_get_state()
    connection.send_result(msg["id"], _vacuum_list(hass, stored))


def _vacuum_list(hass: HomeAssistant, stored: dict[str, Any]) -> dict[str, Any]:
    """Describe the actual balance owner, using the same grouping as accounting."""
    settings = stored.get("settings") or {}
    discovered = list_vacuums(hass)
    devices = build_vacuum_devices(settings, stored.get("tank_states"), discovered)
    owners = {entity: device["vacuum_entity"] for device in devices
              for entity in [device["vacuum_entity"], *device.get("duplicate_entities", [])]}
    vacuums = resolve_linked_programs(discovered, settings)
    for vacuum in vacuums:
        vacuum["balance_owner"] = owners.get(vacuum["entity_id"], vacuum["entity_id"])
    return {"vacuums": vacuums, "balance_links": settings.get("robot_links") or {}}


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/profile_catalog",
    vol.Optional("keys"): vol.All([str], vol.Length(max=50)),
})
@websocket_api.async_response
@_authorize("water", "read")
async def _ws_profile_catalog(hass, connection, msg):
    """Model catalog for the card: named models when it loads, all on request."""
    from .profile_catalog import client_catalog
    keys = msg.get("keys")
    result = await hass.async_add_executor_job(client_catalog, keys)
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/get_state"})
@websocket_api.async_response
@_authorize("water", "read")
async def _ws_get_state(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Return settings and a read-only, permission-scoped external counter view."""
    from copy import deepcopy
    from .external_counter import apply_external_view, project_auxiliary, project_external_counter, source_entities
    from .feature_access import check_native_read
    stored = deepcopy(await _storage(hass).async_get_state())
    devices = build_vacuum_devices(stored.get("settings") or {}, stored.get("tank_states") or {}, list_vacuums(hass))
    for device in devices:
        sources = source_entities(device)
        if not sources:
            continue
        entity = device["vacuum_entity"]
        allowed = await check_native_read(hass, connection.user.id, sources)
        external_mode = any(device.get(k) for k in ("water_used_input", "water_used_sensor", "water_sensor"))
        tank = stored.setdefault("tank_states", {}).setdefault(entity, {})
        if external_mode:
            projection = project_external_counter(hass, device, stored.get("settings") or {}) if allowed else {
                "used_ml": None, "remaining_ml": None, "remaining_sensor": True,
                "last_session_ml": None, "last_reset": None}
            apply_external_view(tank, projection)
        else:
            tank["external_metadata"] = project_auxiliary(hass, device) if allowed else {"last_session_ml": None, "last_reset": None}
    connection.send_result(msg["id"], stored)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_settings",
        vol.Required("patch"): dict,
        vol.Optional("partial", default=False): bool,
        vol.Optional("expected"): dict,
        vol.Optional("import_missing", default=False): bool,
    }
)
@websocket_api.async_response
@_authorize("settings", "execute")
async def _ws_set_settings(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Patch persisted settings and keep the HA threshold options in sync."""
    if "feature_access" in msg["patch"]:
        connection.send_error(msg["id"], "unauthorized", "Use administrator access settings")
        return
    if "notifications" in msg["patch"] or "notifications" in (msg.get("expected") or {}):
        # They have their own command: it validates them and keeps phone names private.
        connection.send_error(msg["id"], "invalid_payload", "Use set_notification_settings")
        return
    threshold_patch = any(key in msg["patch"] for key in THRESHOLD_KEYS)
    entry = None
    if threshold_patch:
        if not connection.user.is_admin:
            connection.send_error(msg["id"], "unauthorized", "Administrator required to change thresholds")
            return
        entries = hass.config_entries.async_entries(DOMAIN)
        if not entries:
            connection.send_error(msg["id"], "invalid_payload", "Integration config entry is unavailable")
            return
        entry = entries[0]
    try:
        before = (await _storage(hass).async_get_state()).get("settings") if msg.get("import_missing") else None
        if msg.get("import_missing"):
            # One-time YAML import: only robots without saved settings; never overwrites.
            settings = await _storage(hass).async_set_settings(msg["patch"], import_missing=True)
        elif "expected" in msg:
            settings = await _storage(hass).async_set_settings(msg["patch"], partial=msg.get("partial", False), expected=msg["expected"])
        elif msg.get("partial"):
            settings = await _storage(hass).async_set_settings(msg["patch"], partial=True)
        else:
            settings = await _storage(hass).async_set_settings(msg["patch"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    if entry is not None:
        options = {**entry.options, **{key: settings[key] for key in THRESHOLD_KEYS}}
        if options != entry.options:
            hass.config_entries.async_update_entry(entry, options=options)
    bindings_refreshed = None
    if msg.get("import_missing") and settings == before:
        connection.send_result(msg["id"], {"settings": settings, "bindings_refreshed": None, "imported": False})
        return
    if any(key in msg["patch"] for key in ("configured_devices", "user_devices", "robot_links",
                                           "signal_overrides", "custom_calibration", "refill_config", "device_options")):
        bindings_refreshed = await _refresh_bindings(hass)
    _notify_store_updated(hass, {"settings": settings})
    connection.send_result(msg["id"], {"settings": settings, "bindings_refreshed": bindings_refreshed})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/refresh_bindings"})
@websocket_api.async_response
@_authorize("settings", "execute")
async def _ws_refresh_bindings(hass, connection, msg):
    """Retry refresh only; never repeat a previously saved action."""
    refreshed = await _refresh_bindings(hass)
    stored = await _storage(hass).async_get_state()
    connection.send_result(msg["id"], {"bindings_refreshed": refreshed, "settings": stored.get("settings") or {},
                                       **_vacuum_list(hass, stored)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/remove_user_device",
        vol.Required("vacuum_entity"): str,
    }
)
@websocket_api.async_response
@_authorize("settings", "execute")
async def _ws_remove_user_device(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Explicitly remove one manually-added device.

    Uses async_replace_settings_key so removing the last device (an empty
    list) is honored — the generic set_settings guard refuses empty-list
    patches to protect against accidental frontend init writes, but an
    explicit user delete is intentional.
    """
    storage = _storage(hass)
    settings = await storage.async_remove_user_device(msg["vacuum_entity"])
    bindings_refreshed = await _refresh_bindings(hass)
    _notify_store_updated(hass, {"settings": settings})
    connection.send_result(
        msg["id"], {"settings": settings, "removed": msg["vacuum_entity"], "bindings_refreshed": bindings_refreshed}
    )


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/reprofile", vol.Required("vacuum_entity"): str})
@websocket_api.async_response
@_authorize("settings", "execute")
async def _ws_reprofile(hass, connection, msg):
    """Explicitly refresh local profile settings; never call a vacuum service."""
    try:
        settings = await _storage(hass).async_reprofile(msg["vacuum_entity"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    bindings_refreshed = await _refresh_bindings(hass)
    _notify_store_updated(hass, {"settings": settings})
    listing = _vacuum_list(hass, await _storage(hass).async_get_state())
    connection.send_result(msg["id"], {"settings": settings, "bindings_refreshed": bindings_refreshed, **listing})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/reset_tank",
        vol.Required("vacuum_entity"): str,
    }
)
@websocket_api.async_response
@_authorize("water", "execute")
async def _ws_reset_tank(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Reset a vacuum tank counter."""
    if not msg["vacuum_entity"].startswith("vacuum.") or hass.states.get(msg["vacuum_entity"]) is None:
        connection.send_error(msg["id"], "invalid_payload", "Select an existing vacuum entity")
        return
    from .robots import async_mark_refilled_with_owner

    issued = _storage(hass).undo_issued
    owner, state = await async_mark_refilled_with_owner(hass, msg["vacuum_entity"], "card")
    connection.send_result(msg["id"], {"state": state, "vacuum_entity": owner, "undo": _undo_offer(hass, owner, issued)})


def _undo_offer(hass: HomeAssistant, vacuum_entity: str, issued_before: int) -> dict[str, Any] | None:
    """Offer Undo only for the action this request recorded (not a repeated press)."""
    storage = _storage(hass)
    if storage.undo_issued == issued_before:
        return None
    return storage.undo_offer(vacuum_entity)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/dismiss_intro",
        vol.Required("tag"): str,
    }
)
@websocket_api.async_response
@_authorize("settings", "execute")
async def _ws_dismiss_intro(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Persist dismissed intro banner state."""
    current = await _storage(hass).async_get_settings()
    dismissed = dict(current.get("intro_dismissed") or {})
    dismissed[msg["tag"]] = True
    settings = await _storage(hass).async_set_settings(
        {"intro_dismissed": dismissed}
    )
    _notify_store_updated(hass, {"settings": settings})
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/calibration_preview",
    vol.Required("vacuum_entity"): str,
    vol.Optional("session_index", default=0): vol.All(int, vol.Range(min=0, max=49)),
    vol.Required("session_ts"): int,
    vol.Optional("observed_ml"): vol.Any(int, float),
    vol.Optional("resolution_ml"): vol.Any(int, float),
})
@websocket_api.async_response
@_authorize("measurements", "read")
async def _ws_calibration_preview(hass, connection, msg):
    """Read one stored cycle and return an allowlisted draft without saving it."""
    vacuum = msg["vacuum_entity"]
    if not vacuum.startswith("vacuum.") or hass.states.get(vacuum) is None:
        connection.send_error(msg["id"], "invalid_payload", "Select an existing vacuum entity")
        return
    current = await _storage(hass).async_get_state()
    sessions = current.get("tank_states", {}).get(vacuum, {}).get("automatic_sessions", [])
    index = msg.get("session_index", 0)
    try:
        record = select_recorded_cycle(sessions, index, msg["session_ts"])
        draft = build_contribution_draft(record, msg.get("observed_ml"), msg.get("resolution_ml"))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    connection.send_result(msg["id"], draft)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/contribution_preview",
    vol.Required("vacuum_entity"): str,
    vol.Required("sample_ids"): vol.All([str], vol.Length(min=1, max=50)),
})
@websocket_api.async_response
@_authorize("measurements", "read")
async def _ws_contribution_preview(hass, connection, msg):
    """Project selected saved confirmations locally; never transmit or approve."""
    from .contribution import build_confirmed_contribution
    from .profiles import CATALOG
    vacuum = msg["vacuum_entity"]
    if not vacuum.startswith("vacuum.") or hass.states.get(vacuum) is None:
        connection.send_error(msg["id"], "invalid_payload", "Select an existing vacuum entity")
        return
    current = await _storage(hass).async_get_state()
    stored = current.get("settings", {}).get("local_measurements", {}).get(vacuum, [])
    from .storage import measurement_belongs, measurement_identity
    origin, proven = measurement_identity(current, vacuum)
    try:
        if len(set(msg["sample_ids"])) != len(msg["sample_ids"]):
            raise ValueError("Select distinct saved measurements")
        selected = []
        for identity in msg["sample_ids"]:
            matches = [s for s in stored if isinstance(s, dict) and s.get("id") == identity]
            if len(matches) != 1 or not measurement_belongs(matches[0], origin, proven):
                raise ValueError("Saved measurement changed; select it again")
            selected.append({**matches[0], "device_id": origin})
        preview = build_confirmed_contribution(selected, public_catalog=CATALOG)
    except (ValueError, TypeError, OverflowError) as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    connection.send_result(msg["id"], preview)


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/set_measurement_plan",
    vol.Required("vacuum_entity"): str,
    vol.Required("plan"): dict,
})
@websocket_api.async_response
@_authorize("measurements", "execute")
async def _ws_set_measurement_plan(hass, connection, msg):
    """Declare collection settings locally; never operate the robot or dock."""
    if hass.states.get(msg["vacuum_entity"]) is None:
        connection.send_error(msg["id"], "invalid_payload", "Select an existing vacuum entity")
        return
    try:
        settings = await _storage(hass).async_set_measurement_plan(msg["vacuum_entity"], msg["plan"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    refreshed = await _refresh_bindings(hass)
    _notify_store_updated(hass, {"settings":settings})
    connection.send_result(msg["id"], {"saved":True, "settings":settings, "bindings_refreshed": refreshed})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/save_measurement",
    vol.Required("vacuum_entity"): str,
    vol.Required("session_index"): vol.All(int, vol.Range(min=0, max=49)),
    vol.Required("session_ts"): int,
    vol.Required("measurement"): dict,
})
@websocket_api.async_response
@_authorize("measurements", "execute")
async def _ws_save_measurement(hass, connection, msg):
    """Save an explicitly confirmed local measurement, without uploading data."""
    vacuum = msg["vacuum_entity"]
    if not vacuum.startswith("vacuum.") or hass.states.get(vacuum) is None:
        connection.send_error(msg["id"], "invalid_payload", "Select an existing vacuum entity")
        return
    try:
        result = await _storage(hass).async_save_measurement(
            vacuum, msg["session_index"], msg["session_ts"], msg["measurement"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    split = result.get("split_calibration") or {}
    result["bindings_refreshed"] = await _refresh_bindings(hass) if result.get("calibration") or any(split.values()) else None
    _notify_store_updated(hass, {"settings": await _storage(hass).async_get_settings()})
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_refill_settings",
        vol.Required("vacuum_entity"): str,
        vol.Optional("auto_refill"): vol.Any(None, bool),
        vol.Optional("button_entity"): vol.Any(None, str),
        vol.Optional("lid_entity"): vol.Any(None, str),
        vol.Optional("full_refill_practice_confirmed"): bool,
    }
)
@websocket_api.async_response
@_authorize("settings", "execute")
async def _ws_set_refill_settings(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Replace one vacuum's refill choices and bind them immediately."""
    try:
        settings = await _storage(hass).async_set_refill_settings(
            msg["vacuum_entity"],
            auto_refill=msg.get("auto_refill"),
            button_entity=msg.get("button_entity") or None,
            lid_entity=msg.get("lid_entity") or None,
            full_refill_practice_confirmed=msg.get("full_refill_practice_confirmed"),
        )
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    refreshed = await _refresh_bindings(hass)
    _notify_store_updated(hass, {"settings": settings})
    connection.send_result(msg["id"], {"settings": settings, "bindings_refreshed": refreshed})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/confirm_full_refill_practice",
        vol.Required("vacuum_entity"): str,
    }
)
@websocket_api.async_response
@_authorize("settings", "execute")
async def _ws_confirm_full_refill_practice(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """"I always refill to full" from the water card: later dock refills count as full."""
    try:
        result = await _storage(hass).async_confirm_full_refill_practice(msg["vacuum_entity"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    refreshed = await _refresh_bindings(hass)
    _notify_store_updated(hass, {"settings": result["settings"], "tank_states": True})
    connection.send_result(msg["id"], {**result, "bindings_refreshed": refreshed})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_notification_settings",
        vol.Required("notifications"): dict,
    }
)
@websocket_api.async_response
@_authorize("settings", "execute")
async def _ws_set_notification_settings(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Water notifications: events, HA notification and phones (notify.<service>)."""
    try:
        settings = await _storage(hass).async_set_notification_settings(
            _keep_phones(hass, connection, msg["notifications"]))
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    _notify_store_updated(hass, {"settings": settings})
    connection.send_result(msg["id"], {"notifications": settings.get("notifications")})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/send_test_notification"})
@websocket_api.async_response
@_authorize("settings", "execute")
async def _ws_send_test_notification(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Send one test notification through the saved channels."""
    notifier = hass.data.get(DOMAIN, {}).get("notifier")
    if notifier is None:
        connection.send_error(msg["id"], "not_ready", "Notifications are not running")
        return
    connection.send_result(msg["id"], {"delivered": await notifier.async_send_test()})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/health"})
@websocket_api.async_response
@_authorize("water", "read")
async def _ws_health(hass, connection, msg):
    """One report per robot: tank size and source, accuracy, refill method, checks."""
    from .robots import async_reports

    connection.send_result(msg["id"], {"robots": await async_reports(hass)})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/set_device_options",
    vol.Required("vacuum_entity"): str,
    vol.Required("options"): dict,
})
@websocket_api.async_response
@_authorize("settings", "execute")
async def _ws_set_device_options(hass, connection, msg):
    """Store a robot's options (tank size); ``null`` restores the default."""
    try:
        settings = await _storage(hass).async_set_device_options(msg["vacuum_entity"], msg["options"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    refreshed = await _refresh_bindings(hass)
    _notify_store_updated(hass, {"settings": settings})
    connection.send_result(msg["id"], {"settings": settings, "bindings_refreshed": refreshed})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/mark_empty",
    vol.Required("vacuum_entity"): str,
})
@websocket_api.async_response
@_authorize("water", "execute")
async def _ws_mark_empty(hass, connection, msg):
    """The robot ran out of water (robots whose dock cannot say so)."""
    from .robots import async_mark_empty_with_owner

    if not msg["vacuum_entity"].startswith("vacuum.") or hass.states.get(msg["vacuum_entity"]) is None:
        connection.send_error(msg["id"], "invalid_payload", "Select an existing vacuum entity")
        return
    issued = _storage(hass).undo_issued
    try:
        owner, state = await async_mark_empty_with_owner(hass, msg["vacuum_entity"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    connection.send_result(msg["id"], {"state": state, "vacuum_entity": owner, "undo": _undo_offer(hass, owner, issued)})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/mark_dirty_emptied",
    vol.Required("vacuum_entity"): str,
})
@websocket_api.async_response
@_authorize("water", "execute")
async def _ws_mark_dirty_emptied(hass, connection, msg):
    """The dock's dirty-water tank was emptied (robots that do not report it)."""
    from .robots import async_mark_dirty_emptied_with_owner

    if not msg["vacuum_entity"].startswith("vacuum.") or hass.states.get(msg["vacuum_entity"]) is None:
        connection.send_error(msg["id"], "invalid_payload", "Select an existing vacuum entity")
        return
    try:
        owner, state, recorded = await async_mark_dirty_emptied_with_owner(hass, msg["vacuum_entity"], "card")
    except ServiceValidationError as err:
        connection.send_error(msg["id"], err.translation_key or "invalid_payload", str(err))
        return
    connection.send_result(msg["id"], {"state": state, "vacuum_entity": owner,
                                       "undo": _storage(hass).dirty_undo_offer(owner) if recorded else None})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/not_a_refill",
    vol.Required("vacuum_entity"): str,
})
@websocket_api.async_response
@_authorize("water", "execute")
async def _ws_not_a_refill(hass, connection, msg):
    """Take back an unconfirmed automatic refill (lid opened to look, tank washed)."""
    from .robots import async_not_a_refill_with_owner

    if not msg["vacuum_entity"].startswith("vacuum.") or hass.states.get(msg["vacuum_entity"]) is None:
        connection.send_error(msg["id"], "invalid_payload", "Select an existing vacuum entity")
        return
    issued = _storage(hass).undo_issued
    try:
        owner, state = await async_not_a_refill_with_owner(hass, msg["vacuum_entity"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    connection.send_result(msg["id"], {"state": state, "vacuum_entity": owner, "undo": _undo_offer(hass, owner, issued)})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/undo_action",
    vol.Required("vacuum_entity"): str,
    vol.Required("token"): str,
})
@websocket_api.async_response
@_authorize("water", "execute")
async def _ws_undo_action(hass, connection, msg):
    """Undo Refilled, The tank is empty now or Emptied within 30 seconds."""
    from .robots import async_undo_action

    if not msg["vacuum_entity"].startswith("vacuum."):
        connection.send_error(msg["id"], "invalid_payload", "Select an existing vacuum entity")
        return
    try:
        kind, state = await async_undo_action(hass, msg["vacuum_entity"], msg["token"])
    except ValueError as err:
        connection.send_error(msg["id"], str(err) if str(err).startswith("undo_") else "invalid_payload", str(err))
        return
    connection.send_result(msg["id"], {"state": state, "vacuum_entity": msg["vacuum_entity"], "undone": kind})


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/set_robot_link",
    vol.Required("vacuum_entity"): str,
    vol.Required("target"): vol.Any(None, str),
})
@websocket_api.async_response
@_authorize("settings", "execute")
async def _ws_set_robot_link(hass, connection, msg):
    """Hide a duplicate robot (target = the real robot), keep it (\"distinct\") or forget (null)."""
    try:
        settings = await _storage(hass).async_set_robot_link(msg["vacuum_entity"], msg["target"])
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_payload", str(err))
        return
    refreshed = await _refresh_bindings(hass)
    _notify_store_updated(hass, {"settings": settings})
    connection.send_result(msg["id"], {"settings": settings, "bindings_refreshed": refreshed})


def _dashboard_backups(hass):
    from .dashboard_backup import DashboardBackups
    bucket = hass.data.setdefault(DOMAIN, {})
    if "_dashboard_backups" not in bucket:
        bucket["_dashboard_backups"] = DashboardBackups(hass)
    return bucket["_dashboard_backups"]


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/dashboard_backup_prepare",
                                  vol.Required("before"): dict, vol.Required("after"): dict,
                                  vol.Required("target"): vol.Any(None, str)})
@websocket_api.async_response
async def _ws_dashboard_backup_prepare(hass, connection, msg):
    try:
        user_id = getattr(getattr(connection, "user", None), "id", None)
        key = await _dashboard_backups(hass).prepare(user_id, msg["target"], msg["before"], msg["after"])
    except PermissionError:
        connection.send_error(msg["id"], "unauthorized", "Administrator access required")
    except (ValueError, TypeError, OSError):
        connection.send_error(msg["id"], "backup_failed", "Dashboard backup could not be saved")
    else:
        connection.send_result(msg["id"], {"id": key})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/dashboard_backup_list"})
@websocket_api.async_response
async def _ws_dashboard_backup_list(hass, connection, msg):
    try:
        user_id = getattr(getattr(connection, "user", None), "id", None)
        result = await _dashboard_backups(hass).list(user_id)
    except PermissionError:
        connection.send_error(msg["id"], "unauthorized", "Administrator access required")
    else:
        connection.send_result(msg["id"], {"backups": result})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/dashboard_backup_get", vol.Required("backup_id"): str})
@websocket_api.async_response
async def _ws_dashboard_backup_get(hass, connection, msg):
    try:
        user_id = getattr(getattr(connection, "user", None), "id", None)
        result = await _dashboard_backups(hass).get(user_id, msg["backup_id"])
    except PermissionError:
        connection.send_error(msg["id"], "unauthorized", "Administrator access required")
    except ValueError:
        connection.send_error(msg["id"], "not_found", "Dashboard backup unavailable")
    else:
        connection.send_result(msg["id"], result)


def _when_loaded(handler):
    """Answer "not_loaded" while no config entry is loaded; permissions are checked first.

    The stored access rules are not available then, so the default ones decide.
    """
    from functools import wraps
    from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
    from .feature_access import default_feature_access, feature_access_allowed

    feature, operation = getattr(handler, "_vwm_access", ("water", "read"))
    admin_only = handler in {
        _ws_set_feature_access,
        _ws_record_panel_open,
        _ws_get_community_sharing_preview,
        _ws_set_community_sharing_consent,
        _ws_delete_community_data,
    }

    @callback
    @wraps(handler)
    def guarded(hass, connection, msg):
        if DATA_STORAGE in hass.data.get(DOMAIN, {}):
            handler(hass, connection, msg)
            return
        user = connection.user
        required = POLICY_CONTROL if operation == "execute" else POLICY_READ
        if (not feature_access_allowed(default_feature_access(), feature, operation, user_id=user.id,
                                       is_active=user.is_active, is_admin=user.is_admin)
                or (admin_only and not user.is_admin)
                or not all(user.permissions.check_entity(entity, required) for entity in _request_entities(msg))):
            connection.send_error(msg["id"], "unauthorized", "Access denied")
            return
        connection.send_error(msg["id"], "not_loaded", "Vacuum Water Monitor is not loaded",
                              translation_domain=DOMAIN, translation_key="not_loaded")

    return guarded


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/record_panel_open",
        vol.Optional("context", default="full_panel"): str,
    }
)
@websocket_api.async_response
async def _ws_record_panel_open(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Record a full-panel open for the opt-in community prompt (admin only)."""
    user = connection.user
    if not (getattr(user, "is_active", True) and getattr(user, "is_admin", False)) or msg.get("context") != "full_panel":
        connection.send_result(msg["id"], {"counted": False, "prompt_due": False})
        return
    status = await _storage(hass).async_record_full_panel_open()
    connection.send_result(msg["id"], {"counted": True, "community_sharing": status})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/get_community_sharing_preview",
        vol.Optional("vacuum_entity"): str,
    }
)
@websocket_api.async_response
async def _ws_get_community_sharing_preview(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Return exact allowlisted JSON preview before consent (admin only)."""
    from .community_sharing import CONSENT_VERSION, build_community_payload, ensure_robot_credentials, public_status
    from .const import VERSION
    from .sensor_calculations import apply_custom_calibration
    import time

    if not (getattr(connection.user, "is_active", True) and getattr(connection.user, "is_admin", False)):
        connection.send_error(msg["id"], "unauthorized", "Admin required")
        return
    storage = _storage(hass)
    stored = await storage.async_get_state()
    settings = stored.get("settings") or {}
    tanks = stored.get("tank_states") or {}
    devices = build_vacuum_devices(settings, tanks, list_vacuums(hass))
    target = msg.get("vacuum_entity")
    selected = [d for d in devices if not target or d.get("vacuum_entity") == target]
    if not selected:
        connection.send_result(msg["id"], {"community_sharing": stored.get("community_sharing") or {}, "payloads": []})
        return
    from . import estimation
    internal = await storage.async_get_community_internal()
    payloads = []
    for dev in selected:
        eff = apply_custom_calibration(dev, settings)
        vac = eff["vacuum_entity"]
        tstate = tanks.get(vac) or {}
        eff, _ = estimation.apply_learned_base_rate_guard(eff, tstate)
        # Use an ephemeral UUID for preview if not yet consented (no side effects).
        existing = (internal.get("robots") or {}).get(vac)
        cid = existing["contributor_id"] if isinstance(existing, dict) and existing.get("contributor_id") else ensure_robot_credentials({"robots": {}}, vac)["contributor_id"]
        current_consent = internal.get("consent_granted") is True and internal.get("consent_version") == CONSENT_VERSION
        ledger = existing.get("cumulative") if isinstance(existing, dict) and current_consent else None
        preview_cutoff_ts = (
            internal.get("consent_granted_ts")
            if (internal.get("consent_granted") is True and internal.get("consent_version") == CONSENT_VERSION)
            else int(time.time() * 1000)
        )
        payloads.append(build_community_payload(
            eff, tstate, contributor_id=cid, app_version=VERSION,
            cumulative_ledger=ledger,
            consent_granted_ts=preview_cutoff_ts,
        ))
    connection.send_result(msg["id"], {"community_sharing": public_status(internal), "payloads": payloads})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_community_sharing_consent",
        vol.Required("decision"): vol.In(["granted", "declined", "skipped_first"]),
    }
)
@websocket_api.async_response
async def _ws_set_community_sharing_consent(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Save explicit admin consent choice (revoking rotates contributor IDs)."""
    if not (getattr(connection.user, "is_active", True) and getattr(connection.user, "is_admin", False)):
        connection.send_error(msg["id"], "unauthorized", "Admin required")
        return
    status = await _storage(hass).async_set_community_consent(msg["decision"])
    connection.send_result(msg["id"], {"community_sharing": status})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/delete_community_data",
    }
)
@websocket_api.async_response
async def _ws_delete_community_data(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Delete submitted community summaries using stored secrets and rotate IDs (admin only)."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from .community_sharing import async_delete_remote_data

    if not (getattr(connection.user, "is_active", True) and getattr(connection.user, "is_admin", False)):
        connection.send_error(msg["id"], "unauthorized", "Admin required")
        return
    storage = _storage(hass)

    # J5/J6/K2: revoke consent & bump generation BEFORE cancelling in-flight submit
    # and waiting on the same lock so no POST can race past DELETE.
    def _pre_revoke(st: dict[str, Any]) -> None:
        st["consent_granted"] = False
        st["consent_decision"] = "declined"
        st["state_generation"] = int(st.get("state_generation") or 0) + 1

    await storage.async_update_community_internal(_pre_revoke)
    bucket = hass.data.setdefault(DOMAIN, {})
    in_flight = list(bucket.get("_community_submit_tasks") or ())
    cur_task = asyncio.current_task()
    to_cancel = [t for t in in_flight if t is not cur_task and not t.done()]
    for task in to_cancel:
        task.cancel()
    if to_cancel:
        await asyncio.gather(*to_cancel, return_exceptions=True)
    lock = bucket.get("_community_submit_lock")
    if lock is None:
        lock = asyncio.Lock()
        bucket["_community_submit_lock"] = lock
    async with lock:
        internal = await storage.async_get_community_internal()
        pre_robots = {k: (v or {}).get("contributor_id") for k, v in (internal.get("robots") or {}).items()}
        pre_retired = {r.get("contributor_id") for r in internal.get("retired_credentials") or [] if isinstance(r, dict)}
        delete_generation = int(internal.get("state_generation") or 0)
        has_remote = bool(
            internal.get("last_sent_payload")
            or internal.get("last_sent_payloads")
            or internal.get("retired_credentials")
            or any(
                (r or {}).get("last_sent_ts") or (r or {}).get("ever_attempted")
                for r in (internal.get("robots") or {}).values()
            )
        )
        if has_remote:
            result = await async_delete_remote_data(async_get_clientsession(hass), internal)
        else:
            from .community_sharing import rotate_robot_credentials
            rotate_robot_credentials(internal)
            result = {"deleted": 0, "errors": 0, "failed_robots": [], "ok": True}

        pending = list(internal.get("retired_credentials") or [])
        pending_ids = {r.get("contributor_id") for r in pending if isinstance(r, dict)}
        # Only credentials in this snapshot and confirmed by DELETE can be removed.
        confirmed_ids = (pre_retired | set(pre_robots.values())) - pending_ids if has_remote else set()

        def _apply(st: dict[str, Any]) -> None:
            if int(st.get("state_generation") or 0) == delete_generation:
                st["consent_granted"] = False
                st["consent_decision"] = "declined"
                st["state_generation"] = delete_generation + 1
            live_robots = st.setdefault("robots", {})
            live_payloads = st.setdefault("last_sent_payloads", {})
            for vac, old_cid in pre_robots.items():
                new_rec = (internal.get("robots") or {}).get(vac)
                matching = [key for key, record in live_robots.items()
                            if isinstance(record, dict) and record.get("contributor_id") == old_cid]
                if isinstance(new_rec, dict) and len(matching) == 1:
                    target = matching[0]
                    live_robots[target] = new_rec
                    if isinstance(live_payloads, dict) and old_cid in confirmed_ids:
                        live_payloads.pop(target, None)
                if isinstance(st.get("last_sent_payload"), dict) and st["last_sent_payload"].get("contributor_id") == old_cid and old_cid in confirmed_ids:
                    st["last_sent_payload"] = None
            merged = {}
            for rec in list(st.get("retired_credentials") or []) + pending:
                if isinstance(rec, dict) and rec.get("contributor_id") not in confirmed_ids:
                    merged[rec.get("contributor_id")] = rec
            st["retired_credentials"] = list(merged.values())
            if result.get("ok") and not st["retired_credentials"] and not st.get("last_sent_payloads"):
                st["last_sent_payload"] = None
                st["last_sent_week"] = None

        status = await storage.async_update_community_internal(_apply)
    connection.send_result(msg["id"], {"delete_result": result, "community_sharing": status})


def async_register_commands(hass: HomeAssistant) -> None:
    """Register all websocket commands."""
    # Dashboard backups have their own store and administrator check.
    for handler in (
        _ws_subscribe,
        _ws_get_feature_access,
        _ws_set_feature_access,
        _ws_list_vacuums,
        _ws_profile_catalog,
        _ws_get_state,
        _ws_set_settings,
        _ws_refresh_bindings,
        _ws_remove_user_device,
        _ws_reprofile,
        _ws_reset_tank,
        _ws_set_refill_settings,
        _ws_confirm_full_refill_practice,
        _ws_set_notification_settings,
        _ws_send_test_notification,
        _ws_dismiss_intro,
        _ws_calibration_preview,
        _ws_save_measurement,
        _ws_set_measurement_plan,
        _ws_contribution_preview,
        _ws_health,
        _ws_set_device_options,
        _ws_set_robot_link,
        _ws_mark_empty,
        _ws_not_a_refill,
        _ws_mark_dirty_emptied,
        _ws_undo_action,
        _ws_record_panel_open,
        _ws_get_community_sharing_preview,
        _ws_set_community_sharing_consent,
        _ws_delete_community_data,
    ):
        websocket_api.async_register_command(hass, _when_loaded(handler))
    for handler in (
        _ws_dashboard_backup_prepare,
        _ws_dashboard_backup_list,
        _ws_dashboard_backup_get,
    ):
        websocket_api.async_register_command(hass, handler)
