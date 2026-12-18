# Runtime consumption and private calibration — 2026-09-05

The application now has a consumption resolver separate from the capacity/model resolver.
The pinned snapshot still contains **zero approved profiles**. Synthetic tests establish
code behavior, not firmware compatibility, completeness or physical accuracy.

This strict dataset resolver is separate from the live catalog's labelled class/model
priors. The latter can estimate floor use for a mapped mopping robot even when the shared
dataset has no approved empirical profile. Its basis and provisional uncertainty stay
visible; missing or unrecognized water-output settings stop accounting rather than being
silently treated as a medium setting. Neither path proves real-device accuracy.

## Applicability and precedence

`profiles.resolve_consumption_profile(context, signals, calibration, dataset)` returns
source, method, coefficient/unit, profile/evidence IDs, dataset revision, validation
metrics and a reason. A configured physical volume sensor remains authoritative across
unavailable samples; a gap never silently selects a model estimate.

Next are compatible per-device measured calibrations, then an approved shared profile.
The shared profile needs its exact context, nonempty provenance, separate training and
validation cycles (at least 3 and 5), at least 3 devices, finite error metrics and an
applicable exposure range. Approved status alone is insufficient. Multiple compatible
profiles fail closed. No equivalence/fallback contract exists in dataset v1, so there is
no guessed nearest-model or middle-mode fallback in this resolver.

Context includes exact dataset model ID, SKU, dock variant, firmware, integration ID and
version, reservoir, action, and all 13 settings from the dataset contract. Null/unknown is
not a wildcard. Registry firmware overrides an older configured context. Bound setting
entities override configured context on every tick. Missing model/firmware/settings are
retained as explicit gaps in historical context, never filled retrospectively.

For v1 floor area/time profiles, the **charged increment**, not the cumulative robot
counter, must fall inside the profile's exposure domain. Unsupported or ambiguous
exposure produces unknown. A profile trained on complete cycles cannot automatically
be treated as an interval profile; dataset v2 must make this observation boundary explicit.

The legacy authored calibration UI remains available. Its manually declared rates do not
become a shared approved profile. New private measurements are stored separately, by
vacuum/history owner and exact context; changing settings does not delete older fits.

## Private measurement flow

History has a separate **Save private measurement** action. It requires measured refill
ml, instrument resolution, instrument, training/validation purpose, full-to-full bounds
and an uninterrupted cycle. The backend reselects the recorded timestamp under the
storage lock. A stale selection or duplicate cycle is rejected. A cycle cannot be both
training and holdout. Up to 200 samples per device are retained without silent eviction.

Only a cycle observed from zero area, with positive complete area and one unchanged
historical context, can fit. Three distinct measured cycles fit one total ml/m² dose.
This is a **private whole-cycle model**: it includes dock washes and is charged once at
completion, never as floor plus wash. A reset, unavailable interval, area anomaly,
firmware/settings change or refill during the cycle invalidates it. The profile applies
only inside the measured area range. Holdout cycles report observed error and never
change training coefficients. No error is a guaranteed bound or 95% confidence interval.

This private `area + whole_cycle` representation is deliberately **not** a dataset-v1
profile (v1 permits whole_cycle only with ml/cycle). It is not exported/imported as an
approved record. The schema-v2 handoff must resolve that distinction before portability.

The contribution preview remains a separate read-only numeric allowlist and download.
It does not upload data or save a calibration. Full public-context export remains gated
on reviewed public enum/model allowlists; private historical entity IDs are not exported.

## Reservoirs and completed actions

`reservoir_volume_sensors` may explicitly bind one numeric `sensor.*` per dock clean,
dock dirty, robot clean, robot dirty and detergent reservoir. Only mL/L is accepted.
A sensor assigned to two reservoirs is ambiguous. Missing values, unknown units, negative
values and measurements exceeding known capacity return unknown. These independent levels
are not summed into invented system consumption: dock-to-robot transfer is not two uses.
Plumbed installations have no fictional finite tank capacity or percentage.

A v1 approved wash-only profile additionally needs an explicitly bound
`wash_completed_sensor`: a monotonic **completed-action** counter. The increment must
be exactly one after observed actual washing, with continuous state and matching context.
Navigation to wash, a command, initial observation or ending a phase alone does not prove
completion. No integration has yet been automatically bound to this new counter role;
source/firmware contracts are required first. Tests use synthetic counters explicitly.
Tray cleaning, flush, internal refill and detergent actions require their own completed
contracts and reservoir semantics. They are not inferred from generic dock cleaning.

After an unaccounted interval, the aggregate remains unknown until a new full-refill
baseline or an authoritative physical volume reading. Numeric internal counters and
historical calibration are preserved, but are not presented as a complete water balance.

## Verification and remaining dependencies

Runtime regressions: `test_profile_selection.py`, `test_consumption_runtime.py`,
`test_local_measurements.py`, `test_measurement_websocket.py`, `test_reservoir_balance.py`
and the expanded discovery/calculation/storage tests. Both card copies are exercised by
`.github/sprint.cjs`. The synthetic harness covers phone width, themes, keyboard, readiness,
confirmation, success and failed acknowledgement. This is not a production HA deployment.

The frozen [dataset handoff](dataset-handoff-2026-09-05.md) owns full SKU/options/bindings,
profile observation boundaries, hybrid/component balance contracts and real evidence.
The shared [sprint ledger](app-sprint-ledger.json) retains unresolved criteria and owners.

## Portable v2 integration, 2026-09-05

V1 bundles remain importable as evidence-only snapshots; a v1 profile cannot
become an active shared rate. V2 shared profiles must pass empirical eligibility,
full record validation and measurement lineage checks. Personal calibration and
physical sensors do not depend on a supported shared dataset version.

The app's `accounting_v2.py` separates synthetic replay from live physical streams.
It preserves event identity across storage, rejects conflicting repeats, negative
intermediate volumes and unsupported detergent conversions, and records distinct
setting segments. Explicit external supply/drain never creates an inferred tank
percentage. Unknown or stale sources hide the balance, retaining a private
immutable journal for recovery from a complete source log. Raw journal and device
identity are omitted from public sensor attributes.

No live event source is approved: the source registry is empty. The received
fixture cannot activate this path. The exact app extension and required dataset
corrections are in `dataset-v2-followup-2026-09-05.md`. No physical accuracy claim
or synthetic rate promotion is implied by replay tests.

When an event stream is configured, its unavailable/unknown state also hides the main tank value. A known stream supplies the tracked physical volume but no inferred consumed volume or percentage; a direct volume sensor retains priority.

The reviewed V3 contract replaces the earlier provisional time representation
with Unix epoch milliseconds. Native live consumption also requires a second,
code-owned binding from the exact HA entity to the reviewed contract and complete
device identity. Both live registries remain empty. Full hashes, compatibility
rules and remaining evidence blockers are recorded in
`dataset-v3-integration-2026-09-05.md`.

### Automatic physical observation

An explicitly bound `water_volume_sensor` with matching `water_volume_reservoir` and `tracked_reservoir` can pair measured volume decrease with an explicitly unit-bearing area counter during a completely observed session starting at zero area. The bank is local, keyed by full context, reservoir and both source bindings. It fits **whole-session** reservoir draw per session area; a level difference cannot isolate a floor, transfer or wash dose. Three compatible observations qualify a median, and three compatible divergent observations are required to replace it. Refill or rising level, missing/invalid units, binding or context changes, counter reset/anomaly, an observation gap or a missing start boundary discard the open observation. Existing nominal and manually measured records remain separate.

`physical_learning_resolution` exposes status, measured basis, scope, reason, sample count, pending count and coefficient. The physical level remains authoritative for the live balance, including when it is unavailable. To use the fit after intentionally removing that binding, set `physical_learning_source_sensor` in the configured device to the exact former sensor entity, observe the binding removal, then confirm a full refill. Only a fully known matching context, same reservoir and area binding, and a completed session within the three-sample area domain qualify. The ordinary whole-cycle consumer charges the total once; it never treats the coefficient as an interval or individual-action dose. Existing personal and compatible approved public profiles take precedence. No configuration transition or refill is inferred from a sensor becoming unavailable. DIY external counters are projections and do not yet establish the required continuous same-reservoir observation contract. A measured source and repetition alone do not establish an independent physical error bound.

### Labelled active-time estimate (5.16)

When no area/duration counter, user time rate, physical level, distance rate or
TapoVac source applies and the resolved profile has a labelled class estimate per m²,
active mopping minutes are charged at `usage_ml_per_m2 × 1.2 m²/min`
(`estimation.time_prior_ml_per_minute`). Evidence is `labeled_estimate`, Diagnostics
reports `estimate_method: active_time_prior`, and the uncertainty band is at least
±75 % until the first accepted tank emptied after a full refill; from 5.17.0 the band is
then sized from the prequential errors of such tanks (`estimation.estimate_band`). Device calibration from an
empty boundary, a qualified nominal rate and user rates take precedence. A user rate
replaces the estimate, but a device correction learned from an empty tank still scales
it (`effective rate = user rate × calibration_factor`); the card names both. The estimate
never feeds nominal learning, which keeps observing exposure independently.

### Private nominal time learning (5.12)

For a robot such as Tapo over Matter that exposes a recognized mop-cleaning mode but no usable area/duration counter or calibrated time rate, a confirmed full tank starts private observation. An exact empty indication for the tracked reservoir, or **The tank is empty now**, completes the sample. Only observed active floor-mopping minutes contribute exposure; idle, vacuum-only and dock washing do not. Dock water nevertheless belongs to total tank depletion, so the result is a whole-cycle tank-depletion estimate per active mopping minute, not a measured floor flow.

Three consecutive compatible full-to-empty samples are needed before use, with maximum/minimum nominal rate no greater than 1.25. After activation, three consecutive mutually compatible divergent samples are required to replace the last accepted rate; a single outlier leaves it intact. The existing `nominal_time_resolution` diagnostic includes `reason` and `pending_count`, and candidates remain local across restarts. The replacement applies at the next confirmed full tank. This repeatability policy is not a physical error bound. Before qualification the private coefficient is not used. From 5.16 the labelled active-time estimate above charges the robot in the meantime when its profile has a labelled class estimate per m²; otherwise the remaining estimate stays unknown. Progress is visible in Diagnostics. The nominal rate uses the configured tank capacity and an explicit 5% assumed residual at empty; that residual is not a measured level. Independent physical accuracy is not established. A qualified rate is applied only from the next confirmed full tank, avoiding retroactive changes to recorded usage.

An unavailable signal, unsupported mode, active observation gap over 180 seconds, setting/capacity change or partial refill rejects the open sample. Completed compatible samples stay local and survive supported Home Assistant backups/restarts/upgrades. Data is never automatically uploaded or promoted into a community physical profile. Authored measured profiles and direct volume measurements retain priority. A full refill alone supplies no consumption rate. Matter labels are supplied by the device: unsupported/localized labels and a vacuum-then-mop plan do not prove the current mop phase.

Dreame exact controls use washing_mode/mop_wash_level, self_clean_frequency/mop_clean_frequency, water_temperature and separate self_clean_area/self_clean_time thresholds. Type and thresholds are preserved together for calibration applicability, without inventing water volumes. A return-to-wash state is transit: only observed washing starts a wash estimate. Existing class-prior wash quantities remain labelled estimates; this change does not establish separate physical pre-, mid-, final- or manual-wash doses.

Raw nominal sample banks are excluded from recorded live events. The bounded resolution summary remains available to the card and sensors; the full bank is local authenticated household state. Unexposed context fields stay unknown and repeatability does not establish physical accuracy or stability of hidden settings.

### Exposure replay limitation (24 November 2026)

The recorded 22–24 November replay reproduces refill, empty anchor and nominal
calibration, but one session's `exposure_complete` differs from the HA Store.
The replay applies recorded REST state events directly and a 60-second heartbeat;
HA subscribes to bound state changes through `EventTicker` and also schedules a
heartbeat. Session initialization depends on the observed area and event order,
and subsequent gaps can clear the flag. The available record does not establish
which HA callback order or intermediate states produced that session: attributing
this discrepancy to scheduling alone would be speculation. Reproduction requires
the ordered HA callback/state snapshots around the start and gaps of that session,
or an equivalent HA event-loop replay with those snapshots. The historical Core
log is not available, so the existing replay is not proof of exposure parity.

Forecast completion follows the explicit statuses available in the runtime: a
recorded error, stop or cancellation during a session excludes it even if the
robot subsequently docks; an idle timeout and an active empty alarm also exclude
it. `completed` is affirmative when reported. A plain dock/charging state does
not distinguish a completed task from a cancelled return on every integration;
when no explicit interruption was observed the current compatibility behavior
accepts it, so that case is not proof of full completion. Historical entries
without a completion flag retain their legacy interpretation.
