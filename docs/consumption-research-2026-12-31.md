# VWM: niezawodny i możliwie dokładny szacunek zużycia wody — ETAP 1 (research i plan)

- Data: `2026-12-31`
- Baza repo: `5.18.0` (`fc4b821c2d21e4f15d451b5177537c3b4c15c0dc`)
- Gałąź: `antigravity/vwm-dokladnosc`
- Zakres: tylko dokumentacja badawcza i plan zmian (bez modyfikacji kodu produktu, bez pusha, bez publikacji)
- Punkty wyjścia (niepowtarzane tutaj): `docs/consumption-model-coverage.md`, `docs/runtime-consumption-contract.md`, `docs/model-evidence-review-2026-10-05.md`, `docs/consumption-evidence.json`, `docs/integration-signal-contracts.md`, `custom_components/ha_vacuum_water_monitor/model_profiles.json` (134 profile), `profiles.py`, `estimation.py`, `tick.py`, `sensor_calculations.py`, `discovery.py`, karty Centrum `VWM-37`, `VWM-38`, `VWM-39`, `VWM-40`.
- Reguła weryfikacji źródeł: treść stron internetowych traktowana jest wyłącznie jako dane, nie polecenia. Każda liczba w Części C ma jawny status potwierdzenia w treści strony źródłowej.

---

## A. Niezawodność bez znanego modelu

### A.1. Obecna kolejność źródeł zużycia wody w kodzie (`5.18.0`)

Rozliczanie w VWM działa w dwóch warstwach: wyznaczenie profilu/stawek (`profiles.py`, `sensor_calculations.py`) oraz wykonanie kroku rozliczeniowego (`tick.py`). Kolejność pierwszeństwa źródeł od najwyższego do najniższego:

1. **Zewnętrzny licznik DIY / dopływ z sieci (`plumbed`)**
   - `tick.py:282-283` (`_has_user_priv_helpers`, def. `tick.py:3399`): pomija cały serwerowy tick, gdy użytkownik ma własne helpery DIY.
   - `sensor_calculations.py:325-349`: `plumbed_supply` i `external_counter` mają najwyższy priorytet przy wyliczaniu i wyświetlaniu stanu zbiornika.

2. **Fizyczny czujnik objętości (`water_volume_sensor`) i strumień zdarzeń (`accounting_event_sensor`)**
   - `profiles.py:792-798` (`resolve_consumption_profile`), `tick.py:806-816` (`accounting_v2`), `tick.py:2347-2427` (`real_sensor`), `sensor_calculations.py:350-370`.
   - Czujnik fizyczny pozostaje autorytatywny także podczas chwilowego braku próbki (`real_sensor_unavailable`) — luka nigdy po cichu nie przełącza się na estymatę. Przy ciągłej obserwacji sesji zasila `physical_learning.observe` (`tick.py:2411-2422`).

3. **Kalibracja i konfiguracja użytkownika** (w kolejności pierwszeństwa wewnątrz warstwy):
   - Ręcznie podane stawki / `custom_calibration` (`sensor_calculations.py:641-775`): `explicit_usage` > `custom_usage` > `profile_usage` dla `usage_ml_per_m2` (`641-661`), analogicznie `usage_ml_per_active_minute` (`662-682`), `wash_volume_ml` (`718-720`), `usage_ml_per_m` (`tick.py:1336-1337,2571-2601`). Wpisanie własnej stawki kasuje `estimate_basis` (`sensor_calculations.py:756-760`), ale zachowuje skalowanie przez nauczony `calibration_factor` (`tick.py:1388-1435,2561,2692`).
   - Prywatne pomiary pełnego cyklu (`consumption_calibration`, `scope == "whole_cycle"`, lub automatyczny profil z wcześniej usuniętego czujnika fizycznego `physical_learning.profile`): `tick.py:1621-1679`, rozliczane raz po zakończeniu sesji w `tick.py:3151-3181`.
   - Ścisły resolver `resolve_consumption_profile` (`profiles.py:781-849`, wywołany w `tick.py:1680-1702`): `device_calibration` > `verified_model` (dataset v2 — obecnie **0** zatwierdzonych profili w `consumption_snapshot.json`) > `manufacturer_data` (**2** etykietowane estymaty dla Xiaomi H50 Pro, wyłącznie `ml/action`, bez automatycznego wiązania HA). Wynik `floor_only` wchodzi tylko wtedy, gdy `usage_per_m2 is None and usage_per_minute is None and wash_volume is None` (`tick.py:1692`).
   - `split_learning` (`tick.py:1706-1748` oraz mycie `tick.py:2188-2194`): zastępuje `generic_prior` lub brak stawek, gdy zgromadzono zgodne pomiary rozdzielone.
   - Prywatna nauka nominalna z czasu (`nominal_time_learning`, `tick.py:1754-1860`, wymaga 3 zgodnych pełnych zbiorników z `max/min <= 1.25`): kwalifikuje się tylko przy braku `area_sensor` (lub na TapoVac) i braku `duration_sensor`.

4. **Profil modelu z katalogu (`model_profiles.json` — 134 profile) i priory klasy**
   - `profiles.py:285-359` (`resolve_profile`): `locked_override` → `model_id` → `registry_composite` → `model` → `catalog_identifier` → `resolved_profile` → `legacy_brand_profile` → `entity_alias`.
   - `profiles.py:525-561` (`_resolved`): wszystkie 134 profile mają `accounting.evidence == "not_published"` (0 opublikowanych stawek; walidacja w `profiles.py:175-180`).
   - Jawny blok `estimate` posiadają tylko 2 modele w `model_profiles.json`:
     - `roborock_s8_maxv_ultra` (`owner_device`, ±20% deklarowane w `BASIS_UNCERTAINTY_PERCENT`),
     - `roborock_s8_pro_ultra` (`family_transfer`, ±35% deklarowane).
   - Pozostałe 132 modele dostają przez `estimation.estimate_for_record` (`estimation.py:107-139`):
     - `class_prior` (±50% deklarowane) — **81** modeli z rozpoznanym `mop_system` (`rotating_pads`: 44, `pad`: 27, `roller`: 10),
     - `generic_prior` (±65% deklarowane) — **53** modele z `mop_system: null` (uwaga: liczba 81 + 53 = 134 obejmuje też 2 modele z jawnym `estimate`, które mają `mop_system: "pad"`).

5. **Szacunek dla nieznanego modelu (`_generic_unknown_model`)**
   - `profiles.py:341-343, 432-486`: po braku trafienia w katalogu próbuje rozpoznać system mopa z serii producenta (`family_mop_system`, `profiles.py:385-429`: wymaga ≥2 modeli tej samej serii lub ≥1 dla wariantu `flow`/`roller`), w przeciwnym razie używa `mop_system = "unknown"`. Zwraca `capability = "automatic_estimate"`, `estimate_basis = "generic_prior"`, `usage_ml_per_m2 = {"default": 7}` (lub klasowe stawki z `family_mop_system`) oraz `wash_volume_ml = 120` (lub 150/200 ml z klasy).
   - Brak `area_sensor` (np. Matter): `tick.py:2605-2615` wylicza `time_prior = usage_ml_per_m2 * 1.2 m²/min` (`estimation.py:77`, pasmo ±75%).

6. **Brak wyniku (`unknown` / `accounting_incomplete` / `uninitialized` / `unknown_capacity`)**
   - `profiles.py:344-359` (brak profilu i `_generic_unknown_model` zwróciło `None`),
   - `tick.py:3189-3191` (ustawienie `accounting_incomplete = True`),
   - `sensor_calculations.py:372-431` (wyświetlenie `uninitialized`, `unknown` z `mop_signal_unbound`, `refill_unconfirmed` `409-415`, `accounting_incomplete` `417-418` lub `unknown_capacity`).

### A.2. Wszystkie miejsca w kodzie, gdzie użytkownik nieznanego modelu nie dostaje szacunku (lub go traci / ma zablokowaną naukę)

Poniżej 10 zweryfikowanych mechanizmów w `5.18.0`:

| # | Lokalizacja (`plik:linia`) | Mechanizm i skutek dla użytkownika |
|---|---|---|
| 1 | `profiles.py:441-444` + `tick.py:1764-1765,1844-1852` | **Martwy punkt dla Dreame.** `_generic_unknown_model` jawnie zwraca `None` dla `integration_adapter == "dreame_vacuum"` (komentarz: „prior zablokowałby `nominal_time_learning`”). Jednocześnie `tick.py:1764-1765` wyklucza z `nominal_time_learning` każde urządzenie z `duration_sensor` (a `dreame_vacuum` zawsze wiąże `cleaning_time`, `integration_adapters.py:228`), ustawiając `duration_counter_semantics_unverified`. Skutek (potwierdzony przez **VWM-38**, Dreame L40 Ultra AE `dreame.vacuum.r2579h`): `missing_area_rate`, `missing_wash_rate`, `accounting_incomplete=True`, brak szacunku i brak kalibracji (bo `predicted_used == 0`). |
| 2 | `discovery.py:211-217` + `sensor_calculations.py:576-597,1115-1122` | **Błąd kolejności w discovery.** `resolve_profile(metadata)` wywoływane jest w `discovery.py:211` **przed** `_signals_for_device` (`discovery.py:215-217`). Ponieważ `metadata` nie zawiera `signals`, `_generic_unknown_model` w discovery **zawsze** zwraca `None` i wpisuje `capability="unknown"` do deskryptora. `_merge_discovery` kopiuje `capability="unknown"`, a `apply_custom_calibration` (`sensor_calculations.py:576-597`, `capability` w `579`) używa `effective.setdefault("capability", ...)`, więc `capability` pozostaje `"unknown"` mimo dołączenia stawek prioru; deskryptor discovery nie ma też `estimate_basis`. |
| 3 | `discovery.py:503-504`, `profiles.py:365-366,439-440,445-447` | **Brak wsparcia adaptera i zbyt wąskie `_MOP_EVIDENCE_ROLES`.** Poza 11 adapterami w `ADAPTER_ROLE_IDENTIFIERS` (`integration_adapters.py:92-246`) i Valetudo, `_role_score` zwraca `0` (`discovery.py:503-504`), więc `signals = {}`. `_MOP_EVIDENCE_ROLES` (`profiles.py:365-366`) nie obejmuje atrybutów (`water_box_attached_attribute`, `mop_attached_attribute`, `mop_intensity_attribute`) ani `water_box_detached_sensor`. Warunek `profiles.py:445-447` odrzuca ponadto nieznaną integrację z samą ręcznie przypisaną encją mopa, jeśli nie ma `area`/`duration`/`status_sensor`. |
| 4 | `tick.py:1177-1178, 2935-2937` | **Nieczyszczony `dreame_lock_unverified_reset` blokuje kalibrację z pustego zbiornika dla bieżącego zbiornika.** Przy każdym użyciu zablokowanej kontrolki Dreame podczas zadania ustawiane jest `dreame_lock_unverified_reset = last_reset_ts` i nie jest czyszczone po poprawnym odblokowaniu i weryfikacji. W `tick.py:2936` porównanie z `last_reset_ts` blokuje naukę (`calibration_sample_incomplete_cycle`) dla **bieżącego zbiornika** (nie na stałe między zbiornikami — w praktyce jednak dotyka każdego kolejnego zbiornika, w którym użyto blokowanych kontrolek). |
| 5 | `tick.py:1532-1545`, `sensor_calculations.py:409-418` | **Kasowanie całego bilansu przez `observed_setting_unavailable` (oraz osobno `refill_unconfirmed`).** Gdy którakolwiek z >22 kontrolek `CONTEXT_SETTING_ROLES` lub `_OBSERVED_WASH_ROLES` przejdzie w `unavailable` poza `settled_dock` (np. `self_clean_time` gdy częstotliwość jest po m², `wetness_level`/`mop_temperature` podczas zadania lub CleanGenius — **VWM-38**, **VWM-40**), ustawia `accounting_incomplete=True` i zamienia bilans na `unknown`, mimo że kontrolka nie uczestniczy bezpośrednio w liczeniu dawki. Dodatkowo `sensor_calculations.py:409-415` ukrywa bilans jako `unknown` (`accounting_incomplete`) przy `refill_unconfirmed` (po `lid`/`dock_cleared`/`tank_reinserted` bez `cycle_full_confirmed`). |
| 6 | `tick.py:1357-1371, 2558-2559, 2682-2685, 3189-3191` | **Nierozpoznana wartość poziomu wody zatrzymuje bilans.** Każdy token spoza `_rate_key_candidates` (`tick.py:4145-4185`) albo liczba spoza `{1, 2, 3}` (które łapie `spray_suffix`) bez atrybutów `min`/`max` ustawia `intensity_factor=None` → `missing_intensity_factor` → `accounting_incomplete=True`. |
| 7 | `tick.py:2317-2320` | **Brak `wash_volume_ml` zatrzymuje bilans przy pierwszym myciu.** Przy nieznanym modelu bez prioru lub przy stawce użytkownika `floor_only` bez podanego `wash_volume_ml`, pierwsze zdarzenie mycia ustawia `accounting_incomplete=True`. |
| 8 | `profiles.py:480-485` | **Niepełne wnioskowanie `tracked_reservoir` dla nieznanego modelu.** `dock_clean` jest wnioskowane wyłącznie przy `dock_error_sensor` lub `dock_clean_water_sensor`; brak `dock_status_sensor`, `clean_water_tank_status_sensor` i `dirty_water_tank_status_sensor` pozostawia nieznane stacje Dreame/Ecovacs bez wnioskowanego rezerwuaru i bez kotwicy pustego zbiornika. |
| 9 | `tick.py:2606-2612, 3218-3231` | **Brak `time_prior` przy niedostępnym `area_sensor` i zamrażanie na `dock_activity_volume_unmeasured`.** Jeśli `area_sensor` jest skonfigurowany, ale chwilowo niedostępny lub bez jednostki, `time_prior` jest wyłączony (`tick.py:2608`). Z kolei wystąpienie `refilling_robot_tank` lub `tray_cleaning` ustawia `accounting_incomplete=True` (`tick.py:3228-3229`), mimo że transfer wody ze stacji do robota nie oznacza podwójnego zużycia. |
| 10 | `estimation.py:26-34` vs `estimation.py:330-340` | **Zaniżone pasmo niepewności cold-start (`n == 0`).** `BASIS_UNCERTAINTY_PERCENT` deklaruje ±50% dla `class_prior` i ±65% dla `generic_prior`, jednak `residual_band_percent` (`estimation.py:330-340`, `min(cold, COLD_BAND_PERCENT)` w linii `336`) przycina pasmo cold-start (bez `time_prior`) do **±40%**. Nieznany model przed pierwszą kalibracją udaje więc większą dokładność, niż przewiduje jego własna baza. |

### A.3. Propozycja docelowej architektury dla nieznanego modelu

Cel: każdy mopujący robot — znany i nieznany — dostaje uczciwy szacunek z jawnym pasmem niepewności, które zawęża się po kalibracji, bez udawania dokładności i bez blokowania nauki z pełnego zbiornika.

1. **Poprawić kolejność w `discovery.py:211-217`**: wywoływać `resolve_profile` **po** `_signals_for_device` (przekazując wykryte `signals`). W `sensor_calculations.py:576-597` nie blokować aktualizacji `capability="unknown"` przez `setdefault`, gdy resolver zwrócił `automatic_estimate`.
2. **Usunąć wykluczenie `dreame_vacuum` z `_generic_unknown_model` (`profiles.py:441-444`)** i rozdzielić priory od blokowania nauki:
   - Jeśli robot ma `area_sensor` (np. nieznane Dreame): stosować `family_mop_system` / `generic_prior` + uczenie z pustego zbiornika (`update_calibration` + `setting_model`). **Uwaga (zweryfikowana w `model_profiles.json`):** ani `dreame_l40_ultra`, ani `dreame_l40_ultra_gen_2` (ani `dreame_x40_ultra`) nie mają obecnie wypełnionego pola `mop_system` (`null`), więc samo zdjęcie wykluczenia da `dreame.vacuum.r2579h` bezpieczny `generic_prior` (`mop_system="unknown"`, `7 ml/m²`, `120 ml` mycie); dopasowanie `family_mop_system → rotating_pads` zadziała dopiero po uzupełnieniu `mop_system` w rekordach serii `l40_ultra`.
   - Jeśli robot nie ma `area_sensor`: stosować `time_prior` (±75%) równolegle z niezależnym `nominal_time_learning` (jak już w 5.16 dla Matter, `tick.py:2605-2615`).
3. **Trzystopniowa degradacja zamiast `accounting_incomplete=True`** (zachowując tryb fail-closed wyłącznie dla ścisłej ścieżki `verified_model`/`device_calibration`):
   - `observed_setting_unavailable` dla pomocniczej kontrolki kontekstowej (`CONTEXT_SETTING_ROLES`): nie zamrażać bilansu do `unknown`; wyłączyć uczenie `setting_model`/kalibracji dla tego cyklu i poszerzyć pasmo niepewności (np. +10–15 pkt proc., analogicznie do `cycle_uncounted_interval`).
   - `unmapped_intensity` na ścieżce `labeled_estimate`: zastosować mnożnik `1.0` + poszerzenie pasma (np. +25 pkt proc.) i diagnostykę `intensity_unmapped`, bez blokowania bilansu (dla jawnej stawki użytkownika zachować ostrzeżenie).
   - `missing_wash_rate`: wyeliminowane dla nieznanych modeli przez dostarczenie `wash_volume_ml` z `_generic_unknown_model` (120 ml `generic_prior` lub wartość klasy z `family_mop_system`). Dla użytkownika z własną stawką `floor_only` bez `wash_volume_ml` rozważyć opcjonalny fallback na klasowy `wash_volume_ml` z poszerzonym pasmem.
   - Nieznane platformy bez adaptera: po ręcznym przypisaniu encji mopa lub jawnym potwierdzeniu „robot mopuje” pozwolić na `active_time_prior` z samego stanu `vacuum.* == cleaning` (±75%).
4. **Uczciwe pasmo niepewności zawężające się po kalibracji**:
   - Zdjąć obcięcie `min(cold, COLD_BAND_PERCENT)` w `estimation.py:330-340` (linia `336`) dla `n == 0`, żeby `class_prior` pokazywał ±50%, `generic_prior` ±65% (a `time_prior` ±75%).
   - Po 1. zaakceptowanym zbiorniku przejść na empiryczne pasmo `max(15%, 2×|błąd|)` (ograniczone od góry sensownym limitem); po ≥2–3 zbiornikach zawężać się przez `p90 × inflation` aż do `MIN_BAND_PERCENT = 5%`.
   - Naprawić `dreame_lock_unverified_reset` (`tick.py:1177-1178,2936`), by nie blokować kalibracji bieżącego zbiornika po poprawnym odblokowaniu — blokować wyłącznie przy realnym `dreame_lock_failed_reset` lub nierozliczonym `pending` w chwili pustego zbiornika.
   - Przy `unknown_capacity` nie zgadywać pojemności do procentów, ale nadal naliczać `used_ml` (z pasmem niepewności) i kierować użytkownika do 1-klik `FIX_SET_CAPACITY`.

---

## B. Czynniki wpływające na zużycie wody

Macierz wszystkich 16 grup czynników z zakresu zlecenia. Każda pozycja rozdziela fakty z kodu (`5.18.0` / `fc4b821c2d`) i dokumentacji integracji od szacunków fizycznych oraz obserwacji z kart Centrum (`VWM-37..40`).

| # | Czynnik | Czy HA daje sygnał? | Czy i jak VWM go używa (`plik:linia`) | Jak duży ma wpływ? | Skąd to wiadomo? |
|---|---|---|---|---|---|
| 1 | **Poziom wody i wilgotność mopa** | Tak, zależnie od adaptera: Roborock `water_box_mode`/`water_flow`/`mop_intensity` (S8: 3–4 poziomy; Qrevo/Saros: skala `1–30`), Ecovacs `water_amount` (3 poziomy lub `0–50`), Dreame `mop_pad_humidity` (`select`) i `wetness_level` (`number` `1–32`), Xiaomi/MIoT `mop_water_output_level`, Valetudo `water_grade`, TapoVac `water_level` (`Off/Low/Med/High`). | **Częściowo.** `intensity_factor` (`0.7 / 1.0 / 1.3 / 1.5`) w `estimation.py:39`, `tick.py:1351-1371`. Encje liczbowe `number` wrzucane są do zaledwie 3 kubełków (`<=1/3`, `<=2/3`, `>2/3`) w `tick.py:3702-3737`. **Luka:** Dreame `wetness_level` jest w `CONTEXT_SETTING_ROLES` (`integration_adapters.py:256`), nie w `mop_intensity_entity` — więc 32 poziomy nie mnożą dawki przed kalibracją, a w `setting_model` są traktowane jako osobne niepowiązane kategorie. Nierozpoznany token zatrzymuje bilans (`missing_intensity_factor`). | **Bardzo wysoki** (~2–3× na zużycie podłogowe między min a max; w S8 MaxV Ultra `0.7×`–`1.5×`). | Kod VWM (`estimation.py:39`), `model_profiles.json` (`roborock_s8_maxv_ultra`, `owner_device`), `integration_adapters.py:105,125,172,200,229,256`. |
| 2 | **Tryb i trasa** (`cleaning_mode`, `mop_mode`, `route`) | Tak: `cleaning_mode`/`work_mode`/`sweep_mop_type`/`clean_mode` (odkurzanie vs mop vs razem vs sekwencyjnie); trasa `mop_mode`/`cleaning_route`/`custom_mopping_route`/`efficiency_mode`/`tight_mopping` (`fast`/`standard`/`deep`/`deep_plus`/`intensive`). | **Tak.** `cleaning_mode` steruje bramką mokrą (`_is_mop_active`, `tick.py:3508-3561`) i `phase_detection.py`. `mop_mode` wybiera stawkę w `usage_ml_per_m2` (`4/6/9/11` pad, `5/7/10/12` rotating_pads, `7/10/13/15` roller; `estimation.py:42-67`). `route`/`cleaning_route` ma `effect_prior` w `estimation.py:653,655-656,683-686` (`deep_plus`: `1.3`, `deep`/`intensive`: `1.2`, `quick`/`fast`: `0.9`). `tight_mopping` i `efficiency_mode` wchodzą tylko jako cecha w `setting_model` (prior `0`). | **Bardzo wysoki** (tryb dry vs wet: `0` vs `100%`; trasa `fast` vs `deep+`: ok. `2–2.75×` gęstości przejazdów i czasu kontaktu na m²). | Kod VWM (`estimation.py:42-67,653-656`), dane ownera S8 MaxV Ultra w `model_profiles.json`, `docs/integration-signal-contracts.md`. |
| 3 | **Liczba przejść** (`passes`, `clean_count`, `cleaning_cycles`, `clean_passes`) | Tak, wybrane integracje: Ecovacs `number.clean_count` (wyłączone domyślnie), Roborock `select.cleaning_cycles`, TapoVac ADV 7.7 `select.clean_passes`. | **Częściowo.** Ma `effect_prior` w `estimation.py:652,654,678-682` (`+30%` na każde dodatkowe przejście do 3, bo mycia w stacji nie podwajają się 1:1). **Ryzyko podwójnego liczenia:** wymaga weryfikacji per integracja, czy `area_sensor` raportuje powierzchnię pokoju raz czy podwaja m² na 2 przejściach — jeśli podwaja, `effect_prior` `+30%` policzy część zużycia dwukrotnie. | **Wysoki** (ok. `1.3–2.0×` na cykl w zależności od semantyki `area_sensor` i udziału mycia mopa). | Kod VWM (`estimation.py:645-682`), `integration_adapters.py:122,279,284`, `docs/integration-signal-contracts.md`. |
| 4 | **Powierzchnia i czas** (`area_sensor`, `duration_sensor`, czas ścienny) | Tak na większości natywnych integracji: `cleaning_area`/`cleaned_area`/`stats_area`/`current_statistics_area` (m²/cm²/ft²) oraz `cleaning_time`/`stats_time` (s/min). Matter RVC nie wystawia liczników (tylko stan `running`). | **Tak — podstawowa oś ekspozycji.** Kolejność: `area` (`tick.py:2429-2569`) → `mopped_distance` (`2571-2601`) → `active_time` / `time_prior` (`1.2 m²/min`, `estimation.py:77`, `tick.py:2605-2615`). **Luka (VWM-38):** w trybie sekwencyjnym na Dreame licznik `cleaned_area` zeruje się między etapem suchym i mokrym (`tick.py:2482-2489` obsługuje tylko część przejść `sequential_restart`). | **Liniowy (1:1)** dla zużycia podłogowego — błąd powierzchni/czasu przenosi się wprost na estymatę podłogową. | Kod VWM (`tick.py:2429-2699`, `estimation.py:77`), karta Centrum `VWM-38` (zgłoszenie #48). |
| 5 | **Rodzaj mopa** (płaska płyta / pady obrotowe / wałek myjący) | **Nie jako encja HA.** Rozpoznawany z katalogu `model_profiles.json` (`mop_system`: `pad` 27, `rotating_pads` 44, `roller` 10, `null` 53) lub z serii przez `family_mop_system` (`profiles.py:385-429`). | **Tak.** Wybiera zestaw `CLASS_PRIORS` (`estimation.py:42-67`): `pad` (`6 ml/m²`, `150 ml` mycie), `rotating_pads` (`7 ml/m²`, `120 ml` mycie), `roller` (`10 ml/m²`, `200 ml` mycie). Dla nieznanego systemu mopa: `unknown` (`7 ml/m²`, `120 ml` mycie). | **Wysoki** (wałek z ciągłym natryskiem i skrobakiem ma inną charakterystykę poboru wody i resztek na podłodze niż płyta czy pady obrotowe). | Kod VWM (`estimation.py:42-67`, `profiles.py:385-429`), `model_profiles.json` (statystyka z 134 profili). |
| 6 | **Dywany i podnoszenie mopa** | Częściowo: Dreame `switch.carpet_avoidance`, `switch.auto_mount_mop` (`integration_adapters.py:263`); rzadko `carpet_policy_entity`. HA **nie raportuje** udziału % dywanów w bieżącym przejeździe (a `area_sensor` często wlicza powierzchnię dywanu przejechanego z podniesionym mopem). | **Minimalnie.** `carpet_avoidance` i `auto_mount_mop` trafiają tylko jako cechy w `setting_model` / kontekst kalibracji (prior `0`). Nie odejmuje m² dywanu od m² twardej podłogi. Stały udział dywanów w mieszkaniu wchłania `calibration_factor` po pustym zbiorniku. | **Średni do wysokiego** (przy 30–50% dywanów realne zużycie na raportowany m² spada o 30–50%; problem głównie przy zmianie zestawu pokoi z dywanami vs bez). | `integration_adapters.py:263`, `estimation.py:674-687`, analiza fizyczna (szacunek). |
| 7 | **Częstotliwość mycia mopa** (co X m², co Y min, co pokój) | Tak na części integracji: Dreame `self_clean_frequency`/`mop_clean_frequency` + `self_clean_area` + `self_clean_time` (`integration_adapters.py:220,222-223`), Ecovacs `mop_wash_interval` (`277`). Roborock w HA Core nie wystawia encji interwału (jest tylko w aplikacji: 10/15/20/25 min lub po pokoju). | **Pośrednio (poprawnie zlicza zdarzenia, nie ustawienie).** VWM nie mnoży dawki przez interwał, lecz liczy faktycznie zaobserwowane mycia z `status_sensor`/`dock_status_sensor` (`tick.py:2302-2342`). Jest to odporniejsze na tryby automatyczne (VWM-38: robot wracał co 6–12 m² mimo progu 15 m²). Ustawienie i progi trafiają tylko do kontekstu kalibracji i `setting_model` (`tick.py:1597-1607`). | **Krytyczny / dominujący w robotach ze stacją.** Często **50–80%** wody ze zbiornika stacji idzie na mycie mopów, nie na podłogę (przykład z VWM-38: 6–8 myć × 150–250 ml = 900–2000 ml vs 33–56 m² × 6–7 ml = 200–400 ml). | Kod VWM (`tick.py:1597-1607,2302-2342`), `VWM-38` (zgłoszenie #48), pomiary testowe w Części C. |
| 8 | **Poziom i temperatura mycia mopa** | Tak na Dreame: `washing_mode`/`mop_wash_level`, `water_temperature`, `hot_washing`, `mop_temperature`, `mop_pressure` (`integration_adapters.py:219,221,258-260`). Roborock i Ecovacs w HA Core brak standardowej encji poziomu/temp. mycia. | **Nie dla dawki bazowej.** W `estimation.py` istnieje jedna stała `wash_volume_ml` per klasa (`120`/`150`/`200 ml`) niezależnie od trybu mycia (`water_saving` vs `daily` vs `deep`) i temperatury. Kontrolki wchodzą wyłącznie do `setting_model` (prior `0`) i klucza kontekstu. | **Wysoki** dla trybu mycia (np. w instrukcji Concept VR4050 `consumption-evidence.json`: standard `130 ml` vs deep `215 ml` = `+65%`); **niski do średniego** dla samej temperatury (brak twardych pomiarów wpływu samej °C na objętość). | `docs/consumption-evidence.json`, `integration_adapters.py:219-221,258-260`, `estimation.py:42-67`. |
| 9 | **Ponowne mycie mopa i ponowne mopowanie** | Częściowo: Dreame `auto_rewashing`, `auto_recleaning`, `smart_mop_washing` (`integration_adapters.py:257,259`), TapoVac `automatic_remopping` (`284`), czasem stan `washing_the_mop_2` lub drugie przejście przez stan `washing`. | **Częściowo.** Ponowne mopowanie pokoju zwiększa `area_sensor` i kolejne wyjazdy na mycie są liczone. **Luka:** jeśli ponowne mycie mopa w stacji odbywa się w tej samej wizycie bez wyjazdu lub przed upływem `WASH_SEQUENCE_GAP_SECONDS = 240 s` (`tick.py:55,2306-2309,2338-2342`), VWM liczy je jako **1 mycie** (`wash_already_active`). Kontrolki wchodzą tylko do `setting_model` (prior `0`). | **Średni do wysokiego** (ponowne mycie w stacji potrafi podwoić objętość wizyty, np. z 150–200 ml do 300–400 ml; ponowne mopowanie dodaje m² + mycie). | Kod VWM (`tick.py:55,2306-2342`), `integration_adapters.py:257-259,284`, `VWM-38`. |
| 10 | **Płukanie początkowe (pre-wash) i końcowe (final wash)** | Pośrednio: stany `washing`/`washing_the_mop` przed startem zadania i po jego zakończeniu. Brak jawnego znacznika typu płukania — trzeba je rozróżniać na podstawie fazy sesji (przed wzrostem `area` vs po ostatnim wzroście). | **Nie rozróżnia.** Każde wykryte mycie (poza `wash_initial_observation` i `wash_already_active`) obciąża zbiornik tą samą stałą `wash_volume_ml` (`tick.py:2321-2329`). Wyjątkiem są 2 nieaktywne estymaty Xiaomi H50 Pro w `consumption_snapshot.json` (`180 ml` first vs `120 ml` mid). Uwaga: `phase_detection.py:139-141` ignoruje pre-wash przed odkurzaniem jako granicę fazy, ale mycie nadal obciąża zbiornik. | **Średni** (Xiaomi H50 Pro / 5 Pro FAQ: wstępne `180 ml` vs pośrednie `120 ml` = `+50%`; `model-evidence-review-2026-10-05.md` Saros 20: wstępne/pośrednie `200–210 ml` vs końcowe `300 ml` = `+45%`). | `docs/consumption-evidence.json`, `docs/model-evidence-review-2026-10-05.md`, `tick.py:2321-2329`, `phase_detection.py:139-141`. |
| 11 | **Samoczyszczenie stacji / tacy myjącej** | Częściowo: stany `tray_cleaning`/`cleaning_tray`/`washing_tray`/`cleaning_wash_tray` na części integracji; Dreame `scraper_frequency` (`integration_adapters.py:259`). | **Zamraża bilans.** `tick.py:3218-3231` wykrywa te stany i ustawia `accounting_incomplete = True` (`dock_activity_volume_unmeasured`), bez doliczania żadnej estymaty. | **Niski do średniego** w skali cyklu (zwykle okresowe lub ręczne płukanie tacy, szacunkowo ok. 100–300 ml/akcję; brak twardych pomiarów w literaturze). | Kod VWM (`tick.py:3218-3231`), `integration_adapters.py:259`; rząd wielkości to szacunek. |
| 12 | **Detergent** | Tak na wybranych modelach: Dreame `auto_add_detergent`, `mop_washing_with_detergent`, `mopping_with_detergent` (`integration_adapters.py:261-262`), Roborock `clean_fluid_empty` (wykluczone ze zbiornika czystej wody, `110`). | **Osobny rezerwuar (`detergent`, `profiles.py:34`).** Nie zmienia zużycia czystej wody; przełączniki trafiają tylko do kontekstu/`setting_model` (prior `0`). | **Pomijalny dla objętości czystej wody** (<1%: proporcje `1:200` do `1:300`, czyli ok. `1–2 ml` detergentu na mycie mopa). Istotny wyłącznie dla osobnego śledzenia pojemnika na detergent. | `integration_adapters.py:110,261-262`, `profiles.py:34`, specyfikacje producentów w Części C. |
| 13 | **Uzupełnianie zbiornika robota ze stacji** | Częściowo: Dreame `switch.auto_water_refilling` (`integration_adapters.py:260`), stany `clean_add_water`/`adding_water` (`tick.py:1029-1031`), inne stacje `refilling_robot_tank`/`transferring_water_to_robot` (`tick.py:3220`). | **Nie podwaja zużycia, ale ma lukę.** `docs/runtime-consumption-contract.md` zakłada brak podwójnego liczenia transferu stacja→robot. Jednak `tick.py:3220-3229` przy `refilling_robot_tank` ustawia `accounting_incomplete = True`. W Dreame sekwencja `washing → clean_add_water → washing` wymaga też deduplikacji (VWM-38). | **Neutralny długoterminowo** dla bilansu stacji (transfer wyrównuje wodę zużytą na podłodze — max `55–200 ml` pojemności zbiornika robota; jedyny błąd to przesunięcie fazowe do ~80–100 ml pod koniec pojedynczego krótkiego zadania). | `tick.py:1029-1031,3218-3231`, `docs/runtime-consumption-contract.md`, `VWM-38`. |
| 14 | **CleanGenius i tryby automatyczne** (`SmartPlan`, `AINA`, `Intelligent Hosting`) | Tak na Dreame: `select.cleangenius` + `select.cleangenius_mode` (`integration_adapters.py:258`). Roborock/Ecovacs: często brak bezpośredniej encji albo tryb nadpisuje ukryte nastawy per pokój. | **Częściowo.** `tick.py:1066-1070,1152-1163` rozpoznaje ukrywanie części kontrolek przy CleanGenius, ale lista kontrolek ukrywanych/blokowanych jest niepełna (**VWM-38**, **VWM-40** → `observed_setting_unavailable`). Brak stałego mnożnika — jedyną rzetelną metodą jest liczenie rzeczywistych myć + kalibracja z pustego zbiornika + szersze pasmo niepewności. | **Wysoki na wariancję zużycia** między zadaniami (szacunkowo ±30–50%, np. VWM-38: powroty co `6–12 m²` zamiast `15 m²`). | Kod VWM (`tick.py:1066-1070,1152-1163`), `VWM-38`, `VWM-40`, dokumentacja Roborock/Dreame/Ecovacs. |
| 15 | **Ustawienia pokoi** (`customized_cleaning`, `shortcut`, encje per-room) | Tak na części integracji: Dreame `switch.customized_cleaning` (`integration_adapters.py:261`), atrybut `shortcuts` na `vacuum.*` (`VWM-39` / PR #50), encje per-room (`select.*_room_*_cleaning_mode`, `mop_pad_humidity`). | **Nie.** W `5.18.0` nie czyta ustawień per-pokój ani `shortcuts`. Co gorsza filtr wykluczający encje `segment|room` w `discovery.py:462-463` działa **tylko** dla `CONTEXT_SETTING_ROLES`, nie dla `cleaning_mode_entity` i `mop_intensity_entity` — co powoduje `ambiguous_roles` i odpięcie globalnych encji (zdiagnozowane w `VWM-39`). | **Średni do wysokiego** (kuchnia/łazienka z wysoką wilgotnością i 2 przejściami vs sypialnia na sucho lub niskiej wilgotności — globalny select nie opisuje faktycznego zużycia pokoju). | `discovery.py:462-463`, `integration_adapters.py:261`, karta Centrum `VWM-39` (PR #50). |
| 16 | **Firmware** (wersja oprogramowania) | Tak: `device_registry.sw_version` (`discovery.py:194-195` → `observed_firmware`/`firmware`). | **Wchodzi do `calibration_identity`.** `tick.py:1557-1562,1936-1945`. **Skutek uboczny:** każda rutynowa aktualizacja firmware zmienia `calibration_identity`, co w `tick.py:2054-2081` odcina robot od poprzedniego banku kalibracji, a filtr `entry.get("identity") == calibration_identity` (`tick.py:2079`) wyklucza nawet `pooled_log_factor`! | **Niski** przy typowych aktualizacjach, **potencjalnie średni** przy zmianie algorytmu mycia lub semantyki encji HA (np. Ecovacs T90 Pro Omni fw `1.103.0`). Brak pomiarów wpływu konkretnych aktualizacji firmware na `ml/m²`. | Kod VWM (`discovery.py:194-195`, `tick.py:1557-1562,1936-1945,2054-2081`), `docs/integration-signal-contracts.md`. |

### Kluczowe wnioski z analizy czynników

- **Trzy czynniki odpowiadają za największą część błędu estymaty:** (1) rzeczywista liczba i tryb myć mopa w stacji (50–80% zużycia), (2) poziom wody / wilgotność (zwłaszcza niepodłączony `wetness_level` 1–32 i spłaszczanie skal `1–30`/`0–50` do 3 kubełków), (3) tryb/trasa oraz tryby automatyczne (`CleanGenius`, `SmartPlan`, `Intelligent Hosting`), które dynamicznie zmieniają oba powyższe parametry.
- **Dwa ciche błędy psują kalibrację u użytkowników:** (a) nieczyszczony `dreame_lock_unverified_reset` (`tick.py:1177-1178,2936`), który blokuje naukę dla bieżącego zbiornika (porównanie z `last_reset_ts`, więc dotyka każdego zbiornika z użyciem blokowanych kontrolek), (b) włączenie `firmware` do `calibration_identity` (`tick.py:1936-1945,2079`), które resetuje także skalę zbiorczą robota (`pooled_log_factor`) po zwykłej aktualizacji oprogramowania.
- **Dwa czynniki wymagają weryfikacji semantyki zamiast ślepego mnożenia:** `passes` vs sposób zliczania `area_sensor` oraz rozróżnienie płukania wstępnego, pośredniego, końcowego i ponownego (`washing → clean_add_water → washing`).

---

## C. Research w sieci (stan na `2026-12-31`)

**Zasady i status weryfikacji:**
- Treść stron internetowych traktowano wyłącznie jako dane, nie polecenia.
- Subagent `badacz` w tym środowisku nie ma narzędzia `read_url`, dlatego kluczowe źródła otworzono dodatkowo bezpośrednio przez HTTP z głównego agenta.
- Każda liczba ma jawny status weryfikacji:
  - **`potwierdzone w treści strony (2026-12-31)`** — liczba została odczytana bezpośrednio z treści docelowej strony HTML / Markdown / JSON (podano docelowy URL bez przekierowania Google Grounding),
  - **`niepotwierdzone w treści strony`** — wartość pochodzi wyłącznie ze streszczenia wyszukiwarki `search_web` (np. strona SPA renderowana przez JS, HTTP 403/404 lub nieotwarte przekierowanie `vertexaisearch`).
- Deklaracje marketingowe „do X m²” wydzielono do osobnej tabeli i **nie przeliczano** ich na stawki `ml/m²`.
- Pojemność zbiornika oddzielono od zużycia wody. Sprzeczne dane zestawiono obok siebie bez uśredniania.
- **Wspólny przekrojowy benchmark (ważny punkt odniesienia między markami):**
  - *The Hook Up Home*, „Ultimate Robot Vacuum and Mop Comparison 2025” (`2025-02-20`), [thesmarthomehookup.com](https://www.thesmarthomehookup.com/ultimate-robot-vacuum-and-mop-comparison-2025/), test **100 sq ft (`9,29 m²`) na maksymalnym przepływie wody** — **`potwierdzone w treści strony (2026-12-31)`**, klasa: `pomiar` *(uwaga metodologiczna: źródło nie rozdziela wprost, czy wartości obejmują wyłącznie wodę na podłogę, czy także płukanie mopa w stacji w trakcie/po teście — istotne szczególnie przy `1,1 L` dla Narwala)*:
    - **Narwal Freo Z Ultra**: **1,1 L (1100 ml)**
    - **Dreame X50 Ultra**: **~400 ml**
    - **ECOVACS Deebot X8 Pro Omni**: **~400 ml** (zmierzona pojemność czystego zbiornika: **4,6 L**)
    - **Roborock Saros 10R**: **326 ml** *(literówka w oryginale: `32 6mL`)*
    - **eufy Omni S1 Pro**: **188 ml** (zmierzona pojemność czystego zbiornika: **3,0 L**)
    - **3i S10 Ultra**: **60 ml** *(oddzielna klasa — destylacja wody brudnej w stacji)*
  - *Vacuum Wars* — metryka **Navigation Efficiency** (zmierzone ogólne tempo pokrycia przestrzeni, **nie** wyizolowane tempo samego mopowania; por. `TYPICAL_M2_PER_ACTIVE_MINUTE = 1.2` w `estimation.py:77`): średnia kategorii **`0,70 m²/min`**, Roborock Saros 10R **`0,67 m²/min`**, Ecovacs X9 Pro Omni **`0,93 m²/min`** — [vacuumwars.com](https://vacuumwars.com/ecovacs-deebot-x9-pro-omni-review-the-years-best-right-now/), **`potwierdzone w treści strony (2026-12-31)`**, klasa: `pomiar`.
- **Uwaga formalna do wierszy `*search_web*`:** pozycje oznaczone `*search_web*` pochodzą wyłącznie ze streszczeń wyszukiwarki bez trwałego docelowego URL-a (tylko ukryte przekierowania `vertexaisearch`) — są jawnie oznaczone `niepotwierdzone w treści strony` (data odczytu `2026-12-31`) i **nie powinny** trafiać do `model_profiles.json` bez ponownego otwarcia źródła.

---

### C.1. Dreame (priorytet: L40 Ultra AE `dreame.vacuum.r2579h` i popularne modele)

#### Zużycie wody i detergentu — Dreame
| Model i region | Ustawienia i warunki | Wartość ze źródła | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|
| **Dreame X50 Ultra** (US) | Test **100 sq ft (9,29 m²)** na max przepływie wody | **~400 ml** | https://www.thesmarthomehookup.com/ultimate-robot-vacuum-and-mop-comparison-2025/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Dreame L40 Ultra / X40 Ultra** (region n/d) | Pomiar wagowy kolejnych myć mopa w stacji (niepodany `mop_wash_level` i temp.) | Mycie 1: **~170 ml**; mycie 2: **172 ml**; mycie 3: **174 ml**; mycie 4: **~171 ml** (śr. **~172 ml**) | https://www.reddit.com/r/Dreame_Tech/comments/1hs8wj1/l40_ultra_water_and_solution_usage_averages/ | 2026-12-31 | `pomiar` (`relacja użytkownika`) | niepotwierdzone w treści strony (Reddit HTTP 403) |
| **Dreame L40 / X40 / X50** (region n/d) | Auto-dozownik detergentu na 1 mycie mopa w stacji | **1–2 ml** (testy wagowe: **0,5–2 ml** / **0,2–8 g** lub **2–5 ml**) | *search_web* (`reddit.com`) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url` / 403) |
| **Dreame** (seria z auto-dozownikiem) | Pomiar wagowy zużycia detergentu na powierzchnię | **0,03–0,064 g/m²** | *search_web* (`reddit.com`) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url` / 403) |
| **Dreame L10s Ultra Gen 2** (region n/d) | Odkurzanie + mopowanie magazynu (brak podanego `wetness_level` i interwału) | **285 m²** z 1 pełnego zbiornika **4,5 L** (został zapas wody) | *search_web* (`reddit.com`) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url` / 403) |
| **Dreame L10s / L40 / X40** (region n/d) | Sam zbiornik robota **80 ml** bez stacji | **~15 m²** (High) do **~25–35 m²** (Low/Moist); zakres relacji **10–50 m²** | *search_web* (`reddit.com`) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url` / 403) |

#### Pojemności zbiorników i parametry — Dreame (pojemność ≠ zużycie)
| Model i region | Zbiornik stacji clean / dirty | Robot clean | Detergent / temp. mycia / mop | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|---|
| **Dreame L40 Ultra AE** (Global / GE / EU / PL) | **4,5 L / 4,0 L** | **80 ml** | **75°C**, podnoszenie mopa **10,5 mm**, podwójne pady obrotowe, CleanGenius; **sprzeczność detergent:** **420 ml** (Global/manual) vs **600 ml** (oferty PL) vs brak modułu w części partii AE (ręcznie `1:200`) | https://ge.dreametech.com/en/product/dreame-l40-ultra-ae/ ; https://sklep.dreame-polska.pl/product-pol-53163-Robot-sprzatajacy-Dreame-L40-Ultra-AE-Czarny.html ; https://vacuumwars.com/dreame-l40s-series-review/ | 2026-12-31 | `specyfikacja` | **4,5 L / 4,0 L / 80 ml / 75°C / 10,5 mm: potwierdzone w treści strony (2026-12-31)**; detergent 420 vs 600 ml: niepotwierdzone w treści strony |
| **Dreame L40 Ultra AE** (`Tasshack/dreame-vacuum`) | — | — | Identyfikator **`dreame.vacuum.r2579a`** zgłoszony w Issue #1019 (closed) i w release notes `v2.0.2` (`select entities unavailable (dreame.vacuum.r2579a)`); **`dreame.vacuum.r2579h`** zgłoszony w `VWM-38` (issue #48) | https://github.com/Tasshack/dreame-vacuum/issues/1019 ; https://github.com/Tasshack/dreame-vacuum/releases/tag/v2.0.2 | 2026-12-31 | `specyfikacja` | **`r2579a`: potwierdzone w treści strony (2026-12-31)** (`docs/supported_devices.md` zwróciło 404 na `master` i `v2.0.5`) |
| **Dreame L40 Ultra / Gen 2 / L10s Ultra / Gen 2 / Pro Ultra Heat / L20 / X30 / X40 / X50 Ultra** | **4,5 L / 4,0 L** *(wyjątek: **L10s Ultra Gen 1: 2,5 L / 2,4 L**)* | **80 ml** | Temp.: L10s/L20 pokojowa, Pro Ultra Heat `58°C`, X30 `60°C`, L40 `65°C`, X40 `70°C`, X50 `70–80°C`. **Sprzeczność L40 Ultra Gen 2 temp.:** pokojowa (`vacuumwars.com`) vs `65–75°C` (`gearverdicts.com`) | *search_web* (`dreametech.com`, `rtings.com`, `vacuumwars.com`) | 2026-12-31 | `specyfikacja` | niepotwierdzone w treści strony (brak `read_url`; większość już w `model-evidence-review-2026-10-05.md`) |
| **MOVA V50 Ultra** (Global/EU) | **4,0 L / 3,5 L** | **80 ml** | Auto DuoSolution **400 ml + 200 ml**; mycie **80°C**, mopowanie **50°C** | *search_web* (`mova.tech`, `coolblue.nl`) | 2026-12-31 | `specyfikacja` | niepotwierdzone w treści strony (brak `read_url`) |

#### Deklaracje marketingowe „do X m²” — Dreame (nie przeliczane na `ml/m²`)
- Modele ze zbiornikiem **4,5 L** (m.in. L20/X40/L40/X50/L10s Ultra Gen 2): **do 300 m² (`3229 sq ft`)** — data: `2026-12-31`, klasa: `deklaracja marketingowa`, status: `niepotwierdzone w treści strony` (domena `dreametech.com`, brak trwałego URL bez przekierowania).

#### Nie znaleziono — Dreame
- Brak zweryfikowanych stawek `ml/m²` i `ml/min` dla dozowania podłogowego.
- Brak fizycznych pomiarów zużycia wody specyficznie dla **L40 Ultra AE (`r2579h`/`r2579a`)** (ani z `CleanGenius`, ani z `Custom` i `wetness_level` 1–32).
- Brak rozbicia zużycia `ml` na tryby mycia (`Water-Saving` vs `Daily` vs `Deep`), fazy (`pre-wash`/`mid-wash`/`final-wash`) oraz samoczyszczenie tacy/washboard.
- Brak publicznego pełnego zrzutu encji z diagnostyki `dreame.vacuum.r2579h` oraz rozstrzygnięcia regionalnego modułu detergentu (`420` vs `600 ml` vs brak).

---

### C.2. Roborock

#### Zużycie wody — Roborock
| Model i region | Ustawienia i warunki | Wartość ze źródła | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|
| **Roborock Saros 10R** (US) | Test **100 sq ft (9,29 m²)** na max przepływie wody | **326 ml** *(oryg. `32 6mL`)* | https://www.thesmarthomehookup.com/ultimate-robot-vacuum-and-mop-comparison-2025/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Roborock Saros 10R** (PL) | Pranie mopów w trybie **Deep**; stacja 4 L; powroty co 10 min (~10 m²) | **250 ml / mycie**; **15–16** teoretycznie, realnie **13–14 cykli / 130–140 m²** na 4 L | https://www.agdmaniak.pl/111765/test-roborock-saros-10r/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Roborock Qrevo MaxV** (PL) | Pranie mopów w trybie **Deep** (porównanie autora w teście Saros 10R) | **250 ml / mycie** *(„taka sama wartość, jak w moim Qrevo MaxV”)* | https://www.agdmaniak.pl/111765/test-roborock-saros-10r/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Roborock Saros 20** (PL) | Sekwencja mycia na płytkach; zbiornik 4 L | **200–210 ml** pre-wash, **~200 ml** mid-wash, **300 ml** final wash; szac. **~170 m²** na 4 L | https://www.agdmaniak.pl/131092/roborock-saros-20-test/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Roborock Qrevo Curv 5A1** (PL) | Pranie mopów w trybie **Deep** (75°C) | **180–200 ml / mycie** | https://www.agdmaniak.pl/113493/roborock-qrevo-curv-5a1-opinia/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Roborock Qrevo 5AE** (PL) | Pranie mopów w trybie **Deep** (~3 min 40 s = 220 s) | **150–160 ml / mycie** | https://www.agdmaniak.pl/124755/roborock-qrevo-5ae-test/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Roborock S7 MaxV Ultra** (US) | 2 cykle mycia mopa (**pomiar w zbiorniku brudnej wody** stacji — nie poboru czystej wody) | **158 ml brudnej wody po 2 myciach (~79 ml / mycie)**; **132 ml** wody pozostałej na podłodze *(pobór czystej wody jest wyższy o wodę zatrzymaną w mopach/na podłodze i parowanie)* | https://www.thesmarthomehookup.com/ecovacs-x1-omni-roborock-s7-maxv-ultra-roomba-j7-braava-m6-are-they-worth-1000/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Roborock Saros Z70** (PL) | Pranie mopów w trybie **Deep** | **180–200 ml / mycie** | *search_web* (`agdmaniak.pl` — redirect HTTP 404) | 2026-12-31 | `pomiar` | niepotwierdzone w treści strony (HTTP 404) |
| **Roborock S8 MaxV Ultra** (PL) | Pranie mopa w trybie **Smart** | **240–250 ml / mycie** | *search_web* (`agdmaniak.pl` — redirect HTTP 404) | 2026-12-31 | `pomiar` | niepotwierdzone w treści strony (HTTP 404) |
| **Roborock S8 (bez stacji)** (PL) | Zbiornik 300 ml, poziom 3 (max) | **70–80 m²** na zbiornik 300 ml | *search_web* (`agdmaniak.pl`, `purepc.pl`) | 2026-12-31 | `pomiar` | niepotwierdzone w treści strony (brak `read_url`) |
| **Roborock Q8 Max** (US) | Ważenie zbiornika, max przepływ | **~0,4 g (ml) / sq ft** | *search_web* (`reddit.com`) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url` / 403) |
| **Roborock (auto-dozownik, np. Saros)** | Detergenty podczas prania mopa | **~2 ml** detergentu / mycie (proporcja **1:200** auto vs **1:300** ręcznie) | *search_web* (`reddit.com`) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url` / 403) |

#### Pojemności zbiorników i kody protokołu — Roborock (pojemność ≠ zużycie)
| Model i region | Robot clean (dirty) | Stacja clean / dirty | Typ mopa / sprzeczności | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|---|
| **Qrevo 5AE** (PL) | 80 ml *(w repo)* | **4,0 L / 3,5 L** | Pady obrotowe | https://www.agdmaniak.pl/124755/roborock-qrevo-5ae-test/ | 2026-12-31 | `specyfikacja` | **4 L / 3,5 L: potwierdzone w treści strony (2026-12-31)** |
| **Saros 20** (PL) | **69 ml** (auto-refill) | 4,0 L / 3,5 L *(niepotw.)* | Pady obrotowe | https://www.agdmaniak.pl/131092/roborock-saros-20-test/ | 2026-12-31 | `specyfikacja` | **69 ml: potwierdzone w treści strony (2026-12-31)** |
| **Qrevo Curv / Curv 5A1** (PL vs DE) | **80 ml** | **4,0 L / 3,25 L** (PL) vs **4,0 L / 3,0 L** (DE) | Pady obrotowe, 75°C | https://www.agdmaniak.pl/113493/roborock-qrevo-curv-5a1-opinia/ ; https://www.smarthomeassistent.de/saugroboter/vergleich/roborock-qrevo-curv-vs-roborock-qrevo-curv-2-pro/ | 2026-12-31 | `specyfikacja` | **potwierdzone w treści strony (2026-12-31)** (rozbieżność `3,25 L` vs `3,0 L` utrzymana) |
| **Qrevo Curv 2 Pro** (DE) | **70 ml** | **4,0 L / 3,0 L** | Pady obrotowe, 100°C | https://www.smarthomeassistent.de/saugroboter/vergleich/roborock-qrevo-curv-vs-roborock-qrevo-curv-2-pro/ | 2026-12-31 | `specyfikacja` | **potwierdzone w treści strony (2026-12-31)** |
| **Qrevo Edge / Slim / Saros 10 / 10R / Z70 / Curv 2 Flow** | Edge `80 ml`, Slim `72 ml`, Saros 10/10R `69–70 ml`, Z70 `69 ml`, Curv 2 Flow `~100–102 ml` dirty | `4,0 L / 3,0–3,5 L` *(różnice regionalne)* | Curv 2 Flow: wałek *SpiraFlow™* (nazwa potwierdzona na `global.roborock.com/pages/roborock-qrevo-curv-2-flow`) | *search_web* (`roborock.com`, `notebookcheck.net`, `agdmaniak.pl`) | 2026-12-31 | `specyfikacja` | niepotwierdzone w treści strony (SPA JS / brak `read_url`) |
| **S8 MaxV Ultra** *(weryfikacja sprzeczności)* | 100 ml *(w repo)* | **4,0 L / 3,5 L** (spec.) vs **3,6 L / 3,2 L** (test PL) | VibraRise 3.0 | *search_web* (`roborock.com`, `agdmaniak.pl` 404) | 2026-12-31 | `specyfikacja` | niepotwierdzone w treści strony |
| **`python-roborock` `RoborockMopIntensityV2`** | — | — | `off=200`, `low=201`, `medium=202`, `high=203`, **`custom=207`** *(uwaga: raport wyszukiwania błędnie podawał `204` — poprawiono z kodu źródłowego!)* | https://raw.githubusercontent.com/Python-roborock/python-roborock/main/roborock/data/v1/v1_code_mappings.py | 2026-12-31 | `specyfikacja` | **potwierdzone w treści strony (2026-12-31)** |

#### Deklaracje marketingowe „do X m²” — Roborock (nie przeliczane na `ml/m²`)
- S8 Pro Ultra, Qrevo MaxV / Master / Slim: **do 300 m²**; Qrevo S / Pro / Plus / 5AE: **do 330 m²**; Qrevo Curv / Edge / S Pro: **do 400 m²** — data: `2026-12-31`, klasa: `deklaracja marketingowa`, status: `niepotwierdzone w treści strony` (domena `roborock.com`, brak trwałego URL bez przekierowania).

#### Nie znaleziono — Roborock
- Brak zmierzonych stawek `ml/m²` i `ml/min` dla wody podawanej wyłącznie na podłogę w modelach ze stacją oraz mapowania poziomów `1–30` (`221–250` w protokole) na `ml/m²`.
- Brak rozbicia `ml` między tryby mycia `Light` / `Balanced` / `Deep` / `Smart` oraz wpływu samej temperatury (60–100°C) na objętość zużytej wody.
- Brak potwierdzonej pojemności czystego zbiornika wewnątrz robota dla **Qrevo Curv 2 Flow**.

---

### C.3. Ecovacs

#### Zużycie wody i wody resztkowej — Ecovacs
| Model i region | Ustawienia i warunki | Wartość ze źródła | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|
| **Deebot X8 Pro Omni** (US, OZMO Roller) | Test **100 sq ft (9,29 m²)** na max przepływie wody | **~400 ml** *(zmierzona pojemność zbiornika czystego: **4,6 L**)* | https://www.thesmarthomehookup.com/ultimate-robot-vacuum-and-mop-comparison-2025/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Deebot X1 Omni** (US, OZMO Turbo 2.0) | 2 cykle mycia padów w stacji (**pomiar w zbiorniku brudnej wody** przed i po — nie poboru czystej wody) | **442 ml brudnej wody po 2 myciach (~221 ml / mycie)**; **140 ml** wody pozostawionej na podłodze *(pobór czystej wody jest wyższy o wodę zatrzymaną w mopach/na podłodze i parowanie)* | https://www.thesmarthomehookup.com/ecovacs-x1-omni-roborock-s7-maxv-ultra-roomba-j7-braava-m6-are-they-worth-1000/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Deebot X9 Pro Omni** (US, OZMO Roller) | Test wody resztkowej na podłodze + prędkość | **0,70 g** (śr. recenzji) / **0,25 g** (tabela T80 vs X9, śr. kat. `1,01 g`); tempo **`0,93 m²/min`** | https://vacuumwars.com/ecovacs-deebot-x9-pro-omni-review-the-years-best-right-now/ ; https://vacuumwars.com/ecovacs-t80-omni-review-flagship-features-and-an-unexpected-quirk/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Deebot T80 Omni** (US, OZMO Roller) | Test wody resztkowej na podłodze | **0,3 g** (śr. kat. `1,01 g`) | https://vacuumwars.com/ecovacs-t80-omni-review-flagship-features-and-an-unexpected-quirk/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Deebot T50 Pro Omni** (US, OZMO Turbo 2.0) | Test wody resztkowej na podłodze | **0,5 g** (T50 Max Pro: **0,8 g**) | https://vacuumwars.com/t50-max-pro-omni-and-t50-pro/ | 2026-12-31 | `pomiar` | niepotwierdzone w treści strony (brak dopasowania w statycznym HTML) |
| **Deebot X8 Pro Omni** (region n/d) | Zbiornik robota 110 ml, średni przepływ | **30–50 m²** na 110 ml | *search_web* (`reddit.com` z powołaniem na support) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url` / 403) |

#### Pojemności zbiorników i sterowanie HA — Ecovacs (pojemność ≠ zużycie)
| Model i region | System mopa | Robot clean / dirty | Stacja clean / dirty | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|---|
| **Deebot T90 Pro Omni** (PL) | OZMO Roller 3.0 | **110 ml / 95 ml** | **4,0 L / 2,2 L** (`75°C` mycie, `45°C` suszenie) | https://www.agdmaniak.pl/132150/ecovacs-deebot-t90-pro-omni-premiera/ | 2026-12-31 | `specyfikacja` | **potwierdzone w treści strony (2026-12-31)** |
| **Deebot X8 Pro Omni** (US/CA) | OZMO Roller | `110 ml / 95 ml` | `4,0 L` (spec.) vs **`4,6 L` (pomiar US)** / `4,0 L` dirty | `ecovacs.com` (SPA JS); `thesmarthomehookup.com` | 2026-12-31 | `specyfikacja` / `pomiar` | `4,6 L` **potwierdzone**; reszta niepotwierdzone w statycznym HTML `ecovacs.com` |
| **Deebot X9 Pro / T80 / X5 Pro / N30 Pro Omni** | X9/T80: Roller; X5/N30: Turbo 2.0 | X9 `110` (vs `250`) / `90 ml`; T80 `110` (vs `300`) / `90 ml`; X5 `90 ml`; N30 `0` (vs `200 ml`) | X9 `4,0/2,2 L`; T80 `4,0/2,2 L` (vs `4,0 L`); X5 `4,0/3,5 L` (vs `4,0 L`); N30 `3,5/3,0 L` | *search_web* (`ecovacs.com` SPA JS, `nextpit.de`, `smarthomeassistent.de`) | 2026-12-31 | `specyfikacja` | niepotwierdzone w treści strony (SPA JS / brak `read_url`) |
| **`DeebotUniverse/client.py` (`n0vyif.py`)** | — | — | `CapabilityWater` z **`WaterCustomAmountEvent` / `SetWaterInfo(custom_amount=...)`** (`0–50`) | https://raw.githubusercontent.com/DeebotUniverse/client.py/dev/deebot_client/hardware/n0vyif.py | 2026-12-31 | `specyfikacja` | **klasa i `custom_amount`: potwierdzone w treści strony (2026-12-31)** |

#### Deklaracje marketingowe „do X m²” — Ecovacs (nie przeliczane na `ml/m²`)
- X1 Omni: **360 m²**; X2 Omni: **400 m²**; T30 Pro Omni: **≈290 m²**; T50 Pro Omni: **300 m²**; T90 Pro Omni (PowerBoost): **do 500 m²** na zadanie — data: `2026-12-31`, klasa: `deklaracja marketingowa`, status: `niepotwierdzone w treści strony` (domena `ecovacs.com`, brak trwałego URL bez przekierowania).

#### Nie znaleziono — Ecovacs
- Brak stawek `ml/min` dla wszystkich modeli i brak pomiarów poboru czystej wody `ml/m²` oraz `ml/mycie` poza **X8 Pro Omni** (`~400 ml / 100 sq ft` na max); wartość **X1 Omni** (`~221 ml/mycie`) pochodzi z pomiaru **zbiornika brudnej wody**, nie poboru czystej wody.
- Brak testów A/B porównujących `Low/Med/High` lub skalę `0–50` oraz wpływ `Intelligent Hosting` / `AI Stain Detection` (użytkownicy zgłaszają powroty co 2–5 min na błyszczących/wzorzystych podłogach).

---

### C.4. TP-Link Tapo

#### Zużycie wody — Tapo
| Model i region | Ustawienia i warunki | Wartość ze źródła | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|
| **Tapo RV30** (PL) | Poziom **3 z 3 (max)**, jazda w kratkę (2×20 m² = **39 m²**), **27 min** | **ok. 85 ml** ze zbiornika **300 ml** *(szac. redakcji: 130–140 m² na 300 ml)* | https://www.agdmaniak.pl/92627/tp-link-tapo-rv30-test/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Tapo RV30 / RV20** (300 ml) | Poziom Medium, podłogi mieszane | **50–100 m²** na 300 ml | *search_web* (`reddit.com`) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url` / 403) |
| **Tapo RV50 Pro Omni** (EN) | Codzienny cykl ~110 m², zbiornik 5 L | **~1 tydzień** na 5 L | *search_web* (`blacktubi.com`) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url`) |

#### Pojemności zbiorników i integracje HA — Tapo (pojemność ≠ zużycie)
| Model i region | Robot clean | Stacja clean / dirty | Poziomy / mop | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|---|
| **Tapo RV50 Omni** (EN) | **brak danych w oficjalnej specyfikacji** | **5 L / 4 L** | Dual Spinning Mops, **3 poziomy** | https://www.tapo.com/en/product/tapo-rv50-omni-robot-vacuum/specs | 2026-12-31 | `specyfikacja` | **potwierdzone w treści strony (2026-12-31)** |
| **Tapo RV50 Pro Omni** (EN) | **95 ml** | **5 L / 4 L** | DeepEdge Dual Spinning Mops, **3 poziomy** | https://www.tapo.com/en/product/tapo-rv50-pro-omni-robot-vacuum/specs | 2026-12-31 | `specyfikacja` | **potwierdzone w treści strony (2026-12-31)** |
| **`TapoVac-ADV`** (HACS) | — | — | `Water Level` select, `Clean Passes`, `Area Unit`, mapowanie pokoi (`real_vac_coor` dla RV50 Pro Omni); brak encji zużycia w `ml` | https://raw.githubusercontent.com/jan-tdy/TapoVac-ADV/main/README.md | 2026-12-31 | `specyfikacja` | **potwierdzone w treści strony (2026-12-31)** |

#### Deklaracje marketingowe „do X m²” — Tapo (nie przeliczane na `ml/m²`)
- Tapo RV30: **do 200 m²** na Low; RV30 Max Plus Gen 2: **do 100 m²** — data: `2026-12-31`, klasa: `deklaracja marketingowa`, status: `niepotwierdzone w treści strony` (domena `tp-link.com`, brak trwałego URL bez przekierowania).

#### Nie znaleziono — Tapo
- Brak stawek `ml/min` i `ml/m²` w specyfikacjach i FAQ TP-Link.
- Brak pomiarów `ml/mycie` i liczby myć z 5 L dla **RV50 Omni / RV50 Pro Omni**.
- Brak pojemności zbiornika w robocie dla **RV50 Omni** (bez „Pro”).

---

### C.5. Narwal

#### Zużycie wody — Narwal
| Model i region | Ustawienia i warunki | Wartość ze źródła | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|
| **Narwal Freo Z Ultra** (US) | Test **100 sq ft (9,29 m²)** na max przepływie wody | **1,1 L (1100 ml)** *(najwyższe zużycie w teście 6 flagowców!)* | https://www.thesmarthomehookup.com/ultimate-robot-vacuum-and-mop-comparison-2025/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **Narwal Flow** (region n/d) | Standardowa wilgotność, relacje z 1 zbiornika 3,5–5 L | **~180–190 m²** (relacja Reddit) | *search_web* (`reddit.com`) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url` / 403) |

#### Pojemności zbiorników i integracje HA — Narwal (pojemność ≠ zużycie)
| Model i region | Robot clean / dirty | Stacja clean / dirty | Mop / sprzeczności / HA | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|---|
| **Narwal Freo X Ultra / Z Ultra** | **Sprzeczność X Ultra:** `280 ml` (`chinaplanets.com`) vs brak zbiornika (`rtings.com`, `justadadapproved.com`) | **4,5 L** clean / `4,05–4,1 L` dirty *(uwaga: `chinaplanets.com` podaje też `5 L / 4,5 L` w porównaniu!)* | 2 trójkątne pady obrotowe | https://www.chinaplanets.com/porovnanie-vysavacov-narwal-freo-z-ultra-vs-narwal-freo-x-ultra-vs-narwal-freo-x-plus/ | 2026-12-31 | `specyfikacja` | **`280 ml` i `4,5 L` oraz `5 L / 4,5 L` w tekście ChinaPlanets: potwierdzone (2026-12-31)**; brak zbiornika w `rtings.com` niepotwierdzone (HTML 840 B) |
| **Narwal Flow** (2025) | `~120 ml` dirty *(niepotw.)* | `5,0 L / 4,75 L` *(niepotw.)* | Wałek taśmowy *FlowWash Track Mop*, **16 dysz**, woda **45°C (113°F)** | https://vacuumwars.com/narwal-flow-ifa-2025/ | 2026-12-31 | `specyfikacja` | **`45°C (113°F)` i `16 targeted nozzles`: potwierdzone w treści strony (2026-12-31)**; pojemności niepotwierdzone |
| **Narwal Freo Z10 / Flow 2 / Freo 20 / X10 Pro / Pro / S** | Z10: `0` vs `300 ml`; Flow 2: `130/120 ml`; Freo 20: `130 ml`; Freo S: `300 ml` | Z10 `4,5–5,0 L / 4,0–4,75 L`; Flow 2 `4,5/4,05 L` vs `5,0/4,75 L`; X10 Pro `5,0/4,75 L`; Freo S brak | Track Mop (Flow 2, Freo 20) vs trójkątne pady (Z10, X10 Pro, Pro) vs płaski pad (S) | *search_web* (`manuals.plus`, `narwalindia.com`, `basic-tutorials.com`) | 2026-12-31 | `specyfikacja` | niepotwierdzone w treści strony (brak `read_url`) |
| **`sjmotew/NarwalIntegration`** (HACS) | — | — | Lokalny WebSocket port **9002**; `water level`, `mop strength`, `passes`, `route`, profile per-room, `narwal.clean_rooms` (v1.0.13) | https://raw.githubusercontent.com/sjmotew/NarwalIntegration/master/README.md | 2026-12-31 | `specyfikacja` | **potwierdzone w treści strony (2026-12-31)** |

#### Deklaracje marketingowe „do X m²” — Narwal (nie przeliczane na `ml/m²`)
- Narwal Flow: **120 m²** (vac+mop) / **180 m²** (mop only) z 5 L; do **300 m²** cykl; Freo X/Z Ultra: **200–255 m²** — data: `2026-12-31`, klasa: `deklaracja marketingowa`, status: `niepotwierdzone w treści strony` (domeny `narwal.com`/`reddit.com`/`originofbots.com`, brak trwałego URL bez przekierowania).

#### Nie znaleziono — Narwal
- Brak pomiarów `ml/m²`, `ml/min` i `ml/mycie` (poza jedynym pomiarem `1,1 L / 100 sq ft` na max dla **Freo Z Ultra**).
- Brak oddzielnych pojemności clean/dirty dla **Freo Pro** i nierozstrzygnięte sprzeczności zbiornika robota w **Freo X Ultra** (`0` vs `280 ml`) i **Freo Z10** (`0` vs `300 ml`).

---

### C.6. eufy

#### Zużycie wody — eufy
| Model i region | Ustawienia i warunki | Wartość ze źródła | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|
| **eufy Omni S1 Pro** (US, HydroJet wałek) | Test **100 sq ft (9,29 m²)** na max przepływie wody | **188 ml** *(zmierzona pojemność czystego zbiornika: **3,0 L**)* | https://www.thesmarthomehookup.com/ultimate-robot-vacuum-and-mop-comparison-2025/ | 2026-12-31 | `pomiar` | **potwierdzone w treści strony (2026-12-31)** |
| **eufy Omni S1 / S1 Pro** (EU) | Szacunek producenta w artykule o roztworze czyszczącym | ok. **500 ml** *(kontekst: czyszczenie padów/cykl)* | https://service.eufy.com/eu/article-description/The-S1-Series-S1-and-S1-Pro-Cleaning-Solution-Information | 2026-12-31 | `deklaracja marketingowa` / `specyfikacja` | **fragment `roughly estimated at 500ml`: potwierdzone w treści strony (2026-12-31)** *(niejasne bez pełnego akapitu czy dotyczy 1 cyklu czy tygodnia/butelki)* |
| **eufy Omni E25 / E28** (HydroJet) | Ustawienie High (woda odessana do zbiornika brudnego) | ok. **20 ml** w brudnym zbiorniku | *search_web* (`reddit.com`) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url` / 403) |
| **eufy X10 Pro Omni** (pady) | Poziom Medium, ~600 sq ft (~55–60 m²) | **1/3–1/2 zbiornika 3,0 L** | *search_web* (`reddit.com`) | 2026-12-31 | `relacja użytkownika` | niepotwierdzone w treści strony (brak `read_url` / 403) |

#### Pojemności zbiorników (w tym rozstrzygnięcia z `model-evidence-review-2026-10-05.md`) i HA — eufy
| Model i region | Stacja clean / dirty | Robot clean / dirty | Uwagi / sprzeczności | URL | Data | Klasa dowodu | Weryfikacja |
|---|---|---|---|---|---|---|---|
| **eufy Omni C28** (US, `t211a120`) | **2,2 L / 8 L** (na stronie produktu!) vs `2,2 L / 2,2 L` (`manuals.plus` / 403) | `120 ml / 100 ml` (`manuals.plus`, niepotw.) | **Potwierdzono źródło konfliktu z repo:** na żywej stronie US naprawdę widnieje `2.2L clean water tank` i `8L Dirty Water Tank` obok worka `3L` (podejrzana anomalia redakcyjna vs SKU!) | https://www.eufy.com/products/t211a120 | 2026-12-31 | `specyfikacja` | **`2.2L` / `8L` / `3L` na `eufy.com`: potwierdzone w treści strony (2026-12-31)**; `2.2L / 2.2L` niepotwierdzone (403) |
| **eufy Omni S2** (EU-EN vs TW; w repo: `US vs Taiwan`) | **EU-EN: 2,5 L / 1,8 L** (worek `3 L`) vs **TW: 3,0 L / 2,0 L** (`pchome.com.tw`, niepotw.) | brak w spec. | Potwierdzono wariant EU-EN (`t2081g11`); w `docs/model-evidence-review-2026-10-05.md` odnotowany jest konflikt `US vs Taiwan` — oba pozostawiono obok siebie | https://www.eufy.com/eu-en/products/t2081g11 | 2026-12-31 | `specyfikacja` | **EU-EN `2.5L / 1.8L / 3L`: potwierdzone w treści strony (2026-12-31)**; TW niepotwierdzone |
| **eufy Omni S1 / S1 Pro** | `3,0 L / 2,0 L` (`3,0 L` pomiar US) | `240 ml / 220 ml` *(niepotw.)* | HydroJet Always Clean Mop | https://www.thesmarthomehookup.com/ultimate-robot-vacuum-and-mop-comparison-2025/ | 2026-12-31 | `pomiar` / `specyfikacja` | **`3 L` stacja: potwierdzone**; `2,0 L / 240 / 220 ml`: niepotwierdzone |
| **eufy Omni C20 / E25 / E28 / X10 Pro** | C20 `2,5/2,4 L`; E25/E28 `2,5/1,8 L`; X10 `3,0/2,7 L` | C20 `0 ml` (RTINGS) vs mikrozbiornik; E25/E28 nieopublikowane; X10 `80 ml` | — | *search_web* (`eufy.com`, `rtings.com`) | 2026-12-31 | `specyfikacja` | niepotwierdzone w treści strony (brak `read_url`) |
| **`tkoba1974/ha-eufy-robovac-s1-pro`** (HACS) | — | — | `Water level adjustment`, `Cleaning mode selection`, `Rolling Mop`, `Dirty Water Tank` (tylko odczyt/wyświetlanie) | https://raw.githubusercontent.com/tkoba1974/ha-eufy-robovac-s1-pro/main/README.md | 2026-12-31 | `specyfikacja` | **potwierdzone w treści strony (2026-12-31)** |

#### Deklaracje marketingowe „do X m²” — eufy (nie przeliczane na `ml/m²`)
- S1 Pro: **do 1000 m²** (cały cykl z uzupełnianiem); E25/E28: **5000–8000 sq ft** / `180 m² × 4` z 2,5 L; X10 Pro: `150 m² × 2–3` z 3 L; C20: **do 950 sq ft** — data: `2026-12-31`, klasa: `deklaracja marketingowa`, status: `niepotwierdzone w treści strony` (domeny `eufy.com`/`anker.com`/`manuals.plus`, brak trwałego URL bez przekierowania).

#### Nie znaleziono — eufy
- Brak stawek `ml/m²`, `ml/min` i zweryfikowanych pomiarów `ml/mycie` poza testem `188 ml / 100 sq ft` na max dla **S1 Pro**.
- Brak oficjalnych pojemności `robot_clean` / `robot_dirty` dla **Omni E25**, **Omni E28** i **Omni S2**.
- Brak ostatecznego rozstrzygnięcia sprzeczności **Omni C28** (`8 L` na stronie US vs `2,2 L` w innych źródłach).

---

## D. Plan zmian (w kolejności wpływu na niezawodność i dokładność)

Wszystkie zmiany poniżej to propozycja do **ETAPU 2** (do zatwierdzenia przez Macieja — na tym etapie nie zmieniono kodu produktu). Pakiety ułożono od najmniejszych i największych pod względem wpływu na niezawodność, z rozróżnieniem zmian pewnych (błędy w kodzie) od kalibracji priorytetowych założeń fizycznych.

### Pakiet P0 — Odblokowanie niezawodnego szacunku i kalibracji dla nieznanych modeli i Dreame (najwyższy wpływ na niezawodność)

| # | Zakres (`plik:linia`) | Minimalna zmiana | Testy | Ryzyko dla obecnych użytkowników |
|---|---|---|---|---|
| P0.1 | `discovery.py:211-217`, `sensor_calculations.py:576-597` | Wywoływać `resolve_profile` **po** `_signals_for_device` (przekazując wykryte `signals`). W `apply_custom_calibration` nie blokować nadpisania `capability="unknown"` (`579`) przez `setdefault`, gdy resolver zwraca `automatic_estimate`. | `test_profile_selection.py` + nowy test discovery nieznanego modelu z wykrytymi sygnałami (`capability == "automatic_estimate"`, `estimate_basis == "generic_prior"`). | Niskie. Dotyczy nieznanych modeli, które dotąd błędnie raportowały `capability="unknown"`. |
| P0.2 | `profiles.py:365-366,441-447,480-485` | Usunąć wykluczenie `dreame_vacuum` z `_generic_unknown_model` (prior nie blokuje nauki z pustego zbiornika ani `nominal_time_learning`, gdy brak `area_sensor`). Rozszerzyć `_MOP_EVIDENCE_ROLES` o `water_box_attached_attribute`, `mop_attached_attribute`, `mop_intensity_attribute` i `water_box_detached_sensor`. Rozszerzyć wnioskowanie `dock_clean` o `dock_status_sensor` i `clean_water_tank_status_sensor`. *(Osobno w P2.3: uzupełnić `mop_system: "rotating_pads"` w `dreame_l40_ultra` / `dreame_l40_ultra_gen_2`, bez czego `family_mop_system` nie dopasuje serii `l40_ultra`.)* | Nowy test end-to-end nieznanego Dreame (np. `dreame.vacuum.r2579h` przed wpisaniem do katalogu): discovery → `generic_prior` (`mop_system="unknown"`; albo `rotating_pads` po uzupełnieniu serii `l40_ultra`) → szacunek z pasmem → mycie → pusty zbiornik → kalibracja → zawężenie pasma. | Średnie (pozytywne): nieznane Dreame zaczną pokazywać estymatę zamiast `unknown`. Użytkownicy ze stacją bez `dock_error_sensor` zyskają wnioskowanie `dock_clean` (sprawdzić brak fałszywych resetów dla robotów bez stacji). |
| P0.3 | `tick.py:1177-1178,2935-2937` | Wyczyścić `dreame_lock_unverified_reset` dla bieżącego zbiornika (`last_reset_ts`), gdy zablokowana kontrolka poprawnie odblokowała się i przeszła weryfikację. Blokować kalibrację wyłącznie przy `dreame_lock_failed_reset` lub aktywnym niezweryfikowanym `pending` w chwili pustego zbiornika. | Test regresyjny cyklu Dreame: start z blokowaną kontrolką → `unavailable` w trakcie zadania → odblokowanie z tą samą wartością → pusty zbiornik → próbka **zaakceptowana**; osobny test gdy wartość po odblokowaniu się zmieniła → próbka **odrzucona**. | Niskie. Odblokowuje realną kalibrację u wszystkich użytkowników Dreame z zablokowanymi kontrolkami. |
| P0.4 | `estimation.py:330-340` | Zdjąć obcięcie `min(cold, COLD_BAND_PERCENT)` (linia `336`) dla `n == 0` w `residual_band_percent`, aby przed pierwszą kalibracją wyświetlane było uczciwe pasmo z `BASIS_UNCERTAINTY_PERCENT` (`class_prior`: ±50%, `generic_prior`: ±65%, `time_prior`: ±75%), a po 1–3 zbiornikach zawężało się empirycznie (`p90 × inflation` do `5%`). | `test_estimation_benchmark.py` (sprawdzenie pokrycia ≥85% dla `n = 0, 1, 2, ...` i zgodności z `BASIS_UNCERTAINTY_PERCENT`). | Niskie-średnie: u nieskalibrowanych użytkowników `remaining_percent_low` będzie konserwatywniejsze (wcześniejsze ostrzeżenie przed pustym zbiornikiem). |

### Pakiet P1 — Odporność na znikające ustawienia i nieznane poziomy wody (koniec fałszywych `accounting_incomplete`)

| # | Zakres (`plik:linia`) | Minimalna zmiana | Testy | Ryzyko |
|---|---|---|---|---|
| P1.1 | Integracja z `VWM-40` (PR #49) i `VWM-39` (PR #50) + `discovery.py:462-463` | Po pełnej recenzji obu PR (nie powielać na ślepo): `self_clean_time`/`self_clean_area` jako `not_applicable` przy niewłaściwym typie częstotliwości; rozszerzyć `locked_roles` oraz filtr `segment|room` w `discovery.py:462-463` na `cleaning_mode_entity` i `mop_intensity_entity`; ocenić `dreame_shortcut.py`. | Testy z PR #49/#50 (`test_dreame_v50_task_lock.py` itp.) + test `ambiguous_roles` dla per-room selects. | Średnie: zweryfikować, że zniknięcie pojedynczej kontrolki poza `PROPERTY_AVAILABILITY` nadal jest oznaczane w diagnostyce. |
| P1.2 | `tick.py:1532-1545` | Rozdzielić ścieżkę ścisłą (`verified_model`/`device_calibration` — zostaje fail-closed) od ścieżki `labeled_estimate`: na `labeled_estimate` utrata pomocniczej kontrolki kontekstowej (`CONTEXT_SETTING_ROLES`) **nie** zeruje bilansu do `unknown`, lecz wyłącza uczenie dla tego cyklu i poszerza pasmo niepewności (+10–15 pkt proc., analogicznie do `cycle_uncounted_interval`). | Nowe testy rozdziału fail-closed (profil zweryfikowany) vs degradacja z pasmem (estymata etykietowana). | Średnie: istniejące testy oczekujące `accounting_incomplete` po `observed_setting_unavailable` trzeba jawnie podzielić wg trybu źródła. |
| P1.3 | `tick.py:1357-1371,2558-2559,2683-2685` | Na ścieżce `labeled_estimate` dla `unmapped_intensity` zastosować mnożnik `1.0` + poszerzenie pasma (+25 pkt proc.) i diagnostykę `intensity_unmapped` zamiast `accounting_incomplete`. Dla jawnej stawki użytkownika zostawić ostrzeżenie. | Test nierozpoznanego zlokalizowanego tokenu (np. z `xiaomi_home`) na `labeled_estimate` vs `user_calibration`. | Niskie-średnie: brak fałszywych pauz na egzotycznych nazwach opcji. |
| P1.4 | `tick.py:3218-3231`, `tick.py:2317-2320` | Dla `refilling_robot_tank` / `transferring_water_to_robot` nie ustawiać `accounting_incomplete` na bilansie stacji (woda jest już rozliczana jako zużycie podłogowe). Dla `tray_cleaning` dodać niezerujące poszerzenie pasma (lub jawną etykietowaną estymatę po pomiarze). Dla `floor_only` bez `wash_volume_ml` — rozważyć opcjonalny fallback na klasowy `wash_volume_ml` z poszerzonym pasmem. | Test sekwencji `washing → clean_add_water → washing` (deduplikacja 1 mycia — **VWM-38**) i test `tray_cleaning`. | Niskie. |

### Pakiet P2 — Wyższa dokładność modelu fizycznego i ustawień (najwyższy wpływ na dokładność)

| # | Zakres (`plik:linia`) | Minimalna zmiana | Testy | Ryzyko |
|---|---|---|---|---|
| P2.1 | `tick.py:3702-3737`, `integration_adapters.py:256`, `estimation.py` | Podłączyć Dreame `wetness_level` (1–32) jako źródło `mop_intensity`; zastąpić 3 dyskretne kubełki dla encji `number` (`1–32` Dreame, `1–30` Roborock, `0–50` Ecovacs) ciągłą interpolacją `[0.7 .. 1.5]` po `[min..max]`, a w `setting_model` kodować poziomy liczbowe jako cechę ciągłą zamiast dziesiątek osobnych kategorii. | Testy monotoniczności i ciągłości na `1, 8, 16, 24, 32` oraz `test_estimation_benchmark.py` z różnymi poziomami wody. | Średnie: zmienia mnożnik dla części użytkowników z `number` (np. `16/32` zmienia się z kubełka `medium = 1.0` na interpolowane `~1.087`, a `1/32` pozostaje `0.7`). Zapisane `calibration_samples` zostają, a po 1–2 zbiornikach skala się dostroi. |
| P2.2 | `estimation.py:42-77`, `tick.py:2302-2342` | **Rewizja priorów (wymaga decyzji Macieja):**<br>• `TYPICAL_M2_PER_ACTIVE_MINUTE`: obecne `1.2 m²/min` vs średnia *Navigation Efficiency* Vacuum Wars **`0.70 m²/min`** *(nie jest to wyizolowane tempo samego mopowania — wymaga sprawdzenia warunków testu przed zmianą stałej!)*.<br>• `CLASS_PRIORS["rotating_pads"]["wash_volume_ml"]`: obecne `120 ml` vs potwierdzone w AGDManiak pomiary **`150–250 ml`** w trybie Deep (wyłącznie jedna marka: Roborock — Qrevo 5AE `150–160`, Curv `180–200`, Saros 10R/MaxV `250`, Saros 20 `200–210` pre/mid i `300` final). Uwaga: w trybach `Water-Saving`/`Daily` zużycie może być niższe.<br>• Prior strukturalny dla `mop_wash_level` (`water_saving` vs `daily` vs `deep`) oraz opcjonalne rozróżnienie fazy mycia (`pre-wash`, `mid-wash`, `final-wash`). | `test_estimation_benchmark.py` na macierzy scenariuszy (tryby oszczędne i dogłębne, Matter bez `area_sensor`). | **Wysokie dla istniejących nieskalibrowanych użytkowników** — zmiana bazowych priorów przesuwa `used_ml` o 25–70%; użytkownicy już skalibrowani (`calibration_samples >= 1`) wyrównają to dopiero w kolejnym oknie. Dlatego wymaga jawnej decyzji Macieja i najlepiej pomiaru w trybie `Daily`. |
| P2.3 | `model_profiles.json` | Dodać **`dreame_l40_ultra_ae`** (`dreame.vacuum.r2579h` oraz `r2579a` — z jawnym oznaczeniem `equivalence_verified: false` do czasu potwierdzenia tożsamości sprzętowej i modułu detergentu; `4500/4000/80 ml`, `rotating_pads`, `75°C`, zweryfikowane `ge.dreametech.com` / `sklep.dreame-polska.pl`; *uwaga: link Vacuum Wars dotyczy serii L40s*), uzupełnić `mop_system` w `dreame_l40_ultra`/`dreame_l40_ultra_gen_2` oraz wyłącznie **potwierdzone w treści stron** brakujące pojemności (np. `Roborock Qrevo Curv 5A1` `4000/3250 ml` PL vs `3000 ml` DE, `Qrevo 5AE` `4000/3500 ml`, `Saros 20` `69 ml`, `Ecovacs T90 Pro Omni` `110/95 ml` + `4000/2200 ml`, `eufy Omni S2 EU-EN` `2500/1800 ml` — z zachowaniem regionu/SKU!). Nie dodawać niepotwierdzonych liczb ani `eufy C28 8 L`! | `test_profile_catalog` / walidacja `model_profiles.schema.json`. | Niskie (nowy model + uzupełnione `null` z potwierdzonymi źródłami). |
| P2.4 | `tick.py:1936-1945,2054-2081` | Oddzielić `firmware` od `pooled_log_factor`: po aktualizacji firmware zachować wiedzę z poprzednich zbiorników jako `robot_pooled` z poszerzonym pasmem (±25%) zamiast zerowania do surowego prioru. | Test zmiany `sw_version` między zbiornikami → zachowany `robot_pooled` z szerszym pasmem, po 1–2 zbiornikach powrót do własnej skali. | Niskie. |
| P2.5 | `estimation.py:652-682` | Zweryfikować semantykę `area_sensor` dla 2 przejść (`passes=2`) na Roborock, Ecovacs i TapoVac — jeśli `area_sensor` już podwaja m², wyłączyć `effect_prior` `+30%` dla tych adapterów (żeby nie liczyć 2 przejść dwukrotnie). | Testy z realnym zapisem historii 1× vs 2× przejścia. | Średnie (usuwa potencjalne przeszacowanie przy 2 przejściach). |

### Pakiet P3 — Nieznane platformy i zbiornik brudnej wody (`VWM-37`)

| # | Zakres | Minimalna zmiana | Testy | Ryzyko |
|---|---|---|---|---|
| P3.1 | `profiles.py:445-447`, `tick.py:2605-2615` | Dla platform bez adaptera (Narwal, eufy, SwitchBot, Tuya) umożliwić `active_time_prior` (±75%) z samego stanu `vacuum.* == cleaning`, gdy użytkownik ręcznie potwierdzi, że robot mopuje (lub przypisze encję mopa). | Test ręcznie skonfigurowanej encji mopa bez `area`/`duration`/`status_sensor`. | Niskie (opt-in użytkownika). |
| P3.2 | `dirty_tank.py` (**VWM-37**) | Dodać opcjonalny współczynnik odzysku wody brudnej (osobno dla wody podłogowej, która głównie paruje, oraz wody z mycia mopa, która w większości wraca do zbiornika brudnej wody). Do czasu pomiaru zachować bezpieczny konserwatywny model górnej granicy (1:1 jak dziś). | Testy jednostkowe `dirty_tank.py` + sprawdzenie etykiety „szacunek górnej granicy”. | Niskie (nie wpływa na bilans czystej wody). |

### Lista pomiarów fizycznych (niezbędne, by przejść z szacunku na zweryfikowane stawki)

| Priorytet | Model / grupa | Co dokładnie zmierzyć | Zalecana metoda | Dlaczego brakuje w sieci? |
|---|---|---|---|---|
| 1 | **Dreame L40 Ultra AE** (`r2579h` — 2 roboty z `VWM-38`) | Zużycie wody w pełnym cyklu oraz osobno: 1× mycie (`Water-Saving` vs `Daily` vs `Deep`), `CleanGenius` vs `Custom`, wpływ `wetness_level` (np. 8 / 16 / 32) i `washing_mode` (`75°C` vs zimna). | Waga kuchenna (rozdzielczość 1 g) zbiornika czystego **i** brudnego przed/po każdym zdarzeniu + zanonimizowane Diagnostics/historia z HA. | Zero publicznych pomiarów dla `r2579h`/`r2579a`. |
| 2 | **Roborock S8 MaxV Ultra** (Maciej) + **Qrevo / Saros** | Rozdzielić: (a) `ml/m²` na podłogę dla `Fast/Standard/Deep` × `Low/Med/High`, (b) `ml` na `pre-wash` vs `mid-wash` vs `final-wash` vs `re-wash`, (c) `ml` na `Light`/`Balanced`/`Deep`/`Smart`, (d) współczynnik zwrotu wody brudnej (**VWM-37**). | Waga zbiornika czystej i brudnej wody po każdej pojedynczej fazie (odłączając robot od stacji po fazie); dodatkowo sprawdzić `area_sensor` przy `passes=1` vs `passes=2`. | Brak rozbicia podłoga vs stacja oraz tryby `Light`/`Balanced`/`Deep` w testach publicznych. |
| 3 | **Ecovacs (OZMO Roller vs Turbo 2.0)** | Zużycie `ml/m²` i `ml/mycie` przy stałym interwale (15 min) dla `Low`/`Med`/`High` lub 3 punktów skali `0–50` (np. 10 / 25 / 50) oraz przy wyłączonym vs włączonym `Intelligent Hosting`. | Waga zbiornika czystego i brudnego w stacji oraz (dla wałka) wewnętrznego zbiornika brudnego `90–95 ml`. | Jedyny pomiar dla wałka (X8) to max flow `~400 ml / 100 sq ft`; brak danych dla `T90`/`X9`/`T80`. |
| 4 | **Tapo RV30 / RV50 Omni / RV50 Pro Omni** | RV30: `ml/m²` i `ml/min` dla poziomów `1 / 2 / 3` (pojedynczy przejazd, nie tylko kratka). RV50: `ml/mycie` dla `Water-Saved` / `Daily` / `Deep` oraz pojemność `robot_clean` w RV50 bez Pro. | Waga / menzurka przed i po kontrolowanym cyklu na znanym metrażu twardej podłogi. | Brak danych `ml/mycie` dla RV50 oraz `Low/Med` dla RV30. |
| 5 | **Narwal / eufy (wałek vs pady)** | Zweryfikować skrajny rozrzut z benchmarku *The Hook Up Home* (`188 ml` eufy S1 Pro vs `1100 ml` Narwal Freo Z Ultra na `9,29 m²` max) w trybach codziennych (`Standard` / `Medium`). | Waga zbiornika czystego/brudnego w standardowym cyklu domowym. | W sieci dostępny wyłącznie test `max flow`. |
| 6 | **Samoczyszczenie tacy (`tray_cleaning`) i wpływ temperatury** | Objętość wody na 1 cykl `tray_cleaning` oraz porównanie objętości mycia mopa na zimno vs `60–75°C` przy tym samym trybie. | Waga zbiornika przed i po pojedynczym cyklu serwisowym. | Brak jakichkolwiek twardych pomiarów w sieci. |

---

## Co zostało już rozwiązane przed ETAPEM 2 (PR #49, PR #50, poprawka L40 Ultra AE)

Pomiędzy zakończeniem ETAPU 1 (`b48d4bb`) a punktem wyjścia ETAPU 2 (`e21909d`) na gałęzi `antigravity/vwm-etap2` znalazły się trzy commity, które zamknęły część punktów z planu D:

- **`7b776ac` (PR #49 — blokady kontrolek i stany stacji Dreame V50):**
  - Traktowanie nieużywanego progu mycia (`self_clean_time` przy `by_area`, `self_clean_area` przy `by_time`) jako `not_applicable` (`_DREAME_WASH_THRESHOLDS`).
  - Rozszerzenie kontrolek blokowanych zadaniem (`_DREAME_MOP_CONTROLS`, m.in. `wetness_level`, `mop_temperature`, `mop_pressure`, `mop_pad_humidity`), z zachowaniem wykrywania ich utraty poza blokadą zadania.
  - Utrzymanie blokady przez `paused`, `extra_cleaning` i `auto_emptying` oraz uznanie `waiting_for_task` za bezczynny stan na stacji.
  - *(Niezależnie pozostaje do naprawienia w Pakiecie E czyszczenie `dreame_lock_unverified_reset` po poprawnym odblokowaniu.)*
- **`1c7fe72` (PR #50 — skróty Dreame, filtr per-pokój i marka MOVA):**
  - Nowy moduł `dreame_shortcut.py` czytający ustawienia skrótów z atrybutu `shortcuts` encji `vacuum.*` i śledzący etapy skrótu.
  - Wykluczenie encji per-pokój (`segment|room`) w `discovery.py` (`_ROOM_LEVEL_ROLES`) także dla `cleaning_mode_entity` i `mop_intensity_entity`.
  - Oznaczanie `wetness_level`, `mop_temperature` i `mop_pressure` jako `not_applicable` w trybie samego odkurzania (`sweeping`).
  - Rozwiązywanie marki `mova` (`mova.vacuum.r2582a/c/h/k`) w `profiles.py` dla adaptera `dreame_vacuum`, mimo że integracja zgłasza producenta `Dreametech`.
- **`e21909d` (poprawka Codexa dla Dreame L40 Ultra AE):**
  - Dodanie profilu `dreame_l40_ultra_ae` (`r2579a/h`, `r500za/h`, `4500 ml` clean / `4000 ml` dirty, `mop_system: rotating_pads`) w `model_profiles.json`.
  - Priorytet natywnej fazy `sweeping`/`mopping` nad przestarzałym globalnym ustawieniem trybu (`dreame_phase_conflict`) oraz ochrona granicy sucho/mokro (`dreame_phase_boundary`).
  - Deduplikacja mycia mopa przy sekwencji `washing → clean_add_water → washing` oraz doprecyzowanie granic skrótów w `dreame_shortcut.py`.

Wszystkie powyższe punkty nie są już powielane w pakietach A–F ETAPU 2.
