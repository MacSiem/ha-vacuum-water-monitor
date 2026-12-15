# TapoVac-ADV: experimental RV50 support

VWM 5.13 consumes the existing [TapoVac-ADV integration](https://github.com/jan-tdy/TapoVac-ADV), domain `tapo_rv30`. Install and configure that integration separately. VWM reads Home Assistant states; it does not connect to TPAP, store Tapo credentials or send robot/dock commands.

The upstream authors report testing the RV50 Pro Omni (EU). VWM's automated tests use synthetic producer-shaped telemetry. Actual values and firmware behavior on the issue #10 tester's robot still require verification. This is an estimate, not a direct measurement of water in ml.

## Install

TapoVac support ships in the stable **5.13.0** release (it was introduced in the 5.13.0 betas) and remains experimental.

1. In HACS, open Vacuum Water Monitor and update to **5.13.1** or newer (use **Update information** first if the update is not listed).
2. Restart Home Assistant, then refresh the VWM dashboard. Check that VWM reports **5.13.1** or newer.
3. If TapoVac-ADV is not installed, follow its [installation guide](https://github.com/jan-tdy/TapoVac-ADV#installation-via-hacs): add its repository to HACS as an Integration, download, restart, then add and configure **TapoVac-ADV** in Settings → Devices & services. Keep credentials in that integration, not in an issue comment.
4. Keep Matter connected. Open VWM and confirm **Link robot** only if the suggested Matter and TapoVac entries are the same physical robot. VWM selects the Matter programme automatically and keeps one tracking owner. No YAML or manual rate entry is needed. See below before starting a new full-tank cycle.

To return to stable, use HACS Redownload, explicitly select **v5.12.0**, restart Home Assistant and refresh the dashboard. Returning to stable does not add native TapoVac support; choose the existing Matter owner for that workflow. Do not mark a partially used tank as full just to restart learning.

## Inputs and safe defaults

| Input | Use |
| --- | --- |
| `clean_area` vacuum attribute | Cumulative session area, only when the exact same-entry, same-device area-unit select reports `m²` |
| `clean_time_min` | Observed session minutes, converted to seconds internally |
| `water_level` | Setting off/low/medium/high; off vetoes dosing; does not show remaining water |
| `mop_attached` | False vetoes mopping; true alone never proves active mopping |
| `status_code` / Status sensor | 1 permits cleaning; 2 means mapping; 15 or `Washing Mop` identifies a dock wash attempt; missing/unknown states open a telemetry gap |

Area and time counters are used as alternatives, never added together for one floor interval. No inferred ft² conversion is enabled: upstream's imperial mapping has not been independently verified, and its area sensor always labels values m². With missing or imperial area units, area accounting is disabled. The observed `clean_time_min` counter and an explicitly confirmed current mop mode can still support automatic nominal learning after three compatible full tanks, without a manually entered rate. An independently established time calibration remains an optional alternative. Missing counters do not authorize a wall-clock guess.

## Link the same robot in the card

TapoVac-ADV does not currently expose an unambiguous vacuum-only versus active-mopping phase. Keep Matter connected: its selected cleaning programme supplies the missing intent signal, while Tapo supplies the observed area/time and water setting. Neither programme nor a mounted mop measures physical water flow. A sequential plan such as Vacuum then Mop does not identify its current phase and cannot activate accounting by itself.

When VWM suggests that the Matter and TapoVac entries are the same robot, press **Link robot** only after confirming this. VWM automatically uses the single linked Matter cleaning-mode select, including labels such as `Vacuum and Mop;Deep Clean`. Matching names or models alone never authorize sharing. A shared registry identity can also establish the link. Ambiguous sources remain unbound. Explicit advanced bindings retain priority.

The selected control is discovered again from the current registry, rather than saved as manual card YAML. Unlinking, removal or loss of the control revokes the automatic binding. Native status, mounted-mop false, water off and unavailable/unknown programmes still veto accounting. Changes are reflected in the open card without reloading the page.

No manually entered rate is needed. Confirm a genuinely full tank with Refilled, use the robot normally, and press **The tank is empty now** when the tracked tank runs dry. VWM observes `clean_time_min` during eligible cleaning intervals. After three compatible full-to-empty tanks, it can use a private nominal whole-tank rate starting with the next confirmed full tank. Before then the rate stays unknown. Missing counters, active counter resets, telemetry gaps, changed settings or a refill during a partial cycle invalidate that sample. The 5% residual remains an assumption, not a measurement.

From 5.16 native Tapo without your own rate uses the labelled rotating-pad class prior per m² (7 ml/m², 120 ml per mop wash, ±50 %, scaled by the water level), never a time dose. Your own rate replaces that estimate; an empty-tank calibration takes precedence over the estimate and also scales your own rate (the card shows "your rate × correction"). Advanced existing `usage_ml_per_m2`/`usage_ml_per_active_minute` configuration can still use independently established per-level coefficients (`low`, `medium`, `high`); ordinary use does not require users to perform or enter manual measurements.

The two vacuum entities may appear as separate robots in VWM. Confirm their duplicate relationship in the card and choose one tracking owner before using both connections. Matching model names are insufficient. Linking prevents a second balance and shares only the selected Matter programme. It never adds counters together or transfers calibration banks. Keep the existing Matter workflow until you are ready to start a genuine full-tank cycle with native tracking. Switching to native counter-based tracking starts its own full-tank learning context after an honest full-tank baseline; an old time calibration is not a measured area rate.

## What the source inspection actually establishes

| Data | TapoVac-ADV in HA | Matter in HA | Consequence for VWM |
| --- | --- | --- | --- |
| Session area / time | `clean_area`, `clean_time_min` | No corresponding counters in the inspected VWM adapter | Use native counters, with verified units |
| Water setting / mounted mop | `water_level`, `mop_attached` | No equivalent confirmed tester telemetry | Settings and hardware presence, not flow |
| Selected wet/dry programme | No such exposed field | RVC clean-mode select, subject to the robot's supported modes | Borrow only after confirmed physical identity |
| Current physical wet phase | Not established | Selected programme does not establish pump flow | No physical-accuracy claim; reject sequential-only intent |
| Actual consumed ml | Not established | Not established | Calibrated estimate only |

The local protocol has more fields than these two HA integrations publish. Independent RV50 research in [opentapovac](https://github.com/tobixen/opentapovac/tree/b53d2cc3d73d57164e54bfee2ae16c23e74108da) documents `getCleanAttr(type=global).clean_type`. Both inspected Tapo HA clients discard that field. More importantly, global settings can differ from the current room task, so simply exposing it would not prove the current phase. `clean_mode` / `getCleanStatus.clean_status` describe spatial tasks such as whole-house, room or zone, not vacuum-versus-mop mode.

The same research documents currently unused `getCleanStatus` flags for washing, loading/unloading mops, mapping and relocation, and `getBaseStatus.clean_water` / error 26 for an empty or missing dock tank. These are potential future station-state inputs, not water-volume readings or confirmed complete wash counts. Neither inspected HA producer exposes a complete event contract for VWM. No invented `type=current` or per-wash ml getter is assumed.

RV50 observations show mop removal/attachment during sequential tasks, but [the upstream research TODO](https://github.com/tobixen/opentapovac/blob/b53d2cc3d73d57164e54bfee2ae16c23e74108da/TODO.md#L93) explicitly leaves vacuum-only with a mounted mop unresolved. That evidence does not justify making attachment a positive mopping signal. Protocol/source verification and synthetic HA tests do not establish every field's behavior on the tester's firmware.

## Floor water and station water

No confirmed consumed-water volume, tank-volume reading or completed-wash counter was found in the inspected API. `getVolume` controls speaker volume. Dock probes such as `getBackWashMode` and `getDryMopMode` confirm features/settings, not actual washes or their water use. Other getters in [cavefire/tapo-vacuum-ha](https://github.com/cavefire/tapo-vacuum-ha) expose additional settings, without a verified water dose.

Use floor-only rates only with measurements that exclude station washes. A whole-dock-tank calibration includes station consumption and must not be labelled as physical floor flow. Do not add a guessed wash dose or count a wash because a dock control exists. A detected actual wash attempt can use a separately configured, independently established wash dose for the dock clean reservoir. Repeated observations count once; a whole-cycle rate already includes washes. Without a known dose VWM does not invent one. A wash status alone does not prove completion or measured volume.

## Hardware test checklist for issue #10

1. Record the TapoVac-ADV version, robot firmware and actual entity IDs. Check attributes and the Area Unit select before, during and after a session.
2. Compare `clean_area` and `clean_time_min` with the Tapo app. Verify resets between sessions and behavior after pauses/reconnection. Confirm metric units; do not change robot settings just to pass a test.
3. Verify the confirmed mode reports vacuum-only and current mopping correctly. Vacuum-only with the mop mounted, mapping, water off and missing/unknown mode must leave water use unchanged.
4. Record water-level changes and ensure new settings start a new calibration context. Do not reuse coefficients across settings without measurements.
5. During normal use, confirm full and empty tanks and check provisional progress across three compatible tanks. No manual water measurement is required. Independent physical-volume validation and separation of station/floor consumption remain separate engineering acceptance criteria; nominal repeatability does not establish those results.
6. With Matter and TapoVac enabled, confirm the duplicate link and one accounting owner. Check that history/settings survive restart and that no second tank is accumulating usage.

Source inspection pinned on 19 October 2026: opentapovac `b53d2cc3d73d57164e54bfee2ae16c23e74108da`, TapoVac-ADV `887050da97aa63db1ca0fd39b7d61aa97a9bf796`, cavefire `265a24f9f17536a646d18efaa57bdcbd428d9009`. Latest stable HA was 2026.10.2; the latest published beta 2026.10.0b7 predates it. Source/CI inspection is not a robot test or proof that TapoVac works on every HA beta.

## Tagged upstream station signals

[TP-Link specifications](https://www.tapo.com/en/product/tapo-rv50-pro-omni-robot-vacuum/specs/) list 95 ml in the robot, 5 L clean and 4 L dirty in the dock; these capacities are not consumption rates.

[TapoVac-ADV v7.11.1](https://github.com/jan-tdy/TapoVac-ADV/tree/fc7c6e82e3d8b3b5185d07188fa68481fe6cbc65) maps status 15 to `Washing Mop` and reports the label through a same-entry Status sensor; its vacuum attributes no longer include the raw status code. The Error sensor labels code 26 `Clean Water Tank Empty Or Missing` and code 27 `Dirty Water Tank Full Or Missing`, reporting only the first error. VWM does not bind these error labels as water anchors: empty versus missing and full versus missing are unresolved, and dirty water is not clean-water evidence. A separately scoped alarm/quality integration would require explicit device binding, ambiguity and transition handling; these labels do not establish volume or a refill. Hardware behavior remains unverified.
