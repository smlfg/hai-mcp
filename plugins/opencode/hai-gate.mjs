// HAI write gate for OpenCode.
//
// OpenCode exposes "tool.execute.before" (@opencode-ai/plugin). A throw in
// that hook aborts the tool call, so this plugin is the enforcement point for
// OpenCode: before every write-capable tool call it reads ONE small file —
// the writer slot of the project root — and blocks the call when a foreign,
// live writer holds that slot.
//
// Per tool call: one file read (~150 bytes). No control-plane round trip.
// The file is written by hai-mcp (hai_authorize_session publishes it) or by
// this plugin (it claims the slot for its own session).
//
// Rules:
//   * HAI_GATE=off            -> the hook is disabled entirely
//   * read-only tools        -> never checked (read, grep, glob, ...)
//   * own slot               -> allowed, horizon extended when it runs out
//   * stale slot (dead pid / expired lease) -> taken over, allowed
//   * foreign live slot      -> blocked, one audit line per block
//   * broken file / no HAI_HOME -> allowed (fail open, never block the editor)
//
// See docs/OPENCODE_GATE.md.

import { createHash } from "node:crypto";
import { appendFileSync, mkdirSync, readFileSync, readdirSync, realpathSync, renameSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join, resolve } from "node:path";

// Write-capable tools. Everything else (read, grep, glob, list, webfetch, ...)
// is never checked. `bash` is not fine granular: it is treated like `write`.
export const WRITE_TOOLS = new Set([
  "write",
  "edit",
  "multiedit",
  "patch",
  "apply_patch",
  "bash",
  "shell",
  "remove",
  "delete",
  "move",
  "rename",
]);

// Values of HAI_GATE that switch the gate off.
export const GATE_OFF_VALUES = new Set(["off", "0", "false", "no", "none", "disabled"]);

export const DEFAULT_WRITER_TTL_MINUTES = 30;

export function gateEnabled(env = process.env) {
  const raw = String(env.HAI_GATE ?? "").trim().toLowerCase();
  if (!raw) return true;
  return !GATE_OFF_VALUES.has(raw);
}

export function isWriteTool(tool) {
  return WRITE_TOOLS.has(String(tool ?? "").trim().toLowerCase());
}

// Harness session key. Same derivation as the hai-mcp hook gate:
// "h-" + sha256(session id)[:12] — a valid hai-mcp harness_id.
export function harnessKey(sessionId) {
  return "h-" + createHash("sha256").update(String(sessionId ?? "")).digest("hex").slice(0, 12);
}

// Must stay identical to project_root_hash() in src/hai_mcp/writers.py.
export function projectHash(projectRoot) {
  return createHash("sha256").update(String(projectRoot)).digest("hex").slice(0, 16);
}

export function writerFile(haiHome, projectRoot) {
  return join(haiHome, "writers", projectHash(projectRoot) + ".json");
}

export function parseTimestamp(value) {
  if (typeof value !== "string" || !value.trim()) return null;
  const ms = Date.parse(value.trim());
  return Number.isNaN(ms) ? null : ms;
}

export function isoStamp(ms) {
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
}

export function pidAlive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch (err) {
    // EPERM: the process exists but belongs to another user.
    return Boolean(err && err.code === "EPERM");
  }
}

export function writerIsStale(entry, now = Date.now()) {
  const expires = parseTimestamp(entry?.expires_at);
  if (expires !== null && expires <= now) return true;
  const leaseExpires = parseTimestamp(entry?.lease_expires_at);
  if (leaseExpires !== null && leaseExpires <= now) return true;
  const pid = entry?.pid;
  if (Number.isInteger(pid) && pid > 0 && !pidAlive(pid)) return true;
  return false;
}

// A slot without a harness id cannot be attributed to a session: it may be
// taken over instead of blocking on it.
export function writerIsAttributed(entry) {
  return typeof entry?.harness_id === "string" && entry.harness_id.trim().length > 0;
}

export function writerIsMine(entry, { sessionId, harnessId }) {
  if (!entry || typeof entry !== "object") return false;
  if (typeof entry.harness_id === "string" && entry.harness_id === harnessId) return true;
  if (typeof entry.session_id === "string" && entry.session_id === sessionId) return true;
  return false;
}

// The decision, without any side effect.
export function decide(entry, { sessionId, harnessId, now = Date.now() }) {
  if (!entry) return { action: "claim", reason: "no_writer" };
  if (writerIsMine(entry, { sessionId, harnessId })) return { action: "allow", reason: "own_writer" };
  if (!writerIsAttributed(entry)) return { action: "claim", reason: "unattributed_writer" };
  if (writerIsStale(entry, now)) return { action: "claim", reason: "stale_writer" };
  return { action: "block", reason: "foreign_live_writer", holder: entry };
}

export function readWriterFile(file) {
  let raw;
  try {
    raw = readFileSync(file, "utf8");
  } catch {
    return null; // missing or unreadable -> fail open
  }
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : null;
  } catch {
    return null; // broken file -> fail open
  }
}

// Fallback: the mission may bind a project root that is an ancestor of the
// directory OpenCode was started in.
export function findWriterByRoot(haiHome, projectRoot) {
  let names;
  try {
    names = readdirSync(join(haiHome, "writers"));
  } catch {
    return null;
  }
  for (const name of names) {
    if (!name.endsWith(".json") || name.startsWith(".")) continue;
    const path = join(haiHome, "writers", name);
    const entry = readWriterFile(path);
    if (!entry) continue;
    const other = typeof entry.project_root === "string" ? entry.project_root : null;
    if (!other) continue;
    const prefix = other.endsWith("/") ? other : other + "/";
    if (projectRoot === other || projectRoot.startsWith(prefix)) return { entry, path };
  }
  return null;
}

// The slot of this project root: the file named after the hash of the root,
// or — if the mission bound an ancestor of the current directory — that file.
export function readSlot(haiHome, projectRoot) {
  const file = writerFile(haiHome, projectRoot);
  const entry = readWriterFile(file);
  if (entry) return { entry, path: file };
  return findWriterByRoot(haiHome, projectRoot);
}

export function writeWriterFile(file, entry) {
  mkdirSync(dirname(file), { recursive: true });
  const tmp = file + ".tmp";
  writeFileSync(tmp, JSON.stringify(entry, null, 2) + "\n", "utf8");
  renameSync(tmp, file);
}

export function claimWriter(file, projectRoot, { sessionId, harnessId, pid, ttlMinutes, now }) {
  const expiresAt = isoStamp(now + ttlMinutes * 60000);
  writeWriterFile(file, {
    version: 1,
    session_id: sessionId,
    harness_id: harnessId,
    lease_id: null,
    lease_expires_at: null,
    pid,
    expires_at: expiresAt,
    project_root: projectRoot,
    source: "opencode-plugin",
    updated_at: isoStamp(now),
  });
}

// Extend the horizon, but only when it actually buys something: the slot of a
// lease never outlives that lease.
export function renewWriter(file, entry, { pid, ttlMinutes, now }) {
  const current = parseTimestamp(entry.expires_at);
  const leaseExpires = parseTimestamp(entry.lease_expires_at);
  const ttlMs = ttlMinutes * 60000;
  let horizon = now + ttlMs;
  if (leaseExpires !== null) horizon = Math.min(horizon, leaseExpires);
  if (horizon <= now) return false; // the lease is gone
  // Only touch the file when the horizon actually runs out.
  if (current !== null && current - now > ttlMs / 2) return false;
  // A lease never outlives its lease: nothing to gain, nothing to write.
  if (current !== null && horizon <= current + 1000) return false;
  writeWriterFile(file, {
    ...entry,
    pid,
    expires_at: isoStamp(horizon),
    updated_at: isoStamp(now),
  });
  return true;
}

export function blockMessage(holder, projectRoot, tool) {
  const session = holder?.session_id ?? "?";
  const harness = holder?.harness_id ? " (harness " + holder.harness_id + ")" : "";
  const until = holder?.expires_at ?? "?";
  return (
    "HAI write gate: blocked '" +
    tool +
    "' in " +
    projectRoot +
    ". Another session holds the writer slot: session " +
    session +
    harness +
    ", valid until " +
    until +
    ". Do not write: let that session finish (hai_close_mission / hai_stop) or wait until its lease expires."
  );
}

export function createGate(options = {}) {
  const env = options.env ?? process.env;
  const now = options.now ?? (() => Date.now());
  const pid = options.pid ?? process.pid;
  const haiHome =
    options.haiHome ?? (env.HAI_HOME && env.HAI_HOME.trim() ? env.HAI_HOME.trim() : join(homedir(), ".hai"));
  const ttlRaw = Number(options.ttlMinutes ?? env.HAI_GATE_WRITER_MINUTES ?? DEFAULT_WRITER_TTL_MINUTES);
  const ttlMinutes = Number.isFinite(ttlRaw) && ttlRaw > 0 ? ttlRaw : DEFAULT_WRITER_TTL_MINUTES;
  const projectRoot = options.projectRoot ?? process.cwd();
  const auditFile = options.auditFile ?? join(haiHome, "audit", "opencode-gate.jsonl");
  const debug = Boolean(options.debug ?? (env.HAI_GATE_DEBUG && env.HAI_GATE_DEBUG !== "0"));

  return async function gate(input, output) {
    if (!gateEnabled(env)) return; // HAI_GATE=off
    const tool = String(input?.tool ?? "");
    if (!isWriteTool(tool)) return; // read-only tools are never checked

    const sessionId = String(input?.sessionID ?? "");
    const harnessId = harnessKey(sessionId);
    const root = resolveProjectRoot(projectRoot);
    const file = writerFile(haiHome, root);

    try {
      const slot = readSlot(haiHome, root);
      const entry = slot ? slot.entry : null;
      const decision = decide(entry, { sessionId, harnessId, now: now() });

      if (decision.action === "block") {
        auditBlock(auditFile, {
          at: isoStamp(now()),
          event: "opencode_gate_block",
          reason: decision.reason,
          tool,
          session_id: sessionId,
          harness_id: harnessId,
          project_root: root,
          holder: {
            session_id: decision.holder?.session_id ?? null,
            harness_id: decision.holder?.harness_id ?? null,
            lease_id: decision.holder?.lease_id ?? null,
            expires_at: decision.holder?.expires_at ?? null,
            lease_expires_at: decision.holder?.lease_expires_at ?? null,
            project_root: decision.holder?.project_root ?? null,
            source: decision.holder?.source ?? null,
          },
        });
        const error = new Error(blockMessage(decision.holder, root, tool));
        error.haiGateBlock = true;
        throw error;
      }

      if (decision.action === "claim") {
        claimWriter(slot ? slot.path : file, root, { sessionId, harnessId, pid, ttlMinutes, now: now() });
        return;
      }

      renewWriter(slot.path, entry, { pid, ttlMinutes, now: now() });
    } catch (err) {
      if (err && err.haiGateBlock) throw err; // the decision itself: keep the block
      // Internal error: fail open, never block the editor.
      if (debug) console.error("[hai-gate]", err);
    }
  };
}

export function resolveProjectRoot(root) {
  try {
    return realpathSync(String(root));
  } catch {
    return resolve(String(root));
  }
}

export function auditBlock(auditFile, payload) {
  try {
    mkdirSync(dirname(auditFile), { recursive: true });
    appendFileSync(auditFile, JSON.stringify(payload) + "\n", "utf8");
  } catch (err) {
    // Auditing must never change the decision.
  }
}

// OpenCode plugin entry point.
export const HaiGate = async (ctx = {}) => {
  const gate = createGate({
    projectRoot: ctx.worktree ?? ctx.directory ?? process.cwd(),
  });
  return {
    "tool.execute.before": async (input, output) => {
      await gate(input, output);
    },
  };
};

export default HaiGate;

