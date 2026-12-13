"""Comprehensive automated unit & protocol tests for Codex Forge."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Callable, Optional
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from server.run_manager import RunManager
from server.run_server import APP_MIME, APP_URI, INLINE_URI, CodexForgeMcpServer
from server.trace_store import TraceStore


class FakeCodexClient:
    """In-process deterministic mock of CodexAppServerClient for testing streaming,
    persistent thread_id reuse, long-running wait continuation, steer, and interrupt."""

    def __init__(self, turn_delay_sec: float = 0.05) -> None:
        self.turn_delay_sec = turn_delay_sec
        self._cb: Optional[Callable[[str, dict[str, Any]], None]] = None
        self.thread_starts: list[dict[str, Any]] = []
        self.thread_resumes: list[dict[str, Any]] = []
        self.turns_started: list[dict[str, Any]] = []
        self.steers: list[dict[str, Any]] = []
        self.interrupts: list[dict[str, Any]] = []
        self._turn_seq = 0
        self._cancel_event = threading.Event()
        self.custom_turn_runner: Optional[Callable[[str, str, str], None]] = None
        self.is_running: bool = True
        self.mock_account: dict[str, Any] = {"account": None, "requiresOpenaiAuth": False}
        self.mock_rate_limits: Optional[dict[str, Any]] = None
        self.mock_rate_limits_error: Optional[Exception] = None

    def account_read(self, refresh_token: bool = False) -> dict[str, Any]:
        return dict(self.mock_account)

    def account_rate_limits_read(self) -> dict[str, Any]:
        if self.mock_rate_limits_error is not None:
            raise self.mock_rate_limits_error
        return dict(self.mock_rate_limits or {})

    def set_notification_handler(self, cb: Callable[[str, dict[str, Any]], None]) -> None:
        self._cb = cb

    def emit(self, method: str, params: dict[str, Any]) -> None:
        if self._cb:
            self._cb(method, params)

    def thread_start(self, cwd: str, sandbox: str = "workspace-write", model: Optional[str] = None, **kwargs: Any) -> dict[str, Any]:
        self.thread_starts.append({"cwd": cwd, "sandbox": sandbox, "model": model, **kwargs})
        tid = f"thread-mock-{len(self.thread_starts)}"
        return {"thread_id": tid, "model": model or "gpt-5.4-codex", "reasoning_effort": "high"}

    def thread_resume(self, thread_id: str, **kwargs: Any) -> dict[str, Any]:
        self.thread_resumes.append({"thread_id": thread_id, **kwargs})
        return {"thread_id": thread_id, "resumed": True}

    def turn_start(self, thread_id: str, text: str, cwd: Optional[str] = None, **kwargs: Any) -> dict[str, Any]:
        self._turn_seq += 1
        turn_id = f"turn-{self._turn_seq}"
        self.turns_started.append({"thread_id": thread_id, "turn_id": turn_id, "text": text, "cwd": cwd, **kwargs})
        self._cancel_event.clear()

        def _run() -> None:
            if self.custom_turn_runner:
                self.custom_turn_runner(thread_id, turn_id, text)
                return
            self._default_scripted_turn(thread_id, turn_id, text, cwd or "")

        t = threading.Thread(target=_run, daemon=True)
        t.start()
        return {"turn_id": turn_id, "turn": {"id": turn_id, "status": "inProgress"}}

    def _default_scripted_turn(self, thread_id: str, turn_id: str, text: str, cwd: str) -> None:
        now = int(time.time() * 1000)
        self.emit("turn/started", {"threadId": thread_id, "turn": {"id": turn_id, "status": "inProgress"}})

        # 1. Reasoning stream
        self.emit("item/started", {"threadId": thread_id, "turnId": turn_id, "startedAtMs": now, "item": {"type": "reasoning", "id": f"r-{turn_id}", "summary": [], "content": []}})
        self.emit("item/reasoning/summaryTextDelta", {"threadId": thread_id, "turnId": turn_id, "itemId": f"r-{turn_id}", "summaryIndex": 0, "delta": "Inspecting workspace "})
        self.emit("item/reasoning/summaryTextDelta", {"threadId": thread_id, "turnId": turn_id, "itemId": f"r-{turn_id}", "summaryIndex": 0, "delta": "and writing code."})
        time.sleep(self.turn_delay_sec / 3)
        self.emit("item/completed", {"threadId": thread_id, "turnId": turn_id, "completedAtMs": now + 300, "item": {"type": "reasoning", "id": f"r-{turn_id}", "summary": ["Inspecting workspace and writing code."], "content": []}})

        # 2. Create real files on disk (one normal, one 0B empty on round 1)
        if cwd:
            ok_file = Path(cwd) / "app.py"
            ok_file.write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
            empty_file = Path(cwd) / "empty.txt"
            if self._turn_seq == 1:
                empty_file.write_text("", encoding="utf-8")
            else:
                empty_file.write_text("filled\n", encoding="utf-8")

        diff_app = (
            "--- /dev/null\n"
            "+++ b/app.py\n"
            "@@ -0,0 +1,2 @@\n"
            "+def add(a, b):\n"
            "+    return a + b\n"
        )
        self.emit(
            "item/completed",
            {
                "threadId": thread_id,
                "turnId": turn_id,
                "completedAtMs": now + 500,
                "item": {
                    "type": "fileChange",
                    "id": f"fc-{turn_id}",
                    "status": "completed",
                    "changes": [
                        {"path": "app.py", "kind": {"type": "add"}, "diff": diff_app},
                        {"path": "empty.txt", "kind": {"type": "add"}, "diff": "--- /dev/null\n+++ b/empty.txt\n"},
                    ],
                },
            },
        )

        # 3. Command execution (fail on round 1 with suspicious clue, pass cleanly on round 2)
        cmd_id = f"cmd-{turn_id}"
        self.emit("item/started", {"threadId": thread_id, "turnId": turn_id, "startedAtMs": now + 550, "item": {"type": "commandExecution", "id": cmd_id, "command": "pytest -q", "cwd": cwd, "commandActions": [{"type": "unknown", "command": "pytest -q"}], "status": "inProgress"}})
        if self._turn_seq == 1:
            out = "FAILED tests/test_app.py::test_edge - AssertionError\nUsing fallback placeholder handler\n"
            exit_code = 1
        else:
            out = "3 passed, 0 failed, 0 errors in 0.12s\n"
            exit_code = 0
        self.emit("item/commandExecution/outputDelta", {"threadId": thread_id, "turnId": turn_id, "itemId": cmd_id, "delta": out})
        time.sleep(self.turn_delay_sec / 3)
        self.emit(
            "item/completed",
            {
                "threadId": thread_id,
                "turnId": turn_id,
                "completedAtMs": now + 800,
                "item": {
                    "type": "commandExecution",
                    "id": cmd_id,
                    "command": "pytest -q",
                    "cwd": cwd,
                    "commandActions": [{"type": "unknown", "command": "pytest -q"}],
                    "aggregatedOutput": out,
                    "exitCode": exit_code,
                    "durationMs": 250,
                    "status": "completed" if exit_code == 0 else "failed",
                },
            },
        )

        # 4. Agent message stream
        msg_id = f"msg-{turn_id}"
        self.emit("item/started", {"threadId": thread_id, "turnId": turn_id, "startedAtMs": now + 850, "item": {"type": "agentMessage", "id": msg_id, "text": ""}})
        self.emit("item/agentMessage/delta", {"threadId": thread_id, "turnId": turn_id, "itemId": msg_id, "delta": "Completed changes in `app.py`."})
        time.sleep(self.turn_delay_sec / 3)
        self.emit("item/completed", {"threadId": thread_id, "turnId": turn_id, "completedAtMs": now + 950, "item": {"type": "agentMessage", "id": msg_id, "text": "Completed changes in `app.py`."}})

        self.emit(
            "thread/tokenUsage/updated",
            {
                "threadId": thread_id,
                "turnId": turn_id,
                "tokenUsage": {"total": {"inputTokens": 1200, "outputTokens": 350, "totalTokens": 1550}},
            },
        )

        status = "interrupted" if self._cancel_event.is_set() else "completed"
        self.emit("turn/completed", {"threadId": thread_id, "turn": {"id": turn_id, "status": status, "durationMs": 950}})

    def turn_steer(self, thread_id: str, expected_turn_id: str, text: str) -> dict[str, Any]:
        self.steers.append({"thread_id": thread_id, "expected_turn_id": expected_turn_id, "text": text})
        return {"turnId": expected_turn_id}

    def turn_interrupt(self, thread_id: str, turn_id: str) -> dict[str, Any]:
        self.interrupts.append({"thread_id": thread_id, "turn_id": turn_id})
        self._cancel_event.set()
        return {}

    def close(self) -> None:
        pass


class CodexForgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="codex-forge-test-")
        self.data_dir = Path(self.tmp.name) / "data"
        self.work_dir = Path(self.tmp.name) / "workspace"
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.store = TraceStore(self.data_dir)
        self.client = FakeCodexClient(turn_delay_sec=0.06)
        self.manager = RunManager(self.store, client=self.client)

    def tearDown(self) -> None:
        self.manager.close()
        self.tmp.cleanup()

    def test_persistent_thread_receipt_search_and_10pt_review_flow(self) -> None:
        run = self.manager.create_run(
            title="Calculator Demo",
            cwd=str(self.work_dir),
            goal="Implement calculator with tests",
            stages=[
                {"stage_id": "stage-1", "title": "Core logic", "acceptance_criteria": "Tests pass, no empty files"},
                {"stage_id": "stage-2", "title": "Polish & docs", "acceptance_criteria": "Clean README"},
            ],
            target_score=9.5,
        )
        run_id = run["run_id"]

        # Round 1: fails pytest + has 0 B empty file + suspicious fallback/placeholder clue
        res1 = self.manager.run_stage(run_id, "stage-1", "Implement add() and tests", wait_sec=10)
        self.assertEqual(res1["status"], "completed")
        self.assertEqual(res1["thread_id"], "thread-mock-1")
        receipt1 = res1["receipt"]
        self.assertIn("empty.txt", receipt1["empty_files"])
        self.assertEqual(len(receipt1["failed_commands"]), 1)
        self.assertEqual(receipt1["failed_commands"][0]["exit_code"], 1)
        clue_kws = {c["keyword"] for c in receipt1["suspicious_clues"]}
        self.assertTrue({"fallback", "placeholder", "assertionerror"} & clue_kws)

        # On-demand search & read trace
        search_res = self.store.search_trace(run_id, stage_id="stage-1", query="fallback", only_errors=True)
        self.assertGreaterEqual(search_res["matched_count"], 1)
        ev_id = search_res["matches"][0]["event_id"]
        read_ev = self.store.read_trace(run_id, event_id=ev_id, offset=0, limit=500)
        self.assertTrue(read_ev["found"])
        self.assertIn("fallback", read_ev["content"])

        read_diff = self.store.read_trace(run_id, file_path="app.py", stage_id="stage-1", round_num=1)
        self.assertTrue(read_diff["found"])
        self.assertIn("def add", read_diff["diff"])

        # Gemini 10-point deduction review: 8.6 < 9.5 -> revise
        rev1 = self.manager.record_review(
            run_id,
            "stage-1",
            score=8.6,
            deductions=[
                {"points": 0.9, "location": "app.py", "reason": "pytest failed with AssertionError"},
                {"points": 0.5, "location": "empty.txt", "reason": "0-byte empty file created"},
            ],
            verdict="revise",
            note="Fix failing test and empty file.",
        )
        self.assertEqual(rev1["verdict"], "revise")
        self.assertFalse(rev1["all_stages_done"])

        # Round 2 on SAME stage-1 MUST reuse the exact same persistent thread_id!
        res2 = self.manager.run_stage(run_id, "stage-1", "Fix deductions from Round 1", wait_sec=10)
        self.assertEqual(res2["thread_id"], "thread-mock-1")
        self.assertEqual(len(self.client.thread_starts), 1, "Must NEVER start a second thread for same run")
        receipt2 = res2["receipt"]
        self.assertEqual(receipt2["empty_files"], [])
        self.assertEqual(receipt2["failed_commands"], [])
        # Benign "0 failed, 0 errors" must NOT trigger false-positive error clues
        self.assertEqual(receipt2["suspicious_clues"], [])

        # Gemini passes Stage 1 with 9.7 >= 9.5 -> advances to stage-2
        rev2 = self.manager.record_review(
            run_id,
            "stage-1",
            score=9.7,
            deductions=[{"points": 0.3, "location": "app.py", "reason": "Minor docstring polish"}],
            verdict="pass",
        )
        self.assertEqual(rev2["verdict"], "pass")
        self.assertEqual(rev2["next_stage_id"], "stage-2")

        # Stage 2 MUST ALSO reuse the exact same thread_id!
        res3 = self.manager.run_stage(run_id, "stage-2", "Write clean README", wait_sec=10)
        self.assertEqual(res3["thread_id"], "thread-mock-1")
        self.assertEqual(len(self.client.thread_starts), 1)

        rev3 = self.manager.record_review(run_id, "stage-2", score=9.8, deductions=[], verdict="pass")
        self.assertTrue(rev3["all_stages_done"])
        self.assertEqual(rev3["run_status"], "completed")

    def test_long_stage_wait_continuation_live_stream_and_steer(self) -> None:
        gate = threading.Event()
        streamed = threading.Event()

        def slow_runner(thread_id: str, turn_id: str, _text: str) -> None:
            now = int(time.time() * 1000)
            self.client.emit("turn/started", {"threadId": thread_id, "turn": {"id": turn_id, "status": "inProgress"}})
            self.client.emit("item/started", {"threadId": thread_id, "turnId": turn_id, "startedAtMs": now, "item": {"type": "reasoning", "id": "live-r1", "summary": [], "content": []}})
            self.client.emit("item/reasoning/summaryTextDelta", {"threadId": thread_id, "turnId": turn_id, "itemId": "live-r1", "summaryIndex": 0, "delta": "Streaming live thought..."})
            self.client.emit("item/started", {"threadId": thread_id, "turnId": turn_id, "startedAtMs": now + 10, "item": {"type": "agentMessage", "id": "live-m1", "text": ""}})
            self.client.emit("item/agentMessage/delta", {"threadId": thread_id, "turnId": turn_id, "itemId": "live-m1", "delta": "Partial live answer"})
            streamed.set()
            gate.wait(timeout=5.0)
            self.client.emit("item/completed", {"threadId": thread_id, "turnId": turn_id, "completedAtMs": now + 400, "item": {"type": "agentMessage", "id": "live-m1", "text": "Partial live answer — complete!"}})
            self.client.emit("turn/completed", {"threadId": thread_id, "turn": {"id": turn_id, "status": "completed", "durationMs": 400}})

        self.client.custom_turn_runner = slow_runner
        run = self.manager.create_run("Slow Render", str(self.work_dir), "Long job", ["Stage 1"])
        run_id = run["run_id"]

        # Short wait window -> returns status='running' without timing out!
        snap = self.manager.run_stage(run_id, "stage-1", "Render video", wait_sec=0.25)
        self.assertEqual(snap["status"], "running")
        self.assertTrue(streamed.wait(timeout=2.0))

        # Frontend polling sees live in-flight items immediately while still running!
        app_state = self.manager.get_app_state(run_id=run_id, since_seq=0)
        live_kinds = {item["kind"] for item in app_state["live_items"]}
        self.assertIn("reasoning", live_kinds)
        self.assertIn("message", live_kinds)

        # User injects live mid-turn steer
        steer_res = self.manager.steer(run_id, action="steer", message="Use 60fps", source="user")
        self.assertTrue(steer_res["ok"])
        self.assertEqual(len(self.client.steers), 1)
        self.assertEqual(self.client.steers[0]["text"], "Use 60fps")

        # Release turn and continue waiting via forge_wait_stage
        gate.set()
        done = self.manager.wait_stage(run_id, wait_sec=5.0)
        self.assertEqual(done["status"], "completed")
        self.assertIn("Partial live answer", done["receipt"]["codex_reply_excerpt"])

    def test_user_early_approve_override(self) -> None:
        run = self.manager.create_run("Override Test", str(self.work_dir), "Test override", ["S1", "S2"])
        run_id = run["run_id"]
        res = self.manager.steer(run_id, action="approve_now", message="Looks great!", source="user")
        self.assertTrue(res["ok"])
        self.assertEqual(res["next_stage_id"], "stage-2")
        meta = self.manager.get_run(run_id)
        self.assertEqual(meta["stages"][0]["status"], "user_approved")
        self.assertEqual(meta["active_stage_id"], "stage-2")

    def test_mcp_protocol_and_single_file_ui_bundle(self) -> None:
        ui_html = ROOT / "ui" / "dist" / "app.html"
        self.assertTrue(ui_html.is_file(), f"Missing built UI bundle at {ui_html}")
        html_text = ui_html.read_text(encoding="utf-8")
        # Strictly verify SEP-1865 CSP compliance: under 10 MiB and zero external scripts/stylesheets
        self.assertLess(len(html_text.encode("utf-8")), 10 * 1024 * 1024)
        self.assertNotIn("<script src=", html_text.lower())
        self.assertNotIn("<link rel=\"stylesheet\" href=\"http", html_text.lower())

        mcp = CodexForgeMcpServer(self.manager, ui_html)
        init = mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})
        self.assertEqual(init["result"]["serverInfo"]["name"], "codex-forge")

        tools_resp = mcp.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools = {t["name"]: t for t in tools_resp["result"]["tools"]}
        self.assertIn("forge_open_panel", tools)
        eps = tools["forge_open_panel"]["_meta"]["com.google.antigravity/ui"]["entrypoints"]
        ep_types = {ep["type"] for ep in eps}
        self.assertEqual(ep_types, {"aux_pane"})
        self.assertEqual(tools["forge_app_state"]["_meta"]["ui"]["visibility"], ["app"])

        res_read = mcp.handle_message({"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": APP_URI}})
        content0 = res_read["result"]["contents"][0]
        self.assertEqual(content0["mimeType"], APP_MIME)
        self.assertIn("ag-shimmer", content0["text"])

        # Calling forge_open_panel with empty {} works as required by SEP-1865 entrypoints
        open_res = mcp.handle_message({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "forge_open_panel", "arguments": {}}})
        self.assertFalse(open_res["result"].get("isError", False))
        self.assertEqual(open_res["result"]["structuredContent"]["view_mode"], "panel")

    def test_non_invasive_git_best_snapshot(self) -> None:
        # Initialize a temporary git repo to verify hidden ref snapshot never pollutes branches
        subprocess.run(["git", "-C", str(self.work_dir), "init"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.work_dir), "config", "user.email", "test@example.com"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.work_dir), "config", "user.name", "Test"], check=True, capture_output=True)
        (self.work_dir / "init.txt").write_text("v1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.work_dir), "add", "-A"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.work_dir), "commit", "-m", "init"], check=True, capture_output=True)

        run = self.manager.create_run("Git Snap", str(self.work_dir), "Goal", ["S1"], git_snapshot=True)
        (self.work_dir / "new_work.py").write_text("x = 42\n", encoding="utf-8")
        rev = self.manager.record_review(run["run_id"], "stage-1", score=9.6, deductions=[], verdict="pass")
        self.assertIsNotNone(rev["best_git_ref"])
        self.assertIn("refs/codex-forge/best/", rev["best_git_ref"])
        # Working tree status untouched (new_work.py remains untracked in real git index)
        st = subprocess.run(["git", "-C", str(self.work_dir), "status", "--porcelain"], capture_output=True, text=True, check=True)
        self.assertIn("?? new_work.py", st.stdout)

    def test_default_native_subagent_mode_forge_invoke_and_config(self) -> None:
        ui_html = ROOT / "ui" / "dist" / "app.html"
        mcp = CodexForgeMcpServer(self.manager, ui_html)

        # 1. Calling forge_invoke without run_id spawns a default native subagent (no stages or review required)
        inv1 = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "forge_invoke",
                    "arguments": {
                        "title": "Codebase Helper",
                        "cwd": str(self.work_dir),
                        "prompt": "Implement add() cleanly",
                        "wait_sec": 10,
                    },
                },
            }
        )
        self.assertFalse(inv1["result"].get("isError", False))
        sc1 = inv1["result"]["structuredContent"]
        run_id = sc1["run_id"]
        self.assertEqual(sc1["run"]["mode"], "subagent")
        self.assertEqual(sc1["run"]["status"], "completed")
        self.assertEqual(sc1["result"]["stage_status"], "completed")
        self.assertEqual(sc1["result"]["thread_id"], "thread-mock-1")

        # 2. Sending a follow-up via forge_invoke(run_id=...) reuses the exact same persistent thread_id
        inv2 = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "forge_invoke",
                    "arguments": {
                        "run_id": run_id,
                        "prompt": "Now fill empty.txt and re-run pytest",
                        "reasoning_effort": "max",
                        "wait_sec": 10,
                    },
                },
            }
        )
        self.assertFalse(inv2["result"].get("isError", False))
        sc2 = inv2["result"]["structuredContent"]
        self.assertEqual(sc2["result"]["thread_id"], "thread-mock-1")
        self.assertEqual(len(self.client.thread_starts), 1)
        self.assertEqual(sc2["run"]["mode"], "subagent")
        self.assertEqual(sc2["run"]["status"], "completed")
        # Per-turn reasoning_effort override applies to this turn without mutating sticky run default
        self.assertEqual(self.client.turns_started[-1]["effort"], "max")
        self.assertNotEqual(sc2["run"]["reasoning_effort"], "max")

        # 3. Registered model list never includes Gemini and set_config persists cleanly
        reg = self.manager.get_registered_models()
        for m in reg["models"]:
            self.assertNotIn("gemini", m["id"].lower())
            self.assertNotIn("gemini", m["display_name"].lower())

        cfg_res = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "forge_app_user_action",
                    "arguments": {
                        "action": "set_config",
                        "run_id": run_id,
                        "model": "gpt-5.4-codex",
                        "reasoning_effort": "high",
                        "sandbox": "workspace-write",
                        "approval_policy": "on-request",
                    },
                },
            }
        )
        self.assertTrue(cfg_res["result"]["structuredContent"]["ok"])
        updated = self.manager.get_run(run_id)
        self.assertEqual(updated["model"], "gpt-5.4-codex")
        self.assertEqual(updated["reasoning_effort"], "high")
        self.assertEqual(updated["sandbox"], "workspace-write")
        self.assertEqual(updated["approval_policy"], "on-request")

    def test_interactive_on_request_approval_and_auto_never(self) -> None:
        # 1. Run with approval_policy='never' auto-approves immediately without blocking
        r_auto = self.manager.create_run(
            title="Auto Run",
            cwd=str(self.work_dir),
            approval_policy="never",
        )
        self.manager._thread_to_run["thread-auto-1"] = r_auto["run_id"]
        auto_resp = self.manager.handle_approval_request(
            "item/commandExecution/requestApproval",
            {"threadId": "thread-auto-1", "command": "echo hi"},
        )
        self.assertEqual(auto_resp, {"decision": "accept"})

        # 2. Run with approval_policy='on-request' blocks until user allows/denies via UI action
        r_ask = self.manager.create_run(
            title="Ask Run",
            cwd=str(self.work_dir),
            approval_policy="on-request",
        )
        self.manager._thread_to_run["thread-ask-1"] = r_ask["run_id"]
        results: dict[str, Any] = {}

        def _req_worker() -> None:
            results["resp"] = self.manager.handle_approval_request(
                "item/commandExecution/requestApproval",
                {"threadId": "thread-ask-1", "command": "rm -rf build"},
            )

        t = threading.Thread(target=_req_worker, daemon=True)
        t.start()

        pending = []
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            state = self.manager.get_app_state(r_ask["run_id"])
            pending = state.get("pending_approvals") or []
            if pending:
                break
            time.sleep(0.02)

        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["kind"], "command")
        self.assertIn("rm -rf build", pending[0]["detail"])
        self.assertTrue(t.is_alive())

        # Resolve via MCP forge_app_user_action (deny_request)
        ui_html = self.data_dir / "dummy.html"
        ui_html.write_text("<html></html>", encoding="utf-8")
        mcp = CodexForgeMcpServer(self.manager, ui_html)
        res = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 21,
                "method": "tools/call",
                "params": {
                    "name": "forge_app_user_action",
                    "arguments": {
                        "run_id": r_ask["run_id"],
                        "action": "deny_request",
                        "approval_id": pending[0]["approval_id"],
                    },
                },
            }
        )
        self.assertTrue(res["result"]["structuredContent"]["ok"])
        t.join(timeout=2.0)
        self.assertFalse(t.is_alive())
        self.assertEqual(results["resp"], {"decision": "decline"})
        self.assertEqual(self.manager.get_app_state(r_ask["run_id"])["pending_approvals"], [])

    def test_codex_subscription_usage_and_non_subscription_hide(self) -> None:
        ui_html = self.data_dir / "dummy.html"
        ui_html.write_text("<html></html>", encoding="utf-8")
        mcp = CodexForgeMcpServer(self.manager, ui_html)

        # 1. Non-subscription / unauthenticated user -> codex_usage must be None
        self.client.mock_account = {"account": None, "requiresOpenaiAuth": False}
        self.assertIsNone(self.manager.get_codex_usage(force_refresh=True))
        st_none = self.manager.get_app_state(include_runs=True)
        self.assertIsNone(st_none.get("codex_usage"))

        # 2. API key user -> codex_usage must also be None
        self.client.mock_account = {"account": {"type": "apiKey"}, "requiresOpenaiAuth": True}
        self.assertIsNone(self.manager.get_codex_usage(force_refresh=True))

        # 3. ChatGPT Plus subscription user -> returns normalized quota buckets & windows
        self.client.mock_account = {
            "account": {
                "type": "chatgpt",
                "email": "dev@example.com",
                "planType": "plus",
                "workspaceName": None,
            },
            "requiresOpenaiAuth": True,
        }
        self.client.mock_rate_limits = {
            "ordinaryUsageAllowed": True,
            "rateLimits": {
                "limitId": "codex",
                "limitName": "Codex",
                "planType": "plus",
                "primary": {"usedPercent": 32, "windowDurationMins": 300, "resetsAt": 1800000000},
                "secondary": {"usedPercent": 15, "windowDurationMins": 10080, "resetsAt": 1800500000},
                "credits": {"hasCredits": True, "unlimited": False, "balance": "$12.50"},
            },
        }
        usage = self.manager.get_codex_usage(force_refresh=True)
        self.assertIsNotNone(usage)
        assert usage is not None
        self.assertTrue(usage["available"])
        self.assertEqual(usage["plan_type"], "plus")
        self.assertEqual(usage["plan_label"], "Plus")
        self.assertEqual(len(usage["buckets"]), 1)
        b0 = usage["buckets"][0]
        self.assertEqual(b0["windows"][0]["label"], "5h limit")
        self.assertEqual(b0["windows"][0]["remaining_percent"], 68)
        self.assertEqual(b0["windows"][1]["label"], "Weekly limit")
        self.assertEqual(b0["windows"][1]["remaining_percent"], 85)
        self.assertEqual(b0["credits"]["balance"], "$12.50")

        # 4. Sparse live `account/rateLimits/updated` notification merges while preserving plan metadata
        self.client.emit(
            "account/rateLimits/updated",
            {
                "rateLimits": {
                    "limitId": "codex",
                    "primary": {"usedPercent": 60, "windowDurationMins": 300, "resetsAt": 1800000000},
                }
            },
        )
        merged = self.manager.get_codex_usage(force_refresh=False)
        self.assertIsNotNone(merged)
        assert merged is not None
        self.assertEqual(merged["plan_label"], "Plus")
        self.assertEqual(merged["buckets"][0]["windows"][0]["remaining_percent"], 40)

        # 5. MCP `refresh_usage` action returns live usage cleanly
        ref_res = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 31,
                "method": "tools/call",
                "params": {"name": "forge_app_user_action", "arguments": {"action": "refresh_usage"}},
            }
        )
        sc = ref_res["result"]["structuredContent"]
        self.assertTrue(sc["ok"])
        self.assertEqual(sc["codex_usage"]["plan_label"], "Plus")
        self.assertEqual(sc["codex_usage"]["buckets"][0]["windows"][0]["remaining_percent"], 68)

    def test_reactive_async_subagent_dispatch_and_wait_run(self) -> None:
        ui_html = ROOT / "ui" / "dist" / "app.html"
        html_text = ui_html.read_text(encoding="utf-8")
        # Chevron and spinner icons MUST emit semantic classes for rotation & spin animations
        self.assertIn("ag-ico ag-chevron", html_text)
        self.assertIn("ag-ico ag-spinner", html_text)

        mcp = CodexForgeMcpServer(self.manager, ui_html)
        tools_resp = mcp.handle_message({"jsonrpc": "2.0", "id": 40, "method": "tools/list", "params": {}})
        tools = {t["name"]: t for t in tools_resp["result"]["tools"]}

        # Official-subagent reactive mode: forge_invoke uses ultra-light INLINE_URI,
        # forge_open_panel uses full APP_URI, and forge_wait_stage is NOT exposed in tools/list
        self.assertIn("_meta", tools["forge_invoke"])
        self.assertEqual(tools["forge_invoke"]["_meta"]["ui"]["resourceUri"], INLINE_URI)
        self.assertEqual(tools["forge_open_panel"]["_meta"]["ui"]["resourceUri"], APP_URI)
        self.assertNotIn("forge_wait_stage", tools)

        # Inline resource is registered and dramatically smaller than full panel bundle
        res_list = mcp.handle_message({"jsonrpc": "2.0", "id": 401, "method": "resources/list", "params": {}})
        uris = [r["uri"] for r in res_list["result"]["resources"]]
        self.assertIn(APP_URI, uris)
        self.assertIn(INLINE_URI, uris)
        inline_read = mcp.handle_message({"jsonrpc": "2.0", "id": 402, "method": "resources/read", "params": {"uri": INLINE_URI}})
        inline_text = inline_read["result"]["contents"][0]["text"]
        self.assertLess(len(inline_text.encode("utf-8")), 22_000)
        self.assertIn("ag-inline-head", inline_text)
        self.assertNotIn("ag-inline-acc", inline_text)

        # lite=True skips heavy models/usage/projects metadata for instant inline expand
        lite_state = self.manager.get_app_state(run_id="", lite=True)
        self.assertNotIn("codex_models", lite_state)
        self.assertNotIn("codex_defaults", lite_state)

        # 1. Default forge_invoke dispatches immediately (<0.5s) and returns wait_command
        self.client.turn_delay_sec = 0.25
        t0 = time.monotonic()
        inv = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 41,
                "method": "tools/call",
                "params": {
                    "name": "forge_invoke",
                    "arguments": {
                        "title": "Inline Check",
                        "cwd": str(self.work_dir),
                        "prompt": "## Verify build\nRun tests and check output",
                    },
                },
            }
        )
        dt = time.monotonic() - t0
        self.assertLess(dt, 0.5)
        sc_inv = inv["result"]["structuredContent"]
        self.assertEqual(sc_inv["view_mode"], "inline")
        self.assertEqual(sc_inv["prompt_summary"], "Verify build")
        self.assertEqual(sc_inv["result"]["status"], "running")
        wait_cmd = sc_inv["result"]["wait_command"]
        self.assertIn("wait_run.py", wait_cmd)
        self.assertIn(sc_inv["run_id"], wait_cmd)
        self.assertIn("wait_command:", inv["result"]["content"][0]["text"])

        # 2. Executing wait_command as a real background command delivers Verification Receipt for Round 1
        proc1 = subprocess.run(wait_cmd, shell=True, capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(proc1.returncode, 0, msg=proc1.stderr)
        self.assertIn("[Verification Receipt]", proc1.stdout)
        self.assertIn("round=1", proc1.stdout)

        # 3. Follow-up forge_invoke on same run_id reuses thread_id and waits specifically for Round 2
        inv2 = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 42,
                "method": "tools/call",
                "params": {
                    "name": "forge_invoke",
                    "arguments": {
                        "run_id": sc_inv["run_id"],
                        "prompt": "Fix empty file in Round 2",
                    },
                },
            }
        )
        sc_inv2 = inv2["result"]["structuredContent"]
        self.assertEqual(sc_inv2["round"], 2)
        wait_cmd2 = sc_inv2["result"]["wait_command"]
        self.assertIn("--round 2", wait_cmd2)
        proc2 = subprocess.run(wait_cmd2, shell=True, capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(proc2.returncode, 0, msg=proc2.stderr)
        self.assertIn("[Verification Receipt]", proc2.stdout)
        self.assertIn("round=2", proc2.stdout)
        self.assertEqual(len(self.client.thread_starts), 1)

        # 4. wait_run.py exits cleanly (no hang) if the MCP server PID is already dead
        dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
        dead_proc.wait(timeout=5)
        from server.wait_run import wait_for_run_round

        r_orphan = self.manager.create_run(title="Orphan", cwd=str(self.work_dir))
        self.store.update_meta(r_orphan["run_id"], lambda m: (m.__setitem__("status", "running"), m.__setitem__("active_round", 1)))
        orphan_out = wait_for_run_round(
            self.data_dir,
            r_orphan["run_id"],
            "stage-1",
            1,
            server_pid=dead_proc.pid,
            poll_sec=0.05,
        )
        self.assertIn("INTERRUPTED", orphan_out)

    def test_startup_optimizations_instant_prompt_and_caches(self) -> None:
        # 1. run_stage must mark running & append stage_prompt BEFORE slow thread_start finishes
        started_gate = threading.Event()
        release_gate = threading.Event()
        orig_thread_start = self.client.thread_start

        def slow_thread_start(cwd: str, sandbox: str = "workspace-write", model: Optional[str] = None, **kwargs: Any) -> dict[str, Any]:
            started_gate.set()
            release_gate.wait(timeout=3.0)
            return orig_thread_start(cwd, sandbox=sandbox, model=model, **kwargs)

        self.client.thread_start = slow_thread_start  # type: ignore[method-assign]
        run = self.manager.create_run(title="Fast Feedback", cwd=str(self.work_dir))

        holder: dict[str, Any] = {}

        def _invoke() -> None:
            holder["res"] = self.manager.run_stage(run["run_id"], "stage-1", "Hello Codex", wait_sec=5.0)

        t = threading.Thread(target=_invoke, daemon=True)
        t.start()
        self.assertTrue(started_gate.wait(timeout=2.0))

        # While thread_start is still blocked, UI state ALREADY has status=running & stage_prompt event!
        snap = self.manager.get_app_state(run_id=run["run_id"], since_seq=0, include_runs=False)
        self.assertEqual(snap["run"]["status"], "running")
        self.assertTrue(any(ev["kind"] == "stage_prompt" for ev in snap["events"]))

        release_gate.set()
        t.join(timeout=5.0)
        self.assertEqual(holder["res"]["status"], "completed")

        # 2. TraceStore event cache tracks appends and stays consistent across since_seq slices
        evs_all = self.store.load_events(run["run_id"], since_seq=0)
        self.assertGreaterEqual(len(evs_all), 2)
        evs_tail = self.store.load_events(run["run_id"], since_seq=evs_all[0]["seq"])
        self.assertEqual(len(evs_tail), len(evs_all) - 1)
        self.assertIsNotNone(self.store.get_event_by_id(run["run_id"], evs_all[0]["event_id"]))

        # 3. _load_ui_html caches reads and invalidates when file changes on disk
        ui_html = self.data_dir / "cache_test.html"
        ui_html.write_text("<html>v1</html>", encoding="utf-8")
        mcp = CodexForgeMcpServer(self.manager, ui_html)
        self.assertEqual(mcp._load_ui_html(), "<html>v1</html>")
        ui_html.write_text("<html>v2-updated</html>", encoding="utf-8")
        self.assertEqual(mcp._load_ui_html(), "<html>v2-updated</html>")

    def test_subagent_trigger_mode_settings_and_manual_guard(self) -> None:
        plugin_root = Path(self.tmp.name) / "plugin_root"
        plugin_root.mkdir(parents=True, exist_ok=True)
        mgr = RunManager(self.store, client=self.client, plugin_root=plugin_root)
        mcp = CodexForgeMcpServer(mgr, Path(__file__).resolve().parent.parent / "ui" / "dist" / "app.html")

        notified: list[str] = []
        mcp.set_notification_sender(lambda method, _params: notified.append(method))

        # Default mode is auto; rule file synced on init
        state0 = mgr.get_app_state()
        self.assertEqual(state0["plugin_settings"]["subagent_trigger_mode"], "auto")
        rule_path = plugin_root / "rules" / "AGENTS.md"
        self.assertTrue(rule_path.is_file())
        self.assertIn("`auto`", rule_path.read_text(encoding="utf-8"))

        # Switch to manual via forge_app_user_action
        upd = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 101,
                "method": "tools/call",
                "params": {
                    "name": "forge_app_user_action",
                    "arguments": {
                        "action": "set_plugin_settings",
                        "subagent_trigger_mode": "manual",
                    },
                },
            }
        )
        self.assertIsNotNone(upd)
        self.assertEqual(upd["result"]["structuredContent"]["plugin_settings"]["subagent_trigger_mode"], "manual")
        self.assertIn("notifications/tools/list_changed", notified)
        self.assertIn("`manual`", rule_path.read_text(encoding="utf-8"))

        # tools/list reflects MANUAL ONLY & requires user_requested
        tools_resp = mcp.handle_message({"jsonrpc": "2.0", "id": 102, "method": "tools/list", "params": {}})
        tools_map = {t["name"]: t for t in tools_resp["result"]["tools"]}
        self.assertIn("MANUAL ONLY", tools_map["forge_invoke"]["description"])
        self.assertIn("user_requested", tools_map["forge_invoke"]["inputSchema"]["required"])

        # Calling forge_invoke without user_requested=true is blocked in manual mode
        blocked = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 103,
                "method": "tools/call",
                "params": {
                    "name": "forge_invoke",
                    "arguments": {"prompt": "Autonomous attempt", "cwd": str(self.work_dir)},
                },
            }
        )
        self.assertTrue(blocked["result"].get("isError"))
        self.assertEqual(blocked["result"]["structuredContent"]["blocked_by_setting"], "subagent_trigger_mode")

        # Calling forge_invoke WITH user_requested=true succeeds in manual mode
        allowed = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 104,
                "method": "tools/call",
                "params": {
                    "name": "forge_invoke",
                    "arguments": {
                        "prompt": "Explicit user request",
                        "cwd": str(self.work_dir),
                        "user_requested": True,
                    },
                },
            }
        )
        self.assertFalse(allowed["result"].get("isError", False))
        rid = allowed["result"]["structuredContent"]["run_id"]
        self.assertTrue(rid)
        mgr.wait_stage(rid, wait_sec=5.0)

        # Persists across a fresh TraceStore instance on the same data_dir
        store2 = TraceStore(self.data_dir)
        self.assertEqual(store2.load_settings()["subagent_trigger_mode"], "manual")

        # Switching back to auto removes manual block
        mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 105,
                "method": "tools/call",
                "params": {
                    "name": "forge_app_user_action",
                    "arguments": {
                        "action": "set_plugin_settings",
                        "subagent_trigger_mode": "auto",
                    },
                },
            }
        )
        self.assertIn("`auto`", rule_path.read_text(encoding="utf-8"))
        auto_ok = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 106,
                "method": "tools/call",
                "params": {
                    "name": "forge_create_run",
                    "arguments": {"title": "Auto Mode Run", "cwd": str(self.work_dir)},
                },
            }
        )
        self.assertFalse(auto_ok["result"].get("isError", False))

    def test_isolated_workspaces_share_and_branch_lifecycle(self) -> None:
        # Prepare a real git repo with an existing uncommitted parent edit
        repo = Path(self.tmp.name) / "ws_repo"
        repo.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
        (repo / "base.txt").write_text("base v1\n", encoding="utf-8")
        (repo / "dirty.txt").write_text("dirty v1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)
        # Uncommitted edit in parent repo
        (repo / "dirty.txt").write_text("parent uncommitted edit\n", encoding="utf-8")

        mcp = CodexForgeMcpServer(self.manager, ROOT / "ui" / "dist" / "app.html")

        # 1. `share` workspace (git worktree sharing parent repo storage)
        share_run = self.manager.create_run(title="Share Worker", cwd=str(repo), workspace="share")
        self.assertEqual(share_run["workspace_mode"], "share")
        self.assertEqual(share_run["workspace_backend"], "worktree")
        share_dir = Path(share_run["cwd"])
        self.assertTrue(share_dir.is_dir())
        self.assertNotEqual(share_dir.resolve(), repo.resolve())
        # Dirty parent state was mirrored into isolated worktree
        self.assertEqual((share_dir / "dirty.txt").read_text(encoding="utf-8"), "parent uncommitted edit\n")

        # Worker edits base.txt and adds new_file.txt inside isolated worktree
        (share_dir / "base.txt").write_text("base v2 from share\n", encoding="utf-8")
        (share_dir / "new_file.txt").write_text("hello from share\n", encoding="utf-8")
        # Parent repo is untouched!
        self.assertEqual((repo / "base.txt").read_text(encoding="utf-8"), "base v1\n")
        self.assertFalse((repo / "new_file.txt").exists())

        # status & diff report ONLY worker's net delta (NOT parent's dirty.txt)
        st_resp = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 501, "method": "tools/call", "params": {"name": "forge_workspace", "arguments": {"run_id": share_run["run_id"], "action": "status"}}}
        )
        changed_paths = {c["path"] for c in st_resp["result"]["structuredContent"]["changed_files"]}
        self.assertEqual(changed_paths, {"base.txt", "new_file.txt"})

        diff_resp = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 502, "method": "tools/call", "params": {"name": "forge_workspace", "arguments": {"run_id": share_run["run_id"], "action": "diff"}}}
        )
        self.assertIn("base v2 from share", diff_resp["result"]["structuredContent"]["diff"])

        # apply integrates net edits into parent repo cleanly
        apply_resp = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 503, "method": "tools/call", "params": {"name": "forge_workspace", "arguments": {"run_id": share_run["run_id"], "action": "apply"}}}
        )
        self.assertTrue(apply_resp["result"]["structuredContent"]["ok"])
        self.assertEqual((repo / "base.txt").read_text(encoding="utf-8"), "base v2 from share\n")
        self.assertEqual((repo / "new_file.txt").read_text(encoding="utf-8"), "hello from share\n")
        self.assertEqual((repo / "dirty.txt").read_text(encoding="utf-8"), "parent uncommitted edit\n")

        # cleanup removes the worktree cleanly
        clean_resp = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 504, "method": "tools/call", "params": {"name": "forge_workspace", "arguments": {"run_id": share_run["run_id"], "action": "cleanup"}}}
        )
        self.assertTrue(clean_resp["result"]["structuredContent"]["cleaned"])
        self.assertFalse(share_dir.exists())

        # 2. `branch` workspace (standalone clone on dedicated branch codex-forge/<run_id>)
        branch_run = self.manager.create_run(title="Branch Worker", cwd=str(repo), workspace="branch")
        self.assertEqual(branch_run["workspace_mode"], "branch")
        self.assertEqual(branch_run["workspace_backend"], "clone")
        self.assertTrue(branch_run["workspace_branch"].startswith("codex-forge/"))
        branch_dir = Path(branch_run["cwd"])
        self.assertTrue((branch_dir / ".git").is_dir())
        (branch_dir / "branch_only.txt").write_text("from branch\n", encoding="utf-8")
        self.assertFalse((repo / "branch_only.txt").exists())
        self.manager.manage_workspace(branch_run["run_id"], "apply")
        self.assertEqual((repo / "branch_only.txt").read_text(encoding="utf-8"), "from branch\n")
        self.manager.manage_workspace(branch_run["run_id"], "cleanup")
        self.assertFalse(branch_dir.exists())

    def test_manual_panel_restores_parent_workspace_and_isolates_sibling_chats(self) -> None:
        root = self.data_dir
        nested = self.work_dir / "nested"
        nested.mkdir()
        first = self.manager.create_run("First", str(nested), conversation_id="parent-one")
        second = self.manager.create_run("Second", str(self.work_dir), conversation_id="parent-two")
        self.manager.create_run("Unrelated", str(root), conversation_id="parent-other")
        database = sqlite3.connect(root / "conversation_summaries.db")
        try:
            database.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, workspace_uris TEXT)")
            database.execute("INSERT INTO conversation_summaries VALUES (?, ?)",
                             ("parent-one", json.dumps([self.work_dir.as_uri()])))
            database.commit()
        finally:
            database.close()
        server = CodexForgeMcpServer(self.manager, ROOT / "ui/dist/app.html")
        with patch.object(self.manager, "_host_root", return_value=root), \
                patch.dict(os.environ, {"ANTIGRAVITY_CONVERSATION_ID": ""}), \
                patch("server.run_manager.active_conversation", return_value="parent-one") as active:
            state = server._call_tool("forge_open_panel", {})["structuredContent"]
            self.assertEqual(state["run"]["run_id"], first["run_id"])
            self.assertEqual(Path(state["workspace_cwd"]), self.work_dir)
            self.assertEqual(Path(state["run"]["cwd"]), nested)
            self.assertEqual([item["run_id"] for item in state["runs"]], [first["run_id"]])
            active.return_value = ""
            empty = server._call_tool("forge_open_panel", {})["structuredContent"]
            self.assertFalse(empty["has_run"])
            self.assertFalse(empty["runs"])
            self.assertFalse(empty["workspace_cwd"])
            browse = {"conversation_id": empty["conversation_id"], "workspace_cwd": str(self.work_dir),
                      "browse_workspace": True, "include_runs": True}
            history = server._call_tool("forge_app_state", browse)["structuredContent"]
            self.assertFalse(history["has_run"])
            self.assertEqual({item["run_id"] for item in history["runs"]}, {first["run_id"], second["run_id"]})
            browse["conversation_id"] = "parent-one"
            scoped = server._call_tool("forge_app_state", browse)["structuredContent"]
            self.assertEqual([item["run_id"] for item in scoped["runs"]], [first["run_id"]])

    def test_inline_session_link_opens_exact_run_and_checks_ownership(self) -> None:
        server = CodexForgeMcpServer(self.manager, ROOT / "ui/dist/app.html")
        run = self.manager.create_run("Target", str(self.work_dir), conversation_id="parent-one")
        self.manager.create_run("Newer", str(self.work_dir), conversation_id="parent-one")
        rid = run["run_id"]
        args = {"action": "open_run", "run_id": rid, "conversation_id": "parent-one"}
        result = server._call_tool("forge_app_user_action", args)["structuredContent"]
        link = self.store.run_dir(rid) / f"{rid}.codexforge"
        self.assertEqual(result["uri"], link.as_uri())
        self.assertEqual(link.read_bytes(), b"")
        request = {"file": {"name": link.name, "resourceUri": f"antigravity-file://viewer/{link.name}"}}
        panel = server._call_tool("forge_app_view_run", request)["structuredContent"]
        self.assertEqual((panel["view_mode"], panel["run_id"], panel["conversation_id"]), ("panel", rid, "parent-one"))
        with self.assertRaises(PermissionError):
            server._call_tool("forge_app_view_run", request, {"conversationId": "parent-two"})
        self.store.update_meta(rid, lambda meta: meta.update(archived=True))
        with self.assertRaises(PermissionError):
            server._call_tool("forge_app_view_run", request)

    def test_focus_run_wakes_panel_and_sets_default_resolution(self) -> None:
        r1 = self.manager.create_run(title="First Run", cwd=str(self.work_dir))
        r2 = self.manager.create_run(title="Second Run", cwd=str(self.work_dir))
        mcp = CodexForgeMcpServer(self.manager, ROOT / "ui" / "dist" / "app.html")

        # Panel polls on r2 (marks panel active)
        snap0 = self.manager.get_app_state(run_id=r2["run_id"], since_seq=0, lite=False)
        seq0 = snap0["focus_seq"]

        # Clicking inline card for r1 calls focus_run
        focus_resp = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 601,
                "method": "tools/call",
                "params": {
                    "name": "forge_app_user_action",
                    "arguments": {"action": "focus_run", "run_id": r1["run_id"]},
                },
            }
        )
        sc = focus_resp["result"]["structuredContent"]
        self.assertTrue(sc["ok"])
        self.assertTrue(sc["panel_active"])
        self.assertGreater(sc["focus_seq"], seq0)

        # Empty resolve_run_id now resolves directly to focused r1
        self.assertEqual(self.manager.resolve_run_id(""), r1["run_id"])
        snap1 = self.manager.get_app_state(run_id=r2["run_id"], since_seq=0, lite=False)
        self.assertEqual(snap1["focused_run_id"], r1["run_id"])
        self.assertEqual(snap1["focus_seq"], sc["focus_seq"])

    def test_conversation_isolation_and_parent_archive_sync(self) -> None:
        from server.conversation_sync import stamp_run_conversation_id

        archived_map: dict[str, bool] = {"conv-A": False, "conv-B": False, "conv-C": False}
        self.manager.set_archive_query_fn(lambda cid: archived_map.get(cid))

        mcp = CodexForgeMcpServer(self.manager, ROOT / "ui" / "dist" / "app.html")
        r_a1 = self.manager.create_run(title="Conv A Run 1", cwd=str(self.work_dir), conversation_id="conv-A")
        r_a2 = self.manager.create_run(title="Conv A Run 2", cwd=str(self.work_dir), conversation_id="conv-A")
        r_b1 = self.manager.create_run(title="Conv B Run 1", cwd=str(self.work_dir), conversation_id="conv-B")

        # 1. Conv A panel sees ONLY Conv A runs; Conv B sees ONLY Conv B runs
        open_a = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 701, "method": "tools/call", "params": {"name": "forge_open_panel", "arguments": {"conversation_id": "conv-A"}}}
        )
        runs_a = {x["run_id"] for x in open_a["result"]["structuredContent"]["runs"]}
        self.assertEqual(runs_a, {r_a1["run_id"], r_a2["run_id"]})

        open_b = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 702, "method": "tools/call", "params": {"name": "forge_open_panel", "arguments": {"conversation_id": "conv-B"}}}
        )
        runs_b = {x["run_id"] for x in open_b["result"]["structuredContent"]["runs"]}
        self.assertEqual(runs_b, {r_b1["run_id"]})

        # 2. Unbound fresh panel (`forge_open_panel({})`) leaks ZERO runs from Conv A or Conv B
        open_empty = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 703, "method": "tools/call", "params": {"name": "forge_open_panel", "arguments": {}}}
        )
        sc_empty = open_empty["result"]["structuredContent"]
        self.assertFalse(sc_empty["has_run"])
        self.assertEqual(sc_empty["runs"], [])
        self.assertTrue(sc_empty["conversation_id"].startswith("panel-"))

        # 3. Cross-conversation access is strictly blocked (open_panel, focus_run, invoke, search_trace)
        for req_id, tool_name, tool_args in [
            (704, "forge_open_panel", {"run_id": r_a1["run_id"], "conversation_id": "conv-B"}),
            (705, "forge_app_user_action", {"action": "focus_run", "run_id": r_a1["run_id"], "conversation_id": "conv-B"}),
            (706, "forge_invoke", {"run_id": r_a1["run_id"], "prompt": "hijack", "conversation_id": "conv-B"}),
            (707, "forge_search_trace", {"run_id": r_a1["run_id"], "conversation_id": "conv-B"}),
            (708, "forge_open_panel", {"run_id": r_a1["run_id"], "conversation_id": sc_empty["conversation_id"]}),
        ]:
            resp = mcp.handle_message(
                {"jsonrpc": "2.0", "id": req_id, "method": "tools/call", "params": {"name": tool_name, "arguments": tool_args}}
            )
            self.assertTrue(resp["result"].get("isError"), f"{tool_name} should block cross-conversation access")

        # 4. Per-conversation focus_run does not leak across conversations
        mcp.handle_message(
            {"jsonrpc": "2.0", "id": 709, "method": "tools/call", "params": {"name": "forge_app_user_action", "arguments": {"action": "focus_run", "run_id": r_a1["run_id"], "conversation_id": "conv-A"}}}
        )
        st_a = self.manager.get_app_state(run_id=r_a2["run_id"], conversation_id="conv-A")
        st_b = self.manager.get_app_state(run_id=r_b1["run_id"], conversation_id="conv-B")
        self.assertEqual(st_a["focused_run_id"], r_a1["run_id"])
        self.assertEqual(st_b["focused_run_id"], "")

        # 5. Parent conversation archived -> bound Codex runs auto-archive & cannot be opened; Conv B unaffected
        if self.manager._archive_sync_thread is not None and self.manager._archive_sync_thread.is_alive():
            self.manager._archive_sync_thread.join(timeout=2.0)
        archived_map["conv-A"] = True
        changed = self.manager.sync_archive_states(force=True)
        self.assertTrue(changed.get(r_a1["run_id"]))
        self.assertTrue(changed.get(r_a2["run_id"]))
        self.assertNotIn(r_b1["run_id"], changed)

        # Conv A panel now sees 0 active runs; opening r_a1 is blocked as archived
        open_a_arch = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 710, "method": "tools/call", "params": {"name": "forge_open_panel", "arguments": {"conversation_id": "conv-A"}}}
        )
        self.assertFalse(open_a_arch["result"]["structuredContent"]["has_run"])
        self.assertEqual(open_a_arch["result"]["structuredContent"]["runs"], [])
        blocked_arch = mcp.handle_message(
            {"jsonrpc": "2.0", "id": 711, "method": "tools/call", "params": {"name": "forge_open_panel", "arguments": {"run_id": r_a1["run_id"], "conversation_id": "conv-A"}}}
        )
        self.assertTrue(blocked_arch["result"].get("isError"))

        # Unarchiving parent conversation restores the Codex runs automatically
        archived_map["conv-A"] = False
        restored = self.manager.sync_archive_states(force=True)
        self.assertIs(restored.get(r_a1["run_id"]), False)
        self.assertFalse(self.manager.get_run(r_a1["run_id"])["archived"])

        # 6. External disk stamp (like wait_run.py) is picked up via TraceStore mtime cache
        r_unstamped = self.manager.create_run(title="Unstamped", cwd=str(self.work_dir))
        self.assertEqual(self.manager.get_run(r_unstamped["run_id"])["conversation_id"], "")
        self.assertTrue(stamp_run_conversation_id(self.data_dir, r_unstamped["run_id"], "conv-C"))
        self.assertEqual(self.manager.get_run(r_unstamped["run_id"])["conversation_id"], "conv-C")

    def test_context_window_uses_last_turn_usage_and_integer_thought_labels(self) -> None:
        """Context window must track per-turn `tokenUsage.last` (not cumulative `total`),
        preserve cumulative totals separately, and format reasoning summaries in whole seconds."""
        self.manager.set_archive_query_fn(lambda cid: False)
        run = self.manager.create_run(title="Context & Thoughts", cwd=str(self.work_dir), conversation_id="conv-ctx")
        rid = run["run_id"]
        tid = "thr-ctx-test"
        self.store.update_meta(rid, lambda m: m.__setitem__("thread_id", tid))
        self.manager._thread_to_run[tid] = rid

        # Simulate real Codex notification with huge cumulative total (5.8M) vs 183k actual context window
        self.manager.handle_notification(
            "thread/tokenUsage/updated",
            {
                "threadId": tid,
                "tokenUsage": {
                    "total": {
                        "inputTokens": 5746154,
                        "cachedInputTokens": 4027967,
                        "outputTokens": 103799,
                        "reasoningOutputTokens": 49715,
                        "totalTokens": 5849953,
                    },
                    "last": {
                        "inputTokens": 182714,
                        "cachedInputTokens": 159830,
                        "outputTokens": 413,
                        "reasoningOutputTokens": 0,
                        "totalTokens": 183127,
                    },
                    "modelContextWindow": 380000,
                },
            },
        )
        tu = self.manager.get_run(rid)["token_usage"]
        self.assertEqual(tu["source"], "last")
        self.assertEqual(tu["total_tokens"], 183127)
        self.assertEqual(tu["context_used_tokens"], 183127)
        self.assertEqual(tu["cached_input_tokens"], 159830)
        self.assertEqual(tu["context_window"], 380000)
        self.assertEqual(tu["cumulative_total_tokens"], 5849953)

        # Transient zero-last heartbeat must NOT wipe valid per-turn context counts or context_window
        self.manager.handle_notification(
            "thread/tokenUsage/updated",
            {
                "threadId": tid,
                "tokenUsage": {
                    "last": {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0},
                    "total": {"inputTokens": 5928938, "outputTokens": 104299, "totalTokens": 6033237},
                },
            },
        )
        tu2 = self.manager.get_run(rid)["token_usage"]
        self.assertEqual(tu2["total_tokens"], 183127)
        self.assertEqual(tu2["context_window"], 380000)
        self.assertEqual(tu2["cumulative_total_tokens"], 6033237)

        # Post-compaction drop in `last` must reflect immediately
        self.manager.handle_notification(
            "thread/tokenUsage/updated",
            {
                "threadId": tid,
                "tokenUsage": {
                    "last": {"inputTokens": 24000, "cachedInputTokens": 12000, "outputTokens": 300, "totalTokens": 24300},
                    "total": {"inputTokens": 5952938, "outputTokens": 104599, "totalTokens": 6057537},
                    "modelContextWindow": 380000,
                },
            },
        )
        tu3 = self.manager.get_run(rid)["token_usage"]
        self.assertEqual(tu3["total_tokens"], 24300)
        self.assertEqual(tu3["cached_input_tokens"], 12000)

        # Reasoning completion labels must use whole seconds/minutes, never `0.1s`
        base_ms = 1796742000000
        for idx, dur_ms in enumerate([120, 10400, 125000, 0]):
            item_id = f"rs-{idx}"
            self.manager.handle_notification(
                "item/started",
                {"threadId": tid, "startedAtMs": base_ms, "item": {"type": "reasoning", "id": item_id}},
            )
            self.manager.handle_notification(
                "item/completed",
                {
                    "threadId": tid,
                    "completedAtMs": base_ms + dur_ms,
                    "item": {"type": "reasoning", "id": item_id, "summary": [f"**Seg {idx}**"]},
                },
            )
        r_events = [e for e in self.store.load_events(rid) if e["kind"] == "reasoning"]
        summaries = [e["summary"] for e in r_events]
        self.assertEqual(summaries, ["Thought for 1s", "Thought for 10s", "Thought for 2m", "Thought"])
        for s in summaries:
            self.assertNotIn(".", s)

        # Transient reconnect (`willRetry: true`) updates ephemeral active_focus without persisting permanent error banners
        self.manager.handle_notification(
            "error",
            {"threadId": tid, "willRetry": True, "error": {"message": "Reconnecting... 1/5"}},
        )
        self.assertEqual(self.manager.get_run(rid)["active_focus"], "Reconnecting... 1/5")
        err_events = [e for e in self.store.load_events(rid) if e["kind"] == "error"]
        self.assertEqual(err_events, [])

        # Subsequent normal notification replaces ephemeral reconnect focus cleanly
        self.manager.handle_notification(
            "item/started",
            {"threadId": tid, "item": {"type": "reasoning", "id": "rs-after-reconnect"}},
        )
        self.assertEqual(self.manager.get_run(rid)["active_focus"], "Thinking…")

        # Terminal non-retryable error (`willRetry: false`) IS persisted
        self.manager.handle_notification(
            "error",
            {"threadId": tid, "willRetry": False, "error": {"message": "Fatal API failure"}},
        )
        err_events2 = [e for e in self.store.load_events(rid) if e["kind"] == "error"]
        self.assertEqual(len(err_events2), 1)
        self.assertFalse(err_events2[0]["payload"]["will_retry"])

    def test_v0113_strict_panel_scope_async_archive_receipt_dedup_and_rollout_backfill(self) -> None:
        """Verify v0.1.13 fixes:
        1. Unscoped panel `forge_app_state` never leaks other conversations' runs.
        2. `sync_archive_states(force=False)` never blocks `get_app_state` on slow HTTP.
        3. `build_verification_receipt` deduplicates abs/rel paths and ignores cleaned temp scripts.
        4. Legacy cumulative `token_usage` self-heals from local Codex rollout JSONL.
        """
        # 1. Slow archive query must NEVER block get_app_state
        def _slow_archive(_cid: str) -> Optional[bool]:
            time.sleep(0.8)
            return False

        self.manager.set_archive_query_fn(_slow_archive)
        r_other = self.manager.create_run(title="Other Conv", cwd=str(self.work_dir), conversation_id="conv-other")
        mcp = CodexForgeMcpServer(self.manager, ROOT / "ui" / "dist" / "app.html")

        t0 = time.perf_counter()
        resp = mcp.handle_message(
            {
                "jsonrpc": "2.0",
                "id": 801,
                "method": "tools/call",
                "params": {
                    "name": "forge_app_state",
                    "arguments": {"run_id": "", "include_runs": True, "lite": False},
                },
            }
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        sc = resp["result"]["structuredContent"]
        self.assertLess(elapsed_ms, 400.0, f"get_app_state blocked on archive sync ({elapsed_ms:.1f}ms)")
        self.assertFalse(sc["has_run"])
        self.assertEqual(sc["runs"], [])
        self.assertTrue(sc["conversation_id"].startswith("panel-"))

        # 2. Receipt deduplicates abs + rel paths and marks cleaned temp dot-scripts as deleted (no false missing_on_disk)
        pkg_file = self.work_dir / "pkg" / "index.json"
        pkg_file.parent.mkdir(parents=True, exist_ok=True)
        pkg_file.write_text('{"ok": true}\n', encoding="utf-8")
        rid = r_other["run_id"]
        self.store.save_diffs(
            rid,
            "stage-1",
            1,
            [
                {"path": "pkg/index.json", "kind": "update", "added": 1, "removed": 0, "diff": "+{}\n"},
                {"path": "pkg/.stage4-art.py", "kind": "add", "added": 10, "removed": 0, "diff": "+print(1)\n"},
            ],
        )
        self.store.append_event(
            rid,
            "stage-1",
            1,
            "file_change",
            "Edited 2 files",
            {
                "changes": [
                    {"path": str(pkg_file.resolve()), "kind": "update", "added": 1, "removed": 0},
                    {"path": str((self.work_dir / "pkg" / ".stage4-art.py").resolve()), "kind": "add", "added": 10, "removed": 0},
                ]
            },
        )
        self.store.append_event(
            rid,
            "stage-1",
            1,
            "command",
            "Ran Remove-Item pkg/.stage4-art.py",
            {"command": "Remove-Item pkg/.stage4-art.py", "exit_code": 0, "output": ""},
        )
        receipt = self.store.build_verification_receipt(rid, "stage-1", 1, str(self.work_dir))
        paths = [f["path"] for f in receipt["files_touched"]]
        self.assertEqual(paths, ["pkg/.stage4-art.py", "pkg/index.json"])
        self.assertEqual(receipt["missing_files"], [])
        by_path = {f["path"]: f for f in receipt["files_touched"]}
        self.assertEqual(by_path["pkg/.stage4-art.py"]["kind"], "delete")
        self.assertIsNone(by_path["pkg/.stage4-art.py"]["anomaly"])

        # 3. Legacy cumulative token_usage backfills accurate per-turn `last` from local Codex rollout JSONL
        fake_codex_home = Path(self.tmp.name) / "fake_codex_home"
        rollout_dir = fake_codex_home / "sessions" / "2026" / "12" / "08"
        rollout_dir.mkdir(parents=True, exist_ok=True)
        fake_tid = "01a2562d-test-backfill-0001"
        rollout_file = rollout_dir / f"rollout-2026-12-08T23-02-05-{fake_tid}.jsonl"
        rollout_file.write_text(
            json.dumps(
                {
                    "type": "event_msg",
                    "payload": {
                        "type": "token_count",
                        "info": {
                            "total_token_usage": {
                                "input_tokens": 24000000,
                                "cached_input_tokens": 19000000,
                                "output_tokens": 200000,
                                "reasoning_output_tokens": 70000,
                                "total_tokens": 24200000,
                            },
                            "last_token_usage": {
                                "input_tokens": 120000,
                                "cached_input_tokens": 90000,
                                "output_tokens": 400,
                                "reasoning_output_tokens": 0,
                                "total_tokens": 120400,
                            },
                            "model_context_window": 380000,
                        },
                    },
                }
            )
            + "\n",
            encoding="utf-8",
        )
        self.store.update_meta(
            rid,
            lambda m: (
                m.__setitem__("thread_id", fake_tid),
                m.__setitem__(
                    "token_usage",
                    {"input_tokens": 24000000, "output_tokens": 200000, "total_tokens": 24200000, "context_window": 380000},
                ),
            ),
        )
        old_home = os.environ.get("CODEX_HOME")
        os.environ["CODEX_HOME"] = str(fake_codex_home)
        try:
            self.manager._rollout_backfill_checked.discard(rid)
            st_healed = self.manager.get_app_state(run_id=rid, conversation_id="conv-other")
            tu_healed = st_healed["run"]["token_usage"]
            self.assertEqual(tu_healed["source"], "last")
            self.assertEqual(tu_healed["context_used_tokens"], 120400)
            self.assertEqual(tu_healed["cached_input_tokens"], 90000)
            self.assertEqual(tu_healed["context_window"], 380000)
            self.assertEqual(tu_healed["cumulative_total_tokens"], 24200000)
        finally:
            if old_home is None:
                os.environ.pop("CODEX_HOME", None)
            else:
                os.environ["CODEX_HOME"] = old_home

    def test_v0114_step_transcript_parent_handoff_trimmed_tools_and_clean_clues(self) -> None:
        from server.conversation_sync import build_parent_steps_context
        from server.trace_store import clean_command_display
        from server.wait_run import format_receipt_markdown, wait_for_run_round

        # 1. Trimmed MCP tools/list exposes only the 6 lean native tools (no redundant trace/run_stage schemas)
        ui_html = ROOT / "ui" / "dist" / "app.html"
        mcp = CodexForgeMcpServer(self.manager, ui_html)
        tools_resp = mcp.handle_message({"jsonrpc": "2.0", "id": 801, "method": "tools/list", "params": {}})
        tools = {t["name"]: t for t in tools_resp["result"]["tools"]}
        model_tools = {name for name, t in tools.items() if (t.get("_meta") or {}).get("ui", {}).get("visibility") != ["app"]}
        self.assertEqual(
            model_tools,
            {"forge_invoke", "forge_open_panel", "forge_steer", "forge_workspace", "forge_create_run", "forge_record_review"},
        )
        self.assertIn("parent_steps", tools["forge_invoke"]["inputSchema"]["properties"])
        self.assertIn("stage_id", tools["forge_invoke"]["inputSchema"]["properties"])

        # 2. Shell wrapper stripping for readable command summaries & transcripts
        raw_pwsh = '"C:\\Users\\30959\\AppData\\Local\\Microsoft\\WindowsApps\\pwsh.exe" -Command "npm test -- --run"'
        self.assertEqual(clean_command_display(raw_pwsh), "npm test -- --run")

        # 3. Parent Antigravity step x~xxx context handoff (safe & path-traversal guarded)
        fake_brain = Path(self.tmp.name) / "fake_brain"
        conv_logs = fake_brain / "conv-parent-1" / ".system_generated" / "logs"
        conv_logs.mkdir(parents=True, exist_ok=True)
        (conv_logs / "transcript.jsonl").write_text(
            "\n".join(
                [
                    json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>\nBuild vertical follow-up chips, NO settings page\n</USER_REQUEST>"}),
                    json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "tool_calls": [{"name": "read_file", "args": {"Path": "src/client/index.tsx"}}], "response": "Inspected turnTail slot and confirmed vertical flex layout."}),
                    json.dumps({"step_index": 2, "type": "GENERIC", "content": "ok"}),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        ctx_block = build_parent_steps_context("conv-parent-1", "0-1", brain_dir=fake_brain)
        self.assertIn('<parent_conversation_context conversation_id="conv-parent-1" steps="0..1">', ctx_block)
        self.assertIn("Build vertical follow-up chips, NO settings page", ctx_block)
        self.assertIn("src/client/index.tsx", ctx_block)
        self.assertIn("vertical flex layout", ctx_block)
        # Path traversal rejected
        self.assertEqual(build_parent_steps_context("../escape", "0-1", brain_dir=fake_brain), "")

        # 4. Compact 1-line-per-step transcript.jsonl + zero false-positive suspicious_clues
        run = self.manager.create_run("Clean Receipt", str(self.work_dir), "Goal", ["S1"], conversation_id="conv-parent-1")
        rid = run["run_id"]
        src_file = self.work_dir / "app.tsx"
        src_file.write_text("export const x = 'placeholder';\n", encoding="utf-8")

        # Exit-0 Get-Content reading code containing error/placeholder/fallback/failed -> MUST yield 0 bogus clues!
        self.store.append_event(
            rid,
            "stage-1",
            1,
            "command",
            f"Ran {raw_pwsh[:40]}",
            {
                "command": '"C:\\Windows\\pwsh.exe" -Command "Get-Content app.tsx"',
                "exit_code": 0,
                "output": "const [error, setError] = useState(''); placeholder={t('x')} fallback failed " + ("z" * 400),
            },
            status="completed",
        )
        # Non-zero test command -> MUST be caught in failed_commands & suspicious_clues
        self.store.append_event(
            rid,
            "stage-1",
            1,
            "command",
            "Ran npm test",
            {
                "command": '"C:\\Windows\\pwsh.exe" -Command "npm test"',
                "exit_code": 1,
                "output": "AssertionError: expected 3 suggestions, received 1",
            },
            status="failed",
        )
        # Repeated transient network reconnect errors -> collapsed cleanly in compact markdown
        for idx in range(1, 4):
            self.store.append_event(
                rid, "stage-1", 1, "error", f"Retrying after error: Reconnecting... {idx}/5",
                {"message": f"Reconnecting... {idx}/5"}, status="failed",
            )
        # Added diff with real TODO -> caught; normal `fallback`/`error` in diff -> ignored
        self.store.save_diffs(
            rid, "stage-1", 1,
            [{"path": "app.tsx", "kind": "update", "diff": "+const fallback = true;\n+// TODO: wire real handler\n"}],
        )
        self.store.append_event(
            rid, "stage-1", 1, "file_change", "Edited app.tsx",
            {"changes": [{"path": "app.tsx", "kind": "update", "added": 2, "removed": 0}]},
            status="completed",
        )

        # Verify 1-line-per-step transcript.jsonl alignment & truncation marker
        tp = self.store.transcript_path(rid)
        self.assertTrue(tp.is_file())
        tlines = [json.loads(ln) for ln in tp.read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertEqual([row["step"] for row in tlines], list(range(1, len(tlines) + 1)))
        self.assertEqual(tlines[0]["cmd"], "Get-Content app.tsx")
        self.assertIn("output", tlines[0].get("truncated_fields") or [])

        # Verify receipt: zero false positives from step 1, catches step 2 AssertionError + step 6 TODO
        receipt = self.store.build_verification_receipt(rid, "stage-1", 1, str(self.work_dir))
        self.assertEqual(receipt["step_start"], 1)
        self.assertEqual(receipt["step_end"], len(tlines))
        self.assertEqual(receipt["step_range"], f"1..{len(tlines)}")
        self.assertEqual(receipt["transcript_path"], str(tp))
        clue_steps = {c["step"] for c in receipt["suspicious_clues"]}
        self.assertNotIn(1, clue_steps)  # Exit-0 Get-Content NEVER triggers bogus clues!
        self.assertIn(2, clue_steps)     # Failed npm test caught
        self.assertIn(6, clue_steps)     # Real TODO in diff caught
        self.assertEqual(receipt["failed_commands"][0]["command"], "npm test")

        # Verify compact formatted receipt includes transcript path, step range, and collapsed reconnects
        md = format_receipt_markdown(receipt, thread_id="thr-1", stage_status="completed")
        self.assertIn(f"steps=1..{len(tlines)}", md)
        self.assertIn(f"transcript: {tp}", md)
        self.assertIn("transient network reconnects: ×3", md)
        self.assertLess(len(md), 3500)

        # 5. Live progress callback in wait_for_run_round works cleanly
        progress_seen: list[str] = []
        self.store.append_event(rid, "stage-1", 1, "receipt", "Turn completed", receipt, status="completed")
        out_wait = wait_for_run_round(
            self.store.data_dir, rid, "stage-1", 1, poll_sec=0.05, progress_interval_sec=0.01, on_progress=progress_seen.append
        )
        self.assertIn("[Verification Receipt]", out_wait)
        self.assertIn("transcript:", out_wait)

    def test_v0115_p0_reliability_payload_diet_and_codex_v2_features(self) -> None:
        from server.conversation_sync import sync_runs_archive_on_disk
        from server.wait_run import wait_for_run_round

        # Track developer_instructions, fork, compact, images on mock client
        dev_inst_seen: list[str] = []
        forked_from: list[str] = []
        compacted_threads: list[str] = []
        images_seen: list[list[str]] = []

        orig_start = self.client.thread_start
        def _wrapped_start(*args, **kwargs):
            if kwargs.get("developer_instructions"):
                dev_inst_seen.append(kwargs["developer_instructions"])
            kwargs.pop("developer_instructions", None)
            return orig_start(*args, **kwargs)
        self.client.thread_start = _wrapped_start  # type: ignore[method-assign]

        def _fake_fork(thread_id, **kwargs):
            forked_from.append(thread_id)
            return {"thread_id": f"{thread_id}-fork1", "model": kwargs.get("model") or "gpt-5.4"}
        self.client.thread_fork = _fake_fork  # type: ignore[attr-defined]

        def _fake_compact(thread_id):
            compacted_threads.append(thread_id)
            return {"ok": True}
        self.client.thread_compact_start = _fake_compact  # type: ignore[attr-defined]

        orig_turn_start = self.client.turn_start
        def _wrapped_turn_start(*args, **kwargs):
            if kwargs.get("images"):
                images_seen.append(list(kwargs["images"]))
            kwargs.pop("images", None)
            return orig_turn_start(*args, **kwargs)
        self.client.turn_start = _wrapped_turn_start  # type: ignore[method-assign]

        # 1. Busy-turn forge_invoke auto-steers instead of silently dropping the 2nd prompt
        self.client.turn_delay_sec = 0.4
        r1 = self.manager.invoke_subagent("Turn 1 work", cwd=str(self.work_dir), conversation_id="conv-15")
        rid = r1["run_id"]
        time.sleep(0.08)
        r2 = self.manager.invoke_subagent("Course correct now", run_id=rid, conversation_id="conv-15")
        self.assertEqual(r2["status"], "steered")
        self.assertTrue(r2.get("steered"))
        self.assertTrue(any("Course correct now" in str(s) for s in self.client.steers))
        self.assertTrue(dev_inst_seen)
        self.assertIn("YAGNI", dev_inst_seen[0])
        wait_for_run_round(self.store.data_dir, rid, "stage-1", 1, poll_sec=0.02)

        # 2. Non-sticky per-turn reasoning_effort + multimodal images
        img_file = self.work_dir / "ui.png"
        img_file.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.client.turn_delay_sec = 0.03
        self.manager.update_run_config(rid, reasoning_effort="medium")
        rh = self.manager.invoke_subagent(
            "Hard debug with image", run_id=rid, conversation_id="conv-15", reasoning_effort="high", images=[str(img_file)]
        )
        wait_for_run_round(self.store.data_dir, rid, "stage-1", rh["round"], poll_sec=0.02)
        self.assertEqual(self.manager.get_run(rid)["reasoning_effort"], "medium")  # NOT overwritten to 'high'!
        self.assertEqual(images_seen[-1], [str(img_file)])

        # 3. Role preset ('explorer' -> read-only + medium), fork_from_run_id, compact & list
        rf = self.manager.invoke_subagent(
            "Inspect bug branch", cwd=str(self.work_dir), conversation_id="conv-15",
            role="explorer", fork_from_run_id=rid,
        )
        fork_rid = rf["run_id"]
        wait_for_run_round(self.store.data_dir, fork_rid, "stage-1", 1, poll_sec=0.02)
        fmeta = self.manager.get_run(fork_rid)
        self.assertEqual(fmeta["sandbox"], "read-only")
        self.assertEqual(fmeta["reasoning_effort"], "medium")
        self.assertTrue(forked_from)

        comp_res = self.manager.steer(rid, action="compact", conversation_id="conv-15")
        self.assertTrue(comp_res["ok"])
        self.assertTrue(compacted_threads)

        list_res = self.manager.steer("", action="list", conversation_id="conv-15")
        self.assertTrue(list_res["ok"])
        self.assertGreaterEqual(len(list_res["subagents"]), 2)

        # 4. Payload diet: lite=True returns empty events/live_items; full truncates >1200-char cmd output
        self.store.append_event(rid, "stage-1", 1, "command", "Big cmd", {"command": "echo hi", "exit_code": 0, "output": "x" * 5000})
        st_lite = self.manager.get_app_state(run_id=rid, since_seq=0, lite=True, conversation_id="conv-15")
        self.assertEqual(st_lite["events"], [])
        self.assertEqual(st_lite["live_items"], [])
        st_full = self.manager.get_app_state(run_id=rid, since_seq=0, lite=False, conversation_id="conv-15")
        big_evs = [e for e in st_full["events"] if e.get("summary") == "Big cmd"]
        self.assertTrue(big_evs and big_evs[0]["payload"].get("output_truncated"))
        self.assertLess(len(big_evs[0]["payload"]["output"]), 1400)

        # 5. Mid-turn codex app-server crash notification wakes waiter & marks turn failed (no hang!)
        self.client.turn_delay_sec = 5.0
        rc = self.manager.invoke_subagent("Will crash", cwd=str(self.work_dir), conversation_id="conv-15")
        crash_rid = rc["run_id"]
        time.sleep(0.05)
        # Running session MUST NOT be archived by transient archive sync
        changed_arch = sync_runs_archive_on_disk(self.store.data_dir, query_fn=lambda _c: True)
        self.assertNotIn(crash_rid, changed_arch)
        self.manager.handle_notification("codex-forge/processExited", {"returncode": -9, "message": "codex crashed"})
        crash_wait = wait_for_run_round(self.store.data_dir, crash_rid, "stage-1", 1, poll_sec=0.02)
        self.assertIn("turn_status=failed", crash_wait)
        self.assertEqual(self.manager.get_run(crash_rid)["status"], "failed")

        # 6. Codex v2 notifications: model/rerouted & thread/compacted
        tid = self.manager.get_run(rid)["thread_id"]
        self.manager.handle_notification("model/rerouted", {"threadId": tid, "toModel": "gpt-5.4-mini", "reason": "capacity"})
        self.assertEqual(self.manager.get_run(rid)["model"], "gpt-5.4-mini")
        self.manager.handle_notification("thread/compacted", {"threadId": tid})

        # 7. UTF-8 / Chinese filename fidelity in workspace="share" apply
        repo = Path(self.tmp.name) / "utf8_repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@e.com"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "T"], check=True, capture_output=True)
        (repo / "base.txt").write_text("ok\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)
        ws_run = self.manager.create_run("UTF8 WS", str(repo), "Goal", ["S1"], workspace="share", conversation_id="conv-15")
        (Path(ws_run["cwd"]) / "中文测试.txt").write_text("你好\n", encoding="utf-8")
        ap = self.manager.manage_workspace(ws_run["run_id"], action="apply", conversation_id="conv-15")
        self.assertTrue(ap["ok"])
        self.assertTrue((repo / "中文测试.txt").is_file())
        self.manager.manage_workspace(ws_run["run_id"], action="cleanup", conversation_id="conv-15")

    def test_v0116_hardening_uac_concurrency_mcp_compact_and_excerpt(self) -> None:
        from server.run_manager import _call_with_supported_kwargs
        from server.run_server import StdioMcpTransport
        from server.trace_store import format_transcript_entry
        from server.wait_run import _finalize_receipt_output, wait_for_run_round

        # 1. _call_with_supported_kwargs filters unknown kwargs WITHOUT swallowing inner TypeErrors
        def _strict_fn(a: int) -> int:
            return a + "bad"  # type: ignore[operator]

        with self.assertRaises(TypeError):
            _call_with_supported_kwargs(_strict_fn, a=1, unused_kw="ignored")

        # 2. Long-poll pool routing isolates forge_app_state(wait_ms>0) from control-plane calls
        self.assertTrue(
            StdioMcpTransport._is_blocking_long_poll(
                {"method": "tools/call", "params": {"name": "forge_app_state", "arguments": {"wait_ms": 15000}}}
            )
        )
        self.assertFalse(
            StdioMcpTransport._is_blocking_long_poll(
                {"method": "tools/call", "params": {"name": "forge_app_state", "arguments": {"wait_ms": 0}}}
            )
        )
        self.assertFalse(
            StdioMcpTransport._is_blocking_long_poll(
                {"method": "tools/call", "params": {"name": "forge_steer", "arguments": {"action": "interrupt"}}}
            )
        )

        # 3. Atomic active-turn reservation prevents concurrent run_stage double-start race
        run_meta = self.manager.create_run("Race Test", str(self.work_dir), "Goal", ["S1"], conversation_id="conv-16")
        rid = run_meta["run_id"]
        self.client.turn_delay_sec = 0.6
        barrier = threading.Barrier(2)
        results: list[dict] = []

        def _launch(idx: int) -> None:
            barrier.wait()
            res = self.manager.run_stage(rid, "stage-1", f"prompt-{idx}", wait_sec=0.0)
            results.append(res)

        t1 = threading.Thread(target=_launch, args=(1,))
        t2 = threading.Thread(target=_launch, args=(2,))
        t1.start()
        t2.start()
        t1.join(timeout=5.0)
        t2.join(timeout=5.0)
        self.assertEqual(len(results), 2)
        # Exactly one call should have incremented round to 1 and started a turn; the second steered or got busy
        wait_for_run_round(self.store.data_dir, rid, "stage-1", 1, poll_sec=0.02)
        self.assertEqual(self.manager.get_run(rid)["active_round"], 1)
        self.assertTrue(any(r.get("steered") or r.get("busy_rejected") for r in results))

        # 4. mcpToolCall uses arguments.title for focus/summary AND _compact_event_for_ui trims 100KB mcp_tool result
        tid = self.manager.get_run(rid)["thread_id"]
        self.manager._handle_item_started(
            rid,
            "stage-1",
            1,
            "turn-x",
            {
                "item": {
                    "type": "mcpToolCall",
                    "id": "call-big",
                    "server": "node_repl",
                    "tool": "js",
                    "arguments": {"title": "Reading review files", "code": "x" * 1000},
                }
            },
        )
        self.assertIn("Reading review files", self.manager.get_run(rid)["active_focus"])
        self.manager._handle_item_completed(
            rid,
            "stage-1",
            1,
            "turn-x",
            {
                "item": {
                    "type": "mcpToolCall",
                    "id": "call-big",
                    "server": "node_repl",
                    "tool": "js",
                    "arguments": {"title": "Reading review files", "code": "x" * 1000},
                    "result": {"content": [{"type": "text", "text": "A" * 100000}]},
                    "status": "completed",
                }
            },
        )
        st_full = self.manager.get_app_state(run_id=rid, since_seq=0, lite=False, conversation_id="conv-16")
        mcp_evs = [e for e in st_full["events"] if e.get("kind") == "mcp_tool"]
        self.assertEqual(len(mcp_evs), 1)
        self.assertIn("Reading review files", mcp_evs[0]["summary"])
        self.assertTrue(mcp_evs[0]["payload"].get("output_truncated"))
        self.assertLess(len(json.dumps(mcp_evs[0]["payload"])), 2600)
        tr_entry = format_transcript_entry(
            [e for e in self.store.load_events(rid) if e.get("kind") == "mcp_tool"][0]
        )
        self.assertEqual(tr_entry.get("title"), "Reading review files")
        self.assertIn("result", tr_entry.get("truncated_fields") or [])

        # 5. Receipt excerpt retains up to 2400 chars (not chopped at 500)
        long_reply = "FINDING " * 200  # 1600 chars
        self.store.append_event(rid, "stage-1", 1, "message", "Long reply", {"text": long_reply})
        rec = self.store.build_verification_receipt(rid, "stage-1", 1, str(self.work_dir))
        self.assertEqual(rec["codex_reply_excerpt"], long_reply.strip())

        # 6. Stale MCP server fallback in wait_run backfills transcript.jsonl and emits upgrade note
        tpath = self.store.transcript_path(rid)
        if tpath.exists():
            tpath.unlink()
        stale_out = _finalize_receipt_output(
            self.store.data_dir,
            rid,
            {"run_id": rid, "stage_id": "stage-1", "round": 1, "turn_status": "completed", "events_count": 3},
            thread_id=tid,
            stage_status="completed",
        )
        self.assertTrue(tpath.exists())
        self.assertIn("older version", stale_out)

    def test_v0118_t3code_p0_hardening(self) -> None:
        from unittest import mock
        from server.app_server_client import (
            ACTIVE_WRITER_HINT,
            AppServerError,
            CodexAppServerClient,
            DEFAULT_THREAD_CONFIG,
            _format_rpc_error_message,
            extract_stderr_excerpt,
            sanitize_codex_text,
        )
        from server.wait_run import wait_for_run_round

        # 1. Lone surrogate sanitization (preserves normal CJK/emoji, replaces lone surrogates)
        self.assertEqual(sanitize_codex_text("hello 世界 🚀"), "hello 世界 🚀")
        self.assertEqual(sanitize_codex_text("bad \ud800 mid \udfff end"), "bad \ufffd mid \ufffd end")

        # 2. Smart stderr excerpt (ANSI strip, skip Rust note, keep exit context)
        rust_stderr = [
            "thread 'main' panicked at src/main.rs:42:5:",
            "\x1b[31mError: failed to open sqlite store\x1b[0m",
            "note: run with `RUST_BACKTRACE=1` environment variable to display a backtrace",
        ]
        excerpt = extract_stderr_excerpt(rust_stderr)
        self.assertIn("Error: failed to open sqlite store", excerpt)
        self.assertNotIn("RUST_BACKTRACE", excerpt)
        self.assertNotIn("\x1b[", excerpt)

        exit_stderr = [
            "booting wrapper",
            "fatal: config.toml parse failed",
            "process exited with code 1",
        ]
        exit_excerpt = extract_stderr_excerpt(exit_stderr)
        self.assertIn("fatal: config.toml parse failed", exit_excerpt)
        self.assertIn("exited with code 1", exit_excerpt)

        # 3. Active writer conflict formatting
        writer_msg = _format_rpc_error_message(-32600, "thread thr-1 already has an active writer")
        self.assertIn(ACTIVE_WRITER_HINT, writer_msg)

        # 4. thread_start passes DEFAULT_THREAD_CONFIG & falls back cleanly on older Codex rejecting config
        client = CodexAppServerClient()
        sent_calls: list[tuple[str, dict]] = []

        def _fake_send(method, params=None, timeout=60.0, ensure_init=True):
            sent_calls.append((method, dict(params or {})))
            if method == "thread/start" and "config" in (params or {}):
                raise AppServerError("Invalid request: unknown field `config`", code=-32600)
            if method == "thread/start":
                return {"thread": {"id": "thr-fallback"}, "model": "gpt-5.4"}
            if method == "thread/resume" and len([c for c in sent_calls if c[0] == "thread/resume"]) == 1:
                raise AppServerError("session thr-arch is archived; run codex unarchive", code=-32600)
            if method == "thread/unarchive":
                return {"thread": {"id": "thr-arch"}}
            if method == "thread/resume":
                return {"thread": {"id": "thr-arch"}, "model": "gpt-5.4"}
            return {}

        client.ensure_started = lambda: None  # type: ignore[method-assign]
        client._send_request = _fake_send  # type: ignore[method-assign]
        ts_res = client.thread_start(str(self.work_dir))
        self.assertEqual(ts_res["thread_id"], "thr-fallback")
        self.assertEqual(sent_calls[0][1].get("config"), DEFAULT_THREAD_CONFIG)
        self.assertNotIn("config", sent_calls[1][1])

        # 5. thread_resume auto-unarchives archived Codex sessions
        tr_res = client.thread_resume("thr-arch", cwd=str(self.work_dir))
        self.assertTrue(tr_res["resumed"])
        self.assertIn("thread/unarchive", [m for m, _ in sent_calls])
        client.close()

        # 6. _start_process_locked passes -c thread_unload_delay_secs=0 (opt-out via env var)
        captured_cmds: list[list[str]] = []

        class _DummyPipe:
            def write(self, _b): return 0
            def flush(self): pass
            def close(self): pass
            def __iter__(self): return iter(())

        class _DummyProc:
            stdin = _DummyPipe()
            stdout = _DummyPipe()
            stderr = _DummyPipe()
            def poll(self): return None
            def terminate(self): pass
            def wait(self, timeout=None): pass
            def kill(self): pass

        def _fake_popen(cmd, **kwargs):
            captured_cmds.append(list(cmd))
            return _DummyProc()

        c2 = CodexAppServerClient(codex_bin="codex.exe")
        with mock.patch("server.app_server_client.find_codex_executable", return_value="codex.exe"), \
             mock.patch("server.app_server_client.subprocess.Popen", side_effect=_fake_popen), \
             mock.patch.object(c2, "_send_request", return_value={}), \
             mock.patch.object(c2, "_send_notification"):
            c2._start_process_locked()
        self.assertIn("thread_unload_delay_secs=0", captured_cmds[-1])
        c2.close()

        # 7. Steer delivery receipt (pending -> delivered on userMessage clientId) + interrupt cleanup of bg terminals
        bg_terminated: list[tuple[str, list[str]]] = []

        def _fake_terminate_bg(thread_id: str, extra_process_ids=None) -> int:
            bg_terminated.append((thread_id, list(extra_process_ids or ())))
            return max(1, len(bg_terminated[-1][1]))

        self.client.terminate_background_terminals = _fake_terminate_bg  # type: ignore[attr-defined]
        self.client.turn_delay_sec = 0.8
        inv = self.manager.invoke_subagent("Long job", cwd=str(self.work_dir), conversation_id="conv-18")
        rid = inv["run_id"]
        time.sleep(0.08)
        tid = self.manager.get_run(rid)["thread_id"]
        active_tid = self.manager.get_run(rid)["active_turn_id"]

        # Simulate a running unified-exec command with processId
        self.manager._handle_item_started(
            rid,
            "stage-1",
            1,
            active_tid,
            {"item": {"type": "commandExecution", "id": "cmd-bg-1", "command": "npm run dev", "processId": "proc-42"}},
        )

        # Steer #1 gets delivered via userMessage matching clientId
        s1 = self.manager.steer(rid, action="steer", message="Focus on tests", conversation_id="conv-18")
        self.assertTrue(s1["ok"])
        self.assertEqual(s1["delivery_status"], "pending")
        s1_client_id = s1["client_id"]
        self.manager._handle_item_started(
            rid,
            "stage-1",
            1,
            active_tid,
            {
                "item": {
                    "type": "userMessage",
                    "id": "um-1",
                    "clientId": s1_client_id,
                    "content": [{"type": "text", "text": "Focus on tests"}],
                }
            },
        )
        deliveries = self.manager.get_run(rid).get("steer_deliveries") or {}
        self.assertIn("delivered", deliveries.values())

        # Steer #2 stays pending, then interrupt drops it & cleans up background terminal proc-42
        s2 = self.manager.steer(rid, action="steer", message="Will be dropped", conversation_id="conv-18")
        self.assertTrue(s2["ok"])
        int_res = self.manager.steer(rid, action="interrupt", conversation_id="conv-18")
        self.assertTrue(int_res["ok"])
        self.assertGreaterEqual(int_res.get("terminated_background_terminals", 0), 1)
        self.assertTrue(any(tid == t and "proc-42" in pids for t, pids in bg_terminated))

        wait_for_run_round(self.store.data_dir, rid, "stage-1", 1, poll_sec=0.02)
        final_deliveries = self.manager.get_run(rid).get("steer_deliveries") or {}
        self.assertIn("delivered", final_deliveries.values())
        self.assertIn("dropped", final_deliveries.values())


if __name__ == "__main__":
    unittest.main()
