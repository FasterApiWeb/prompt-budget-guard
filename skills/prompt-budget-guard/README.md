# prompt-budget-guard skill for Claude Code

Token-cost intelligence for every Claude prompt — estimate, compress, pack, and track spend without leaving your editor.

## What it does

| Capability | Description |
|---|---|
| **Estimate** | Counts tokens and shows cost across Haiku / Sonnet / Opus before you send |
| **Pack** | BM25-ranks your files and fills a token budget greedily — most-relevant files first |
| **Compress** | Strips filler, deduplicates instructions, and merges redundant bullets (up to ~63 % savings) |
| **Recommend** | Analyses task complexity and suggests the cheapest model that can handle it |
| **Budget** | Sets a daily token cap stored in local SQLite — exits with code 1 when breached |
| **Report** | Prints a cost-summary table (today / week / month) with budget-vs-actual status |

Claude auto-loads this skill when you mention: _tokens, cost, estimate, compress, pack files, context window, budget, how much will this cost, trim my prompt_.

---

## Install methods

### 1. One-line installer (recommended)

```bash
curl -fsSL https://github.com/fasterapiweb/prompt-budget-guard/releases/latest/download/install-skill.sh | bash
```

### 2. Project-scoped install (shares via git)

```bash
curl -fsSL https://github.com/fasterapiweb/prompt-budget-guard/releases/latest/download/install-skill.sh | bash -s -- --project
```

Installs to `.claude/skills/prompt-budget-guard/` in the current directory. Commit `.claude/` to share with your team.

### 3. Manual download from GitHub Releases

1. Go to [Releases](https://github.com/fasterapiweb/prompt-budget-guard/releases/latest) and download `prompt-budget-guard.zip`.
2. Verify the checksum: `sha256sum -c prompt-budget-guard.zip.sha256`
3. Extract and copy:
   ```bash
   unzip prompt-budget-guard.zip
   mkdir -p ~/.claude/skills
   cp -r skills/prompt-budget-guard ~/.claude/skills/
   ```

### 4. Clone and copy

```bash
git clone https://github.com/fasterapiweb/prompt-budget-guard.git /tmp/pbg
mkdir -p ~/.claude/skills
cp -r /tmp/pbg/skills/prompt-budget-guard ~/.claude/skills/
```

---

## Commands

### `/estimate <prompt>`

Show token count and cost across all models before sending.

```
pbg estimate "Summarise this codebase and suggest refactors"

Tokens : 312
Model         Input cost   Output cost  Window used
Haiku 4.5     $0.000250    $0.001248    0.16 %
Sonnet 4.6    $0.000936    $0.004680    0.16 %
Opus 4.6      $0.004680    $0.023400    0.16 %
```

---

### `/pack <files> --budget <n>`

Rank files by relevance and fill a token budget.

```
pbg pack src/**/*.py --budget 40000 --query "authentication middleware"

Packed 7 / 12 files  (38 412 / 40 000 tokens used)
  auth/middleware.py     4 201 tokens  [score 0.94]
  auth/jwt.py            3 880 tokens  [score 0.91]
Excluded (budget exceeded):
  auth/tests.py         12 300 tokens
```

---

### `/compress <prompt>`

Strip filler and deduplicate instructions to shrink prompts.

```
pbg compress "In order to understand the problem, please note that as
mentioned above we need to deduplicate repeated instructions to save tokens."

Original : 38 tokens
Compressed: 14 tokens  (-63 %)
Output   : "Deduplicate repeated instructions across turns to save tokens."
```

---

### `/recommend <task>`

Pick the cheapest model capable of handling your task.

```
pbg recommend "extract the top 5 keywords from a product review"

Complexity : low
Recommended: claude-haiku-4-5
Rationale  : Keyword extraction is pattern-matching; Haiku handles it
             reliably at ~19x lower cost than Opus.
Typical cost (512 in / 128 out): $0.000922
```

---

### `/budget --daily <n>`

Set a daily token cap (stored in local SQLite — no cloud required).

```
pbg budget set --daily 500000

Daily budget set: 500 000 tokens
Today's usage   : 124 300 / 500 000 tokens (24.9 %)
```

---

### `/report [--week]`

Cost-summary table with budget-vs-actual status. Exits code 1 if over budget.

```
pbg report --week

Date        Tokens      Cost       Budget     Status
2026-04-12  312 400     $1.24      500 000    OK
2026-04-11  487 200     $1.95      500 000    OK
2026-04-10  551 800     $2.21      500 000    OVER BUDGET
```

---

## Verify install

After install, restart Claude Code then run:

```
/pbg
```

Claude will confirm the skill is loaded and show the available commands.

---

## Uninstall

```bash
rm -rf ~/.claude/skills/prompt-budget-guard   # global
rm -rf .claude/skills/prompt-budget-guard     # project
```
