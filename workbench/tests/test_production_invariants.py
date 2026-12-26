import unittest

from core.production import _gate


class ProductionInvariantTests(unittest.TestCase):
    def test_stage_four_rejects_boolean_and_non_finite_durations(self):
        invalid_values = [True, False, float("nan"), float("inf"), float("-inf"), 10 ** 10000, 0, -1]
        for value in invalid_values:
            with self.subTest(duration=value):
                result = _gate("04", {
                    "scenes": [{"dramatic_task": "advance plot", "duration_seconds": value}]
                }, {})
                self.assertEqual(result["status"], "FAIL")
                self.assertIn("scenes[0].duration_seconds", result["missing"])

    def test_stage_four_accepts_finite_positive_duration(self):
        for value in [0.001, 1, 3.5, 3600]:
            with self.subTest(duration=value):
                result = _gate("04", {
                    "scenes": [{"dramatic_task": "advance plot", "duration_seconds": value}]
                }, {})
                self.assertEqual(result["status"], "PASS")

    def test_stage_five_rejects_boolean_and_non_finite_durations(self):
        invalid_values = [True, False, float("nan"), float("inf"), float("-inf"), 0, -1]
        for value in invalid_values:
            with self.subTest(duration=value):
                result = _gate("05", {
                    "script": "scene script",
                    "duration_seconds": value,
                    "target_duration_seconds": 100,
                }, {})
                self.assertEqual(result["status"], "FAIL")
                self.assertIn("duration_seconds", result["missing"])

    def test_stage_five_rejects_invalid_target_duration(self):
        for value in [True, False, float("nan"), float("inf"), float("-inf"), 0, -1]:
            with self.subTest(target=value):
                result = _gate("05", {
                    "script": "scene script",
                    "duration_seconds": 100,
                    "target_duration_seconds": value,
                }, {})
                self.assertEqual(result["status"], "FAIL")
                self.assertIn("target_duration_seconds", result["missing"])

    def test_stage_seven_human_gate_cannot_be_satisfied_by_truthy_non_boolean(self):
        for value in [1, "true", "PASS", None, False]:
            with self.subTest(human_verified=value):
                result = _gate("07", {
                    "character_cards": ["character-1"],
                    "scene_grids": ["scene-1"],
                }, {"human_verified": value})
                self.assertEqual(result["status"], "FAIL")
                self.assertIn("human_verified identity check", result["missing"])

        accepted = _gate("07", {
            "character_cards": ["character-1"],
            "scene_grids": ["scene-1"],
        }, {"human_verified": True})
        self.assertEqual(accepted["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
