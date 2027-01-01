# VWM 5.20.0 — Raport uzupełnienia katalogu robotów i stacji (2026-12-31)

## 1. Stan katalogu przed i po

| Metryka | Przed (`a4194c3`) | Po (`antigravity/vwm-katalog`) | Zmiana |
|---|---:|---:|---:|
| Liczba profili | 135 | **148** | +13 (8 Narwal, 4 Ecovacs, 1 Roborock Q8 Max) |
| Profile z `tracked_capacity_ml` | 76 | **77** | +1 (`eufy_omni_s2` EU-EN 2500/1800 ml) |
| Profile z wypełnionym `model_ids` | 7 | **34** | +27 |
| `roborock_s8_maxv_ultra` (robot Macieja) | bez zmian | **identyczny bajtowo** | 0 zmian |

## 2. Dane potwierdzone przez bezpośredni odczyt HTTP (`2026-12-31`)

1. **Roborock (`Python-roborock/python-roborock/main/roborock/const.py`, `code_mappings.py`):**
   - `roborock_s8_pro_ultra`: `roborock.vacuum.a70`, `a70`
   - `roborock_q8_max` (nowy): `roborock.vacuum.a73`, `a73` (`mop_system: pad`)
   - `roborock_q_revo`: `roborock.vacuum.a75`, `a75`
   - `roborock_qrevo_pro`: `roborock.vacuum.a101`, `a101`
   - `roborock_qrevo_s`: `roborock.vacuum.a104`, `a104`
   - `roborock_qrevo_master`: `roborock.vacuum.a117`, `a117`
   - `roborock_qrevo_curv`: `roborock.vacuum.a135`, `a135`
   - `roborock_saros_10`: `roborock.vacuum.a147`, `a147`
   - `roborock_saros_z70`: `roborock.vacuum.a179`, `a179`
   - `roborock_qrevo_edge`: `roborock.vacuum.a197`, `a197`
2. **Ecovacs (`DeebotUniverse/client.py/dev/deebot_client/hardware/*.py`):**
   - `ecovacs_deebot_x8_pro_omni`: `n0vyif`
   - `ecovacs_deebot_x2_omni`: `p7l7iu` (wariant Height)
   - Nowe profile: `ecovacs_deebot_x9_pro_omni` (`ilt3k8`, `roller`), `ecovacs_deebot_t80s_omni` (`rzwv5p`, `roller`), `ecovacs_deebot_t30_pro_plus` (`n9f2g8`, `rotating_pads`), `ecovacs_deebot_t30s_pro_omni` (`xco2fc`, `rotating_pads`).
3. **Narwal (`sjmotew/NarwalIntegration/master/docs/MODELS.md`):**
   - Nowe profile: `narwal_flow` (`AX12`, `roller`), `narwal_flow_2` (`QxMSPG6VSO`, `iSuVlI1If2`, `mkbqaprvrb`, `roller`), `narwal_freo_z10_ultra` (`CX4`, `rotating_pads`), `narwal_freo_z10_pro` (`AX26`, `rotating_pads`), `narwal_freo_x10_pro` (`AX15`, `rotating_pads`), `narwal_freo_20` (`fjhpiem4ba`, `roller`), `narwal_freo_20_edge` (`ulonq49mm1`, `roller`), `narwal_freo_z_ultra` (`CX7`, `rotating_pads`).
4. **Dreame / MOVA:** promocja już zweryfikowanych identyfikatorów `dreame.vacuum.*` / `mova.vacuum.*` z `identifiers` do `model_ids` w `dreame_l40_ultra_ae`, `dreame_x50_ultra` i `mova_v50_ultra_complete`.
5. **eufy (`https://www.eufy.com/eu-en/products/t2081g11`, HTTP 200):** `eufy_omni_s2` — `dock_clean: 2500 ml`, `dock_dirty: 1800 ml` (EU-EN).

## 3. Ocena sensu zmierzonych stawek (przed wpisaniem do katalogu)

Źródło potwierdzone HTTP 200: `https://www.thesmarthomehookup.com/ultimate-robot-vacuum-and-mop-comparison-2025/`
(test na **100 sq ft = 9,29 m²**, **maksymalny przepływ wody**, **łączne zużycie wody bez rozbicia na podłogę i mycie mopa w stacji**).

| Model | Zmierzono | Przelicznik na m² | Porównanie z typem mopa | Decyzja | Powód |
|---|---:|---:|---|---|---|
| **Narwal Freo Z Ultra** | ~1100 ml / 9,29 m² | ~118,4 ml/m² | >10× `rotating_pads` (7–12 ml/m²) | **Nie wpisano** (tylko raport) | Odstaje >2×; brak 2. źródła; miesza mycie i podłogę |
| **Dreame X50 Ultra** | ~400 ml / 9,29 m² | ~43,1 ml/m² | >2× `rotating_pads` (7–12 ml/m²) | **Nie wpisano** (tylko raport) | Odstaje >2×; tryb max + mycie w środku |
| **Ecovacs X8 Pro Omni** | ~400 ml / 9,29 m² | ~43,1 ml/m² | >2× `roller` (10–15 ml/m²) | **Nie wpisano** (tylko raport) | Odstaje >2×; tryb max + mycie w środku |
| **Roborock Saros 10R** | 326 ml / 9,29 m² | ~35,1 ml/m² | >2× `rotating_pads` (7–12 ml/m²) | **Nie wpisano** (tylko raport) | Odstaje >2×; tryb max + mycie w środku |
| **eufy Omni S1 Pro** | 188 ml / 9,29 m² | ~20,2 ml/m² | ~1,3× `roller` max (15×1,5=22,5) | **Nie wpisano** (tylko raport) | Pojedyncze źródło na max z wliczonym myciem wałka — zakaz liczenia razem z osobnym `wash_volume_ml` |

## 4. Sprzeczności odnotowane (bez uśredniania)

- **eufy Omni S2 (`T2081`):** `dock_clean/dirty` `2500/1800 ml` (EU-EN, HTTP 200) vs `3000/2000 ml` (TW, niepotwierdzone).
- **eufy Omni C28 (`T211A`):** strona US `eufy.com/products/t211a120` podaje `Auto Wastewater Collection 8L` (prawdopodobnie anomalia redakcyjna) vs `2200 ml` w manualach; detergent `473 ml`.
- **Roborock S8 MaxV Ultra:** `dock_clean/dirty` w katalogu `4000 / null`, `robot_clean 100 ml`, `wash_volume_ml 150 ml` (nie zmieniane). Inne źródła podają `4000/3500` vs `3600/3200` (HTTP 403/niepotwierdzone) i `detergent 580 ml` (niepotwierdzone).
- **Xiaomi H50 / X10+:** sprzeczności regionalne `dock_dirty` (`4000` vs `3200 ml` w H50; `2500` vs `4000 ml` w X10+) niepotwierdzone bezpośrednio na stronach producenta.
- **Dreame X50 Ultra / MOVA V50 Ultra:** `robot_clean` `60 ml` vs `80 ml` (niepotwierdzone).

## 5. Ochrona nauczonych robotów i symulacja błędu 2× (`tick_device`)

Zmiany w `estimation.py`, `tick.py`, `sensor_calculations.py` i `model_profiles.schema.json` (commit `884890d`):
- `learned_base_rates` zamraża bazę nauczonego robota (potwierdzonego, automatycznego, sekwencyjnego i modelu ustawień), także przy aktualizacji z 5.18.0.
- `roborock_s8_maxv_ultra` (`factor=1.4175`, 6 próbek) zachowuje identyczne ml/m², `wash_volume_ml=150`, próbki i zakres; ponowna aktualizacja nie przelicza drugi raz; stawka użytkownika zawsze ma pierwszeństwo.
- Symulacja `tick_device` dla stawki błędnej 2× (`test_catalog_learned_guard.py`, 14 zbiorników):
  - `mult=0.5`: zb. 1 = `+99.1%`, zb. 5 = `+99.2%`, zb. 10 = `+0.8%`, zb. 14 = `-0.2%`, mediana zb. 9–14 = **`1.1%`**, czynnik `0.497` (8 próbek).
  - `mult=2.0`: zb. 1 = `-47.7%`, zb. 5 = `-51.2%`, zb. 10 = `-0.7%`, zb. 14 = `+0.0%`, mediana zb. 9–14 = **`3.7%`**, czynnik `2.011` (8 próbek).

## 6. Czego nie udało się potwierdzić / wpisać (braki)

- `agdmaniak.pl` zwraca HTTP 403 dla zapytań automatycznych, a `dv.tasshack.com/supported_devices/` renderuje listę po stronie klienta (JS) — nowe wartości `dreame.vacuum.r2416/r2449/r2394/r9419a`, `mova.vacuum.r2491/r2587/r5979a` oraz pomiary `ml/mycie` z `agdmaniak.pl` zostają poza `model_profiles.json` jako niepotwierdzone bezpośrednio.
- Brak bezpośrednich stron HTTP 200 z pojemnościami dla nowych profili Narwal, Ecovacs (`X9`, `T80S`, `T30 Pro Plus`, `T30S Pro Omni`), Roborock `Q8 Max`, iRobot (`Combo 2 Essential`, `Plus 505`, `Max 705`), Eureka (`J12`, `J15`, `J20`, `E20`), SwitchBot (`S10`, `S20`) oraz starszych profili Cecotec/IKOHS/Proscenic/Viomi/Commodore.
- Zero niezależnych pomiarów `ml/m²` (bez wliczonego mycia w stacji) i `ml/min` dla nowych marek; dokładność dla nich zapewnia automatyczna nauka z `tick_device` (Pakiet G / H4).
