# Troubleshooting installs

| Symptom                                          | Likely cause                               | Fix                                                                        |
| ------------------------------------------------ | ------------------------------------------ | -------------------------------------------------------------------------- |
| `pbg: command not found`                         | Install dir not on `PATH`                  | `export PATH="$HOME/.local/bin:$PATH"` (add to shell rc)                   |
| `ImportError: cannot import name 'tiktoken'`     | pip install skipped extras                 | `pip install 'prompt-budget-guard[tokenizers]'`                            |
| `PBG_DB locked`                                  | Two pbg processes writing concurrently     | Close other terminal; or set `PBG_DB=~/pbg.db` to isolate                  |
| VS Code gutter never appears                     | `pbg` not on PATH inside VS Code            | Restart VS Code after modifying shell rc; or set `pbg.binaryPath`          |
| `pbg install --claude-code` does nothing         | Claude Code CLI not installed               | Install Claude Code first, then re-run                                     |
| Windows SmartScreen blocks binary                | Unsigned self-signed dev certificate       | Click **More info → Run anyway**, or use pip                               |
| macOS "cannot be opened because..."              | Gatekeeper quarantine                      | `xattr -d com.apple.quarantine ~/.local/bin/pbg`                           |
| `ModuleNotFoundError: prompt_budget_guard`       | Mixed venvs (pip vs system python)          | Ensure `which python` and `which pbg` use the same prefix                  |
| `pbg pack` returns 0 files                       | Glob didn't match; or all filtered by budget| Add `-v`; reduce budget; confirm files exist relative to CWD               |

Still stuck? Open an issue with:

```bash
pbg version --verbose
python -V
uname -a
```
