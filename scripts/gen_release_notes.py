#!/usr/bin/env python3
"""Generate a simple release-notes stub from git tags and log messages."""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, datetime


def _run(cmd: list[str]) -> str:
    return subprocess.check_output(cmd, text=True).strip()


def main() -> int:
    try:
        tag = _run(["git", "describe", "--tags", "--abbrev=0"])
    except subprocess.CalledProcessError:
        tag = "v0.0.0"
    log = _run(["git", "log", "-1", "--format=%s"])
    now = datetime.now(tz=UTC).strftime("%Y-%m-%d")
    print(f"## {tag} ({now})\n\n- {log}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
