# Installation

Prompt Budget Guard (pbg) ships as a **single cross-platform download** plus optional package-manager paths. Pick the path that matches your platform — all of them leave you with the same `pbg` command.

## Quick install (all platforms)

The installer auto-detects your OS and architecture, downloads the right binary from GitHub Releases, and places `pbg` on your `PATH`.

```bash
curl -fsSL https://raw.githubusercontent.com/FasterApiWeb/prompt-budget-guard/main/install.sh | sh
```

Windows PowerShell users: see [Windows](windows.md).

![Single-command install](../screenshots/install-oneliner.svg)

## Per-platform guides

- [Linux](linux.md) — binary, pip, apt notes
- [macOS](macos.md) — binary, Homebrew, pip
- [Windows](windows.md) — binary, PowerShell, pip on Python 3.11+
- [Docker](docker.md) — container image for CI and air-gapped servers
- [From source](from-source.md) — monorepo checkout with `make install-all`

## Verify the install

```bash
pbg version
pbg estimate "Hello, world" --model sonnet
```

You should see a token count and a tiny cost. If not, visit [Troubleshooting](troubleshooting.md).

## Uninstall

| Path        | Command                                                |
| ----------- | ------------------------------------------------------ |
| Binary      | `rm "$(command -v pbg)"`                               |
| pip         | `pip uninstall prompt-budget-guard pbg-cli pbg-mcp`    |
| Homebrew    | `brew uninstall prompt-budget-guard`                   |
| Source      | `cd prompt-budget-guard && make clean && pip uninstall prompt-budget-guard pbg-cli pbg-mcp` |
