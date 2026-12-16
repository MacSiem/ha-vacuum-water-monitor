"""Repair wording without Home Assistant imports (5.16.1): reasons, the signal
and the recorded time in words, in English, Polish and Italian. Any other Home
Assistant language (for example German) reads English."""

from __future__ import annotations

from typing import Any


# Interruption reason codes in words, grouped like the card's unknown-balance
# note (audit J2/J4 T1): the Repair never shows bare codes. (codes, en, pl, it)
REASON_GROUPS: tuple[tuple[tuple[str, ...], str, str, str], ...] = (
    (("sequential_phase_unobserved",),
     "in a vacuum-then-mop mode the robot does not report which phase is running",
     "w trybie „najpierw odkurzanie, potem mop” robot nie zgłasza, która faza trwa",
     "nella modalità «prima aspira, poi lava» il robot non indica quale fase è in corso"),
    (("observed_setting_unavailable",), "a cleaning setting had no reading during cleaning",
     "ustawienie sprzątania nie miało odczytu podczas sprzątania",
     "un'impostazione di pulizia non aveva alcun valore durante la pulizia"),
    (("accounting_context_changed",), "a cleaning setting or signal changed mid-run in a way that could not be counted",
     "w trakcie sprzątania zmieniło się ustawienie lub sygnał i tej części nie dało się policzyć",
     "durante la pulizia è cambiata un'impostazione o un segnale e quella parte non è stata conteggiata"),
    (("area_reset", "area_anomaly"), "the cleaned-area counter jumped or restarted during cleaning",
     "licznik sprzątanej powierzchni skoczył lub zaczął od zera podczas sprzątania",
     "il contatore della superficie pulita è saltato o è ripartito da zero durante la pulizia"),
    (("initial_area_exposure_unobserved",), "the start of cleaning was not observed",
     "nie zaobserwowano początku sprzątania",
     "l'inizio della pulizia non è stato osservato"),
    (("dock_activity_volume_unmeasured",), "the dock used water that cannot be measured",
     "stacja zużyła wodę, której nie da się zmierzyć",
     "la base ha usato acqua che non si può misurare"),
    (("gap_not_bridged", "area_gap", "area_unavailable", "active_time_gap", "vacuum_unavailable", "status_unavailable",
      "duration_unavailable", "distance_reset_or_anomaly", "wet_exposure_unavailable",
      "physical_area_unit_or_exposure_unavailable"),
     "the robot's signals were unavailable for too long during cleaning",
     "sygnały robota były zbyt długo niedostępne podczas sprzątania",
     "i segnali del robot non sono stati disponibili troppo a lungo durante la pulizia"),
)
_REASON_UNKNOWN = ("part of the water use could not be counted", "części zużycia wody nie dało się policzyć",
                   "una parte del consumo d'acqua non è stata conteggiata")

# The signal that first broke the count, in words. Anything else (including
# "unknown") is left out of the Repair instead of shown raw.
SOURCE_NAMES: dict[str, tuple[str, str, str]] = {
    "area": ("cleaned-area counter", "licznik sprzątanej powierzchni", "contatore della superficie pulita"),
    "active_time": ("cleaning time", "czas sprzątania", "tempo di pulizia"),
    "wash": ("mop washing at the dock", "pranie mopa w stacji", "lavaggio del mop nella base"),
    "mopped_distance": ("mopped distance", "dystans mopowania", "distanza lavata"),
    "real_sensor": ("water level sensor", "czujnik poziomu wody", "sensore del livello dell'acqua"),
    "low_water": ("low-water signal", "sygnał niskiego poziomu wody", "segnale di acqua scarsa"),
    "dock_activity": ("dock activity", "czynność stacji", "attività della base"),
    "whole_cycle": ("whole-run measurement", "pomiar całego sprzątania", "misura dell'intera pulizia"),
}
_MONTHS = (
    ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
    ("sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"),
    ("gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic"),
)
_RECORDED = (
    ("Recorded on {when} (signal: {source}).", "Recorded on {when}.", "Signal: {source}."),
    ("Zapisano {when} (sygnał: {source}).", "Zapisano {when}.", "Sygnał: {source}."),
    ("Registrato il {when} (segnale: {source}).", "Registrato il {when}.", "Segnale: {source}."),
)


def language_index(language: str | None) -> int:
    """0 English (also the fallback, for example German), 1 Polish, 2 Italian."""
    code = str(language or "").lower()
    return 1 if code.startswith("pl") else 2 if code.startswith("it") else 0


def worded_reasons(detail: Any, language: str | None) -> str:
    """Recorded reason codes as one readable sentence part, in English, Polish or Italian."""
    index = language_index(language)
    phrases: list[str] = []
    for code in (part.strip() for part in str(detail or "").split(",")):
        group = next((g for g in REASON_GROUPS if code in g[0]), None)
        phrase = group[index + 1] if group else _REASON_UNKNOWN[index]
        if phrase not in phrases:
            phrases.append(phrase)
    return "; ".join(phrases) or _REASON_UNKNOWN[index]


def source_name(source: Any, language: str | None) -> str:
    """The signal in words, or "" when it is unknown (never a raw code)."""
    names = SOURCE_NAMES.get(str(source or ""))
    return names[language_index(language)] if names else ""


def local_time(stamp_ms: Any, time_zone: str | None, language: str | None) -> str:
    """A Unix-ms stamp as Home Assistant local time, "16 Dec 2026, 14:15"; "" when missing."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo

    try:
        value = float(stamp_ms)
        if not value > 0:
            return ""
        moment = datetime.fromtimestamp(value / 1000, timezone.utc)
    except (ValueError, TypeError, OverflowError, OSError):
        return ""
    try:
        moment = moment.astimezone(ZoneInfo(str(time_zone))) if time_zone else moment
    except (KeyError, ValueError):  # ZoneInfoNotFoundError is a KeyError
        pass
    month = _MONTHS[language_index(language)][moment.month - 1]
    return f"{moment.day} {month} {moment.year}, {moment.hour:02d}:{moment.minute:02d}"


def recorded_sentence(stamp_ms: Any, source: Any, time_zone: str | None, language: str | None) -> str:
    """One closing sentence for the Repair; parts that are unknown are left out."""
    when, name = local_time(stamp_ms, time_zone, language), source_name(source, language)
    both, time_only, source_only = _RECORDED[language_index(language)]
    if when and name:
        return both.format(when=when, source=name)
    if when:
        return time_only.format(when=when)
    return source_only.format(source=name) if name else ""
