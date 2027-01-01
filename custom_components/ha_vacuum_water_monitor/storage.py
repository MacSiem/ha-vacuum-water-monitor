"""Store-backed persistence for Vacuum Water Monitor."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import re
import secrets
import time
from copy import deepcopy
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .dirty_tank import (ACTION_SEQ_KEY as DIRTY_ACTION_SEQ_KEY, STATE_KEY as DIRTY_TANK_KEY, action_seq,
                         add_water, new_count, phase_snapshot, sanitize as sanitize_dirty_tank)
from .refill import (REFILL_SOURCES, USER_REFILL_DEDUPE_SECONDS, apply_refill, confirm_by_declared_practice,
                     confirm_same_refill, revert_unconfirmed_refill)
from .const import (
    DEFAULT_CRITICAL_THRESHOLD,
    DEFAULT_WARNING_THRESHOLD,
    DOMAIN,
    STORAGE_KEY,
    STORAGE_VERSION,
)

_LOGGER = logging.getLogger(__name__)

# "Undo" on the card after Refilled or The tank is empty now. The card offers it
# for 30 s; the server accepts it a little longer for a slow connection.
UNDO_WINDOW_SECONDS = 30
_UNDO_GRACE_SECONDS = 5


# Minor 2 (5.16.0): existing installs keep household write access to settings and
# measurements after the default became admin-only; see _migrate_access_516.
STORAGE_MINOR_VERSION = 2
ACCESS_UNCONFIGURED_KEY = "access_policy_unconfigured"


def _migrate_access_516(data: dict[str, Any]) -> dict[str, Any]:
    """Keep the access an install had before 5.16.0 made settings admin-only.

    Before 5.16.0 the default ("inherit") for changing settings and measurements
    was household. Rules that relied on it are written explicitly as household;
    every other rule is left as it was. An install that had no rules at all
    keeps letting automations without a user act, as it did before.
    Idempotent: running it again changes nothing.
    """
    settings = data.get("settings")
    if settings is None:
        settings = data["settings"] = {}
    if not isinstance(settings, dict):
        return data
    policy = settings.get("feature_access")
    if policy is None:
        policy = {"schema": 1, "features": {}}
    features = policy.get("features") if isinstance(policy, dict) else None
    if not isinstance(features, dict):
        return data
    if not features:
        data[ACCESS_UNCONFIGURED_KEY] = True
    for feature in ("settings", "measurements"):
        operations = features.setdefault(feature, {})
        if not isinstance(operations, dict):
            continue
        for rule in operations.values():
            if isinstance(rule, dict) and rule.get("mode") == "inherit":
                rule["mode"] = "household"
        operations.setdefault("execute", {"mode": "household"})
    settings["feature_access"] = {**policy, "features": features}
    return data


class _ReportingStore(Store):
    """Expose HA Store's swallowed write errors to an immediate saving caller.

    Keep HA's locking, serialization, atomic writer and delayed flush. Track
    the candidate by identity, including when a queued delayed callback consumes
    the immediate candidate on a different task. HA 2025.1 and current pass
    different arguments to _async_write_data; the envelope is always last.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._vwm_writes = {}
        self._vwm_delayed_retry = None

    async def _async_write_data(self, *args, **kwargs):
        envelope = args[-1] if args else kwargs.get("data")
        candidate = envelope.get("data") if isinstance(envelope, dict) else None
        delayed = envelope.get("data_func") if isinstance(envelope, dict) else None
        outcome = self._vwm_writes.get(id(candidate))
        if outcome is not None and outcome["candidate"] is candidate:
            outcome["attempted"] = True
        try:
            result = await super()._async_write_data(*args, **kwargs)
            if callable(delayed) and self._vwm_delayed_retry is delayed:
                self._vwm_delayed_retry = None
            return result
        except Exception as err:
            if outcome is not None and outcome["candidate"] is candidate:
                outcome["error"] = err
            elif callable(delayed):
                # HA consumes the callback and final-write listener before
                # swallowing a delayed write error. Re-arm only the previous
                # committed state, never an unacknowledged immediate candidate.
                self._vwm_delayed_retry = delayed
                if getattr(self, "_data", None) is None:
                    self.async_delay_save(delayed, 60)
            raise

    async def _async_migrate_func(self, old_major_version, old_minor_version, old_data):
        if old_major_version == 1 and old_minor_version < 2 and isinstance(old_data, dict):
            return _migrate_access_516(old_data)
        return old_data

    async def async_save(self, data):
        hass = getattr(self, "hass", None)
        if hass is not None:
            from homeassistant.core import CoreState
            if hass.state is CoreState.stopping:
                raise OSError("Home Assistant storage cannot confirm the write")
        if getattr(self, "_read_only", False):
            raise OSError("Home Assistant storage cannot confirm the write")
        if hass is not None and (owner := getattr(self, "_vwm_owner", None)) is not None:
            from .feature_access import enforce_write_guard
            current = owner._data or {}
            old_tanks, new_tanks = current.get("tank_states") or {}, data.get("tank_states") or {}
            changed_tanks = {entity for entity in old_tanks.keys() | new_tanks.keys()
                             if old_tanks.get(entity) != new_tanks.get(entity)}
            await enforce_write_guard(hass, current.get("settings") or {}, changed_tanks=changed_tanks)
        pending = getattr(self, "_data", None)
        delayed = pending.get("data_func") if isinstance(pending, dict) else None
        outcome = {"candidate": data, "attempted": False, "error": None}
        self._vwm_writes[id(data)] = outcome
        try:
            try:
                await super().async_save(data)
                if outcome["error"] is not None:
                    raise OSError("Home Assistant storage write failed") from outcome["error"]
                # Lightweight test doubles do not implement HA's writer.
                if hass is not None and not outcome["attempted"]:
                    raise OSError("Home Assistant storage did not confirm the write")
                self._vwm_delayed_retry = None
            except Exception:
                retry = delayed or self._vwm_delayed_retry
                if retry is not None and getattr(self, "_data", None) is None:
                    self.async_delay_save(retry, 60)
                raise
        finally:
            self._vwm_writes.pop(id(data), None)


THRESHOLD_KEYS = ("warning_threshold", "critical_threshold")
NOTIFICATION_STATE_KEY = "notification_state"
NOTIFICATION_EVENTS = ("warning", "critical", "empty", "unknown", "dirty_warning", "dirty_full")
DEFAULT_NOTIFICATIONS = {"events": {"warning": True, "critical": True, "empty": True, "unknown": False},
                         "persistent": True, "notify_services": []}
# 5.18.0: until chosen, the dirty tank follows the choice made for the clean tank,
# so nobody who switched the reminders off gets a new kind of reminder.
_DIRTY_EVENT_FOLLOWS = {"dirty_warning": "warning", "dirty_full": "empty"}


def notification_settings(settings: dict[str, Any] | None) -> dict[str, Any]:
    """Effective notification settings: out of the box an HA notification for warning/critical/empty."""
    stored = (settings or {}).get("notifications")
    stored = stored if isinstance(stored, dict) else {}
    events = {**DEFAULT_NOTIFICATIONS["events"]}
    if isinstance(stored.get("events"), dict):
        events.update({k: v for k, v in stored["events"].items() if k in NOTIFICATION_EVENTS and isinstance(v, bool)})
    for event, follows in _DIRTY_EVENT_FOLLOWS.items():
        events.setdefault(event, events[follows])
    persistent = stored.get("persistent")
    services = stored.get("notify_services")
    return {"events": events, "persistent": persistent if isinstance(persistent, bool) else True,
            "notify_services": [s for s in services if isinstance(s, str)] if isinstance(services, list) else []}


def validate_notification_settings(value: Any) -> dict[str, Any]:
    """A complete notification settings object; services are notify.<name> without the domain."""
    if not isinstance(value, dict) or set(value) - {"events", "persistent", "notify_services"}:
        raise ValueError("Unknown notification settings")
    events = value.get("events", {})
    if not isinstance(events, dict) or set(events) - set(NOTIFICATION_EVENTS) or any(
            not isinstance(v, bool) for v in events.values()):
        raise ValueError(f"events must map {'/'.join(NOTIFICATION_EVENTS)} to true or false")
    if "persistent" in value and not isinstance(value["persistent"], bool):
        raise ValueError("persistent must be true or false")
    services = value.get("notify_services", [])
    if (not isinstance(services, list) or len(services) > 20 or any(
            not isinstance(item, str) or not re.fullmatch(r"[a-z0-9_]{1,128}", item) for item in services)):
        raise ValueError("notify_services must be a list of notify service names")
    return notification_settings({"notifications": {**value, "notify_services": sorted(set(services))}})
# Keys that only name or label a robot; any other key is a saved setting.
_IDENTITY_ONLY_DEVICE_KEYS = frozenset({"vacuum_entity", "config_provenance", "device_name", "name", "icon"})


def _yaml_import_patch(settings: dict[str, Any], clean: dict[str, Any]) -> dict[str, Any]:
    """One-time import of a card's YAML robot settings (5.16.0).

    A robot is imported only when the integration has no saved settings for it
    yet and it was never imported before. Existing values are never replaced,
    so a second card with different YAML changes nothing.
    """
    if set(clean) - {"configured_devices"} or not isinstance(clean.get("configured_devices"), list):
        raise ValueError("A YAML import may only carry configured devices")
    result: dict[str, list[dict[str, Any]]] = {}
    for item in clean["configured_devices"]:
        if not isinstance(item, dict) or not isinstance(item.get("vacuum_entity"), str):
            raise ValueError("Each device update needs a vacuum entity")
        entity = item["vacuum_entity"]
        target, previous = "configured_devices", None
        for key in ("configured_devices", "user_devices"):
            found = next((old for old in settings.get(key) or []
                          if isinstance(old, dict) and old.get("vacuum_entity") == entity), None)
            if found is not None:
                target, previous = key, found
        if previous is not None:
            provenance = previous.get("config_provenance")
            if isinstance(provenance, dict) and provenance.get("yaml_imported"):
                continue
            if any(value not in (None, "") for key, value in previous.items() if key not in _IDENTITY_ONLY_DEVICE_KEYS):
                continue
        fields = {key: value for key, value in item.items()
                  if key not in ("config_provenance",) and value not in (None, "")
                  and (previous is None or previous.get(key) in (None, ""))}
        if set(fields) <= {"vacuum_entity"}:
            continue
        provenance = item.get("config_provenance") if isinstance(item.get("config_provenance"), dict) else {}
        authored = [field for field in provenance.get("authored_fields") or [] if isinstance(field, str) and field in fields]
        fields["config_provenance"] = {**provenance, "authored_fields": authored, "yaml_imported": True}
        result.setdefault(target, []).append(fields)
    return result


_VACUUM_KEYED_SETTINGS = ("refill_config", "refill_settings", "device_options", "local_measurements",
                          "consumption_calibrations", "split_measurements", "measurement_plans", "sessions", "intro_dismissed")


def measurement_identity(data: dict[str, Any], vacuum_entity: str) -> tuple[str, set[str]]:
    """Stable owner and proven historical IDs; a reused ID cannot prove ownership."""
    origins = data.get("entity_origins") or {}
    origin = origins.get(vacuum_entity) or vacuum_entity
    other_origins = {value for key, value in origins.items() if key != vacuum_entity}
    aliases = data.get("vacuum_aliases") or {}
    proven = {origin}
    if vacuum_entity not in other_origins:
        proven.add(vacuum_entity)
    proven.update(old for old, target in aliases.items()
                  if target == vacuum_entity and old not in other_origins)
    return origin, proven


def measurement_belongs(sample: dict[str, Any], origin: str, proven: set[str]) -> bool:
    """Scope new samples explicitly; accept legacy IDs only with registry evidence."""
    scope = sample.get("identity_scope")
    return scope == origin if scope is not None else sample.get("device_id") in proven


def measurement_projection(sample: dict[str, Any], origin: str, proven: set[str]) -> dict[str, Any]:
    """Normalize proven identity for comparison only; leave recorded evidence intact."""
    projected = deepcopy(sample)
    projected["device_id"] = origin
    identity = projected.get("identity")
    if isinstance(identity, dict) and identity.get("robot") in proven:
        identity["robot"] = origin
    context = projected.get("context")
    if isinstance(context, dict) and context.get("device_id") in proven:
        context["device_id"] = origin
    return projected


def _move_vacuum_references(data: dict[str, Any], old: str, new: str) -> None:
    """Move typed live references only; refuse any overlapping destination."""
    settings = data["settings"]
    maps = [data["tank_states"]]
    maps.extend(settings[key] for key in _VACUUM_KEYED_SETTINGS if isinstance(settings.get(key), dict))
    links = settings.get("robot_links")
    if isinstance(links, dict):
        maps.append(links)
    custom = settings.get("custom_calibration")
    origins = data.get("entity_origins") or {}
    def referenced(entity: str) -> bool:
        return (any(entity in mapping for mapping in maps)
                or (isinstance(links, dict) and entity in links.values())
                or (isinstance(custom, dict) and ("entity:" + entity in custom or entity in custom))
                or any(isinstance(item, dict) and item.get("vacuum_entity") == entity
                       for key in ("configured_devices", "user_devices")
                       for item in (settings.get(key) or [])))
    if referenced(old) and referenced(new):
        raise ValueError("rename conflict: destination already has data")
    if old in origins and new in origins:
        raise ValueError("rename conflict: destination has an entity identity")
    identities = data.get("registry_identities") or {}
    aliases = data.get("vacuum_aliases") or {}
    previous_target = aliases.get(new) if isinstance(aliases, dict) else None
    if previous_target:
        original = identities.get(previous_target) if isinstance(identities, dict) else None
        incoming = identities.get(old) if isinstance(identities, dict) else None
        # The move consumes the destination alias. Capture its former owner
        # first in the same transaction, including reconciliation after unload.
        if original is None or incoming is None or original != incoming:
            data.setdefault("ambiguous_vacuum_identities", {}).setdefault(new, original)
    data["entity_origins"] = origins
    for mapping in maps:
        if old in mapping:
            mapping[new] = mapping.pop(old)
    if isinstance(links, dict):
        for entity, target in links.items():
            if target == old:
                links[entity] = new
    if isinstance(custom, dict) and "entity:" + old in custom:
        custom["entity:" + new] = custom.pop("entity:" + old)
    if isinstance(custom, dict) and old in custom:
        custom[new] = custom.pop(old)
    for key in ("configured_devices", "user_devices"):
        for item in settings.get(key) or []:
            if isinstance(item, dict) and item.get("vacuum_entity") == old:
                item["vacuum_entity"] = new
    origins[new] = origins.pop(old, old)
    aliases = data.setdefault("vacuum_aliases", {})
    for source, target in aliases.items():
        if target == old:
            aliases[source] = new
    aliases[old] = new
    aliases.pop(new, None)
    # M11: preserve community robot identity & cumulative ledger across entity rename.
    internal_cs = data.get("community_sharing_internal")
    if isinstance(internal_cs, dict):
        for map_key in ("robots", "last_sent_payloads"):
            cs_map = internal_cs.get(map_key)
            if isinstance(cs_map, dict) and old in cs_map and new not in cs_map:
                cs_map[new] = cs_map.pop(old)


def _public_state(data: dict[str, Any]) -> dict[str, Any]:
    """Hide registry identity and held conflict data from ordinary consumers."""
    data = deepcopy(data)
    data.pop("registry_identities", None)
    data.pop(ACCESS_UNCONFIGURED_KEY, None)
    data.pop(NOTIFICATION_STATE_KEY, None)
    from .community_sharing import COMMUNITY_INTERNAL_KEY, public_status as community_public_status

    internal_sharing = data.pop(COMMUNITY_INTERNAL_KEY, None)
    data["community_sharing"] = community_public_status(internal_sharing)
    ambiguous = data.pop("ambiguous_vacuum_identities", {})
    data["ambiguous_vacuum_ids"] = sorted(ambiguous) if isinstance(ambiguous, dict) else []
    orphans = data.pop("identity_orphan_sources", {})
    if isinstance(orphans, dict) and orphans:
        hidden = set(orphans)
        data["registry_identity_conflicts"] = [{"entity_id": old, "reason": "identity_unresolved",
            "entity_origin": (data.get("entity_origins") or {}).get(marker, old)}
            for marker, old in orphans.items()]
        data["tank_states"] = {key: value for key, value in data.get("tank_states", {}).items() if key not in hidden}
        settings = data.get("settings", {})
        for key in _VACUUM_KEYED_SETTINGS:
            if isinstance(settings.get(key), dict):
                settings[key] = {k: v for k, v in settings[key].items() if k not in hidden}
        for key in ("configured_devices", "user_devices"):
            if isinstance(settings.get(key), list):
                settings[key] = [item for item in settings[key]
                                 if not isinstance(item, dict) or item.get("vacuum_entity") not in hidden]
        if isinstance(settings.get("robot_links"), dict):
            settings["robot_links"] = {k: v for k, v in settings["robot_links"].items()
                                       if k not in hidden and (not isinstance(v, str) or v not in hidden)}
        if isinstance(settings.get("custom_calibration"), dict):
            settings["custom_calibration"] = {k: v for k, v in settings["custom_calibration"].items()
                if k not in hidden and not any(k == "entity:" + item for item in hidden)}
        if isinstance(data.get("entity_origins"), dict):
            data["entity_origins"] = {k: v for k, v in data["entity_origins"].items() if k not in hidden}
    return data


def validate_threshold_settings(settings: dict[str, Any]) -> None:
    """Validate the complete effective pair before changing either value."""
    for key in THRESHOLD_KEYS:
        value = settings[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= value <= 99:
            raise ValueError(f"{key} must be a number between 1 and 99")
    if settings["critical_threshold"] >= settings["warning_threshold"]:
        raise ValueError("critical_threshold must be lower than warning_threshold")


def _default_state() -> dict[str, Any]:
    return {
        "settings": {
            "warning_threshold": DEFAULT_WARNING_THRESHOLD,
            "critical_threshold": DEFAULT_CRITICAL_THRESHOLD,
            "configured_devices": [],
            "user_devices": [],
            "maintenance_items": [],
            "refill_config": {},
            "refill_settings": {},
            "custom_calibration": {},
            "sessions": {},
            "intro_dismissed": {},
            "device_options": {},
        },
        "tank_states": {},
    }


# Stored tank fields whose shape the tick and the card rely on. A hand-edited
# or damaged Store file must not stop the tick or the whole card, so the shape
# is checked once, here, when the file is read (5.17.0).
_RECORD_LIST_KEYS = ("calibration_history", "automatic_sessions", "refill_history", "consumption_events")
_CALIBRATION_NUMBER_KEYS = ("predicted_ml", "target_ml", "error_percent", "factor_before")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _sanitize_tank_state(state: dict[str, Any]) -> int:
    """Repair wrong types in one stored tank state in place; return the repair count."""
    repaired = 0
    if DIRTY_TANK_KEY in state:
        old_dirty = deepcopy(state[DIRTY_TANK_KEY])
        if sanitize_dirty_tank(state[DIRTY_TANK_KEY]) is None:
            del state[DIRTY_TANK_KEY]
            repaired += 1
        elif old_dirty != state[DIRTY_TANK_KEY]:
            repaired += 1
    defaults = VacuumWaterStorage.default_tank_state()
    for key, value in list(state.items()):
        default = defaults.get(key)
        numeric_default = isinstance(default, (int, float)) and not isinstance(default, bool)
        # A "<name>_ts" key outside the defaults may hold a record (estimator_residual_ts is a dict);
        # only a text, a bool or a non-finite number is a wrong timestamp there.
        wrong_ts = key.endswith("_ts") and (isinstance(value, (str, bool)) or (isinstance(value, float) and not math.isfinite(value)))
        if numeric_default or key == "used_ml" or wrong_ts:
            # None means "not set"; a number is kept as it is.
            if value is not None and not _is_number(value):
                state[key] = default if key in defaults else None
                repaired += 1
        elif key in _RECORD_LIST_KEYS:
            if not isinstance(value, list):
                state[key] = []
                repaired += 1
                continue
            kept = [item for item in value if isinstance(item, dict)]
            if len(kept) != len(value):
                repaired += len(value) - len(kept)
                state[key] = kept
            if key == "calibration_history":
                for record in kept:
                    for field in ("ts", *_CALIBRATION_NUMBER_KEYS):
                        if record.get(field) is not None and not _is_number(record[field]):
                            record[field] = None
                            repaired += 1
        elif key == "calibration_log_factors":
            if value is None:
                continue  # Legacy/rollback state: no stored window, seed from scalar.
            if not isinstance(value, list):
                state[key] = []
                repaired += 1
            elif not all(_is_number(item) for item in value):
                state[key] = [item for item in value if _is_number(item)]
                repaired += 1
    return repaired


def _sanitize_loaded(loaded: Any) -> dict[str, Any]:
    """Return the stored data with the wrong shapes dropped or repaired.

    One layer for every reader. Valid data is returned unchanged; one WARNING
    says how many values were repaired.
    """
    if not isinstance(loaded, dict):
        return {}
    repaired = 0
    if "settings" in loaded and not isinstance(loaded["settings"], dict):
        del loaded["settings"]
        repaired += 1
    tanks = loaded.get("tank_states")
    if "tank_states" in loaded and not isinstance(tanks, dict):
        del loaded["tank_states"]
        repaired += 1
    elif isinstance(tanks, dict):
        for entity in list(tanks):
            if not isinstance(tanks[entity], dict):
                del tanks[entity]
                repaired += 1
            else:
                repaired += _sanitize_tank_state(tanks[entity])
    if repaired:
        _LOGGER.warning("Repaired %d invalid value(s) in the stored Vacuum Water Monitor data; "
                        "the rest was kept", repaired)
    return loaded


class VacuumWaterStorage:
    """Thin async wrapper around Home Assistant storage."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Bind storage to a Home Assistant instance."""
        self.hass = hass
        self._store: Store[dict[str, Any]] = _ReportingStore(
            hass, STORAGE_VERSION, STORAGE_KEY, minor_version=STORAGE_MINOR_VERSION
        )
        self._store._vwm_owner = self
        self._lock = asyncio.Lock()
        self._data: dict[str, Any] | None = None
        self._retired_vacuum_ids: set[str] = set()
        self._identity_unavailable_ids: set[str] = set()
        # Process-local: an undo never survives a restart.
        self._undo: dict[str, dict[str, Any]] = {}
        self._dirty_undo: dict[str, dict[str, Any]] = {}
        self.undo_issued = 0
        if isinstance(getattr(hass, "data", None), dict):
            hass.data.setdefault(DOMAIN, {})["_active_storage"] = self

    async def async_rename_vacuum(self, old: str, new: str) -> bool:
        """Apply an authoritative registry rename as a single Store write."""
        if not (old.startswith("vacuum.") and new.startswith("vacuum.")) or old == new:
            return False
        async with self._lock:
            data = await self._ensure_loaded_locked()
            candidate = deepcopy(data)
            try:
                _move_vacuum_references(candidate, old, new)
            except ValueError as err:
                _LOGGER.warning("Vacuum rename conflict %s -> %s: %s", old, new, err)
                return False
            identities = candidate.get("registry_identities")
            if isinstance(identities, dict) and old in identities:
                identities[new] = identities.pop(old)
            await self._store.async_save(candidate)
            self._data = candidate
            self._retired_vacuum_ids.add(old)
            self._retired_vacuum_ids.discard(new)
            return True

    def _carry_reinstalled_identities(self, previous: dict[str, Any], current: dict[str, list[str]]) -> dict[str, Any]:
        """The robot's integration was removed and added again (audit J4 R1).

        Same platform and unique_id, but the recorded config entry no longer
        exists: that is the same robot with a new entry, not a different one.
        Only a unique match is carried; while the old entry still exists the
        identities stay different and the history stays held.
        """
        entries = getattr(getattr(self.hass, "config_entries", None), "async_get_entry", None)
        if not callable(entries):
            return previous
        by_unique: dict[tuple[str, str], list[str]] = {}
        for entity, identity in current.items():
            if isinstance(identity, list) and len(identity) == 3:
                by_unique.setdefault((identity[0], identity[1]), []).append(entity)
        carried = dict(previous)
        for entity, identity in previous.items():
            if not (isinstance(identity, list) and len(identity) == 3 and all(isinstance(part, str) for part in identity)):
                continue
            if not identity[2] or entries(identity[2]) is not None:
                continue
            matches = by_unique.get((identity[0], identity[1]), [])
            if len(matches) == 1 and current[matches[0]] != identity:
                carried[entity] = list(current[matches[0]])
                _LOGGER.info("Vacuum %s: its integration was added again; history follows the same robot", entity)
        return carried

    async def async_reconcile_registry(self, current: dict[str, list[str]]) -> None:
        """Reconcile only unique, previously recorded registry identities."""
        async with self._lock:
            data = await self._ensure_loaded_locked()
            candidate = deepcopy(data)
            previous = candidate.get("registry_identities") or {}
            if not isinstance(previous, dict):
                previous = {}
            previous = self._carry_reinstalled_identities(previous, current)
            for entity in candidate.get("tank_states", {}):
                if entity not in current and entity not in previous:
                    _LOGGER.warning("Vacuum history %s has no recorded registry identity; a rename cannot be reconciled automatically", entity)
            reverse: dict[tuple[str, ...], list[str]] = {}
            for entity, identity in current.items():
                reverse.setdefault(tuple(identity), []).append(entity)
            previous_reverse: dict[tuple[str, ...], list[str]] = {}
            for entity, identity in previous.items():
                if isinstance(identity, list) and len(identity) == 3 and all(isinstance(part, str) for part in identity):
                    previous_reverse.setdefault(tuple(identity), []).append(entity)
            retired = []
            unresolved = {}
            orphan_sources = candidate.setdefault("identity_orphan_sources", {})
            ambiguous = candidate.setdefault("ambiguous_vacuum_identities", {})
            for source, target in (candidate.get("vacuum_aliases") or {}).items():
                original_identity = previous.get(target) or current.get(target)
                if source in current and original_identity and current[source] != original_identity:
                    ambiguous.setdefault(source, original_identity)
            def hold_for_identity(old: str, identity: list[str]) -> None:
                marker = "vacuum.vwm_unresolved_" + hashlib.sha256(repr(identity).encode()).hexdigest()[:16]
                if marker in current or marker in orphan_sources:
                    raise ValueError("Vacuum identity conflict cannot be isolated safely")
                _move_vacuum_references(candidate, old, marker)
                candidate.get("vacuum_aliases", {}).pop(old, None)
                orphan_sources[marker] = old
                unresolved[marker] = identity
                _LOGGER.warning("Vacuum identity conflict for %s: previous history is held until its registry identity returns", old)
            # Vacate every reused id before attempting any recovery. Otherwise
            # an old occupant's origin can block a returning identity forever.
            reused = set()
            for old, identity in previous.items():
                if old in current and current[old] != identity:
                    if not (isinstance(identity, list) and len(identity) == 3 and all(isinstance(part, str) for part in identity)):
                        raise ValueError("Vacuum identity conflict cannot be isolated safely")
                    ambiguous.setdefault(old, identity)
                    hold_for_identity(old, identity)
                    reused.add(old)
            work = {**{old: identity for old, identity in previous.items() if old not in reused}, **unresolved}
            unresolved = {}
            previous_reverse = {}
            for entity, identity in work.items():
                if isinstance(identity, list) and len(identity) == 3 and all(isinstance(part, str) for part in identity):
                    previous_reverse.setdefault(tuple(identity), []).append(entity)
            for old, identity in work.items():
                if current.get(old) == identity:
                    continue
                if not (isinstance(identity, list) and len(identity) == 3 and all(isinstance(part, str) for part in identity)):
                    unresolved[old] = identity
                    continue
                matches = reverse.get(tuple(identity), [])
                if len(matches) != 1 or len(previous_reverse.get(tuple(identity), [])) != 1:
                    unresolved[old] = identity
                    continue
                new = matches[0]
                try:
                    _move_vacuum_references(candidate, old, new)
                except ValueError as err:
                    _LOGGER.warning("Vacuum rename conflict %s -> %s: %s", old, new, err)
                    unresolved[old] = identity
                    continue
                if old in orphan_sources:
                    candidate.get("vacuum_aliases", {}).pop(old, None)
                    orphan_sources.pop(old, None)
                retired.append(old)
            candidate["registry_identities"] = {**unresolved, **current}
            for entity, identity in list(ambiguous.items()):
                if identity is not None and entity in current and current[entity] == identity:
                    ambiguous.pop(entity)
            origins = candidate.setdefault("entity_origins", {})
            candidate["identity_unavailable_origins"] = sorted(
                str(origins.get(entity, entity)) for entity in unresolved if entity not in orphan_sources
            )
            for entity, identity in current.items():
                if entity in origins:
                    continue
                if entity in origins.values():
                    digest = hashlib.sha256("|".join(identity).encode()).hexdigest()[:10]
                    origins[entity] = entity + "_" + digest
            aliases = candidate.get("vacuum_aliases")
            if isinstance(aliases, dict):
                for entity in current:
                    aliases.pop(entity, None)
            if candidate != data:
                await self._store.async_save(candidate)
                self._data = candidate
            self._retired_vacuum_ids.update(retired)
            self._retired_vacuum_ids.difference_update(current)
            self._identity_unavailable_ids = {entity for entity in unresolved if entity not in orphan_sources}

    async def async_load(self) -> dict[str, Any]:
        """Load storage, creating the default shape when absent."""
        async with self._lock:
            if self._data is None:
                loaded = _sanitize_loaded(await self._store.async_load())
                self._data = _default_state()
                self._deep_merge(self._data, loaded)
            return deepcopy(self._data)

    async def async_get_state(self) -> dict[str, Any]:
        """Return product state without internal registry identity keys."""
        data = await self.async_load()
        return _public_state(data)

    async def async_get_settings(self) -> dict[str, Any]:
        """Return persisted settings."""
        return (await self.async_get_state())["settings"]

    async def async_get_access_policy(self) -> dict[str, Any]:
        """Read only access rules; do not copy measurement banks per check."""
        async with self._lock:
            data = await self._ensure_loaded_locked()
            settings = data.get("settings") or {}
            return deepcopy(settings["feature_access"] if "feature_access" in settings else {"schema": 1, "features": {}})

    async def async_set_settings(self, patch: dict[str, Any], *, partial: bool = False, expected: dict[str, Any] | None = None,
                                 import_missing: bool = False) -> dict[str, Any]:
        """Apply a shallow settings patch.

        Empty-list patches are refused to protect user data from accidental
        frontend initialization writes, matching the v5 sentence-manager guard.
        """
        if not isinstance(patch, dict):
            raise ValueError("settings patch must be an object")
        if "split_measurements" in patch:
            raise ValueError("Split measurements can only be recorded from a completed cycle")
        if "community_sharing" in patch or "community_sharing_internal" in patch:
            raise ValueError("Community sharing consent can only be changed via its dedicated endpoint")

        async with self._lock:
            data = await self._ensure_loaded_locked()
            settings = data["settings"]
            visible_settings = _public_state(data)["settings"] if expected is not None else settings
            if expected is not None and any(visible_settings.get(key) != value for key, value in expected.items()):
                raise ValueError("Settings changed in another card; refresh and retry")
            clean: dict[str, Any] = {}
            for key, value in patch.items():
                if (
                    isinstance(value, list)
                    and not value
                    and isinstance(settings.get(key), list)
                    and settings.get(key)
                ):
                    _LOGGER.warning("Refusing empty-list settings patch for %s", key)
                    continue
                clean[str(key)] = deepcopy(value)
            hidden = set((data.get("identity_orphan_sources") or {}).keys())
            if hidden and not partial:
                for key in _VACUUM_KEYED_SETTINGS:
                    if isinstance(clean.get(key), dict) and isinstance(settings.get(key), dict):
                        clean[key].update({k: deepcopy(v) for k, v in settings[key].items() if k in hidden})
                for key in ("configured_devices", "user_devices"):
                    if isinstance(clean.get(key), list) and isinstance(settings.get(key), list):
                        clean[key].extend(deepcopy(item) for item in settings[key]
                                          if isinstance(item, dict) and item.get("vacuum_entity") in hidden)
                if isinstance(clean.get("robot_links"), dict) and isinstance(settings.get("robot_links"), dict):
                    clean["robot_links"].update({k: v for k, v in settings["robot_links"].items()
                        if k in hidden or (isinstance(v, str) and v in hidden)})
                if isinstance(clean.get("custom_calibration"), dict) and isinstance(settings.get("custom_calibration"), dict):
                    clean["custom_calibration"].update({k: deepcopy(v) for k, v in settings["custom_calibration"].items()
                        if k in hidden or any(k == "entity:" + item for item in hidden)})
            aliases = data.get("vacuum_aliases") or {}
            ambiguous = data.get("ambiguous_vacuum_identities") or {}
            for key in ("configured_devices", "user_devices"):
                if isinstance(clean.get(key), list) and any(
                    isinstance(item, dict) and isinstance(item.get("vacuum_entity"), str)
                    and item["vacuum_entity"] in ambiguous
                    for item in clean[key]
                ):
                    raise ValueError("A configured vacuum ID was reused; update this card's robot selection")
            if self.hass is not None and aliases:
                from homeassistant.helpers import entity_registry as er
                registry = er.async_get(self.hass)
                for key in ("configured_devices", "user_devices"):
                    if not isinstance(clean.get(key), list):
                        continue
                    for item in clean[key]:
                        if not isinstance(item, dict):
                            continue
                        old = item.get("vacuum_entity")
                        if not isinstance(old, str):
                            continue
                        target = aliases.get(old)
                        if target and registry.async_get(old) is None:
                            if registry.async_get(target) is None:
                                raise ValueError("Renamed vacuum is not present in the entity registry")
                            item["vacuum_entity"] = target
            if import_missing:
                clean = _yaml_import_patch(settings, clean)
                if not clean:
                    return _public_state(data)["settings"]
                partial = True
            if partial:
                for key in ("configured_devices", "user_devices"):
                    if key not in clean:
                        continue
                    if not isinstance(clean[key], list):
                        raise ValueError("Device updates must be a list")
                    current = deepcopy(settings.get(key) or [])
                    for item in clean[key]:
                        if not isinstance(item, dict) or not isinstance(item.get("vacuum_entity"), str):
                            raise ValueError("Each device update needs a vacuum entity")
                        entity = item["vacuum_entity"]
                        index = next((i for i, old in enumerate(current)
                                      if isinstance(old, dict) and old.get("vacuum_entity") == entity), None)
                        if index is None:
                            current.append(item)
                        else:
                            previous = current[index]
                            merged = {**previous, **item}
                            old_provenance = previous.get("config_provenance")
                            new_provenance = item.get("config_provenance")
                            old_fields = old_provenance.get("authored_fields", []) if isinstance(old_provenance, dict) else []
                            new_fields = new_provenance.get("authored_fields", []) if isinstance(new_provenance, dict) else []
                            old_fields = old_fields if isinstance(old_fields, list) else []
                            new_fields = new_fields if isinstance(new_fields, list) else []
                            if old_fields or new_fields:
                                merged["config_provenance"] = {**(old_provenance if isinstance(old_provenance, dict) else {}), **(new_provenance if isinstance(new_provenance, dict) else {}), "authored_fields": list(dict.fromkeys(
                                    field for field in [*old_fields, *new_fields] if isinstance(field, str)))}
                            current[index] = merged
                    clean[key] = current
                for key in ("robot_links", "custom_calibration", "signal_overrides", "refill_config", "sessions", "device_options"):
                    if key not in clean:
                        continue
                    if not isinstance(clean[key], dict):
                        raise ValueError("Per-device updates must be an object")
                    merged = deepcopy(settings.get(key) or {})
                    for entity, value in clean[key].items():
                        if key == "robot_links":
                            if not isinstance(entity, str) or not entity.startswith("vacuum.") or len(entity) <= 7:
                                raise ValueError("Select a vacuum entity")
                            if value not in (None, "distinct") and (not isinstance(value, str) or not value.startswith("vacuum.") or len(value) <= 7):
                                raise ValueError("Select a vacuum entity")
                            if value == entity:
                                raise ValueError("A robot cannot duplicate itself")
                        if value is None:
                            merged.pop(entity, None)
                        elif key == "device_options" and isinstance(value, dict):
                            from .device_options import merge_options
                            entry = merge_options(dict(merged.get(entity) or {}), value)
                            if entry:
                                merged[entity] = entry
                            else:
                                merged.pop(entity, None)
                        elif key in ("custom_calibration", "signal_overrides", "refill_config") and isinstance(value, dict):
                            entry = deepcopy(merged.get(entity) or {})
                            if not isinstance(entry, dict):
                                entry = {}
                            for field, update in value.items():
                                if update is None:
                                    entry.pop(field, None)
                                elif key == "custom_calibration" and field == "usage_ml_per_m2" and isinstance(update, dict):
                                    entry[field] = {**(entry.get(field) or {}), **update}
                                else:
                                    entry[field] = update
                            if entry:
                                merged[entity] = entry
                            else:
                                merged.pop(entity, None)
                        else:
                            merged[entity] = value
                    clean[key] = merged
            updated_settings = {**settings, **clean}
            if any(key in clean for key in THRESHOLD_KEYS):
                validate_threshold_settings(updated_settings)
            # Publish the entire patch only after validation and persistence succeed.
            updated_data = {**data, "settings": updated_settings}
            if "feature_access" in clean:
                # An administrator configured access: from now on the rules decide.
                updated_data.pop(ACCESS_UNCONFIGURED_KEY, None)
            await self._store.async_save(updated_data)
            self._data = updated_data
            return _public_state(updated_data)["settings"]

    async def async_replace_settings_key(self, key: str, value: Any) -> None:
        """Replace one settings key, bypassing the empty-list guard.

        Only for explicit migrations (e.g. pruning ghost configured_devices);
        regular writes must go through async_set_settings.
        """
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            hidden = set((data.get("identity_orphan_sources") or {}).keys())
            if key in ("configured_devices", "user_devices") and isinstance(value, list) and hidden:
                value = [*value, *(deepcopy(item) for item in data["settings"].get(key, [])
                                  if isinstance(item, dict) and item.get("vacuum_entity") in hidden)]
            data["settings"][str(key)] = deepcopy(value)
            await self._store.async_save(data)
            self._data = data

    async def async_remove_user_device(self, vacuum_entity: str) -> dict[str, Any]:
        """Remove just one device from the latest settings under the Store lock."""
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            hidden = set((data.get("identity_orphan_sources") or {}).keys())
            data["settings"]["user_devices"] = [item for item in data["settings"].get("user_devices") or []
                if not (isinstance(item, dict) and item.get("vacuum_entity") == vacuum_entity
                        and vacuum_entity not in hidden)]
            await self._store.async_save(data)
            self._data = data
            return _public_state(data)["settings"]

    async def async_get_tank_state(self, vacuum_entity: str) -> dict[str, Any]:
        """Return one vacuum tank state."""
        data = await self.async_load()
        return deepcopy(
            data["tank_states"].get(vacuum_entity, self.default_tank_state())
        )

    async def async_set_tank_state(
        self, vacuum_entity: str, tank_state: dict[str, Any]
    ) -> None:
        """Persist one vacuum tank state."""
        if not vacuum_entity:
            raise ValueError("vacuum_entity is required")
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            data["tank_states"][vacuum_entity] = deepcopy(tank_state)
            await self._store.async_save(data)
            self._data = data

    async def async_set_tank_states(
        self,
        tank_states: dict[str, dict[str, Any]],
        *,
        expected_reset_ts: dict[str, Any] | None = None,
        delay_seconds: float | None = None,
        persist: bool = True,
        expected_action_seq: dict[str, Any] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Persist tick results; never overwrite a refill recorded meanwhile.

        ``persist=False`` updates only the in-memory Store data (a pass that
        changed nothing but its tick timestamp); the next real write, or a
        pending delayed write, carries it to disk.

        A tick computes from a snapshot. When a refill was recorded after that
        snapshot (``last_reset_ts`` changed), its result is dropped and the next
        pass starts from the refilled state. Returns the states actually written.
        """
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            written: dict[str, dict[str, Any]] = {}
            for vacuum_entity, tank_state in tank_states.items():
                if vacuum_entity in self._retired_vacuum_ids or vacuum_entity in self._identity_unavailable_ids:
                    continue
                if expected_reset_ts is not None and vacuum_entity in expected_reset_ts:
                    current = data["tank_states"].get(vacuum_entity) or {}
                    if int(current.get("last_reset_ts") or 0) != int(expected_reset_ts[vacuum_entity] or 0):
                        continue
                # Tank empty, or an undo, recorded while this pass computed.
                # The same for Emptied (the dirty-water tank).
                if expected_action_seq is not None and vacuum_entity in expected_action_seq:
                    current = data["tank_states"].get(vacuum_entity) or {}
                    if action_seq(current) != int(expected_action_seq[vacuum_entity] or 0):
                        continue
                data["tank_states"][vacuum_entity] = deepcopy(tank_state)
                written[vacuum_entity] = deepcopy(tank_state)
            if written and persist:
                await self._save_locked(data, delay_seconds)
            if written:
                self._data = data
            return written

    async def _save_locked(self, data: dict[str, Any], delay_seconds: float | None = None) -> None:
        """Write now, or coalesce frequent event-driven writes (flushed on shutdown)."""
        delay_save = getattr(self._store, "async_delay_save", None)
        if delay_seconds and callable(delay_save):
            delay_save(lambda: self._data, delay_seconds)
            return
        await self._store.async_save(data)

    async def async_reset_tank(
        self, vacuum_entity: str, when_iso: str, when_ts: int, source: str = "card"
    ) -> dict[str, Any]:
        """Mark one tank refilled and return the new tank state."""
        if not vacuum_entity.startswith("vacuum.") or len(vacuum_entity) <= 7:
            raise ValueError("Select a vacuum entity")
        if source not in REFILL_SOURCES:
            raise ValueError("Unknown refill source")
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            state = self.default_tank_state()
            state.update(data["tank_states"].get(vacuum_entity) or {})
            # A second report of the same physical refill (a double press, the
            # button after the dock already cleared) must not erase the water
            # counted in between or add a second history entry. The tick applies
            # the same window to lid and button entities.
            before = deepcopy(state)
            previous_reset = int(state.get("last_reset_ts") or 0)
            if (state.get("initialized") and not state.get("water_empty_active")
                    and 0 <= when_ts - previous_reset <= USER_REFILL_DEDUPE_SECONDS * 1000):
                if confirm_same_refill(state, source):
                    self._remember_undo(vacuum_entity, "refill", before, state)
                    data["tank_states"][vacuum_entity] = state
                    await self._store.async_save(data)
                    self._data = data
                    return deepcopy(state)
                if not state.get("accounting_incomplete"):
                    return deepcopy(state)
            # A refill starts a new baseline; it is not a signal gap.
            practice = data["settings"].get("refill_settings", {}).get(vacuum_entity, {}).get("full_refill_practice_confirmed") is True
            apply_refill(state, when_ts, source, rebaseline=True, full_practice_confirmed=practice)
            state["last_reset_iso"] = when_iso
            self._remember_undo(vacuum_entity, "refill", before, state)
            data["tank_states"][vacuum_entity] = state
            await self._store.async_save(data)
            self._data = data
            return deepcopy(state)

    async def async_not_a_refill(self, vacuum_entity: str) -> dict[str, Any]:
        """Take back an unconfirmed automatic refill (lid peek, tank washed). Undo for 30 s."""
        if not isinstance(vacuum_entity, str) or not vacuum_entity.startswith("vacuum.") or len(vacuum_entity) <= 7:
            raise ValueError("Select a vacuum entity")
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            state = self.default_tank_state()
            state.update(data["tank_states"].get(vacuum_entity) or {})
            before = deepcopy(state)
            if not revert_unconfirmed_refill(state):
                raise ValueError("No unconfirmed refill to take back")
            self._remember_undo(vacuum_entity, "not_refill", before, state)
            data["tank_states"][vacuum_entity] = state
            await self._store.async_save(data)
            self._data = data
            return deepcopy(state)

    async def async_mark_empty(self, vacuum_entity: str) -> dict[str, Any]:
        """The user reports the tracked tank empty; the next tick anchors it."""
        if not isinstance(vacuum_entity, str) or not vacuum_entity.startswith("vacuum.") or len(vacuum_entity) <= 7:
            raise ValueError("Select a vacuum entity")
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            state = self.default_tank_state()
            state.update(data["tank_states"].get(vacuum_entity) or {})
            if state.get("water_empty_active") or state.get("user_empty_active"):
                return deepcopy(state)  # already empty until the next refill
            before = deepcopy(state)
            state["user_empty_active"] = True
            self._remember_undo(vacuum_entity, "empty", before, state)
            data["tank_states"][vacuum_entity] = state
            await self._store.async_save(data)
            self._data = data
            return deepcopy(state)

    def _remember_undo(self, vacuum_entity: str, kind: str, before: dict[str, Any], after: dict[str, Any]) -> None:
        """Keep the state before a manual action so the card can undo it.

        ``manual_action_seq`` changes with every manual action and every undo, so
        an undo only applies to the action it was offered for, and a tick that
        started before the action cannot write its stale result over it.
        """
        seq = int(before.get("manual_action_seq") or 0) + 1
        after["manual_action_seq"] = seq
        self.undo_issued += 1
        self._undo[vacuum_entity] = {
            "token": secrets.token_hex(8), "kind": kind, "seq": seq,
            "expires": time.monotonic() + UNDO_WINDOW_SECONDS + _UNDO_GRACE_SECONDS,
            "before": deepcopy(before),
            "after_reset_ts": int(after.get("last_reset_ts") or 0),
            "after_used_ml": after.get("used_ml"),
            "dirty_undo_at_action": deepcopy(self._dirty_undo.get(vacuum_entity)),
        }

    def undo_offer(self, vacuum_entity: str) -> dict[str, Any] | None:
        """The undo the card may show for this robot's latest manual action."""
        entry = self._undo.get(vacuum_entity)
        if not entry or entry["expires"] <= time.monotonic():
            return None
        return {"token": entry["token"], "kind": entry["kind"], "seconds": UNDO_WINDOW_SECONDS}

    async def async_undo(self, vacuum_entity: str, token: str) -> tuple[str, dict[str, Any]]:
        """Restore the tank state from before Refilled or Tank empty.

        The whole tank state is restored, so a calibration sample learned from a
        tank marked empty is removed again, and so is the refill record.
        Refused when the robot used water after a refill, when another refill or
        manual action happened since, or when the offer expired.
        """
        async with self._lock:
            dirty = self._dirty_undo.get(vacuum_entity)
            if dirty and isinstance(token, str) and secrets.compare_digest(dirty["token"], token):
                return await self._undo_dirty_locked(vacuum_entity, dirty)
            entry = self._undo.get(vacuum_entity)
            if not entry or not isinstance(token, str) or not secrets.compare_digest(entry["token"], token):
                raise ValueError("undo_unavailable")
            if entry["expires"] <= time.monotonic():
                self._undo.pop(vacuum_entity, None)
                raise ValueError("undo_expired")
            data = deepcopy(await self._ensure_loaded_locked())
            current = data["tank_states"].get(vacuum_entity) or {}
            changed = (int(current.get("manual_action_seq") or 0) != entry["seq"]
                       or int(current.get("last_reset_ts") or 0) != entry["after_reset_ts"])
            if entry["kind"] == "refill" and not changed:
                used_now, used_then = current.get("used_ml"), entry["after_used_ml"]
                changed = (isinstance(used_now, (int, float)) and isinstance(used_then, (int, float))
                           and used_now > used_then + 0.5)
            if changed:
                self._undo.pop(vacuum_entity, None)
                raise ValueError("undo_changed")
            restored = deepcopy(entry["before"])
            restored["manual_action_seq"] = entry["seq"] + 1
            # The dirty tank has its own action and its own undo.
            for key in (DIRTY_TANK_KEY, DIRTY_ACTION_SEQ_KEY):
                restored.pop(key, None)
                if key in current:
                    restored[key] = deepcopy(current[key])
            # Refilled cleared the held phase and its dirty boundaries. Undo
            # restores that phase, while independent dirty actions stay current.
            if entry["kind"] == "refill" and isinstance(restored.get(DIRTY_TANK_KEY), dict):
                old_dirty = entry["before"].get(DIRTY_TANK_KEY)
                dirty_count = restored[DIRTY_TANK_KEY]
                held = phase_snapshot(entry["before"].get("sequential_phase"))
                if any(held.values()):
                    dirty_offer = self._dirty_undo.get(vacuum_entity)
                    active_new_cycle = (dirty_offer is not None
                                        and dirty_offer.get("seq") == current.get(DIRTY_ACTION_SEQ_KEY)
                                        and current.get(DIRTY_ACTION_SEQ_KEY) != entry["before"].get(DIRTY_ACTION_SEQ_KEY))
                    same_cycle = (not active_new_cycle and isinstance(old_dirty, dict)
                                  and old_dirty.get("emptied_ts") == dirty_count.get("emptied_ts"))
                    prior_offer = entry.get("dirty_undo_at_action")
                    prior_cycle = prior_offer.get("before") if prior_offer else None
                    undone_dirty = (dirty_offer is None and isinstance(prior_cycle, dict)
                                    and current.get(DIRTY_ACTION_SEQ_KEY) == prior_offer.get("seq", 0) + 1
                                    and prior_cycle.get("emptied_ts") == dirty_count.get("emptied_ts"))
                    boundary_cycle = prior_cycle if undone_dirty else old_dirty if same_cycle else None
                    dirty_count["phase_excluded"] = deepcopy(
                        boundary_cycle.get("phase_excluded", {"pending": 0.0, "candidate": 0.0})
                        if boundary_cycle is not None else held)
                    if same_cycle and "undo_phase_excluded" in old_dirty:
                        dirty_count["undo_phase_excluded"] = deepcopy(old_dirty["undo_phase_excluded"])
                    previous = dirty_offer.get("before") if active_new_cycle else None
                    if isinstance(previous, dict) and "undo_phase_excluded" in dirty_count:
                        same_previous = (isinstance(old_dirty, dict)
                                         and previous.get("emptied_ts") == old_dirty.get("emptied_ts"))
                        dirty_count["undo_phase_excluded"] = deepcopy(
                            old_dirty.get("phase_excluded", {"pending": 0.0, "candidate": 0.0})
                            if same_previous else held)
            data["tank_states"][vacuum_entity] = restored
            await self._store.async_save(data)
            self._data = data
            self._undo.pop(vacuum_entity, None)
            return entry["kind"], deepcopy(restored)

    async def async_mark_dirty_emptied(self, vacuum_entity: str, when_ts: int, source: str) -> dict[str, Any]:
        """The user emptied the dirty-water tank: count from zero. Undo for 30 s."""
        if not isinstance(vacuum_entity, str) or not vacuum_entity.startswith("vacuum.") or len(vacuum_entity) <= 7:
            raise ValueError("Select a vacuum entity")
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            state = self.default_tank_state()
            state.update(data["tank_states"].get(vacuum_entity) or {})
            before = deepcopy(state.get(DIRTY_TANK_KEY))
            if (before and not before.get("used_ml") and not before.get("incomplete")
                    and 0 <= when_ts - before["emptied_ts"] <= USER_REFILL_DEDUPE_SECONDS * 1000):
                return deepcopy(state)  # a second press for the same emptied tank
            seq = int(state.get(DIRTY_ACTION_SEQ_KEY) or 0) + 1
            state[DIRTY_TANK_KEY] = new_count(when_ts, source)
            state[DIRTY_TANK_KEY]["phase_excluded"] = phase_snapshot(state.get("sequential_phase"))
            if before is not None:
                state[DIRTY_TANK_KEY]["undo_phase_excluded"] = deepcopy(
                    before.get("phase_excluded") or {"pending": 0.0, "candidate": 0.0})
            state[DIRTY_ACTION_SEQ_KEY] = seq
            data["tank_states"][vacuum_entity] = state
            await self._store.async_save(data)
            self._data = data
            self._dirty_undo[vacuum_entity] = {
                "token": secrets.token_hex(8), "seq": seq, "before": before,
                "expires": time.monotonic() + UNDO_WINDOW_SECONDS + _UNDO_GRACE_SECONDS}
            return deepcopy(state)

    def dirty_undo_offer(self, vacuum_entity: str) -> dict[str, Any] | None:
        """The undo the card may show for the last Emptied."""
        entry = self._dirty_undo.get(vacuum_entity)
        if not entry or entry["expires"] <= time.monotonic():
            return None
        return {"token": entry["token"], "kind": "dirty_emptied", "seconds": UNDO_WINDOW_SECONDS}

    async def _undo_dirty_locked(self, vacuum_entity: str, entry: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Take Emptied back; water counted since then is added to the earlier count."""
        self._dirty_undo.pop(vacuum_entity, None)
        if entry["expires"] <= time.monotonic():
            raise ValueError("undo_expired")
        data = deepcopy(await self._ensure_loaded_locked())
        state = data["tank_states"].get(vacuum_entity) or {}
        if int(state.get(DIRTY_ACTION_SEQ_KEY) or 0) != entry["seq"]:
            raise ValueError("undo_changed")
        since = state.pop(DIRTY_TANK_KEY, None) or {}
        if entry["before"] is not None:
            state[DIRTY_TANK_KEY] = deepcopy(entry["before"])
            # Restore what this cycle excluded but the previous cycle would have counted.
            correction = (float(since.get("phase_excluded_settled") or 0)
                          - float(since.get("undo_phase_excluded_settled") or 0))
            add_water(state, float(since.get("used_ml") or 0) + correction)
            if "undo_phase_excluded" in since:
                state[DIRTY_TANK_KEY]["phase_excluded"] = since["undo_phase_excluded"]
            if since.get("incomplete") is True:
                state[DIRTY_TANK_KEY]["incomplete"] = True
        state[DIRTY_ACTION_SEQ_KEY] = entry["seq"] + 1
        data["tank_states"][vacuum_entity] = state
        try:
            await self._store.async_save(data)
        except BaseException:
            self._dirty_undo[vacuum_entity] = entry  # nothing was changed: it can be tried again
            raise
        self._data = data
        return "dirty_emptied", deepcopy(state)

    async def async_set_refill_settings(
        self,
        vacuum_entity: str,
        *,
        auto_refill: bool | None,
        button_entity: str | None,
        lid_entity: str | None,
        full_refill_practice_confirmed: bool | None = None,
    ) -> dict[str, Any]:
        """Replace one vacuum's refill choices and return all settings."""
        if not isinstance(vacuum_entity, str) or not vacuum_entity.startswith("vacuum.") or len(vacuum_entity) <= 7:
            raise ValueError("Select a vacuum entity")
        if auto_refill is not None and not isinstance(auto_refill, bool):
            raise ValueError("auto_refill must be true, false or null")
        if button_entity is not None and (
            not isinstance(button_entity, str) or not button_entity.startswith(("input_button.", "button."))
        ):
            raise ValueError("Refill button must be an input_button or button entity")
        if lid_entity is not None and (
            not isinstance(lid_entity, str) or not lid_entity.startswith("binary_sensor.")
        ):
            raise ValueError("Tank lid sensor must be a binary_sensor entity")
        if full_refill_practice_confirmed is not None and type(full_refill_practice_confirmed) is not bool:
            raise ValueError("Confirm full refill practice with true or false")
        entry = {
            key: value
            for key, value in (("auto_refill", auto_refill), ("button_entity", button_entity), ("lid_entity", lid_entity))
            if value is not None
        }
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            settings = data["settings"]
            all_settings = dict(settings.get("refill_settings") or {})
            previous = all_settings.get(vacuum_entity) or {}
            if full_refill_practice_confirmed is not None:
                entry["full_refill_practice_confirmed"] = full_refill_practice_confirmed
            elif "full_refill_practice_confirmed" in previous:
                entry["full_refill_practice_confirmed"] = previous["full_refill_practice_confirmed"]
            if entry:
                all_settings[vacuum_entity] = entry
            else:
                all_settings.pop(vacuum_entity, None)
            settings["refill_settings"] = all_settings
            await self._store.async_save(data)
            self._data = data
            return _public_state(data)["settings"]

    async def async_rename_bound_entity(self, old: str, new: str) -> bool:
        """Follow an entity_id rename of a bound lid/button or a hand-assigned signal (audit J4 R2)."""
        if not (isinstance(old, str) and isinstance(new, str) and old and new and old != new):
            return False
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            settings = data["settings"]
            changed = False
            for vacuum, choices in (settings.get("refill_settings") or {}).items():
                if not isinstance(choices, dict):
                    continue
                for key in ("lid_entity", "button_entity"):
                    if choices.get(key) == old:
                        choices[key] = new
                        changed = True
            for vacuum, roles in (settings.get("signal_overrides") or {}).items():
                if not isinstance(roles, dict):
                    continue
                for role, entity in list(roles.items()):
                    if entity == old:
                        roles[role] = new
                        changed = True
            if changed:
                await self._store.async_save(data)
                self._data = data
            return changed

    async def async_set_notification_settings(self, value: dict[str, Any]) -> dict[str, Any]:
        """Replace the notification settings (validated); returns the public settings."""
        clean = validate_notification_settings(value)
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            data["settings"]["notifications"] = clean
            await self._store.async_save(data)
            self._data = data
            return _public_state(data)["settings"]

    async def async_get_notification_state(self) -> dict[str, Any]:
        """Per-robot notification memory: which events were sent for the current tank."""
        async with self._lock:
            data = await self._ensure_loaded_locked()
            return deepcopy(data.get(NOTIFICATION_STATE_KEY) or {})

    async def async_set_notification_state(self, vacuum_entity: str, value: dict[str, Any] | None) -> None:
        """Remember sent events; saved at once so a restart never repeats them."""
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            states = dict(data.get(NOTIFICATION_STATE_KEY) or {})
            if value is None:
                states.pop(vacuum_entity, None)
            else:
                states[vacuum_entity] = deepcopy(value)
            data[NOTIFICATION_STATE_KEY] = states
            await self._store.async_save(data)
            self._data = data

    async def async_confirm_full_refill_practice(self, vacuum_entity: str) -> dict[str, Any]:
        """"I always refill to full": keep the other refill choices and confirm the current dock refill."""
        if not isinstance(vacuum_entity, str) or not vacuum_entity.startswith("vacuum.") or len(vacuum_entity) <= 7:
            raise ValueError("Select a vacuum entity")
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            all_settings = dict(data["settings"].get("refill_settings") or {})
            all_settings[vacuum_entity] = {**(all_settings.get(vacuum_entity) or {}), "full_refill_practice_confirmed": True}
            data["settings"]["refill_settings"] = all_settings
            state = data["tank_states"].get(vacuum_entity)
            confirmed = False
            if isinstance(state, dict):
                state = deepcopy(state)
                confirmed = confirm_by_declared_practice(state)
                if confirmed:
                    data["tank_states"][vacuum_entity] = state
            await self._store.async_save(data)
            self._data = data
            public = _public_state(data)
            return {"settings": public["settings"], "state": deepcopy(data["tank_states"].get(vacuum_entity)),
                    "refill_confirmed": confirmed}

    async def async_set_device_options(self, vacuum_entity: str, patch: dict[str, Any]) -> dict[str, Any]:
        """Validate and store one robot's options; return all settings."""
        from .device_options import merge_options

        if not isinstance(vacuum_entity, str) or not vacuum_entity.startswith("vacuum.") or len(vacuum_entity) <= 7:
            raise ValueError("Select a vacuum entity")
        if not isinstance(patch, dict):
            raise ValueError("Options must be an object")
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            settings = data["settings"]
            all_options = dict(settings.get("device_options") or {})
            merged = merge_options(dict(all_options.get(vacuum_entity) or {}), patch)
            if merged:
                all_options[vacuum_entity] = merged
            else:
                all_options.pop(vacuum_entity, None)
            settings["device_options"] = all_options
            await self._store.async_save(data)
            self._data = data
            return _public_state(data)["settings"]

    async def async_set_robot_link(self, vacuum_entity: str, target: str | None) -> dict[str, Any]:
        """Record whether a (bridged) robot is the same as another one.

        ``target`` is the robot it duplicates, ``"distinct"`` for a separate
        robot, or ``None`` to forget the decision.
        """
        for entity in (vacuum_entity, target if target not in (None, "distinct") else None):
            if entity is not None and (not isinstance(entity, str) or not entity.startswith("vacuum.") or len(entity) <= 7):
                raise ValueError("Select a vacuum entity")
        if target == vacuum_entity:
            raise ValueError("A robot cannot duplicate itself")
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            settings = data["settings"]
            links = dict(settings.get("robot_links") or {})
            if target is None:
                links.pop(vacuum_entity, None)
            else:
                links[vacuum_entity] = target
            settings["robot_links"] = links
            await self._store.async_save(data)
            self._data = data
            return _public_state(data)["settings"]

    async def async_save_measurement(self, vacuum_entity, index, expected_ts, values):
        """Select and save a measured cycle under one lock; never retarget a stale UI."""
        from .calibration import select_recorded_cycle, build_local_measurement, fit_local_measurements
        from .profiles import _compatible_context
        if not isinstance(vacuum_entity, str) or not vacuum_entity.startswith("vacuum."):
            raise ValueError("Select a vacuum entity")
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            sessions = data["tank_states"].get(vacuum_entity, {}).get("automatic_sessions", [])
            session = select_recorded_cycle(sessions, index, expected_ts)
            origin, proven = measurement_identity(data, vacuum_entity)
            if "split_observation" in session:
                from .split_learning import resolve, _number
                observation = session["split_observation"]
                if not isinstance(values, dict) or not isinstance(observation, dict):
                    raise ValueError("Invalid split observation or measurement")
                volume, precision = values.get("observed_ml"), values.get("resolution_ml")
                if (values.get("boundaries_confirmed") is not True or values.get("uninterrupted") is not True
                        or values.get("instrument") not in {"graduated_jug", "scale_water", "flow_meter"}
                        or values.get("purpose") not in {"training", "validation"}
                        or not _number(volume, positive=True) or not _number(precision, positive=True)
                        or precision >= volume):
                    raise ValueError("Confirm full-to-full boundaries, instrument, purpose and measured volume")
                required = {"id", "identity", "quality", "area_m2", "wash_count"}
                if set(observation) != required:
                    raise ValueError("Incomplete recorded split observation")
                identity = observation.get("identity")
                quality = {"boundaries_confirmed": True, "uninterrupted": True,
                           "exposure_complete": True, "settings_constant": True, "same_reservoir": True,
                           "intervening_refill": False, "unmeasured_transfer": False}
                area, washes = observation.get("area_m2"), observation.get("wash_count")
                if (not isinstance(observation.get("id"), str) or not observation["id"]
                        or not isinstance(identity, dict) or identity.get("robot") not in proven
                        or any(not identity.get(k) for k in ("station", "reservoir", "floor_context", "wash_context"))
                        or observation.get("quality") != quality
                        or not _number(area) or not _number(washes) or not float(washes).is_integer()
                        or not (area or washes)):
                    raise ValueError("Recorded split observation is incomplete or invalid")
                sample = {**deepcopy(observation), "observed_ml": volume, "resolution_ml": precision,
                          "source": "measured_refill", "purpose": values["purpose"],
                          "instrument": values["instrument"], "identity_scope": origin,
                          "device_id": vacuum_entity, "session_ts": expected_ts}
                banks = deepcopy(data["settings"].get("split_measurements") or {})
                samples = list(banks.get(vacuum_entity) or [])
                legacy = (data["settings"].get("local_measurements") or {}).get(vacuum_entity) or []
                sensor_samples = data["tank_states"].get(vacuum_entity, {}).get("split_sensor_measurements") or []
                if any(isinstance(s, dict) and (s.get("id") == sample["id"] or s.get("session_ts") == expected_ts
                       or s.get("id") == "local." + str(expected_ts)) for s in [*samples, *legacy, *sensor_samples]):
                    raise ValueError("This cycle already has a measurement")
                if len(samples) >= 200:
                    raise ValueError("Measurement history is full; preserve/export it before collecting more")
                samples.append(sample)
                banks[vacuum_entity] = samples
                projected = [measurement_projection(s, origin, proven) for s in samples
                             if isinstance(s, dict) and measurement_belongs(s, origin, proven)]
                target = measurement_projection(sample, origin, proven)["identity"]
                rates = resolve([*projected, *sensor_samples], target)
                data["settings"]["split_measurements"] = banks
                await self._store.async_save(data)
                self._data = data
                return {"saved": True, "sample_count": len(projected), "split_calibration": rates}
            sample = build_local_measurement(session, values, vacuum_entity)
            sample["identity_scope"] = origin
            all_samples = deepcopy(data["settings"].get("local_measurements") or {})
            samples = list(all_samples.get(vacuum_entity) or [])
            split_samples = (data["settings"].get("split_measurements") or {}).get(vacuum_entity) or []
            if any(isinstance(s, dict) and s.get("session_ts") == expected_ts for s in split_samples):
                raise ValueError("This cycle already has a measurement")
            if any(s.get("id") == sample["id"] for s in samples):
                raise ValueError("This cycle already has a measurement; it cannot be both training and validation")
            if len(samples) >= 200:
                raise ValueError("Measurement history is full; preserve/export it before collecting more")
            samples.append(sample)
            all_samples[vacuum_entity] = samples
            # Other settings remain intact, and old context samples stay available.
            projected = [measurement_projection(s, origin, proven) for s in samples
                         if measurement_belongs(s, origin, proven)]
            target_context = measurement_projection(sample, origin, proven)["context"]
            from .context_identity import canonical_context
            matching = [s for s in projected if canonical_context(s.get("context")) == canonical_context(target_context)]
            fitted = fit_local_measurements(matching)
            profiles = deepcopy(data["settings"].get("consumption_calibrations") or {})
            if fitted:
                previous_profiles = profiles.get(vacuum_entity) or []
                if isinstance(previous_profiles, dict):
                    previous_profiles = [previous_profiles]
                profiles[vacuum_entity] = [p for p in previous_profiles
                    if isinstance(p, dict) and not (p.get("device_id") in proven
                        and all(p.get(key) == fitted.get(key) for key in ("kind", "scope", "method"))
                        and _compatible_context(p.get("context"), fitted["context"]))] + [fitted]
            data["settings"].update(local_measurements=all_samples, consumption_calibrations=profiles)
            await self._store.async_save(data)
            self._data = data
            return {"saved": True, "sample_count": len(matching), "calibration": deepcopy(fitted)}

    async def async_set_measurement_plan(self, vacuum_entity, plan):
        """Save prospective declarations without altering any recorded session."""
        from .calibration import validate_measurement_plan
        if not isinstance(vacuum_entity, str) or not vacuum_entity.startswith("vacuum."):
            raise ValueError("Select a vacuum entity")
        clean = validate_measurement_plan(plan)
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            plans = deepcopy(data["settings"].get("measurement_plans") or {})
            plans[vacuum_entity] = clean
            data["settings"]["measurement_plans"] = plans
            await self._store.async_save(data)
            self._data = data
            return _public_state(data)["settings"]

    async def async_reprofile(self, vacuum_entity: str) -> dict[str, Any]:
        """Refresh generated discovery, retaining authored config and all history."""
        if not vacuum_entity.startswith("vacuum."):
            raise ValueError("vacuum_entity must name a vacuum")
        from .sensor_calculations import _configuration_field_provenance
        async with self._lock:
            data = deepcopy(await self._ensure_loaded_locked())
            for key in ("configured_devices", "user_devices"):
                for index, device in enumerate(data["settings"].get(key) or []):
                    if not isinstance(device, dict) or device.get("vacuum_entity") != vacuum_entity:
                        continue
                    authored = _configuration_field_provenance(device)[0] - {"profile_locked", "profile_override", "locked_profile", "profile_key", "profile_source", "profile_confidence", "brand_profile"}
                    replacement = {k: deepcopy(v) for k, v in device.items() if k in authored}
                    replacement["vacuum_entity"] = vacuum_entity
                    replacement["config_provenance"] = {"authored_fields": sorted(authored | {"vacuum_entity"})}
                    data["settings"][key][index] = replacement
            state = data["tank_states"].get(vacuum_entity)
            if isinstance(state, dict):
                state.update(last_area=None, last_duration_seconds=None, last_tick_ts=0,
                             last_water_volume_ml=None, area_gap=True, duration_gap=True)
            await self._store.async_save(data)
            self._data = data
            return _public_state(data)["settings"]

    async def _ensure_loaded_locked(self) -> dict[str, Any]:
        """Load data while caller holds the lock."""
        if self._data is None:
            loaded = _sanitize_loaded(await self._store.async_load())
            self._data = _default_state()
            self._deep_merge(self._data, loaded)
        return self._data

    @staticmethod
    def default_tank_state() -> dict[str, Any]:
        """Return the additive v5 state shape while accepting v4 records."""
        return {
            "used_ml": 0,
            "initialized": False,
            "last_reset_iso": None,
            "last_status": None,
            "last_dock_status": None,
            "last_area": None,
            "last_duration_seconds": None,
            "last_dock_err": None,
            "last_door": None,
            "last_reset_ts": 0,
            "wash_sequence_active": False,
            "area_gap": False,
            "last_accounting_source": None,
            "last_accounting_rate_ml": None,
            "last_accounting_evidence": None,
            "last_accounting_reason": None,
            "missing_usage_rate_reason": None,
            "last_tick_ts": 0,
            "water_empty_active": False,
            "water_anchor_source": None,
            "water_anchor_kind": None,
            "water_anchor_confidence": None,
            "water_anchor_candidate_source": None,
            "water_anchor_candidate_since_ts": 0,
            "last_low_water_ts": 0,
            "calibration_factor": 1.0,
            "calibration_samples": 0,
            "last_calibration_predicted_ml": None,
            "last_calibration_target_ml": None,
        }

    @classmethod
    def _deep_merge(cls, target: dict[str, Any], source: dict[str, Any]) -> None:
        for key, value in source.items():
            if isinstance(value, dict) and isinstance(target.get(key), dict):
                cls._deep_merge(target[key], value)
            else:
                target[key] = deepcopy(value)

    async def async_record_full_panel_open(self) -> dict[str, Any]:
        """Increment full-panel open counter once per entry (never tile/dashboard/refresh)."""
        from .community_sharing import COMMUNITY_INTERNAL_KEY, default_internal_state, public_status

        async with self._lock:
            data = await self._ensure_loaded_locked()
            prev_internal = deepcopy(data.get(COMMUNITY_INTERNAL_KEY))
            internal = deepcopy(prev_internal) if isinstance(prev_internal, dict) else default_internal_state()
            internal["full_panel_opens"] = int(internal.get("full_panel_opens") or 0) + 1
            data[COMMUNITY_INTERNAL_KEY] = internal
            try:
                await self._store.async_save(data)
            except Exception:
                if prev_internal is None:
                    data.pop(COMMUNITY_INTERNAL_KEY, None)
                else:
                    data[COMMUNITY_INTERNAL_KEY] = prev_internal
                raise
            return public_status(internal)

    async def async_set_community_consent(self, decision: str) -> dict[str, Any]:
        """Persist explicit admin consent decision (granted | declined | skipped_first)."""
        from datetime import datetime, timezone
        from .community_sharing import (
            COMMUNITY_INTERNAL_KEY,
            CONSENT_VERSION,
            default_internal_state,
            public_status,
            rotate_robot_credentials,
            has_contribution_evidence,
        )

        if decision not in {"granted", "declined", "skipped_first"}:
            raise ValueError("Invalid community consent decision")
        async with self._lock:
            data = await self._ensure_loaded_locked()
            internal = data.get(COMMUNITY_INTERNAL_KEY)
            if not isinstance(internal, dict):
                internal = default_internal_state()
            was_granted = internal.get("consent_granted") is True
            renewed = was_granted and internal.get("consent_version") != CONSENT_VERSION
            if decision == "granted" and renewed:
                # Preserve deletion capability for old contributions, but do not
                # carry a prior grant's cumulative ledger into the new grant.
                retired = {str(r["contributor_id"]): r for r in internal.get("retired_credentials") or []
                           if isinstance(r, dict) and r.get("contributor_id")}
                for vac, rec in (internal.get("robots") or {}).items():
                    if isinstance(rec, dict) and has_contribution_evidence(internal, vac, include_blocked=False):
                        cid = str(rec.get("contributor_id") or "")
                        if cid:
                            retired[cid] = {"contributor_id": cid, "delete_secret": rec.get("delete_secret")}
                internal["retired_credentials"] = list(retired.values())
                rotate_robot_credentials(internal)
            internal["consent_decision"] = decision
            internal["consent_version"] = CONSENT_VERSION
            internal["consent_date"] = datetime.now(tz=timezone.utc).date().isoformat()
            internal["state_generation"] = int(internal.get("state_generation") or 0) + 1
            if decision == "granted":
                if not was_granted or renewed or not internal.get("consent_granted_ts"):
                    import time
                    internal["consent_granted_ts"] = int(time.time() * 1000)
                internal["consent_granted"] = True
            else:
                internal["consent_granted"] = False
                # M4: stash any previously sent credentials into retired_credentials
                # so DELETE can still erase old server records, AND always rotate active
                # robot credentials so a later re-grant uses a brand-new contributor_id.
                if was_granted or decision == "declined":
                    retired_by_id: dict[str, dict[str, Any]] = {}
                    for entry in list(internal.get("retired_credentials") or []):
                        if isinstance(entry, dict) and entry.get("contributor_id"):
                            retired_by_id[str(entry["contributor_id"])] = entry
                    for vac, rec in (internal.get("robots") or {}).items():
                        if isinstance(rec, dict) and has_contribution_evidence(internal, vac, include_blocked=False):
                            cid = str(rec.get("contributor_id") or "")
                            if cid:
                                retired_by_id[cid] = {
                                    "contributor_id": cid,
                                    "delete_secret": rec.get("delete_secret"),
                                }
                    internal["retired_credentials"] = list(retired_by_id.values())
                    rotate_robot_credentials(internal)
            data[COMMUNITY_INTERNAL_KEY] = internal
            await self._store.async_save(data)
            return public_status(internal)

    async def async_get_community_internal(self) -> dict[str, Any]:
        """Return a deep copy of internal community sharing state (backend-only)."""
        from .community_sharing import COMMUNITY_INTERNAL_KEY, default_internal_state

        async with self._lock:
            data = await self._ensure_loaded_locked()
            internal = data.get(COMMUNITY_INTERNAL_KEY)
            if not isinstance(internal, dict):
                internal = default_internal_state()
                data[COMMUNITY_INTERNAL_KEY] = internal
            return deepcopy(internal)

    async def async_update_community_internal(self, updater) -> dict[str, Any]:
        """Atomically mutate internal community sharing state and save."""
        from .community_sharing import COMMUNITY_INTERNAL_KEY, default_internal_state, public_status

        async with self._lock:
            data = await self._ensure_loaded_locked()
            internal = data.get(COMMUNITY_INTERNAL_KEY)
            if not isinstance(internal, dict):
                internal = default_internal_state()
            updater(internal)
            data[COMMUNITY_INTERNAL_KEY] = internal
            await self._store.async_save(data)
            return public_status(internal)
