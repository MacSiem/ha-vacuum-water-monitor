"""Opt-in aggregated community consumption database sharing (VWM 5.20.0).

Design principles (modelled on Home Assistant Analytics):
- OFF by default; legacy ``sharing_intro_choice`` and ``calibration_sharing``
  never grant consent for automatic submission.
- Strict allowlist schema shared with the Cloudflare Worker intake. Never emits
  names, entity IDs, HA installation/device IDs, serial numbers, MAC/IP,
  accounts, rooms, maps, hours, daily dates, timezones, countries or free text.
- Rounded cumulative totals (area to 10 m2, duration to 10 min, water to 100 ml),
  never individual single-run cleaning sessions. One robot = one pseudonymous
  UUIDv4 ``contributor_id`` paired with a local-only ``delete_secret`` stored
  inside Home Assistant Store.
- HTTPS backend submission via HA's shared aiohttp session, short timeout,
  random jitter, at most once per week and only after a new accepted tank.
  Silent retry on network failure; never affects local water accounting.
- Respects server ``{"status": "stop"}`` kill switch.
"""

from __future__ import annotations

import asyncio
import copy
import datetime as dt
import json
import logging
import math
from pathlib import Path
import random
import re
import secrets
from typing import Any
from uuid import UUID, uuid4

_LOGGER = logging.getLogger(__name__)

CONSENT_VERSION = "2027-01-01.v3"
SCHEMA_VERSION = 1
LICENCE = "CC-BY-4.0"
WEEK_SECONDS = 7 * 24 * 60 * 60
BACKOFF_BASE_SECONDS = 3600
BACKOFF_MAX_SECONDS = 24 * 3600
DEFAULT_JITTER_MAX_SECONDS = 300.0
SEND_TIMEOUT_SECONDS = 10
MAX_PAYLOAD_BYTES = 48 * 1024
MAX_TANK_COMPOSITIONS = 24
MAX_RECENT_TANKS = 24
COMMUNITY_USER_AGENT = "Vacuum-Water-Monitor-HA/5.20.0"
DEFAULT_ENDPOINT_URL = "https://vwm-intake.macsiem.dev/v1/summary"
PRIVACY_POLICY_URL = "https://macsiem.dev/privacy/vacuum-water-monitor/"

COMMUNITY_INTERNAL_KEY = "community_sharing_internal"
COMMUNITY_SETTINGS_KEY = "community_sharing"

ALLOWED_SETTINGS_VOCAB: dict[str, frozenset[str]] = {
    "water_level": frozenset({
        "off", "low", "mild", "light", "medium", "moderate", "standard", "normal",
        "high", "intense", "strong", "extreme", "max", "maximum", "ultrahigh", "ultra_high",
        "custom", "other",
    }),
    "route": frozenset({
        "fast", "standard", "deep", "deep_plus", "normal", "quick", "intensive",
        "smart", "gentle", "custom", "other",
    }),
    "passes": frozenset({"1", "2", "3", "other"}),
    "cleaning_mode": frozenset({
        "vac_and_mop", "vacuum_and_mop", "vacuum_only", "vac_only", "mop_only",
        "vacuum", "mopping", "sweeping", "sequential", "mop_after_vacuum",
        "clean_genius", "cleangenius", "smart", "custom", "other",
    }),
    "wash_frequency": frozenset({
        "by_area", "by_time", "by_room", "after_room", "smart", "default",
        "balanced", "deep", "water_saving", "custom", "other",
    }),
    "wash_mode": frozenset({
        "light", "standard", "balanced", "deep", "smart", "eco", "normal",
        "intensive", "mild", "heavy", "water_saving", "custom", "other",
    }),
    "wash_temperature": frozenset({
        "cold", "normal", "warm", "hot", "max", "room_temperature", "custom", "other",
    }),
    "suction_level": frozenset({
        "off", "quiet", "silent", "low", "balanced", "standard", "normal", "medium",
        "turbo", "strong", "high", "max", "max_plus", "ultra", "custom", "other",
    }),
    "carpet_policy": frozenset({
        "ignore", "avoid", "rise", "lift", "detach", "auto_lift", "adapt",
        "vacuum_only", "cross", "custom", "other",
    }),
    "task_scope": frozenset({
        "full", "all", "room", "rooms", "segment", "segments", "zone", "zones",
        "spot", "area", "custom", "other",
    }),
    "adaptive_mode": frozenset({
        "off", "on", "auto", "smart", "clean_genius", "cleangenius", "eco",
        "deep", "routine", "vac_then_mop", "vac_and_mop", "custom", "other",
    }),
    "detergent_mode": frozenset({
        "off", "on", "auto", "standard", "low", "high", "mop_only", "wash_only",
        "both", "custom", "other",
    }),
    "wash_area_threshold_m2": frozenset({"off", "custom", "other"}),
    "wash_time_threshold_min": frozenset({"off", "custom", "other"}),
}
ALLOWED_MOP_SYSTEMS = frozenset({"pad", "rotating_pads", "roller", "unknown"})
ALLOWED_DOCK_VARIANTS = frozenset({"tank", "plumbed", "no_dock", "unknown"})
ALLOWED_RESERVOIRS = frozenset({"dock_clean", "dock_dirty", "robot_clean", "robot_dirty", "detergent", "legacy_tank"})
ALLOWED_CAPACITY_BASIS = frozenset({"nominal_capacity", "measured"})
ALLOWED_CAPACITY_SOURCES = frozenset({"catalog", "user", "sensor", "unknown"})
ALLOWED_MEASUREMENT_SOURCES = frozenset({
    "real_sensor", "measured_volume", "nominal_capacity", "unconfirmed_repeatability", "unlearned",
})
ALLOWED_RUN_MODES = frozenset({"simultaneous", "sequential", "mixed"})
ALLOWED_TANK_STATUSES = frozenset({
    "accepted", "unconfirmed_learned", "unconfirmed_assumed_full", "pre_learning", "rejected",
})
ALLOWED_FULL_SOURCES = frozenset({"user_confirmed", "hardware_pair", "dock_cleared_assumed", "declared_practice", "unknown"})
ALLOWED_EMPTY_SOURCES = frozenset({"dock_alarm", "robot_alarm", "user_marked", "volume_sensor", "unknown"})
ALLOWED_REJECTION_REASONS = frozenset({
    "over_capacity", "out_of_range", "outlier", "incomplete_cycle", "setting_crossing",
    "too_short", "partial_refill_possible", "unconfirmed_pending", "other",
})
ALLOWED_INTEGRATIONS = frozenset({
    "roborock", "dreame_vacuum", "ecovacs", "xiaomi_miio", "xiaomi_home", "xiaomi_miot",
    "tapo_rv30", "tplink", "matter", "valetudo", "roomba", "smartthings",
    "robovac_mqtt", "eufy", "eufy_clean", "narwal", "narwal_integration",
    "switchbot", "switchbot_cloud", "eureka", "mqtt", "generic", "other",
})

TOP_KEYS = frozenset({
    "schema_version", "licence", "consent_version", "contributor_id",
    "robot", "buckets", "tank_compositions", "recent_tanks", "cumulative", "quality",
})
ROBOT_KEYS = frozenset({
    "model_id", "family", "dock_variant", "dock_features", "integration_id",
    "integration_version", "firmware_version", "app_version", "mop_system",
    "tracked_reservoir", "capacity_ml", "capacity_basis", "capacity_source",
})
DOCK_FEATURE_KEYS = frozenset({"plumbed", "hot_wash", "detergent_auto"})
BUCKET_KEYS = frozenset({
    "settings", "mixed_settings", "usage_ml_per_m2", "usage_ml_per_min",
    "assumed_wash_ml_per_wash", "base_rate_ml_per_m2", "learned_factor",
    "tank_count", "spread_percent", "post_learn_error_percent",
    "total_area_m2_rounded", "total_duration_min_rounded", "cleaning_run_count",
    "tank_water_target_ml_rounded", "predicted_water_ml_rounded",
    "wash_count_completed", "wash_count_failed",
    "assumed_wash_water_ml_rounded", "measured_water_ml_rounded", "other_dock_water_ml_rounded",
    "measurement_source", "run_mode",
    "full_sources", "empty_sources", "uncertain_cycle_share",
})
COMPOSITION_KEYS = frozenset({
    "tank_water_target_ml_rounded", "predicted_water_ml_rounded",
    "measured_water_ml_rounded", "other_dock_water_ml_rounded",
    "tank_status", "measurement_source", "run_mode", "session_count", "components",
})
COMPONENT_KEYS = frozenset({
    "settings", "area_m2_rounded", "duration_min_rounded",
    "wash_count_completed", "wash_count_failed", "session_count",
    "assumed_floor_ml_rounded", "assumed_wash_ml_rounded", "merged_other",
})
RECENT_TANK_KEYS = frozenset({
    "tank_status", "rejection_reason", "mixed_settings", "measurement_source", "run_mode",
    "tank_water_target_ml_rounded", "predicted_water_ml_rounded", "measured_water_ml_rounded",
    "area_m2_rounded", "duration_min_rounded", "wash_count_completed", "wash_count_failed",
})
CUMULATIVE_KEYS = frozenset({
    "tanks_total", "tanks_accepted", "tanks_unconfirmed_learned", "tanks_unconfirmed_assumed_full",
    "tanks_pre_learning", "tanks_rejected",
    "total_area_m2_rounded", "total_duration_min_rounded", "total_cleaning_runs",
    "wash_count_completed", "wash_count_failed",
    "tank_water_target_ml_rounded", "predicted_water_ml_rounded",
    "assumed_wash_water_ml_rounded", "measured_water_ml_rounded", "other_dock_water_ml_rounded",
})
QUALITY_KEYS = frozenset({
    "uncertain_cycle_share", "rejection_reasons", "unmapped_setting_fields",
    "trimmed_compositions_count", "trimmed_recent_tanks_count",
})
SETTING_KEYS = frozenset(ALLOWED_SETTINGS_VOCAB)

ALLOWED_FAMILIES = frozenset({
    "cecotec", "commodore", "dreame", "ecovacs", "eufy", "eureka", "ikohs", "irobot",
    "mova", "narwal", "proscenic", "roborock", "samsung", "switchbot", "tapo", "viomi",
    "xiaomi", "unknown",
})


def _load_catalog_model_keys() -> frozenset[str]:
    path = Path(__file__).with_name("model_profiles.json")
    try:
        profiles = json.loads(path.read_text(encoding="utf-8")).get("profiles") or {}
        return frozenset(str(k).strip().lower() for k in profiles if isinstance(k, str))
    except (OSError, json.JSONDecodeError):
        return frozenset()


# profiles is already loaded when the integration module is imported by HA.
# Reuse its in-memory catalog; do not read JSON on the event loop. Direct-file
# tests have no package and use the standalone loader instead.
try:
    from .profiles import CATALOG as _CATALOG
except ImportError:
    CATALOG_MODEL_KEYS: frozenset[str] = _load_catalog_model_keys()
else:
    CATALOG_MODEL_KEYS: frozenset[str] = frozenset(str(k).strip().lower() for k in _CATALOG)
_VENDOR_MODEL_ID_RE = re.compile(
    r"^(?:(?:roborock|dreame|mova|xiaomi|viomi|roidmi|ijai)\.vacuum\.[a-z0-9]{2,16}|rv[0-9]{2}[a-z0-9]{0,8}|t2[0-9]{3}[a-z0-9]{0,4})$"
)
_VERSION_RE = re.compile(r"^[0-9]{1,4}(?:\.[0-9]{1,3}){1,2}$")
_FIRMWARE_RE = re.compile(r"^[0-9]{1,4}(?:\.[0-9]{1,5}){1,3}$")
_IP_LIKE_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$")


def _clean_version(value: Any) -> str | None:
    if type(value) is not str or _IP_LIKE_RE.fullmatch(value):
        return None
    return value if _VERSION_RE.fullmatch(value) else None


def _clean_firmware_version(value: Any) -> str | None:
    if type(value) is not str or "\n" in value or "\r" in value:
        return None
    text = value.strip()
    if not text or _IP_LIKE_RE.fullmatch(text):
        return None
    return text if _FIRMWARE_RE.fullmatch(text) else None


def _is_allowed_model_id(value: Any) -> bool:
    if type(value) is not str:
        return False
    return value == "unknown" or value in CATALOG_MODEL_KEYS or bool(_VENDOR_MODEL_ID_RE.fullmatch(value))


def _clean_model_id(value: Any, *, profile_key: Any = None) -> str:
    """Allow ONLY exact catalog keys or strict vendor hardware model patterns (J7/K10)."""
    if type(profile_key) is str:
        pk = profile_key.strip().lower()
        if "\n" not in profile_key and "\r" not in profile_key and pk in CATALOG_MODEL_KEYS:
            return pk
    if type(value) is not str:
        return "unknown"
    if "\n" in value or "\r" in value:
        return "unknown"
    text = value.strip().lower()
    if not text or _IP_LIKE_RE.fullmatch(text):
        return "unknown"
    if text in CATALOG_MODEL_KEYS or _VENDOR_MODEL_ID_RE.fullmatch(text):
        return text
    return "unknown"


def _clean_family(value: Any, *, model_id: str = "unknown") -> str:
    if model_id != "unknown" and ("_" in model_id or "." in model_id):
        prefix = re.split(r"[._]", model_id, maxsplit=1)[0]
        if prefix in ALLOWED_FAMILIES:
            return prefix
    if type(value) is str:
        low = value.strip().lower()
        if low in ALLOWED_FAMILIES:
            return low
        for fam in sorted(ALLOWED_FAMILIES):
            if fam != "unknown" and low.startswith(fam):
                return fam
    return "unknown"


def _round_to_step(value: Any, step: int) -> int:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value <= 0:
        return 0
    return int(round(float(value) / step) * step)


def _clean_positive(value: Any, *, max_val: float, digits: int = 2) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        return None
    if value <= 0 or value > max_val:
        return None
    return round(float(value), digits)


def _clean_percent(value: Any, *, min_val: float = 0.0, max_val: float = 100.0) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        return None
    if value < min_val or value > max_val:
        return None
    return round(float(value), 1)


def _clean_setting(key: str, value: Any, *, unmapped: set[str] | None = None) -> str | None:
    if value is None:
        return None
    if type(value) is bool:
        norm = "on" if value else "off"
    elif isinstance(value, (int, float)) and math.isfinite(value):
        norm = str(int(value)) if float(value).is_integer() else str(round(float(value), 1))
    elif type(value) is str:
        norm = value.strip().lower().replace(" ", "_")
    else:
        if unmapped is not None and key in SETTING_KEYS:
            unmapped.add(key)
        return "other"
    if not norm or norm in {"unknown", "unavailable", "none"}:
        return None
    if norm in ALLOWED_SETTINGS_VOCAB.get(key, frozenset()):
        return norm
    if key == "water_level" and re.fullmatch(r"[0-9]{1,3}", norm) and int(norm) <= 100:
        return norm
    if key == "wash_frequency" and re.fullmatch(r"[0-9]{1,3}(?:min|m2)", norm):
        num = int(re.match(r"[0-9]+", norm).group(0))
        if 0 < num <= 120:
            return norm
    if key == "wash_area_threshold_m2" and re.fullmatch(r"[0-9]{1,3}", norm) and 1 <= int(norm) <= 200:
        return norm
    if key == "wash_time_threshold_min" and re.fullmatch(r"[0-9]{1,3}", norm) and 1 <= int(norm) <= 180:
        return norm
    if key == "wash_temperature" and re.fullmatch(r"[0-9]{1,3}(?:_c)?", norm):
        num = int(norm[:-2] if norm.endswith("_c") else norm)
        if 15 <= num <= 100:
            return f"{num}_c"
    if key == "passes" and re.fullmatch(r"[1-3]", norm):
        return norm
    if unmapped is not None and key in SETTING_KEYS:
        unmapped.add(key)
    return "other"


def _is_valid_setting(key: str, value: Any) -> bool:
    if value is None:
        return True
    if type(value) is not str:
        return False
    return _clean_setting(key, value) == value


def _clean_full_source(raw: Any) -> str:
    text = str(raw or "").lower()
    if text in {"card", "service", "button", "entity", "repair"}:
        return "user_confirmed"
    if text in {"lid_and_clean_tank_removed", "refill_after_empty"}:
        return "hardware_pair"
    if text == "declared_full_refill_practice":
        return "declared_practice"
    if text in {"dock_cleared", "dock_cleared_assumed"}:
        return "dock_cleared_assumed"
    return "unknown"


def _clean_empty_source(raw: Any) -> str:
    text = str(raw or "").lower()
    if text in {"dock_error", "dock_clean_water", "dock_clean_box", "dock_alarm"}:
        return "dock_alarm"
    if text in {"robot_alarm", "water_shortage"}:
        return "robot_alarm"
    if text in {"user_empty", "user_marked"}:
        return "user_marked"
    if text in {"real_sensor", "volume_sensor"}:
        return "volume_sensor"
    return "unknown"


def _clean_rejection(raw: Any) -> str:
    text = str(raw or "").lower()
    for needle, key in (
        ("over_capacity", "over_capacity"),
        ("out_of_range", "out_of_range"),
        ("outlier", "outlier"),
        ("incomplete_cycle", "incomplete_cycle"),
        ("setting_crossing", "setting_crossing"),
        ("without_sample", "too_short"),
        ("partial_refill", "partial_refill_possible"),
        ("pending", "unconfirmed_pending"),
    ):
        if needle in text:
            return key
    return "other"


def _is_uuid4(value: Any) -> bool:
    if type(value) is not str:
        return False
    try:
        parsed = UUID(value)
    except ValueError:
        return False
    return parsed.version == 4 and str(parsed) == value


def default_cumulative_ledger() -> dict[str, Any]:
    return {
        "privacy_version": 1,
        "seen_tank_ts": [],
        "tanks_total": 0,
        "tanks_accepted": 0,
        "tanks_unconfirmed_learned": 0,
        "tanks_unconfirmed_assumed_full": 0,
        "tanks_pre_learning": 0,
        "tanks_rejected": 0,
        "total_area_m2": 0.0,
        "total_duration_min": 0.0,
        "total_cleaning_runs": 0,
        "wash_count_completed": 0,
        "wash_count_failed": 0,
        "tank_water_target_ml": 0.0,
        "predicted_water_ml": 0.0,
        "assumed_wash_water_ml": 0.0,
        "measured_water_ml": 0.0,
        "other_dock_water_ml": 0.0,
    }


def update_cumulative_ledger(
    ledger: dict[str, Any] | None,
    tank_state: dict[str, Any],
    *,
    consent_granted_ts: float | int | None = None,
) -> dict[str, Any]:
    """Fold newly seen calibration_history tanks into a monotonic per-robot ledger (L7/M4)."""
    # Older ledgers may include individual sessions and cannot be published.
    out = copy.deepcopy(ledger) if isinstance(ledger, dict) and ledger.get("privacy_version") == 1 else default_cumulative_ledger()
    seen = set(out.get("seen_tank_ts") or [])
    seen_list = list(out.get("seen_tank_ts") or [])
    hist = tank_state.get("calibration_history") if isinstance(tank_state.get("calibration_history"), list) else []
    eligible = [h for h in hist if isinstance(h, dict) and int(h.get("session_count") or 0) >= 2
                and (consent_granted_ts is None or (isinstance(h.get("ts"), (int, float))
                     and float(h["ts"]) >= float(consent_granted_ts)))]
    confirmed_n = sum(h.get("accepted") is True for h in eligible)
    unconf_n = 3 if any(h.get("unconfirmed_accepted") is True or h.get("reason") in {
        "unconfirmed_repeatability_learned", "unconfirmed_repeatability_confirmed_shift"
    } for h in eligible) else 0
    for h in reversed(hist):
        if not isinstance(h, dict):
            continue
        if int(h.get("session_count") or 0) < 2:
            continue
        ts_val = h.get("ts")
        if consent_granted_ts is not None and (not isinstance(ts_val, (int, float)) or float(ts_val) < float(consent_granted_ts)):
            continue
        dedup_key = ts_val if ts_val is not None else f"not_ts:{h.get('target_ml')}:{h.get('predicted_ml')}:{h.get('error_percent')}:{h.get('reason')}"
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        seen_list.append(dedup_key)
        status = _classify_tank_status(h, confirmed_n=confirmed_n, unconf_n=unconf_n)
        out["tanks_total"] = int(out.get("tanks_total") or 0) + 1
        key_map = {
            "accepted": "tanks_accepted",
            "unconfirmed_learned": "tanks_unconfirmed_learned",
            "unconfirmed_assumed_full": "tanks_unconfirmed_assumed_full",
            "pre_learning": "tanks_pre_learning",
            "rejected": "tanks_rejected",
        }
        sk = key_map[status]
        out[sk] = int(out.get(sk) or 0) + 1
        out["total_area_m2"] = round(float(out.get("total_area_m2") or 0.0) + float(h.get("area_m2") or 0.0), 2)
        out["total_duration_min"] = round(float(out.get("total_duration_min") or 0.0) + float(h.get("duration_min") or 0.0), 2)
        out["total_cleaning_runs"] = int(out.get("total_cleaning_runs") or 0) + int(h.get("session_count") or 0)
        out["wash_count_completed"] = int(out.get("wash_count_completed") or 0) + int(h.get("wash_count_completed") or 0)
        out["wash_count_failed"] = int(out.get("wash_count_failed") or 0) + int(h.get("wash_count_failed") or 0)
        out["tank_water_target_ml"] = round(float(out.get("tank_water_target_ml") or 0.0) + float(h.get("target_ml") or 0.0), 1)
        out["predicted_water_ml"] = round(float(out.get("predicted_water_ml") or 0.0) + float(h.get("predicted_ml") or 0.0), 1)
        out["assumed_wash_water_ml"] = round(float(out.get("assumed_wash_water_ml") or 0.0) + float(h.get("assumed_wash_ml") or 0.0), 1)
        out["measured_water_ml"] = round(float(out.get("measured_water_ml") or 0.0) + float(h.get("measured_water_ml") or 0.0), 1)
        out["other_dock_water_ml"] = round(float(out.get("other_dock_water_ml") or 0.0) + float(h.get("other_dock_water_ml") or 0.0), 1)
    out["seen_tank_ts"] = seen_list[-512:]
    return out


def _classify_tank_status(h: dict[str, Any], *, confirmed_n: int, unconf_n: int) -> str:
    if h.get("accepted") is True:
        return "accepted"
    reason = str(h.get("reason") or "")
    if h.get("unconfirmed_accepted") is True or reason in {"unconfirmed_repeatability_learned", "unconfirmed_repeatability_confirmed_shift"}:
        return "unconfirmed_learned"
    if reason == "calibration_sample_full_unconfirmed":
        return "unconfirmed_assumed_full"
    if reason == "unconfirmed_repeatability_pending":
        return "pre_learning"
    return "rejected"


def _cumulative_public_view(ledger: dict[str, Any]) -> dict[str, int]:
    return {
        "tanks_total": int(ledger.get("tanks_total") or 0),
        "tanks_accepted": int(ledger.get("tanks_accepted") or 0),
        "tanks_unconfirmed_learned": int(ledger.get("tanks_unconfirmed_learned") or 0),
        "tanks_unconfirmed_assumed_full": int(ledger.get("tanks_unconfirmed_assumed_full") or 0),
        "tanks_pre_learning": int(ledger.get("tanks_pre_learning") or 0),
        "tanks_rejected": int(ledger.get("tanks_rejected") or 0),
        "total_area_m2_rounded": _round_to_step(ledger.get("total_area_m2"), 10),
        "total_duration_min_rounded": _round_to_step(ledger.get("total_duration_min"), 10),
        "total_cleaning_runs": int(ledger.get("total_cleaning_runs") or 0),
        "wash_count_completed": int(ledger.get("wash_count_completed") or 0),
        "wash_count_failed": int(ledger.get("wash_count_failed") or 0),
        "tank_water_target_ml_rounded": _round_to_step(ledger.get("tank_water_target_ml"), 100),
        "predicted_water_ml_rounded": _round_to_step(ledger.get("predicted_water_ml"), 100),
        "assumed_wash_water_ml_rounded": _round_to_step(ledger.get("assumed_wash_water_ml"), 100),
        "measured_water_ml_rounded": _round_to_step(ledger.get("measured_water_ml"), 100),
        "other_dock_water_ml_rounded": _round_to_step(ledger.get("other_dock_water_ml"), 100),
    }


def default_internal_state() -> dict[str, Any]:
    return {
        "consent_granted": False,
        "consent_decision": None,  # None | "granted" | "declined" | "skipped_first"
        "consent_version": None,
        "consent_date": None,
        "full_panel_opens": 0,
        "server_stopped": False,
        "server_stopped_ts": 0.0,
        "state_generation": 0,
        "last_sent_payload": None,
        "last_sent_payloads": {},  # vacuum_entity -> last sent payload
        "last_sent_week": None,
        "robots": {},  # vacuum_entity -> {contributor_id, delete_secret, last_sent_ts, last_accepted_count, retry_after_ts, failure_count, rejected_400_version, rejected_400_accepted_count, ever_attempted, cumulative}
    }


def is_prompt_due(internal: dict[str, Any] | None) -> bool:
    """Ask at 1st and (if skipped) 10th opening, OR again when CONSENT_VERSION changes (M4)."""
    st = internal if isinstance(internal, dict) else {}
    decision = st.get("consent_decision")
    if st.get("consent_granted") is True or decision == "granted":
        return st.get("consent_version") != CONSENT_VERSION
    if decision == "declined":
        return False
    opens = int(st.get("full_panel_opens") or 0)
    if opens == 1 and decision is None:
        return True
    if opens == 10 and decision in {None, "skipped_first"}:
        return True
    return False


def public_status(internal: dict[str, Any] | None) -> dict[str, Any]:
    """Safe projection for UI/get_state/diagnostics (NEVER leaks IDs or secrets)."""
    st = internal if isinstance(internal, dict) else {}
    last_sent = copy.deepcopy(st.get("last_sent_payload"))
    if isinstance(last_sent, dict):
        last_sent.pop("contributor_id", None)
    all_sent: list[dict[str, Any]] = []
    sent_map = st.get("last_sent_payloads")
    if isinstance(sent_map, dict) and sent_map:
        for vac in sorted(sent_map):
            item = sent_map[vac]
            if isinstance(item, dict):
                clean = copy.deepcopy(item)
                clean.pop("contributor_id", None)
                all_sent.append(clean)
    elif isinstance(last_sent, dict):
        all_sent.append(copy.deepcopy(last_sent))
    return {
        "consent_granted": st.get("consent_granted") is True and st.get("consent_version") == CONSENT_VERSION,
        "consent_decision": st.get("consent_decision"),
        "consent_version": st.get("consent_version"),
        "consent_date": st.get("consent_date"),
        "current_consent_version": CONSENT_VERSION,
        "full_panel_opens": int(st.get("full_panel_opens") or 0),
        "prompt_due": is_prompt_due(st),
        "server_stopped": st.get("server_stopped") is True,
        "last_sent_week": st.get("last_sent_week"),
        "last_sent_payload": last_sent,
        "last_sent_payloads": all_sent,
        "has_submitted_data": bool(
            all_sent
            or st.get("retired_credentials")
            or any(
                (r or {}).get("last_sent_ts") or (r or {}).get("ever_attempted")
                for r in (st.get("robots") or {}).values()
            )
        ),
        "licence": LICENCE,
        "privacy_policy_url": PRIVACY_POLICY_URL,
        "endpoint_url": DEFAULT_ENDPOINT_URL,
    }


def has_contribution_evidence(internal: dict[str, Any], vacuum_entity: str, *, include_blocked: bool = True) -> bool:
    """Detect persisted attempts, including pre-marker versions of the client."""
    rec = (internal.get("robots") or {}).get(vacuum_entity) or {}
    if include_blocked and rec.get("contribution_blocked"):
        return True
    if any(rec.get(k) for k in ("contribution_attempted", "ever_attempted", "last_sent_ts", "last_accepted_count", "last_sent_payload")):
        return True
    if (internal.get("last_sent_payloads") or {}).get(vacuum_entity):
        return True
    legacy = internal.get("last_sent_payload")
    if isinstance(legacy, dict) and legacy:
        cid = legacy.get("contributor_id")
        # Unattributed legacy payloads cannot safely be assigned to one robot.
        return not cid or cid == rec.get("contributor_id")
    return False


def ensure_robot_credentials(internal: dict[str, Any], vacuum_entity: str) -> dict[str, Any]:
    """Return or create per-robot random UUIDv4 contributor_id and local delete_secret."""
    robots = internal.setdefault("robots", {})
    rec = robots.get(vacuum_entity)
    if not isinstance(rec, dict) or not _is_uuid4(rec.get("contributor_id")) or not isinstance(rec.get("delete_secret"), str):
        rotate_robot_credentials(internal, vacuum_entity)
        rec = robots[vacuum_entity]
    return rec


def rotate_robot_credentials(internal: dict[str, Any], vacuum_entity: str | None = None) -> None:
    """Rotate identity; an entry that may have contributed cannot submit again."""
    robots = internal.setdefault("robots", {})
    targets = [vacuum_entity] if vacuum_entity is not None else list(robots.keys())
    for key in targets:
        blocked = has_contribution_evidence(internal, key)
        robots[key] = {
            "contributor_id": str(uuid4()),
            "delete_secret": secrets.token_urlsafe(32),
            "last_sent_ts": 0,
            "last_accepted_count": 0,
            "contribution_blocked": blocked,
        }


def _empty_settings() -> dict[str, str | None]:
    return {k: None for k in sorted(SETTING_KEYS)}


def _normalize_settings_combo(raw: Any, *, unmapped: set[str] | None = None) -> dict[str, str | None]:
    if not isinstance(raw, dict):
        return _empty_settings()
    return {k: _clean_setting(k, raw.get(k), unmapped=unmapped) for k in sorted(SETTING_KEYS)}


def _base_rate_for_settings(device: dict[str, Any], settings: dict[str, str | None]) -> float | None:
    """Compute the uncalibrated base ml/m2 rate for a specific settings combo."""
    raw_usage = device.get("usage_ml_per_m2") if isinstance(device.get("usage_ml_per_m2"), dict) else {}
    rate_signal = str(device.get("rate_signal") or "mop_mode")
    if rate_signal == "mop_mode" and settings.get("route") and settings.get("water_level"):
        exact = (device.get("community_setting_rates") or {}).get(
            f"{settings['route']}:{settings['water_level']}")
        if (value := _clean_positive(exact, max_val=200.0)) is not None:
            return value
    if rate_signal == "mop_intensity":
        key = settings.get("water_level")
    elif rate_signal == "cleaning_mode":
        key = settings.get("cleaning_mode")
    else:
        key = settings.get("route")
    base = None
    if key is not None:
        base = _clean_positive(raw_usage.get(key), max_val=200.0)
    if base is None:
        base = _clean_positive(raw_usage.get("standard") or raw_usage.get("default"), max_val=200.0)
    if base is None:
        return None
    int_map = device.get("intensity_factor")
    level = settings.get("water_level")
    if rate_signal != "mop_intensity" and isinstance(int_map, dict) and level is not None:
        factor = _clean_positive(int_map.get(level), max_val=4.0, digits=3)
        if factor is not None:
            return round(base * factor, 2)
    return round(base, 2)


def _history_record_combo(record: dict[str, Any], *, unmapped: set[str] | None = None) -> tuple[dict[str, str | None], bool] | None:
    """Extract normalized settings combo + mixed flag from one calibration_history record."""
    if record.get("mixed_settings") is True:
        return _empty_settings(), True
    raw_combo = record.get("settings_combo")
    if isinstance(raw_combo, dict):
        cleaned = _normalize_settings_combo(raw_combo, unmapped=unmapped)
        return cleaned, False
    return None


def _median_num(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    mid = n // 2
    return (s[mid - 1] + s[mid]) / 2.0 if n % 2 == 0 else s[mid]


def _percentile_num(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac


def _robust_spread_percent(signed_errors: list[float]) -> float | None:
    """Robust dispersion across tanks (P90 - P10), never a median error."""
    if len(signed_errors) < 3:
        return None
    s = sorted(signed_errors)
    p10 = _percentile_num(s, 0.10)
    p90 = _percentile_num(s, 0.90)
    return _clean_percent(max(0.0, p90 - p10), max_val=200.0)


def resolve_dock_variant(device: dict[str, Any] | None, resolved: dict[str, Any] | None = None) -> str:
    """Single canonical dock variant shared by payload build and approved-rate lookup (K4)."""
    dev = device if isinstance(device, dict) else {}
    res = resolved if isinstance(resolved, dict) else {}
    explicit = str(dev.get("dock_variant") or res.get("dock_variant") or "").strip().lower()
    if explicit in ALLOWED_DOCK_VARIANTS and explicit != "unknown":
        return explicit
    if dev.get("plumbed_supply") or res.get("plumbed_supply"):
        return "plumbed"
    reservoir = str(res.get("tracked_reservoir") or dev.get("tracked_reservoir") or "").strip().lower()
    if reservoir == "dock_clean":
        return "tank"
    if reservoir == "robot_clean":
        return "no_dock"
    return "unknown"


def _resolve_dock_features(device: dict[str, Any]) -> dict[str, bool | None]:
    dock_variant = resolve_dock_variant(device)
    plumbed: bool | None = True if dock_variant == "plumbed" else (False if dock_variant in {"tank", "no_dock"} else None)
    hot_wash: bool | None = None
    if device.get("context_hot_washing_entity") or device.get("wash_temperature_entity") or device.get("context_mop_temperature_entity"):
        hot_wash = True
    detergent_auto: bool | None = None
    if (
        device.get("context_auto_add_detergent_entity")
        or device.get("context_mop_washing_with_detergent_entity")
        or device.get("context_mopping_with_detergent_entity")
        or (isinstance(device.get("reservoirs_ml"), dict) and device["reservoirs_ml"].get("detergent"))
    ):
        detergent_auto = True
    return {"plumbed": plumbed, "hot_wash": hot_wash, "detergent_auto": detergent_auto}


def _resolve_capacity_source(device: dict[str, Any]) -> str:
    src = str(device.get("capacity_source") or "").strip().lower()
    if src in ALLOWED_CAPACITY_SOURCES:
        return src
    if device.get("water_volume_sensor"):
        return "sensor"
    if device.get("_capacity_authored"):
        return "user"
    if device.get("tracked_capacity_ml") is not None:
        return "catalog"
    return "unknown"


def community_group_key(entry: dict[str, Any]) -> str:
    """Canonical group key shared across aggregator, approval CLI, and runtime lookup (K4)."""
    level = str(entry.get("level") or "")
    if level == "robot_dock_settings":
        settings = entry.get("settings") or {}
        norm = {k: settings.get(k) for k in sorted(SETTING_KEYS)}
        s_key = json.dumps(norm, sort_keys=True, separators=(",", ":"))
        return f"robot_dock_settings:{entry.get('model_id')}:{entry.get('dock_variant')}:{s_key}"
    if level == "robot_dock_mixed":
        return f"robot_dock_mixed:{entry.get('model_id')}:{entry.get('dock_variant')}"
    if level == "robot_dock":
        return f"robot_dock:{entry.get('model_id')}:{entry.get('dock_variant')}"
    return f"family_mop:{entry.get('family')}:{entry.get('mop_system')}"


def _resolve_measurement_source(record: dict[str, Any], *, tank_status: str, has_measured_basis: bool) -> str:
    src = str(record.get("measurement_source") or "").strip().lower()
    if src in {"real_sensor", "measured_volume"}:
        return src
    if has_measured_basis or float(record.get("measured_water_ml") or 0.0) > 0:
        return "measured_volume"
    if tank_status in {"unconfirmed_learned", "unconfirmed_assumed_full"}:
        return "unconfirmed_repeatability"
    if tank_status in {"pre_learning", "rejected"}:
        return "unlearned"
    if src in ALLOWED_MEASUREMENT_SOURCES:
        return src
    return "nominal_capacity"


def build_community_payload(
    device: dict[str, Any],
    tank_state: dict[str, Any],
    *,
    contributor_id: str,
    app_version: str,
    cumulative_ledger: dict[str, Any] | None = None,
    consent_granted_ts: float | int | None = None,
) -> dict[str, Any]:
    """Build an allowlisted aggregated summary packet for one robot (J2/L1-L8).

    Contains NO names, entity IDs, HA IDs, rooms, maps, hours, daily dates,
    IP/MAC, serial numbers, or free text.
    """
    if not _is_uuid4(contributor_id):
        raise ValueError("contributor_id must be a UUIDv4")
    unmapped_fields: set[str] = set()
    profile_key = device.get("profile_key")
    model_id = _clean_model_id(device.get("model_id"), profile_key=profile_key)
    family = _clean_family(device.get("manufacturer"), model_id=model_id)
    adapter = str(device.get("integration_adapter") or device.get("platform") or "other").strip().lower()
    if adapter not in ALLOWED_INTEGRATIONS:
        adapter = "other"
    dock_variant = resolve_dock_variant(device)
    dock_features = _resolve_dock_features(device)
    mop_system = str(device.get("mop_system") or "unknown").lower()
    if mop_system not in ALLOWED_MOP_SYSTEMS:
        mop_system = "unknown"
    reservoir = str(device.get("tracked_reservoir") or "dock_clean").lower()
    if reservoir not in ALLOWED_RESERVOIRS:
        reservoir = "dock_clean"
    cap_raw = device.get("tracked_capacity_ml")
    cap_ml = _round_to_step(cap_raw, 10) if cap_raw is not None else None
    if cap_ml is not None and not (50 <= cap_ml <= 20000):
        cap_ml = None

    has_measured = (
        bool(device.get("water_volume_sensor"))
        or (isinstance(tank_state.get("calibration_basis"), str) and tank_state.get("calibration_basis") == "measured_volume")
    )
    capacity_basis = "measured" if has_measured else "nominal_capacity"
    capacity_source = _resolve_capacity_source(device)
    if cap_ml is not None and capacity_source == "user":
        cap_ml = _round_to_step(cap_raw, 100)
        if not (50 <= cap_ml <= 20000):
            cap_ml = None
    fw_ver = _clean_firmware_version(device.get("observed_firmware") or device.get("firmware"))

    raw_time = device.get("usage_ml_per_active_minute") or {}
    base_min_rate = _clean_positive(raw_time.get("standard") or raw_time.get("default"), max_val=200.0)
    wash_ml = _clean_positive(device.get("wash_volume_ml"), max_val=2000.0)

    confirmed_n = max(0, int(tank_state.get("calibration_samples") or 0))
    unconf = tank_state.get("unconfirmed_calibration") if isinstance(tank_state.get("unconfirmed_calibration"), dict) else {}
    unconf_n = max(0, int(unconf.get("samples") or 0))
    if confirmed_n > 0:
        robot_factor = _clean_positive(tank_state.get("calibration_factor"), max_val=4.0, digits=3) or 1.0
        total_tank_count = confirmed_n
    elif unconf_n >= 3 and isinstance(unconf.get("factor"), (int, float)):
        robot_factor = _clean_positive(unconf.get("factor"), max_val=4.0, digits=3) or 1.0
        total_tank_count = unconf_n
    else:
        robot_factor = 1.0
        total_tank_count = 0

    raw_hist = tank_state.get("calibration_history") if isinstance(tank_state.get("calibration_history"), list) else []
    raw_refills = tank_state.get("refill_history") if isinstance(tank_state.get("refill_history"), list) else []
    if consent_granted_ts is not None:
        cutoff = float(consent_granted_ts)
        hist = [h for h in raw_hist if isinstance(h, dict) and isinstance(h.get("ts"), (int, float)) and float(h["ts"]) >= cutoff]
        refills = [r for r in raw_refills if isinstance(r, dict) and isinstance(r.get("ts"), (int, float)) and float(r["ts"]) >= cutoff]
    else:
        hist = raw_hist
        refills = raw_refills
    # Never release the contribution of a single run, including through
    # cumulative totals, fallback factors, or differences between uploads.
    hist = [h for h in hist if isinstance(h, dict) and int(h.get("session_count") or 0) >= 2]
    confirmed_n = sum(h.get("accepted") is True for h in hist)
    unconf_n = 3 if any(h.get("unconfirmed_accepted") is True or h.get("reason") in {
        "unconfirmed_repeatability_learned", "unconfirmed_repeatability_confirmed_shift"
    } for h in hist) else 0
    robot_factor = 1.0
    total_tank_count = len(hist)
    uncertain_count = sum(1 for h in hist if isinstance(h, dict) and h.get("unconfirmed_repeatability"))
    uncertain_share = round(uncertain_count / len(hist), 2) if hist else 0.0

    # Refill and current-anchor events are not associated with a multi-run
    # tank, so they cannot be included safely.
    full_sources: dict[str, int] = {}
    empty_sources: dict[str, int] = {}
    rejection_counts: dict[str, int] = {}
    for h in hist:
        if not isinstance(h, dict) or h.get("accepted") or not h.get("reason"):
            continue
        t_st = _classify_tank_status(h, confirmed_n=confirmed_n, unconf_n=unconf_n)
        if t_st != "rejected":
            continue
        rk = _clean_rejection(h.get("reason"))
        rejection_counts[rk] = rejection_counts.get(rk, 0) + 1
    rejection_counts = dict(sorted(rejection_counts.items()))

    # Fold history into cumulative ledger without mutating caller's dict.
    merged_ledger = update_cumulative_ledger(cumulative_ledger, tank_state, consent_granted_ts=consent_granted_ts)

    sess_area = float(merged_ledger.get("total_area_m2") or 0)
    sess_pred = float(merged_ledger.get("predicted_water_ml") or 0)

    # L7: build bounded recent_tanks window (including pre_learning & rejected marked explicitly).
    recent_tanks: list[dict[str, Any]] = []
    tank_compositions: list[dict[str, Any]] = []
    for h in hist[:MAX_RECENT_TANKS]:
        if not isinstance(h, dict):
            continue
        t_status = _classify_tank_status(h, confirmed_n=confirmed_n, unconf_n=unconf_n)
        t_src = _resolve_measurement_source(h, tank_status=t_status, has_measured_basis=has_measured)
        t_mode = h.get("run_mode") if h.get("run_mode") in ALLOWED_RUN_MODES else "simultaneous"
        rej_reason = _clean_rejection(h.get("reason")) if t_status == "rejected" else None
        sess_cnt = int(h.get("session_count") or 0)
        # M4: never emit single-run tanks individually in recent_tanks or tank_compositions;
        # keep them strictly in bucket/cumulative totals.
        if sess_cnt >= 2:
            recent_tanks.append({
                "tank_status": t_status,
                "rejection_reason": rej_reason,
                "mixed_settings": bool(h.get("mixed_settings")),
                "measurement_source": t_src,
                "run_mode": t_mode,
                "tank_water_target_ml_rounded": _round_to_step(h.get("target_ml"), 100),
                "predicted_water_ml_rounded": _round_to_step(h.get("predicted_ml"), 100),
                "measured_water_ml_rounded": _round_to_step(h.get("measured_water_ml"), 100),
                "area_m2_rounded": _round_to_step(h.get("area_m2"), 10),
                "duration_min_rounded": _round_to_step(h.get("duration_min"), 10),
                "wash_count_completed": max(0, int(h.get("wash_count_completed") or 0)),
                "wash_count_failed": max(0, int(h.get("wash_count_failed") or 0)),
            })
        # L2/L8/M4/M10: emit mixed-tank composition ONLY for multi-run tanks (session_count >= 2).
        # If a tank has >12 distinct combos, keep top 11 by water/area and merge the rest into merged_other=True.
        raw_comp = h.get("tank_composition")
        if (
            isinstance(raw_comp, list)
            and len(raw_comp) >= 2
            and sess_cnt >= 2
            and len(tank_compositions) < MAX_TANK_COMPOSITIONS
            and all(isinstance(c, dict) and int(c.get("session_count") or 0) >= 2 for c in raw_comp)
        ):
            valid_raw = [c for c in raw_comp if isinstance(c, dict)]
            if len(valid_raw) > 12:
                ranked = sorted(
                    valid_raw,
                    key=lambda c: float(c.get("assumed_floor_ml") or 0.0) + float(c.get("assumed_wash_ml") or 0.0) + float(c.get("area_m2") or 0.0),
                    reverse=True,
                )
                top_part = ranked[:11]
                tail_part = ranked[11:]
                merged_entry = {
                    "settings": _empty_settings(),
                    "area_m2": sum(float(c.get("area_m2") or 0.0) for c in tail_part),
                    "duration_min": sum(float(c.get("duration_min") or 0.0) for c in tail_part),
                    "wash_count_completed": sum(int(c.get("wash_count_completed") or 0) for c in tail_part),
                    "wash_count_failed": sum(int(c.get("wash_count_failed") or 0) for c in tail_part),
                    "session_count": sum(int(c.get("session_count") or 0) for c in tail_part),
                    "assumed_floor_ml": sum(float(c.get("assumed_floor_ml") or 0.0) for c in tail_part),
                    "assumed_wash_ml": sum(float(c.get("assumed_wash_ml") or 0.0) for c in tail_part),
                    "merged_other": True,
                }
                valid_raw = [*top_part, merged_entry]
            comps = []
            for comp in valid_raw:
                comps.append({
                    "settings": _empty_settings() if comp.get("merged_other") else _normalize_settings_combo(comp.get("settings"), unmapped=unmapped_fields),
                    "area_m2_rounded": _round_to_step(comp.get("area_m2"), 10),
                    "duration_min_rounded": _round_to_step(comp.get("duration_min"), 10),
                    "wash_count_completed": max(0, int(comp.get("wash_count_completed") or 0)),
                    "wash_count_failed": max(0, int(comp.get("wash_count_failed") or 0)),
                    "session_count": max(0, int(comp.get("session_count") or 0)),
                    "assumed_floor_ml_rounded": _round_to_step(comp.get("assumed_floor_ml"), 100),
                    "assumed_wash_ml_rounded": _round_to_step(comp.get("assumed_wash_ml"), 100),
                    "merged_other": bool(comp.get("merged_other")),
                })
            if len(comps) >= 2:
                tank_compositions.append({
                    "tank_water_target_ml_rounded": _round_to_step(h.get("target_ml"), 100),
                    "predicted_water_ml_rounded": _round_to_step(h.get("predicted_ml"), 100),
                    "measured_water_ml_rounded": _round_to_step(h.get("measured_water_ml"), 100),
                    "other_dock_water_ml_rounded": _round_to_step(h.get("other_dock_water_ml"), 100),
                    "tank_status": t_status,
                    "measurement_source": t_src,
                    "run_mode": t_mode,
                    "session_count": sess_cnt,
                    "components": comps,
                })

    # Group learned/accepted calibration records by their own settings combo (J2/L1-L4).
    learned_hist = [
        h for h in hist
        if isinstance(h, dict) and (
            h.get("accepted") is True
            or (
                str(h.get("reason") or "") == "calibration_sample_full_unconfirmed"
                and isinstance(h.get("error_percent"), (int, float))
                and not isinstance(h.get("error_percent"), bool)
                and abs(float(h["error_percent"])) <= 15.0
            )
            or (
                confirmed_n == 0
                and unconf_n >= 3
                and (
                    h.get("unconfirmed_accepted") is True
                    or h.get("reason") in {"unconfirmed_repeatability_learned", "unconfirmed_repeatability_confirmed_shift"}
                )
            )
        )
    ]
    grouped: dict[tuple[bool, tuple[tuple[str, str | None], ...]], dict[str, Any]] = {}
    for h in learned_hist:
        extracted = _history_record_combo(h, unmapped=unmapped_fields)
        if extracted is None:
            combo, is_mixed = _empty_settings(), True
        else:
            combo, is_mixed = extracted
        gkey = (is_mixed, tuple(sorted(combo.items())))
        grp = grouped.setdefault(gkey, {
            "settings": combo,
            "mixed": is_mixed,
            "records": [],
            "signed_errors": [],
            "abs_errors": [],
            "obs_factors": [],
            "base_rates": [],
            "area_m2": 0.0,
            "duration_min": 0.0,
            "cleaning_runs": 0,
            "target_ml": 0.0,
            "predicted_ml": 0.0,
            "wash_completed": 0,
            "wash_failed": 0,
            "assumed_wash_ml": 0.0,
            "measured_ml": 0.0,
            "other_dock_ml": 0.0,
            "uncertain": 0,
            "sources": set(),
            "modes": set(),
        })
        grp["records"].append(h)
        t_status = _classify_tank_status(h, confirmed_n=confirmed_n, unconf_n=unconf_n)
        grp["sources"].add(_resolve_measurement_source(h, tank_status=t_status, has_measured_basis=has_measured))
        grp["modes"].add(h.get("run_mode") if h.get("run_mode") in ALLOWED_RUN_MODES else "simultaneous")
        err = h.get("error_percent")
        if isinstance(err, (int, float)) and not isinstance(err, bool) and math.isfinite(float(err)):
            grp["signed_errors"].append(float(err))
            grp["abs_errors"].append(abs(float(err)))
        pred = h.get("predicted_ml")
        tgt = h.get("target_ml")
        fb = h.get("factor_before")
        if (isinstance(pred, (int, float)) and isinstance(tgt, (int, float)) and isinstance(fb, (int, float))
                and pred > 0 and tgt > 0 and fb > 0):
            f_obs = _clean_positive(float(fb) * float(tgt) / float(pred), max_val=4.0, digits=3)
            if f_obs is not None:
                grp["obs_factors"].append(f_obs)
        br = _clean_positive(h.get("base_rate_ml_per_m2"), max_val=200.0)
        if br is not None:
            grp["base_rates"].append(br)
        for src_k, dst_k in (
            ("area_m2", "area_m2"), ("duration_min", "duration_min"),
            ("target_ml", "target_ml"), ("predicted_ml", "predicted_ml"),
            ("assumed_wash_ml", "assumed_wash_ml"), ("measured_water_ml", "measured_ml"),
            ("other_dock_water_ml", "other_dock_ml"),
        ):
            val = h.get(src_k)
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)):
                grp[dst_k] += float(val)
        grp["cleaning_runs"] += max(0, int(h.get("session_count") or 0))
        grp["wash_completed"] += max(0, int(h.get("wash_count_completed") or 0))
        grp["wash_failed"] += max(0, int(h.get("wash_count_failed") or 0))
        if h.get("unconfirmed_repeatability"):
            grp["uncertain"] += 1

    buckets: list[dict[str, Any]] = []
    if not grouped:
        base_rate = _base_rate_for_settings(device, _empty_settings())
        all_signed = [float(h["error_percent"]) for h in hist if isinstance(h, dict) and isinstance(h.get("error_percent"), (int, float)) and math.isfinite(float(h["error_percent"]))]
        all_abs = [abs(x) for x in all_signed]
        fallback_src = "real_sensor" if has_measured else ("unconfirmed_repeatability" if unconf_n >= 3 else ("nominal_capacity" if confirmed_n > 0 else "unlearned"))
        buckets.append({
            "settings": _empty_settings(),
            "mixed_settings": True,
            "usage_ml_per_m2": round(base_rate * robot_factor, 2) if base_rate is not None else None,
            "usage_ml_per_min": round(base_min_rate * robot_factor, 2) if base_min_rate is not None else None,
            "assumed_wash_ml_per_wash": wash_ml,
            "base_rate_ml_per_m2": base_rate,
            "learned_factor": robot_factor,
            "tank_count": total_tank_count,
            "spread_percent": _robust_spread_percent(all_signed),
            "post_learn_error_percent": _clean_percent(_median_num(all_abs[:4]), max_val=200.0) if len(all_abs) >= 3 else None,
            "total_area_m2_rounded": _round_to_step(sess_area, 10),
            "total_duration_min_rounded": _round_to_step(merged_ledger.get("total_duration_min"), 10),
            "cleaning_run_count": int(merged_ledger.get("total_cleaning_runs") or 0),
            "tank_water_target_ml_rounded": _round_to_step(merged_ledger.get("tank_water_target_ml"), 100),
            "predicted_water_ml_rounded": _round_to_step(sess_pred or merged_ledger.get("predicted_water_ml"), 100),
            "wash_count_completed": int(merged_ledger.get("wash_count_completed") or 0),
            "wash_count_failed": int(merged_ledger.get("wash_count_failed") or 0),
            "assumed_wash_water_ml_rounded": _round_to_step(merged_ledger.get("assumed_wash_water_ml"), 100),
            "measured_water_ml_rounded": _round_to_step(merged_ledger.get("measured_water_ml"), 100),
            "other_dock_water_ml_rounded": _round_to_step(merged_ledger.get("other_dock_water_ml"), 100),
            "measurement_source": fallback_src,
            "run_mode": "simultaneous",
            "full_sources": full_sources,
            "empty_sources": empty_sources,
            "uncertain_cycle_share": uncertain_share,
        })
    else:
        single_bucket = len(grouped) == 1
        for (_, _), grp in sorted(grouped.items(), key=lambda kv: (kv[0][0], kv[0][1])):
            if len(buckets) >= 20:
                break
            b_settings = grp["settings"]
            b_base = round(_median_num(grp["base_rates"]), 2) if grp["base_rates"] else _base_rate_for_settings(device, b_settings)
            b_factor = round(_median_num(grp["obs_factors"]), 3) if grp["obs_factors"] else robot_factor
            b_factor = _clean_positive(b_factor, max_val=4.0, digits=3) or 1.0
            b_area = grp["area_m2"] if grp["area_m2"] > 0 else (sess_area if single_bucket else 0.0)
            b_n = len(grp["records"])
            b_src = (
                "real_sensor" if "real_sensor" in grp["sources"]
                else "measured_volume" if "measured_volume" in grp["sources"]
                else "nominal_capacity" if "nominal_capacity" in grp["sources"]
                else "unconfirmed_repeatability" if "unconfirmed_repeatability" in grp["sources"]
                else "unlearned"
            )
            b_mode = next(iter(grp["modes"])) if len(grp["modes"]) == 1 else "mixed"
            buckets.append({
                "settings": b_settings,
                "mixed_settings": bool(grp["mixed"]),
                "usage_ml_per_m2": round(b_base * b_factor, 2) if b_base is not None else None,
                "usage_ml_per_min": round(base_min_rate * b_factor, 2) if base_min_rate is not None else None,
                "assumed_wash_ml_per_wash": wash_ml,
                "base_rate_ml_per_m2": b_base,
                "learned_factor": b_factor,
                "tank_count": b_n,
                "spread_percent": _robust_spread_percent(grp["signed_errors"]),
                "post_learn_error_percent": _clean_percent(_median_num(grp["abs_errors"][:4]), max_val=200.0) if len(grp["abs_errors"]) >= 3 else None,
                "total_area_m2_rounded": _round_to_step(b_area, 10),
                "total_duration_min_rounded": _round_to_step(grp["duration_min"], 10),
                "cleaning_run_count": int(grp["cleaning_runs"]),
                "tank_water_target_ml_rounded": _round_to_step(grp["target_ml"], 100),
                "predicted_water_ml_rounded": _round_to_step(grp["predicted_ml"] or (sess_pred if single_bucket else 0.0), 100),
                "wash_count_completed": int(grp["wash_completed"]),
                "wash_count_failed": int(grp["wash_failed"]),
                "assumed_wash_water_ml_rounded": _round_to_step(grp["assumed_wash_ml"], 100),
                "measured_water_ml_rounded": _round_to_step(grp["measured_ml"], 100),
                "other_dock_water_ml_rounded": _round_to_step(grp["other_dock_ml"], 100),
                "measurement_source": b_src,
                "run_mode": b_mode,
                "full_sources": full_sources if single_bucket else {},
                "empty_sources": empty_sources if single_bucket else {},
                "uncertain_cycle_share": round(grp["uncertain"] / b_n, 2) if b_n else 0.0,
            })

    # M10: transparently trim oldest compositions / recent_tanks (history is newest-first)
    # until the compact JSON fits inside MAX_PAYLOAD_BYTES; never silently reject/drop.
    trimmed_comps = 0
    trimmed_recent = 0
    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "licence": LICENCE,
        "consent_version": CONSENT_VERSION,
        "contributor_id": contributor_id,
        "robot": {
            "model_id": model_id,
            "family": family,
            "dock_variant": dock_variant,
            "dock_features": dock_features,
            "integration_id": adapter,
            "integration_version": _clean_version(device.get("integration_version")),
            "firmware_version": fw_ver,
            "app_version": _clean_version(app_version),
            "mop_system": mop_system,
            "tracked_reservoir": reservoir,
            "capacity_ml": cap_ml,
            "capacity_basis": capacity_basis,
            "capacity_source": capacity_source,
        },
        "buckets": buckets,
        "tank_compositions": tank_compositions,
        "recent_tanks": recent_tanks,
        "cumulative": _cumulative_public_view(merged_ledger),
        "quality": {
            "uncertain_cycle_share": uncertain_share,
            "rejection_reasons": rejection_counts,
            "unmapped_setting_fields": sorted(unmapped_fields),
            "trimmed_compositions_count": trimmed_comps,
            "trimmed_recent_tanks_count": trimmed_recent,
        },
    }
    while len(json.dumps(payload, separators=(",", ":")).encode("utf-8")) > MAX_PAYLOAD_BYTES:
        if payload["tank_compositions"]:
            payload["tank_compositions"].pop()  # drop oldest first (newest-first order)
            trimmed_comps += 1
            payload["quality"]["trimmed_compositions_count"] = trimmed_comps
        elif payload["recent_tanks"]:
            payload["recent_tanks"].pop()
            trimmed_recent += 1
            payload["quality"]["trimmed_recent_tanks_count"] = trimmed_recent
        else:
            break

    # M4: order remaining tank_compositions and recent_tanks deterministically by content, never time.
    payload["tank_compositions"].sort(key=lambda x: json.dumps(x, sort_keys=True, separators=(",", ":")))
    payload["recent_tanks"].sort(key=lambda x: json.dumps(x, sort_keys=True, separators=(",", ":")))
    return payload


def _valid_rounded_int(val: Any, step: int) -> bool:
    return type(val) is int and val >= 0 and val % step == 0


def validate_community_payload(payload: Any) -> tuple[bool, str | None]:
    """Strict allowlist validator mirroring the Cloudflare Worker schema (L1-L8)."""
    if not isinstance(payload, dict) or set(payload) != TOP_KEYS:
        return False, "invalid_top_keys"
    if len(json.dumps(payload, separators=(",", ":")).encode("utf-8")) > MAX_PAYLOAD_BYTES:
        return False, "payload_too_large"
    if type(payload["schema_version"]) is not int or payload["schema_version"] != SCHEMA_VERSION:
        return False, "invalid_schema_version"
    if payload["licence"] != LICENCE:
        return False, "invalid_licence"
    if payload["consent_version"] != CONSENT_VERSION:
        return False, "invalid_consent_version"
    if not _is_uuid4(payload["contributor_id"]):
        return False, "invalid_contributor_id"

    robot = payload["robot"]
    if not isinstance(robot, dict) or set(robot) != ROBOT_KEYS:
        return False, "invalid_robot_keys"
    if not _is_allowed_model_id(robot["model_id"]):
        return False, "invalid_model_id"
    if robot["family"] not in ALLOWED_FAMILIES:
        return False, "invalid_family"
    if robot["dock_variant"] not in ALLOWED_DOCK_VARIANTS:
        return False, "invalid_dock_variant"
    df = robot["dock_features"]
    if not isinstance(df, dict) or set(df) != DOCK_FEATURE_KEYS or any(v is not None and type(v) is not bool for v in df.values()):
        return False, "invalid_dock_features"
    if robot["integration_id"] not in ALLOWED_INTEGRATIONS:
        return False, "invalid_integration_id"
    if robot["integration_version"] is not None and _clean_version(robot["integration_version"]) != robot["integration_version"]:
        return False, "invalid_integration_version"
    if robot["firmware_version"] is not None and _clean_firmware_version(robot["firmware_version"]) != robot["firmware_version"]:
        return False, "invalid_firmware_version"
    if robot["app_version"] is not None and _clean_version(robot["app_version"]) != robot["app_version"]:
        return False, "invalid_app_version"
    if robot["mop_system"] not in ALLOWED_MOP_SYSTEMS:
        return False, "invalid_mop_system"
    if robot["tracked_reservoir"] not in ALLOWED_RESERVOIRS:
        return False, "invalid_tracked_reservoir"
    if robot["capacity_ml"] is not None:
        if type(robot["capacity_ml"]) is not int or not (50 <= robot["capacity_ml"] <= 20000):
            return False, "invalid_capacity_ml"
        if robot["capacity_source"] == "user" and robot["capacity_ml"] % 100 != 0:
            return False, "invalid_capacity_ml_rounding"
    if robot["capacity_basis"] not in ALLOWED_CAPACITY_BASIS:
        return False, "invalid_capacity_basis"
    if robot["capacity_source"] not in ALLOWED_CAPACITY_SOURCES:
        return False, "invalid_capacity_source"

    buckets = payload["buckets"]
    if not isinstance(buckets, list) or not (1 <= len(buckets) <= 20):
        return False, "invalid_buckets"
    for b in buckets:
        if not isinstance(b, dict) or set(b) != BUCKET_KEYS:
            return False, "invalid_bucket_keys"
        if type(b["mixed_settings"]) is not bool:
            return False, "invalid_mixed_settings"
        settings = b["settings"]
        if not isinstance(settings, dict) or set(settings) != SETTING_KEYS:
            return False, "invalid_settings_keys"
        for k, v in settings.items():
            if not _is_valid_setting(k, v):
                return False, f"invalid_setting_{k}"
        for field, max_v in (
            ("usage_ml_per_m2", 200), ("usage_ml_per_min", 200),
            ("assumed_wash_ml_per_wash", 2000), ("base_rate_ml_per_m2", 200), ("learned_factor", 4),
        ):
            val = b[field]
            if val is not None and (isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or not (0 < val <= max_v)):
                return False, f"invalid_{field}"
        for int_field in ("tank_count", "cleaning_run_count", "wash_count_completed", "wash_count_failed"):
            if type(b[int_field]) is not int or not (0 <= b[int_field] <= 100000):
                return False, f"invalid_{int_field}"
        for pct_field in ("spread_percent", "post_learn_error_percent"):
            val = b[pct_field]
            if val is not None and (isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or not (0 <= val <= 200)):
                return False, f"invalid_{pct_field}"
        for rf, step in (
            ("total_area_m2_rounded", 10), ("total_duration_min_rounded", 10),
            ("tank_water_target_ml_rounded", 100), ("predicted_water_ml_rounded", 100),
            ("assumed_wash_water_ml_rounded", 100), ("measured_water_ml_rounded", 100),
            ("other_dock_water_ml_rounded", 100),
        ):
            if not _valid_rounded_int(b[rf], step):
                return False, f"invalid_{rf}"
        if b["measurement_source"] not in ALLOWED_MEASUREMENT_SOURCES:
            return False, "invalid_measurement_source"
        if b["run_mode"] not in ALLOWED_RUN_MODES:
            return False, "invalid_run_mode"
        if not isinstance(b["full_sources"], dict) or any(k not in ALLOWED_FULL_SOURCES or type(v) is not int or v < 0 for k, v in b["full_sources"].items()):
            return False, "invalid_full_sources"
        if not isinstance(b["empty_sources"], dict) or any(k not in ALLOWED_EMPTY_SOURCES or type(v) is not int or v < 0 for k, v in b["empty_sources"].items()):
            return False, "invalid_empty_sources"
        us = b["uncertain_cycle_share"]
        if isinstance(us, bool) or not isinstance(us, (int, float)) or not (0 <= us <= 1):
            return False, "invalid_uncertain_cycle_share"

    tcomps = payload["tank_compositions"]
    if not isinstance(tcomps, list) or len(tcomps) > MAX_TANK_COMPOSITIONS:
        return False, "invalid_tank_compositions"
    for tc in tcomps:
        if not isinstance(tc, dict) or set(tc) != COMPOSITION_KEYS:
            return False, "invalid_composition_keys"
        if type(tc["session_count"]) is not int or tc["session_count"] < 2:
            return False, "invalid_composition_session_count"
        if tc["tank_status"] not in ALLOWED_TANK_STATUSES or tc["measurement_source"] not in ALLOWED_MEASUREMENT_SOURCES or tc["run_mode"] not in ALLOWED_RUN_MODES:
            return False, "invalid_composition_enum"
        for rf in ("tank_water_target_ml_rounded", "predicted_water_ml_rounded", "measured_water_ml_rounded", "other_dock_water_ml_rounded"):
            if not _valid_rounded_int(tc[rf], 100):
                return False, f"invalid_composition_{rf}"
        comps = tc["components"]
        if not isinstance(comps, list) or not (2 <= len(comps) <= 12):
            return False, "invalid_composition_components"
        for c in comps:
            if not isinstance(c, dict) or set(c) != COMPONENT_KEYS:
                return False, "invalid_component_keys"
            if not isinstance(c["settings"], dict) or set(c["settings"]) != SETTING_KEYS:
                return False, "invalid_component_settings"
            for k, v in c["settings"].items():
                if not _is_valid_setting(k, v):
                    return False, f"invalid_component_setting_{k}"
            if not _valid_rounded_int(c["area_m2_rounded"], 10) or not _valid_rounded_int(c["duration_min_rounded"], 10):
                return False, "invalid_component_rounding"
            if not _valid_rounded_int(c["assumed_floor_ml_rounded"], 100) or not _valid_rounded_int(c["assumed_wash_ml_rounded"], 100):
                return False, "invalid_component_water_rounding"
            for inf in ("wash_count_completed", "wash_count_failed", "session_count"):
                if type(c[inf]) is not int or c[inf] < 0:
                    return False, f"invalid_component_{inf}"
            if type(c["merged_other"]) is not bool:
                return False, "invalid_component_merged_other"

    rtanks = payload["recent_tanks"]
    if not isinstance(rtanks, list) or len(rtanks) > MAX_RECENT_TANKS:
        return False, "invalid_recent_tanks"
    for rt in rtanks:
        if not isinstance(rt, dict) or set(rt) != RECENT_TANK_KEYS:
            return False, "invalid_recent_tank_keys"
        if rt["tank_status"] not in ALLOWED_TANK_STATUSES:
            return False, "invalid_recent_tank_status"
        if rt["rejection_reason"] is not None and rt["rejection_reason"] not in ALLOWED_REJECTION_REASONS:
            return False, "invalid_recent_tank_rejection"
        if type(rt["mixed_settings"]) is not bool or rt["measurement_source"] not in ALLOWED_MEASUREMENT_SOURCES or rt["run_mode"] not in ALLOWED_RUN_MODES:
            return False, "invalid_recent_tank_enum"
        for rf, step in (
            ("tank_water_target_ml_rounded", 100), ("predicted_water_ml_rounded", 100),
            ("measured_water_ml_rounded", 100), ("area_m2_rounded", 10), ("duration_min_rounded", 10),
        ):
            if not _valid_rounded_int(rt[rf], step):
                return False, f"invalid_recent_tank_{rf}"
        for inf in ("wash_count_completed", "wash_count_failed"):
            if type(rt[inf]) is not int or rt[inf] < 0:
                return False, f"invalid_recent_tank_{inf}"

    cum = payload["cumulative"]
    if not isinstance(cum, dict) or set(cum) != CUMULATIVE_KEYS:
        return False, "invalid_cumulative_keys"
    for rf, step in (
        ("total_area_m2_rounded", 10), ("total_duration_min_rounded", 10),
        ("tank_water_target_ml_rounded", 100), ("predicted_water_ml_rounded", 100),
        ("assumed_wash_water_ml_rounded", 100), ("measured_water_ml_rounded", 100),
        ("other_dock_water_ml_rounded", 100),
    ):
        if not _valid_rounded_int(cum[rf], step):
            return False, f"invalid_cumulative_{rf}"
    for inf in (
        "tanks_total", "tanks_accepted", "tanks_unconfirmed_learned", "tanks_unconfirmed_assumed_full",
        "tanks_pre_learning", "tanks_rejected", "total_cleaning_runs", "wash_count_completed", "wash_count_failed",
    ):
        if type(cum[inf]) is not int or cum[inf] < 0:
            return False, f"invalid_cumulative_{inf}"

    quality = payload["quality"]
    if not isinstance(quality, dict) or set(quality) != QUALITY_KEYS:
        return False, "invalid_quality_keys"
    if isinstance(quality["uncertain_cycle_share"], bool) or not isinstance(quality["uncertain_cycle_share"], (int, float)) or not (0 <= quality["uncertain_cycle_share"] <= 1):
        return False, "invalid_quality_uncertain"
    if not isinstance(quality["rejection_reasons"], dict) or any(k not in ALLOWED_REJECTION_REASONS or type(v) is not int or v < 0 for k, v in quality["rejection_reasons"].items()):
        return False, "invalid_rejection_reasons"
    if not isinstance(quality["unmapped_setting_fields"], list) or any(type(f) is not str or f not in SETTING_KEYS for f in quality["unmapped_setting_fields"]):
        return False, "invalid_unmapped_setting_fields"
    for tf in ("trimmed_compositions_count", "trimmed_recent_tanks_count"):
        if type(quality[tf]) is not int or quality[tf] < 0:
            return False, f"invalid_{tf}"
    return True, None


def _record_backoff(rec: dict[str, Any], now_ts: float) -> None:
    fails = int(rec.get("failure_count") or 0) + 1
    rec["failure_count"] = fails
    delay = min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * (2 ** min(fails - 1, 5)))
    rec["retry_after_ts"] = now_ts + delay


def should_send_now(
    internal: dict[str, Any] | None,
    vacuum_entity: str,
    *,
    accepted_tank_count: int,
    now_ts: float,
    app_version: str | None = None,
) -> bool:
    """True iff consent granted, not halted, backoff elapsed, >=1 week passed, and new tank accepted."""
    if not isinstance(internal, dict):
        return False
    if internal.get("consent_granted") is not True:
        return False
    if internal.get("consent_version") != CONSENT_VERSION:
        return False
    if internal.get("server_stopped") is True:
        stopped_ts = float(internal.get("server_stopped_ts") or 0.0)
        if stopped_ts > 0 and now_ts - stopped_ts < WEEK_SECONDS:
            return False
    rec = (internal.get("robots") or {}).get(vacuum_entity) or {}
    if rec.get("contribution_blocked") is True:
        return False
    retry_after = float(rec.get("retry_after_ts") or 0.0)
    if retry_after > now_ts:
        return False
    rejected_ver = rec.get("rejected_400_version")
    if rejected_ver is not None:
        rejected_count = int(rec.get("rejected_400_accepted_count") or 0)
        if (app_version or "") == rejected_ver and accepted_tank_count <= rejected_count:
            return False
    last_count = int(rec.get("last_accepted_count") or 0)
    if accepted_tank_count <= last_count or accepted_tank_count < 1:
        return False
    last_ts = float(rec.get("last_sent_ts") or 0.0)
    if last_ts > 0 and now_ts - last_ts < WEEK_SECONDS:
        return False
    return True


async def async_submit_summary(
    session: Any,
    payload: dict[str, Any],
    *,
    delete_secret: str,
    internal: dict[str, Any],
    vacuum_entity: str,
    accepted_tank_count: int,
    endpoint_url: str = DEFAULT_ENDPOINT_URL,
    now_ts: float | None = None,
    jitter_max_seconds: float = 0.0,
    is_still_allowed: Any = None,
    before_post: Any = None,
) -> dict[str, Any]:
    """Send one validated summary packet via HA's shared aiohttp session."""
    if not endpoint_url.startswith("https://"):
        return {"sent": False, "attempted": False, "reason": "https_required"}
    if internal.get("consent_granted") is not True or internal.get("consent_version") != CONSENT_VERSION:
        return {"sent": False, "attempted": False, "reason": "no_consent"}
    ok, err = validate_community_payload(payload)
    if not ok:
        return {"sent": False, "attempted": False, "reason": f"invalid_payload:{err}"}
    ts = float(now_ts if now_ts is not None else dt.datetime.now(tz=dt.timezone.utc).timestamp())
    app_ver = payload.get("robot", {}).get("app_version")
    if not should_send_now(internal, vacuum_entity, accepted_tank_count=accepted_tank_count, now_ts=ts, app_version=app_ver):
        return {"sent": False, "attempted": False, "reason": "not_due"}

    if jitter_max_seconds > 0:
        await asyncio.sleep(random.uniform(0.0, jitter_max_seconds))
        if callable(is_still_allowed):
            still_ok = await is_still_allowed()
            if not still_ok:
                return {"sent": False, "attempted": False, "reason": "consent_withdrawn"}
        elif internal.get("consent_granted") is not True:
            return {"sent": False, "attempted": False, "reason": "consent_withdrawn"}

    if callable(before_post):
        allowed_to_post = await before_post()
        if not allowed_to_post:
            return {"sent": False, "attempted": False, "reason": "consent_withdrawn"}

    redacted_log = copy.deepcopy(payload)
    redacted_log["contributor_id"] = "<redacted>"
    _LOGGER.debug("Community sharing payload (dry-logged before send): %s", redacted_log)
    compact_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    headers = {"Content-Type": "application/json", "X-VWM-Delete-Secret": delete_secret, "User-Agent": COMMUNITY_USER_AGENT}
    rec = ensure_robot_credentials(internal, vacuum_entity)
    rec["ever_attempted"] = True
    rec["contribution_attempted"] = True
    try:
        try:
            post_ctx = session.post(endpoint_url, data=compact_body, headers=headers, timeout=SEND_TIMEOUT_SECONDS, allow_redirects=False)
        except TypeError:
            # Test doubles that only accept json= kwarg.
            post_ctx = session.post(endpoint_url, json=payload, headers=headers, timeout=SEND_TIMEOUT_SECONDS, allow_redirects=False)
        async with post_ctx as resp:
            body: Any = {}
            if resp.status < 500:
                try:
                    body = await resp.json(content_type=None)
                except Exception:
                    body = {}
            if isinstance(body, dict) and body.get("status") == "stop":
                internal["server_stopped"] = True
                internal["server_stopped_ts"] = ts
                return {"sent": False, "attempted": True, "reason": "server_stopped"}
            if 200 <= resp.status < 300:
                internal["server_stopped"] = False
                internal["server_stopped_ts"] = 0.0
                rec["last_sent_ts"] = ts
                rec["last_accepted_count"] = accepted_tank_count
                rec["failure_count"] = 0
                rec["retry_after_ts"] = 0.0
                rec["rejected_400_version"] = None
                rec["rejected_400_accepted_count"] = None
                rec["last_sent_payload"] = copy.deepcopy(payload)
                iso_week = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).strftime("%G-W%V")
                internal["last_sent_week"] = iso_week
                internal["last_sent_payload"] = copy.deepcopy(payload)
                payloads_map = internal.setdefault("last_sent_payloads", {})
                if isinstance(payloads_map, dict):
                    payloads_map[vacuum_entity] = copy.deepcopy(payload)
                return {"sent": True, "attempted": True, "reason": "ok"}
            if resp.status in (400, 413):
                rec["rejected_400_version"] = app_ver or ""
                rec["rejected_400_accepted_count"] = accepted_tank_count
                return {"sent": False, "attempted": True, "reason": f"http_{resp.status}"}
            _record_backoff(rec, ts)
            return {"sent": False, "attempted": True, "reason": f"http_{resp.status}"}
    except Exception as exc:  # pragma: no cover - network failures are silent
        _record_backoff(rec, ts)
        _LOGGER.debug("Community sharing upload deferred: %s", exc)
        return {"sent": False, "attempted": True, "reason": "network_error"}


async def async_delete_remote_data(
    session: Any,
    internal: dict[str, Any],
    *,
    endpoint_url: str = DEFAULT_ENDPOINT_URL,
) -> dict[str, Any]:
    """Send DELETE for each stored robot contributor_id using its local secret, then rotate IDs."""
    if not endpoint_url.startswith("https://"):
        return {"deleted": 0, "reason": "https_required"}
    robots = dict(internal.get("robots") or {})
    retired = list(internal.get("retired_credentials") or [])
    deleted = 0
    errors = 0
    succeeded: list[str] = []
    failed: list[str] = []
    targets: list[tuple[str, dict[str, Any], bool]] = [(vac, rec, False) for vac, rec in robots.items()]
    for idx, rec in enumerate(retired):
        if isinstance(rec, dict):
            targets.append((f"retired:{idx}", rec, True))
    kept_retired: list[dict[str, Any]] = []
    for vac, rec, is_retired in targets:
        cid = rec.get("contributor_id")
        secret = rec.get("delete_secret")
        if not _is_uuid4(cid) or not isinstance(secret, str):
            errors += 1
            if is_retired:
                kept_retired.append(rec)
            else:
                failed.append(vac)
            continue
        url = f"{endpoint_url.rstrip('/')}/{cid}"
        try:
            async with session.delete(url, headers={"X-VWM-Delete-Secret": secret, "User-Agent": COMMUNITY_USER_AGENT}, timeout=SEND_TIMEOUT_SECONDS, allow_redirects=False) as resp:
                confirmed = False
                if resp.status == 404:
                    confirmed = True
                elif resp.status == 200:
                    try:
                        body = await resp.json(content_type=None)
                    except Exception:
                        body = None
                    if isinstance(body, dict) and body.get("status") == "deleted":
                        confirmed = True
                if confirmed:
                    deleted += 1
                    if not is_retired:
                        succeeded.append(vac)
                else:
                    errors += 1
                    if is_retired:
                        kept_retired.append(rec)
                    else:
                        failed.append(vac)
        except Exception as exc:  # pragma: no cover
            _LOGGER.debug("Community sharing delete deferred for %s: %s", vac, exc)
            errors += 1
            if is_retired:
                kept_retired.append(rec)
            else:
                failed.append(vac)
    # Failed deletions retain their old credentials solely for a later DELETE.
    # The active identity must still rotate so re-consent cannot upload under it.
    for vac in failed:
        rec = robots.get(vac) or {}
        kept_retired.append({"contributor_id": rec.get("contributor_id"), "delete_secret": rec.get("delete_secret")})
    for vac in succeeded + failed:
        rotate_robot_credentials(internal, vac)
    internal["retired_credentials"] = kept_retired
    if errors == 0:
        internal["last_sent_payload"] = None
        internal["last_sent_week"] = None
    return {"deleted": deleted, "errors": errors, "failed_robots": failed, "ok": errors == 0}


def resolve_hierarchical_rate(
    approved_table: dict[str, Any] | None,
    *,
    model_id: str,
    dock_variant: str = "unknown",
    mop_system: str = "unknown",
    settings: dict[str, str | None] | None = None,
) -> dict[str, Any] | None:
    """Select the most specific *approved* bundled community rate."""
    if not isinstance(approved_table, dict):
        return None
    entries = approved_table.get("approved")
    if not isinstance(entries, list):
        return None
    norm_model = _clean_model_id(model_id)
    family = _clean_family(model_id, model_id=norm_model)
    norm_dock = dock_variant if dock_variant in ALLOWED_DOCK_VARIANTS else "unknown"
    norm_mop = mop_system if mop_system in ALLOWED_MOP_SYSTEMS else "unknown"
    norm_settings = {k: _clean_setting(k, (settings or {}).get(k)) for k in sorted(SETTING_KEYS)}

    candidates: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("status") != "approved":
            continue
        raw_count = entry.get("robot_count") if entry.get("robot_count") is not None else entry.get("install_count")
        if isinstance(raw_count, bool) or not isinstance(raw_count, (int, float)):
            continue
        count = int(raw_count)
        if count < 5:
            continue
        rate = _clean_positive(entry.get("usage_ml_per_m2"), max_val=200.0)
        if rate is None:
            continue
        level = entry.get("level")
        if level == "robot_dock_settings" and entry.get("model_id") == norm_model and entry.get("dock_variant") == norm_dock:
            entry_settings = {k: _clean_setting(k, (entry.get("settings") or {}).get(k)) for k in sorted(SETTING_KEYS)}
            if settings is not None and entry_settings == norm_settings:
                candidates["robot_dock_settings"] = entry
            elif settings is None:
                prev_fb = candidates.get("robot_dock_settings_fallback")
                prev_n = int(prev_fb.get("robot_count") if prev_fb and prev_fb.get("robot_count") is not None else (prev_fb.get("install_count") or 0)) if prev_fb else -1
                if count > prev_n:
                    candidates["robot_dock_settings_fallback"] = entry
        elif level == "robot_dock_mixed" and entry.get("model_id") == norm_model and entry.get("dock_variant") == norm_dock:
            candidates["robot_dock_mixed"] = entry
        elif level == "robot_dock" and entry.get("model_id") == norm_model and entry.get("dock_variant") == norm_dock:
            candidates["robot_dock"] = entry
        elif level == "family_mop" and entry.get("family") == family and entry.get("mop_system") == norm_mop:
            candidates["family_mop"] = entry

    for level in ("robot_dock_settings", "robot_dock_mixed", "robot_dock", "robot_dock_settings_fallback", "family_mop"):
        if level in candidates:
            chosen = candidates[level]
            resolved_level = "robot_dock_settings" if level == "robot_dock_settings_fallback" else level
            raw_chosen = chosen.get("robot_count") if chosen.get("robot_count") is not None else chosen.get("install_count")
            chosen_count = int(raw_chosen) if (not isinstance(raw_chosen, bool) and isinstance(raw_chosen, (int, float))) else 5
            raw_unc = chosen.get("uncertainty_percent")
            if isinstance(raw_unc, bool) or not isinstance(raw_unc, (int, float)):
                unc_pct = 35
            else:
                unc_pct = max(20, min(100, int(round(float(raw_unc)))))
            out_rate: dict[str, Any] = {
                "level": resolved_level,
                "usage_ml_per_m2": float(chosen["usage_ml_per_m2"]),
                "uncertainty_percent": unc_pct,
                "robot_count": chosen_count,
                "install_count": chosen_count,
                "capacity_basis": chosen.get("capacity_basis") or "nominal_capacity",
                "status": "approved",
            }
            if isinstance(chosen.get("wash_volume_ml"), (int, float)) and not isinstance(chosen.get("wash_volume_ml"), bool) and chosen["wash_volume_ml"] > 0:
                out_rate["wash_volume_ml"] = round(float(chosen["wash_volume_ml"]), 1)
            if isinstance(chosen.get("base_route"), str):
                out_rate["base_route"] = chosen["base_route"]
            if isinstance(chosen.get("setting_rates"), dict):
                out_rate["setting_rates"] = {
                    str(k): round(float(v), 3)
                    for k, v in chosen["setting_rates"].items()
                    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
                }
            if resolved_level == "robot_dock_settings" and isinstance(chosen.get("settings"), dict):
                out_rate["settings"] = {k: _clean_setting(k, chosen["settings"].get(k)) for k in sorted(SETTING_KEYS)}
            return out_rate
    return None
