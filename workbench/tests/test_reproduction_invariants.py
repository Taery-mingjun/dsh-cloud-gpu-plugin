import copy
import unittest

from core import reproduction


class ReproductionInvariantTests(unittest.TestCase):
    def setUp(self):
        self.graph = {
            "1": {"class_type": "KSampler", "inputs": {"seed": 10, "steps": 20}},
            "2": {"class_type": "SaveImage", "inputs": {"filename_prefix": "outputs/base"}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"text": "a test prompt"}},
        }

    def test_graph_fingerprint_is_independent_of_object_key_order(self):
        reordered = {
            "3": {"inputs": {"text": "a test prompt"}, "class_type": "CLIPTextEncode"},
            "1": {"inputs": {"steps": 20, "seed": 10}, "class_type": "KSampler"},
            "2": {"inputs": {"filename_prefix": "outputs/base"}, "class_type": "SaveImage"},
        }
        self.assertEqual(
            reproduction.graph_fingerprint(self.graph),
            reproduction.graph_fingerprint(reordered),
        )

    def test_replay_never_mutates_source_graph(self):
        original = copy.deepcopy(self.graph)
        replayed = reproduction.replay_graph(self.graph, seed=42, prefix="outputs/replay")
        self.assertEqual(self.graph, original)
        self.assertEqual(replayed["1"]["inputs"]["seed"], 42)
        self.assertEqual(replayed["2"]["inputs"]["filename_prefix"], "outputs/replay")

    def test_replay_changes_only_declared_mutable_fields(self):
        replayed = reproduction.replay_graph(self.graph, seed=42, prefix="outputs/replay")
        result = reproduction.verify_complete_replay(self.graph, replayed)
        self.assertTrue(result["ok"])
        self.assertEqual(result["illegal"], [])

        tampered = copy.deepcopy(replayed)
        tampered["1"]["inputs"]["steps"] = 99
        rejected = reproduction.verify_complete_replay(self.graph, tampered)
        self.assertFalse(rejected["ok"])
        self.assertEqual(rejected["illegal"][0]["path"], "1.inputs.steps")

    def test_empty_variant_prefix_is_rejected_consistently(self):
        with self.assertRaisesRegex(ValueError, "prefix must be a non-empty"):
            reproduction.make_variants(self.graph, [1, 2], prefix="")

    def test_variant_seed_and_prefix_mapping_is_deterministic(self):
        variants = reproduction.make_variants(self.graph, [7, 11, 13], prefix="batch/run")
        self.assertEqual([item["seed"] for item in variants], [7, 11, 13])
        self.assertEqual(
            [item["prefix"] for item in variants],
            ["batch/run_001", "batch/run_002", "batch/run_003"],
        )
        self.assertEqual(
            [item["graph"]["1"]["inputs"]["seed"] for item in variants],
            [7, 11, 13],
        )

    def test_boolean_seed_is_rejected_even_though_bool_is_an_int_subclass(self):
        for seed in [True, False]:
            with self.subTest(seed=seed):
                with self.assertRaisesRegex(ValueError, "seed must be an integer"):
                    reproduction.replay_graph(self.graph, seed=seed)


if __name__ == "__main__":
    unittest.main()
