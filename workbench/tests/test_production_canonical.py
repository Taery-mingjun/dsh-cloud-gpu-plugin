import os
import tempfile
import unittest
from unittest import mock

from core import production, store


class ProductionBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(store, "DATA_DIR", self.temp.name)
        self.patch.start()
        production.create_project("p1", "Test project")

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_workflow_stage_gate_versions_lock_and_advance(self):
        artifact = {"genre": "test", "audience": "general", "tone": "calm",
                    "references": ["ref"], "constraints": ["safe"]}
        submitted = production.submit_stage("p1", "01", artifact)
        self.assertEqual(submitted["gate"]["status"], "PASS")
        self.assertEqual(submitted["stage"]["versions"][0]["version"], 1)
        advanced = production.advance_stage("p1")
        self.assertEqual(advanced["next_stage"], "02")
        with self.assertRaises(production.ProductionError):
            production.submit_stage("p1", "01", artifact)

    def test_workflow_blocks_missing_fields_and_optional_skip(self):
        result = production.submit_stage("p1", "01", {"genre": "test"})
        self.assertEqual(result["gate"]["status"], "FAIL")
        self.assertIn("audience", result["gate"]["missing"])
        with self.assertRaises(production.ProductionError):
            production.advance_stage("p1")
        # Finish mandatory stages to reach optional world stage.
        for stage_id, artifact in [
            ("01", {"genre": "x", "audience": "x", "tone": "x", "references": ["x"], "constraints": ["x"]}),
            ("02", {"characters": [{"name": "A", "appearance": "A", "acting_profile": "A"}]}),
        ]:
            if stage_id == "01":
                production.submit_stage("p1", stage_id, artifact)
            else:
                production.submit_stage("p1", stage_id, artifact)
            production.advance_stage("p1")
        skipped = production.skip_stage("p1", "03", "not needed for this project")
        self.assertEqual(skipped["next_stage"], "04")
        self.assertEqual(production.get_workflow("p1")["stages"][2]["gate"]["status"], "SKIPPED")

    def test_workflow_preserves_history_and_duration_gate(self):
        for stage_id, artifact in [
            ("01", {"genre": "x", "audience": "x", "tone": "x", "references": ["x"], "constraints": ["x"]}),
            ("02", {"characters": [{"name": "A", "appearance": "A", "acting_profile": "A"}]}),
        ]:
            production.submit_stage("p1", stage_id, artifact)
            production.advance_stage("p1")
        production.skip_stage("p1", "03", "optional")
        production.submit_stage("p1", "04", {"scenes": [{"dramatic_task": "x", "duration_seconds": 10}]})
        production.advance_stage("p1")
        bad = production.submit_stage("p1", "05", {"script": "test", "duration_seconds": 120,
                                                     "target_duration_seconds": 100})
        self.assertEqual(bad["gate"]["status"], "FAIL")
        good = production.submit_stage("p1", "05", {"script": "test", "duration_seconds": 105,
                                                      "target_duration_seconds": 100})
        self.assertEqual(good["gate"]["status"], "PASS")
        self.assertEqual(len(good["stage"]["versions"]), 2)

    def _add_episode(self):
        return production.add_shots("p1", "ep1", [
            {"sequence": 1, "prompt": "test shot one", "negative_prompt": "test negative", "duration_seconds": 2,
             "continuity_out": {"character": "A", "wardrobe": "blue"}},
            {"sequence": 2, "prompt": "test shot two", "duration_seconds": 3,
             "continuity_in": {"character": "A", "wardrobe": "blue"}},
        ], request_id="add-ep1")

    def test_workflow_cannot_goto_past_uncompleted_gate(self):
        with self.assertRaises(production.ProductionError):
            production.goto_stage("p1", "04")

    def test_stage_09_uses_server_continuity_not_client_claim(self):
        production.submit_stage("p1", "01", {"genre": "x", "audience": "x", "tone": "x",
                                                "references": ["x"], "constraints": ["x"]})
        production.advance_stage("p1")
        production.submit_stage("p1", "02", {"characters": [{"name": "A", "appearance": "A",
                                                                "acting_profile": "A"}]})
        production.advance_stage("p1")
        production.skip_stage("p1", "03", "optional")
        production.submit_stage("p1", "04", {"scenes": [{"dramatic_task": "x", "duration_seconds": 10}]})
        production.advance_stage("p1")
        production.submit_stage("p1", "05", {"script": "test", "duration_seconds": 100,
                                                "target_duration_seconds": 100})
        production.advance_stage("p1")
        production.skip_stage("p1", "06", "optional")
        production.submit_stage("p1", "07", {"character_cards": ["a"], "scene_grids": ["b"]},
                                {"human_verified": True}, _trusted_human=True)
        production.advance_stage("p1")
        production.submit_stage("p1", "08", {"performance_cards": ["a"], "voice_locks": ["b"]})
        production.advance_stage("p1")
        self._add_episode()
        result = production.submit_stage("p1", "09", {"episode_id": "ep1"},
                                         {"continuity_status": "PASS"})
        self.assertEqual(result["gate"]["status"], "PASS")
        # A PASS continuity result becomes stale when shot data changes.
        production.update_shot("p1", "ep1", "ep1-002", {"continuity_in": {"character": "B"}})
        blocked = production.advance_stage("p1")
        self.assertTrue(blocked["blocked"])
        self.assertEqual(blocked["workflow"]["current"], "09")
        self.assertEqual(blocked["workflow"]["stages"][-1]["gate"]["status"], "FAIL")
        production.update_shot("p1", "ep1", "ep1-002", {"continuity_in": {"character": "A"}})
        production.advance_stage("p1")
        self.assertTrue(production.get_workflow("p1")["completed"])

    def test_continuity_sequence_gap_is_unknown(self):
        production.add_shots("p1", "gap", [
            {"sequence": 1, "prompt": "test one", "continuity_out": {"character": "A"}},
            {"sequence": 3, "prompt": "test three", "continuity_in": {"character": "A"}},
        ])
        self.assertEqual(production.continuity_check("p1", "gap")["status"], "UNKNOWN")

    def test_shot_update_rejects_invalid_types(self):
        self._add_episode()
        with self.assertRaises(production.ProductionError):
            production.update_shot("p1", "ep1", "ep1-001", {"continuity_in": "not-an-object"})
        with self.assertRaises(production.ProductionError):
            production.update_shot("p1", "ep1", "ep1-001", {"duration_seconds": 0})

    def test_production_operations_are_exposed_through_shared_dispatch(self):
        from core import handlers
        result = handlers.dispatch("production.workflow.get", {"project_id": "p1"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(result["data"]["workflow"]["stages"]), 9)
        invalid = handlers.dispatch("production.workflow.advance", {"project_id": "missing"})
        self.assertFalse(invalid["ok"])

    def test_shot_add_is_idempotent_and_sequence_unique(self):
        first = self._add_episode()
        second = self._add_episode()
        self.assertEqual(first, second)
        with self.assertRaises(production.ProductionError):
            production.add_shots("p1", "ep1", [{"sequence": 1, "prompt": "duplicate"}])

    def test_shot_lifecycle_review_retry_and_promotion(self):
        self._add_episode()
        shot = production.list_shots("p1", "ep1")["shots"][0]
        def set_candidate(state):
            project, _episode, target = production._shot(state, "p1", "ep1", shot["shot_id"])
            target["status"] = "review"
            target["execution_id"] = "exec-1"
            target["candidates"] = [{"asset_id": "asset-1", "evidence": {}, "created_at": "now"}]
            return {"shot": target}
        production._mutate(set_candidate)
        reviewed = production.review_shot("p1", "ep1", shot["shot_id"], "approved", "asset-1")
        self.assertEqual(reviewed["shot"]["status"], "approved")
        promoted = production.promote_shot("p1", "ep1", shot["shot_id"])
        self.assertEqual(promoted["shot"]["status"], "asset")

    def test_continuity_check_and_stitch_plan_are_evidence_based(self):
        self._add_episode()
        check = production.continuity_check("p1", "ep1")
        self.assertEqual(check["status"], "PASS")
        plan = production.stitch_plan("p1", "ep1")
        self.assertEqual(plan["status"], "UNKNOWN")
        self.assertEqual(plan["reason"], "shots_missing_approved_video")

    def test_continuity_mismatch_is_fail(self):
        self._add_episode()
        production.update_shot("p1", "ep1", "ep1-002", {"continuity_in": {"character": "B"}})
        self.assertEqual(production.continuity_check("p1", "ep1")["status"], "FAIL")

    def test_shot_execute_uses_shared_generate_image_and_records_candidate(self):
        self._add_episode()
        shot = production.list_shots("p1", "ep1")["shots"][0]
        fake = {"ok": True, "data": {"item": {"id": "asset-generated"}, "evidence": {"prompt_id": "pid"}}, "error": ""}
        with mock.patch("core.handlers.dispatch", return_value=fake) as dispatch:
            result = production.execute_shot("p1", "ep1", shot["shot_id"], {"width": 768})
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["shot"]["status"], "review")
        self.assertEqual(result["data"]["shot"]["candidates"][0]["asset_id"], "asset-generated")
        self.assertEqual(dispatch.call_args.args[0], "generate_image")
        self.assertEqual(dispatch.call_args.args[1]["negative_prompt"], "test negative")

    def test_shot_video_uses_selected_image_and_negative_prompt(self):
        self._add_episode()
        shot = production.list_shots("p1", "ep1")["shots"][0]
        def approve(state):
            _project, _episode, target = production._shot(state, "p1", "ep1", shot["shot_id"])
            target["status"] = "approved"
            target["selected_asset_id"] = "image-asset"
            return {}
        production._mutate(approve)
        fake = {"ok": True, "data": {"item": {"id": "video-asset"},
                                      "prompt_id": "video-prompt", "duration": 2.5}, "error": ""}
        with mock.patch("core.handlers.dispatch", return_value=fake) as dispatch:
            result = production.execute_shot_video("p1", "ep1", shot["shot_id"], {"frames": 49})
        self.assertTrue(result["ok"])
        saved = result["data"]["shot"]
        self.assertEqual(saved["video_status"], "ready")
        self.assertEqual(saved["video_asset_id"], "video-asset")
        args = dispatch.call_args.args[1]
        self.assertEqual(args["item_id"], "image-asset")
        self.assertEqual(args["negative"], "test negative")
        self.assertEqual(args["frames"], 49)

    def test_video_dispatch_exception_marks_unknown_and_blocks_duplicate(self):
        self._add_episode()
        shot = production.list_shots("p1", "ep1")["shots"][0]
        def approve(state):
            _project, _episode, target = production._shot(state, "p1", "ep1", shot["shot_id"])
            target["status"] = "approved"
            target["selected_asset_id"] = "image-asset"
            return {}
        production._mutate(approve)
        with mock.patch("core.handlers.dispatch", side_effect=TimeoutError("transport lost")):
            result = production.execute_shot_video("p1", "ep1", shot["shot_id"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["data"]["shot"]["video_status"], "unknown")
        self.assertIn("reconcile provider history", result["data"]["shot"]["video_error"])
        with self.assertRaises(production.ProductionError):
            production.execute_shot_video("p1", "ep1", shot["shot_id"])

    def test_unknown_video_execution_is_not_retried_blindly(self):
        self._add_episode()
        shot = production.list_shots("p1", "ep1")["shots"][0]
        def approve(state):
            _project, _episode, target = production._shot(state, "p1", "ep1", shot["shot_id"])
            target["status"] = "approved"
            target["selected_asset_id"] = "image-asset"
            return {}
        production._mutate(approve)
        fake = {"ok": False, "data": {"status": "UNKNOWN"}, "error": "connection timeout"}
        with mock.patch("core.handlers.dispatch", return_value=fake):
            result = production.execute_shot_video("p1", "ep1", shot["shot_id"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["data"]["shot"]["video_status"], "unknown")
        with self.assertRaises(production.ProductionError):
            production.execute_shot_video("p1", "ep1", shot["shot_id"])

    def test_stitch_execute_uses_only_approved_video_assets(self):
        self._add_episode()
        shots = production.list_shots("p1", "ep1")["shots"]
        source_paths = []
        items = []
        for index, shot in enumerate(shots, 1):
            source = os.path.join(self.temp.name, "source-%d.webm" % index)
            with open(source, "wb") as handle:
                handle.write(b"video")
            source_paths.append(source)
            items.append({"id": "video-%d" % index, "path": source})
        def ready(state):
            for shot in state["projects"]["p1"]["episodes"]["ep1"]["shots"]:
                index = shot["sequence"]
                shot["status"] = "asset"
                shot["selected_asset_id"] = "image-%d" % index
                shot["video_status"] = "ready"
                shot["video_asset_id"] = "video-%d" % index
                shot["video_duration"] = 2.0
            return {}
        production._mutate(ready)
        from types import SimpleNamespace
        def fake_run(command, **kwargs):
            list_path = command[command.index("-i") + 1]
            with open(list_path, "r", encoding="utf-8") as handle:
                self.assertEqual(len([line for line in handle if line.startswith("file ")]), 2)
            with open(command[-1], "wb") as handle:
                handle.write(b"fake-mp4")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        from core import studio
        with mock.patch("core.production.shutil.which", return_value="/usr/bin/ffmpeg"), \
             mock.patch("core.production.subprocess.run", side_effect=fake_run), \
             mock.patch.object(studio, "_state", return_value={"items": items}), \
             mock.patch.object(studio, "_add_item", side_effect=lambda kind, path, meta: {
                 "id": "rendered-1", "kind": kind, "path": path, "meta": meta
             }):
            result = production.execute_stitch("p1", "ep1", 24)
        self.assertTrue(result["ok"], result)
        self.assertTrue(os.path.isfile(result["data"]["path"]))
        self.assertEqual(result["data"]["item"]["id"], "rendered-1")

    def test_dispatch_exception_marks_shot_unknown_and_blocks_retry(self):
        self._add_episode()
        shot = production.list_shots("p1", "ep1")["shots"][0]
        with mock.patch("core.handlers.dispatch", side_effect=TimeoutError("transport lost")):
            result = production.execute_shot("p1", "ep1", shot["shot_id"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["data"]["shot"]["status"], "unknown")
        self.assertIn("reconcile provider history", result["data"]["shot"]["last_error"])
        with self.assertRaises(production.ProductionError):
            production.retry_shot("p1", "ep1", shot["shot_id"])

    def test_unknown_generation_is_not_auto_retried(self):
        self._add_episode()
        shot = production.list_shots("p1", "ep1")["shots"][0]
        fake = {"ok": False, "data": {"status": "UNKNOWN"}, "error": "connection timeout"}
        with mock.patch("core.handlers.dispatch", return_value=fake):
            result = production.execute_shot("p1", "ep1", shot["shot_id"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["data"]["shot"]["status"], "unknown")
        with self.assertRaises(production.ProductionError):
            production.retry_shot("p1", "ep1", shot["shot_id"])


    def test_stage_07_ignores_agent_supplied_human_verified_flag(self):
        from core import handlers

        production.submit_stage("p1", "01", {"genre": "x", "audience": "x", "tone": "x",
                                             "references": ["x"], "constraints": ["x"]})
        production.advance_stage("p1")
        production.submit_stage("p1", "02", {"characters": [{"name": "A", "appearance": "A",
                                                               "acting_profile": "A"}]})
        production.advance_stage("p1")
        production.skip_stage("p1", "03", "optional")
        production.submit_stage("p1", "04", {"scenes": [{"dramatic_task": "x", "duration_seconds": 10}]})
        production.advance_stage("p1")
        production.submit_stage("p1", "05", {"script": "test", "duration_seconds": 100,
                                             "target_duration_seconds": 100})
        production.advance_stage("p1")
        production.skip_stage("p1", "06", "optional")
        args = {"project_id": "p1", "stage_id": "07",
                "artifact": {"character_cards": ["a"], "scene_grids": ["b"]},
                "evidence": {"human_verified": True}}
        agent_result = production.dispatch("production.workflow.submit", args)
        self.assertTrue(agent_result["ok"], agent_result)
        self.assertEqual(agent_result["data"]["gate"]["status"], "FAIL")
        webui_result = handlers.dispatch("production.workflow.submit", args, _caller="webui")
        self.assertTrue(webui_result["ok"], webui_result)
        self.assertEqual(webui_result["data"]["gate"]["status"], "PASS")

    def test_duration_gates_reject_boolean_non_finite_and_overflow_values(self):
        invalid = [True, False, float("nan"), float("inf"), float("-inf"), 0, -1, 10 ** 1000]
        for value in invalid:
            with self.subTest(stage="04", value=repr(value)):
                result = production._gate("04", {
                    "scenes": [{"dramatic_task": "x", "duration_seconds": value}],
                }, {})
                self.assertEqual(result["status"], "FAIL")
                self.assertIn("scenes[0].duration_seconds", result["missing"])
            with self.subTest(stage="05", value=repr(value)):
                result = production._gate("05", {
                    "script": "x", "duration_seconds": value, "target_duration_seconds": 100,
                }, {})
                self.assertEqual(result["status"], "FAIL")
                self.assertIn("duration_seconds", result["missing"])
        for value in [True, False, float("nan"), float("inf"), float("-inf"), 0, -1, 10 ** 1000]:
            with self.subTest(stage="05-target", value=repr(value)):
                result = production._gate("05", {
                    "script": "x", "duration_seconds": 100, "target_duration_seconds": value,
                }, {})
                self.assertEqual(result["status"], "FAIL")
                self.assertIn("target_duration_seconds", result["missing"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
