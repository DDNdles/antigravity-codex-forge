import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";
import { z } from "zod";
import { fileTypeIcon, icons } from "./icons";
import {
  escapeHtml,
  highlightShellCommand,
  patchStreamingMarkdown,
  renderUnifiedDiff,
} from "./markdown";
import { StreamRevealEngine } from "./stream_engine";
import type {
  AntigravityProject,
  AppStatePayload,
  CodexDefaults,
  CodexRegisteredModel,
  CodexUsage,
  LiveItem,
  PendingApproval,
  PlanStep,
  RunMeta,
  RunSummary,
  SubagentTriggerMode,
  TraceEvent,
} from "./types";

// ---------------------------------------------------------------------------
// Formatting Helpers (Native Antigravity Concise Units: 5s, 1m, just now)
// ---------------------------------------------------------------------------

function formatWorkedDuration(ms?: number | null): string {
  if (ms == null || !Number.isFinite(ms) || ms <= 0) return "";
  const sec = Math.max(1, Math.round(ms / 1000));
  if (sec < 60) return `${sec}s`;
  const m = Math.round(sec / 60);
  return `${m}m`;
}

function formatLiveDuration(ms?: number | null): string {
  if (ms == null || !Number.isFinite(ms) || ms < 1000) return "";
  const sec = Math.floor(ms / 1000);
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60);
  return `${m}m`;
}

function formatRelativeTime(tsMs?: number | null, serverOffsetMs = 0): string {
  if (!tsMs) return "";
  const diffSec = Math.max(0, Math.floor((Date.now() + serverOffsetMs - tsMs) / 1000));
  if (diffSec < 45) return "just now";
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  return `${Math.floor(hrs / 24)}d ago`;
}

function formatTokens(n?: number | null): string {
  if (!n || n <= 0) return "";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return `${n}`;
}

function basename(pathStr: string): string {
  if (!pathStr) return "";
  const norm = pathStr.replace(/\\/g, "/").replace(/\/+$/, "");
  return norm.split("/").pop() || norm;
}

function toFileUri(cwd: string, filePath: string): string {
  const isAbs = /^[A-Za-z]:[\\/]/.test(filePath) || filePath.startsWith("/");
  const full = isAbs ? filePath : `${cwd.replace(/[\\/]+$/, "")}/${filePath.replace(/^[\\/]+/, "")}`;
  const norm = full.replace(/\\/g, "/");
  if (/^[A-Za-z]:\//.test(norm)) {
    return `file:///${encodeURI(norm)}`;
  }
  return `file://${encodeURI(norm.startsWith("/") ? norm : `/${norm}`)}`;
}

function extractPromptSummary(text?: string | null, limit = 68): string {
  const raw = String(text || "");
  for (const line of raw.split(/\r?\n/)) {
    const cleaned = line.replace(/\s+/g, " ").trim().replace(/^[#*\-•>]+\s*/, "").trim();
    if (!cleaned) continue;
    return cleaned.length > limit ? `${cleaned.slice(0, limit - 1).trimEnd()}…` : cleaned;
  }
  return "";
}

function splitVerbTarget(summary: string): { verb: string; target: string } {
  const s = (summary || "").trim();
  const spaceIdx = s.indexOf(" ");
  if (spaceIdx <= 0) return { verb: s, target: "" };
  return { verb: s.slice(0, spaceIdx), target: s.slice(spaceIdx + 1).trim() };
}

/** Extract clean inner command from Codex payload (stripping pwsh/powershell/cmd/bash wrappers) */
function extractCleanCommand(payload: Record<string, any>): string {
  const actions = Array.isArray(payload?.actions) ? payload.actions : [];
  for (const act of actions) {
    if (act && typeof act.command === "string" && act.command.trim()) {
      return act.command.trim();
    }
  }
  let raw = String(payload?.command || "").trim();
  // Strip `"C:\...\pwsh.exe" -Command ...` or `powershell -NoProfile -Command ...`
  const shellMatch = raw.match(
    /^(?:"[^"]*(?:pwsh|powershell|cmd|bash|sh)(?:\.exe)?"|(?:pwsh|powershell|cmd|bash|sh)(?:\.exe)?)\s+(?:-[A-Za-z]+\s+)*(?:-Command|-c|-lc|\/c)\s+([\s\S]+)$/i
  );
  if (shellMatch) {
    raw = shellMatch[1].trim();
    if ((raw.startsWith('"') && raw.endsWith('"')) || (raw.startsWith("'") && raw.endsWith("'"))) {
      raw = raw.slice(1, -1);
    }
  }
  return raw;
}

/** Classify & format a Codex command event into native Antigravity 2.0 phrasing */
function formatNativeCommandDisplay(st: UnifiedStep): {
  kind: "read" | "list" | "search" | "shell";
  verb: string;
  target: string;
  fileBadgePath: string;
  cleanCmd: string;
} {
  const p = st.payload || {};
  const cleanCmd = extractCleanCommand(p);
  const baseVk = String(p.verb_kind || "shell");

  // 1. Detect explicit Get-Content / cat / head file read with optional line limit
  const gcMatch = cleanCmd.match(
    /Get-Content\s+(?:-[A-Za-z]+\s+)*['"]?([^'";|&\s]+)['"]?(?:[^;|]*?-(?:TotalCount|Head)\s+(\d+))?/i
  );
  if (gcMatch) {
    const fp = gcMatch[1].replace(/\\/g, "/");
    const count = gcMatch[2];
    const displayName = basename(fp) || fp;
    return {
      kind: "read",
      verb: "Analyzed",
      target: count ? `${displayName} #L1-${count}` : displayName,
      fileBadgePath: fp,
      cleanCmd,
    };
  }

  // 2. Detect POSIX cat / head / sed file read
  const catMatch = cleanCmd.match(/^(?:cat|head(?:\s+-n\s+(\d+))?)\s+['"]?([^'";|&\s]+)['"]?/i);
  if (catMatch) {
    const count = catMatch[1];
    const fp = catMatch[2].replace(/\\/g, "/");
    const displayName = basename(fp) || fp;
    return {
      kind: "read",
      verb: "Analyzed",
      target: count ? `${displayName} #L1-${count}` : displayName,
      fileBadgePath: fp,
      cleanCmd,
    };
  }

  // 3. Detect pure directory listing (Get-ChildItem / ls / dir)
  const gciMatch = cleanCmd.match(/^(?:Get-ChildItem|gci|ls|dir)\s+(?:-[A-Za-z]+\s+)*['"]?([^'";|&\s]+)['"]?/i);
  if (gciMatch) {
    return {
      kind: "list",
      verb: "Listed",
      target: gciMatch[1].replace(/\\/g, "/"),
      fileBadgePath: "",
      cleanCmd,
    };
  }

  // 4. Detect search commands (rg / Select-String / grep)
  if (/^(?:rg|grep|Select-String)\b/i.test(cleanCmd) || baseVk === "search") {
    const qMatch = cleanCmd.match(/(?:rg|grep|Select-String)[^"']*["']([^"']+)["']/i);
    return {
      kind: "search",
      verb: "Searched",
      target: qMatch ? `"${qMatch[1]}"` : cleanCmd.slice(0, 72),
      fileBadgePath: "",
      cleanCmd,
    };
  }

  // 5. Respect backend-classified read/list if present
  if (baseVk === "read") {
    const { target } = splitVerbTarget(st.summary || "");
    const t = target || cleanCmd;
    return { kind: "read", verb: "Analyzed", target: basename(t) || t, fileBadgePath: t, cleanCmd };
  }
  if (baseVk === "list") {
    const { target } = splitVerbTarget(st.summary || "");
    return { kind: "list", verb: "Listed", target: target || cleanCmd, fileBadgePath: "", cleanCmd };
  }

  // 6. General shell command — show clean unwrapped command (never C:\Users\...\pwsh.exe)
  const compact = cleanCmd.replace(/\s+/g, " ").trim();
  const shortCmd = compact.length > 76 ? `${compact.slice(0, 75)}…` : compact;
  return {
    kind: "shell",
    verb: st.isLive ? "Running" : "Ran",
    target: shortCmd || splitVerbTarget(st.summary || "").target,
    fileBadgePath: "",
    cleanCmd,
  };
}

function formatShortModelLabel(model?: string | null, registered: CodexRegisteredModel[] = []): string {
  const m = (model || "").trim();
  if (!m) {
    const first = registered[0];
    return first ? first.display_name : "Codex";
  }
  const found = registered.find((x) => x.id === m || x.display_name === m);
  if (found) return found.display_name;
  // Strip proxy namespace prefix like "anyu/gpt-6.2-sol" -> "gpt-6.2-sol"
  const parts = m.split("/");
  const core = parts[parts.length - 1] || m;
  return core.length > 24 ? `${core.slice(0, 23)}…` : core;
}

function formatEffortLabel(effort?: string | null): string {
  const e = (effort || "").trim().toLowerCase();
  if (!e) return "";
  if (e === "xhigh") return "Extra High";
  if (e === "none") return "None";
  if (e === "minimal") return "Minimal";
  if (e === "low") return "Low";
  if (e === "medium") return "Medium";
  if (e === "high") return "High";
  if (e === "max") return "Max";
  if (e === "ultra") return "Ultra";
  return e.charAt(0).toUpperCase() + e.slice(1);
}

/** Native tooltip copy for the "Thinking effort" info icon. */
const EFFORT_HELP_TEXT =
  "Controls how much time and quota the model spends reasoning before responding. Higher effort improves accuracy on hard problems, at the cost of slower responses and higher quota use.";

type PermModeKey = "read-only" | "workspace" | "auto" | "full";

interface PermModeDef {
  key: PermModeKey;
  label: string;
  desc: string;
  sandbox: string;
  approvalPolicy: string;
  icon: (size?: number) => string;
}

const PERM_MODES: PermModeDef[] = [
  {
    key: "read-only",
    label: "Read-only",
    desc: "Only read files and list directories.",
    sandbox: "read-only",
    approvalPolicy: "on-request",
    icon: (sz = 18) => icons.visibility(sz),
  },
  {
    key: "workspace",
    label: "Workspace",
    desc: "Ask before sensitive operations.",
    sandbox: "workspace-write",
    approvalPolicy: "on-request",
    icon: (sz = 18) => icons.lock(sz),
  },
  {
    key: "auto",
    label: "Auto",
    desc: "Automatically decide if commands run.",
    sandbox: "workspace-write",
    approvalPolicy: "never",
    icon: (sz = 18) => icons.shield(sz),
  },
  {
    key: "full",
    label: "Full Access",
    desc: "Run all commands without restrictions.",
    sandbox: "danger-full-access",
    approvalPolicy: "never",
    icon: (sz = 18) => icons.permissions(sz),
  },
];

function resolvePermMode(sandbox?: string | null, approvalPolicy?: string | null): PermModeDef {
  const sb = (sandbox || "workspace-write").trim().toLowerCase();
  const ap = (approvalPolicy || "never").trim().toLowerCase();
  if (sb === "read-only") return PERM_MODES[0];
  if (sb === "danger-full-access") return PERM_MODES[3];
  if (ap === "on-request" || ap === "ask" || ap === "untrusted") return PERM_MODES[1];
  return PERM_MODES[2];
}

function extractStructured(result: any): any {
  if (!result || typeof result !== "object") return null;
  if (result.structuredContent && typeof result.structuredContent === "object") {
    return result.structuredContent;
  }
  return null;
}

const TOOL_KINDS = new Set(["command", "file_change", "web_search", "mcp_tool", "plan", "compaction", "approval"]);

/**
 * Native Antigravity shimmer-text structure (animate-shimmer-text >
 * shimmer-text-mask > shimmer-text-track > shimmer-text-content).
 * The mask window slides over a 400%-wide layer while the track offsets it back.
 */
function shimmerText(innerHtml: string): string {
  return `<span class="ag-shimmer"><span class="ag-shimmer-mask"><span class="ag-shimmer-track"><span class="ag-shimmer-content">${innerHtml}</span></span></span></span>`;
}

/** Label span that shimmers exactly like the native in-progress rows. */
function shimmerLabel(label: string, active: boolean, cls = "ag-disc-label"): string {
  const text = escapeHtml(label);
  if (!active) return `<span class="${cls}">${text}</span>`;
  return `<span class="${cls} ag-shimmer"><span class="ag-shimmer-mask"><span class="ag-shimmer-track"><span class="ag-shimmer-content">${text}</span></span></span></span>`;
}

// ---------------------------------------------------------------------------
// Native Antigravity Turn Segmentation Model
// (User Bubble -> Collapsible "Worked for Xs ∨" Group -> Final Assistant Prose)
// ---------------------------------------------------------------------------

interface UnifiedStep {
  key: string;
  isLive: boolean;
  kind: string;
  stageId: string;
  round: number;
  summary: string;
  status: string;
  payload: Record<string, any>;
  tsMs?: number;
  eventId?: string;
  itemId?: string;
  startedAtMs?: number;
}

type ThoughtWorkBlock = {
  type: "thought";
  key: string;
  steps: UnifiedStep[];
  isLive: boolean;
  totalDurationMs: number;
  completedDurationMs: number;
  liveItemId?: string;
  liveStartedAtMs?: number;
  combinedText: string;
};

type WorkSubBlock =
  | { type: "activity_group"; key: string; steps: UnifiedStep[]; hasLive: boolean; hasError: boolean }
  | ThoughtWorkBlock
  | { type: "commentary"; key: string; step: UnifiedStep };

function mergeThoughtSteps(steps: UnifiedStep[]): ThoughtWorkBlock {
  const first = steps[0];
  let isLive = false;
  let totalDurationMs = 0;
  let completedDurationMs = 0;
  let liveItemId: string | undefined;
  let liveStartedAtMs: number | undefined;
  const textParts: string[] = [];

  for (const st of steps) {
    const dur = Math.max(0, Number(st.payload?.duration_ms || 0));
    if (st.isLive) {
      isLive = true;
      liveItemId = st.itemId || liveItemId;
      liveStartedAtMs = st.startedAtMs || liveStartedAtMs;
    } else {
      completedDurationMs += dur;
    }
    totalDurationMs += dur;
    const summaryArr: string[] = Array.isArray(st.payload?.summary) ? st.payload.summary : [];
    const contentArr: string[] = Array.isArray(st.payload?.content) ? st.payload.content : [];
    for (const part of [...summaryArr, ...contentArr]) {
      const cleaned = String(part || "").trim();
      if (cleaned) textParts.push(cleaned);
    }
  }

  return {
    type: "thought",
    key: `thought:${first.key}`,
    steps,
    isLive,
    totalDurationMs,
    completedDurationMs,
    liveItemId,
    liveStartedAtMs,
    combinedText: textParts.join("\n\n"),
  };
}

interface TurnSegment {
  key: string;
  prompt?: UnifiedStep;
  workBlocks: WorkSubBlock[];
  workHasLive: boolean;
  workHasError: boolean;
  workDurationMs: number;
  workStartedMs?: number;
  finalMessages: UnifiedStep[];
  receipt?: UnifiedStep;
  reviews: UnifiedStep[];
  banners: UnifiedStep[];
}

function buildNativeTurns(
  events: TraceEvent[],
  liveItems: LiveItem[],
  stageFilter: string | null,
  roundFilter: number | null = null
): TurnSegment[] {
  const allSteps: UnifiedStep[] = [];
  const seenKeys = new Set<string>();

  for (const ev of events) {
    if (stageFilter && ev.stage_id && ev.stage_id !== stageFilter) continue;
    if (roundFilter && ev.round && ev.round !== roundFilter) continue;
    const key = ev.item_id ? `item:${ev.item_id}` : `ev:${ev.event_id}`;
    seenKeys.add(key);
    allSteps.push({
      key,
      isLive: false,
      kind: ev.kind,
      stageId: ev.stage_id || "",
      round: ev.round || 0,
      summary: ev.summary || "",
      status: ev.status || "completed",
      payload: ev.payload || {},
      tsMs: ev.ts_ms,
      eventId: ev.event_id,
      itemId: ev.item_id || undefined,
    });
  }

  for (const li of liveItems) {
    if (stageFilter && li.stage_id && li.stage_id !== stageFilter) continue;
    if (roundFilter && li.round && li.round !== roundFilter) continue;
    const key = `item:${li.item_id}`;
    if (seenKeys.has(key)) continue;
    seenKeys.add(key);
    allSteps.push({
      key,
      isLive: true,
      kind: li.kind,
      stageId: li.stage_id || "",
      round: li.round || 0,
      summary: li.summary || "",
      status: "in_progress",
      payload: li.payload || {},
      tsMs: li.updated_at_ms,
      itemId: li.item_id,
      startedAtMs: li.started_at_ms,
    });
  }

  // Partition into turns separated by stage_prompt or steer
  const rawTurns: Array<{ prompt?: UnifiedStep; body: UnifiedStep[] }> = [];
  let cur: { prompt?: UnifiedStep; body: UnifiedStep[] } | null = null;
  for (const s of allSteps) {
    if (s.kind === "stage_prompt" || s.kind === "steer") {
      cur = { prompt: s, body: [] };
      rawTurns.push(cur);
    } else {
      if (!cur) {
        cur = { body: [] };
        rawTurns.push(cur);
      }
      cur.body.push(s);
    }
  }

  return rawTurns.map((rt, tIdx) => {
    const segKey = rt.prompt ? `turn:${rt.prompt.key}` : `turn:implicit-${tIdx}`;
    const reviews: UnifiedStep[] = [];
    const banners: UnifiedStep[] = [];
    let receipt: UnifiedStep | undefined;

    // Separate out terminal reviews/receipts/banners from chronological work+message stream
    const core: UnifiedStep[] = [];
    for (let idx = 0; idx < rt.body.length; idx++) {
      const s = rt.body[idx];
      if (s.kind === "review" || s.kind === "user_approve") continue;
      else if (s.kind === "receipt") receipt = s;
      else if (s.kind === "error") {
        const isTransientRetry =
          Boolean(s.payload?.will_retry) ||
          s.status === "warning" ||
          /^(?:reconnecting|retrying)\b/i.test(String(s.payload?.message || s.summary || "").trim());
        // Never keep transient reconnect/retry notices as permanent error banners
        if (isTransientRetry) continue;
        banners.push(s);
      } else if (s.kind === "interrupt") {
        banners.push(s);
      } else core.push(s);
    }

    // Identify trailing final assistant message(s) (those after the last non-message work item)
    let lastWorkIdx = -1;
    for (let i = 0; i < core.length; i++) {
      if (core[i].kind !== "message") lastWorkIdx = i;
    }

    const workRaw = lastWorkIdx >= 0 ? core.slice(0, lastWorkIdx + 1) : [];
    const finalMessages = lastWorkIdx >= 0 ? core.slice(lastWorkIdx + 1) : core;

    // Group consecutive tool items inside workRaw into Antigravity sub-groups ("Explored files, ran commands")
    const workBlocks: WorkSubBlock[] = [];
    let i = 0;
    while (i < workRaw.length) {
      const s = workRaw[i];
      if (TOOL_KINDS.has(s.kind)) {
        const grp: UnifiedStep[] = [];
        while (i < workRaw.length && TOOL_KINDS.has(workRaw[i].kind)) {
          grp.push(workRaw[i]);
          i++;
        }
        const hasLive = grp.some((x) => x.isLive);
        const hasError = grp.some((x) => {
          if (x.status === "failed") return true;
          const ec = x.payload?.exit_code;
          return ec !== null && ec !== undefined && ec !== 0;
        });
        workBlocks.push({ type: "activity_group", key: `grp:${grp[0].key}`, steps: grp, hasLive, hasError });
      } else if (s.kind === "reasoning") {
        const rSteps: UnifiedStep[] = [];
        while (i < workRaw.length && workRaw[i].kind === "reasoning") {
          rSteps.push(workRaw[i]);
          i++;
        }
        workBlocks.push(mergeThoughtSteps(rSteps));
      } else {
        workBlocks.push({ type: "commentary", key: s.key, step: s });
        i++;
      }
    }

    const workHasLive = workRaw.some((x) => x.isLive);
    const workHasError = workBlocks.some((b) => b.type === "activity_group" && b.hasError);

    let workDurationMs = Number(receipt?.payload?.duration_ms || 0);
    if (!workDurationMs && workRaw.length > 0) {
      const sumDur = workRaw.reduce((acc, x) => acc + Number(x.payload?.duration_ms || 0), 0);
      if (sumDur > 0) {
        workDurationMs = sumDur;
      } else if (rt.prompt?.tsMs && workRaw[workRaw.length - 1]?.tsMs) {
        workDurationMs = Math.max(0, (workRaw[workRaw.length - 1].tsMs || 0) - rt.prompt.tsMs);
      }
    }

    const workStartedMs =
      workRaw.find((x) => x.startedAtMs)?.startedAtMs || rt.prompt?.tsMs;

    return {
      key: segKey,
      prompt: rt.prompt,
      workBlocks,
      workHasLive,
      workHasError,
      workDurationMs,
      workStartedMs,
      finalMessages,
      receipt,
      reviews,
      banners,
    };
  });
}

/** Exact native Antigravity summary phrasing with singular/plural: "Explored file, ran command" */
function summarizeNativeGroup(steps: UnifiedStep[], hasLive: boolean): string {
  if (hasLive) {
    const active = [...steps].reverse().find((s) => s.isLive) || steps[steps.length - 1];
    if (active.kind === "command") {
      const disp = formatNativeCommandDisplay(active);
      return disp.target ? `${disp.verb} ${disp.target}` : disp.verb;
    }
    return active.summary || "Working…";
  }
  let exploredCount = 0;
  let ranCount = 0;
  let editedCount = 0;
  let searchedWeb = 0;
  let calledTools = 0;
  for (const s of steps) {
    if (s.kind === "command") {
      const disp = formatNativeCommandDisplay(s);
      if (disp.kind === "read" || disp.kind === "list" || disp.kind === "search") exploredCount++;
      else ranCount++;
    } else if (s.kind === "file_change") {
      editedCount++;
    } else if (s.kind === "web_search") {
      searchedWeb++;
    } else {
      calledTools++;
    }
  }
  const parts: string[] = [];
  if (exploredCount > 0) parts.push(exploredCount === 1 ? "explored file" : "explored files");
  if (ranCount > 0) parts.push(ranCount === 1 ? "ran command" : "ran commands");
  if (editedCount > 0) parts.push(editedCount === 1 ? "edited file" : "edited files");
  if (searchedWeb > 0) parts.push("searched web");
  if (calledTools > 0 && parts.length === 0) parts.push(calledTools === 1 ? "ran tool" : "ran tools");
  if (parts.length === 0) return `Completed ${steps.length} steps`;
  const joined = parts.join(", ");
  return joined.charAt(0).toUpperCase() + joined.slice(1);
}

// ---------------------------------------------------------------------------
// Main Application Controller
// ---------------------------------------------------------------------------

class CodexForgeApp {
  private app: App;
  private root: HTMLElement;
  private streamEngine = new StreamRevealEngine();

  private mode: "panel" | "inline" = "panel";
  private inlineToolName = "";
  private inlineStageId = "";
  private inlineRound = 0;
  private inlinePromptSummary = "";
  private inlinePayload: any = null;
  private inlineExpanded = false;
  private inlineUserToggled = false;

  private isGlobalSurface = false;
  private canSendMessage = false;
  private canOpenLinks = false;

  private activeRunId = "";
  private forceEmptyNewChat = false;
  private run: RunMeta | null = null;
  private runs: RunSummary[] = [];
  private events: TraceEvent[] = [];
  private eventsById = new Map<string, TraceEvent>();
  private liveItems: LiveItem[] = [];
  private pendingApprovals: PendingApproval[] = [];
  private resolvingApprovals = new Set<string>();
  private latestSeq = 0;
  private lastStreamSeq = 0;
  private serverOffsetMs = 0;

  // Persistent UI state
  private conversationId = "";
  private hostConversationId = "";
  private hostWorkspace = "";
  private settingsOpen = false;
  private subagentTriggerMode: SubagentTriggerMode = "auto";
  private lastFocusSeq = 0;
  private inlineHintText = "";
  private inlineHintTimer: number | null = null;
  private sessionsMenuOpen = false;
  private hostLocale = typeof navigator !== "undefined" ? navigator.language || "zh-CN" : "zh-CN";
  private workspaceCwd = "";
  private antigravityProjects: AntigravityProject[] = [];
  private draftCwd = "";
  private workWithoutProject = false;
  private projectMenuOpen = false;
  private projectSearchQuery = "";
  private addingCustomProject = false;
  private openMenu: "none" | "plus" | "model" | "perms" | "ctx" = "none";
  private modelSubmenuId: string | null = null;
  private modelHoverId: string | null = null;
  private effortHideTimer: number | null = null;
  private tooltipTimer: number | null = null;
  private popCloseTimer: number | null = null;
  private codexModels: CodexRegisteredModel[] = [];
  private codexDefaults: CodexDefaults | null = null;
  private codexUsage: CodexUsage | null = null;
  private selectedModel = "";
  private selectedEffort = "";
  private selectedSandbox = "";
  private selectedApproval = "";
  private refreshingModels = false;
  private refreshingUsage = false;
  private openMap = new Map<string, boolean>();
  private userToggledKeys = new Set<string>();
  private stepsCardOpenMap = new Map<string, boolean>();
  private diffCache = new Map<string, string>();
  private diffOpenMap = new Map<string, boolean>();
  private stickyBottom = true;

  private shellMounted = false;
  private inlineShellMounted = false;
  private explicitPanelMode = false;
  private delegatedBound = false;
  private receivedInitialState = false;

  // Long-poll & clock timers
  private pollTimer: number | null = null;
  private initialPollTimer: number | null = null;
  private pollInFlight = false;
  private pollEpoch = 0;
  private clockTimer: number | null = null;
  private toastTimer: number | null = null;

  constructor(root: HTMLElement) {
    this.root = root;
    this.app = new App({ name: "Codex Forge", version: "0.1.18" }, {});
    this.setupSdkHandlers();
  }

  private setupSdkHandlers(): void {
    this.app.ontoolinput = ({ arguments: args }) => {
      if (this.initialPollTimer !== null) {
        window.clearTimeout(this.initialPollTimer);
        this.initialPollTimer = null;
      }
      if (args && typeof args === "object") {
        const a = args as Record<string, any>;
        if (typeof a.conversation_id === "string" && a.conversation_id.trim()) {
          this.conversationId = a.conversation_id.trim();
        }
        if (typeof a.stage_id === "string" && a.stage_id.trim()) {
          this.inlineStageId = a.stage_id.trim();
        }
        if (typeof a.prompt === "string" && a.prompt.trim()) {
          this.inlinePromptSummary = extractPromptSummary(a.prompt);
        }
        if (typeof a.run_id === "string" && a.run_id.trim()) {
          const rid = a.run_id.trim();
          if (this.mode === "inline") {
            if (!this.activeRunId) this.activeRunId = rid;
          } else if (rid !== this.activeRunId) {
            this.switchRun(rid, true);
          } else {
            void this.pollNow(false, 0);
          }
        }
      }
    };

    this.app.ontoolresult = (result) => {
      if (this.initialPollTimer !== null) {
        window.clearTimeout(this.initialPollTimer);
        this.initialPollTimer = null;
      }
      const sc = extractStructured(result);
      if (!sc) return;

      if (typeof sc.tool === "string") this.inlineToolName = sc.tool;
      if (typeof sc.stage_id === "string" && sc.stage_id) this.inlineStageId = sc.stage_id;
      if (typeof sc.round === "number" && sc.round > 0) this.inlineRound = sc.round;
      if (typeof sc.prompt_summary === "string" && sc.prompt_summary.trim()) {
        this.inlinePromptSummary = extractPromptSummary(sc.prompt_summary);
      }
      this.inlinePayload = sc;

      if (sc.view_mode === "panel") {
        this.explicitPanelMode = true;
        this.setMode("panel");
      } else if (sc.view_mode === "inline") {
        this.explicitPanelMode = false;
        this.setMode("inline");
      }

      if (typeof sc.run_id === "string" && sc.run_id) {
        this.forceEmptyNewChat = false;
        if (sc.run_id !== this.activeRunId) this.resetRunBuffer(sc.run_id);
      } else if (sc.view_mode === "panel" && sc.has_run === false) {
        this.resetRunBuffer("");
        this.run = null;
      }
      if (typeof sc.conversation_id === "string" && sc.conversation_id.trim()) {
        const resultCid = sc.conversation_id.trim();
        if (resultCid.startsWith("panel-") && this.hostConversationId) {
          this.changePanelConversation(this.hostConversationId);
          void this.pollNow(true, 0);
          return;
        }
        this.conversationId = resultCid;
      }
      if (sc.run && typeof sc.run === "object") {
        this.run = sc.run as RunMeta;
        if (!this.activeRunId && this.run.run_id) this.activeRunId = this.run.run_id;
        if (!this.conversationId && typeof this.run.conversation_id === "string" && this.run.conversation_id.trim()) {
          this.conversationId = this.run.conversation_id.trim();
        }
      } else if (sc.view_mode === "panel" && "run" in sc && !sc.run) {
        this.run = null;
      }
      if (Array.isArray(sc.runs)) this.runs = sc.runs;
      if (Array.isArray(sc.projects)) this.antigravityProjects = sc.projects;
      if (typeof sc.workspace_cwd === "string" && sc.workspace_cwd.trim()) {
        this.workspaceCwd = sc.workspace_cwd.trim();
      }
      if (Array.isArray(sc.codex_models)) this.codexModels = sc.codex_models;
      if (sc.codex_defaults && typeof sc.codex_defaults === "object") this.codexDefaults = sc.codex_defaults;
      if ("codex_usage" in sc) this.codexUsage = (sc.codex_usage as CodexUsage | null) || null;
      if (Array.isArray(sc.events)) this.mergeEvents(sc.events);
      if (Array.isArray(sc.live_items)) this.liveItems = sc.live_items;
      if (Array.isArray(sc.pending_approvals)) this.pendingApprovals = sc.pending_approvals;
      if (typeof sc.latest_seq === "number") this.latestSeq = Math.max(this.latestSeq, sc.latest_seq);
      if (typeof sc.stream_seq === "number") this.lastStreamSeq = sc.stream_seq;
      if (typeof sc.focus_seq === "number") this.lastFocusSeq = Math.max(this.lastFocusSeq, sc.focus_seq);
      if (typeof sc.server_time_ms === "number") this.serverOffsetMs = sc.server_time_ms - Date.now();

      const hasCompletePanelState =
        sc.view_mode === "panel" && ("has_run" in sc || Array.isArray(sc.runs));
      if (hasCompletePanelState || sc.run) {
        this.receivedInitialState = true;
      }

      this.render();
      if (hasCompletePanelState) {
        // forge_open_panel already delivered the full state snapshot; go straight to incremental long-poll
        this.scheduleNextPoll();
      } else if (this.mode === "inline") {
        // ZERO RPCs when collapsed and already completed; only poll if running or user expanded
        if (this.isInlineRoundRunning() || (this.inlineExpanded && this.events.length === 0)) {
          void this.pollNow(false, 0);
        }
      } else {
        void this.pollNow(true, 0);
      }
    };

    this.app.ontoolcancelled = () => {
      void this.pollNow(false, 0);
    };

    this.app.onhostcontextchanged = (ctx) => {
      this.applyHostContext(ctx);
    };
  }

  private applyHostContext(ctx: any): void {
    if (!ctx) return;
    if (ctx.theme) {
      applyDocumentTheme(ctx.theme);
      document.documentElement.dataset.theme = ctx.theme;
      document.documentElement.classList.toggle("dark", ctx.theme === "dark");
    }
    if (ctx.styles?.variables) {
      applyHostStyleVariables(ctx.styles.variables);
    }
    if (ctx.locale) {
      this.hostLocale = String(ctx.locale);
    }
    const hostCid = String(
      ctx.conversationId ||
        ctx.conversation_id ||
        ctx["com.google.antigravity/conversationId"] ||
        ctx.threadId ||
        ctx.chatId ||
        ""
    ).trim();
    const hostWorkspace = ctx.workspaceUri || ctx.workspaceCwd || ctx.workspace_cwd;
    if (typeof hostWorkspace === "string") this.hostWorkspace = hostWorkspace;
    if (hostCid && hostCid !== this.hostConversationId) {
      this.hostConversationId = hostCid;
      if (hostCid !== this.conversationId) {
        this.changePanelConversation(hostCid);
        if (this.mode === "panel" && this.receivedInitialState) void this.pollNow(true, 0);
      }
    }
    if (ctx.containerDimensions?.maxHeight && !this.explicitPanelMode) {
      this.setMode("inline");
    }
  }

  private changePanelConversation(cid: string): void {
    this.conversationId = cid;
    this.resetRunBuffer("");
    this.run = null;
    this.runs = [];
    this.workspaceCwd = "";
    this.draftCwd = "";
    this.workWithoutProject = false;
    this.forceEmptyNewChat = false;
    this.lastFocusSeq = 0;
    this.pendingApprovals = [];
  }

  private setMode(next: "panel" | "inline"): void {
    if (this.mode === next && document.body.dataset.mode === next) return;
    this.mode = next;
    document.body.dataset.mode = next;
    this.shellMounted = false;
    this.inlineShellMounted = false;
    this.streamEngine.clear();
    this.root.innerHTML = "";
  }

  async start(): Promise<void> {
    document.body.dataset.mode = this.mode;
    try {
      await this.app.connect();
      const ctx = this.app.getHostContext();
      this.applyHostContext(ctx);

      const caps = this.app.getHostCapabilities() as Record<string, any> | undefined;
      const dims = ctx?.containerDimensions as { maxHeight?: number } | undefined;
      this.canSendMessage = Boolean(caps?.message);
      this.canOpenLinks = Boolean(caps?.openLinks);
      this.isGlobalSurface = !this.canSendMessage && !dims?.maxHeight;
    } catch {
      const dark = window.matchMedia?.("(prefers-color-scheme: dark)").matches;
      document.documentElement.dataset.theme = dark ? "dark" : "light";
      document.documentElement.classList.toggle("dark", Boolean(dark));
    }

    if (!this.receivedInitialState) {
      if (this.mode === "inline") {
        // Wait for host tool-result notification without firing an eager RPC storm
        this.render();
      } else {
        this.render();
        if (!this.conversationId && !this.activeRunId && !this.isGlobalSurface) {
          // Brief 60ms grace so forge_open_panel's tool-result wins without a redundant unscoped poll
          this.initialPollTimer = window.setTimeout(() => {
            this.initialPollTimer = null;
            if (!this.receivedInitialState) {
              void this.pollNow(true, 0);
            }
          }, 60);
        } else {
          await this.pollNow(true, 0);
        }
      }
    }
    this.startClockLoop();
  }

  private resetRunBuffer(newRunId: string): void {
    this.pollEpoch++;
    this.activeRunId = newRunId;
    this.events = [];
    this.eventsById.clear();
    this.liveItems = [];
    this.latestSeq = 0;
    this.lastStreamSeq = 0;
    this.streamEngine.clear();
    const tl = document.getElementById("ag-timeline") || document.getElementById("ag-inline-timeline");
    if (tl) tl.innerHTML = "";
  }

  private switchRun(runId: string, triggerPoll = true): void {
    this.forceEmptyNewChat = false;
    this.resetRunBuffer(runId);
    if (triggerPoll) void this.pollNow(true, 0);
  }

  // ---------------------------------------------------------------------------
  // Push-Grade Long-Poll Loop
  // ---------------------------------------------------------------------------

  private isInlineRoundRunning(): boolean {
    if (!this.run) return true;
    const r = this.run;
    const stageId = this.inlineStageId || r.active_stage_id || "";
    const stageObj = r.stages.find((s) => s.stage_id === stageId) || r.stages[0];
    if (this.inlineToolName === "forge_create_run") {
      return r.status === "running";
    }
    const payloadStatus = String(this.inlinePayload?.result?.status || "");
    const hasPayloadReceipt = Boolean(this.inlinePayload?.result?.receipt);
    if (hasPayloadReceipt || payloadStatus === "completed" || payloadStatus === "failed") {
      return false;
    }
    const hasEventReceipt = this.events.some(
      (ev) =>
        ev.kind === "receipt" &&
        (!stageId || ev.stage_id === stageId) &&
        (!this.inlineRound || ev.round === this.inlineRound)
    );
    if (hasEventReceipt) return false;
    const currentRound = Number(stageObj?.current_round || 0);
    if (this.inlineRound > 0 && currentRound > this.inlineRound) return false;
    return r.status === "running";
  }

  private scheduleNextPoll(): void {
    if (this.pollTimer !== null) window.clearTimeout(this.pollTimer);
    if (this.mode === "inline" && this.run && !this.isInlineRoundRunning()) {
      // Completed inline cards NEVER background-poll; events load lazily on click.
      this.pollTimer = null;
      return;
    }
    const isRunning =
      this.mode === "inline"
        ? this.isInlineRoundRunning()
        : this.run?.status === "running" || this.liveItems.length > 0;
    const delayMs = isRunning ? 25 : 160;
    const waitMs = isRunning ? 1000 : 1800;
    this.pollTimer = window.setTimeout(() => {
      void this.pollNow(false, waitMs);
    }, delayMs);
  }

  private async pollNow(includeRuns: boolean, waitMs = 0): Promise<void> {
    if (this.pollInFlight) {
      if (waitMs === 0) window.setTimeout(() => void this.pollNow(includeRuns, 0), 40);
      return;
    }
    this.pollInFlight = true;
    const epoch = this.pollEpoch;
    try {
      if (this.forceEmptyNewChat && !includeRuns) return;
      const needRuns =
        this.mode === "panel" &&
        (includeRuns || this.isGlobalSurface || this.sessionsMenuOpen || this.runs.length === 0);
      const resp = await this.app.callServerTool({
        name: "forge_app_state",
        arguments: {
          run_id: this.forceEmptyNewChat ? "" : this.activeRunId,
          ...(this.conversationId ? { conversation_id: this.conversationId } : {}),
          since_seq: this.latestSeq,
          since_stream_seq: this.lastStreamSeq,
          wait_ms: this.forceEmptyNewChat ? 0 : waitMs,
          include_runs: needRuns,
          lite: this.mode === "inline",
          strict_panel_scope: this.mode === "panel",
          ...(this.hostWorkspace ? { workspace_cwd: this.hostWorkspace } : {}),
          ...(this.conversationId.startsWith("panel-") && this.draftCwd
            ? { workspace_cwd: this.draftCwd, browse_workspace: true } : {}),
        },
      });
      if (epoch !== this.pollEpoch) return;
      const data = extractStructured(resp) as AppStatePayload | null;
      if (data) this.applyStatePayload(data);
    } catch {
      // Transient disconnect ignored cleanly
    } finally {
      this.pollInFlight = false;
      this.scheduleNextPoll();
    }
  }

  private applyStatePayload(data: AppStatePayload): void {
    this.receivedInitialState = true;
    if (typeof data.server_time_ms === "number") {
      this.serverOffsetMs = data.server_time_ms - Date.now();
    }
    if (typeof data.conversation_id === "string" && data.conversation_id.trim()) {
      this.conversationId = data.conversation_id.trim();
    }
    if (Array.isArray(data.runs)) this.runs = data.runs;
    if (Array.isArray(data.projects)) this.antigravityProjects = data.projects;
    if (typeof data.workspace_cwd === "string") {
      this.workspaceCwd = data.workspace_cwd.trim();
    }
    if (Array.isArray(data.codex_models)) this.codexModels = data.codex_models;
    if (data.codex_defaults && typeof data.codex_defaults === "object") this.codexDefaults = data.codex_defaults;
    if ("codex_usage" in data) this.codexUsage = data.codex_usage || null;
    if (data.plugin_settings && typeof data.plugin_settings === "object") {
      const m = String(data.plugin_settings.subagent_trigger_mode || "").toLowerCase();
      if (m === "auto" || m === "manual") {
        this.subagentTriggerMode = m;
      }
    }
    if (
      this.mode === "panel" &&
      typeof data.focus_seq === "number" &&
      data.focus_seq > this.lastFocusSeq
    ) {
      this.lastFocusSeq = data.focus_seq;
      const targetRid = String(data.focused_run_id || "").trim();
      if (targetRid && (targetRid !== this.activeRunId || this.forceEmptyNewChat)) {
        this.forceEmptyNewChat = false;
        this.resetRunBuffer(targetRid);
        void this.pollNow(true, 0);
        return;
      }
    }
    if (this.forceEmptyNewChat) {
      this.render();
      return;
    }
    if (!data.has_run || !data.run) {
      if (this.activeRunId || this.events.length > 0) {
        this.resetRunBuffer("");
      }
      this.run = null;
      this.liveItems = [];
      this.pendingApprovals = [];
      this.render();
      return;
    }

    if (this.activeRunId && data.run.run_id !== this.activeRunId) {
      this.resetRunBuffer(data.run.run_id);
    }
    this.activeRunId = data.run.run_id;
    this.run = data.run;
    if (Array.isArray(data.events) && data.events.length > 0) this.mergeEvents(data.events);
    if (typeof data.latest_seq === "number") this.latestSeq = Math.max(this.latestSeq, data.latest_seq);
    if (typeof data.stream_seq === "number") this.lastStreamSeq = data.stream_seq;
    this.liveItems = Array.isArray(data.live_items) ? data.live_items : [];
    this.pendingApprovals = Array.isArray(data.pending_approvals) ? data.pending_approvals : [];
    for (const id of Array.from(this.resolvingApprovals)) {
      if (!this.pendingApprovals.some((p) => p.approval_id === id)) {
        this.resolvingApprovals.delete(id);
      }
    }
    this.render();
  }

  private mergeEvents(incoming: TraceEvent[]): void {
    for (const ev of incoming) {
      if (!ev || !ev.event_id) continue;
      if (!this.eventsById.has(ev.event_id)) {
        this.eventsById.set(ev.event_id, ev);
        this.events.push(ev);
      }
    }
    this.events.sort((a, b) => a.seq - b.seq);
  }

  private startClockLoop(): void {
    if (this.clockTimer !== null) return;
    this.clockTimer = window.setInterval(() => {
      if (!this.run || this.run.status !== "running") return;
      const nowServer = Date.now() + this.serverOffsetMs;
      if (this.run.turn_started_at_ms) {
        const elapsed = formatLiveDuration(Math.max(0, nowServer - this.run.turn_started_at_ms));
        const el = document.getElementById("ag-live-elapsed");
        if (el && el.textContent !== elapsed) el.textContent = elapsed;
        const inlineEl = document.getElementById("ag-inline-elapsed");
        if (inlineEl && inlineEl.textContent !== elapsed) inlineEl.textContent = elapsed;
      }
      for (const item of this.liveItems) {
        const durEl = document.getElementById(`ag-live-dur-${item.item_id}`);
        if (durEl && item.started_at_ms) {
          const baseMs = Number(durEl.dataset.baseMs || 0);
          const startedMs = Number(durEl.dataset.startedMs || item.started_at_ms);
          const next = formatLiveDuration(baseMs + Math.max(0, nowServer - startedMs));
          if (durEl.textContent !== next) durEl.textContent = next;
        }
      }
    }, 500);
  }

  // ---------------------------------------------------------------------------
  // Render Dispatcher
  // ---------------------------------------------------------------------------

  private render(): void {
    if (this.mode === "inline") {
      this.renderInlineSurface();
      return;
    }
    this.ensurePanelShell();
    this.patchHeader();
    this.patchSessionsPopover();
    this.patchSettingsPopover();
    this.patchPanelTrajectory();
    this.patchPendingApprovals();
    this.patchComposer();
  }

  // ---------------------------------------------------------------------------
  // Mode 1: 1:1 Native Inline Surface (Inside Antigravity Chat)
  // ---------------------------------------------------------------------------

  private ensureInlineShell(): void {
    if (this.inlineShellMounted) return;
    this.inlineShellMounted = true;
    this.root.innerHTML = `<div class="ag-inline-surface" id="ag-inline-surface"></div>`;
    this.bindDelegatedClicks();
  }

  private renderInlineSurface(): void {
    this.ensureInlineShell();
    const surface = document.getElementById("ag-inline-surface");
    if (!surface) return;

    // 1. Native Checklist Card for forge_create_run
    if (this.inlineToolName === "forge_create_run" && this.run) {
      const r = this.run;
      const done = r.stages.filter((s) => s.status === "passed" || s.status === "user_approved" || s.status === "completed").length;
      const sig = `create|${r.run_id}|${r.stages.map((s) => `${s.stage_id}:${s.status}`).join(",")}`;
      if (surface.dataset.sig === sig) return;
      surface.dataset.sig = sig;
      const rows = r.stages
        .map((st) => {
          const isDone = st.status === "passed" || st.status === "user_approved" || st.status === "completed";
          const ico = isDone
            ? icons.checkCircleMono(16)
            : st.status === "running"
              ? icons.loadingDots(16)
              : `<span class="ag-step-dot-pending"></span>`;
          return `<div class="ag-step-check-row ${st.status === "running" ? "is-active" : ""}">${ico}<span>${escapeHtml(st.title)}</span></div>`;
        })
        .join("");
      surface.innerHTML = `
        <div class="ag-disc-head-line">
          <span class="ag-disc-row" style="cursor:default;pointer-events:none">
            ${icons.subagent(13)}
            <span>${escapeHtml(r.title)}</span>
          </span>
          <span class="ag-steps-pill">${icons.stepRing(r.stages.length ? done / r.stages.length : 0, 12)}<span>${done}/${r.stages.length} steps</span></span>
        </div>
        <div class="ag-steps-card">${rows}</div>`;
      return;
    }

    // 2. Non-Expanding Inline Jumper ("Codex #1 · Task · 2m ↗") -> click opens/focuses right side pane
    let headBtn = document.getElementById("ag-inline-head-btn");
    if (!headBtn) {
      surface.innerHTML = `
        <div class="ag-inline-row-wrap">
          <button type="button" class="ag-inline-head" id="ag-inline-head-btn"></button>
          <span class="ag-inline-hint" id="ag-inline-hint"></span>
        </div>`;
      headBtn = document.getElementById("ag-inline-head-btn");
      headBtn?.addEventListener("click", () => {
        void this.openInlineRunInSidePane();
      });
    }
    if (!headBtn) return;

    const isZh = /^zh/i.test(this.hostLocale || "");
    headBtn.setAttribute("title", isZh ? "在右侧 Codex Forge 面板中查看" : "Open in Codex Forge side pane");

    if (!this.run) {
      if (headBtn.dataset.sig !== "connecting") {
        headBtn.dataset.sig = "connecting";
        const label = this.inlinePromptSummary
          ? `Starting Codex · ${this.inlinePromptSummary}`
          : "Starting Codex Subagent…";
        headBtn.innerHTML = `${icons.loadingDots(16)}${shimmerText(escapeHtml(label))}${icons.external(13)}`;
      }
      return;
    }

    const r = this.run;
    const stageId = this.inlineStageId || r.active_stage_id || "";
    const stageObj = r.stages.find((s) => s.stage_id === stageId) || r.stages[0];
    const thisRoundRunning = this.isInlineRoundRunning();

    const nowServer = Date.now() + this.serverOffsetMs;
    const elapsed =
      r.turn_started_at_ms && thisRoundRunning
        ? formatLiveDuration(Math.max(0, nowServer - r.turn_started_at_ms))
        : "";

    const promptText = extractPromptSummary(this.inlinePromptSummary, 60);
    const baseTitle = (stageObj?.title || r.title || "").trim();
    const isGenericTitle = !baseTitle || /^codex(?:\s+subagent)?$/i.test(baseTitle);
    const totalRounds = Number(stageObj?.current_round || 0);
    const roundBadge = this.inlineRound > 0 && (totalRounds > 1 || this.inlineRound > 1) ? ` #${this.inlineRound}` : "";

    let titleText = "";
    if (thisRoundRunning) {
      const focus = (r.active_focus || "").trim();
      titleText = focus && focus !== "Working…" ? focus : promptText || baseTitle || "Working…";
    } else if (this.inlineRound > 1 && promptText) {
      titleText = `Codex${roundBadge} · ${promptText}`;
    } else if (!isGenericTitle) {
      titleText = `Codex${roundBadge} · ${baseTitle}`;
    } else if (promptText) {
      titleText = `Codex${roundBadge} · ${promptText}`;
    } else {
      titleText = `Codex Subagent${roundBadge}`;
    }

    const receiptObj = (this.inlinePayload?.result?.receipt || null) as Record<string, any> | null;
    const turnStatus = String(receiptObj?.turn_status || this.inlinePayload?.result?.status || "");
    const isFailed = !thisRoundRunning && (turnStatus === "failed" || turnStatus === "interrupted");
    const metaParts: string[] = [];
    if (!thisRoundRunning) {
      const durMs = Number(receiptObj?.duration_ms || 0);
      const durStr = formatWorkedDuration(durMs);
      if (durStr) metaParts.push(durStr);
      const filesCount = Array.isArray(receiptObj?.files_touched) ? receiptObj.files_touched.length : 0;
      const cmdsCount = Number(receiptObj?.commands_total || 0);
      if (filesCount > 0) metaParts.push(`${filesCount} ${filesCount === 1 ? "file" : "files"}`);
      if (cmdsCount > 0) metaParts.push(`${cmdsCount} ${cmdsCount === 1 ? "cmd" : "cmds"}`);
      if (isFailed) metaParts.push(turnStatus);
    }
    const metaText = metaParts.join(" · ");

    const headSig = `${r.run_id}|${stageId}|${this.inlineRound}|${thisRoundRunning}|${isFailed}|${titleText}|${metaText}`;
    if (headBtn.dataset.sig !== headSig) {
      headBtn.dataset.sig = headSig;
      const leadIcon = thisRoundRunning
        ? icons.loadingDots(16)
        : isFailed
          ? icons.xCircle(13)
          : icons.subagent(13);
      headBtn.innerHTML = `
        ${leadIcon}
        <span class="ag-inline-title">${thisRoundRunning ? shimmerText(escapeHtml(titleText)) : escapeHtml(titleText)}</span>
        ${
          thisRoundRunning
            ? `<span class="ag-dur" id="ag-inline-elapsed">${elapsed}</span>`
            : metaText
              ? `<span class="ag-inline-meta ${isFailed ? "is-err" : ""}">${escapeHtml(metaText)}</span>`
              : ""
        }
        ${icons.external(13)}`;
    }
    if (this.inlineHintText) {
      const hintEl = document.getElementById("ag-inline-hint");
      if (hintEl) hintEl.textContent = this.inlineHintText;
    }
  }

  private async openInlineRunInSidePane(): Promise<void> {
    const rid = this.activeRunId || this.run?.run_id || "";
    if (!rid) return;
    const isZh = /^zh/i.test(this.hostLocale || "");
    let msg = isZh ? "请从右侧 + 打开 Codex Forge" : "Open Codex Forge from the side pane +";
    try {
      const target = extractStructured(await this.app.callServerTool({
        name: "forge_app_user_action",
        arguments: {
          action: "open_run",
          run_id: rid,
          ...(this.conversationId ? { conversation_id: this.conversationId } : {}),
        },
      }));
      if (target?.uri) {
        const response = await this.app.request(
          { method: "com.google.antigravity/toggle-aux-pane",
            params: { tabType: "fileView", uri: target.uri } } as any,
          z.object({ isError: z.boolean().optional() }).passthrough(),
        );
        if (!response?.isError) return;
      } else {
        msg = target?.error || (isZh ? "无法定位会话" : "Session unavailable");
      }
    } catch {
    }
    this.inlineHintText = msg;
    const el = document.getElementById("ag-inline-hint");
    if (el) el.textContent = msg;
    if (this.inlineHintTimer !== null) window.clearTimeout(this.inlineHintTimer);
    this.inlineHintTimer = window.setTimeout(() => {
      this.inlineHintText = "";
      const cur = document.getElementById("ag-inline-hint");
      if (cur) cur.textContent = "";
    }, 2400);
  }

  // ---------------------------------------------------------------------------
  // Mode 2 & 3: Full 1:1 Native Antigravity 2.0 Panel
  // ---------------------------------------------------------------------------

  private ensurePanelShell(): void {
    if (this.shellMounted) return;
    this.shellMounted = true;

    this.root.innerHTML = `
      <div class="ag-shell">
        <div class="ag-main">
          <header class="ag-header" id="ag-header"></header>
          <div class="ag-sessions-pop-host" id="ag-sessions-pop-host"></div>
          <div class="ag-settings-pop-host" id="ag-settings-pop-host"></div>

          <div class="ag-trajectory-scroll" id="ag-scroll">
            <div class="ag-trajectory" id="ag-trajectory">
              <div id="ag-empty-host"></div>
              <div id="ag-timeline" style="display:flex;flex-direction:column;gap:12px;"></div>
            </div>
          </div>

          <button type="button" class="ag-jump-live" id="ag-jump-live" title="Scroll to bottom">
            ${icons.arrowDown(16)}
          </button>

          <div class="ag-composer-wrap" id="ag-composer-wrap">
            <div class="ag-approval-host" id="ag-approval-host"></div>
            <div class="ag-composer">
              <div class="ag-composer-card">
                <textarea
                  id="ag-composer-input"
                  class="ag-composer-input"
                  rows="1"
                  placeholder="Ask Codex anything…"
                ></textarea>
                <div class="ag-composer-foot">
                  <div class="ag-composer-left">
                    <button type="button" class="ag-round-btn" id="ag-plus-btn" aria-label="Add context" aria-expanded="false">${icons.plus(16)}</button>
                    <button type="button" class="ag-composer-pill" id="ag-target-pill" aria-label="Select model" aria-expanded="false">
                      <span class="ag-pill-ico" id="ag-composer-model-ico">${icons.openai(14)}</span>
                      <span id="ag-composer-model-label">Codex</span>
                      <span class="ag-pill-sub" id="ag-composer-effort"></span>
                      ${icons.chevronDown(14)}
                    </button>
                    <span class="ag-toast" id="ag-toast"></span>
                  </div>
                  <div class="ag-composer-right">
                    <button type="button" class="ag-composer-pill ag-composer-pill-muted" id="ag-sandbox-label" aria-label="Agent permissions" aria-expanded="false">
                      <span class="ag-pill-ico" id="ag-sandbox-ico">${icons.permissions(14)}</span><span id="ag-sandbox-text">Auto</span>${icons.chevronDown(14)}
                    </button>
                    <button type="button" class="ag-ctx-ring" id="ag-ctx-ring" aria-label="Context window"></button>
                    <button type="button" class="ag-stop-btn" id="ag-stop-btn" style="display:none" title="Stop Codex">
                      ${icons.stop(11)}
                    </button>
                    <button type="button" class="ag-send-btn" id="ag-send-btn" title="Send" disabled>
                      ${icons.sendRight(16)}
                    </button>
                  </div>
                </div>
              </div>
              <div class="ag-popover-host" id="ag-popover-host"></div>
            </div>
          </div>
        </div>
      </div>`;

    this.bindShellEvents();
  }

  private bindShellEvents(): void {
    const scrollEl = document.getElementById("ag-scroll");
    const jumpBtn = document.getElementById("ag-jump-live");

    scrollEl?.addEventListener("scroll", () => {
      if (!scrollEl) return;
      const distBottom = scrollEl.scrollHeight - scrollEl.scrollTop - scrollEl.clientHeight;
      this.stickyBottom = distBottom <= 56;
      if (jumpBtn) {
        jumpBtn.classList.toggle("is-visible", distBottom > 80);
      }
      document.getElementById("ag-header")?.classList.toggle("is-scrolled", scrollEl.scrollTop > 4);
    });

    jumpBtn?.addEventListener("click", () => {
      this.stickyBottom = true;
      jumpBtn.classList.remove("is-visible");
      this.scrollToBottom(true);
    });

    const toggleMenu = (which: "plus" | "model" | "perms" | "ctx") => {
      if (this.sessionsMenuOpen) {
        this.sessionsMenuOpen = false;
        this.patchHeader();
        this.patchSessionsPopover();
      }
      if (this.settingsOpen) {
        this.settingsOpen = false;
        this.patchHeader();
        this.patchSettingsPopover();
      }
      this.openMenu = this.openMenu === which ? "none" : which;
      this.modelSubmenuId = null;
      this.modelHoverId = null;
      this.renderPopover();
      if (this.openMenu === "ctx" && this.hasCodexUsage()) {
        void this.refreshCodexUsage(true);
      }
    };
    document.getElementById("ag-plus-btn")?.addEventListener("click", () => toggleMenu("plus"));
    document.getElementById("ag-target-pill")?.addEventListener("click", () => toggleMenu("model"));
    document.getElementById("ag-sandbox-label")?.addEventListener("click", () => toggleMenu("perms"));
    document.getElementById("ag-ctx-ring")?.addEventListener("click", () => toggleMenu("ctx"));
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (this.openMenu !== "none") {
          this.openMenu = "none";
          this.renderPopover();
        }
        if (this.sessionsMenuOpen) {
          this.sessionsMenuOpen = false;
          this.patchHeader();
          this.patchSessionsPopover();
        }
        if (this.settingsOpen) {
          this.settingsOpen = false;
          this.patchHeader();
          this.patchSettingsPopover();
        }
        if (this.projectMenuOpen) {
          this.projectMenuOpen = false;
          this.addingCustomProject = false;
          this.projectSearchQuery = "";
          this.patchPanelTrajectory();
        }
      }
    });

    // Hover-driven "Thinking effort" flyout, exactly like the native model menu.
    this.root.addEventListener("mouseover", (e) => {
      const t = e.target as HTMLElement | null;
      if (!t) return;
      const info = t.closest<HTMLElement>(".ag-effort-info");
      if (info) {
        if (this.effortHideTimer !== null) {
          window.clearTimeout(this.effortHideTimer);
          this.effortHideTimer = null;
        }
        this.showTooltip(info);
        return;
      }
      const row = t.closest<HTMLElement>("[data-model-hover]");
      if (row) {
        this.showEffortPopover(row.dataset.modelHover || "", row);
        return;
      }
      if (t.closest("#ag-effort-pop")) {
        if (this.effortHideTimer !== null) {
          window.clearTimeout(this.effortHideTimer);
          this.effortHideTimer = null;
        }
        return;
      }
      if (this.modelHoverId) this.scheduleEffortHide();
    });

    this.root.addEventListener("mouseout", (e) => {
      const t = e.target as HTMLElement | null;
      if (!t || !t.closest(".ag-effort-info")) return;
      const to = e.relatedTarget instanceof Element ? (e.relatedTarget as HTMLElement) : null;
      if (to && to.closest(".ag-effort-info") === t.closest(".ag-effort-info")) return;
      this.hideTooltip();
    });

    const input = document.getElementById("ag-composer-input") as HTMLTextAreaElement | null;
    const sendBtn = document.getElementById("ag-send-btn") as HTMLButtonElement | null;

    input?.addEventListener("input", () => {
      input.style.height = "auto";
      input.style.height = `${Math.min(120, Math.max(40, input.scrollHeight))}px`;
      const hasText = input.value.trim().length > 0;
      if (sendBtn) {
        sendBtn.disabled = !hasText;
        if (this.run?.status === "running") {
          sendBtn.style.display = hasText ? "inline-flex" : "none";
        }
      }
    });

    input?.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        void this.handleComposerSubmit();
      }
    });

    sendBtn?.addEventListener("click", () => void this.handleComposerSubmit());
    document.getElementById("ag-stop-btn")?.addEventListener("click", () => void this.handleInterrupt());

    this.bindDelegatedClicks();
  }

  private bindDelegatedClicks(): void {
    if (this.delegatedBound) return;
    this.delegatedBound = true;

    this.root.addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      if (!target) return;

      const popItem = target.closest<HTMLElement>("[data-pop-action]");
      if (popItem) {
        this.handlePopoverAction(popItem.dataset.popAction || "");
        return;
      }
      if (
        this.openMenu !== "none" &&
        !target.closest("#ag-popover-host") &&
        !target.closest("#ag-plus-btn, #ag-target-pill, #ag-sandbox-label, #ag-ctx-ring")
      ) {
        this.openMenu = "none";
        this.modelSubmenuId = null;
        this.renderPopover();
      }

      if (
        this.sessionsMenuOpen &&
        !target.closest("#ag-sessions-pop-host") &&
        !target.closest("#ag-sessions-trigger")
      ) {
        this.sessionsMenuOpen = false;
        this.patchHeader();
        this.patchSessionsPopover();
      }

      if (
        this.settingsOpen &&
        !target.closest("#ag-settings-pop-host") &&
        !target.closest("#ag-settings-toggle")
      ) {
        this.settingsOpen = false;
        this.patchHeader();
        this.patchSettingsPopover();
      }

      if (
        this.projectMenuOpen &&
        !target.closest("#ag-proj-popover") &&
        !target.closest("[data-edit-cwd]")
      ) {
        this.projectMenuOpen = false;
        this.addingCustomProject = false;
        this.projectSearchQuery = "";
        this.patchPanelTrajectory();
      }

      const linkEl = target.closest<HTMLElement>("[data-open-link]");
      if (linkEl) {
        e.preventDefault();
        const url = linkEl.dataset.openLink;
        if (url && this.canOpenLinks) void this.app.openLink({ url });
        return;
      }

      const fileUriEl = target.closest<HTMLElement>("[data-open-file-uri]");
      if (fileUriEl) {
        e.preventDefault();
        const uri = fileUriEl.dataset.openFileUri || "";
        if (uri) void this.openUriInAntigravity(uri);
        return;
      }

      const copyBtn = target.closest<HTMLElement>("[data-copy-code]");
      if (copyBtn) {
        const pre = copyBtn.closest(".ag-code-block, .ag-term-card")?.querySelector("pre");
        if (pre) {
          void navigator.clipboard?.writeText(pre.textContent || "");
          this.flashCopied(copyBtn);
        }
        return;
      }

      const copyMsgBtn = target.closest<HTMLElement>("[data-copy-msg]");
      if (copyMsgBtn) {
        const container = copyMsgBtn.closest<HTMLElement>("[data-raw-text]");
        const rawText = container?.dataset.rawText || "";
        void navigator.clipboard?.writeText(rawText);
        this.showToast("Copied");
        return;
      }

      const promptBubble = target.closest<HTMLElement>("[data-toggle-prompt]");
      if (promptBubble && !target.closest("button, a")) {
        const sel = window.getSelection?.()?.toString() || "";
        if (!sel) {
          const body = promptBubble.querySelector<HTMLElement>(".ag-user-text");
          if (body) {
            body.classList.toggle("is-collapsed");
          }
        }
        return;
      }

      // Toggle native "[○ 5/5 steps]" checklist card
      const stepsBtn = target.closest<HTMLElement>("[data-toggle-steps-card]");
      if (stepsBtn) {
        const key = stepsBtn.dataset.toggleStepsCard || "";
        const card = document.getElementById(`ag-steps-card-${key}`);
        if (card) {
          const next = !card.classList.contains("is-open");
          card.classList.toggle("is-open", next);
          this.stepsCardOpenMap.set(key, next);
        }
        return;
      }

      // Accordion toggle
      const accBtn = target.closest<HTMLElement>("[data-toggle-acc]");
      if (accBtn) {
        const key = accBtn.dataset.toggleAcc || "";
        const host = accBtn.closest<HTMLElement>("[data-acc-container]");
        if (host && key) {
          const nextOpen = !host.classList.contains("is-open");
          host.classList.toggle("is-open", nextOpen);
          this.openMap.set(key, nextOpen);
          this.userToggledKeys.add(key);
        }
        return;
      }

      const diffBtn = target.closest<HTMLElement>("[data-toggle-diff]");
      if (diffBtn) {
        void this.toggleFileDiff(
          diffBtn.dataset.toggleDiff || "",
          diffBtn.dataset.stageId || "",
          Number(diffBtn.dataset.round || 0),
          diffBtn.dataset.diffTarget || ""
        );
        return;
      }

      const openFileBtn = target.closest<HTMLElement>("[data-open-file]");
      if (openFileBtn) {
        void this.openFileInAntigravity(openFileBtn.dataset.openFile || "");
        return;
      }

      const fullOutBtn = target.closest<HTMLElement>("[data-load-full-event]");
      if (fullOutBtn) {
        void this.loadFullEventOutput(fullOutBtn.dataset.loadFullEvent || "", fullOutBtn);
        return;
      }

      const editCwdBtn = target.closest<HTMLElement>("[data-edit-cwd]");
      if (editCwdBtn) {
        this.projectMenuOpen = !this.projectMenuOpen;
        this.addingCustomProject = false;
        this.projectSearchQuery = "";
        if (this.projectMenuOpen) {
          if (this.sessionsMenuOpen) {
            this.sessionsMenuOpen = false;
            this.patchHeader();
            this.patchSessionsPopover();
          }
          if (this.openMenu !== "none") {
            this.openMenu = "none";
            this.renderPopover();
          }
          void this.pollNow(true, 0);
        }
        this.patchPanelTrajectory();
        if (this.projectMenuOpen) {
          (document.getElementById("ag-proj-search") as HTMLInputElement | null)?.focus();
        }
        return;
      }

      const selectProjBtn = target.closest<HTMLElement>("[data-select-project-cwd]");
      if (selectProjBtn) {
        const chosen = selectProjBtn.dataset.selectProjectCwd || "";
        if (chosen) {
          this.draftCwd = chosen;
          this.workWithoutProject = false;
        }
        this.projectMenuOpen = false;
        this.addingCustomProject = false;
        this.projectSearchQuery = "";
        this.patchPanelTrajectory();
        void this.pollNow(true, 0);
        return;
      }

      if (target.closest("[data-project-new]")) {
        this.addingCustomProject = !this.addingCustomProject;
        this.patchProjectPopoverBody();
        if (this.addingCustomProject) {
          const inp = document.getElementById("ag-proj-custom-input") as HTMLInputElement | null;
          if (inp) {
            inp.focus();
            inp.select();
          }
        }
        return;
      }

      if (target.closest("[data-project-none]")) {
        this.workWithoutProject = true;
        this.draftCwd = "";
        this.projectMenuOpen = false;
        this.addingCustomProject = false;
        this.projectSearchQuery = "";
        this.patchPanelTrajectory();
        return;
      }

      const approvalBtn = target.closest<HTMLElement>("[data-approval-decision]");
      if (approvalBtn) {
        const aid = approvalBtn.dataset.approvalId || "";
        const dec = approvalBtn.dataset.approvalDecision || "deny";
        if (aid) void this.handleApprovalDecision(aid, dec === "allow" ? "allow" : "deny");
        return;
      }

      const runBtn = target.closest<HTMLElement>("[data-select-run]");
      if (runBtn) {
        const rid = runBtn.dataset.selectRun || "";
        this.sessionsMenuOpen = false;
        this.patchHeader();
        this.patchSessionsPopover();
        if (rid && (rid !== this.activeRunId || this.forceEmptyNewChat)) {
          const selected = this.runs.find((item) => item.run_id === rid);
          if (selected && this.conversationId.startsWith("panel-")) {
            this.changePanelConversation(selected.conversation_id || "");
          }
          this.switchRun(rid, true);
        }
        return;
      }

      if (target.closest("[data-new-chat]")) {
        this.sessionsMenuOpen = false;
        this.startNewChatDraft();
        return;
      }

      if (target.closest("#ag-sessions-trigger")) {
        this.sessionsMenuOpen = !this.sessionsMenuOpen;
        if (this.sessionsMenuOpen && this.settingsOpen) {
          this.settingsOpen = false;
          this.patchSettingsPopover();
        }
        if (this.sessionsMenuOpen && this.openMenu !== "none") {
          this.openMenu = "none";
          this.modelSubmenuId = null;
          this.renderPopover();
        }
        this.patchHeader();
        this.patchSessionsPopover();
        if (this.sessionsMenuOpen) void this.pollNow(true, 0);
        return;
      }

      if (target.closest("#ag-settings-toggle")) {
        this.settingsOpen = !this.settingsOpen;
        if (this.settingsOpen && this.sessionsMenuOpen) {
          this.sessionsMenuOpen = false;
          this.patchSessionsPopover();
        }
        if (this.settingsOpen && this.openMenu !== "none") {
          this.openMenu = "none";
          this.modelSubmenuId = null;
          this.renderPopover();
        }
        this.patchHeader();
        this.patchSettingsPopover();
        return;
      }

      const triggerOpt = target.closest<HTMLElement>("[data-subagent-trigger-mode]");
      if (triggerOpt) {
        const mode = triggerOpt.dataset.subagentTriggerMode;
        if (mode === "auto" || mode === "manual") {
          void this.setSubagentTriggerMode(mode);
        }
        return;
      }
    });
  }

  private flashCopied(btn: HTMLElement): void {
    const label = btn.querySelector("span");
    if (label) {
      const orig = label.textContent;
      label.textContent = "Copied";
      window.setTimeout(() => {
        label.textContent = orig;
      }, 1200);
      return;
    }
    const origIcon = btn.innerHTML;
    const origTitle = btn.getAttribute("title") || "";
    btn.innerHTML = icons.check(14);
    btn.setAttribute("title", "Copied");
    window.setTimeout(() => {
      btn.innerHTML = origIcon;
      btn.setAttribute("title", origTitle);
    }, 1200);
  }

  private startNewChatDraft(): void {
    this.forceEmptyNewChat = true;
    this.run = null;
    this.resetRunBuffer("");
    this.render();
    (document.getElementById("ag-composer-input") as HTMLTextAreaElement | null)?.focus();
  }

  // ---------------------------------------------------------------------------
  // Active Model / Permissions Resolution & Composer Popovers
  // ---------------------------------------------------------------------------

  private getEffectiveModelId(): string {
    return (
      (this.run?.model || "").trim() ||
      this.selectedModel ||
      this.codexDefaults?.model ||
      this.codexModels[0]?.id ||
      ""
    );
  }

  private getEffectiveEffort(modelId?: string): string {
    const mid = modelId ?? this.getEffectiveModelId();
    const reg = this.codexModels.find((m) => m.id === mid);
    const cur = (this.run?.reasoning_effort || "").trim() || this.selectedEffort || this.codexDefaults?.reasoning_effort || "";
    if (cur && reg && reg.supported_reasoning_efforts.length > 0) {
      const supported = reg.supported_reasoning_efforts.some((e) => e.effort === cur);
      if (supported) return cur;
    }
    return cur || reg?.default_reasoning_effort || "medium";
  }

  private getEffectivePerm(): PermModeDef {
    const sb = (this.run?.sandbox || "").trim() || this.selectedSandbox || this.codexDefaults?.sandbox || "workspace-write";
    const ap =
      (this.run?.approval_policy || "").trim() ||
      this.selectedApproval ||
      this.codexDefaults?.approval_policy ||
      "never";
    return resolvePermMode(sb, ap);
  }

  private getSettingsPerm(): PermModeDef {
    const sb = this.codexDefaults?.sandbox || "workspace-write";
    const ap = this.codexDefaults?.approval_policy || "never";
    return resolvePermMode(sb, ap);
  }

  private modelIcon(modelId: string, size = 15): string {
    const found = this.codexModels.find((m) => m.id === modelId);
    const fam = found?.family || (/gpt|^o[134]|codex/i.test(modelId) ? "openai" : "other");
    return fam === "openai" ? icons.openai(size) : icons.modelOther(size);
  }

  private async applyConfigChange(patch: {
    model?: string;
    reasoning_effort?: string;
    sandbox?: string;
    approval_policy?: string;
  }): Promise<void> {
    if (patch.model !== undefined) this.selectedModel = patch.model;
    if (patch.reasoning_effort !== undefined) this.selectedEffort = patch.reasoning_effort;
    if (patch.sandbox !== undefined) this.selectedSandbox = patch.sandbox;
    if (patch.approval_policy !== undefined) this.selectedApproval = patch.approval_policy;

    if (this.run) {
      if (patch.model !== undefined) this.run.model = patch.model;
      if (patch.reasoning_effort !== undefined) this.run.reasoning_effort = patch.reasoning_effort;
      if (patch.sandbox !== undefined) this.run.sandbox = patch.sandbox;
      if (patch.approval_policy !== undefined) this.run.approval_policy = patch.approval_policy;
    }
    this.patchComposer();

    try {
      const res = await this.app.callServerTool({
        name: "forge_app_user_action",
        arguments: {
          run_id: this.run?.run_id || "",
          ...(this.conversationId ? { conversation_id: this.conversationId } : {}),
          action: "set_config",
          ...patch,
        },
      });
      const sc = extractStructured(res);
      if (sc?.run && this.run && sc.run.run_id === this.run.run_id) {
        this.run = sc.run as RunMeta;
        this.patchComposer();
      }
    } catch (err) {
      this.showToast(`Config update error: ${String(err)}`);
    }
  }

  private async refreshRegisteredModels(): Promise<void> {
    if (this.refreshingModels) return;
    this.refreshingModels = true;
    this.renderPopover();
    try {
      const res = await this.app.callServerTool({
        name: "forge_app_user_action",
        arguments: { action: "refresh_models" },
      });
      const sc = extractStructured(res);
      if (Array.isArray(sc?.codex_models)) this.codexModels = sc.codex_models;
      if (sc?.codex_defaults && typeof sc.codex_defaults === "object") this.codexDefaults = sc.codex_defaults;
      if (sc && "codex_usage" in sc) this.codexUsage = (sc.codex_usage as CodexUsage | null) || null;
      this.showToast(`Synced ${this.codexModels.length} Codex models`);
    } catch {
      this.showToast("Failed to sync Codex models");
    } finally {
      this.refreshingModels = false;
      this.patchComposer();
    }
  }

  private hasCodexUsage(): boolean {
    const u = this.codexUsage;
    return Boolean(u && u.available && Array.isArray(u.buckets) && u.buckets.length > 0);
  }

  private formatResetTime(resetsAtSec?: number | null): string {
    if (!resetsAtSec || !Number.isFinite(resetsAtSec)) return "";
    const nowSec = Math.floor((Date.now() + this.serverOffsetMs) / 1000);
    const diff = resetsAtSec - nowSec;
    if (diff <= 0) return "Resets soon";
    if (diff < 3600) {
      return `Resets in ${Math.max(1, Math.ceil(diff / 60))}m`;
    }
    if (diff < 86400) {
      const h = Math.floor(diff / 3600);
      const m = Math.floor((diff % 3600) / 60);
      return m > 0 ? `Resets in ${h}h ${m}m` : `Resets in ${h}h`;
    }
    const d = Math.floor(diff / 86400);
    const h = Math.floor((diff % 86400) / 3600);
    return h > 0 ? `Resets in ${d}d ${h}h` : `Resets in ${d}d`;
  }

  private async refreshCodexUsage(silent = false): Promise<void> {
    if (this.refreshingUsage) return;
    this.refreshingUsage = true;
    if (!silent) this.renderPopover();
    try {
      const res = await this.app.callServerTool({
        name: "forge_app_user_action",
        arguments: { action: "refresh_usage" },
      });
      const sc = extractStructured(res);
      if (sc && "codex_usage" in sc) {
        this.codexUsage = (sc.codex_usage as CodexUsage | null) || null;
      }
      if (!silent) {
        this.showToast(this.hasCodexUsage() ? "Updated Codex usage" : "No subscription usage found");
      }
    } catch {
      if (!silent) this.showToast("Failed to refresh usage");
    } finally {
      this.refreshingUsage = false;
      this.renderPopover();
    }
  }

  private getDisplayModels(): CodexRegisteredModel[] {
    if (this.codexModels.length > 0) return this.codexModels;
    const activeId = this.getEffectiveModelId();
    const activeEffort = this.getEffectiveEffort(activeId);
    if (!activeId) return [];
    return [
      {
        id: activeId,
        display_name: formatShortModelLabel(activeId),
        family: /gpt|^o[134]|codex/i.test(activeId) ? "openai" : "other",
        is_default: true,
        default_reasoning_effort: activeEffort,
        supported_reasoning_efforts: [
          { effort: "low" },
          { effort: "medium" },
          { effort: "high" },
          { effort: "xhigh" },
          { effort: "max" },
          { effort: "ultra" },
        ],
      },
    ];
  }

  private handlePopoverAction(action: string): void {
    if (action === "model-back") {
      this.modelSubmenuId = null;
      this.renderPopover();
      return;
    }
    if (action === "open-usage") {
      this.modelSubmenuId = null;
      this.modelHoverId = null;
      this.openMenu = "ctx";
      this.renderPopover();
      if (this.hasCodexUsage()) void this.refreshCodexUsage(true);
      return;
    }
    if (action === "refresh-usage") {
      void this.refreshCodexUsage(false);
      return;
    }
    if (action === "refresh-models") {
      void this.refreshRegisteredModels();
      return;
    }
    if (action.startsWith("model-efforts:")) {
      this.modelSubmenuId = action.slice("model-efforts:".length);
      this.renderPopover();
      return;
    }
    if (action.startsWith("model-select:")) {
      const mid = action.slice("model-select:".length);
      const curModel = this.getEffectiveModelId();
      const targetModel = this.getDisplayModels().find((m) => m.id === mid);
      // Clicking the already-selected model opens its reasoning effort picker
      if (mid === curModel && targetModel && targetModel.supported_reasoning_efforts.length > 1) {
        this.modelSubmenuId = mid;
        this.renderPopover();
        return;
      }
      const nextEffort = this.getEffectiveEffort(mid);
      this.openMenu = "none";
      this.modelSubmenuId = null;
      void this.applyConfigChange({ model: mid, reasoning_effort: nextEffort });
      return;
    }
    if (action.startsWith("effort-select:")) {
      const payload = action.slice("effort-select:".length);
      const sep = payload.lastIndexOf("|");
      if (sep > 0) {
        const mid = payload.slice(0, sep);
        const eff = payload.slice(sep + 1);
        this.openMenu = "none";
        this.modelSubmenuId = null;
        void this.applyConfigChange({ model: mid, reasoning_effort: eff });
      }
      return;
    }
    if (action.startsWith("perm:")) {
      const key = action.slice(5) as PermModeKey;
      const mode = PERM_MODES.find((p) => p.key === key);
      if (mode) {
        this.openMenu = "none";
        void this.applyConfigChange({ sandbox: mode.sandbox, approval_policy: mode.approvalPolicy });
      }
      return;
    }
    if (action === "files" || action === "folder" || action === "mentions") {
      this.insertIntoComposer("@");
      return;
    }
    if (action === "actions") {
      this.insertIntoComposer("/");
      return;
    }
    this.openMenu = "none";
    this.renderPopover();
    this.showToast("Not available in Codex subagent panel");
  }

  private insertIntoComposer(text: string): void {
    const input = document.getElementById("ag-composer-input") as HTMLTextAreaElement | null;
    this.openMenu = "none";
    this.modelSubmenuId = null;
    this.renderPopover();
    if (!input) return;
    input.focus();
    const start = input.selectionStart ?? input.value.length;
    const end = input.selectionEnd ?? input.value.length;
    input.value = input.value.slice(0, start) + text + input.value.slice(end);
    input.selectionStart = input.selectionEnd = start + text.length;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }

  private renderPopover(): void {
    const host = document.getElementById("ag-popover-host");
    if (!host) return;
    const expanded: Record<string, boolean> = {
      "ag-plus-btn": this.openMenu === "plus",
      "ag-target-pill": this.openMenu === "model",
      "ag-sandbox-label": this.openMenu === "perms",
      "ag-ctx-ring": this.openMenu === "ctx",
    };
    for (const [id, val] of Object.entries(expanded)) {
      document.getElementById(id)?.setAttribute("aria-expanded", String(val));
    }
    if (this.openMenu === "none") {
      this.modelHoverId = null;
      // Native overlays fade/scale out over 150ms (data-ending-style) instead of
      // vanishing; keep the node mounted until that transition finishes.
      const closing = host.querySelector<HTMLElement>(".ag-popover");
      if (closing) {
        closing.classList.add("is-closing");
        if (this.popCloseTimer !== null) window.clearTimeout(this.popCloseTimer);
        this.popCloseTimer = window.setTimeout(() => {
          this.popCloseTimer = null;
          const still = host.querySelector(".ag-popover.is-closing");
          if (still) {
            host.innerHTML = "";
            host.dataset.sig = "";
          }
        }, 150);
      } else {
        host.innerHTML = "";
        host.dataset.sig = "";
      }
      this.hideTooltip();
      return;
    }
    if (this.popCloseTimer !== null) {
      window.clearTimeout(this.popCloseTimer);
      this.popCloseTimer = null;
    }
    host.querySelector<HTMLElement>(".ag-popover.is-closing")?.classList.remove("is-closing");
    const html =
      this.openMenu === "plus"
        ? this.plusMenuHtml()
        : this.openMenu === "model"
          ? this.modelMenuHtml()
          : this.openMenu === "perms"
            ? this.permsMenuHtml()
            : this.ctxMenuHtml();
    if (host.dataset.sig !== html) {
      host.dataset.sig = html;
      host.innerHTML = html;
      this.positionPopover();
    }
    // Background re-renders must not dismiss a tooltip whose icon is still mounted.
    if (!host.querySelector(".ag-effort-info")) this.hideTooltip();
  }

  /** Anchor the popover to its trigger button exactly like the native overlays. */
  private positionPopover(): void {
    const host = document.getElementById("ag-popover-host");
    const pop = host?.querySelector<HTMLElement>(".ag-popover");
    if (!host || !pop) return;
    const openerId =
      this.openMenu === "plus"
        ? "ag-plus-btn"
        : this.openMenu === "model"
          ? "ag-target-pill"
          : this.openMenu === "perms"
            ? "ag-sandbox-label"
            : "ag-ctx-ring";
    const btn = document.getElementById(openerId);
    if (!btn) return;
    const br = btn.getBoundingClientRect();
    const hr = host.getBoundingClientRect();
    pop.classList.add("ag-anchored");
    pop.style.bottom = `${Math.round(hr.bottom - br.top + 4)}px`;
    if (this.openMenu === "plus" || this.openMenu === "model") {
      const leftPx = Math.max(0, Math.round(br.left - hr.left));
      pop.style.left = `${leftPx}px`;
    } else {
      const rightPx = Math.max(0, Math.round(hr.right - br.right));
      pop.style.right = `${rightPx}px`;
    }
  }

  /** Native 1:1 "Add Context" menu (+ button). */
  private plusMenuHtml(): string {
    const items: Array<{ act: string; label: string; ico: string; trail?: string }> = [
      { act: "files", label: "Files", ico: icons.attachFile(14) },
      { act: "folder", label: "Folder", ico: icons.folder(14) },
      { act: "mentions", label: "Mentions", ico: icons.mentions(14) },
      { act: "actions", label: "Actions", ico: icons.actionsSlash(14) },
      { act: "browser", label: "Browser", ico: icons.browser(14) },
      { act: "drive", label: "Drive", ico: icons.drive(14), trail: "Set up" },
    ];
    return `
      <div class="ag-popover ag-pop-context is-left" role="menu">
        <div class="ag-overlay-head">Add Context</div>
        ${items
          .map(
            (it) =>
              `<button type="button" class="ag-overlay-item" role="menuitem" data-pop-action="${it.act}">
                <span class="ag-oi-ico">${it.ico}</span>
                <span class="ag-oi-title">${it.label}</span>
                ${it.trail ? `<span class="ag-oi-link">${it.trail}</span>` : ""}
              </button>`
          )
          .join("")}
      </div>`;
  }

  /** Native 1:1 "Model" selector menu — strictly registered Codex models (zero Gemini). */
  private modelMenuHtml(): string {
    const activeId = this.getEffectiveModelId();
    const activeEffort = this.getEffectiveEffort(activeId);
    const models = this.getDisplayModels();
    const isStaleBackend = this.codexModels.length === 0;

    const providerName = (this.codexDefaults?.model_provider || "codex").trim();
    const providerTitle = providerName ? `Codex · ${providerName}` : "Codex CLI";
    const rowsHtml = models
      .map((m) => {
        const isSel = m.id === activeId;
        const effText = formatEffortLabel(isSel ? activeEffort : m.default_reasoning_effort);
        const badgeHtml = m.is_default
          ? `<span class="ag-overlay-badge">Default${icons.info(12)}</span>`
          : "";
        return `
          <div class="ag-model-row-wrap" data-model-hover="${escapeHtml(m.id)}">
            <button type="button" class="ag-overlay-item ag-model-item${isSel ? " is-selected" : ""}" role="menuitem" data-pop-action="model-select:${escapeHtml(m.id)}" title="${escapeHtml(m.description || m.id)}">
              <span class="ag-oi-ico">${this.modelIcon(m.id, 14)}</span>
              <span class="ag-oi-model">${escapeHtml(m.display_name)}</span>
              ${effText ? `<span class="ag-oi-sub ag-effort-link">${escapeHtml(effText)}</span>` : ""}
              ${badgeHtml}
              ${
                isSel
                  ? `<span class="ag-overlay-check ag-check-idle">${icons.check(14)}</span>
                     <span class="ag-overlay-check is-dim ag-effort-trigger ag-check-hover">${icons.chevronRight(14)}</span>`
                  : `<span class="ag-overlay-check is-dim ag-effort-trigger">${icons.chevronRight(14)}</span>`
              }
            </button>
          </div>`;
      })
      .join("");

    const footSub = isStaleBackend
      ? "Reload codex-forge MCP to sync models"
      : `${models.length} registered model${models.length === 1 ? "" : "s"}`;

    const usageMenuHtml = this.hasCodexUsage()
      ? `<div class="ag-overlay-sep"></div>
        <button type="button" class="ag-overlay-item ag-model-item" role="menuitem" data-pop-action="open-usage">
          <span class="ag-oi-ico">${icons.speed(16)}</span>
          <span class="ag-oi-title">View Usage</span>
          <span class="ag-overlay-check is-dim">${icons.chevronRight(14)}</span>
        </button>`
      : "";

    return `
      <div class="ag-popover ag-pop-model is-left" role="menu">
        <div class="ag-overlay-head">Model</div>
        <div class="ag-model-list">${rowsHtml || `<div class="ag-overlay-empty">No Codex models found</div>`}</div>
        ${usageMenuHtml}
        <div class="ag-overlay-sep"></div>
        <div class="ag-model-foot">
          <div class="ag-model-foot-info">
            <div class="ag-model-foot-title">${escapeHtml(providerTitle)}</div>
            <div class="ag-model-foot-sub">${escapeHtml(footSub)}</div>
          </div>
          <button type="button" class="ag-model-foot-btn" data-pop-action="refresh-models" ${this.refreshingModels ? "disabled" : ""}>
            ${this.refreshingModels ? "Syncing…" : "Refresh"}
          </button>
        </div>
        <div class="ag-effort-pop" id="ag-effort-pop" hidden></div>
      </div>`;
  }

  /** Native hover flyout: "Thinking effort" card floating right of the model row, clamped to viewport. */
  private showEffortPopover(modelId: string, rowEl: HTMLElement): void {
    if (this.effortHideTimer !== null) {
      window.clearTimeout(this.effortHideTimer);
      this.effortHideTimer = null;
    }
    const pop = document.getElementById("ag-effort-pop");
    const menu = rowEl.closest<HTMLElement>(".ag-pop-model");
    const target = this.getDisplayModels().find((m) => m.id === modelId);
    if (!pop || !menu || !target) return;
    if (this.modelHoverId === modelId && !pop.hidden) return;
    this.modelHoverId = modelId;

    const activeId = this.getEffectiveModelId();
    const activeEffort = this.getEffectiveEffort(activeId);
    const cur = target.id === activeId ? activeEffort : target.default_reasoning_effort || activeEffort;
    const effList =
      target.supported_reasoning_efforts && target.supported_reasoning_efforts.length > 0
        ? target.supported_reasoning_efforts
        : [{ effort: "low" }, { effort: "medium" }, { effort: "high" }, { effort: "max" }];

    pop.innerHTML = `
      <div class="ag-effort-head"><span>Thinking effort</span><span class="ag-effort-info" role="img" aria-label="${EFFORT_HELP_TEXT}">${icons.info(13)}</span></div>
      <div class="ag-effort-list">
        ${effList
          .map(
            (opt) => `
          <button type="button" class="ag-overlay-item" role="menuitem" data-pop-action="effort-select:${escapeHtml(target.id)}|${escapeHtml(opt.effort)}">
            <span class="ag-effort-label">${escapeHtml(formatEffortLabel(opt.effort))}</span>
            ${opt.effort === cur ? `<span class="ag-effort-check">${icons.check(14)}</span>` : ""}
          </button>`
          )
          .join("")}
      </div>`;
    pop.hidden = false;
    pop.classList.remove("is-closing");
    pop.style.left = "100%";
    pop.style.right = "auto";
    pop.style.top = "0px";

    const menuRect = menu.getBoundingClientRect();
    const rowRect = rowEl.getBoundingClientRect();
    const menuCS = getComputedStyle(menu);
    const menuBorderTop = parseFloat(menuCS.borderTopWidth) || 0;
    const menuBorderLeft = parseFloat(menuCS.borderLeftWidth) || 0;
    const menuInset = (parseFloat(menuCS.paddingTop) || 0) + (parseFloat(menuCS.rowGap) || 0);
    const padBoxTop = menuRect.top + menuBorderTop;
    const padBoxLeft = menuRect.left + menuBorderLeft;
    const popH = pop.offsetHeight;
    const popW = pop.offsetWidth;
    const margin = 8;

    // Vertical clamping so the bottom of the flyout is never clipped by the pane edge
    const desiredTop = rowRect.top - menuRect.top - menuInset - menuBorderTop * 2;
    const minTop = margin - padBoxTop;
    const maxTop = window.innerHeight - margin - popH - padBoxTop;
    const clampedTop = Math.max(minTop, Math.min(desiredTop, maxTop));
    pop.style.top = `${Math.round(clampedTop)}px`;

    // Horizontal clamping: open right when room permits, otherwise flip left or clamp inward
    if (menuRect.right + popW + margin <= window.innerWidth) {
      pop.style.left = "100%";
      pop.style.right = "auto";
      pop.style.transformOrigin = "0 17px";
    } else if (menuRect.left - popW >= margin) {
      pop.style.left = "auto";
      pop.style.right = "100%";
      pop.style.transformOrigin = "100% 17px";
    } else {
      const targetViewportLeft = Math.max(margin, window.innerWidth - margin - popW);
      pop.style.left = `${Math.round(targetViewportLeft - padBoxLeft)}px`;
      pop.style.right = "auto";
      pop.style.transformOrigin = "0 17px";
    }
  }

  /** Native "compact-tooltip" card shown above the Thinking effort ⓘ icon. */
  private showTooltip(anchor: HTMLElement): void {
    const text = anchor.getAttribute("aria-label") || "";
    if (!text) return;
    if (this.tooltipTimer !== null) window.clearTimeout(this.tooltipTimer);
    // Native waits ~300ms of hover intent before showing the card.
    this.tooltipTimer = window.setTimeout(() => {
      this.tooltipTimer = null;
      if (!anchor.isConnected) return;
      let tip = document.getElementById("ag-tooltip");
      if (!tip) {
        tip = document.createElement("div");
        tip.id = "ag-tooltip";
        tip.className = "ag-tip";
        tip.setAttribute("role", "tooltip");
        tip.hidden = true;
        document.body.appendChild(tip);
      }
      if (tip.textContent !== text) tip.textContent = text;
      tip.hidden = false;
      const r = anchor.getBoundingClientRect();
      const w = tip.offsetWidth;
      const h = tip.offsetHeight;
      const margin = 4;
      const maxLeft = Math.max(margin, window.innerWidth - w - margin);
      // Native centers the 320px card over the icon, 6px above it, and shifts it
      // horizontally to stay inside the pane.
      const left = Math.min(Math.max(margin, r.left + r.width / 2 - w / 2), maxLeft);
      let top = r.top - 6 - h;
      if (top < margin) top = r.bottom + 6;
      tip.style.left = `${left}px`;
      tip.style.top = `${top}px`;
    }, 300);
  }

  private hideTooltip(): void {
    if (this.tooltipTimer !== null) {
      window.clearTimeout(this.tooltipTimer);
      this.tooltipTimer = null;
    }
    const tip = document.getElementById("ag-tooltip");
    if (tip && !tip.hidden) tip.hidden = true;
  }

  private scheduleEffortHide(): void {
    if (this.effortHideTimer !== null) window.clearTimeout(this.effortHideTimer);
    this.effortHideTimer = window.setTimeout(() => {
      this.effortHideTimer = null;
      this.modelHoverId = null;
      const pop = document.getElementById("ag-effort-pop");
      if (pop && !pop.hidden) {
        // Native submenu leaves with the same 150ms fade/scale as it enters.
        pop.classList.add("is-closing");
        window.setTimeout(() => {
          if (pop.classList.contains("is-closing")) {
            pop.hidden = true;
            pop.innerHTML = "";
            pop.classList.remove("is-closing");
          }
        }, 150);
      } else if (pop) {
        pop.hidden = true;
        pop.innerHTML = "";
      }
      this.hideTooltip();
    }, 140);
  }

  /** Native 1:1 "Local Permissions" menu (distinct Eye / Lock / Shield / Shield-! icons + From settings ⓘ). */
  private permsMenuHtml(): string {
    const activePerm = this.getEffectivePerm();
    const settingsPerm = this.getSettingsPerm();
    return `
      <div class="ag-popover ag-pop-perms is-right" role="menu">
        <div class="ag-overlay-head">Local Permissions</div>
        ${PERM_MODES.map((m) => {
          const isSel = m.key === activePerm.key;
          const isFromSettings = m.key === settingsPerm.key;
          return `<button type="button" class="ag-overlay-item ag-overlay-item-stacked" role="menuitem" data-pop-action="perm:${m.key}">
            <span class="ag-oi-ico">${m.icon(18)}</span>
            <span class="ag-oi-body">
              <span class="ag-oi-title">${escapeHtml(m.label)}${
                isFromSettings ? `<span class="ag-overlay-badge">From settings${icons.info(12)}</span>` : ""
              }</span>
              <span class="ag-oi-desc">${escapeHtml(m.desc)}</span>
            </span>
            ${isSel ? `<span class="ag-overlay-check">${icons.check(16)}</span>` : ""}
          </button>`;
        }).join("")}
      </div>`;
  }

  /** Render optional Codex subscription Usage section (shown ONLY when logged into a Codex subscription with quota data). */
  private codexUsageSectionHtml(): string {
    if (!this.hasCodexUsage() || !this.codexUsage) return "";
    const u = this.codexUsage;
    const multiBucket = u.buckets.length > 1;
    const planBadge = u.plan_label ? `<span class="ag-usage-plan-badge">${escapeHtml(u.plan_label)}</span>` : "";

    const bodyHtml = u.buckets
      .map((b) => {
        const groupTitle = multiBucket ? `<div class="ag-oi-group-title">${escapeHtml(b.limit_name)}</div>` : "";
        const winRows = (b.windows || [])
          .map((w) => {
            const rem = Math.max(0, Math.min(100, Math.round(w.remaining_percent)));
            const blocked = rem <= 0 || u.ordinary_usage_allowed === false;
            const warn = !blocked && rem <= 20;
            const statusCls = blocked ? "ag-usage-error" : warn ? "ag-usage-warning" : "";
            const ringCls = blocked ? " is-error" : warn ? " is-warning" : "";
            const statusText = blocked ? "Limit reached" : `${rem}% left`;
            const resetText = this.formatResetTime(w.resets_at);
            return `
              <div class="ag-usage-row">
                <span class="ag-usage-label">${escapeHtml(w.label)}</span>
                <span class="ag-usage-right">
                  <span class="${statusCls}">${escapeHtml(statusText)}</span>
                  <span class="ag-usage-ring-wrap${ringCls}">${icons.progressRing(rem / 100, 14)}</span>
                </span>
                ${resetText ? `<span class="ag-usage-sub">${escapeHtml(resetText)}</span>` : ""}
              </div>`;
          })
          .join("");

        let extraRows = "";
        if (b.credits) {
          const creditVal = b.credits.unlimited
            ? "Unlimited"
            : b.credits.balance
              ? b.credits.balance
              : b.credits.has_credits
                ? "Available"
                : "";
          if (creditVal) {
            extraRows += `
              <div class="ag-usage-row">
                <span class="ag-usage-label">Credits</span>
                <span class="ag-usage-right"><span>${escapeHtml(creditVal)}</span></span>
              </div>`;
          }
        }
        if (b.individual_limit) {
          const il = b.individual_limit;
          const rem = Math.max(0, Math.min(100, Math.round(il.remaining_percent)));
          const warn = rem <= 20;
          const ringCls = rem <= 0 ? " is-error" : warn ? " is-warning" : "";
          const resetText = this.formatResetTime(il.resets_at);
          extraRows += `
            <div class="ag-usage-row">
              <span class="ag-usage-label">Spend limit</span>
              <span class="ag-usage-right">
                <span class="${rem <= 0 ? "ag-usage-error" : warn ? "ag-usage-warning" : ""}">${escapeHtml(il.used)} / ${escapeHtml(il.limit)}</span>
                <span class="ag-usage-ring-wrap${ringCls}">${icons.progressRing(rem / 100, 14)}</span>
              </span>
              ${resetText ? `<span class="ag-usage-sub">${escapeHtml(resetText)}</span>` : ""}
            </div>`;
        }
        return `${groupTitle}${winRows}${extraRows}`;
      })
      .join("");

    return `
      <div class="ag-ctx-usage">
        <div class="ag-ctx-usage-head">
          <span class="ag-ctx-usage-title-wrap">
            <span>Usage</span>
            ${planBadge}
          </span>
          <button type="button" class="ag-usage-refresh-btn" data-pop-action="refresh-usage" ${this.refreshingUsage ? "disabled" : ""}>
            ${this.refreshingUsage ? "Syncing…" : "Refresh"}
          </button>
        </div>
        ${bodyHtml}
      </div>`;
  }

  /** Compute accurate context window occupancy from per-turn `tokenUsage.last`. */
  private getContextWindowMetrics(): {
    used: number;
    win: number;
    cached: number;
    active: number;
    free: number;
    pct: number;
    ratio: number;
    cumulativeTotal: number;
    isLegacyTotal: boolean;
  } {
    const tu = this.run?.token_usage || {};
    const winRaw = Number(tu.context_window || 0);
    const win = winRaw > 0 ? winRaw : 200000;
    const rawUsed = Number(tu.context_used_tokens ?? tu.total_tokens ?? 0);
    const isLegacyTotal = tu.source !== "last" && rawUsed > win;
    const cumulativeTotal = Math.max(
      0,
      Number(tu.cumulative_total_tokens || (isLegacyTotal ? rawUsed : 0))
    );
    if (isLegacyTotal) {
      // Legacy run persisted cumulative session totals without per-turn `last`:
      // never falsely clamp to 100% full context.
      return {
        used: 0,
        win,
        cached: 0,
        active: 0,
        free: win,
        pct: 0,
        ratio: 0,
        cumulativeTotal,
        isLegacyTotal: true,
      };
    }
    const used = Math.max(0, rawUsed);
    const clampedUsed = Math.min(used, win);
    const rawCached = Math.max(0, Number(tu.cached_input_tokens || 0));
    const cached = Math.min(clampedUsed, rawCached);
    const active = Math.max(0, clampedUsed - cached);
    const free = Math.max(0, win - clampedUsed);
    const ratio = win > 0 ? Math.max(0, Math.min(1, clampedUsed / win)) : 0;
    const pct = Math.min(100, Math.round(ratio * 100));
    return { used, win, cached, active, free, pct, ratio, cumulativeTotal, isLegacyTotal: false };
  }

  /** Native "Context Window" popover (+ Codex Subscription Usage when available). */
  private ctxMenuHtml(): string {
    const m = this.getContextWindowMetrics();
    const segPct = (n: number) => (m.win > 0 ? Math.min(100, (n / m.win) * 100).toFixed(2) : "0");
    const tok = (n: number) => formatTokens(n) || "0";
    const usedDisplay = m.used;
    const pctLabel = m.isLegacyTotal ? "—% used" : `${m.pct}% used`;
    const tokensLabel = m.isLegacyTotal
      ? `— of ${tok(m.win)} tokens`
      : `${tok(usedDisplay)} of ${tok(m.win)} tokens`;
    const noteText = m.isLegacyTotal
      ? `Session total: ${tok(m.cumulativeTotal)} tokens · Per-turn context unavailable for legacy run.`
      : m.cumulativeTotal > usedDisplay
        ? `Session total: ${tok(m.cumulativeTotal)} tokens · Context reflects latest turn.`
        : "Counts reflect the latest Codex turn's context window.";
    return `
      <div class="ag-popover is-right ag-ctx-pop" role="dialog" aria-label="Context window">
        <div class="ag-ctx-section">
          <div class="ag-ctx-title">Context Window</div>
          <div class="ag-ctx-row"><span>${pctLabel}</span><span class="ag-ctx-tokens">${tokensLabel}</span></div>
          <div class="ag-ctx-bar">
            <div style="width:${segPct(m.cached)}%;background:color-mix(in srgb, var(--ag-fg) 70%, transparent)"></div>
            <div style="width:${segPct(m.active)}%;background:color-mix(in srgb, var(--ag-fg) 40%, transparent)"></div>
          </div>
          <dl class="ag-ctx-legend">
            <span class="ag-ctx-dot is-instr"></span><dt>Cached input</dt><dd>${tok(m.cached)}</dd>
            <span class="ag-ctx-dot is-conv"></span><dt>Active context</dt><dd>${tok(m.active)}</dd>
            <span class="ag-ctx-dot is-free"></span><dt>Free</dt><dd>${tok(m.free)}</dd>
          </dl>
          <p class="ag-ctx-note">${escapeHtml(noteText)}</p>
        </div>
        ${this.codexUsageSectionHtml()}
      </div>`;
  }

  // ---------------------------------------------------------------------------
  // Native Header, Session Switcher Popover & Drawers
  // ---------------------------------------------------------------------------

  private patchSessionsPopover(): void {
    const host = document.getElementById("ag-sessions-pop-host");
    if (!host) return;
    if (!this.sessionsMenuOpen) {
      if (host.innerHTML) {
        host.innerHTML = "";
        host.dataset.sig = "";
      }
      return;
    }

    const count = this.runs.length;
    const rowsHtml =
      count === 0
        ? `<div class="ag-subagents-empty">No subagents yet.</div>`
        : this.runs
            .map((item) => {
              const selected = !this.forceEmptyNewChat && item.run_id === this.activeRunId;
              const status = String(item.status || "").toLowerCase();
              const statusIco =
                status === "running"
                  ? icons.loadingDots(16)
                  : status === "failed" || status === "interrupted"
                    ? `<span class="ag-subagent-ico is-err">${icons.xCircle(16)}</span>`
                    : status === "completed" || status === "passed" || status === "user_approved"
                      ? `<span class="ag-subagent-ico">${icons.checkCircleMono(16)}</span>`
                      : `<span class="ag-subagent-ring"></span>`;
              return `
                <button type="button" class="ag-run-item ${selected ? "is-selected" : ""}" role="menuitem" data-select-run="${escapeHtml(item.run_id)}" title="${escapeHtml(item.title || item.run_id)}">
                  ${statusIco}
                  <span class="ag-run-item-title">${escapeHtml(item.title || item.run_id)}</span>
                  ${selected ? `<span class="ag-overlay-check">${icons.check(14)}</span>` : ""}
                </button>`;
            })
            .join("");

    const html = `
      <div class="ag-popover ag-pop-sessions" role="menu" aria-label="Subagents">
        <div class="ag-sessions-pop-head">
          <div class="ag-sessions-pop-title">
            <span>Subagents</span>
            <span class="ag-subagents-count">${count}</span>
          </div>
          <button type="button" class="ag-sessions-new-btn" data-new-chat="1" title="New Codex subagent">
            ${icons.plus(13)}<span>New</span>
          </button>
        </div>
        <div class="ag-sessions-pop-list">${rowsHtml}</div>
      </div>`;

    if (host.dataset.sig !== html) {
      host.dataset.sig = html;
      host.innerHTML = html;
    }
  }

  private patchPendingApprovals(): void {
    const host = document.getElementById("ag-approval-host");
    if (!host) return;
    if (!this.pendingApprovals.length) {
      if (host.innerHTML) {
        host.innerHTML = "";
        host.dataset.sig = "";
      }
      return;
    }
    const html = this.pendingApprovals
      .map((ap) => {
        const busy = this.resolvingApprovals.has(ap.approval_id);
        const ico =
          ap.kind === "command"
            ? icons.terminal(15)
            : ap.kind === "file_change"
              ? icons.fileDiff(15)
              : icons.lock(15);
        return `
          <div class="ag-approval-card">
            <div class="ag-approval-inner">
              <div class="ag-approval-head">
                <span class="ag-approval-ico">${ico}</span>
                <span class="ag-approval-title">${escapeHtml(ap.title)}</span>
              </div>
              ${ap.detail ? `<pre class="ag-approval-detail">${escapeHtml(ap.detail)}</pre>` : ""}
              <div class="ag-approval-actions">
                <button type="button" class="ag-approval-btn is-deny" data-approval-id="${escapeHtml(ap.approval_id)}" data-approval-decision="deny" ${busy ? "disabled" : ""}>Deny</button>
                <button type="button" class="ag-approval-btn is-allow" data-approval-id="${escapeHtml(ap.approval_id)}" data-approval-decision="allow" ${busy ? "disabled" : ""}>${busy ? "Applying…" : "Allow"}</button>
              </div>
            </div>
          </div>`;
      })
      .join("");

    if (host.dataset.sig !== html) {
      host.dataset.sig = html;
      host.innerHTML = html;
      if (this.stickyBottom) this.scrollToBottom(false);
    }
  }

  private async handleApprovalDecision(approvalId: string, decision: "allow" | "deny"): Promise<void> {
    if (this.resolvingApprovals.has(approvalId)) return;
    this.resolvingApprovals.add(approvalId);
    this.patchPendingApprovals();
    try {
      await this.app.callServerTool({
        name: "forge_app_user_action",
        arguments: {
          run_id: this.activeRunId,
          ...(this.conversationId ? { conversation_id: this.conversationId } : {}),
          action: decision === "allow" ? "approve_request" : "deny_request",
          approval_id: approvalId,
        },
      });
      this.showToast(decision === "allow" ? "Allowed" : "Denied");
      void this.pollNow(false, 0);
    } catch (err) {
      this.resolvingApprovals.delete(approvalId);
      this.patchPendingApprovals();
      this.showToast(`Approval failed: ${err instanceof Error ? err.message : String(err)}`);
    }
  }

  private patchHeader(): void {
    const hdr = document.getElementById("ag-header");
    if (!hdr) return;

    const isZh = /^zh/i.test(this.hostLocale || "");
    const settingsTitle = isZh ? "设置" : "Settings";
    const count = this.runs.length;
    if (!this.run) {
      const sig = `empty|${this.sessionsMenuOpen ? 1 : 0}|${this.settingsOpen ? 1 : 0}|${count}|${isZh ? "zh" : "en"}`;
      if (hdr.dataset.sig === sig) return;
      hdr.dataset.sig = sig;
      hdr.innerHTML = `
        <div class="ag-header-left">
          <button type="button" class="ag-session-trigger ${this.sessionsMenuOpen ? "is-open" : ""}" id="ag-sessions-trigger" aria-expanded="${this.sessionsMenuOpen}" title="Switch subagent">
            <span class="ag-title">Codex Forge</span>
            ${count > 0 ? `<span class="ag-subagents-count">${count}</span>` : ""}
            <span class="ag-session-trigger-chev">${icons.chevronDown(14)}</span>
          </button>
        </div>
        <div class="ag-header-actions">
          <button type="button" class="ag-icon-btn ${this.settingsOpen ? "is-active" : ""}" id="ag-settings-toggle" aria-expanded="${this.settingsOpen}" aria-haspopup="menu" title="${settingsTitle}" aria-label="${settingsTitle}">${icons.settings(15)}</button>
        </div>`;
      return;
    }

    const r = this.run;
    const wsMode = String(r.workspace_mode || "inherit");
    const wsBadge =
      wsMode === "share" || wsMode === "branch"
        ? `<span class="ag-ws-badge" title="${escapeHtml(r.workspace_branch ? `${wsMode}: ${r.workspace_branch} (${r.cwd})` : `${wsMode}: ${r.cwd}`)}">${escapeHtml(wsMode)}</span>`
        : "";
    const sig = `${r.run_id}|${r.title}|${wsMode}|${this.settingsOpen ? 1 : 0}|${this.sessionsMenuOpen ? 1 : 0}|${count}|${isZh ? "zh" : "en"}`;
    if (hdr.dataset.sig === sig) return;
    hdr.dataset.sig = sig;

    hdr.innerHTML = `
      <div class="ag-header-left">
        <button type="button" class="ag-session-trigger ${this.sessionsMenuOpen ? "is-open" : ""}" id="ag-sessions-trigger" aria-expanded="${this.sessionsMenuOpen}" title="${escapeHtml(r.title)}">
          <span class="ag-title">${escapeHtml(r.title)}</span>
          ${wsBadge}
          <span class="ag-session-trigger-chev">${icons.chevronDown(14)}</span>
        </button>
      </div>
      <div class="ag-header-actions">
        <button type="button" class="ag-icon-btn ${this.settingsOpen ? "is-active" : ""}" id="ag-settings-toggle" aria-expanded="${this.settingsOpen}" aria-haspopup="menu" title="${settingsTitle}" aria-label="${settingsTitle}">${icons.settings(15)}</button>
      </div>`;
  }

  private patchSettingsPopover(): void {
    const host = document.getElementById("ag-settings-pop-host");
    if (!host) return;
    if (!this.settingsOpen) {
      if (host.innerHTML) {
        host.innerHTML = "";
        host.dataset.sig = "";
      }
      return;
    }

    const isZh = /^zh/i.test(this.hostLocale || "");
    const title = isZh ? "Codex 子代理使用模式" : "Codex Subagent Mode";
    const autoLabel = isZh ? "模型可自行触发" : "Model can auto-trigger";
    const manualLabel = isZh ? "必须用户命令触发" : "User command only";
    const mode = this.subagentTriggerMode;
    const sig = `${isZh ? "zh" : "en"}|${mode}`;
    if (host.dataset.sig === sig) return;
    host.dataset.sig = sig;

    host.innerHTML = `
      <div class="ag-popover ag-pop-settings" role="menu" aria-label="${escapeHtml(title)}">
        <div class="ag-settings-section-title">${escapeHtml(title)}</div>
        <button type="button" class="ag-settings-opt ${mode === "auto" ? "is-selected" : ""}" role="menuitemradio" aria-checked="${mode === "auto"}" data-subagent-trigger-mode="auto">
          <span class="ag-settings-opt-label">${escapeHtml(autoLabel)}</span>
          <span class="ag-settings-opt-check">${mode === "auto" ? icons.check(14) : ""}</span>
        </button>
        <button type="button" class="ag-settings-opt ${mode === "manual" ? "is-selected" : ""}" role="menuitemradio" aria-checked="${mode === "manual"}" data-subagent-trigger-mode="manual">
          <span class="ag-settings-opt-label">${escapeHtml(manualLabel)}</span>
          <span class="ag-settings-opt-check">${mode === "manual" ? icons.check(14) : ""}</span>
        </button>
      </div>`;
  }

  private async setSubagentTriggerMode(mode: SubagentTriggerMode): Promise<void> {
    const prev = this.subagentTriggerMode;
    this.subagentTriggerMode = mode;
    this.patchSettingsPopover();
    const isZh = /^zh/i.test(this.hostLocale || "");
    try {
      const resp = await this.app.callServerTool({
        name: "forge_app_user_action",
        arguments: {
          action: "set_plugin_settings",
          subagent_trigger_mode: mode,
        },
      });
      const sc = extractStructured(resp);
      const savedMode = String(sc?.plugin_settings?.subagent_trigger_mode || mode);
      if (savedMode === "auto" || savedMode === "manual") {
        this.subagentTriggerMode = savedMode;
      }
      this.patchSettingsPopover();
      this.showToast(
        isZh
          ? this.subagentTriggerMode === "manual"
            ? "已切换：必须用户命令触发"
            : "已切换：模型可自行触发"
          : this.subagentTriggerMode === "manual"
            ? "Codex mode: User command only"
            : "Codex mode: Model can auto-trigger"
      );
    } catch (err) {
      this.subagentTriggerMode = prev;
      this.patchSettingsPopover();
      this.showToast(`Failed to save setting: ${err instanceof Error ? err.message : String(err)}`);
    }
  }

  // ---------------------------------------------------------------------------
  // 1:1 Native Antigravity 2.0 Trajectory Patcher
  // ---------------------------------------------------------------------------

  private normalizePathKey(p: string): string {
    return (p || "").replace(/[\\/]+$/, "").replace(/\\/g, "/").toLowerCase();
  }

  private getEffectiveDraftCwd(): string {
    if (this.workWithoutProject) return "";
    return (this.draftCwd || this.workspaceCwd).trim();
  }

  private getAvailableProjects(): AntigravityProject[] {
    const out: AntigravityProject[] = [];
    const seen = new Set<string>();
    const pushIfNew = (item: AntigravityProject) => {
      const k = this.normalizePathKey(item.cwd);
      if (!k || seen.has(k)) return;
      seen.add(k);
      out.push(item);
    };
    const activeCwd = this.getEffectiveDraftCwd();
    const matchedActive = activeCwd
      ? this.antigravityProjects.find((p) => this.normalizePathKey(p.cwd) === this.normalizePathKey(activeCwd))
      : undefined;
    if (matchedActive) {
      pushIfNew(matchedActive);
    } else if (activeCwd) {
      pushIfNew({ id: "current", name: this.getDraftFolderLabel(activeCwd), cwd: activeCwd });
    }
    for (const p of this.antigravityProjects) pushIfNew(p);
    return out;
  }

  private getDraftFolderLabel(cwd: string): string {
    const key = this.normalizePathKey(cwd);
    const match = this.antigravityProjects.find((p) => this.normalizePathKey(p.cwd) === key);
    if (match?.name) return match.name;
    const clean = cwd.replace(/[\\/]+$/, "");
    if (!clean) return "Workspace";
    const parts = clean.split(/[\\/]/).filter(Boolean);
    return parts[parts.length - 1] || clean;
  }

  private buildProjectListHtml(): string {
    const isZh = /^zh/i.test(this.hostLocale || "");
    const activeKey = this.workWithoutProject ? "" : this.normalizePathKey(this.getEffectiveDraftCwd());
    const q = this.projectSearchQuery.trim().toLowerCase();
    const projects = this.getAvailableProjects().filter((p) => {
      if (!q) return true;
      return p.name.toLowerCase().includes(q) || p.cwd.toLowerCase().includes(q);
    });
    if (!projects.length) {
      return `<div class="ag-proj-empty">${isZh ? "未找到匹配项目" : "No matching projects"}</div>`;
    }
    return projects
      .map((p) => {
        const isSel = Boolean(activeKey) && this.normalizePathKey(p.cwd) === activeKey;
        return `
          <button type="button" class="ag-proj-item ${isSel ? "is-selected" : ""}" role="menuitem" data-select-project-cwd="${escapeHtml(p.cwd)}" title="${escapeHtml(p.cwd)}">
            <span class="ag-proj-item-ico">${icons.folder(16)}</span>
            <span class="ag-proj-item-name">${escapeHtml(p.name)}</span>
            ${isSel ? `<span class="ag-proj-item-check">${icons.check(15)}</span>` : ""}
          </button>`;
      })
      .join("");
  }

  private patchProjectPopoverBody(): void {
    const listEl = document.getElementById("ag-proj-list");
    if (listEl) {
      listEl.innerHTML = this.buildProjectListHtml();
    }
    const customHost = document.getElementById("ag-proj-custom-host");
    if (customHost) {
      const isZh = /^zh/i.test(this.hostLocale || "");
      if (this.addingCustomProject) {
        customHost.innerHTML = `<div class="ag-proj-custom-wrap"><input type="text" id="ag-proj-custom-input" class="ag-proj-custom-input" value="${escapeHtml(this.getEffectiveDraftCwd())}" placeholder="${isZh ? "输入项目绝对路径并回车…" : "Enter folder path & press Enter…"}" /></div>`;
        const inp = document.getElementById("ag-proj-custom-input") as HTMLInputElement | null;
        inp?.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            const val = inp.value.trim();
            if (val) {
              this.draftCwd = val;
              this.workWithoutProject = false;
            }
            this.addingCustomProject = false;
            this.projectMenuOpen = false;
            this.projectSearchQuery = "";
            this.patchPanelTrajectory();
            void this.pollNow(true, 0);
          } else if (e.key === "Escape") {
            e.stopPropagation();
            this.addingCustomProject = false;
            this.patchProjectPopoverBody();
          }
        });
      } else {
        customHost.innerHTML = "";
      }
    }
  }

  private patchPanelTrajectory(): void {
    const emptyHost = document.getElementById("ag-empty-host");
    const timelineHost = document.getElementById("ag-timeline");
    if (!emptyHost || !timelineHost) return;

    if (!this.run) {
      const cwd = this.getEffectiveDraftCwd();
      const isZh = /^zh/i.test(this.hostLocale || "");
      const folderLabel = this.workWithoutProject
        ? isZh
          ? "无项目"
          : "no project"
        : this.getDraftFolderLabel(cwd);
      const folderBtn = `<button type="button" class="ag-empty-folder ${this.projectMenuOpen ? "is-open" : ""}" data-edit-cwd="1" title="${escapeHtml(cwd || folderLabel)}">${escapeHtml(folderLabel)}</button>`;
      const promptLine = this.workWithoutProject
        ? isZh
          ? `我们应该在${folderBtn}中做些什么？`
          : `What should we do with ${folderBtn}?`
        : isZh
          ? `我们应该在${folderBtn}中做些什么？`
          : `What should we do in ${folderBtn}?`;

      const projCountSig = this.antigravityProjects.map((p) => `${p.id}:${p.name}`).join(",");
      const emptySig = `${isZh ? "zh" : "en"}|${cwd}|${this.workWithoutProject ? 1 : 0}|${this.projectMenuOpen ? 1 : 0}|${projCountSig}`;
      if (emptyHost.dataset.sig !== emptySig) {
        emptyHost.dataset.sig = emptySig;
        const pickerHtml = this.projectMenuOpen
          ? `
            <div class="ag-proj-popover" id="ag-proj-popover" role="menu" aria-label="${isZh ? "选择项目" : "Select project"}">
              <div class="ag-proj-search-row">
                <span class="ag-proj-search-ico">${icons.search(15)}</span>
                <input type="text" id="ag-proj-search" class="ag-proj-search-input" value="${escapeHtml(this.projectSearchQuery)}" placeholder="${isZh ? "搜索项目" : "Search projects"}" autocomplete="off" />
              </div>
              <div class="ag-proj-sep"></div>
              <div class="ag-proj-list-wrap">
                <div class="ag-proj-list" id="ag-proj-list">${this.buildProjectListHtml()}</div>
              </div>
              <div id="ag-proj-custom-host"></div>
              <div class="ag-proj-sep"></div>
              <div class="ag-proj-foot">
                <button type="button" class="ag-proj-foot-btn" data-project-new="1">
                  <span class="ag-proj-foot-ico">${icons.plus(15)}</span>
                  <span>${isZh ? "新建项目" : "New project"}</span>
                </button>
                <button type="button" class="ag-proj-foot-btn ${this.workWithoutProject ? "is-active" : ""}" data-project-none="1">
                  <span class="ag-proj-foot-ico">${icons.close(15)}</span>
                  <span>${isZh ? "不在项目中工作" : "Work without a project"}</span>
                </button>
              </div>
            </div>`
          : "";
        emptyHost.innerHTML = `
          <div class="ag-empty">
            <div class="ag-empty-ico">${icons.codexCloud(48)}</div>
            <div class="ag-empty-title-wrap">
              <div class="ag-empty-title">${promptLine}</div>
              ${pickerHtml}
            </div>
          </div>`;
        if (this.projectMenuOpen) {
          const searchInp = document.getElementById("ag-proj-search") as HTMLInputElement | null;
          searchInp?.addEventListener("input", () => {
            this.projectSearchQuery = searchInp.value;
            this.patchProjectPopoverBody();
          });
          if (this.addingCustomProject) this.patchProjectPopoverBody();
        }
      }
      timelineHost.innerHTML = "";
      return;
    }

    if (emptyHost.innerHTML) {
      emptyHost.innerHTML = "";
      emptyHost.dataset.sig = "";
    }
    const turns = buildNativeTurns(this.events, this.liveItems, null);
    this.patchTurnsContainer(timelineHost, turns, false);
  }

  private patchTurnsContainer(host: HTMLElement, turns: TurnSegment[], compactInline: boolean): void {
    const activeStreamKeys = new Set<string>();
    const existing = new Map<string, HTMLElement>();
    for (const ch of Array.from(host.children) as HTMLElement[]) {
      if (ch.dataset.turnKey) existing.set(ch.dataset.turnKey, ch);
    }

    const desired = new Set<string>();
    let changed = false;

    for (let i = 0; i < turns.length; i++) {
      const turn = turns[i];
      const isLatestTurn = i === turns.length - 1;
      desired.add(turn.key);
      let el = existing.get(turn.key);
      if (!el) {
        el = document.createElement("div");
        el.className = "ag-entry";
        el.style.display = "flex";
        el.style.flexDirection = "column";
        el.style.gap = "2px";
        el.dataset.turnKey = turn.key;
        changed = true;
      }
      this.patchSingleTurn(el, turn, isLatestTurn, activeStreamKeys, compactInline);
      if (host.children[i] !== el) {
        host.insertBefore(el, host.children[i] || null);
        changed = true;
      }
    }

    for (const ch of Array.from(host.children) as HTMLElement[]) {
      if (!ch.dataset.turnKey || !desired.has(ch.dataset.turnKey)) ch.remove();
    }

    this.streamEngine.pruneExcept(activeStreamKeys);
    if (changed && this.stickyBottom && !compactInline) {
      this.scrollToBottom(false);
    }
  }

  private patchSingleTurn(
    el: HTMLElement,
    turn: TurnSegment,
    isLatestTurn: boolean,
    activeStreamKeys: Set<string>,
    compactInline: boolean
  ): void {
    // Ensure stable sub-containers inside the turn so live updates never destroy open accordions
    if (!el.dataset.slotsReady) {
      el.dataset.slotsReady = "1";
      el.innerHTML = `
        <div data-slot="prompt"></div>
        <div data-slot="work"></div>
        <div data-slot="messages" style="display:flex;flex-direction:column;gap:10px;"></div>
        <div data-slot="footer" style="display:flex;flex-direction:column;gap:8px;"></div>`;
    }
    const promptSlot = el.querySelector<HTMLElement>('[data-slot="prompt"]')!;
    const workSlot = el.querySelector<HTMLElement>('[data-slot="work"]')!;
    const msgSlot = el.querySelector<HTMLElement>('[data-slot="messages"]')!;
    const footSlot = el.querySelector<HTMLElement>('[data-slot="footer"]')!;

    // 1. Right-aligned User Bubble (compact 2-line prompt preview inside inline card)
    if (turn.prompt && !compactInline) {
      const p = turn.prompt;
      const isSteer = p.kind === "steer";
      const steerDelivery = isSteer
        ? String((p.eventId ? this.run?.steer_deliveries?.[p.eventId] : "") || p.payload?.delivery_status || "")
        : "";
      const sig = `${p.key}|${steerDelivery}`;
      if (promptSlot.dataset.sig !== sig) {
        promptSlot.dataset.sig = sig;
        const text = String(isSteer ? p.payload?.message || p.summary : p.payload?.prompt || "").trim();
        const isLong = text.length > 320 || text.split("\n").length > 6;
        const relTime = formatRelativeTime(p.tsMs, this.serverOffsetMs);
        let steerTagHtml = "";
        if (isSteer) {
          if (steerDelivery === "delivered") {
            steerTagHtml = `<div class="ag-user-tag">Steer <span class="ag-steer-receipt is-delivered">· Delivered</span></div>`;
          } else if (steerDelivery === "pending") {
            steerTagHtml = `<div class="ag-user-tag">Steer <span class="ag-steer-receipt is-pending">· Queued</span></div>`;
          } else if (steerDelivery === "dropped") {
            steerTagHtml = `<div class="ag-user-tag">Steer <span class="ag-steer-receipt is-dropped">· Interrupted</span></div>`;
          } else {
            steerTagHtml = `<div class="ag-user-tag">Steer</div>`;
          }
        }
        promptSlot.innerHTML = `<div class="ag-user-turn" data-raw-text="${escapeHtml(text)}"><div class="ag-user-bubble ${isSteer ? "is-steer" : ""} ${isLong ? "is-collapsible" : ""}" ${isLong ? 'data-toggle-prompt="1"' : ""}><div class="ag-user-inner">${steerTagHtml}<div class="ag-user-text ${isLong ? "is-collapsed" : ""}">${escapeHtml(text)}</div></div></div><div class="ag-user-foot">${relTime ? `<span>${escapeHtml(relTime)}</span>` : ""}<button type="button" class="ag-msg-action-btn" data-copy-msg="1" title="Copy prompt">${icons.copy(12)}</button></div></div>`;
      }
    } else if (turn.prompt && compactInline) {
      const p = turn.prompt;
      const sig = `inline:${p.key}`;
      if (promptSlot.dataset.sig !== sig) {
        promptSlot.dataset.sig = sig;
        const isSteer = p.kind === "steer";
        const text = String(isSteer ? p.payload?.message || p.summary : p.payload?.prompt || "").trim();
        promptSlot.innerHTML = text ? `<div class="ag-inline-prompt" title="${escapeHtml(text)}">${escapeHtml(text)}</div>` : "";
      }
    } else if (promptSlot.innerHTML) {
      promptSlot.innerHTML = "";
    }

    // 2. Native "Worked for Xs ∨  [○ N/M steps]" Collapsible Work Block
    const planSteps: PlanStep[] = isLatestTurn ? this.run?.plan_steps || [] : [];
    const multiStages = isLatestTurn && this.run && this.run.stages.length > 1 ? this.run.stages : [];
    const checklistItems =
      planSteps.length > 0
        ? planSteps.map((ps) => ({
            title: ps.step,
            done: ps.status === "completed",
            active: ps.status === "inProgress",
          }))
        : multiStages.map((st) => ({
            title: st.title,
            done: st.status === "passed" || st.status === "user_approved",
            active: st.status === "running",
          }));

    const turnIsRunning = isLatestTurn && this.run?.status === "running";
    const hasFinalAnswer = turn.finalMessages.length > 0 && !turn.finalMessages.every((m) => m.isLive && !m.payload?.text);
    const workIsLive = turn.workHasLive || (turnIsRunning && !hasFinalAnswer);
    const nowServer = Date.now() + this.serverOffsetMs;
    const liveElapsed =
      workIsLive && this.run?.turn_started_at_ms
        ? formatLiveDuration(Math.max(0, nowServer - this.run.turn_started_at_ms))
        : "";

    if (turn.workBlocks.length === 0 && checklistItems.length === 0 && workIsLive) {
      const statusLabel = this.run?.active_focus || "Thinking…";
      const liveSig = `pending-live|${statusLabel}`;
      if (workSlot.dataset.liveSig !== liveSig) {
        workSlot.dataset.liveSig = liveSig;
        workSlot.innerHTML = `
          <div class="ag-live-status-row">
            ${icons.loadingDots(16)}
            ${shimmerLabel(statusLabel, true)}
            <span class="ag-dur" id="ag-live-elapsed">${liveElapsed}</span>
          </div>`;
      } else {
        const el = workSlot.querySelector<HTMLElement>("#ag-live-elapsed");
        if (el && el.textContent !== liveElapsed) el.textContent = liveElapsed;
      }
    } else if (turn.workBlocks.length > 0 || checklistItems.length > 0) {
      workSlot.dataset.liveSig = "";
      const workAccKey = `work:${turn.key}`;
      // Native Antigravity rule: open while running; smoothly collapses to "Worked for Xs >" once final answer arrives!
      const defaultOpen = workIsLive || !hasFinalAnswer;
      const isOpen = this.userToggledKeys.has(workAccKey) ? (this.openMap.get(workAccKey) ?? defaultOpen) : defaultOpen;

      let workEl = workSlot.querySelector<HTMLElement>(".ag-work-block");
      const safeStepsId = turn.key.replace(/[^a-zA-Z0-9_-]/g, "");
      if (!workEl) {
        workSlot.innerHTML = `
          <div class="ag-work-block ${isOpen ? "is-open" : ""}" data-acc-container="1">
            <div class="ag-disc-head-line" data-work-head="1"></div>
            <div class="ag-steps-collapse ${this.stepsCardOpenMap.get(safeStepsId) ? "is-open" : ""}" id="ag-steps-card-${safeStepsId}">
              <div class="ag-accordion-inner" data-steps-card-host="1"></div>
            </div>
            <div class="ag-accordion-body">
              <div class="ag-accordion-inner">
                <div class="ag-indent-1" data-work-children="1"></div>
              </div>
            </div>
          </div>`;
        workEl = workSlot.querySelector<HTMLElement>(".ag-work-block")!;
      } else {
        workEl.classList.toggle("is-open", isOpen);
      }

      const headLine = workEl.querySelector<HTMLElement>("[data-work-head]")!;
      const durText = formatWorkedDuration(turn.workDurationMs);
      const workLabel = workIsLive
        ? this.run?.active_focus || "Working…"
        : durText
          ? `Worked for ${durText}`
          : "Worked";

      const doneCount = checklistItems.filter((c) => c.done).length;
      const stepsPillHtml =
        checklistItems.length > 0
          ? `<button type="button" class="ag-steps-pill" data-toggle-steps-card="${safeStepsId}">
               ${icons.stepRing(doneCount / checklistItems.length, 12)}
               <span>${doneCount}/${checklistItems.length} steps</span>
             </button>`
          : "";

      const headSig = `${workIsLive}|${workLabel}|${doneCount}/${checklistItems.length}`;
      headLine.classList.toggle("has-steps-pill", checklistItems.length > 0);
      if (headLine.dataset.sig !== headSig) {
        headLine.dataset.sig = headSig;
        headLine.innerHTML = `
          <button type="button" class="ag-disc-row" data-toggle-acc="${escapeHtml(workAccKey)}">
            ${workIsLive ? icons.loadingDots(16) : ""}
            ${shimmerLabel(workLabel, workIsLive)}
            ${workIsLive ? `<span class="ag-dur" id="ag-live-elapsed">${liveElapsed}</span>` : ""}
            ${icons.chevronRight(14)}
          </button>
          ${stepsPillHtml}`;
      } else if (workIsLive) {
        const el = headLine.querySelector<HTMLElement>("#ag-live-elapsed");
        if (el && el.textContent !== liveElapsed) el.textContent = liveElapsed;
      }

      // Checklist Card (matches Screenshot 6!)
      const cardHost = workEl.querySelector<HTMLElement>("[data-steps-card-host]")!;
      if (checklistItems.length > 0) {
        const cardSig = checklistItems.map((c) => `${c.title}:${c.done}:${c.active}`).join("|");
        if (cardHost.dataset.sig !== cardSig) {
          cardHost.dataset.sig = cardSig;
          cardHost.innerHTML = `
            <div class="ag-steps-card">
              ${checklistItems
                .map((c) => {
                  const ico = c.done
                    ? icons.checkCircleMono(16)
                    : c.active
                      ? icons.loadingDots(16)
                      : `<span class="ag-step-dot-pending"></span>`;
                  return `<div class="ag-step-check-row ${c.active ? "is-active" : ""}">${ico}<span>${escapeHtml(c.title)}</span></div>`;
                })
                .join("")}
            </div>`;
        }
      } else if (cardHost.innerHTML) {
        cardHost.innerHTML = "";
      }

      // Work children (Explored files ∨, Thought for 12s ∨, intermediate commentary)
      const childrenHost = workEl.querySelector<HTMLElement>("[data-work-children]")!;
      this.patchWorkBlocks(childrenHost, turn.workBlocks, activeStreamKeys, compactInline);
    } else if (workSlot.innerHTML) {
      workSlot.dataset.liveSig = "";
      workSlot.innerHTML = "";
    }

    // 3. Final Assistant Message(s)
    const existingMsgs = new Map<string, HTMLElement>();
    for (const ch of Array.from(msgSlot.children) as HTMLElement[]) {
      if (ch.dataset.msgKey) existingMsgs.set(ch.dataset.msgKey, ch);
    }
    const keptMsgs = new Set<string>();
    for (let i = 0; i < turn.finalMessages.length; i++) {
      const m = turn.finalMessages[i];
      keptMsgs.add(m.key);
      let mEl = existingMsgs.get(m.key);
      if (!mEl) {
        mEl = document.createElement("div");
        mEl.dataset.msgKey = m.key;
      }
      this.patchAssistantMessage(mEl, m, activeStreamKeys, compactInline, i === turn.finalMessages.length - 1);
      if (msgSlot.children[i] !== mEl) msgSlot.insertBefore(mEl, msgSlot.children[i] || null);
    }
    for (const ch of Array.from(msgSlot.children) as HTMLElement[]) {
      if (!ch.dataset.msgKey || !keptMsgs.has(ch.dataset.msgKey)) ch.remove();
    }

    // 4. Footer: Only surface receipt inline if genuine deliverable/turn anomalies exist (keep clean like native Antigravity!)
    const footerItems: Array<{ key: string; html: string }> = [];
    if (turn.receipt) {
      const r = turn.receipt.payload || {};
      const isTempDot = (fp: string) => {
        const base = basename(String(fp || "")).toLowerCase();
        return /^(\.|tmp_|_tmp)/.test(base) && /\.(py|js|mjs|ps1|sh|tmp|bak)$/.test(base);
      };
      const emptyFiles: string[] = (r.empty_files || []).filter((fp: string) => !isTempDot(fp));
      const missingFiles: string[] = (r.missing_files || []).filter((fp: string) => !isTempDot(fp));
      const criticalWarn = emptyFiles.length > 0 || missingFiles.length > 0 || r.turn_status === "failed";
      if (criticalWarn) {
        footerItems.push({ key: turn.receipt.key, html: this.renderReceiptHtml(turn.receipt, true) });
      }
    }
    for (const bn of turn.banners) {
      footerItems.push({ key: bn.key, html: this.renderBannerHtml(bn) });
    }
    const footSig = footerItems.map((f) => f.key).join("|");
    if (footSlot.dataset.sig !== footSig) {
      footSlot.dataset.sig = footSig;
      footSlot.innerHTML = footerItems.map((f) => f.html).join("");
    }
  }

  private patchWorkBlocks(
    host: HTMLElement,
    blocks: WorkSubBlock[],
    activeStreamKeys: Set<string>,
    compactInline: boolean
  ): void {
    const existing = new Map<string, HTMLElement>();
    for (const ch of Array.from(host.children) as HTMLElement[]) {
      if (ch.dataset.wbKey) existing.set(ch.dataset.wbKey, ch);
    }
    const kept = new Set<string>();

    for (let i = 0; i < blocks.length; i++) {
      const blk = blocks[i];
      kept.add(blk.key);
      let el = existing.get(blk.key);
      if (!el) {
        el = document.createElement("div");
        el.dataset.wbKey = blk.key;
      }

      if (blk.type === "thought") {
        this.patchThoughtElement(el, blk, activeStreamKeys, compactInline);
      } else if (blk.type === "activity_group") {
        this.patchNativeGroupElement(el, blk, activeStreamKeys);
      } else {
        this.patchAssistantMessage(el, blk.step, activeStreamKeys, true, false);
      }

      if (host.children[i] !== el) host.insertBefore(el, host.children[i] || null);
    }

    for (const ch of Array.from(host.children) as HTMLElement[]) {
      if (!ch.dataset.wbKey || !kept.has(ch.dataset.wbKey)) ch.remove();
    }
  }

  private patchThoughtElement(
    el: HTMLElement,
    blk: ThoughtWorkBlock,
    activeStreamKeys: Set<string>,
    compactInline: boolean
  ): void {
    const key = blk.key;
    const combined = blk.combinedText;

    const defaultOpen = blk.isLive;
    const isOpen = this.userToggledKeys.has(key) ? (this.openMap.get(key) ?? defaultOpen) : defaultOpen;

    let thoughtEl = el.querySelector<HTMLElement>(".ag-thought");
    if (!thoughtEl) {
      el.innerHTML = `
        <div class="ag-thought ${isOpen ? "is-open" : ""}" data-acc-container="1">
          <button type="button" class="ag-disc-row" data-toggle-acc="${escapeHtml(key)}"></button>
          <div class="ag-accordion-body">
            <div class="ag-accordion-inner">
              <div class="ag-thought-prose" data-thought-body="1"></div>
            </div>
          </div>
        </div>`;
      thoughtEl = el.querySelector<HTMLElement>(".ag-thought")!;
    } else {
      thoughtEl.classList.toggle("is-open", isOpen);
    }

    const btn = thoughtEl.querySelector<HTMLElement>(".ag-disc-row")!;
    const durStr = !blk.isLive && blk.totalDurationMs > 0 ? formatWorkedDuration(blk.totalDurationMs) : "";
    const label = blk.isLive ? "Thinking" : durStr ? `Thought for ${durStr}` : "Thought";
    const nowServer = Date.now() + this.serverOffsetMs;
    const liveDur =
      blk.isLive && blk.liveStartedAtMs
        ? formatLiveDuration(blk.completedDurationMs + Math.max(0, nowServer - blk.liveStartedAtMs))
        : "";
    const btnSig = `${blk.isLive}|${label}|${blk.liveItemId || ""}|${blk.completedDurationMs}|${blk.liveStartedAtMs || 0}`;
    if (btn.dataset.sig !== btnSig) {
      btn.dataset.sig = btnSig;
      btn.innerHTML = `
        ${shimmerLabel(label, blk.isLive)}
        ${
          blk.isLive && blk.liveItemId
            ? `<span class="ag-dur" id="ag-live-dur-${escapeHtml(blk.liveItemId)}" data-base-ms="${blk.completedDurationMs}" data-started-ms="${blk.liveStartedAtMs || 0}">${liveDur}</span>`
            : ""
        }
        ${icons.chevronRight(14)}`;
    } else if (blk.isLive && blk.liveItemId) {
      const durEl = btn.querySelector<HTMLElement>(`#ag-live-dur-${CSS.escape(blk.liveItemId)}`);
      if (durEl && durEl.textContent !== liveDur) durEl.textContent = liveDur;
    }

    const body = thoughtEl.querySelector<HTMLElement>("[data-thought-body]")!;
    body.classList.toggle("is-live-scroll", blk.isLive);
    const slotKey = `${key}:reasoning`;

    if (blk.isLive) {
      activeStreamKeys.add(slotKey);
      this.streamEngine.setTarget(slotKey, combined, (visible) => {
        patchStreamingMarkdown(body, visible, true);
        body.scrollTop = body.scrollHeight;
        if (this.stickyBottom && !compactInline) this.scrollToBottom(false);
      });
    } else {
      this.streamEngine.flushAndRemove(slotKey);
      if (body.dataset.finalRendered !== combined) {
        body.dataset.finalRendered = combined;
        if (combined) {
          patchStreamingMarkdown(body, combined, false);
        } else {
          body.innerHTML = `<span style="color:var(--ag-text-muted)">No reasoning summary emitted.</span>`;
        }
      }
    }
  }

  private patchNativeGroupElement(
    el: HTMLElement,
    grp: Extract<WorkSubBlock, { type: "activity_group" }>,
    activeStreamKeys: Set<string>
  ): void {
    const accKey = grp.key;
    const defaultOpen = grp.hasLive;
    const isOpen = this.userToggledKeys.has(accKey) ? (this.openMap.get(accKey) ?? defaultOpen) : defaultOpen;

    let wrap = el.querySelector<HTMLElement>("[data-acc-container]");
    if (!wrap) {
      el.innerHTML = `
        <div class="${isOpen ? "is-open" : ""}" data-acc-container="1">
          <button type="button" class="ag-disc-row" data-toggle-acc="${escapeHtml(accKey)}"></button>
          <div class="ag-accordion-body">
            <div class="ag-accordion-inner">
              <div class="ag-indent-2" data-grp-rows="1"></div>
            </div>
          </div>
        </div>`;
      wrap = el.querySelector<HTMLElement>("[data-acc-container]")!;
    } else {
      wrap.classList.toggle("is-open", isOpen);
    }

    const btn = wrap.querySelector<HTMLElement>(".ag-disc-row")!;
    const label = summarizeNativeGroup(grp.steps, grp.hasLive);
    const btnSig = `${grp.hasLive}|${label}`;
    if (btn.dataset.sig !== btnSig) {
      btn.dataset.sig = btnSig;
      btn.innerHTML = `
        ${grp.hasLive ? icons.loadingDots(16) : ""}
        ${shimmerLabel(label, grp.hasLive)}
        ${icons.chevronRight(14)}`;
    }

    const rowsHost = wrap.querySelector<HTMLElement>("[data-grp-rows]")!;
    const existingRows = new Map<string, HTMLElement>();
    for (const ch of Array.from(rowsHost.children) as HTMLElement[]) {
      if (ch.dataset.stepKey) existingRows.set(ch.dataset.stepKey, ch);
    }
    const kept = new Set<string>();
    for (let i = 0; i < grp.steps.length; i++) {
      const st = grp.steps[i];
      kept.add(st.key);
      let row = existingRows.get(st.key);
      if (!row) {
        row = document.createElement("div");
        row.dataset.stepKey = st.key;
      }
      this.patchNativeToolRow(row, st, activeStreamKeys);
      if (rowsHost.children[i] !== row) rowsHost.insertBefore(row, rowsHost.children[i] || null);
    }
    for (const ch of Array.from(rowsHost.children) as HTMLElement[]) {
      if (!ch.dataset.stepKey || !kept.has(ch.dataset.stepKey)) ch.remove();
    }
  }

  private patchNativeToolRow(el: HTMLElement, st: UnifiedStep, activeStreamKeys: Set<string>): void {
    const key = st.key;

    // 1. Command / Read / Search / List (matches Screenshot 5 & 6: "Analyzed [TS] stream_engine.ts #L1-20")
    if (st.kind === "command") {
      const p = st.payload || {};
      const exitCode = p.exit_code;
      const isErr = !st.isLive && ((exitCode !== null && exitCode !== undefined && exitCode !== 0) || st.status === "failed");
      const disp = formatNativeCommandDisplay(st);
      const verb = disp.verb;
      const target = disp.target;
      const fileBadge = disp.fileBadgePath ? fileTypeIcon(disp.fileBadgePath) : "";
      const defaultOpen = st.isLive && disp.kind === "shell";
      const isOpen = this.userToggledKeys.has(key) ? (this.openMap.get(key) ?? defaultOpen) : defaultOpen;

      let stepEl = el.querySelector<HTMLElement>(".ag-tool-step");
      if (!stepEl) {
        el.innerHTML = `
          <div class="ag-tool-step ${isOpen ? "is-open" : ""}" data-acc-container="1">
            <button type="button" class="ag-tool-row" data-toggle-acc="${escapeHtml(key)}"></button>
            <div class="ag-accordion-body">
              <div class="ag-accordion-inner">
                <div class="ag-tool-detail">
                  <div class="ag-term-card">
                    <div class="ag-term-head">
                      <span class="ag-term-cwd" data-term-cwd="1"></span>
                      <span class="ag-term-cmd-body" data-term-cmd="1"></span>
                    </div>
                    <button type="button" class="ag-code-copy ag-term-copy" data-copy-code="1" title="Copy output" aria-label="Copy output">${icons.copy(14)}</button>
                    <pre class="ag-term-pre" data-term-pre="1"></pre>
                    <div class="ag-term-foot" data-term-foot="1" style="display:none"></div>
                  </div>
                </div>
              </div>
            </div>
          </div>`;
        stepEl = el.querySelector<HTMLElement>(".ag-tool-step")!;
      } else {
        stepEl.classList.toggle("is-open", isOpen);
      }

      const rowBtn = stepEl.querySelector<HTMLElement>(".ag-tool-row")!;
      const showRowChevron = disp.kind === "shell";
      const exitSuffix = isErr && disp.kind === "shell" && exitCode != null ? ` · Exited with code ${exitCode}` : "";
      const rowSig = `${st.isLive}|${exitSuffix}|${showRowChevron}|${verb}|${target}`;
      if (rowBtn.dataset.sig !== rowSig) {
        rowBtn.dataset.sig = rowSig;
        rowBtn.innerHTML = `
          ${st.isLive ? icons.taskRunning(16) : ""}
          ${shimmerLabel(verb, st.isLive, "ag-tool-verb")}
          ${fileBadge}
          ${target ? `<span class="ag-tool-target" title="${escapeHtml(disp.cleanCmd || target)}">${escapeHtml(target)}${exitSuffix ? `<span class="ag-tool-verb">${escapeHtml(exitSuffix)}</span>` : ""}</span>` : ""}
          ${showRowChevron ? icons.chevronRight(14) : ""}
          ${st.isLive && st.itemId ? `<span class="ag-tool-meta-right"><span class="ag-dur" id="ag-live-dur-${escapeHtml(st.itemId)}"></span></span>` : ""}`;
      }

      const cwdEl = stepEl.querySelector<HTMLElement>("[data-term-cwd]")!;
      const cwdName = basename(String(p.cwd || this.run?.cwd || ""));
      const cwdPrefix = cwdName ? `...\\${cwdName} $ ` : "$ ";
      if (cwdEl.textContent !== cwdPrefix) {
        cwdEl.textContent = cwdPrefix;
      }

      const cmdEl = stepEl.querySelector<HTMLElement>("[data-term-cmd]")!;
      const rawCmdText = disp.cleanCmd || String(p.command || "");
      if (cmdEl.dataset.rawCmd !== rawCmdText) {
        cmdEl.dataset.rawCmd = rawCmdText;
        cmdEl.innerHTML = highlightShellCommand(rawCmdText);
        cmdEl.title = rawCmdText;
      }

      const preEl = stepEl.querySelector<HTMLElement>("[data-term-pre]")!;
      if (st.eventId) preEl.id = `ag-ev-pre-${st.eventId}`;
      const outText = String(p.output || "");
      const slotKey = `${key}:cmd`;
      if (st.isLive) {
        activeStreamKeys.add(slotKey);
        this.streamEngine.setTarget(slotKey, outText, (visible) => {
          preEl.textContent = visible || "Running…";
          preEl.scrollTop = preEl.scrollHeight;
        });
      } else {
        this.streamEngine.flushAndRemove(slotKey);
        if (preEl.dataset.finalDone !== "1") {
          preEl.dataset.finalDone = "1";
          preEl.textContent = outText || "(no output)";
        }
      }

      const footEl = stepEl.querySelector<HTMLElement>("[data-term-foot]")!;
      if (!st.isLive && p.output_truncated && st.eventId) {
        footEl.style.display = "flex";
        if (!footEl.dataset.bound) {
          footEl.dataset.bound = "1";
          footEl.innerHTML = `<span>Truncated (${p.output_total_chars} chars)</span><button type="button" class="ag-mini-btn" data-load-full-event="${escapeHtml(st.eventId)}">Load full</button>`;
        }
      } else {
        footEl.style.display = "none";
      }
      return;
    }

    // 2. File Change with Color File-Type Icon, Lazy Diff & Native Side-Pane Open
    if (st.kind === "file_change") {
      const changes: any[] = Array.isArray(st.payload?.changes) ? st.payload.changes : [];
      const totalAdd = changes.reduce((acc, c) => acc + Number(c.added || 0), 0);
      const totalDel = changes.reduce((acc, c) => acc + Number(c.removed || 0), 0);
      const firstPath = changes[0]?.path || "";
      const { verb, target } = splitVerbTarget(st.summary || "Edited files");
      const defaultOpen = false;
      const isOpen = this.userToggledKeys.has(key) ? (this.openMap.get(key) ?? defaultOpen) : defaultOpen;

      const sig = `${st.isLive}|${st.summary}|${changes.map((c) => `${c.path}:${c.added}:${c.removed}`).join(",")}`;
      if (el.dataset.fcSig === sig) {
        el.querySelector(".ag-tool-step")?.classList.toggle("is-open", isOpen);
        return;
      }
      el.dataset.fcSig = sig;

      const fileRows = changes
        .map((ch, idx) => {
          const fp = String(ch.path || "");
          const addN = Number(ch.added || 0);
          const remN = Number(ch.removed || 0);
          const rowStats =
            addN > 0 || remN > 0
              ? `<span class="ag-diff-stats">${addN > 0 ? `<span class="ag-diff-stat-add">+${addN}</span>` : ""}${remN > 0 ? `<span class="ag-diff-stat-del">-${remN}</span>` : ""}</span>`
              : "";
          const diffDomId = `ag-diff-${(st.eventId || st.itemId || "fc").replace(/[^a-zA-Z0-9_-]/g, "")}-${idx}`;
          return `
            <div>
              <div class="ag-file-row">
                <button type="button" class="ag-file-row-btn"
                        data-toggle-diff="${escapeHtml(fp)}"
                        data-stage-id="${escapeHtml(st.stageId)}"
                        data-round="${st.round}"
                        data-diff-target="${diffDomId}">
                  ${fileTypeIcon(fp)}
                  <span class="ag-file-path" title="${escapeHtml(fp)}">${escapeHtml(fp)}</span>
                  ${rowStats}
                </button>
                <button type="button" class="ag-mini-btn" data-open-file="${escapeHtml(fp)}" title="Open in Antigravity side pane">
                  ${icons.external(11)}<span>Open</span>
                </button>
              </div>
              <div class="ag-diff-container" id="${diffDomId}" style="display:none;"></div>
            </div>`;
        })
        .join("");

      const inlineStats =
        totalAdd > 0 || totalDel > 0
          ? `<span class="ag-diff-stats">${totalAdd > 0 ? `<span class="ag-diff-stat-add">+${totalAdd}</span>` : ""}${totalDel > 0 ? `<span class="ag-diff-stat-del">-${totalDel}</span>` : ""}</span>`
          : "";

      el.innerHTML = `
        <div class="ag-tool-step ${isOpen ? "is-open" : ""}" data-acc-container="1">
          <button type="button" class="ag-tool-row" data-toggle-acc="${escapeHtml(key)}">
            ${st.isLive ? icons.loadingDots(16) : ""}
            ${shimmerLabel(verb, st.isLive, "ag-tool-verb")}
            ${firstPath ? fileTypeIcon(firstPath) : ""}
            ${target ? `<span class="ag-tool-target">${escapeHtml(target)}</span>` : ""}
            ${inlineStats}
            ${icons.chevronRight(14)}
          </button>
          <div class="ag-accordion-body">
            <div class="ag-accordion-inner">
              <div class="ag-tool-detail">
                <div class="ag-files-card">${fileRows || `<div class="ag-diff-empty">Applying patch…</div>`}</div>
              </div>
            </div>
          </div>
        </div>`;
      return;
    }

    // 3. Generic Tool Step
    const { verb, target } = splitVerbTarget(st.summary || st.kind);
    const sig = `${st.isLive}|${st.kind}|${st.summary}`;
    if (el.dataset.genSig === sig) return;
    el.dataset.genSig = sig;
    const isOpen = this.openMap.get(key) ?? false;
    const detail = st.kind === "plan" ? String(st.payload?.text || "") : JSON.stringify(st.payload || {}, null, 2);
    const preIdAttr = st.eventId ? ` id="ag-ev-pre-${escapeHtml(st.eventId)}"` : "";
    const truncFoot =
      !st.isLive && st.payload?.output_truncated && st.eventId
        ? `<div class="ag-term-foot"><span>Truncated (${Number(st.payload.output_total_chars || 0)} chars)</span><button type="button" class="ag-mini-btn" data-load-full-event="${escapeHtml(st.eventId)}">Load full</button></div>`
        : "";
    el.innerHTML = `
      <div class="ag-tool-step ${isOpen ? "is-open" : ""}" data-acc-container="1">
        <button type="button" class="ag-tool-row" data-toggle-acc="${escapeHtml(key)}">
          ${st.isLive ? icons.loadingDots(16) : ""}
          ${shimmerLabel(verb, st.isLive, "ag-tool-verb")}
          ${target ? `<span class="ag-tool-target">${escapeHtml(target)}</span>` : ""}
        </button>
        <div class="ag-accordion-body">
          <div class="ag-accordion-inner">
            <div class="ag-tool-detail">
              <div class="ag-term-card"><pre class="ag-term-pre"${preIdAttr}>${escapeHtml(detail)}</pre>${truncFoot}</div>
            </div>
          </div>
        </div>
      </div>`;
  }

  private patchAssistantMessage(
    el: HTMLElement,
    st: UnifiedStep,
    activeStreamKeys: Set<string>,
    compactInline: boolean,
    showFooterActions: boolean
  ): void {
    const text = String(st.payload?.text || "");
    let turnEl = el.querySelector<HTMLElement>(".ag-assistant-turn");
    if (!turnEl) {
      el.innerHTML = `
        <div class="ag-assistant-turn">
          <div class="ag-assistant-msg" data-msg-body="1"></div>
          <div class="ag-msg-actions" data-msg-actions="1" style="display:none"></div>
        </div>`;
      turnEl = el.querySelector<HTMLElement>(".ag-assistant-turn")!;
    }
    turnEl.dataset.rawText = text;
    const body = turnEl.querySelector<HTMLElement>("[data-msg-body]")!;
    const actions = turnEl.querySelector<HTMLElement>("[data-msg-actions]")!;
    const slotKey = `${st.key}:message`;

    if (st.isLive) {
      actions.style.display = "none";
      activeStreamKeys.add(slotKey);
      this.streamEngine.setTarget(slotKey, text, (visible) => {
        patchStreamingMarkdown(body, visible, true);
        if (this.stickyBottom && !compactInline) this.scrollToBottom(false);
      });
    } else {
      this.streamEngine.flushAndRemove(slotKey);
      if (body.dataset.finalRendered !== text) {
        body.dataset.finalRendered = text;
        patchStreamingMarkdown(body, text, false);
      }
      if (!compactInline && showFooterActions) {
        actions.style.display = "flex";
        const rel = formatRelativeTime(st.tsMs, this.serverOffsetMs);
        const actSig = `${rel}`;
        if (actions.dataset.sig !== actSig) {
          actions.dataset.sig = actSig;
          actions.innerHTML = `
            <button type="button" class="ag-msg-action-btn" data-copy-msg="1" title="Copy response">${icons.copy(16)}</button>
            ${rel ? `<span class="ag-msg-time">${escapeHtml(rel)}</span>` : ""}`;
        }
      } else {
        actions.style.display = "none";
      }
    }
  }

  private renderReceiptHtml(st: UnifiedStep, hasWarn: boolean): string {
    const r = st.payload || {};
    const rawFiles: any[] = r.files_touched || [];
    const failedCmds: any[] = r.failed_commands || [];
    const clues: any[] = r.suspicious_clues || [];
    const cwdNorm = String(this.run?.cwd || "").replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
    const isTempDot = (fp: string) => {
      const base = basename(String(fp || "")).toLowerCase();
      return /^(\.|tmp_|_tmp)/.test(base) && /\.(py|js|mjs|ps1|sh|tmp|bak)$/.test(base);
    };

    // Deduplicate legacy abs+rel duplicate entries and display clean cwd-relative paths
    const dedupMap = new Map<string, any>();
    for (const f of rawFiles) {
      const rawPath = String(f.path || "");
      const absNorm = String(f.abs_path || rawPath).replace(/\\/g, "/");
      let disp = rawPath.replace(/\\/g, "/");
      if (cwdNorm && absNorm.toLowerCase().startsWith(cwdNorm + "/")) {
        disp = absNorm.slice(cwdNorm.length + 1);
      } else if (cwdNorm && disp.toLowerCase().startsWith(cwdNorm + "/")) {
        disp = disp.slice(cwdNorm.length + 1);
      }
      const key = absNorm.toLowerCase();
      const anomaly = f.anomaly === "missing_on_disk" && isTempDot(disp) ? null : f.anomaly;
      const kind = f.anomaly === "missing_on_disk" && isTempDot(disp) ? "delete" : f.kind;
      const prev = dedupMap.get(key);
      if (!prev || (disp.length < String(prev.path || "").length)) {
        dedupMap.set(key, { ...f, path: disp, kind, anomaly });
      }
    }
    const files = Array.from(dedupMap.values());
    const realMissingCount = files.filter((f) => f.anomaly === "missing_on_disk" || f.anomaly === "empty_0B").length;
    const isOpen = this.openMap.get(st.key) ?? (r.turn_status === "failed");

    const filesHtml = files
      .map((f) => {
        const sz = f.size_bytes != null ? `${f.size_bytes} B` : f.kind === "delete" ? "removed" : "n/a";
        const flag = f.anomaly ? `<span class="ag-exit-badge">${escapeHtml(f.anomaly)}</span>` : "";
        return `<div style="display:flex;align-items:center;gap:6px;font-family:var(--ag-font-mono);font-size:11.5px;">
          ${fileTypeIcon(String(f.path || ""))}
          <span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escapeHtml(f.path)}</span>
          <span style="color:var(--ag-text-muted)">${sz}</span>${flag}
        </div>`;
      })
      .join("");

    const cluesHtml = clues
      .slice(0, 8)
      .map(
        (cl) => `
        <div class="ag-clue-row">
          <span class="ag-clue-tag">${escapeHtml(cl.keyword)}</span>
          <span>${escapeHtml(cl.snippet)}</span>
          <span class="ag-dur" style="margin-left:auto">${escapeHtml(cl.event_id)}</span>
        </div>`
      )
      .join("");

    const label = hasWarn
      ? `Verification · ${realMissingCount > 0 ? `${realMissingCount} file anomaly` : `${failedCmds.length} non-zero cmd`}`
      : `Verified · ${files.length} files, ${r.commands_total || 0} cmds`;

    return `
      <div class="${isOpen ? "is-open" : ""}" data-acc-container="1">
        <button type="button" class="ag-disc-row" data-toggle-acc="${escapeHtml(st.key)}" style="${hasWarn ? "color:var(--ag-warn)" : ""}">
          ${hasWarn ? icons.alert(13) : ""}
          <span class="ag-disc-label">${escapeHtml(label)}</span>
          ${icons.chevronRight(14)}
        </button>
        <div class="ag-accordion-body">
          <div class="ag-accordion-inner">
            <div class="ag-receipt-body">
              ${filesHtml ? `<div><div class="ag-receipt-section-title">Verified Files on Disk</div>${filesHtml}</div>` : ""}
              ${
                failedCmds.length > 0
                  ? `<div><div class="ag-receipt-section-title" style="color:var(--ag-err)">Non-Zero Exit Commands</div>${failedCmds
                      .map(
                        (fc) =>
                          `<div style="font-family:var(--ag-font-mono);font-size:11.5px;color:var(--ag-err)">[${escapeHtml(fc.event_id)}] exit ${fc.exit_code}: ${escapeHtml(extractCleanCommand({ command: fc.command }))}</div>`
                      )
                      .join("")}</div>`
                  : ""
              }
              ${cluesHtml ? `<div><div class="ag-receipt-section-title">Auto-Scanned Clues</div>${cluesHtml}</div>` : ""}
              ${!filesHtml && failedCmds.length === 0 && !cluesHtml ? `<div style="color:var(--ag-text-muted)">Turn verified cleanly with no anomalies.</div>` : ""}
            </div>
          </div>
        </div>
      </div>`;
  }

  private renderBannerHtml(st: UnifiedStep): string {
    const msg = String(st.payload?.message || st.summary || "").trim();
    if (st.kind === "interrupt") {
      return `<div class="ag-banner muted"><span>${escapeHtml(msg || "Stopped")}</span></div>`;
    }
    return `
      <div class="ag-banner error">
        ${icons.alert(16)}
        <span>${escapeHtml(msg)}</span>
      </div>`;
  }

  // ---------------------------------------------------------------------------
  // 1:1 Native Antigravity Composer Patcher & Actions
  // ---------------------------------------------------------------------------

  private patchComposer(): void {
    const input = document.getElementById("ag-composer-input") as HTMLTextAreaElement | null;
    const stopBtn = document.getElementById("ag-stop-btn") as HTMLButtonElement | null;
    const sendBtn = document.getElementById("ag-send-btn") as HTMLButtonElement | null;
    const modelLabel = document.getElementById("ag-composer-model-label");
    const targetPill = document.getElementById("ag-target-pill");
    const sandboxText = document.getElementById("ag-sandbox-text");
    const sandboxLabel = document.getElementById("ag-sandbox-label");
    const ctxRing = document.getElementById("ag-ctx-ring");
    if (!input || !stopBtn || !sendBtn || !modelLabel || !sandboxText || !ctxRing) return;

    const isRunning = this.run?.status === "running";
    const hasText = input.value.trim().length > 0;
    stopBtn.style.display = isRunning ? "inline-flex" : "none";
    sendBtn.style.display = !isRunning || hasText ? "inline-flex" : "none";

    const activeModelId = this.getEffectiveModelId();
    const shortModel = formatShortModelLabel(activeModelId, this.codexModels);
    const activeEffort = this.getEffectiveEffort(activeModelId);
    if (isRunning) {
      input.placeholder = "Steer Codex mid-turn…";
    } else {
      input.placeholder = this.run && !this.forceEmptyNewChat ? "Reply to Codex…" : "Ask Codex anything…";
    }
    if (modelLabel.textContent !== shortModel) modelLabel.textContent = shortModel;

    const modelIco = document.getElementById("ag-composer-model-ico");
    const nextModelIco = this.modelIcon(activeModelId, 14);
    if (modelIco && modelIco.dataset.sig !== nextModelIco) {
      modelIco.dataset.sig = nextModelIco;
      modelIco.innerHTML = nextModelIco;
    }

    if (targetPill) {
      targetPill.setAttribute("aria-label", `Select model, current: ${shortModel}`);
    }
    const effortEl = document.getElementById("ag-composer-effort");
    if (effortEl) {
      const effText = formatEffortLabel(activeEffort);
      if (effortEl.textContent !== effText) effortEl.textContent = effText;
    }

    const perm = this.getEffectivePerm();
    if (sandboxText.textContent !== perm.label) sandboxText.textContent = perm.label;
    const sandboxIco = document.getElementById("ag-sandbox-ico");
    const nextPermIco = perm.icon(14);
    if (sandboxIco && sandboxIco.dataset.sig !== perm.key) {
      sandboxIco.dataset.sig = perm.key;
      sandboxIco.innerHTML = nextPermIco;
    }
    if (sandboxLabel) sandboxLabel.setAttribute("aria-label", `Agent permissions, current: ${perm.label}`);

    // Context Window Circular Progress Ring (per-turn context occupancy)
    const ctxM = this.getContextWindowMetrics();
    const ringWarn = !ctxM.isLegacyTotal && ctxM.pct >= 80 && ctxM.pct < 95;
    const ringErr = !ctxM.isLegacyTotal && ctxM.pct >= 95;
    ctxRing.classList.toggle("is-warning", ringWarn);
    ctxRing.classList.toggle("is-error", ringErr);
    const tokUsed = formatTokens(ctxM.used) || "0";
    const tokWin = formatTokens(ctxM.win) || "200k";
    ctxRing.setAttribute(
      "title",
      ctxM.isLegacyTotal
        ? `Context window (legacy session · ${formatTokens(ctxM.cumulativeTotal) || "0"} total tokens)`
        : ctxM.used > 0
          ? `Context window: ${ctxM.pct}% used (${tokUsed} / ${tokWin})`
          : "Context window"
    );
    const ringSig = `${ctxM.pct}|${ctxM.used}`;
    if (ctxRing.dataset.sig !== ringSig) {
      ctxRing.dataset.sig = ringSig;
      ctxRing.innerHTML = icons.progressRing(ctxM.ratio, 14);
    }

    sendBtn.disabled = input.value.trim().length === 0;
    this.renderPopover();
  }

  private showToast(msg: string): void {
    const el = document.getElementById("ag-toast");
    if (!el) return;
    el.textContent = msg;
    if (this.toastTimer !== null) window.clearTimeout(this.toastTimer);
    this.toastTimer = window.setTimeout(() => {
      el.textContent = "";
    }, 2800);
  }

  private async handleComposerSubmit(): Promise<void> {
    const input = document.getElementById("ag-composer-input") as HTMLTextAreaElement | null;
    if (!input) return;
    const text = input.value.trim();
    if (!text) return;

    input.value = "";
    input.style.height = "40px";
    const sendBtn = document.getElementById("ag-send-btn") as HTMLButtonElement | null;
    if (sendBtn) sendBtn.disabled = true;

    if (this.run?.status === "running") {
      this.showToast("Injecting live steer…");
      try {
        const res = await this.app.callServerTool({
          name: "forge_app_user_action",
          arguments: {
            run_id: this.run.run_id,
            ...(this.conversationId ? { conversation_id: this.conversationId } : {}),
            action: "steer",
            message: text,
          },
        });
        const sc = extractStructured(res);
        this.showToast(sc?.ok ? "Steer injected" : sc?.error || "Steer failed");
        await this.pollNow(false, 0);
      } catch (err) {
        this.showToast(`Steer error: ${String(err)}`);
      }
      return;
    }

    this.stickyBottom = true;
    const action = this.forceEmptyNewChat || !this.run ? "new_chat" : "chat";
    const perm = this.getEffectivePerm();
    const activeModelId = this.getEffectiveModelId();
    const activeEffort = this.getEffectiveEffort(activeModelId);
    const chosenCwd = action === "new_chat" ? this.getEffectiveDraftCwd() : "";
    this.showToast(action === "new_chat" ? "Starting Codex thread…" : "Sending to Codex…");
    try {
      const res = await this.app.callServerTool({
        name: "forge_app_user_action",
        arguments: {
          run_id: action === "new_chat" ? "" : this.run?.run_id || "",
          ...(this.conversationId ? { conversation_id: this.conversationId } : {}),
          action,
          message: text,
          ...(chosenCwd ? { cwd: chosenCwd } : {}),
          ...(activeModelId ? { model: activeModelId } : {}),
          ...(activeEffort ? { reasoning_effort: activeEffort } : {}),
          sandbox: perm.sandbox,
          approval_policy: perm.approvalPolicy,
        },
      });
      const sc = extractStructured(res);
      if (sc?.ok && sc?.run_id) {
        this.forceEmptyNewChat = false;
        if (sc.run_id !== this.activeRunId) this.switchRun(sc.run_id, true);
        else await this.pollNow(true, 0);
        this.showToast("");
      } else {
        this.showToast(sc?.error || "Send failed");
      }
    } catch (err) {
      this.showToast(`Error: ${String(err)}`);
    }
  }

  private async handleInterrupt(): Promise<void> {
    if (!this.run) return;
    this.showToast("Stopping…");
    try {
      const res = await this.app.callServerTool({
        name: "forge_app_user_action",
        arguments: {
          run_id: this.run.run_id,
          ...(this.conversationId ? { conversation_id: this.conversationId } : {}),
          action: "interrupt",
          message: "User clicked stop",
        },
      });
      const sc = extractStructured(res);
      this.showToast(sc?.ok ? "Interrupted" : sc?.error || "Stop failed");
      await this.pollNow(false, 0);
    } catch (err) {
      this.showToast(`Stop error: ${String(err)}`);
    }
  }

  // ---------------------------------------------------------------------------
  // Lazy Diff, Full Event Output & Native Antigravity File Open
  // ---------------------------------------------------------------------------

  private async toggleFileDiff(filePath: string, stageId: string, round: number, containerId: string): Promise<void> {
    const container = document.getElementById(containerId);
    if (!container || !this.run) return;
    const currentlyOpen = this.diffOpenMap.get(containerId) ?? false;
    if (currentlyOpen) {
      this.diffOpenMap.set(containerId, false);
      container.style.display = "none";
      return;
    }
    this.diffOpenMap.set(containerId, true);
    container.style.display = "block";

    const cacheKey = `${this.run.run_id}|${stageId}|${round}|${filePath}`;
    if (this.diffCache.has(cacheKey)) {
      container.innerHTML = renderUnifiedDiff(this.diffCache.get(cacheKey) || "");
      return;
    }

    container.innerHTML = `<div class="ag-diff-empty">Loading diff…</div>`;
    try {
      const res = await this.app.callServerTool({
        name: "forge_app_read_diff",
        arguments: { run_id: this.run.run_id, stage_id: stageId, round, file_path: filePath },
      });
      const sc = extractStructured(res);
      const diffText = String(sc?.diff || "");
      this.diffCache.set(cacheKey, diffText);
      container.innerHTML = renderUnifiedDiff(diffText);
    } catch (err) {
      container.innerHTML = `<div class="ag-diff-empty">Failed to load diff: ${escapeHtml(String(err))}</div>`;
    }
  }

  private async loadFullEventOutput(eventId: string, btn: HTMLElement): Promise<void> {
    if (!this.run) return;
    btn.textContent = "Loading…";
    try {
      const res = await this.app.callServerTool({
        name: "forge_app_read_event",
        arguments: { run_id: this.run.run_id, event_id: eventId, offset: 0, limit: 64000 },
      });
      const sc = extractStructured(res);
      const pre = document.getElementById(`ag-ev-pre-${eventId}`);
      if (pre && typeof sc?.content === "string") pre.textContent = sc.content;
      btn.closest(".ag-term-foot")?.remove();
    } catch {
      btn.textContent = "Retry";
    }
  }

  private async openFileInAntigravity(filePath: string): Promise<void> {
    if (!this.run || !filePath) return;
    await this.openUriInAntigravity(toFileUri(this.run.cwd, filePath));
  }

  private async openUriInAntigravity(uri: string): Promise<void> {
    try {
      const res = await this.app.request(
        { method: "com.google.antigravity/toggle-aux-pane", params: { tabType: "fileView", uri } } as any,
        z.object({ isError: z.boolean().optional() }).passthrough()
      );
      if (res?.isError) this.showToast(`Cannot open ${basename(uri)} in this view`);
    } catch {
      this.showToast(`File: ${basename(uri)}`);
    }
  }

  private scrollToBottom(smooth: boolean): void {
    const scrollEl = document.getElementById("ag-scroll");
    if (!scrollEl) return;
    scrollEl.scrollTo({ top: scrollEl.scrollHeight, behavior: smooth ? "smooth" : "auto" });
  }
}

// Boot
document.documentElement.style.setProperty("--ag-dpr", String(window.devicePixelRatio || 1));
const mountEl = document.getElementById("app");
if (mountEl) {
  const instance = new CodexForgeApp(mountEl);
  void instance.start();
}
