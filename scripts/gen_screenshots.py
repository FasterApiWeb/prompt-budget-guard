#!/usr/bin/env python3
# ruff: noqa: E501
"""Generate placeholder SVG screenshots used throughout the MkDocs site.

These are deterministic, dependency-free SVGs that serve as visual anchors
until real screenshots are captured. They satisfy `mkdocs build --strict`
(which errors on missing image references) and keep the documentation self-
contained.

Usage:
    python scripts/gen_screenshots.py
"""

from __future__ import annotations

from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "screenshots"
OUT.mkdir(parents=True, exist_ok=True)


TERMINAL_TEMPLATE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 320" role="img" aria-label="{title}">
  <style>
    .bg {{ fill: #0f1220; }}
    .bar {{ fill: #1b1f33; }}
    .dot-r {{ fill: #ff5f56; }}
    .dot-y {{ fill: #ffbd2e; }}
    .dot-g {{ fill: #27c93f; }}
    .title {{ fill: #cfd2e3; font: 600 13px "SF Mono", "JetBrains Mono", monospace; }}
    .prompt {{ fill: #7ee787; font: 600 14px "SF Mono", "JetBrains Mono", monospace; }}
    .cmd {{ fill: #ffffff; font: 600 14px "SF Mono", "JetBrains Mono", monospace; }}
    .out {{ fill: #9fa5c0; font: 400 13px "SF Mono", "JetBrains Mono", monospace; }}
    .ok  {{ fill: #7ee787; font: 600 13px "SF Mono", "JetBrains Mono", monospace; }}
  </style>
  <rect class="bg" width="760" height="320" rx="10" ry="10"/>
  <rect class="bar" width="760" height="28" rx="10" ry="10"/>
  <circle class="dot-r" cx="16" cy="14" r="5"/>
  <circle class="dot-y" cx="32" cy="14" r="5"/>
  <circle class="dot-g" cx="48" cy="14" r="5"/>
  <text class="title" x="380" y="18" text-anchor="middle">{title}</text>
  {body}
</svg>
"""


def terminal(title: str, lines: list[tuple[str, str]]) -> str:
    body_parts: list[str] = []
    y = 60
    for kind, text in lines:
        cls = {"prompt": "prompt", "cmd": "cmd", "out": "out", "ok": "ok"}[kind]
        if kind == "prompt":
            body_parts.append(
                f'<text class="prompt" x="20" y="{y}">$</text>'
                f'<text class="{cls}" x="40" y="{y}">{text}</text>'.replace("<text ", "<text ", 1)
            )
            # Actually render the command after $ in white
            body_parts[-1] = (
                f'<text class="prompt" x="20" y="{y}">$</text>'
                f'<text class="cmd" x="40" y="{y}">{text}</text>'
            )
        else:
            body_parts.append(f'<text class="{cls}" x="20" y="{y}">{text}</text>')
        y += 22
    return TERMINAL_TEMPLATE.format(title=title, body="\n  ".join(body_parts))


PANEL_TEMPLATE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 320" role="img" aria-label="{title}">
  <style>
    .bg {{ fill: #13172b; }}
    .hdr {{ fill: #1f2442; }}
    .title {{ fill: #ffffff; font: 700 16px "Inter", sans-serif; }}
    .sub {{ fill: #9fa5c0; font: 400 13px "Inter", sans-serif; }}
    .chip {{ fill: #27c93f; }}
    .chip-t {{ fill: #0f1220; font: 700 11px "Inter", sans-serif; }}
    .row {{ fill: #9fa5c0; font: 500 13px "Inter", sans-serif; }}
    .val {{ fill: #ffffff; font: 700 13px "Inter", sans-serif; }}
    .bar {{ fill: #3347ff; }}
    .bar-bg {{ fill: #2a2f4c; }}
  </style>
  <rect class="bg" width="760" height="320" rx="10" ry="10"/>
  <rect class="hdr" width="760" height="56" rx="10" ry="10"/>
  <text class="title" x="20" y="34">{title}</text>
  <text class="sub" x="20" y="50">{subtitle}</text>
  {body}
</svg>
"""


def panel(title: str, subtitle: str, rows: list[tuple[str, str, int]]) -> str:
    body_parts: list[str] = []
    y = 96
    for label, value, pct in rows:
        body_parts.append(f'<text class="row" x="20" y="{y}">{label}</text>')
        body_parts.append(f'<text class="val" x="740" y="{y}" text-anchor="end">{value}</text>')
        body_parts.append(
            f'<rect class="bar-bg" x="20" y="{y + 6}" width="720" height="6" rx="3"/>'
        )
        body_parts.append(
            f'<rect class="bar" x="20" y="{y + 6}" width="{int(720 * pct / 100)}" height="6" rx="3"/>'
        )
        y += 40
    return PANEL_TEMPLATE.format(title=title, subtitle=subtitle, body="\n  ".join(body_parts))


SCREENSHOTS: dict[str, str] = {
    # install / verify
    "install-oneliner.svg": terminal(
        "install — all platforms",
        [
            (
                "prompt",
                "curl -fsSL https://raw.githubusercontent.com/FasterApiWeb/prompt-budget-guard/main/install.sh | sh",
            ),
            ("out", "Downloading pbg-linux-amd64 ..."),
            ("out", "Installed to /home/you/.local/bin/pbg"),
            ("ok", "Verify: pbg version"),
        ],
    ),
    "install-linux.svg": terminal(
        "ubuntu 22.04 — install",
        [
            ("prompt", "curl -fsSL .../install.sh | sh"),
            ("out", "Detected linux-amd64"),
            ("out", "Downloading pbg-linux-amd64 ..."),
            ("ok", "Installed to /home/you/.local/bin/pbg"),
        ],
    ),
    "install-macos.svg": terminal(
        "macOS 14 — install",
        [
            ("prompt", "curl -fsSL .../install.sh | sh"),
            ("out", "Detected macos-arm64"),
            ("out", "Downloading pbg-macos-arm64 ..."),
            ("ok", "Installed to /Users/you/.local/bin/pbg"),
        ],
    ),
    "install-windows.svg": terminal(
        "PowerShell — install",
        [
            ("prompt", "iwr -useb .../install.ps1 | iex"),
            ("out", "Detected windows-amd64"),
            ("out", "Downloading pbg-windows-amd64.exe ..."),
            ("ok", "Installed to C:\\Users\\you\\bin\\pbg.exe"),
        ],
    ),
    "verify-linux.svg": terminal(
        "verify",
        [
            ("prompt", "pbg version"),
            ("out", "prompt-budget-guard 0.3.0  (core 0.3.0 · cli 0.3.0 · mcp 0.3.0)"),
            ("prompt", "pbg estimate 'Write a haiku' --compare"),
            ("out", "haiku:  12 tok  $0.000010"),
            ("out", "sonnet: 12 tok  $0.000036"),
            ("out", "opus:   12 tok  $0.000180"),
        ],
    ),
    "verify-macos.svg": terminal(
        "verify",
        [
            ("prompt", "pbg version"),
            ("out", "prompt-budget-guard 0.3.0"),
            ("prompt", "pbg estimate 'Summarize the quarterly planning doc.'"),
            ("out", "tokens=9  cost=$0.000054  model=claude-sonnet-4-6"),
        ],
    ),
    "verify-windows.svg": terminal(
        "verify",
        [
            ("prompt", "pbg version"),
            ("out", "prompt-budget-guard 0.3.0"),
            ("prompt", "pbg estimate 'Draft a release note for v0.3.'"),
            ("out", "tokens=10  cost=$0.000060  model=claude-sonnet-4-6"),
        ],
    ),
    # tutorial — cli
    "tutorial-cli-01-version.svg": terminal(
        "tutorial 1 — pbg version",
        [
            ("prompt", "pbg version"),
            ("out", "prompt-budget-guard 0.3.0"),
            ("out", "core 0.3.0 · cli 0.3.0 · mcp 0.3.0"),
        ],
    ),
    "tutorial-cli-02-estimate.svg": terminal(
        "tutorial 2 — estimate",
        [
            ("prompt", "pbg estimate 'Summarize the attached logs for execs.' --model sonnet"),
            ("out", "model=claude-sonnet-4-6  tokens=37  encoding=cl100k_base"),
            ("out", "cost (est.)=$0.0002  context=200000"),
            ("ok", "░░░░░░░░░░░░░░░░░░░░░░░░ 0.0%"),
        ],
    ),
    "tutorial-cli-03-compare.svg": terminal(
        "tutorial 3 — compare",
        [
            ("prompt", 'pbg estimate "$(cat docs/quickstart.md)" --compare'),
            ("out", "model         tokens    input $    output $   total $"),
            ("out", "haiku-4.5        842    $0.00067   $0.00337   $0.00404"),
            ("out", "sonnet-4.6       842    $0.00253   $0.01263   $0.01516"),
            ("out", "opus-4.6         842    $0.01263   $0.06315   $0.07578"),
        ],
    ),
    "tutorial-cli-04-compress.svg": terminal(
        "tutorial 4 — compress",
        [
            ("prompt", 'pbg compress "$(cat docs/quickstart.md)" > q.md'),
            ("out", "before: 4800 tok"),
            ("out", "after:  2412 tok"),
            ("ok", "savings: 49.75%"),
        ],
    ),
    "tutorial-cli-05-pack.svg": terminal(
        "tutorial 5 — pack",
        [
            ("prompt", "pbg pack 'core/src/**/*.py' --budget 8000 --query 'budget enforcement'"),
            ("out", "included: core/src/prompt_budget_guard/tracker.py"),
            ("out", "included: core/src/prompt_budget_guard/budget.py"),
            ("out", "included: core/src/prompt_budget_guard/estimator.py"),
            ("ok", "total: 7 812 tok (97.6% of budget)"),
        ],
    ),
    "tutorial-cli-06-budget.svg": terminal(
        "tutorial 6 — budget",
        [
            ("prompt", "pbg budget set --daily 100000 --project api"),
            ("out", "Set daily token budget for project 'api': 100000"),
            ("prompt", "pbg budget check --project api"),
            ("ok", "OK: 4.81% used (4810 / 100000)"),
        ],
    ),
    "tutorial-cli-07-dashboard.svg": panel(
        "pbg dashboard — today",
        "records=14 · tokens=48 210 · cost=$0.38",
        [
            ("api", "$0.22 / $1.00", 22),
            ("docs", "$0.09 / $0.30", 30),
            ("prototype", "$0.07 / $0.10", 70),
        ],
    ),
    # tutorial — vscode
    "tutorial-vscode-02-install.svg": panel(
        "VS Code Marketplace",
        "Prompt Budget Guard · 0.3.0 · FasterApiWeb",
        [("downloads", "12 480", 48), ("rating", "4.8 / 5", 96), ("size", "284 kB", 8)],
    ),
    "tutorial-vscode-03-gutter.svg": panel(
        "demo.py",
        "pbg gutter — inline token cost",
        [
            ('line 3  user_prompt = """', "842 tok  $0.0024", 35),
            ("line 4  I would like you to please review ...", "filler detected", 55),
            ('line 8  """', "compress to save ~48%", 48),
        ],
    ),
    "tutorial-vscode-04-hover.svg": panel(
        "hover — model comparison",
        "user_prompt (842 tok)",
        [
            ("haiku-4.5", "$0.00404", 5),
            ("sonnet-4.6", "$0.01516", 18),
            ("opus-4.6", "$0.07578", 90),
        ],
    ),
    "tutorial-vscode-05-statusbar.svg": panel(
        "status bar",
        "pbg: $1.18 / $5.00  ·  click to open dashboard",
        [("today", "$1.18", 24), ("this week", "$4.92", 50), ("this month", "$18.40", 62)],
    ),
    "tutorial-vscode-06-alert.svg": panel(
        "pbg warning",
        "this prompt would push you to 82% of today's budget",
        [("current spend", "$4.10 / $5.00", 82), ("this prompt", "+$0.05", 1)],
    ),
    # tutorial — mcp
    "tutorial-mcp-02-install.svg": terminal(
        "pbg install --claude-code",
        [
            ("prompt", "pbg install --claude-code"),
            ("out", "Wrote MCP server entry to ~/.claude/mcp.json"),
            ("ok", "Restart Claude Code to activate."),
        ],
    ),
    "tutorial-mcp-03-connected.svg": panel(
        "Claude Code — MCP servers",
        "settings > mcp",
        [
            ("pbg", "connected", 100),
            ("filesystem", "connected", 100),
            ("github", "disconnected", 0),
        ],
    ),
    "tutorial-mcp-04-tools.svg": panel(
        "Claude Code — tool calls",
        "current session",
        [
            ("estimate_tokens_tool", "3 calls", 30),
            ("pack_context_tool", "1 call", 10),
            ("check_budget_tool", "5 calls", 50),
        ],
    ),
    # tutorial — claude.ai
    "tutorial-claudeai-01-release.svg": panel(
        "GitHub Releases",
        "prompt-budget-guard v0.3.0",
        [
            ("prompt-budget-guard.zip", "41 kB", 10),
            ("pbg-linux-amd64", "12 MB", 30),
            ("pbg-macos-arm64", "11 MB", 28),
        ],
    ),
    "tutorial-claudeai-02-capabilities.svg": panel(
        "claude.ai — capabilities",
        "code execution & file creation",
        [("code execution", "ON", 100), ("file creation", "ON", 100), ("skills", "ON", 100)],
    ),
    "tutorial-claudeai-03-upload.svg": panel(
        "create skill",
        "upload prompt-budget-guard.zip",
        [("parsing", "done", 100), ("validating", "done", 100), ("installing", "done", 100)],
    ),
    "tutorial-claudeai-04-menu.svg": panel(
        "/pbg command menu",
        "7 commands",
        [
            ("/estimate", "tokens + cost", 100),
            ("/pack", "files → budget", 100),
            ("/compress", "filler + dedupe", 100),
        ],
    ),
    # features
    "feature-caveman-vscode.svg": panel(
        "pbg: Caveman this prompt",
        "output cost control",
        [
            ("input", "37 tok · $0.0001", 4),
            ("output (default)", "640 tok · $0.0096", 48),
            ("output (caveman)", "312 tok · $0.0047", 22),
        ],
    ),
    "feature-graph-vscode.svg": panel(
        "pbg: Review this PR",
        "7 files · 3 high findings",
        [
            ("src/auth/session.py:142", "high", 95),
            ("src/auth/jwt.py:88", "high", 90),
            ("src/web/login.py:34", "medium", 55),
        ],
    ),
    "feature-multi-project.svg": panel(
        "pbg dashboard — all projects",
        "today",
        [
            ("api", "$0.22 / $1.00", 22),
            ("docs", "$0.09 / $0.30", 30),
            ("prototype", "$0.07 / $0.10", 70),
        ],
    ),
    # benchmarks
    "benchmark-savings.svg": panel(
        "savings benchmark",
        "avg 63.95% (gate ≥ 35%)",
        [
            ("code review (pack+compress)", "42.02%", 42),
            ("verbose system prompt", "47.10%", 47),
            ("multi-file pack", "80.00%", 80),
            ("repeated system dedup", "86.69%", 87),
        ],
    ),
    "benchmark-latency.svg": panel(
        "latency benchmark",
        "median ms per op",
        [
            ("estimate (1 kB)", "0.8 ms", 1),
            ("estimate (100 kB)", "18.4 ms", 18),
            ("pack (12 files)", "91.2 ms", 91),
            ("review_graph.build", "312.0 ms", 100),
        ],
    ),
    # docker
    "docker-mcp.svg": terminal(
        "docker run pbg serve",
        [
            (
                "prompt",
                "docker run --rm -p 8765:8765 ghcr.io/fasterapiweb/prompt-budget-guard serve",
            ),
            ("out", "pbg serve listening on 0.0.0.0:8765"),
            ("ok", "MCP ready · 9 tools registered"),
        ],
    ),
}


def main() -> None:
    for name, content in SCREENSHOTS.items():
        (OUT / name).write_text(content)
    print(f"wrote {len(SCREENSHOTS)} screenshots to {OUT}")


if __name__ == "__main__":
    main()
