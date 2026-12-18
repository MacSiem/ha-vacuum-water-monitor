# Integration signal contracts

Vacuum Water Monitor does not infer telemetry from localized entity names. Each automatic
adapter is a versioned contract over Home Assistant entity-registry `translation_key`
values, documented vacuum attributes, or Valetudo's canonical MQTT discovery keys. Signals
must belong to the same Home Assistant device as the vacuum. Automatic cross-device dock
discovery accepts only one unambiguous Roborock dock with the same manufacturer, model prefix
and config entry. A confirmed same-robot Matter/native link may also share the Matter
programme; it never transfers a second robot's water balance or counters.

HA 2026.8+ can split an older shared registry device into entries for individual config
entries. Its `composite_device_id` preserves the previous registry identity; it is not a
model-name guess. An explicit distinct decision still separates the robots. Entity-ID
renames can be reconciled from a live registry event or a previously saved registry identity;
older history with no saved identity cannot be matched automatically. Destination conflicts
leave both banks untouched. Historical measurement provenance is not rewritten.

The accounting gate is deliberately strict:

1. Home Assistant must report an active cleaning state.
2. The adapter must provide an applicable mop input: a mop/combined cleaning programme,
   an active mop control, or an attached mop/water tank when that adapter permits it.
   A selected programme or attachment is not a physical measurement of wet operation.
3. A model/user calibration, or a qualified private nominal time estimate, must provide a rate for the signal axis actually exposed.
4. An explicit same-reservoir mL/L volume sensor is authoritative. Otherwise area is
   preferred and separately calibrated duration/active time is second. An unavailable
   configured duration counter never becomes wall time. Explicit unknown units fail closed.

## Implemented adapters

| Adapter | Activity/status contract | Area and duration | Mop gate and rate axis | Water/tank anchors | Behaviour when incomplete |
|---|---|---|---|---|---|
| Roborock | `vacuum` activity plus `status`/`a01_status`/`q7_status` and `in_cleaning`. Raw mopping, zoned/segment and mop-wash states are classified separately. | `cleaning_area` in m²; `cleaning_time` in seconds. | `cleaning_mode`, `mop_mode`/`cleaning_route`, `mop_intensity`/`water_box_mode`/`water_flow`, `mop_attached`, `water_box_attached`. | `water_shortage` is a debounced threshold. `clean_box_empty` is not a volume anchor because Core conflates empty and not-installed; its short on→off pulse with the lid open is refill evidence (tank taken out). `dirty_box_full` alone marks dirty-tank service, not a refill. `clean_fluid_empty` is the detergent cartridge and is never read as clean water. | No automatic dose without mop evidence and an explicit model/user rate. |
| Matter RVC | `operational_state`: stopped, running, paused, error, seeking charger, charging or docked. | No standard cleaning-area or duration counter. | `clean_mode` is a selected programme used as an estimation input, not evidence of the physical wet phase or measured water flow. Labels are device-supplied; an unknown/localized label or vacuum-then-mop plan does not identify the current phase. | `operational_error` needs a verified same-reservoir contract. A generic robot empty error cannot anchor an inferred station clean-water tank; missing/lid-open/dirty states never mean consumed clean water. | With known capacity and a supported mode, three compatible confirmed full-to-empty tanks can qualify private nominal ml/min. Before then the coefficient stays unknown. A full confirmation alone supplies no rate, and no cross-model coefficient is imported. |
| Ecovacs | Normalized `vacuum` activity. `station_state` is kept separate from robot activity. | `stats_area` in m²; `stats_time` in seconds. | `work_mode`, `water_amount` (select or model-specific number), `water_mop_attached`. | `station_state` is not a volume reading; only an explicit mop-wash state can trigger one profile-estimated wash cycle. Generic error remains diagnostic. | Numeric water controls are normalized from their own HA min/max, not a global scale. |
| iRobot Roomba/Braava | Normalized `vacuum` activity derived from the mission phase. | `cleaned_area` vacuum attribute: m² on metric HA and ft² on imperial HA; `cleaning_time` in minutes. | `fan_speed` contains Braava behaviour and spray amount; `tank_present` is an attachment gate. | `tank_level` and `dock_tank_level` are discovered percentages but remain non-authoritative until a model profile confirms clean/dirty semantics. | Unknown tank semantics never overwrite the estimate. |
| SmartThings | Normalized `vacuum` activity. | No standard same-device area/duration contract used by this adapter. | `robot_cleaner_cleaning_type` and `robot_cleaner_water_spray_level`; low through high spray values are intensity bands, not volume or percent. | None considered authoritative. | Needs a calibrated/model time rate and affirmative mop/combined mode. |
| TapoVac-ADV (`tapo_rv30`) | Native status code and vacuum state. | `clean_area` and `clean_time_min` vacuum attributes, with verified m² unit. | Water level is an intensity setting; mop attachment does not establish the physical phase. A confirmed same-robot Matter programme can supply intent. | None confirmed as a water-volume reading. | No dose without a supported mode and an applicable measured or qualified rate. See [TapoVac](tapovac.md). |
| Xiaomi Miio | Normalized `vacuum` activity. | `clean_area` in m²; `clean_time` in seconds. | `is_water_box_carriage_attached`, `is_water_box_attached`, `water_tank_detached`. | `is_water_shortage`/`no_water` are debounced threshold signals. | The generic Xiaomi Miio `water_level` sensor is intentionally excluded: in HA Core it belongs to non-vacuum device families such as humidifiers. |
| Xiaomi Home / Xiaomi MIoT | Exact canonical MIoT property identifiers, scoped to the same device. | Cleaning area and time properties, with their actual HA units; lifetime statistics are excluded. | Sweep/mop mode, water-output setting, mop and tank attachment where exposed. | Fresh and dirty station tank properties remain separate. | Property availability and enum meanings depend on model and upstream version; unknown signals do not become volume. |
| TP-Link | Normalized `vacuum` activity. | `clean_area` uses the entity's HA area unit; `clean_time` is normalized from the entity unit (native seconds). | Current HA Core does not publish python-kasa's mop attachment/water-level features as vacuum entities. | Generic TP-Link `water_alert` belongs to leak sensors and is never reused as vacuum telemetry. | Area/time can be used only with an explicit user-provided mop gate and rate, or when the same robot is exposed through Matter with a usable clean mode. |
| Dreame Vacuum (custom) | `state` is preferred over `status`, then `task_status`; `state` uniquely includes washing and returning-to-wash. Sweeping, mopping and combined states are distinct. | `cleaned_area` in m²; `cleaning_time` in minutes in the custom integration. | `cleaning_mode`, `water_volume`/`mop_pad_humidity`, `mop_pad`, `water_tank`. `sweeping` explicitly disables dosing even with a tank installed. | `self_wash_base_status`; exact `washing` is a wash sequence. Adding-water/drying/returning are not mop-wash volume by themselves. | Exact registry bindings survive temporary `unavailable`, because Dreame dynamically disables controls during some operations. Runtime use still fails closed while unavailable. |
| Valetudo MQTT | Canonical retained `status`/`robot_state`; dock status is separate. | `current_statistics_area` is cm² and is divided by 10,000; `current_statistics_time` is seconds. | `mode`/`operation_mode`, `water`/`water_grade`/`water_usage_control`, `mop`, `watertank`. | Fresh-water `empty` is exact; `missing` means absent hardware. Waste-water full is not clean-water consumption. | Only canonical Valetudo MQTT discovery names may use the documented original-name fallback. |

## Home Assistant vacuum integrations without an automatic water contract

Home Assistant also ships vacuum platforms such as LG ThinQ, Miele, Neato, Shark IQ,
SwitchBot/Cloud, Tuya, generic MQTT and Template. Their normalized vacuum activity is useful
for a dashboard, but it is not proof that water is being consumed. Unless the user explicitly
maps a same-device mop mode/attachment signal and has an applicable rate (including separately qualified private nominal time learning), these platforms
remain manual-only. A generic `cleaning` state, manufacturer name, leak sensor, coffee-machine
water warning, or a similarly named entity on another device is never accepted.

Dock status follows the same rule: only explicit mop-wash states count a wash cycle.
Generic station `cleaning` is deliberately excluded because it can describe dust emptying or
station maintenance. Likewise, a dock `water_shortage` error is a debounced low-water threshold,
not an exact-empty measurement.

## Wash controls and verification supplement — 18 October 2026

A return-to-wash state is transit, including Roborock `going_to_wash_the_mop` and Dreame `back_to_dock_washing_duster`. An aborted return does not consume a wash estimate. Explicit washing, drying and independent wash operations remain distinct.

Dreame wash context binds `washing_mode` / `mop_wash_level`, `self_clean_frequency` / `mop_clean_frequency`, `water_temperature` and separate `self_clean_area` / `self_clean_time` number thresholds. `self_clean_value` is not an entity translation key. Type and thresholds are retained together when checking calibration applicability; none of these controls establishes a physical water volume.

The changed roles were checked against [HA Core 2026.10.2 Matter sensors](https://github.com/home-assistant/core/blob/2026.10.2/homeassistant/components/matter/sensor.py) and Dreame commit [f5b8472 selects](https://github.com/Tasshack/dreame-vacuum/blob/f5b8472b8e2e4bb3dff7bc2a81a5fd594eca9585/custom_components/dreame_vacuum/select.py) / [numbers](https://github.com/Tasshack/dreame-vacuum/blob/f5b8472b8e2e4bb3dff7bc2a81a5fd594eca9585/custom_components/dreame_vacuum/number.py). The older inventory below keeps its dated scope. Registry-shaped fixtures and the isolated eleven-adapter HA run establish these software contracts, not hardware compatibility or water-volume accuracy for every model.

## Units and reset handling

- Area values are normalized from the current HA entity unit: m², cm² and ft² are supported.
- Duration values are normalized from seconds, minutes or hours.
- Counter decreases start a new baseline; they never create a negative dose.
- Missing/unavailable samples create a gap. The first sample after a gap only re-establishes
  the baseline, preventing a catch-up spike.
- A large one-minute area jump is rejected by the configurable anomaly ceiling.

## Primary sources

- [Home Assistant Roborock sensors](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/roborock/sensor.py), [selects](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/roborock/select.py), and [binary sensors](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/roborock/binary_sensor.py)
- [python-roborock state codes](https://github.com/Python-roborock/python-roborock/blob/main/roborock/data/v1/v1_code_mappings.py)
- [Home Assistant Matter RVC vacuum](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/matter/vacuum.py), [sensors](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/matter/sensor.py), and [clean-mode select](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/matter/select.py)
- [Home Assistant Ecovacs sensors](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/ecovacs/sensor.py), [selects](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/ecovacs/select.py), [numbers](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/ecovacs/number.py), and [binary sensors](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/ecovacs/binary_sensor.py)
- [Home Assistant Roomba/Braava vacuum attributes](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/roomba/vacuum.py) and [tank sensors](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/roomba/sensor.py)
- [Home Assistant SmartThings vacuum selects](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/smartthings/select.py)
- [Home Assistant Xiaomi Miio vacuum sensors](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/xiaomi_miio/sensor.py) and [binary sensors](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/xiaomi_miio/binary_sensor.py)
- [Home Assistant TP-Link vacuum sensors](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/tplink/sensor.py) and [generic binary sensors](https://github.com/home-assistant/core/blob/2026.9.0/homeassistant/components/tplink/binary_sensor.py)
- [Dreame Vacuum entity reference](https://github.com/Tasshack/dreame-vacuum/blob/master/docs/entities.md) and [state enums](https://github.com/Tasshack/dreame-vacuum/blob/master/custom_components/dreame_vacuum/dreame/types.py)
- [Valetudo MQTT integration](https://valetudo.cloud/pages/integrations/mqtt/)

When an upstream integration changes one of these contracts, update the adapter and add a
registry-shaped regression fixture before enabling the new signal in automatic accounting.

## Dated verification boundary

[Machine-readable integration coverage](integration-coverage.json) inventories all 19
HA Core 2026.9.0 vacuum platforms plus the four reviewed custom surfaces. Eleven automatic
adapters have synthetic registry-shaped fixtures; zero have privately captured Diagnostics
committed here. Xiaomi Home is manufacturer-maintained custom code, Xiaomi Miio is HA Core,
Xiaomi MIoT and Dreame Vacuum are community custom code, and Valetudo is an optional local
MQTT surface. Prefer Core whenever it supplies equivalent data; custom surfaces are for
otherwise absent canonical properties/capabilities. Minimum-version and firmware coverage
remain unknown where not established by a source; mutable custom upstreams need rechecking.

Refill semantics are explicit: a cleared empty/shortage sensor is not full volume. A
same-reservoir anchor and measured threshold are required for learned correction;
`refill_on_clear` is opt-in only with a verified full-refill contract. `calibration_scope`
separates whole-cycle measurements from floor-only plus independent wash measurement.
# Additional setting contracts reviewed 2026-09-05

Source revision: Home Assistant Core `93ecba49bd35ee65d12596d3d7f28863a63dd8fe`.
This development snapshot does not certify an installed HA version or every model.

- Roborock B01/Q7 `select.cleaning_route` uses the device clean-path mapping;
  V1 `mop_mode` is a separate route selector. Discovery now binds the former as
  `route_entity`, preserving the existing V1 binding. [Source](https://github.com/home-assistant/core/blob/93ecba49bd35ee65d12596d3d7f28863a63dd8fe/homeassistant/components/roborock/select.py).
- Ecovacs `number.clean_count` is a capability-dependent 1–4 repeat setting,
  disabled by default. Discovery binds an enabled same-device entity as `passes_entity`.
  It is a requested count, not proof of completed passes. [Source](https://github.com/home-assistant/core/blob/93ecba49bd35ee65d12596d3d7f28863a63dd8fe/homeassistant/components/ecovacs/number.py).
- Both new roles require the expected entity domain and exact adapter key; changes
  enter the accounting context and rebaseline the crossing interval. Synthetic tests
  cover foreign/disabled/wrong-domain records. No setting is converted to water volume.

## Additional observed settings and current integration versions

The current adapter catalogue contains twelve integration families; the earlier eleven-adapter
run above retains its original, dated scope. Where a supported integration exposes controls
on the same robot, VWM keeps their selected values and numeric ranges as context for learning.
A selected setting is a proxy, not a measured water flow. A changing or unavailable setting
cannot qualify a continuous full-to-empty learning sample. Previously learned contexts remain
in history; they are not silently transferred to a newly observed setting contract.

Dreame Vacuum's wetness level, wash controls, route, adaptive options and maintenance controls
are observed independently when their exact same-device entities exist. Its clean and dirty
tank status entities are diagnostic: installation, drainage or a cleared status does not prove
a full tank. Core 2026.11 Ecovacs may expose `mop_wash_interval` and `efficiency_mode`, and
Roborock may expose `cleaning_cycles`; these settings do not multiply a reported area.
Matter `current_phase` is diagnostic when present; its labels alone do not prove wet operation.

TapoVac-ADV 7.7 can expose a same-entry `status` and `clean_area` sensor. The status labels
are classified explicitly; mapping, remote control and travel are not floor-mopping exposure.
The area sensor must provide a recognized unit, and no raw-area fallback is used when this
contract is active. Older ADV versions retain the legacy `status_code` and metric-unit gate.
None of these contracts establishes the presence of an entity on every model or firmware.

## T90 Pro Omni k2iwaq evidence boundary — 25 November 2026

[Deebot client issue 2027](https://github.com/DeebotUniverse/client.py/issues/2027) reports firmware 1.103.0 rejecting older clean/state commands; an independent report in that thread describes a mid-job station visit shown as docked despite an ongoing job. It contains raw `onWorkState` examples including station `washing`, but this is not evidence that this model exposes an HA `station_state` entity or that its state survives the client mapping. [Issue 2028](https://github.com/DeebotUniverse/client.py/issues/2028) reports a client parser error for app wash-setting messages without `interval` on the same firmware and client 18.7.0. Neither report is proof that the current installed client is fixed or that raw values map to HA entities.

The existing Core [station sensor](https://github.com/home-assistant/core/blob/2026.11.3/homeassistant/components/ecovacs/sensor.py) and [mop wash interval number](https://github.com/home-assistant/core/blob/2026.11.3/homeassistant/components/ecovacs/number.py) are capability-dependent; their presence, units and semantics on the reporter's unit need a sanitized HA registry/state capture. No new binding or consumption rate follows from the raw protocol observations. A selected wash interval is context, not a measured wash or proof of completion. Since 5.15.0 the model uses the labelled roller class prior (±50 %), as other roller robots do; it is a generic starting estimate, not a rate derived from these observations, and because the running phase of "mop after vacuum" is not reported, from 5.16.1 such a run charges all cleaned floor as mopped, labelled and excluded from learning. From 5.17.0 a `washing_mop` station state after cleaned area, followed by more area, marks the end of the vacuum phase (`phase_detection`); only the floor after it is charged, and a run without it stays the labelled estimate.
