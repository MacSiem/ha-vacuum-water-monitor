/**
 * Vacuum Water Monitor community intake Worker (VWM 5.20.0, L1-L8).
 *
 * Privacy invariants:
 * - Zero console.log of request bodies, headers, IDs or IP addresses.
 * - Never stores client IP addresses, user agents, cookies or timestamps finer than ISO week.
 * - No GitHub token or credentials stored in the Worker.
 * - Strict allowlist schema identical to Python community_sharing.py.
 * - Constant-time delete secret comparison using Web Crypto SHA-256 + timingSafeEqual.
 * - Immediate DELETE removes the D1 rows; TTL = 12 months (31536000 s).
 * - Export uses an encrypted server-generated cursor and per-export ephemeral IDs; all aggregation runs in GitHub Actions.
 */

const SCHEMA_VERSION = 1;
const LICENCE = "CC-BY-4.0";
const CONSENT_VERSION = "2027-01-01.v3";
const DEFAULT_MAX_BYTES = 49152;
const DEFAULT_TTL_SECONDS = 31536000;
const MAX_TANK_COMPOSITIONS = 24;
const MAX_RECENT_TANKS = 24;

const TOP_KEYS = new Set([
  "schema_version", "licence", "consent_version", "contributor_id",
  "robot", "buckets", "tank_compositions", "recent_tanks", "cumulative", "quality",
]);
const ROBOT_KEYS = new Set([
  "model_id", "family", "dock_variant", "dock_features", "integration_id",
  "integration_version", "firmware_version", "app_version", "mop_system",
  "tracked_reservoir", "capacity_ml", "capacity_basis", "capacity_source",
]);
const DOCK_FEATURE_KEYS = new Set(["plumbed", "hot_wash", "detergent_auto"]);
const BUCKET_KEYS = new Set([
  "settings", "mixed_settings", "usage_ml_per_m2", "usage_ml_per_min",
  "assumed_wash_ml_per_wash", "base_rate_ml_per_m2", "learned_factor",
  "tank_count", "spread_percent", "post_learn_error_percent",
  "total_area_m2_rounded", "total_duration_min_rounded", "cleaning_run_count",
  "tank_water_target_ml_rounded", "predicted_water_ml_rounded",
  "wash_count_completed", "wash_count_failed",
  "assumed_wash_water_ml_rounded", "measured_water_ml_rounded", "other_dock_water_ml_rounded",
  "measurement_source", "run_mode",
  "full_sources", "empty_sources", "uncertain_cycle_share",
]);
const COMPOSITION_KEYS = new Set([
  "tank_water_target_ml_rounded", "predicted_water_ml_rounded",
  "measured_water_ml_rounded", "other_dock_water_ml_rounded",
  "tank_status", "measurement_source", "run_mode", "session_count", "components",
]);
const COMPONENT_KEYS = new Set([
  "settings", "area_m2_rounded", "duration_min_rounded",
  "wash_count_completed", "wash_count_failed", "session_count",
  "assumed_floor_ml_rounded", "assumed_wash_ml_rounded", "merged_other",
]);
const RECENT_TANK_KEYS = new Set([
  "tank_status", "rejection_reason", "mixed_settings", "measurement_source", "run_mode",
  "tank_water_target_ml_rounded", "predicted_water_ml_rounded", "measured_water_ml_rounded",
  "area_m2_rounded", "duration_min_rounded", "wash_count_completed", "wash_count_failed",
]);
const CUMULATIVE_KEYS = new Set([
  "tanks_total", "tanks_accepted", "tanks_unconfirmed_learned", "tanks_unconfirmed_assumed_full",
  "tanks_pre_learning", "tanks_rejected",
  "total_area_m2_rounded", "total_duration_min_rounded", "total_cleaning_runs",
  "wash_count_completed", "wash_count_failed",
  "tank_water_target_ml_rounded", "predicted_water_ml_rounded",
  "assumed_wash_water_ml_rounded", "measured_water_ml_rounded", "other_dock_water_ml_rounded",
]);
const QUALITY_KEYS = new Set([
  "uncertain_cycle_share", "rejection_reasons", "unmapped_setting_fields",
  "trimmed_compositions_count", "trimmed_recent_tanks_count",
]);

const SETTINGS_VOCAB = {
  water_level: new Set([
    "off", "low", "mild", "light", "medium", "moderate", "standard", "normal",
    "high", "intense", "strong", "extreme", "max", "maximum", "ultrahigh", "ultra_high",
    "custom", "other",
  ]),
  route: new Set([
    "fast", "standard", "deep", "deep_plus", "normal", "quick", "intensive",
    "smart", "gentle", "custom", "other",
  ]),
  passes: new Set(["1", "2", "3", "other"]),
  cleaning_mode: new Set([
    "vac_and_mop", "vacuum_and_mop", "vacuum_only", "vac_only", "mop_only",
    "vacuum", "mopping", "sweeping", "sequential", "mop_after_vacuum",
    "clean_genius", "cleangenius", "smart", "custom", "other",
  ]),
  wash_frequency: new Set([
    "by_area", "by_time", "by_room", "after_room", "smart", "default",
    "balanced", "deep", "water_saving", "custom", "other",
  ]),
  wash_mode: new Set([
    "light", "standard", "balanced", "deep", "smart", "eco", "normal",
    "intensive", "mild", "heavy", "water_saving", "custom", "other",
  ]),
  wash_temperature: new Set(["cold", "normal", "warm", "hot", "max", "room_temperature", "custom", "other"]),
  suction_level: new Set([
    "off", "quiet", "silent", "low", "balanced", "standard", "normal", "medium",
    "turbo", "strong", "high", "max", "max_plus", "ultra", "custom", "other",
  ]),
  carpet_policy: new Set([
    "ignore", "avoid", "rise", "lift", "detach", "auto_lift", "adapt",
    "vacuum_only", "cross", "custom", "other",
  ]),
  task_scope: new Set([
    "full", "all", "room", "rooms", "segment", "segments", "zone", "zones",
    "spot", "area", "custom", "other",
  ]),
  adaptive_mode: new Set([
    "off", "on", "auto", "smart", "clean_genius", "cleangenius", "eco",
    "deep", "routine", "vac_then_mop", "vac_and_mop", "custom", "other",
  ]),
  detergent_mode: new Set([
    "off", "on", "auto", "standard", "low", "high", "mop_only", "wash_only",
    "both", "custom", "other",
  ]),
  wash_area_threshold_m2: new Set(["off", "custom", "other"]),
  wash_time_threshold_min: new Set(["off", "custom", "other"]),
};
const SETTING_KEYS = new Set(Object.keys(SETTINGS_VOCAB));
const MOP_SYSTEMS = new Set(["pad", "rotating_pads", "roller", "unknown"]);
const DOCK_VARIANTS = new Set(["tank", "plumbed", "no_dock", "unknown"]);
const RESERVOIRS = new Set(["dock_clean", "dock_dirty", "robot_clean", "robot_dirty", "detergent", "legacy_tank"]);
const CAPACITY_BASIS = new Set(["nominal_capacity", "measured"]);
const CAPACITY_SOURCES = new Set(["catalog", "user", "sensor", "unknown"]);
const MEASUREMENT_SOURCES = new Set([
  "real_sensor", "measured_volume", "nominal_capacity", "unconfirmed_repeatability", "unlearned",
]);
const RUN_MODES = new Set(["simultaneous", "sequential", "mixed"]);
const TANK_STATUSES = new Set(["accepted", "unconfirmed_learned", "unconfirmed_assumed_full", "pre_learning", "rejected"]);
const FULL_SOURCES = new Set(["user_confirmed", "hardware_pair", "dock_cleared_assumed", "declared_practice", "unknown"]);
const EMPTY_SOURCES = new Set(["dock_alarm", "robot_alarm", "user_marked", "volume_sensor", "unknown"]);
const REJECTION_REASONS = new Set([
  "over_capacity", "out_of_range", "outlier", "incomplete_cycle", "setting_crossing",
  "too_short", "partial_refill_possible", "unconfirmed_pending", "other",
]);
const INTEGRATIONS = new Set([
  "roborock", "dreame_vacuum", "ecovacs", "xiaomi_miio", "xiaomi_home", "xiaomi_miot",
  "tapo_rv30", "tplink", "matter", "valetudo", "roomba", "smartthings",
  "robovac_mqtt", "eufy", "eufy_clean", "narwal", "narwal_integration",
  "switchbot", "switchbot_cloud", "eureka", "mqtt", "generic", "other",
]);

const UUID_V4_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const ALLOWED_FAMILIES = new Set([
  "cecotec", "commodore", "dreame", "ecovacs", "eufy", "eureka", "ikohs", "irobot",
  "mova", "narwal", "proscenic", "roborock", "samsung", "switchbot", "tapo", "viomi",
  "xiaomi", "unknown",
]);
export const CATALOG_MODEL_KEYS = new Set([
  "cecotec_conga_3290", "cecotec_conga_3790", "commodore_cvr_200", "dreame_d10s_plus", "dreame_d10s_pro",
  "dreame_d9", "dreame_d9_pro", "dreame_f9", "dreame_l10_pro", "dreame_l10_ultra",
  "dreame_l10s_pro_ultra", "dreame_l10s_pro_ultra_heat", "dreame_l10s_ultra", "dreame_l10s_ultra_gen_2", "dreame_l20_ultra",
  "dreame_l30_ultra", "dreame_l40_ultra", "dreame_l40_ultra_ae", "dreame_l40_ultra_gen_2", "dreame_w10",
  "dreame_w10_pro", "dreame_x30_ultra", "dreame_x40_master", "dreame_x40_ultra", "dreame_x50_ultra",
  "dreame_z10_pro", "ecovacs_deebot_n30_pro_omni", "ecovacs_deebot_t30_pro_omni", "ecovacs_deebot_t30_pro_plus", "ecovacs_deebot_t30s_pro_omni",
  "ecovacs_deebot_t50_pro_omni", "ecovacs_deebot_t80s_omni", "ecovacs_deebot_t90_pro_omni", "ecovacs_deebot_x1_omni", "ecovacs_deebot_x2_omni",
  "ecovacs_deebot_x5_hybrid", "ecovacs_deebot_x8_pro_omni", "ecovacs_deebot_x9_pro_omni", "eufy_omni_c20", "eufy_omni_c28",
  "eufy_omni_e25", "eufy_omni_e28", "eufy_omni_s1", "eufy_omni_s2", "eufy_x10_pro_omni",
  "eureka_e20_evo_plus", "eureka_e20_plus", "eureka_j12_ultra", "eureka_j15_max_ultra", "eureka_j15_pro_ultra",
  "eureka_j15_ultra", "ikohs_netbot_ls22", "irobot_braava_jet_m6", "irobot_roomba_combo_10_max_plus_autowash_dock", "irobot_roomba_combo_i5",
  "irobot_roomba_combo_i5_plus", "irobot_roomba_combo_j7", "irobot_roomba_combo_j7_plus", "irobot_roomba_combo_j9_plus", "mova_p10_pro_ultra",
  "mova_p10_pro_ultra_gen2", "mova_p20_ultra", "mova_s20_ultra", "mova_v50_ultra_complete", "mova_z500",
  "mova_z50_ultra", "narwal_flow", "narwal_flow_2", "narwal_freo_20", "narwal_freo_20_edge",
  "narwal_freo_x10_pro", "narwal_freo_z10_pro", "narwal_freo_z10_ultra", "narwal_freo_z_ultra", "proscenic_m6_pro",
  "roborock_q5_max_plus", "roborock_q7_max", "roborock_q8_max", "roborock_q_revo", "roborock_qrevo_2_pro",
  "roborock_qrevo_5ae", "roborock_qrevo_curv", "roborock_qrevo_curv_2_flow", "roborock_qrevo_curv_2_pro", "roborock_qrevo_curv_5xc",
  "roborock_qrevo_curvc", "roborock_qrevo_curvx", "roborock_qrevo_edge", "roborock_qrevo_edge_2", "roborock_qrevo_edge_2_flow",
  "roborock_qrevo_edge_2_pro", "roborock_qrevo_edge_3_pro", "roborock_qrevo_edge_5v1", "roborock_qrevo_edge_s5a", "roborock_qrevo_edgec",
  "roborock_qrevo_edget", "roborock_qrevo_master", "roborock_qrevo_maxv", "roborock_qrevo_plus", "roborock_qrevo_pro",
  "roborock_qrevo_s", "roborock_qrevo_s_pro", "roborock_qrevo_slim", "roborock_s5", "roborock_s5_max",
  "roborock_s6", "roborock_s6_pure", "roborock_s7", "roborock_s7_maxv", "roborock_s7_pro_ultra",
  "roborock_s8_maxv_ultra", "roborock_s8_pro_ultra", "roborock_saros_10", "roborock_saros_10r", "roborock_saros_20",
  "roborock_saros_20_flow", "roborock_saros_20_sonic", "roborock_saros_z70", "samsung_bespoke_jet_bot_combo_steam_plus_vr7md96514g_sp", "samsung_bespoke_jet_bot_combo_steam_vr7md96514g_eu",
  "switchbot_s10", "switchbot_s20", "tapo_rv20_max", "tapo_rv20_max_plus", "tapo_rv20_mop_plus",
  "tapo_rv30_max", "tapo_rv30_max_plus", "tapo_rv30_max_plus_gen_2", "tapo_rv30_plus", "tapo_rv50_omni",
  "tapo_rv50_pro_omni", "viomi_se", "viomi_v6", "xiaomi_1c", "xiaomi_1t",
  "xiaomi_h50", "xiaomi_h50_pro", "xiaomi_p2148", "xiaomi_robot_vacuum_5", "xiaomi_robot_vacuum_5_pro",
  "xiaomi_robot_vacuum_s10", "xiaomi_robot_vacuum_x10", "xiaomi_robot_vacuum_x20", "xiaomi_robot_vacuum_x20_plus", "xiaomi_robot_vacuum_x20_pro",
  "xiaomi_vacuum_mop_2_ultra", "xiaomi_vacuum_mop_p", "xiaomi_x10_plus",
]);
const VENDOR_MODEL_ID_RE = /^(?:(?:roborock|dreame|mova|xiaomi|viomi|roidmi|ijai)\.vacuum\.[a-z0-9]{2,16}|rv[0-9]{2}[a-z0-9]{0,8}|t2[0-9]{3}[a-z0-9]{0,4})$/;
const VERSION_RE = /^[0-9]{1,4}(?:\.[0-9]{1,3}){1,2}$/;
const FIRMWARE_RE = /^[0-9]{1,4}(?:\.[0-9]{1,5}){1,3}$/;
const IP_RE = /^(?:\d{1,3}\.){3}\d{1,3}$/;

function isAllowedModelId(value) {
  return typeof value === "string" && (value === "unknown" || CATALOG_MODEL_KEYS.has(value) || VENDOR_MODEL_ID_RE.test(value));
}

function exactKeys(obj, allowed) {
  if (!obj || typeof obj !== "object" || Array.isArray(obj)) return false;
  const keys = Object.keys(obj);
  if (keys.length !== allowed.size) return false;
  return keys.every((k) => allowed.has(k));
}

function validSetting(key, value) {
  if (value === null) return true;
  if (typeof value !== "string") return false;
  if (SETTINGS_VOCAB[key].has(value)) return true;
  if (key === "water_level" && /^[0-9]{1,3}$/.test(value) && Number(value) <= 100) return true;
  if (key === "wash_frequency" && /^[0-9]{1,3}(?:min|m2)$/.test(value)) {
    const n = parseInt(value, 10);
    return n > 0 && n <= 120;
  }
  if (key === "wash_area_threshold_m2" && /^[0-9]{1,3}$/.test(value)) {
    const n = Number(value);
    return n >= 1 && n <= 200;
  }
  if (key === "wash_time_threshold_min" && /^[0-9]{1,3}$/.test(value)) {
    const n = Number(value);
    return n >= 1 && n <= 180;
  }
  if (key === "wash_temperature" && /^[0-9]{1,3}_c$/.test(value)) {
    const n = parseInt(value, 10);
    return n >= 15 && n <= 100;
  }
  return false;
}

function validVersion(value) {
  if (value === null) return true;
  return typeof value === "string" && !IP_RE.test(value) && VERSION_RE.test(value);
}

function validFirmware(value) {
  if (value === null) return true;
  return typeof value === "string" && !IP_RE.test(value) && FIRMWARE_RE.test(value);
}

function validPos(value, maxVal) {
  if (value === null) return true;
  return typeof value === "number" && Number.isFinite(value) && value > 0 && value <= maxVal;
}

function validRoundedInt(value, step) {
  return Number.isInteger(value) && value >= 0 && value % step === 0;
}

export function validatePayload(payload) {
  if (!exactKeys(payload, TOP_KEYS)) return [false, "invalid_top_keys"];
  if (payload.schema_version !== SCHEMA_VERSION) return [false, "invalid_schema_version"];
  if (payload.licence !== LICENCE) return [false, "invalid_licence"];
  if (payload.consent_version !== CONSENT_VERSION) return [false, "invalid_consent_version"];
  if (typeof payload.contributor_id !== "string" || !UUID_V4_RE.test(payload.contributor_id)) {
    return [false, "invalid_contributor_id"];
  }

  const r = payload.robot;
  if (!exactKeys(r, ROBOT_KEYS)) return [false, "invalid_robot_keys"];
  if (!isAllowedModelId(r.model_id)) return [false, "invalid_model_id"];
  if (!ALLOWED_FAMILIES.has(r.family)) return [false, "invalid_family"];
  if (!DOCK_VARIANTS.has(r.dock_variant)) return [false, "invalid_dock_variant"];
  if (!exactKeys(r.dock_features, DOCK_FEATURE_KEYS) ||
      Object.values(r.dock_features).some((v) => v !== null && typeof v !== "boolean")) {
    return [false, "invalid_dock_features"];
  }
  if (!INTEGRATIONS.has(r.integration_id)) return [false, "invalid_integration_id"];
  if (!validVersion(r.integration_version) || !validVersion(r.app_version)) return [false, "invalid_version"];
  if (!validFirmware(r.firmware_version)) return [false, "invalid_firmware_version"];
  if (!MOP_SYSTEMS.has(r.mop_system)) return [false, "invalid_mop_system"];
  if (!RESERVOIRS.has(r.tracked_reservoir)) return [false, "invalid_tracked_reservoir"];
  if (r.capacity_ml !== null) {
    if (!Number.isInteger(r.capacity_ml) || r.capacity_ml < 50 || r.capacity_ml > 20000) {
      return [false, "invalid_capacity_ml"];
    }
    if (r.capacity_source === "user" && r.capacity_ml % 100 !== 0) {
      return [false, "invalid_capacity_ml_rounding"];
    }
  }
  if (!CAPACITY_BASIS.has(r.capacity_basis)) return [false, "invalid_capacity_basis"];
  if (!CAPACITY_SOURCES.has(r.capacity_source)) return [false, "invalid_capacity_source"];

  if (!Array.isArray(payload.buckets) || payload.buckets.length < 1 || payload.buckets.length > 20) {
    return [false, "invalid_buckets"];
  }
  for (const b of payload.buckets) {
    if (!exactKeys(b, BUCKET_KEYS)) return [false, "invalid_bucket_keys"];
    if (typeof b.mixed_settings !== "boolean") return [false, "invalid_mixed_settings"];
    if (!exactKeys(b.settings, SETTING_KEYS)) return [false, "invalid_settings_keys"];
    for (const [k, v] of Object.entries(b.settings)) {
      if (!validSetting(k, v)) return [false, `invalid_setting_${k}`];
    }
    if (!validPos(b.usage_ml_per_m2, 200) || !validPos(b.usage_ml_per_min, 200) ||
        !validPos(b.assumed_wash_ml_per_wash, 2000) || !validPos(b.base_rate_ml_per_m2, 200) ||
        !validPos(b.learned_factor, 4)) {
      return [false, "invalid_rate_value"];
    }
    for (const f of ["tank_count", "cleaning_run_count", "wash_count_completed", "wash_count_failed"]) {
      if (!Number.isInteger(b[f]) || b[f] < 0 || b[f] > 100000) return [false, `invalid_${f}`];
    }
    for (const f of ["spread_percent", "post_learn_error_percent"]) {
      const v = b[f];
      if (v !== null && (typeof v !== "number" || !Number.isFinite(v) || v < 0 || v > 200)) {
        return [false, `invalid_${f}`];
      }
    }
    for (const [f, step] of [
      ["total_area_m2_rounded", 10], ["total_duration_min_rounded", 10],
      ["tank_water_target_ml_rounded", 100], ["predicted_water_ml_rounded", 100],
      ["assumed_wash_water_ml_rounded", 100], ["measured_water_ml_rounded", 100],
      ["other_dock_water_ml_rounded", 100],
    ]) {
      if (!validRoundedInt(b[f], step)) return [false, `invalid_${f}`];
    }
    if (!MEASUREMENT_SOURCES.has(b.measurement_source)) return [false, "invalid_measurement_source"];
    if (!RUN_MODES.has(b.run_mode)) return [false, "invalid_run_mode"];
    if (!b.full_sources || typeof b.full_sources !== "object" || Array.isArray(b.full_sources) ||
        Object.entries(b.full_sources).some(([k, v]) => !FULL_SOURCES.has(k) || !Number.isInteger(v) || v < 0)) {
      return [false, "invalid_full_sources"];
    }
    if (!b.empty_sources || typeof b.empty_sources !== "object" || Array.isArray(b.empty_sources) ||
        Object.entries(b.empty_sources).some(([k, v]) => !EMPTY_SOURCES.has(k) || !Number.isInteger(v) || v < 0)) {
      return [false, "invalid_empty_sources"];
    }
    if (typeof b.uncertain_cycle_share !== "number" || !Number.isFinite(b.uncertain_cycle_share) ||
        b.uncertain_cycle_share < 0 || b.uncertain_cycle_share > 1) {
      return [false, "invalid_uncertain_cycle_share"];
    }
  }

  if (!Array.isArray(payload.tank_compositions) || payload.tank_compositions.length > MAX_TANK_COMPOSITIONS) {
    return [false, "invalid_tank_compositions"];
  }
  for (const tc of payload.tank_compositions) {
    if (!exactKeys(tc, COMPOSITION_KEYS)) return [false, "invalid_composition_keys"];
    if (!Number.isInteger(tc.session_count) || tc.session_count < 2) return [false, "invalid_composition_session_count"];
    if (!TANK_STATUSES.has(tc.tank_status) || !MEASUREMENT_SOURCES.has(tc.measurement_source) || !RUN_MODES.has(tc.run_mode)) {
      return [false, "invalid_composition_enum"];
    }
    for (const f of ["tank_water_target_ml_rounded", "predicted_water_ml_rounded", "measured_water_ml_rounded", "other_dock_water_ml_rounded"]) {
      if (!validRoundedInt(tc[f], 100)) return [false, `invalid_composition_${f}`];
    }
    if (!Array.isArray(tc.components) || tc.components.length < 2 || tc.components.length > 12) {
      return [false, "invalid_composition_components"];
    }
    for (const c of tc.components) {
      if (!exactKeys(c, COMPONENT_KEYS)) return [false, "invalid_component_keys"];
      if (!exactKeys(c.settings, SETTING_KEYS)) return [false, "invalid_component_settings"];
      for (const [k, v] of Object.entries(c.settings)) {
        if (!validSetting(k, v)) return [false, `invalid_component_setting_${k}`];
      }
      if (!validRoundedInt(c.area_m2_rounded, 10) || !validRoundedInt(c.duration_min_rounded, 10)) {
        return [false, "invalid_component_rounding"];
      }
      if (!validRoundedInt(c.assumed_floor_ml_rounded, 100) || !validRoundedInt(c.assumed_wash_ml_rounded, 100)) {
        return [false, "invalid_component_water_rounding"];
      }
      for (const f of ["wash_count_completed", "wash_count_failed", "session_count"]) {
        if (!Number.isInteger(c[f]) || c[f] < 0) return [false, `invalid_component_${f}`];
      }
      if (typeof c.merged_other !== "boolean") return [false, "invalid_component_merged_other"];
    }
  }

  if (!Array.isArray(payload.recent_tanks) || payload.recent_tanks.length > MAX_RECENT_TANKS) {
    return [false, "invalid_recent_tanks"];
  }
  for (const rt of payload.recent_tanks) {
    if (!exactKeys(rt, RECENT_TANK_KEYS)) return [false, "invalid_recent_tank_keys"];
    if (!TANK_STATUSES.has(rt.tank_status)) return [false, "invalid_recent_tank_status"];
    if (rt.rejection_reason !== null && !REJECTION_REASONS.has(rt.rejection_reason)) return [false, "invalid_recent_tank_rejection"];
    if (typeof rt.mixed_settings !== "boolean" || !MEASUREMENT_SOURCES.has(rt.measurement_source) || !RUN_MODES.has(rt.run_mode)) {
      return [false, "invalid_recent_tank_enum"];
    }
    for (const [f, step] of [
      ["tank_water_target_ml_rounded", 100], ["predicted_water_ml_rounded", 100],
      ["measured_water_ml_rounded", 100], ["area_m2_rounded", 10], ["duration_min_rounded", 10],
    ]) {
      if (!validRoundedInt(rt[f], step)) return [false, `invalid_recent_tank_${f}`];
    }
    for (const f of ["wash_count_completed", "wash_count_failed"]) {
      if (!Number.isInteger(rt[f]) || rt[f] < 0) return [false, `invalid_recent_tank_${f}`];
    }
  }

  if (!exactKeys(payload.cumulative, CUMULATIVE_KEYS)) return [false, "invalid_cumulative_keys"];
  for (const [f, step] of [
    ["total_area_m2_rounded", 10], ["total_duration_min_rounded", 10],
    ["tank_water_target_ml_rounded", 100], ["predicted_water_ml_rounded", 100],
    ["assumed_wash_water_ml_rounded", 100], ["measured_water_ml_rounded", 100],
    ["other_dock_water_ml_rounded", 100],
  ]) {
    if (!validRoundedInt(payload.cumulative[f], step)) return [false, `invalid_cumulative_${f}`];
  }
  for (const f of [
    "tanks_total", "tanks_accepted", "tanks_unconfirmed_learned", "tanks_unconfirmed_assumed_full",
    "tanks_pre_learning", "tanks_rejected", "total_cleaning_runs", "wash_count_completed", "wash_count_failed",
  ]) {
    if (!Number.isInteger(payload.cumulative[f]) || payload.cumulative[f] < 0) return [false, `invalid_cumulative_${f}`];
  }

  const q = payload.quality;
  if (!exactKeys(q, QUALITY_KEYS)) return [false, "invalid_quality_keys"];
  if (typeof q.uncertain_cycle_share !== "number" || !Number.isFinite(q.uncertain_cycle_share) ||
      q.uncertain_cycle_share < 0 || q.uncertain_cycle_share > 1) {
    return [false, "invalid_quality_uncertain"];
  }
  if (!q.rejection_reasons || typeof q.rejection_reasons !== "object" || Array.isArray(q.rejection_reasons) ||
      Object.entries(q.rejection_reasons).some(([k, v]) => !REJECTION_REASONS.has(k) || !Number.isInteger(v) || v < 0)) {
    return [false, "invalid_rejection_reasons"];
  }
  if (!Array.isArray(q.unmapped_setting_fields) || q.unmapped_setting_fields.some((f) => typeof f !== "string" || !SETTING_KEYS.has(f))) {
    return [false, "invalid_unmapped_setting_fields"];
  }
  for (const f of ["trimmed_compositions_count", "trimmed_recent_tanks_count"]) {
    if (!Number.isInteger(q[f]) || q[f] < 0) return [false, `invalid_${f}`];
  }
  return [true, null];
}

async function sha256Hex(text) {
  const bytes = new TextEncoder().encode(text);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
}

function timingSafeHexEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function isoWeekStartSec() {
  const d = new Date();
  const dayNum = (d.getUTCDay() + 6) % 7;
  d.setUTCDate(d.getUTCDate() - dayNum);
  d.setUTCHours(0, 0, 0, 0);
  return Math.floor(d.getTime() / 1000);
}

function isoWeekNow(d = new Date()) {
  d = new Date(d);
  const dayNum = (d.getUTCDay() + 6) % 7;
  d.setUTCDate(d.getUTCDate() - dayNum + 3);
  const firstThu = new Date(Date.UTC(d.getUTCFullYear(), 0, 4));
  const week = 1 + Math.round(((d - firstThu) / 86400000 - 3 + ((firstThu.getUTCDay() + 6) % 7)) / 7);
  return `${d.getUTCFullYear()}-W${String(week).padStart(2, "0")}`;
}

function jsonResp(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
}

async function readBoundedText(request, maxBytes) {
  const contentLength = request.headers.get("Content-Length");
  if (contentLength && Number(contentLength) > maxBytes) return { tooLarge: true, text: null };
  if (!request.body) return { tooLarge: false, text: "" };
  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > maxBytes) {
      await reader.cancel();
      return { tooLarge: true, text: null };
    }
    chunks.push(value);
  }
  const merged = new Uint8Array(total);
  let offset = 0;
  for (const c of chunks) {
    merged.set(c, offset);
    offset += c.byteLength;
  }
  return { tooLarge: false, text: new TextDecoder().decode(merged) };
}

// The cursor keeps both the database position and a fresh per-export salt secret.
// A client cannot choose or reuse the salt to correlate separate exports.
export async function exportCursor(token, state = null, encoded = null) {
  const keyBytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(`vwm-export-cursor-v1:${token}`));
  const key = await crypto.subtle.importKey("raw", keyBytes, "AES-GCM", false, ["encrypt", "decrypt"]);
  if (encoded !== null) {
    if (!/^[0-9a-f]{58,512}$/.test(encoded) || encoded.length % 2) throw new Error("invalid cursor");
    const bytes = Uint8Array.from(encoded.match(/../g), (x) => parseInt(x, 16));
    const plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv: bytes.slice(0, 12) }, key, bytes.slice(12));
    const value = JSON.parse(new TextDecoder().decode(plain));
    if (!Number.isSafeInteger(value.position) || value.position < 0 || !/^[0-9a-f]{32}$/.test(value.salt) || !/^[0-9]{4}-W[0-9]{2}$/.test(value.after_week) || !/^[0-9]{4}-W[0-9]{2}$/.test(value.through_week) || !Number.isSafeInteger(value.count) || value.count < 0 || typeof value.complete !== "boolean" || !Number.isSafeInteger(value.revision) || !/^[0-9]{4}-W[0-9]{2}$/.test(value.snapshot_week)) throw new Error("invalid cursor");
    return value;
  }
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const plaintext = new TextEncoder().encode(JSON.stringify(state));
  const ciphertext = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, plaintext));
  return Array.from(new Uint8Array([...iv, ...ciphertext]), (b) => b.toString(16).padStart(2, "0")).join("");
}

export function newExportState(after_week, through_week, revision, snapshot_week) {
  return { position: 0, after_week, through_week, revision, snapshot_week, count: 0, complete: false, salt: Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("") };
}

async function purgeExpiredBatch(db, nowSec, batchSize = 500) {
  await db.batch([
    db.prepare("DELETE FROM submissions WHERE rowid IN (SELECT rowid FROM submissions WHERE expires_at <= ?1 LIMIT ?2)").bind(nowSec, batchSize),
    db.prepare("DELETE FROM deleted_ids WHERE rowid IN (SELECT rowid FROM deleted_ids WHERE expires_at <= ?1 LIMIT ?2)").bind(nowSec, batchSize),
  ]);
}

export default {
  async scheduled(_event, env) {
    const nowSec = Math.floor(Date.now() / 1000);
    await purgeExpiredBatch(env.VWM_INTAKE_DB, nowSec, 500);
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    const maxBytes = Number(env.MAX_PAYLOAD_BYTES || DEFAULT_MAX_BYTES);
    const rawTtl = Number(env.RETENTION_SECONDS || DEFAULT_TTL_SECONDS);
    const ttl = Number.isFinite(rawTtl) && rawTtl >= 60 ? Math.floor(rawTtl) : DEFAULT_TTL_SECONDS;
    const nowSec = Math.floor(Date.now() / 1000);

    // M5: thin paginated export — ZERO aggregation and ZERO JSON.parse of payloads inside Worker.
    // Replaces contributor_id with a per-export ephemeral SHA-256 pseudonym unlinkable across runs.
    if ((url.pathname === "/v1/export/page" && request.method === "GET") || (url.pathname === "/v1/export/checkpoint" && request.method === "POST")) {
      const clientIp = request.headers.get("CF-Connecting-IP") || "unknown";
      const expectedToken = typeof env.EXPORT_TOKEN === "string" ? env.EXPORT_TOKEN : "";
      if (expectedToken.length < 24) return jsonResp({ error: "export_not_configured" }, 503);
      const auth = request.headers.get("Authorization") || "";
      if (!auth.startsWith("Bearer ")) {
        if (env.RATE_LIMITER) {
          const rl = await env.RATE_LIMITER.limit({ key: `export_fail:${clientIp}` });
          if (!rl.success) return jsonResp({ error: "rate_limited" }, 429);
        }
        return jsonResp({ error: "unauthorized" }, 401);
      }
      const provided = auth.slice(7).trim();
      const [expHash, provHash] = await Promise.all([sha256Hex(expectedToken), sha256Hex(provided)]);
      if (!timingSafeHexEqual(expHash, provHash)) {
        if (env.RATE_LIMITER) {
          const rl = await env.RATE_LIMITER.limit({ key: `export_fail:${clientIp}` });
          if (!rl.success) return jsonResp({ error: "rate_limited" }, 429);
        }
        return jsonResp({ error: "forbidden" }, 403);
      }

      if (url.pathname === "/v1/export/checkpoint") {
        const body = await readBoundedText(request, 1024);
        let state;
        try {
          if (body.tooLarge) throw new Error("oversized");
          state = await exportCursor(expectedToken, null, body.text);
        } catch { return jsonResp({ error: "invalid_cursor" }, 400); }
        if (state.snapshot_week !== isoWeekNow() || !state.complete || state.count < 1 || state.through_week <= state.after_week || state.through_week >= isoWeekNow()) {
          return jsonResp({ error: "invalid_checkpoint" }, 400);
        }
        const res = await env.VWM_INTAKE_DB.prepare("UPDATE export_checkpoint SET through_week = ?1 WHERE id = 1 AND through_week = ?2 AND (SELECT revision FROM export_revision WHERE id = 1) = ?3")
          .bind(state.through_week, state.after_week, state.revision).run();
        if (res?.meta?.changes !== 1) return jsonResp({ error: "checkpoint_conflict" }, 409);
        return jsonResp({ status: "reserved" });
      }
      if ([...url.searchParams.keys()].some((key) => key !== "cursor") || url.searchParams.getAll("cursor").length > 1) {
        return jsonResp({ error: "invalid_export_parameters" }, 400);
      }
      let state;
      try {
        const cursor = url.searchParams.get("cursor");
        if (cursor === null) {
          const checkpoint = await env.VWM_INTAKE_DB.prepare("SELECT through_week FROM export_checkpoint WHERE id = 1").bind().first();
          if (!checkpoint || !/^[0-9]{4}-W[0-9]{2}$/.test(checkpoint.through_week)) throw new Error("missing checkpoint");
          const rev = await env.VWM_INTAKE_DB.prepare("SELECT revision FROM export_revision WHERE id = 1").bind().first();
          if (!Number.isSafeInteger(rev?.revision)) throw new Error("missing revision");
          state = newExportState(checkpoint.through_week, isoWeekNow(new Date(isoWeekStartSec() * 1000 - 1)), rev.revision, isoWeekNow());
        } else state = await exportCursor(expectedToken, null, cursor);
        if (state.complete || state.snapshot_week !== isoWeekNow()) throw new Error("complete or expired cursor");
        const rev = await env.VWM_INTAKE_DB.prepare("SELECT revision FROM export_revision WHERE id = 1").bind().first();
        if (rev?.revision !== state.revision) throw new Error("export changed");
      } catch {
        return jsonResp({ error: "invalid_cursor" }, 400);
      }
      const limit = 20;
      const res = await env.VWM_INTAKE_DB
        .prepare("SELECT rowid, contributor_id, received_week, first_received_week, expires_at, payload_json FROM submissions WHERE rowid > ?1 AND first_received_week > ?2 AND first_received_week <= ?3 ORDER BY rowid ASC LIMIT ?4")
        .bind(state.position, state.after_week, state.through_week, limit).all();
      const rawRows = Array.isArray(res?.results) ? res.results : [];
      const rows = await Promise.all(rawRows.filter((row) => Number(row.expires_at) > nowSec).map(async (row) => ({
        ephemeral_id: (await sha256Hex(`${state.salt}:${row.contributor_id}`)).slice(0, 32),
        received_week: row.received_week,
        first_received_week: row.first_received_week,
        payload_json: row.payload_json,
      })));
      const done = rawRows.length < limit;
      const position = rawRows.length ? Number(rawRows[rawRows.length - 1].rowid) : state.position;
      const nextState = { ...state, position, count: state.count + rows.length, complete: done };
      const cursor = await exportCursor(expectedToken, nextState);
      const review_revision = await sha256Hex(`${expectedToken}:review:${state.revision}:${state.after_week}:${state.through_week}`);
      return jsonResp({ rows, after_week: state.after_week, through_week: state.through_week, review_revision,
        next_cursor: done ? null : cursor, checkpoint_token: done ? cursor : null, done }, 200);
    }

    if (url.pathname === "/v1/summary" && request.method === "POST") {
      if (env.KILL_SWITCH === "true") return jsonResp({ status: "stop" }, 200);
      const secret = request.headers.get("X-VWM-Delete-Secret") || "";
      if (secret.length < 16 || secret.length > 128) return jsonResp({ error: "missing_delete_secret" }, 400);
      if (env.RATE_LIMITER) {
        const clientIp = request.headers.get("CF-Connecting-IP") || "unknown";
        const rl = await env.RATE_LIMITER.limit({ key: `post:${clientIp}` });
        if (!rl.success) return jsonResp({ error: "rate_limited" }, 429);
      }
      const { tooLarge, text } = await readBoundedText(request, maxBytes);
      if (tooLarge) return jsonResp({ error: "payload_too_large" }, 413);
      let payload;
      try {
        payload = JSON.parse(text);
      } catch {
        return jsonResp({ error: "invalid_json" }, 400);
      }
      const [ok, reason] = validatePayload(payload);
      if (!ok) return jsonResp({ error: reason }, 400);

      const secretHash = await sha256Hex(secret);
      const week = isoWeekNow();
      const weeks = Math.max(1, Math.round(ttl / (7 * 86400)));
      const expiresAt = isoWeekStartSec() + weeks * 7 * 86400;
      const cid = payload.contributor_id;
      const tombId = await sha256Hex(`vwm-delete-v1:${cid}`);
      const stored = { ...payload };
      delete stored.contributor_id;
      // A single SQL statement serializes the tombstone check with the write.
      // DELETE inserts its tombstone before deleting, in one D1 batch transaction.
      const results = await env.VWM_INTAKE_DB.batch([
        env.VWM_INTAKE_DB.prepare("INSERT OR IGNORE INTO contributor_first_seen (contributor_id, first_received_week) SELECT ?1, CASE WHEN EXISTS (SELECT 1 FROM legacy_contributors WHERE contributor_id = ?3) THEN '1970-W01' ELSE ?2 END WHERE NOT EXISTS (SELECT 1 FROM deleted_ids WHERE contributor_id IN (?1, ?3))").bind(tombId, week, cid),
        env.VWM_INTAKE_DB.prepare(
        "INSERT INTO submissions (contributor_id, secret_hash, received_week, first_received_week, expires_at, payload_json) " +
        "SELECT ?1, ?2, ?3, first_received_week, ?4, ?5 FROM contributor_first_seen WHERE contributor_id = ?6 AND NOT EXISTS (SELECT 1 FROM deleted_ids WHERE contributor_id IN (?6, ?1)) " +
        "ON CONFLICT(contributor_id) DO UPDATE SET received_week=excluded.received_week, expires_at=excluded.expires_at, payload_json=excluded.payload_json " +
        "WHERE submissions.secret_hash=excluded.secret_hash AND NOT EXISTS (SELECT 1 FROM deleted_ids WHERE contributor_id IN (?6, ?1))"
      ).bind(cid, secretHash, week, expiresAt, JSON.stringify(stored), tombId),
        env.VWM_INTAKE_DB.prepare("UPDATE export_revision SET revision = revision + 1 WHERE id = 1").bind(),
      ]);
      if (results?.[1]?.meta?.changes !== 1) {
        const existing = await env.VWM_INTAKE_DB.prepare("SELECT secret_hash FROM submissions WHERE contributor_id = ?1").bind(cid).first();
        return existing && !timingSafeHexEqual(existing.secret_hash, secretHash)
          ? jsonResp({ error: "forbidden" }, 403) : jsonResp({ error: "recently_deleted" }, 409);
      }
      return jsonResp({ status: "ok" }, 200);
    }

    const delMatch = url.pathname.match(/^\/v1\/summary\/([0-9a-f-]{36})$/);
    if (delMatch && request.method === "DELETE") {
      const cid = delMatch[1];
      if (!UUID_V4_RE.test(cid)) return jsonResp({ error: "invalid_contributor_id" }, 400);
      const secret = request.headers.get("X-VWM-Delete-Secret") || "";
      if (secret.length < 16 || secret.length > 128) return jsonResp({ error: "missing_delete_secret" }, 400);
      if (env.RATE_LIMITER) {
        const clientIp = request.headers.get("CF-Connecting-IP") || "unknown";
        const rl = await env.RATE_LIMITER.limit({ key: `del:${clientIp}` });
        if (!rl.success) return jsonResp({ error: "rate_limited" }, 429);
      }
      const tombId = await sha256Hex(`vwm-delete-v1:${cid}`);
      const existing = await env.VWM_INTAKE_DB
        .prepare("SELECT secret_hash FROM submissions WHERE contributor_id = ?1")
        .bind(cid)
        .first();
      if (!existing) {
        // A concurrent first POST may win the initial lookup; revoke it atomically
        // when it carries the same secret, and never permit a late replay.
        const absentHash = await sha256Hex(secret);
        await env.VWM_INTAKE_DB.batch([
          env.VWM_INTAKE_DB.prepare("UPDATE export_revision SET revision = revision + 1 WHERE id = 1").bind(),
          env.VWM_INTAKE_DB.prepare("INSERT OR IGNORE INTO deleted_ids (contributor_id, expires_at) SELECT ?1, ?2 WHERE NOT EXISTS (SELECT 1 FROM submissions WHERE contributor_id = ?3 AND secret_hash != ?4)").bind(tombId, 9007199254740991, cid, absentHash),
          env.VWM_INTAKE_DB.prepare("DELETE FROM submissions WHERE contributor_id = ?1 AND secret_hash = ?2").bind(cid, absentHash),
          env.VWM_INTAKE_DB.prepare("DELETE FROM contributor_first_seen WHERE contributor_id = ?1 AND EXISTS (SELECT 1 FROM deleted_ids WHERE contributor_id = ?1)").bind(tombId),
          env.VWM_INTAKE_DB.prepare("DELETE FROM legacy_contributors WHERE contributor_id = ?1 AND EXISTS (SELECT 1 FROM deleted_ids WHERE contributor_id = ?2)").bind(cid, tombId),
          env.VWM_INTAKE_DB.prepare("DELETE FROM deleted_ids WHERE contributor_id = ?1 AND EXISTS (SELECT 1 FROM deleted_ids WHERE contributor_id = ?2)").bind(cid, tombId),
        ]);
        return jsonResp({ status: "not_found" }, 404);
      }
      const secretHash = await sha256Hex(secret);
      if (!timingSafeHexEqual(existing.secret_hash, secretHash)) return jsonResp({ error: "forbidden" }, 403);
      await env.VWM_INTAKE_DB.batch([
        env.VWM_INTAKE_DB.prepare("UPDATE export_revision SET revision = revision + 1 WHERE id = 1").bind(),
        env.VWM_INTAKE_DB.prepare("INSERT OR REPLACE INTO deleted_ids (contributor_id, expires_at) VALUES (?1, ?2)").bind(tombId, 9007199254740991),
        env.VWM_INTAKE_DB.prepare("DELETE FROM submissions WHERE contributor_id = ?1").bind(cid),
        env.VWM_INTAKE_DB.prepare("DELETE FROM contributor_first_seen WHERE contributor_id = ?1").bind(tombId),
        env.VWM_INTAKE_DB.prepare("DELETE FROM legacy_contributors WHERE contributor_id = ?1").bind(cid),
        env.VWM_INTAKE_DB.prepare("DELETE FROM deleted_ids WHERE contributor_id = ?1").bind(cid),
      ]);
      return jsonResp({ status: "deleted" }, 200);
    }

    if (url.pathname === "/v1/health" && request.method === "GET") {
      return jsonResp({ status: "ok" }, 200);
    }

    return jsonResp({ error: "not_found" }, 404);
  },
};
