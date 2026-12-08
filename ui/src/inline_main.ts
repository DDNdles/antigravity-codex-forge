/**
 * Ultra-Light Codex Forge Inline Card MCP App (~15 KB single-file HTML).
 *
 * - Zero @modelcontextprotocol/ext-apps / zod overhead (tiny direct SEP-1865 JSON-RPC client)
 * - Zero embedded WOFF2 fonts (zero font decode cost on mount)
 * - Zero MCP RPCs & zero hidden DOM rendering while collapsed (fetches on demand when clicked)
 */

import type { LiveItem, RunMeta, TraceEvent } from "./types";

const PROTOCOL_VERSION = "2026-01-26";
const APP_VERSION = "0.1.7";

// Minimal inline SVG icons (exact Material Symbols geometry matching main panel)
const MS = (d: string, size = 14, cls = "ag-ico") =>
  `<svg class="${cls}" width="${size}" height="${size}" viewBox="0 -960 960 960" fill="currentColor" aria-hidden="true"><path d="${d}"/></svg>`;

const ICO = {
  subagent: (sz = 13) =>
    MS("M180-140V-320.85q0-29.84 21.24-51.03t51.07-21.19H707.69q29.83,0 51.07,21.24T780-320.77V-140H180ZM365.77-448.46q-77.09,0-131.43-54.34T180-634.23t54.34-131.43T365.77-820H594.23q77.09,0 131.43,54.34T780-634.23T725.66-502.8T594.23-448.46H365.77ZM240-200H720V-320.77q0-5.39-3.46-8.85t-8.85-3.46H252.31q-5.39,0-8.85,3.46T240-320.77V-200ZM365.77-508.46H594.23q52.69,0 89.23-36.54T720-634.23t-36.54-89.23T594.23-760H365.77q-52.69,0-89.23,36.54T240-634.23T276.54-545t89.23,36.54Zm24.65-101.1q9.96-9.95 9.96-24.65t-9.95-24.67t-24.65-9.96t-24.67,9.95t-9.96,24.65t9.95,24.67t24.65,9.96t24.67-9.95Zm228.46,0q9.96-9.95 9.96-24.65t-9.95-24.67t-24.65-9.96t-24.67,9.95t-9.96,24.65t9.95,24.67t24.65,9.96t24.67-9.95Z", sz),
  chevronRight: (sz = 14) =>
    MS("M517.85-480L354.92-642.92q-8.31-8.31-8.5-20.88t8.5-21.27T376-693.77t21.08,8.69L576.85-505.31q5.62,5.62 7.92,11.85T587.08-480t-2.31,13.46t-7.92,11.85L397.08-274.92q-8.31,8.31-20.88,8.5t-21.27-8.5T346.23-296t8.69-21.08L517.85-480Z", sz, "ag-ico ag-chevron"),
  xCircle: (sz = 13) =>
    MS("M336-293.85l144-144l144,144L666.15-336l-144-144l144-144L624-666.15l-144,144l-144-144L293.85-624l144,144l-144,144L336-293.85ZM480.07-100q-78.84,0-148.2-29.92T211.18-211.13T129.93-331.76T100-479.93t29.92-148.2t81.21-120.68t120.63-81.25T479.93-860t148.2,29.92t120.68,81.21t81.25,120.63T860-480.07t-29.92,148.2T748.87-211.18T628.24-129.93T480.07-100ZM480-160q134,0 227-93t93-227T707-707T480-800T253-707T160-480t93,227t227,93Z", sz, "ag-ico ag-ico-err"),
  checkCircleMono: (sz = 14) =>
    MS("M423.23-309.85L692.15-578.77L650-620.92L423.23-394.15l-114-114L267.08-466L423.23-309.85ZM480.07-100q-78.84,0-148.2-29.92T211.18-211.13T129.93-331.76T100-479.93t29.92-148.2t81.21-120.68t120.63-81.25T479.93-860t148.2,29.92t120.68,81.21t81.25,120.63T860-480.07t-29.92,148.2T748.87-211.18T628.24-129.93T480.07-100ZM480-160q134,0 227-93t93-227T707-707T480-800T253-707T160-480t93,227t227,93Z", sz, "ag-ico ag-ico-mono-check"),
  terminal: (sz = 13) =>
    MS("M172.31-180Q142-180 121-201t-21-51.31V-707.69Q100-738 121-759t51.31-21H787.69Q818-780 839-759t21,51.31v455.38Q860-222 839-201t-51.31,21H172.31Zm0-60H787.69q4.62,0 8.46-3.85t3.85-8.46V-640H160v387.69q0,4.62 3.85,8.46t8.46,3.85ZM300-294.23L258.23-336l103-104l-104-104L300-585.77L445.77-440L300-294.23ZM490-290v-60H710v60H490Z", sz),
  fileDiff: (sz = 13) =>
    MS("M510-530h60v-80h80v-60H570v-80H510v80H430v60h80v80ZM430-370H650v-60H430v60ZM332.31-220Q302-220 281-241t-21-51.31V-827.69Q260-858 281-879t51.31-21H610L820-690v397.69Q820-262 799-241t-51.31,21H332.31Zm0-60H747.69q4.62,0 8.46-3.85t3.85-8.46V-660L580-840H332.31q-4.62,0-8.46,3.85T320-827.69v535.38q0,4.62 3.85,8.46t8.46,3.85Z", sz),
  loadingDots: (size = 16) => {
    const dot = Math.max(3, Math.round(size / 4));
    const gap = Math.max(2, Math.round(size / 8));
    return `<span class="ag-loading-dots" aria-hidden="true" style="width:${size}px;height:${size}px;grid-template-columns:repeat(2,${dot}px);gap:${gap}px">${["0s", "-1.05s", "-0.35s", "-0.7s"]
      .map((d) => `<span class="ag-loading-dot" style="width:${dot}px;height:${dot}px;animation-delay:${d}"></span>`)
      .join("")}</span>`;
  },
  taskRunning: (size = 14) =>
    `<svg class="ag-ico ag-task-running" width="${size}" height="${size}" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.7 5.2L6.7 8L3.7 10.8"/><path class="ag-task-caret" d="M8.3 10.8H12.3"/></svg>`,
  progressRing: (ratio: number, size = 13) => {
    const r = 6;
    const circ = 2 * Math.PI * r;
    const clamped = Math.max(0, Math.min(1, Number.isFinite(ratio) ? ratio : 0));
    return `<svg class="ag-ico" width="${size}" height="${size}" viewBox="0 0 16 16" fill="none" aria-hidden="true" style="transform:rotate(-90deg)"><circle cx="8" cy="8" r="${r}" stroke="currentColor" stroke-width="2" opacity="0.25"/><circle cx="8" cy="8" r="${r}" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-dasharray="${circ.toFixed(2)}" stroke-dashoffset="${(circ * (1 - clamped)).toFixed(2)}"/></svg>`;
  },
};

function esc(s: string): string {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtDur(ms?: number | null): string {
  if (ms == null || !Number.isFinite(ms) || ms < 0) return "";
  const sec = Math.max(1, Math.round(ms / 1000));
  if (sec < 60) return `${sec}s`;
  return `${Math.round(sec / 60)}m`;
}

function summaryLine(text?: string | null, limit = 64): string {
  for (const line of String(text || "").split(/\r?\n/)) {
    const c = line.replace(/\s+/g, " ").trim().replace(/^[#*\-•>]+\s*/, "").trim();
    if (!c) continue;
    return c.length > limit ? `${c.slice(0, limit - 1).trimEnd()}…` : c;
  }
  return "";
}

function unwrapCmd(payload: Record<string, any>): string {
  const actions = Array.isArray(payload?.actions) ? payload.actions : [];
  for (const act of actions) {
    if (act && typeof act.command === "string" && act.command.trim()) return act.command.trim();
  }
  let raw = String(payload?.command || "").trim();
  const m = raw.match(/^(?:"[^"]*(?:pwsh|powershell|cmd|bash|sh)(?:\.exe)?"|(?:pwsh|powershell|cmd|bash|sh)(?:\.exe)?)\s+(?:-[A-Za-z]+\s+)*(?:-Command|-c|-lc|\/c)\s+([\s\S]+)$/i);
  if (m) {
    raw = m[1].trim();
    if ((raw.startsWith('"') && raw.endsWith('"')) || (raw.startsWith("'") && raw.endsWith("'"))) raw = raw.slice(1, -1);
  }
  return raw;
}

function renderSimpleMarkdown(md: string): string {
  const parts: string[] = [];
  const fenceRe = /```[A-Za-z0-9_+#.-]*\n([\s\S]*?)```/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = fenceRe.exec(md)) !== null) {
    if (m.index > last) {
      parts.push(esc(md.slice(last, m.index)).replace(/`([^`\n]+)`/g, "<code>$1</code>"));
    }
    parts.push(`<pre><code>${esc(m[1].replace(/\n$/, ""))}</code></pre>`);
    last = fenceRe.lastIndex;
  }
  if (last < md.length) {
    parts.push(esc(md.slice(last)).replace(/`([^`\n]+)`/g, "<code>$1</code>"));
  }
  return parts.join("");
}

// ---------------------------------------------------------------------------
// Tiny Zero-Dependency SEP-1865 MCP App Client
// ---------------------------------------------------------------------------

class MiniMcpClient {
  private nextId = 1;
  private pending = new Map<number, { resolve: (v: any) => void; reject: (e: any) => void }>();
  private resizeScheduled = false;
  private lastW = 0;
  private lastH = 0;

  onToolInput?: (args: Record<string, any>) => void;
  onToolResult?: (result: any) => void;
  onToolCancelled?: () => void;
  onHostContext?: (ctx: any) => void;

  constructor() {
    window.addEventListener("message", (ev) => {
      if (ev.source !== window.parent) return;
      const msg = ev.data;
      if (!msg || typeof msg !== "object" || msg.jsonrpc !== "2.0") return;

      if (msg.id != null && !msg.method) {
        const p = this.pending.get(msg.id);
        if (p) {
          this.pending.delete(msg.id);
          if (msg.error) p.reject(new Error(msg.error.message || "RPC error"));
          else p.resolve(msg.result);
        }
        return;
      }

      if (msg.method === "ping" || msg.method === "ui/resource-teardown") {
        if (msg.id != null) this.post({ jsonrpc: "2.0", id: msg.id, result: {} });
        return;
      }
      if (msg.method === "ui/notifications/tool-input") {
        this.onToolInput?.(msg.params?.arguments || {});
      } else if (msg.method === "ui/notifications/tool-result") {
        this.onToolResult?.(msg.params);
      } else if (msg.method === "ui/notifications/tool-cancelled") {
        this.onToolCancelled?.();
      } else if (msg.method === "ui/notifications/host-context-changed") {
        this.onHostContext?.(msg.params);
      }
    });
  }

  private post(payload: any): void {
    window.parent.postMessage(payload, "*");
  }

  request(method: string, params: any): Promise<any> {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.post({ jsonrpc: "2.0", id, method, params });
    });
  }

  notify(method: string, params?: any): void {
    const payload: any = { jsonrpc: "2.0", method };
    if (params !== undefined) payload.params = params;
    this.post(payload);
  }

  async connect(): Promise<any> {
    const res = await this.request("ui/initialize", {
      appCapabilities: {},
      appInfo: { name: "Codex Forge", version: APP_VERSION },
      protocolVersion: PROTOCOL_VERSION,
    });
    this.notify("ui/notifications/initialized");
    this.startAutoResize();
    return res;
  }

  callTool(name: string, args: Record<string, any>): Promise<any> {
    return this.request("tools/call", { name, arguments: args });
  }

  reportSizeNow(): void {
    if (this.resizeScheduled) return;
    this.resizeScheduled = true;
    requestAnimationFrame(() => {
      this.resizeScheduled = false;
      const docEl = document.documentElement;
      const prev = docEl.style.height;
      docEl.style.height = "max-content";
      const h = Math.ceil(docEl.getBoundingClientRect().height);
      docEl.style.height = prev;
      const w = Math.ceil(window.innerWidth);
      if (w !== this.lastW || h !== this.lastH) {
        this.lastW = w;
        this.lastH = h;
        this.notify("ui/notifications/size-changed", { width: w, height: h });
      }
    });
  }

  private startAutoResize(): void {
    this.reportSizeNow();
    if (typeof ResizeObserver !== "undefined") {
      const ro = new ResizeObserver(() => this.reportSizeNow());
      ro.observe(document.documentElement);
      ro.observe(document.body);
    }
  }
}

// ---------------------------------------------------------------------------
// Ultra-Light Inline Card Controller
// ---------------------------------------------------------------------------

class CodexInlineCard {
  private root: HTMLElement;
  private client = new MiniMcpClient();
  private runId = "";
  private toolName = "";
  private stageId = "";
  private round = 0;
  private promptSummary = "";
  private payload: any = null;
  private run: RunMeta | null = null;
  private events: TraceEvent[] = [];
  private eventsById = new Set<string>();
  private liveItems: LiveItem[] = [];
  private latestSeq = 0;
  private streamSeq = 0;
  private serverOffsetMs = 0;

  private expanded = false;
  private loadingTrace = false;
  private openItems = new Set<string>();
  private pollTimer: number | null = null;
  private pollInFlight = false;
  private clockTimer: number | null = null;

  constructor(root: HTMLElement) {
    this.root = root;
    this.root.innerHTML = `<div class="ag-inline-surface" id="ag-inline-surface"></div>`;

    this.client.onHostContext = (ctx) => this.applyHostContext(ctx);

    this.client.onToolInput = (args) => {
      if (typeof args.stage_id === "string" && args.stage_id.trim()) this.stageId = args.stage_id.trim();
      if (typeof args.prompt === "string" && args.prompt.trim()) this.promptSummary = summaryLine(args.prompt);
      if (typeof args.run_id === "string" && args.run_id.trim() && !this.runId) this.runId = args.run_id.trim();
      this.render();
    };

    this.client.onToolResult = (result) => {
      const sc = result?.structuredContent;
      if (!sc || typeof sc !== "object") return;
      if (typeof sc.tool === "string") this.toolName = sc.tool;
      if (typeof sc.stage_id === "string" && sc.stage_id) this.stageId = sc.stage_id;
      if (typeof sc.round === "number" && sc.round > 0) this.round = sc.round;
      if (typeof sc.prompt_summary === "string" && sc.prompt_summary.trim()) {
        this.promptSummary = summaryLine(sc.prompt_summary);
      }
      if (typeof sc.run_id === "string" && sc.run_id) this.runId = sc.run_id;
      if (sc.run && typeof sc.run === "object") {
        this.run = sc.run as RunMeta;
        if (!this.runId && this.run.run_id) this.runId = this.run.run_id;
      }
      if (typeof sc.server_time_ms === "number") this.serverOffsetMs = sc.server_time_ms - Date.now();
      this.payload = sc;

      this.render();
      // ZERO RPCs when collapsed and already completed!
      if (this.isRoundRunning()) {
        this.startClock();
        this.schedulePoll(120);
      }
    };

    this.client.onToolCancelled = () => {
      if (this.runId && (this.expanded || this.isRoundRunning())) {
        void this.pollNow(0);
      }
    };

    this.root.addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      if (!target) return;
      if (target.closest("#ag-inline-head-btn")) {
        this.expanded = !this.expanded;
        this.render();
        if (this.expanded && this.events.length === 0 && this.runId) {
          this.loadingTrace = true;
          this.renderBody();
          void this.pollNow(0);
        }
        return;
      }
      const toggleBtn = target.closest<HTMLElement>("[data-toggle-item]");
      if (toggleBtn) {
        const k = toggleBtn.dataset.toggleItem || "";
        if (k) {
          if (this.openItems.has(k)) this.openItems.delete(k);
          else this.openItems.add(k);
          this.renderBody();
        }
      }
    });
  }

  private applyHostContext(ctx: any): void {
    if (!ctx || typeof ctx !== "object") return;
    if (ctx.theme) {
      document.documentElement.dataset.theme = ctx.theme;
      document.documentElement.classList.toggle("dark", ctx.theme === "dark");
    }
    const vars = ctx.styles?.variables;
    if (vars && typeof vars === "object") {
      const style = document.documentElement.style;
      for (const [k, v] of Object.entries(vars)) {
        if (typeof v === "string" && k.startsWith("--")) style.setProperty(k, v);
      }
    }
  }

  async start(): Promise<void> {
    if (window.devicePixelRatio > 0) {
      document.documentElement.style.setProperty("--ag-dpr", String(window.devicePixelRatio));
    }
    try {
      const init = await this.client.connect();
      if (init?.hostContext) this.applyHostContext(init.hostContext);
    } catch {
      const dark = window.matchMedia?.("(prefers-color-scheme: dark)").matches;
      document.documentElement.dataset.theme = dark ? "dark" : "light";
      document.documentElement.classList.toggle("dark", Boolean(dark));
    }
  }

  private isRoundRunning(): boolean {
    if (!this.run) return false;
    const r = this.run;
    if (this.toolName === "forge_create_run") return r.status === "running";
    const pStatus = String(this.payload?.result?.status || "");
    if (this.payload?.result?.receipt || pStatus === "completed" || pStatus === "failed") return false;
    const stageId = this.stageId || r.active_stage_id || "";
    const hasReceipt = this.events.some(
      (ev) => ev.kind === "receipt" && (!stageId || ev.stage_id === stageId) && (!this.round || ev.round === this.round)
    );
    if (hasReceipt) return false;
    const stageObj = r.stages?.find((s) => s.stage_id === stageId) || r.stages?.[0];
    if (this.round > 0 && Number(stageObj?.current_round || 0) > this.round) return false;
    return r.status === "running";
  }

  private startClock(): void {
    if (this.clockTimer !== null) return;
    this.clockTimer = window.setInterval(() => {
      if (!this.isRoundRunning()) {
        if (this.clockTimer !== null) {
          window.clearInterval(this.clockTimer);
          this.clockTimer = null;
        }
        return;
      }
      const el = document.getElementById("ag-inline-elapsed");
      if (el && this.run?.turn_started_at_ms) {
        el.textContent = fmtDur(Math.max(0, Date.now() + this.serverOffsetMs - this.run.turn_started_at_ms));
      }
    }, 500);
  }

  private schedulePoll(delayMs: number): void {
    if (this.pollTimer !== null) window.clearTimeout(this.pollTimer);
    if (!this.isRoundRunning()) {
      this.pollTimer = null;
      return;
    }
    this.pollTimer = window.setTimeout(() => {
      void this.pollNow(1500);
    }, delayMs);
  }

  private async pollNow(waitMs: number): Promise<void> {
    if (this.pollInFlight || !this.runId) return;
    this.pollInFlight = true;
    try {
      const resp = await this.client.callTool("forge_app_state", {
        run_id: this.runId,
        since_seq: this.latestSeq,
        since_stream_seq: this.streamSeq,
        wait_ms: waitMs,
        include_runs: false,
        lite: true,
      });
      const data = resp?.structuredContent;
      if (data && typeof data === "object") {
        if (typeof data.server_time_ms === "number") this.serverOffsetMs = data.server_time_ms - Date.now();
        if (data.run) this.run = data.run as RunMeta;
        if (Array.isArray(data.events)) {
          for (const ev of data.events as TraceEvent[]) {
            if (ev?.event_id && !this.eventsById.has(ev.event_id)) {
              this.eventsById.add(ev.event_id);
              this.events.push(ev);
            }
          }
          this.events.sort((a, b) => a.seq - b.seq);
        }
        if (typeof data.latest_seq === "number") this.latestSeq = Math.max(this.latestSeq, data.latest_seq);
        if (typeof data.stream_seq === "number") this.streamSeq = data.stream_seq;
        this.liveItems = Array.isArray(data.live_items) ? data.live_items : [];
      }
    } catch {
      // ignore transient error
    } finally {
      this.pollInFlight = false;
      this.loadingTrace = false;
      this.render();
      if (this.isRoundRunning()) this.schedulePoll(120);
    }
  }

  private render(): void {
    const surface = document.getElementById("ag-inline-surface");
    if (!surface) return;

    // 1. Checklist card for forge_create_run
    if (this.toolName === "forge_create_run" && this.run) {
      const r = this.run;
      const done = r.stages.filter((s) => s.status === "passed" || s.status === "user_approved" || s.status === "completed").length;
      const sig = `create|${r.run_id}|${r.stages.map((s) => `${s.stage_id}:${s.status}`).join(",")}`;
      if (surface.dataset.sig !== sig) {
        surface.dataset.sig = sig;
        const rows = r.stages
          .map((st) => {
            const isDone = st.status === "passed" || st.status === "user_approved" || st.status === "completed";
            const ico = isDone
              ? ICO.checkCircleMono(14)
              : st.status === "running"
                ? ICO.loadingDots(15)
                : `<span class="ag-step-dot-pending"></span>`;
            return `<div class="ag-step-check-row ${st.status === "running" ? "is-active" : ""}">${ico}<span>${esc(st.title)}</span></div>`;
          })
          .join("");
        surface.innerHTML = `<div class="ag-disc-head-line"><span class="ag-disc-row" style="cursor:default;pointer-events:none">${ICO.subagent(13)}<span>${esc(r.title)}</span></span><span class="ag-steps-pill">${ICO.progressRing(r.stages.length ? done / r.stages.length : 0, 13)}<span>${done}/${r.stages.length} steps</span></span></div><div class="ag-steps-card">${rows}</div>`;
        this.client.reportSizeNow();
      }
      return;
    }

    // 2. Standard 1-line native Codex subagent card
    let accEl = document.getElementById("ag-inline-acc");
    let headBtn = document.getElementById("ag-inline-head-btn");
    if (!accEl || !headBtn) {
      surface.innerHTML = `<div class="${this.expanded ? "is-open" : ""}" id="ag-inline-acc"><button type="button" class="ag-inline-head" id="ag-inline-head-btn" aria-expanded="${this.expanded}"></button><div class="ag-accordion-body"><div class="ag-accordion-inner"><div class="ag-inline-body" id="ag-inline-timeline"></div></div></div></div>`;
      accEl = document.getElementById("ag-inline-acc");
      headBtn = document.getElementById("ag-inline-head-btn");
    }
    if (!accEl || !headBtn) return;

    accEl.classList.toggle("is-open", this.expanded);
    headBtn.setAttribute("aria-expanded", this.expanded ? "true" : "false");

    if (!this.run) {
      const label = this.promptSummary ? `Starting Codex · ${this.promptSummary}` : "Starting Codex Subagent…";
      if (headBtn.dataset.sig !== `init|${label}`) {
        headBtn.dataset.sig = `init|${label}`;
        headBtn.innerHTML = `${ICO.loadingDots(15)}<span class="ag-inline-title ag-shimmer">${esc(label)}</span>${ICO.chevronRight(14)}`;
        this.client.reportSizeNow();
      }
      return;
    }

    const r = this.run;
    const stageId = this.stageId || r.active_stage_id || "";
    const stageObj = r.stages?.find((s) => s.stage_id === stageId) || r.stages?.[0];
    const running = this.isRoundRunning();
    const receiptEvent = this.events.find(
      (ev) => ev.kind === "receipt" && (!stageId || ev.stage_id === stageId) && (!this.round || ev.round === this.round)
    );
    const receiptObj = (receiptEvent?.payload || this.payload?.result?.receipt || null) as Record<string, any> | null;
    const turnStatus = String(receiptObj?.turn_status || this.payload?.result?.status || "");
    const isFailed = !running && (turnStatus === "failed" || turnStatus === "interrupted");

    const baseTitle = (stageObj?.title || r.title || "").trim();
    const isGeneric = !baseTitle || /^codex(?:\s+subagent)?$/i.test(baseTitle);
    const totalRounds = Number(stageObj?.current_round || 0);
    const roundBadge = this.round > 0 && (totalRounds > 1 || this.round > 1) ? ` #${this.round}` : "";
    const pText = this.promptSummary;

    let titleText = "";
    if (running) {
      const focus = (r.active_focus || "").trim();
      titleText = focus && focus !== "Working…" ? focus : pText || baseTitle || "Working…";
    } else if (this.round > 1 && pText) {
      titleText = `Codex${roundBadge} · ${pText}`;
    } else if (!isGeneric) {
      titleText = `Codex${roundBadge} · ${baseTitle}`;
    } else if (pText) {
      titleText = `Codex${roundBadge} · ${pText}`;
    } else {
      titleText = `Codex Subagent${roundBadge}`;
    }

    const metaParts: string[] = [];
    if (!running) {
      const durStr = fmtDur(Number(receiptObj?.duration_ms || 0));
      if (durStr) metaParts.push(durStr);
      const filesCount = Array.isArray(receiptObj?.files_touched) ? receiptObj.files_touched.length : 0;
      const cmdsCount = Number(receiptObj?.commands_total || 0);
      if (filesCount > 0) metaParts.push(`${filesCount} ${filesCount === 1 ? "file" : "files"}`);
      if (cmdsCount > 0) metaParts.push(`${cmdsCount} ${cmdsCount === 1 ? "cmd" : "cmds"}`);
      if (isFailed) metaParts.push(turnStatus);
    }
    const metaText = metaParts.join(" · ");
    const elapsed =
      running && r.turn_started_at_ms
        ? fmtDur(Math.max(0, Date.now() + this.serverOffsetMs - r.turn_started_at_ms))
        : "";

    const headSig = `${r.run_id}|${stageId}|${this.round}|${running}|${isFailed}|${titleText}|${metaText}`;
    if (headBtn.dataset.sig !== headSig) {
      headBtn.dataset.sig = headSig;
      const lead = running ? ICO.loadingDots(15) : isFailed ? ICO.xCircle(13) : ICO.subagent(13);
      const tail = running
        ? `<span class="ag-dur" id="ag-inline-elapsed">${elapsed}</span>`
        : metaText
          ? `<span class="ag-inline-meta ${isFailed ? "is-err" : ""}">${esc(metaText)}</span>`
          : "";
      headBtn.innerHTML = `${lead}<span class="ag-inline-title ${running ? "ag-shimmer" : ""}">${esc(titleText)}</span>${tail}${ICO.chevronRight(14)}`;
    }

    // ONLY build body DOM when expanded!
    if (this.expanded) {
      this.renderBody();
    }
    this.client.reportSizeNow();
  }

  private renderBody(): void {
    const body = document.getElementById("ag-inline-timeline");
    if (!body || !this.expanded) return;

    const stageId = this.stageId || this.run?.active_stage_id || "";
    const filteredEvents = this.events.filter(
      (ev) => (!stageId || !ev.stage_id || ev.stage_id === stageId) && (!this.round || !ev.round || ev.round === this.round)
    );
    const filteredLive = this.liveItems.filter(
      (li) => (!stageId || !li.stage_id || li.stage_id === stageId) && (!this.round || !li.round || li.round === this.round)
    );

    if (filteredEvents.length === 0 && filteredLive.length === 0) {
      if (this.loadingTrace) {
        body.innerHTML = `<div class="ag-loading-hint">${ICO.loadingDots(14)}<span>Loading trajectory…</span></div>`;
        this.client.reportSizeNow();
        return;
      }
      const receiptObj = this.payload?.result?.receipt;
      const excerpt = String(receiptObj?.codex_reply_excerpt || "").trim();
      const pieces: string[] = [];
      if (this.promptSummary) pieces.push(`<div class="ag-inline-prompt">${esc(this.promptSummary)}</div>`);
      if (excerpt) pieces.push(`<div class="ag-reply-box">${renderSimpleMarkdown(excerpt)}</div>`);
      body.innerHTML = pieces.join("") || `<div class="ag-loading-hint">No steps recorded.</div>`;
      this.client.reportSizeNow();
      return;
    }

    const html: string[] = [];
    const seen = new Set<string>();

    const renderStep = (key: string, kind: string, summary: string, payload: Record<string, any>, isLive: boolean) => {
      if (kind === "stage_prompt" || kind === "steer") {
        const text = String(payload.prompt || payload.message || summary || "").trim();
        if (text) html.push(`<div class="ag-inline-prompt">${esc(text)}</div>`);
        return;
      }
      if (kind === "reasoning") {
        const text = String(payload.text || payload.summary || "").trim();
        if (!text) return;
        const isOpen = this.openItems.has(key);
        const label = isLive ? "Thinking…" : "Thought";
        html.push(
          `<div class="${isOpen ? "is-open" : ""}"><button type="button" class="ag-disc-row" data-toggle-item="${esc(key)}"><span class="ag-disc-label ${isLive ? "ag-shimmer" : ""}">${label}</span>${ICO.chevronRight(14)}</button><div class="ag-accordion-body"><div class="ag-accordion-inner"><div class="ag-thought-body">${esc(text)}</div></div></div></div>`
        );
        return;
      }
      if (kind === "command") {
        const cmd = unwrapCmd(payload) || summary;
        const shortCmd = cmd.length > 74 ? `${cmd.slice(0, 73)}…` : cmd;
        const out = String(payload.output || "").trim();
        const isOpen = this.openItems.has(key);
        const ico = isLive ? ICO.taskRunning(14) : ICO.terminal(13);
        html.push(
          `<div class="${isOpen ? "is-open" : ""}"><button type="button" class="ag-disc-row" data-toggle-item="${esc(key)}">${ico}<span class="ag-disc-label ${isLive ? "ag-shimmer" : ""}">${esc(isLive ? `Running ${shortCmd}` : `Ran ${shortCmd}`)}</span>${ICO.chevronRight(14)}</button><div class="ag-accordion-body"><div class="ag-accordion-inner"><div class="ag-term-card"><div class="ag-term-head">$ ${esc(cmd)}</div>${out ? `<pre class="ag-term-pre">${esc(out.slice(0, 6000))}</pre>` : ""}</div></div></div></div>`
        );
        return;
      }
      if (kind === "file_change") {
        const changes = Array.isArray(payload.changes) ? payload.changes : [];
        for (const ch of changes) {
          const fp = String(ch?.path || "");
          if (!fp) continue;
          const add = Number(ch.added || 0);
          const del = Number(ch.removed || 0);
          html.push(
            `<div class="ag-file-row">${ICO.fileDiff(13)}<span>${esc(fp)}</span>${add ? `<span class="ag-diff-stat-add">+${add}</span>` : ""}${del ? `<span class="ag-diff-stat-del">-${del}</span>` : ""}</div>`
          );
        }
        return;
      }
      if (kind === "message") {
        const text = String(payload.text || summary || "").trim();
        if (text) html.push(`<div class="ag-reply-box">${renderSimpleMarkdown(text)}</div>`);
        return;
      }
      if (kind === "error" || kind === "interrupt") {
        const text = String(payload.message || summary || kind);
        html.push(`<div class="ag-err-banner">${esc(text)}</div>`);
      }
    };

    for (const ev of filteredEvents) {
      const k = ev.item_id ? `item:${ev.item_id}` : `ev:${ev.event_id}`;
      seen.add(k);
      renderStep(k, ev.kind, ev.summary, ev.payload || {}, false);
    }
    for (const li of filteredLive) {
      const k = `item:${li.item_id}`;
      if (seen.has(k)) continue;
      renderStep(k, li.kind, li.summary, li.payload || {}, true);
    }

    body.innerHTML = html.join("");
    this.client.reportSizeNow();
  }
}

const mount = document.getElementById("app");
if (mount) {
  const card = new CodexInlineCard(mount);
  void card.start();
}
