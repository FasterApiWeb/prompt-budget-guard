/**
 * Live session stats from Claude Code JSONL logs.
 *
 * Scans ~/.claude/projects/**\/*.jsonl (and ~/.config/claude/projects/…) on
 * activation, then keeps those files under surveillance with Node.js
 * `fs.watchFile` (persistent-polling — survives FS quirks and remote mounts
 * that trip up inotify-based watchers).  A 200 ms debounce collapses rapid
 * successive writes into a single re-parse, and a 5 s rescan loop discovers
 * session files created after activation.
 */

import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";

import * as vscode from "vscode";

// ---------------------------------------------------------------------------
// Public types
// ---------------------------------------------------------------------------

export interface SessionStats {
  /** Stem of the JSONL filename (UUID issued by Claude Code). */
  sessionId: string;
  /** Total input tokens billed (includes cache-creation and cache-read). */
  totalIn: number;
  /** Total output tokens billed. */
  totalOut: number;
  /** Tokens served from the prompt cache (cache_read_input_tokens). */
  cacheHits: number;
  /** Tokens processed fresh: regular input + cache_creation_input_tokens. */
  cacheMisses: number;
  /** Estimated cost in USD (mirrors core/pricing.toml rates). */
  costUsd: number;
  /** Most-recently-seen model name in the session. */
  model: string;
  /** Elapsed time from first to last logged timestamp, in minutes. */
  durationMinutes: number;
  /** Number of user turns (lines with type === "user"). */
  turnCount: number;
}

// ---------------------------------------------------------------------------
// Cost computation — mirrors core/pricing.toml and log_reader.py constants
// ---------------------------------------------------------------------------

/** [input_per_1M_usd, output_per_1M_usd] */
const MODEL_RATES = new Map<string, [number, number]>([
  ["haiku", [0.8, 4.0]],
  ["sonnet", [3.0, 15.0]],
  ["opus", [15.0, 75.0]],
]);

const CACHE_READ_MULT = 0.1; // cache reads cost 10% of normal input
const CACHE_CREATE_MULT = 1.25; // cache-write tokens cost 125%

function resolveRates(model: string): [number, number] {
  const lower = model.toLowerCase();
  for (const [family, rates] of MODEL_RATES) {
    if (lower.includes(family)) {
      return rates;
    }
  }
  // Default to sonnet pricing when model is unrecognised
  return MODEL_RATES.get("sonnet")!;
}

function lineCostUsd(
  model: string,
  inputTokens: number,
  cacheCreate: number,
  cacheRead: number,
  outputTokens: number,
): number {
  const [inRate, outRate] = resolveRates(model);
  const billedIn =
    (inputTokens * inRate +
      cacheRead * inRate * CACHE_READ_MULT +
      cacheCreate * inRate * CACHE_CREATE_MULT) /
    1_000_000;
  const billedOut = (outputTokens * outRate) / 1_000_000;
  return billedIn + billedOut;
}

// ---------------------------------------------------------------------------
// JSONL parsing
// ---------------------------------------------------------------------------

function parseIsoTs(raw: unknown): Date | null {
  if (raw == null) {
    return null;
  }
  if (typeof raw === "number") {
    // Unix epoch seconds (some older log versions)
    return new Date(raw * 1000);
  }
  if (typeof raw === "string") {
    const d = new Date(raw);
    return isNaN(d.getTime()) ? null : d;
  }
  return null;
}

function parseJsonlFile(filePath: string, sessionId: string): SessionStats | null {
  let content: string;
  try {
    content = fs.readFileSync(filePath, "utf-8");
  } catch {
    return null;
  }

  let totalIn = 0;
  let totalOut = 0;
  let cacheHits = 0;
  let cacheMisses = 0;
  let costUsd = 0;
  let model = "claude-sonnet-4-6";
  let turnCount = 0;
  const times: Date[] = [];

  for (const raw of content.split("\n")) {
    const line = raw.trim();
    if (!line) {
      continue;
    }

    let obj: Record<string, unknown>;
    try {
      obj = JSON.parse(line) as Record<string, unknown>;
    } catch {
      continue;
    }

    // "summary" entries are metadata inserted by Claude Code — skip them
    if (obj["type"] === "summary") {
      continue;
    }

    // Collect wall-clock timestamps for session duration
    const ts = parseIsoTs(obj["timestamp"]);
    if (ts !== null) {
      times.push(ts);
    }

    // Each user message = one conversation turn
    if (obj["type"] === "user") {
      turnCount++;
      continue; // user entries carry no usage fields
    }

    // Usage lives on assistant entries
    if (obj["type"] !== "assistant") {
      continue;
    }

    const msg = obj["message"] as Record<string, unknown> | undefined;
    if (!msg) {
      continue;
    }

    const usage = msg["usage"] as Record<string, unknown> | undefined;
    if (!usage) {
      continue;
    }

    const it = Number(usage["input_tokens"] ?? 0);
    const cc = Number(usage["cache_creation_input_tokens"] ?? 0);
    const cr = Number(usage["cache_read_input_tokens"] ?? 0);
    const ot = Number(usage["output_tokens"] ?? 0);

    if (!it && !cc && !cr && !ot) {
      continue;
    }

    const lineModel = typeof msg["model"] === "string" ? msg["model"] : model;
    model = lineModel;

    totalIn += it + cc + cr;
    totalOut += ot;
    cacheHits += cr;
    cacheMisses += it + cc; // regular input + cache-creation = freshly processed
    costUsd += lineCostUsd(lineModel, it, cc, cr, ot);
  }

  let durationMinutes = 0;
  if (times.length >= 2) {
    times.sort((a, b) => a.getTime() - b.getTime());
    durationMinutes = (times[times.length - 1].getTime() - times[0].getTime()) / 60_000;
  }

  return {
    sessionId,
    totalIn,
    totalOut,
    cacheHits,
    cacheMisses,
    costUsd: Math.round(costUsd * 1e8) / 1e8,
    model,
    durationMinutes: Math.round(durationMinutes * 1e4) / 1e4,
    turnCount,
  };
}

// ---------------------------------------------------------------------------
// File discovery — recursive JSONL scan under known Claude project roots
// ---------------------------------------------------------------------------

interface JsonlFile {
  readonly filePath: string;
  readonly sessionId: string;
  readonly mtimeMs: number;
}

function scanDir(dir: string, out: JsonlFile[], seen: Set<string>): void {
  let entries: fs.Dirent[];
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true });
  } catch {
    return; // unreadable directory — skip silently
  }
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      scanDir(full, out, seen);
    } else if (entry.isFile() && entry.name.endsWith(".jsonl")) {
      if (seen.has(full)) {
        continue;
      }
      seen.add(full);
      try {
        const st = fs.statSync(full);
        out.push({
          filePath: full,
          sessionId: path.basename(full, ".jsonl"),
          mtimeMs: st.mtimeMs,
        });
      } catch {
        // stat failed — file disappeared between readdir and stat; skip it
      }
    }
  }
}

function findJsonlFiles(): JsonlFile[] {
  const home = os.homedir();
  const roots = [
    path.join(home, ".claude", "projects"),
    path.join(home, ".config", "claude", "projects"),
  ];
  const out: JsonlFile[] = [];
  const seen = new Set<string>();
  for (const root of roots) {
    scanDir(root, out, seen);
  }
  // Most-recently-modified first
  out.sort((a, b) => b.mtimeMs - a.mtimeMs);
  return out;
}

// ---------------------------------------------------------------------------
// SessionWatcher
// ---------------------------------------------------------------------------

const DEBOUNCE_MS = 200; // collapse rapid successive writes
const RESCAN_INTERVAL_MS = 5_000; // poll for new session files

export class SessionWatcher implements vscode.Disposable {
  private _activeStats: SessionStats | null = null;
  private _activeFilePath: string | null = null;
  private _handlers: Array<(stats: SessionStats) => void> = [];
  private _debounceTimer: ReturnType<typeof setTimeout> | undefined;
  private _rescanTimer: ReturnType<typeof setInterval> | undefined;
  private readonly _watchedPaths = new Set<string>();
  private _disposed = false;

  // -------------------------------------------------------------------------
  // Public API
  // -------------------------------------------------------------------------

  /**
   * Scan all existing JSONL files immediately (don't rely on ignoreInitial),
   * then set up watchers and a periodic rescan for newly-created sessions.
   */
  start(): void {
    this._scan();
    this._rescanTimer = setInterval(() => {
      this._scan();
    }, RESCAN_INTERVAL_MS);
  }

  dispose(): void {
    this._disposed = true;
    if (this._debounceTimer !== undefined) {
      clearTimeout(this._debounceTimer);
      this._debounceTimer = undefined;
    }
    if (this._rescanTimer !== undefined) {
      clearInterval(this._rescanTimer);
      this._rescanTimer = undefined;
    }
    for (const p of this._watchedPaths) {
      try {
        fs.unwatchFile(p);
      } catch {
        // ignore
      }
    }
    this._watchedPaths.clear();
    this._handlers = [];
  }

  /** Returns parsed stats for the most-recently-modified JSONL file, or null. */
  getActiveSession(): SessionStats | null {
    return this._activeStats;
  }

  /**
   * Register a callback invoked whenever the active session's stats change.
   * Returns a Disposable that unregisters the handler when disposed.
   */
  onStatsUpdate(handler: (stats: SessionStats) => void): vscode.Disposable {
    this._handlers.push(handler);
    return {
      dispose: () => {
        this._handlers = this._handlers.filter((h) => h !== handler);
      },
    };
  }

  // -------------------------------------------------------------------------
  // Private helpers
  // -------------------------------------------------------------------------

  /** Scan the filesystem for JSONL files, watch new ones, parse the newest. */
  private _scan(): void {
    if (this._disposed) {
      return;
    }
    const files = findJsonlFiles();
    if (files.length === 0) {
      return;
    }

    // Register watchers for any files we haven't seen yet
    for (const file of files) {
      this._watchFile(file.filePath);
    }

    // If the most-recently-modified file has changed, re-parse immediately
    const newest = files[0];
    if (newest.filePath !== this._activeFilePath) {
      this._activeFilePath = newest.filePath;
      this._doReparse(newest.filePath, newest.sessionId);
    }
  }

  /**
   * Attach an fs.watchFile listener to a JSONL path.
   * fs.watchFile uses stat-polling — reliable across all platforms and FS
   * types, at the cost of a 500 ms latency (acceptable for a cost display).
   */
  private _watchFile(filePath: string): void {
    if (this._watchedPaths.has(filePath)) {
      return;
    }
    this._watchedPaths.add(filePath);
    fs.watchFile(filePath, { persistent: false, interval: 500 }, (curr, prev) => {
      if (this._disposed) {
        return;
      }
      if (curr.mtimeMs > prev.mtimeMs) {
        // This file was written to — promote it as the active session
        this._activeFilePath = filePath;
        this._scheduleReparse(filePath, path.basename(filePath, ".jsonl"));
      }
    });
  }

  /** Debounce rapid writes before triggering a full re-parse. */
  private _scheduleReparse(filePath: string, sessionId: string): void {
    if (this._debounceTimer !== undefined) {
      clearTimeout(this._debounceTimer);
    }
    this._debounceTimer = setTimeout(() => {
      this._debounceTimer = undefined;
      this._doReparse(filePath, sessionId);
    }, DEBOUNCE_MS);
  }

  private _doReparse(filePath: string, sessionId: string): void {
    if (this._disposed) {
      return;
    }
    const stats = parseJsonlFile(filePath, sessionId);
    if (stats === null) {
      return;
    }
    this._activeStats = stats;
    for (const handler of this._handlers) {
      try {
        handler(stats);
      } catch {
        // A misbehaving handler must not crash the watcher
      }
    }
  }
}
