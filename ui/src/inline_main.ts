/**
 * Ultra-Light Non-Expanding Codex Forge Inline Jumper (~12 KB single-file HTML).
 *
 * - Never expands inside the main conversation (0 accordion, 0 hidden DOM, 0 WOFF2 fonts, 0 zod)
 * - 0 MCP RPCs when completed
 * - Clicking focuses & opens the full interactive Codex Forge side pane (`app.html`) on this exact run_id
 */

import type { RunMeta } from "./types";

const PROTOCOL_VERSION = "2026-01-26";
const APP_VERSION = "0.1.17";

const MS = (d: string, size = 14, cls = "ag-ico") =>
  `<svg class="${cls}" width="${size}" height="${size}" viewBox="0 -960 960 960" fill="currentColor" aria-hidden="true"><path d="${d}"/></svg>`;

const ICO = {
  subagent: (sz = 13) =>
    MS("M180-140V-320.85q0-29.84 21.24-51.03t51.07-21.19H707.69q29.83,0 51.07,21.24T780-320.77V-140H180ZM365.77-448.46q-77.09,0-131.43-54.34T180-634.23t54.34-131.43T365.77-820H594.23q77.09,0 131.43,54.34T780-634.23T725.66-502.8T594.23-448.46H365.77ZM240-200H720V-320.77q0-5.39-3.46-8.85t-8.85-3.46H252.31q-5.39,0-8.85,3.46T240-320.77V-200ZM365.77-508.46H594.23q52.69,0 89.23-36.54T720-634.23t-36.54-89.23T594.23-760H365.77q-52.69,0-89.23,36.54T240-634.23T276.54-545t89.23,36.54Zm24.65-101.1q9.96-9.95 9.96-24.65t-9.95-24.67t-24.65-9.96t-24.67,9.95t-9.96,24.65t9.95,24.67t24.65,9.96t24.67-9.95Zm228.46,0q9.96-9.95 9.96-24.65t-9.95-24.67t-24.65-9.96t-24.67,9.95t-9.96,24.65t9.95,24.67t24.65,9.96t24.67-9.95Z", sz),
  openInNew: (sz = 13) =>
    MS("M212.31-140Q182-140 161-161t-21-51.31V-747.69Q140-778 161-799t51.31-21H464.61v60H212.31q-4.62,0-8.46,3.85T200-747.69v535.38q0,4.62 3.85,8.46t8.46,3.85H747.69q4.62,0 8.46-3.85t3.85-8.46V-464.61h60v252.31Q820-182 799-161t-51.31,21H212.31ZM388.77-346.62l-42.15-42.15L717.85-760H560v-60H820v260H760V-717.85L388.77-346.62Z", sz, "ag-ico ag-open-ico"),
  chevronRight: (sz = 14) =>
    MS("M517.85-480L354.92-642.92q-8.31-8.31-8.5-20.88t8.5-21.27T376-693.77t21.08,8.69L576.85-505.31q5.62,5.62 7.92,11.85T587.08-480t-2.31,13.46t-7.92,11.85L397.08-274.92q-8.31,8.31-20.88,8.5t-21.27-8.5T346.23-296t8.69-21.08L517.85-480Z", sz, "ag-ico ag-chevron ag-open-ico"),
  xCircle: (sz = 13) =>
    MS("M336-293.85l144-144l144,144L666.15-336l-144-144l144-144L624-666.15l-144,144l-144-144L293.85-624l144,144l-144,144L336-293.85ZM480.07-100q-78.84,0-148.2-29.92T211.18-211.13T129.93-331.76T100-479.93t29.92-148.2t81.21-120.68t120.63-81.25T479.93-860t148.2,29.92t120.68,81.21t81.25,120.63T860-480.07t-29.92,148.2T748.87-211.18T628.24-129.93T480.07-100ZM480-160q134,0 227-93t93-227T707-707T480-800T253-707T160-480t93,227t227,93Z", sz, "ag-ico ag-ico-err"),
  checkCircleMono: (sz = 14) =>
    MS("M423.23-309.85L692.15-578.77L650-620.92L423.23-394.15l-114-114L267.08-466L423.23-309.85ZM480.07-100q-78.84,0-148.2-29.92T211.18-211.13T129.93-331.76T100-479.93t29.92-148.2t81.21-120.68t120.63-81.25T479.93-860t148.2,29.92t120.68,81.21t81.25,120.63T860-480.07t-29.92,148.2T748.87-211.18T628.24-129.93T480.07-100ZM480-160q134,0 227-93t93-227T707-707T480-800T253-707T160-480t93,227t227,93Z", sz, "ag-ico ag-ico-mono-check"),
  loadingDots: (size = 15) => {
    const dot = Math.max(3, Math.round(size / 4));
    const gap = Math.max(2, Math.round(size / 8));
    return `<span class="ag-loading-dots" aria-hidden="true" style="width:${size}px;height:${size}px;grid-template-columns:repeat(2,${dot}px);gap:${gap}px">${["0s", "-1.05s", "-0.35s", "-0.7s"]
      .map((d) => `<span class="ag-loading-dot" style="width:${dot}px;height:${dot}px;animation-delay:${d}"></span>`)
      .join("")}</span>`;
  },
  progressRing: (ratio: number, size = 12) => {
    const r = 4.5;
    const circ = 2 * Math.PI * r;
    const clamped = Math.max(0, Math.min(1, Number.isFinite(ratio) ? ratio : 0));
    const arc =
      clamped > 0
        ? `<circle cx="7" cy="7" r="${r}" fill="none" stroke="currentColor" stroke-width="2" ${clamped < 0.999 ? 'stroke-linecap="round"' : ""} stroke-dasharray="${(clamped * circ).toFixed(3)} ${circ.toFixed(3)}" transform="rotate(-90 7 7)"/>`
        : "";
    return `<svg class="ag-ico" width="${size}" height="${size}" viewBox="0 0 14 14" fill="none" aria-hidden="true"><circle cx="7" cy="7" r="${r}" fill="none" stroke="currentColor" stroke-opacity="0.25" stroke-width="2"/>${arc}</svg>`;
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
  if (ms == null || !Number.isFinite(ms) || ms <= 0) return "";
  const sec = Math.max(1, Math.round(ms / 1000));
  if (sec < 60) return `${sec}s`;
  return `${Math.round(sec / 60)}m`;
}

function fmtLiveDur(ms?: number | null): string {
  if (ms == null || !Number.isFinite(ms) || ms < 1000) return "";
  const sec = Math.floor(ms / 1000);
  if (sec < 60) return `${sec}s`;
  return `${Math.floor(sec / 60)}m`;
}

function summaryLine(text?: string | null, limit = 64): string {
  for (const line of String(text || "").split(/\r?\n/)) {
    const c = line.replace(/\s+/g, " ").trim().replace(/^[#*\-•>]+\s*/, "").trim();
    if (!c) continue;
    return c.length > limit ? `${c.slice(0, limit - 1).trimEnd()}…` : c;
  }
  return "";
}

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

class CodexInlineJumper {
  private root: HTMLElement;
  private client = new MiniMcpClient();
  private hostLocale = typeof navigator !== "undefined" ? navigator.language || "zh-CN" : "zh-CN";
  private conversationId = "";
  private runId = "";
  private toolName = "";
  private stageId = "";
  private round = 0;
  private promptSummary = "";
  private payload: any = null;
  private run: RunMeta | null = null;
  private latestSeq = 0;
  private streamSeq = 0;
  private serverOffsetMs = 0;
  private pollTimer: number | null = null;
  private pollInFlight = false;
  private clockTimer: number | null = null;
  private hintText = "";
  private hintTimer: number | null = null;

  constructor(root: HTMLElement) {
    this.root = root;
    // Paint a 32px native-height row immediately on frame 1 (zero blank 0px flash)
    this.root.innerHTML = `<div class="ag-inline-surface" id="ag-inline-surface"><div class="ag-inline-row-wrap"><button type="button" class="ag-inline-head" id="ag-inline-head-btn">${ICO.subagent(13)}<span class="ag-inline-title">Codex Subagent</span>${ICO.openInNew(13)}</button><span class="ag-inline-hint" id="ag-inline-hint"></span></div></div>`;

    this.client.onHostContext = (ctx) => this.applyHostContext(ctx);

    this.client.onToolInput = (args) => {
      if (typeof args.conversation_id === "string" && args.conversation_id.trim()) this.conversationId = args.conversation_id.trim();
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
      if (typeof sc.conversation_id === "string" && sc.conversation_id.trim()) {
        this.conversationId = sc.conversation_id.trim();
      }
      if (sc.run && typeof sc.run === "object") {
        this.run = sc.run as RunMeta;
        if (!this.runId && this.run.run_id) this.runId = this.run.run_id;
        if (!this.conversationId && typeof this.run.conversation_id === "string" && this.run.conversation_id.trim()) {
          this.conversationId = this.run.conversation_id.trim();
        }
      }
      if (typeof sc.server_time_ms === "number") this.serverOffsetMs = sc.server_time_ms - Date.now();
      this.payload = sc;

      this.render();
      if (this.isRoundRunning()) {
        this.startClock();
        this.schedulePoll(160);
      }
    };

    this.client.onToolCancelled = () => {
      if (this.runId && this.isRoundRunning()) void this.pollNow(0);
    };

    this.root.addEventListener("click", (e) => {
      const target = e.target as HTMLElement | null;
      if (!target) return;
      if (target.closest("#ag-inline-head-btn") || target.closest("[data-open-side-pane]")) {
        void this.openInSidePane();
      }
    });
  }

  private isZh(): boolean {
    return /^zh/i.test(this.hostLocale || "");
  }

  private applyHostContext(ctx: any): void {
    if (!ctx || typeof ctx !== "object") return;
    if (ctx.locale) this.hostLocale = String(ctx.locale);
    const hostCid = String(
      ctx.conversationId ||
        ctx.conversation_id ||
        ctx["com.google.antigravity/conversationId"] ||
        ctx.threadId ||
        ctx.chatId ||
        ""
    ).trim();
    if (hostCid) this.conversationId = hostCid;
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

  private showHint(msg: string): void {
    this.hintText = msg;
    const el = document.getElementById("ag-inline-hint");
    if (el) el.textContent = msg;
    if (this.hintTimer !== null) window.clearTimeout(this.hintTimer);
    this.hintTimer = window.setTimeout(() => {
      this.hintText = "";
      const cur = document.getElementById("ag-inline-hint");
      if (cur) cur.textContent = "";
    }, 2400);
  }

  private async openInSidePane(): Promise<void> {
    if (!this.runId) {
      this.showHint(this.isZh() ? "等待 Codex 会话信息" : "Waiting for Codex session");
      return;
    }
    try {
      const result = await this.client.callTool("forge_app_user_action", {
        action: "open_run",
        run_id: this.runId,
        ...(this.conversationId ? { conversation_id: this.conversationId } : {}),
      });
      const target = result?.structuredContent;
      if (!target?.uri) {
        this.showHint(target?.error || (this.isZh() ? "无法定位会话" : "Session unavailable"));
        return;
      }
      const response = await this.client.request("com.google.antigravity/toggle-aux-pane", {
        tabType: "fileView", uri: target.uri,
      });
      if (!response?.isError) return;
    } catch {
    }
    this.showHint(this.isZh() ? "请从右侧 + 打开 Codex Forge" : "Open Codex Forge from the side pane +");
  }

  private isRoundRunning(): boolean {
    if (!this.run) return false;
    const r = this.run;
    if (this.toolName === "forge_create_run") return r.status === "running";
    const pStatus = String(this.payload?.result?.status || "");
    if (this.payload?.result?.receipt || pStatus === "completed" || pStatus === "failed") return false;
    const stageId = this.stageId || r.active_stage_id || "";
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
        const next = fmtLiveDur(Math.max(0, Date.now() + this.serverOffsetMs - this.run.turn_started_at_ms));
        if (el.textContent !== next) el.textContent = next;
      }
    }, 500);
  }

  private schedulePoll(delayMs: number): void {
    if (this.pollTimer !== null) window.clearTimeout(this.pollTimer);
    if (!this.isRoundRunning()) {
      this.pollTimer = null;
      return;
    }
    this.pollTimer = window.setTimeout(() => void this.pollNow(1500), delayMs);
  }

  private async pollNow(waitMs: number): Promise<void> {
    if (this.pollInFlight || !this.runId) return;
    this.pollInFlight = true;
    try {
      const resp = await this.client.callTool("forge_app_state", {
        run_id: this.runId,
        ...(this.conversationId ? { conversation_id: this.conversationId } : {}),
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
        if (typeof data.latest_seq === "number") this.latestSeq = Math.max(this.latestSeq, data.latest_seq);
        if (typeof data.stream_seq === "number") this.streamSeq = data.stream_seq;
      }
    } catch {
      // ignore transient error
    } finally {
      this.pollInFlight = false;
      this.render();
      if (this.isRoundRunning()) this.schedulePoll(160);
    }
  }

  private render(): void {
    const surface = document.getElementById("ag-inline-surface");
    if (!surface) return;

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
              ? ICO.checkCircleMono(16)
              : st.status === "running"
                ? ICO.loadingDots(16)
                : `<span class="ag-step-dot-pending"></span>`;
            return `<div class="ag-step-check-row ${st.status === "running" ? "is-active" : ""}">${ico}<span>${esc(st.title)}</span></div>`;
          })
          .join("");
        surface.innerHTML = `<div class="ag-disc-head-line"><button type="button" class="ag-disc-row is-clickable" data-open-side-pane="1" title="${this.isZh() ? "在右侧面板查看" : "Open in side pane"}">${ICO.subagent(13)}<span>${esc(r.title)}</span>${ICO.openInNew(12)}</button><span class="ag-steps-pill">${ICO.progressRing(r.stages.length ? done / r.stages.length : 0, 12)}<span>${done}/${r.stages.length} steps</span></span></div><div class="ag-steps-card">${rows}</div>`;
        this.client.reportSizeNow();
      }
      return;
    }

    let headBtn = document.getElementById("ag-inline-head-btn");
    if (!headBtn) {
      surface.innerHTML = `<div class="ag-inline-row-wrap"><button type="button" class="ag-inline-head" id="ag-inline-head-btn"></button><span class="ag-inline-hint" id="ag-inline-hint"></span></div>`;
      headBtn = document.getElementById("ag-inline-head-btn");
    }
    if (!headBtn) return;

    const tip = this.isZh() ? "在右侧 Codex Forge 面板中查看" : "Open in Codex Forge side pane";
    headBtn.setAttribute("title", tip);

    if (!this.run) {
      const label = this.promptSummary ? `Starting Codex · ${this.promptSummary}` : "Starting Codex Subagent…";
      if (headBtn.dataset.sig !== `init|${label}`) {
        headBtn.dataset.sig = `init|${label}`;
        headBtn.innerHTML = `${ICO.loadingDots(15)}<span class="ag-inline-title ag-shimmer">${esc(label)}</span>${ICO.openInNew(13)}`;
        this.client.reportSizeNow();
      }
      return;
    }

    const r = this.run;
    const stageId = this.stageId || r.active_stage_id || "";
    const stageObj = r.stages?.find((s) => s.stage_id === stageId) || r.stages?.[0];
    const running = this.isRoundRunning();
    const receiptObj = (this.payload?.result?.receipt || null) as Record<string, any> | null;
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

    const wsMode = String(r.workspace_mode || "inherit");
    const wsBadge =
      wsMode === "share" || wsMode === "branch"
        ? `<span class="ag-inline-ws-tag" title="${esc(r.workspace_branch || r.cwd || wsMode)}">${esc(wsMode)}</span>`
        : "";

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
        ? fmtLiveDur(Math.max(0, Date.now() + this.serverOffsetMs - r.turn_started_at_ms))
        : "";

    const headSig = `${r.run_id}|${stageId}|${this.round}|${running}|${isFailed}|${wsMode}|${titleText}|${metaText}`;
    if (headBtn.dataset.sig !== headSig) {
      headBtn.dataset.sig = headSig;
      const lead = running ? ICO.loadingDots(15) : isFailed ? ICO.xCircle(13) : ICO.subagent(13);
      const tail = running
        ? `<span class="ag-dur" id="ag-inline-elapsed">${elapsed}</span>`
        : metaText
          ? `<span class="ag-inline-meta ${isFailed ? "is-err" : ""}">${esc(metaText)}</span>`
          : "";
      headBtn.innerHTML = `${lead}<span class="ag-inline-title ${running ? "ag-shimmer" : ""}">${esc(titleText)}</span>${wsBadge}${tail}${ICO.openInNew(13)}`;
    }
    if (this.hintText) {
      const el = document.getElementById("ag-inline-hint");
      if (el) el.textContent = this.hintText;
    }
    this.client.reportSizeNow();
  }
}

const mount = document.getElementById("app");
if (mount) {
  const card = new CodexInlineJumper(mount);
  void card.start();
}
