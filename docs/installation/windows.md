# Install on Windows

Supported: Windows 10 21H2+ and Windows 11, `x86_64`. Both PowerShell and WSL2 are supported.

## 1. PowerShell one-liner (recommended)

Open **Windows PowerShell** (not "Windows PowerShell ISE") and run:

```powershell
iwr -useb https://raw.githubusercontent.com/FasterApiWeb/prompt-budget-guard/main/install.ps1 | iex
```

The script downloads `pbg-windows-amd64.exe` to `%USERPROFILE%\bin\pbg.exe` and adds that folder to the user `PATH`.

![Windows PowerShell install](../screenshots/install-windows.svg)

## 2. WSL2 / Git Bash

From inside WSL2 or Git Bash, use the Linux instructions:

```bash
curl -fsSL https://raw.githubusercontent.com/FasterApiWeb/prompt-budget-guard/main/install.sh | sh
```

## 3. pip (Python 3.11+)

```powershell
py -m pip install --user prompt-budget-guard pbg-cli pbg-mcp
pbg install --all
```

If `pbg` is not found after install, add the Python scripts directory to `PATH`:

```powershell
$scripts = py -c "import sysconfig; print(sysconfig.get_path('scripts'))"
setx PATH "$env:PATH;$scripts"
```

## 4. From source (monorepo)

```powershell
git clone https://github.com/FasterApiWeb/prompt-budget-guard.git
cd prompt-budget-guard
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".\core[dev]" -e ".\cli" -e ".\mcp"
```

## Windows Terminal integration

Add a **Prompt Budget Guard** profile to `settings.json`:

```json
{
  "name": "pbg",
  "commandline": "pbg dashboard --host 127.0.0.1 --port 8787",
  "icon": "%USERPROFILE%\\bin\\pbg.ico"
}
```

## Verify

```powershell
pbg version
pbg estimate "Draft a release note for v0.3."
```

![Verify output](../screenshots/verify-windows.svg)

## Troubleshooting

- **Execution policy blocks install script** — run `Set-ExecutionPolicy -Scope Process Bypass` in the same session.
- **`pbg` not found after pip install** — close and reopen the terminal, or run `refreshenv` if you use Chocolatey.
- **SmartScreen warning on first run** — click **More info → Run anyway**. The binary is signed with a self-signed dev certificate; a full EV signature is on the roadmap.
