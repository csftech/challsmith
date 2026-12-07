"""Check that docs/en and docs/zh-TW match and that relative links resolve.

Usage: python tests/docs-check.py [ROOT]
"""
import re
import sys
from pathlib import Path

LANGUAGES = ("en", "zh-TW")
TOP_LEVEL_FILES = ("README.md", "README_ZH-TW.md", "SECURITY.md")
# Matches "](target)" so that [![alt](img)](target) yields both targets.
LINK_PATTERN = re.compile(r"\]\(([^)\s]+|<[^>]+>)(?:\s+[^)]*)?\)")
HEADING_PATTERN = re.compile(r"^#+ ")
FENCE_PATTERN = re.compile(r"^\s*(```|~~~)")
SKIPPED_PREFIXES = ("http://", "https://", "mailto:", "#")


def lines_outside_code_blocks(path):
    inside_fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if FENCE_PATTERN.match(line):
            inside_fence = not inside_fence
            continue
        if not inside_fence:
            yield line


def count_headings(path):
    return sum(1 for line in lines_outside_code_blocks(path) if HEADING_PATTERN.match(line))


def markdown_names(folder):
    return {path.name for path in folder.glob("*.md")}


def show(root, path):
    return path.relative_to(root).as_posix()


def check_language_folders(root):
    problems = []
    for language in LANGUAGES:
        folder = root / "docs" / language
        if not markdown_names(folder):
            problems.append(f"docs/{language} is missing or has no .md files")
    return problems


def check_file_lists(root):
    en_names = markdown_names(root / "docs" / "en")
    zh_names = markdown_names(root / "docs" / "zh-TW")
    problems = []
    for name in sorted(en_names - zh_names):
        problems.append(f"docs/zh-TW/{name} is missing (exists in docs/en)")
    for name in sorted(zh_names - en_names):
        problems.append(f"docs/en/{name} is missing (exists in docs/zh-TW)")
    return problems


def check_heading_counts(root):
    en_dir = root / "docs" / "en"
    zh_dir = root / "docs" / "zh-TW"
    problems = []
    for name in sorted(markdown_names(en_dir) & markdown_names(zh_dir)):
        en_count = count_headings(en_dir / name)
        zh_count = count_headings(zh_dir / name)
        if en_count != zh_count:
            problems.append(f"{name}: {en_count} headings in en, {zh_count} in zh-TW")
    return problems


def link_targets(path):
    for line in lines_outside_code_blocks(path):
        for match in LINK_PATTERN.finditer(line):
            yield match.group(1).strip("<>")


def check_links_in(root, path):
    problems = []
    for target in link_targets(path):
        if target.startswith(SKIPPED_PREFIXES):
            continue
        file_part = target.split("#", 1)[0]
        if file_part and not (path.parent / file_part).exists():
            problems.append(f"{show(root, path)}: broken link {target}")
    return problems


def files_with_links(root):
    files = [root / name for name in TOP_LEVEL_FILES if (root / name).exists()]
    for language in LANGUAGES:
        files.extend(sorted((root / "docs" / language).glob("*.md")))
    return files


def check_links(root):
    problems = []
    for path in files_with_links(root):
        problems.extend(check_links_in(root, path))
    return problems


def main():
    if len(sys.argv) > 1:
        root = Path(sys.argv[1]).resolve()
    else:
        root = Path(__file__).resolve().parent.parent
    problems = check_language_folders(root)
    problems += check_file_lists(root)
    problems += check_heading_counts(root)
    problems += check_links(root)
    problems.sort()
    if not problems:
        print("docs check: OK")
        return 0
    for problem in problems:
        print(problem)
    return 1


if __name__ == "__main__":
    sys.exit(main())
