# Wspólna baza danych o zużyciu wody (VWM 5.20.0, L1–L8) — pakiet do decyzji Macieja

**Status:** wdrożone wyłącznie lokalnie na gałęzi `antigravity/vwm-5.20.0`. Zero publikacji, Worker **nie jest wdrożony**, zewnętrzne repo `vacuum-consumption-data` i strona `macsiem.dev` **nie były modyfikowane**.

## 1. Wynik sprawdzenia `iot_class` (dokumentacja Home Assistant)
- Oficjalna definicja `iot_class` w `manifest.json` (`developers.home-assistant.io`) klasyfikuje sposób komunikacji integracji z urządzeniem/usługą (lokalnie vs chmura, polling vs push).
- Opcjonalna telemetria opt-in (jak wbudowana analityka Home Assistanta) jest osobnym ustawieniem zgody użytkownika i **nie zmienia** `iot_class` z `local_polling` (integracja nadal odpytuje stany lokalnie w HA i działa offline).

## 2. Koszt Cloudflare Workers + D1 (zmierzone pod limity Free z dokumentacji `developers.cloudflare.com`)
| Zasób | Plan Free (Cloudflare) | Plan Paid (\$5 / mies.) | Zmierzone / szacunek (historyczny pomiar M5; obecnie 6 tabel i 2 indeksy wygaśnięcia, bez liczenia w Workerze) |
|---|---|---|---|
| CPU na żądanie / cron | **10 ms** | 30 s | Maks. `POST` (47 281 B): **`1,98 ms`** (`js: 1,52 ms`); historycznie 1 strona `limit=100` z 7 000 robotów: **`6,20 ms`** (`js: 5,97 ms`) |
| Żądania Workers | 100 000 / dzień | 10 mln / mies. | ~714 `POST`/dzień + ~351 stron eksportu dla 7 000 rekordów; inne żądania zwiększają zużycie |
| D1: odczytane wiersze | 5 000 000 / dzień | 25 mld / mies. | co najmniej 7 000 zwróconych wierszy; faktyczne odczyty zależą od planu zapytań i reszty ruchu |
| D1: zapisane wiersze (z indeksami) | 100 000 / dzień | 50 mln / mies. | indeksy i operacje zastąpienia oraz usuwania zwiększają liczbę zapisów; rzeczywistą liczbę należy zmierzyć na finalnym schemacie |
| D1: rozmiar bazy | 500 MB / DB (5 GB łącznie) | 10 GB / DB (5 GB w cenie) | Zmierzone dla 7 000 robotów (~5,7 KB/wiersz): **`43,6 MB`** (**8,7%** limitu Free) |
| D1: zapytania na wywołanie | 1 000 / wywołanie | 10 000+ / wywołanie | `POST`: **3**, `/v1/export/page`: **2** |
| **Koszt miesięczny** | **\$0 / mies.** | **\$5 / mies.** | Szacunek warunkowy; rzeczywiste limity i użycie należy sprawdzić przed uruchomieniem |

Pomiary CPU i rozmiarów powyżej pochodzą z wcześniejszej lokalnej symulacji, nie z wdrożonego Workera; wymagają ponownej weryfikacji na finalnym kodzie. Szacunki zależą od rozmiaru pakietu, liczby indeksów, usunięć i pozostałego użycia konta. Limit pakietu to 49 152 B; Action obecnie pobiera strony po 20 rekordów, więc przy 7 000 rekordów to co najmniej 351 stron (również końcowa pusta strona). Maksymalna wielkość danych użytkowych 7 000 × 49 152 B to około 328 MiB przed narzutem bazy; nie należy zakładać średniej 5,7 KB bez pomiaru. Limity są współdzielone i ich wyczerpanie przerywa operacje. [Limity Workers](https://developers.cloudflare.com/workers/platform/limits/), [cennik D1](https://developers.cloudflare.com/d1/platform/pricing/), [GitHub Actions](https://docs.github.com/en/actions/concepts/billing-and-usage): standardowe runner-y w repo publicznym są bezpłatne. Sekrety wyłącznie pod nazwami `EXPORT_TOKEN` i `VWM_AGGREGATE_EXPORT_TOKEN`, bez wartości w dokumentach lub logach.

Partie eksportu są rozłączne według tygodnia pierwszego odbioru pseudonimu, po zamknięciu tygodnia. Action rezerwuje zakres w checkpoint przed publiczną gałęzią; niepowodzenie PR nie cofa rezerwacji. Po wygaśnięciu danych bezterminowo pozostaje skrót SHA-256 pseudonimu i pierwszy tydzień; po usunięciu wpis tygodnia znika, a bezterminowo zostaje skrót blokujący ponowienie, bez pakietu i sekretu. Nie gwarantuje to jednego głosu na fizycznego robota po zmianie pseudonimu.

## 3. Wyniki symulacji całości (historyczne; bieżący wynik w katalogu dowodów) (`tests/test_community_pipeline.py`)

### 3a. 30 instalacji jednego modelu (`dreame_x50_ultra`, `tank`)
Prawdziwa średnia `11,2 ml/m²` vs `class_prior = 7,0 ml/m²`, rozrzut `8%`:
- Agregat: `11,38 ml/m² (±35%)`, `capacity_basis: nominal_capacity`, `install_count: 30`, `level: robot_dock`, historyczny wynik symulacji, nie dowód braku eksportu rekordów.
- Błąd pierwszego zbiornika na 20 nowych robotach testowych:
  - **Przed** (`class_prior`): mediana **`37,9%`** (P90: **`47,0%`**)
  - **Po** (zatwierdzony agregat): mediana **`5,5%`** (P90: **`17,7%`**)

### 3b. 40 syntetycznych robotów z mieszanymi ustawieniami i regresją IRLS/Huber (L2)
`seed=20270101`, 160 zbiorników mieszanych (2–3 kombinacje/zbiornik), zaokrąglenia jak w prawdziwym pakiecie (`10 m²`, `100 ml`), mieszane źródła (`real_sensor` waga `3,0`, `nominal_capacity` `1,0`, `unconfirmed_repeatability` `0,5`) oraz 2 zbiorniki odstające (×1,8):
- `status: ok`, `identifiability: good`, `condition_number: 7,12`, `median_residual_percent: 3,46%`, `uncertainty_percent: 20%`.

| Parametr | Prawda | Oszacowanie | Błąd względny |
|---|---:|---:|---:|
| `ml_per_m2:standard:low` | `5,00` | `4,865` | **`2,70%`** |
| `ml_per_m2:standard:medium` | `7,50` | `7,232` | **`3,57%`** |
| `ml_per_m2:standard:high` | `10,20` | `10,442` | **`2,37%`** |
| `ml_per_m2:deep:high` | `14,00` | `14,175` | **`1,25%`** |
| `ml_per_wash` | `120,00` | `119,685` | **`0,26%`** |

- Przypadek źle uwarunkowany (kolinearny — stały stosunek powierzchni do liczby myć): `identifiability: weak`, `uncertainty_percent: 75%` (brak zmyślonej precyzji).
- Rzadka kombinacja (`deep_plus:extreme` na 3 robotach < 5): odfiltrowana w `aggregator.py` (rzadki rekord dociera jednak do pamięci GitHub Action).

## 4. Tabela czynników wpływających na zużycie wody (L1–L8)

| Czynnik wpływający na wodę | Pole w pakiecie | Czy integracja HA go podaje | Czego nie da się zebrać |
|---|---|---|---|
| Powierzchnia mopowania | `buckets[].total_area_m2_rounded`, `tank_compositions[].components[].area_m2_rounded`, `cumulative.total_area_m2_rounded` | Tak (Roborock, Dreame, Ecovacs, Xiaomi Home/MIoT, Valetudo, Tapo, TPLink, Roomba) | Rzeczywisty udział dywanów/przeszkód wewnątrz zgłoszonych `m²` |
| Czas mopowania i liczba sprzątań | `total_duration_min_rounded`, `cleaning_run_count`, `components[].duration_min_rounded`, `components[].session_count` | Tak (większość adapterów; wyjątki jak Matter bez licznika czasu) | Dokładny podział czasu na przejazd „na sucho” vs aktywne dozowanie |
| Trasa / liczba przejazdów | `settings.route`, `settings.passes` | Częściowo (Roborock `cleaning_route`/`cleaning_cycles`, Dreame `cleaning_route`/`custom_mopping_route`, Ecovacs `clean_count`) | Rzeczywiste nakładanie ścieżek w wąskich pokojach |
| Poziom wody / wilgotność mopa | `settings.water_level` | Tak (większość adapterów; TPLink/Roomba Core bez bezpośredniej encji wody) | Rzeczywista wydajność pompy w ml/min dla konkretnego egzemplarza |
| Tryb sprzątania (równoczesny vs sekwencyjny) | `settings.cleaning_mode`, `run_mode` (`simultaneous`/`sequential`/`mixed`) | Częściowo (Roborock, Dreame, Ecovacs, Xiaomi MIoT, Matter) | Dokładny moment przejścia fazy, gdy integracja wysyła tylko zbiorczy status |
| Liczba myć (zakończone i nieudane) | `wash_count_completed`, `wash_count_failed` | Częściowo (stacje ze stanem `washing_mop`/`self_wash_base_status`) | Mycia wykonywane offline lub bez raportowania stanu przez chmurę |
| Objętość wody na mycie (założona vs zmierzona) | `assumed_wash_ml_per_wash`, `assumed_wash_water_ml_rounded`, `measured_water_ml_rounded` | Założenie lokalne; realny pomiar **tylko** przy fizycznym czujniku objętości | Prawdziwa objętość pojedynczego mycia na stacjach bez czujnika objętości |
| Tryb, częstotliwość, progi (m²/min) i temperatura mycia | `settings.wash_mode`, `wash_frequency`, `wash_area_threshold_m2`, `wash_time_threshold_min`, `wash_temperature` | Głównie Dreame (HACS) i część modeli Ecovacs/Roborock | Dokładny profil termiczny i płukania ukryty w firmware stacji |
| Inne pobory stacji (napełnianie robota, czyszczenie stacji) | `other_dock_water_ml_rounded` | Tylko jeśli integracja rozróżnia zdarzenia transferu/płukania bazy | Małe niezgłoszone dolewy do zbiornika robota między zadaniami |
| Wariant i cechy stacji | `robot.dock_variant`, `robot.dock_features` (`plumbed`, `hot_wash`, `detergent_auto`) | Częściowo (katalog + encje `hot_washing`, `auto_add_detergent` itp.) | Ciśnienie sieci wodociągowej (dla stacji `plumbed`) |
| Siła ssania | `settings.suction_level` | Tak (atrybut `fan_speed` lub encja integracji) | Wpływ przepływu powietrza na parowanie wody z padów |
| Polityka dla dywanów | `settings.carpet_policy` | Częściowo (np. Dreame `carpet_avoidance`) | Udział powierzchni dywanów w całym mieszkaniu |
| Zakres zadania | `settings.task_scope` (`full`/`room`/`zone`/`spot`) | Inferowany ze statusu (`segment_cleaning`, `zone_cleaning`, `spot_cleaning`, `cleaning`) | Rzeczywisty rozkład i wielkość pokoi (celowo nie zbieramy map ani nazw) |
| Tryb adaptacyjny / AI | `settings.adaptive_mode` | Głównie Dreame (`cleangenius`, `smart_mop_washing`) | Wewnętrzne decyzje AI o ponownym myciu/mopowaniu |
| Detergent | `settings.detergent_mode` | Częściowo (Dreame `auto_add_detergent`, `*_with_detergent`) | Marka/stężenie płynu i wpływ na napięcie powierzchniowe |
| Model, system mopa, pojemność, źródło i podstawa pomiaru | `robot.model_id`, `family`, `mop_system`, `tracked_reservoir`, `capacity_ml`, `capacity_basis`, `capacity_source`, `measurement_source` | Tak (rejestr urządzeń HA + katalog + ustawienia użytkownika + czujnik) | Rzeczywista tolerancja wykonania zbiornika i martwa strefa pompy bez pomiaru |
| Wersja integracji i firmware | `robot.integration_id`, `integration_version`, `firmware_version`, `app_version` | Tak (`discovery._platform_version` z cache integracji lub wersji HA Core; `sw_version`) | Niestandardowe firmware/mody spoza formatu numerycznego |
| Woda docelowa zbiornika vs prognoza | `tank_water_target_ml_rounded` vs `predicted_water_ml_rounded` | Z cyklu lokalnego VWM (`target_ml` nigdy nie udaje prognozy) | Ręczne częściowe dolewki bez potwierdzenia pełnego zbiornika |
| Zbiorniki przed nauką, odrzucone i suma narastająca | `recent_tanks[]`, `cumulative`, `quality.rejection_reasons`, `quality.unmapped_setting_fields` | Z lokalnej historii VWM (poza estymacją stawek) | — |

**Czynniki fizyczne niemożliwe do zebrania (świadome ograniczenia modelu):**
- Rodzaj i porowatość podłogi (panele, gres, drewno olejowane, kamień).
- Rzeczywista temperatura i wilgotność powietrza w mieszkaniu (parowanie).
- Stopień zużycia i chłonność padów/wałów mopa oraz częstotliwość ich prania ręcznego.
- Rzeczywisty poziom zabrudzenia pomieszczeń i obecność zwierząt.
- Niezgłoszone ręczne dolewki/odlewki wody bez potwierdzenia pełnego zbiornika.

## 5. Bezpieczeństwo, schemat D1 i ochrona prywatności
- **Zero sieci bez zgody** (`test_community_sharing.py`): brak połączeń przed zgodą, przy starych kluczach `sharing_intro_choice`/`calibration_sharing` i po wycofaniu zgody.
- **Test wycieku PII:** żadna nazwa robota, pokój, encja, IP, MAC, data dzienna, godzina, kolejność zdarzeń, pojedyncze sprzątanie ani `delete_secret` nie trafia do pakietu.
- **Worker (`tools/community_intake/worker/src/index.js` + `schema.sql`, M5):** `invocation_logs = false`, `persist = false`, brak klucza GitHuba, brak `console.log` treści/nagłówków, limit **48 KB** (`49152` bajtów → `413` bez cichego ucinania), odrzucenie nieznanych pól (`400`), **6 tabel / 2 indeksy wygaśnięcia** (`submissions`, `deleted_ids`, `contributor_first_seen`, `legacy_contributors`, `export_checkpoint`, `export_revision`), brak agregacji w Workerze. `GET /v1/export/page` z nieprzezroczystym kursorem zwraca małe strony z jednorazowym skrótem `ephemeral_id = sha256(salt:contributor_id)[:32]` (niepowiązanym między eksportami), a `scheduled()` usuwa wygasłe rekordy porcjami (`LIMIT 500`). Całe liczenie odbywa się w pamięci GitHub Action (`aggregator.py --pages-stdin`).
- **Eksport i granica publikacji:** GitHub Action pobiera stronicowane pseudonimowe rekordy poszczególnych robotów, także rzadkie kombinacje i składy zbiorników, chwilowo do pamięci procesu. Nie zapisuje ich do repozytorium, logów ani artefaktów. Próg ≥ 5 dotyczy publikowanych statystyk, a nie danych opuszczających Cloudflare.
- **Agregator (`tools/community_intake/aggregator.py`):** próg **≥ 5 pseudonimów**, 1 pseudonim = 1 głos (ponowna zgoda tworzy nowy pseudonim), ważona mediana + ważony MAD (L4), znaczniki `unverified`/`preliminary`/`approved`, strażnik zatruwania (`poisoning_surge_suspected`, `poisoning_uniform_burst`), regresja IRLS/Huber `solve_mixed_tank_regression` (L2).
- **Katalog adapterów (L6):** `ALLOWED_INTEGRATIONS` / `INTEGRATIONS` obejmuje wszystkie 14 adapterów z `model_profiles.json` (w tym `narwal_integration`, `switchbot_cloud`) plus `eufy`, `eufy_clean`, `robovac_mqtt`, `mqtt`, `generic`, `other`.

## 6. Zrzuty ekranu pytania o zgodę (8 plików)

Poniższe zrzuty są nieaktualne; QA musi wykonać nowe na finalnym SHA.
Katalog: `/Volumes/Samsung_SSD/qa/release-20261216/vwm-5.20.0-ui/`
- `consent-pl-light-390.png`, `consent-pl-light-1280.png`
- `consent-pl-dark-390.png`, `consent-pl-dark-1280.png`
- `consent-en-light-390.png`, `consent-en-light-1280.png`
- `consent-en-dark-390.png`, `consent-en-dark-1280.png`

## 7. Wykaz plików wymaganych poza tym repo (do wdrożenia po zgodzie Macieja)
### Cloudflare Worker (`vwm-community-intake`)
- `tools/community_intake/worker/src/index.js`
- Nowa baza: `wrangler d1 execute vwm-community-intake --remote --file=tools/community_intake/worker/schema.sql`. Istniejąca baza ze schematem `ae0c6ba`: po backupie oraz zatrzymaniu zapisów i eksportu wykonać dokładnie raz `wrangler d1 execute vwm-community-intake --remote --file=tools/community_intake/worker/migrations/0002_closed_cohorts.sql`; nie wykonywać tej migracji na nowej bazie. Sprawdzić schemat i checkpoint przed wznowieniem.
- Migracja zachowuje stare rekordy, a ich jawne UUID przechowuje w `legacy_contributors` jako wykluczającą kotwicę także po wygaśnięciu wpisu; po poprawnym DELETE usuwa UUID i zachowuje bezterminowy skrót blokujący ponowienie. Stare znaczniki usunięcia zachowują pierwotny czas wygaśnięcia; nowe są skrótami bez terminu. Nowa zgoda tworzy nową tożsamość.
- Wstrzymana zmiana >15% nie przesuwa checkpointu. Po przyszłej zgodzie na dostęp operator w prywatnym terminalu, bez nagrywania i przekierowań, ustawia `EXPORT_URL` i `EXPORT_TOKEN` z referencji sekretów i uruchamia `python3 tools/community_intake/worker/review_held.py --approved data/community_approved_rates.json`. Strumień pozostaje w pamięci, wynik pokazuje zatwierdzoną wartość i kandydata każdej grupy oraz `review_digest`; nie zapisuje surowych danych ani nie rezerwuje zakresu. Po prywatnej ocenie uruchomić `workflow_dispatch` z otrzymanym `review_digest` i wszystkimi ocenionymi ID w `reviewed_groups` (oddzielone przecinkiem). Zmiana danych, wersji agregatora, zatwierdzeń lub samego kandydata unieważnia digest przed rezerwacją. Jeśli losowy pseudonim eksportu zmieni wynik obliczeń, ponowić prywatny przegląd; bez zgodności zakres nie jest rezerwowany. To dopuszcza kandydata do osobnej jawnej decyzji `approve_rates.py --group`, nie zmienia zatwierdzonej wartości automatycznie.
- Po skutecznej rezerwacji i błędzie przed push zakres przepada bez możliwości ponownego użycia; surowych danych i wyniku nie ma w artefaktach. Po skutecznym push można wznowić sam PR, podając istniejącą gałąź w `workflow_dispatch.recovery_branch`; nie przelicza ona danych.
- `tools/community_intake/worker/wrangler.toml` (uzupełnić `database_id` po `wrangler d1 create`)
- Sekret Workera: `EXPORT_TOKEN` (ustawiany przez `wrangler secret put EXPORT_TOKEN`)

### Publiczne repo danych (`MacSiem/vacuum-consumption-data`)
- `.github/workflows/daily-aggregate.yml` (na bazie `tools/community_intake/github-action-daily-aggregate.yml`)
- `tools/community_intake/aggregator.py`
- `tools/community_intake/worker/review_held.py` (wymagany również przez Action)
- `tools/community_intake/approve_rates.py`
- `data/community_aggregates.json` (generowany automatycznie przez Action — wyłącznie agregaty ≥ 5 pseudonimów)
- `data/community_approved_rates.json` (generowany przez maintainera via `approve_rates.py`)
- Sekret GitHub Actions: `VWM_AGGREGATE_EXPORT_TOKEN` (taki sam jak `EXPORT_TOKEN` w Workerze)

## 8. Kolejność uruchomienia i pozostałe zgody
1. Po przyjęciu finalnego kandydata i raportu przez ownera i koordynatora: uruchomienie wyłącznie w darmowym planie, w tym utworzenie bazy **Cloudflare D1** (`wrangler d1 create vwm-community-intake` + wykonanie `schema.sql`) i wdrożenie Workera (`wrangler deploy` — **celowo nie uruchamiane**).
2. Utworzenie endpointu eksportu pseudonimowych rekordów dla `github-action-daily-aggregate.yml` (i sekretu `VWM_AGGREGATE_EXPORT_TOKEN` w GitHub Secrets repo danych — poza Workerem).
3. Dodanie `github-action-daily-aggregate.yml`, `aggregator.py` i `approve_rates.py` do `MacSiem/vacuum-consumption-data`.
4. Publikacja `docs/privacy-macsiem-dev-draft.md` na `macsiem.dev/privacy/vacuum-water-monitor/`.
5. Push, PR, tag i wydanie 5.20.0.
