#!/usr/bin/env python3
"""Generate release notes from CHANGELOG.md and .github/release_template.md."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def extract_changelog_block(changelog: str, version: str) -> str | None:
    """Return body under ## [version] or ## version until next ##."""
    ver = version.lstrip("v")
    patterns = [
        rf"(?m)^##\s+\[{re.escape(ver)}\][^\n]*\n(?P<body>(?:^(?!##\s).*\n?)*)",
        rf"(?m)^##\s+\[{re.escape(version)}\][^\n]*\n(?P<body>(?:^(?!##\s).*\n?)*)",
        rf"(?m)^##\s+v?{re.escape(ver)}\b[^\n]*\n(?P<body>(?:^(?!##\s).*\n?)*)",
    ]
    for pat in patterns:
        m = re.search(pat, changelog)
        if m:
            return m.group("body").strip()
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate release notes from CHANGELOG.")
    parser.add_argument("--version", required=True, help="e.g. v1.0.0")
    parser.add_argument(
        "--output",
        default=None,
        help="Output path (default: release_notes_<version>.md in cwd)",
    )
    args = parser.parse_args()
    ver = args.version if args.version.startswith("v") else f"v{args.version}"

    root = _repo_root()
    cl_path = root / "CHANGELOG.md"
    tpl_path = root / ".github" / "release_template.md"
    if not cl_path.is_file():
        print(f"Missing {cl_path}", file=sys.stderr)
        return 1
    if not tpl_path.is_file():
        print(f"Missing {tpl_path}", file=sys.stderr)
        return 1

    changelog = cl_path.read_text(encoding="utf-8")
    body = extract_changelog_block(changelog, ver)
    if body is None:
        print(f"No CHANGELOG section found for {ver}", file=sys.stderr)
        return 1

    template = tpl_path.read_text(encoding="utf-8")
    out_text = template.replace("{{version}}", ver).replace("{{changelog_body}}", body)

    out_path = Path(args.output) if args.output else Path(f"release_notes_{ver}.md")
    out_path.write_text(out_text, encoding="utf-8")
    print(out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
