import tempfile
import unittest
from unittest import mock

from core import production, store


class ProductionFreshnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(store, "DATA_DIR", self.temp.name)
        self.patch.start()
        production.create_project("p1", "freshness test")

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def _reach_stage_09(self):
        production.submit_stage("p1", "01", {
            "genre": "x", "audience": "x", "tone": "x",
            "references": ["x"], "constraints": ["x"],
        })
        production.advance_stage("p1")
        production.submit_stage("p1", "02", {
            "characters": [{"name": "A", "appearance": "A", "acting_profile": "A"}],
        })
        production.advance_stage("p1")
        production.skip_stage("p1", "03", "optional")
        production.submit_stage("p1", "04", {
            "scenes": [{"dramatic_task": "x", "duration_seconds": 10}],
        })
        production.advance_stage("p1")
        production.submit_stage("p1", "05", {
            "script": "test", "duration_seconds": 100, "target_duration_seconds": 100,
        })
        production.advance_stage("p1")
        production.skip_stage("p1", "06", "optional")
        production.dispatch("production.workflow.submit", {
            "project_id": "p1", "stage_id": "07",
            "artifact": {"character_cards": ["a"], "scene_grids": ["b"]},
            "evidence": {"human_verified": True},
        }, _caller="webui")
        production.advance_stage("p1")
        production.submit_stage("p1", "08", {
            "performance_cards": ["a"], "voice_locks": ["b"],
        })
        production.advance_stage("p1")

    def test_agent_cannot_forge_human_verification(self):
        production.submit_stage("p1", "01", {
            "genre": "x", "audience": "x", "tone": "x",
            "references": ["x"], "constraints": ["x"],
        })
        production.advance_stage("p1")
        production.submit_stage("p1", "02", {
            "characters": [{"name": "A", "appearance": "A", "acting_profile": "A"}],
        })
        production.advance_stage("p1")
        production.skip_stage("p1", "03", "optional")
        production.submit_stage("p1", "04", {
            "scenes": [{"dramatic_task": "x", "duration_seconds": 10}],
        })
        production.advance_stage("p1")
        production.submit_stage("p1", "05", {
            "script": "test", "duration_seconds": 100, "target_duration_seconds": 100,
        })
        production.advance_stage("p1")
        production.skip_stage("p1", "06", "optional")
        args = {
            "project_id": "p1", "stage_id": "07",
            "artifact": {"character_cards": ["a"], "scene_grids": ["b"]},
            "evidence": {"human_verified": True},
        }
        agent = production.dispatch("production.workflow.submit", args)
        self.assertEqual(agent["data"]["gate"]["status"], "FAIL")
        human = production.dispatch("production.workflow.submit", args, _caller="webui")
        self.assertEqual(human["data"]["gate"]["status"], "PASS")

    def test_changed_shots_invalidate_previous_continuity_pass(self):
        self._reach_stage_09()
        production.add_shots("p1", "ep1", [
            {"sequence": 1, "prompt": "one", "duration_seconds": 2,
             "continuity_out": {"character": "A"}},
            {"sequence": 2, "prompt": "two", "duration_seconds": 2,
             "continuity_in": {"character": "A"}},
        ])
        submitted = production.submit_stage("p1", "09", {"episode_id": "ep1"})
        self.assertEqual(submitted["gate"]["status"], "PASS")

        production.update_shot("p1", "ep1", "ep1-002", {
            "continuity_in": {"character": "B"},
        })
        blocked = production.advance_stage("p1")
        self.assertTrue(blocked["blocked"])
        self.assertEqual(blocked["workflow"]["current"], "09")
        self.assertEqual(blocked["workflow"]["stages"][-1]["gate"]["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
