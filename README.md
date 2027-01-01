# Vacuum Water Monitor

![Vacuum Water Monitor — water tank level card](banner.png)


<!-- marketing-gallery -->
<p align="center">
  <a href="docs/screenshots/marketing/showcase-01.jpg"><img src="docs/screenshots/marketing/showcase-01-800.jpg" alt="Water left, at a glance" width="400"></a>
  <a href="docs/screenshots/marketing/showcase-02.jpg"><img src="docs/screenshots/marketing/showcase-02-800.jpg" alt="Water use over time" width="400"></a><br>
  <a href="docs/screenshots/marketing/showcase-03.jpg"><img src="docs/screenshots/marketing/showcase-03-800.jpg" alt="Refill before it runs dry" width="400"></a>
  <a href="docs/screenshots/marketing/showcase-04.jpg"><img src="docs/screenshots/marketing/showcase-04-800.jpg" alt="Maintenance on schedule" width="400"></a>
</p>
<!-- /marketing-gallery -->

Track how much water is left in your robot vacuum's mop water tank — and get refill
reminders — without any extra hardware. The integration estimates water usage from what
your vacuum already reports to Home Assistant (machine states, cleaned area, duration,
mode and tank alerts) and exposes
it as sensors plus a bundled dashboard card.

[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2025.1+-blue.svg?logo=homeassistant)](https://www.home-assistant.io/) [![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE) [![Version](https://img.shields.io/github/v/release/MacSiem/ha-vacuum-water-monitor)](https://github.com/MacSiem/ha-vacuum-water-monitor/releases)

Home Assistant restarts preserve a complete balance after an observed completed cleaning/wash session. Interruptions during active cleaning or washing still require continuous evidence; unchanged floor area alone cannot prove that no water was used for washing. An already incomplete balance keeps its recorded reason and is not silently repaired by an update.

## Notifications

Nothing to set up: after installation each robot gets a **Home Assistant notification** when
the water runs low (warning threshold, on the cautious level), again when it is very low
(critical threshold) and when the tank is empty. Each comes once per tank and is removed after
a refill; a restart or a briefly unavailable robot never repeats it. Notifications, Repairs,
setup and entity names follow Home Assistant's language in English, Polish and Italian (other
languages read English); so does the card.

To get it on your phone: card → **Settings → Notifications** → tick your phone (any phone with
the Home Assistant app, `notify.mobile_app_…`) → **Save notifications**. **Send a test** checks it.
In the same place you can switch each event off. The
[refill-reminder blueprint](blueprints/automation/ha_vacuum_water_monitor/refill_reminder.yaml)
remains for your own actions.

**PL:** Powiadomienia działają od razu po instalacji (powiadomienie w Home Assistant: niski
poziom, bardzo niski, pusty zbiornik — raz na zbiornik). Telefon: karta → **Ustawienia →
Powiadomienia** → zaznacz telefon → **Zapisz powiadomienia**; **Wyślij test** sprawdza.

## Dirty-water tank

Some docks have a second tank that collects the dirty water after mopping. Nothing changes for
robots without one.

- **The robot reports it** (Roborock, and Dreame, Xiaomi or Valetudo when their integration has
  such a sensor): the card shows what the robot says, for example "Full: empty it". Nothing is
  estimated.
- **The robot does not report it** (for example Ecovacs, which only sends an error once the tank is
  already full): the card shows an **estimate**, always marked as one. It adds up the clean water
  used since you last pressed **Emptied**. Some water dries on the floor, so there is usually
  less in the tank than shown.

How to use the estimate: empty the tank, press **Emptied** on the card (you can undo it for
30 seconds), on the robot's device page, or with the
`ha_vacuum_water_monitor.mark_dirty_tank_emptied` action. If the model database does not know the
tank's size, enter it in **Settings → Model and capacity → Dirty-water tank**; until then nothing is
estimated. You get one notification when the tank is almost full and one when it is full; both can
be switched off in **Settings → Notifications**. For your own automations use the *Dirty-water tank*
sensor (`ok`, `nearly_full`, `full`, `full_or_missing`, `missing`).

**PL:** Jeśli robot sam zgłasza pełny zbiornik brudnej wody, karta pokazuje to wprost. Jeśli nie,
pokazuje szacunek z wody zużytej od ostatniego naciśnięcia **Opróżniony** (karta, strona urządzenia
albo akcja). Pojemność z bazy modeli lub wpisana w **Ustawienia → Model i pojemność**.

## Installation

1. In Home Assistant 2026.11 and later, open [Marketplace](https://www.home-assistant.io/integrations/marketplace/) and search for **Vacuum Water Monitor**. On earlier supported versions, use HACS.
2. Install the integration. If it is not listed, add `https://github.com/MacSiem/ha-vacuum-water-monitor` as a custom repository in the **Integration** category.
3. Restart Home Assistant.
4. Go to Settings → Devices & services → Add integration, then search for
   **Vacuum Water Monitor**.

The integration registers the bundled Lovelace card automatically — you do not need to add
a Lovelace resource manually.

**New installation.** The steps above are the whole installation, whichever category HACS or
Marketplace shows. Where an installation still lists Vacuum Water Monitor as a **Dashboard**
(an entry added before 5.0), the download contains the card only; its data comes from the
integration, see [Nothing to do when you update](#nothing-to-do-when-you-update).

Without HACS or Marketplace, download the source archive of the latest
[GitHub release](https://github.com/MacSiem/ha-vacuum-water-monitor/releases/latest), copy the
folder `custom_components/ha_vacuum_water_monitor` to `/config/custom_components/`, restart
Home Assistant and add the integration.

## Check your model and help improve the consumption database

We are building **Vacuum Consumption Data**, a separate open dataset for model-specific
water and detergent consumption. Check the [current coverage and contribution guide](docs/consumption-database.md)
to see what is known about your robot, inspect the sources and report missing or incorrect data.
The published [Vacuum Consumption Data repository](https://github.com/MacSiem/vacuum-consumption-data)
contains the versioned dataset; use its [contribution guide](https://github.com/MacSiem/vacuum-consumption-data/blob/main/CONTRIBUTING.md)
for sanitized submissions.

Contributions for any model are welcome: a documented setting, a corrected source or a
measured cycle can improve coverage. We distinguish **mop-only, simultaneous vacuum-and-mop,
vacuum-then-mop, route, mopping area, water intensity, passes and mop-washing settings**,
including which combinations the robot actually permits. A profile for one combination
does not prove another combination has the same consumption.

An LLM can help organize sanitized sensor/statistics exports and propose estimates from
measured examples. Area/time alone cannot determine millilitres: a measured water amount
or verified applicable rate is still needed. See the [LLM-assisted contribution instructions](docs/llm-assisted-contribution.md).
Do not share raw private Diagnostics. Proposed estimates are reviewed before becoming shared profiles.

### What a number means

Every value is labelled by its evidence: **Measured**, **Manufacturer data**, **Derived
estimate** or **Unknown**. A recognized model ID, tank capacity or integration name does
not by itself prove a per-cycle consumption value. See the [model support and evidence
matrix](docs/model-support-matrix.md) for detection, available data, estimate scope and
calibration limits, plus a privacy-safe partial-session template.

## How water estimates work

The catalogue contains 148 model variants from 17 manufacturers, with 77 known tracked
water-supply capacities. A detected model with usable mopping signals can start with a
labelled estimate; you do not need to enter a consumption rate first. If the integration
does not expose enough information to count water, the card explains what is missing.
Recognition alone does not guarantee an estimate or measured accuracy for every model.

The integration always starts from the best data available for your model and then corrects
itself on your robot:

1. **Model database.** A model record may contain a verified capacity and mop system (pad,
   rotating pads or roller); many records have neither. When the robot exposes usable mop
   state and cleaned area, the labelled estimate uses route and water level. A dock wash is
   counted only when its completion is observed. On labelled estimates, if a water level
   cannot be mapped or drops out temporarily during mopping, counting continues with the last
   known value of that run (or a neutral fallback) and a wider uncertainty range, and that
   tank does not teach calibration; custom rates and verified profiles keep stopping floor
   accounting until mapped.
2. **Labelled basis and uncertainty.** Each estimate says what it is based on, from most to least
   specific: learned from calibrated robots of the same model, an owner's measured accounting
   on that model, manufacturer or review data, a closely related model, the typical values for
   the mop system, or a generic mopping estimate. The initial 15–65% uncertainty labels
   (75% for active-time estimates) describe the chosen prior; they are not measured error
   bounds for a particular robot.
   A model the database does not know, in a supported integration that shows it mops, uses
   the generic estimate (±65%) until **The tank is empty now** calibrates it; the water card
   asks for its tank size first.
3. **Automatic calibration.** When the dock reports an empty clean-water tank, the prediction
   for a complete refill-to-empty cycle is compared with the configured usable capacity. The median of recent tanks becomes the
   robot's correction. Until three tanks are learned, a tank far outside the estimate's uncertainty band
   (a tank lifted mid-cycle, a top-up nobody reported) waits for the next tank to confirm it;
   after that an abnormal tank is ignored. A tank whose signals were missing for more than a
   short, bridgeable gap does not teach the robot. An estimated dock tank is closed at capacity
   minus its configured residual (5% by default, not a measured pump threshold). The indicative uncertainty
   is retained until the first tank emptied after a full refill. From 5.17 the range comes from
   the real errors of the last such tanks (up to 8 per mode): the card shows it in litres with
   one decimal, rounded outwards ("3.6–3.8 L · from 3 refills · last Dec 17"; PL "3,6–3,8 L"), Diagnostics shows the percentage. Before the first refill the
   card says "more accurate after the first refill to full". Agreement between tanks does not
   establish physical accuracy. Vacuum-then-mop and vacuum-and-mop-together tanks each teach
   their own correction; a tank that mixed the modes teaches neither. From 5.17 every setting the
   integration reports (water level, mop route, passes, cleaning mode, mop-wash mode, frequency
   and temperature, carpet policy) gets its own learned effect, shared by all combinations: a new
   combination of values the robot already used is predicted from those tanks, and a value no
   tank has measured yet starts from the robot's correction (with a range of at least ±25 %).
   Diagnostics list the settings the integration reports and those it does not.
   Nonfinite, nonpositive or out-of-range correction factors are rejected instead
   of clipped into calibration samples. For robots with accepted confirmed samples,
   cycles that exceed the configured tank capacity cannot teach a correction; when
   no confirmed sample exists yet, agreeing over-capacity cycles feed the separate
   repeatability learner so an overestimated starting rate can converge. Rejection
   does not disable normal refill tracking.
4. **Your data wins.** A volume sensor or your own calibration replaces the estimate.
5. **No mopping, no water.** A run with the water level off or the mop detached uses no water.
   A robot that exposes no signal showing when it mops asks you to map one instead of showing
   a full tank.

### How the estimate is calculated (5.17)

Every run is charged as it happens, at the rate of the settings active at that moment:

- **Floor water** = cleaned m² (or active mopping minutes when the robot reports no area) ×
  the rate of the mop route × the water-level factor. In vacuum-then-mop mode only the floor
  after the mop wash between the phases counts; before that wash is seen the water is held and
  settled when the run ends.
- **Dock washes** are counted when the station reports them (so the wash frequency enters
  through them), unless the rate already includes them.
- **Your robot's scale.** Each tank emptied after a full refill is one equation: the water the
  estimate charged per group of settings against the tank's usable capacity. The integration fits
  one base scale for the robot plus one effect per setting value (for example "two passes",
  "water level high", "deep route"), together, over the last 16 such tanks. Water the scale does
  not touch (a measured volume, a profile dose, the other cleaning mode) is kept apart. Before
  the first tank, two passes count about +30 % and a deep route about +20 % (a quick route
  about −10 %), and only for a labelled estimate, never on top of a rate of your own. A robot
  that learned its scale before 5.17 keeps it until three tanks after the update have taught
  the model.
- **The range** comes from what the estimate really missed at the last tanks (before the
  first calibration: the honest starting uncertainty of the estimate basis, up to ±65 % — or
  ±75 % for active-time estimates; for a robot calibrated before 5.17 without recorded refill
  errors: ±40 % at most; n = 1: at least ±15 %; from n = 2 the 90th percentile of the errors
  with a small-sample margin), plus a share for vacuum-then-mop water whose phase was not seen,
  and at least ±25 % while a setting value has no tank of its own.

**How to make it accurate**

1. Press **Refilled** only after filling the tank to full (or let a lid/tank sensor do it). A
   top-up is not a refill to full and the tank does not teach.
2. Let the tank run empty in normal use and press **The tank is empty now** when the robot
   asks for water (robots that report an empty tank do this themselves). Each such tank narrows
   the range; three tanks are usually enough.
3. Enter the real tank size in Settings → Model and capacity if the model is not recognised.
4. Keep the integration's setting entities enabled (water level, route, passes, wash
   settings): Diagnostics → "Not reported by the integration" lists what the estimate cannot
   see. A setting that is not reported is not guessed; its effect ends up in the robot's scale.
5. Change settings freely: a change in the middle of a tank is counted from that moment, and a
   new combination of known values does not start from scratch.
6. In vacuum-then-mop mode, a robot that reports its phase (or a station that reports the mop
   wash between the phases) is counted much more closely than one that does not.

The method was compared in a synthetic physics benchmark (tests/test_estimation_benchmark.py):
with the owner-device estimate a pad robot reaches about ±3–4% median error (P90 about ±7–11%)
from the fourth tank, and a roller robot that starts from the wrong class recovers to about ±5%.
With 15% of tanks anchored at the wrong point, the confirmation step keeps the second and third
tank within about ±14% at P90 instead of ±46%. These are simulation results for method
quality, not a guarantee for a specific robot. On the first live tank of a Roborock S8 MaxV
Ultra (three runs, about 71 m²) the uncalibrated estimate was 7.4% above the tank's
configured empty-tank target when the dock reported it empty; that tank then became the robot's first
calibration sample. With settings changing between and within tanks (300 robots per class,
seeds 7, 11 and 23) the 5.17 setting model keeps the error at the 90th percentile at about
12–16 % from the third tank (median about 5–6 %), against about 35–40 % for per-combination
calibration (5.16.1), with the range covering the real level in at least 87 % of tanks at every
tank number. In vacuum-then-mop mode the median error fell from about 29 % to about 5 %.

Normal cleaning is enough for automatic tank calibration when supported full-refill and
empty-tank signals are available. You do not need to measure every cleaning mode or
run a prescribed test matrix. The estimate accounts for the available route, water-output
and wash signals, then learns an overall correction from complete tank cycles. A single
tank boundary cannot independently identify every floor and dock-wash rate. Settings
that the integration does not expose remain unknown; a learned correction and a narrow
indicative uncertainty are not proof of physical accuracy for every setting combination.
The independent measurement and contribution controls in History are optional and
collapsed by default. They never turn estimated usage into measured training data.

### Tank size

The tank size used for the percentage **and** for calibration comes from, in this order: the
robot's **Tank size** entity (device page, the card's setup panel or Repairs), the capacity in
the card configuration, and the model's clean-water tank. The card and the entity show which
one is used. Enter the volume you actually fill, not the brand's maximum: calibration assumes
the tank is empty when the dock says so, so a size that is too large makes the robot learn to
count too much water.

### Sessions and history

Each cleaning run is stored with its area, duration, water and settings (the last 50 runs).
A run keeps its water when you change the mop settings or refill midway, and when the robot
resumes after an error as a new task. Water stays unknown only when counting was really
interrupted (a signal gap it could not bridge, a missing rate). A vacuum-then-mop run whose
robot does not report the running phase is split at the mop wash between the phases: only
the floor after the wash is counted as mopped. A run without such a wash is counted as a
labelled estimate with a wider range (by the mopped share learned from earlier runs, or as if
all of it was mopped), not as unknown, and is not used to learn a rate. After the dock reports the
clean tank empty, nothing more is counted until the refill.

### Refill options

Every option marks the tracked tank full and they can be combined (⚙️ Settings → *Tank reset
methods*):

| Option | How |
|---|---|
| **Refilled** button | Press it in the Water tab after filling the tank, or use the robot's **Refilled** button entity (device page, dashboard, NFC tag). |
| Automatic from the dock | On by default when the dock reports an empty clean-water tank: the error clearing counts as a refill. Switch it off (card or the robot's **Refill from dock automatically** switch) if that error sometimes clears without a refill. |
| Dashboard or physical button | Pick an `input_button` or `button` entity; pressing it marks the tank refilled. |
| Tank lid or door sensor | Pick a contact sensor; closing it counts as a refill. On a dock that reports its tank boxes (Roborock), the lid opened with the clean tank taken out counts as a **full** refill automatically; a lid opened only to empty the dirty tank is not a refill. |
| Clean tank taken out | Without a lid sensor, a dock clean tank (or a dockless robot's own tank) taken out and put back while the robot is idle counts as a refill. |
| Automation or script | Call `ha_vacuum_water_monitor.mark_refilled` with the vacuum as target. |

```yaml
action: ha_vacuum_water_monitor.mark_refilled
target:
  entity_id: vacuum.roborock_s8_maxv_ultra
```

#### When an automatic refill counts as full (5.13, updated in 5.19)

Calibration learns only from cycles that started full. VWM confirms a full tank without a
button press when the signals show a real refill:

- the lid was opened **and** the dock reported the clean tank taken out (the tank was filled at the tap);
- the tank was refilled with a lid or tank signal **while** the empty-water alarm was active;
- you chose **I always refill to full** (the button on the water card's refill question, or
  *I always refill to the same full level after these automatic signals* in Settings → Refilling).

When a dock clears a **confirmed empty-tank alarm** (`dock_cleared`) without another signal,
VWM keeps counting from full as an explicit **assumption** (*assumed full after empty alarm*)
with a wider range (at least ±55 % before calibration, up to ±75 %; +15 percentage points on
top of the base range after calibration). The card confirmation question (**Yes, it is full** / **I always refill to full**
/ **That was not a refill**) stays optional instead of blocking the level; **That was not a
refill** puts back the balance from before. Unconfirmed empty-to-empty cycles stay separate
from user-confirmed calibration: after three consecutive cycles agree with each other
(within 1.25×) and fall within the starting estimate's plausible range, VWM applies a
repeatability correction — even when an overestimated starting rate temporarily exceeds the
tank's nominal size (including confirmed cycles rejected solely for exceeding capacity when
no confirmed sample has been accepted yet). Cycles outside that starting plausible range, or
jumping by 2× or more after learning (while still within the supported correction limits), are
not blocked permanently: they require five consecutive agreeing cycles before teaching or
shifting the scale. A single partial refill or
a single unreported mid-cycle top-up is held so it does not corrupt a learned scale, and
confirmed cycles always take precedence. If a tank is consistently filled only
partway (for example to ~70 % while capacity is set to 100 %), the repeatability correction
still predicts the next empty alarm, but the displayed ml overstates physical volume unless
**Tank size** matches the volume you actually fill. If a robot's tank size in ml is unknown,
three agreeing empty-to-empty cycles allow showing a percentage without guessing ml. These are
labelled estimates and assumptions, not physical measurements or an accuracy guarantee for
every robot.

A single lid closing **without** a prior empty alarm (or a tank transfer without an empty
alarm) may just be a look under the lid or a top-up, so its level stays unknown (*full
unconfirmed*, not used for calibration) until confirmed. The card's *Last tank event* row
shows why a refill counted as full. Roborock's detergent-cartridge signal is never read as
clean water.

Pressing **Refilled** while the dock still shows its empty-tank error keeps the tank full; the
error clearing later is not counted a second time. Refill reports within 10 minutes of each
other count as one refill (a double press, the button after the dock already cleared the
error), so the water counted in between is kept. The *Last refill* sensor shows what reported
each refill. Refill methods created by versions before 5.7 generated automations that only reset
DIY helpers; the card offers to remove them.

## How it works

**The card labels measured volume separately from calibrated estimates.** After you
install the integration and add the card, press **💧 Refilled** while the tracked reservoir
is full. Until that refill baseline exists, remaining water and water used intentionally
stay **unknown** rather than displaying a fabricated 100% full tank.

What happens under the hood:

1. **Auto-discovery.** The integration finds every `vacuum.*` entity in your Home Assistant
   and adds water sensors to its uniquely identified device, with a fallback device when necessary. No YAML, no entity picking.
2. **Water accounting runs server-side when a bound entity changes** (status, cleaned area, dock
   error, mop settings, refill button or lid), with a 60-second heartbeat as a fallback. A gap of
   up to 5 minutes in the robot's signals is bridged from the cumulative area counter when the
   mop settings are unchanged and the cleaned area kept pace with the robot. A temporarily
   unavailable area counter may recover through this path even without an ml/min rate;
   no time dose is invented while waiting. A longer or non-continuous gap leaves the
   tank balance unknown. It prefers
   cleaned-area deltas,
   then a separately calibrated duration/active-time interval. A configured same-reservoir volume sensor takes precedence over both. Mode, intensity, mop/tank
   attachment and dock-wash signals are applied only when their integration exposes a
   canonical machine key. There is no friendly-name or translated-label guessing.
3. **Tank capacity and signals come from the Home Assistant device descriptor.** The
   integration resolves the canonical model profile from registry identifiers and only
   discovers status/area/time/mop signals belonging to that same device. A separate
   Roborock dock is linked only when manufacturer, model prefix and config entry match one
   unambiguous registry device. If capacity is
   unknown, the sensor shows "unknown capacity" instead of a misleading percentage — you
   can set it in the card's ⚙️ Settings tab.
4. **Refills and calibration anchors.** Press **Refilled** after filling the tracked
   reservoir. Exact machine-readable `empty` states may close a calibration cycle.
   Threshold-style low-water alerts require repeated observations and plausible prior
   usage; an early or unavailable alert never rewrites the counter. The low-water
   reserve has no assumed default: its measured threshold and reservoir must be explicit.
5. **Everything is stored by Home Assistant** (Store, included in backups) — counters
   survive restarts and work across all your devices and browsers.

### What is automatic vs. manual

| Automatic when supported | When user input is needed |
|---|---|
| Discovering vacuums | Pressing **Refilled** after you fill the tank |
| Labelled water-use estimate when mop/exposure signals are usable; automatic calibration only with a verified empty-tank signal | Your own measured ml/m² or tank size, which replace the estimate |
| Detecting a refill when the dock's empty-water error clears (can be switched off) | Pressing **Refilled**, a bound button, a tank lid sensor or the `mark_refilled` action |
| Tank capacity when a verified catalog value exists | Supply an unknown capacity or map missing signals (dock errors, tank door) |
| Sensors + card registration | Maintenance schedule entries |

> **Labelled estimates that calibrate themselves.** Most robot vacuums do not report actual
> water volume. A recognised mopping model can start from a labelled estimate when the
> required signals are mapped; it learns a correction only when the tracked reservoir has
> a verified empty-tank signal. The displayed uncertainty is not a guarantee of accuracy.
> Without a usable signal or refill baseline, remaining water stays Unknown.
> Unknown remains unknown.

See the [manufacturer and model support matrix](docs/model-support-matrix.md)
for the current coverage. Catalog recognition and a full-tank confirmation do
not establish a missing consumption rate or physically verified accuracy.

### Manual-only models and the refill baseline

Some models expose a trustworthy clean-water capacity but no usable consumption profile.
They remain **Manual-only** until a supported private estimate or your calibration is available. When an integration does not
expose the exposure required by that calibration, automatic accounting remains unknown;
the card does not invent an area-to-time conversion. The Diagnostics section shows the
adapter, resolved profile, signal roles, estimate source, uncertainty and calibration
anchor.

### Labelled time estimate for Tapo over Matter (5.16)

A Tapo RV50 Pro Omni connected only through Matter reports when it mops, but not how
much floor it covered. Until 5.15 its remaining water therefore stayed unknown. From
5.16 the integration charges each active mopping minute at a **labelled estimate**:
the model's typical water per m² multiplied by a typical 1.2 m² mopped per minute
(about 8 ml per minute for this model). The uncertainty is at least ±75 % until
the first tank emptied after a full refill (from 5.17 the range then comes from such tanks), and Diagnostics shows the method as *active time estimate*.
It is not a measurement. Press **The tank is empty now** when the tank runs dry: the
calibration it records takes precedence over the estimate. A rate you enter replaces the
estimate; a correction learned from a real empty tank still scales your rate, and the card
shows both (for example "Your rate 8 ml/m² × correction 1.33 from the empty-tank
measurement" in Settings → Calibration and measurements). A robot that also has the TapoVac integration linked (**Link** in the card)
does not use this time estimate: TapoVac reports the cleaned area, so from installation
each m² is charged at the labelled rotating-pad estimate (7 ml/m², 120 ml per mop wash,
±50 %); your own rate replaces that estimate and an empty-tank correction scales either.

### Private nominal time learning (5.12)

For a robot such as Tapo over Matter that exposes a recognized mop-cleaning mode but no usable area/duration counter or calibrated time rate, a confirmed full tank starts private observation. An exact empty indication for the tracked reservoir, or **The tank is empty now**, completes the sample. Only observed active floor-mopping minutes contribute exposure; idle, vacuum-only and dock washing do not. Dock water nevertheless belongs to total tank depletion, so the result is a whole-cycle tank-depletion estimate per active mopping minute, not a measured floor flow.

An automatic empty signal must explicitly describe the tracked reservoir. A generic Matter robot error does not establish that the station’s clean-water tank is empty; the **The tank is empty now** button remains available for that confirmation.

Three consecutive compatible full-to-empty samples are needed before use, with maximum/minimum nominal rate no greater than 1.25. This repeatability policy is not a physical error bound. Before qualification the private coefficient is not used; from 5.16 a robot whose model has a labelled class estimate per m² is charged at the labelled active-time estimate in the meantime (see above), otherwise the remaining water stays unknown. Progress is visible in Diagnostics. The nominal rate uses the configured tank capacity and an explicit 5% assumed residual at empty; that residual is not a measured level. Independent physical accuracy is not established. A qualified rate is applied only from the next confirmed full tank, avoiding retroactive changes to recorded usage.

An unavailable signal, unsupported mode, active observation gap over 180 seconds, setting/capacity change or partial refill rejects the open sample. Completed compatible samples stay local and survive supported Home Assistant backups/restarts/upgrades. Data is never automatically uploaded or promoted into a community physical profile. Authored measured profiles and direct volume measurements retain priority. A full refill alone supplies no consumption rate. Matter labels are supplied by the device: unsupported/localized labels and a vacuum-then-mop plan do not prove the current mop phase.

Dreame exact controls use washing_mode/mop_wash_level, self_clean_frequency/mop_clean_frequency, water_temperature and separate self_clean_area/self_clean_time thresholds. Type and thresholds are preserved together for calibration applicability, without inventing water volumes. A return-to-wash state is transit: only observed washing starts a wash estimate. Existing class-prior wash quantities remain labelled estimates; this change does not establish separate physical pre-, mid-, final- or manual-wash doses.

### Integration signal compatibility

Automatic discovery uses versioned, per-integration machine contracts. The complete
status, entity-key, unit and fail-closed matrix is documented in
[Integration signal contracts](docs/integration-signal-contracts.md).

| Integration | Signals used when available | Important limitation |
|---|---|---|
| Roborock | status, in-cleaning, area, duration, mop mode/intensity, attachments, shortage and dock state | Binary clean-box alerts are not treated as exact volume because they can also mean missing/transient refill state. |
| Xiaomi Miio | current clean area/time, mop/tank attachment and no-water/shortage | HA Core's generic Xiaomi `water_level` sensor is not a vacuum entity and is deliberately excluded. |
| Xiaomi Home / Xiaomi MIoT (custom) | status, cleaning area/time, mop water-output level, mop status, robot and dock tank status | These integrations name entities after canonical MIoT properties rather than a Home Assistant `translation_key`, so roles are matched on the property and the longest match always wins. H50/H50 Pro have no published consumption rate. A labelled catalog prior can use applicable area/mop/settings signals; a time-only path needs a matching measured time rate. Neither path proves physical accuracy for every firmware or setting. |
| Ecovacs | stats area/time, water amount, work mode, mop attached and station state | Generic error text is diagnostic only, never a water-volume anchor. |
| TapoVac-ADV (`tapo_rv30`) | vacuum `clean_area`, `clean_time_min`, `water_level`, `mop_attached`, `status_code`; exact registry-bound area-unit select | After confirming the same robot in the card, automatically uses its Matter programme without YAML. Keep Matter connected. Attachment/settings do not prove mopping. Without your own rate, the cleaned area uses the labelled rotating-pad estimate (7 ml/m², 120 ml per wash, ±50 %); calibration and your own rate take precedence. See [setup and limitations](docs/tapovac.md). No confirmed station-volume measurement. |
| Matter RVC | vacuum activity, clean mode and operational error when Home Assistant exposes them | Bounded active time requires an explicit, measured ml/min calibration and `clean_mode` proving mopping. The current Tapo RV50 Pro Omni profile has no verified time rate; recognizing the model and mode alone cannot calculate water use. Missing or vacuum-only mode fails closed. |
| iRobot Roomba/Braava | mission area/time attributes, tank-present and spray mode; tank percentages are discovered | Generic tank percentages are not used as clean water until a model profile confirms their semantics. |
| SmartThings | water-spray level and cleaning type | Spray level is an intensity, not liters or percent. |
| TP-Link | clean area/time | Current HA Core does not expose the vacuum mop features, so an explicit mop gate/calibration or usable Matter clean mode is still required. Generic TP-Link leak alerts are ignored. |
| Dreame Vacuum (custom) | preferred `state`, area/time, water volume, cleaning mode, mop/tank and self-wash base state | `state` distinguishes washing from ordinary cleaning; temporarily unavailable dynamic entities keep their exact registry binding but are never consumed while unavailable. Settings that Dreame locks while a task runs (including a station pre-wash at task start) use the reading taken just before the run and are checked again when they unlock; a stale reading, a restart or a data gap still pauses the estimate. |
| Valetudo MQTT | retained area/time, mode/water, attachments and clean/dirty tank enums | Area is normalized from cm². `empty` is an exact anchor; `missing` means absent hardware and never means consumed water. |
| SwitchBot, Shark IQ, Miele, generic MQTT | only explicitly exposed/configured machine signals | No water telemetry is inferred from a generic `cleaning` state or entity name. |

### Mapping signals by hand

Automatic discovery fails closed: an integration this build has never seen, or
two equally plausible candidates for the same measurement, leave the role
unassigned rather than guessing a consumption figure. When that happens the card
shows a **Signal mapping** section under *Settings*, listing every entity that
belongs to the same Home Assistant device together with its `device_class` and
unit, so the role can be assigned by hand.

A manual assignment always wins over automatic detection, and selecting
*Automatic* hands the role back. Only a genuine correction is stored, so
confirming what discovery already found does not pin the role and the device
keeps benefiting from future detection improvements. Roles where several
candidates ranked equally are flagged for confirmation instead of being dropped
silently.

## Card display options

The card picker offers compact and tile views; opening either view shows the full tool. Existing YAML without a variant retains the full card. Set `variant: full`, `variant: compact` or `variant: tile` explicitly if needed. Picker/editor previews cannot refill a tank or change saved data. The visual editor supports the title, initial tab, visible tabs, help, support footer and compact view. It preserves device bindings and additional YAML keys. Compact view shows remaining water and **Refilled**, with **Open full card** for the other functions. Sections supports narrow tiles and automatic content height; Masonry and Panel remain supported.

Help starts collapsed below 500 px. On a wide screen it opens initially and remembers an explicit close. Numbers and times follow the Home Assistant profile. Diagnostic explanations use readable labels; **Details → Diagnostics → For reporting** keeps the technical information in a separate copyable block.

```yaml
type: custom:ha-vacuum-water-monitor
title: Water supply
default_tab: water
tabs: [water, history, maintenance, settings]
compact: true
show_help: true
show_support: false
```

## Screenshots

Version **5.19.0**; the pictures were taken in 5.17 with synthetic device data in Home Assistant (a simulated robot; no real home data). The remaining water is a range in litres computed from your own refills, with what it rests on ("Range from 3 refills to full"). Estimates and nominal tank learning are not independent measurements of physical volume. Unknown water balances keep an explicit unknown state.

| Light | Dark |
|---|---|
| ![Water panel, light](docs/screenshots/5.17/water-en-light.png) | ![Water panel, dark](docs/screenshots/5.17/water-en-dark.png) |
| ![Water panel, light, 390 px](docs/screenshots/5.17/water-en-mobile-light.png) | ![Water panel, dark, 390 px](docs/screenshots/5.17/water-en-mobile-dark.png) |

The previous [5.12.0 QA gallery](docs/screenshots/5.12/README.md) remains available for historical reference.

## Quick start

Open **Vacuum Water Monitor** in the Home Assistant sidebar for the full tool without
editing a dashboard. Administrators can use **Add to dashboard** to choose a dashboard,
view and, for Sections, a section. Review the preview before adding. YAML dashboards
provide a configuration to copy instead of an automatic write. A successful placement
can be undone while its resulting configuration still matches; later dashboard edits
block restoration so they are preserved. Concurrent dashboard edits during placement can
be overwritten; avoid editing the same dashboard until placement finishes.

Add the card to any dashboard:

```yaml
type: custom:ha-vacuum-water-monitor
```

Robots are found automatically. For each one the Water tab shows what was detected:
model, tank size and its source, estimate basis and provisional uncertainty, and
how refills are recognised. When the required capacity, rate and signals are
available, it asks **is the clean-water tank full now?** Answer *Yes* to establish
the starting balance. Eligible docks can establish it after the next observed
refill. Otherwise follow the capacity, signal or rate guidance shown for that
robot; confirming a full tank cannot supply a missing rate. A passing report
collapses to *Setup checks passed*, which does not guarantee physical accuracy.

You do not need the card for this: the same questions appear in **Settings → Repairs**, and
every robot has a **Tank size**, **Refilled** and (for self-refilling docks) **Refill from dock
automatically** entity on its device page.

### What the setup can ask

| Question | When | One-step fix |
|---|---|---|
| Is the tank full now? | New robot, or counting paused after a missing signal | *Yes* starts counting from full |
| Tank size unknown | The model database does not know the tank | Enter the size (100–10000 ml), also right on the water card |
| Same robot as …? | A robot shared over Matter looks like a native one | Hide the copy, or keep both |
| No mop signal | The integration does not show when the robot mops | Choose the entity in Settings → Signal mapping |
| Refill sensor or button missing | The chosen lid sensor or refill button no longer exists | Choose it again in Settings → Refilling |

Hints that need nothing from you (a manual refill method, a robot that cannot report an empty
tank) are shown in the panel only.

## Entities and services / Encje i usługi

When the vacuum has an unambiguous Home Assistant device-registry entry, its water entities appear on that source device. Otherwise the integration creates a separate fallback device. Existing entity IDs, names and disabled settings are retained when the association changes.

Each tracked robot has these sensors:

| Sensor | Unit | Entity category | Meaning |
|---|---:|---|---|
| Water remaining | `%` | normal | Estimated water left in the tank |
| Water used since refill | `mL` | normal | Usage accumulated since the last refill |
| Last refill | timestamp | diagnostic | When the tank was last refilled |
| Next maintenance due | `d` | diagnostic | Days until the next custom maintenance item |
| Cleanings left | count | normal | Estimated cleanings from the remaining water; `days_left` is an attribute |
| Dirty-water tank | state | normal | Only for robots with such a tank: `ok`, `nearly_full`, `full`, `full_or_missing` or `missing`. The `source` attribute says `robot` (reported) or `estimate` |

Use them like any other sensor — dashboards, template sensors, and automations.

**New in 5.17.0: where the range comes from.** The *Water remaining* sensor has two more attributes next to `uncertainty_percent`:

| Attribute | Values | Meaning |
|---|---|---|
| `uncertainty_source` | `refills`, `prior` | `refills`: the range is computed from the real errors of your last tanks emptied after a full refill. `prior`: no such tank yet, the range is the starting band of the estimate's basis. `null` when no band applies (for example a measured volume or your own rate). |
| `uncertainty_refills` | number (0–8) | How many of those refills the range rests on (up to 8 per mode); `0` with `prior`. |

The card's "from 3 refills" text is built from these two values.

| Service/action | Target | Effect and permission |
|---|---|---|
| `ha_vacuum_water_monitor.mark_refilled` | One or more `vacuum.*` entities | Confirms a full tracked reservoir; resolves a linked copy to its balance owner. Requires VWM water execute access and native HA control permission for both references. Calls without a user context work only while no explicit VWM access rules exist. |
| `ha_vacuum_water_monitor.mark_dirty_tank_emptied` | One or more `vacuum.*` entities | Confirms that the dock's dirty-water tank was emptied; its estimate starts again from zero. Same permissions as `mark_refilled`. Nothing is sent to the robot. |

Other configuration, history, measurements and dashboard-backup operations are exposed
through the card and its authenticated WebSocket API, not extra HA services.

**Refill reminder blueprint:** [![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FMacSiem%2Fha-vacuum-water-monitor%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fha_vacuum_water_monitor%2Frefill_reminder.yaml)
pick the robot's *Water remaining* sensor, a threshold (20% by default) and what to do (a phone
notification, a speaker, anything). It reminds you once per low tank.

Settings entities on each robot's device:

| Entity | Type | Meaning |
|---|---|---|
| Tank size | number (mL, config) | The usable clean-water tank; setting it overrides the model database |
| Refill from dock automatically | switch (config) | Only for docks that report their clean tank empty and refilled |
| Refilled | button | Confirms a full tracked tank; duplicate healthy refills within 10 minutes are suppressed. An incomplete balance can be rebaselined after a real full refill. |
| The tank is empty now | button | Only for robots without their own empty-tank signal. Confirms the tracked reservoir is empty; the card shows the same button at the top of its water view, with Undo for 30 seconds. Learning still requires a qualified complete cycle. |
| Dirty-water tank emptied | button | Only for robots whose dirty-water tank is estimated. Starts its estimate again from zero. |

**Diagnostics:** Settings → Devices & services → Vacuum Water Monitor → ⋮ → *Download
diagnostics* gives a local file with health, detected signals and recent history. User-assigned
names are redacted, but entity identifiers and event times can remain. Keep the original
private and share only the [sanitized relevant fields](docs/diagnostics-and-calibration.md#share-a-useful-sanitized-report).

**Low-water phone notification (by hand):**

```yaml
alias: Vacuum water below 15 percent
trigger:
  - platform: numeric_state
    entity_id: sensor.roborock_s8_maxv_ultra_water_remaining
    attribute: remaining_percent_low
    below: 15
action:
  - service: notify.mobile_app_phone
    data:
      title: Vacuum water low
      message: >-
        {{ state_attr(trigger.entity_id, 'vacuum_entity') }} has
        {{ states(trigger.entity_id) }}% water remaining
        ({{ state_attr(trigger.entity_id, 'remaining_ml') }} mL).
mode: single
```

**Maintenance reminder:**

```yaml
alias: Vacuum maintenance due tomorrow
trigger:
  - platform: numeric_state
    entity_id: sensor.roborock_s8_maxv_ultra_next_maintenance_due
    below: 2
action:
  - service: notify.mobile_app_phone
    data:
      title: Vacuum maintenance
      message: >-
        {{ state_attr(trigger.entity_id, 'next_item') }} is due in
        {{ states(trigger.entity_id) }} day(s).
mode: single
```

## Configuration (optional)

Everything below is optional — the defaults work out of the box.

```yaml
type: custom:ha-vacuum-water-monitor
title: Roborock
vacuum_entity: vacuum.roborock_s8_maxv_ultra
area_sensor: sensor.roborock_s8_maxv_ultra_cleaning_area
dock_error_sensor: sensor.roborock_s8_maxv_ultra_dock_error
warning_threshold: 20
critical_threshold: 10
```

The thresholds are checked against the cautious end of the estimate: the water
left if the tank used as much as the estimate's uncertainty allows, so a warning
comes before the dock reports the tank empty. The water-remaining sensor exposes
this value as `remaining_percent_low` and the result as `water_level_alert`
(`ok`, `warning`, `critical`, `empty`); use the attribute in automations to get
the same early warning.

### Extra sensor hooks

These optional keys let you wire additional entities into the water accounting.
From 5.16 the card's YAML is imported into the integration **once**: only for a robot
the integration has no saved settings for yet, the first time a card with these keys
opens. After that the integration's settings are used and opening a dashboard never
overwrites them; a second card with different YAML changes nothing. To change a signal
later, use **Signal mapping** under the card's *Settings* (see [Mapping signals by hand](#mapping-signals-by-hand)).


| Option | Example | What it does |
|---|---|---|
| `status_sensor` | `sensor.roborock_..._status` | Dedicated status entity used instead of the vacuum's `status` attribute (or its state). Drives mop-wash detection only when the resolved model or user calibration provides a wash volume, and the "cleaning" check for area-based dosing. |
| `cleaning_active_sensor` | `binary_sensor.robot_..._in_cleaning` | Canonical activity flag used when the vacuum state lags. |
| `area_sensor` | `sensor.robot_..._cleaning_area` | Cumulative current-session area. Resets and implausible jumps are rejected. |
| `mopped_distance_sensor` + `usage_ml_per_m` | `sensor.robot_wet_distance` + `0.5` | Manually bind a cumulative counter that measures **only active wet floor travel**, with a positive user-supplied floor rate in mL/m. The sensor must report `m`, `km`, `ft` or `mi`; ordinary total travel is not suitable. Area with a valid rate takes precedence, then wet distance, then active time. The integration does not infer this binding from a manufacturer. |
| `duration_sensor` | `sensor.robot_..._cleaning_time` | Cumulative session duration used only when area is unavailable. Units from Home Assistant are normalized. |
| `mop_mode_entity` | `select.roborock_..._mop_mode` | Current mop mode (`fast` / `standard` / `deep`). Selects a resolved per-m² model/user calibration rate. Mode `off` disables area-based dosing entirely; an unavailable mode cannot manufacture a rate. |
| `mop_intensity_entity` | `select.roborock_..._mop_intensity` | Current mop intensity / water level. Documented three- and five-level option tokens are mapped to/interpolated between the profile's low/medium/high bands. Ranged number entities use their own HA min/max, so model-specific scales are not guessed. Unknown options use only an explicit profile default. |
| `cleaning_mode_entity` | `select.robot_..._cleaning_mode` | Prevents water accounting during canonical vacuum-only/dry modes. |
| `mop_attached_sensor` / `water_box_attached_sensor` | `binary_sensor.robot_..._mop_attached` | Stops automatic dosing when the mop or tank is absent. Inverted detached signals are handled separately. |
| `water_shortage_sensor` | `binary_sensor.robot_..._water_shortage` | Debounced low-water threshold used as an estimated calibration anchor after plausible prior usage. |
| `dock_clean_water_sensor` / `dock_dirty_water_sensor` | `sensor.robot_..._water_tank_clean` | Uses canonical enum semantics. `missing` is never treated as consumption. |
| `dock_status_sensor` | `sensor.robot_..._station_state` | Detects one dock mop-wash cycle without confusing robot cleaning with dock cleaning. |
| `water_error_sensor` | `sensor.robot_..._operational_error` | Accepts only exact machine-readable clean-water-empty states. |
| `reset_door_sensor` | `binary_sensor.roborock_..._water_tank` | Tank-lid / door binary sensor. Closing it records a refill (the same choice as the card's lid option). A refill can be partial, so the level stays unknown until you confirm it once on the card, or until you turn on "I always refill to full"; after that, lid and dock refills count as full automatically. |

Set `dock_variant: plumbed` when the tracked clean dock supply is connected to
the mains. Its finite capacity and percentage are then unknown. An explicitly
bound `water_used_sensor` can still show measured supply consumption. This does
not change a separately tracked finite `robot_clean` tank.

### Advanced — bring your own counter

If you already maintain your own water counter (DIY template sensor or automation updating
an `input_number`), wire it in and the integration will skip its own accounting and only
display your data. Use separate external sources, not VWM's own entities; the
counter is in mL by default, the optional remaining template is in L by default,
and explicit mL/L units are supported. You may supply `water_used_sensor` or
`water_sensor` without an input helper. When a remaining sensor is supplied, it
wins and used water is calculated from the matching tank capacity; without a
known capacity, used water stays unknown. Missing, invalid or over-capacity
readings show unknown. Manage refills in your own automation: VWM does not reset
your helper. Old VWM history and calibration remain saved but are not used for
an external-counter forecast.

```yaml
type: custom:ha-vacuum-water-monitor
vacuum_entity: vacuum.roborock_s8_maxv_ultra
water_used_input: input_number.roborock_water_used_ml
water_total_ml: 4000  # actual usable capacity of the same tracked reservoir
water_sensor: sensor.diy_remaining_l                       # optional external template, L or mL
last_session_sensor: sensor.roborock_water_used_last_session  # optional
last_reset_entity: input_datetime.roborock_last_water_reset   # optional
```

## For advanced users / Dla zaawansowanych

Replace the sample entity IDs with your own.

### 1. Confirm a real full refill from a script

Run this only after filling the tracked reservoir. With explicit VWM access rules,
run it from the script UI as an authorized user so HA passes that user context
to the action. Unattended calls without a user are denied.

```yaml
alias: Confirm vacuum water refill
sequence:
  - action: ha_vacuum_water_monitor.mark_refilled
    target:
      entity_id: vacuum.roborock_s8_maxv_ultra
```

### 2. Notify when estimated remaining water falls below 15%

Unknown states do not satisfy this numeric threshold. This example reports the
estimate; it does not measure volume or trigger a physical refill.

```yaml
alias: Vacuum water reminder
triggers:
  - trigger: numeric_state
    entity_id: sensor.roborock_s8_maxv_ultra_water_remaining
    attribute: remaining_percent_low
    below: 15
actions:
  - action: notify.mobile_app_phone
    data:
      message: Vacuum water estimate is below 15 percent.
mode: single
```

### 3. Display an existing water counter

The counter contains used millilitres. This delegates the displayed balance to your
existing counter; it does not turn that counter into a measured calibration sample.
The helper must exist and contain a finite nonnegative used-water value in millilitres.
Set the real usable tank capacity explicitly when it is not known; do not infer it
from the helper maximum. Your DIY automation remains responsible for updating and
resetting its counter after a real refill.

```yaml
type: custom:ha-vacuum-water-monitor
vacuum_entity: vacuum.roborock_s8_maxv_ultra
water_used_input: input_number.roborock_water_used_ml
water_total_ml: 4000  # actual usable capacity of the same tracked reservoir
```

## FAQ

**Do I have to configure anything?**
No. Install → add integration → add card → press Refilled when the tank is full.

**Why is "Water remaining" unknown?**
First press **Refilled** with the tracked reservoir full. Before that baseline, both water
sensors intentionally stay unknown even when the model and its capacity were detected.
If Diagnostics says `unknown_capacity`, set the tank size in ⚙️ Settings → calibration
(and feel free to open an issue with your model + tank size so we can add it). If it says
`awaiting_refill`, the model is already recognized and only the baseline is missing.

**Why is the cleaning forecast unknown?**
It needs three comparable complete wet cleanings with valid accounting. Wash-only,
dry, interrupted and incomplete runs do not qualify. Returning to a previous mode can
reuse comparable runs within the same robot, source and reservoir identity. A confirmed
empty tracked tank reports zero; an external counter does not imply a finite supply.
The sensor attributes and card show the reason or sample count. The empty-tank error
compares the estimate with a nominal threshold, not an independently measured volume.

**Why is "Next maintenance due" unknown?**
That diagnostic sensor has no truthful numeric value until at least one maintenance item
has been scheduled. Add a maintenance interval in the card settings; `unknown` before
that means “no schedule”, not a failed vacuum detector.

**I see two devices but I only have one vacuum.**
Duplicate entities are grouped automatically only with a shared registry device identity or a matching non-placeholder MAC. It preserves one history owner and never adds histories together. A robot shared over **Matter** and also added through its vendor integration cannot be proven identical from the registry: when it is the only robot of that maker, the card asks *"… looks like the same robot as … Hide the duplicate?"*. **Hide duplicate** removes the Matter copy's sensors and accounting and keeps tracking the native robot; histories are never merged, so if you had tracked the robot only through Matter, press **Refilled** once on the native robot after hiding. **It is another robot** keeps both. A hidden duplicate is listed in the card with **Show** to undo, and `mark_refilled` on the hidden copy refills the native robot. On older releases, your robot may be exposed by two integrations at once (e.g. the vendor integration and
Matter — each creates its own `vacuum.*` entity), or you hit a bug fixed in v5.1.7 where a
ghost "Vacuum" device could be created by the card's default config. Update and restart —
the ghost is removed automatically. If it persists, remove it in Settings →
Devices & services.

**Notes for specific models**

- **Dreame X50 Ultra / X50 Ultra Complete** (Dreame integration): recognised out of the box,
  tracking the 4.5 L dock clean-water tank with a labelled estimate for rotating mop pads (±50 %).
  Enter your own rate in Maintenance → Your measurements to replace it. While CleanGenius
  runs, Dreame locks several settings; VWM keeps the balance with the settings read before
  the task. The clean-water tank status (installed, low water, missing) is a warning only and
  never counts as a refill. If the robot also appears through Matter, choose **Hide duplicate**:
  Matter exposes no water, wash or area signals.
- **Ecovacs DEEBOT T90 Pro Omni**: recognised out of the box, tracking the 4 L station
  clean-water tank with a labelled estimate for roller mops (±50 %). In **mop after vacuum**
  mode Home Assistant does not report which phase is running; from 5.17 the station's mop
  wash between the phases (station state "washing mop") marks the end of vacuuming, so only
  the floor after it is counted. A run without that wash is a labelled estimate with a wider
  range until the next full refill. The station gives no automatic empty or refill
  signal: press **Refilled** after filling and **The tank is empty now** when it runs dry.
- **Roborock Saros 10R** (`roborock.vacuum.a144`) and **Qrevo Curv 2 Flow** (`a245`):
  the 4 L dock clean-water tank is tracked out of the box. **Roborock S5 Max**
  (`roborock.vacuum.s5e`) has no dock; the robot's 297 ml tank is tracked. All three use the
  labelled estimate for their mop type until you enter a measured rate.

**The dock shows as a separate device in Home Assistant — does it affect this?**
A separate Roborock dock can be used when the device registry gives one unambiguous match:
same manufacturer, matching robot-model prefix and a shared config entry. Otherwise the
link fails closed and the dock is ignored instead of borrowing signals from another robot.

**How accurate is it?**
Accuracy requires physical comparison for the same reservoir, model and mode. There is
no accuracy percentage without measurements. Configure measured ml/m² or ml/min;
whole-cycle calibration includes dock washes, so separate wash dosing is enabled only
with `calibration_scope: floor_only`. Low-water calibration also requires explicit
reservoir semantics and a measured remaining threshold.

## Nothing to do when you update

- **Installed earlier from HACS as a Dashboard (card only)?** Nothing changes. That entry keeps
  working and keeps getting updates as before. The card's data – tank balance, history,
  forecasts and settings – comes from the integration. Without it the card lists your robots as
  Home Assistant reports them, says in one line where the data comes from and sends no requests;
  administrators also see a short note, which can be closed, about
  [moving to the integration](#move-to-the-integration).
- **Adding the integration** next to that entry is optional and takes no clean-up. When both are
  installed, the card loads from exactly one of them – the newer copy, and the integration's
  copy when both have the same version – and switches by itself when either is updated or
  removed. You do not edit resources, there is no repair to confirm, and your cards and their
  configuration stay as they are. The sidebar panel loads the same copy as your dashboards.
- **YAML-managed resources** are never edited. The integration adds the card as a frontend
  module only when your resources do not list a copy that can load. To list the integration's
  copy yourself, use `/ha_vacuum_water_monitor/ha-vacuum-water-monitor.js` with `type: module`.
- Removing or disabling the integration hands the card back to the Dashboard entry, if it is
  still installed.

Browser-only v4 tank counters are not imported; press **Refilled** once when the tank is full to
set the baseline.

### Move to the integration

Further development and support continue in the integration; the card on its own gets fixes
only. Only the integration provides the tank water balance and refill tracking for each robot,
session history, forecasts and per-model consumption learning, Home Assistant entities, the
`mark_refilled` action and the refill reminder blueprint, Repairs that guide the setup, the
sidebar panel and access rules for household members.

HACS keeps an installed entry in its category, so the Dashboard entry cannot download the
integration itself:

1. In HACS, open Vacuum Water Monitor and remove the **Dashboard** entry.
2. Restart Home Assistant. HACS (or Marketplace) now lists Vacuum Water Monitor as an
   **Integration**; download it there.
3. Restart Home Assistant again and add **Vacuum Water Monitor** in Settings → Devices &
   services → Add integration.
4. Reload the browser.

You do not copy files or edit resources: the integration adds the card to your dashboards by
itself, and your cards keep their configuration. Between steps 1 and 3 the cards show an error
("Custom element doesn't exist"). Without HACS, copy `custom_components/ha_vacuum_water_monitor`
from the source archive as described under *Installation* instead of steps 1–2; the Dashboard
entry can then stay.

### Przy aktualizacji nic nie trzeba robić

- **Instalacja z HACS jako Dashboard (sama karta)?** Nic się nie zmienia. Ten wpis działa dalej
  i jak dotąd dostaje aktualizacje. Dane karty – stan zbiornika, historia, prognozy i ustawienia –
  pochodzą z integracji. Bez niej karta pokazuje roboty tak, jak widzi je Home Assistant, mówi
  w jednej linii, skąd pochodzą dane, i nie wysyła żądań; administrator widzi też krótką,
  zamykaną informację o [przejściu na integrację](#przejście-na-integrację).
- **Dodanie integracji** obok tego wpisu jest opcjonalne i nie wymaga sprzątania. Gdy
  zainstalowane są obie, karta ładuje się dokładnie z jednej – nowszej kopii, a przy tej samej
  wersji z kopii integracji – i przełącza się sama, gdy któraś zostanie zaktualizowana lub
  usunięta. Nie edytujesz zasobów, nie ma naprawy do zatwierdzenia, a karty i ich konfiguracja
  zostają bez zmian. Panel boczny ładuje tę samą kopię co dashboardy.
- **Zasoby w YAML** nie są edytowane. Integracja dodaje kartę jako moduł frontendu tylko wtedy,
  gdy zasoby nie wskazują kopii, która może się załadować. Kopię integracji możesz wpisać sam:
  `/ha_vacuum_water_monitor/ha-vacuum-water-monitor.js` z `type: module`.
- Usunięcie lub wyłączenie integracji oddaje kartę wpisowi Dashboard, jeśli nadal jest
  zainstalowany.

Liczniki zbiornika z przeglądarki (v4) nie są importowane; gdy zbiornik jest pełny,
naciśnij raz **Dolano**.

### Przejście na integrację

Dalszy rozwój i wsparcie są w integracji; sama karta dostaje tylko poprawki. Tylko integracja
daje bilans wody w zbiorniku i śledzenie dolewek dla każdego robota, historię sesji, prognozy i
uczenie zużycia dla modelu, encje Home Assistant, akcję `mark_refilled` i blueprint przypomnienia
o dolaniu, naprawy prowadzące przez konfigurację, panel boczny oraz reguły dostępu dla domowników.

HACS zostawia zainstalowany wpis w jego kategorii, więc wpis Dashboard nie pobierze integracji:

1. W HACS otwórz Vacuum Water Monitor i usuń wpis **Dashboard**.
2. Uruchom Home Assistant ponownie. HACS (lub Marketplace) pokazuje teraz Vacuum Water Monitor
   jako **Integration**; pobierz go tam.
3. Uruchom Home Assistant ponownie i dodaj **Vacuum Water Monitor** w Ustawienia → Urządzenia
   oraz usługi → Dodaj integrację.
4. Odśwież przeglądarkę.

Nie kopiujesz plików i nie edytujesz zasobów: integracja sama dodaje kartę do dashboardów, a
karty zachowują konfigurację. Między krokami 1 i 3 karty pokazują błąd („Custom element doesn't
exist”). Bez HACS skopiuj `custom_components/ha_vacuum_water_monitor` z archiwum źródeł jak w
*Installation* zamiast kroków 1–2; wpis Dashboard może wtedy zostać.

## User access

An administrator can configure visibility, reading and actions for water, settings and measurements in the card's Settings → User access. Rules can select household members and restrict robot entity IDs. Home Assistant's own read or control permissions remain an upper bound; VWM does not grant access to a resource that Home Assistant denies.

VWM rules control VWM's card, API, subscription data and actions. Native entity states remain visible according to Home Assistant permissions for each entity: denying access to the vacuum does not automatically deny access to a separate water sensor. Private measurement records, calibration banks and their provenance are not broadcast in native entity attributes or VWM change events. Authorized VWM views retain the details. Home Assistant Diagnostics remains administrator-only.

On a new install (5.16 or later) with no explicit VWM rules, household members (non-administrators) can view everything and use the water actions (**Refilled**, **The tank is empty now**, **Undo**), while changing settings and measurements is for administrators. An install updated from an earlier version keeps the access it had: household members can still change settings and measurements, and rules left at "Default" are saved as "Household". Automation calls without a user context are retained. Once an administrator configures any rules, calls without an identifiable user are denied; use an authorized user context for those actions. An unavailable capability keeps its entity ID and customization but cannot be operated until its signal returns.

## Privacy

- **By default, nothing is sent.** The integration works locally and sends no data unless an administrator explicitly grants consent.
- **Optional shared consumption database (opt-in, off by default).** After explicit administrator consent in the full panel, the integration sends rounded per-robot summaries to Cloudflare at most once a week following a new tank cycle. GitHub Action temporarily reads pseudonymous records for individual robots, including rare configurations, in memory to calculate statistics; only aggregates for cohorts of **at least 5 pseudonyms** are published under **CC BY 4.0**. Technical metadata can indirectly identify a device. Records expire 52 ISO weeks from the start of the last update week and are subsequently cleaned up. Turning sharing off stops uploads but does not erase existing records; use the separate deletion button and retry if it reports an error. A SHA-256 hash of the pseudonymous ID remains indefinitely to prevent replay after deletion; after expiry a hash and the first receipt week remain for cohort assignment. These hashes are pseudonymous. Within one consent, updates retain the original cohort. After re-consent or deletion, a prior attempted contribution blocks further submissions for that local entry. Loss of state or a new entry can bypass this protection; the threshold cannot guarantee distinct physical robots. Previously published aggregates may remain. See [PRIVACY.md](PRIVACY.md) for the exact data and controls.
- No CDN-hosted assets.
- The integration does not transmit maps, room names, entity IDs, names, MAC/IP addresses, serial numbers, accounts, daily dates, or registry identifiers.
- Diagnostics downloads stay local and redact user-assigned names; they are not anonymous
  exports. Before posting diagnostics publicly, remove household identifiers and timestamps
  using the [sanitization guide](docs/diagnostics-and-calibration.md#share-a-useful-sanitized-report).
- **Confirmed measurements and optional sharing (off by default).** History and Settings
  offer saved physical measurements, exact local JSON preview and consent for that packet.
  On first use, choose **Not now** or **I’d like to learn more**. Both keep sharing OFF;
  declining leaves normal tracking and calibration available. Your choice persists in
  this Home Assistant installation across restarts and upgrades. Revisit it in Settings.
  Learning more explains the data and opens the optional section without granting consent.
  Nominal tank calibration is not published as measured consumption. Download the reviewed
  packet and attach it manually to the [maintained measurement form](https://github.com/MacSiem/vacuum-consumption-data/issues/new?template=measurement.yml).
  The link opens a blank form and does not send the packet. Technical model/settings,
  firmware and measurement metadata can indirectly identify a device; GitHub shows your
  account. Turning sharing off clears the preview and consent. Request withdrawal in the
  dataset repository; public copies may remain. Contributions require maintainer review
  and cannot activate runtime rates. See [privacy](PRIVACY.md) and
  [measurement instructions](docs/diagnostics-and-calibration.md).
- Administrator dashboard placement also keeps private local before/after dashboard
  configurations, the creating HA user ID, dashboard path and timestamp. The sidebar's
  **Dashboard backups** shows only the active administrator's records. They can contain
  household entity IDs and card configuration: do not share them as sanitized measurements.
  These records persist across restarts. The newest backup of every dashboard is always
  kept, plus the ten newest others; older ones are removed when a new one is saved.
- Names of phones (`notify.mobile_app_…`) are shown to administrators only. Other people in the
  household see how many phones are chosen, not which ones.
- Tank state is stored locally by Home Assistant in its normal storage area and is included
  in Home Assistant backups.

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## Support

- [Buy Me a Coffee](https://buymeacoffee.com/macsiem)
- [PayPal](https://www.paypal.com/donate/?hosted_button_id=Y967H4PLRBN8W)

## License

MIT, see [LICENSE](LICENSE).

## Evidence, diagnostics and data

See [per-model and per-integration coverage](docs/coverage-report-2026-09-05.md),
[measurement and Diagnostics instructions](docs/diagnostics-and-calibration.md) and the
[runtime consumption contract](docs/runtime-consumption-contract.md). The catalogue lists
researched candidates, not a promise of hardware-verified support for every SKU; per-model
consumption data grows through the [open dataset](docs/consumption-database.md).

For a real volume sensor configure `water_volume_sensor`, its `water_volume_reservoir` and a
matching `tracked_reservoir`. Only mL/L are accepted; percent, mode enums and an unknown unit
cannot masquerade as volume, and measurement gaps fail closed instead of falling back to
estimates. **Refresh detected profile** (⚙️ Settings → Model and capacity) releases a profile
lock while keeping your settings, calibration and history.

See the [5.9.0 feature and acceptance matrix](docs/release-acceptance-5.9.0.md) for verified code paths and remaining live checks.
