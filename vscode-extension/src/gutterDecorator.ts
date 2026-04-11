/**
 * Inline token + cost gutter decorations for prompt-like strings.
 */

import * as vscode from "vscode";

import { pbgExecSync, resolvePbgExecutable } from "./pbgClient";

const MAX_PROMPT_CHARS = 10_000;
const DEBOUNCE_MS = 500;
const MAX_SCAN_LINES = 2000;

function looksBinarySample(text: string): boolean {
  return text.includes("\u0000");
}

function documentHasPromptMarkers(doc: vscode.TextDocument): boolean {
  const n = Math.min(doc.lineCount, MAX_SCAN_LINES);
  for (let i = 0; i < n; i++) {
    if (/\b(system_prompt|user_prompt|PROMPT)\b/i.test(doc.lineAt(i).text)) {
      return true;
    }
  }
  return false;
}

/**
 * Best-effort: pull a string literal from the RHS of ``system_prompt`` / ``user_prompt`` / ``PROMPT``.
 */
function extractPromptForLine(line: string): string | null {
  if (!/\b(system_prompt|user_prompt|PROMPT)\b/i.test(line)) {
    return null;
  }
  const eq = line.indexOf("=");
  if (eq === -1) {
    return null;
  }
  const rhs = line.slice(eq + 1).trim();
  if (!rhs) {
    return null;
  }
  const tripleDouble = /^"""/.exec(rhs);
  if (tripleDouble) {
    const end = rhs.indexOf('"""', 3);
    if (end !== -1) {
      return rhs.slice(3, end);
    }
  }
  const tripleSingle = /^'''/.exec(rhs);
  if (tripleSingle) {
    const end = rhs.indexOf("'''", 3);
    if (end !== -1) {
      return rhs.slice(3, end);
    }
  }
  const q = rhs[0];
  if (q === '"' || q === "'" || q === "`") {
    let i = 1;
    let out = "";
    while (i < rhs.length) {
      const c = rhs[i];
      if (c === "\\" && i + 1 < rhs.length) {
        out += rhs[i + 1];
        i += 2;
        continue;
      }
      if (c === q) {
        return out;
      }
      out += c;
      i += 1;
    }
  }
  return null;
}

function money(n: number): string {
  return `$${n.toFixed(4)}`;
}

function gutterSuffix(level: string): string {
  if (level === "warning") {
    return " ⚠";
  }
  if (level === "critical") {
    return " ✕";
  }
  return "";
}

function themeColorForLevel(level: string): vscode.ThemeColor {
  if (level === "warning") {
    return new vscode.ThemeColor("pbg.tokenCostMed");
  }
  if (level === "critical") {
    return new vscode.ThemeColor("pbg.tokenCostHigh");
  }
  return new vscode.ThemeColor("pbg.tokenCostLow");
}

interface EstimateJson {
  readonly tokens: number;
  readonly cost_usd: number;
  readonly window_pct: number;
  readonly warning_level: string;
}

export class GutterDecorator implements vscode.Disposable {
  private readonly disposables: vscode.Disposable[] = [];
  private readonly decorationType: vscode.TextEditorDecorationType;
  private readonly timers = new Map<string, NodeJS.Timeout>();
  private warnedMissingPbg = false;

  constructor() {
    this.decorationType = vscode.window.createTextEditorDecorationType({
      after: {
        margin: "0 0 0 1.25em",
        fontStyle: "normal",
        fontWeight: "normal",
      },
    });
    this.disposables.push(this.decorationType);

    this.disposables.push(
      vscode.window.onDidChangeActiveTextEditor((ed) => {
        void this.schedule(ed?.document);
      }),
    );
    this.disposables.push(
      vscode.workspace.onDidChangeTextDocument((e) => {
        void this.schedule(e.document);
      }),
    );
    void this.schedule(vscode.window.activeTextEditor?.document);
  }

  dispose(): void {
    for (const t of this.timers.values()) {
      clearTimeout(t);
    }
    this.timers.clear();
    for (const d of this.disposables) {
      d.dispose();
    }
  }

  private schedule(doc: vscode.TextDocument | undefined): void {
    if (!doc || doc.uri.scheme !== "file") {
      return;
    }
    const cfg = vscode.workspace.getConfiguration("pbg");
    if (!cfg.get<boolean>("showGutter", true)) {
      for (const ed of vscode.window.visibleTextEditors) {
        if (ed.document === doc) {
          ed.setDecorations(this.decorationType, []);
        }
      }
      return;
    }
    const key = doc.uri.toString();
    const prev = this.timers.get(key);
    if (prev) {
      clearTimeout(prev);
    }
    this.timers.set(
      key,
      setTimeout(() => {
        this.timers.delete(key);
        this.refreshDocument(doc);
      }, DEBOUNCE_MS),
    );
  }

  private refreshDocument(doc: vscode.TextDocument): void {
    const head = doc.getText(new vscode.Range(0, 0, Math.min(400, doc.lineCount), 0));
    if (looksBinarySample(head)) {
      this.clearDecorations(doc);
      return;
    }
    if (!documentHasPromptMarkers(doc)) {
      this.clearDecorations(doc);
      return;
    }

    const cfg = vscode.workspace.getConfiguration("pbg");
    const pbgPath = resolvePbgExecutable(cfg.get<string>("executablePath"));
    const model = cfg.get<string>("model", "sonnet");
    const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;

    const decorationsByEditor = new Map<vscode.TextEditor, vscode.DecorationOptions[]>();
    const n = Math.min(doc.lineCount, MAX_SCAN_LINES);

    for (let i = 0; i < n; i++) {
      const lineText = doc.lineAt(i).text;
      const raw = extractPromptForLine(lineText);
      if (!raw) {
        continue;
      }
      const truncated = raw.length > MAX_PROMPT_CHARS ? raw.slice(0, MAX_PROMPT_CHARS) : raw;
      const res = pbgExecSync(pbgPath, ["estimate", "--json", "--model", model, truncated], {
        cwd,
      });
      if (!res.ok) {
        if (!this.warnedMissingPbg) {
          this.warnedMissingPbg = true;
          void vscode.window.showWarningMessage(
            "Install pbg: Prompt Budget Guard could not run the pbg CLI. Install pbg and configure pbg.executablePath if needed.",
          );
        }
        continue;
      }
      let data: EstimateJson;
      try {
        data = JSON.parse(res.stdout) as EstimateJson;
      } catch {
        continue;
      }
      const level = data.warning_level;
      const lineLen = doc.lineAt(i).text.length;
      const range = new vscode.Range(i, lineLen, i, lineLen);
      const label = `${data.tokens} tok ${money(data.cost_usd)}${gutterSuffix(level)}`;
      const opt: vscode.DecorationOptions = {
        range,
        renderOptions: {
          after: {
            contentText: label,
            color: themeColorForLevel(level),
          },
        },
      };
      for (const ed of vscode.window.visibleTextEditors) {
        if (ed.document !== doc) {
          continue;
        }
        const arr = decorationsByEditor.get(ed) ?? [];
        arr.push(opt);
        decorationsByEditor.set(ed, arr);
      }
    }

    for (const ed of vscode.window.visibleTextEditors) {
      if (ed.document !== doc) {
        continue;
      }
      ed.setDecorations(this.decorationType, decorationsByEditor.get(ed) ?? []);
    }
  }

  private clearDecorations(doc: vscode.TextDocument): void {
    for (const ed of vscode.window.visibleTextEditors) {
      if (ed.document === doc) {
        ed.setDecorations(this.decorationType, []);
      }
    }
  }
}
