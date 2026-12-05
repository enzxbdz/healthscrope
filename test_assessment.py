import unittest

from healthscope import assessment as a
from healthscope.errors import HealthScopeError


def make_input(**overrides):
    """A healthy adult unless a field is overridden (raw strings, like the form)."""
    values = dict(
        full_name="Juan Dela Cruz",
        age="30",
        blood_pressure="118",
        height="1.70",
        weight="65",
        temperature="36.6",
    )
    values.update(overrides)
    return values


def assess_with(**overrides):
    return a.assess(a.validate_input(**make_input(**overrides)))


class ValidationTests(unittest.TestCase):
    def assertCode(self, code, **overrides):
        with self.assertRaises(HealthScopeError) as ctx:
            a.validate_input(**make_input(**overrides))
        self.assertEqual(ctx.exception.code, code)
        return ctx.exception

    def test_valid_input_is_parsed(self):
        data = a.validate_input(**make_input())
        self.assertEqual(data.full_name, "Juan Dela Cruz")
        self.assertEqual(data.age, 30)
        self.assertEqual(data.blood_pressure, 118)
        self.assertEqual(data.height, 1.70)
        self.assertEqual(data.weight, 65.0)
        self.assertEqual(data.temperature, 36.6)

    def test_name_whitespace_is_collapsed(self):
        self.assertEqual(a.normalize_name("  Ana   Maria  "), "Ana Maria")

    def test_name_allows_common_punctuation_and_accents(self):
        for name in ("Mary-Jane O'Neil", "Jos\u00e9 Pe\u00f1a Jr.", "Cruz, Juan"):
            self.assertEqual(a.normalize_name(name), name)

    def test_name_errors(self):
        for bad in ("", "   ", "=cmd|' /C calc'!A0", "-Juan", "John3", "x" * 101):
            with self.subTest(bad=bad):
                self.assertCode("E201", full_name=bad)

    def test_non_numeric_errors(self):
        for field in ("age", "blood_pressure", "height", "weight", "temperature"):
            for bad in ("", "abc", "nan", "inf", "1_0"):
                with self.subTest(field=field, bad=bad):
                    self.assertCode("E202", **{field: bad})

    def test_whole_number_fields_reject_decimals(self):
        self.assertCode("E202", age="30.5")
        self.assertCode("E202", blood_pressure="120.5")

    def test_range_errors(self):
        cases = [
            ("E203", dict(age="-1")),
            ("E203", dict(age="121")),
            ("E204", dict(weight="0")),
            ("E204", dict(weight="501")),
            ("E205", dict(height="0")),          # original code divided by zero here
            ("E205", dict(height="3.01")),
            ("E206", dict(temperature="29.9")),
            ("E206", dict(temperature="45.1")),
            ("E207", dict(blood_pressure="39")),
            ("E207", dict(blood_pressure="301")),
        ]
        for code, overrides in cases:
            with self.subTest(overrides=overrides):
                self.assertCode(code, **overrides)

    def test_range_boundaries_are_inclusive(self):
        for overrides in (
            dict(age="0"), dict(age="120"),
            dict(weight="0.5"), dict(weight="500"),
            dict(height="0.3"), dict(height="3"),
            dict(temperature="30"), dict(temperature="45"),
            dict(blood_pressure="40"), dict(blood_pressure="300"),
        ):
            with self.subTest(overrides=overrides):
                a.validate_input(**make_input(**overrides))

    def test_height_in_centimeters_gets_a_hint(self):
        error = self.assertCode("E205", height="170")
        self.assertIn("centimeters", error.message)


class AssessmentTests(unittest.TestCase):
    def test_healthy_adult(self):
        result = assess_with()
        self.assertEqual(result.status, a.HEALTHY)
        self.assertEqual(result.bmi, 22.5)
        self.assertEqual(result.recommendations, [])

    def test_bmi_boundaries(self):
        # height 2.0 m -> BMI = weight / 4
        self.assertEqual(assess_with(height="2", weight="74").status, a.HEALTHY)       # 18.5
        self.assertEqual(assess_with(height="2", weight="73.6").status, a.AT_RISK)     # 18.4
        self.assertEqual(assess_with(height="2", weight="119.6").status, a.HEALTHY)    # 29.9
        self.assertEqual(assess_with(height="2", weight="120").status, a.AT_RISK)      # 30.0

    def test_blood_pressure_boundaries(self):
        self.assertEqual(assess_with(blood_pressure="140").status, a.HEALTHY)
        self.assertEqual(assess_with(blood_pressure="141").status, a.CRITICAL)
        self.assertEqual(assess_with(blood_pressure="90").status, a.HEALTHY)
        self.assertEqual(assess_with(blood_pressure="89").status, a.AT_RISK)

    def test_temperature_boundaries(self):
        self.assertEqual(assess_with(temperature="37.4").status, a.HEALTHY)
        self.assertEqual(assess_with(temperature="37.5").status, a.CRITICAL)

    def test_status_never_downgrades(self):
        # obese (At Risk) + low BP (At Risk) stays At Risk with both messages
        result = assess_with(weight="100", blood_pressure="85")
        self.assertEqual(result.status, a.AT_RISK)
        self.assertEqual(len(result.recommendations), 2)
        # obese (At Risk) + fever (Critical) ends Critical, whatever the order
        self.assertEqual(assess_with(weight="100", temperature="38").status, a.CRITICAL)
        # high BP (Critical) + low-risk BMI stays Critical
        self.assertEqual(assess_with(weight="50", blood_pressure="150").status, a.CRITICAL)

    def test_minors_are_not_classified_on_adult_bmi_or_bp(self):
        result = assess_with(age="10", height="1.40", weight="25", blood_pressure="85")
        self.assertEqual(result.status, a.HEALTHY)
        self.assertEqual(result.notes, [a.UNDER_18_NOTE])

    def test_adult_rules_start_at_18(self):
        self.assertEqual(assess_with(age="17", weight="100", blood_pressure="85").status, a.HEALTHY)
        self.assertEqual(assess_with(age="18", weight="100", blood_pressure="85").status, a.AT_RISK)

    def test_fever_applies_to_minors(self):
        self.assertEqual(assess_with(age="5", temperature="38.5").status, a.CRITICAL)


class ReportTests(unittest.TestCase):
    def test_healthy_report_has_tips_and_disclaimer(self):
        text = a.format_report(assess_with())
        self.assertIn("Health Status: Healthy", text)
        self.assertIn("BMI: 22.5", text)
        self.assertIn(a.HEALTHY_TIPS[0], text)
        self.assertIn(a.DISCLAIMER, text)

    def test_unhealthy_report_lists_recommendations(self):
        result = assess_with(temperature="39")
        text = a.format_report(result)
        self.assertIn("Health Status: Critical", text)
        self.assertIn("Fever detected!", text)
        self.assertNotIn("Congratulations", text)


if __name__ == "__main__":
    unittest.main()
