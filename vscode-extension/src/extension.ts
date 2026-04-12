/**
 * Prompt Budget Guard — VS Code extension entry point.
 */

import * as vscode from "vscode";

import { GutterDecorator } from "./gutterDecorator";
import { registerHoverProvider } from "./hoverProvider";
import { registerModelRecommenderCodeLens, registerRecommendModelCommand } from "./modelRecommender";
import { pbgExecSync, resolvePbgExecutable } from "./pbgClient";
import { openDashboardInSimpleBrowser, StatusBarController } from "./statusBar";
import { SessionWatcher } from "./sessionWatcher";

interface BudgetCheckJson {
  readonly pct_used: number;
  readonly remaining_usd: number;
  readonly over_budget: boolean;
  readonly used_tokens?: number;
  readonly limit_tokens?: number;
  readonly spend_usd_today?: number;
  readonly project?: string;
}

export function activate(context: vscode.ExtensionContext): void {
  const gutter = new GutterDecorator();
  context.subscriptions.push(gutter);

  let belowWarningSinceReset = true;
  let belowOverSinceReset = true;

  const runBudgetNotifications = (): void => {
    const cfg = vscode.workspace.getConfiguration("pbg");
    const pbgPath = resolvePbgExecutable(cfg.get<string>("executablePath"));
    const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
    const threshold = Number(cfg.get<number>("warningThreshold", 80)) || 80;

    const res = pbgExecSync(pbgPath, ["budget", "check", "--json"], { cwd });
    if (!res.ok) {
      return;
    }
    let data: BudgetCheckJson;
    try {
      data = JSON.parse(res.stdout) as BudgetCheckJson;
    } catch {
      return;
    }

    const pct = Number(data.pct_used) || 0;
    const over = Boolean(data.over_budget);
    const used = data.used_tokens ?? 0;
    const limit = data.limit_tokens ?? 0;
    const limUsd = Number(cfg.get<number>("dailyBudget", 0)) || 0;
    const spentUsd = Number(data.spend_usd_today) || 0;

    if (over && belowOverSinceReset) {
      belowOverSinceReset = false;
      const detail =
        limUsd > 0
          ? `pbg: over daily budget ($${spentUsd.toFixed(2)} / $${limUsd.toFixed(2)})`
          : `pbg: daily token budget exceeded (${used} / ${limit} tokens)`;
      void vscode.window
        .showErrorMessage(detail, "Open Dashboard", "Dismiss")
        .then((sel) => {
          if (sel === "Open Dashboard") {
            void vscode.commands.executeCommand("pbg.openDashboard");
          }
        });
      return;
    }
    if (!over) {
      belowOverSinceReset = true;
    }

    if (!over && pct > threshold && belowWarningSinceReset) {
      belowWarningSinceReset = false;
      const detail =
        limUsd > 0
          ? `pbg: ${pct.toFixed(0)}% of daily budget used ($${spentUsd.toFixed(2)} / $${limUsd.toFixed(2)})`
          : `pbg: ${pct.toFixed(0)}% of daily token budget used (${used} / ${limit} tokens)`;
      void vscode.window
        .showWarningMessage(detail, "Open Dashboard", "Dismiss")
        .then((sel) => {
          if (sel === "Open Dashboard") {
            void vscode.commands.executeCommand("pbg.openDashboard");
          }
        });
    }
    if (pct <= threshold * 0.95) {
      belowWarningSinceReset = true;
    }
  };

  const status = new StatusBarController(runBudgetNotifications);
  context.subscriptions.push(status);

  // Live session cost from ~/.claude/projects/**/*.jsonl
  const sessionWatcher = new SessionWatcher();
  context.subscriptions.push(sessionWatcher);
  context.subscriptions.push(
    sessionWatcher.onStatsUpdate((stats) => {
      status.setSessionStats(stats);
    }),
  );
  sessionWatcher.start();

  context.subscriptions.push(registerHoverProvider());

  context.subscriptions.push(registerRecommendModelCommand());
  context.subscriptions.push(...registerModelRecommenderCodeLens());

  context.subscriptions.push(
    vscode.commands.registerCommand("pbg.estimate", async () => {
      const editor = vscode.window.activeTextEditor;
      const cfg = vscode.workspace.getConfiguration("pbg");
      const pbgPath = resolvePbgExecutable(cfg.get<string>("executablePath"));
      const model = cfg.get<string>("model", "sonnet");
      const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;

      let text = editor?.document.getText(editor.selection);
      if (!text?.trim()) {
        text =
          (await vscode.window.showInputBox({
            prompt: "Text to estimate with pbg",
          })) ?? "";
      }
      if (!text.trim()) {
        void vscode.window.showInformationMessage("Nothing to estimate.");
        return;
      }

      const res = pbgExecSync(pbgPath, ["estimate", "--json", "--model", model, text], { cwd });
      if (!res.ok) {
        void vscode.window.showErrorMessage(`pbg estimate failed: ${res.error}`);
        return;
      }
      void vscode.window.showInformationMessage(res.stdout.trim());
      status.notifyEstimateRan();
    }),
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("pbg.openDashboard", async () => {
      await openDashboardInSimpleBrowser(context);
    }),
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("pbg.setBudget", async () => {
      const raw = await vscode.window.showInputBox({
        prompt: "Daily token limit (integer, 0 to clear)",
        validateInput: (v) => {
          if (!/^\d+$/.test(v.trim())) {
            return "Enter a non-negative integer";
          }
          return undefined;
        },
      });
      if (raw === undefined) {
        return;
      }
      const daily = raw.trim();
      const cfg = vscode.workspace.getConfiguration("pbg");
      const pbgPath = resolvePbgExecutable(cfg.get<string>("executablePath"));
      const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
      const res = pbgExecSync(pbgPath, ["budget", "set", "--daily", daily], { cwd });
      if (!res.ok) {
        void vscode.window.showErrorMessage(`pbg budget set failed: ${res.error}`);
        return;
      }
      void vscode.window.showInformationMessage(`Daily token budget set to ${daily}.`);
      status.notifyEstimateRan();
    }),
  );
}

export function deactivate(): void {
  /* disposables owned by context */
}
