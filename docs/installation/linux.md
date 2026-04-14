# Install on Linux

Supported: Ubuntu 20.04+, Debian 11+, Fedora 38+, Arch, and any glibc 2.31+ distro on `x86_64`.

## 1. One-line binary install (recommended)

```bash
curl -fsSL https://raw.githubusercontent.com/FasterApiWeb/prompt-budget-guard/main/install.sh | sh
```

The script downloads `pbg-linux-amd64` to `~/.local/bin/pbg`. Make sure `~/.local/bin` is on your `PATH`:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
source ~/.bashrc
```

![Linux install terminal](../screenshots/install-linux.svg)

## 2. pip (Python 3.11+)

```bash
python3 -m pip install --user prompt-budget-guard pbg-cli pbg-mcp
pbg install --all
```

`pbg install --all` wires the CLI, VS Code extension, and Claude Code MCP when they are present on your system.

## 3. From source (monorepo)

```bash
git clone https://github.com/FasterApiWeb/prompt-budget-guard.git
cd prompt-budget-guard
make install-all
```

## 4. Systemd unit (optional MCP server)

Create `~/.config/systemd/user/pbg-mcp.service`:

```ini
[Unit]
Description=Prompt Budget Guard MCP server
After=network.target

[Service]
ExecStart=%h/.local/bin/pbg serve --host 127.0.0.1 --port 8765
Restart=on-failure

[Install]
WantedBy=default.target
```

Then:

```bash
systemctl --user daemon-reload
systemctl --user enable --now pbg-mcp.service
```

## Verify

```bash
pbg version
pbg estimate "Write a haiku about budgets." --compare
```

![Verify output](../screenshots/verify-linux.svg)

## Troubleshooting

- **`pbg: command not found`** — make sure `~/.local/bin` is on `PATH`.
- **`GLIBC_2.34 not found`** — use the pip path instead of the binary.
- **`pbg install --vscode` can't find VS Code** — install the CLI launcher (`code`) from VS Code's **Shell Command: Install 'code' command in PATH**.
