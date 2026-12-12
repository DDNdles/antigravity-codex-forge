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
import re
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
from server.run_manager import RunManager, _file_uri_to_path
from server.trace_store import TraceStore
from server.wait_run import format_receipt_markdown

APP_URI = "ui://codex-forge/app.html"
INLINE_URI = "ui://codex-forge/inline.html"
APP_MIME = "text/html;profile=mcp-app"

INLINE_UI_META = {
    "ui": {
        "resourceUri": INLINE_URI,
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
    if status in ("running", "steered"):
        badge = "STEERED LIVE" if status == "steered" else "LAUNCHED"
        lines = [
            f"[Codex Subagent · {badge}] run_id={res['run_id']} stage={res['stage_id']} round={res['round']}",
            f"thread_id: {res.get('thread_id') or '-'} | elapsed: {res.get('elapsed_sec', 0)}s | focus: {res.get('active_focus', '')}",
        ]
        ws_mode = str(res.get("workspace_mode") or "inherit")
        if ws_mode != "inherit":
            branch_part = f" | branch: {res['workspace_branch']}" if res.get("workspace_branch") else ""
            lines.append(f"workspace: {ws_mode} ({res.get('workspace_cwd', '')}){branch_part}")
        if res.get("transcript_path"):
            lines.append(f"transcript: {res['transcript_path']} (read any step range via read_file StartLine/EndLine)")
        if res.get("wait_command"):
            lines.append(f"wait_command: {res['wait_command']}")
        recent = res.get("recent_steps") or []
        if recent:
            lines.append("Recent steps:")
            for st in recent:
                lines.append(f"  - [{st['event_id']}] ({st['kind']}) {st['summary']}")
        lines.append(
            res.get(
                "next_action",
                "Run wait_command via run_command (WaitMsBeforeAsync=10000) and end your turn to be woken up automatically when Codex finishes.",
            )
        )
        return "\n".join(lines)

    receipt = res.get("receipt")
    if not isinstance(receipt, dict):
        return json.dumps(res, ensure_ascii=False, indent=2)

    return format_receipt_markdown(
        receipt,
        thread_id=res.get("thread_id"),
        stage_status=str(res.get("stage_status", "completed")),
    )


class CodexForgeMcpServer:
    """Handles MCP JSON-RPC requests for Codex Forge."""

    def __init__(
        self,
        manager: RunManager,
        ui_html_path: Path,
    ) -> None:
        self.manager = manager
        self.ui_html_path = Path(ui_html_path)
        self.inline_html_path = self.ui_html_path.parent / "inline.html"
        self._ui_html_cache_lock = threading.Lock()
        self._ui_html_cache: dict[str, tuple[tuple[str, int, int], str]] = {}
        self._notification_sender: Optional[Any] = None
        self._tool_defs = self._build_tool_definitions()
        if hasattr(self.manager, "set_settings_changed_handler"):
            self.manager.set_settings_changed_handler(self._on_settings_changed)
        # Pre-warm HTML bundles into RAM in background so first resources/read is 0ms
        threading.Thread(
            target=self._prewarm_html_cache,
            name="codex-forge-html-cache",
            daemon=True,
        ).start()

    def _prewarm_html_cache(self) -> None:
        try:
            self._load_inline_html()
            self._load_ui_html()
        except Exception:
            pass

    def set_notification_sender(self, sender: Optional[Any]) -> None:
        self._notification_sender = sender

    def _on_settings_changed(self, _settings: dict[str, Any]) -> None:
        self._tool_defs = self._build_tool_definitions()
        sender = self._notification_sender
        if callable(sender):
            try:
                sender("notifications/tools/list_changed", None)
            except Exception:
                pass

    def _trigger_mode(self) -> str:
        try:
            return str(self.manager.get_plugin_settings().get("subagent_trigger_mode") or "auto")
        except Exception:
            return "auto"

    def _manual_mode_block_response(self, tool_name: str) -> Optional[dict[str, Any]]:
        if self._trigger_mode() != "manual":
            return None
        msg = (
            f"Blocked `{tool_name}`: Codex subagent trigger mode is set to MANUAL ONLY "
            "(必须用户命令触发). Do NOT invoke Codex proactively on your own. "
            "Only call this tool when the user explicitly asks to use Codex, and pass `user_requested: true`."
        )
        return {
            "isError": True,
            "content": [{"type": "text", "text": msg}],
            "structuredContent": {
                "isError": True,
                "blocked_by_setting": "subagent_trigger_mode",
                "subagent_trigger_mode": "manual",
                "error": msg,
            },
        }

    def _build_tool_definitions(self) -> list[dict[str, Any]]:
        manual = self._trigger_mode() == "manual"
        trigger_prefix = (
            "[Trigger Mode: MANUAL ONLY — DO NOT invoke proactively. ONLY call when the user explicitly "
            "asks to use Codex / codex-forge, and pass `user_requested: true`.] "
            if manual
            else "[Trigger Mode: AUTO — model may proactively delegate suitable coding/debugging/verification tasks to Codex.] "
        )
        user_req_prop = {
            "type": "boolean",
            "description": (
                "Required in MANUAL trigger mode (`必须用户命令触发`): set true ONLY when the user explicitly "
                "commanded or asked to invoke Codex in this conversation."
            ),
        }
        return [
            {
                "name": "forge_invoke",
                "title": "Invoke or Message Codex Subagent",
                "description": (
                    trigger_prefix
                    + "Unified Antigravity native subagent tool backed by local Codex (`codex app-server --stdio`). "
                    "Omit `run_id` to launch a fresh persistent Codex subagent; pass an existing `run_id` "
                    "(and optional `stage_id`) to send a follow-up or stage turn on the exact same `thread_id`. "
                    "Supports optional `parent_steps` (e.g. '0-85' or 'recent') to hand off parent Antigravity steps "
                    "so Codex skips duplicate file exploration. Dispatches immediately (<20ms) and returns "
                    "`run_id`, `transcript_path` (1-line-per-step JSONL readable via `read_file` StartLine/EndLine), "
                    "and `wait_command`: execute `wait_command` via `run_command` (WaitMsBeforeAsync=10000, "
                    "NotificationTimeoutSeconds=300) and end your turn to wake up automatically with the Verification Receipt."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "prompt": {
                            "type": "string",
                            "description": "Clear, concrete task prompt or follow-up message for the Codex subagent.",
                        },
                        "user_requested": user_req_prop,
                        "run_id": {
                            "type": "string",
                            "description": "Optional existing run_id to continue on the same persistent thread_id. Omit to spawn a new Codex subagent.",
                        },
                        "stage_id": {
                            "type": "string",
                            "description": "Optional stage_id when continuing a multi-stage workflow run (defaults to active stage).",
                        },
                        "title": {
                            "type": "string",
                            "description": "Optional short role/title for a new Codex subagent (e.g., 'Frontend Builder', 'Bug Debugger').",
                        },
                        "cwd": {
                            "type": "string",
                            "description": "Absolute workspace directory for a new Codex subagent (defaults to current working directory).",
                        },
                        "conversation_id": {
                            "type": "string",
                            "description": "Current Antigravity Conversation ID from <user_information> so this Codex subagent is strictly scoped to (and archived with) this conversation.",
                        },
                        "role": {
                            "type": "string",
                            "enum": ["builder", "explorer", "reviewer"],
                            "description": "Optional role preset: 'builder' (default write), 'explorer' or 'reviewer' (read-only + medium effort + concise review instructions).",
                        },
                        "fork_from_run_id": {
                            "type": "string",
                            "description": "Optional existing run_id to fork via Codex thread/fork into a new parallel subagent branch.",
                        },
                        "images": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional local image file paths (screenshots/mockups) attached to this turn via Codex localImage input.",
                        },
                        "parent_steps": {
                            "type": "string",
                            "description": (
                                "Optional parent Antigravity step range to hand off to Codex (e.g. '0-85', '20..60', 'last:15', or 'recent'). "
                                "Extracts a compact digest of parent requirements, already-inspected files, and decisions so Codex does not redo research."
                            ),
                        },
                        "workspace": {
                            "type": "string",
                            "enum": ["inherit", "share", "branch"],
                            "default": "inherit",
                            "description": (
                                "Workspace isolation mode (matches Antigravity native subagents): "
                                "'inherit' (default, parent workspace), "
                                "'share' (isolated git worktree sharing parent repo storage), or "
                                "'branch' (fully isolated git clone on branch codex-forge/<run_id>)."
                            ),
                        },
                        "model": {"type": "string", "description": "Optional registered Codex model override."},
                        "reasoning_effort": {
                            "type": "string",
                            "description": "Optional Codex reasoning effort ('medium' recommended for scaffolding/UI/docs/packaging; 'high' for core logic/debugging).",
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
                    },
                    "required": ["prompt", "user_requested"] if manual else ["prompt"],
                },
                "_meta": INLINE_UI_META,
            },
            {
                "name": "forge_create_run",
                "title": "Create Codex Subagent / Review Preset Run",
                "description": (
                    trigger_prefix
                    + "Create a new Codex subagent session (`mode='subagent'`, default) or an opt-in multi-stage "
                    "10-point deduction review run (`mode='review_preset'` with milestones and target_score). "
                    "For standard subagent delegation, prefer `forge_invoke` directly."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Short task or subagent title."},
                        "cwd": {"type": "string", "description": "Absolute workspace directory for Codex execution."},
                        "conversation_id": {
                            "type": "string",
                            "description": "Current Antigravity Conversation ID so this run is strictly scoped to (and archived with) this conversation.",
                        },
                        "workspace": {
                            "type": "string",
                            "enum": ["inherit", "share", "branch"],
                            "default": "inherit",
                            "description": "Workspace isolation mode: 'inherit' (default), 'share' (git worktree), or 'branch' (isolated git clone).",
                        },
                        "user_requested": user_req_prop,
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
                    "required": ["title", "cwd", "user_requested"] if manual else ["title", "cwd"],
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
                            "description": "Optional run_id to focus; omit to display the latest active run in the current conversation.",
                        },
                        "conversation_id": {
                            "type": "string",
                            "description": "Current Antigravity Conversation ID from <user_information> to scope the panel strictly to this conversation.",
                        },
                    },
                },
                "_meta": PANEL_UI_META,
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
                "title": "Steer, Interrupt, Compact, or List Codex Subagents",
                "description": "Control active Codex turns (`steer`, `interrupt`), compact context (`compact`), or list runs in the current conversation (`list`).",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string", "description": "Target run_id (optional when action='list')."},
                        "conversation_id": {"type": "string", "description": "Current Antigravity Conversation ID (used for scoping / action='list')."},
                        "action": {"type": "string", "enum": ["steer", "interrupt", "compact", "list"], "default": "steer"},
                        "message": {"type": "string", "default": ""},
                    },
                },
            },
            {
                "name": "forge_workspace",
                "title": "Inspect, Diff, Apply, or Clean Up Isolated Workspace",
                "description": (
                    "Manage an isolated Codex subagent workspace created with `workspace='share'` or `workspace='branch'`. "
                    "Use `status` to list changed files, `diff` to inspect net unified diff, `apply` to integrate edits "
                    "back into the parent workspace, and `cleanup` to delete the isolated worktree/clone when done."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string"},
                        "action": {
                            "type": "string",
                            "enum": ["status", "diff", "apply", "cleanup"],
                            "default": "status",
                        },
                        "max_chars": {"type": "integer", "default": 64000},
                    },
                    "required": ["run_id"],
                },
            },
            # --- App-Only Tools (hidden from Gemini, 0 model context tokens) ---
            {
                "name": "forge_app_view_run",
                "title": "Codex Forge",
                "description": "Open a local Codex Forge session in the side pane.",
                "inputSchema": {
                    "type": "object",
                    "properties": {"file": {"type": "object", "properties": {
                        "name": {"type": "string"}, "resourceUri": {"type": "string"},
                    }, "required": ["name", "resourceUri"]}},
                    "required": ["file"],
                },
                "_meta": {
                    "ui": {"resourceUri": APP_URI, "visibility": ["app"]},
                    "com.google.antigravity/ui": {"entrypoints": [
                        {"type": "file", "title": "Codex Forge", "extensions": [".codexforge"]},
                    ]},
                },
            },
            {
                "name": "forge_app_state",
                "title": "Fetch Incremental Panel State",
                "description": "App-only push-grade long-poll incremental state fetch for live subagent trajectory streaming.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "run_id": {"type": "string", "default": ""},
                        "conversation_id": {"type": "string", "default": ""},
                        "since_seq": {"type": "integer", "default": 0},
                        "since_stream_seq": {"type": "integer", "default": 0},
                        "wait_ms": {"type": "integer", "default": 0},
                        "include_runs": {"type": "boolean", "default": False},
                        "lite": {"type": "boolean", "default": False},
                        "strict_panel_scope": {"type": "boolean", "default": True},
                        "workspace_cwd": {"type": "string"},
                        "browse_workspace": {"type": "boolean"},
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
                        "conversation_id": {"type": "string", "default": ""},
                        "action": {
                            "type": "string",
                            "enum": [
                                "steer",
                                "interrupt",
                                "approve_now",
                                "chat",
                                "new_chat",
                                "set_config",
                                "set_plugin_settings",
                                "focus_run",
                                "open_run",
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
                        "subagent_trigger_mode": {
                            "type": "string",
                            "enum": ["auto", "manual"],
                        },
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
                            "tools": {"listChanged": True},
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
                            },
                            {
                                "uri": INLINE_URI,
                                "name": "Codex Forge Inline",
                                "description": "Ultra-light inline status card for Codex Forge subagent turns.",
                                "mimeType": APP_MIME,
                                "_meta": {"ui": {"prefersBorder": False}},
                            },
                        ]
                    },
                )

            if method == "resources/templates/list":
                return self._ok(req_id, {"resourceTemplates": []})

            if method == "resources/read":
                uri = str(params.get("uri") or "")
                if uri == APP_URI:
                    html = self._load_ui_html()
                elif uri == INLINE_URI:
                    html = self._load_inline_html()
                else:
                    return self._err(req_id, -32602, f"Unknown resource URI: {uri}")
                return self._ok(
                    req_id,
                    {
                        "contents": [
                            {
                                "uri": uri,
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
                meta_ctx = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
                result = self._call_tool(name, args, meta_ctx=meta_ctx)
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

    def _load_cached_html(self, path: Path) -> Optional[str]:
        try:
            st = path.stat()
            sig = (str(path), st.st_mtime_ns, st.st_size)
        except OSError:
            return None
        key = str(path)
        with self._ui_html_cache_lock:
            cached = self._ui_html_cache.get(key)
            if cached is not None and cached[0] == sig:
                return cached[1]
        text = path.read_text(encoding="utf-8")
        with self._ui_html_cache_lock:
            self._ui_html_cache[key] = (sig, text)
        return text

    def _load_ui_html(self) -> str:
        override = os.environ.get("CODEX_FORGE_UI_HTML")
        path = Path(override) if override else self.ui_html_path
        text = self._load_cached_html(path)
        if text is not None:
            return text
        return (
            "<!doctype html><html><body style='font-family:system-ui;padding:16px'>"
            "<h3>Codex Forge UI bundle not built yet</h3>"
            f"<p>Expected: <code>{path}</code></p>"
            "</body></html>"
        )

    def _load_inline_html(self) -> str:
        override = os.environ.get("CODEX_FORGE_INLINE_HTML")
        path = Path(override) if override else self.inline_html_path
        text = self._load_cached_html(path)
        if text is not None:
            return text
        return self._load_ui_html()

    @staticmethod
    def _extract_conversation_id(args: dict[str, Any], meta_ctx: Optional[dict[str, Any]] = None) -> str:
        for val in (
            args.get("conversation_id"),
            args.get("conversationId"),
            (meta_ctx or {}).get("conversationId"),
            (meta_ctx or {}).get("conversation_id"),
            (meta_ctx or {}).get("com.google.antigravity/conversationId"),
        ):
            s = str(val or "").strip()
            if s:
                return s
        return ""

    def _call_tool(self, name: str, args: dict[str, Any], meta_ctx: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        cid = self._extract_conversation_id(args, meta_ctx)
        if name == "forge_invoke":
            if not bool(args.get("user_requested")):
                blocked = self._manual_mode_block_response(name)
                if blocked is not None:
                    return blocked
            res = self.manager.invoke_subagent(
                prompt=str(args["prompt"]),
                run_id=str(args.get("run_id") or ""),
                stage_id=str(args.get("stage_id") or ""),
                title=str(args.get("title") or ""),
                cwd=str(args.get("cwd") or ""),
                role=str(args.get("role") or ""),
                fork_from_run_id=str(args.get("fork_from_run_id") or ""),
                images=list(args.get("images") or []) if isinstance(args.get("images"), list) else None,
                workspace=args.get("workspace"),
                conversation_id=cid,
                parent_steps=str(args.get("parent_steps") or ""),
                model=args.get("model"),
                reasoning_effort=args.get("reasoning_effort"),
                sandbox=args.get("sandbox"),
                approval_policy=args.get("approval_policy"),
                wait_sec=float(args.get("wait_sec", 0.0)),
            )
            rid = str(res.get("run_id") or args.get("run_id") or "")
            meta = self.manager.get_run(rid) if rid else None
            return {
                "content": [{"type": "text", "text": _format_receipt_markdown(res)}],
                "structuredContent": {
                    "view_mode": "inline",
                    "tool": "forge_invoke",
                    "run_id": rid,
                    "conversation_id": str((meta or {}).get("conversation_id") or cid),
                    "stage_id": str(res.get("stage_id") or "stage-1"),
                    "round": int(res.get("round") or 0),
                    "prompt_summary": _summarize_prompt_line(str(args.get("prompt") or "")),
                    "run": meta,
                    "result": res,
                },
            }

        if name == "forge_create_run":
            if not bool(args.get("user_requested")):
                blocked = self._manual_mode_block_response(name)
                if blocked is not None:
                    return blocked
            meta = self.manager.create_run(
                title=str(args.get("title") or "Codex Subagent"),
                cwd=str(args.get("cwd") or os.getcwd()),
                goal=str(args.get("goal") or ""),
                stages=list(args.get("stages") or []),
                mode=args.get("mode"),
                workspace=args.get("workspace"),
                conversation_id=cid,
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
                    "conversation_id": str(meta.get("conversation_id") or cid),
                    "run": meta,
                },
            }

        if name == "forge_app_view_run":
            filename = str(args["file"]["name"])
            if not re.fullmatch(r"run-\d{8}-\d{6}-[a-f0-9]{6}\.codexforge", filename):
                raise ValueError("Invalid Codex Forge session link")
            rid = Path(filename).stem
            if not (self.manager.store.run_dir(rid) / filename).is_file():
                raise ValueError("Unknown Codex Forge session link")
            focus = self.manager.focus_run(rid, conversation_id=cid)
            return {
                "content": [{"type": "text", "text": "Codex Forge"}],
                "structuredContent": {"view_mode": "panel", "tool": name, **focus},
            }

        if name == "forge_open_panel":
            req_run_id = str(args.get("run_id") or "").strip()
            if req_run_id:
                self.manager._assert_run_accessible(req_run_id, conversation_id=cid, allow_archived=False)
                self.manager.focus_run(req_run_id, conversation_id=cid)
            state = self.manager.get_app_state(
                run_id=req_run_id,
                since_seq=0,
                include_runs=True,
                conversation_id=cid,
                strict_panel_scope=True,
                workspace_cwd=_file_uri_to_path(str((meta_ctx or {}).get("workspaceUri") or "")),
            )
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
            if not bool(args.get("user_requested")):
                blocked = self._manual_mode_block_response(name)
                if blocked is not None:
                    return blocked
            self.manager._assert_run_accessible(str(args["run_id"]), conversation_id=cid, allow_archived=False)
            res = self.manager.run_stage(
                run_id=str(args["run_id"]),
                stage_id=str(args.get("stage_id") or ""),
                prompt=str(args["prompt"]),
                parent_steps=str(args.get("parent_steps") or ""),
                model=args.get("model"),
                reasoning_effort=args.get("reasoning_effort"),
                sandbox=args.get("sandbox"),
                wait_sec=float(args.get("wait_sec", 0.0)),
            )
            meta = self.manager.get_run(str(args["run_id"]))
            return {
                "content": [{"type": "text", "text": _format_receipt_markdown(res)}],
                "structuredContent": {
                    "view_mode": "inline",
                    "tool": "forge_run_stage",
                    "run_id": str(args["run_id"]),
                    "conversation_id": str((meta or {}).get("conversation_id") or cid),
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
            self.manager._assert_run_accessible(str(args["run_id"]), conversation_id=cid, allow_archived=True)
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
            self.manager._assert_run_accessible(str(args["run_id"]), conversation_id=cid, allow_archived=True)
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
            act = str(args.get("action") or "steer").strip().lower()
            req_rid = str(args.get("run_id") or "").strip()
            if act != "list":
                self.manager._assert_run_accessible(req_rid, conversation_id=cid, allow_archived=False)
            res = self.manager.steer(
                run_id=req_rid,
                action=act,
                message=str(args.get("message") or ""),
                source="gemini",
                conversation_id=cid,
            )
            return {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                "structuredContent": res,
            }

        if name == "forge_workspace":
            res = self.manager.manage_workspace(
                run_id=str(args["run_id"]),
                action=str(args.get("action") or "status"),
                max_chars=int(args.get("max_chars") or 64000),
                conversation_id=cid,
            )
            return {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=2)}],
                "structuredContent": res,
            }

        # --- App-only tools ---
        if name == "forge_app_state":
            is_lite = bool(args.get("lite", False))
            req_rid = str(args.get("run_id") or "").strip()
            strict_default = (not is_lite) and (not req_rid) and (not cid)
            strict_scope = bool(args.get("strict_panel_scope", strict_default))
            state = self.manager.get_app_state(
                run_id=req_rid,
                since_seq=int(args.get("since_seq") or 0),
                include_runs=bool(args.get("include_runs", False)),
                since_stream_seq=int(args.get("since_stream_seq") or 0),
                wait_ms=int(args.get("wait_ms") or 0),
                lite=is_lite,
                conversation_id=cid,
                strict_panel_scope=strict_scope,
                workspace_cwd=_file_uri_to_path(str(args.get("workspace_cwd") or "")),
                browse_workspace=bool(args.get("browse_workspace", False)),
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
                    conversation_id=cid,
                    force_new=(act == "new_chat"),
                    model=args.get("model"),
                    reasoning_effort=args.get("reasoning_effort"),
                    sandbox=args.get("sandbox"),
                    approval_policy=args.get("approval_policy"),
                )
            elif act == "set_config":
                rid_cfg = str(args.get("run_id") or "")
                if rid_cfg:
                    self.manager._assert_run_accessible(rid_cfg, conversation_id=cid, allow_archived=False)
                res = self.manager.update_run_config(
                    run_id=rid_cfg,
                    model=args.get("model"),
                    reasoning_effort=args.get("reasoning_effort"),
                    sandbox=args.get("sandbox"),
                    approval_policy=args.get("approval_policy"),
                )
            elif act == "set_plugin_settings":
                res = self.manager.update_plugin_settings(
                    subagent_trigger_mode=args.get("subagent_trigger_mode"),
                )
            elif act in ("focus_run", "open_run"):
                rid = str(args.get("run_id") or "")
                if act == "open_run" and not re.fullmatch(r"run-\d{8}-\d{6}-[a-f0-9]{6}", rid):
                    raise ValueError("Invalid Codex Forge run ID")
                res = self.manager.focus_run(rid, conversation_id=cid)
                if act == "open_run":
                    link = self.manager.store.run_dir(rid) / f"{rid}.codexforge"
                    if not link.exists():
                        link.touch(exist_ok=True)
                    res["uri"] = link.absolute().as_uri()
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
        # Isolate blocking long-poll forge_app_state(wait_ms>0) calls from control-plane RPCs
        self._poll_pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=12, thread_name_prefix="forge-poll"
        )
        self.server.set_notification_sender(self.send_notification)

    def send_notification(self, method: str, params: Optional[dict[str, Any]] = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        try:
            self._write_payload(payload, self._framing_mode)
        except Exception:
            pass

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

    @staticmethod
    def _is_blocking_long_poll(parsed: Any) -> bool:
        if not isinstance(parsed, dict) or parsed.get("method") != "tools/call":
            return False
        params = parsed.get("params")
        if not isinstance(params, dict) or params.get("name") != "forge_app_state":
            return False
        args = params.get("arguments")
        if not isinstance(args, dict):
            return False
        try:
            return int(args.get("wait_ms") or 0) > 0
        except (TypeError, ValueError):
            return False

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

        target_pool = self._poll_pool if self._is_blocking_long_poll(parsed) else self._pool
        target_pool.submit(_worker)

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
            self._poll_pool.shutdown(wait=False, cancel_futures=True)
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
    plugin_root = Path(__file__).resolve().parent.parent
    manager = RunManager(store=store, codex_bin=args.codex_bin, plugin_root=plugin_root)
    mcp_server = CodexForgeMcpServer(manager=manager, ui_html_path=Path(args.ui_html))
    transport = StdioMcpTransport(mcp_server)
    manager.start_background_warmup()
    transport.serve_forever()


if __name__ == "__main__":
    main()
