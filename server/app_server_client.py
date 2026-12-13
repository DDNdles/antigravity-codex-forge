"""Persistent JSON-RPC 2.0 client for `codex.exe app-server --stdio`.

Pure Python 3.13 standard library implementation.
Handles:
- Automatic discovery of native Windows `codex.exe` (avoiding `.cmd`/`.ps1` wrappers)
- `initialize` + `initialized` handshake
- `thread/start`, `thread/resume`, `turn/start`, `turn/steer`, `turn/interrupt`
- Background notification dispatch for real-time streaming to TraceStore
- Non-blocking auto-resolution of server-initiated approval requests so autonomous
  long-running stages never deadlock
"""

from __future__ import annotations

import collections
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from . import VERSION

_CODEX_EXE_CACHE: dict[str, str] = {}

# Thread-level defaults inspired by T3 Code's battle-tested Codex adapter:
# - Give cold npx/uvx MCP servers 10s instead of Codex's 1s default startup grace.
# - Allow tool calls without waiting on detailed reasoning summaries.
# - Compact long threads asynchronously at step boundaries without unstable warnings.
DEFAULT_THREAD_CONFIG: dict[str, Any] = {
    "mcp_optional_startup_grace_ms": 10_000,
    "features.concurrent_reasoning_summaries": True,
    "features.async_compaction": True,
    "suppress_unstable_features_warning": True,
}

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_ERROR_LINE_RE = re.compile(r"^(?:[a-z]*error|fatal)(?: ?\[[^\]]+\])?:\s*\S", re.IGNORECASE)
_EXIT_SUMMARY_RE = re.compile(r"\b(?:exit status|exit code|exited with code)\s+\d+\.?$", re.IGNORECASE)
_TRAILING_NOTE_RE = re.compile(r"^note:\s", re.IGNORECASE)
_LONE_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")
_ARCHIVED_SESSION_RE = re.compile(r"\bsession\s+\S+\s+is\s+archived\b|\bcodex\s+unarchive\b", re.IGNORECASE)
_CLOSING_THREAD_RE = re.compile(r"\bthread\s+\S+\s+is\s+closing\b", re.IGNORECASE)
_CONFIG_REJECT_RE = re.compile(r"unknown\s+field|unknown\s+variant|invalid\s+config|unrecognized|strict.?config", re.IGNORECASE)

ACTIVE_WRITER_HINT = (
    "This Codex thread is currently open in another Codex client (such as Codex Desktop, "
    "Codex CLI, or an IDE extension). Codex allows only one active writer per thread at a time. "
    "Close or switch away from that thread in the other client, then retry."
)


def sanitize_codex_text(text: str) -> str:
    """Replace lone UTF-16 surrogates so Codex never silently drops/hangs a turn request."""
    if not text:
        return ""
    if not _LONE_SURROGATE_RE.search(text):
        return text
    return _LONE_SURROGATE_RE.sub("\ufffd", text)


def extract_stderr_excerpt(lines_or_text: Iterable[str] | str, max_chars: int = 512) -> str:
    """Extract the most actionable error line(s) from a Codex stderr tail (T3 Code pattern)."""
    raw = lines_or_text if isinstance(lines_or_text, str) else "\n".join(lines_or_text)
    if not raw:
        return ""
    cleaned = _ANSI_ESCAPE_RE.sub("", raw)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in cleaned.splitlines()]
    lines = [ln for ln in lines if ln]
    if not lines:
        return ""

    error_idx = -1
    for idx in range(len(lines) - 1, -1, -1):
        if _ERROR_LINE_RE.match(lines[idx]):
            error_idx = idx
            break

    cause_idx = -1
    for idx in range(len(lines) - 1, -1, -1):
        if not _TRAILING_NOTE_RE.match(lines[idx]):
            cause_idx = idx
            break

    ends_with_note = cause_idx != -1 and cause_idx < len(lines) - 1
    if error_idx == -1 or _EXIT_SUMMARY_RE.search(lines[-1]):
        line_idx = cause_idx if ends_with_note else len(lines) - 1
    else:
        line_idx = error_idx

    line = lines[line_idx]
    if _EXIT_SUMMARY_RE.search(line):
        context_lines = 2
    elif line_idx == cause_idx and ends_with_note:
        context_lines = 1
    else:
        context_lines = 0

    excerpt = " | ".join(lines[max(0, line_idx - context_lines) : line_idx + 1])
    if len(excerpt) <= max_chars:
        return excerpt
    if excerpt != line:
        return "…" + excerpt[-(max_chars - 1) :]
    return excerpt[: max_chars - 1] + "…"


def _format_rpc_error_message(code: Optional[int], message: str) -> str:
    if code == -32600 and "already has an active writer" in (message or "").lower():
        return f"{ACTIVE_WRITER_HINT} ({message})"
    return message


def _default_thread_config() -> dict[str, Any]:
    if os.environ.get("CODEX_FORGE_DISABLE_THREAD_CONFIG"):
        return {}
    return dict(DEFAULT_THREAD_CONFIG)


class AppServerError(RuntimeError):
    """Raised when codex app-server returns a JSON-RPC error or terminates unexpectedly."""

    def __init__(self, message: str, code: Optional[int] = None, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


def find_codex_executable(explicit_path: Optional[str] = None) -> str:
    """Locate the native `codex.exe` binary on Windows (or `codex` on POSIX)."""
    cache_key = explicit_path or os.environ.get("CODEX_FORGE_BIN") or ""
    cached = _CODEX_EXE_CACHE.get(cache_key)
    if cached and os.path.isfile(cached):
        return cached

    candidates: list[str] = []
    if explicit_path:
        candidates.append(explicit_path)
    env_bin = os.environ.get("CODEX_FORGE_BIN")
    if env_bin:
        candidates.append(env_bin)

    appdata = os.environ.get("APPDATA")
    if appdata:
        npm_root = Path(appdata) / "npm" / "node_modules" / "@openai" / "codex" / "node_modules" / "@openai"
        for pkg, triple in (
            ("codex-win32-x64", "x86_64-pc-windows-msvc"),
            ("codex-win32-arm64", "aarch64-pc-windows-msvc"),
        ):
            candidates.append(str(npm_root / pkg / "vendor" / triple / "bin" / "codex.exe"))

    for cand in candidates:
        if cand and os.path.isfile(cand):
            _CODEX_EXE_CACHE[cache_key] = cand
            return cand

    import shutil

    for name in ("codex.exe", "codex"):
        found = shutil.which(name)
        if found:
            _CODEX_EXE_CACHE[cache_key] = found
            return found

    raise FileNotFoundError(
        "Could not locate `codex.exe` or `codex` on PATH. "
        "Set CODEX_FORGE_BIN or install @openai/codex."
    )


def build_sandbox_policy(sandbox: str, cwd: Optional[str] = None) -> dict[str, Any]:
    """Convert shorthand SandboxMode string into Codex v2 SandboxPolicy object."""
    mode = (sandbox or "workspace-write").strip().lower()
    if mode in ("danger-full-access", "dangerfullaccess", "full"):
        return {"type": "dangerFullAccess"}
    if mode in ("read-only", "readonly"):
        return {"type": "readOnly", "networkAccess": False}
    roots: list[str] = []
    if cwd:
        roots.append(os.path.abspath(cwd))
    return {
        "type": "workspaceWrite",
        "writableRoots": roots,
        "networkAccess": True,
        "excludeTmpdirEnvVar": False,
        "excludeSlashTmp": False,
    }


def normalize_sandbox_mode(sandbox: Optional[str]) -> str:
    """Normalize shorthand sandbox string into Codex v2 SandboxMode literal."""
    mode = (sandbox or "workspace-write").strip().lower()
    if mode in ("danger-full-access", "dangerfullaccess", "full"):
        return "danger-full-access"
    if mode in ("read-only", "readonly"):
        return "read-only"
    return "workspace-write"


NotificationCallback = Callable[[str, dict[str, Any]], None]
ApprovalHandler = Callable[[str, dict[str, Any]], dict[str, Any]]


class CodexAppServerClient:
    """Thread-safe persistent JSON-RPC client speaking to `codex app-server --stdio`."""

    def __init__(
        self,
        codex_bin: Optional[str] = None,
        on_notification: Optional[NotificationCallback] = None,
        auto_approve: bool = True,
        on_approval: Optional[ApprovalHandler] = None,
    ) -> None:
        self._codex_bin_override = codex_bin
        self._on_notification = on_notification
        self._auto_approve = auto_approve
        self._on_approval = on_approval

        self._proc: Optional[subprocess.Popen[bytes]] = None
        self._lock = threading.RLock()
        self._pending_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._approval_pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=4, thread_name_prefix="codex-approval"
        )
        self._next_id = 1
        self._pending: dict[int, concurrent.futures.Future[Any]] = {}
        self._loaded_threads: set[str] = set()
        self._closing_threads: dict[str, threading.Event] = {}
        self._stderr_tail: collections.deque[str] = collections.deque(maxlen=60)
        self._initialized = False
        self._init_info: dict[str, Any] = {}
        self._closed = False

    def set_notification_handler(self, callback: NotificationCallback) -> None:
        self._on_notification = callback

    def set_approval_handler(self, callback: Optional[ApprovalHandler]) -> None:
        self._on_approval = callback

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @property
    def init_info(self) -> dict[str, Any]:
        return dict(self._init_info)

    def ensure_started(self) -> None:
        with self._lock:
            if self._closed:
                raise AppServerError("CodexAppServerClient has been closed.")
            if self.is_running and self._initialized:
                return
            self._start_process_locked()

    def warmup(self, cwd: Optional[str] = None) -> None:
        """Pre-warm `codex app-server` and its internal thread runtime in the background.

        Runs a disposable ephemeral `thread/start` followed by `thread/unsubscribe` so
        Codex initializes its internal config/skills/MCP/SQLite subsystems ahead of the
        user's first prompt without polluting persisted Codex thread history.
        """
        self.ensure_started()
        with self._lock:
            if self._closed or self._loaded_threads:
                return
        warm_cwd = os.path.abspath(cwd) if cwd and os.path.isdir(cwd) else os.getcwd()
        try:
            res = self._send_request(
                "thread/start",
                {
                    "cwd": warm_cwd,
                    "sandbox": "read-only",
                    "approvalPolicy": "never",
                    "ephemeral": True,
                },
                timeout=25.0,
            )
            thread_obj = res.get("thread") if isinstance(res, dict) else {}
            ep_id = thread_obj.get("id") if isinstance(thread_obj, dict) else None
            if ep_id:
                try:
                    self._send_request("thread/unsubscribe", {"threadId": ep_id}, timeout=5.0)
                except Exception:
                    pass
        except Exception:
            pass

    def _start_process_locked(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=2)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass

        self._loaded_threads.clear()
        self._closing_threads.clear()
        self._initialized = False
        self._stderr_tail.clear()

        exe = find_codex_executable(self._codex_bin_override)
        creationflags = 0
        cmd = [exe]
        if sys.platform == "win32":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            # Prevent Windows Codex elevated sandbox setup from popping UAC dialogs
            # when ~/.codex/config.toml has [windows] sandbox = "elevated" (e.g. from Codex Desktop).
            if not os.environ.get("CODEX_FORGE_ALLOW_WINDOWS_ELEVATED"):
                cmd.extend(["-c", "windows.sandbox=unelevated"])
        if not os.environ.get("CODEX_FORGE_DISABLE_THREAD_UNLOAD_DELAY"):
            # Release per-thread writer locks promptly on unsubscribe so Codex Desktop/CLI don't collide.
            cmd.extend(["-c", "thread_unload_delay_secs=0"])
        cmd.extend(["app-server", "--stdio"])

        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )

        stdout_thread = threading.Thread(
            target=self._stdout_reader_loop,
            args=(self._proc,),
            name="codex-app-server-stdout",
            daemon=True,
        )
        stderr_thread = threading.Thread(
            target=self._stderr_reader_loop,
            args=(self._proc,),
            name="codex-app-server-stderr",
            daemon=True,
        )
        stdout_thread.start()
        stderr_thread.start()

        # Perform JSON-RPC initialize handshake
        result = self._send_request(
            "initialize",
            {
                "clientInfo": {
                    "name": "codex-forge",
                    "version": VERSION,
                },
                "capabilities": {
                    "experimentalApi": True,
                    "requestAttestation": False,
                },
            },
            timeout=30.0,
            ensure_init=False,
        )
        self._init_info = result if isinstance(result, dict) else {}
        self._send_notification("initialized")
        self._initialized = True

    def _stderr_reader_loop(self, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stderr is not None
        try:
            for raw in proc.stderr:
                line = raw.decode("utf-8", errors="replace").rstrip()
                if line:
                    self._stderr_tail.append(line)
        except Exception:
            pass

    def _stdout_reader_loop(self, proc: subprocess.Popen[bytes]) -> None:
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    self._stderr_tail.append(f"[non-json stdout] {line[:200]}")
                    continue
                if not isinstance(msg, dict):
                    continue
                self._dispatch_incoming(msg)
        except Exception as exc:
            self._stderr_tail.append(f"[reader error] {exc}")
        finally:
            self._fail_pending_requests(proc)

    def _fail_pending_requests(self, proc: subprocess.Popen[bytes]) -> None:
        rc = proc.poll()
        tail = extract_stderr_excerpt(list(self._stderr_tail))
        err = AppServerError(
            f"codex app-server exited unexpectedly (code={rc}). {tail}".strip()
        )
        was_closed = False
        with self._lock:
            was_closed = self._closed
            if self._proc is proc:
                self._initialized = False
                self._loaded_threads.clear()
                for ev in self._closing_threads.values():
                    ev.set()
                self._closing_threads.clear()
        with self._pending_lock:
            pending_items = list(self._pending.items())
            self._pending.clear()
        for _, fut in pending_items:
            if not fut.done():
                fut.set_exception(err)
        if not was_closed and self._on_notification is not None:
            try:
                self._on_notification(
                    "codex-forge/processExited",
                    {"returncode": rc, "stderr_tail": tail, "message": str(err)},
                )
            except Exception:
                pass

    def _dispatch_incoming(self, msg: dict[str, Any]) -> None:
        has_id = "id" in msg and msg["id"] is not None
        has_method = "method" in msg and isinstance(msg["method"], str)

        # 1. Response to one of our outgoing requests
        if has_id and not has_method:
            req_id = msg["id"]
            with self._pending_lock:
                fut = self._pending.pop(req_id, None)
            if fut is not None and not fut.done():
                if "error" in msg and msg["error"] is not None:
                    err_obj = msg["error"]
                    if isinstance(err_obj, dict):
                        err_code = err_obj.get("code")
                        err_msg = _format_rpc_error_message(
                            err_code,
                            str(err_obj.get("message", "Unknown JSON-RPC error")),
                        )
                        fut.set_exception(
                            AppServerError(
                                err_msg,
                                code=err_code,
                                data=err_obj.get("data"),
                            )
                        )
                    else:
                        fut.set_exception(AppServerError(str(err_obj)))
                else:
                    fut.set_result(msg.get("result"))
            return

        # 2. Server-initiated request (requires a response with matching id)
        if has_id and has_method:
            self._handle_server_request(msg["id"], msg["method"], msg.get("params") or {})
            return

        # 3. Server notification
        if has_method:
            params = msg.get("params")
            if not isinstance(params, dict):
                params = {"value": params}
            if msg["method"] == "thread/closed":
                closed_tid = params.get("threadId")
                if isinstance(closed_tid, str) and closed_tid:
                    with self._lock:
                        self._loaded_threads.discard(closed_tid)
                        ev = self._closing_threads.pop(closed_tid, None)
                        if ev is not None:
                            ev.set()
            if self._on_notification is not None:
                try:
                    self._on_notification(msg["method"], params)
                except Exception as exc:
                    self._stderr_tail.append(f"[notification callback error] {exc}")

    def _default_server_request_result(self, method: str, params: dict[str, Any]) -> Optional[dict[str, Any]]:
        decision = "accept" if self._auto_approve else "decline"
        if method == "item/commandExecution/requestApproval":
            return {"decision": decision}
        if method == "item/fileChange/requestApproval":
            return {"decision": decision}
        if method == "item/permissions/requestApproval":
            return {
                "permissions": params.get("permissions") or {} if self._auto_approve else {},
                "scope": "turn",
            }
        if method in ("applyPatchApproval", "execCommandApproval"):
            return {"decision": "approved" if self._auto_approve else "denied"}
        if method == "item/tool/requestUserInput":
            return {"answers": {}}
        return None

    def _finish_server_request(self, req_id: Any, method: str, params: dict[str, Any], result: dict[str, Any]) -> None:
        try:
            self._write_raw({"jsonrpc": "2.0", "id": req_id, "result": result})
        except Exception as exc:
            self._stderr_tail.append(f"[server request reply error] {exc}")
            return

        if self._on_notification is not None:
            try:
                self._on_notification(
                    "codex-forge/serverRequestHandled",
                    {"method": method, "params": params, "response": result},
                )
            except Exception:
                pass

    def _handle_server_request(self, req_id: Any, method: str, params: dict[str, Any]) -> None:
        """Respond to server-initiated approval/input requests without blocking stdout reader."""
        approval_methods = (
            "item/commandExecution/requestApproval",
            "item/fileChange/requestApproval",
            "item/permissions/requestApproval",
            "applyPatchApproval",
            "execCommandApproval",
        )
        if method in approval_methods and self._on_approval is not None:
            handler = self._on_approval

            def _resolve_async() -> None:
                try:
                    res = handler(method, params)
                    if not isinstance(res, dict):
                        res = self._default_server_request_result(method, params) or {"decision": "decline"}
                except Exception:
                    res = self._default_server_request_result(method, params) or {"decision": "decline"}
                self._finish_server_request(req_id, method, params, res)

            try:
                self._approval_pool.submit(_resolve_async)
            except RuntimeError:
                self._finish_server_request(
                    req_id,
                    method,
                    params,
                    self._default_server_request_result(method, params) or {"decision": "decline"},
                )
            return

        result = self._default_server_request_result(method, params)
        if result is None:
            self._write_raw(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {
                        "code": -32601,
                        "message": f"Unsupported client server-request method: {method}",
                    },
                }
            )
            return

        self._finish_server_request(req_id, method, params, result)

    def _write_raw(self, payload: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.poll() is not None:
            raise AppServerError("codex app-server stdin is closed.")
        data = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        with self._write_lock:
            proc.stdin.write(data)
            proc.stdin.flush()

    def _send_notification(self, method: str, params: Optional[dict[str, Any]] = None) -> None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        self._write_raw(payload)

    def _send_request(
        self,
        method: str,
        params: Optional[dict[str, Any]] = None,
        timeout: float = 60.0,
        ensure_init: bool = True,
    ) -> Any:
        if ensure_init:
            self.ensure_started()

        fut: concurrent.futures.Future[Any] = concurrent.futures.Future()
        with self._pending_lock:
            req_id = self._next_id
            self._next_id += 1
            self._pending[req_id] = fut

        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
        }
        if params is not None:
            payload["params"] = params

        try:
            self._write_raw(payload)
        except Exception:
            with self._pending_lock:
                self._pending.pop(req_id, None)
            raise

        try:
            return fut.result(timeout=timeout)
        except concurrent.futures.TimeoutError as exc:
            with self._pending_lock:
                self._pending.pop(req_id, None)
            raise AppServerError(f"RPC `{method}` timed out after {timeout}s") from exc

    # ------------------------------------------------------------------
    # High-level Codex app-server v2 API
    # ------------------------------------------------------------------

    def _send_thread_rpc(self, method: str, params: dict[str, Any], timeout: float = 60.0) -> Any:
        """Send thread/start|resume|fork with automatic fallback if an older Codex rejects `config`."""
        try:
            return self._send_request(method, params, timeout=timeout)
        except AppServerError as exc:
            err_s = str(exc)
            if (
                "config" in params
                and _CONFIG_REJECT_RE.search(err_s)
                and not _ARCHIVED_SESSION_RE.search(err_s)
                and not _CLOSING_THREAD_RE.search(err_s)
                and "already has an active writer" not in err_s.lower()
            ):
                fallback = dict(params)
                fallback.pop("config", None)
                return self._send_request(method, fallback, timeout=timeout)
            raise

    def thread_start(
        self,
        cwd: str,
        sandbox: str = "workspace-write",
        model: Optional[str] = None,
        approval_policy: str = "never",
        developer_instructions: Optional[str] = None,
        config: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "cwd": os.path.abspath(cwd),
            "sandbox": normalize_sandbox_mode(sandbox),
            "approvalPolicy": approval_policy,
            "ephemeral": False,
        }
        merged_cfg = _default_thread_config()
        if isinstance(config, dict):
            merged_cfg.update(config)
        if merged_cfg:
            params["config"] = merged_cfg
        if model:
            params["model"] = model
        if developer_instructions:
            params["developerInstructions"] = sanitize_codex_text(developer_instructions)

        res = self._send_thread_rpc("thread/start", params, timeout=60.0)
        thread_obj = res.get("thread") if isinstance(res, dict) else {}
        thread_id = thread_obj.get("id") if isinstance(thread_obj, dict) else None
        if not thread_id:
            raise AppServerError(f"thread/start did not return thread.id: {res}")
        with self._lock:
            self._loaded_threads.add(thread_id)
        return {
            "thread_id": thread_id,
            "model": res.get("model"),
            "reasoning_effort": res.get("reasoningEffort"),
            "raw": res,
        }

    def thread_unarchive(self, thread_id: str) -> dict[str, Any]:
        res = self._send_request("thread/unarchive", {"threadId": thread_id}, timeout=30.0)
        return res if isinstance(res, dict) else {"result": res}

    def thread_resume(
        self,
        thread_id: str,
        cwd: Optional[str] = None,
        sandbox: Optional[str] = None,
        model: Optional[str] = None,
        approval_policy: str = "never",
        developer_instructions: Optional[str] = None,
        config: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        self.ensure_started()
        with self._lock:
            if thread_id in self._loaded_threads:
                return {"thread_id": thread_id, "resumed": False}

        params: dict[str, Any] = {
            "threadId": thread_id,
            "approvalPolicy": approval_policy,
            "excludeTurns": True,
        }
        merged_cfg = _default_thread_config()
        if isinstance(config, dict):
            merged_cfg.update(config)
        if merged_cfg:
            params["config"] = merged_cfg
        if cwd:
            params["cwd"] = os.path.abspath(cwd)
        if sandbox:
            params["sandbox"] = normalize_sandbox_mode(sandbox)
        if model:
            params["model"] = model
        if developer_instructions:
            params["developerInstructions"] = sanitize_codex_text(developer_instructions)

        try:
            res = self._send_thread_rpc("thread/resume", params, timeout=60.0)
        except AppServerError as exc:
            err_msg = str(exc)
            if _ARCHIVED_SESSION_RE.search(err_msg):
                self.thread_unarchive(thread_id)
                res = self._send_thread_rpc("thread/resume", params, timeout=60.0)
            elif _CLOSING_THREAD_RE.search(err_msg):
                with self._lock:
                    ev = self._closing_threads.setdefault(thread_id, threading.Event())
                ev.wait(timeout=5.0)
                with self._lock:
                    self._closing_threads.pop(thread_id, None)
                res = self._send_thread_rpc("thread/resume", params, timeout=60.0)
            else:
                raise
        with self._lock:
            self._loaded_threads.add(thread_id)
        return {
            "thread_id": thread_id,
            "resumed": True,
            "model": res.get("model") if isinstance(res, dict) else None,
            "raw": res,
        }

    def thread_fork(
        self,
        thread_id: str,
        *,
        cwd: Optional[str] = None,
        sandbox: Optional[str] = None,
        model: Optional[str] = None,
        approval_policy: str = "never",
        developer_instructions: Optional[str] = None,
        last_turn_id: Optional[str] = None,
        ephemeral: bool = False,
        config: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "threadId": thread_id,
            "approvalPolicy": approval_policy,
            "ephemeral": bool(ephemeral),
        }
        merged_cfg = _default_thread_config()
        if isinstance(config, dict):
            merged_cfg.update(config)
        if merged_cfg:
            params["config"] = merged_cfg
        if cwd:
            params["cwd"] = os.path.abspath(cwd)
        if sandbox:
            params["sandbox"] = normalize_sandbox_mode(sandbox)
        if model:
            params["model"] = model
        if developer_instructions:
            params["developerInstructions"] = sanitize_codex_text(developer_instructions)
        if last_turn_id:
            params["lastTurnId"] = last_turn_id

        res = self._send_thread_rpc("thread/fork", params, timeout=60.0)
        thread_obj = res.get("thread") if isinstance(res, dict) else {}
        new_tid = thread_obj.get("id") if isinstance(thread_obj, dict) else None
        if not new_tid:
            raise AppServerError(f"thread/fork did not return thread.id: {res}")
        with self._lock:
            self._loaded_threads.add(new_tid)
        return {
            "thread_id": new_tid,
            "model": res.get("model") if isinstance(res, dict) else None,
            "raw": res,
        }

    def thread_compact_start(self, thread_id: str) -> dict[str, Any]:
        res = self._send_request("thread/compact/start", {"threadId": thread_id}, timeout=60.0)
        return res if isinstance(res, dict) else {"result": res}

    def thread_background_terminals_list(self, thread_id: str) -> list[dict[str, Any]]:
        """List unified-exec background terminals still alive on a Codex thread."""
        items: list[dict[str, Any]] = []
        cursor: Optional[str] = None
        visited: set[Optional[str]] = set()
        for _ in range(10):
            if cursor in visited:
                break
            visited.add(cursor)
            params: dict[str, Any] = {"threadId": thread_id}
            if cursor is not None:
                params["cursor"] = cursor
            res = self._send_request("thread/backgroundTerminals/list", params, timeout=5.0)
            if not isinstance(res, dict):
                break
            page = res.get("data")
            if isinstance(page, list):
                items.extend(x for x in page if isinstance(x, dict))
            next_cursor = res.get("nextCursor")
            if not next_cursor or not isinstance(next_cursor, str):
                break
            cursor = next_cursor
        return items

    def thread_background_terminals_terminate(self, thread_id: str, process_id: str) -> dict[str, Any]:
        res = self._send_request(
            "thread/backgroundTerminals/terminate",
            {"threadId": thread_id, "processId": process_id},
            timeout=5.0,
        )
        return res if isinstance(res, dict) else {"result": res}

    def terminate_background_terminals(
        self,
        thread_id: str,
        extra_process_ids: Optional[Iterable[str]] = None,
    ) -> int:
        """Best-effort cleanup of unified-exec commands left running after `turn/interrupt`."""
        pids: list[str] = []
        seen: set[str] = set()
        for pid in extra_process_ids or ():
            p = str(pid or "").strip()
            if p and p not in seen:
                seen.add(p)
                pids.append(p)
        try:
            for item in self.thread_background_terminals_list(thread_id):
                p = str(item.get("processId") or item.get("process_id") or item.get("id") or "").strip()
                if p and p not in seen:
                    seen.add(p)
                    pids.append(p)
        except Exception:
            pass
        terminated = 0
        for pid in pids:
            try:
                self.thread_background_terminals_terminate(thread_id, pid)
                terminated += 1
            except Exception:
                pass
        return terminated

    def turn_start(
        self,
        thread_id: str,
        text: str,
        cwd: Optional[str] = None,
        model: Optional[str] = None,
        effort: Optional[str] = None,
        sandbox: Optional[str] = None,
        approval_policy: str = "never",
        images: Optional[list[str]] = None,
        client_user_message_id: Optional[str] = None,
    ) -> dict[str, Any]:
        clean_text = sanitize_codex_text(text)
        inputs: list[dict[str, Any]] = [{"type": "text", "text": clean_text, "text_elements": []}]
        for img in images or []:
            img_s = str(img or "").strip()
            if img_s and os.path.isfile(img_s):
                inputs.append({"type": "localImage", "path": os.path.abspath(img_s)})
        params: dict[str, Any] = {
            "threadId": thread_id,
            "input": inputs,
            "approvalPolicy": approval_policy,
        }
        if client_user_message_id:
            params["clientUserMessageId"] = client_user_message_id
        if cwd:
            params["cwd"] = os.path.abspath(cwd)
        if model:
            params["model"] = model
        if effort:
            params["effort"] = effort
        if sandbox:
            params["sandboxPolicy"] = build_sandbox_policy(sandbox, cwd)

        res = self._send_request("turn/start", params, timeout=60.0)
        turn_obj = res.get("turn") if isinstance(res, dict) else {}
        turn_id = turn_obj.get("id") if isinstance(turn_obj, dict) else None
        return {
            "turn_id": turn_id,
            "turn": turn_obj,
            "raw": res,
        }

    def turn_steer(
        self,
        thread_id: str,
        expected_turn_id: str,
        text: str,
        client_user_message_id: Optional[str] = None,
    ) -> dict[str, Any]:
        clean_text = sanitize_codex_text(text)
        params: dict[str, Any] = {
            "threadId": thread_id,
            "expectedTurnId": expected_turn_id,
            "input": [{"type": "text", "text": clean_text, "text_elements": []}],
        }
        if client_user_message_id:
            params["clientUserMessageId"] = client_user_message_id
        res = self._send_request("turn/steer", params, timeout=30.0)
        return res if isinstance(res, dict) else {"result": res}

    def turn_interrupt(self, thread_id: str, turn_id: str) -> dict[str, Any]:
        params = {
            "threadId": thread_id,
            "turnId": turn_id,
        }
        res = self._send_request("turn/interrupt", params, timeout=30.0)
        return res if isinstance(res, dict) else {"result": res}

    def model_list(self, include_hidden: bool = False) -> list[dict[str, Any]]:
        """Query the live registered Codex models from `codex app-server` (`model/list`)."""
        res = self._send_request("model/list", {"includeHidden": bool(include_hidden)}, timeout=20.0)
        raw_models: list[Any] = []
        if isinstance(res, dict):
            data = res.get("data")
            if isinstance(data, list):
                raw_models = data
            elif isinstance(res.get("models"), list):
                raw_models = res["models"]
        elif isinstance(res, list):
            raw_models = res

        normalized: list[dict[str, Any]] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            mid = str(item.get("model") or item.get("id") or item.get("slug") or "").strip()
            if not mid:
                continue
            raw_efforts = item.get("supportedReasoningEfforts") or item.get("supported_reasoning_levels") or []
            efforts: list[dict[str, str]] = []
            for ef in raw_efforts:
                if isinstance(ef, dict):
                    val = str(ef.get("reasoningEffort") or ef.get("effort") or "").strip()
                    if val:
                        efforts.append({"effort": val, "description": str(ef.get("description") or "").strip()})
                elif isinstance(ef, str) and ef.strip():
                    efforts.append({"effort": ef.strip(), "description": ""})
            normalized.append(
                {
                    "id": mid,
                    "display_name": str(item.get("displayName") or item.get("display_name") or mid).strip(),
                    "description": str(item.get("description") or "").strip(),
                    "is_default": bool(item.get("isDefault")),
                    "default_reasoning_effort": str(
                        item.get("defaultReasoningEffort") or item.get("default_reasoning_level") or ""
                    ).strip(),
                    "supported_reasoning_efforts": efforts,
                }
            )
        return normalized

    def account_read(self, refresh_token: bool = False) -> dict[str, Any]:
        """Query the logged-in Codex account state (`account/read`)."""
        res = self._send_request("account/read", {"refreshToken": bool(refresh_token)}, timeout=15.0)
        return res if isinstance(res, dict) else {}

    def account_rate_limits_read(self) -> dict[str, Any]:
        """Query the logged-in Codex ChatGPT subscription rate limits (`account/rateLimits/read`)."""
        res = self._send_request("account/rateLimits/read", {}, timeout=15.0)
        return res if isinstance(res, dict) else {}

    def close(self) -> None:
        with self._lock:
            self._closed = True
            proc = self._proc
            self._proc = None
            self._initialized = False
            self._loaded_threads.clear()
        self._approval_pool.shutdown(wait=False, cancel_futures=True)
        if proc is not None and proc.poll() is None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
