"""Threshold comparator/value/unit parser. Thresholds are parsed, not
vocabularised; forms.yaml only flags which forms `expects_threshold`."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

_COMPARATOR_WORDS = {
    "≥": ">=", ">=": ">=", "at least": ">=", "no less than": ">=", "or more": ">=", "or better": ">=",
    "≤": "<=", "<=": "<=", "at most": "<=", "no more than": "<=", "or less": "<=", "or worse": "<=",
    ">": ">", "greater than": ">", "more than": ">", "above": ">",
    "<": "<", "less than": "<", "fewer than": "<", "below": "<",
    "=": "=", "exactly": "=",
}
_COMPARATOR_ALT = "|".join(sorted((re.escape(k) for k in _COMPARATOR_WORDS), key=len, reverse=True))

_EXPLICIT_RE = re.compile(
    rf"(?P<cmp>{_COMPARATOR_ALT})\s*(?P<val>\d+(?:\.\d+)?)\s*(?P<unit>%|percent|points?|mmhg|mg/dl|mmol/l)?",
    re.IGNORECASE,
)
# "PASI75", "ACR20": an all-caps instrument acronym followed by a 2-3 digit
# number is a ">=N%" response criterion. All-caps only, so "Week 12" does not fire.
_ACRONYM_THRESHOLD_RE = re.compile(r"\b[A-Z]{2,6}\s?-?(\d{2,3})\b")


@dataclass(frozen=True)
class ThresholdResult:
    comparator: Optional[str]
    value: Optional[float]
    unit: Optional[str]


def parse_threshold(text: Optional[str]) -> ThresholdResult:
    if not text:
        return ThresholdResult(None, None, None)

    m = _EXPLICIT_RE.search(text)
    if m:
        comparator = _COMPARATOR_WORDS[m.group("cmp").lower()]
        unit = m.group("unit")
        if unit and unit.lower().startswith("percent"):
            unit = "%"
        return ThresholdResult(comparator, float(m.group("val")), unit)

    m = _ACRONYM_THRESHOLD_RE.search(text)
    if m:
        return ThresholdResult(">=", float(m.group(1)), "%")

    return ThresholdResult(None, None, None)


# ------------------------------------------------------------ compound criteria
# A responder definition is often more than one condition: "IGA score of 0 or 1
# and a reduction from baseline of >=2 points" is an absolute state AND a change.
# `parse_threshold` keeps returning the first condition, for the scalar columns;
# `parse_threshold_components` returns every condition, in text order.

ABSOLUTE = "absolute"
CHANGE = "change"
PERCENT_CHANGE = "percent_change"

_QUOTE = "[\"'“”‘’]?"
# "IGA score of "0" or "1"", "vIGA-AD 0/1", "sPGA 0 (clear) or 1 (almost clear)".
_SCORE_SET_RE = re.compile(
    rf"\b(?:score|grade|v?IGA(?:-AD)?|s?PGA|global assessment)\b[^.;\d]{{0,40}}?"
    rf"{_QUOTE}0{_QUOTE}(?:\s*\([^)]{{0,20}}\))?\s*(?:or|/|,|to|-|–)\s*{_QUOTE}(?P<hi>[1-4]){_QUOTE}(?!\s*\d)",
    re.IGNORECASE,
)
_CLEAR_RE = re.compile(r"\bclear (?:or|to) almost clear\b", re.IGNORECASE)
# Explicit comparators, with hyphenated units ("≥2-point") and grades.
_COMPONENT_RE = re.compile(
    rf"(?P<cmp>{_COMPARATOR_ALT})\s*(?P<val>\d+(?:\.\d+)?)\s*-?\s*"
    rf"(?P<unit>%|percent|points?|grades?|mmhg|mg/dl|mmol/l)?",
    re.IGNORECASE,
)
# "3 or More Points" puts the comparator after the number.
_TRAILING_CMP_RE = re.compile(
    r"\b(?P<val>\d+(?:\.\d+)?)\s*(?P<cmp>or more|or greater|or higher|or less|or fewer)\s*(?P<unit>%|percent|points?|grades?)?",
    re.IGNORECASE,
)
_TRAILING_CMP = {"or more": ">=", "or greater": ">=", "or higher": ">=", "or less": "<=", "or fewer": "<="}
# Acronym response criteria, without immunology and virology names ("IL-13", "COVID-19").
_NOT_RESPONSE_ACRONYMS = {"IL", "CD", "COVID", "SARS", "HLA", "HPV", "HIV", "MERS", "CYP", "TNF", "NCT", "ICD"}
_SENSE_RE = re.compile(
    r"\b(reduction|reduced|decrease|decreased|improvement|improved|increase|increased|worsening|worsened|change)\b",
    re.IGNORECASE,
)
_SENSE = {
    "reduction": "decrease", "reduced": "decrease", "decrease": "decrease", "decreased": "decrease",
    "improvement": "improvement", "improved": "improvement",
    "increase": "increase", "increased": "increase", "worsening": "worsening", "worsened": "worsening",
    "change": None,
}
_WINDOW = 45


@dataclass(frozen=True)
class ThresholdComponent:
    kind: str  # absolute | change | percent_change
    comparator: str
    value: float
    unit: Optional[str]
    sense: Optional[str]  # decrease | increase | improvement | worsening, as the text words it
    text: str  # the matched span

    def as_dict(self) -> dict:
        return {"kind": self.kind, "comparator": self.comparator, "value": self.value,
                "unit": self.unit, "sense": self.sense, "text": self.text}


def _unit(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    raw = raw.lower()
    if raw.startswith("percent") or raw == "%":
        return "%"
    if raw.startswith("point"):
        return "points"
    if raw.startswith("grade"):
        return "grades"
    return raw


def _sense(text: str, start: int, end: int, lookback: int) -> tuple[bool, Optional[str]]:
    """(is a change, its stated sense) from the words nearest the match. A
    points or grades threshold looks back to the start of the title, because
    titles put the change word well ahead of it ("Improvement (Reduction From
    Baseline) of Weekly Average of Daily Worst Itch Score ≥3 Points")."""
    before = text[max(0, start - lookback):start]
    after = text[end:end + _WINDOW]
    words = [(start - m.end(), m.group(1).lower()) for m in _SENSE_RE.finditer(before)]
    words += [(m.start(), m.group(1).lower()) for m in _SENSE_RE.finditer(after)]
    baseline = re.search(r"\bfrom baseline\b|\bbaseline\b[^.;]{0,15}$", before + " " + after, re.IGNORECASE)
    if not words:
        return bool(baseline), None
    words.sort()
    return True, _SENSE[words[0][1]]


def parse_threshold_components(text: Optional[str]) -> list[ThresholdComponent]:
    if not text:
        return []
    found: list[tuple[int, ThresholdComponent]] = []
    acronym_values: set[float] = set()

    for m in _ACRONYM_THRESHOLD_RE.finditer(text):
        acronym = re.match(r"[A-Z]+", m.group(0)).group(0)
        if acronym in _NOT_RESPONSE_ACRONYMS:
            continue
        value = float(m.group(1))
        acronym_values.add(value)
        found.append((m.start(), ThresholdComponent(PERCENT_CHANGE, ">=", value, "%", "improvement", m.group(0))))

    for m in _SCORE_SET_RE.finditer(text):
        found.append((m.start(), ThresholdComponent(ABSOLUTE, "<=", float(m.group("hi")), None, None, m.group(0))))
    if not any(c.kind == ABSOLUTE for _, c in found):
        for m in _CLEAR_RE.finditer(text):
            found.append((m.start(), ThresholdComponent(ABSOLUTE, "<=", 1.0, None, None, m.group(0))))

    explicit = [(m, _COMPARATOR_WORDS[m.group("cmp").lower()]) for m in _COMPONENT_RE.finditer(text)]
    explicit += [(m, _TRAILING_CMP[m.group("cmp").lower()]) for m in _TRAILING_CMP_RE.finditer(text)]
    for m, comparator in explicit:
        value, unit = float(m.group("val")), _unit(m.group("unit"))
        lookback = len(text) if unit in ("points", "grades") else _WINDOW
        is_change, sense = _sense(text, m.start(), m.end(), lookback)
        if unit == "%" and value in acronym_values:
            continue  # "EASI-75 (≥75% improvement)": the acronym already said it
        if unit == "%" and (is_change or sense):
            kind = PERCENT_CHANGE
        elif is_change:
            kind = CHANGE
        else:
            kind = ABSOLUTE
        found.append((m.start(), ThresholdComponent(kind, comparator, value, unit, sense, m.group(0).strip())))

    found.sort(key=lambda item: item[0])
    seen, out = set(), []
    for _, c in found:
        key = (c.kind, c.comparator, c.value)
        if key not in seen:
            seen.add(key)
            out.append(c)
    return out
