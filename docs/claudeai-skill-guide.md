# Uploading prompt-budget-guard to claude.ai

This guide walks you through installing the `prompt-budget-guard` skill on
claude.ai (web or mobile).  No coding or command-line experience required.

---

## Step 1 — Prerequisites

Before you start, confirm the following:

**Plan requirement**
You need a Claude **Pro**, **Max**, **Team**, or **Enterprise** plan.  The
Skills feature is not available on the free tier.

**Enable Code execution**

> *Screenshot: Settings panel with "Capabilities" section open and "Code
> execution and file creation" toggle highlighted in the ON position.*

1. Click your profile icon (top-right corner of claude.ai).
2. Select **Settings**.
3. Open the **Capabilities** tab.
4. Find **Code execution and file creation** and switch the toggle **ON**.
5. Click **Save** if prompted.

> **Why is this needed?** Skills run inside a sandboxed code-execution
> environment.  Without this capability enabled, the Skills section will not
> appear in your settings.

---

## Step 2 — Download the skill

> *Screenshot: GitHub Releases page for prompt-budget-guard, with the latest
> release expanded and `prompt-budget-guard.zip` highlighted in the Assets
> list.*

1. Open your browser and go to:
   `github.com/tirth8205/prompt-budget-guard/releases`
2. Click the **latest release** at the top of the list.
3. Under **Assets**, click **`prompt-budget-guard.zip`** to download it.
4. Save the file somewhere you can find it (e.g. your Downloads folder).

> **Important:** Do **not** unzip the file.  Claude.ai expects the original
> `.zip` archive and will handle extraction automatically.

---

## Step 3 — Upload the skill

> *Screenshot: Settings > Customize > Skills panel with the "+" button
> highlighted and a "Create skill" option visible in the dropdown.*

1. Return to claude.ai and open **Settings**.
2. Go to **Customize** → **Skills**.
3. Click the **+** button (top-right of the Skills panel).
4. Select **Create skill** from the dropdown.

> *Screenshot: "Create skill" upload dialog with a file picker area and a
> progress bar showing "Processing…".*

5. In the upload dialog, click **Choose file** (or drag the zip onto the
   upload area) and select `prompt-budget-guard.zip`.
6. Click **Upload**.
7. Wait **10–30 seconds** while claude.ai processes the skill.  A progress
   indicator will appear during this time.
8. When processing is complete, you will see `prompt-budget-guard` listed in
   your Skills panel.

---

## Step 4 — Enable the skill

> *Screenshot: Skills list with "prompt-budget-guard" visible, its toggle
> switched ON, and a green dot next to the skill name.*

1. Locate **prompt-budget-guard** in the Skills list.
2. Click the toggle to switch it **ON**.
3. The skill name will show a **green dot** on the left when it is active.

---

## Step 5 — Verify the installation

> *Screenshot: A new claude.ai chat window with "/pbg" typed in the message
> box and a skill menu appearing above the input field showing 6 command
> options.*

1. Start a **new chat** (click the pencil/compose icon or select "New chat").
2. Type `/pbg` in the message box.
3. You should see a **skill menu** pop up listing 6 commands:

   | Command | Description |
   |---|---|
   | `/estimate` | Estimate token count and cost for a prompt |
   | `/budget` | Set a spending budget for a session |
   | `/compress` | Compress a prompt to reduce token usage |
   | `/pack` | Pack files into a token budget |
   | `/compare` | Compare cost across models |
   | `/report` | Show a session cost summary |

If the menu appears, the skill is installed and active.

---

## Step 6 — Run a quick test

> *Screenshot: Chat showing `/estimate "Hello world, please help me write a
> Python script"` as the user message and a cost table as Claude's response,
> with columns for model, tokens, input cost, output cost, and total.*

Type the following in the chat and press **Enter**:

```
/estimate "Hello world, please help me write a Python script"
```

Claude will respond with a **token count and cost table** that looks similar
to this:

| Model | Tokens | Input cost | Est. output cost | Total |
|---|---|---|---|---|
| Haiku 4.5 | 14 | $0.000001 | $0.000005 | ~$0.000006 |
| Sonnet 4.6 | 14 | $0.000042 | $0.000210 | ~$0.000252 |
| Opus 4.6 | 14 | $0.000210 | $0.001050 | ~$0.001260 |

Exact numbers will vary with model pricing.  If you see a table like this,
everything is working correctly.

---

## Troubleshooting

### Skill not appearing after upload

- Make sure **Code execution and file creation** is enabled in
  **Settings → Capabilities**.  This toggle must be ON before the Skills
  section becomes available.
- Try refreshing the page and navigating back to **Settings → Customize →
  Skills**.

### `/pbg` is not recognised in chat

- Go to **Settings → Customize → Skills**, toggle `prompt-budget-guard`
  **OFF**, wait a few seconds, then toggle it back **ON**.
- Refresh the page and open a fresh chat.
- If the problem persists, try re-uploading the zip file using the steps in
  Step 3.

### The estimate seems wrong or uses outdated prices

The skill stores model pricing in an internal `pricing.toml` file.  Prices
may drift as Anthropic updates its rate card.

To get the latest prices:

1. Go to `github.com/tirth8205/prompt-budget-guard/releases`.
2. Download the newest `prompt-budget-guard.zip`.
3. Re-upload it following Step 3 (the new version will replace the old one).

### Upload fails or times out

- Check your internet connection.
- Make sure you are uploading the original `.zip` file and have not
  accidentally unzipped or renamed it.
- Try a different browser or disable browser extensions that may intercept
  file uploads.

---

## What's next?

| Guide | Where to find it |
|---|---|
| Full command reference | `docs/cli-reference.md` |
| Using pbg in the Claude API | `docs/api-skill-guide.md` |
| Claude Projects integration | `docs/claude-projects-template.md` |
| MCP server setup | `docs/mcp-reference.md` |
