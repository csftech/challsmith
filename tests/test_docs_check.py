import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "docs-check.py"


def write(root, relative, text="x"):
    path = Path(root) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())


def run_check(root):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(root)],
        capture_output=True,
        text=True,
    )


class DocsCheckTest(unittest.TestCase):
    def make_repo(self, root):
        write(root, "docs/en/a.md", "# A\n\n## Part\n")
        write(root, "docs/zh-TW/a.md", "# A\n\n## Part\n")
        write(root, "docs/images/en/shot.png")
        write(
            root,
            "README.md",
            "[a](docs/en/a.md) ![s](docs/images/en/shot.png)\n"
            "[w](https://example.com) [t](#top)\n",
        )

    def test_ok(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_repo(root)
            result = run_check(root)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("docs check: OK", result.stdout)

    def test_missing_translation(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_repo(root)
            write(root, "docs/en/b.md", "# B\n")
            result = run_check(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("b.md", result.stdout)

    def test_heading_mismatch(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_repo(root)
            write(root, "docs/zh-TW/a.md", "# A\n")
            result = run_check(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("a.md", result.stdout)

    def test_broken_links(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_repo(root)
            write(
                root,
                "docs/en/a.md",
                "# A\n\n## Part\n[x](nope.md) ![y](../images/en/nope.png)\n"
                "```\n[hidden](hidden-broken.md)\n# not a heading\n```\n",
            )
            result = run_check(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("nope.md", result.stdout)
            self.assertIn("nope.png", result.stdout)
            self.assertNotIn("hidden-broken.md", result.stdout)


if __name__ == "__main__":
    unittest.main()
