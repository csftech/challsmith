import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "infra" / "firefox" / "firefox_policy.py"
OURS = {"network.notify.changed": {"Value": False, "Status": "locked"}}


def load_module():
    spec = importlib.util.spec_from_file_location("firefox_policy", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_command(path):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True
    )


class FirefoxPolicyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "policies.json"

    def test_missing_file_is_created_with_the_preference(self):
        self.assertTrue(load_module().update(self.path))
        self.assertEqual(json.loads(self.path.read_text()), {"policies": {"Preferences": OURS}})

    def test_other_policies_and_preferences_are_kept(self):
        homepage = {"Value": "about:blank", "Status": "default"}
        self.path.write_text(json.dumps({
            "policies": {"DisableTelemetry": True, "Preferences": {"browser.startup.homepage": homepage}}
        }))
        load_module().update(self.path)
        self.assertEqual(json.loads(self.path.read_text()), {
            "policies": {
                "DisableTelemetry": True,
                "Preferences": {"browser.startup.homepage": homepage, **OURS},
            }
        })

    def test_a_different_value_for_the_preference_is_replaced(self):
        self.path.write_text(json.dumps({
            "policies": {"Preferences": {"network.notify.changed": {"Value": True, "Status": "default"}}}
        }))
        load_module().update(self.path)
        self.assertEqual(json.loads(self.path.read_text()), {"policies": {"Preferences": OURS}})

    def test_second_run_changes_nothing(self):
        module = load_module()
        module.update(self.path)
        first = self.path.read_bytes()
        self.assertFalse(module.update(self.path))
        self.assertEqual(self.path.read_bytes(), first)

    @unittest.skipUnless(os.name == "posix", "needs POSIX file modes")
    def test_existing_file_keeps_its_mode(self):
        self.path.write_text("{}")
        self.path.chmod(0o600)
        self.assertTrue(load_module().update(self.path))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    @unittest.skipUnless(os.name == "posix", "needs POSIX file modes")
    def test_new_file_is_world_readable(self):
        load_module().update(self.path)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o644)

    def test_invalid_json_is_left_alone(self):
        self.path.write_text("{not json")
        result = run_command(self.path)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.path.read_text(), "{not json")

    def test_a_file_shaped_differently_is_left_alone(self):
        # Preferences must map preference names to settings; anything else is not ours to rewrite
        text = json.dumps({"policies": {"Preferences": ["network.notify.changed"]}})
        self.path.write_text(text)
        result = run_command(self.path)
        self.assertEqual(result.returncode, 2)
        self.assertIn("policies", result.stderr)
        self.assertEqual(self.path.read_text(), text)

    def test_command_prints_changed_then_unchanged(self):
        self.assertEqual(run_command(self.path).stdout.strip(), "changed")
        self.assertEqual(run_command(self.path).stdout.strip(), "unchanged")


if __name__ == "__main__":
    unittest.main()
