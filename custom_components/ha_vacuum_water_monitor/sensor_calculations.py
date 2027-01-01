"""Pure Store-derived calculations for Vacuum Water Monitor sensors."""

from __future__ import annotations

from datetime import datetime, timezone
from copy import deepcopy
import importlib.util
from pathlib import Path
import re
import math
from typing import Any

try:
    from .profiles import legacy_profile_defaults, resolve_profile
except ImportError:  # Supports this module's existing direct-file pure tests.
    _profile_spec = importlib.util.spec_from_file_location(
        "vwm_standalone_profiles", Path(__file__).with_name("profiles.py")
    )
    assert _profile_spec and _profile_spec.loader
    _profile_module = importlib.util.module_from_spec(_profile_spec)
    _profile_spec.loader.exec_module(_profile_module)
    resolve_profile = _profile_module.resolve_profile
    legacy_profile_defaults = _profile_module.legacy_profile_defaults

try:
    from . import estimation
except ImportError:  # Direct-file loading used by the pure tests.
    _estimation_spec = importlib.util.spec_from_file_location(
        "vwm_standalone_estimation_calc", Path(__file__).with_name("estimation.py")
    )
    assert _estimation_spec and _estimation_spec.loader
    estimation = importlib.util.module_from_spec(_estimation_spec)
    _estimation_spec.loader.exec_module(estimation)

try:
    from .device_options import apply_device_options
except ImportError:  # Direct-file loading used by the pure tests.
    _options_spec = importlib.util.spec_from_file_location(
        "vwm_standalone_device_options", Path(__file__).with_name("device_options.py")
    )
    assert _options_spec and _options_spec.loader
    _options_module = importlib.util.module_from_spec(_options_spec)
    _options_spec.loader.exec_module(_options_module)
    apply_device_options = _options_module.apply_device_options

MILLISECONDS_PER_DAY = 86_400_000
# Cards before 5.8.0 saved this placeholder as the name of a single-device
# configuration; it is replaced by the robot's real name.
PLACEHOLDER_ROBOT_NAMES = frozenset({"Vacuum"})


def setup_guidance(state_reason: Any) -> dict[str, str]:
    """Return a machine-readable action for an intentional unknown state."""
    actions = {
        "awaiting_refill": "press_refilled_with_full_reservoir",
        "maintenance_not_configured": "configure_maintenance_schedule",
    }
    reason = str(state_reason or "")
    action = actions.get(reason)
    if action is None:
        return {}
    return {"state_reason": reason, "action_required": action}


def vacuum_slug(vacuum_entity: str) -> str:
    """Return a stable slug for a vacuum entity id."""
    slug = re.sub(r"[^a-z0-9]+", "_", str(vacuum_entity).lower()).strip("_")
    return slug or "unknown"


def resolve_linked_programs(
    discovered: list[dict[str, Any]], settings: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Share only the programme of one verified Matter/native robot pair.

    A selected programme is not a measured wet phase. Native raw status,
    attachment vetoes, water-off and all counter checks still apply. Never
    infer physical identity from names, model matches or duplicate suggestions.
    Bindings are recomputed from live discovery, so unlink/removal revokes them.
    """
    result = deepcopy(discovered)
    links = (settings or {}).get("robot_links")
    links = links if isinstance(links, dict) else {}
    configured = {}
    for key in ("configured_devices", "user_devices"):
        for item in (settings or {}).get(key) or []:
            if isinstance(item, dict) and item.get("vacuum_entity"):
                configured[item["vacuum_entity"]] = item
    for native in result:
        if native.get("integration_adapter") != "tapo_rv30":
            continue
        signals = native.get("signals") or {}
        if signals.get("cleaning_mode_entity") or signals.get("mop_mode_entity"):
            continue
        native_id = native.get("entity_id") or native.get("vacuum_entity")
        authored = configured.get(native_id) or {}
        explicit, _ = _configuration_field_provenance(authored)
        # An authored mop role is an alternative to the programme role, not
        # another source to combine with it. Explicit signal maps also retain
        # their replacement semantics, including an intentionally empty map.
        if "signals" in explicit or any(key in explicit for key in
                ("cleaning_mode_entity", "mop_mode_entity")):
            continue
        candidates = []
        for matter in result:
            if matter.get("integration_adapter") != "matter":
                continue
            matter_id = matter.get("entity_id") or matter.get("vacuum_entity")
            confirmed = (links.get(matter_id) == native_id or links.get(native_id) == matter_id)
            registry_identity = (native.get("identity_confidence") == "registry"
                                 and matter.get("identity_confidence") == "registry"
                                 and native.get("identity_group")
                                 and native.get("identity_group") == matter.get("identity_group"))
            if links.get(matter_id) == "distinct" or links.get(native_id) == "distinct":
                continue
            if confirmed or registry_identity:
                candidates.append(matter)
        if len(candidates) != 1:
            continue
        matter = candidates[0]
        mode = (matter.get("signals") or {}).get("cleaning_mode_entity")
        if not isinstance(mode, str) or not mode.startswith("select."):
            continue
        native["signals"] = {**signals, "cleaning_mode_entity": mode}
        native["linked_mode_source"] = matter.get("entity_id") or matter.get("vacuum_entity")
        # The chosen control belongs to the confirmed physical robot. Expose
        # only that sibling; never import another integration's counters/rates.
        siblings = list(native.get("sibling_entities") or [])
        sibling = next((item for item in matter.get("sibling_entities") or []
                        if item.get("entity_id") == mode), None)
        if sibling and not any(item.get("entity_id") == mode for item in siblings):
            siblings.append(deepcopy(sibling))
        native["sibling_entities"] = siblings
    return result


def build_vacuum_devices(
    settings: dict[str, Any] | None,
    tank_states: dict[str, Any] | None,
    discovered_vacuums: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build the effective vacuum list from Store settings and known state."""
    settings = settings if isinstance(settings, dict) else {}
    tank_states = tank_states if isinstance(tank_states, dict) else {}
    discovered_vacuums = discovered_vacuums if isinstance(discovered_vacuums, list) else []
    discovered_vacuums = resolve_linked_programs(discovered_vacuums, settings)

    devices: dict[str, dict[str, Any]] = {}

    for key in ("configured_devices", "user_devices"):
        for item in settings.get(key) or []:
            if not isinstance(item, dict):
                continue
            vacuum_entity = item.get("vacuum_entity")
            if not vacuum_entity:
                continue
            devices[str(vacuum_entity)] = _normalize_device(str(vacuum_entity), item)

    for vacuum_entity in tank_states:
        if not vacuum_entity:
            continue
        devices.setdefault(
            str(vacuum_entity),
            _normalize_device(str(vacuum_entity), {"vacuum_entity": vacuum_entity}),
        )

    for item in discovered_vacuums:
        if not isinstance(item, dict):
            continue
        vacuum_entity = item.get("entity_id") or item.get("vacuum_entity")
        if not vacuum_entity:
            continue
        entity = str(vacuum_entity)
        devices.setdefault(entity, _normalize_device(entity, {"vacuum_entity": entity}))
        _merge_discovery(devices[entity], item)

    # Backfill display names from live discovery: entries seeded from
    # tank_states or configured_devices may carry no name and fall back to the
    # raw entity_id ("vacuum.roborock_s7_maxv" instead of "Roborock S7 MaxV").
    for item in discovered_vacuums:
        if not isinstance(item, dict):
            continue
        entity = str(item.get("entity_id") or item.get("vacuum_entity") or "")
        name = item.get("name")
        if not entity or not name or entity not in devices:
            continue
        device = devices[entity]
        if not device.get("name") or device.get("name") == entity or device.get("name") in PLACEHOLDER_ROBOT_NAMES:
            device["name"] = str(name)

    # The user confirmed in the card that a bridged entity (Matter) is the same
    # robot as a native one: it joins that robot's identity group, so it gets no
    # second tank, sensors or accounting. "distinct" keeps it separate.
    links = settings.get("robot_links") if isinstance(settings.get("robot_links"), dict) else {}
    # An explicit distinct decision must override a shared registry identity.
    for entity, target in links.items():
        if target == "distinct" and entity in devices:
            devices[entity]["identity_group"] = "distinct:" + entity
    for entity, target in links.items():
        if target != "distinct" and entity in devices and target in devices and entity != target:
            devices[entity]["identity_group"] = str(devices[target].get("identity_group") or target)

    grouped: dict[str, list[dict[str, Any]]] = {}
    for device in devices.values():
        grouped.setdefault(str(device.get("identity_group") or device["vacuum_entity"]), []).append(device)
    result = []
    for members in grouped.values():
        # Keep the existing history owner; do not silently add counters together.
        linked_away = {entity for entity, target in links.items() if target and target != "distinct"}
        members.sort(key=lambda d: (
            # An entity the user linked to another robot is never the owner.
            d["vacuum_entity"] in linked_away,
            d["vacuum_entity"] not in tank_states,
            d.get("integration_adapter") in {"matter", "generic", None},
            d["vacuum_entity"],
        ))
        primary = members[0]
        primary["duplicate_entities"] = [d["vacuum_entity"] for d in members[1:]]
        # Choices made in Home Assistant (tank size entity, Repairs) are the
        # newest explicit configuration for this robot.
        apply_device_options(primary, settings)
        primary_state = tank_states.get(primary["vacuum_entity"])
        if isinstance(primary_state, dict) and primary_state.get("dock_clean_tank_observed") is True:
            primary["_dock_clean_tank_observed"] = True
        result.append(primary)
    return result


def filter_active_devices(
    devices: list[dict[str, Any]],
    known_entities: set[str],
    tank_states: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Drop ghost devices before entity/device creation.

    A device is kept when its vacuum_entity currently exists in HA (known) or
    has recorded tank history (real vacuum that is temporarily offline).
    Phantom entries — e.g. a profile-default entity id persisted by a pre-5.1.6
    card stub config — match neither and must not create HA devices.
    """
    tank_states = tank_states if isinstance(tank_states, dict) else {}
    kept: list[dict[str, Any]] = []
    for device in devices:
        vacuum_entity = device.get("vacuum_entity")
        if not vacuum_entity:
            continue
        entity = str(vacuum_entity)
        if entity not in known_entities and entity not in tank_states:
            continue
        kept.append(device)
    return kept


def estimate_water_state(
    device: dict[str, Any] | None,
    tank_state: dict[str, Any] | None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Estimate water state from stored tank usage and stored capacity."""
    device = device if isinstance(device, dict) else {}
    tank_state = tank_state if isinstance(tank_state, dict) else {}
    settings = settings if isinstance(settings, dict) else {}
    # Reports and sensors receive discovery descriptors, while accounting uses
    # the persisted effective configuration. Resolve the same copy here so an
    # authored rate cannot inherit model-prior accuracy claims.
    effective_device = apply_custom_calibration(device, settings)
    effective_device = apply_observed_dock_clean(effective_device, tank_state)
    effective_device, _ = estimation.apply_learned_base_rate_guard(effective_device, tank_state)

    profile = resolve_profile(effective_device)
    applied_physical_profile = (tank_state.get("last_accounting_evidence") == "device_calibration"
                                and not tank_state.get("last_accounting_reason")
                                and (tank_state.get("consumption_resolution") or {}).get("source") == "device_calibration")
    user_rate = (effective_device.get("accounting_evidence") in {"user_calibration", "explicit_user_configuration"}
                 or applied_physical_profile)
    measured_volume = bool(effective_device.get("water_volume_sensor") or tank_state.get("last_accounting_source") == "real_sensor")
    nominal = tank_state.get("nominal_time_resolution") or {}
    nominal_active = (nominal.get("status") == "active"
                      and tank_state.get("last_accounting_evidence") == "nominal_full_to_empty_time")
    estimate_basis = None if user_rate or measured_volume or nominal_active else (
        effective_device.get("estimate_basis") or profile.get("estimate_basis"))
    band = (estimation.estimate_band(tank_state, estimate_basis, time_prior=bool(tank_state.get("time_prior_active")))
            if estimate_basis else None)
    initialized = bool(tank_state.get("initialized")) or parse_refill_datetime(tank_state) is not None
    total_ml = _water_capacity_ml(device, settings)
    resolved_capability = effective_device.get("capability") or profile["capability"]
    if (resolved_capability == "unknown"
            and profile.get("capability") == "automatic_estimate"
            and "capability" not in _explicit_fields(effective_device)):
        resolved_capability = "automatic_estimate"
    metadata = {
        "initialized": initialized,
        "state_reason": None,
        "capability": resolved_capability,
        "profile_key": effective_device.get("profile_key") or profile["profile_key"],
        "profile_source": effective_device.get("profile_source") or profile["profile_source"],
        "profile_confidence": effective_device.get("profile_confidence") or profile["profile_confidence"],
        "integration_adapter": effective_device.get("integration_adapter"),
        "signal_contract_version": effective_device.get("signal_contract_version"),
        "mop_evidence_required": bool(effective_device.get("mop_evidence_required")),
        "accounting_evidence": tank_state.get("last_accounting_evidence") or effective_device.get("accounting_evidence") or profile["accounting_evidence"],
        "estimate_basis": estimate_basis,
        "estimate_sources": list(effective_device.get("estimate_sources") or profile.get("estimate_sources") or []) if estimate_basis else [],
        "uncertainty_kind": ("refill_residuals" if band["n"] else "prior_band") if band else None,
        # Where the band comes from (5.17.0): the errors of the last full-to-empty
        # tanks of this mode ("refills", with their number and the newest one)
        # or the cold-start prior until the first such tank.
        "uncertainty_source": band["source"] if band else None,
        "uncertainty_refills": band["n"] if band else None,
        "uncertainty_last_ts": band["last_ts"] if band else None,
        "uncertainty_mode": band["mode"] if band else None,
        "physical_accuracy_verified": False,
        "nominal_time_resolution": deepcopy(nominal),
        "physical_learning_resolution": deepcopy(tank_state.get("physical_learning_resolution") or {}),
        "mop_system": effective_device.get("mop_system") or profile.get("mop_system"),
        "estimate_method": _estimate_method(estimate_basis, tank_state, measured_volume),
        "uncertainty_percent": band["percent"] if band else _sequential_band(
            None if user_rate or measured_volume else (
                effective_device.get("uncertainty_percent")
                if effective_device.get("uncertainty_percent") is not None
                else profile.get("uncertainty_percent")), tank_state, measured_volume),
        "calibration_history": list(tank_state.get("calibration_history") or [])[:12],
        "calibration_factor": _number(tank_state.get("calibration_factor"), 1),
        "calibration_basis": tank_state.get("calibration_basis") or "legacy_nominal",
        "cycle_full_confirmed": tank_state.get("cycle_full_confirmed") is True,
        "cycle_full_confirmation_source": tank_state.get("cycle_full_confirmation_source"),
        "whole_cycle_fallback_reason": tank_state.get("whole_cycle_fallback_reason"),
        "cycle_action_totals": deepcopy(tank_state.get("cycle_action_totals") or {}),
        "calibration_samples": max(
            0, int(_number(tank_state.get("calibration_samples"), 0))
        ),
        "water_anchor_kind": tank_state.get("water_anchor_kind"),
        "water_anchor_confidence": tank_state.get("water_anchor_confidence"),
    }
    external = tank_state.get("external_counter")
    if (effective_device.get("dock_variant") == "plumbed"
            and effective_device.get("tracked_reservoir") in (None, "dock_clean")):
        # The mains supply has no finite clean reservoir. A separately bound
        # external usage counter can still report an observed draw.
        used = external.get("used_ml") if isinstance(external, dict) else None
        return {**metadata, "source": "external_counter" if used is not None else "plumbed_supply",
                "initialized": used is not None, "state_reason": None if used is not None else "plumbed_supply_unmeasured",
                "total_ml": None, "used_ml": _format_number(used) if used is not None else None,
                "remaining_ml": None, "remaining_percent": None, "calibration_factor": None,
                "calibration_samples": 0, "calibration_basis": None, "calibration_history": [],
                "nominal_time_resolution": {}, "cycle_full_confirmed": False,
                "water_anchor_kind": None, "water_anchor_confidence": None}
    if isinstance(external, dict):
        used = external.get("used_ml")
        remaining = external.get("remaining_ml") if external.get("remaining_sensor") else (
            max(0, total_ml - used) if total_ml is not None and used is not None else None)
        return {**metadata, "initialized": used is not None or remaining is not None,
                "source": "external_counter", "state_reason": None if used is not None or remaining is not None else "external_counter_unavailable",
                "total_ml": _format_number(total_ml) if total_ml is not None else None,
                "used_ml": _format_number(used) if used is not None else None,
                "remaining_ml": _format_number(remaining) if remaining is not None else None,
                "remaining_percent": _format_number(round(_clamp(remaining / total_ml * 100, 0, 100), 1)) if remaining is not None and total_ml else None,
                "estimate_basis": None, "estimate_sources": [], "uncertainty_kind": None, "uncertainty_percent": None,
                "nominal_time_resolution": {}, "calibration_history": [], "calibration_factor": None,
                "calibration_basis": None, "calibration_samples": 0, "accounting_evidence": "external_counter",
                "water_anchor_kind": None, "water_anchor_confidence": None, "cycle_full_confirmed": False,
                "cycle_full_confirmation_source": None, "whole_cycle_fallback_reason": None, "cycle_action_totals": {}}
    if device.get("water_volume_sensor") or tank_state.get("last_accounting_source") == "real_sensor":
        measured = tank_state.get("last_water_volume_ml")
        valid = type(measured) in (int, float) and math.isfinite(measured) and measured >= 0
        return {
            **metadata,
            "initialized": bool(valid),
            "source": "real_sensor",
            "state_reason": tank_state.get("last_accounting_reason"),
            "total_ml": _format_number(total_ml) if total_ml is not None else None,
            "remaining_ml": _format_number(measured) if valid else None,
            "used_ml": _format_number(max(0, total_ml - measured)) if valid and total_ml is not None else None,
            "remaining_percent": _format_number(round(_clamp(measured / total_ml * 100, 0, 100), 1)) if valid and total_ml else None,
        }
    if device.get("accounting_event_sensor"):
        balance = tank_state.get("accounting_v2") or {}
        volumes = balance.get("balances_ml") or {}
        measured = volumes.get(device.get("tracked_reservoir")) if isinstance(volumes, dict) else None
        valid = balance.get("status") == "known" and type(measured) in (int, float) and math.isfinite(measured) and measured >= 0
        return {**metadata, "initialized": valid, "source": "physical_event_stream" if valid else "unknown",
                "state_reason": None if valid else balance.get("reason") or "unknown_stream_reservoir",
                "remaining_ml": measured if valid else None, "used_ml": None,
                "total_ml": None, "remaining_percent": None}

    if not initialized:
        return {
            "source": "uninitialized",
            "total_ml": _format_number(total_ml) if total_ml is not None else None,
            "used_ml": None,
            "remaining_ml": None,
            "remaining_percent": None,
            **{**metadata, "state_reason": "awaiting_refill"},
        }

    # An exact empty alert proves remaining usable water, not historical dose.
    if nominal_active:
        metadata.update(capability="automatic_estimate", uncertainty_kind="nominal_tank_repeatability",
                        uncertainty_percent=None, calibration_basis="nominal_full_to_empty_time")
    # Keep incomplete consumption unknown without hiding this physical fact.
    if (tank_state.get("accounting_incomplete") and tank_state.get("water_empty_active")
            and tank_state.get("water_anchor_kind") == "empty"):
        return {**metadata, "source": "low_water_anchor", "state_reason": "water_empty",
                "total_ml": _format_number(total_ml) if total_ml is not None else None,
                "used_ml": None, "remaining_ml": 0, "remaining_percent": 0}

    # Accounting resolves persisted same-device assignments before checking mop
    # evidence. Use that same binding guard for sensors and the health report.
    evidence_device = dict(device)
    _apply_signal_overrides(evidence_device, settings)
    if (metadata.get("estimate_basis") and device.get("mop_evidence_required")
            and not _has_mop_evidence_signal(evidence_device)):
        return {**metadata, "source": "unknown", "state_reason": "mop_signal_unbound",
                "total_ml": _format_number(total_ml) if total_ml is not None else None,
                "used_ml": None, "remaining_ml": None, "remaining_percent": None}

    # A lid close or cleared alarm establishes no absolute reservoir volume.
    # G1: after a confirmed exact empty alarm clears (dock_cleared), continue
    # counting assuming a full tank with an explicit assumption label and a
    # wider band. Other unconfirmed refills (lid-only, transfer, shortage clear)
    # and pre-upgrade 5.18 records stay unknown until confirmed.
    assumed_full = estimation.is_assumed_full_after_empty(tank_state)
    refill_unconfirmed = (tank_state.get("refill_full_unconfirmed") is True or
        (tank_state.get("last_reset_source") in {"lid", "dock_cleared", "tank_reinserted"}
         and tank_state.get("cycle_full_confirmed") is not True))
    if refill_unconfirmed and not assumed_full and not tank_state.get("water_empty_active"):
        return {**metadata, "source": "unknown", "state_reason": "accounting_incomplete",
                "total_ml": _format_number(total_ml) if total_ml is not None else None,
                "used_ml": None, "remaining_ml": None, "remaining_percent": None}

    if tank_state.get("accounting_incomplete"):
        return {**metadata, "source": "unknown", "state_reason": "accounting_incomplete",
                "total_ml": _format_number(total_ml) if total_ml is not None else None,
                "used_ml": None, "remaining_ml": None, "remaining_percent": None}

    used_ml = max(0, _number(tank_state.get("used_ml"), 0))
    if total_ml is None:
        relative_target = estimation.relative_empty_target(tank_state)
        if relative_target is None:
            return {
                "source": "unknown_capacity",
                "total_ml": None,
                "used_ml": _format_number(used_ml),
                "remaining_ml": None,
                "remaining_percent": None,
                **{**metadata, "state_reason": "unknown_capacity"},
            }
        rel_band = estimation.relative_empty_band_percent(tank_state, assumed_full=assumed_full)
        rel_rec = tank_state.get("relative_empty_calibration") or {}
        rel_res = rel_rec.get("residuals") if isinstance(rel_rec, dict) else []
        rel_n = len([v for v in rel_res if isinstance(v, (int, float)) and math.isfinite(v)]) if isinstance(rel_res, list) else 0
        if tank_state.get("water_empty_active") and tank_state.get("water_anchor_kind") == "empty":
            return {
                "source": "low_water_anchor",
                "total_ml": None,
                "used_ml": _format_number(used_ml),
                "remaining_ml": None,
                "remaining_percent": 0,
                "remaining_percent_low": 0,
                **{
                    **metadata,
                    "state_reason": "water_empty",
                    "uncertainty_percent": rel_band,
                    "uncertainty_source": "relative_empty",
                    "uncertainty_refills": rel_n,
                    "uncertainty_last_ts": rel_rec.get("last_ts") if isinstance(rel_rec, dict) else None,
                    "refill_assumed_full": assumed_full,
                },
            }
        percent = _clamp((1.0 - used_ml / relative_target) * 100, 0, 100)
        percent_low = _clamp((1.0 - used_ml * (1.0 + rel_band / 100.0) / relative_target) * 100, 0, 100)
        return {
            "source": "relative_empty_estimate",
            "total_ml": None,
            "used_ml": _format_number(used_ml),
            "remaining_ml": None,
            "remaining_percent": _format_number(round(percent, 1)),
            "remaining_percent_low": _format_number(round(percent_low, 1)),
            **{
                **metadata,
                "state_reason": "assumed_full_after_empty" if assumed_full else "unknown_capacity_relative",
                "uncertainty_percent": rel_band,
                "uncertainty_source": "relative_empty",
                "uncertainty_refills": rel_n,
                "uncertainty_last_ts": rel_rec.get("last_ts") if isinstance(rel_rec, dict) else None,
                "refill_assumed_full": assumed_full,
            },
        }

    if tank_state.get("water_empty_active"):
        remaining_ml = max(0, total_ml - used_ml)
        if tank_state.get("water_anchor_kind") == "empty":
            # The unusable residual stays in the accounting, not in the display.
            remaining_ml = 0
        percent = _clamp((remaining_ml / total_ml) * 100, 0, 100)
        anchor_kind = tank_state.get("water_anchor_kind")
        return {
            "source": "low_water_anchor",
            "total_ml": _format_number(total_ml),
            "used_ml": _format_number(used_ml),
            "remaining_ml": _format_number(remaining_ml),
            "remaining_percent": _format_number(round(percent, 1)),
            **{
                **metadata,
                "state_reason": "water_empty"
                if anchor_kind == "empty"
                else "water_low",
            },
        }

    remaining_ml = max(0, total_ml - used_ml)
    percent = _clamp((remaining_ml / total_ml) * 100, 0, 100)
    result = {
        "source": "stored_estimate",
        "total_ml": _format_number(total_ml),
        "used_ml": _format_number(used_ml),
        "remaining_ml": _format_number(remaining_ml),
        "remaining_percent": _format_number(round(percent, 1)),
        "remaining_percent_low": _format_number(round(conservative_remaining_percent(
            total_ml, used_ml, metadata.get("uncertainty_percent")), 1)),
        **metadata,
    }
    if assumed_full:
        result["refill_assumed_full"] = True
        if result.get("state_reason") is None:
            result["state_reason"] = "assumed_full_after_empty"
    return result


def _estimate_method(estimate_basis: Any, tank_state: dict[str, Any], measured_volume: bool) -> str | None:
    """How the labelled water of this tank was charged, when it is not a plain rate."""
    if tank_state.get("cycle_sequential_estimate") and not measured_volume:
        return "sequential_phase_estimate"
    modes = tank_state.get("cycle_mode_ml")
    if not measured_volume and isinstance(modes, dict) and _number(modes.get("sequential"), 0) > 0:
        return "sequential_phase_detected"
    return "active_time_prior" if estimate_basis and tank_state.get("time_prior_active") else None


def _sequential_band(percent: Any, tank_state: dict[str, Any], measured_volume: bool) -> Any:
    """Widen the displayed band for undetected sequential phases, degraded
    Dreame settings, or uncertain phase-boundary area growth, including on top
    of a user-entered rate. Clean user-rate runs keep their original value."""
    if measured_volume:
        return percent
    base = int(percent) if isinstance(percent, (int, float)) and not isinstance(percent, bool) else 0
    extra = 0
    if tank_state.get("cycle_sequential_estimate"):
        phase = estimation.phase_band_percent(
            tank_state.get("cycle_phase_undetected_ml"),
            tank_state.get("used_ml"),
            estimation.learned_wet_share(tank_state) is not None,
        )
        if not phase and not isinstance(tank_state.get("cycle_mode_ml"), dict):
            phase = estimation.SEQUENTIAL_PHASE_UNCERTAINTY_PERCENT
        extra += phase
    if tank_state.get("cycle_degraded_setting"):
        extra += estimation.DEGRADED_SETTING_BAND_PERCENT
    spread_ml = tank_state.get("cycle_crossing_spread_ml")
    if isinstance(spread_ml, (int, float)) and not isinstance(spread_ml, bool) and spread_ml > 0:
        extra += estimation.crossing_band_percent(spread_ml, tank_state.get("used_ml"))
    if not extra:
        return percent
    if base:
        return min(estimation.MAX_TOTAL_BAND_PERCENT, base + extra)
    return min(estimation.MAX_TOTAL_BAND_PERCENT, extra) or percent


def conservative_remaining_percent(total_ml: float, used_ml: float, uncertainty_percent: Any) -> float:
    """Remaining water if the tank used as much as its uncertainty allows.

    Warnings use this upper-usage bound so they come early rather than late
    (Z6): an estimate that runs low by its own uncertainty still warns before
    the dock reports the tank empty. Without an uncertainty (a measured or
    user-entered rate) it is the estimate itself.
    """
    spread = _number(uncertainty_percent, 0) if isinstance(uncertainty_percent, (int, float)) else 0
    used = used_ml * (1 + _clamp(spread, 0, 100) / 100)
    return _clamp((total_ml - used) / total_ml * 100, 0, 100) if total_ml else 0.0


def water_level_alert(estimate: dict[str, Any], warning: Any, critical: Any) -> str | None:
    """ok / warning / critical / empty for automations, on the conservative bound."""
    if estimate.get("state_reason") == "water_empty":
        return "empty"
    low = estimate.get("remaining_percent_low", estimate.get("remaining_percent"))
    if not isinstance(low, (int, float)):
        return None
    if isinstance(critical, (int, float)) and low <= critical:
        return "critical"
    if isinstance(warning, (int, float)) and low <= warning:
        return "warning"
    return "ok"


_MOP_EVIDENCE_KEYS = (
    "mop_attached_sensor", "mop_mode_entity", "cleaning_mode_entity", "water_box_attached_sensor",
    "water_box_attached_attribute", "water_box_detached_sensor",
)


def _has_mop_evidence_signal(device: dict[str, Any]) -> bool:
    """True when some bound signal can prove that the robot is mopping."""
    if any(device.get(key) for key in _MOP_EVIDENCE_KEYS):
        return True
    return bool(device.get("mop_intensity_entity") and device.get("mop_intensity_is_evidence"))


def apply_custom_calibration(
    device: dict[str, Any] | None,
    settings: dict[str, Any] | None,
) -> dict[str, Any]:
    """Merge stored per-device usage calibration into an effective device.

    Explicit device configuration remains authoritative. The returned copy is
    safe for the accounting tick to mutate without changing Store settings.
    """
    effective = dict(device) if isinstance(device, dict) else {}
    settings = settings if isinstance(settings, dict) else {}
    profile = resolve_profile(effective)
    plans = settings.get("measurement_plans") or {}
    plan = plans.get(effective.get("vacuum_entity")) if isinstance(plans, dict) else None
    if plan is not None:
        from .calibration import validate_measurement_plan
        try:
            effective["measurement_plan"] = validate_measurement_plan(plan)
            effective["split_no_unmeasured_transfer"] = effective["measurement_plan"].get("split_no_unmeasured_transfer") is True
        except ValueError:
            pass
    explicit_before_merge = _explicit_fields(effective)
    # Discovery descriptors carry the resolver's derived fields. They must be
    # re-derived here, after authored configuration and user calibration are
    # known, instead of being mistaken for authored values.
    for base, flag in (("tracked_reservoir", "tracked_reservoir_inferred"),
                       ("water_anchor_reservoir", "water_anchor_reservoir_inferred"),
                       ("refill_on_clear", "refill_on_clear_inferred")):
        if flag in effective and flag not in explicit_before_merge:
            effective.pop(flag, None)
            if base not in explicit_before_merge and effective.get(base) == profile.get(base):
                effective.pop(base, None)
    if "estimate_basis" in effective and "estimate_basis" not in explicit_before_merge:
        for key in ("estimate_basis", "estimate_sources", "mop_system"):
            effective.pop(key, None)
        for key in ("intensity_factor", "calibration_scope", "capability", "accounting_evidence",
                    "evidence", "uncertainty_percent", "rate_signal"):
            if key not in explicit_before_merge and key in effective and effective.get(key) == profile.get(key):
                effective.pop(key, None)
    # An explicitly configured anchor/refill contract is authoritative and must
    # not inherit the resolver's "inferred" scope restriction.
    authored_contract = {key for key in ("water_anchor_reservoir", "refill_on_clear") if key in effective}
    for key in (
        "profile_key",
        "profile_source",
        "profile_confidence",
        "capability",
        "evidence",
        "rate_signal",
        "uncertainty_percent",
        "time_accounting_evidence",
        "estimated_m2_per_active_minute",
        "mop_system",
        "matched_via_post_518_catalog",
        "catalog_capacity_added_post_518",
        "inferred_dock_reservoir_post_518",
        "pre_community_base_rates",
        "tracked_reservoir",
        "tracked_reservoir_inferred",
        "water_anchor_reservoir",
        "water_anchor_reservoir_inferred",
        "refill_on_clear",
        "refill_on_clear_inferred",
    ):
        if profile.get(key) is not None:
            if key == "tracked_reservoir_inferred" and "tracked_reservoir" in explicit_before_merge:
                continue
            if key == "water_anchor_reservoir_inferred" and "water_anchor_reservoir" in authored_contract:
                continue
            if key == "refill_on_clear_inferred" and "refill_on_clear" in authored_contract:
                continue
            if (key == "capability" and profile.get(key) == "automatic_estimate"
                    and effective.get(key) in (None, "unknown")
                    and "capability" not in explicit_before_merge):
                effective[key] = profile[key]
            else:
                effective.setdefault(key, profile[key])
    if effective.get("tracked_reservoir") and effective.get("tracked_capacity_ml") is None and profile.get(
            "tracked_reservoir") == effective.get("tracked_reservoir"):
        effective["tracked_capacity_ml"] = profile.get("tracked_capacity_ml")
    _custom_for_capacity = _merged_custom_calibration(effective, settings)
    configured_capacity = _positive_optional(effective.get("tracked_capacity_ml"))
    custom_capacity = _positive_optional(
        _custom_for_capacity.get("tracked_capacity_ml", _custom_for_capacity.get("tank_ml"))) if _custom_for_capacity else None
    profile_capacity_value = _positive_optional(profile.get("tracked_capacity_ml"))
    effective["_capacity_authored"] = bool(
        "tracked_capacity_ml" in explicit_before_merge
        or "water_total_ml" in explicit_before_merge
        or custom_capacity is not None
    )
    if effective.get("water_volume_sensor"):
        effective["capacity_source"] = "sensor"
    elif effective["_capacity_authored"]:
        effective["capacity_source"] = "user"
    elif profile.get("tracked_capacity_ml") is not None:
        effective["capacity_source"] = "catalog"
    else:
        effective["capacity_source"] = "unknown"
    # The card's capacity field is labelled with the tracked reservoir and saves
    # it alongside the value, so a corrected dock-tank size keeps its dock anchor.
    custom_reservoir = _custom_for_capacity.get("tracked_reservoir") if _custom_for_capacity else None
    custom_capacity_confirmed = (
        custom_capacity is not None and custom_reservoir is not None
        and custom_reservoir == profile.get("tracked_reservoir") == effective.get("tracked_reservoir")
    )
    direct_small_robot_tank = (
        "water_total_ml" in explicit_before_merge
        and profile_capacity_value is None
        and _positive_optional(effective.get("water_total_ml")) is not None
        and _positive_optional(effective.get("water_total_ml")) <= 800
    )
    mismatched = [value for value in (configured_capacity, custom_capacity)
                  if value is not None and value != profile_capacity_value
                  and not (value == custom_capacity and custom_capacity_confirmed)]
    if direct_small_robot_tank:
        mismatched.append(_positive_optional(effective.get("water_total_ml")))
    if mismatched:
        # A capacity that differs from the model's is not proven to be the dock
        # tank, so the dock-scoped anchor and automatic refill are not inferred.
        for base, flag in (("water_anchor_reservoir", "water_anchor_reservoir_inferred"),
                           ("refill_on_clear", "refill_on_clear_inferred")):
            if effective.get(flag):
                effective.pop(flag, None)
                effective.pop(base, None)
        if effective.get("tracked_reservoir_inferred") and "tracked_reservoir" not in explicit_before_merge:
            effective.pop("tracked_reservoir_inferred", None)
            effective.pop("tracked_reservoir", None)
    if effective.get("dock_variant") == "plumbed":
        for base, flag in (("water_anchor_reservoir", "water_anchor_reservoir_inferred"),
                           ("refill_on_clear", "refill_on_clear_inferred")):
            if effective.get(flag):
                effective.pop(flag, None)
                effective.pop(base, None)
        if effective.get("tracked_reservoir_inferred") and "tracked_reservoir" not in explicit_before_merge:
            effective.pop("tracked_reservoir_inferred", None)
            effective.pop("tracked_reservoir", None)
    if effective.get("_dock_clean_tank_observed") is True:
        effective = apply_observed_dock_clean(effective)

    # The card's capacity field (water_total_ml) names the tracked tank and the
    # sensors read it first, so the engine anchors calibration to the same
    # number. It is the user's tank size, not an unproven reservoir: the
    # inferred dock anchor and automatic refill stay as resolved above.
    if ("water_total_ml" in explicit_before_merge and "tracked_capacity_ml" not in explicit_before_merge
            and effective.get("tracked_reservoir")):
        direct_capacity = _positive_optional(effective.get("water_total_ml"))
        if direct_capacity is not None:
            effective["tracked_capacity_ml"] = direct_capacity

    effective.setdefault("mop_evidence_required", True)
    _apply_signal_overrides(effective, settings)
    _apply_refill_settings(effective, settings)

    split = settings.get("split_measurements") or {}
    if isinstance(split, dict) and isinstance(split.get(effective.get("vacuum_entity")), list):
        effective["split_measurements"] = deepcopy(split[effective["vacuum_entity"]])
    modern = settings.get("consumption_calibrations") or {}
    if isinstance(modern, dict) and isinstance(modern.get(effective.get("vacuum_entity")), (dict, list)):
        effective["consumption_calibration"] = modern[effective["vacuum_entity"]]
    calibration = _merged_custom_calibration(effective, settings)
    effective["_wash_volume_authored"] = bool(
        "wash_volume_ml" in _explicit_fields(effective)
        or "wash_volume_ml" in calibration
    )
    profile_usage = _with_default_rate(
        _valid_rate_mapping(profile.get("usage_ml_per_m2"))
    )
    custom_usage = _valid_rate_mapping(
        calibration.get("usage_ml_per_m2", calibration.get("water_per_m2"))
    )
    discovered_usage = _valid_rate_mapping(effective.get("usage_ml_per_m2"))
    explicit_fields = _explicit_fields(effective)
    explicit_usage = (
        discovered_usage
        if "usage_ml_per_m2" in explicit_fields
        else {} if explicit_fields else (
            {} if discovered_usage == profile_usage else discovered_usage
        )
    )
    profile_is_estimate = profile.get("accounting_evidence") == estimation.LABELED_ESTIMATE
    if profile_is_estimate and (custom_usage or explicit_usage):
        # A measured or authored rate replaces the labelled estimate entirely;
        # merging per key would keep estimate bands the user never measured.
        profile_usage = {}
    if profile_is_estimate and not (custom_usage or explicit_usage):
        effective["community_setting_rates"] = dict(profile.get("community_setting_rates") or {})
    else:
        effective.pop("community_setting_rates", None)
    merged_usage = {**profile_usage, **custom_usage, **explicit_usage}
    if merged_usage:
        effective["usage_ml_per_m2"] = merged_usage

    profile_time_usage = _valid_rate_mapping(
        profile.get("usage_ml_per_active_minute")
    )
    custom_time_usage = _valid_rate_mapping(
        calibration.get("usage_ml_per_active_minute")
    )
    discovered_time_usage = _valid_rate_mapping(
        effective.get("usage_ml_per_active_minute")
    )
    explicit_time_usage = (
        discovered_time_usage
        if "usage_ml_per_active_minute" in explicit_fields
        else {} if explicit_fields else (
            {}
            if discovered_time_usage == profile_time_usage
            else discovered_time_usage
        )
    )
    merged_time_usage = {
        **profile_time_usage,
        **custom_time_usage,
        **explicit_time_usage,
    }
    # A measured area dose is not a measured time dose. Never invent a travel
    # speed to convert between them; each axis requires its own calibration.
    if merged_time_usage:
        effective["usage_ml_per_active_minute"] = merged_time_usage

    for key in ("intensity_factor",):
        merged_mapping = {
            **_valid_rate_mapping(calibration.get(key)),
            **_valid_rate_mapping(effective.get(key)),
        }
        if not merged_mapping and profile_is_estimate and profile_usage:
            merged_mapping = _valid_rate_mapping(profile.get(key))
        if merged_mapping:
            effective[key] = merged_mapping

    profile_wash = _positive_optional(profile.get("wash_volume_ml"))
    custom_wash = _positive_optional(
        calibration.get("wash_volume_ml", calibration.get("mop_wash_ml"))
    )
    discovered_wash = _positive_optional(effective.get("wash_volume_ml"))
    explicit_wash = (
        discovered_wash
        if "wash_volume_ml" in explicit_fields
        else None if explicit_fields or discovered_wash == profile_wash else discovered_wash
    )
    wash_volume = explicit_wash or custom_wash or profile_wash
    if wash_volume is not None:
        effective["wash_volume_ml"] = wash_volume

    capacity = _positive_optional(
        calibration.get("tracked_capacity_ml", calibration.get("tank_ml"))
    )
    profile_capacity = _positive_optional(profile.get("tracked_capacity_ml"))
    discovered_capacity = _positive_optional(effective.get("tracked_capacity_ml"))
    if capacity is not None and (
        "tracked_capacity_ml" not in explicit_fields
        and (discovered_capacity is None or discovered_capacity == profile_capacity)
    ):
        effective["tracked_capacity_ml"] = capacity
    legacy_robot = _positive_optional(
        effective.get("legacy_robot_tank_ml", effective.get("robot_tank_ml"))
    ) or _positive_optional(calibration.get("robot_tank_ml"))
    if legacy_robot is not None:
        effective["legacy_robot_tank_ml"] = legacy_robot
    low_water_remaining = _optional_number(
        calibration.get("low_water_anchor_remaining_percent")
    )
    if (
        low_water_remaining is not None
        and 0 <= low_water_remaining <= 50
        and "low_water_anchor_remaining_percent" not in explicit_fields
    ):
        effective["low_water_anchor_remaining_percent"] = low_water_remaining
    # A saved scope describes the user's own measured rate. Without such a rate
    # (the 5.7.0-beta.1 card saved one with a capacity alone) it must not turn a
    # labelled estimate into a whole-cycle rate that stops counting dock washes.
    if ("calibration_scope" not in effective and calibration.get("calibration_scope") in {"floor_only", "whole_cycle"}
            and (custom_usage or custom_time_usage)):
        effective["calibration_scope"] = calibration["calibration_scope"]
    if "calibration_scope" not in effective and profile_is_estimate and profile_usage:
        effective["calibration_scope"] = profile.get("calibration_scope") or "floor_only"
    if not (custom_usage or explicit_usage) and profile_is_estimate and profile_usage:
        effective.setdefault("estimate_basis", profile.get("estimate_basis"))
    elif profile_is_estimate and (custom_usage or explicit_usage):
        # The user's own rate replaces the labelled estimate and its accuracy.
        effective.pop("estimate_basis", None)
        if effective.get("uncertainty_percent") == profile.get("uncertainty_percent"):
            effective.pop("uncertainty_percent", None)
    profile_evidence = profile.get("accounting_evidence")
    discovery_evidence = effective.get("accounting_evidence")
    if explicit_usage or explicit_time_usage or explicit_wash:
        if discovery_evidence is None or discovery_evidence == profile_evidence:
            effective["accounting_evidence"] = "explicit_user_configuration"
    elif custom_usage or custom_time_usage or custom_wash:
        if discovery_evidence is None or discovery_evidence == profile_evidence:
            effective["accounting_evidence"] = "user_calibration"
    elif profile_evidence is not None:
        effective.setdefault("accounting_evidence", profile_evidence)
    return effective


def parse_refill_datetime(tank_state: dict[str, Any] | None) -> datetime | None:
    """Parse the Store refill timestamp as an aware UTC datetime."""
    tank_state = tank_state if isinstance(tank_state, dict) else {}
    raw_iso = tank_state.get("last_reset_iso")
    if isinstance(raw_iso, str) and raw_iso.strip():
        try:
            parsed = datetime.fromisoformat(raw_iso.replace("Z", "+00:00"))
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)

    raw_ts = _optional_number(tank_state.get("last_reset_ts"))
    if raw_ts and raw_ts > 0:
        seconds = raw_ts / 1000 if raw_ts > 10_000_000_000 else raw_ts
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    return None


def next_maintenance_due(
    maintenance_items: list[Any] | None, now_ms: int | None = None
) -> dict[str, Any] | None:
    """Return the most urgent scheduled custom maintenance item."""
    if not isinstance(maintenance_items, list):
        return None
    if now_ms is None:
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    candidates: list[dict[str, Any]] = []
    for index, item in enumerate(maintenance_items):
        if not isinstance(item, dict):
            continue
        interval_days = _optional_number(item.get("intervalDays"))
        last_done_ms = _optional_number(item.get("lastDone"))
        if not interval_days or interval_days <= 0 or not last_done_ms:
            continue

        days_since = int((now_ms - last_done_ms) // MILLISECONDS_PER_DAY)
        days_left = int(interval_days) - days_since
        due_at_ms = int(last_done_ms + int(interval_days) * MILLISECONDS_PER_DAY)
        candidate = {
            "index": index,
            "name": str(item.get("name") or "Maintenance item"),
            "icon": item.get("icon"),
            "interval_days": int(interval_days),
            "last_done_ms": int(last_done_ms),
            "last_done_at": _datetime_from_ms(int(last_done_ms)).isoformat(),
            "due_at_ms": due_at_ms,
            "due_at": _datetime_from_ms(due_at_ms).isoformat(),
            "days_since": days_since,
            "days_left": days_left,
            "days_overdue": abs(days_left) if days_left < 0 else 0,
            "overdue": days_left < 0,
        }
        candidates.append(candidate)

    if not candidates:
        return None
    return sorted(candidates, key=lambda item: (item["days_left"], item["due_at_ms"], item["index"]))[0]


def _normalize_device(vacuum_entity: str, item: dict[str, Any]) -> dict[str, Any]:
    device = dict(item)
    explicit, generated = _configuration_field_provenance(device)
    device["_explicit_fields"] = tuple(sorted(explicit))
    device["_generated_fields"] = tuple(sorted(generated))
    if "profile_locked" in generated:
        device.pop("profile_locked", None)
    device["vacuum_entity"] = vacuum_entity
    if not device.get("name"):
        device["name"] = device.get("device_name") or device.get("label") or vacuum_entity
    return device


def apply_observed_dock_clean(
    device: dict[str, Any], tank_state: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Promote dock_clean tracking once a clean-water-empty alarm was observed (N2)."""
    observed = (
        (isinstance(tank_state, dict) and tank_state.get("dock_clean_tank_observed") is True)
        or device.get("_dock_clean_tank_observed") is True
    )
    if not observed:
        return device
    if device.get("dock_variant") == "plumbed" or device.get("tracked_reservoir") is not None:
        return device
    if device.get("_capacity_authored"):
        cap = _positive_optional(device.get("tracked_capacity_ml")) or _positive_optional(device.get("water_total_ml"))
        if cap is not None and cap <= 800:
            return device
    out = dict(device)
    out["tracked_reservoir"] = "dock_clean"
    out["tracked_reservoir_inferred"] = True
    if out.get("water_anchor_reservoir") is None:
        out["water_anchor_reservoir"] = "dock_clean"
        out["water_anchor_reservoir_inferred"] = True
    if out.get("refill_on_clear") is None:
        out["refill_on_clear"] = True
        out["refill_on_clear_inferred"] = True
    return out


def _water_capacity_ml(
    device: dict[str, Any], settings: dict[str, Any]
) -> float | None:
    return water_capacity(device, settings)[0]


def water_capacity(
    device: dict[str, Any], settings: dict[str, Any]
) -> tuple[float | None, str | None]:
    """The tracked tank size and where it comes from.

    Sources: ``user_option`` (Home Assistant entity or Repairs), ``card``
    (the card's tank size field), ``calibration`` (the calibration form),
    ``configured`` (an authored engine capacity) and ``model`` (database).
    """
    device = device if isinstance(device, dict) else {}
    settings = settings if isinstance(settings, dict) else {}
    if device.get("dock_variant") == "plumbed" and device.get("tracked_reservoir") in (None, "dock_clean"):
        return None, None
    direct = _optional_number(device.get("water_total_ml"))
    # A generated legacy default must not outrank the tank the engine anchors to.
    if direct and direct > 0 and (
            "water_total_ml" in _explicit_fields(device)
            or not _positive_optional(device.get("tracked_capacity_ml"))):
        if device.get("capacity_option_ml") == direct:
            return direct, "user_option"
        return direct, "card" if "water_total_ml" in _explicit_fields(device) else "model"

    custom = _merged_custom_calibration(device, settings)
    tracked = _optional_number(device.get("tracked_capacity_ml"))
    profile_capacity = _model_tank_ml(device)
    explicit_fields = _explicit_fields(device)
    if custom:
        tank_ml = _optional_number(custom.get("tracked_capacity_ml", custom.get("tank_ml")))
        if tank_ml and tank_ml > 0 and (
            "tracked_capacity_ml" not in explicit_fields
            and (not tracked or tracked == profile_capacity)
        ):
            return tank_ml, "calibration"

    if tracked and tracked > 0:
        return tracked, "configured" if "tracked_capacity_ml" in explicit_fields else "model"

    # Model database fallback: capacity known from the vacuum model without any
    # manual calibration, mirroring the card's auto-detected brand_profile.
    model = _model_tank_ml(device)
    return model, "model" if model else None


def _model_tank_ml(device: dict[str, Any]) -> float | None:
    """Default tank capacity (ml) resolved from the vacuum model database."""
    tank_ml = resolve_profile(device).get("tracked_capacity_ml")
    return float(tank_ml) if tank_ml and tank_ml > 0 else None


def _custom_calibration_keys(device: dict[str, Any]) -> tuple[str, ...]:
    """Return custom calibration keys from most to least device-specific."""
    entity = str(device.get("vacuum_entity") or "").strip().lower()
    resolved = _resolve_model_key(device)
    selected_profile = resolved or (
        str(device.get("brand_profile"))
        if isinstance(device.get("brand_profile"), str)
        else ""
    )
    candidates = [
        f"entity:{entity}" if entity else "",
        selected_profile,
        "default",
    ]
    return tuple(dict.fromkeys(key for key in candidates if key))


def _matching_custom_calibration(
    device: dict[str, Any], settings: dict[str, Any]
) -> dict[str, Any] | None:
    """Return the most specific valid custom calibration for a device."""
    custom = settings.get("custom_calibration")
    if not isinstance(custom, dict):
        return None
    for key in _custom_calibration_keys(device):
        value = custom.get(key)
        if isinstance(value, dict):
            return value
    return None


def refill_choices(settings: dict[str, Any] | None, vacuum_entity: str | None) -> dict[str, Any]:
    """Return one vacuum's refill choices, falling back to the pre-5.7 card config."""
    settings = settings if isinstance(settings, dict) else {}
    stored = settings.get("refill_settings")
    entry = stored.get(vacuum_entity) if isinstance(stored, dict) and vacuum_entity else None
    if isinstance(entry, dict):
        return dict(entry)
    legacy = settings.get("refill_config")
    short_id = str(vacuum_entity or "").replace("vacuum.", "", 1)
    legacy_entry = legacy.get(short_id) if isinstance(legacy, dict) and short_id else None
    choices: dict[str, Any] = {}
    if isinstance(legacy_entry, dict):
        if isinstance(legacy_entry.get("buttonEntity"), str):
            choices["button_entity"] = legacy_entry["buttonEntity"]
        if isinstance(legacy_entry.get("sensorEntity"), str):
            choices["lid_entity"] = legacy_entry["sensorEntity"]
    return choices


def _apply_refill_settings(effective: dict[str, Any], settings: dict[str, Any]) -> None:
    """Bind the user's refill choices: automatic dock refill, button, tank lid."""
    choices = refill_choices(settings, effective.get("vacuum_entity"))
    if isinstance(choices.get("auto_refill"), bool):
        effective["refill_on_dock_clear"] = choices["auto_refill"]
    effective["full_refill_practice_confirmed"] = choices.get("full_refill_practice_confirmed") is True
    button = choices.get("button_entity")
    if isinstance(button, str) and button.startswith(("input_button.", "button.")):
        effective["refill_button_entity"] = button
    lid = choices.get("lid_entity")
    if isinstance(lid, str) and lid.startswith("binary_sensor."):
        effective["reset_door_sensor"] = lid


def _merged_custom_calibration(device: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
    """Merge default/profile/entity calibration layers without cross-device leakage."""
    custom = settings.get("custom_calibration")
    if not isinstance(custom, dict):
        return {}
    merged: dict[str, Any] = {}
    for key in reversed(_custom_calibration_keys(device)):
        value = custom.get(key)
        if not isinstance(value, dict):
            continue
        for name, raw in _normalize_calibration_layer(value).items():
            if isinstance(raw, dict) and isinstance(merged.get(name), dict):
                merged[name] = {**merged[name], **raw}
            else:
                merged[name] = raw
    return merged


def _normalize_calibration_layer(layer: dict[str, Any]) -> dict[str, Any]:
    """Normalize legacy aliases before applying this layer's precedence."""
    normalized = dict(layer)

    usage: dict[str, Any] = {}
    for key in ("water_per_m2", "usage_ml_per_m2"):
        value = layer.get(key)
        if isinstance(value, dict):
            usage.update(value)
    if usage:
        normalized["usage_ml_per_m2"] = usage
    normalized.pop("water_per_m2", None)

    active_minute_usage = _valid_rate_mapping(
        layer.get("usage_ml_per_active_minute")
    )
    if active_minute_usage:
        normalized["usage_ml_per_active_minute"] = active_minute_usage

    for canonical, legacy in (
        ("wash_volume_ml", "mop_wash_ml"),
        ("tracked_capacity_ml", "tank_ml"),
    ):
        canonical_value = _positive_optional(layer.get(canonical))
        legacy_value = _positive_optional(layer.get(legacy))
        if canonical_value is not None or legacy_value is not None:
            normalized[canonical] = (
                canonical_value if canonical_value is not None else legacy_value
            )
        normalized.pop(legacy, None)
    return normalized


def _apply_signal_overrides(
    device: dict[str, Any], settings: dict[str, Any]
) -> None:
    """Bind roles the user assigned by hand in the card.

    Automatic discovery fails closed for integrations this build has never
    seen, and refuses to guess between two equally ranked measurements.  Both
    are correct defaults, but they leave the user with a silent zero.  An
    explicit assignment is the most recent human decision about this device,
    so it wins over discovery and over authored YAML alike; clearing the field
    in the card restores automatic resolution.
    """
    overrides = settings.get("signal_overrides")
    if not isinstance(overrides, dict):
        return
    entry = overrides.get(str(device.get("vacuum_entity") or ""))
    if not isinstance(entry, dict):
        return
    signals = device.get("signals")
    signals = dict(signals) if isinstance(signals, dict) else {}
    # An assignment is only honoured for an entity that actually belongs to
    # this vacuum's device.  Binding another robot's area counter would make
    # both devices consume from one measurement without any visible symptom.
    siblings = device.get("sibling_entities")
    assignable = {
        str(item.get("entity_id"))
        for item in siblings
        if isinstance(item, dict) and item.get("entity_id")
    } if isinstance(siblings, list) and siblings else set()
    applied = False
    for role, entity_id in entry.items():
        role = str(role)
        if role not in _DIRECT_SIGNAL_FIELDS:
            continue
        if not isinstance(entity_id, str) or not entity_id.strip():
            continue
        entity_id = entity_id.strip()
        if role == "wash_completed_sensor" and entity_id.split(".", 1)[0] not in {"sensor", "counter"}:
            continue
        if assignable and entity_id not in assignable:
            continue
        device[role] = entity_id
        signals[role] = entity_id
        applied = True
    if applied:
        device["signals"] = signals
        device["signal_overrides_applied"] = sorted(
            role
            for role in entry
            if str(role) in _DIRECT_SIGNAL_FIELDS
            and isinstance(entry[role], str)
            and entry[role].strip()
            and (not assignable or entry[role].strip() in assignable)
        )


def _resolve_model_key(device: dict[str, Any]) -> str:
    """Resolve the canonical backend profile key for calibration lookup."""
    return str(resolve_profile(device).get("profile_key") or "")


def _merge_discovery(device: dict[str, Any], descriptor: dict[str, Any]) -> None:
    """Add descriptor metadata while keeping every explicit user field authoritative."""
    explicit_fields = _explicit_fields(device)
    generated_fields = _generated_fields(device)
    for key in generated_fields:
        if key in _BEHAVIOR_BINDING_FIELDS:
            device.pop(key, None)

    signals = descriptor.get("signals")
    if isinstance(signals, dict):
        if "signals" in explicit_fields:
            explicit_signals = device["signals"]
            if isinstance(explicit_signals, dict):
                for key, value in explicit_signals.items():
                    device.setdefault(key, value)
        else:
            effective_signals = dict(signals)
            for key in _DIRECT_SIGNAL_FIELDS:
                if key in explicit_fields:
                    if device.get(key):
                        effective_signals[key] = device[key]
                    else:
                        effective_signals.pop(key, None)
                elif key in signals and signals[key]:
                    device[key] = signals[key]
            device["signals"] = effective_signals

    locked = bool(device.get("profile_locked")) and "profile_locked" in explicit_fields
    if locked:
        locked_profile = resolve_profile(device)
        for key in _PROFILE_DESCRIPTOR_FIELDS:
            value = locked_profile.get(key)
            if value is not None and key not in explicit_fields:
                device[key] = value
    for key, value in descriptor.items():
        if key in {"entity_id", "vacuum_entity", "signals", "name"}:
            continue
        if locked and key in _PROFILE_DESCRIPTOR_FIELDS:
            continue
        if value is not None and key not in explicit_fields:
            device[key] = value
    if descriptor.get("name") and (not device.get("name") or device["name"] == device["vacuum_entity"]):
        device["name"] = str(descriptor["name"])


def _number(value: Any, default: float) -> float:
    parsed = _optional_number(value)
    return default if parsed is None else parsed


def _optional_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    except (TypeError, ValueError):
        return None


def _positive_optional(value: Any) -> float | None:
    parsed = _optional_number(value)
    return parsed if parsed is not None and parsed > 0 else None


def _valid_rate_mapping(value: Any) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    return {
        str(key): parsed
        for key, raw in value.items()
        if str(key).strip() and (parsed := _positive_optional(raw)) is not None
    }


def _with_default_rate(rates: dict[str, float]) -> dict[str, float]:
    """Add a deterministic middle-mode fallback to a model profile."""
    if not rates or "default" in rates:
        return dict(rates)
    for key in ("medium", "standard", "moderate", "balanced"):
        if key in rates:
            return {**rates, "default": rates[key]}
    ordered = sorted(rates.values())
    return {**rates, "default": ordered[len(ordered) // 2]}


def _explicit_fields(device: dict[str, Any]) -> set[str]:
    """Return fields supplied by settings rather than merged discovery data."""
    fields = device.get("_explicit_fields")
    if not isinstance(fields, (list, tuple, set, frozenset)):
        return set()
    return {str(field) for field in fields}


def _generated_fields(device: dict[str, Any]) -> set[str]:
    fields = device.get("_generated_fields")
    if not isinstance(fields, (list, tuple, set, frozenset)):
        return set()
    return {str(field) for field in fields}


_DIRECT_SIGNAL_FIELDS = {
    "wash_completed_sensor",
    "route_entity",
    "passes_entity",
    "wash_mode_entity",
    "wash_frequency_entity",
    "wash_area_threshold_entity",
    "wash_time_threshold_entity",
    "wash_temperature_entity",
    "status_sensor",
    "cleaning_active_sensor",
    "area_sensor",
    "mopped_distance_sensor",
    "area_unit_entity",
    "duration_sensor",
    "mop_mode_entity",
    "mop_intensity_entity",
    "cleaning_mode_entity",
    "mop_attached_sensor",
    "water_box_attached_sensor",
    "water_box_detached_sensor",
    "water_shortage_sensor",
    "dock_clean_water_sensor",
    "dock_dirty_water_sensor",
    "dock_error_sensor",
    "dock_status_sensor",
    "water_error_sensor",
    "tank_level_sensor",
    "dock_tank_level_sensor",
}
# When loaded standalone by pure tests, the normal fixed roles remain sufficient.
try:
    from .integration_adapters import CONTEXT_SETTING_ROLES
    _DIRECT_SIGNAL_FIELDS.update(CONTEXT_SETTING_ROLES)
    _DIRECT_SIGNAL_FIELDS.add("current_phase_sensor")
    _DIRECT_SIGNAL_FIELDS.update(key + "_sensor" for key in (
        "clean_water_tank_status", "dirty_water_tank_status", "low_water_warning", "drainage_status", "station_drainage_status"))
except ImportError:
    pass
_BEHAVIOR_BINDING_FIELDS = _DIRECT_SIGNAL_FIELDS | {
    "water_total_ml",
    "physical_learning_source_sensor",
    "tracked_capacity_ml",
    "tank_ml",
    "tracked_reservoir",
    "low_water_anchor_remaining_percent",
    "mop_attached_attribute",
    "mop_attachment_is_evidence",
    "status_attribute",
    "area_attribute",
    "area_attribute_unit",
    "duration_attribute",
    "duration_attribute_unit",
    "mop_intensity_attribute",
    "water_box_attached_attribute",
    "tank_semantics_confirmed",
    "mop_evidence_required",
    "signal_contract_version",
    "signals",
    "usage_ml_per_m2",
    "usage_ml_per_m",
    "dock_variant",
    "usage_ml_per_active_minute",
    "rate_signal",
    "water_per_m2",
    "intensity_factor",
    "wash_volume_ml",
    "mop_wash_ml",
    "accounting_evidence",
    "time_accounting_evidence",
    "estimated_m2_per_active_minute",
    "uncertainty_percent",
    "evidence",
    "profile_locked",
    "profile_override",
    "locked_profile",
    "brand_profile",
    "dock_error_sensor",
    "water_sensor",
    "water_used_sensor",
    "water_used_input",
    "dock_clean_water_sensor",
    "dock_dirty_water_sensor",
    "water_shortage_sensor",
    "reset_door_sensor",
    "filter_sensor",
    "last_session_sensor",
    "last_reset_entity",
    "main_brush_sensor",
    "side_brush_sensor",
    "filter_time_sensor",
    "sensor_dirty_sensor",
    "dock_brush_sensor",
    "dock_strainer_sensor",
    "mop_attached_sensor",
    "mop_drying_sensor",
    "duration_sensor",
    "last_clean_start",
    "last_clean_end",
    "charge_sensor",
}
_PROFILE_DESCRIPTOR_FIELDS = {
    "estimate_basis",
    "estimate_sources",
    "mop_system",
    "intensity_factor",
    "calibration_scope",
    "sources",
    "provenance",
    "water_anchor_reservoir",
    "water_anchor_reservoir_inferred",
    "refill_on_clear",
    "refill_on_clear_inferred",
    "profile_key",
    "profile_source",
    "profile_confidence",
    "capability",
    "evidence",
    "tracked_reservoir",
    "tracked_reservoir_inferred",
    "tracked_capacity_ml",
    "reservoirs_ml",
    "usage_ml_per_m2",
    "usage_ml_per_active_minute",
    "rate_signal",
    "wash_volume_ml",
    "accounting_evidence",
    "uncertainty_percent",
    "time_accounting_evidence",
    "estimated_m2_per_active_minute",
}


def _configuration_field_provenance(
    device: dict[str, Any],
) -> tuple[set[str], set[str]]:
    provenance = device.get("config_provenance")
    if isinstance(provenance, dict) and isinstance(
        provenance.get("authored_fields"), list
    ):
        authored = {str(key) for key in provenance["authored_fields"]}
        return authored, set(device) - authored - {"config_provenance"}

    defaults = legacy_profile_defaults(device.get("brand_profile"))
    if not defaults:
        return set(device) - {"config_provenance"}, set()

    explicit: set[str] = set()
    generated: set[str] = set()
    for key, value in device.items():
        if key == "config_provenance":
            continue
        if key in {"signals", "profile_locked"}:
            explicit.add(key)
        elif key == "brand_profile":
            (explicit if device.get("profile_locked") else generated).add(key)
        elif key in defaults and value == defaults[key]:
            generated.add(key)
        else:
            explicit.add(key)
    return explicit, generated


def _format_number(value: float) -> int | float:
    rounded = round(float(value), 1)
    return int(rounded) if rounded.is_integer() else rounded


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _datetime_from_ms(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
