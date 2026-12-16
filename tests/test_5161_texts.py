"""5.16.1 (#26): Repair and notification texts in words, local time, Italian.

Scenario matrix C5 and E3-E6 (versions/5.16.1/qa/SCENARIUSZE.md).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import re
import string
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "ha_vacuum_water_monitor"
TRANSLATIONS = PKG / "translations"
LANGUAGES = ("en", "pl", "it")

_spec = importlib.util.spec_from_file_location("vwm_repair_text", PKG / "repair_text.py")
repair_text = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(repair_text)

# 2026-12-16 13:15:03.810 UTC, the moment in the #26 report.
REPORTED = 1797426903810
# 2026-07-01 12:00:00 UTC, summer time in Europe.
SUMMER = 1782907200000
RAW = re.compile(r"\b(unknown|None|null|nan|undefined)\b|\d{4}-\d{2}-\d{2}T|\+00:00|\.\d{6}")


def _flatten(node, path=()):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _flatten(value, path + (key,))
    else:
        yield path, node


def _placeholders(text):
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


class TranslationParityTests(unittest.TestCase):
    def test_every_language_has_the_same_keys_and_placeholders(self):
        data = {lang: dict(_flatten(json.loads((TRANSLATIONS / f"{lang}.json").read_text(encoding="utf-8"))))
                for lang in LANGUAGES}
        self.assertEqual(sorted(p.name for p in TRANSLATIONS.glob("*.json")), [f"{lang}.json" for lang in sorted(LANGUAGES)])
        for lang in ("pl", "it"):
            self.assertEqual(set(data[lang]), set(data["en"]), lang)
            for path, text in data["en"].items():
                self.assertEqual(_placeholders(data[lang][path]), _placeholders(text), f"{lang} {'/'.join(path)}")
                self.assertTrue(data[lang][path].strip(), f"{lang} {'/'.join(path)}")

    def test_italian_is_translated_not_copied(self):
        en = dict(_flatten(json.loads((TRANSLATIONS / "en.json").read_text(encoding="utf-8"))))
        it = dict(_flatten(json.loads((TRANSLATIONS / "it.json").read_text(encoding="utf-8"))))
        copied = [path for path, text in en.items() if it[path] == text and text != "Vacuum Water Monitor"]
        self.assertEqual(copied, [])

    def test_paused_repair_ends_with_one_recorded_sentence(self):
        for lang in LANGUAGES:
            issues = json.loads((TRANSLATIONS / f"{lang}.json").read_text(encoding="utf-8"))["issues"]
            text = issues["accounting_paused"]["fix_flow"]["step"]["confirm"]["description"]
            self.assertTrue(text.endswith(" {recorded}"), lang)
            self.assertNotIn("{source}", text)
            self.assertNotIn("{occurred_at}", text)
            self.assertIn("{reason}", text)


class RepairTextTests(unittest.TestCase):
    def test_reported_case_reads_as_local_time_without_microseconds(self):
        for lang, expected in (("en", "Recorded on 16 Dec 2026, 14:15."),
                               ("pl", "Zapisano 16 gru 2026, 14:15."),
                               ("it", "Registrato il 16 dic 2026, 14:15."),
                               ("de", "Recorded on 16 Dec 2026, 14:15.")):
            with self.subTest(lang=lang):
                # The #26 interruption source was "unknown": that part is left out.
                self.assertEqual(repair_text.recorded_sentence(REPORTED, "unknown", "Europe/Rome", lang), expected)

    def test_known_source_is_named(self):
        self.assertEqual(repair_text.recorded_sentence(REPORTED, "area", "Europe/Warsaw", "en"),
                         "Recorded on 16 Dec 2026, 14:15 (signal: cleaned-area counter).")
        self.assertEqual(repair_text.recorded_sentence(REPORTED, "area", "Europe/Warsaw", "it"),
                         "Registrato il 16 dic 2026, 14:15 (segnale: contatore della superficie pulita).")
        self.assertEqual(repair_text.recorded_sentence(None, "active_time", "Europe/Warsaw", "pl"), "Sygnał: czas sprzątania.")

    def test_daylight_saving_time_and_other_zones(self):
        self.assertEqual(repair_text.local_time(SUMMER, "Europe/Rome", "en"), "1 Jul 2026, 14:00")
        self.assertEqual(repair_text.local_time(REPORTED, "Europe/Rome", "en"), "16 Dec 2026, 14:15")
        self.assertEqual(repair_text.local_time(REPORTED, "America/New_York", "en"), "16 Dec 2026, 08:15")
        # An unknown zone falls back to UTC instead of failing.
        self.assertEqual(repair_text.local_time(REPORTED, "Mars/Olympus", "en"), "16 Dec 2026, 13:15")
        self.assertEqual(repair_text.local_time(REPORTED, None, "en"), "16 Dec 2026, 13:15")

    def test_nothing_raw_in_any_language(self):
        reasons = ",".join(code for group in repair_text.REASON_GROUPS for code in group[0]) + ",new_code"
        for lang in ("en", "pl", "it", "de", None, ""):
            for stamp in (None, 0, "x", REPORTED, float("nan")):
                for source in (None, "unknown", "", "area", "real_sensor", "garbage"):
                    text = " ".join((repair_text.worded_reasons(reasons, lang),
                                     repair_text.recorded_sentence(stamp, source, "Europe/Rome", lang),
                                     repair_text.source_name(source, lang),
                                     repair_text.local_time(stamp, "Europe/Rome", lang)))
                    self.assertIsNone(RAW.search(text), (lang, stamp, source, text))
                    self.assertNotIn("_", text)
        self.assertEqual(repair_text.recorded_sentence(None, None, "Europe/Rome", "en"), "")
        self.assertEqual(repair_text.recorded_sentence(None, "unknown", "Europe/Rome", "it"), "")

    def test_reason_words_per_language(self):
        self.assertEqual(repair_text.worded_reasons("area_reset,gap_not_bridged", "it"),
                         "il contatore della superficie pulita è saltato o è ripartito da zero durante la pulizia; "
                         "i segnali del robot non sono stati disponibili troppo a lungo durante la pulizia")
        self.assertEqual(repair_text.worded_reasons("sequential_phase_unobserved", "de"),
                         "in a vacuum-then-mop mode the robot does not report which phase is running")
        self.assertEqual(repair_text.worded_reasons(None, "it"), "una parte del consumo d'acqua non è stata conteggiata")

    def test_card_and_repair_share_the_reason_words(self):
        card = (ROOT / "ha-vacuum-water-monitor.js").read_text(encoding="utf-8")
        for codes, en, pl, _it in repair_text.REASON_GROUPS:
            self.assertIn(json.dumps(en, ensure_ascii=False)[1:-1].replace('\\"', '"'), card)
            self.assertIn(pl, card)


class NotificationTextTests(unittest.TestCase):
    def _texts(self):
        tree = ast.parse((PKG / "notifications.py").read_text(encoding="utf-8"))
        node = next(n for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "TEXT")
        return ast.literal_eval(node.value)

    def test_italian_notifications_match_english_events_and_placeholders(self):
        text = self._texts()
        self.assertEqual(set(text), {"en", "pl", "it"})
        for lang in ("pl", "it"):
            self.assertEqual(set(text[lang]), set(text["en"]))
            for event, (title, message) in text["en"].items():
                self.assertEqual(_placeholders(text[lang][event][0]), _placeholders(title))
                self.assertEqual(_placeholders(text[lang][event][1]), _placeholders(message))
                self.assertIsNone(RAW.search(text[lang][event][1]))

    def test_language_fallback(self):
        source = (PKG / "notifications.py").read_text(encoding="utf-8")
        self.assertIn('next((lang for lang in ("pl", "it") if code.startswith(lang)), "en")', source)


if __name__ == "__main__":
    unittest.main()
