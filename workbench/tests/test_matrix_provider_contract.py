import unittest

from core.conformance import get_spec
from core.matrix_provider import LocalFileMatrixProvider


class MatrixProviderContractTests(unittest.TestCase):
    def test_query_filters_gpu_precision_task_and_quality(self):
        provider = LocalFileMatrixProvider()
        rows = [
            {
                "gpu_id": "gpu-a", "precision_tier": "FP16",
                "quality_tier": "Q3", "task_types": ["image"],
            },
            {
                "gpu_id": "gpu-a", "precision_tier": "FP16",
                "quality_tier": "Q5", "task_types": ["video"],
            },
        ]
        provider._snapshot = lambda: (rows, "test-v1", "")
        result = provider.query(
            gpu_id="gpu-a", precision_tier="FP16",
            task_type="image", quality_tier="Q3",
        )
        self.assertEqual(result["status"], "READY")
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["quality_tier"], "Q3")
        self.assertEqual(result["items"][0]["task_types"], ["image"])

    def test_missing_matrix_entry_is_unknown(self):
        provider = LocalFileMatrixProvider()
        provider._snapshot = lambda: ([], "test-v1", "catalog unavailable")
        result = provider.query(gpu_id="unknown-gpu", quality_tier="Q5")
        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["items"], [])

    def test_conformance_spec_is_defensive_copy(self):
        first = get_spec()
        first["hard_rules"].clear()
        second = get_spec()
        self.assertTrue(second["hard_rules"])
        self.assertIn("Q5", second["quality_tiers"])


if __name__ == "__main__":
    unittest.main()
