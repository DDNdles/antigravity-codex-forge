"""Structured trajectory store, live streaming buffer, deterministic Verification Receipt
builder, and on-demand trace search/read engine for Codex Forge.

Pure Python 3.13 standard library.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional


SUSPICIOUS_PATTERN = re.compile(
    r"\b("
    r"traceback|exception|fatal|panic|assertionerror|syntaxerror|typeerror|valueerror|"
    r"error|failed|failure|skipped|not implemented|notimplementederror"
    r")\b",
    re.IGNORECASE,
)

# High-signal unfinished-code markers for newly added diff lines (avoid false positives on
# normal `error`, `fallback`, `placeholder`, `mock` identifiers in production/test code).
DIFF_TODO_PATTERN = re.compile(
    r"(?:\b(TODO|FIXME|XXX|NotImplementedError|not implemented)\b|unimplemented!\s*\(|throw\s+new\s+Error\s*\(\s*['\"]not implemented)",
    re.IGNORECASE,
)

# High-signal blocker markers for Codex assistant prose.
MESSAGE_BLOCKER_PATTERN = re.compile(
    r"\b(TODO|FIXME|not implemented|could not complete|unable to (?:run|verify|complete)|skipped (?:test|tests|verification))\b",
    re.IGNORECASE,
)

# Shell wrapper prefix stripper for clean command summaries & transcripts.
_SHELL_WRAPPER_RE = re.compile(
    r'^(?:"[^"]*(?:pwsh|powershell|cmd|bash|sh|zsh)(?:\.exe)?"|(?:pwsh|powershell|cmd|bash|sh|zsh)(?:\.exe)?)\s+'
    r'(?:-(?:NoLogo|NoProfile|NonInteractive|ExecutionPolicy\s+\S+)\s+)*'
    r'(?:-Command|-c|-lc|/c|/C)\s+',
    re.IGNORECASE,
)

_VERIFY_CMD_RE = re.compile(
    r"\b(pytest|unittest|vitest|jest|mocha|ava|cargo\s+(?:test|check|build)|go\s+(?:test|build|vet)|"
    r"npm\s+(?:test|run\s+(?:test|build|verify|typecheck|lint|check)|pack)|"
    r"pnpm\s+(?:test|build|lint|typecheck)|yarn\s+(?:test|build|lint)|"
    r"tsc\b|eslint\b|ruff\b|mypy\b|flake8\b|pyright\b|node\s+scripts/(?:build|verify))\b",
    re.IGNORECASE,
)

_READONLY_INSPECT_RE = re.compile(
    r"^\s*(?:Get-Content|gc\b|cat\b|type\b|rg\b|grep\b|Select-String|Get-ChildItem|gci\b|ls\b|dir\b|"
    r"head\b|tail\b|sed\s+-n|git\s+(?:status|log|show|diff|branch|rev-parse)|foreach\s*\()",
    re.IGNORECASE,
)

# Ignore harmless noise like "0 errors", "no errors", "0 failed", "0 skipped"
BENIGN_ZERO_PATTERN = re.compile(
    r"\b(0|no|zero|without)\s+(errors?|failures?|failed|warnings?|skipped)\b",
    re.IGNORECASE,
)


def clean_command_display(cmd: str) -> str:
    """Strip Windows PowerShell / bash launcher boilerplate for readable summaries & transcripts."""
    s = " ".join((cmd or "").strip().split())
    if not s:
        return ""
    stripped = _SHELL_WRAPPER_RE.sub("", s, count=1).strip()
    if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in ("'", '"'):
        stripped = stripped[1:-1].strip()
    # Clean escaped quotes left by JSON/pwsh wrapping
    stripped = stripped.replace('\\"', '"')
    return stripped or s


def _is_verification_command(cmd: str) -> bool:
    clean = clean_command_display(cmd)
    if not clean:
        return False
    if _READONLY_INSPECT_RE.match(clean) and not _VERIFY_CMD_RE.search(clean):
        return False
    return bool(_VERIFY_CMD_RE.search(clean))


def _format_ts_hms(ts_ms: Any) -> str:
    try:
        sec = float(ts_ms) / 1000.0
        return time.strftime("%H:%M:%S", time.gmtime(sec))
    except Exception:
        return ""


def format_transcript_entry(event: dict[str, Any]) -> dict[str, Any]:
    """Convert a full events.jsonl record into an ultra-compact 1-line Antigravity-style step."""
    seq = int(event.get("seq") or 0)
    kind = str(event.get("kind") or "unknown")
    payload = event.get("payload") or {}
    entry: dict[str, Any] = {
        "step": seq,
        "event_id": str(event.get("event_id") or f"ev-{seq:06d}"),
        "stage": event.get("stage_id") or "",
        "round": int(event.get("round") or 0),
        "ts": _format_ts_hms(event.get("ts_ms")),
        "kind": kind,
        "status": str(event.get("status") or "completed"),
        "summary": str(event.get("summary") or "")[:160],
    }
    truncated: list[str] = []

    if kind == "command":
        raw_cmd = str(payload.get("command") or "")
        clean_cmd = clean_command_display(raw_cmd)
        entry["cmd"] = clean_cmd[:220]
        if len(clean_cmd) > 220:
            truncated.append("command")
        if payload.get("exit_code") is not None:
            entry["exit_code"] = payload.get("exit_code")
        if payload.get("duration_ms") is not None:
            entry["duration_ms"] = payload.get("duration_ms")
        out = strip_ansi(str(payload.get("output") or "")).strip()
        if out:
            compact_out = " ".join(out.split())
            if len(compact_out) > 220:
                entry["output_preview"] = compact_out[:120] + " … " + compact_out[-90:]
                truncated.append("output")
            else:
                entry["output_preview"] = compact_out
        if entry["summary"].startswith('Ran "') or "pwsh.exe" in entry["summary"].lower():
            entry["summary"] = f"Ran {clean_cmd[:110]}"
    elif kind == "file_change":
        files: list[dict[str, Any]] = []
        for ch in (payload.get("changes") or [])[:12]:
            files.append(
                {
                    "path": str(ch.get("path") or "").replace("\\", "/"),
                    "kind": str(ch.get("kind") or "update"),
                    "added": int(ch.get("added") or 0),
                    "removed": int(ch.get("removed") or 0),
                }
            )
        entry["files"] = files
        total_changes = len(payload.get("changes") or [])
        if total_changes > 12:
            entry["files_more"] = total_changes - 12
        truncated.append("diffs")
    elif kind == "message":
        txt = str(payload.get("text") or "").strip()
        if len(txt) > 320:
            entry["text_preview"] = txt[:320] + "…"
            truncated.append("text")
        elif txt:
            entry["text_preview"] = txt
    elif kind == "reasoning":
        parts = [str(x).strip() for x in (payload.get("summary") or []) if str(x).strip()]
        if not parts:
            parts = [str(x).strip() for x in (payload.get("content") or []) if str(x).strip()]
        joined = " ".join(" ".join(parts).split())
        if len(joined) > 220:
            entry["reasoning_preview"] = joined[:220] + "…"
            truncated.append("reasoning")
        elif joined:
            entry["reasoning_preview"] = joined
    elif kind == "stage_prompt":
        prompt_txt = str(payload.get("prompt") or "").strip()
        if payload.get("model"):
            entry["model"] = payload.get("model")
        if payload.get("effort"):
            entry["effort"] = payload.get("effort")
        if len(prompt_txt) > 220:
            entry["prompt_preview"] = " ".join(prompt_txt[:220].split()) + "…"
            truncated.append("prompt")
        elif prompt_txt:
            entry["prompt_preview"] = " ".join(prompt_txt.split())
    elif kind == "mcp_tool":
        entry["server"] = str(payload.get("server") or "mcp")
        entry["tool"] = str(payload.get("tool") or "tool")
        args_obj = payload.get("arguments")
        if isinstance(args_obj, dict) and args_obj.get("title"):
            entry["title"] = str(args_obj["title"])[:140]
        if payload.get("duration_ms") is not None:
            entry["duration_ms"] = payload.get("duration_ms")
        raw_res = payload.get("result")
        res_text = ""
        if isinstance(raw_res, dict) and isinstance(raw_res.get("content"), list):
            parts = [
                str(c.get("text") or "")
                for c in raw_res["content"]
                if isinstance(c, dict) and c.get("text")
            ]
            res_text = "\n".join(parts).strip()
        elif raw_res is not None:
            res_text = json.dumps(raw_res, ensure_ascii=False)
        if res_text:
            compact_res = " ".join(res_text.split())
            if len(compact_res) > 220:
                entry["result_preview"] = compact_res[:220] + "…"
                truncated.append("result")
            else:
                entry["result_preview"] = compact_res
        if payload.get("error"):
            entry["error"] = str(payload.get("error"))[:200]
    elif kind == "error":
        entry["message"] = str(payload.get("message") or event.get("summary") or "")[:240]
    elif kind == "web_search":
        entry["query"] = str(payload.get("query") or event.get("summary") or "")[:180]
    elif kind == "receipt":
        entry["turn_status"] = payload.get("turn_status")
        entry["files_count"] = len(payload.get("files_touched") or [])
        entry["commands_total"] = int(payload.get("commands_total") or 0)
        entry["failed_commands"] = len(payload.get("failed_commands") or [])
        entry["duration_ms"] = payload.get("duration_ms")
    elif kind == "review":
        entry["score"] = payload.get("score")
        entry["verdict"] = payload.get("verdict")
        entry["note"] = str(payload.get("note") or "")[:180]

    if truncated:
        entry["truncated_fields"] = truncated
    return entry

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text or "")


def now_ms() -> int:
    return int(time.time() * 1000)


def iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def count_diff_stats(diff_text: str) -> tuple[int, int]:
    added = 0
    removed = 0
    for line in (diff_text or "").splitlines():
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            added += 1
        elif line.startswith("-"):
            removed += 1
    return added, removed


def split_unified_diff_by_file(unified_diff: str) -> list[dict[str, Any]]:
    """Split an aggregated multi-file unified diff into per-file sections."""
    if not unified_diff or not unified_diff.strip():
        return []
    sections: list[dict[str, Any]] = []
    current_lines: list[str] = []
    current_path: Optional[str] = None
    current_kind = "update"

    def flush() -> None:
        if current_path and current_lines:
            diff_body = "\n".join(current_lines).rstrip() + "\n"
            added, removed = count_diff_stats(diff_body)
            sections.append(
                {
                    "path": current_path,
                    "kind": current_kind,
                    "diff": diff_body,
                    "added": added,
                    "removed": removed,
                }
            )

    for line in unified_diff.splitlines():
        if line.startswith("diff --git "):
            flush()
            current_lines = [line]
            current_kind = "update"
            parts = line.split(" b/", 1)
            current_path = parts[1].strip() if len(parts) == 2 else None
            continue
        if not current_lines and line.startswith("--- "):
            current_lines = [line]
            current_path = None
            current_kind = "update"
            continue
        current_lines.append(line)
        if line.startswith("new file mode"):
            current_kind = "add"
        elif line.startswith("deleted file mode"):
            current_kind = "delete"
        elif line.startswith("+++ "):
            raw = line[4:].strip()
            if raw == "/dev/null":
                current_kind = "delete"
            else:
                cleaned = raw[2:] if raw.startswith("b/") else raw
                if cleaned:
                    current_path = cleaned
        elif line.startswith("--- ") and current_path is None:
            raw = line[4:].strip()
            if raw != "/dev/null":
                current_path = raw[2:] if raw.startswith("a/") else raw

    flush()
    return sections


def _safe_filename(path_str: str) -> str:
    norm = path_str.replace("\\", "/")
    base = norm.rsplit("/", 1)[-1] or "file"
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", base)[:48]
    digest = hashlib.sha1(norm.encode("utf-8", errors="replace")).hexdigest()[:8]
    return f"{digest}_{safe}.diff"


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.{threading.get_ident()}.tmp")
    text = json.dumps(data, ensure_ascii=False, indent=2)
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    last_exc: Optional[OSError] = None
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as exc:
            last_exc = exc
            time.sleep(0.015 * (attempt + 1))
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass
    if last_exc is not None:
        raise last_exc


class TraceStore:
    """Disk-backed structured event/diff store with in-memory live streaming state."""

    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.runs_dir = self.data_dir / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._change_cond = threading.Condition(self._lock)
        self._meta_cache: dict[str, dict[str, Any]] = {}
        self._meta_file_sig: dict[str, tuple[int, int]] = {}
        self._seq_cache: dict[str, int] = {}
        self._events_cache: dict[str, list[dict[str, Any]]] = {}
        self._events_file_sig: dict[str, tuple[int, int]] = {}
        # run_id -> {item_id -> live_item_dict}
        self._live_items: dict[str, dict[str, dict[str, Any]]] = {}
        self._live_order: dict[str, list[str]] = {}
        self._stream_seq: dict[str, int] = {}
        self._global_seq: int = 0
        self._focus_seq: int = 0
        self._settings_cache: Optional[dict[str, Any]] = None

    # ------------------------------------------------------------------
    # Plugin Settings Persistence
    # ------------------------------------------------------------------

    def settings_path(self) -> Path:
        return self.data_dir / "settings.json"

    @staticmethod
    def _normalize_settings(raw: Any) -> dict[str, Any]:
        mode = "auto"
        if isinstance(raw, dict):
            val = str(raw.get("subagent_trigger_mode") or "").strip().lower()
            if val in ("auto", "manual"):
                mode = val
        return {
            "subagent_trigger_mode": mode,
        }

    def load_settings(self) -> dict[str, Any]:
        with self._lock:
            if self._settings_cache is not None:
                return dict(self._settings_cache)
            sp = self.settings_path()
            data: Any = {}
            if sp.is_file():
                try:
                    data = json.loads(sp.read_text(encoding="utf-8"))
                except Exception:
                    data = {}
            normalized = self._normalize_settings(data)
            self._settings_cache = normalized
            return dict(normalized)

    def save_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            current = self.load_settings()
            merged = dict(current)
            if isinstance(updates, dict):
                for k, v in updates.items():
                    if v is not None:
                        merged[k] = v
            normalized = self._normalize_settings(merged)
            self._settings_cache = normalized
            _atomic_write_json(self.settings_path(), normalized)
            self._global_seq += 1
            self._change_cond.notify_all()
            return dict(normalized)

    # ------------------------------------------------------------------
    # Paths & Run Metadata
    # ------------------------------------------------------------------

    def run_dir(self, run_id: str) -> Path:
        return self.runs_dir / run_id

    def meta_path(self, run_id: str) -> Path:
        return self.run_dir(run_id) / "meta.json"

    def events_path(self, run_id: str) -> Path:
        return self.run_dir(run_id) / "events.jsonl"

    def transcript_path(self, run_id: str) -> Path:
        return self.run_dir(run_id) / "transcript.jsonl"

    def ensure_transcript(self, run_id: str) -> Path:
        """Ensure compact 1-line-per-step transcript.jsonl exists and matches events.jsonl."""
        tp = self.transcript_path(run_id)
        ep = self.events_path(run_id)
        if not ep.is_file():
            return tp
        try:
            events = self._get_all_events_cached(run_id)
            if not events:
                return tp
            needs_rebuild = not tp.is_file()
            if not needs_rebuild:
                try:
                    existing_lines = sum(1 for ln in tp.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip())
                    if existing_lines < len(events):
                        needs_rebuild = True
                except OSError:
                    needs_rebuild = True
            if needs_rebuild:
                tp.parent.mkdir(parents=True, exist_ok=True)
                tmp = tp.with_suffix(".jsonl.tmp")
                with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                    for ev in events:
                        fh.write(json.dumps(format_transcript_entry(ev), ensure_ascii=False) + "\n")
                os.replace(tmp, tp)
        except Exception:
            pass
        return tp

    def diffs_dir(self, run_id: str, stage_id: str, round_num: int) -> Path:
        safe_stage = re.sub(r"[^A-Za-z0-9._-]+", "_", stage_id or "stage")
        return self.run_dir(run_id) / "diffs" / f"{safe_stage}_r{round_num}"

    def _bump_locked(self, run_id: str) -> None:
        self._stream_seq[run_id] = self._stream_seq.get(run_id, 0) + 1
        self._global_seq += 1
        self._change_cond.notify_all()

    def save_meta(self, meta: dict[str, Any]) -> dict[str, Any]:
        run_id = meta["run_id"]
        with self._lock:
            meta["updated_at"] = iso_now()
            meta["updated_at_ms"] = now_ms()
            mp = self.meta_path(run_id)
            _atomic_write_json(mp, meta)
            self._meta_cache[run_id] = meta
            try:
                st = mp.stat()
                self._meta_file_sig[run_id] = (st.st_mtime_ns, st.st_size)
            except OSError:
                pass
            self._bump_locked(run_id)
            return json.loads(json.dumps(meta))

    def _load_meta_ref_locked(self, run_id: str) -> Optional[dict[str, Any]]:
        """Internal read-only cached meta lookup validated by file (mtime_ns, size)."""
        mp = self.meta_path(run_id)
        try:
            st = mp.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            self._meta_cache.pop(run_id, None)
            self._meta_file_sig.pop(run_id, None)
            return None
        cached = self._meta_cache.get(run_id)
        if cached is not None and self._meta_file_sig.get(run_id) == sig:
            return cached
        with open(mp, "r", encoding="utf-8") as fh:
            meta = json.load(fh)
        self._meta_cache[run_id] = meta
        self._meta_file_sig[run_id] = sig
        return meta

    def has_run(self, run_id: str) -> bool:
        with self._lock:
            return self._load_meta_ref_locked(run_id) is not None

    def load_meta(self, run_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            meta = self._load_meta_ref_locked(run_id)
            if meta is None:
                return None
            return json.loads(json.dumps(meta))

    def load_meta_readonly(self, run_id: str) -> Optional[dict[str, Any]]:
        """Fast read-only snapshot (shallow top-level copy) for internal callers that don't mutate nested dicts."""
        with self._lock:
            meta = self._load_meta_ref_locked(run_id)
            return dict(meta) if meta is not None else None

    def update_meta(self, run_id: str, mutator: Any) -> dict[str, Any]:
        """Atomically read-modify-write meta.json under lock."""
        with self._lock:
            meta = self.load_meta(run_id)
            if meta is None:
                raise KeyError(f"Unknown run_id: {run_id}")
            mutator(meta)
            return self.save_meta(meta)

    def list_runs(
        self,
        limit: Optional[int] = 50,
        *,
        conversation_id: Optional[str] = None,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        runs: list[dict[str, Any]] = []
        if not self.runs_dir.is_dir():
            return runs
        filter_cid = conversation_id.strip() if isinstance(conversation_id, str) else None
        with self._lock:
            for entry in self.runs_dir.iterdir():
                if not entry.is_dir():
                    continue
                try:
                    meta = self._load_meta_ref_locked(entry.name)
                    if not meta:
                        continue
                    is_arch = bool(meta.get("archived", False))
                    if is_arch and not include_archived:
                        continue
                    meta_cid = str(meta.get("conversation_id") or "").strip()
                    if filter_cid is not None:
                        if meta_cid != filter_cid:
                            continue
                    stages = meta.get("stages") or []
                    passed_count = sum(
                        1 for s in stages if s.get("status") in ("passed", "user_approved")
                    )
                    best_scores = [
                        s.get("best_score") for s in stages if s.get("best_score") is not None
                    ]
                    runs.append(
                        {
                            "run_id": meta["run_id"],
                            "conversation_id": meta_cid,
                            "archived": is_arch,
                            "title": meta.get("title", ""),
                            "cwd": meta.get("cwd", ""),
                            "workspace_parent_cwd": meta.get("workspace_parent_cwd", ""),
                            "workspace_mode": meta.get("workspace_mode", "inherit"),
                            "status": meta.get("status", "created"),
                            "active_stage_id": meta.get("active_stage_id"),
                            "active_round": meta.get("active_round", 0),
                            "active_focus": meta.get("active_focus", ""),
                            "target_score": meta.get("target_score", 9.5),
                            "stages_total": len(stages),
                            "stages_done": passed_count,
                            "latest_score": best_scores[-1] if best_scores else None,
                            "thread_id": meta.get("thread_id"),
                            "created_at": meta.get("created_at"),
                            "updated_at": meta.get("updated_at"),
                            "updated_at_ms": meta.get("updated_at_ms", 0),
                        }
                    )
                except Exception:
                    continue
        runs.sort(key=lambda r: r.get("updated_at_ms") or 0, reverse=True)
        return runs[:limit]

    # ------------------------------------------------------------------
    # Persistent Structured Events (events.jsonl)
    # ------------------------------------------------------------------

    def _current_seq_locked(self, run_id: str) -> int:
        if run_id in self._seq_cache:
            return self._seq_cache[run_id]
        ep = self.events_path(run_id)
        seq = 0
        if ep.is_file():
            try:
                with open(ep, "r", encoding="utf-8") as fh:
                    for line in fh:
                        if line.strip():
                            seq += 1
            except Exception:
                pass
        self._seq_cache[run_id] = seq
        return seq

    def append_event(
        self,
        run_id: str,
        stage_id: Optional[str],
        round_num: int,
        kind: str,
        summary: str,
        payload: Optional[dict[str, Any]] = None,
        *,
        turn_id: Optional[str] = None,
        item_id: Optional[str] = None,
        status: str = "completed",
        ts_ms: Optional[int] = None,
    ) -> dict[str, Any]:
        with self._lock:
            seq = self._current_seq_locked(run_id) + 1
            self._seq_cache[run_id] = seq
            event = {
                "seq": seq,
                "event_id": f"ev-{seq:06d}",
                "ts_ms": ts_ms or now_ms(),
                "stage_id": stage_id,
                "round": round_num,
                "turn_id": turn_id,
                "item_id": item_id,
                "kind": kind,
                "status": status,
                "summary": summary,
                "payload": payload or {},
            }
            ep = self.events_path(run_id)
            ep.parent.mkdir(parents=True, exist_ok=True)
            with open(ep, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(event, ensure_ascii=False) + "\n")
            tp = self.transcript_path(run_id)
            try:
                with open(tp, "a", encoding="utf-8", newline="\n") as tfh:
                    tfh.write(json.dumps(format_transcript_entry(event), ensure_ascii=False) + "\n")
            except OSError:
                pass
            cached = self._events_cache.get(run_id)
            if cached is not None:
                cached.append(event)
                try:
                    st = ep.stat()
                    self._events_file_sig[run_id] = (st.st_mtime_ns, st.st_size)
                except OSError:
                    self._events_file_sig.pop(run_id, None)
            self._bump_locked(run_id)
            return event

    def _get_all_events_cached(self, run_id: str) -> list[dict[str, Any]]:
        ep = self.events_path(run_id)
        try:
            st = ep.stat()
        except OSError:
            with self._lock:
                self._events_cache.pop(run_id, None)
                self._events_file_sig.pop(run_id, None)
            return []
        sig = (st.st_mtime_ns, st.st_size)
        with self._lock:
            if self._events_file_sig.get(run_id) == sig and run_id in self._events_cache:
                return list(self._events_cache[run_id])

        parsed: list[dict[str, Any]] = []
        with open(ep, "r", encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    parsed.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        with self._lock:
            self._events_cache[run_id] = parsed
            self._events_file_sig[run_id] = sig
            self._seq_cache[run_id] = max(self._seq_cache.get(run_id, 0), len(parsed))
            return list(parsed)

    def load_events(
        self,
        run_id: str,
        *,
        since_seq: int = 0,
        stage_id: Optional[str] = None,
        round_num: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        all_events = self._get_all_events_cached(run_id)
        if not all_events:
            return []
        # Fast-path slice when seq is contiguous 1..N
        start_idx = 0
        if since_seq > 0 and since_seq <= len(all_events):
            if all_events[since_seq - 1].get("seq") == since_seq:
                start_idx = since_seq
        out: list[dict[str, Any]] = []
        for ev in all_events[start_idx:]:
            if ev.get("seq", 0) <= since_seq:
                continue
            if stage_id is not None and ev.get("stage_id") != stage_id:
                continue
            if round_num is not None and ev.get("round") != round_num:
                continue
            out.append(ev)
            if limit is not None and len(out) >= limit:
                break
        return out

    def get_event_by_id(self, run_id: str, event_id: str) -> Optional[dict[str, Any]]:
        for ev in self._get_all_events_cached(run_id):
            if ev.get("event_id") == event_id:
                return ev
        return None

    def latest_seq(self, run_id: str) -> int:
        with self._lock:
            return self._current_seq_locked(run_id)

    # ------------------------------------------------------------------
    # In-Memory Live Streaming Buffer (for 1:1 Antigravity Real-Time UI)
    # ------------------------------------------------------------------

    def start_live_item(
        self,
        run_id: str,
        *,
        stage_id: Optional[str],
        round_num: int,
        turn_id: Optional[str],
        item_id: str,
        kind: str,
        summary: str = "",
        payload: Optional[dict[str, Any]] = None,
        started_at_ms: Optional[int] = None,
    ) -> None:
        with self._lock:
            bucket = self._live_items.setdefault(run_id, {})
            order = self._live_order.setdefault(run_id, [])
            if item_id not in bucket:
                order.append(item_id)
            ts = started_at_ms or now_ms()
            bucket[item_id] = {
                "item_id": item_id,
                "stage_id": stage_id,
                "round": round_num,
                "turn_id": turn_id,
                "kind": kind,
                "status": "in_progress",
                "summary": summary,
                "started_at_ms": ts,
                "updated_at_ms": ts,
                "payload": dict(payload or {}),
            }
            self._bump_locked(run_id)

    def append_live_delta(
        self,
        run_id: str,
        item_id: str,
        field: str,
        delta: str,
        *,
        kind: str = "message",
        stage_id: Optional[str] = None,
        round_num: int = 0,
        turn_id: Optional[str] = None,
        part_index: Optional[int] = None,
    ) -> None:
        if not delta:
            return
        with self._lock:
            bucket = self._live_items.setdefault(run_id, {})
            order = self._live_order.setdefault(run_id, [])
            item = bucket.get(item_id)
            if item is None:
                order.append(item_id)
                ts = now_ms()
                item = {
                    "item_id": item_id,
                    "stage_id": stage_id,
                    "round": round_num,
                    "turn_id": turn_id,
                    "kind": kind,
                    "status": "in_progress",
                    "summary": "",
                    "started_at_ms": ts,
                    "updated_at_ms": ts,
                    "payload": {},
                }
                bucket[item_id] = item
            payload = item["payload"]
            if part_index is not None:
                parts = payload.setdefault(field, [])
                while len(parts) <= part_index:
                    parts.append("")
                parts[part_index] = parts[part_index] + delta
            else:
                prev = payload.get(field, "")
                # Keep in-memory command live output bounded to last 120 KB to keep polling fast
                combined = prev + delta
                if field == "output" and len(combined) > 120_000:
                    combined = combined[-120_000:]
                payload[field] = combined
            item["updated_at_ms"] = now_ms()
            self._bump_locked(run_id)

    def update_live_item(
        self,
        run_id: str,
        item_id: str,
        *,
        summary: Optional[str] = None,
        payload_updates: Optional[dict[str, Any]] = None,
    ) -> None:
        with self._lock:
            item = self._live_items.get(run_id, {}).get(item_id)
            if item is None:
                return
            if summary is not None:
                item["summary"] = summary
            if payload_updates:
                item["payload"].update(payload_updates)
            item["updated_at_ms"] = now_ms()
            self._bump_locked(run_id)

    def finish_live_item(self, run_id: str, item_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            bucket = self._live_items.get(run_id)
            order = self._live_order.get(run_id)
            item = bucket.pop(item_id, None) if bucket else None
            if order and item_id in order:
                order.remove(item_id)
            self._bump_locked(run_id)
            return item

    def clear_live_items(self, run_id: str) -> None:
        with self._lock:
            self._live_items.pop(run_id, None)
            self._live_order.pop(run_id, None)
            self._bump_locked(run_id)

    def notify_stream_change(self, run_id: Optional[str] = None) -> None:
        """Wake up any UI long-poll waiters (e.g. when a live approval prompt appears/resolves)."""
        with self._lock:
            self._bump_locked(run_id)

    def notify_focus_change(self) -> int:
        with self._change_cond:
            self._focus_seq += 1
            self._global_seq += 1
            self._change_cond.notify_all()
            return self._focus_seq

    def wait_for_change(
        self,
        run_id: Optional[str],
        *,
        since_seq: int = 0,
        since_stream_seq: int = 0,
        wait_ms: int = 0,
    ) -> None:
        """Block up to wait_ms until run_id (or any run if None) has a newer seq/stream_seq or focus change."""
        clamped_ms = max(0, min(int(wait_ms or 0), 2500))
        if clamped_ms <= 0:
            return
        deadline = time.monotonic() + (clamped_ms / 1000.0)
        with self._change_cond:
            start_focus = self._focus_seq
            if not run_id:
                start_global = self._global_seq
                while self._global_seq == start_global and self._focus_seq == start_focus:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self._change_cond.wait(timeout=remaining)
                return

            while True:
                cur_seq = self._current_seq_locked(run_id)
                cur_stream = self._stream_seq.get(run_id, 0)
                if cur_seq > since_seq or cur_stream != since_stream_seq or self._focus_seq != start_focus:
                    break
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._change_cond.wait(timeout=remaining)

    def get_live_snapshot(self, run_id: str) -> tuple[int, list[dict[str, Any]]]:
        with self._lock:
            sseq = self._stream_seq.get(run_id, 0)
            bucket = self._live_items.get(run_id) or {}
            order = self._live_order.get(run_id) or []
            items = [json.loads(json.dumps(bucket[iid])) for iid in order if iid in bucket]
            return sseq, items

    # ------------------------------------------------------------------
    # Per-File Diff Persistence
    # ------------------------------------------------------------------

    def save_diffs(
        self,
        run_id: str,
        stage_id: str,
        round_num: int,
        changes: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Persist per-file unified diffs and return compact metadata list."""
        ddir = self.diffs_dir(run_id, stage_id, round_num)
        ddir.mkdir(parents=True, exist_ok=True)
        manifest_path = ddir / "manifest.json"

        with self._lock:
            manifest: dict[str, dict[str, Any]] = {}
            if manifest_path.is_file():
                try:
                    with open(manifest_path, "r", encoding="utf-8") as fh:
                        manifest = json.load(fh)
                except Exception:
                    manifest = {}

            summaries: list[dict[str, Any]] = []
            for ch in changes:
                fpath = str(ch.get("path") or "").strip()
                if not fpath:
                    continue
                kind_raw = ch.get("kind")
                if isinstance(kind_raw, dict):
                    kind = str(kind_raw.get("type") or "update")
                else:
                    kind = str(kind_raw or "update")
                diff_text = str(ch.get("diff") or "")
                added, removed = count_diff_stats(diff_text)
                diff_filename = _safe_filename(fpath)
                diff_file_path = ddir / diff_filename
                if diff_text:
                    with open(diff_file_path, "w", encoding="utf-8", newline="\n") as fh:
                        fh.write(diff_text)

                entry = {
                    "path": fpath,
                    "kind": kind,
                    "added": added,
                    "removed": removed,
                    "diff_file": diff_filename,
                    "has_diff": bool(diff_text),
                }
                manifest[fpath] = entry
                summaries.append(entry)

            _atomic_write_json(manifest_path, manifest)
            return summaries

    def list_round_diffs(self, run_id: str, stage_id: str, round_num: int) -> list[dict[str, Any]]:
        manifest_path = self.diffs_dir(run_id, stage_id, round_num) / "manifest.json"
        if not manifest_path.is_file():
            return []
        try:
            with open(manifest_path, "r", encoding="utf-8") as fh:
                manifest = json.load(fh)
            return list(manifest.values())
        except Exception:
            return []

    def read_diff(
        self,
        run_id: str,
        file_path: str,
        *,
        stage_id: Optional[str] = None,
        round_num: Optional[int] = None,
        offset: int = 0,
        limit: int = 16000,
    ) -> dict[str, Any]:
        """Read stored unified diff for a file (exact round or latest matching round)."""
        norm_target = file_path.replace("\\", "/").strip()
        candidate_dirs: list[Path] = []
        if stage_id and round_num:
            candidate_dirs.append(self.diffs_dir(run_id, stage_id, round_num))
        else:
            root = self.run_dir(run_id) / "diffs"
            if root.is_dir():
                all_dirs = sorted(
                    (d for d in root.iterdir() if d.is_dir()),
                    key=lambda p: p.stat().st_mtime,
                    reverse=True,
                )
                if stage_id:
                    safe_prefix = re.sub(r"[^A-Za-z0-9._-]+", "_", stage_id) + "_r"
                    all_dirs = [d for d in all_dirs if d.name.startswith(safe_prefix)]
                candidate_dirs.extend(all_dirs)

        for ddir in candidate_dirs:
            mp = ddir / "manifest.json"
            if not mp.is_file():
                continue
            try:
                with open(mp, "r", encoding="utf-8") as fh:
                    manifest = json.load(fh)
            except Exception:
                continue

            matched_entry = None
            for k, v in manifest.items():
                kn = k.replace("\\", "/")
                if kn == norm_target or kn.endswith("/" + norm_target) or norm_target.endswith("/" + kn):
                    matched_entry = v
                    break
            if matched_entry:
                df = ddir / matched_entry["diff_file"]
                content = ""
                if df.is_file():
                    with open(df, "r", encoding="utf-8", errors="replace") as fh:
                        content = fh.read()
                total = len(content)
                sliced = content[offset : offset + limit]
                return {
                    "found": True,
                    "file_path": matched_entry["path"],
                    "kind": matched_entry.get("kind", "update"),
                    "added": matched_entry.get("added", 0),
                    "removed": matched_entry.get("removed", 0),
                    "round_dir": ddir.name,
                    "offset": offset,
                    "limit": limit,
                    "total_chars": total,
                    "has_more": (offset + len(sliced)) < total,
                    "diff": sliced,
                }

        return {
            "found": False,
            "file_path": file_path,
            "diff": "",
            "total_chars": 0,
            "has_more": False,
        }

    # ------------------------------------------------------------------
    # Deterministic Verification Receipt Builder
    # ------------------------------------------------------------------

    def build_verification_receipt(
        self,
        run_id: str,
        stage_id: str,
        round_num: int,
        cwd: str,
        *,
        turn_status: str = "completed",
        duration_ms: Optional[int] = None,
        token_usage: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Build an objective, deterministic Verification Receipt purely from
        persisted trace events and actual filesystem inspection (never Codex's self-report)."""
        events = self.load_events(run_id, stage_id=stage_id, round_num=round_num)

        # 1. Gather all touched files from file_change events + diff manifests,
        # canonicalizing absolute/relative paths to deduplicated cwd-relative POSIX paths.
        base_cwd = Path(cwd).resolve() if cwd else Path.cwd().resolve()

        def _canon_file_path(raw_fp: str) -> tuple[str, str, Path]:
            raw_s = str(raw_fp or "").strip()
            p = Path(raw_s)
            abs_p = (p if p.is_absolute() else (base_cwd / p)).resolve()
            norm_key = os.path.normcase(str(abs_p))
            try:
                rel = abs_p.relative_to(base_cwd).as_posix()
                display = rel or abs_p.name
            except ValueError:
                display = raw_s.replace("\\", "/")
            return norm_key, display, abs_p

        file_map: dict[str, dict[str, Any]] = {}
        for diff_entry in self.list_round_diffs(run_id, stage_id, round_num):
            fp = diff_entry.get("path")
            if not fp:
                continue
            key, display, abs_p = _canon_file_path(fp)
            prev = file_map.get(key)
            if prev is None:
                file_map[key] = {
                    "path": display,
                    "abs_path": abs_p,
                    "kind": diff_entry.get("kind", "update"),
                    "added": int(diff_entry.get("added") or 0),
                    "removed": int(diff_entry.get("removed") or 0),
                }
            else:
                prev["added"] = max(prev["added"], int(diff_entry.get("added") or 0))
                prev["removed"] = max(prev["removed"], int(diff_entry.get("removed") or 0))

        for ev in events:
            if ev.get("kind") == "file_change":
                for ch in (ev.get("payload") or {}).get("changes") or []:
                    fp = ch.get("path")
                    if not fp:
                        continue
                    key, display, abs_p = _canon_file_path(fp)
                    prev = file_map.get(
                        key,
                        {
                            "path": display,
                            "abs_path": abs_p,
                            "kind": ch.get("kind", "update"),
                            "added": 0,
                            "removed": 0,
                        },
                    )
                    if ch.get("kind"):
                        prev["kind"] = ch.get("kind")
                    prev["added"] = max(prev["added"], int(ch.get("added") or 0))
                    prev["removed"] = max(prev["removed"], int(ch.get("removed") or 0))
                    file_map[key] = prev

        # Detect shell cleanup commands (rm / Remove-Item / del / unlink) so intentionally
        # deleted temporary helper scripts are marked "removed" instead of red "missing_on_disk".
        cleanup_cmd_texts: list[str] = []
        for ev in events:
            if ev.get("kind") == "command":
                cmd_txt = str((ev.get("payload") or {}).get("command") or "")
                if re.search(r"\b(remove-item|rm|del|erase|unlink|ri|git\s+clean|git\s+rm)\b", cmd_txt, re.I):
                    cleanup_cmd_texts.append(cmd_txt.replace("\\", "/").lower())

        files_touched: list[dict[str, Any]] = []
        empty_files: list[str] = []
        missing_files: list[str] = []

        for _key, info in sorted(file_map.items(), key=lambda kv: kv[1]["path"].lower()):
            fp = info["path"]
            abs_path: Path = info["abs_path"]
            exists = abs_path.exists()
            size_bytes: Optional[int] = None
            anomaly: Optional[str] = None
            eff_kind = str(info["kind"] or "update")
            if exists and abs_path.is_file():
                try:
                    size_bytes = abs_path.stat().st_size
                except OSError:
                    size_bytes = None
                if size_bytes == 0 and eff_kind != "delete":
                    anomaly = "empty_0B"
                    empty_files.append(fp)
            elif eff_kind != "delete":
                fname_low = abs_path.name.lower()
                rel_low = fp.replace("\\", "/").lower()
                was_cleaned = any(fname_low in c or rel_low in c for c in cleanup_cmd_texts)
                is_temp_dot = fname_low.startswith((".", "tmp_", "_tmp")) and fname_low.endswith(
                    (".py", ".js", ".mjs", ".ps1", ".sh", ".tmp", ".bak")
                )
                if was_cleaned or is_temp_dot:
                    eff_kind = "delete"
                else:
                    anomaly = "missing_on_disk"
                    missing_files.append(fp)

            files_touched.append(
                {
                    "path": fp,
                    "abs_path": str(abs_path),
                    "kind": eff_kind,
                    "added": info["added"],
                    "removed": info["removed"],
                    "exists": exists,
                    "size_bytes": size_bytes,
                    "anomaly": anomaly,
                }
            )

        # 2. Command execution audit
        commands_total = 0
        failed_commands: list[dict[str, Any]] = []
        for ev in events:
            if ev.get("kind") == "command":
                commands_total += 1
                p = ev.get("payload") or {}
                exit_code = p.get("exit_code")
                cmd_status = str(p.get("status") or ev.get("status") or "")
                if (exit_code is not None and exit_code != 0) or cmd_status in ("failed", "declined"):
                    out_clean = strip_ansi(str(p.get("output") or "")).strip()
                    tail = out_clean[-280:] if len(out_clean) > 280 else out_clean
                    failed_commands.append(
                        {
                            "event_id": ev["event_id"],
                            "step": int(ev.get("seq") or 0),
                            "command": clean_command_display(str(p.get("command") or ""))[:180],
                            "exit_code": exit_code,
                            "status": cmd_status,
                            "duration_ms": p.get("duration_ms"),
                            "output_tail": tail,
                        }
                    )

        # 3. High-signal suspicious-keyword scan (NO false positives on read-only file reads or normal code!)
        suspicious_clues: list[dict[str, Any]] = []
        seen_clue_keys: set[tuple[str, str]] = set()

        def scan_text(ev_id: str, ev_seq: int, ev_kind: str, text: str, pattern: re.Pattern[str]) -> None:
            if not text or len(suspicious_clues) >= 8:
                return
            clean = strip_ansi(text)
            for m in pattern.finditer(clean):
                if len(suspicious_clues) >= 8:
                    return
                kw = (m.group(1) if m.lastindex else m.group(0)).lower()
                start = max(0, m.start() - 40)
                end = min(len(clean), m.end() + 80)
                snippet = " ".join(clean[start:end].split())
                if BENIGN_ZERO_PATTERN.search(snippet):
                    continue
                dedup = (ev_id, kw)
                if dedup in seen_clue_keys:
                    continue
                seen_clue_keys.add(dedup)
                suspicious_clues.append(
                    {
                        "event_id": ev_id,
                        "step": ev_seq,
                        "kind": ev_kind,
                        "keyword": kw,
                        "snippet": snippet[:140],
                    }
                )

        last_agent_message = ""
        error_events: list[dict[str, Any]] = []
        counts_by_kind: dict[str, int] = {}

        for ev in events:
            k = ev.get("kind", "unknown")
            counts_by_kind[k] = counts_by_kind.get(k, 0) + 1
            p = ev.get("payload") or {}
            ev_id = ev["event_id"]
            ev_seq = int(ev.get("seq") or 0)

            if k == "error":
                msg = str(p.get("message") or ev.get("summary") or "")
                error_events.append({"event_id": ev_id, "step": ev_seq, "message": msg[:220]})
            elif k == "command":
                # Only scan stdout of failed commands or verification/test/build runners;
                # never scan exit-0 read-only commands (Get-Content/rg/cat reading source code/docs).
                ec = p.get("exit_code")
                raw_cmd = str(p.get("command") or "")
                cmd_failed = (ec is not None and ec != 0) or str(p.get("status") or ev.get("status") or "") in ("failed", "declined")
                if cmd_failed or _is_verification_command(raw_cmd):
                    scan_text(ev_id, ev_seq, k, str(p.get("output") or ""), SUSPICIOUS_PATTERN)
            elif k == "message":
                txt = str(p.get("text") or "")
                if txt.strip():
                    last_agent_message = txt.strip()
                scan_text(ev_id, ev_seq, k, txt, MESSAGE_BLOCKER_PATTERN)
            elif k == "file_change":
                # Only flag genuine unfinished code markers (TODO / FIXME / NotImplementedError) in added diff lines.
                for ch in p.get("changes") or []:
                    fp = ch.get("path")
                    if fp:
                        diff_res = self.read_diff(
                            run_id, fp, stage_id=stage_id, round_num=round_num, limit=12000
                        )
                        if diff_res.get("found"):
                            added_only = "\n".join(
                                ln[1:]
                                for ln in diff_res["diff"].splitlines()
                                if ln.startswith("+") and not ln.startswith("+++")
                            )
                            scan_text(ev_id, ev_seq, "diff", added_only, DIFF_TODO_PATTERN)

        reply_excerpt = last_agent_message[:2400]
        if len(last_agent_message) > 2400:
            reply_excerpt += "…"

        step_start = int(events[0].get("seq") or 1) if events else 0
        step_end = int(events[-1].get("seq") or step_start) if events else 0
        step_range = f"{step_start}..{step_end}" if step_start and step_end else "-"
        tpath = self.ensure_transcript(run_id)
        epath = self.events_path(run_id)

        receipt = {
            "run_id": run_id,
            "stage_id": stage_id,
            "round": round_num,
            "turn_status": turn_status,
            "duration_ms": duration_ms,
            "token_usage": token_usage or {},
            "events_count": len(events),
            "step_start": step_start,
            "step_end": step_end,
            "step_range": step_range,
            "transcript_path": str(tpath),
            "events_path": str(epath),
            "counts_by_kind": counts_by_kind,
            "files_touched": files_touched,
            "empty_files": empty_files,
            "missing_files": missing_files,
            "commands_total": commands_total,
            "failed_commands": failed_commands,
            "error_events": error_events,
            "suspicious_clues": suspicious_clues,
            "codex_reply_excerpt": reply_excerpt,
            "search_hint": (
                f"Steps {step_range}: inspect directly via read_file(Path=\"{tpath}\", StartLine={step_start}, EndLine={step_end}); "
                f"when truncated_fields is present, read that exact line in events.jsonl or diffs/."
                if step_start
                else f"Transcript: {tpath}"
            ),
        }
        return receipt

    # ------------------------------------------------------------------
    # On-Demand Trace Search & Read (Context-Safe for Gemini)
    # ------------------------------------------------------------------

    def search_trace(
        self,
        run_id: str,
        *,
        stage_id: Optional[str] = None,
        query: str = "",
        kinds: Optional[list[str]] = None,
        only_errors: bool = False,
        limit: int = 20,
    ) -> dict[str, Any]:
        events = self.load_events(run_id, stage_id=stage_id)
        norm_kinds: Optional[set[str]] = None
        if kinds:
            norm_kinds = set()
            for k in kinds:
                kl = str(k).strip().lower()
                if kl == "diff":
                    norm_kinds.add("file_change")
                else:
                    norm_kinds.add(kl)

        regex: Optional[re.Pattern[str]] = None
        if query:
            try:
                regex = re.compile(query, re.IGNORECASE)
            except re.error:
                regex = re.compile(re.escape(query), re.IGNORECASE)

        matches: list[dict[str, Any]] = []
        total_scanned = len(events)

        for ev in events:
            k = ev.get("kind", "")
            if norm_kinds and k not in norm_kinds:
                continue

            p = ev.get("payload") or {}
            searchable = self._event_searchable_text(ev)

            if only_errors:
                is_err = (
                    k == "error"
                    or (k == "command" and p.get("exit_code") not in (None, 0))
                    or bool(SUSPICIOUS_PATTERN.search(searchable) and not BENIGN_ZERO_PATTERN.search(searchable))
                )
                if not is_err:
                    continue

            snippet = ""
            if regex is not None:
                m = regex.search(searchable)
                if not m:
                    continue
                start = max(0, m.start() - 80)
                end = min(len(searchable), m.end() + 160)
                snippet = " ".join(searchable[start:end].split())
            else:
                snippet = " ".join(searchable[:240].split())

            matches.append(
                {
                    "event_id": ev["event_id"],
                    "seq": ev["seq"],
                    "stage_id": ev.get("stage_id"),
                    "round": ev.get("round"),
                    "kind": k,
                    "status": ev.get("status"),
                    "summary": ev.get("summary", ""),
                    "snippet": snippet[:260],
                }
            )
            if len(matches) >= max(1, min(limit, 100)):
                break

        return {
            "run_id": run_id,
            "stage_id": stage_id,
            "query": query,
            "only_errors": only_errors,
            "total_scanned": total_scanned,
            "matched_count": len(matches),
            "matches": matches,
        }

    def read_trace(
        self,
        run_id: str,
        *,
        event_id: Optional[str] = None,
        file_path: Optional[str] = None,
        stage_id: Optional[str] = None,
        round_num: Optional[int] = None,
        offset: int = 0,
        limit: int = 4000,
    ) -> dict[str, Any]:
        offset = max(0, int(offset or 0))
        limit = max(200, min(int(limit or 4000), 64000))

        if file_path:
            return self.read_diff(
                run_id,
                file_path,
                stage_id=stage_id,
                round_num=round_num,
                offset=offset,
                limit=limit,
            )

        if not event_id:
            return {"found": False, "error": "Specify either event_id or file_path."}

        ev = self.get_event_by_id(run_id, event_id)
        if ev is None:
            return {"found": False, "event_id": event_id, "error": "Event not found."}

        full_text = self._event_full_text(ev)
        total = len(full_text)
        sliced = full_text[offset : offset + limit]
        return {
            "found": True,
            "event_id": ev["event_id"],
            "seq": ev["seq"],
            "stage_id": ev.get("stage_id"),
            "round": ev.get("round"),
            "kind": ev.get("kind"),
            "status": ev.get("status"),
            "summary": ev.get("summary"),
            "offset": offset,
            "limit": limit,
            "total_chars": total,
            "has_more": (offset + len(sliced)) < total,
            "content": sliced,
        }

    @staticmethod
    def _event_searchable_text(ev: dict[str, Any]) -> str:
        k = ev.get("kind", "")
        p = ev.get("payload") or {}
        parts = [str(ev.get("summary") or "")]
        if k == "command":
            parts.append(str(p.get("command") or ""))
            parts.append(strip_ansi(str(p.get("output") or "")))
        elif k == "message":
            parts.append(str(p.get("text") or ""))
        elif k == "reasoning":
            parts.extend(str(x) for x in (p.get("summary") or []))
            parts.extend(str(x) for x in (p.get("content") or []))
        elif k == "file_change":
            for ch in p.get("changes") or []:
                parts.append(f"{ch.get('kind', '')} {ch.get('path', '')}")
        elif k == "stage_prompt":
            parts.append(str(p.get("prompt") or ""))
        elif k == "review":
            parts.append(str(p.get("note") or ""))
            for d in p.get("deductions") or []:
                parts.append(f"-{d.get('points')} {d.get('location')} {d.get('reason')}")
        elif k == "error":
            parts.append(str(p.get("message") or ""))
            parts.append(str(p.get("details") or ""))
        else:
            parts.append(json.dumps(p, ensure_ascii=False))
        return "\n".join(x for x in parts if x)

    @staticmethod
    def _event_full_text(ev: dict[str, Any]) -> str:
        k = ev.get("kind", "")
        p = ev.get("payload") or {}
        if k == "command":
            header = (
                f"$ {p.get('command', '')}\n"
                f"cwd: {p.get('cwd', '')}\n"
                f"exit_code: {p.get('exit_code')} | duration_ms: {p.get('duration_ms')}\n"
                f"---\n"
            )
            return header + strip_ansi(str(p.get("output") or ""))
        if k == "message":
            return str(p.get("text") or "")
        if k == "reasoning":
            sections: list[str] = []
            if p.get("summary"):
                sections.append("[Summary]\n" + "\n\n".join(str(x) for x in p["summary"]))
            if p.get("content"):
                sections.append("[Reasoning]\n" + "\n\n".join(str(x) for x in p["content"]))
            return "\n\n".join(sections)
        if k == "stage_prompt":
            return str(p.get("prompt") or "")
        return json.dumps(p, ensure_ascii=False, indent=2)
