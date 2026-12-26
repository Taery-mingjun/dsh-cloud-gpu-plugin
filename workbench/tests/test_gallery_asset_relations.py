import unittest
from unittest.mock import patch

from core import gallery


class GalleryAssetRelationsTests(unittest.TestCase):
    def test_image_can_link_prompt_model_workflow_script_and_execution(self):
        asset_id = "lib-" + "a" * 24
        state = {"metadata": {}, "audit": []}

        def mutate(callback):
            return callback(state)

        updates = {
            "prompt_ref": {"asset_id": "prompt.main", "version": "1.0.0"},
            "model_ref": {"asset_id": "model.checkpoint", "version": "2.1.0"},
            "workflow_ref": {"asset_id": "workflow.t2i", "version": "1.0.0"},
            "production_script_ref": {"asset_id": "script.full-run", "version": "1.0.0"},
            "execution_record_ref": {"asset_id": "execution.001", "version": "1.0.0"},
            "relations": [
                {"relation_type": "uses_prompt", "asset_id": "prompt.main", "version": "1.0.0"},
                {"relation_type": "produced_by_workflow", "asset_id": "workflow.t2i", "version": "1.0.0"},
                {"relation_type": "produced_by_script", "asset_id": "script.full-run", "version": "1.0.0"},
            ],
            "reproduction_status": "COMPLETE",
            "quality_tier": "Q4",
            "compute_precision": "FP16",
            "task_type": "image",
            "evidence_status": "MEASURED",
        }
        with patch.object(gallery, "get_asset", return_value={"asset_id": asset_id, "metadata": {}}), \
             patch.object(gallery, "_mutate_library_state", side_effect=mutate):
            result = gallery.update_metadata(asset_id, updates)
        self.assertEqual(result["metadata"]["prompt_ref"]["asset_id"], "prompt.main")
        self.assertEqual(result["metadata"]["reproduction_status"], "COMPLETE")
        self.assertEqual(len(result["metadata"]["relations"]), 3)

    def test_rejects_unknown_relation_type_and_invalid_quality_tier(self):
        asset_id = "lib-" + "b" * 24
        with patch.object(gallery, "get_asset", return_value={"asset_id": asset_id, "metadata": {}}):
            with self.assertRaises(gallery.GalleryError):
                gallery.update_metadata(asset_id, {"relations": [{"relation_type": "execute_anything", "asset_id": "x"}]})
            with self.assertRaises(gallery.GalleryError):
                gallery.update_metadata(asset_id, {"quality_tier": "Q9"})


if __name__ == "__main__":
    unittest.main()
