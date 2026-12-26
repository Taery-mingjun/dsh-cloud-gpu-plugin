import unittest

from core import public_defaults


class PublicDefaultsTests(unittest.TestCase):
    def test_public_recipes_are_discoverable_without_user_private_files(self):
        result = public_defaults.list_recipes()
        self.assertTrue(result["ok"])
        self.assertIn("public-text-to-image-basic", [row["id"] for row in result["items"]])
        self.assertIn("public-image-to-video-basic", [row["id"] for row in result["items"]])

    def test_public_workflow_templates_are_listed_and_readable_as_data(self):
        listed = public_defaults.list_workflow_templates()
        self.assertEqual(listed["status"], "READY")
        ids = [row["id"] for row in listed["items"]]
        self.assertIn("public-text-to-image-basic", ids)
        result = public_defaults.get_workflow_template("public-text-to-image-basic")
        self.assertEqual(result["status"], "READY")
        self.assertEqual(result["source"], "PRODUCT_DEFAULT")
        self.assertIn("1", result["template"])

    def test_public_template_lookup_rejects_invalid_ids(self):
        result = public_defaults.get_workflow_template("../private")
        self.assertEqual(result["status"], "REJECTED")


if __name__ == "__main__":
    unittest.main()
