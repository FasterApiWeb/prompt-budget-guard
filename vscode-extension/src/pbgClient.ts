/**
 * Locate and invoke the ``pbg`` CLI (no Python imports from the extension).
 */

import { spawnSync } from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";

export interface PbgExecOptions {
  readonly cwd?: string;
  readonly env?: NodeJS.ProcessEnv;
  readonly timeoutMs?: number;
  readonly maxBuffer?: number;
}

const DEFAULT_TIMEOUT_MS = 120_000;
const DEFAULT_MAX_BUFFER = 10 * 1024 * 1024;

function parseExecutableList(raw: string): string[] {
  return raw
    .split(path.delimiter)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function resolvePbgExecutable(configured: string | undefined): string {
  const primary = (configured ?? "pbg").trim() || "pbg";
  if (path.isAbsolute(primary)) {
    return primary;
  }
  const pathEnv = process.env.PATH ?? "";
  for (const dir of parseExecutableList(pathEnv)) {
    const candidate = path.join(dir, primary);
    try {
      if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
        return candidate;
      }
    } catch {
      /* ignore */
    }
  }
  return primary;
}

export function pbgExecSync(
  pbgPath: string,
  args: readonly string[],
  options: PbgExecOptions = {},
): { ok: true; stdout: string; stderr: string } | { ok: false; error: string; stderr: string } {
  const timeout = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const maxBuffer = options.maxBuffer ?? DEFAULT_MAX_BUFFER;
  try {
    const res = spawnSync(pbgPath, [...args], {
      encoding: "utf-8",
      cwd: options.cwd,
      env: { ...process.env, ...options.env },
      timeout,
      maxBuffer,
    });
    if (res.error) {
      return { ok: false, error: String(res.error.message), stderr: res.stderr ?? "" };
    }
    if (res.signal) {
      return { ok: false, error: `pbg exited via signal ${res.signal}`, stderr: res.stderr ?? "" };
    }
    if (res.status !== 0 && res.status !== null) {
      return {
        ok: false,
        error: `pbg exited with code ${res.status}`,
        stderr: (res.stderr ?? "") + (res.stdout ?? ""),
      };
    }
    return { ok: true, stdout: res.stdout ?? "", stderr: res.stderr ?? "" };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : String(e), stderr: "" };
  }
}
