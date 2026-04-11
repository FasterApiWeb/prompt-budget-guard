/**
 * Multi-model cost table on hover for long string literals.
 */

import * as crypto from "node:crypto";

import * as vscode from "vscode";

import { pbgExecSync, resolvePbgExecutable } from "./pbgClient";

const MIN_HOVER_CHARS = 50;
const CACHE_TTL_MS = 30_000;
const MAX_PROMPT_CHARS = 10_000;

const HOVER_SELECTOR: vscode.DocumentSelector = [
  { scheme: "file", language: "python" },
  { scheme: "file", language: "typescript" },
  { scheme: "file", language: "javascript" },
  { scheme: "file", language: "go" },
  { scheme: "file", language: "rust" },
];

interface CompareRow {
  readonly family: string;
  readonly tokens: number;
  readonly cost_usd: number;
  readonly window_pct: number;
}

interface CompareJson {
  readonly models: CompareRow[];
}

interface CacheEntry {
  readonly markdown: string;
  readonly expires: number;
}

const cache = new Map<string, CacheEntry>();

function hashPrompt(s: string): string {
  return crypto.createHash("sha256").update(s, "utf8").digest("hex");
}

function extractStringAt(doc: vscode.TextDocument, pos: vscode.Position): string | null {
  const line = doc.lineAt(pos.line).text;
  const ch = line[pos.character];
  if (ch !== '"' && ch !== "'" && ch !== "`") {
    return null;
  }
  const quote = ch;
  let i = pos.character;
  const start = i;
  if (quote === "`") {
    const endBack = line.indexOf("`", start + 1);
    if (endBack === -1) {
      return null;
    }
    return line.slice(start + 1, endBack);
  }
  i += 1;
  let out = "";
  while (i < line.length) {
    const c = line[i];
    if (c === "\\" && i + 1 < line.length) {
      out += line[i + 1];
      i += 2;
      continue;
    }
    if (c === quote) {
      return out;
    }
    out += c;
    i += 1;
  }
  return null;
}

function buildMarkdown(rows: CompareRow[], tipTokens: number): string {
  const byFamily = new Map(rows.map((r) => [r.family, r]));
  const haiku = byFamily.get("haiku");
  const sonnet = byFamily.get("sonnet");
  const opus = byFamily.get("opus");
  if (!haiku || !sonnet || !opus) {
    return "*Could not load model comparison.*";
  }
  const pct = (w: number) => `${w.toFixed(1)}%`;
  const cost = (c: number) => `$${c.toFixed(5)}`;
  const cacheBlock = 1024;
  const cacheTip =
    tipTokens >= cacheBlock
      ? `${tipTokens} tokens — fits in cache block (min 1024)`
      : `${tipTokens} tokens — below 1024-token cache breakpoint`;
  return [
    "## Token Cost Estimate",
    "",
    "| | Haiku | Sonnet | Opus |",
    "|---|---:|---:|---:|",
    `| Tokens | ${haiku.tokens} | ${sonnet.tokens} | ${opus.tokens} |`,
    `| Cost | ${cost(haiku.cost_usd)} | ${cost(sonnet.cost_usd)} | ${cost(opus.cost_usd)} |`,
    `| Window | ${pct(haiku.window_pct)} | ${pct(sonnet.window_pct)} | ${pct(opus.window_pct)} |`,
    "",
    `*Tip: ${cacheTip}*`,
  ].join("\n");
}

export class PromptHoverProvider implements vscode.HoverProvider {
  provideHover(document: vscode.TextDocument, position: vscode.Position): vscode.ProviderResult<vscode.Hover> {
    const raw = extractStringAt(document, position);
    if (!raw || raw.length <= MIN_HOVER_CHARS) {
      return null;
    }
    const truncated = raw.length > MAX_PROMPT_CHARS ? raw.slice(0, MAX_PROMPT_CHARS) : raw;
    const key = hashPrompt(truncated);
    const now = Date.now();
    const hit = cache.get(key);
    if (hit && hit.expires > now) {
      return new vscode.Hover(new vscode.MarkdownString(hit.markdown, true));
    }

    const cfg = vscode.workspace.getConfiguration("pbg");
    const pbgPath = resolvePbgExecutable(cfg.get<string>("executablePath"));
    const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
    const res = pbgExecSync(pbgPath, ["estimate", "--compare", "--json", truncated], { cwd });
    if (!res.ok) {
      return new vscode.Hover(
        new vscode.MarkdownString("*pbg not available — install the CLI to see estimates.*", true),
      );
    }
    let data: CompareJson;
    try {
      data = JSON.parse(res.stdout) as CompareJson;
    } catch {
      return null;
    }
    const sonnetRow = data.models.find((m) => m.family === "sonnet");
    const tipTokens = sonnetRow?.tokens ?? data.models[0]?.tokens ?? 0;
    const md = buildMarkdown(data.models, tipTokens);
    cache.set(key, { markdown: md, expires: now + CACHE_TTL_MS });
    return new vscode.Hover(new vscode.MarkdownString(md, true));
  }
}

export function registerHoverProvider(): vscode.Disposable {
  const provider = new PromptHoverProvider();
  return vscode.languages.registerHoverProvider(HOVER_SELECTOR, provider);
}
