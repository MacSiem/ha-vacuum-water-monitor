# Changelog

## 5.20.0 (2026-12-31)

Update through HACS and restart Home Assistant. Settings, calibration, entities and history are kept. *(There is no separate 5.19.0 release; all 5.19.0 improvements are included here.)*

### New
- **Optional shared consumption database (off by default).** After a one-time administrator consent in the full panel (asked at the 1st open and, if skipped, once more at the 10th open; never on tiles or dashboard cards), the integration can send an allowlisted aggregated summary at most once a week (only after a new closed tank cycle) under **CC BY 4.0** — without an account or data that identifies you; publicly only aggregated results from at least 5 distinct robot pseudonyms are shown. Older choices or "learn more" do not enable it. Settings provide one-click disable, preview of the last-sent packets for all robots, and **Delete my data from the server**.
- **Expanded model catalog (135 → 148 profiles, 7 → 34 with verified `model_ids`).** Added 8 Narwal profiles, 4 Ecovacs profiles (`X9 PRO OMNI`, `T80S Omni`, `T30 Pro Plus`, `T30S Pro Omni`), Roborock `Q8 Max`, verified Roborock/Ecovacs/Dreame/MOVA model IDs, and EU-EN capacities for eufy Omni S2 (`2500 / 1800 ml`). Learned robots' base rates are protected across catalog updates so existing estimates and calibration factors do not shift.
- **Dreame L40 Ultra AE and MOVA V50 Ultra Complete support.** Recognizes Dreame L40 Ultra AE models (4500 ml clean-water tank, 4000 ml dirty-water tank) and MOVA V50 Ultra Complete model identifiers, keeping the existing labelled estimates.
- **Dreame scheduled and shortcut runs.** Shortcuts started manually or by a schedule are now tracked using the shortcut's own settings instead of pausing the water count.

### Changed
- **Keep estimating after an automatic refill following an empty alarm.** When the dock clears a confirmed empty-tank alarm, counting continues assuming a full tank, clearly labelled as an assumption with a wider range. Confirming on the card stays optional; lid-only openings without an empty alarm still stay unknown until confirmed.
- **Autonomous repeatability calibration.** Repeated empty-to-empty cycles without user confirmation can now refine the estimate once three consecutive cycles agree within a plausible range, while keeping them separate from user-confirmed calibration and guarding against single partial refills.
- **Percentage without guessing ml for unknown capacities.** When a robot's tank size in ml is unknown, three agreeing empty-to-empty cycles allow showing a percentage remaining without inventing a litre or millilitre capacity.
- **Approximate estimates for unknown mopping robots.** Models not yet in the database — including Dreame robots with mop signals — now receive a clearly labelled approximate estimate out of the box and refine it as you report empty tanks. Robots without mopping signals still receive no estimate.
- **Honest starting range before first calibration.** Until you confirm your first empty tank after a full refill, the displayed range reflects how uncertain that estimate really is instead of being capped at ±40%. The earlier ±40% cap was too optimistic; already-calibrated robots are unchanged.
- **Keep estimated balances running through missing settings or unknown water levels.** On estimated profiles, if a setting temporarily drops out or the robot reports an unrecognized water level during mopping, counting continues using the last known value of that run (or a neutral fallback) with a wider range and without teaching calibration from that tank. Custom rates and verified profiles remain strict.
- **Keep your learned scale across routine firmware updates.** On estimated profiles, routine firmware updates carry forward your robot's learned scale with a wider range until the next calibrated tank on the new firmware.
- **Dock water transfers and wash-tray cleaning.** Water moved from the dock to the robot's tank no longer resets or double-counts a dock tank. For a tracked robot tank, an automatic transfer is recorded as an unconfirmed refill unless you have declared full-refill practice. Unmeasured tray cleaning widens the displayed range without guessing a volume.

### Fixed
- **Dreame custom user rates keep level during phase conflicts, gaps and phase boundaries.** Dreame robots with a user-entered rate no longer drop to an unknown water level when the native mopping state conflicts with an unavailable or stale cleaning mode (including CleanGenius); the cycle is marked less certain with a wider range and stays out of clean calibration. Physical volume sensors remain strict.
- **Dreame CleanGenius, brief telemetry gaps and phase changes.** On Dreame models using labelled estimates (including L40 Ultra AE and X50 Ultra with all settings bound), a sweeping pass no longer turns the water level unknown when the global mode is still set to mopping, brief telemetry drops while controls are locked bridge continuously up to 300 s (widening the range and keeping strict profiles unchanged), area growth across a dry/wet phase change is counted conservatively with a wider range instead of dropping the level, and autonomous empty-to-empty learning now works in CleanGenius runs.
- **Dreame task-locked controls and idle station states.** CleanGenius hidden controls, task-locked mop controls, unused wash-frequency thresholds and idle station states (such as waiting for a task) no longer pause the water count or reload open dashboard cards while the robot sits at the dock. After a clean unlock with the same setting, the tank can calibrate normally.
- **Dreame mode switch mid-tank.** If a Dreame robot learning from full-to-empty run time switches cleaning mode mid-tank, earlier usage is kept and remaining floor is estimated by area with a wider range, without double-counting or corrupting calibration.
- **Dock status when station signals are unavailable.** Unavailable or unknown station sensors now show a neutral question-mark icon with readable contrast in light and dark themes, and the dock summary says *Station signal unavailable* instead of *No station alert* when no station sensor is reporting. A detached mop pad keeps its existing shade.
- **Last tank event row no longer repeats signals.** When a refill was confirmed by both the lid and clean tank signals, the *Last tank event* row names each signal once instead of repeating it.

## 5.18.0 (2026-12-22)

Update through HACS and restart Home Assistant. Settings, calibration, entities and history are kept.

### New
- **Dirty-water tank (#26).** If your robot reports that the dock's dirty-water tank is full or missing, the card now says so directly. If it does not (for example Ecovacs), the card shows an estimate, clearly marked as one: the clean water used since you last emptied the tank. Press **Emptied** on the card, on the robot's device page or with the new `mark_dirty_tank_emptied` action; on the card you can undo it for 30 seconds. There is a sensor for automations and a notification when the tank is almost full and when it is full. The size comes from the model database when it is known there with a source; otherwise you enter it in Settings → Model and capacity, and until then nothing is estimated. Robots without such a tank look exactly as before, and the clean-water count and its calibration are not touched.
- **The card and the sidebar panel are now fully in Italian.** Missing Polish texts were added too, for example the messages after saving.

### Changed
- **Phone names stay with administrators.** Other people in the household no longer see names such as `mobile_app_anna` in the card; they see how many phones are chosen.
- Dashboard backups no longer pile up. The newest backup of every dashboard is always kept, plus the ten newest others.
- An action or card used while the integration is not loaded gets a clear message in your language instead of "unknown action".

### Fixed
- Water held while the robot phase is unknown stays in the dirty-water cycle in which it was used, even if it is settled after the tank was emptied or a refill is undone.
- The Repair for an unknown tank capacity opens correctly and lets you save its size.
- Station status icons have stronger contrast in the light theme, and narrow card labels have more room.
- If the integration could not start, it now cleans up after itself, so the next attempt starts fresh.
- Downloaded diagnostics no longer contain phone names.
- The list of dashboard backups shows a short local date and time; on a phone the raw time was cut off.
- The open model list in Settings no longer makes the page wider than the screen on tablets; long labels wrap. Its tank sizes now use your language's number format (Polish "4000 ml" instead of "4,000 ml").
- **Warnings and states are readable in the light theme.** The card's warning banner (card paused, history held, duplicate robot), the station states, filter life, the water-level labels in the model database and the message after a failed action now use the theme's text colour; the colour stays on the background, border or icon. Filter life also shows an icon that tells whether it is running out.
- On a narrow phone the percentage in the compact card stays on one line.
- Card editor: each checkbox is on the same line as its label, and the card variants have names (Tile, Compact, Full) in English, Polish and Italian instead of `tile`, `compact`, `full`. Your configuration is unchanged.
- Polish: the Repair that asks you to confirm a full tank says that it is about a refill at the dock.
- Italian: the title of the small tile is the shorter "Acqua robot", so more of it fits; a very narrow tile still shortens it.
- Screen readers get a named region for the diagnostic report.

## 5.17.0 (2026-12-18)

Update through HACS and restart Home Assistant; settings, calibration, entities and history are kept. Downgrading to 5.16.1 keeps working: the new data is stored next to the old keys, which are not rewritten.

### Changed
- **Vacuum-then-mop tells the phases apart (#26).** In a sequential mode (Ecovacs "mop after vacuum", Roborock "vacuum then mop", Dreame "mopping after sweeping", Matter "Vacuum then Mop") the robot washes its mop at the dock before it starts mopping. A mop wash that follows cleaned floor (m², or active minutes without an area counter) and after which the robot returns to the floor is now taken as the end of the vacuum phase: only the floor after it is counted as mopped. A wash before anything was cleaned (the pre-wash) and the wash at the end of the run are not taken as that boundary. A robot that reports its phase (a "mopping"/"sweeping" status, Matter current phase) is counted by that report. Floor water of a run whose phase is not known yet is held until the run ends (the station dries the mop, or 10 minutes without activity) and then counted as before: by the mopped share learned from earlier runs of this robot, or, without one, as if all of it was mopped. If two runs in a row show no wash between the phases, the floor water is counted live again.
- **Separate calibration per mode.** A tank emptied with at least 80 % of its water in one mode (vacuum-then-mop or vacuum-and-mop together) teaches that mode's correction; a tank that mixed the modes, or whose vacuum-then-mop phase was not detected for much of its water, teaches nothing ("not learned: this tank mixed …" in Diagnostics). The existing correction stays the vacuum-and-mop one.
- **Honest range from your refills.** The range of the water level now comes from the real errors of the last tanks emptied after a full refill (up to 8 per mode), not from a fixed band. The card shows the range in litres and what it rests on: "3.6–3.8 L · from 3 refills · last Dec 17" (PL "3,6–3,8 L · z 3 dolań · ostatnie 17 gru"). Litres have one decimal and both ends are rounded outwards, so the range is never narrower than the estimate and never shows the same number twice; a range without spread is one value, an empty tank is "0 L". The low-water notification uses the same text. All other litres on the card (remaining, used, the incomplete estimate, the tile, the week's water and the threshold litres) also have one decimal, rounded normally ("3,8 L", not "3,84 L" next to a ±20 % range); sensor states, attributes and Diagnostics keep their exact values. All numbers on the card (litres, percentages, m², counts) follow the Home Assistant profile's number format (comma or dot), and the language when the format is set to follow it; the English support report keeps the English format. Before the first full refill it says "Estimate … · more accurate after the first refill to full". The percentage is in Diagnostics ("Estimate uncertainty" and "Uncertainty from"), not on the main card. In a synthetic benchmark of 300 robots per mode the range covered the real level in at least 85 % of tanks for every tank number; the median error in vacuum-then-mop mode fell from about 29 % to about 5 % from the fifth tank.
- **New attributes on the water sensor: `uncertainty_source` and `uncertainty_refills`.** `uncertainty_source` is `refills` when the range comes from your own tanks emptied after a full refill and `prior` while it still is the starting band; `uncertainty_refills` is the number of those tanks (up to 8 per mode, `0` with `prior`). Both are `null` when no band applies. They are shown in the card text "from 3 refills" and can be used in templates; sensor states and the other attributes are unchanged.
- After the update the range starts from the empty-tank history already stored (the first tank, which scored the starting estimate, is left out).
- **Settings that change water use.** Each run is charged with the settings active at that moment, so a change between refills counts only from when it happened. The water level stays a known factor in the rate. Until the robot's first tank emptied after a full refill, the mop route, passes and the dock's mop-wash settings (mode, frequency or area/time threshold, temperature) keep their own calibration combinations as in 5.16.1 (kept for a downgrade); after it, the setting model below takes over. A different model, tank or rate never shares a calibration. Mop washes are counted as the robot reports them, so the wash frequency enters through them.
- **One learned effect per setting value.** Instead of a separate calibration for every combination of settings, the robot learns one scale plus one effect for each setting value it used (water level, mop route, passes, cleaning mode, mop-wash settings), from all its tanks together. A combination never used as such (for example "deep route" with "high water level") is predicted from the tanks that used each value; a value with no tank yet starts from the robot's scale, with a range of at least ±25 %. A change in the middle of a tank is counted from that moment: the tank teaches both values. Water the scale does not touch (a measured volume, a dose of the model profile, vacuum-then-mop water) is kept apart. In the benchmark with setting changes between and within tanks (300 robots per class, seeds 7, 11 and 23) the error at the 90th percentile from the third tank fell to about 12–16 % (median about 5–6 %), with the range covering the real level in at least 87 % of tanks at every tank number.
- A robot that already learned its scale before the update keeps that scale until three tanks emptied after the update have taught the setting model (fewer if it had learned from fewer tanks), so one new tank never replaces several learned ones. On real tanks of a Roborock S8 MaxV Ultra the first tank after the update would otherwise have missed by about 13 % on average instead of about 9 %.
- Before the first tank, a labelled estimate counts a second mopping pass at about +30 % and a deep route set apart from the rate at about +20 % (a quick route about −10 %); a rate of your own is never multiplied. Your tanks replace these as soon as they measure them.
- A robot model the database does not know starts from the mop system of its series when the database's models of that series agree (for example a new Roborock Qrevo Edge: rotating pads; a "Flow" model: roller) instead of the flat generic rate. It stays labelled as a generic estimate with the same starting range.
- Diagnostics list which water-relevant settings the robot's integration reports ("Settings in the estimate") and which it does not ("Not reported by the integration"). A setting that isn't reported is not guessed.

### Fixed
- **A clean-water alarm with the lid closed is an empty tank, also after a lid sensor blip.** A lid or tank sensor going unavailable or unknown and back is never a lid opening, so a Roborock dock's sustained clean-water alarm with the lid closed still shows 0 L, charges no water to runs until the refill, and teaches the estimate like "Tank empty" (seen on an S8 MaxV Ultra, whose lid sensor dropped off Zigbee 40 min before the tank ran empty). Lifting the tank with the lid open stays a refill to full, top-ups included.
- **A mode change during a run no longer hides the water level until the next refill.** When a setting changed mid-run and the interval that spans it could not be bounded exactly (for example the change was seen a few seconds late, or arrived from a linked Matter program), the level showed "unknown" until the tank was refilled, on a Roborock S8 MaxV Ultra for 21 hours after a switch from mop to vacuum-and-mop. That interval is now charged at the higher of both rates and widens the range by its uncertain share; the tank stays visible and only stops teaching when that share is large. A change that cannot be estimated at all (a setting without a rate) pauses the count only until the run has ended, then the level is shown again with a range wider by 10 points and the tank does not teach. Robots without an area counter (Matter) bound the change with their active-time estimate. Signal loss (a control that becomes unavailable) still pauses the count as before.
- **The first square metres of a run are no longer lost when the area counter skips 0.** Ecovacs, Roborock and Dreame report the cleaned area per task; the sensor often still shows the previous task's area when the robot already reports cleaning, and its first update can be a small value (30 m² → 5 m²) instead of 0. 5.16.1 took that drop for a counter glitch: the area before it was not charged (about 50 ml per run on a roller robot) and the tank was marked interrupted, so it could not teach the calibration. While a run has not counted any area yet, such a drop now starts the new task's count. A drop after the run has counted area is still treated as an interruption.
- **A damaged storage file no longer stops the card or the tick.** Wrong types in the stored data (a text where a timestamp belongs, a list instead of a tank record, junk entries in the empty-tank history or the session lists) are repaired once when the file is read; the rest of the data is kept and one warning in the log says how many values were repaired. Before, one bad history entry blanked the whole card ("Could not display the card.") and a text timestamp made the water tick fail every minute. (PL: Uszkodzony plik danych nie zatrzymuje już karty ani liczenia: błędne typy są naprawiane raz przy odczycie, reszta danych zostaje, w logu jest jedno ostrzeżenie.)
- **No negative times or absurd numbers on the card.** A session dated in the future shows as today (or by its date when it is more than a day ahead) instead of "-26675d ago", a negative duration is left out, and values that cannot be a real session (water above 1000 L or area above 100 000 m² for one run) show as unknown instead of a number with 25 digits; maintenance intervals are capped at "36 500+" days and no longer break inside the number. (PL: Sesje z przyszłości pokazują się jako dziś, bez ujemnych czasów i nierealnych liczb.)
- **An offline robot is named.** When the robot's entity is unavailable the card shows "Robot unavailable" (PL: "Robot niedostępny") instead of "Idle" and "OK"; the water level stays as the last known one and says so. (PL: poziom wody to ostatni znany stan.)
- **The message under "Save notifications" and "Send a test" stays visible (seen since 5.16.0).** After saving, the server update re-drew the Settings tab and the message disappeared, so it looked as if nothing happened although the save and the test had worked. The message now stays for 8 seconds, also after the re-draw, and goes when you change the tab. The test message says what was really sent ("Test sent: notification in Home Assistant, pixel" instead of the internal name `persistent_notification`) and names a selected phone that did not get it; "No notification channel is selected" appears only when nothing is selected. (PL: Komunikat pod "Zapisz powiadomienia" i "Wyślij test" zostaje widoczny po odświeżeniu zakładki i mówi, co naprawdę wysłano.)
- Many robots: the robot tab shows the full name as a tooltip, and the narrow tile says "Unknown" instead of a clipped "Tank state unknown" (the full text is its tooltip).

## 5.16.1 (2026-12-18)

Update through HACS and restart Home Assistant; settings, calibration, entities and history are kept.

### Fixed
- **Vacuum-then-mop keeps a known water level (#26).** In a sequential mode (Ecovacs "mop after vacuum", Matter "Vacuum then Mop", Dreame "mopping after sweeping", Xiaomi "sweep then mop", SmartThings "mop after vacuum") whose robot does not report the running phase, 5.16.0 made the level unknown after every run and raised the Repair "Is the clean-water tank full now?" each time. Now such a run is counted as a labelled estimate: every cleaned m² (or, without an area counter, every active minute) at the robot's mopping rate, plus mop washes, with a wider tolerance (±75 %) until the next full refill. This errs towards more water used, so warnings come early rather than late. The card says "Vacuum-then-mop mode: … an estimate (±75 %)"; the simultaneous mode is counted more closely. Robots that report the phase (a "mopping" or "sweeping" status) are counted as before, and a water-volume sensor always wins. Such a tank never changes the learned calibration and its runs are not used to learn a rate. The level still becomes unknown, with the Repair, when data is really missing: no rate at all, a signal gap that could not be bridged, or a counter reset.
- A Repair "Water count paused" that 5.16.0 opened stays until you confirm the tank is full (the water of that run was really not counted); after that it does not come back for vacuum-then-mop runs.
- The Repair no longer shows a raw "Source: unknown" or an ISO time with microseconds. It reads "Recorded on 16 Dec 2026, 14:15 (signal: cleaned-area counter)." in Home Assistant's time zone, and leaves the signal out when it is not known. The card's unknown-balance note and Diagnostics (Last accounting interruption, Balance restored) also use Home Assistant's time zone instead of the browser's, and the interruption reasons are worded instead of codes.
- SmartThings "vacuum and mop together" is now counted as mopping; before it was charged 0 ml.
- Polish service description: "przycisk Dolano w karcie" instead of the English button name.
- Card Diagnostics speak the card's language: in Polish the device calibration, tank percentages, validation error and empty-tank reasons are no longer in English ("5 zbiorników / korekta ×1,36"). Numbers use the local decimal separator ("-11,8%"), and a tank that did not teach the calibration without a recorded reason reads "not used for calibration" instead of "Reason unavailable".
- One date-and-time format across the card (Diagnostics, History, alerts, Recent refills), following the Home Assistant profile: language, time zone and 12/24-hour clock (12-hour without a leading zero). Before, Diagnostics could show 12-hour time while History showed 24-hour time.
- Numbers follow the card's language on every tab: History's "Inspect chart point" list and table read "68,2%" in Polish instead of "68.2%" (and no long fractions such as 43.900000000000006%), and the water supply line reads "ok. 12,5 sprzątania".
- History dates have a month name like Diagnostics ("Dec 6, 5:35 AM", "6 gru, 05:35"; the year is shown when it is not the current one) instead of a numeric date such as 12/6/26.
- Diagnostics show the assigned signals as one row with their number ("13 signals") instead of 13 identical "Assigned signal" rows; the entities stay in "For reporting".
- Repairs name the button Home Assistant really shows: Polish "Zatwierdź" everywhere (one Repair said "Prześlij"); English "Submit", Italian "Invia".
- 12-hour times have no leading zero everywhere in the card, also in charts and measurement periods ("Today 7:12 AM", not "07:12 AM"); 24-hour times keep "07:12". The recorded-cycle list in Settings no longer adds a zone offset such as "GMT+1".
- The small "tile" card keeps its text visible: Refilled and The tank is empty now are round icon buttons in one row inside the tile (their names stay as a tooltip and for screen readers) instead of wide buttons that spilled over the next card on wide screens. In half a phone grid (Small view at 360/390 px) the icon gets smaller and only Refilled is shown, so the level and percentage are never cut; on a card narrower than 160 px the tile shows the value and opens the card for the buttons. After Refilled or The tank is empty now the tile shows only Undo (with its countdown as the button name) until it expires, so the value stays whole.
- The estimate band is the same everywhere: the card's "uncertainty ±75%" for a vacuum-then-mop run (±50% when vacuuming and mopping together), the Diagnostics row and the support report all use the value the integration reports.
- The Diagnostics "For reporting" text is English in every card language (also its values and numbers), so it can be pasted into a GitHub issue as is.
- Polish counts use the right form: "1 sprzątanie", "3 sprzątania", "6 sprzątań" in History's weekly summary ("1 session" in English).
- Settings → Prepare optional future measurements: the "no unmeasured transfers" checkbox is now in Polish.

### Added
- **Italian translation** of the integration: setup, options, Repairs, entity names, services and the water notifications (Italiano). Other Home Assistant languages keep English. The card stays in English and Polish; its button names are quoted in English in the Italian texts.

## 5.16.0 (2026-12-16)

Update through HACS and restart Home Assistant; settings, calibration, entities and history are kept, and the card switches to the new version by itself.

**Refilled and The tank is empty now, right on the water card (#26)**
- The water card shows **Refilled** at the top, next to the ring, without opening anything. Robots that cannot tell by themselves that the tank ran dry (for example the Ecovacs T90 Pro Omni) also get **The tank is empty now** there, the same robots that have this button on their device page.
- After either button, **Undo** stays available for 30 seconds and puts back the previous state. Undoing The tank is empty now also removes what that tank taught the calibration. Undo is refused once the robot has used water since, and the card says so.
- One press sends one request, also when the button is tapped twice. The card confirms in your language ("Zapisano dolanie…", "Refill saved…") instead of a short "Done!".
- The button entity is now called **The tank is empty now** / **Zbiornik jest teraz pusty**, and in Polish **Dolano** instead of "Dolane", matching the card. Existing entities keep their entity IDs; on a new installation the empty-tank button's entity ID follows the new name (for example `button.<robot>_the_tank_is_empty_now`), so check automations that you copy from an older setup.
- Household members who may view but not act see the buttons greyed out with the reason.
- After **The tank is empty now** (or when the station reports an empty tank) the card says plainly what to do: "Tank empty — press Refilled after filling" / "Zbiornik pusty — po napełnieniu naciśnij Dolano", with the ring at 0% when the tank size is known and never "Tank state unknown". The forecast reads "Refill the tank to resume the forecast." / "Napełnij zbiornik, aby wznowić prognozę." The alert is titled **Tank empty** / **Zbiornik pusty**, names where the signal came from and states once that the level is an estimate.

**Refilled on the first phone screen, a shorter Settings tab**
- On a 390 × 844 phone, **Refilled** is visible without scrolling in the sidebar panel and on the card. The optional measurement-sharing question is now one collapsed line, "Optional measurement sharing", below the robot, next to **How it works**. With more than four robots, the robot chips form one row that scrolls sideways. In the panel, **Add to dashboard** and **Dashboard backups** moved below the card.
- Settings opens with its section headings (Robots, Refilling, Thresholds, Signals, Calibration, Model and capacity); open the one you need. The model list is collapsed, loads when you open it and has a search box.
- Secondary text has at least 4.5:1 contrast on the card's tinted panels in light and dark themes.

**Settings are for administrators on new installs**
- Updating keeps the access you had: household members who could change settings and measurements before still can, with no steps from you. Rules left at "Default" are saved as "Household", which is what "Default" meant before 5.16.0. Other rules and automations without a user are unchanged.
- On a new install, household members (non-administrators) can view Settings and measurements but not change them: the controls are greyed out with the reason, and adding robots is hidden. The integration refuses every settings and measurement change from them. They keep **Refilled**, **The tank is empty now** and **Undo**. An administrator can change this in Settings → User access.

**Water notifications out of the box**
- Without a blueprint or YAML, each robot now gets a Home Assistant notification when its cautious water level reaches the warning threshold, again at the critical threshold, and when the tank is confirmed empty (PL/EN, with the robot's name and the water left as a range). One notification per robot, replaced by the next event and removed after a refill.
- Settings → Notifications: switch each event on or off (warning, critical and empty are on; "water balance unknown" is off), turn the HA notification off, and pick phones with the Home Assistant app (notify.mobile_app_…). **Send a test** sends one right away. Changing this needs the settings permission.
- Each event is sent once per tank; the memory lives in the integration's storage, so a restart, an unavailable robot or a briefly unknown level never repeats it. A confirmed full refill re-arms the events. The refill-reminder blueprint stays for advanced use.

**Unknown models, reinstalled integrations, renamed sensors**
- A robot model the database does not know, in a supported integration (for example a new Roborock or a Matter robot), that shows it mops now gets a labelled generic estimate (±65 %, per m² when the area is reported, otherwise from active time): "Generic estimate for an unknown model — calibrates after The tank is empty now". Your own rate, an empty-tank calibration and saved measurements still take precedence; Dreame keeps learning from its nominal full-to-empty time. Until you enter the tank size, the water card asks for it at the top ("Enter the tank size", with a field for people who may change settings) and the Repair stays.
- Removing and re-adding the robot's integration keeps history, calibration and settings: the new entry with the same robot identity takes over the old one when the old entry no longer exists.
- Renaming the entity ID of a bound lid sensor, refill button or manually assigned signal updates the assignment, so refill detection keeps working. A bound refill sensor or button that no longer exists raises a Repair and a setup step: "The refill sensor or button does not exist — choose it again in Settings → Refilling"; a manual signal bound to a missing entity says "entity does not exist — choose again".

**Repairs in the card's words**
- The "water count paused" Repair names the reasons in words, the same as the card ("the cleaned-area counter jumped or restarted during cleaning"), instead of reason codes.
- Polish Repairs point to **Przypisanie sygnałów**, as the card calls it.
- A Matter copy of a Tapo robot is offered as **Link** / **Połącz** in Repairs too, as on the card, instead of "hide the copy".

**Refill-reminder blueprint**
- No second reminder after the sensor was unavailable or unknown (restart, reload, a briefly unknown balance); a reminder when the tank becomes empty, also when it was already below the threshold; several robots in one automation; Polish descriptions.

**Your own rate and the empty-tank correction**
- A correction learned from a real empty tank still scales a rate you entered (it makes the estimate more accurate). The card now says so: Settings → Calibration and measurements and the details show "Your rate 8 ml/m² × correction 1.33 from the empty-tank measurement" (PL: "Twoja stawka 8 ml/m² × korekta 1,33 z pomiaru pustego zbiornika"). README, docs/tapovac.md and the runtime contract no longer promise that your rate "always wins".
- An empty-tank press that implies a factor of exactly 2.0 (for example at half a tank) is now treated as an outlier, as intended, and no longer enters the calibration window.
- README (5.12 section) and the runtime contract: before private time learning qualifies, a robot with a labelled class estimate is charged at the 5.16 active-time estimate; only without one does the remaining water stay unknown.

**Water level without a conversion factor**
- For a water level the model has no factor for (Roborock "custom", "smart_mode"), Calibration and estimate details no longer claim that "the average level is used". Nothing is counted for such a level, so the card says (PL/EN) that the remaining water is unknown until the next refill, and suggests a fixed water level or your own rate in Settings.

**Refill at the dock: one clear question**
- After the dock reports a refill (Roborock, Dreame, Ecovacs) without a lid or tank-removal signal, the level stays unknown, because a refill can be partial. The water card now asks at the top "Refill detected — is the tank full?" / "Wykryto dolanie — czy zbiornik jest pełny?" with **Yes, it is full** (same as Refilled, with Undo; household members with water access can use it) and **I always refill to full** (for people who may change settings): it confirms this refill, keeps the water counted since then, and later dock refills count as full automatically.
- Repairs shows "refill detected — confirm whether the tank is full" instead of a paused count with "reason_unavailable". The confirmation texts no longer promise that the dock starts counting on its own.
- A refill recorded only from a lid or a tank taken out (for example when you looked under the lid or washed the tank) can be taken back: **That was not a refill** next to the question restores the balance from before it plus the water used since; calibration is not touched. Undo is offered for 30 s; it needs the water permission.
- After a restart, a refill button's "unknown" state no longer makes the same press count as a second refill.

**Vacuum-then-mop modes are no longer counted as dry**
- In a sequential mode (for example Dreame "mopping after sweeping", Matter "Vacuum then Mop") the robot was charged 0 ml and the tank stayed full. Now, for every integration (before: Ecovacs only), such a run makes the level unknown unless the robot reports its current phase: a "mopping" status is counted at the usual rate, a "sweeping" status is dry. The card says why and what to do: choose the simultaneous mode, or press Refilled after filling the tank. TapoVac-ADV reports no mopping phase, so a linked Tapo in a sequential mode also stays unknown.

**Easier to read on a phone**
- Below about 450 px the ring and the buttons come first, the details follow.
- Icons replace emoji, no text is smaller than 12 px, and buttons are at least 44 px tall.
- The water range follows the uncertainty of the water used, as the integration computes it: with 0.37 L used of 4 L at ±50 % the card shows 3.45–3.82 L (no longer 1.82–4.00 L), and near empty the range reaches 0 L. The ring shows the estimate itself.
- The forecast note says what is missing: "The forecast appears after 3 mopping runs (recorded: 1 of 3)" / "Prognoza pojawi się po 3 sprzątaniach z mopem (zapisane: 1 z 3)".
- Long words are no longer split in the middle; only long entity names and codes wrap anywhere.

**Tapo RV50 Pro Omni over Matter (#10)**
- With Matter only, the robot reports when it mops but not how much floor it covered, so the remaining water stayed unknown. Now each mopping minute is counted at a labelled estimate (about 8 ml per minute: the typical 7 ml/m² for its mop pads times a typical 1.2 m² per minute), shown with at least ±75 % uncertainty. Press **The tank is empty now** when it runs dry; that calibration takes precedence, and your own rate always wins.
- With the TapoVac integration linked (**Link**), it works right after installation: TapoVac reports the cleaned area, so each m² is charged at the same labelled estimate as other rotating-pad robots (7 ml/m², 120 ml per mop wash, ±50 %), and a mop wash is counted once. No time estimate is used. Calibration and your own rate take precedence.

**A lighter card**
- The card file is about half the size (954 KB → 518 KB). The model list no longer ships inside it: the integration sends the models of your robots when the card opens and the full list when you open the model database in Settings. Models are recognised only by the integration.
- An open card updates only when one of its own robots changes, not on every change elsewhere in Home Assistant.
- Opening a dashboard no longer overwrites the integration's settings with the card's YAML. Only a robot the integration has no settings for yet takes the YAML once (for example `water_used_input` or other hooks), so a fresh install with hooks in YAML works. Saved settings are never replaced, and two cards with different YAML cannot overwrite each other. Change signals later in the card's Settings (Signal mapping).
- The sidebar panel loads a versioned script, so after an update it never keeps an old copy.

## 5.15.0 (2026-12-13)

Everything from 5.15.0-beta.1 to beta.6 in one stable release. Update through HACS and restart Home Assistant; settings, calibration, entities and history are kept, and the card switches to the new version by itself.

**Dreame X50 Ultra and CleanGenius (#32)**
- The X50 Ultra is recognised from the Dreame integration and from Matter. When the same robot appears through both, the card suggests hiding the Matter copy (**Hide duplicate**) and keeps the balance on the Dreame entry, because Matter exposes no water, wash or area signals. Nothing is hidden until you confirm, and **It is another robot** keeps both.
- The 26 regional X50 Ultra and 16 further X50 Ultra Complete model IDs listed by the Dreame integration use the same profile. Other X50 products (X50, X50 Pro, X50 Pro Ultra, X50 Master, X50 Plus, X50s and the Enhanced, Tracked and Ultra-Thin editions) are not mapped to it.
- The tank balance stays known when a task starts: while CleanGenius keeps wetness, route, customized cleaning or the wash settings unavailable at the dock, while Dreame locks CleanGenius, its mode, auto re-washing, auto re-cleaning or the cleaning mode during the run, and when the task begins with a mop pre-wash or with the station adding water. The settings read before the run carry the task and are checked again when they unlock. A restart during the run, stale settings or a real data gap still pause the estimate instead of guessing.
- The balance no longer resets at the dock when an optional setting is briefly unavailable.
- The clean-water tank status from the Dreame integration shows a missing tank or low water. It does not change the balance and is not counted as a refill.
- The X50 Ultra works out of the box with a labelled estimate: the typical rate for rotating mop pads (±50 %, about 7 ml/m² and 120 ml per mop wash), as for other models without a published rate. Your own rate (Maintenance → Your measurements) takes precedence. The Dreame mop pad humidity (slightly dry, moist, wet) selects the low, medium or high band; before, an estimate stopped at that unmapped setting.

**Roborock Qrevo, Saros 10R and S5 Max (#12, #40)**
- The card shows when the dock is washing the mop, including the French Roborock status ("Lavage de la serpillère").
- A brief loss of the area reading during cleaning keeps the balance when the counter resumes with continuous values and unchanged settings.
- Saros 10R and S5 Max are recognised through the native Roborock integration (from 5.14.4).
- Saros 10R tracks its 4 L dock clean-water tank out of the box (Roborock specification: 4.0 L clean, 3.0 L dirty).
- Diagnostics show "Not specified" instead of "unknown" when a model profile does not name the tracked tank, so it is not read as an unknown water level (#40).
- Qrevo Curv 2 Flow (a245) names its 4 L dock clean-water tank in the profile, the same way as the Saros 10R (Roborock FAQ; #12).
- An empty dock clean-water tank reported only by the dock's clean-water box (no dock error) is now taken as empty when the alarm holds with the tank in place (5 minutes with a lid sensor, 30 without). Before, the level stayed at about 15 % until the refill and the tank could not teach the calibration. A tank taken out for refilling is never read as empty.
- When the robot switches to a room's own settings during cleaning (for example from Standard to Intense mopping), the balance stays known. The few seconds around the switch are counted at the higher of the two rates, as an estimate; a tank with a large share of such estimates is not used to calibrate. The level becomes unknown only when the change cannot be bounded, for example when a setting has no reading.

**Ecovacs T90 Pro Omni (#26)**
- In "mop after vacuum" mode the card no longer shows a false full tank. Home Assistant does not report which phase is running, so the level is shown as unknown; a mop wash confirmed by the station is still counted when a wash dose is known.
- The T90 Pro Omni works out of the box with a labelled estimate for roller mops (±50 %, about 10 ml/m² and 200 ml per mop wash), like the Qrevo Curv 2 Flow. The water level setting is read in thirds of its range. The station's state is not used as an automatic refill or empty signal, so press **Refilled** after filling and **The tank is empty now** when it runs dry; that calibrates the estimate.

**TapoVac and Tapo RV50 (#10)**
- A dock mop wash ("Washing Mop" or the legacy code 15) is counted once against the clean-water tank when the wash dose is known (from 5.14.1, checked again for this release).

**Profiles, learning and the card**
- Refresh detected profile is a single action that keeps capacity, calibration and history (#13).
- Matter robots whose identity is split across device entries are matched to the right profile.
- With a compatible water-volume measurement and a completed-wash counter, VWM learns separate estimates for floor mopping and mop washes. Measurements stay local.
- A task started within a minute of pressing Refilled keeps the full tank; the area left over from the previous run is not counted as used water.
- The Automatic option shows which signals were detected, and the water card tells a tank status, a measured volume and an estimate apart.
- When the integration and a Dashboard (HACS plugin) download of the card are both installed, exactly one copy loads, the newer one, including pre-release versions.
- Low-water warnings come early rather than late: the warning and critical thresholds are checked against the water left if the tank used as much as the estimate's own uncertainty allows. The water sensor offers this as `remaining_percent_low` and `water_level_alert` (ok, warning, critical, empty) for automations; the shown level itself is unchanged.
- Calibration: after a full tank that was only inferred (lid opened and tank taken out), a tank that used less than predicted waits for a second such tank before it lowers the estimate, because a top-up leaves less than a full tank. Tanks that used more, and tanks you confirmed full, are learned at once.
- When the water level is unknown, the card says since when, why in plain words, and what to do (fill the tank, then press Refilled), for every household member, in Polish and English.
- A robot shared over Matter is suggested as a duplicate of its native entry when both report the same serial number, also when you have several robots of that maker. It stays a suggestion: you choose Hide duplicate or keep both. The serial number is not shown or stored by VWM.
- A water update that arrives while Home Assistant shuts down is no longer logged as an integration error; it is skipped, and the last saved state is used after the restart.
- An open card no longer rebuilds itself once a minute while nothing changes: the integration's routine check tells the cards only when a robot's water data actually changed.
- On phones the Add maintenance item and Log manual session forms give each field room instead of cutting the placeholders. Logged session values keep the number and its unit on one line. Diagnostics name roller mops and show a repeated explanation only once.
- Includes 5.14.2 to 5.14.4: word-only wrapping on phones, loading beside a manual sidebar panel, moving from the card to the integration with nothing to do.

## 5.15.0-beta.6 (2026-12-10)

- Dreame: keep a confirmed tank balance when a task starts while CleanGenius keeps wetness, route, customized cleaning and the wash settings unavailable at the dock. Settings that were already unavailable before the task no longer read as a data gap; they still pause the estimate when CleanGenius is off or when a setting drops out during the task (#32).
- Dreame: settings hidden by CleanGenius stay recognised while the station dries or the area counter changes at the dock, a task started soon after the previous one keeps the balance, and so does a task that begins with the station adding water (found in the #32 replays).
- Keep a full tank known when a task starts within a minute of selecting Refilled at the dock; the area left over from the previous run no longer reads as water already used (found in the #32 replays).
- Pre-release versions of the card are ordered correctly when the integration and a Dashboard download are both installed, and the download keeps its exact version in its address, so the browser loads the newer card.
- Includes everything from 5.14.3 and 5.14.4: the move from the card to the integration with nothing to do when you update, and native Roborock Saros 10R and S5 Max recognition (#40).

## 5.14.4 (2026-12-09)

- Recognize Roborock Saros 10R and S5 Max through the native Roborock integration and use their existing water profiles. (#40)

## 5.14.3 (2026-12-07)

- Nothing to do when you update: when the card is also installed as a Dashboard (HACS plugin) download, exactly one copy loads – the newer one, and the integration's copy at the same version. It switches by itself when the download is updated, downloaded again or removed, without a repair or a restart. Only the integration's own path and the two exact download paths are changed; a copy at any other path is left alone.
- YAML-managed resources are never edited; the integration adds the card as a frontend module only when the listed resources have no copy that can load.
- Removing or disabling the integration hands the card resource back to the Dashboard download when it is still installed.
- The sidebar panel loads the same card module as the dashboards.
- Without the integration, the card lists the robots as Home Assistant reports them, says in one line where its data comes from and sends no requests, instead of retrying and redrawing an error on every state update.
- Without the integration, administrators see a short note in the full card about the features only the integration provides, with a link to "Move to the integration" in the README. It can be closed and stays closed until the next minor version; household members and the compact and tile variants never show it. Once per minor version, an administrator's session also adds one Home Assistant notification saying that the integration is available in HACS (not repeated while it is still there).
- README: "Nothing to do when you update" and "Move to the integration" replace the manual upgrade steps from v4.

## 5.15.0-beta.5 (2026-12-05)

- Dreame: keep a confirmed tank balance when a task starts with a mop pre-wash or water top-up at the station while the robot still reports docked, and when the station status updates before the robot state. The settings read just before the run carry the task; stale settings, a restart during the run or a real data gap still pause the estimate (#32).
- Dreame: keep the selected cleaning mode while it is locked during a task, so mopping is counted with the mode read before the run instead of being skipped (#32).
- Card text wraps only between words on phones, long row values move below their label, status badges stay on one line, and the gauge stacks above the details on narrow cards.
- The integration always loads even when a manual sidebar panel already uses /vacuum-water-monitor; Repairs explains how to restore the built-in panel and points out a duplicate manual sidebar entry.
- The card reads theme colours only when the Home Assistant theme changes.

## 5.15.0-beta.4 (2026-11-26)

- Handle Dreame controls locked during cleaning using task-scoped evidence, and reject stale or unverified settings when learning or bridging area gaps.
- Treat an Ecovacs sequential mopping phase as unobserved when its state cannot be established, keeping uncertainty explicit.

## 5.15.0-beta.3 (2026-11-25)

- Preserve a confirmed tank balance when an optional setting is unavailable during an observed, settled dock interval; continue to flag uncertain water use and identify missing settings in interruption diagnostics (#32).
- Use the automatically discovered Dreame clean-water tank status to show low water or a missing tank without changing the water balance or recording a refill (#32).
- Show detected bindings in the Automatic option, and distinguish tank status, measured volume and estimates in the water card.
- Record the Dreame X50 Ultra's rotary mop pads in the model catalog. Consumption rates still require calibration evidence.

## 5.15.0-beta.2 (2026-11-25)

- Match Matter devices that expose a robot's identity across separate device entries to the corresponding vacuum profile.
- Explain when sparse telemetry limits water estimates and which measurements can improve them.
- Make duplicate-device suggestions more precise for Dreame X50 Ultra (#32).

## 5.15.0-beta.1 (2026-11-25)

- Recognize the Dreame X50 Ultra identifiers reported by Dreame Cloud and Matter. Existing settings and history are preserved when refreshing a detected profile.
- Show mop washing on the water card, including the French Roborock status. Preserve the water balance across a brief loss of the area reading when the counter resumes with continuous values and unchanged settings.
- Learn separate estimates for floor mopping and mop washes from compatible measured water use and a completed-wash counter. Keep measurements local and keep unavailable or unverified values explicit, including on Ecovacs T90.
- Consolidate refreshes when multiple robot entities are registered together.

## 5.14.2 (2026-12-05)

- Fix text breaking into one letter per line on phones: card text now wraps only between words; entity IDs and code samples can still break anywhere, and status badges stay on one line.
- The integration always loads even when a manual sidebar panel already uses the address /vacuum-water-monitor; Repairs explains how to get the built-in panel back.
- Repairs points out a second, manually added Vacuum Water Monitor sidebar entry (usually an old panel_custom entry in configuration.yaml), so the sidebar keeps one item.
- The card reads theme colours only when the Home Assistant theme changes, not on every state update.
- Keep card label and value rows readable on narrow screens: long values such as the last tank event wrap below their label instead of shrinking to a one-character column, and the gauge stacks above the details when the card is narrower than 520 px. History summary tiles and water-mode tags no longer split words on narrow screens.

## 5.14.1 (2026-11-25)

- Recognize TapoVac mop-washing status and count a separately established wash dose once for the dock clean-water reservoir; unknown doses remain unknown. A wash status does not establish completion or measured volume.
- Clarify regional model and integration evidence for Ecovacs T90 Pro Omni and Roborock Qrevo Curv 2 Flow without treating uncertain reservoir descriptions as measured capacities or consumption.

## 5.14.0 (2026-11-24)

- Keep refill evidence scoped to the correct reservoir, distinguish clean-water refills from dirty-water service and show confirmation evidence in history.
- Qualify forecast sessions consistently across sensors and the card; explain missing comparable data and show zero remaining when the tracked tank is confirmed empty.
- Improve water balance source selection, supported wet-distance accounting and plumbed-supply handling, while keeping uncertain or missing inputs explicit.
- Add conservative measurement and whole-session learning with source and quality boundaries, and expose its status and basis in settings.
- Document installation through Home Assistant Marketplace on 2026.11 and later, and through HACS on earlier supported versions. Physical accuracy still requires independent measurement.

## 5.13.1 (2026-11-22)

- Confirm a refill made after a long empty-water alarm as full when the dirty tank is emptied in the same lid opening: the clean-tank signal clearing during the opening now counts as the clean tank handled, instead of the opening being read as dirty-tank service.

## 5.13.0 (2026-11-22)

- Confirm full refills automatically from physical signals: on docks that report their tank boxes (Roborock) the lid opened with the clean tank taken out is a full refill, a refill gesture while the empty alarm is active is a full refill, and the history and card show the evidence and reason.
- Stop counting a lid opened only to empty the dirty tank as a clean-water refill. Without a lid sensor, a dock clean tank or a dockless robot's own tank taken out and put back while idle is a refill.
- Keep runs valid as calibration samples when the dock restores the routine's default settings after the run; a settings change makes a mixed run only when water is dispensed afterwards.
- Learn from confirmed cycles that overshoot the nominal capacity by up to 15% when a lid or dock tank signal watches refills; larger overshoots remain excluded as possible unreported top-ups.
- No longer read Roborock's detergent-cartridge signal as the clean-water tank.
- Includes all changes of 5.13.0-beta.1 to beta.3. Estimates remain derived from robot signals, not independent volume measurements.

## 5.13.0-beta.3 (2026-11-04)

- Track supported current robot settings and upstream status and area units more accurately; keep unavailable signals unknown and preserve calibration history across entity renames.
- Keep forecasts tied to comparable observed settings and explain when more comparable runs are needed; estimates are not physical volume measurements.
- Confirm a previously detected refill without erasing water already used, and distinguish a cleared station alarm from a confirmed full tank.
- Refresh the source-limited consumption dataset and model documentation without treating manufacturer declarations or synthetic simulations as physical measurements.
- Restore configured external water counters and remaining sensors, including initial YAML setup, unit conversion, unavailable-state recovery and source access checks; preserve existing history without resetting external helpers.
- Keep save confirmations visible through ordinary updates and make compact cards and narrow-screen tabs readable.
- Recognize the reported Ecovacs T90 Pro Omni identifier k2iwaq; physical signals, firmware behaviour and water accuracy remain unverified.
- Keep vacuum identity, calibration history and existing device associations across registry renames and refreshes; route shared tank actions to the selected balance owner.
- Preserve concurrent settings changes and report storage or binding-refresh failures, with scoped access and revocation for users and robot resources.
- Add standalone and dashboard views, compact and tile cards, a readonly preview, dashboard placement with undo, and first-use setup improvements.
- Preserve an unsaved history draft and active input focus during ordinary updates; restore normal interaction after leaving the card editor.
- TapoVac and model-specific physical measurements remain experimental; estimates and forecasts are not independent measurements of tank volume.

## 5.13.0-beta.2 (2026-10-19)

- After confirming that the TapoVac and Matter entries are the same robot in the card, automatically use its Matter cleaning programme without YAML. Refresh the linked control immediately and revoke it on unlink. Keep one accounting owner and preserve existing calibration banks.
- Explain the native counters, selected programme and unconfirmed physical wet phase separately. TapoVac alone still lacks a verified programme/phase contract; keep Matter connected. No new water coefficients or physical measurement claims.

## 5.13.0-beta.1 (2026-10-19)

- Read TapoVac-ADV (`tapo_rv30`) cleaning-area and minute counters and water settings directly from vacuum attributes, without implementing another TPAP client.
- Require an explicit mopping-mode signal; a mounted mop or non-off water level alone cannot start water accounting. Raw mapping and unknown statuses do not consume water.
- Bind the upstream area-unit select by exact same-device registry identity. Use metric area only. With unverified imperial or missing area units, the observed minute counter and a confirmed current mop mode can still support automatic three-tank nominal learning without a manual rate; independent time calibration remains optional.
- Preserve automatic full-tank learning using the native minute counter, with three compatible samples and no manual rate entry.
- Document explicit Matter/native linking, separate floor and station measurements, and the RV50 hardware validation checklist. No new water-use coefficients or measured-volume claims are added.

## 5.12.0 (2026-10-18)

- Learn a private nominal whole-tank time estimate after three compatible confirmed full-to-empty tanks on supported no-counter mop devices, including Tapo over Matter. Show provisional progress and the residual assumption; physical accuracy remains unestablished. Measured rates and volume sensors retain priority.
- Keep manual Tank empty available when a generic robot alarm has no verified scope for the tracked station tank. Show active nominal time accounting without the unrelated model-prior uncertainty band.
- Treat return-to-wash as transit. Actual washing, drying and independent wash cycles remain distinct; an aborted return does not consume a wash dose.
- Bind exact Dreame wash-mode, frequency, temperature and separate area/time-threshold controls. Preserve setting changes in calibration applicability without inventing ml from those controls.
- Keep unknown or sequential mop-mode labels from proving current mop activity.
- Show readable Polish/English diagnostics with escaped copyable reporting details, collapsible help that starts closed on mobile and remembers explicit closing, an explicit unknown-tank view, compact mode and a fuller visual editor. Keep editor drafts focused across unrelated HA updates.
- Use the shared HA-profile formatter for visible time/number labels and improve field, text, focus and action readability.

## 5.11.3 (2026-10-17)

- Keep the full area of a new task in session history when its first observation is already above zero, matching the area counted for water use.
- Exclude rejected area jumps from learned cleaning pace. The anomaly limit and incomplete-balance warning remain in place.
- Retain the first area interruption's numeric readings, units, interval and VWM version. Water diagnostics show these values in English and Polish, including after idle updates or a confirmed refill.
- These source fixes do not establish the cause of every reported interruption. Existing incomplete balances are preserved; no reset or extra cleaning run is needed for the update.


## 5.11.2 (2026-10-16)

- Stack water-summary labels and values in narrow cards so long refill descriptions remain readable at 320 px.

- Keep a complete water balance after Home Assistant restarts when a wash and cleaning session have already ended. A retained wash deduplication window no longer counts as ongoing water exposure after an observed idle/charging state.
- Preserve detection of interrupted active cleaning or washing, unobserved area changes, and the original accounting-interruption evidence. Existing incomplete balances remain explicit until a confirmed refill; no consumption or history is erased.

## 5.11.1 (2026-10-12)

- Accept a confirmed full-tank repair after the balance became incomplete, even within the refill deduplication window. Continue suppressing duplicate refill reports for a healthy balance.

- Reflow diagnostics into one column in narrow dashboard cards so the recorded reason codes remain readable.
- Retain the first accounting interruption and its recorded reason codes independently of later idle reads. Keep it after a confirmed refill or Repairs action, with the resolution source visible in card Diagnostics.
- Explain Repairs using those recorded codes rather than implying that another application controlled the robot. Preserve estimates, learning and sharing behavior; a user report without the original log still has an unconfirmed cause.

## 5.11.0 (2026-10-12)

- Combine water alerts with their source, time and a single action; correct Polish integration labels.
- Organize the card into Water, History, Maintenance and Settings, with keyboard navigation, 44 px tabs and reusable help. Group calibration, private measurements and sharing in Settings; preserve their existing API and consent behavior.
- Edit warning and critical thresholds in the card with administrator permissions, server validation, live integration-option synchronization, YAML override guidance and the existing reminder blueprint.
- Present existing water and supply estimates as uncertainty ranges, and show the last five tank comparisons with reasons and Chart/Data views. These compare against station signals, not physical measurements; independent accuracy validation remains open.

## 5.10.0 (2026-10-11)

- Ask once about optional measurement sharing with explicit Not now / Learn more choices. Persist the preference across restarts and upgrades, explain data minimization and publication terms, and allow changes in Settings without enabling sharing or inheriting packet consent.

- Keep Polish empty-tank and lid guidance explicit about confirmed full refills and nominal learning; remove stale translations that overrode these qualifications.

- Separate per-action consumption estimates from reservoir-level anchors; remove the unmeasured half-wash refund. Require explicit or prospectively declared full refills and complete coverage for nominal tank learning. Retain useful learning by exact context.
- Apply qualified local whole-cycle profiles to the real accounting consumer, replacing only the completed session’s provisional estimate. Retain available automatic estimates outside the measured domain and preserve dock-restored task settings in completed history.
- Add prospective technical collection settings, confirmed physical measurements, robust training/outlier qualification and independent validation summaries. Preserve historical context and let observed HA settings take precedence.
- Keep independent validation and uncertainty metadata from interrupting an unchanged fitted dose or discarding active exposure. Preserve conservative rebaselining when the rate, domain or eligibility changes, and adopt unchanged legacy fingerprints during upgrade.
- Replace legacy nominal-summary sharing with OFF-by-default confirmed-measurement preview, consent for the exact packet and manual maintained dataset intake. No automatic upload; document technical re-identification and withdrawal limits.

- Show recorded consumption between completed whole-cycle sessions; reserve provisional guidance for an open cycle, without claiming that an idle interval is a physical measurement.

- Name maintenance fields for keyboard and assistive technology in English and Polish. Show a usable entity name for manually configured robots without a saved display name.

## 5.9.1 (2026-10-06)

- Bind pending calibration confirmations to the reservoir capacity and rate identity. Preserve existing calibration history and accepted samples; an unscoped legacy pending value cannot confirm a new tank.

- Keep the final floor area and recorded mop session when a dock restores its next-task defaults. Reuse the last resolved floor dose, including numeric water-output ranges and verified floor profiles. Mid-run exposure across unknown setting changes remains incomplete and cannot train calibration.
- Show a confirmed empty reservoir even when earlier consumption is incomplete. Keep historical used water unknown and retain authoritative volume and transfer sensors.

## 5.9.0 (2026-10-06)

- Keep a deliberately selected model ahead of conflicting registry manufacturer metadata in both the integration and card. Keep its estimate sources, mop class and reservoir anchors together while retaining vendor-scoped automatic matching and authored settings.

- Expand source-verified reservoir capacities and mop classes. Select the dock clean-water supply rather than the robot buffer, retain regional and optional-accessory limits, and keep unsupported or conflicting specifications unknown.
- Reject implausible calibration factors instead of clipping them, including repeated cycles that exceed tank capacity. Keep refill tracking working after rejection. Preserve prior uncertainty until three accepted cycles and distinguish cycle agreement from physical accuracy; measured volume does not inherit a catalog prior.

- Reflow the water gauge and details in very narrow Sections cards; wrap long robot names and tab controls instead of pushing data outside the card.

- Respect a saved tank capacity in unknown-model guidance. Describe passing setup checks without promising verified consumption signals, and clarify the first-start requirements and manufacturer coverage.
- Refresh the bundled card resource when its content changes, even when the version stays the same.
- Localize missing-volume diagnostics and recorded/estimated history provenance, and keep open diagnostics expanded when data refreshes.
- Remove duck decorations from robot names and device views, including previously saved icons; preserve historical migration defaults.

- Give manual history fields accessible names with their units, and localize the help-dismissal button in Polish.

- Let a briefly unavailable cumulative area counter recover through the existing continuity checks without requiring a time-rate fallback. Do not invent a time dose or invalidate the tank before a short gap can be evaluated. Long gaps, changed settings and counter resets still leave the balance unknown.

- Explain a missing water-use rate in setup instead of repeatedly asking for a full tank. Keep unmeasured consumption unknown and document that the Tapo Matter profile needs a measured time rate; model recognition alone does not supply one.

- Format current, last and logged session water amounts with the existing millilitre formatter, removing binary floating-point tails while preserving original accounting records, estimate markers and missing values.

- Keep missing tank accuracy unknown in setup and diagnostics, preserve a genuine 0% error, and never claim learning from a rejected sample with an unknown legacy reason. Preserve missing volume, error and factor values as null in the optional calibration-sharing preview; no transmission is enabled.

- Keep informational descriptions readable in light and dark Home Assistant themes, including the card fallback styles.

- Preserve recorded consumption across area and active-time handoffs, distinguish mopping from vacuum-only operation, and count a mop-wash sequence once. Missing exposure remains explicit and excludes an incomplete tank from learning.
- Recognize S7 MaxV/a27 and the observed H50 Pro identifier `xiaomi.vacuum.ov42gl` independently of entity names, while preserving saved capacity, rates, calibration and history. A robot identifier does not establish an unverified dock capacity.
- Apply declared numeric water-output ranges and retain unknown values outside them. Keep authored rates separate from labelled model estimates and physical measurements.
- Localize model database explanations and estimate provenance in Polish, keeping manufacturer facts and unverified capacity separate. Use neutral source-link captions for the mix of manufacturer references and other supporting materials.
- Improve Polish and English setup, calibration and refill guidance. Unknown capacity stays unknown, missing battery telemetry is not shown as 0%, and unconfigured tracking does not claim ready signals.
- Register the bundled card automatically, preserve the selected robot and tab after reload, and keep independent calibration measurements optional.

## 5.9.0-beta.6 (unreleased)

- Keep water amounts and units together on narrow mobile screens, including incomplete recorded estimates.

- Show the recorded partial consumption estimate when the reservoir balance is incomplete; clarify that recording continues while remaining water stays unknown (English and Polish).

- Recognize the S7 MaxV robot family from its a27 registry identity and retail labels even after an entity rename; keep unverified dock capacities unknown.

- Stream water balance updates to authenticated household accounts through the integration subscription, so non-administrators receive changes without waiting for the five-minute refresh.
- Preserve compact event payloads and retained local history; align integration and card cache versions.

## 5.9.0-beta.5 (unreleased)

- Localize the primary water labels and diagnostics heading for Polish Home Assistant users in both bundled card copies. English labels remain available for other languages.
- Keep integration, cache URL and card versions aligned for the corrected asset.
- Add security reporting and license notices.

- Translate Polish cleaning/idle status, dock status, calibration/refill labels and diagnostics field names. Preserve integration identifiers and evidence codes.

## 5.9.0-beta.4 (2026-09-29)

- Register the bundled card as a Lovelace resource in storage mode so dashboard cards load after a fresh HA session. Reuse or update the existing resource, avoid double-loading a HACS copy, and keep the extra-JS fallback for YAML mode.
- Use the integration's configured tank capacity in the card, ahead of stale panel or model values. Show that tracked capacity separately from the model reference in the calibration panel, and refresh the card asset URL for existing HA browsers.
- Keep the card within Home Assistant Sections and replace the prominent support panel with a compact administrator-only link.
- Preserve unknown water-use and intensity states when the connected robot does not expose reliable signals; show a clear first-run state when no vacuum is configured.

## 5.9.0-beta.2 (unreleased)

- Show a clear first-run message instead of fabricated water readings when no vacuum is available.
- Improve the empty-state contrast in light and dark themes.
- Keep unknown output intensity and unknown uncertainty explicitly unknown; describe calibration only for verified signals.
- Bump the integration and card version together so Home Assistant requests the corrected card instead of its cached beta.1 URL.

## 5.9.0-beta.1 (2026-09-24)

Accuracy you can see: how long the water lasts, how far the estimate was on the last tanks,
and learning for robots whose dock cannot report an empty tank. Includes everything from
5.8.0-beta.1.

### Added

- **Cleanings left** sensor: how many cleanings the water left lasts at this robot's usual use
  (median of the last mopping runs), with *days left* as an attribute. Unknown until three
  mopping runs are recorded.
- **Tank empty** button on each robot (and in the setup panel for robots whose dock cannot report
  an empty tank): pressing it when the robot runs dry anchors the tank and teaches the estimate,
  like the dock's own signal. The next refill clears it.
- **Track record in the card:** the last empty tank (how far the estimate was before it learned),
  the typical error of recent tanks, and plain reasons when a tank is not learned (for example a
  partly filled tank).

### Fixed

- A robot device named "Vacuum" by an old single-device card configuration now gets the robot's
  real name (a name you set in Home Assistant is kept).

## 5.8.0-beta.1 (2026-09-24)

Set up without reading anything: every robot says what it needs, in the card and in Home
Assistant itself. Requires Home Assistant 2025.1 or newer.

### Added

- **Setup panel in the card.** For each robot the Water tab shows what was detected (model, tank
  size and where it comes from, expected accuracy, how refills are recognised) and asks only
  what is needed: is the tank full now, the tank size of an unknown model, or the mop signal.
  When nothing is needed it collapses to *Everything is working*.
- **Repairs.** The same questions appear in Settings → Repairs with one-step fixes: confirm a
  full tank, enter the tank size, or say whether a Matter robot is a copy of a native one. A
  missing mop signal is reported there too.
- **Entities on each robot's device:** *Tank size* (number), *Refill from dock automatically*
  (switch, only for docks that report refills) and *Refilled* (button). They work without the
  card, in the mobile app and in automations.
- **Diagnostics download** with the health report, detected signals and recent history; robot
  names are removed.
- **Refill reminder blueprint** (threshold and action of your choice).

### Changed

- **One tank size, newest choice first:** the *Tank size* entity (or the setup panel or Repairs)
  wins over the card configuration and the model database. The card, the sensors and the
  calibration all use it.
- **A run that waits off the dock ends.** When the robot's task flag stays on while it is paused,
  stuck or stopped away from the dock, the run is recorded as finished after 20 minutes idle
  (ending when the pause began); a new run starts when it really cleans again. A recharge at the
  dock in the middle of a task still keeps one run.
- First-run tip in the card rewritten (Polish and English).
- Minimum Home Assistant version is now 2025.1.

## 5.7.0 (2026-09-23)

Water estimates for every recognised robot that learn from your dock, every refill method,
and accounting that follows the robot as it happens. Tested for a week and over a full tank
on a live Roborock S8 MaxV Ultra (first tank: estimate 7.4% above the usable volume before
any calibration; recorded history replayed through the engine matches the live counter).

### Added

- **An estimate for every recognised model.** Model records carry tank capacities and a mop
  system; the estimate is labelled with its basis (fleet, owner device, manufacturer, related
  model, mop-system class or generic) and a fixed accuracy.
- **Automatic calibration from the dock's empty-tank signal.** Each empty tank compares the
  prediction with the tank's usable volume; the median of recent tanks becomes the robot's
  correction. A tank far outside the estimate waits for the next one to confirm it, and tanks
  with missing signals or with no refill since the last empty are not learned.
- **Every refill method resets the tank:** the Refilled button, automatic refill when the
  dock's empty error clears (with an off switch), an `input_button`/`button`, a tank lid or door
  sensor, and the new `ha_vacuum_water_monitor.mark_refilled` action. Reports within 10 minutes
  count as one refill. The *Last refill* sensor shows what reported it.
- **Accounting on entity changes** about two seconds after a bound entity changes, with the
  60-second heartbeat as a fallback.
- **Session history with water, area, duration and settings** for the last 50 runs; a run keeps
  its water through setting changes, a refill midway or a new task after an error.
- **One robot, two integrations:** a robot shared over Matter and added natively is suggested
  as a duplicate in the card; hiding it removes the empty copy, and it can be shown again.
- Optional anonymous calibration sharing (off by default, reviewed payload).

### Changed

- **One tank size everywhere.** The capacity in the card now drives the percentage and the
  calibration (before, sensors used the card value while calibration used the model's tank).
  Enter the volume you actually fill.
- State-changed events carry the live balance only (keeps them under the recorder's 32 KB limit
  and out of the database); the card reloads the history when a refill or a run starts or ends.
- An idle heartbeat no longer rewrites the Store every minute, and an open dashboard no longer
  reloads the full state on every Home Assistant state change.

### Fixed

- A mop wash is counted once per wash sequence, including Roborock's short wash status after
  emptying the bin and a task flag that stays on at the dock.
- Nothing is counted after the dock reports the clean tank empty until the refill, and the
  run that emptied the tank keeps its own water (the tank-level correction is not charged to it).
- Refilled no longer turns the balance incomplete or empties the tank again on the next update.
- Short unavailable readings are bridged instead of invalidating the tank; area cleaned just
  before a wash or the return to the dock is counted; small area steps accumulate.
- A vacuum-only run (water level off) uses no water; Roborock `extreme`, `slight` and `min`
  water levels are mapped.
- Vendor end states `charging_completed`, `sleeping` and `standby` close a run.
- Sensors of a robot not loaded at start-up get its registry name instead of `vacuum.x`.
- No deprecated device-registry calls (removed in Home Assistant 2027.8/2027.9).

### Upgrading from 5.6

- The tank balance and learned calibration are kept. A tank that 5.6 left without a baseline
  shows "unknown" until you press **Refilled** once.
- If you had typed a tank size in the card that differs from the model's, calibration now uses
  it; a correction learned before is kept and adjusts from the next empty tank.
- Old card-generated refill automations only reset DIY helpers; the card offers to remove them.

---

The entries below are the 5.7.0 pre-releases, kept for reference.

## 5.7.0-beta.7 (2026-09-23)

### Added

- **One robot, two integrations: the card asks.** A robot shared to Home Assistant over Matter
  and also added through its vendor integration showed up as two vacuums, the Matter one with
  empty sensors. The registry cannot prove they are one robot, so when the Matter robot's maker
  has exactly one native robot the card asks whether to hide the duplicate. Hiding removes the
  Matter copy's sensors and accounting and keeps the native robot's history; "It is another
  robot" keeps both, and a hidden duplicate can be shown again from the card. Nothing is hidden
  without the user's answer, and two native robots of the same maker are never guessed.

## 5.7.0-beta.6 (2026-09-23)

### Fixed

- No deprecated device-registry lookups: Home Assistant 2026.9 warns that
  `device_registry.async_get_device(identifiers=...)` stops working in 2027.8. The integration
  now reads its own devices through `async_entries_for_config_entry`, and a test keeps
  deprecated registry calls out of the integration code.

## 5.7.0-beta.5 (2026-09-23)

Beta: two issues seen right after installing 5.7.0-beta.4 on a live Home Assistant.

### Fixed

- **Smaller state-changed events.** Each accounting update fired an event with the whole tank
  history; with a full session history it passed the recorder's 32 KB limit ("Event data ...
  exceed maximum size") and, below it, every event was stored in the database. Events now
  carry the live balance; the card merges them per vacuum and reads the history as before.
- **Devices named after an entity id are renamed.** Installs from before 5.7.0-beta.4 keep a
  device called `vacuum.x` for a robot that was not loaded at start-up; it is renamed to the
  robot's name. A name set by the user is never changed.

## 5.7.0-beta.4 (2026-09-23)

Beta: fixes from a full live run of 5.7.0-beta.3 (two tasks, an error in between, eight mop
washes, each counted once; replay of the recorded run reproduces the live counter to 0.1 ml).

### Fixed

- **A run that restarts its area counter keeps its whole area in the history.** Robots with a
  per-task counter (Roborock `cleaning_area`) start a new task at zero when they resume after
  an error. The session now carries the area covered before the restart (46.8 m² instead of
  the last task's 23.4 m²) and keeps its water. A whole-cycle calibrated dose still treats a
  restart as an interruption, and a drop to a non-zero value is still a counter anomaly.
- **One refill, one history entry.** Pressing Refilled twice (or after the dock already cleared
  the tank) within ten minutes no longer erases the water counted in between; lid and button
  entities already used this window.
- **Readable names from the first start.** A vacuum whose state is not loaded yet when Home
  Assistant starts (Matter, slow integrations) got sensors named after its raw entity id; the
  registry name is used instead.

## 5.7.0-beta.3 (2026-09-23)

Beta: fixes found in a week of live testing of 5.7.0-beta.2 on a Roborock S8 MaxV Ultra. Each
fix is reproduced on recorded Home Assistant history replayed through the engine.

### Fixed

- **A mop wash could be counted twice at the end of a run.** Roborock's `*_cleaning` task flag
  stays on while the robot washes and empties the bin at the dock; it was read as "cleaning
  resumed", so a two-second wash status after the bin emptying was charged as a second wash
  (+150 ml on a S8 MaxV Ultra). With a status signal bound, only the status ends a wash now.
- **Sessions disappeared from the water history** when the mop settings changed during a run
  or the tank was refilled midway. The history keeps the run's water; such a session is still
  not used as a clean measurement for calibration or sharing. A broken count (counter reset,
  unbridged gap, missing rate) still leaves the water unknown.
- **One tank size everywhere.** The capacity entered in the card (`water_total_ml`) was shown by
  the sensors while calibration anchored to the model's tank. The engine now uses the same
  number; the dock empty anchor and automatic refill stay enabled. Changing it restarts the
  device's calibration, as any capacity change does.
- An idle heartbeat rewrote the whole Store every minute only to update its tick timestamp; such
  passes stay in memory until the next real write.
- Home Assistant's deprecated `device_registry.devices` mapping access in discovery.
- `scripts/shadow_capture.py` requested history without an end time and replayed only one day.

## 5.7.0-beta.2 (2026-09-16)

Beta: every refill option works, calibration survives real-world anchors, accounting follows
entity changes. Found by a pre-test audit of 5.7.0-beta.1 on a Roborock S8 MaxV Ultra setup.

### Added

- **Refill options that all reset the tank:** the Refilled button, automatic refill when the
  dock's empty error clears (now with an off switch), an `input_button`/`button` entity, a tank
  lid or door sensor, and the new `ha_vacuum_water_monitor.mark_refilled` action for
  automations and scripts. The *Last refill* sensor shows what reported each refill.
- **Accounting on entity changes:** a vacuum is recalculated about two seconds after any of its
  bound entities changes, with the 60-second heartbeat as a fallback. Disk writes from these
  updates are coalesced and flushed on shutdown.
- **Calibration confirmation:** before three tanks are learned, a tank outside the estimate's
  accuracy waits for the next tank to confirm it (a lifted tank or an unreported top-up no
  longer teaches the robot a wrong correction).
- Diagnostics for a tank awaiting confirmation, a water level without its own factor, bridged
  signal gaps and recent refills.
- Read-only shadow replay (`scripts/shadow_capture.py`) reports sessions against a reference
  counter, empty tanks, refills and dock-error transitions, in event or heartbeat mode.
- Home Assistant runtime tests (`tests_ha`) run inside a real Home Assistant core.

### Fixed

- The card's button and door-sensor refill methods created automations that only reset DIY
  helper entities, never the integration's tank; a lid sensor was also blocked by the dock
  contract. The card no longer creates those automations and offers to remove old ones.
- Pressing **Refilled** while the dock still showed its empty-tank error emptied the tank again
  on the next update.
- One unavailable reading of the robot, its status or its area during cleaning invalidated the
  whole tank. A gap of up to 5 minutes is now bridged when the mop settings are unchanged and
  the cleaned area kept pace with the robot (so a hidden wash is not skipped); a longer Home
  Assistant downtime still marks the tank incomplete.
- With automatic refill off, an empty error that flickers no longer counts as several tanks;
  an empty error first seen right after you reported the refill does not empty the tank again.
- Binding a different button or lid, or a button restoring an older press time after a restart,
  is not a refill; a lid closed shortly after the dock already cleared is the same refill.
- Refills reported by a button or lid are written to disk immediately.
- Area cleaned just before the robot heads to a wash or back to the dock was not counted.
- A wash the dock could not finish because it ran dry was charged in full (now half).
- Saving only a tank size in the calibration form switched the estimate to a whole-cycle rate
  and stopped counting dock washes; a saved scope now applies only to a measured rate.
- A tank size corrected in the card no longer silently turns off automatic dock refill.
- Roborock water levels `slight`/`min` map to low and `extreme` gets its own factor; a level
  without a factor is reported instead of silently averaged.
- A calibration window left behind by an older version after a rollback is ignored.
- A calculation that finished after a refill no longer overwrites that refill.

### Note

- Upgrading from 5.7.0-beta.1 restarts a learned correction once, because the estimates gained
  the `extreme` water level. Upgrading from 5.6 keeps the tank balance.

## 5.7.0-beta.1 (2026-09-15)

Beta: labelled estimates from the model database with automatic empty-tank calibration.

### Added

- **Every recognised model gets a water estimate.** Model records carry a mop system and,
  where available, a labelled estimate; class priors cover pad, rotating-pad and roller robots
  and a generic prior covers the rest. Each basis has a fixed, documented accuracy.
- **Automatic calibration from the dock's empty-water signal.** The median of the last eight
  tanks becomes the robot's correction; an abnormal tank and tanks with missing signals are
  skipped. The card shows the accuracy and the last tank results.
- **Automatic refill** when the dock's `water_empty` error clears to OK (Refilled stays as an override).
- **Optional anonymous calibration sharing** (off by default, reviewed payload, user-submitted).
- Roborock S8 MaxV Ultra estimate from owner-device accounting (S8 Pro Ultra by family
  transfer); Qrevo Curv 2 Flow (`roborock.vacuum.a245`) gains its sourced 4 l / 3 l capacity.
- Independent physics benchmark and card/backend parity tests in CI.

### Fixed

- Pressing **Refilled** no longer turns the balance incomplete one tick later (#12).
- A per-session cleaned-area counter restarting at zero is a new baseline, not a gap.
- Small area increments accumulate instead of being dropped.
- Restarts or unavailable robots while docked no longer invalidate the balance, and a later
  reason can no longer hide a missing rate.
- An unrelated dock error after an empty tank is no longer treated as a refill.
- A mop wash passing through docking/returning states is counted once.
- Changing mop mode or upgrading the dataset keeps the learned calibration.
- Missing capacities are shown as "unknown" instead of 0 / `null ml`; Polish labels in the
  English card were translated.
- A vacuum-only run (water level off) never uses water, and a whole-cycle user rate no longer
  adds or flags dock washes it already includes.
- An automatic refill clears an incomplete balance, and a session that ran entirely while the
  robot or Home Assistant was unavailable is reported as incomplete.
- Authored refill/anchor settings and a tank capacity that differs from the model are kept as
  configured; your own calibration replaces the estimate label and accuracy.


## 5.6.0 (2026-09-09)

### Fixed

- **A vacuum whose manufacturer is written in registry form is recognised again.**
  5.5.0 narrowed the catalogue by comparing the Home Assistant device-registry
  manufacturer for whole-string equality. Home Assistant reports vendor-formatted
  values such as `Beijing Roborock Technology Co., Ltd.` or
  `TP-Link Corporation Limited`, so the catalogue was narrowed to nothing and an
  otherwise exact `model_id` match was discarded. The vacuum then appeared
  unrecognised even though its model was present in the catalogue. Reported for
  the Qrevo Curv 2 Flow X (`roborock.vacuum.a245`) and seen for the Qrevo 5AE
  (`roborock.vacuum.a170`) and the Tapo RV50 Pro Omni (Matter `1797`).
  A known manufacturer is now also matched on token boundaries. A stated but
  unknown manufacturer still scopes the search, so a product id that is not
  unique across vendors stays unresolved rather than matching another brand.

- **The shipped consumption snapshot is reproducible from published inputs.**
  5.5.0 shipped a snapshot compiled from an uncommitted working tree of the data
  repository (`source_revision` ending in `-dirty`) that nobody could rebuild.
  The snapshot is now compiled from the committed data-repository revision, and
  a release test refuses any snapshot whose `source_revision` is not a full
  commit sha.

### Added

- Release gate: the bundled card under `custom_components/.../www/` must be
  byte-identical to the repository card, so a stale copy cannot ship.
- Regression coverage for registry manufacturer forms, for cross-vendor product
  ids and for snapshot provenance.

### Documentation

- `docs/consumption-roadmap.json` declared `local_git_created_not_public` and a
  stale revision long after the repository was public. Corrected.
- The changelog section describing the 5.5.0 content was still headed
  *Unreleased* and claimed no release had happened.

### Unchanged, and deliberately so

- **No consumption rates are shipped.** The dataset still contains zero approved
  consumption profiles and two manufacturer-declared, display-only quantities.
  A model with no measured rate reports `unknown` with a reason, and the card
  points to calibration. Coverage is not complete: the acceptance gate
  (`scripts/check_consumption_coverage.py --require-complete`) still exits 2 with
  `goal_complete: false` and 1023 unresolved criteria across 133 models.


## 5.5.0 (2026-09-05)

- Evidence-gated 133-record model/variant catalogue with five separate reservoirs,
  dated provenance, explicit regional/HA unknowns and no shipped consumption rates.
- Registry/MAC identity deduplication in backend and card preserves one history owner.
- Same-reservoir real volume takes precedence; unavailable inputs, counter gaps and
  context changes rebaseline safely. No inferred time rate or unproved full refill.
- Separate floor/wash measurement scope prevents hybrid double counting; automatic
  session history retains unknown volumes. Reprofiling preserves authored settings.
- Generated frontend catalogue, adapter contract fixtures, expanded regression checks,
  diagnostics and coverage documentation.

## 5.4.0 (2026-09-02)

- Added signal mapping for vacuums integrated through XiaoMi's official
  `xiaomi_home` and through `xiaomi_miot`. Both name entities after canonical
  MIoT properties instead of a Home Assistant `translation_key`, so previously
  every role stayed unresolved and usage could never advance. Roles are now
  matched on the MIoT property, always preferring the longest match so that the
  dock tank, the robot tank and the plain run status stay distinct.
- Added a manual **Signal mapping** section in Settings. Any role can be
  assigned to an entity of the same device by hand, which takes precedence over
  automatic detection; choosing *Automatic* hands the role back to detection.
  Only a genuine correction is stored, so a device keeps benefiting from future
  detection improvements.
- Fixed a duplicated vendor `translation_key` silently dropping a role. HA Core
  `xiaomi_miio` registers `is_water_box_attached` twice for mop-capable models,
  which removed the mop evidence for every such vacuum. Interchangeable
  binary/enum evidence is now resolved deterministically, while two competing
  measurements (area, duration, tank level) still refuse to guess.
- Roles with several equally ranked candidates are reported as ambiguous and
  flagged in the card for confirmation instead of failing silently.
- Added water-output level as mop evidence for MIoT integrations. Vacuums that
  expose a water level but no mop-mode or mop-attachment entity, such as the
  Xiaomi H50 and H50 Pro, previously failed the mop gate on every run. A level
  of zero now also ends mopping regardless of any mode label. This is limited
  to adapters whose level really is a water control: Roomba binds that role to
  `fan_speed` and Ecovacs' `water_amount` has no off position, so reading
  either as proof of mopping would have billed plain vacuuming as water. Only
  recognized numeric or documented level tokens count, because these enums are
  rendered in the user's own language.
- Lifetime counters are no longer mistaken for the current run. `total_*` and
  `statistical_*` properties are excluded, so a growing all-time total cannot
  be read as one session or crowd out the real per-run sensor.
- Descriptors expose the assignable same-device entities and their
  `device_class`, unit and `state_class`, so the card can offer a mapping even
  for integrations this build has never seen.

Note for Xiaomi H50 and H50 Pro owners: this release makes the robot's signals
resolve, which is what previously blocked everything. Xiaomi does not publish a
water-consumption rate for these models, so automatic estimation still needs a
measured calibration entered in the card — the release alone will not start the
counter.

## 5.3.0 (2026-09-01)

- Added per-integration machine-signal adapters for Roborock, Xiaomi Miio,
  Ecovacs, Matter RVC, iRobot Roomba/Braava, SmartThings, TP-Link, Dreame Vacuum
  and Valetudo. Unknown platforms now remain manual-only unless the user maps
  explicit same-device signals.
- Corrected integration-specific signal semantics: Valetudo area is normalized
  from cm², Roomba area follows the HA metric/imperial unit system, Dreame
  prefers `state` over `status` and preserves exact dynamic entity bindings,
  and Xiaomi Miio no longer misuses the non-vacuum `water_level` entity.
- Added a fail-closed mop gate. Vacuum-only/sweeping runs never consume virtual
  water merely because the vacuum is active or a water tank remains installed;
  exact Roborock and Dreame mopping states are covered by regression tests.
- Added area → duration → bounded active-time accounting, mode/intensity-aware
  rates, model-specific ranged water controls and Braava compound spray tokens.
- Added debounced low-water calibration with a configurable reserve, bounded
  learning and rejection of implausibly early alerts; exact empty and missing
  tank states remain distinct.
- Tightened station and Matter semantics: dock `water_shortage` now follows the
  debounced threshold path, generic station `cleaning` cannot count as a mop
  wash, and Tapo Matter accounting is gated by its real `clean_mode` signal.
- Improved profile/source diagnostics, uncertainty explanations, calibration
  controls, dock-state wording, typography and mobile readability.
- Corrected the S8 MaxV Ultra clean-water profile to the manufacturer-published
  4 l dock and 100 ml onboard tanks while keeping consumption rates explicitly
  labelled as estimates.
- Clarified the two intentional unknown states reported in issue #10: water sensors need
  a first full-reservoir refill baseline, while maintenance due needs a configured
  maintenance schedule. The HA entities now expose a machine-readable `state_reason`
  and `action_required`, and an exact Matter model `1797` post-refill regression test
  proves that Water remaining, Water used and Last refill become known after reset.

## 5.2.0 (2026-08-30)

- Fixed model detection to use the Home Assistant registry descriptor (model ID, model and catalog identifiers) instead of guessing from display names or manufacturer. The descriptor now supplies the canonical profile, capacity, reservoirs, confidence, evidence and same-device signal roles to the card.
- Fixed truthful tank initialization: before an explicit refill baseline, remaining water and used water are shown as unknown instead of fabricated `0 used / 100%` values. A real post-refill `0 / 100%` state remains valid.
- Added card diagnostics for profile resolution, tracked and distinct reservoirs, discovered raw status/area roles and accounting reason/evidence. Calibration saves now merge only the active device record.
- Tapo Matter uses the real `clean_mode` axis as an affirmative mop gate. A supported profile can apply a bounded, high-uncertainty cross-model active-time seed and learn from low-water/refill anchors; missing or vacuum-only mode fails closed, and no unexposed intensity is invented.

## 5.1.14 (2026-08-28)

- Isolation: Bento CSS is component-local in both frontend copies and cannot be captured from `window.HAToolsBentoCSS` by load order.
- Compatibility: raised the Home Assistant floor to 2024.7 for the static-path API used by the bundled-card registration.
- Performance: moved the bundled-card filesystem stat off the Home Assistant event loop.
- Security: removed the legacy global injector, which traversed and modified unrelated custom-card shadow DOMs.
- UX: restored the donate footer within this card's own shadow root.

## 5.1.13 (2026-08-22)

- Added manufacturer-sourced profiles and model aliases for Roborock Qrevo 5AE (`a170`), Qrevo Curv 2 Flow/FlowX (`a245`), Xiaomi H50/H50 Pro, and Tapo RV50 Pro Omni.
- Expanded the model database to distinguish clean/dirty dock tanks, clean/dirty robot tanks, tested maximum area per fill, water-flow levels, mop speed/lift/pressure, and model-specific wash/drying facts.
- Kept unpublished ml/m² and generic wash-cycle values unset. Xiaomi's published H50 Pro 180 ml pre-task and 120 ml mid-task values are shown separately and are not misused as one automatic accounting rate.
- Fixed custom calibration editing: drafts, focus, caret position and expanded state now survive Home Assistant/Store refreshes; saves are device-scoped, awaited, and show success or failure.
- Fixed server-side accounting to apply saved per-device ml/m² and mop-wash calibration.
- Fixed one physical mop-wash sequence being counted more than once when a vacuum transitions between internal wash statuses.
- Added Python accounting tests, model/profile render smoke coverage, pinned frontend test dependencies, and a CI invariant that both distributed card copies stay identical.
- Documented primary manufacturer sources and data-quality rules in `docs/model-capacity-sources.md`.

## 5.1.12 (2026-08-21)

- Security: escape configured and persisted device/maintenance icons at every HTML render boundary. The same sweep also escapes Home Assistant entity names, states, IDs, and error messages when they are interpolated into card markup.
- Tests: the runtime smoke test now proves hostile icon and Home Assistant values render as text in both distributed card copies.

## 5.1.11 (2026-07-18)

- Fix: threshold changes made in the integration Options now apply immediately. The options flow saved them, but nothing re-read them, so they previously only took effect after a Home Assistant restart.

## 5.1.10 (2026-07-18)

- Fix (UI): the small accent dot before section titles no longer detaches from the title text (it was pushed to the opposite edge by the header's flex space-between); it is now pinned next to the title.

## 5.1.9 (2026-07-18)

- Fix (#4): removing a manually-added device now works even when it is the last one. The card used the generic settings patch, whose empty-list guard refused the write, so the device silently reappeared with no feedback. A dedicated remove command persists the deletion and the card shows a confirmation / error toast.
- Fix (#3): the donate/support footer no longer flickers on state changes, tab switches, or view navigation — it is re-injected synchronously before paint.

## 5.1.8 (2026-07-17)

- Fix (UI): responsive tab bar — tabs stretch to fill the card width and wrap on narrow layouts instead of being pinned to content width and clipped (shared HA Tools tab styling).

## [5.1.7] - 2026-07-12

Fixes for [#1](https://github.com/MacSiem/ha-vacuum-water-monitor/issues/1) and
[#2](https://github.com/MacSiem/ha-vacuum-water-monitor/issues/2). Thanks @chris400!

- Fix: ghost "Vacuum" device created for users who added the card from the UI picker.
  The card's stub config carried a brand profile whose default `vacuum_entity` leaked
  into saved settings. The stub is now minimal, brand profiles can no longer inject an
  entity id, and the card only persists config devices whose entity exists in HA.
- Fix: one-time migration prunes previously saved ghost `configured_devices` (no matching
  HA entity and no tank history) and removes their leftover device registry entries.
- Fix: vacuums seeded from stored tank state are now named with their HA friendly name
  (e.g. "Roborock S7 MaxV") instead of the raw entity id.
- Fix: the card now works for non-admin Home Assistant users — websocket commands no
  longer require admin (authentication is still required).
- Docs: rewritten README with a "How it works" section, automatic-vs-manual table, quick
  start, entity/automation examples, and FAQ; new English screenshots (light + dark).
- Chore: removed committed `__pycache__` from the repo; aligned versions across
  `manifest.json`, `const.VERSION`, and the bundled card header (5.1.7).

## [5.1.6] - 2026-06-27

- Fix: large i18n cleanup — the setup banner, all 29 brand-profile notes, the refill notification, the auto-created automation alias, button/status states, and table labels were hardcoded in Polish; they now render in English. The bilingual `_t` table for the main UI is unchanged. The bundled card (repo root + integration `www` copy) is kept in sync.
- Docs: added a real card screenshot to the README.

## [5.1.5] - 2026-06-15

- Theme: dark/light now follows the active Home Assistant theme (luminance of --card-background-color) instead of OS prefers-color-scheme.
- Sync bundled card (root and integration www copy now identical, both themed).


## [5.1.4] - 2026-06-15

- Theme: dark/light now follows the active Home Assistant theme (luminance of --card-background-color) instead of OS prefers-color-scheme.
- Sync bundled card (root and integration www copy now identical, both themed).


## [5.1.3] - 2026-06-15

- Theme: dark/light now follows the active Home Assistant theme (luminance of --card-background-color) instead of OS prefers-color-scheme.
- Sync bundled card (root and integration www copy now identical, both themed).


## [5.1.2] - 2026-06-13

### Fixed

- **Card now auto-resolves the vacuum model profile (tank capacity) from the
  entity id** — a known model such as `vacuum.roborock_s8_maxv_ultra` shows its
  real tank size (e.g. 3000 ml) and tracks water out of the box, without the
  user manually picking a Brand Profile. Previously a discovered vacuum with no
  stored `brand_profile` rendered as "Generic / 300 ml / doesn't track water".
- Added `getGridOptions()` for correct sizing in HA's sections (grid) layout.
- Periodic `hass`-driven re-render is now gated by a vacuum-state signature, so
  the card no longer rebuilds every 10s when nothing changed.

## [5.1.1] - 2026-06-13

### Fixed

- **Water remaining/used sensors now know tank capacity from the vacuum model
  automatically**, without manual calibration. Capacity falls back to a built-in
  per-model database (ported from the card's `CALIBRATION_DATA`), auto-detected
  from the `brand_profile` or the vacuum entity id — e.g. a Roborock S8 MaxV
  Ultra resolves to 3000 ml out of the box. Unrecognised models still report
  `unknown` rather than a misleading percentage (mirrors the card's water calc).

## [5.1.0] - 2026-06-13

### Added

- Added Store-backed `sensor` platform entities for each known vacuum:
  water remaining percentage, water used since refill, last refill timestamp,
  and next custom maintenance due in days.
- Sensor entities refresh from the same Store write/tick path used by the
  bundled card, so automations and dashboards can react without opening the
  card.
- Added pure-python tests for water estimate math, refill timestamp parsing,
  Store device merging, and custom maintenance due derivation.

## [5.0.4] - 2026-05-24

### Fixed

- **`BRAND_PROFILES.roborock_s8_maxv_ultra` no longer pre-fills four
  Maciej-private template/input entities** (`sensor.roborock_water_remaining`,
  `input_number.roborock_water_used_ml`,
  `sensor.roborock_water_used_last_session_2`,
  `input_datetime.roborock_last_water_reset`). On a fresh HACS install those
  entities don't exist, so the card was rendering four blank "unknown" tiles
  even though server-side accounting in `tick.py` was working fine via the
  hybrid-mode fallback. The Roborock profile now exposes only entities created
  by the official `roborock` integration. Advanced users who maintain their
  own DIY counter helpers can wire them in via per-card YAML — see
  [README "Advanced YAML"](README.md#advanced-yaml).
- **Mop dosing now reads the real Roborock select entities** instead of
  always defaulting to `standard` mop_mode and `medium` mop_intensity. Added
  `mop_mode_entity: select.roborock_s8_maxv_ultra_mop_mode` and
  `mop_intensity_entity: select.roborock_s8_maxv_ultra_mop_intensity` to the
  S8 MaxV Ultra brand profile, so the 60s tick uses your actual mop settings.
  Prior behaviour underestimated water usage by ~50% at `deep`/`high`
  (real 9 × 1.3 = 11.7 ml/m² vs default 6 × 1.0 = 6 ml/m²).
- **`_addUserDevice` brand-profile matching is now fuzzy by model suffix**.
  Previously the match required an exact `vacuum_entity` equality, so renamed
  entities (`vacuum.s8_maxv_ultra`, `vacuum.salon_q_revo`,
  `vacuum.parter_s7_maxv`) silently fell through to the generic profile
  (`water_total_ml: 0` → blank water tile, no dock sensors). The matcher now
  accepts entity IDs ending with `_<model_suffix>` or `.<model_suffix>`, then
  forces `vacuum_entity` back to the user's actual entity ID after the spread.

### Notes

- If you upgraded **from v5.0.0 or v5.0.1** at any point on 2026-05-18 and
  also maintain your own `input_number.*_water_used_ml` helper via a template
  sensor / automation, your counter may have been double-counted for a few
  hours (regression window between v5.0.0 publication and the v5.0.2 patch
  that landed the `_hasPrivHelpers` check). Spot-check your counter history
  for that day and reset the input_number manually if numbers look ~2× off.

## [4.1.6] - 2026-05-18

### Fixed
- **Calibration label** now reads from the per-device auto-detected `brand_profile` (e.g. `roborock_s8_maxv_ultra`) instead of the card-level YAML config. Multi-device cards no longer collapse every device to the same calibration; a Roborock S8 MaxV Ultra renders as such (Tank 3000 ml, Mop VibraRise 3.0 dual spinning, ~250 m² per charge) rather than "Generic / Unknown model".
- **Matter-bridge dedup**. When the same physical robot is exposed via both the native vendor integration (e.g. `vacuum.roborock_s8_maxv_ultra`, platform `roborock`) and a Matter bridge (`vacuum.robotic_vacuum_cleaner`, platform `matter`), auto-discovery now drops the Matter exposure if a non-matter alternative with the same manufacturer string exists. Prefers the native entity because it exposes the rich sensor surface (water, dock, mop, brushes). Reads `hass.entities` + `hass.devices` synchronously — no extra WS calls.

## [4.1.5] - 2026-05-18

### Fixed
- **Auto-discovery now picks up all vacuum entities** instead of silently skipping the hardcoded `vacuum.robotic_vacuum_cleaner` ID that leaked in from a prior workaround. Vacuums without native water sensors are still auto-added; estimation falls back to area/state-based dosing per the 'generic' brand profile, and users can remove unwanted vacuums via the Settings tab.

# Changelog — Vacuum Water Monitor

## [5.0.3] - 2026-05-18

### Fixed
- Mirrors v4.1.6 plugin fixes (commit 5546671): per-device `brand_profile` in calibration label + Matter-bridge dedup in auto-discovery. Same bug surface lived in the bundled v5 integration card; both fixes applied verbatim so the card behaves identically whether installed as Lovelace plugin or via the integration.

## [5.0.2] - 2026-05-18

### Fixed
- **Respect user's pre-existing DIY automations.** `_hasPrivHelpers()` in the card was hard-coded to `false`, so the integration always ran its own water accounting even when the user already had an `input_number.*_water_used_ml` helper updated by their own template sensor / automation. Now both the JS card and the Python tick check whether `device.water_used_input` resolves to an existing HA entity and skip integration-side accounting when it does — the card only displays state, never overwrites it. Pairs with the v4 plugin's `_hasPrivHelpers` check (line 1393) which had been working since the standalone-mode aneks 2026-04-18.

## [5.0.1] - 2026-05-18

### Fixed
- **Auto-discovery now picks up all vacuum entities** instead of silently skipping the hardcoded `vacuum.robotic_vacuum_cleaner` ID that leaked in from a prior workaround. Vacuums without native water sensors are still auto-added; estimation falls back to area/state-based dosing per the `generic` brand profile, and users can remove unwanted vacuums via the Settings tab.

## [5.0.0] - 2026-05-18

### Major
- Migrated from a HACS Lovelace plugin to a HACS integration with a bundled Lovelace card.
- Added config flow setup and automatic card registration through the integration frontend path.
- Moved vacuum water tank counters and refill timestamps from browser storage to Home Assistant Store.
- Ported the standalone water accounting loop to a 60-second server-side tick task.
- Added WebSocket commands for vacuum discovery, persisted state, settings, tank reset, and intro dismissal.

## [4.1.3] - 2026-05-12

### Fixed
- Removed Google Fonts CDN @import (1 occurrence(s)); now uses system font stack with Inter as the preferred locally-installed face.
- Normalized bare `font-family: "Inter", sans-serif` declarations to a complete cross-platform system stack.
- Privacy section in README: claim now matches behaviour (no CDN dependencies).

All notable changes to **Vacuum Water Monitor** are documented here.

## [4.0.0] - 2026-05-10

### Major
- **Split from `MacSiem/ha-tools` monorepo** into a dedicated standalone HACS plugin.
- Bundled Bento Design System CSS inline — no shared dependency required.
- Inlined `_haToolsEsc` XSS sanitizer.
- Persistence keys migrated to per-tool namespace `ha-vacuum-water-monitor-…` (clean break — old data under `ha-tools-…` is **not** migrated automatically).
- Donation/support footer added to the panel.
- Cross-tool discovery banner removed; each tool stands on its own.

### Compatibility

- Home Assistant ≥ 2024.1.0

### Replacement sprint (unreleased)
- Strict consumption resolver, private measured calibration, whole-cycle accounting and reservoir diagnostics; no new shared rates.
