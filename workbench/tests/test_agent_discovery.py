import unittest
from unittest.mock import patch

from core import gallery


class AgentDiscoveryReadOnlyTests(unittest.TestCase):
    def test_gallery_discovery_does_not_seed_or_mutate_example_assets(self):
        with patch.object(gallery, "ensure_example_work") as seed, \
             patch.object(gallery, "_payload", return_value={"items": []}), \
             patch.object(gallery, "_load_library_state", return_value={
                 "favorites": [], "favorite_groups": {}, "favorite_group_members": {},
                 "tags": {}, "metadata": {}, "trash": {}, "audit": [],
             }):
            result = gallery.list_assets(seed_examples=False)
        seed.assert_not_called()
        self.assertEqual(result["items"], [])
        self.assertEqual(result["total"], 0)


if __name__ == "__main__":
    unittest.main()
