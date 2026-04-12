/**
 * Live spend in the status bar (via ``pbg report --today --json``).
 */

import { spawn } from "node:child_process";
import * as fs from "node:fs";
import * as net from "node:net";
import * as path from "node:path";

import * as vscode from "vscode";

import { pbgExecSync, resolvePbgExecutable } from "./pbgClient";
import type { SessionStats } from "./sessionWatcher";

const POLL_MS = 60_000;

interface ReportJson {
  readonly spend_usd: number;
  readonly daily_limit_usd?: number;
  readonly daily_token_budget?: number;
  readonly has_daily_budget?: boolean;
}

function pickFreePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.listen(0, "127.0.0.1", () => {
      const addr = s.address();
      s.close(() => {
        if (addr && typeof addr === "object") {
          resolve(addr.port);
        } else {
          reject(new Error("Could not allocate port"));
        }
      });
    });
    s.on("error", reject);
  });
}

export class StatusBarController implements vscode.Disposable {
  private readonly item: vscode.StatusBarItem;
  private readonly disposables: vscode.Disposable[] = [];
  private interval: NodeJS.Timeout | undefined;
  // Cached values so _render() can update the bar without a subprocess call
  private _lastSpend = 0;
  private _lastDenomUsd = 0;
  private _sessionStats: SessionStats | null = null;

  constructor(private readonly onAfterRefresh: () => void) {
    this.item = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
    this.item.command = "pbg.openDashboard";
    this.item.tooltip = "Prompt Budget Guard — click to open dashboard";
    this.disposables.push(this.item);

    this.disposables.push(
      vscode.workspace.onDidChangeConfiguration((e) => {
        if (e.affectsConfiguration("pbg")) {
          void this.refresh();
        }
      }),
    );

    void this.refresh();
    this.interval = setInterval(() => {
      void this.refresh();
    }, POLL_MS);
  }

  dispose(): void {
    if (this.interval) {
      clearInterval(this.interval);
      this.interval = undefined;
    }
    this.item.dispose();
    for (const d of this.disposables) {
      d.dispose();
    }
  }

  /** Call after ``pbg.estimate`` so the bar reflects any new usage. */
  notifyEstimateRan(): void {
    void this.refresh();
  }

  /**
   * Push the latest live-session stats from SessionWatcher.
   * Immediately re-renders the status bar text with cached daily totals —
   * no subprocess is spawned.
   */
  setSessionStats(stats: SessionStats | null): void {
    this._sessionStats = stats;
    this._render();
  }

  private async refresh(): Promise<void> {
    const cfg = vscode.workspace.getConfiguration("pbg");
    const pbgPath = resolvePbgExecutable(cfg.get<string>("executablePath"));
    const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
    const rawCap = cfg.get<number>("dailyBudget", 5);
    const configUsdCap = rawCap > 0 ? Number(rawCap) || 0 : 0;

    const res = pbgExecSync(pbgPath, ["report", "--today", "--json"], { cwd });
    let spend = 0;
    let denomUsd = configUsdCap;
    if (res.ok) {
      try {
        const data = JSON.parse(res.stdout) as ReportJson;
        spend = Number(data.spend_usd) || 0;
        const fromDb = Number(data.daily_limit_usd) || 0;
        denomUsd = Math.max(denomUsd, fromDb);
      } catch {
        spend = 0;
      }
    }

    this._lastSpend = spend;
    this._lastDenomUsd = denomUsd;
    this._render();
    this.onAfterRefresh();
  }

  private _render(): void {
    const spend = this._lastSpend;
    const denomUsd = this._lastDenomUsd;
    const session = this._sessionStats;

    const spendStr = spend.toFixed(2);

    if (session !== null) {
      const sessionStr = session.costUsd.toFixed(2);
      if (denomUsd > 0) {
        this.item.text =
          `[pbg] session: $${sessionStr} | today: $${spendStr} / $${denomUsd.toFixed(2)}`;
      } else {
        this.item.text = `[pbg] session: $${sessionStr} | today: $${spendStr}`;
      }
    } else if (denomUsd > 0) {
      this.item.text = `pbg: $${spendStr} / $${denomUsd.toFixed(2)}`;
    } else {
      this.item.text = `pbg: $${spendStr} today`;
    }

    if (denomUsd > 0) {
      const ratio = spend / denomUsd;
      if (ratio >= 0.8) {
        this.item.color = new vscode.ThemeColor("statusBarItem.errorForeground");
      } else if (ratio >= 0.5) {
        this.item.color = new vscode.ThemeColor("statusBarItem.warningForeground");
      } else {
        this.item.color = new vscode.ThemeColor("statusBarItem.prominentForeground");
      }
    } else {
      this.item.color = undefined;
    }
    this.item.show();
  }
}

/**
 * Start a short-lived static server for the dashboard folder and open Simple Browser.
 */
export async function openDashboardInSimpleBrowser(context: vscode.ExtensionContext): Promise<void> {
  const cfg = vscode.workspace.getConfiguration("pbg");
  const pbgPath = resolvePbgExecutable(cfg.get<string>("executablePath"));
  const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
  const dataDir = path.join(context.globalStorageUri.fsPath, "dashboard");
  fs.mkdirSync(dataDir, { recursive: true });

  const gen = pbgExecSync(
    pbgPath,
    ["dashboard", "--no-serve", "--data-dir", dataDir],
    { cwd, timeoutMs: 60_000 },
  );
  if (!gen.ok) {
    void vscode.window.showErrorMessage(`Could not generate dashboard: ${gen.error}`);
    return;
  }

  const htmlPath = path.join(dataDir, "dashboard.html");
  if (!fs.existsSync(htmlPath)) {
    void vscode.window.showErrorMessage("dashboard.html was not written by pbg.");
    return;
  }

  const port = await pickFreePort();
  const rootJson = JSON.stringify(dataDir);
  const inline = `
const http = require('http');
const fs = require('fs');
const path = require('path');
const root = ${rootJson};
const server = http.createServer((req, res) => {
  const url = (req.url || '/').split('?')[0];
  let file = 'dashboard.html';
  if (url === '/dashboard_data.json') { file = 'dashboard_data.json'; }
  const p = path.join(root, file);
  fs.readFile(p, (err, data) => {
    if (err) { res.writeHead(404); res.end(); return; }
    const ct = file.endsWith('.json') ? 'application/json' : 'text/html';
    res.writeHead(200, { 'Content-Type': ct + '; charset=utf-8', 'Cache-Control': 'no-store' });
    res.end(data);
  });
});
server.listen(${port}, '127.0.0.1', () => { process.stdout.write('ready\\n'); });
`;

  const child = spawn(process.execPath, ["-e", inline], {
    stdio: ["ignore", "pipe", "pipe"],
  });

  try {
    await new Promise<void>((resolve, reject) => {
      const t = setTimeout(() => reject(new Error("dashboard server timeout")), 5000);
      child.stdout?.on("data", (buf: Buffer) => {
        if (buf.toString().includes("ready")) {
          clearTimeout(t);
          resolve();
        }
      });
      child.stderr?.on("data", (buf: Buffer) => {
        reject(new Error(buf.toString()));
      });
      child.on("error", (e) => {
        clearTimeout(t);
        reject(e);
      });
    });
  } catch (e) {
    child.kill();
    void vscode.window.showErrorMessage(
      e instanceof Error ? e.message : "Could not start dashboard preview server.",
    );
    return;
  }

  context.subscriptions.push({
    dispose: () => {
      child.kill();
    },
  });

  const url = `http://127.0.0.1:${port}/`;
  await vscode.commands.executeCommand("simpleBrowser.show", vscode.Uri.parse(url));
}
