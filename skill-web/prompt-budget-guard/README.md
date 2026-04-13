# prompt-budget-guard — Web Variant

This directory contains the **web variant** of the prompt-budget-guard skill,
designed to work in [claude.ai](https://claude.ai) with **Code execution turned
off**. Claude performs all computation mentally — no scripts, no shell, no
Python required.

---

## Web variant vs. full skill

| Capability | Web variant (`skill-web/`) | Full skill (`skills/`) |
|---|---|---|
| **Token counting** | Approximation: chars ÷ 4 | Exact count via `tiktoken` / `pbg` CLI |
| **Pricing data** | Hardcoded in `SKILL.md` (2026-04) | Loaded live from `core/pricing.toml` |
| **Compression** | Claude applies rules mentally | `pbg compress` script with 100+ patterns |
| **Pack scoring** | Claude scores keyword overlap manually | BM25 ranking via `pbg pack` |
| **Budget / Report** | Not available (requires SQLite) | Full persistence via `pbg budget` / `pbg report` |
| **Allowed tools** | None (no Bash, no file I/O) | `Bash Read Write` |
| **Context cost** | Lean — SKILL.md < 600 tokens | Full — includes examples and references |

---

## When to use each variant

**Use the web variant when:**
- You are working in claude.ai and Code execution is off.
- You want a quick rough estimate without installing anything.
- You are exploring the skill before committing to a full install.

**Use the full skill when:**
- You are in Claude Code (CLI or IDE extension).
- You need exact token counts (e.g., for billing verification).
- You want to pack dozens of files with real BM25 ranking.
- You need daily budget enforcement or spend reports.

---

## Install the full skill

```bash
curl -fsSL https://github.com/fasterapiweb/prompt-budget-guard/releases/latest/download/install-skill.sh | bash
```

See `skills/prompt-budget-guard/README.md` for all install methods.

---

## Accuracy note

The web variant uses **1 token ≈ 4 characters** (English prose). Real token
counts vary by model tokenizer and content type:

- English prose: ~4 chars/token (approximation is reliable)
- Code / symbols: ~2–3 chars/token (approximation under-counts by ~30–50 %)
- Non-Latin scripts: ~1–2 chars/token (approximation significantly under-counts)

For cost-sensitive decisions, use the full skill for an exact count.
