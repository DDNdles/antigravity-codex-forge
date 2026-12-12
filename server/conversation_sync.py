"""Antigravity ConversationService archive synchronization helper for Codex Forge.

Uses only the officially documented `product.v1.ConversationService/GetConversation`
HTTP+JSON endpoint with `ANTIGRAVITY_LS_ADDRESS` and `ANTIGRAVITY_CSRF_TOKEN`.
Pure Python 3.13 standard library.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
from pathlib import Path
from contextlib import closing
from typing import Any, Callable, Optional


_SAFE_CID_RE = re.compile(r"^[A-Za-z0-9._-]{4,128}$")
_RANGE_SPEC_RE = re.compile(r"^\s*(\d+)\s*(?:-|~|\.\.)\s*(\d+)\s*$")
_SINGLE_STEP_RE = re.compile(r"^\s*(\d+)\s*$")
_LAST_N_RE = re.compile(r"^\s*(?:last|recent)\s*[:=]?\s*(\d+)?\s*$", re.IGNORECASE)


def resolve_parent_transcript_path(
    conversation_id: str,
    *,
    brain_dir: Optional[str | Path] = None,
) -> Optional[Path]:
    """Resolve the documented Antigravity parent transcript.jsonl path safely."""
    cid = (conversation_id or "").strip()
    if not is_real_conversation_id(cid) or not _SAFE_CID_RE.match(cid):
        return None
    root = (
        Path(brain_dir)
        if brain_dir
        else Path.home() / ".gemini" / "antigravity" / "brain"
    )
    cand = root / cid / ".system_generated" / "logs" / "transcript.jsonl"
    try:
        resolved_root = root.resolve()
        resolved_cand = cand.resolve()
        if not str(resolved_cand).startswith(str(resolved_root)):
            return None
        return resolved_cand if resolved_cand.is_file() else None
    except OSError:
        return None


def _parse_parent_steps_spec(spec: str, total_lines: int) -> tuple[int, int]:
    """Parse specs like '0-85', '10..50', '42', 'last:15', 'recent' into 0-based inclusive step bounds."""
    s = (spec or "").strip()
    if not s or total_lines <= 0:
        return (0, -1)
    m_range = _RANGE_SPEC_RE.match(s)
    if m_range:
        a, b = int(m_range.group(1)), int(m_range.group(2))
        if a > b:
            a, b = b, a
        return (max(0, a), b)
    m_one = _SINGLE_STEP_RE.match(s)
    if m_one:
        v = max(0, int(m_one.group(1)))
        return (v, v)
    m_last = _LAST_N_RE.match(s)
    if m_last:
        n = int(m_last.group(1) or 20)
        n = max(1, min(n, 200))
        return (max(0, total_lines - n), total_lines - 1)
    return (0, -1)


def _extract_user_request_text(raw: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", raw or "", re.DOTALL)
    txt = m.group(1) if m else (raw or "")
    return " ".join(txt.strip().split())


def build_parent_steps_context(
    conversation_id: str,
    parent_steps: str,
    *,
    brain_dir: Optional[str | Path] = None,
    max_chars: int = 5000,
) -> str:
    """Build a crisp, token-budgeted digest of parent Antigravity steps `x~xxx` for Codex.

    Eliminates duplicate file exploration by handing off user requirements, already-read files,
    and Gemini's research conclusions directly to Codex.
    """
    spec = (parent_steps or "").strip()
    if not spec:
        return ""
    tx_path = resolve_parent_transcript_path(conversation_id, brain_dir=brain_dir)
    if tx_path is None:
        return ""

    try:
        raw_lines = [ln for ln in tx_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    except OSError:
        return ""
    if not raw_lines:
        return ""

    lo, hi = _parse_parent_steps_spec(spec, len(raw_lines))
    if hi < lo:
        return ""

    user_reqs: list[str] = []
    files_read: list[str] = []
    seen_files: set[str] = set()
    files_edited: list[str] = []
    seen_edited: set[str] = set()
    cmd_errors: list[str] = []
    planner_notes: list[str] = []
    matched_steps: list[int] = []

    for idx, ln in enumerate(raw_lines):
        try:
            obj = json.loads(ln)
        except json.JSONDecodeError:
            continue
        si = obj.get("step_index")
        step_num = int(si) if isinstance(si, int) else idx
        if step_num < lo or step_num > hi:
            continue
        matched_steps.append(step_num)
        stype = str(obj.get("type") or "")

        if stype == "USER_INPUT":
            txt = _extract_user_request_text(str(obj.get("content") or ""))
            if txt and not txt.startswith("/compact"):
                user_reqs.append(f"[step {step_num}] {txt[:500]}")
        elif stype == "GENERIC":
            content = str(obj.get("content") or "")
            if "Command exited with code " in content and "Command exited with code 0" not in content:
                m_err = re.search(r"Command exited with code \d+.*", content, re.DOTALL)
                if m_err:
                    snippet = " ".join(m_err.group(0).split())[:200]
                    cmd_errors.append(f"[step {step_num}] {snippet}")
        elif stype == "PLANNER_RESPONSE":
            for tc in obj.get("tool_calls") or []:
                if not isinstance(tc, dict):
                    continue
                tname = str(tc.get("name") or "")
                targs = tc.get("args") or {}
                if tname == "read_file":
                    p = str(targs.get("Path") or "").strip('"').strip()
                    if p and p not in seen_files and not p.endswith(".json") and "SKILL.md" not in p:
                        seen_files.add(p)
                        files_read.append(p)
                elif tname in ("edit_file", "write_file"):
                    p = str(targs.get("Path") or "").strip('"').strip()
                    if p and p not in seen_edited:
                        seen_edited.add(p)
                        files_edited.append(p)
            resp = " ".join(str(obj.get("response") or obj.get("content") or "").strip().split())
            if resp and len(resp) >= 20:
                planner_notes.append(f"[step {step_num}] {resp[:360]}")

    if not matched_steps:
        return ""

    actual_range = f"{matched_steps[0]}..{matched_steps[-1]}"
    parts = [
        f'<parent_conversation_context conversation_id="{conversation_id}" steps="{actual_range}">',
        "The parent Antigravity agent (Gemini) already researched & planned the following from these parent steps. Reuse these facts directly — do NOT re-read reference files unless editing them.",
    ]
    if user_reqs:
        parts.append("User requirements:")
        parts.extend(f"- {u}" for u in user_reqs[-6:])
    if files_read:
        parts.append(f"Parent already inspected ({len(files_read)} files):")
        parts.extend(f"- {fp}" for fp in files_read[:20])
        if len(files_read) > 20:
            parts.append(f"- … and {len(files_read) - 20} more")
    if files_edited:
        parts.append("Parent already edited/created:")
        parts.extend(f"- {fp}" for fp in files_edited[:12])
    if cmd_errors:
        parts.append("Parent command errors observed:")
        parts.extend(f"- {ce}" for ce in cmd_errors[-4:])
    if planner_notes:
        parts.append("Parent planning & decisions:")
        parts.extend(f"- {n}" for n in planner_notes[-6:])
    parts.append("</parent_conversation_context>")

    block = "\n".join(parts)
    if len(block) > max_chars:
        block = block[: max_chars - 36].rstrip() + "\n…\n</parent_conversation_context>"
    return block


def _iso_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    for attempt in range(8):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.015 * (attempt + 1))
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass


def is_real_conversation_id(cid: Optional[str]) -> bool:
    s = str(cid or "").strip()
    return bool(s) and not s.startswith("panel-")


def active_conversation(root: Path) -> str:
    """Use only a single live presence lock. Old lock files persist after closing."""
    found = ""
    try:
        for path in (root / "presence").glob("*.lock"):
            if not _SAFE_CID_RE.fullmatch(path.stem) or path.is_symlink():
                continue
            with path.open("rb", buffering=0) as handle:
                if os.name == "nt":
                    try:
                        handle.read(1)
                        continue
                    except PermissionError:
                        pass
                else:
                    import fcntl

                    try:
                        fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
                        continue
                    except BlockingIOError:
                        pass
            if found:
                return ""
            found = path.stem
    except OSError:
        return ""
    return found


def conversation_workspaces(root: Path, ids: set[str]) -> dict[str, list[str]]:
    """Read only workspace URIs for candidate parent conversations."""
    database = root / "conversation_summaries.db"
    if not ids or not database.is_file():
        return {}
    result = {}
    try:
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.05)) as conn:
            for cid in ids:
                row = conn.execute(
                    "SELECT workspace_uris FROM conversation_summaries WHERE conversation_id = ?", (cid,)
                ).fetchone()
                if row:
                    uris = json.loads(row[0] or "[]")
                    if isinstance(uris, list):
                        result[cid] = [uri for uri in uris if isinstance(uri, str) and uri.startswith("file://")]
    except (sqlite3.Error, ValueError, TypeError):
        return {}
    return result


def query_conversation_archived(
    conversation_id: str,
    *,
    timeout: float = 0.6,
) -> Optional[bool]:
    """Query Antigravity's documented ConversationService for a conversation's archived state.

    Returns:
      - `True` if `annotations.archived` is true or the conversation no longer exists (404 / not_found)
      - `False` if the conversation exists and is not archived
      - `None` if `ANTIGRAVITY_LS_ADDRESS` / `ANTIGRAVITY_CSRF_TOKEN` are absent or unreachable
    """
    cid = (conversation_id or "").strip()
    if not is_real_conversation_id(cid):
        return None
    addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
    tok = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
    if not addr or not tok:
        return None

    # Avoid ~2000ms Windows IPv6 ::1 fallback stall on `localhost:<port>`
    if addr.lower().startswith("localhost:"):
        addr = "127.0.0.1:" + addr[len("localhost:"):]
    elif addr.lower().startswith("http://localhost:"):
        addr = "http://127.0.0.1:" + addr[len("http://localhost:"):]
    url = addr if addr.lower().startswith(("http://", "https://")) else f"http://{addr}"
    url = f"{url.rstrip('/')}/product.v1.ConversationService/GetConversation"
    body = json.dumps({"conversationId": cid}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": tok,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict):
            return None
        ann = data.get("annotations")
        if isinstance(ann, dict) and bool(ann.get("archived")):
            return True
        return False
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return True
        try:
            err_body = exc.read().decode("utf-8", errors="replace").lower()
            if "not_found" in err_body or "not found" in err_body:
                return True
        except Exception:
            pass
        return None
    except Exception:
        return None


def stamp_run_conversation_id(
    data_dir: str | Path,
    run_id: str,
    conversation_id: str,
) -> bool:
    """Stamp `conversation_id` onto a run's meta.json if not already bound."""
    cid = (conversation_id or "").strip()
    if not run_id or not is_real_conversation_id(cid):
        return False
    mp = Path(data_dir) / "runs" / run_id / "meta.json"
    if not mp.is_file():
        return False
    try:
        meta = json.loads(mp.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            return False
        if (meta.get("conversation_id") or "").strip():
            return False
        meta["conversation_id"] = cid
        meta["updated_at"] = _iso_now()
        meta["updated_at_ms"] = int(time.time() * 1000)
        _atomic_write_json(mp, meta)
        return True
    except Exception:
        return False


def sync_runs_archive_on_disk(
    data_dir: str | Path,
    *,
    conversation_ids: Optional[set[str]] = None,
    query_fn: Optional[Callable[[str], Optional[bool]]] = None,
) -> dict[str, bool]:
    """Synchronize `archived` status on disk for runs bound to Antigravity conversations."""
    runs_dir = Path(data_dir) / "runs"
    if not runs_dir.is_dir():
        return {}
    checker = query_fn or query_conversation_archived
    checked: dict[str, Optional[bool]] = {}
    changed: dict[str, bool] = {}

    for entry in runs_dir.iterdir():
        if not entry.is_dir():
            continue
        mp = entry / "meta.json"
        if not mp.is_file():
            continue
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(meta, dict):
            continue
        cid = str(meta.get("conversation_id") or "").strip()
        if not is_real_conversation_id(cid):
            continue
        if conversation_ids is not None and cid not in conversation_ids:
            continue
        if cid not in checked:
            checked[cid] = checker(cid)
        is_arch = checked[cid]
        if is_arch is None:
            continue
        cur_arch = bool(meta.get("archived", False))
        reason = str(meta.get("archived_reason") or "")
        # Never auto-archive an actively running session mid-turn, or a brand-new live
        # session (<60s grace) in case ConversationService transiently returns 404.
        if is_arch and not cur_arch:
            status_val = str(meta.get("status") or "").strip().lower()
            created_ms = int(meta.get("created_at_ms") or 0)
            age_ms = (int(time.time() * 1000) - created_ms) if created_ms > 0 else 999_999
            using_live_ls = (query_fn is None or query_fn is query_conversation_archived)
            if status_val == "running" or (using_live_ls and age_ms < 60_000):
                continue
            meta["archived"] = True
            meta["archived_at"] = _iso_now()
            meta["archived_reason"] = "parent_conversation_archived"
            meta["updated_at"] = _iso_now()
            meta["updated_at_ms"] = int(time.time() * 1000)
            _atomic_write_json(mp, meta)
            changed[str(meta.get("run_id") or entry.name)] = True
        elif (not is_arch) and cur_arch and reason == "parent_conversation_archived":
            meta["archived"] = False
            meta["archived_at"] = None
            meta["archived_reason"] = ""
            meta["updated_at"] = _iso_now()
            meta["updated_at_ms"] = int(time.time() * 1000)
            _atomic_write_json(mp, meta)
            changed[str(meta.get("run_id") or entry.name)] = False

    return changed
