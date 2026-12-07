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
        write(root, "README_ZH-TW.md")
        write(root, "SECURITY.md")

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
            self.assertIn("docs/zh-TW/a.md: 0 '##' headings, docs/en/a.md has 1", result.stdout)

    def test_same_total_different_levels(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_repo(root)
            write(root, "docs/zh-TW/a.md", "# A\n\n### Part\n")
            result = run_check(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("docs/zh-TW/a.md: 0 '##' headings, docs/en/a.md has 1", result.stdout)
            self.assertIn("docs/zh-TW/a.md: 1 '###' headings, docs/en/a.md has 0", result.stdout)

    def test_no_docs_folders(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, "README.md", "hello\n")
            result = run_check(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("docs/en", result.stdout)
            self.assertIn("docs/zh-TW", result.stdout)

    def test_output_sorted(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_repo(root)
            write(root, "docs/en/b.md", "# B\n")
            write(root, "README.md", "[x](zzz.md)\n")
            lines = run_check(root).stdout.splitlines()
            self.assertGreater(len(lines), 1)
            self.assertEqual(lines, sorted(lines))

    def test_nested_image_link(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_repo(root)
            write(
                root,
                "README.md",
                "[![s](docs/images/en/shot.png)](missing-outer.md)\n"
                "[![s](docs/images/en/shot.png)](https://example.com)\n",
            )
            result = run_check(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("missing-outer.md", result.stdout)
            self.assertNotIn("example.com", result.stdout)
            self.assertNotIn("shot.png", result.stdout)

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

    def test_wrong_case_link(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_repo(root)
            write(root, "docs/en/install.md", "# I\n")
            write(root, "docs/zh-TW/install.md", "# I\n")
            write(root, "docs/zh-TW/a.md", "# A\n\n## Part\n[i](../en/Install.md)\n")
            result = run_check(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("docs/zh-TW/a.md: broken link ../en/Install.md", result.stdout)

    def test_missing_top_level_file(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_repo(root)
            (Path(root) / "SECURITY.md").unlink()
            result = run_check(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("SECURITY.md is missing", result.stdout)

    def test_link_with_spaces(self):
        with tempfile.TemporaryDirectory() as root:
            self.make_repo(root)
            write(root, "README.md", "[x](<no such file.md>)\n")
            result = run_check(root)
            self.assertEqual(result.returncode, 1)
            self.assertIn("broken link no such file.md", result.stdout)


if __name__ == "__main__":
    unittest.main()
