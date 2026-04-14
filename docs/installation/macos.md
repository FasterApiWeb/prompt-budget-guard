# Install on macOS

Supported: macOS 13 Ventura or newer, Apple Silicon (`arm64`). Intel macs can use the pip path.

## 1. One-line binary install (recommended)

```bash
curl -fsSL https://raw.githubusercontent.com/FasterApiWeb/prompt-budget-guard/main/install.sh | sh
```

The script downloads `pbg-macos-arm64` into `~/.local/bin/pbg`. If Gatekeeper complains, run:

```bash
xattr -d com.apple.quarantine ~/.local/bin/pbg
```

![macOS install terminal](../screenshots/install-macos.svg)

## 2. Homebrew

```bash
brew tap fasterapiweb/pbg
brew install prompt-budget-guard
```

The formula installs `pbg`, man pages, and shell completions for bash/zsh/fish.

## 3. pip (Python 3.11+)

```bash
python3 -m pip install --user prompt-budget-guard pbg-cli pbg-mcp
pbg install --all
```

## 4. From source (monorepo)

```bash
git clone https://github.com/FasterApiWeb/prompt-budget-guard.git
cd prompt-budget-guard
make install-all
```

## Launch at login (optional)

Create `~/Library/LaunchAgents/dev.pbg.mcp.plist` to run the MCP server in the background:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0">
  <dict>
    <key>Label</key><string>dev.pbg.mcp</string>
    <key>ProgramArguments</key>
    <array>
      <string>/Users/you/.local/bin/pbg</string>
      <string>serve</string>
      <string>--host</string><string>127.0.0.1</string>
      <string>--port</string><string>8765</string>
    </array>
    <key>RunAtLoad</key><true/>
    <key>KeepAlive</key><true/>
  </dict>
</plist>
```

Load with `launchctl load ~/Library/LaunchAgents/dev.pbg.mcp.plist`.

## Verify

```bash
pbg version
pbg estimate "Summarize the quarterly planning doc."
```

![Verify output](../screenshots/verify-macos.svg)

## Troubleshooting

- **Binary blocked by Gatekeeper** — run the `xattr` command above, or right-click → Open.
- **`zsh: command not found: pbg`** — add `export PATH="$HOME/.local/bin:$PATH"` to `~/.zshrc`.
- **Apple Silicon rosetta warning** — you installed the x86 wheel under Rosetta; reinstall with native Python.
