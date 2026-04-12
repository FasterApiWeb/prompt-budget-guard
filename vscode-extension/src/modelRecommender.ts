/**
 * Model recommender — right-click any selected prompt text to get a Claude model
 * recommendation, and CodeLens hints above detected system-prompt strings.
 *
 * VS Code command:  pbg.recommendModel
 * Context menu:     "pbg: Recommend Model"  (requires text selection)
 */

import * as vscode from "vscode";

import { pbgExecSync, resolvePbgExecutable } from "./pbgClient";

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const MAX_PROMPT_CHARS = 10_000;
const CODELENS_CACHE_TTL_MS = 30_000;
const MAX_SCAN_LINES = 2_000;

const PROMPT_MARKER_RE = /\b(system_prompt|user_prompt|PROMPT)\b/i;

const CODELENS_SELECTOR: vscode.DocumentSelector = [
  { scheme: "file", language: "python" },
  { scheme: "file", language: "typescript" },
  { scheme: "file", language: "javascript" },
  { scheme: "file", language: "go" },
  { scheme: "file", language: "rust" },
];

// Full model CLI flags copied to clipboard on "Use <Model>"
const MODEL_FLAGS: Readonly<Record<string, string>> = {
  haiku: "--model claude-haiku-4-5",
  sonnet: "--model claude-sonnet-4-6",
  opus: "--model claude-opus-4-6",
};

const MODEL_DISPLAY: Readonly<Record<string, string>> = {
  haiku: "Haiku 4.5",
  sonnet: "Sonnet 4.6",
  opus: "Opus 4.6",
};

// ---------------------------------------------------------------------------
// Types mirroring the JSON emitted by  pbg suggest_model --json
// ---------------------------------------------------------------------------

interface ModelCost {
  readonly family: string;
  readonly model: string;
  readonly tokens: number;
  readonly cost_usd: number;
}

interface SuggestModelJson {
  readonly recommended: string;
  readonly recommended_id: string;
  readonly recommended_flag: string;
  readonly reason: string;
  readonly tokens: number;
  readonly models: readonly ModelCost[];
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function fmtCost(usd: number): string {
  return `$${usd.toFixed(5)}`;
}

/** Build the single-string message shown in the VS Code information toast. */
function buildToastMessage(data: SuggestModelJson): string {
  const recDisplay = MODEL_DISPLAY[data.recommended] ?? data.recommended;
  const recRow = data.models.find((m) => m.family === data.recommended);
  const recCost = recRow?.cost_usd ?? 0;

  const lines: string[] = [
    `Selected text: ${data.tokens} tokens`,
    `Recommended: ${recDisplay} (${fmtCost(recCost)} estimated)`,
  ];

  for (const family of ["haiku", "sonnet", "opus"]) {
    if (family === data.recommended) {
      continue;
    }
    const row = data.models.find((m) => m.family === family);
    if (row) {
      const label = MODEL_DISPLAY[family] ?? family;
      lines.push(`${label} would cost: ${fmtCost(row.cost_usd)}`);
    }
  }

  return lines.join("\n");
}

/** Extract a string literal from the RHS of a prompt-marker assignment. */
function extractPromptText(line: string): string | null {
  if (!PROMPT_MARKER_RE.test(line)) {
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
  // Triple-quoted strings (Python)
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
  // Single-line string literals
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

// ---------------------------------------------------------------------------
// pbg.recommendModel command
// ---------------------------------------------------------------------------

export function registerRecommendModelCommand(): vscode.Disposable {
  return vscode.commands.registerCommand("pbg.recommendModel", async () => {
    const editor = vscode.window.activeTextEditor;
    if (!editor) {
      void vscode.window.showWarningMessage("pbg: No active editor.");
      return;
    }

    const selectedText = editor.document.getText(editor.selection);
    if (!selectedText.trim()) {
      void vscode.window.showWarningMessage("pbg: Select some prompt text first.");
      return;
    }

    const truncated =
      selectedText.length > MAX_PROMPT_CHARS ? selectedText.slice(0, MAX_PROMPT_CHARS) : selectedText;

    const cfg = vscode.workspace.getConfiguration("pbg");
    const pbgPath = resolvePbgExecutable(cfg.get<string>("executablePath"));
    const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;

    const res = pbgExecSync(pbgPath, ["suggest_model", "--json", truncated], { cwd });

    if (!res.ok) {
      void vscode.window.showErrorMessage(`pbg suggest_model failed: ${res.error}`);
      return;
    }

    let data: SuggestModelJson;
    try {
      data = JSON.parse(res.stdout) as SuggestModelJson;
    } catch {
      void vscode.window.showErrorMessage("pbg suggest_model: could not parse response JSON.");
      return;
    }

    const message = buildToastMessage(data);
    const chosen = await vscode.window.showInformationMessage(
      message,
      "Use Haiku",
      "Use Sonnet",
      "Use Opus",
      "Dismiss",
    );

    if (!chosen || chosen === "Dismiss") {
      return;
    }

    const buttonToFamily: Readonly<Record<string, string>> = {
      "Use Haiku": "haiku",
      "Use Sonnet": "sonnet",
      "Use Opus": "opus",
    };

    const family = buttonToFamily[chosen];
    if (family) {
      const flag = MODEL_FLAGS[family] ?? `--model ${family}`;
      await vscode.env.clipboard.writeText(flag);
      void vscode.window.showInformationMessage(`pbg: Copied to clipboard: ${flag}`);
    }
  });
}

// ---------------------------------------------------------------------------
// CodeLens provider
// ---------------------------------------------------------------------------

interface CodeLensEntry {
  readonly tokens: number;
  readonly cost_usd: number;
  readonly expires: number;
}

export class ModelRecommenderCodeLensProvider implements vscode.CodeLensProvider, vscode.Disposable {
  private readonly _onDidChangeCodeLenses = new vscode.EventEmitter<void>();
  readonly onDidChangeCodeLenses: vscode.Event<void> = this._onDidChangeCodeLenses.event;

  private readonly disposables: vscode.Disposable[] = [this._onDidChangeCodeLenses];
  private readonly cache = new Map<string, CodeLensEntry>();

  constructor() {
    this.disposables.push(
      vscode.workspace.onDidChangeTextDocument((e: vscode.TextDocumentChangeEvent) => {
        // Invalidate cache entries for the changed document
        const prefix = e.document.uri.toString() + ":";
        for (const key of this.cache.keys()) {
          if (key.startsWith(prefix)) {
            this.cache.delete(key);
          }
        }
        this._onDidChangeCodeLenses.fire();
      }),
    );
  }

  dispose(): void {
    for (const d of this.disposables) {
      d.dispose();
    }
  }

  provideCodeLenses(document: vscode.TextDocument): vscode.CodeLens[] {
    const lenses: vscode.CodeLens[] = [];
    const n = Math.min(document.lineCount, MAX_SCAN_LINES);
    const cfg = vscode.workspace.getConfiguration("pbg");
    const pbgPath = resolvePbgExecutable(cfg.get<string>("executablePath"));
    const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
    const docKey = document.uri.toString();
    const now = Date.now();

    for (let i = 0; i < n; i++) {
      const lineText = document.lineAt(i).text;
      const raw = extractPromptText(lineText);
      if (!raw || raw.length < 20) {
        continue;
      }

      const truncated = raw.length > MAX_PROMPT_CHARS ? raw.slice(0, MAX_PROMPT_CHARS) : raw;
      const cacheKey = `${docKey}:${i}`;
      const cached = this.cache.get(cacheKey);

      let tokens = 0;
      let costUsd = 0;
      let haveData = false;

      if (cached && cached.expires > now) {
        tokens = cached.tokens;
        costUsd = cached.cost_usd;
        haveData = true;
      } else {
        const res = pbgExecSync(pbgPath, ["estimate", "--json", "--model", "sonnet", truncated], {
          cwd,
        });
        if (res.ok) {
          try {
            const est = JSON.parse(res.stdout) as { tokens: number; cost_usd: number };
            tokens = est.tokens;
            costUsd = est.cost_usd;
            haveData = true;
            this.cache.set(cacheKey, { tokens, cost_usd: costUsd, expires: now + CODELENS_CACHE_TTL_MS });
          } catch {
            /* skip this line */
          }
        }
      }

      const range = new vscode.Range(i, 0, i, 0);
      const title = haveData
        ? `pbg: ${tokens} tokens · ${fmtCost(costUsd)} on Sonnet · click to recommend model`
        : `pbg: click to recommend model`;

      lenses.push(
        new vscode.CodeLens(range, {
          title,
          command: "pbg.recommendModel",
          tooltip: "Analyze this prompt and get a model recommendation",
        }),
      );
    }

    return lenses;
  }
}

export function registerModelRecommenderCodeLens(): vscode.Disposable[] {
  const provider = new ModelRecommenderCodeLensProvider();
  const providerDisposable = vscode.languages.registerCodeLensProvider(CODELENS_SELECTOR, provider);
  return [provider, providerDisposable];
}
