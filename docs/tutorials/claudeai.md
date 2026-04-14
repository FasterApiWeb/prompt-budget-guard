# Tutorial — Claude.ai Skill

Upload the pbg skill bundle to claude.ai in four minutes.

## Step 1 — Grab the latest skill zip

Download `prompt-budget-guard.zip` from the [latest release](https://github.com/FasterApiWeb/prompt-budget-guard/releases/latest).

![Step 1 — release assets](../screenshots/tutorial-claudeai-01-release.svg)

## Step 2 — Enable code execution in Claude.ai

1. Visit [claude.ai/settings/capabilities](https://claude.ai/settings/capabilities).
2. Toggle **Code execution and file creation** to ON.

![Step 2 — capabilities](../screenshots/tutorial-claudeai-02-capabilities.svg)

## Step 3 — Upload the skill

1. Visit [claude.ai/settings/customize](https://claude.ai/settings/customize).
2. Click **Skills → +** → **Create skill**.
3. Upload the zip and wait 10–30 seconds for processing.
4. Toggle the **prompt-budget-guard** skill **ON**.

![Step 3 — upload skill](../screenshots/tutorial-claudeai-03-upload.svg)

## Step 4 — Trigger it

Open a new chat and type:

> /pbg

You should see a command menu with `/estimate`, `/pack`, `/compress`, `/recommend`, `/budget`, `/report`.

![Step 4 — command menu](../screenshots/tutorial-claudeai-04-menu.svg)

Or use natural-language triggers:

> How many tokens is this prompt? Compress it, then estimate again.

The skill runs the full pipeline and shows before/after costs.

Full walkthrough: [Claude.ai skill guide](../claudeai-skill-guide.md).
