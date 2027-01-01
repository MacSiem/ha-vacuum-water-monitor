"""Canonical vacuum model profiles and deterministic profile resolution."""

from __future__ import annotations

from copy import deepcopy
import json
import math
from datetime import date
from urllib.parse import urlparse
from pathlib import Path
import re
from typing import Any

try:
    from . import estimation
except ImportError:  # Direct-file loading used by the pure tests.
    import importlib.util as _importlib_util

    _estimation_spec = _importlib_util.spec_from_file_location(
        "vwm_standalone_estimation", Path(__file__).with_name("estimation.py")
    )
    assert _estimation_spec and _estimation_spec.loader
    estimation = _importlib_util.module_from_spec(_estimation_spec)
    _estimation_spec.loader.exec_module(estimation)


class CatalogValidationError(ValueError):
    """Raised when the shipped model catalog cannot be used safely."""


_CATALOG_PATH = Path(__file__).with_name("model_profiles.json")
_RESERVOIRS = {"dock_clean", "dock_dirty", "robot_clean", "robot_dirty", "detergent"}
_TRACKED_RESERVOIRS = _RESERVOIRS | {"legacy_tank"}

# Exact values written by the pre-5.2 card when it expanded BRAND_PROFILES into
# HA Store.  This is migration data, not another resolver: it is used only to
# distinguish generated legacy values from genuinely divergent authored ones.
_LEGACY_CARD_PROFILE_DEFAULTS: dict[str, dict[str, Any]] = {
    "roborock_s8_maxv_ultra": {
        "label": "Roborock S8 MaxV Ultra",
        "icon": "🦤",
        "water_total_ml": 3000,
        "vacuum_entity": "vacuum.roborock_s8_maxv_ultra",
        "dock_error_sensor": "sensor.roborock_s8_maxv_ultra_dock_error",
        "main_brush_sensor": "sensor.roborock_s8_maxv_ultra_main_brush_time_left",
        "side_brush_sensor": "sensor.roborock_s8_maxv_ultra_side_brush_time_left",
        "filter_time_sensor": "sensor.roborock_s8_maxv_ultra_filter_time_left",
        "sensor_dirty_sensor": "sensor.roborock_s8_maxv_ultra_sensor_time_left",
        "dock_brush_sensor": "sensor.roborock_s8_maxv_ultra_dock_maintenance_brush_time_left",
        "dock_strainer_sensor": "sensor.roborock_s8_maxv_ultra_dock_strainer_time_left",
        "dock_clean_water_sensor": "binary_sensor.roborock_s8_maxv_ultra_dock_clean_water_box",
        "dock_dirty_water_sensor": "binary_sensor.roborock_s8_maxv_ultra_dock_dirty_water_box",
        "water_shortage_sensor": "binary_sensor.roborock_s8_maxv_ultra_water_shortage",
        "mop_attached_sensor": "binary_sensor.roborock_s8_maxv_ultra_mop_attached",
        "mop_drying_sensor": "binary_sensor.roborock_s8_maxv_ultra_mop_drying",
        "area_sensor": "sensor.roborock_s8_maxv_ultra_cleaning_area",
        "duration_sensor": "sensor.roborock_s8_maxv_ultra_cleaning_time",
        "last_clean_start": "sensor.roborock_s8_maxv_ultra_last_clean_begin",
        "last_clean_end": "sensor.roborock_s8_maxv_ultra_last_clean_end",
        "charge_sensor": "sensor.roborock_s8_maxv_ultra_battery",
        "mop_mode_entity": "select.roborock_s8_maxv_ultra_mop_mode",
        "mop_intensity_entity": "select.roborock_s8_maxv_ultra_mop_intensity",
    },
    "roborock_q7": {
        "label": "Roborock Q7",
        "icon": "🦤",
        "water_total_ml": 200,
        "vacuum_entity": "vacuum.roborock_q7",
        "main_brush_sensor": "sensor.roborock_q7_main_brush_time_left",
        "side_brush_sensor": "sensor.roborock_q7_side_brush_time_left",
        "filter_time_sensor": "sensor.roborock_q7_filter_time_left",
        "charge_sensor": "sensor.roborock_q7_battery",
    },
    "dreame_l20_ultra": {
        "label": "Dreame L20 Ultra",
        "icon": "🤖",
        "water_total_ml": 4000,
        "vacuum_entity": "vacuum.dreame_l20_ultra",
        "charge_sensor": "sensor.dreame_l20_ultra_battery",
    },
    "irobot_j7": {
        "label": "iRobot j7+",
        "icon": "🦤",
        "water_total_ml": 0,
        "vacuum_entity": "vacuum.irobot_j7",
        "charge_sensor": "sensor.irobot_j7_battery_level",
    },
    "ecovacs": {
        "label": "Ecovacs (generic)",
        "icon": "🤖",
        "water_total_ml": 240,
        "vacuum_entity": "vacuum.ecovacs",
    },
    "generic": {"label": "Generic Vacuum", "icon": "🦤", "water_total_ml": 0},
}


def normalize_identifier(value: Any) -> str:
    """Normalize an HA/vendor identifier without relying on display labels."""
    normalized = re.sub(r"[^a-z0-9]+", "_", str(value or "").lower().replace("+", " plus ")).strip("_")
    return normalized


def load_catalog(path: Path | str = _CATALOG_PATH) -> dict[str, dict[str, Any]]:
    """Load and validate a catalog, failing closed on malformed records."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        raise CatalogValidationError(f"Unable to load model profile catalog: {err}") from err
    profiles = payload.get("profiles") if isinstance(payload, dict) else None
    if not isinstance(profiles, dict) or not profiles:
        raise CatalogValidationError("Catalog must contain a non-empty profiles object")

    validated: dict[str, dict[str, Any]] = {}
    aliases: set[str] = set()
    seen_model_ids: dict[str, str] = {}
    for key, record in profiles.items():
        if normalize_identifier(key) != key:
            raise CatalogValidationError(f"Profile key must be normalized: {key!r}")
        if not isinstance(record, dict):
            raise CatalogValidationError(f"Profile {key!r} must be an object")
        identifiers = record.get("identifiers")
        if not isinstance(identifiers, list) or not identifiers or not all(
            isinstance(value, str) and normalize_identifier(value) for value in identifiers
        ):
            raise CatalogValidationError(f"Profile {key!r} has invalid identifiers")
        normalized_identifiers = [normalize_identifier(value) for value in identifiers]
        all_identifiers = set(normalized_identifiers) | {key}
        if aliases.intersection(all_identifiers):
            raise CatalogValidationError(f"Profile {key!r} reuses a catalog identifier")
        aliases.update(all_identifiers)
        model_ids = record.get("model_ids") or []
        if not isinstance(model_ids, list):
            raise CatalogValidationError(f"Profile {key!r} has invalid model_ids")
        for mid in model_ids:
            norm_mid = normalize_identifier(mid)
            if not norm_mid:
                raise CatalogValidationError(f"Profile {key!r} has invalid model_id {mid!r}")
            owner = seen_model_ids.get(norm_mid)
            if owner is not None and owner != key:
                raise CatalogValidationError(f"Profile {key!r} reuses model_id {mid!r} from {owner!r}")
            seen_model_ids[norm_mid] = key

        reservoirs = record.get("reservoirs_ml")
        if not isinstance(reservoirs, dict) or set(reservoirs) != _RESERVOIRS:
            raise CatalogValidationError(
                f"Profile {key!r} reservoirs_ml must declare all reservoirs"
            )
        for reservoir, capacity in reservoirs.items():
            if capacity is not None and not _positive_number(capacity):
                raise CatalogValidationError(
                    f"Profile {key!r} reservoir {reservoir!r} must be positive or null"
                )
        tracked_reservoir = record.get("tracked_reservoir")
        if tracked_reservoir is not None and tracked_reservoir not in _TRACKED_RESERVOIRS:
            raise CatalogValidationError(f"Profile {key!r} has invalid tracked_reservoir")
        tracked_capacity = record.get("tracked_capacity_ml")
        if tracked_capacity is not None and not _positive_number(tracked_capacity):
            raise CatalogValidationError(f"Profile {key!r} tracked_capacity_ml must be positive or null")
        if (tracked_reservoir is None) != (tracked_capacity is None):
            raise CatalogValidationError(f"Profile {key!r} must pair tracked reservoir and capacity")
        if (
            tracked_reservoir in _RESERVOIRS
            and reservoirs[tracked_reservoir] != tracked_capacity
        ):
            raise CatalogValidationError(
                f"Profile {key!r} tracked_capacity_ml must match tracked_reservoir"
            )
        accounting = record.get("accounting")
        if not isinstance(accounting, dict) or not isinstance(
            accounting.get("usage_ml_per_m2"), dict
        ):
            raise CatalogValidationError(f"Profile {key!r} has invalid accounting")
        for rate in accounting["usage_ml_per_m2"].values():
            if not _positive_number(rate):
                raise CatalogValidationError(f"Profile {key!r} has invalid usage rate")
        minute_rates = accounting.get("usage_ml_per_active_minute", {})
        if not isinstance(minute_rates, dict) or any(
            not _positive_number(rate) for rate in minute_rates.values()
        ):
            raise CatalogValidationError(
                f"Profile {key!r} has invalid active-minute usage rate"
            )
        wash_volume = accounting.get("wash_volume_ml")
        if wash_volume is not None and not _positive_number(wash_volume):
            raise CatalogValidationError(f"Profile {key!r} has invalid wash volume")
        if accounting.get("evidence") != "not_published":
            raise CatalogValidationError(f"Profile {key!r} has invalid accounting evidence")
        if accounting["usage_ml_per_m2"] or minute_rates or wash_volume is not None:
            raise CatalogValidationError(
                f"Profile {key!r} must not ship an unverified consumption rate"
            )
        uncertainty = accounting.get("uncertainty_percent")
        if uncertainty is not None and (
            not _positive_number(uncertainty) or uncertainty > 100
        ):
            raise CatalogValidationError(
                f"Profile {key!r} has invalid uncertainty_percent"
            )
        if accounting.get("rate_signal") is not None:
            raise CatalogValidationError(f"Profile {key!r} has invalid rate_signal")
        if record.get("mop_system") is not None and record["mop_system"] not in estimation.MOP_SYSTEMS | {"none"}:
            raise CatalogValidationError(f"Profile {key!r} has invalid mop_system")
        if not isinstance(record.get("allow_class_prior", True), bool):
            raise CatalogValidationError(f"Profile {key!r} has invalid allow_class_prior")
        if not isinstance(record.get("allow_inferred_dock_anchor", True), bool):
            raise CatalogValidationError(f"Profile {key!r} has invalid allow_inferred_dock_anchor")
        if "estimate" in record:
            error = estimation.validate_estimate(key, record["estimate"])
            if error:
                raise CatalogValidationError(error)
        if record.get("capability") not in {"calibration_required", "manual_only"}:
            raise CatalogValidationError(f"Profile {key!r} has invalid capability")
        if record.get("confidence") not in {"high", "medium", "low"}:
            raise CatalogValidationError(f"Profile {key!r} requires confidence")
        provenance = record.get("provenance")
        if not isinstance(provenance, list) or not provenance:
            raise CatalogValidationError(f"Profile {key!r} requires provenance")
        for source in provenance:
            if not isinstance(source, dict) or not all(
                isinstance(source.get(field), str) and source[field]
                for field in ("source_type", "url", "claim", "last_verified")
            ):
                raise CatalogValidationError(f"Profile {key!r} has invalid provenance")
        for field in ("model_ids", "regional_skus", "observed_ha_identifiers", "integration_adapters", "available_signals", "unsupported_unknowns"):
            if not isinstance(record.get(field), list):
                raise CatalogValidationError(f"Profile {key!r} requires {field}")
        for observed in record["observed_ha_identifiers"]:
            if not isinstance(observed, dict):
                raise CatalogValidationError(f"Profile {key!r} invalid observed identifier")
            if observed.get("kind") == "registry_composite" and not all(
                isinstance(observed.get(field), str) and observed[field].strip()
                for field in ("manufacturer", "integration_adapter", "model", "model_id")
            ):
                raise CatalogValidationError(f"Profile {key!r} invalid registry composite")
        if not isinstance(record.get("sample_count"), int) or isinstance(record["sample_count"], bool) or record["sample_count"] < 0:
            raise CatalogValidationError(f"Profile {key!r} invalid sample_count")
        try:
            verified = date.fromisoformat(record["last_verified"])
            cutoff = date.fromisoformat(payload["cutoff_date"])
            if verified > cutoff:
                raise ValueError("after cutoff")
            for source in provenance:
                if date.fromisoformat(source["last_verified"]) > cutoff:
                    raise ValueError("source after cutoff")
                if urlparse(source["url"]).scheme not in {"https", "http"} or not urlparse(source["url"]).netloc:
                    raise ValueError("invalid source URL")
        except (KeyError, ValueError, TypeError) as error:
            raise CatalogValidationError(f"Profile {key!r} invalid date or URL") from error
        validated[key] = deepcopy(record)
    return validated


_MANUFACTURER_EQUIVALENTS = {
    "tp_link": "tapo",
    "tplink": "tapo",
    "dreametech": "dreame",
    "roborock_technology_co_ltd": "roborock",
}


def _token_match(normalized: str, candidate: str) -> bool:
    """True when `candidate` occurs in `normalized` on token boundaries."""
    return (normalized == candidate
            or normalized.startswith(candidate + "_")
            or normalized.endswith("_" + candidate)
            or ("_" + candidate + "_") in normalized)


def _canonical_manufacturer(normalized: str, known: set[str]) -> str:
    """Map a device-registry manufacturer string onto a catalog manufacturer.

    Returns "" when the vendor is not recognised, which keeps an unrelated
    manufacturer unresolved instead of matching a non-unique product id.
    """
    if not normalized:
        return ""
    direct = _MANUFACTURER_EQUIVALENTS.get(normalized, normalized)
    if direct in known:
        return direct
    for candidate in sorted(known):
        if _token_match(normalized, candidate):
            return candidate
    for alias, candidate in sorted(_MANUFACTURER_EQUIVALENTS.items()):
        if candidate in known and _token_match(normalized, alias):
            return candidate
    return ""


def canonical_manufacturer(value: Any) -> str:
    """Return the recognized catalog maker for registry comparisons."""
    known = {normalize_identifier(record.get("manufacturer")) for record in CATALOG.values()}
    known.discard("")
    return _canonical_manufacturer(normalize_identifier(value), known)


# Profiles and identifiers added after v5.18.0. Robots that matched no catalog
# entry in v5.18.0 learned their calibration_factor on generic_prior (7.0 ml/m2,
# wash 120 ml, uncertainty 65%). Tagging such matches lets
# estimation.apply_learned_base_rate_guard freeze the exact v5.18.0 base rates
# on upgrade instead of shifting ml/uncertainty onto the newly matched profile.
_POST_518_NEW_PROFILE_KEYS: frozenset[str] = frozenset({
    "dreame_l40_ultra_ae",
    "ecovacs_deebot_t30_pro_plus",
    "ecovacs_deebot_t30s_pro_omni",
    "ecovacs_deebot_t80s_omni",
    "ecovacs_deebot_x9_pro_omni",
    "narwal_flow",
    "narwal_flow_2",
    "narwal_freo_20",
    "narwal_freo_20_edge",
    "narwal_freo_x10_pro",
    "narwal_freo_z10_pro",
    "narwal_freo_z10_ultra",
    "narwal_freo_z_ultra",
    "roborock_q8_max",
})
_POST_518_ADDED_IDENTIFIERS: dict[str, frozenset[str]] = {
    "ecovacs_deebot_x2_omni": frozenset({"p7l7iu"}),
    "ecovacs_deebot_x8_pro_omni": frozenset({"n0vyif"}),
    "mova_v50_ultra_complete": frozenset({
        "mova_vacuum_r2582a", "mova_vacuum_r2582c", "mova_vacuum_r2582h", "mova_vacuum_r2582k",
    }),
    "roborock_q_revo": frozenset({"a75", "roborock_vacuum_a75"}),
    "roborock_qrevo_curv": frozenset({"a135", "roborock_vacuum_a135"}),
    "roborock_qrevo_edge": frozenset({"a197", "roborock_vacuum_a197"}),
    "roborock_qrevo_master": frozenset({"a117", "roborock_vacuum_a117"}),
    "roborock_qrevo_pro": frozenset({"a101", "roborock_vacuum_a101"}),
    "roborock_qrevo_s": frozenset({"a104", "roborock_vacuum_a104"}),
    "roborock_s8_pro_ultra": frozenset({"a70", "roborock_vacuum_a70"}),
    "roborock_saros_10": frozenset({"a147", "roborock_vacuum_a147"}),
    "roborock_saros_z70": frozenset({"a179", "roborock_vacuum_a179"}),
}


_POST_518_ADDED_CAPACITY_KEYS: frozenset[str] = frozenset({
    "eufy_omni_s2",
})


def _tag_post_518_match(resolved: dict[str, Any], device: dict[str, Any], indexes: dict[str, str]) -> dict[str, Any]:
    key = resolved.get("profile_key")
    if not key:
        return resolved
    if key in _POST_518_ADDED_CAPACITY_KEYS:
        resolved["catalog_capacity_added_post_518"] = True
    if key in _POST_518_NEW_PROFILE_KEYS:
        resolved["matched_via_post_518_catalog"] = True
        return resolved
    added = _POST_518_ADDED_IDENTIFIERS.get(key)
    if not added:
        return resolved
    lookup_values = (
        device.get("model_id"),
        device.get("model"),
        *_identifier_values(device),
        device.get("entity_id"),
        device.get("vacuum_entity"),
    )
    matched_old = False
    for raw in lookup_values:
        norm = normalize_identifier(raw)
        if not norm:
            continue
        if norm.startswith("vacuum_") and norm[7:] in indexes:
            norm = norm[7:]
        if indexes.get(norm) == key and norm not in added:
            matched_old = True
            break
    if not matched_old:
        resolved["matched_via_post_518_catalog"] = True
    return resolved


def _apply_community_approved_rate(
    device: dict[str, Any],
    resolved: dict[str, Any],
    community_rates: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply bundled approved community aggregate rate behind explicit/owner/learned rates (J4)."""
    table = COMMUNITY_APPROVED_RATES if community_rates is None else community_rates
    if not isinstance(table, dict) or not table.get("approved"):
        return resolved
    if resolved.get("accounting_evidence") != estimation.LABELED_ESTIMATE:
        return resolved
    if resolved.get("estimate_basis") not in {"class_prior", "generic_prior"}:
        return resolved
    if device.get("water_volume_sensor") or device.get("consumption_calibration"):
        return resolved
    try:
        from . import community_sharing as _cs
    except ImportError:
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location("vwm_standalone_cs", Path(__file__).with_name("community_sharing.py"))
        if not (_spec and _spec.loader):
            return resolved
        _cs = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_cs)
    model_id = resolved.get("profile_key") or device.get("model_id") or "unknown"
    dock_variant = _cs.resolve_dock_variant(device, resolved)
    mop_system = resolved.get("mop_system") or "unknown"
    match = _cs.resolve_hierarchical_rate(
        table,
        model_id=str(model_id),
        dock_variant=str(dock_variant),
        mop_system=str(mop_system),
        settings=device.get("settings") if isinstance(device.get("settings"), dict) else None,
    )
    if not match:
        return resolved
    rate = float(match["usage_ml_per_m2"])
    out = dict(resolved)
    orig_map = dict(resolved.get("usage_ml_per_m2") or {})
    int_map = dict(resolved.get("intensity_factor") or estimation._INTENSITY_FACTOR)
    rate_signal = str(resolved.get("rate_signal") or "mop_mode")
    out["pre_community_base_rates"] = {
        "usage_ml_per_m2": dict(orig_map),
        "usage_ml_per_active_minute": dict(resolved.get("usage_ml_per_active_minute") or {}),
        "wash_volume_ml": resolved.get("wash_volume_ml"),
        "intensity_factor": dict(int_map),
        "rate_signal": rate_signal,
        "estimate_basis": resolved.get("estimate_basis"),
        "uncertainty_percent": resolved.get("uncertainty_percent"),
        "mop_system": resolved.get("mop_system"),
        "profile_key": resolved.get("profile_key"),
    }
    base_std = float(orig_map.get("standard") or orig_map.get("default") or 0.0)
    normalized_rate = rate
    if match.get("level") == "robot_dock_settings" and isinstance(match.get("settings"), dict):
        s_meta = match["settings"]
        wl_alias = {"mild": "low", "light": "low", "moderate": "medium", "standard": "medium", "normal": "medium", "intense": "high", "strong": "high", "max": "extreme", "maximum": "extreme"}
        wl = wl_alias.get(str(s_meta.get("water_level") or ""), str(s_meta.get("water_level") or ""))
        if rate_signal != "mop_intensity" and wl in int_map:
            wl_mult = float(int_map[wl])
            if wl_mult > 0:
                normalized_rate /= wl_mult
        rt = str(s_meta.get("route") or "")
        if base_std > 0 and rt in orig_map and float(orig_map[rt]) > 0:
            normalized_rate /= float(orig_map[rt]) / base_std
    elif match.get("level") == "robot_dock_mixed":
        # The regression intercept is for base_route, not necessarily standard.
        rt = str(match.get("base_route") or "")
        if base_std > 0 and rt in orig_map and float(orig_map[rt]) > 0:
            normalized_rate /= float(orig_map[rt]) / base_std
    scale = 1.0
    if base_std > 0 and orig_map:
        scale = normalized_rate / base_std
        out["usage_ml_per_m2"] = {
            k: round(float(v) * scale, 3)
            for k, v in orig_map.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        if "default" not in out["usage_ml_per_m2"]:
            out["usage_ml_per_m2"]["default"] = round(normalized_rate, 3)
    else:
        out["usage_ml_per_m2"] = {"default": round(normalized_rate, 3), "standard": round(normalized_rate, 3)}
    # M8: apply regression wash_volume_ml directly when approved, else scale prior wash dose.
    if isinstance(match.get("wash_volume_ml"), (int, float)) and match["wash_volume_ml"] > 0:
        out["wash_volume_ml"] = round(max(30.0, min(600.0, float(match["wash_volume_ml"]))), 1)
    elif isinstance(out.get("wash_volume_ml"), (int, float)) and out["wash_volume_ml"] > 0 and scale > 0:
        out["wash_volume_ml"] = round(max(30.0, min(600.0, float(out["wash_volume_ml"]) * scale)), 1)
    # M8: apply approved per-setting rates from mixed-tank regression when available (any route prefix + aliases).
    if isinstance(match.get("setting_rates"), dict) and normalized_rate > 0:
        wl_alias_m8 = {"mild": "low", "light": "low", "moderate": "medium", "standard": "medium", "normal": "medium", "intense": "high", "strong": "high", "max": "extreme", "maximum": "extreme"}
        by_route: dict[str, dict[str, float]] = {}
        for k, v in match["setting_rates"].items():
            if not isinstance(k, str) or ":" not in k or not isinstance(v, (int, float)) or v <= 0:
                continue
            rt_k, wl_raw = k.split(":", 1)
            wl_k = wl_alias_m8.get(wl_raw, wl_raw)
            by_route.setdefault(rt_k, {})[wl_k] = float(v)
        out["community_setting_rates"] = {
            f"{route}:{level}": value
            for route, rates in by_route.items() for level, value in rates.items()
        }
        pref_route = str(match.get("base_route") or "")
        chosen_route = None
        for cand_rt in (pref_route, "standard", "normal"):
            if cand_rt and cand_rt in by_route:
                chosen_route = cand_rt
                break
        if chosen_route is None and by_route:
            chosen_route = sorted(by_route)[0]
        if chosen_route is not None:
            rt_rates = by_route[chosen_route]
            base_sr = rt_rates.get("medium") or normalized_rate
            if base_sr > 0:
                new_int = dict(int_map)
                for wl_k, sr_v in rt_rates.items():
                    new_int[wl_k] = round(max(0.2, min(3.0, float(sr_v) / float(base_sr))), 3)
                out["intensity_factor"] = new_int
    out["estimate_basis"] = "community_aggregate"
    out["uncertainty_percent"] = int(match["uncertainty_percent"])
    out["community_rate_level"] = match["level"]
    out["community_robot_count"] = match["robot_count"]
    out["community_capacity_basis"] = match["capacity_basis"]
    sources = list(out.get("estimate_sources") or [])
    sources.append(
        f"Approved community aggregate ({match['level']}, {match['robot_count']} robots, "
        f"basis={match['capacity_basis']}, CC BY 4.0)."
    )
    out["estimate_sources"] = sources
    return out


def resolve_profile(device: dict[str, Any] | None, catalog: dict[str, dict[str, Any]] | None = None,
                    community_rates: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve one profile using explicit configuration before registry metadata."""
    device = device if isinstance(device, dict) else {}
    catalog = CATALOG if catalog is None else catalog
    # A deliberate model lock is user configuration, independent of registry
    # manufacturer strings. Invalid locks still fall through to scoped lookup.
    locked = _first_profile(
        _catalog_indexes(catalog),
        device.get("profile_override"),
        device.get("locked_profile"),
        device.get("brand_profile") if device.get("profile_locked") else None,
    ) if device.get("profile_locked") else None
    if locked:
        return _adapter_estimate_policy(
            device,
            _apply_inferred_dock_signal_reservoir(
                device, _resolved(catalog[locked], locked, "locked_override", "high"), catalog[locked]
            ),
        )

    stated = normalize_identifier(device.get("manufacturer"))
    if stated:
        # A stated manufacturer always scopes the catalog: a bare Matter product
        # id is not unique across vendors. It must therefore stay unresolved for
        # an unknown vendor, while a known vendor written in registry form
        # ("Beijing Roborock Technology Co., Ltd.", "TP-Link Corporation
        # Limited") must still scope correctly. 5.5.0 compared the whole string
        # for equality, so those forms scoped the catalog to nothing and
        # discarded an otherwise exact model_id match.
        known = {normalize_identifier(record.get("manufacturer")) for record in catalog.values()}
        known.discard("")
        manufacturer = _canonical_manufacturer(stated, known)
        # dreame_vacuum states "Dreametech" for its sister brands too; the
        # registry model names the brand ("mova.vacuum.r2582h").
        brand = re.fullmatch(r"([a-z]+)\.vacuum\.[a-z0-9]+", str(device.get("model") or "").strip().lower())
        if (brand and manufacturer == "dreame"
                and device.get("integration_adapter") == "dreame_vacuum" and brand.group(1) == "mova"
                and "mova" in known):
            manufacturer = brand.group(1)
        catalog = {k: r for k, r in catalog.items()
                   if manufacturer and normalize_identifier(r.get("manufacturer")) == manufacturer}
    indexes = _catalog_indexes(catalog)

    # Compound registry facts are scoped to the exact observed maker and adapter.
    # Check ordinary model IDs first to retain their established precedence.
    profile_key = _first_profile(indexes, device.get("model_id"))
    if profile_key:
        return _apply_community_approved_rate(
            device,
            _tag_post_518_match(
                _adapter_estimate_policy(
                    device,
                    _apply_inferred_dock_signal_reservoir(
                        device, _resolved(catalog[profile_key], profile_key, "model_id", "high"), catalog[profile_key]
                    ),
                ),
                device, indexes,
            ),
            community_rates,
        )
    matches = [key for key, record in catalog.items()
               for observed in record.get("observed_ha_identifiers", [])
               if observed.get("kind") == "registry_composite"
               and all(normalize_identifier(device.get(field)) == normalize_identifier(observed.get(field))
                       and normalize_identifier(observed.get(field))
                       for field in ("manufacturer", "integration_adapter", "model", "model_id"))]
    if len(set(matches)) == 1:
        key = matches[0]
        return _apply_community_approved_rate(
            device,
            _tag_post_518_match(
                _adapter_estimate_policy(
                    device,
                    _apply_inferred_dock_signal_reservoir(
                        device, _resolved(catalog[key], key, "registry_composite", "high"), catalog[key]
                    ),
                ),
                device, indexes,
            ),
            community_rates,
        )

    for source, confidence, values in (
        ("model", "high", (device.get("model"),)),
        ("catalog_identifier", "medium", _identifier_values(device)),
        ("resolved_profile", "high", (device.get("profile_key"),)),
        ("legacy_brand_profile", "medium", (device.get("brand_profile"),)),
        ("entity_alias", "low", (device.get("entity_id"), device.get("vacuum_entity"))),
    ):
        profile_key = _first_profile(indexes, *values)
        if profile_key:
            return _apply_community_approved_rate(
                device,
                _tag_post_518_match(
                    _adapter_estimate_policy(
                        device,
                        _apply_inferred_dock_signal_reservoir(
                            device, _resolved(catalog[profile_key], profile_key, source, confidence), catalog[profile_key]
                        ),
                    ),
                    device, indexes,
                ),
                community_rates,
            )
    generic = _generic_unknown_model(device)
    if generic is not None:
        return _apply_community_approved_rate(device, generic, community_rates)
    return {
        "profile_key": None,
        "profile_source": "unknown",
        "profile_confidence": "none",
            "capability": "unknown",
            "evidence": None,
            "sources": [],
            "provenance": [],
        "tracked_reservoir": None,
        "tracked_capacity_ml": None,
        "reservoirs_ml": {},
        "usage_ml_per_m2": {},
        "usage_ml_per_active_minute": {},
        "wash_volume_ml": None,
        "accounting_evidence": None,
        "uncertainty_percent": None,
    }


# Signals that show the robot mops (audit J2 R3): only then may an unknown model
# be charged at the generic prior.
_MOP_EVIDENCE_ROLES = ("mop_mode_entity", "mop_intensity_entity", "mop_attached_sensor",
                       "water_box_attached_sensor", "water_box_detached_sensor", "cleaning_mode_entity")
_EXPOSURE_ROLES = ("area_sensor", "area_attribute", "duration_sensor", "duration_attribute")


def _signal(device: dict[str, Any], role: str) -> Any:
    signals = device.get("signals") if isinstance(device.get("signals"), dict) else {}
    return device.get(role) or signals.get(role)


# Words that name the product type, not a series (5.17.0 family prior).
_GENERIC_MODEL_TOKENS = frozenset({"deebot", "robot", "robotic", "vacuum", "cleaner", "mop", "and", "the"})
# Roller-mop variants are named apart within a series (Roborock "Flow").
_ROLLER_MARKERS = frozenset({"flow", "roller"})


def _model_tokens(value: Any) -> list[str]:
    return [token for token in normalize_identifier(value).split("_") if token and token not in _GENERIC_MODEL_TOKENS]


def family_mop_system(device: dict[str, Any], catalog: dict[str, dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """The mop system of an unknown model's series, from the catalogue (5.17.0).

    A model the catalogue does not know (a new Qrevo, a new Saros) usually
    shares its mop system with the catalogue records of the same maker whose
    names start with the same series words ("qrevo edge", "saros"), with the
    roller-mop variants ("Flow") as their own series. Only a unanimous series of
    at least two records (one for a named roller variant) is used; the rates stay the labelled class prior of
    that mop system (estimation.CLASS_PRIORS) and the band stays the cold one.
    Sources: the catalogue records' own provenance (model_profiles.json).
    """
    catalog = CATALOG if catalog is None else catalog
    known = {normalize_identifier(record.get("manufacturer")) for record in catalog.values()}
    known.discard("")
    maker = _canonical_manufacturer(normalize_identifier(device.get("manufacturer")), known)
    tokens = _model_tokens(device.get("model"))
    if not maker or not tokens:
        return None
    roller = bool(_ROLLER_MARKERS & set(tokens))
    best: list[tuple[str, str]] = []
    best_len = 0
    for key, record in catalog.items():
        system = record.get("mop_system")
        if normalize_identifier(record.get("manufacturer")) != maker or system not in estimation.CLASS_PRIORS:
            continue
        other = _model_tokens(record.get("model"))
        if bool(_ROLLER_MARKERS & set(other)) != roller:
            continue
        shared = 0
        for mine, theirs in zip(tokens, other):
            if mine != theirs:
                break
            shared += 1
        if shared == 0:
            continue
        if shared > best_len:
            best, best_len = [(key, system)], shared
        elif shared == best_len:
            best.append((key, system))
    systems = {system for _, system in best}
    # One record is enough only for a named roller variant ("... Flow").
    if len(systems) != 1 or len(best) < (1 if roller else 2):
        return None
    return {"mop_system": systems.pop(), "series": "_".join(tokens[:best_len]),
            "profiles": sorted(key for key, _ in best)[:6]}


_DOCK_TANK_SIGNALS = (
    "dock_clean_water_sensor",
    "clean_water_tank_status_sensor",
    "dock_dirty_water_sensor",
    "dirty_water_tank_status_sensor",
)


def _apply_inferred_dock_signal_reservoir(
    device: dict[str, Any],
    resolved: dict[str, Any],
    record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Infer dock_clean tracking from dock signals when a profile declares no reservoir (K1b/M12)."""
    if resolved.get("tracked_reservoir") is not None:
        return resolved
    has_dock_tank_signal = any(_signal(device, role) for role in _DOCK_TANK_SIGNALS)
    if record is not None and not record.get("allow_inferred_dock_anchor", True):
        # M12: stations without guaranteed clean-water wash dock never infer dock_clean from bare dock_error.
        if not has_dock_tank_signal:
            return resolved
    elif not (_signal(device, "dock_error_sensor") or has_dock_tank_signal):
        return resolved
    resolved.update(
        tracked_reservoir="dock_clean",
        tracked_reservoir_inferred=True,
        water_anchor_reservoir="dock_clean",
        water_anchor_reservoir_inferred=True,
        refill_on_clear=True,
        refill_on_clear_inferred=True,
    )
    if record is not None:
        resolved["inferred_dock_reservoir_post_518"] = True
    return resolved


def _generic_unknown_model(device: dict[str, Any]) -> dict[str, Any] | None:
    """An unknown model in a known integration that mops: the labelled generic prior.

    ±65 %, per m² when the cleaned area is reported, otherwise the active-time
    prior. Calibration from an empty tank, split measurements and the user's
    own rate take precedence; the tank size still has to come from the user.
    """
    if not any(_signal(device, role) for role in _MOP_EVIDENCE_ROLES):
        return None
    if not any(_signal(device, role) for role in _EXPOSURE_ROLES) and not _signal(device, "status_sensor") \
            and not device.get("integration_adapter"):
        return None
    family = family_mop_system(device)
    estimate = estimation.estimate_for_record({"mop_system": family["mop_system"] if family else "unknown"})
    resolved = {
        "profile_key": None,
        "profile_source": "unknown",
        "profile_confidence": "none",
        "capability": "automatic_estimate",
        "evidence": estimation.LABELED_ESTIMATE,
        "sources": [],
        "provenance": [],
        "tracked_reservoir": None,
        "tracked_capacity_ml": None,
        "reservoirs_ml": {},
        "usage_ml_per_m2": _with_default_rate(estimate["usage_ml_per_m2"]),
        "usage_ml_per_active_minute": {},
        "wash_volume_ml": estimate["wash_volume_ml"],
        "accounting_evidence": estimation.LABELED_ESTIMATE,
        "uncertainty_percent": estimate["uncertainty_percent"],
        "rate_signal": estimate["rate_signal"],
        "intensity_factor": estimate["intensity_factor"],
        "calibration_scope": "floor_only",
        "time_accounting_evidence": "not_published",
        "estimated_m2_per_active_minute": None,
        "mop_system": family["mop_system"] if family else "unknown",
        "estimate_basis": "generic_prior",
        "estimate_sources": estimate["estimate_sources"] + ([
            f"Mop system {family['mop_system']} inferred from the catalogue records of the same series "
            f"({', '.join(family['profiles'])}); rates are the labelled class prior of that system."]
            if family else []),
    }
    if family:
        resolved["estimate_family"] = family
        if family.get("profiles") and all(p in _POST_518_NEW_PROFILE_KEYS for p in family["profiles"]):
            resolved["matched_via_post_518_catalog"] = True
    _apply_inferred_dock_signal_reservoir(device, resolved)
    return _adapter_estimate_policy(device, resolved)


def _adapter_estimate_policy(device: dict[str, Any], resolved: dict[str, Any]) -> dict[str, Any]:
    """Native Tapo (TapoVac) reports cleaned area: it uses the labelled per-m2
    class prior and wash dose of its mop system, like other models without a
    published rate (5.16.0, #10). Its active-time counter never becomes a
    dose; calibration and your own rate still take precedence."""
    if device.get("integration_adapter") == "tapo_rv30" and resolved.get("estimate_basis"):
        resolved.update(usage_ml_per_active_minute={}, rate_signal="mop_intensity")
    return resolved


def _identifier_values(device: dict[str, Any]) -> tuple[Any, ...]:
    values = device.get("catalog_identifiers")
    if isinstance(values, (list, tuple)):
        return tuple(values)
    return (device.get("identifier"), device.get("catalog_identifier"))


def _catalog_indexes(catalog: dict[str, dict[str, Any]]) -> dict[str, str]:
    indexes: dict[str, str] = {}
    for key, record in catalog.items():
        indexes[normalize_identifier(key)] = key
        for identifier in record["identifiers"]:
            indexes[normalize_identifier(identifier)] = key
    return indexes


def _first_profile(indexes: dict[str, str], *values: Any) -> str | None:
    for value in values:
        normalized = normalize_identifier(value)
        if normalized in indexes:
            return indexes[normalized]
        if normalized.startswith("vacuum_") and normalized[7:] in indexes:
            return indexes[normalized[7:]]
    return None


def _resolved(record: dict[str, Any], key: str, source: str, confidence: str) -> dict[str, Any]:
    accounting = record["accounting"]
    area_rates = _with_default_rate(dict(accounting["usage_ml_per_m2"]))
    minute_rates = dict(accounting.get("usage_ml_per_active_minute", {}))
    tracked_reservoir, tracked_capacity = _tracked_reservoir(record)
    resolved = {
        "profile_key": key,
        "profile_source": source,
        "profile_confidence": confidence,
        "capability": record["capability"],
        "evidence": accounting["evidence"],
        "sources": [item["url"] for item in record["provenance"]],
        "provenance": deepcopy(record["provenance"]),
        "tracked_reservoir": tracked_reservoir,
        "tracked_capacity_ml": tracked_capacity,
        "reservoirs_ml": dict(record["reservoirs_ml"]),
        "usage_ml_per_m2": area_rates,
        "usage_ml_per_active_minute": minute_rates,
        "wash_volume_ml": accounting["wash_volume_ml"],
        "accounting_evidence": accounting["evidence"],
        "uncertainty_percent": None,
        "rate_signal": None,
        "time_accounting_evidence": "not_published",
        "estimated_m2_per_active_minute": None,
        "mop_system": record.get("mop_system") or "unknown",
        "estimate_basis": None,
    }
    if tracked_reservoir == "dock_clean" and record.get("allow_inferred_dock_anchor", True):
        # The dock's own empty-water state identifies the dock clean tank, and an
        # empty tank cleared to OK is a refill. It may be partial: the level stays
        # unknown until the user confirms it as full (card, Repairs) or declares
        # "I always refill to full"; Refilled remains the override.
        resolved["water_anchor_reservoir"] = "dock_clean"
        resolved["water_anchor_reservoir_inferred"] = True
        resolved["refill_on_clear"] = True
        resolved["refill_on_clear_inferred"] = True
    published = bool(area_rates or minute_rates or accounting["wash_volume_ml"] is not None)
    allow_estimate = record.get("allow_class_prior", True) or isinstance(record.get("estimate"), dict)
    estimate = None if published or not allow_estimate else estimation.estimate_for_record(record)
    if estimate:
        resolved.update(
            capability="automatic_estimate",
            evidence=estimation.LABELED_ESTIMATE,
            accounting_evidence=estimation.LABELED_ESTIMATE,
            usage_ml_per_m2=_with_default_rate(estimate["usage_ml_per_m2"]),
            intensity_factor=estimate["intensity_factor"],
            wash_volume_ml=estimate["wash_volume_ml"],
            rate_signal=estimate["rate_signal"],
            calibration_scope="floor_only",
            uncertainty_percent=estimate["uncertainty_percent"],
            estimate_basis=estimate["estimate_basis"],
            mop_system=estimate["mop_system"],
            estimate_sources=estimate["estimate_sources"],
        )
    return resolved


def _tracked_reservoir(record: dict[str, Any]) -> tuple[str | None, float | None]:
    """Use the declared tracked reservoir, else infer the clean-water supply."""
    if record.get("tracked_reservoir"):
        return record["tracked_reservoir"], record["tracked_capacity_ml"]
    reservoirs = record.get("reservoirs_ml") or {}
    for reservoir in ("dock_clean", "robot_clean"):
        if _positive_number(reservoirs.get(reservoir)):
            return reservoir, reservoirs[reservoir]
    return None, None


def _positive_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def _with_default_rate(rates: dict[str, float]) -> dict[str, float]:
    """Use the declared middle mode when an integration exposes no mode."""
    if not rates or "default" in rates:
        return rates
    for key in ("medium", "standard", "moderate", "balanced"):
        if key in rates:
            return {**rates, "default": rates[key]}
    ordered = sorted(rates.values())
    return {**rates, "default": ordered[len(ordered) // 2]}


def legacy_profile_defaults(profile_key: Any) -> dict[str, Any]:
    """Return exact pre-5.2 card expansion defaults for migration only."""
    normalized = normalize_identifier(profile_key)
    defaults = deepcopy(_LEGACY_CARD_PROFILE_DEFAULTS.get(normalized, {}))
    canonical = _catalog_indexes(CATALOG).get(normalized)
    if canonical:
        record = CATALOG[canonical]
        accounting = record["accounting"]
        defaults.setdefault("tracked_capacity_ml", record["tracked_capacity_ml"])
        defaults.setdefault("tracked_reservoir", record["tracked_reservoir"])
        defaults.setdefault("usage_ml_per_m2", accounting["usage_ml_per_m2"])
        defaults.setdefault(
            "usage_ml_per_active_minute",
            accounting.get("usage_ml_per_active_minute", {}),
        )
        defaults.setdefault("rate_signal", accounting.get("rate_signal", "mop_mode"))
        defaults.setdefault("water_per_m2", {})
        defaults.setdefault("intensity_factor", {})
        defaults.setdefault("wash_volume_ml", accounting.get("wash_volume_ml"))
        defaults.setdefault("mop_wash_ml", None)
        defaults.setdefault("accounting_evidence", accounting.get("evidence"))
        defaults.setdefault("evidence", accounting.get("evidence"))
    return defaults


CATALOG = load_catalog()


def load_community_approved_rates(path: Path | str | None = None) -> dict[str, Any]:
    """Load bundled approved community rates strictly from local file (fails closed).

    Accepts either ``{"schema_version": 1, "approved": [...]}`` or an aggregator
    document ``{"schema_version": 1, "aggregates": [...]}``, keeping ONLY entries
    explicitly marked ``status == "approved"``.
    """
    target = Path(path) if path is not None else Path(__file__).with_name("community_approved_rates.json")
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("schema_version") == 1:
            if isinstance(data.get("approved"), list):
                approved = [e for e in data["approved"] if isinstance(e, dict) and e.get("status") == "approved"]
                return {"schema_version": 1, "licence": data.get("licence") or "CC-BY-4.0", "approved": approved}
            if isinstance(data.get("aggregates"), list):
                approved = [e for e in data["aggregates"] if isinstance(e, dict) and e.get("status") == "approved"]
                return {"schema_version": 1, "licence": data.get("licence") or "CC-BY-4.0", "approved": approved}
    except (OSError, json.JSONDecodeError):
        pass
    return {"schema_version": 1, "licence": "CC-BY-4.0", "approved": []}


COMMUNITY_APPROVED_RATES = load_community_approved_rates()

# Consumption applicability is intentionally separate from capacity/model lookup.
# These axes are the v1 dataset contract; absent values never mean 'any'.
CONSUMPTION_SETTINGS = (
    'mop_mode', 'water_level', 'route', 'passes', 'wash_mode', 'wash_frequency',
    'wash_temperature', 'adaptive_mode', 'detergent_mode', 'cleaning_mode',
    'task_scope', 'suction_level', 'carpet_policy',
)
CONSUMPTION_AXES = (
    'model_id', 'sku', 'dock_variant', 'firmware', 'integration_id',
    'integration_version', 'reservoir', 'action',
)
_METHOD_UNITS = {'area': 'ml/m2', 'time': 'ml/min', 'action': 'ml/action', 'whole_cycle': 'ml/cycle'}
_METHOD_SIGNALS = {'area': 'area_m2', 'time': 'time_minutes', 'action': 'action_count', 'whole_cycle': 'cycle_count'}


def _known_context(context: Any) -> bool:
    if not isinstance(context, dict):
        return False
    def known(value):
        return isinstance(value, str) and value.strip() and value.lower() not in {'unknown', 'unavailable', 'none'}
    settings = context.get('settings')
    return (all(known(context.get(k)) for k in CONSUMPTION_AXES)
            and context.get('reservoir') in _RESERVOIRS
            and isinstance(settings, dict) and set(settings) == set(CONSUMPTION_SETTINGS)
            and all(known(v) for v in settings.values()))


def _canonical_observed(value: Any) -> Any:
    # Kept local so direct-file profile import/validation has no package dependency.
    if isinstance(value, list):
        return [_canonical_observed(item) for item in value]
    if isinstance(value, dict):
        observation = 'source_entity' in value and 'source' in value and 'value' in value
        return {k: _canonical_observed(v) for k, v in value.items() if not (observation and k == 'source_entity')}
    return value


def _compatible_context(left: dict, right: dict) -> bool:
    return (_known_context(left) and _known_context(right)
            and all(left[k] == right[k] for k in CONSUMPTION_AXES)
            and left['settings'] == right['settings']
            and _canonical_observed(left.get('observed_settings')) == _canonical_observed(right.get('observed_settings'))
            and left.get('signal_contract_version') == right.get('signal_contract_version'))


def _valid_consumption_record(record: Any, *, personal: bool = False) -> bool:
    if not isinstance(record, dict) or not _known_context(record.get('context')):
        return False
    method = record.get('method')
    if not isinstance(method, str) or method not in _METHOD_UNITS or record.get('unit') != _METHOD_UNITS[method]:
        return False
    if not _positive_number(record.get('coefficient')) or record.get('unknowns') != []:
        return False
    if not isinstance(record.get('scope'), str) or record.get('scope') not in {'floor_only', 'wash_only', 'whole_cycle'}:
        return False
    evidence_ids, provenance = record.get('evidence_ids'), record.get('provenance')
    if (not isinstance(record.get('id'), str) or not record['id']
            or not isinstance(evidence_ids, list) or not evidence_ids
            or any(not isinstance(v, str) or not v for v in evidence_ids)
            or not isinstance(provenance, list) or not provenance
            or any(not isinstance(v, dict) or not v.get('claim') for v in provenance)):
        return False
    if not isinstance(record.get('review'), dict) or record['review'].get('status') == 'revoked':
        return False
    if not personal:
        if record.get('accounting_contract') != 'v2' or record.get('evidence_class') != 'empirical':
            return False
        scopes = {'floor_only': {'area', 'time'}, 'wash_only': {'action'}, 'whole_cycle': {'whole_cycle'}}
        if method not in scopes[record['scope']]:
            return False
        for source in provenance:
            try:
                if source.get('type') == 'synthetic' or urlparse(source.get('url', '')).scheme != 'https':
                    return False
                date.fromisoformat(source['date'])
            except (KeyError, ValueError, TypeError):
                return False
        review = record.get('review') or {}
        validation = record.get('validation') or {}
        if not isinstance(review, dict) or not isinstance(validation, dict):
            return False
        if review.get('status') != 'approved' or not review.get('reviewer') or record.get('confidence') != 'validated':
            return False
        training, holdout = validation.get('training_ids'), validation.get('validation_ids')
        if not isinstance(training, list) or not isinstance(holdout, list) or not training or not holdout:
            return False
        if any(not isinstance(v, str) for v in training + holdout) or set(training) & set(holdout):
            return False
        if len(set(training)) < 3 or len(set(holdout)) < 5:
            return False
        if not _positive_number(validation.get('device_count')) or validation['device_count'] < 3:
            return False
        for key in ('max_error_ml', 'max_relative_error'):
            value = validation.get(key)
            if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                return False
    elif not record.get('device_id'):
        return False
    domain = record.get('exposure_domain')
    return (isinstance(domain, dict) and _positive_number(domain.get('min'))
            and _positive_number(domain.get('max')) and domain['min'] <= domain['max'])


def _valid_labeled_estimate(record: Any) -> bool:
    """Accept display-only estimates; they never become accounting profiles."""
    if not isinstance(record, dict) or record.get('kind') != 'estimate':
        return False
    context, quantity = record.get('context'), record.get('quantity')
    required = ('id', 'label', 'source_type', 'confidence', 'basis_kind', 'method')
    if (record.get('estimate_readiness') != 'labeled_runtime_estimate'
            or any(not isinstance(record.get(key), str) or not record[key] for key in required)
            or not isinstance(record.get('basis_ids'), list) or not record['basis_ids']
            or any(not isinstance(value, str) or not value for value in record['basis_ids'])
            or not isinstance(context, dict)
            or not all(isinstance(context.get(key), str) and context[key] for key in ('model_id', 'reservoir', 'action'))
            or not isinstance(quantity, dict) or quantity.get('unit') != 'ml/action'
            or not _positive_number(quantity.get('value'))
            or not isinstance(record.get('limitations'), list) or not record['limitations']
            or not isinstance(record.get('provenance'), list) or not record['provenance']
            or not isinstance(record.get('unknowns'), list) or not record['unknowns']):
        return False
    return all(isinstance(item, str) and item for item in record['limitations']) and all(
        isinstance(item, dict) and isinstance(item.get('claim'), str) and item['claim']
        for item in record['provenance'])


def _estimate_matches(context: dict, estimate_context: dict) -> bool:
    """Match every stated constraint, while null dataset fields remain unstated."""
    for key, value in estimate_context.items():
        if key == 'settings':
            if not isinstance(value, dict):
                return False
            actual = context.get('settings')
            if not isinstance(actual, dict):
                return False
            if any(required is not None and actual.get(name) != required for name, required in value.items()):
                return False
        elif value is not None and context.get(key) != value:
            return False
    return True


def resolve_consumption_profile(context: dict, signals: dict | None = None,
                                calibration: dict | None = None, dataset: dict | None = None) -> dict:
    """Select evidence for one reservoir/action without guessing missing axes.

    Callers supply canonical observed context, not display labels or model aliases.
    Configured physical sensors remain authoritative through gaps. v1 has no
    equivalence/fallback contract, so an inapplicable model remains unknown.
    """
    signals = signals if isinstance(signals, dict) else {}
    context = context if isinstance(context, dict) else {}
    dataset = dataset if isinstance(dataset, dict) else CONSUMPTION_SNAPSHOT
    def unknown(reason):
        return {'source': 'unknown', 'method': None, 'reason': reason, 'profile_id': None,
                'coefficient': None, 'evidence_ids': [], 'validation': None,
                'dataset_version': dataset.get('dataset_version')}
    if signals.get('volume_sensor_configured'):
        if not context.get('reservoir') or signals.get('reservoir') != context.get('reservoir'):
            return unknown('real_sensor_reservoir_unverified')
        volume = signals.get('volume_ml')
        if type(volume) not in (int, float) or not math.isfinite(volume) or volume < 0:
            return unknown('real_sensor_unavailable')
        return {**unknown(None), 'source': 'real_sensor', 'method': 'volume', 'volume_ml': volume}
    if not _known_context(context):
        return unknown('incomplete_context')
    personal_records = calibration if isinstance(calibration, list) else [calibration]
    candidates = [(r, 'device_calibration') for r in personal_records
                  if _valid_consumption_record(r, personal=True)
                  and r['device_id'] == context.get('device_id')
                  and _compatible_context(context, r['context'])]
    if candidates:
        pass
    else:
        if type(dataset.get('schema_version')) is not int or dataset['schema_version'] != 2:
            return unknown('legacy_evidence_only' if dataset.get('schema_version') == 1 else 'dataset_schema_unsupported')
        records = dataset.get('profiles')
        records = records if isinstance(records, list) else []
        candidates = [(r, 'verified_model') for r in records
                      if _valid_consumption_record(r) and _compatible_context(context, r['context'])]
        if not candidates:
            estimates = dataset.get('estimates')
            estimates = estimates if isinstance(estimates, list) else []
            compatible_estimates = [record for record in estimates
                                    if _valid_labeled_estimate(record)
                                    and _estimate_matches(context, record['context'])]
            if len(compatible_estimates) == 1:
                record = compatible_estimates[0]
                return {**unknown(None), 'source': 'manufacturer_data', 'method': 'action',
                        'estimate_id': record['id'], 'label': record['label'],
                        'source_type': record['source_type'], 'confidence': record['confidence'],
                        'estimate_method': record['method'], 'basis_ids': deepcopy(record['basis_ids']),
                        'limitations': deepcopy(record['limitations']), 'quantity': deepcopy(record['quantity']),
                        'provenance': deepcopy(record['provenance'])}
            return unknown('context_mismatch' if records or estimates else 'no_compatible_profile')
    eligible = []
    for record, source in candidates:
        exposure = signals.get(_METHOD_SIGNALS[record['method']])
        domain = record['exposure_domain']
        if _positive_number(exposure) and domain['min'] <= exposure <= domain['max']:
            eligible.append((record, source))
    if not eligible:
        return unknown('exposure_outside_validated_domain')
    if len(eligible) != 1:
        return unknown('ambiguous_profiles')
    record, source = eligible[0]
    return {'source': source, 'method': record['method'], 'reason': None,
            'profile_id': record['id'], 'coefficient': record['coefficient'],
            'unit': record['unit'], 'scope': record['scope'],
            'evidence_ids': deepcopy(record['evidence_ids']),
            'provenance': deepcopy(record['provenance']),
            'confidence': 'device_calibrated' if source == 'device_calibration' else record['confidence'],
            'validation': deepcopy(record.get('validation')),
            'exposure_domain': deepcopy(record['exposure_domain']),
            'dataset_version': dataset.get('dataset_version'), 'source_revision': dataset.get('source_revision')}


def _load_consumption_snapshot():
    try:
        value = json.loads(Path(__file__).with_name('consumption_snapshot.json').read_text(encoding='utf-8'))
        if isinstance(value, dict) and type(value.get('schema_version')) is int and value.get('schema_version') in {1, 2} and isinstance(value.get('profiles'), list):
            value.setdefault('estimates', [])
            return value
    except (OSError, ValueError):
        pass
    return {'schema_version': 1, 'profiles': [], 'estimates': [], 'dataset_version': None}


CONSUMPTION_SNAPSHOT = _load_consumption_snapshot()
