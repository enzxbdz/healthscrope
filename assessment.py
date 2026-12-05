"""Health-assessment logic: input validation, BMI and status rules.

Nothing in this module touches the GUI or the file system, so it can be
tested on its own.

IMPORTANT: the classification thresholds below were carried over from the
original HealthScope prototype. They have NOT been reviewed by a clinician,
and the app must not be presented as medical advice.
"""
from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, field
from typing import List

from .errors import HealthScopeError

# --- Status labels (these exact strings are stored in the CSV) ---------------
HEALTHY = "Healthy"
AT_RISK = "At Risk"
CRITICAL = "Critical"
_RANK = {HEALTHY: 0, AT_RISK: 1, CRITICAL: 2}

# --- Classification thresholds (from the original prototype) -----------------
ADULT_MIN_AGE = 18            # BMI and blood-pressure rules are adult rules
BMI_UNDERWEIGHT_BELOW = 18.5  # BMI < 18.5  -> At Risk
BMI_OBESE_FROM = 30.0         # BMI >= 30   -> At Risk
BP_HIGH_ABOVE = 140           # systolic mmHg, strictly greater -> Critical
BP_LOW_BELOW = 90             # systolic mmHg, strictly less    -> At Risk
TEMP_FEVER_FROM = 37.5        # degrees C, greater or equal     -> Critical

# --- Accepted input ranges (inclusive) ---------------------------------------
AGE_MIN, AGE_MAX = 0, 120
WEIGHT_MIN, WEIGHT_MAX = 0.5, 500.0
HEIGHT_MIN, HEIGHT_MAX = 0.3, 3.0
TEMP_MIN, TEMP_MAX = 30.0, 45.0
BP_MIN, BP_MAX = 40, 300
NAME_MAX_LENGTH = 100

# Characters allowed in a name besides letters. A name must start with a
# letter, which also stops spreadsheet "formula injection" (=, +, -, @) when
# the CSV file is opened in Excel.
_NAME_PUNCTUATION = set(" -'\u2019.,")

HEALTHY_TIPS = (
    "Continue eating a balanced diet.",
    "Exercise regularly.",
    "Get enough sleep and manage stress effectively.",
    "Stay hydrated and avoid smoking or excessive alcohol consumption.",
)

UNDER_18_NOTE = (
    "Note: BMI and blood-pressure categories in this app are adult "
    "thresholds, so they are not used to classify anyone under 18. "
    "Please ask a healthcare professional to interpret these values."
)

DISCLAIMER = (
    "This app gives general information only and is not medical advice. "
    "Please consult a qualified healthcare professional."
)


@dataclass(frozen=True)
class HealthInput:
    """Validated measurements for one person."""

    full_name: str
    age: int
    blood_pressure: int  # systolic, mmHg
    height: float        # meters
    weight: float        # kilograms
    temperature: float   # degrees Celsius


@dataclass(frozen=True)
class Assessment:
    """Result of classifying a :class:`HealthInput`."""

    bmi: float
    status: str
    recommendations: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


# --- Validation --------------------------------------------------------------

def normalize_name(raw: str) -> str:
    """Return a cleaned full name or raise ``HealthScopeError`` (E201)."""
    name = unicodedata.normalize("NFC", " ".join((raw or "").split()))
    if not name:
        raise HealthScopeError("E201", "Please enter a full name.")
    if len(name) > NAME_MAX_LENGTH:
        raise HealthScopeError(
            "E201", f"Full name must be at most {NAME_MAX_LENGTH} characters."
        )
    if not name[0].isalpha() or not all(
        ch.isalpha() or ch in _NAME_PUNCTUATION for ch in name
    ):
        raise HealthScopeError(
            "E201",
            "Full name may only contain letters, spaces, hyphens, apostrophes, "
            "periods and commas, and must start with a letter.",
        )
    return name


def _parse_number(raw: str, label: str, integer: bool):
    text = (raw or "").strip()
    try:
        if "_" in text:  # Python accepts 1_000; a person typing it made a typo
            raise ValueError
        value = int(text) if integer else float(text)
        if not math.isfinite(value):  # rejects nan / inf
            raise ValueError
    except ValueError:
        kind = "a whole number" if integer else "a number"
        raise HealthScopeError("E202", f"{label} must be {kind}.") from None
    return value


def validate_input(
    full_name: str,
    age: str,
    blood_pressure: str,
    height: str,
    weight: str,
    temperature: str,
) -> HealthInput:
    """Parse and range-check the raw text typed into the form.

    Raises ``HealthScopeError`` with code E201-E207 on the first problem.
    """
    name = normalize_name(full_name)
    age_v = _parse_number(age, "Age", integer=True)
    bp_v = _parse_number(blood_pressure, "Blood pressure", integer=True)
    height_v = _parse_number(height, "Height", integer=False)
    weight_v = _parse_number(weight, "Weight", integer=False)
    temp_v = _parse_number(temperature, "Temperature", integer=False)

    if not AGE_MIN <= age_v <= AGE_MAX:
        raise HealthScopeError(
            "E203", f"Age must be between {AGE_MIN} and {AGE_MAX}."
        )
    if not WEIGHT_MIN <= weight_v <= WEIGHT_MAX:
        raise HealthScopeError(
            "E204",
            f"Weight must be between {WEIGHT_MIN:g} and {WEIGHT_MAX:g} kg.",
        )
    if not HEIGHT_MIN <= height_v <= HEIGHT_MAX:
        hint = ""
        if height_v > 30:
            hint = " If you entered centimeters, convert to meters (170 cm = 1.70)."
        raise HealthScopeError(
            "E205",
            f"Height must be between {HEIGHT_MIN:g} and {HEIGHT_MAX:g} meters "
            f"(for example 1.70).{hint}",
        )
    if not TEMP_MIN <= temp_v <= TEMP_MAX:
        raise HealthScopeError(
            "E206",
            f"Temperature must be between {TEMP_MIN:g}\u00b0C and {TEMP_MAX:g}\u00b0C.",
        )
    if not BP_MIN <= bp_v <= BP_MAX:
        raise HealthScopeError(
            "E207",
            f"Blood pressure (systolic) must be between {BP_MIN} and {BP_MAX} mmHg.",
        )

    return HealthInput(
        full_name=name,
        age=age_v,
        blood_pressure=bp_v,
        height=height_v,
        weight=weight_v,
        temperature=temp_v,
    )


# --- Classification ----------------------------------------------------------

def calculate_bmi(weight_kg: float, height_m: float) -> float:
    """BMI rounded to one decimal (the value that is shown and classified)."""
    return round(weight_kg / (height_m ** 2), 1)


def assess(data: HealthInput) -> Assessment:
    """Classify validated input as Healthy, At Risk or Critical.

    The final status is the most severe one triggered by any rule, so a later
    rule can never lower a status set by an earlier one.
    """
    bmi = calculate_bmi(data.weight, data.height)
    status = HEALTHY
    recommendations: List[str] = []
    notes: List[str] = []

    def flag(level: str, advice: str) -> None:
        nonlocal status
        if _RANK[level] > _RANK[status]:
            status = level
        recommendations.append(advice)

    if data.age >= ADULT_MIN_AGE:
        if bmi >= BMI_OBESE_FROM:
            flag(AT_RISK, "Your BMI is in the obese range. Consider dieting "
                          "and exercising to reduce it.")
        elif bmi < BMI_UNDERWEIGHT_BELOW:
            flag(AT_RISK, "Your BMI is in the underweight range. Consider "
                          "gaining weight with nutrient-rich foods.")

        if data.blood_pressure > BP_HIGH_ABOVE:
            flag(CRITICAL, "High blood pressure detected! See a doctor and "
                           "monitor your diet.")
        elif data.blood_pressure < BP_LOW_BELOW:
            flag(AT_RISK, "Low blood pressure detected! Stay hydrated and "
                          "consult a doctor.")
    else:
        notes.append(UNDER_18_NOTE)

    if data.temperature >= TEMP_FEVER_FROM:
        flag(CRITICAL, "Fever detected! Seek medical attention promptly.")

    return Assessment(
        bmi=bmi, status=status, recommendations=recommendations, notes=notes
    )


def format_report(result: Assessment) -> str:
    """Human-readable text for the result pop-up."""
    lines = [f"Health Status: {result.status}", f"BMI: {result.bmi:.1f}", ""]
    if result.status == HEALTHY:
        lines.append("Congratulations! You are healthy. Keep up the great work!")
        lines.append("Here are some tips to maintain your health:")
        lines.extend(f"- {tip}" for tip in HEALTHY_TIPS)
    else:
        lines.append(f"Your health status is: {result.status}.")
        lines.append("Here's how you can improve your health:")
        lines.extend(f"- {item}" for item in result.recommendations)
    if result.notes:
        lines.append("")
        lines.extend(result.notes)
    lines.append("")
    lines.append(DISCLAIMER)
    return "\n".join(lines)
