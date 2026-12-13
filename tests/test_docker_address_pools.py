import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "infra" / "firewall" / "docker_address_pools.py"


def load_module():
    spec = importlib.util.spec_from_file_location("docker_address_pools", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_command(path):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(path)], capture_output=True, text=True
    )


class DockerAddressPoolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "daemon.json"

    def test_missing_file_is_created_with_the_pools(self):
        module = load_module()
        self.assertTrue(module.update(self.path))
        self.assertEqual(
            json.loads(self.path.read_text()), {"default-address-pools": module.POOLS}
        )

    def test_other_settings_are_kept(self):
        module = load_module()
        self.path.write_text(json.dumps({"userland-proxy": True, "log-driver": "journald"}))
        module.update(self.path)
        self.assertEqual(
            json.loads(self.path.read_text()),
            {
                "userland-proxy": True,
                "log-driver": "journald",
                "default-address-pools": module.POOLS,
            },
        )

    def test_second_run_changes_nothing(self):
        module = load_module()
        module.update(self.path)
        first = self.path.read_bytes()
        self.assertFalse(module.update(self.path))
        self.assertEqual(self.path.read_bytes(), first)

    def test_other_pools_are_replaced(self):
        module = load_module()
        self.path.write_text(
            json.dumps({"default-address-pools": [{"base": "192.168.0.0/16", "size": 20}]})
        )
        module.update(self.path)
        self.assertEqual(json.loads(self.path.read_text())["default-address-pools"], module.POOLS)

    @unittest.skipUnless(os.name == "posix", "needs POSIX file modes")
    def test_existing_file_keeps_its_mode(self):
        module = load_module()
        self.path.write_text("{}")
        self.path.chmod(0o600)
        self.assertTrue(module.update(self.path))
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

    def test_command_prints_changed_then_unchanged(self):
        self.assertEqual(run_command(self.path).stdout.strip(), "changed")
        self.assertEqual(run_command(self.path).stdout.strip(), "unchanged")


if __name__ == "__main__":
    unittest.main()
