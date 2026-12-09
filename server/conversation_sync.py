"""Antigravity ConversationService archive synchronization helper for Codex Forge.

Uses only the officially documented `product.v1.ConversationService/GetConversation`
HTTP+JSON endpoint with `ANTIGRAVITY_LS_ADDRESS` and `ANTIGRAVITY_CSRF_TOKEN`.
Pure Python 3.13 standard library.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional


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
        if is_arch and not cur_arch:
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
