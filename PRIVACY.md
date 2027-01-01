# Privacy and optional data sharing

Vacuum Water Monitor stores its settings, tank history, prospective declarations, and
confirmed measurements locally in Home Assistant. Home Assistant backups include them.

**By default, nothing is sent.** Until an administrator explicitly chooses **Yes, share**,
zero outbound network requests are made. Older choices (`sharing_intro_choice` /
`learn_more` or `calibration_sharing`) never enable automatic submission.

## Data controller, legal basis, and processors

- **Controller / contact:** Maciej Siemiński (`https://github.com/MacSiem/ha-vacuum-water-monitor/issues` or contact listed on `https://macsiem.dev/privacy/vacuum-water-monitor/`).
- **Purpose:** Improve starting water-consumption estimates for robot vacuums and docks so new users get closer estimates before local calibration completes.
- **Legal basis:** Explicit opt-in consent (GDPR Art. 6(1)(a)), revocable at any time with one click in Settings.
- **Licence for published aggregates:** CC BY 4.0.
- **Processors / infrastructure:** Cloudflare Workers & D1 (thin temporary intake, `invocation_logs = false`, `persist = false`, no GitHub token, 6 tables / 2 expiry indexes, zero aggregation in Worker; the application packet excludes IP addresses and the VWM Worker neither stores them in D1 nor logs them itself; rate limiting helps prevent abuse. Cloudflare may process IP addresses and request paths, and its security mechanisms may include them in sampled logs) and GitHub (`MacSiem/vacuum-consumption-data`, daily GitHub Action streams paginated records with a per-export ephemeral SHA-256 pseudonym **strictly in memory** — zero raw files in git, artifacts, or logs — and can open a PR containing **aggregates only** with ≥ 5 distinct pseudonyms per cohort, banded counts, and differencing suppression. Each pseudonym is assigned to the closed ISO week of its first submission; a successful export reserves its closed-week range before a public branch is created, so the same pseudonym is not reused in a later published batch. Within the same consent the pseudonym can update its record but remains in its first cohort. Re-consent or deletion rotates it; a prior upload attempt blocks further contributions from that local robot entry. Loss of local state or a new entry can bypass that protection, so distinct pseudonyms are not guaranteed to be distinct physical robots).
- **No claim of full anonymity:** A random per-robot UUIDv4 (`contributor_id`) is a pseudonym. The records may indirectly identify a device; no account is required. Public results are aggregated.
- **Retention:** Intake records expire **52 ISO weeks from the start of the last update week** and are then removed by scheduled cleanup; the server expiry timestamp is rounded to the ISO week start (Monday 00:00 UTC) so exact upload times are never stored. A successful **Delete my data from the server** request removes the intake record, retains indefinitely in `deleted_ids` a SHA-256 hash of the pseudonymous ID, without the packet or delete secret, to prevent a late `POST` from resurrecting it, and rotates the local `contributor_id` and `delete_secret`. Withdrawing consent stops uploads but does not itself delete an existing server record. Use the separate deletion button and retry if it reports an error. When a record expires without deletion, a SHA-256 hash of the pseudonymous ID and its first receipt week remain indefinitely to preserve its export cohort; the hash is still pseudonymous. On successful deletion that cohort entry is removed, while the deletion hash remains. Withdrawal also moves any previously-sent credentials to a local delete-only list and rotates the active `contributor_id`, so re-granting consent always starts with a brand-new ID.
- **Consent versioning & data start:** Only tanks completed **after** consent is granted enter the summary packet. If the schema or consent text changes (`consent_version`), sharing pauses and the card asks the administrator again (current version: `2027-01-01.v3`).
- **Frequency & size limit:** At most once per week and only after a new tank cycle closes (including pre-learning/rejected cycles, which are explicitly tagged and excluded from rate estimation; HTTPS, short timeout, random delay, silent retry on network error). Maximum packet size is **48 KB** (`49152` bytes, sent compactly without extra whitespace); if a packet would exceed 48 KB, the client explicitly trims the oldest `tank_compositions` first and then the oldest `recent_tanks`, recording the dropped counts in `quality.trimmed_compositions_count` and `quality.trimmed_recent_tanks_count`. The server rejects any oversized packet with HTTP `413`.
- **Kill switch:** If the intake server returns `{"status": "stop"}`, the integration pauses uploads automatically (and re-probes weekly).
- **User rights:** Access (exact packet preview in Settings and debug log), withdrawal (one click in Settings), erasure (**Delete my data from the server**), and public correction/withdrawal requests on GitHub. Note that withdrawing cannot revoke CC BY 4.0 copies of already-published aggregate tables.

## Allowlisted fields sent after opt-in

| Group | Field | Description / rounding |
|---|---|---|
| Envelope | `schema_version`, `licence`, `consent_version`, `contributor_id` | Fixed `1`, `CC-BY-4.0`, consent version, random UUIDv4 per robot (rotated on withdrawal/delete) |
| `robot` | `model_id`, `family`, `dock_variant`, `dock_features`, `integration_id`, `integration_version`, `firmware_version`, `app_version`, `mop_system`, `tracked_reservoir`, `capacity_ml`, `capacity_basis`, `capacity_source` | Exact catalog ID (or strict vendor pattern, else `unknown`), station type & booleans (`plumbed`, `hot_wash`, `detergent_auto`), adapter (all supported HA/HACS integrations), strict numeric firmware/versions, mop system, reservoir, capacity rounded to **10 ml** (**100 ml** for user-entered capacity), `nominal_capacity` or `measured`, and `capacity_source` (`catalog` / `user` / `sensor` / `unknown`) |
| `buckets[]` | `settings`, `mixed_settings` | 14 allowlisted axes (`water_level`, `route`, `passes`, `cleaning_mode`, `wash_frequency`, `wash_mode`, `wash_temperature`, `suction_level`, `carpet_policy`, `task_scope`, `adaptive_mode`, `detergent_mode`, `wash_area_threshold_m2`, `wash_time_threshold_min`). Unknown values map to `"other"` with only the field name logged in `quality.unmapped_setting_fields` |
| `buckets[]` | `usage_ml_per_m2`, `usage_ml_per_min`, `assumed_wash_ml_per_wash`, `base_rate_ml_per_m2`, `learned_factor`, `tank_count`, `spread_percent`, `post_learn_error_percent` | Aggregated rates distinguishing **assumed** wash volume (`assumed_wash_ml_per_wash`) from measured water (`spread_percent` is P90−P10 dispersion of signed error %) |
| `buckets[]` | `total_area_m2_rounded`, `total_duration_min_rounded`, `cleaning_run_count`, `tank_water_target_ml_rounded`, `predicted_water_ml_rounded`, `wash_count_completed`, `wash_count_failed`, `assumed_wash_water_ml_rounded`, `measured_water_ml_rounded`, `other_dock_water_ml_rounded` | Rounded to **10 m²**, **10 min**, and **100 ml**; no individual runs. Target tank water (`tank_water_target_ml_rounded`), forecast (`predicted_water_ml_rounded`), assumed wash water, sensor-measured water, and other dock uses are strictly separated |
| `buckets[]` | `measurement_source`, `run_mode`, `full_sources`, `empty_sources`, `uncertain_cycle_share` | Source (`real_sensor`, `measured_volume`, `nominal_capacity`, `unconfirmed_repeatability`, `unlearned`), mode (`simultaneous`, `sequential`, `mixed`), signal counts, share of unconfirmed repeatability cycles |
| `tank_compositions[]` | `tank_water_target_ml_rounded`, `predicted_water_ml_rounded`, `measured_water_ml_rounded`, `other_dock_water_ml_rounded`, `tank_status`, `measurement_source`, `run_mode`, `session_count`, `components[]` (`merged_other` flag) | Included **only for multi-run mixed tanks (`session_count >= 2`)** so the aggregator can separate per-setting `ml/m²` and `ml/wash` via robust regression. Single-run tanks appear only in totals. All component values rounded to **10 m²**, **10 min**, and **100 ml**; when more than 12 combos occur in one tank, the smallest tail entries are merged into a 12th entry flagged `merged_other: true` (excluded from mixed-tank regression). Records including rare features are temporarily read by GitHub Action; published aggregates require at least 5 distinct pseudonyms (not necessarily distinct physical robots) |
| `recent_tanks[]` | `tank_status`, `rejection_reason`, `mixed_settings`, `measurement_source`, `run_mode`, rounded water/area/duration, wash counts | Bounded window (max 24, **multi-run tanks `session_count >= 2` only**, sorted by content rather than time) including `unconfirmed_assumed_full`, `pre_learning`, and `rejected` tanks |
| `cumulative` | `tanks_total`, `tanks_accepted`, `tanks_unconfirmed_learned`, `tanks_unconfirmed_assumed_full`, `tanks_pre_learning`, `tanks_rejected`, `total_area_m2_rounded`, `total_duration_min_rounded`, `total_cleaning_runs`, `wash_count_completed`, `wash_count_failed`, rounded target/predicted/assumed-wash/measured/other-dock water | Monotonic lifetime ledger kept from consent onward so nothing is lost when `calibration_history` rotates past 12 entries |
| `quality` | `uncertain_cycle_share`, `rejection_reasons`, `unmapped_setting_fields`, `trimmed_compositions_count`, `trimmed_recent_tanks_count` | Allowlisted rejection reason counters, names (never values) of setting axes whose value mapped to `"other"`, and explicit counters when oldest compositions/recent tanks are trimmed to fit the 48 KB limit |

**Never sent:** names, entity IDs, HA installation or device IDs, serial numbers, MAC/IP addresses, accounts, rooms, maps, hours, daily dates, event order, timezone, country, individual cleaning runs, or free text. `delete_secret` never leaves Home Assistant except in the `X-VWM-Delete-Secret` header for authenticated overwrite/deletion.

## Sample packet

```json
{
  "schema_version": 1,
  "licence": "CC-BY-4.0",
  "consent_version": "2027-01-01.v3",
  "contributor_id": "00000000-0000-4000-8000-000000000000",
  "robot": {
    "model_id": "dreame_x50_ultra",
    "family": "dreame",
    "dock_variant": "tank",
    "dock_features": {
      "plumbed": false,
      "hot_wash": true,
      "detergent_auto": true
    },
    "integration_id": "dreame_vacuum",
    "integration_version": "2.0.1",
    "firmware_version": "4.3.9",
    "app_version": "5.20.0",
    "mop_system": "rotating_pads",
    "tracked_reservoir": "dock_clean",
    "capacity_ml": 4500,
    "capacity_basis": "nominal_capacity",
    "capacity_source": "catalog"
  },
  "buckets": [
    {
      "settings": {
        "adaptive_mode": "off",
        "carpet_policy": "lift",
        "cleaning_mode": "vac_and_mop",
        "detergent_mode": "auto",
        "passes": "1",
        "route": "standard",
        "suction_level": "standard",
        "task_scope": "full",
        "wash_area_threshold_m2": "15",
        "wash_frequency": "by_area",
        "wash_mode": "standard",
        "wash_temperature": "hot",
        "wash_time_threshold_min": null,
        "water_level": "medium"
      },
      "mixed_settings": false,
      "usage_ml_per_m2": 10.5,
      "usage_ml_per_min": null,
      "assumed_wash_ml_per_wash": 120.0,
      "base_rate_ml_per_m2": 7.0,
      "learned_factor": 1.5,
      "tank_count": 6,
      "spread_percent": 6.0,
      "post_learn_error_percent": 4.0,
      "total_area_m2_rounded": 120,
      "total_duration_min_rounded": 160,
      "cleaning_run_count": 6,
      "tank_water_target_ml_rounded": 4300,
      "predicted_water_ml_rounded": 4200,
      "wash_count_completed": 12,
      "wash_count_failed": 0,
      "assumed_wash_water_ml_rounded": 1400,
      "measured_water_ml_rounded": 0,
      "other_dock_water_ml_rounded": 0,
      "measurement_source": "nominal_capacity",
      "run_mode": "simultaneous",
      "full_sources": { "hardware_pair": 6 },
      "empty_sources": { "dock_alarm": 1 },
      "uncertain_cycle_share": 0.0
    }
  ],
  "tank_compositions": [],
  "recent_tanks": [
    {
      "tank_status": "accepted",
      "rejection_reason": null,
      "mixed_settings": false,
      "measurement_source": "nominal_capacity",
      "run_mode": "simultaneous",
      "tank_water_target_ml_rounded": 4300,
      "predicted_water_ml_rounded": 4200,
      "measured_water_ml_rounded": 0,
      "area_m2_rounded": 120,
      "duration_min_rounded": 160,
      "wash_count_completed": 12,
      "wash_count_failed": 0
    }
  ],
  "cumulative": {
    "tanks_total": 6,
    "tanks_accepted": 6,
    "tanks_unconfirmed_learned": 0,
    "tanks_unconfirmed_assumed_full": 0,
    "tanks_pre_learning": 0,
    "tanks_rejected": 0,
    "total_area_m2_rounded": 120,
    "total_duration_min_rounded": 160,
    "total_cleaning_runs": 6,
    "wash_count_completed": 12,
    "wash_count_failed": 0,
    "tank_water_target_ml_rounded": 4300,
    "predicted_water_ml_rounded": 4200,
    "assumed_wash_water_ml_rounded": 1400,
    "measured_water_ml_rounded": 0,
    "other_dock_water_ml_rounded": 0
  },
  "quality": {
    "uncertain_cycle_share": 0.0,
    "rejection_reasons": {},
    "unmapped_setting_fields": [],
    "trimmed_compositions_count": 0,
    "trimmed_recent_tanks_count": 0
  }
}
```

## Optional manual confirmed-measurement export

The existing manual export in Settings (`Share a confirmed measurement (optional)`) stays
available: selecting a saved physical measurement, reviewing its exact JSON, consenting
under CC BY 4.0, downloading it, and submitting it manually on GitHub. Nothing in that
flow uploads automatically, and it is completely separate from the opt-in shared database above.

## Local dashboard backups and browser preferences

Administrator dashboard placement stores complete before/after dashboard configurations,
the dashboard path, creating Home Assistant user ID, and an absolute creation timestamp
in Home Assistant Store (`ha_vacuum_water_monitor.dashboard_backups`). These snapshots
stay local, are included in Home Assistant backups, and are limited to the administrator
who created them. The newest backup of every dashboard is always kept, plus the ten
newest others. Browser local storage keeps only display preferences (active tab/device,
help expansion, dismissal of the optional support link).
