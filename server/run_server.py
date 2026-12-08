"""Antigravity-native SEP-1865 MCP App stdio server for Codex Forge.

Pure Python 3.13 standard library.
Features:
- Concurrent request dispatch via ThreadPoolExecutor so long-running `forge_run_stage`
  and `forge_wait_stage` calls NEVER block real-time UI polling (`forge_app_state`)
  or mid-turn overrides (`forge_app_user_action`).
- Auto-detects both newline-delimited JSON-RPC (standard MCP stdio) and LSP
  `Content-Length` framing.
- Serves `ui://codex-forge/app.html` (`text/html;profile=mcp-app`) directly from disk
  on each `resources/read` call for zero-restart UI iteration.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import sys
import threading
from pathlib import Path
from typing import Any, Optional

# Support running directly as `python server/run_server.py`
if __package__ in (None, ""):
    _parent = str(Path(__file__).resolve().parent.parent)
    if _parent not in sys.path:
        sys.path.insert(0, _parent)

from server import VERSION
from server.run_manager import RunManager
from server.trace_store import TraceStore

APP_URI = "ui://codex-forge/app.html"
APP_MIME = "text/html;profile=mcp-app"

INLINE_UI_META = {
    "ui": {
        "resourceUri": APP_URI,
    }
}

PANEL_UI_META = {
    "ui": {
        "resourceUri": APP_URI,
    },
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "Codex Forge"},
        ]
    },
}

APP_ONLY_META = {
    "ui": {
        "visibility": ["app"],
    }
}


def _summarize_prompt_line(prompt: str, limit: int = 88) -> str:
    """Extract a clean single-line summary from a prompt for inline card headers."""
    for raw_line in (prompt or "").splitlines():
        line = " ".join(raw_line.strip().split())
        if not line:
            continue
        # Strip leading markdown heading / bullet markers for cleaner 1-line display
        cleaned = line.lstrip("#*-•> ").strip() or line
        if len(cleaned) > limit:
            return cleaned[: limit - 1].rstrip() + "…"
        return cleaned
    return ""


def _format_receipt_markdown(res: dict[str, Any]) -> str:
    """Format a compact, high-signal text summary for Gemini without dumping raw logs."""
    status = res.get("status", "")
    if status == "running":
        lines = [
            f"[Codex Forge · RUNNING] run_id={res['run_id']} stage={res['stage_id']} round={res['round']}",
            f"thread_id: {res.get('thread_id') or '-'} | elapsed: {res.get('elapsed_sec', 0)}s | focus: {res.get('active_focus', '')}",
            f"events_so_far: {res.get('events_so_far', 0)} | live_items: {res.get('live_items_count', 0)}",
        ]
        recent = res.get("recent_steps") or []
        if recent:
            lines.append("Recent steps:")
            for st in recent:
                lines.append(f"  - [{st['event_id']}] ({st['kind']}) {st['summary']}")
        lines.append(res.get("next_action", "Call forge_wait_stage to continue waiting."))
        return "\n".join(lines)

    receipt = res.get("receipt")
    if not isinstance(receipt, dict):
        return json.dumps(res, ensure_ascii=False, indent=2)

    dur_ms = receipt.get("duration_ms")
    dur_str = f"{dur_ms / 1000.0:.1f}s" if isinstance(dur_ms, (int, float)) else "-"
    lines = [
        f"[Verification Receipt] run_id={receipt['run_id']} | stage={receipt['stage_id']} | round={receipt['round']} | turn_status={receipt['turn_status']} | duration={dur_str}",
        f"thread_id: {res.get('thread_id') or '-'} | stage_status: {res.get('stage_status', 'awaiting_review')}",
        f"Events recorded: {receipt.get('events_count', 0)} ({json.dumps(receipt.get('counts_by_kind') or {}, ensure_ascii=False)})",
    ]

    files = receipt.get("files_touched") or []
    lines.append(f"Files touched ({len(files)}):")
    for f in files[:30]:
        sz = f"{f['size_bytes']} B" if f.get("size_bytes") is not None else "n/a"
        flag = f" [ANOMALY: {f['anomaly']}]" if f.get("anomaly") else ""
        lines.append(f"  - {f['kind']} {f['path']} (+{f['added']} -{f['removed']}, {sz}){flag}")
    if len(files) > 30:
        lines.append(f"  … and {len(files) - 30} more files")

    if receipt.get("empty_files"):
        lines.append(f"WARNING empty (0 B) files: {', '.join(receipt['empty_files'])}")
    if receipt.get("missing_files"):
        lines.append(f"WARNING missing files: {', '.join(receipt['missing_files'])}")

    failed_cmds = receipt.get("failed_commands") or []
    lines.append(f"Commands executed: {receipt.get('commands_total', 0)} | Non-zero/failed: {len(failed_cmds)}")
    for fc in failed_cmds[:10]:
        lines.append(
            f"  - [{fc['event_id']}] exit={fc['exit_code']} cmd=`{fc['command']}` tail={fc['output_tail'][:160]!r}"
        )

    err_evs = receipt.get("error_events") or []
    if err_evs:
        lines.append(f"Error events ({len(err_evs)}):")
        for ee in err_evs[:8]:
            lines.append(f"  - [{ee['event_id']}] {ee['message']}")

    clues = receipt.get("suspicious_clues") or []
    if clues:
        lines.append(f"Suspicious clues ({len(clues)} — inspect with forge_search_trace/forge_read_trace):")
        for cl in clues[:12]:
            lines.append(f"  - [{cl['event_id']}] ({cl['kind']}/{cl['keyword']}) {cl['snippet']}")

    excerpt = receipt.get("codex_reply_excerpt") or ""
    if excerpt:
        lines.append("Codex reply excerpt:")
        lines.append(excerpt)

    lines.append(receipt.get("search_hint", ""))
    return "\n".join(lines)


class CodexForgeMcpServer:
    """Handles MCP JSON-RPC requests for Codex Forge."""

    def __init__(
        self,
        manager: RunManager,
        ui_html_path: Path,
    ) -> None:
        self.manager = manager
        self.ui_html_path = Path(ui_html_path)
        self._tool_defs = self._build_tool_definitions()

    def _build_tool_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "name": "forge_invoke",
                "title": "Invoke or Message Codex Subagent",
                "description": (
                    "Default Antigravity native subagent tool backed by local Codex (`codex app-server --stdio`). "
                    "Omit `run_id` to launch a fresh persistent Codex subagent for a task; pass an existing `run_id` "
                    "to send a follow-up message on the exact same persistent `thread_id` (like `send_message`). "
                    "Pair with `forge_open_panel` to stream live progress in the side pane. Returns a concise response "
                    "plus a deterministic Verification Receipt, or status='running' if still executing after wait_sec "
                    "(resume with `forge_wait_stage`)."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "prompt": {
                            "type": "string",
                            "description": "Clear task prompt or follow-up message for the Codex subagent.",
                        },
                        "run_id": {
                            "type": "string",
                            "description": "Optional existing run_id to continue on the same persistent thread_id. Omit to spawn a new Codex subagent.",
                        },
                        "title": {
                            "type": "string",
                            "description": "Optional short role/title for a new Codex subagent (e.g., 'Frontend Builder', 'Bug Debugger').",
                        },
                        "cwd": {
                            "type": "string",
                            "description": "Absolute workspace directory for a new Codex subagent (defaults to current working directory).",
                        },
                        "model": {"type": "string", "description": "Optional registered Codex model override."},
                        "reasoning_effort": {
                            "type": "string",
                            "description": "Optional Codex reasoning effort (e.g. none, low, medium, high, xhigh, max, ultra).",
                        },
                        "sandbox": {
                            "type": "string",
                            "enum": ["workspace-write", "danger-full-access", "read-only"],
                            "description": "Optional Codex sandbox mode override (defaults to ~/.codex/config.toml or panel setting).",
                        },
                        "approval_policy": {
                            "type": "string",
                            "enum": ["never", "on-request"],
                            "description": "Optional Codex approval policy override.",
                        },
                        "wait_sec": {
                            "type": "number",
                            "description": "Safe wait window in seconds before returning a running snapshot (default 120).",
                            "default": 120,
                        },
                    },
                    "required": ["prompt"],
                },
                "_meta": INLINE_UI_META,
            },
            {
                "name": "forge_create_run",
                "title": "Create Codex Subagent / Review Preset Run",
                "description": (
                    "Create a new Codex subagent session (`mode='subagent'`, default) or an opt-in multi-stage "
                    "10-point deduction review run (`mode='review_preset'` with milestones and target_score). "
                    "For standard subagent delegation, prefer `forge_invoke` directly."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Short task or subagent title."},
                        "cwd": {"type": "string", "description": "Absolute workspace directory for Codex execution."},
                        "goal": {"type": "string", "description": "Optional task specification or acceptance goal.", "default": ""},
                        "mode": {
                            "type": "string",
                            "enum": ["subagent", "review_preset"],
                            "description": "Execution mode: 'subagent' (default native subagent) or 'review_preset' (opt-in multi-stage 10-point review preset).",
                            "default": "subagent",
                        },
                        "stages": {
                            "type": "array",
                            "description": "Optional ordered milestone stages (used when mode='review_preset'; omitted for default subagent mode).",
                            "items": {
                                "anyOf": [
                                    {"type": "string"},
                                    {
                                        "type": "object",
                                        "properties": {
                                            "stage_id": {"type": "string"},
                                            "title": {"type": "string"},
                                            "acceptance_criteria": {"type": "string"},
                                        },
                                        "required": ["title"],
                                    },
                                ]
                            },
                        },
                        "target_score": {
                            "type": "number",
                            "description": "Minimum 10-point deduction score in review_preset mode (default 9.5).",
                            "default": 9.5,
                        },
                        "sandbox": {
                            "type": "string",
                            "enum": ["workspace-write", "danger-full-access", "read-only"],
                            "description": "Optional Codex sandbox mode override.",
                        },
                        "approval_policy": {
                            "type": "string",
                            "enum": ["never", "on-request"],
                            "description": "Optional Codex approval policy override.",
                        },
                        "model": {"type": "string", "description": "Optional Codex model override."},
                        "reasoning_effort": {
                            "type": "string",
                            "description": "Optional Codex reasoning effort (e.g. none, low, medium, high, xhigh, max, ultra).",
                        },
                        "git_snapshot": {
                            "type": "boolean",
                            "description": "If true (review_preset), record non-invasive hidden Git ref refs/codex-forge/best/<run_id>/<stage_id> on new high scores.",
                            "default": False,
                        },
                    },
                    "required": ["title", "cwd"],
                },
                "_meta": INLINE_UI_META,
            },
            {
                "name": "forge_open_panel",
                "title": "Codex Forge",
                "description": (
                    "Open or refresh the native Antigravity Codex Forge live subagent panel in the side pane (aux_pane). "
                    "Calling with empty {} opens the latest run or run list."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {
                            "type": "string",
                            "description": "Optional run_id to focus; omit to display the latest active run.",
                        }
                    },
                },
                "_meta": PANEL_UI_META,
            },
            {
                "name": "forge_run_stage",
                "title": "Run Codex Stage",
                "description": (
                    "Dispatch a stage prompt (or revision feedback) onto the run's persistent Codex thread_id. "
                    "Never resets the thread. Returns a compact deterministic Verification Receipt when done, "
                    "or status='running' + progress snapshot if still executing after wait_sec (resume with forge_wait_stage)."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string"},
                        "stage_id": {"type": "string", "description": "Optional target stage ID (defaults to active stage, e.g. stage-1)."},
                        "prompt": {"type": "string", "description": "Prompt or follow-up instruction for Codex."},
                        "model": {"type": "string", "description": "Optional model override for this turn."},
                        "reasoning_effort": {
                            "type": "string",
                            "description": "Optional reasoning effort override (e.g. none, low, medium, high, xhigh, max, ultra).",
                        },
                        "sandbox": {
                            "type": "string",
                            "enum": ["workspace-write", "danger-full-access", "read-only"],
                            "description": "Optional sandbox override for this turn.",
                        },
                        "wait_sec": {
                            "type": "number",
                            "description": "Safe wait window in seconds before returning running snapshot (default 120).",
                            "default": 120,
                        },
                    },
                    "required": ["run_id", "prompt"],
                },
                "_meta": INLINE_UI_META,
            },
            {
                "name": "forge_wait_stage",
                "title": "Wait for Running Codex Stage",
                "description": (
                    "Continue waiting for a long-running Codex stage without MCP timeout. "
                    "Silently resumes waiting without spawning duplicate chat cards, and returns "
                    "the deterministic Verification Receipt once completed or another live snapshot."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string"},
                        "wait_sec": {
                            "type": "number",
                            "description": "Safe wait window in seconds (default 120).",
                            "default": 120,
                        },
                    },
                    "required": ["run_id"],
                },
            },
            {
                "name": "forge_search_trace",
                "title": "Search Codex Trace",
                "description": (
                    "Search persisted Codex trajectory events (commands, outputs, messages, diffs, reasoning, errors) "
                    "on demand by regex/keyword or error filter without dumping full logs into context."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string"},
                        "stage_id": {"type": "string", "description": "Optional stage_id filter."},
                        "query": {"type": "string", "description": "Keyword or regex query.", "default": ""},
                        "kinds": {
                            "type": "array",
                            "items": {
                                "type": "string",
                                "enum": ["message", "command", "diff", "file_change", "reasoning", "error", "mcp_tool", "review"],
                            },
                            "description": "Optional event kind filters.",
                        },
                        "only_errors": {"type": "boolean", "default": False},
                        "limit": {"type": "integer", "default": 20},
                    },
                    "required": ["run_id"],
                },
            },
            {
                "name": "forge_read_trace",
                "title": "Read Trace Item or File Diff",
                "description": (
                    "Read paginated full stdout/stderr/reasoning/message for a specific event_id, "
                    "or read the stored unified diff for a specific file_path."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string"},
                        "event_id": {"type": "string", "description": "Event ID from receipt or forge_search_trace (e.g. ev-000012)."},
                        "file_path": {"type": "string", "description": "File path to read its unified diff."},
                        "stage_id": {"type": "string", "description": "Optional stage_id when reading a file diff."},
                        "round": {"type": "integer", "description": "Optional round number when reading a file diff."},
                        "offset": {"type": "integer", "default": 0},
                        "limit": {"type": "integer", "default": 4000},
                    },
                    "required": ["run_id"],
                },
            },
            {
                "name": "forge_record_review",
                "title": "Record 10-Point Deduction Review (Preset)",
                "description": (
                    "[Optional Review Preset only] Record Gemini's 10-point deduction review score, itemized deductions, "
                    "and pass/revise verdict for a review_preset stage. Not needed in default native subagent mode."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string"},
                        "stage_id": {"type": "string"},
                        "score": {"type": "number", "minimum": 0, "maximum": 10},
                        "deductions": {
                            "type": "array",
                            "description": "Itemized deductions explaining every point deducted from 10.0.",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "points": {"type": "number", "description": "Positive number of points deducted, e.g. 0.3"},
                                    "location": {"type": "string", "description": "File path, line range, or artifact location"},
                                    "reason": {"type": "string", "description": "Concrete defect and required fix"},
                                },
                                "required": ["points", "reason"],
                            },
                        },
                        "verdict": {"type": "string", "enum": ["pass", "revise"]},
                        "note": {"type": "string", "default": ""},
                    },
                    "required": ["run_id", "stage_id", "score", "deductions", "verdict"],
                },
            },
            {
                "name": "forge_steer",
                "title": "Steer or Interrupt Active Codex Turn",
                "description": "Send a live turn/steer course-correction message or turn/interrupt hard stop to a running Codex turn.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string"},
                        "action": {"type": "string", "enum": ["steer", "interrupt"], "default": "steer"},
                        "message": {"type": "string", "default": ""},
                    },
                    "required": ["run_id"],
                },
            },
            # --- App-Only Tools (hidden from Gemini, 0 model context tokens) ---
            {
                "name": "forge_app_state",
                "title": "Fetch Incremental Panel State",
                "description": "App-only push-grade long-poll incremental state fetch for live subagent trajectory streaming.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string", "default": ""},
                        "since_seq": {"type": "integer", "default": 0},
                        "since_stream_seq": {"type": "integer", "default": 0},
                        "wait_ms": {"type": "integer", "default": 0},
                        "include_runs": {"type": "boolean", "default": False},
                    },
                },
                "_meta": APP_ONLY_META,
            },
            {
                "name": "forge_app_read_diff",
                "title": "Read File Diff for UI",
                "description": "App-only tool to fetch unified diff when a user clicks an edited file in the subagent panel.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string"},
                        "stage_id": {"type": "string", "default": ""},
                        "round": {"type": "integer", "default": 0},
                        "file_path": {"type": "string"},
                    },
                    "required": ["run_id", "file_path"],
                },
                "_meta": APP_ONLY_META,
            },
            {
                "name": "forge_app_read_event",
                "title": "Read Full Event Output for UI",
                "description": "App-only tool to expand truncated command output or full reasoning trace on demand.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string"},
                        "event_id": {"type": "string"},
                        "offset": {"type": "integer", "default": 0},
                        "limit": {"type": "integer", "default": 32000},
                    },
                    "required": ["run_id", "event_id"],
                },
                "_meta": APP_ONLY_META,
            },
            {
                "name": "forge_app_user_action",
                "title": "Execute User Override or Chat Action",
                "description": "App-only tool triggered from UI for turn/steer, turn/interrupt, approve_now, direct Codex chat/new_chat, live model/sandbox configuration, or model registry refresh.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string", "default": ""},
                        "action": {
                            "type": "string",
                            "enum": [
                                "steer",
                                "interrupt",
                                "approve_now",
                                "chat",
                                "new_chat",
                                "set_config",
                                "refresh_models",
                                "refresh_usage",
                                "approve_request",
                                "deny_request",
                            ],
                        },
                        "approval_id": {"type": "string"},
                        "message": {"type": "string", "default": ""},
                        "cwd": {"type": "string", "default": ""},
                        "model": {"type": "string"},
                        "reasoning_effort": {"type": "string"},
                        "sandbox": {"type": "string"},
                        "approval_policy": {"type": "string"},
                    },
                    "required": ["action"],
                },
                "_meta": APP_ONLY_META,
            },
        ]

    # ------------------------------------------------------------------
    # JSON-RPC Method Dispatch
    # ------------------------------------------------------------------

    def handle_message(self, msg: dict[str, Any]) -> Optional[dict[str, Any]]:
        if not isinstance(msg, dict):
            return None
        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}
        if not isinstance(params, dict):
            params = {}

        # Notifications (no id) require no response
        if req_id is None:
            return None

        try:
            if method == "initialize":
                proto = str(params.get("protocolVersion") or "2025-03-26")
                return self._ok(
                    req_id,
                    {
                        "protocolVersion": proto,
                        "capabilities": {
                            "tools": {"listChanged": False},
                            "resources": {"subscribe": False, "listChanged": False},
                        },
                        "serverInfo": {
                            "name": "codex-forge",
                            "version": VERSION,
                        },
                    },
                )

            if method == "ping":
                return self._ok(req_id, {})

            if method == "tools/list":
                return self._ok(req_id, {"tools": self._tool_defs})

            if method == "resources/list":
                return self._ok(
                    req_id,
                    {
                        "resources": [
                            {
                                "uri": APP_URI,
                                "name": "Codex Forge",
                                "description": "1:1 Antigravity Subagent live monitor and control panel for Codex Forge.",
                                "mimeType": APP_MIME,
                                "_meta": {"ui": {"prefersBorder": False}},
                            }
                        ]
                    },
                )

            if method == "resources/templates/list":
                return self._ok(req_id, {"resourceTemplates": []})

            if method == "resources/read":
                uri = str(params.get("uri") or "")
                if uri != APP_URI:
                    return self._err(req_id, -32602, f"Unknown resource URI: {uri}")
                html = self._load_ui_html()
                return self._ok(
                    req_id,
                    {
                        "contents": [
                            {
                                "uri": APP_URI,
                                "mimeType": APP_MIME,
                                "text": html,
                                "_meta": {"ui": {"prefersBorder": False}},
                            }
                        ]
                    },
                )

            if method == "tools/call":
                name = str(params.get("name") or "")
                args = params.get("arguments") or {}
                if not isinstance(args, dict):
                    args = {}
                result = self._call_tool(name, args)
                return self._ok(req_id, result)

            return self._err(req_id, -32601, f"Method not found: {method}")
        except Exception as exc:
            return self._ok(
                req_id,
                {
                    "isError": True,
                    "content": [{"type": "text", "text": f"Codex Forge error: {exc}"}],
                    "structuredContent": {"isError": True, "error": str(exc)},
                },
            )

    def _load_ui_html(self) -> str:
        override = os.environ.get("CODEX_FORGE_UI_HTML")
        path = Path(override) if override else self.ui_html_path
        if path.is_file():
            return path.read_text(encoding="utf-8")
        return (
            "<!doctype html><html><body style='font-family:system-ui;padding:16px'>"
            "<h3>Codex Forge UI bundle not built yet</h3>"
            f"<p>Expected: <code>{path}</code></p>"
            "</body></html>"
        )

    def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "forge_invoke":
            res = self.manager.invoke_subagent(
                prompt=str(args["prompt"]),
                run_id=str(args.get("run_id") or ""),
                title=str(args.get("title") or ""),
                cwd=str(args.get("cwd") or ""),
                model=args.get("model"),
                reasoning_effort=args.get("reasoning_effort"),
                sandbox=args.get("sandbox"),
                approval_policy=args.get("approval_policy"),
                wait_sec=float(args.get("wait_sec", 120.0)),
            )
            rid = str(res.get("run_id") or args.get("run_id") or "")
            meta = self.manager.get_run(rid) if rid else None
            return {
                "content": [{"type": "text", "text": _format_receipt_markdown(res)}],
                "structuredContent": {
                    "view_mode": "inline",
                    "tool": "forge_invoke",
                    "run_id": rid,
                    "stage_id": str(res.get("stage_id") or "stage-1"),
                    "round": int(res.get("round") or 0),
                    "prompt_summary": _summarize_prompt_line(str(args.get("prompt") or "")),
                    "run": meta,
                    "result": res,
                },
            }

        if name == "forge_create_run":
            meta = self.manager.create_run(
                title=str(args.get("title") or "Codex Subagent"),
                cwd=str(args.get("cwd") or os.getcwd()),
                goal=str(args.get("goal") or ""),
                stages=list(args.get("stages") or []),
                mode=args.get("mode"),
                target_score=float(args.get("target_score", 9.5)),
                sandbox=args.get("sandbox"),
                approval_policy=args.get("approval_policy"),
                model=args.get("model"),
                reasoning_effort=args.get("reasoning_effort"),
                git_snapshot=bool(args.get("git_snapshot", False)),
            )
            mode_label = meta.get("mode", "subagent")
            if mode_label == "review_preset":
                stages_summary = ", ".join(f"{s['stage_id']}:{s['title']}" for s in meta["stages"])
                text = (
                    f"Created Codex Forge review preset run `{meta['run_id']}` ({meta['title']}).\n"
                    f"cwd: {meta['cwd']} | sandbox: {meta['sandbox']} | target_score: {meta['target_score']}/10\n"
                    f"Stages: {stages_summary}\n"
                    f"Tip: Call `forge_open_panel(run_id=\"{meta['run_id']}\")` to open the live side pane, "
                    f"then dispatch Stage 1 with `forge_run_stage`."
                )
            else:
                text = (
                    f"Created Codex subagent session `{meta['run_id']}` ({meta['title']}).\n"
                    f"cwd: {meta['cwd']} | sandbox: {meta['sandbox']} | model: {meta.get('model') or 'default'}\n"
                    f"Tip: Call `forge_open_panel(run_id=\"{meta['run_id']}\")` and send tasks via `forge_invoke` or `forge_run_stage`."
                )
            return {
                "content": [{"type": "text", "text": text}],
                "structuredContent": {
                    "view_mode": "inline",
                    "tool": "forge_create_run",
                    "run_id": meta["run_id"],
                    "run": meta,
                },
            }

        if name == "forge_open_panel":
            req_run_id = str(args.get("run_id") or "").strip()
            state = self.manager.get_app_state(run_id=req_run_id, since_seq=0, include_runs=True)
            run_meta = state.get("run")
            if run_meta:
                text = (
                    f"Opened Codex Forge panel for `{run_meta['run_id']}` "
                    f"({run_meta['title']} · status={run_meta['status']})."
                )
            else:
                text = "Opened Codex Forge panel (no runs yet)."
            return {
                "content": [{"type": "text", "text": text}],
                "structuredContent": {
                    "view_mode": "panel",
                    "tool": "forge_open_panel",
                    "run_id": run_meta["run_id"] if run_meta else "",
                    **state,
                },
            }

        if name == "forge_run_stage":
            res = self.manager.run_stage(
                run_id=str(args["run_id"]),
                stage_id=str(args.get("stage_id") or ""),
                prompt=str(args["prompt"]),
                model=args.get("model"),
                reasoning_effort=args.get("reasoning_effort"),
                sandbox=args.get("sandbox"),
                wait_sec=float(args.get("wait_sec", 120.0)),
            )
            meta = self.manager.get_run(str(args["run_id"]))
            return {
                "content": [{"type": "text", "text": _format_receipt_markdown(res)}],
                "structuredContent": {
                    "view_mode": "inline",
                    "tool": "forge_run_stage",
                    "run_id": str(args["run_id"]),
                    "stage_id": str(res.get("stage_id") or args.get("stage_id") or "stage-1"),
                    "round": int(res.get("round") or 0),
                    "prompt_summary": _summarize_prompt_line(str(args.get("prompt") or "")),
                    "run": meta,
                    "result": res,
                },
            }

        if name == "forge_wait_stage":
            res = self.manager.wait_stage(
                run_id=str(args["run_id"]),
                wait_sec=float(args.get("wait_sec", 120.0)),
            )
            meta = self.manager.get_run(str(args["run_id"]))
            return {
                "content": [{"type": "text", "text": _format_receipt_markdown(res)}],
                "structuredContent": {
                    "tool": "forge_wait_stage",
                    "run_id": str(args["run_id"]),
                    "stage_id": str(res.get("stage_id") or ""),
                    "round": int(res.get("round") or 0),
                    "run": meta,
                    "result": res,
                },
            }

        if name == "forge_search_trace":
            res = self.manager.store.search_trace(
                run_id=str(args["run_id"]),
                stage_id=args.get("stage_id"),
                query=str(args.get("query") or ""),
                kinds=args.get("kinds"),
                only_errors=bool(args.get("only_errors", False)),
                limit=int(args.get("limit", 20)),
            )
            return {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                "structuredContent": res,
            }

        if name == "forge_read_trace":
            res = self.manager.store.read_trace(
                run_id=str(args["run_id"]),
                event_id=args.get("event_id"),
                file_path=args.get("file_path"),
                stage_id=args.get("stage_id"),
                round_num=args.get("round"),
                offset=int(args.get("offset", 0)),
                limit=int(args.get("limit", 4000)),
            )
            return {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                "structuredContent": res,
            }

        if name == "forge_record_review":
            res = self.manager.record_review(
                run_id=str(args["run_id"]),
                stage_id=str(args["stage_id"]),
                score=float(args["score"]),
                deductions=list(args.get("deductions") or []),
                verdict=str(args.get("verdict") or ""),
                note=str(args.get("note") or ""),
            )
            meta = self.manager.get_run(str(args["run_id"]))
            text = (
                f"Recorded review for {res['stage_id']} R{res['round']}: "
                f"{res['score']:.1f}/{res['target_score']:.1f} ({res['verdict'].upper()}). "
                f"Deductions: {res['deductions_count']}. "
                + (
                    f"Best Git ref: {res['best_git_ref']}. "
                    if res.get("best_git_ref")
                    else ""
                )
                + (
                    "All stages completed!"
                    if res.get("all_stages_done")
                    else (
                        f"Next stage: {res['next_stage_id']}."
                        if res.get("next_stage_id")
                        else "Continue refining this stage on the same thread_id."
                    )
                )
            )
            return {
                "content": [{"type": "text", "text": text}],
                "structuredContent": {
                    "view_mode": "inline",
                    "tool": "forge_record_review",
                    "run_id": str(args["run_id"]),
                    "run": meta,
                    "review": res,
                },
            }

        if name == "forge_steer":
            res = self.manager.steer(
                run_id=str(args["run_id"]),
                action=str(args.get("action") or "steer"),
                message=str(args.get("message") or ""),
                source="gemini",
            )
            return {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                "structuredContent": res,
            }

        # --- App-only tools ---
        if name == "forge_app_state":
            state = self.manager.get_app_state(
                run_id=str(args.get("run_id") or ""),
                since_seq=int(args.get("since_seq") or 0),
                include_runs=bool(args.get("include_runs", False)),
                since_stream_seq=int(args.get("since_stream_seq") or 0),
                wait_ms=int(args.get("wait_ms") or 0),
            )
            return {
                "content": [{"type": "text", "text": "ok"}],
                "structuredContent": state,
            }

        if name == "forge_app_read_diff":
            rnd = int(args.get("round") or 0)
            res = self.manager.store.read_diff(
                run_id=str(args["run_id"]),
                file_path=str(args["file_path"]),
                stage_id=(str(args["stage_id"]) if args.get("stage_id") else None),
                round_num=(rnd if rnd > 0 else None),
                offset=0,
                limit=64000,
            )
            return {
                "content": [{"type": "text", "text": "ok"}],
                "structuredContent": res,
            }

        if name == "forge_app_read_event":
            res = self.manager.store.read_trace(
                run_id=str(args["run_id"]),
                event_id=str(args["event_id"]),
                offset=int(args.get("offset") or 0),
                limit=int(args.get("limit") or 32000),
            )
            return {
                "content": [{"type": "text", "text": "ok"}],
                "structuredContent": res,
            }

        if name == "forge_app_user_action":
            act = str(args.get("action") or "").strip().lower()
            if act in ("chat", "new_chat"):
                res = self.manager.chat_followup(
                    run_id=str(args.get("run_id") or ""),
                    message=str(args.get("message") or ""),
                    cwd=str(args.get("cwd") or ""),
                    force_new=(act == "new_chat"),
                    model=args.get("model"),
                    reasoning_effort=args.get("reasoning_effort"),
                    sandbox=args.get("sandbox"),
                    approval_policy=args.get("approval_policy"),
                )
            elif act == "set_config":
                res = self.manager.update_run_config(
                    run_id=str(args.get("run_id") or ""),
                    model=args.get("model"),
                    reasoning_effort=args.get("reasoning_effort"),
                    sandbox=args.get("sandbox"),
                    approval_policy=args.get("approval_policy"),
                )
            elif act in ("approve_request", "deny_request"):
                res = self.manager.resolve_approval(
                    approval_id=str(args.get("approval_id") or ""),
                    decision="allow" if act == "approve_request" else "deny",
                )
            elif act == "refresh_models":
                bundle = self.manager.get_registered_models(force_refresh=True)
                usage = self.manager.get_codex_usage(force_refresh=True)
                res = {
                    "ok": True,
                    "action": "refresh_models",
                    "codex_models": bundle["models"],
                    "codex_defaults": bundle["defaults"],
                    "codex_usage": usage,
                }
            elif act == "refresh_usage":
                usage = self.manager.get_codex_usage(force_refresh=True)
                res = {
                    "ok": True,
                    "action": "refresh_usage",
                    "codex_usage": usage,
                }
            else:
                res = self.manager.steer(
                    run_id=str(args.get("run_id") or ""),
                    action=act,
                    message=str(args.get("message") or ""),
                    source="user",
                )
            return {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                "structuredContent": res,
            }

        raise ValueError(f"Unknown tool: {name}")

    @staticmethod
    def _ok(req_id: Any, result: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _err(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


# ------------------------------------------------------------------
# Concurrent Stdio Transport (NDJSON + LSP Content-Length auto-detect)
# ------------------------------------------------------------------


class StdioMcpTransport:
    def __init__(self, server: CodexForgeMcpServer) -> None:
        self.server = server
        self._write_lock = threading.Lock()
        self._framing_mode = "line"
        self._pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=24, thread_name_prefix="forge-mcp"
        )

    def _write_payload(self, payload: Any, mode: str) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        with self._write_lock:
            out = sys.stdout.buffer
            if mode == "lsp":
                header = f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii")
                out.write(header + raw)
            else:
                out.write(raw + b"\n")
            out.flush()

    def _dispatch_async(self, parsed: Any, mode: str) -> None:
        def _worker() -> None:
            try:
                if isinstance(parsed, list):
                    out = [r for item in parsed if (r := self.server.handle_message(item)) is not None]
                    if out:
                        self._write_payload(out, mode)
                else:
                    resp = self.server.handle_message(parsed)
                    if resp is not None:
                        self._write_payload(resp, mode)
            except Exception as exc:
                sys.stderr.write(f"[codex-forge] worker error: {exc}\n")
                sys.stderr.flush()

        self._pool.submit(_worker)

    def serve_forever(self) -> None:
        # Force binary mode on Windows so \n isn't mangled into \r\n
        if sys.platform == "win32":
            try:
                import msvcrt

                msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
                msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)
            except Exception:
                pass

        stdin_buf = sys.stdin.buffer
        try:
            while True:
                line = stdin_buf.readline()
                if not line:
                    break
                stripped = line.strip()
                if not stripped:
                    continue

                # Auto-detect Content-Length framing
                if stripped.lower().startswith(b"content-length:"):
                    self._framing_mode = "lsp"
                    try:
                        content_len = int(stripped.split(b":", 1)[1].strip())
                    except ValueError:
                        continue
                    # Read until empty header terminator line
                    while True:
                        hdr = stdin_buf.readline()
                        if not hdr or hdr in (b"\r\n", b"\n"):
                            break
                    body = stdin_buf.read(content_len)
                    if not body:
                        break
                    try:
                        parsed = json.loads(body.decode("utf-8"))
                    except json.JSONDecodeError:
                        continue
                    self._dispatch_async(parsed, "lsp")
                    continue

                # Standard MCP newline-delimited JSON-RPC
                try:
                    parsed = json.loads(stripped.decode("utf-8"))
                except json.JSONDecodeError:
                    continue
                self._dispatch_async(parsed, self._framing_mode)
        finally:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self.server.manager.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Codex Forge MCP App Server")
    parser.add_argument(
        "--data-dir",
        default=str(Path(__file__).resolve().parent.parent / "data"),
        help="Persistent data directory for runs, traces, and diffs.",
    )
    parser.add_argument(
        "--ui-html",
        default=str(Path(__file__).resolve().parent.parent / "ui" / "dist" / "app.html"),
        help="Path to the compiled single-file MCP App HTML bundle.",
    )
    parser.add_argument(
        "--codex-bin",
        default=None,
        help="Optional explicit path to native codex.exe binary.",
    )
    args = parser.parse_args()

    store = TraceStore(args.data_dir)
    manager = RunManager(store=store, codex_bin=args.codex_bin)
    mcp_server = CodexForgeMcpServer(manager=manager, ui_html_path=Path(args.ui_html))
    transport = StdioMcpTransport(mcp_server)
    transport.serve_forever()


if __name__ == "__main__":
    main()
