"""Check that this repository's marketplace file offers the plugin, at the plugin's own version.

Copilot looks for the file at the root of the repository that a user adds, not inside the plugin folder.
Skipped when the plugin folder stands alone, as in an installed copy, or in somebody else's repository.
"""
import json
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
PLUGIN_ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = PLUGIN_ROOT.parent
MARKETPLACE = REPOSITORY / ".github" / "plugin" / "marketplace.json"
README = REPOSITORY / "README.md"  # the one of this repository tells users to add the marketplace


@unittest.skipUnless(README.is_file() and "effective-python-marketplace" in README.read_text(encoding="utf-8"),
                     "the plugin folder is not inside its own repository")
class MarketplaceEntry(unittest.TestCase):
    def test_the_only_marketplace_file_is_at_the_repository_root(self) -> None:
        inside_plugin = PLUGIN_ROOT / ".github" / "plugin" / "marketplace.json"
        self.assertEqual((MARKETPLACE.is_file(), inside_plugin.exists()), (True, False))

    def test_the_entry_points_at_this_plugin(self) -> None:
        entries = json.loads(MARKETPLACE.read_text(encoding="utf-8"))["plugins"]
        self.assertEqual([(e["name"], (REPOSITORY / e["source"]).resolve()) for e in entries],
                         [("effective-python", PLUGIN_ROOT)])

    def test_versions_match(self) -> None:
        market = json.loads(MARKETPLACE.read_text(encoding="utf-8"))
        plugin = json.loads((PLUGIN_ROOT / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual([market["metadata"]["version"], market["plugins"][0]["version"]], [plugin["version"]] * 2)

    def test_the_plugin_has_the_same_license_text(self) -> None:
        """An installed copy holds only the plugin's folder."""
        inside_plugin = PLUGIN_ROOT / "LICENSE"
        self.assertTrue(inside_plugin.is_file())
        self.assertEqual(inside_plugin.read_bytes(), (REPOSITORY / "LICENSE").read_bytes())


if __name__ == "__main__":
    unittest.main()
