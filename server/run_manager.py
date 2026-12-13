"""Run / Stage / Round lifecycle manager, Codex notification router, scoring state machine,
optional non-invasive Git best-so-far snapshots, and human-in-the-loop override controller.

Pure Python 3.13 standard library.
"""

from __future__ import annotations

import inspect
import json
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

_CODEX_CFG_CACHE_LOCK = threading.Lock()
_CODEX_CFG_CACHE_SIG: Optional[tuple[str, int, int]] = None
_CODEX_CFG_CACHE_VAL: Optional[dict[str, Any]] = None

_PROJECTS_CACHE_LOCK = threading.Lock()
_PROJECTS_CACHE_TS: float = 0.0
_PROJECTS_CACHE_VAL: list[dict[str, str]] = []

from .app_server_client import CodexAppServerClient, normalize_sandbox_mode
from .trace_store import (
    TraceStore,
    clean_command_display,
    count_diff_stats,
    iso_now,
    now_ms,
    split_unified_diff_by_file,
    strip_ansi,
)
from .wait_run import build_wait_command
from .conversation_sync import (
    active_conversation,
    build_parent_steps_context,
    conversation_workspaces,
    is_real_conversation_id,
    query_conversation_archived,
    sync_runs_archive_on_disk,
)
from .workspace_manager import (
    apply_workspace,
    cleanup_workspace,
    diff_workspace,
    inspect_workspace,
    normalize_workspace_mode,
    prepare_workspace,
)


def _call_with_supported_kwargs(fn: Any, /, *args: Any, **kwargs: Any) -> Any:
    """Invoke `fn` filtering kwargs to its declared signature (avoids catching unrelated inner TypeErrors)."""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn(*args, **kwargs)
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return fn(*args, **kwargs)
    filtered = {k: v for k, v in kwargs.items() if k in params}
    return fn(*args, **filtered)


def _describe_mcp_tool_call(srv: str, tool: str, arguments: Any) -> tuple[str, str]:
    """Return human-readable (summary, active_focus) for an MCP tool call."""
    label = ""
    if isinstance(arguments, dict):
        for key in ("title", "description", "query", "path"):
            val = arguments.get(key)
            if isinstance(val, str) and val.strip():
                label = " ".join(val.strip().split())
                break
    if label:
        short_label = label[:88] + ("…" if len(label) > 88 else "")
        focus_label = label[:68] + ("…" if len(label) > 68 else "")
        return (f"{srv}.{tool} · {short_label}", f"{focus_label}…")
    return (f"Called {srv}.{tool}", f"Calling {tool}…")


def _basename(path_str: str) -> str:
    if not path_str:
        return ""
    norm = path_str.replace("\\", "/").rstrip("/")
    return norm.rsplit("/", 1)[-1] or norm


def _short_cmd(cmd: str, max_len: int = 44) -> str:
    compact = clean_command_display(cmd)
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1] + "…"


def _describe_command_item(cmd: str, actions: list[dict[str, Any]]) -> tuple[str, str, str]:
    """Return (verb_kind, summary, active_focus) matching Antigravity native tool labels."""
    if actions:
        first = actions[0] if isinstance(actions[0], dict) else {}
        atype = first.get("type", "unknown")
        if atype == "read":
            target = first.get("name") or _basename(str(first.get("path") or "")) or "file"
            return ("read", f"Read {target}", f"Reading {target}…")
        if atype == "listFiles":
            target = first.get("path") or "."
            return ("list", f"Listed {target}", f"Listing {target}…")
        if atype == "search":
            q = first.get("query") or first.get("path") or "workspace"
            return ("search", f'Searched "{_short_cmd(str(q), 32)}"', f"Searching codebase…")
    short = _short_cmd(cmd, 48)
    return ("shell", f"Ran {short}", f"Running {_short_cmd(cmd, 34)}…")


def _create_non_invasive_git_ref(cwd: str, run_id: str, stage_id: str, score: float) -> Optional[str]:
    """Snapshot the current working tree into a hidden Git ref without mutating
    HEAD, branches, staging index, or `git stash list`."""
    try:
        top = subprocess.run(
            ["git", "-C", cwd, "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if top.returncode != 0:
            return None
        repo_root = top.stdout.strip()
        if not repo_root:
            return None

        head_res = subprocess.run(
            ["git", "-C", repo_root, "rev-parse", "--verify", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        parent_args = ["-p", head_res.stdout.strip()] if head_res.returncode == 0 and head_res.stdout.strip() else []

        import tempfile

        with tempfile.TemporaryDirectory(prefix="codex-forge-idx-") as tmpdir:
            tmp_index = os.path.join(tmpdir, "index")
            env = os.environ.copy()
            env["GIT_INDEX_FILE"] = tmp_index

            # Load HEAD tree into temp index if available, then add working tree
            if parent_args:
                subprocess.run(
                    ["git", "-C", repo_root, "read-tree", parent_args[1]],
                    env=env,
                    capture_output=True,
                    timeout=15,
                )
            add_res = subprocess.run(
                ["git", "-C", repo_root, "add", "-A"],
                env=env,
                capture_output=True,
                timeout=30,
            )
            if add_res.returncode != 0:
                return None

            tree_res = subprocess.run(
                ["git", "-C", repo_root, "write-tree"],
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            if tree_res.returncode != 0 or not tree_res.stdout.strip():
                return None
            tree_sha = tree_res.stdout.strip()

            msg = f"codex-forge best snapshot {run_id} {stage_id} score={score:.2f}"
            commit_res = subprocess.run(
                ["git", "-C", repo_root, "commit-tree", tree_sha, *parent_args, "-m", msg],
                capture_output=True,
                text=True,
                timeout=15,
            )
            if commit_res.returncode != 0 or not commit_res.stdout.strip():
                return None
            commit_sha = commit_res.stdout.strip()

            safe_run = re.sub(r"[^A-Za-z0-9._-]+", "_", run_id)
            safe_stage = re.sub(r"[^A-Za-z0-9._-]+", "_", stage_id)
            ref_name = f"refs/codex-forge/best/{safe_run}/{safe_stage}"
            upd = subprocess.run(
                ["git", "-C", repo_root, "update-ref", ref_name, commit_sha],
                capture_output=True,
                timeout=10,
            )
            if upd.returncode == 0:
                return f"{ref_name} ({commit_sha[:8]})"
    except Exception:
        return None
    return None


def _codex_home_dir() -> Path:
    env_home = os.environ.get("CODEX_HOME")
    if env_home and env_home.strip():
        return Path(env_home.strip())
    return Path.home() / ".codex"


def _read_codex_config_and_catalog() -> dict[str, Any]:
    """Read local `~/.codex/config.toml` and optional `model_catalog_json` (cached by mtime)."""
    global _CODEX_CFG_CACHE_SIG, _CODEX_CFG_CACHE_VAL
    codex_dir = _codex_home_dir()
    cfg_path = codex_dir / "config.toml"
    defaults: dict[str, Any] = {
        "model": "",
        "reasoning_effort": "",
        "sandbox": "workspace-write",
        "approval_policy": "never",
        "model_provider": "",
        "enabled_reasoning_efforts": [],
        "catalog_models": [],
    }
    try:
        cfg_stat = cfg_path.stat()
        cfg_mtime = cfg_stat.st_mtime_ns
    except OSError:
        return defaults

    with _CODEX_CFG_CACHE_LOCK:
        if _CODEX_CFG_CACHE_VAL is not None and _CODEX_CFG_CACHE_SIG is not None:
            cached_dir, cached_cfg_mt, cached_cat_mt = _CODEX_CFG_CACHE_SIG
            if cached_dir == str(codex_dir) and cached_cfg_mt == cfg_mtime:
                cat_path_str = _CODEX_CFG_CACHE_VAL.get("_cat_path", "")
                cur_cat_mt = 0
                if cat_path_str:
                    try:
                        cur_cat_mt = os.stat(cat_path_str).st_mtime_ns
                    except OSError:
                        cur_cat_mt = -1
                if cur_cat_mt == cached_cat_mt:
                    return {k: v for k, v in _CODEX_CFG_CACHE_VAL.items() if k != "_cat_path"}

    import tomllib

    try:
        cfg = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return defaults

    if isinstance(cfg.get("model"), str):
        defaults["model"] = cfg["model"].strip()
    if isinstance(cfg.get("model_reasoning_effort"), str):
        defaults["reasoning_effort"] = cfg["model_reasoning_effort"].strip()
    if isinstance(cfg.get("sandbox_mode"), str) and cfg["sandbox_mode"].strip():
        defaults["sandbox"] = normalize_sandbox_mode(cfg["sandbox_mode"])
    if isinstance(cfg.get("approval_policy"), str) and cfg["approval_policy"].strip():
        defaults["approval_policy"] = cfg["approval_policy"].strip()
    if isinstance(cfg.get("model_provider"), str):
        defaults["model_provider"] = cfg["model_provider"].strip()

    desktop_cfg = cfg.get("desktop")
    if isinstance(desktop_cfg, dict) and isinstance(desktop_cfg.get("enabled-reasoning-efforts"), list):
        defaults["enabled_reasoning_efforts"] = [
            str(x).strip() for x in desktop_cfg["enabled-reasoning-efforts"] if str(x).strip()
        ]

    cat_path_str = ""
    cat_mtime = 0
    cat_rel = cfg.get("model_catalog_json")
    if isinstance(cat_rel, str) and cat_rel.strip():
        cat_path = Path(cat_rel.strip())
        if not cat_path.is_absolute():
            cat_path = codex_dir / cat_path
        cat_path_str = str(cat_path)
        try:
            cat_mtime = cat_path.stat().st_mtime_ns
            raw_cat = json.loads(cat_path.read_text(encoding="utf-8"))
            models_arr = raw_cat.get("models") if isinstance(raw_cat, dict) else []
            parsed: list[dict[str, Any]] = []
            for item in models_arr or []:
                if not isinstance(item, dict):
                    continue
                mid = str(item.get("slug") or item.get("model") or item.get("id") or "").strip()
                if not mid:
                    continue
                efforts: list[dict[str, str]] = []
                for ef in item.get("supported_reasoning_levels") or []:
                    if isinstance(ef, dict):
                        val = str(ef.get("effort") or ef.get("reasoningEffort") or "").strip()
                        if val:
                            efforts.append({"effort": val, "description": str(ef.get("description") or "").strip()})
                parsed.append(
                    {
                        "id": mid,
                        "display_name": str(item.get("display_name") or item.get("displayName") or mid).strip(),
                        "description": str(item.get("description") or "").strip(),
                        "is_default": False,
                        "default_reasoning_effort": str(item.get("default_reasoning_level") or "").strip(),
                        "supported_reasoning_efforts": efforts,
                    }
                )
            defaults["catalog_models"] = parsed
        except Exception:
            pass

    with _CODEX_CFG_CACHE_LOCK:
        _CODEX_CFG_CACHE_SIG = (str(codex_dir), cfg_mtime, cat_mtime)
        _CODEX_CFG_CACHE_VAL = {**defaults, "_cat_path": cat_path_str}
    return defaults


def _clean_model_display(mid: str, raw_display: str) -> tuple[str, str]:
    """Return (clean_label, provider_tag) for a registered Codex model."""
    provider_tag = ""
    if "/" in mid:
        provider_tag = mid.split("/", 1)[0].strip()
    label = (raw_display or mid).strip()
    if "·" in label:
        head, tail = label.split("·", 1)
        label = head.strip()
        if not provider_tag:
            provider_tag = tail.strip()
    elif "/" in label:
        label = label.rsplit("/", 1)[-1].strip()
    return label or mid, provider_tag


def _model_sort_key(item: dict[str, Any], config_default_model: str) -> tuple[Any, ...]:
    mid = str(item.get("id") or "")
    low = mid.lower()
    is_cfg = 0 if (config_default_model and mid == config_default_model) else 1
    is_gpt = 0 if ("gpt" in low or "o1" in low or "o3" in low or "o4" in low or "codex" in low) else 1
    nums = [int(n) for n in re.findall(r"\d+", low)]
    ver_major = -nums[0] if len(nums) >= 1 else 0
    ver_minor = -nums[1] if len(nums) >= 2 else 0
    return (is_cfg, is_gpt, ver_major, ver_minor, low)


def _file_uri_to_path(uri: str) -> str:
    """Convert a file:/// URI from Antigravity project JSON into a local filesystem path."""
    raw = (uri or "").strip()
    if not raw:
        return ""
    if not raw.lower().startswith("file://"):
        return os.path.normpath(raw)
    import urllib.parse

    parsed = urllib.parse.urlparse(raw)
    decoded = urllib.parse.unquote(parsed.path or "")
    if parsed.netloc and parsed.netloc.lower() not in ("", "localhost"):
        decoded = f"//{parsed.netloc}{decoded}"
    # Windows drive path comes through as /c:/Users/...
    if os.name == "nt" and re.match(r"^/[A-Za-z]:/", decoded):
        decoded = decoded[1:]
    elif re.match(r"^/[A-Za-z]:/", decoded):
        decoded = decoded[1:]
    return os.path.normpath(decoded)


def _read_antigravity_projects(force_refresh: bool = False) -> list[dict[str, str]]:
    """Discover local Antigravity projects from ~/.gemini/config/projects/*.json (cached 30s)."""
    global _PROJECTS_CACHE_TS, _PROJECTS_CACHE_VAL
    now_t = time.monotonic()
    with _PROJECTS_CACHE_LOCK:
        if not force_refresh and _PROJECTS_CACHE_TS > 0 and (now_t - _PROJECTS_CACHE_TS) < 30.0:
            return list(_PROJECTS_CACHE_VAL)

    proj_dir = Path.home() / ".gemini" / "config" / "projects"
    if not proj_dir.is_dir():
        return []

    entries: list[tuple[float, dict[str, str]]] = []
    seen_cwds: set[str] = set()
    try:
        json_files = sorted(
            proj_dir.glob("*.json"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
            reverse=True,
        )
    except Exception:
        return []

    for fp in json_files:
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        resources = (data.get("projectResources") or {}).get("resources") or []
        folder_uri = ""
        for res in resources:
            if not isinstance(res, dict):
                continue
            if isinstance(res.get("gitFolder"), dict) and res["gitFolder"].get("folderUri"):
                folder_uri = str(res["gitFolder"]["folderUri"])
                break
            if isinstance(res.get("folderUri"), str) and res["folderUri"].strip():
                folder_uri = str(res["folderUri"])
                break
        cwd = _file_uri_to_path(folder_uri) if folder_uri else ""
        if not cwd:
            continue
        norm_key = os.path.normcase(os.path.normpath(cwd))
        if norm_key in seen_cwds:
            continue
        seen_cwds.add(norm_key)
        name = str(data.get("name") or "").strip() or _basename(cwd)
        pid = str(data.get("id") or fp.stem)
        try:
            mtime = fp.stat().st_mtime
        except Exception:
            mtime = 0.0
        entries.append((mtime, {"id": pid, "name": name, "cwd": cwd}))

    entries.sort(key=lambda item: item[0], reverse=True)
    result = [item[1] for item in entries]
    with _PROJECTS_CACHE_LOCK:
        _PROJECTS_CACHE_VAL = list(result)
        _PROJECTS_CACHE_TS = time.monotonic()
    return result


def _normalize_approval_policy(policy: Optional[str]) -> str:
    p = (policy or "never").strip().lower()
    if p in ("on-request", "onrequest", "ask", "untrusted"):
        return "on-request"
    return "never"


_PLAN_LABELS: dict[str, str] = {
    "free": "Free",
    "go": "Go",
    "plus": "Plus",
    "pro": "Pro",
    "prolite": "Pro Lite",
    "promax": "Pro Max",
    "team": "Team",
    "self_serve_business_prolite": "Business",
    "self_serve_business_usage_based": "Business",
    "business": "Business",
    "ent26": "Enterprise",
    "enterprise_cbp_automation": "Enterprise",
    "enterprise_cbp_usage_based": "Enterprise",
    "enterprise": "Enterprise",
    "edu": "Edu",
    "edu_plus": "Edu Plus",
    "edu_pro": "Edu Pro",
    "sci": "Science",
    "sci_plus": "Science Plus",
}


def _format_plan_label(plan_type: Optional[str]) -> str:
    key = (plan_type or "").strip().lower()
    if not key or key == "unknown":
        return ""
    return _PLAN_LABELS.get(key, key.replace("_", " ").title())


def _format_window_label(slot: str, mins: Optional[int]) -> str:
    if isinstance(mins, int) and mins > 0:
        if mins == 10080:
            return "Weekly limit"
        if mins % 10080 == 0:
            return f"{mins // 10080}w limit"
        if mins == 1440:
            return "Daily limit"
        if mins % 1440 == 0:
            return f"{mins // 1440}d limit"
        if mins % 60 == 0:
            return f"{mins // 60}h limit"
        return f"{mins}m limit"
    return "Weekly limit" if slot == "secondary" else "Primary limit"


def _normalize_rate_limit_window(slot: str, raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    used_raw = raw.get("usedPercent")
    if used_raw is None:
        used_raw = raw.get("used_percent")
    if not isinstance(used_raw, (int, float)):
        return None
    used_pct = max(0, min(100, int(round(used_raw))))
    mins_raw = raw.get("windowDurationMins")
    if mins_raw is None:
        mins_raw = raw.get("window_duration_mins")
    mins = int(mins_raw) if isinstance(mins_raw, (int, float)) and mins_raw > 0 else None
    resets_raw = raw.get("resetsAt")
    if resets_raw is None:
        resets_raw = raw.get("resets_at")
    resets_at = int(resets_raw) if isinstance(resets_raw, (int, float)) and resets_raw > 0 else None
    return {
        "slot": slot,
        "label": _format_window_label(slot, mins),
        "used_percent": used_pct,
        "remaining_percent": max(0, 100 - used_pct),
        "window_duration_mins": mins,
        "resets_at": resets_at,
    }


def _normalize_rate_limit_bucket(limit_key: str, snap: Any) -> Optional[dict[str, Any]]:
    if not isinstance(snap, dict):
        return None
    limit_id = str(snap.get("limitId") or snap.get("limit_id") or limit_key or "codex").strip() or "codex"
    limit_name = str(snap.get("limitName") or snap.get("limit_name") or "").strip()
    if not limit_name:
        limit_name = "Codex" if limit_id.lower() == "codex" else limit_id

    windows: list[dict[str, Any]] = []
    for slot in ("primary", "secondary"):
        w = _normalize_rate_limit_window(slot, snap.get(slot))
        if w is not None:
            windows.append(w)

    credits_obj: Optional[dict[str, Any]] = None
    raw_credits = snap.get("credits")
    if isinstance(raw_credits, dict):
        has_cr = bool(raw_credits.get("hasCredits") or raw_credits.get("has_credits"))
        unlim = bool(raw_credits.get("unlimited"))
        bal_raw = raw_credits.get("balance")
        bal = str(bal_raw).strip() if bal_raw is not None and str(bal_raw).strip() else None
        if has_cr or unlim or bal:
            credits_obj = {"has_credits": has_cr, "unlimited": unlim, "balance": bal}

    indiv_obj: Optional[dict[str, Any]] = None
    raw_indiv = snap.get("individualLimit") or snap.get("individual_limit")
    if isinstance(raw_indiv, dict) and raw_indiv.get("limit") is not None:
        rem_raw = raw_indiv.get("remainingPercent")
        if rem_raw is None:
            rem_raw = raw_indiv.get("remaining_percent")
        rem_pct = max(0, min(100, int(round(rem_raw)))) if isinstance(rem_raw, (int, float)) else 0
        resets_raw = raw_indiv.get("resetsAt") or raw_indiv.get("resets_at")
        indiv_obj = {
            "used": str(raw_indiv.get("used") or "0"),
            "limit": str(raw_indiv.get("limit") or ""),
            "remaining_percent": rem_pct,
            "resets_at": int(resets_raw) if isinstance(resets_raw, (int, float)) and resets_raw > 0 else None,
        }

    if not windows and credits_obj is None and indiv_obj is None:
        return None

    plan_type = str(snap.get("planType") or snap.get("plan_type") or "").strip().lower() or None
    return {
        "limit_id": limit_id,
        "limit_name": limit_name,
        "plan_type": plan_type,
        "windows": windows,
        "credits": credits_obj,
        "individual_limit": indiv_obj,
        "rate_limit_reached_type": snap.get("rateLimitReachedType") or snap.get("rate_limit_reached_type"),
        "spend_control_reached": snap.get("spendControlReached")
        if "spendControlReached" in snap
        else snap.get("spend_control_reached"),
    }


def _normalize_codex_usage(
    account_res: Optional[dict[str, Any]],
    limits_res: Optional[dict[str, Any]],
) -> Optional[dict[str, Any]]:
    if not isinstance(limits_res, dict):
        return None

    acct = account_res.get("account") if isinstance(account_res, dict) else None
    acct_plan = str(acct.get("planType") or "").strip().lower() if isinstance(acct, dict) else ""
    acct_email = str(acct.get("email") or "").strip() if isinstance(acct, dict) else ""
    acct_ws = str(acct.get("workspaceName") or "").strip() if isinstance(acct, dict) else ""

    buckets: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    by_id = limits_res.get("rateLimitsByLimitId")
    if isinstance(by_id, dict) and by_id:
        ordered_keys = sorted(by_id.keys(), key=lambda k: (0 if str(k).lower() == "codex" else 1, str(k).lower()))
        for k in ordered_keys:
            b = _normalize_rate_limit_bucket(str(k), by_id[k])
            if b is not None and b["limit_id"] not in seen_ids:
                seen_ids.add(b["limit_id"])
                buckets.append(b)

    if not buckets and isinstance(limits_res.get("rateLimits"), dict):
        b = _normalize_rate_limit_bucket("codex", limits_res["rateLimits"])
        if b is not None:
            buckets.append(b)

    if not buckets:
        return None

    plan_type = acct_plan or (buckets[0].get("plan_type") or "")
    ordinary = limits_res.get("ordinaryUsageAllowed")
    return {
        "available": True,
        "plan_type": plan_type or None,
        "plan_label": _format_plan_label(plan_type),
        "email": acct_email or None,
        "workspace_name": acct_ws or None,
        "ordinary_usage_allowed": ordinary if isinstance(ordinary, bool) else None,
        "buckets": buckets,
        "fetched_at_ms": now_ms(),
    }


def _should_probe_codex_account(cfg: dict[str, Any]) -> bool:
    """Fast 0ms heuristic to decide whether to auto-probe ChatGPT subscription quota before app-server starts."""
    codex_dir = _codex_home_dir()
    auth_path = codex_dir / "auth.json"
    if auth_path.is_file():
        try:
            auth_data = json.loads(auth_path.read_text(encoding="utf-8"))
            if isinstance(auth_data, dict):
                mode = str(auth_data.get("auth_mode") or "").strip().lower()
                tokens = auth_data.get("tokens")
                if mode == "chatgpt" or (isinstance(tokens, dict) and bool(tokens)):
                    return True
        except Exception:
            pass
    provider = str(cfg.get("model_provider") or "").strip().lower()
    return provider in ("", "openai", "chatgpt")


_SUBAGENT_DEVELOPER_INSTRUCTIONS = (
    "You are running as a focused Antigravity coding subagent under Gemini's orchestration.\n"
    "- Minimize serial round-trips: batch read-only file inspections into 1-2 commands and edit cohesively before running verification once.\n"
    "- Never run web_search for local or workspace frameworks/files.\n"
    "- Follow strict YAGNI minimalism: build ONLY what was requested (no unrequested settings pages, slash commands, or defensive fallback chains).\n"
    "- Last-Message Handoff Rule: once edits and verification finish, output one concise final summary (files changed, checks run, key findings) and STOP immediately without trailing tool calls."
)

_READONLY_ROLE_SUFFIX = (
    "\n- Read-only role: inspect files and report concrete file paths, line numbers, and findings without modifying workspace files."
)


def _developer_instructions_for_role(role: str = "") -> str:
    r = (role or "").strip().lower()
    if r in ("explorer", "reviewer"):
        return _SUBAGENT_DEVELOPER_INSTRUCTIONS + _READONLY_ROLE_SUFFIX
    return _SUBAGENT_DEVELOPER_INSTRUCTIONS


class _ActiveTurnState:
    def __init__(self, run_id: str, stage_id: str, round_num: int) -> None:
        self.run_id = run_id
        self.stage_id = stage_id
        self.round_num = round_num
        self.turn_id: Optional[str] = None
        self.started_at_ms: int = now_ms()
        self.last_activity_ms: int = self.started_at_ms
        self.done: bool = False
        self.interrupting: bool = False
        self.turn_status: str = "inProgress"
        self.receipt: Optional[dict[str, Any]] = None
        self.error_message: Optional[str] = None
        self.running_command_pids: dict[str, str] = {}
        self.pending_steers: list[dict[str, str]] = []
        self.cond = threading.Condition()


class _PendingApproval:
    def __init__(
        self,
        approval_id: str,
        run_id: str,
        method: str,
        kind: str,
        title: str,
        detail: str,
        params: dict[str, Any],
    ) -> None:
        self.approval_id = approval_id
        self.run_id = run_id
        self.method = method
        self.kind = kind
        self.title = title
        self.detail = detail
        self.params = params
        self.created_at_ms = now_ms()
        self.event = threading.Event()
        self.decision: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "approval_id": self.approval_id,
            "run_id": self.run_id,
            "method": self.method,
            "kind": self.kind,
            "title": self.title,
            "detail": self.detail,
            "created_at_ms": self.created_at_ms,
        }


class RunManager:
    """Coordinates Codex Forge runs, persistent thread reuse, live notifications, and reviews."""

    def __init__(
        self,
        store: TraceStore,
        client: Optional[CodexAppServerClient] = None,
        codex_bin: Optional[str] = None,
        plugin_root: Optional[Path] = None,
    ) -> None:
        self.store = store
        self.plugin_root: Optional[Path] = Path(plugin_root) if plugin_root else None
        self.client = client or CodexAppServerClient(codex_bin=codex_bin)
        self.client.set_notification_handler(self.handle_notification)
        if hasattr(self.client, "set_approval_handler"):
            self.client.set_approval_handler(self.handle_approval_request)

        self._lock = threading.RLock()
        self._settings_changed_handler: Optional[Any] = None
        self._thread_to_run: dict[str, str] = {}
        self._active_turns: dict[str, _ActiveTurnState] = {}
        self._pending_approvals: dict[str, _PendingApproval] = {}
        self._approval_seq = 0
        self._last_receipts: dict[str, dict[str, Any]] = {}
        self._models_cache: Optional[dict[str, Any]] = None
        self._models_cache_ts: float = 0.0
        self._usage_cache: Optional[dict[str, Any]] = None
        self._usage_cache_ready: bool = False
        self._usage_cache_ts: float = 0.0
        self._warmup_started: bool = False
        self._meta_refresh_inflight: bool = False
        self._focused_by_conv: dict[str, tuple[str, int]] = {}
        self._panel_seen_by_conv: dict[str, int] = {}
        self._archive_sync_ts: float = 0.0
        self._archive_sync_inflight: bool = False
        self._archive_sync_thread: Optional[threading.Thread] = None
        self._archive_sync_op_lock = threading.Lock()
        self._archive_query_fn: Optional[Any] = None
        self._rollout_backfill_checked: set[str] = set()
        self._closed: bool = False
        self._user_prefs: dict[str, Optional[str]] = {
            "model": None,
            "reasoning_effort": None,
            "sandbox": None,
            "approval_policy": None,
        }

        # Re-hydrate thread_id -> run_id map from persisted runs
        self._index_existing_runs()
        # Keep plugin rule file in sync with persisted trigger mode
        self._sync_plugin_trigger_rule(self.get_plugin_settings()["subagent_trigger_mode"])

    def set_settings_changed_handler(self, handler: Optional[Any]) -> None:
        self._settings_changed_handler = handler

    def get_plugin_settings(self) -> dict[str, Any]:
        return self.store.load_settings()

    @staticmethod
    def _render_trigger_rule_markdown(mode: str) -> str:
        scope_line = (
            "- Always pass your current `Conversation ID` (from `<user_information>`) as `conversation_id` when calling "
            "`forge_invoke`, `forge_create_run`, or `forge_open_panel` so each Codex session is strictly bound to and archived with its parent conversation.\n"
            "- **Gemini plans & researches → Codex executes fast**: Do codebase research, intent alignment, and exact architecture specs in Gemini first, then brief Codex with concrete file paths/contracts (and optional `parent_steps=\"0-N\"` or `\"recent\"` to hand off parent steps directly) so Codex never wastes 20+ commands re-exploring files or running `web_search` on local codebases.\n"
            "- **Native step inspection (`step x~xxx`)**: Every Codex run writes a compact 1-line-per-step `transcript.jsonl` (Line `N` = `step N`). Inspect any step range directly with `read_file(Path=transcript_path, StartLine=X, EndLine=Y)` (and `events.jsonl` line `N` only when `truncated_fields` is present) — identical to Antigravity native subagents.\n"
            "- **Efficiency, minimalism & scope discipline**: Prefer `reasoning_effort=\"medium\"` for scaffolding, UI/CSS, docs, packaging, and routine edits; reserve `high` for core architecture or hard debugging (never `xhigh`/`max` unless requested). Build ONLY what the user asked for (YAGNI — no unrequested settings pages, slash commands, or defensive fallback layers), cap tests explicitly (≤3–8 focused smoke tests for scaffolding/foundation), batch read-only commands, and use explicit `HARD STOP` boundaries.\n"
        )
        if mode == "manual":
            return (
                "# Codex Forge Subagent Trigger Policy\n\n"
                "- **Current mode**: `manual` (必须用户命令触发 / User command only).\n"
                "- **DO NOT** proactively invoke `codex-forge` (`forge_invoke`, `forge_create_run`) on your own.\n"
                "- Only invoke the Codex subagent when the user explicitly commands or asks to use Codex in this conversation, "
                "and pass `user_requested: true` on the tool call.\n"
                + scope_line
            )
        return (
            "# Codex Forge Subagent Trigger Policy\n\n"
            "- **Current mode**: `auto` (模型可自行触发 / Model can auto-trigger).\n"
            "- You may proactively delegate suitable coding, debugging, refactoring, or verification tasks to the local Codex "
            "subagent (`codex-forge` skill / `codex-forge_forge` MCP tools) whenever helpful, as well as when requested by the user.\n"
            + scope_line
        )

    def _sync_plugin_trigger_rule(self, mode: str) -> None:
        if not self.plugin_root:
            return
        try:
            rule_path = self.plugin_root / "rules" / "AGENTS.md"
            rule_path.parent.mkdir(parents=True, exist_ok=True)
            content = self._render_trigger_rule_markdown(mode)
            if rule_path.is_file():
                try:
                    if rule_path.read_text(encoding="utf-8") == content:
                        return
                except OSError:
                    pass
            tmp = rule_path.with_suffix(".md.tmp")
            tmp.write_text(content, encoding="utf-8")
            os.replace(tmp, rule_path)
        except OSError:
            pass

    def update_plugin_settings(self, *, subagent_trigger_mode: Optional[str] = None) -> dict[str, Any]:
        updates: dict[str, Any] = {}
        if subagent_trigger_mode is not None:
            norm = str(subagent_trigger_mode).strip().lower()
            if norm not in ("auto", "manual"):
                raise ValueError(f"Unsupported subagent_trigger_mode: {subagent_trigger_mode}")
            updates["subagent_trigger_mode"] = norm
        saved = self.store.save_settings(updates)
        self._sync_plugin_trigger_rule(saved["subagent_trigger_mode"])
        handler = self._settings_changed_handler
        if callable(handler):
            try:
                handler(saved)
            except Exception:
                pass
        return {
            "ok": True,
            "action": "set_plugin_settings",
            "plugin_settings": saved,
        }

    def start_background_warmup(self) -> None:
        """Non-blocking background warmup of local caches + `codex app-server` + ephemeral thread.

        Eliminates ~250ms process spawn + ~2s cold `thread/start` latency from the user's first prompt.
        """
        if os.environ.get("CODEX_FORGE_DISABLE_WARMUP") == "1":
            return
        with self._lock:
            if self._warmup_started:
                return
            self._warmup_started = True

        def _warm() -> None:
            try:
                _read_antigravity_projects()
                self.get_registered_models(force_refresh=False, allow_spawn=False)
            except Exception:
                pass
            try:
                warm_cwd = os.getcwd()
                latest_runs = self.store.list_runs(limit=1)
                if latest_runs and latest_runs[0].get("cwd"):
                    warm_cwd = str(latest_runs[0]["cwd"])
                if hasattr(self.client, "warmup"):
                    self.client.warmup(cwd=warm_cwd)
                elif hasattr(self.client, "ensure_started"):
                    self.client.ensure_started()
                # Refresh models & usage once app-server is warm and push update to any open UI
                self.get_registered_models(force_refresh=False, allow_spawn=True)
                self.get_codex_usage(force_refresh=False, allow_spawn=True)
                rid = latest_runs[0]["run_id"] if latest_runs else ""
                self.store.notify_stream_change(rid)
            except Exception:
                pass

        threading.Thread(target=_warm, name="codex-forge-warmup", daemon=True).start()

    def _trigger_async_meta_refresh(self, notify_run_id: str = "") -> None:
        with self._lock:
            if self._meta_refresh_inflight:
                return
            self._meta_refresh_inflight = True

        def _refresh() -> None:
            try:
                self.get_registered_models(force_refresh=False, allow_spawn=True)
                self.get_codex_usage(force_refresh=False, allow_spawn=True)
                self.store.notify_stream_change(notify_run_id)
            except Exception:
                pass
            finally:
                with self._lock:
                    self._meta_refresh_inflight = False

        threading.Thread(target=_refresh, name="codex-meta-refresh", daemon=True).start()

    def get_registered_models(self, force_refresh: bool = False, *, allow_spawn: bool = True) -> dict[str, Any]:
        """Return registered Codex models (from live `model/list` or `~/.codex` catalog) and config defaults."""
        now_t = time.monotonic()
        with self._lock:
            if not force_refresh and self._models_cache is not None and (now_t - self._models_cache_ts) < 60.0:
                return dict(self._models_cache)

        cfg = _read_codex_config_and_catalog()
        raw_models: list[dict[str, Any]] = []
        source = "catalog"

        client_running = bool(getattr(self.client, "is_running", False))
        wants_rpc = force_refresh or client_running or not cfg["catalog_models"]
        should_query_rpc = wants_rpc and (allow_spawn or client_running or force_refresh)
        if should_query_rpc and hasattr(self.client, "model_list"):
            try:
                rpc_models = self.client.model_list(include_hidden=False)
                if rpc_models:
                    raw_models = rpc_models
                    source = "app-server"
            except Exception:
                pass
        elif wants_rpc and not allow_spawn and not client_running:
            self._trigger_async_meta_refresh()

        if not raw_models:
            raw_models = list(cfg["catalog_models"])
            source = "catalog" if raw_models else "config"

        cfg_default_model = cfg.get("model") or ""
        if not raw_models and cfg_default_model:
            raw_models = [
                {
                    "id": cfg_default_model,
                    "display_name": cfg_default_model,
                    "description": "",
                    "is_default": True,
                    "default_reasoning_effort": cfg.get("reasoning_effort") or "medium",
                    "supported_reasoning_efforts": [
                        {"effort": e, "description": ""} for e in ("low", "medium", "high", "xhigh", "max")
                    ],
                }
            ]

        cleaned: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for m in raw_models:
            mid = str(m.get("id") or "").strip()
            if not mid or mid in seen_ids:
                continue
            # Never include Gemini models in the Codex model selector
            if "gemini" in mid.lower():
                continue
            seen_ids.add(mid)
            label, provider_tag = _clean_model_display(mid, str(m.get("display_name") or mid))
            efforts = m.get("supported_reasoning_efforts") or []
            if not efforts:
                efforts = [{"effort": e, "description": ""} for e in ("low", "medium", "high", "xhigh")]
            def_eff = str(m.get("default_reasoning_effort") or cfg.get("reasoning_effort") or "medium").strip()
            low_id = mid.lower()
            family = "openai" if any(k in low_id for k in ("gpt", "o1", "o3", "o4", "codex")) else "other"
            cleaned.append(
                {
                    "id": mid,
                    "display_name": label,
                    "provider_tag": provider_tag,
                    "family": family,
                    "description": str(m.get("description") or "").strip(),
                    "is_default": bool(mid == cfg_default_model or (not cfg_default_model and m.get("is_default"))),
                    "default_reasoning_effort": def_eff,
                    "supported_reasoning_efforts": efforts,
                }
            )

        cleaned.sort(key=lambda item: _model_sort_key(item, cfg_default_model))

        payload = {
            "models": cleaned,
            "defaults": {
                "model": cfg_default_model or (cleaned[0]["id"] if cleaned else ""),
                "reasoning_effort": cfg.get("reasoning_effort") or "medium",
                "sandbox": cfg.get("sandbox") or "workspace-write",
                "approval_policy": cfg.get("approval_policy") or "never",
                "model_provider": cfg.get("model_provider") or "codex",
                "source": source,
            },
        }
        with self._lock:
            self._models_cache = payload
            self._models_cache_ts = now_t
        return dict(payload)

    def get_codex_usage(self, force_refresh: bool = False, *, allow_spawn: bool = True) -> Optional[dict[str, Any]]:
        """Query logged-in Codex ChatGPT subscription rate limits if available; returns None otherwise."""
        now_t = time.monotonic()
        with self._lock:
            if not force_refresh and self._usage_cache_ready and (now_t - self._usage_cache_ts) < 60.0:
                return dict(self._usage_cache) if isinstance(self._usage_cache, dict) else None

        if not hasattr(self.client, "account_rate_limits_read"):
            with self._lock:
                self._usage_cache = None
                self._usage_cache_ready = True
                self._usage_cache_ts = now_t
            return None

        cfg = _read_codex_config_and_catalog()
        client_running = bool(getattr(self.client, "is_running", False))
        should_probe = (
            force_refresh
            or client_running
            or _should_probe_codex_account(cfg)
        )
        if not should_probe:
            with self._lock:
                self._usage_cache = None
                self._usage_cache_ready = True
                self._usage_cache_ts = now_t
            return None

        if not allow_spawn and not client_running and not force_refresh:
            self._trigger_async_meta_refresh()
            with self._lock:
                return dict(self._usage_cache) if isinstance(self._usage_cache, dict) else None

        usage: Optional[dict[str, Any]] = None
        try:
            acct_res: Optional[dict[str, Any]] = None
            if hasattr(self.client, "account_read"):
                acct_res = self.client.account_read(refresh_token=False)
                acct = acct_res.get("account") if isinstance(acct_res, dict) else None
                if not isinstance(acct, dict) or str(acct.get("type") or "").strip().lower() != "chatgpt":
                    with self._lock:
                        self._usage_cache = None
                        self._usage_cache_ready = True
                        self._usage_cache_ts = now_t
                    return None
            limits_res = self.client.account_rate_limits_read()
            usage = _normalize_codex_usage(acct_res, limits_res)
        except Exception:
            usage = None

        with self._lock:
            self._usage_cache = usage
            self._usage_cache_ready = True
            self._usage_cache_ts = now_t
        return dict(usage) if isinstance(usage, dict) else None

    def _merge_rate_limits_notification(self, params: dict[str, Any]) -> None:
        raw_snap = params.get("rateLimits") if isinstance(params, dict) else None
        bucket = _normalize_rate_limit_bucket("codex", raw_snap)
        if bucket is None:
            return
        with self._lock:
            prev = dict(self._usage_cache) if isinstance(self._usage_cache, dict) else None
            if prev is not None:
                buckets = [dict(b) for b in (prev.get("buckets") or []) if isinstance(b, dict)]
                replaced = False
                for idx, existing in enumerate(buckets):
                    if existing.get("limit_id") == bucket["limit_id"]:
                        # Preserve non-null plan_type if sparse update omits it
                        if not bucket.get("plan_type") and existing.get("plan_type"):
                            bucket["plan_type"] = existing["plan_type"]
                        buckets[idx] = bucket
                        replaced = True
                        break
                if not replaced:
                    buckets.append(bucket)
                plan_type = prev.get("plan_type") or bucket.get("plan_type")
                prev["buckets"] = buckets
                if plan_type:
                    prev["plan_type"] = plan_type
                    prev["plan_label"] = _format_plan_label(str(plan_type))
                prev["fetched_at_ms"] = now_ms()
                self._usage_cache = prev
            else:
                plan_type = bucket.get("plan_type") or ""
                self._usage_cache = {
                    "available": True,
                    "plan_type": plan_type or None,
                    "plan_label": _format_plan_label(plan_type),
                    "email": None,
                    "workspace_name": None,
                    "ordinary_usage_allowed": None,
                    "buckets": [bucket],
                    "fetched_at_ms": now_ms(),
                }
            self._usage_cache_ready = True
            self._usage_cache_ts = time.monotonic()

    def update_run_config(
        self,
        run_id: str = "",
        *,
        model: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
        sandbox: Optional[str] = None,
        approval_policy: Optional[str] = None,
    ) -> dict[str, Any]:
        """Update selected model / reasoning effort / sandbox / approval policy for the run and future chats."""
        clean_model = model.strip() if isinstance(model, str) and model.strip() else None
        clean_effort = reasoning_effort.strip().lower() if isinstance(reasoning_effort, str) and reasoning_effort.strip() else None
        clean_sandbox = normalize_sandbox_mode(sandbox) if isinstance(sandbox, str) and sandbox.strip() else None
        clean_approval = _normalize_approval_policy(approval_policy) if isinstance(approval_policy, str) and approval_policy.strip() else None

        with self._lock:
            if clean_model is not None:
                self._user_prefs["model"] = clean_model
            if clean_effort is not None:
                self._user_prefs["reasoning_effort"] = clean_effort
            if clean_sandbox is not None:
                self._user_prefs["sandbox"] = clean_sandbox
            if clean_approval is not None:
                self._user_prefs["approval_policy"] = clean_approval

        resolved = (run_id or "").strip()
        updated_meta = None
        if resolved and self.store.load_meta(resolved) is not None:
            def _apply(m: dict[str, Any]) -> None:
                if clean_model is not None:
                    m["model"] = clean_model
                if clean_effort is not None:
                    m["reasoning_effort"] = clean_effort
                if clean_sandbox is not None:
                    m["sandbox"] = clean_sandbox
                if clean_approval is not None:
                    m["approval_policy"] = clean_approval

            updated_meta = self.store.update_meta(resolved, _apply)

        return {
            "ok": True,
            "action": "set_config",
            "run_id": resolved,
            "model": clean_model or (updated_meta.get("model") if updated_meta else self._user_prefs["model"]),
            "reasoning_effort": clean_effort or (updated_meta.get("reasoning_effort") if updated_meta else self._user_prefs["reasoning_effort"]),
            "sandbox": clean_sandbox or (updated_meta.get("sandbox") if updated_meta else self._user_prefs["sandbox"]),
            "approval_policy": clean_approval or (updated_meta.get("approval_policy") if updated_meta else self._user_prefs["approval_policy"]),
            "run": updated_meta,
        }

    def _index_existing_runs(self) -> None:
        for summary in self.store.list_runs(limit=200):
            tid = summary.get("thread_id")
            if tid:
                self._thread_to_run[tid] = summary["run_id"]

    # ------------------------------------------------------------------
    # Run Creation & Inspection
    # ------------------------------------------------------------------

    def set_archive_query_fn(self, fn: Optional[Any]) -> None:
        self._archive_query_fn = fn

    def sync_archive_states(
        self,
        *,
        conversation_id: Optional[str] = None,
        force: bool = False,
    ) -> dict[str, bool]:
        """Synchronize `archived` status for runs whose parent Antigravity conversation was archived/deleted.

        When `force=False`, runs asynchronously on a background daemon thread so panel boot,
        `forge_open_panel`, `forge_app_state`, and inline cards NEVER block on HTTP round-trips.
        """
        now_t = time.monotonic()
        with self._lock:
            if self._closed:
                return {}
            qfn = self._archive_query_fn
            if not force:
                if self._archive_sync_inflight or (now_t - self._archive_sync_ts) < 12.0:
                    return {}
                if qfn is None and not (
                    os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
                    and os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
                ):
                    self._archive_sync_ts = now_t
                    return {}
                self._archive_sync_ts = now_t
                self._archive_sync_inflight = True
            else:
                self._archive_sync_ts = now_t

        cids: Optional[set[str]] = None
        if conversation_id and is_real_conversation_id(conversation_id):
            cids = {conversation_id.strip()}

        def _do_sync() -> dict[str, bool]:
            try:
                if self._closed:
                    return {}
                with self._archive_sync_op_lock:
                    if self._closed:
                        return {}
                    changed = sync_runs_archive_on_disk(
                        self.store.data_dir,
                        conversation_ids=cids,
                        query_fn=qfn or query_conversation_archived,
                    )
                if self._closed:
                    return changed
                for rid, became_archived in changed.items():
                    if became_archived:
                        with self._lock:
                            active = self._active_turns.get(rid)
                        if active is not None and not active.done:
                            try:
                                self.steer(rid, action="interrupt", message="Parent conversation archived", source="system")
                            except Exception:
                                pass
                    self.store.notify_focus_change()
                return changed
            except Exception:
                return {}
            finally:
                if not force:
                    with self._lock:
                        self._archive_sync_inflight = False

        if force:
            return _do_sync()

        t = threading.Thread(target=_do_sync, name="codex-archive-sync", daemon=True)
        with self._lock:
            self._archive_sync_thread = t
        t.start()
        return {}

    def _assert_run_accessible(
        self,
        run_id: str,
        conversation_id: str = "",
        *,
        allow_archived: bool = False,
    ) -> dict[str, Any]:
        meta = self.store.load_meta(run_id)
        if meta is None:
            raise KeyError(f"Unknown run_id: {run_id}")
        owner = str(meta.get("conversation_id") or "").strip()
        if is_real_conversation_id(owner):
            self.sync_archive_states(conversation_id=owner, force=False)
            meta = self.store.load_meta(run_id) or meta
        caller = (conversation_id or "").strip()
        if owner and caller and owner != caller:
            raise PermissionError(
                f"Access denied: Codex session `{run_id}` belongs to another conversation and cannot be opened here."
            )
        if caller.startswith("panel-") and owner != caller:
            raise PermissionError(
                f"Access denied: Codex session `{run_id}` belongs to another conversation and cannot be opened here."
            )
        if bool(meta.get("archived", False)) and not allow_archived:
            raise PermissionError(
                f"Codex session `{run_id}` is archived because its associated Antigravity conversation was archived."
            )
        return meta

    def focus_run(self, run_id: str, conversation_id: str = "") -> dict[str, Any]:
        rid = (run_id or "").strip()
        meta = self._assert_run_accessible(rid, conversation_id=conversation_id, allow_archived=False)
        owner = str(meta.get("conversation_id") or "").strip()
        seq = self.store.notify_focus_change()
        with self._lock:
            self._focused_by_conv[owner] = (rid, seq)
            panel_active = (now_ms() - self._panel_seen_by_conv.get(owner, 0)) < 5000
        return {
            "ok": True,
            "action": "focus_run",
            "run_id": rid,
            "conversation_id": owner,
            "focus_seq": seq,
            "panel_active": panel_active,
        }

    def manage_workspace(
        self,
        run_id: str,
        action: str = "status",
        max_chars: int = 64000,
        *,
        conversation_id: str = "",
    ) -> dict[str, Any]:
        meta = self._assert_run_accessible(
            run_id,
            conversation_id=conversation_id,
            allow_archived=(str(action or "").strip().lower() == "cleanup"),
        )
        act = (action or "status").strip().lower()
        if act == "status":
            return inspect_workspace(meta)
        if act == "diff":
            return diff_workspace(meta, max_chars=max_chars)
        if act == "apply":
            return apply_workspace(meta)
        if act == "cleanup":
            res = cleanup_workspace(meta)
            if res.get("cleaned"):
                self.store.update_meta(run_id, lambda m: m.__setitem__("workspace_cleaned", True))
            return res
        raise ValueError(f"Unsupported workspace action: {action}")

    def create_run(
        self,
        title: str,
        cwd: str,
        goal: str = "",
        stages: Optional[list[Any]] = None,
        *,
        mode: Optional[str] = None,
        workspace: Optional[str] = None,
        conversation_id: str = "",
        target_score: float = 9.5,
        sandbox: Optional[str] = None,
        approval_policy: Optional[str] = None,
        model: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
        git_snapshot: bool = False,
    ) -> dict[str, Any]:
        run_id = f"run-{time.strftime('%Y%m%d-%H%M%S', time.localtime())}-{uuid.uuid4().hex[:6]}"
        norm_stages: list[dict[str, Any]] = []
        for idx, item in enumerate(stages or [], start=1):
            if isinstance(item, str):
                norm_stages.append(
                    {
                        "stage_id": f"stage-{idx}",
                        "title": item.strip() or f"Stage {idx}",
                        "acceptance_criteria": "",
                        "status": "pending",
                        "current_round": 0,
                        "best_score": None,
                        "latest_score": None,
                        "best_git_ref": None,
                        "reviews": [],
                    }
                )
            elif isinstance(item, dict):
                sid = str(item.get("stage_id") or item.get("id") or f"stage-{idx}").strip()
                norm_stages.append(
                    {
                        "stage_id": sid,
                        "title": str(item.get("title") or item.get("name") or sid).strip(),
                        "acceptance_criteria": str(
                            item.get("acceptance_criteria") or item.get("criteria") or item.get("description") or ""
                        ).strip(),
                        "status": "pending",
                        "current_round": 0,
                        "best_score": None,
                        "latest_score": None,
                        "best_git_ref": None,
                        "reviews": [],
                    }
                )

        raw_mode = (mode or "").strip().lower()
        if raw_mode in ("review_preset", "review", "forge", "milestone"):
            effective_mode = "review_preset"
        elif raw_mode in ("subagent", "native", "default", "chat"):
            effective_mode = "subagent"
        else:
            effective_mode = "review_preset" if len(norm_stages) > 1 else "subagent"

        if not norm_stages:
            norm_stages.append(
                {
                    "stage_id": "stage-1",
                    "title": (title.strip() or "Task") if effective_mode == "subagent" else (title.strip() or "Stage 1"),
                    "acceptance_criteria": goal.strip(),
                    "status": "pending",
                    "current_round": 0,
                    "best_score": None,
                    "latest_score": None,
                    "best_git_ref": None,
                    "reviews": [],
                }
            )

        cfg = _read_codex_config_and_catalog()
        with self._lock:
            pref_sandbox = self._user_prefs.get("sandbox")
            pref_approval = self._user_prefs.get("approval_policy")
            pref_model = self._user_prefs.get("model")
            pref_effort = self._user_prefs.get("reasoning_effort")

        eff_sandbox = normalize_sandbox_mode(sandbox or pref_sandbox or cfg.get("sandbox") or "workspace-write")
        eff_approval = _normalize_approval_policy(approval_policy or pref_approval or cfg.get("approval_policy") or "never")
        eff_model = model or pref_model or cfg.get("model") or None
        eff_effort = reasoning_effort or pref_effort or cfg.get("reasoning_effort") or None

        ws_mode = normalize_workspace_mode(workspace)
        ws_info = prepare_workspace(
            os.path.abspath(cwd) if cwd else os.getcwd(),
            ws_mode,
            run_id,
            self.store.data_dir,
        )

        meta: dict[str, Any] = {
            "run_id": run_id,
            "conversation_id": (conversation_id or "").strip(),
            "archived": False,
            "archived_at": None,
            "archived_reason": "",
            "mode": effective_mode,
            "title": title.strip() or "Codex Subagent",
            "cwd": ws_info["workspace_cwd"],
            "workspace_mode": ws_info["workspace_mode"],
            "workspace_backend": ws_info["workspace_backend"],
            "workspace_parent_cwd": ws_info["workspace_parent_cwd"],
            "workspace_parent_repo_root": ws_info["workspace_parent_repo_root"],
            "workspace_root": ws_info["workspace_root"],
            "workspace_branch": ws_info["workspace_branch"],
            "workspace_base_commit": ws_info["workspace_base_commit"],
            "workspace_base_tree": ws_info["workspace_base_tree"],
            "workspace_manifest_path": ws_info["workspace_manifest_path"],
            "workspace_cleaned": False,
            "goal": goal.strip(),
            "target_score": round(max(0.0, min(10.0, float(target_score))), 2),
            "sandbox": eff_sandbox,
            "approval_policy": eff_approval,
            "model": eff_model,
            "reasoning_effort": eff_effort,
            "git_snapshot": bool(git_snapshot),
            "thread_id": None,
            "status": "created",
            "active_stage_id": norm_stages[0]["stage_id"],
            "active_round": 0,
            "active_turn_id": None,
            "active_focus": "Ready" if effective_mode == "subagent" else "Ready to dispatch Stage 1",
            "turn_started_at_ms": None,
            "plan_steps": [],
            "token_usage": {},
            "stages": norm_stages,
            "created_at": iso_now(),
            "created_at_ms": now_ms(),
            "updated_at": iso_now(),
            "updated_at_ms": now_ms(),
        }
        saved = self.store.save_meta(meta)
        return saved

    def invoke_subagent(
        self,
        prompt: str,
        *,
        run_id: str = "",
        stage_id: str = "",
        title: str = "",
        cwd: str = "",
        role: str = "",
        fork_from_run_id: str = "",
        images: Optional[list[str]] = None,
        workspace: Optional[str] = None,
        conversation_id: str = "",
        parent_steps: str = "",
        model: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
        sandbox: Optional[str] = None,
        approval_policy: Optional[str] = None,
        wait_sec: float = 0.0,
    ) -> dict[str, Any]:
        """Unified Antigravity native subagent entrypoint:
        - Without `run_id`: spawns a fresh persistent Codex subagent (`mode='subagent'`) — or forks from
          `fork_from_run_id` via `thread/fork` — and runs `prompt`.
        - With `run_id`: sends a follow-up turn (or auto-steers if already running) on the same `thread_id`.
        """
        text = (prompt or "").strip()
        if not text:
            raise ValueError("Prompt cannot be empty.")

        norm_role = (role or "").strip().lower()
        eff_sandbox = sandbox
        eff_effort = reasoning_effort
        if norm_role in ("explorer", "reviewer"):
            if not eff_sandbox:
                eff_sandbox = "read-only"
            if not eff_effort:
                eff_effort = "medium"

        resolved = (run_id or "").strip()
        meta = (
            self._assert_run_accessible(resolved, conversation_id=conversation_id, allow_archived=False)
            if resolved
            else None
        )

        if meta is None:
            fork_src = (fork_from_run_id or "").strip()
            forked_tid: Optional[str] = None
            fork_cwd = cwd
            if fork_src:
                src_meta = self._assert_run_accessible(fork_src, conversation_id=conversation_id, allow_archived=True)
                src_tid = str(src_meta.get("thread_id") or "").strip()
                if not src_tid:
                    raise ValueError(f"Cannot fork from `{fork_src}`: source run has no thread_id yet.")
                if not fork_cwd:
                    fork_cwd = str(src_meta.get("cwd") or "")
                if hasattr(self.client, "thread_fork"):
                    fork_res = self.client.thread_fork(
                        src_tid,
                        cwd=(fork_cwd or os.getcwd()),
                        sandbox=normalize_sandbox_mode(eff_sandbox or src_meta.get("sandbox") or "workspace-write"),
                        model=(model or src_meta.get("model")),
                        approval_policy=_normalize_approval_policy(approval_policy or src_meta.get("approval_policy") or "never"),
                        developer_instructions=_developer_instructions_for_role(norm_role),
                    )
                    forked_tid = fork_res.get("thread_id")

            short_title = (title or "").strip() or text.splitlines()[0].strip()[:48] or "Codex Subagent"
            meta = self.create_run(
                title=short_title,
                cwd=fork_cwd or os.getcwd(),
                goal=text,
                stages=None,
                mode="subagent",
                workspace=workspace,
                conversation_id=conversation_id,
                sandbox=eff_sandbox,
                approval_policy=approval_policy,
                model=model,
                reasoning_effort=eff_effort,
            )
            resolved = meta["run_id"]
            if forked_tid:
                with self._lock:
                    self._thread_to_run[forked_tid] = resolved
                meta = self.store.update_meta(
                    resolved,
                    lambda m: (
                        m.__setitem__("thread_id", forked_tid),
                        m.__setitem__("forked_from_run_id", fork_src),
                    ),
                ) or meta
            if norm_role:
                meta = self.store.update_meta(resolved, lambda m: m.__setitem__("role", norm_role)) or meta
        elif any(v is not None for v in (model, eff_sandbox, approval_policy)):
            # NOTE: reasoning_effort is intentionally non-sticky on follow-up turns!
            self.update_run_config(
                resolved,
                model=model,
                sandbox=eff_sandbox,
                approval_policy=approval_policy,
            )

        # Auto-focus so an open side pane immediately tracks the newly dispatched subagent
        self.focus_run(resolved, conversation_id=conversation_id or str(meta.get("conversation_id") or ""))

        target_stage = (stage_id or "").strip() or meta.get("active_stage_id") or meta["stages"][0]["stage_id"]
        return self.run_stage(
            run_id=resolved,
            stage_id=target_stage,
            prompt=text,
            parent_steps=parent_steps,
            role=(norm_role or str(meta.get("role") or "")),
            images=images,
            model=model,
            reasoning_effort=eff_effort,
            sandbox=eff_sandbox,
            wait_sec=wait_sec,
            prompt_source="gemini",
        )

    def get_run(self, run_id: str) -> Optional[dict[str, Any]]:
        return self.store.load_meta(run_id)

    def resolve_run_id(self, run_id: str = "", *, conversation_id: Optional[str] = None) -> Optional[str]:
        scope_cid = conversation_id.strip() if isinstance(conversation_id, str) else None
        if run_id:
            meta = self.store.load_meta_readonly(run_id)
            if not meta or bool(meta.get("archived", False)):
                return None
            owner = str(meta.get("conversation_id") or "").strip()
            if scope_cid is not None:
                if scope_cid and owner != scope_cid:
                    return None
                if not scope_cid and owner:
                    return None
            return run_id
        focus_key = scope_cid or ""
        with self._lock:
            focused_entry = self._focused_by_conv.get(focus_key)
        if focused_entry:
            f_rid = focused_entry[0]
            f_meta = self.store.load_meta_readonly(f_rid)
            if f_meta and not bool(f_meta.get("archived", False)):
                f_owner = str(f_meta.get("conversation_id") or "").strip()
                if scope_cid is None or f_owner == scope_cid:
                    return f_rid
        runs = self.store.list_runs(
            limit=1,
            conversation_id=scope_cid,
            include_archived=False,
        )
        return runs[0]["run_id"] if runs else None

    # ------------------------------------------------------------------
    # Stage Execution & Non-Timeout Continuation Wait
    # ------------------------------------------------------------------

    def run_stage(
        self,
        run_id: str,
        stage_id: str,
        prompt: str,
        *,
        parent_steps: str = "",
        role: str = "",
        images: Optional[list[str]] = None,
        model: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
        sandbox: Optional[str] = None,
        wait_sec: float = 0.0,
        prompt_source: str = "gemini",
    ) -> dict[str, Any]:
        meta = self.store.load_meta(run_id)
        if meta is None:
            raise KeyError(f"Unknown run_id: {run_id}")

        # Atomically check for an active turn and reserve the slot under self._lock
        # so two concurrent run_stage calls for the same run_id can never overwrite each other.
        turn_state: Optional[_ActiveTurnState] = None
        while True:
            with self._lock:
                existing_turn = self._active_turns.get(run_id)
                if existing_turn is None or existing_turn.done:
                    turn_state = _ActiveTurnState(run_id, stage_id or "", 0)
                    self._active_turns[run_id] = turn_state
                    break
            # An active turn is already running — wait briefly if an interrupt is settling.
            if existing_turn.interrupting:
                deadline = time.monotonic() + 2.5
                with existing_turn.cond:
                    while not existing_turn.done:
                        rem = deadline - time.monotonic()
                        if rem <= 0:
                            break
                        existing_turn.cond.wait(timeout=min(rem, 0.25))
                if existing_turn.done:
                    continue
            # Never silently drop a follow-up prompt sent to a running subagent:
            # auto-route via live turn/steer (matching native Antigravity send_message).
            clean_msg = (prompt or "").strip()
            if clean_msg and not existing_turn.interrupting:
                boot_deadline = time.monotonic() + 1.0
                while not existing_turn.turn_id and not existing_turn.done and time.monotonic() < boot_deadline:
                    time.sleep(0.03)
                if existing_turn.done:
                    continue
                if existing_turn.turn_id:
                    steer_res = self.steer(run_id, action="steer", message=clean_msg, source=prompt_source)
                    if steer_res.get("ok"):
                        snap = self._build_running_snapshot(run_id, existing_turn)
                        snap["status"] = "steered"
                        snap["steered"] = True
                        snap["steer_result"] = steer_res
                        return snap
            snap = self._build_running_snapshot(run_id, existing_turn)
            snap["busy_rejected"] = True
            return snap

        assert turn_state is not None
        try:
            # Find or resolve stage (stage_id optional in default subagent mode)
            stage_ids = [s["stage_id"] for s in meta["stages"]]
            if not stage_id:
                stage_id = meta.get("active_stage_id") or stage_ids[0]
            if stage_id not in stage_ids:
                raise KeyError(f"Unknown stage_id `{stage_id}` in run `{run_id}`. Available: {stage_ids}")

            effective_sandbox = normalize_sandbox_mode(sandbox or meta.get("sandbox") or "workspace-write")
            effective_approval = _normalize_approval_policy(meta.get("approval_policy") or "never")
            effective_model = model or meta.get("model")
            # Non-sticky per-turn reasoning_effort: applies only to this turn without mutating meta["reasoning_effort"]
            effective_effort = reasoning_effort or meta.get("reasoning_effort")
            cwd = meta["cwd"]
            thread_id = meta.get("thread_id")
            dev_instructions = _developer_instructions_for_role(role or str(meta.get("role") or "")) if prompt_source == "gemini" else None

            # Optional parent Antigravity step x~xxx context handoff (strictly opt-in)
            parent_ctx_block = ""
            clean_parent_steps = str(parent_steps or "").strip()
            if clean_parent_steps:
                bound_cid = str(meta.get("conversation_id") or "").strip()
                if bound_cid:
                    parent_ctx_block = build_parent_steps_context(bound_cid, clean_parent_steps)
            dispatched_prompt = f"{parent_ctx_block}\n\n{prompt}" if parent_ctx_block else prompt
            clean_images = [str(p).strip() for p in (images or []) if str(p or "").strip()]

            # Mark running and append prompt BEFORE potentially slow thread_start/resume
            # so the UI renders the user bubble and live indicator in <15ms.
            round_num = 1

            def _prepare(m: dict[str, Any]) -> None:
                nonlocal round_num
                if effective_model:
                    m["model"] = effective_model
                m["status"] = "running"
                m["active_stage_id"] = stage_id
                m["active_focus"] = "Starting Codex…" if not thread_id else f"Starting {stage_id}…"
                m["turn_started_at_ms"] = now_ms()
                m["plan_steps"] = []
                for st in m["stages"]:
                    if st["stage_id"] == stage_id:
                        st["current_round"] = int(st.get("current_round") or 0) + 1
                        round_num = st["current_round"]
                        st["status"] = "running"
                        break
                m["active_round"] = round_num

            self.store.update_meta(run_id, _prepare)

            turn_state.stage_id = stage_id
            turn_state.round_num = round_num
            with self._lock:
                if thread_id:
                    self._thread_to_run[thread_id] = run_id

            self._cancel_pending_approvals(run_id)
            self.store.clear_live_items(run_id)
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "stage_prompt",
                f"Dispatched {stage_id} · Round {round_num}",
                {
                    "prompt": prompt,
                    "source": prompt_source,
                    "model": effective_model,
                    "effort": effective_effort,
                    "sandbox": effective_sandbox,
                    "parent_steps": clean_parent_steps if parent_ctx_block else "",
                    "images": clean_images,
                },
                status="completed",
            )
        except Exception:
            with turn_state.cond:
                turn_state.done = True
                turn_state.turn_status = "failed"
                turn_state.cond.notify_all()
            with self._lock:
                if self._active_turns.get(run_id) is turn_state:
                    self._active_turns.pop(run_id, None)
            raise

        # Ensure persistent thread_id (NEVER reset or discard thread across stages/rounds!)
        # and dispatch turn/start on it.
        def _dispatch_turn() -> None:
            nonlocal thread_id, effective_model
            try:
                if not thread_id:
                    start_res = _call_with_supported_kwargs(
                        self.client.thread_start,
                        cwd=cwd,
                        sandbox=effective_sandbox,
                        model=effective_model,
                        approval_policy=effective_approval,
                        developer_instructions=dev_instructions,
                    )
                    thread_id = start_res["thread_id"]
                    if not effective_model and start_res.get("model"):
                        effective_model = start_res["model"]
                    with self._lock:
                        self._thread_to_run[thread_id] = run_id
                    self.store.update_meta(
                        run_id,
                        lambda m: (
                            m.__setitem__("thread_id", thread_id),
                            m.__setitem__("model", effective_model) if effective_model else None,
                        ),
                    )
                else:
                    _call_with_supported_kwargs(
                        self.client.thread_resume,
                        thread_id=thread_id,
                        cwd=cwd,
                        sandbox=effective_sandbox,
                        model=effective_model,
                        approval_policy=effective_approval,
                        developer_instructions=dev_instructions,
                    )

                turn_res = _call_with_supported_kwargs(
                    self.client.turn_start,
                    thread_id=thread_id,
                    text=dispatched_prompt,
                    cwd=cwd,
                    model=effective_model,
                    effort=effective_effort,
                    sandbox=effective_sandbox,
                    approval_policy=effective_approval,
                    images=clean_images or None,
                )
            except Exception as exc:
                self._abort_turn_start(run_id, stage_id, round_num, turn_state, str(exc))
                if wait_sec > 0:
                    raise
                return

            tid_returned = turn_res.get("turn_id")
            if tid_returned:
                with turn_state.cond:
                    turn_state.turn_id = tid_returned
                self.store.update_meta(run_id, lambda m: m.__setitem__("active_turn_id", tid_returned))

        if float(wait_sec or 0.0) <= 0.0:
            # Official-subagent-style instant async dispatch (<15ms):
            # Launch Codex in background and return immediately so the host wakes the
            # parent agent reactively via `wait_run.py` with zero wait-polling loops.
            threading.Thread(
                target=_dispatch_turn,
                name=f"codex-dispatch-{run_id[-6:]}",
                daemon=True,
            ).start()
            return self._build_running_snapshot(run_id, turn_state)

        _dispatch_turn()
        return self._wait_for_turn(run_id, turn_state, wait_sec=wait_sec)

    def _abort_turn_start(
        self,
        run_id: str,
        stage_id: str,
        round_num: int,
        turn_state: _ActiveTurnState,
        error_text: str,
    ) -> None:
        self.store.append_event(
            run_id,
            stage_id,
            round_num,
            "error",
            f"turn/start failed: {error_text[:160]}",
            {"message": error_text},
            status="failed",
        )
        with turn_state.cond:
            turn_state.done = True
            turn_state.turn_status = "failed"
            turn_state.error_message = error_text
            turn_state.cond.notify_all()
        self.store.update_meta(
            run_id,
            lambda m: (
                m.__setitem__("status", "failed"),
                m.__setitem__("active_focus", f"Failed: {error_text[:80]}"),
            ),
        )

    def wait_stage(self, run_id: str, wait_sec: float = 120.0) -> dict[str, Any]:
        meta = self.store.load_meta(run_id)
        if meta is None:
            raise KeyError(f"Unknown run_id: {run_id}")

        with self._lock:
            turn_state = self._active_turns.get(run_id)
            cached_receipt = self._last_receipts.get(run_id)

        if turn_state is not None:
            return self._wait_for_turn(run_id, turn_state, wait_sec=wait_sec)

        if cached_receipt is not None:
            return {
                "status": "completed",
                "run_id": run_id,
                "stage_id": cached_receipt["stage_id"],
                "round": cached_receipt["round"],
                "thread_id": meta.get("thread_id"),
                "receipt": cached_receipt,
            }

        # Fallback: rebuild receipt for active stage/round if already finished
        stage_id = meta.get("active_stage_id") or meta["stages"][0]["stage_id"]
        round_num = int(meta.get("active_round") or 0)
        if round_num > 0:
            receipt = self.store.build_verification_receipt(
                run_id, stage_id, round_num, meta["cwd"], turn_status=meta.get("status", "completed")
            )
            return {
                "status": meta.get("status", "awaiting_review"),
                "run_id": run_id,
                "stage_id": stage_id,
                "round": round_num,
                "thread_id": meta.get("thread_id"),
                "receipt": receipt,
            }

        return {
            "status": meta.get("status", "created"),
            "run_id": run_id,
            "stage_id": stage_id,
            "round": round_num,
            "thread_id": meta.get("thread_id"),
            "message": "No stage has been started yet.",
        }

    def _wait_for_turn(
        self, run_id: str, turn_state: _ActiveTurnState, wait_sec: float = 120.0
    ) -> dict[str, Any]:
        wait_window = max(0.2, min(float(wait_sec or 120.0), 300.0))
        deadline = time.monotonic() + wait_window

        with turn_state.cond:
            while not turn_state.done:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                turn_state.cond.wait(timeout=min(remaining, 1.0))

            if turn_state.done:
                meta = self.store.load_meta(run_id) or {}
                stage_status = "awaiting_review"
                for st in meta.get("stages") or []:
                    if st["stage_id"] == turn_state.stage_id:
                        stage_status = st.get("status", "awaiting_review")
                        break
                return {
                    "status": "completed",
                    "turn_status": turn_state.turn_status,
                    "stage_status": stage_status,
                    "run_id": run_id,
                    "stage_id": turn_state.stage_id,
                    "round": turn_state.round_num,
                    "thread_id": meta.get("thread_id"),
                    "receipt": turn_state.receipt,
                }

        return self._build_running_snapshot(run_id, turn_state)

    def _build_running_snapshot(self, run_id: str, turn_state: _ActiveTurnState) -> dict[str, Any]:
        meta = self.store.load_meta(run_id) or {}
        events = self.store.load_events(run_id, stage_id=turn_state.stage_id, round_num=turn_state.round_num)
        _, live_items = self.store.get_live_snapshot(run_id)
        recent = [
            {
                "event_id": ev["event_id"],
                "kind": ev["kind"],
                "summary": ev["summary"],
                "status": ev["status"],
            }
            for ev in events[-6:]
        ]
        elapsed_sec = round((now_ms() - turn_state.started_at_ms) / 1000.0, 1)
        wait_cmd = build_wait_command(
            self.store.data_dir,
            run_id,
            turn_state.stage_id,
            turn_state.round_num,
            server_pid=os.getpid(),
        )
        tpath = str(self.store.transcript_path(run_id))
        epath = str(self.store.events_path(run_id))
        step_start = int(events[0].get("seq") or 1) if events else 1
        step_end = int(events[-1].get("seq") or step_start) if events else step_start
        return {
            "status": "running",
            "run_id": run_id,
            "stage_id": turn_state.stage_id,
            "round": turn_state.round_num,
            "thread_id": meta.get("thread_id"),
            "turn_id": turn_state.turn_id,
            "elapsed_sec": elapsed_sec,
            "active_focus": meta.get("active_focus", "Working…"),
            "workspace_mode": meta.get("workspace_mode", "inherit"),
            "workspace_cwd": meta.get("cwd", ""),
            "workspace_branch": meta.get("workspace_branch", ""),
            "transcript_path": tpath,
            "events_path": epath,
            "step_range": f"{step_start}..{step_end}",
            "events_so_far": len(events),
            "live_items_count": len(live_items),
            "recent_steps": recent,
            "wait_command": wait_cmd,
            "next_action": (
                "Codex subagent is running in the background. Execute `wait_command` via `run_command` "
                "(WaitMsBeforeAsync=10000, NotificationTimeoutSeconds=300, IsDaemon=false) and end your turn — "
                "the host will wake you automatically with the compact Verification Receipt and transcript step range. Do NOT poll."
            ),
        }

    # ------------------------------------------------------------------
    # Review Recording (10-Point Deduction Scoring)
    # ------------------------------------------------------------------

    def record_review(
        self,
        run_id: str,
        stage_id: str,
        score: float,
        deductions: list[dict[str, Any]],
        verdict: str,
        note: str = "",
    ) -> dict[str, Any]:
        meta = self.store.load_meta(run_id)
        if meta is None:
            raise KeyError(f"Unknown run_id: {run_id}")

        clean_score = round(max(0.0, min(10.0, float(score))), 2)
        target_score = float(meta.get("target_score", 9.5))
        norm_verdict = str(verdict or "").strip().lower()
        if norm_verdict not in ("pass", "revise"):
            norm_verdict = "pass" if clean_score >= target_score else "revise"

        norm_deductions: list[dict[str, Any]] = []
        for d in deductions or []:
            if isinstance(d, dict):
                pts = abs(float(d.get("points") or 0.0))
                norm_deductions.append(
                    {
                        "points": round(pts, 2),
                        "location": str(d.get("location") or "").strip(),
                        "reason": str(d.get("reason") or "").strip(),
                    }
                )
            elif isinstance(d, str) and d.strip():
                norm_deductions.append({"points": 0.0, "location": "", "reason": d.strip()})

        review_round = 1
        is_new_best = False
        best_git_ref: Optional[str] = None
        next_stage_id: Optional[str] = None

        # Pre-check whether this creates a new high score for optional git snapshot
        for st in meta["stages"]:
            if st["stage_id"] == stage_id:
                review_round = max(1, int(st.get("current_round") or 1))
                prev_best = st.get("best_score")
                if prev_best is None or clean_score > float(prev_best):
                    is_new_best = True
                break
        else:
            raise KeyError(f"Unknown stage_id `{stage_id}` in run `{run_id}`")

        if is_new_best and meta.get("git_snapshot"):
            best_git_ref = _create_non_invasive_git_ref(meta["cwd"], run_id, stage_id, clean_score)

        review_entry = {
            "round": review_round,
            "score": clean_score,
            "target_score": target_score,
            "verdict": norm_verdict,
            "deductions": norm_deductions,
            "note": str(note or "").strip(),
            "best_git_ref": best_git_ref,
            "timestamp": iso_now(),
            "ts_ms": now_ms(),
        }

        def _apply(m: dict[str, Any]) -> None:
            nonlocal next_stage_id
            m["mode"] = "review_preset"
            for idx, st in enumerate(m["stages"]):
                if st["stage_id"] == stage_id:
                    st.setdefault("reviews", []).append(review_entry)
                    st["latest_score"] = clean_score
                    if st.get("best_score") is None or clean_score > float(st["best_score"]):
                        st["best_score"] = clean_score
                        if best_git_ref:
                            st["best_git_ref"] = best_git_ref
                    if norm_verdict == "pass":
                        st["status"] = "passed"
                        # Locate next pending stage
                        for nxt in m["stages"][idx + 1 :]:
                            if nxt.get("status") not in ("passed", "user_approved"):
                                next_stage_id = nxt["stage_id"]
                                break
                    else:
                        if st.get("status") != "user_approved":
                            st["status"] = "awaiting_review"
                    break

            all_done = all(s.get("status") in ("passed", "user_approved") for s in m["stages"])
            if all_done:
                m["status"] = "completed"
                m["active_focus"] = f"Completed · Final score {clean_score:.1f}/10"
            elif norm_verdict == "pass" and next_stage_id:
                m["status"] = "awaiting_review"
                m["active_stage_id"] = next_stage_id
                m["active_focus"] = f"{stage_id} passed ({clean_score:.1f}) · Ready for {next_stage_id}"
            else:
                m["status"] = "awaiting_review"
                m["active_focus"] = f"{stage_id} scored {clean_score:.1f}/{target_score:.1f} · Revise"

        updated = self.store.update_meta(run_id, _apply)
        self.store.append_event(
            run_id,
            stage_id,
            review_round,
            "review",
            f"Gemini Review · {clean_score:.1f}/10 ({'Passed' if norm_verdict == 'pass' else 'Revise'})",
            review_entry,
            status="completed",
        )

        return {
            "run_id": run_id,
            "stage_id": stage_id,
            "round": review_round,
            "score": clean_score,
            "target_score": target_score,
            "verdict": norm_verdict,
            "deductions_count": len(norm_deductions),
            "best_git_ref": best_git_ref,
            "run_status": updated["status"],
            "next_stage_id": next_stage_id,
            "all_stages_done": updated["status"] == "completed",
        }

    # ------------------------------------------------------------------
    # Mid-Turn Steer, Interrupt & Human Early Approval
    # ------------------------------------------------------------------

    def list_subagents(self, conversation_id: str = "", limit: int = 12) -> dict[str, Any]:
        """List Codex subagent sessions scoped to `conversation_id` (native manage_subagents list parity)."""
        cid = (conversation_id or "").strip()
        runs = self.store.list_runs(limit=limit, conversation_id=(cid or None), include_archived=False)
        items = []
        for r in runs:
            rid = r["run_id"]
            items.append(
                {
                    "run_id": rid,
                    "title": r.get("title", ""),
                    "status": r.get("status", ""),
                    "active_focus": r.get("active_focus", ""),
                    "steps": self.store.latest_seq(rid),
                    "transcript_path": str(self.store.transcript_path(rid)),
                    "thread_id": r.get("thread_id"),
                }
            )
        return {"ok": True, "action": "list", "conversation_id": cid, "subagents": items}

    def steer(
        self,
        run_id: str,
        action: str = "steer",
        message: str = "",
        source: str = "gemini",
        conversation_id: str = "",
    ) -> dict[str, Any]:
        act = str(action or "steer").strip().lower()
        if act == "list":
            return self.list_subagents(conversation_id=conversation_id)

        meta = self.store.load_meta(run_id)
        if meta is None:
            raise KeyError(f"Unknown run_id: {run_id}")

        thread_id = meta.get("thread_id")
        stage_id = meta.get("active_stage_id")
        round_num = int(meta.get("active_round") or 0)

        with self._lock:
            turn_state = self._active_turns.get(run_id)
        turn_id = (turn_state.turn_id if turn_state else None) or meta.get("active_turn_id")

        if act == "approve_now":
            return self._approve_now(run_id, stage_id, round_num, message, thread_id, turn_id, turn_state)

        if act == "compact":
            if not thread_id:
                return {"ok": False, "action": "compact", "run_id": run_id, "error": "Run has no thread_id to compact."}
            if not hasattr(self.client, "thread_compact_start"):
                return {"ok": False, "action": "compact", "run_id": run_id, "error": "Client does not support thread/compact/start."}
            res = self.client.thread_compact_start(thread_id)
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "compaction",
                "Requested context compaction",
                {"source": source, "thread_id": thread_id},
                turn_id=turn_id,
                status="completed",
            )
            self.store.update_meta(run_id, lambda m: m.__setitem__("active_focus", "Compacting context…"))
            return {"ok": True, "action": "compact", "run_id": run_id, "thread_id": thread_id, "result": res}

        if not thread_id or not turn_id or (turn_state is not None and turn_state.done):
            return {
                "ok": False,
                "action": act,
                "run_id": run_id,
                "error": "No active running Codex turn to steer or interrupt.",
            }

        if act == "interrupt":
            if turn_state is not None:
                turn_state.interrupting = True
            self._cancel_pending_approvals(run_id)
            res = self.client.turn_interrupt(thread_id=thread_id, turn_id=turn_id)
            terminated_bg = self._cleanup_background_terminals(thread_id, turn_state)
            interrupt_payload: dict[str, Any] = {
                "source": source,
                "message": message,
                "turn_id": turn_id,
            }
            if terminated_bg > 0:
                interrupt_payload["terminated_background_terminals"] = terminated_bg
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "interrupt",
                f"Interrupted turn ({source})",
                interrupt_payload,
                turn_id=turn_id,
                status="completed",
            )
            self.store.update_meta(run_id, lambda m: m.__setitem__("active_focus", "Interrupting turn…"))
            return {
                "ok": True,
                "action": "interrupt",
                "run_id": run_id,
                "turn_id": turn_id,
                "terminated_background_terminals": terminated_bg,
                "result": res,
            }

        clean_msg = (message or "").strip()
        if not clean_msg:
            return {"ok": False, "action": "steer", "run_id": run_id, "error": "Steer message cannot be empty."}

        client_id = f"steer-{now_ms()}-{uuid.uuid4().hex[:6]}"
        pending_entry: dict[str, str] = {
            "client_id": client_id,
            "event_id": "",
            "text": clean_msg,
            "status": "pending",
        }
        if turn_state is not None:
            with self._lock:
                turn_state.pending_steers.append(pending_entry)

        try:
            res = _call_with_supported_kwargs(
                self.client.turn_steer,
                thread_id=thread_id,
                expected_turn_id=turn_id,
                text=clean_msg,
                client_user_message_id=client_id,
            )
        except Exception:
            if turn_state is not None:
                with self._lock:
                    if pending_entry in turn_state.pending_steers:
                        turn_state.pending_steers.remove(pending_entry)
            raise

        with self._lock:
            initial_delivery = pending_entry.get("status") or "pending"
        steer_ev = self.store.append_event(
            run_id,
            stage_id,
            round_num,
            "steer",
            f"Steered Codex ({source}): {clean_msg[:80]}",
            {
                "source": source,
                "message": clean_msg,
                "turn_id": turn_id,
                "client_id": client_id,
                "delivery_status": initial_delivery,
            },
            turn_id=turn_id,
            status="completed",
        )
        steer_ev_id = str(steer_ev.get("event_id") or steer_ev.get("id") or "")
        with self._lock:
            pending_entry["event_id"] = steer_ev_id
            effective_delivery = pending_entry.get("status") or "pending"
            if effective_delivery == "delivered" and turn_state is not None and pending_entry in turn_state.pending_steers:
                turn_state.pending_steers.remove(pending_entry)

        def _mark_steer_meta(m: dict[str, Any]) -> None:
            m["active_focus"] = (
                "Live steer delivered" if effective_delivery == "delivered" else "Applying live steer…"
            )
            if steer_ev_id:
                deliveries = m.get("steer_deliveries")
                if not isinstance(deliveries, dict):
                    deliveries = {}
                    m["steer_deliveries"] = deliveries
                deliveries[steer_ev_id] = effective_delivery

        self.store.update_meta(run_id, _mark_steer_meta)
        return {
            "ok": True,
            "action": "steer",
            "run_id": run_id,
            "turn_id": turn_id,
            "client_id": client_id,
            "delivery_status": effective_delivery,
            "result": res,
        }

    def _cleanup_background_terminals(
        self,
        thread_id: Optional[str],
        turn_state: Optional[_ActiveTurnState],
    ) -> int:
        """Terminate unified-exec commands left alive by Codex after `turn/interrupt`."""
        extra_pids: list[str] = []
        if turn_state is not None:
            with self._lock:
                extra_pids = list(turn_state.running_command_pids.values())
                turn_state.running_command_pids.clear()
        if not thread_id or not hasattr(self.client, "terminate_background_terminals"):
            return 0
        try:
            return int(self.client.terminate_background_terminals(thread_id, extra_process_ids=extra_pids) or 0)
        except Exception:
            return 0

    def _confirm_steer_delivery(self, run_id: str, item: dict[str, Any]) -> None:
        """Mark a pending mid-turn steer as delivered once Codex records its `userMessage` item."""
        client_id = str(item.get("clientId") or item.get("client_id") or "").strip()
        text_parts: list[str] = []
        raw_content = item.get("content")
        if isinstance(raw_content, list):
            for part in raw_content:
                if isinstance(part, dict) and part.get("type") == "text":
                    txt = str(part.get("text") or "").strip()
                    if txt:
                        text_parts.append(txt)
        elif isinstance(item.get("text"), str):
            txt = item["text"].strip()
            if txt:
                text_parts.append(txt)
        msg_text = "\n".join(text_parts).strip()

        matched_event_id = ""
        with self._lock:
            ts = self._active_turns.get(run_id)
            if ts is None or not ts.pending_steers:
                return
            matched_idx = -1
            if client_id:
                for idx, entry in enumerate(ts.pending_steers):
                    if entry.get("client_id") == client_id:
                        matched_idx = idx
                        break
            if matched_idx < 0 and msg_text:
                for idx, entry in enumerate(ts.pending_steers):
                    if entry.get("status") != "delivered" and entry.get("text") == msg_text:
                        matched_idx = idx
                        break
            if matched_idx < 0:
                return
            entry = ts.pending_steers[matched_idx]
            entry["status"] = "delivered"
            matched_event_id = str(entry.get("event_id") or "")
            if matched_event_id:
                ts.pending_steers.pop(matched_idx)

        if matched_event_id:
            def _mark_delivered(m: dict[str, Any]) -> None:
                deliveries = m.get("steer_deliveries")
                if not isinstance(deliveries, dict):
                    deliveries = {}
                    m["steer_deliveries"] = deliveries
                deliveries[matched_event_id] = "delivered"

            self.store.update_meta(run_id, _mark_delivered)

    def _approve_now(
        self,
        run_id: str,
        stage_id: Optional[str],
        round_num: int,
        message: str,
        thread_id: Optional[str],
        turn_id: Optional[str],
        turn_state: Optional[_ActiveTurnState],
    ) -> dict[str, Any]:
        # Interrupt active turn if still running
        if thread_id and turn_id and turn_state is not None and not turn_state.done:
            try:
                self.client.turn_interrupt(thread_id=thread_id, turn_id=turn_id)
            except Exception:
                pass
            self._cleanup_background_terminals(thread_id, turn_state)

        next_stage_id: Optional[str] = None

        def _mark(m: dict[str, Any]) -> None:
            nonlocal next_stage_id
            for idx, st in enumerate(m["stages"]):
                if st["stage_id"] == stage_id:
                    st["status"] = "user_approved"
                    for nxt in m["stages"][idx + 1 :]:
                        if nxt.get("status") not in ("passed", "user_approved"):
                            next_stage_id = nxt["stage_id"]
                            break
                    break
            all_done = all(s.get("status") in ("passed", "user_approved") for s in m["stages"])
            if all_done:
                m["status"] = "completed"
                m["active_focus"] = "Approved by user · Run complete"
            else:
                m["status"] = "awaiting_review"
                if next_stage_id:
                    m["active_stage_id"] = next_stage_id
                m["active_focus"] = f"{stage_id} approved by user"

        updated = self.store.update_meta(run_id, _mark)
        self.store.append_event(
            run_id,
            stage_id,
            round_num,
            "user_approve",
            f"User approved {stage_id} early",
            {"stage_id": stage_id, "note": message.strip(), "next_stage_id": next_stage_id},
            status="completed",
        )
        return {
            "ok": True,
            "action": "approve_now",
            "run_id": run_id,
            "stage_id": stage_id,
            "next_stage_id": next_stage_id,
            "run_status": updated["status"],
        }

    def chat_followup(
        self,
        run_id: str,
        message: str,
        *,
        cwd: str = "",
        conversation_id: str = "",
        force_new: bool = False,
        model: Optional[str] = None,
        reasoning_effort: Optional[str] = None,
        sandbox: Optional[str] = None,
        approval_policy: Optional[str] = None,
    ) -> dict[str, Any]:
        """Direct interactive conversation with Codex from the UI composer.
        - If a turn is running on run_id, injects live turn/steer.
        - Otherwise dispatches a background turn on the persistent thread_id (or creates a new chat run).
        """
        text = (message or "").strip()
        if not text:
            return {"ok": False, "action": "chat", "error": "Message cannot be empty."}

        with self._lock:
            pref_model = model or self._user_prefs.get("model")
            pref_effort = reasoning_effort or self._user_prefs.get("reasoning_effort")
            pref_sandbox = sandbox or self._user_prefs.get("sandbox")
            pref_approval = approval_policy or self._user_prefs.get("approval_policy")

        target_run_id = "" if force_new else (run_id or "").strip()
        meta = (
            self._assert_run_accessible(target_run_id, conversation_id=conversation_id, allow_archived=False)
            if target_run_id
            else None
        )

        if meta is not None:
            with self._lock:
                active = self._active_turns.get(target_run_id)
            if active is not None and not active.done:
                return self.steer(target_run_id, action="steer", message=text, source="user")
            if any(v is not None for v in (model, reasoning_effort, sandbox, approval_policy)):
                self.update_run_config(
                    target_run_id,
                    model=model,
                    reasoning_effort=reasoning_effort,
                    sandbox=sandbox,
                    approval_policy=approval_policy,
                )
            stage_id = meta.get("active_stage_id") or meta["stages"][0]["stage_id"]
        else:
            effective_cwd = cwd.strip() if cwd and cwd.strip() else ""
            if not effective_cwd:
                latest_runs = self.store.list_runs(
                    limit=1,
                    conversation_id=(conversation_id.strip() if conversation_id and conversation_id.strip() else None),
                    include_archived=False,
                )
                if latest_runs and latest_runs[0].get("cwd"):
                    effective_cwd = str(latest_runs[0]["cwd"])
                else:
                    effective_cwd = os.getcwd()
            cfg = _read_codex_config_and_catalog()
            short_title = text.splitlines()[0].strip()[:44] or "Codex Conversation"
            created = self.create_run(
                title=short_title,
                cwd=effective_cwd,
                goal=text,
                stages=[{"stage_id": "stage-1", "title": "Conversation", "acceptance_criteria": ""}],
                mode="subagent",
                conversation_id=conversation_id,
                target_score=9.5,
                sandbox=pref_sandbox or cfg.get("sandbox") or "workspace-write",
                approval_policy=pref_approval or cfg.get("approval_policy") or "never",
                model=pref_model or cfg.get("model") or None,
                reasoning_effort=pref_effort or cfg.get("reasoning_effort") or None,
            )
            target_run_id = created["run_id"]
            stage_id = "stage-1"

        def _bg() -> None:
            try:
                self.run_stage(
                    target_run_id,
                    stage_id,
                    text,
                    model=model,
                    reasoning_effort=reasoning_effort,
                    sandbox=sandbox,
                    wait_sec=300.0,
                    prompt_source="user",
                )
            except Exception as exc:
                self.store.append_event(
                    target_run_id,
                    stage_id,
                    0,
                    "error",
                    f"Chat turn error: {str(exc)[:140]}",
                    {"message": str(exc)},
                    status="failed",
                )

        t = threading.Thread(target=_bg, name=f"codex-chat-{target_run_id[-6:]}", daemon=True)
        t.start()
        return {
            "ok": True,
            "action": "new_chat" if force_new or meta is None else "chat",
            "run_id": target_run_id,
            "stage_id": stage_id,
        }

    # ------------------------------------------------------------------
    # Frontend State Snapshot (0 Model Tokens, Push-Grade Long-Poll Streaming)
    # ------------------------------------------------------------------

    def _host_root(self) -> Optional[Path]:
        base = self.store.data_dir.resolve().parent
        return base.parent if base.name == "plugin_data" else None

    def _panel_context(self, cid: str, workspace: str) -> tuple[str, str]:
        root = self._host_root()
        if root and not cid:
            cid = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip() or active_conversation(root)
        if root and cid and not workspace:
            uris = conversation_workspaces(root, {cid}).get(cid, [])
            if uris:
                workspace = _file_uri_to_path(uris[0])
        return cid, workspace

    def _workspace_runs(self, workspace: str) -> list[dict[str, Any]]:
        runs = self.store.list_runs(limit=None, include_archived=False)
        root = self._host_root()
        ids = {run["conversation_id"] for run in runs if is_real_conversation_id(run["conversation_id"])}
        parents = conversation_workspaces(root, ids) if root else {}
        key = os.path.normcase(os.path.normpath(workspace))
        matches = []
        for run in runs:
            paths = [run["workspace_parent_cwd"], run["cwd"]]
            paths.extend(_file_uri_to_path(uri) for uri in parents.get(run["conversation_id"], []))
            if any(path and os.path.normcase(os.path.normpath(path)) == key for path in paths):
                matches.append(run)
        return matches[:50]

    def get_app_state(
        self,
        run_id: str = "",
        since_seq: int = 0,
        include_runs: bool = False,
        since_stream_seq: int = 0,
        wait_ms: int = 0,
        lite: bool = False,
        conversation_id: str = "",
        strict_panel_scope: bool = False,
        workspace_cwd: str = "",
        browse_workspace: bool = False,
    ) -> dict[str, Any]:
        req_cid = (conversation_id or "").strip()
        if strict_panel_scope and not lite and not req_cid.startswith("panel-"):
            owner = req_cid
            if run_id and not owner:
                meta = self.store.load_meta_readonly(run_id)
                owner = str((meta or {}).get("conversation_id") or "").strip()
            if owner or not run_id:
                req_cid, workspace_cwd = self._panel_context(owner, workspace_cwd)
        self.sync_archive_states(conversation_id=(req_cid or None), force=False)

        # Resolve effective conversation scope:
        # 1. Explicit conversation_id always wins.
        # 2. If opening a specific run_id without conversation_id, inherit that run's conversation_id.
        # 3. If opening an unbound panel (forge_open_panel({}) with no run_id and no conversation_id),
        #    isolate it into a fresh panel scope so runs from other conversations NEVER leak!
        scope_cid: Optional[str]
        if req_cid:
            scope_cid = req_cid
        elif run_id:
            rmeta = self.store.load_meta_readonly(run_id)
            scope_cid = str(rmeta.get("conversation_id") or "").strip() if rmeta else None
        elif strict_panel_scope:
            scope_cid = f"panel-{uuid.uuid4().hex[:8]}"
        else:
            scope_cid = None

        focus_key = scope_cid or ""
        if not lite:
            with self._lock:
                self._panel_seen_by_conv[focus_key] = now_ms()

        resolved = self.resolve_run_id(run_id, conversation_id=scope_cid)
        if wait_ms and int(wait_ms) > 0:
            self.store.wait_for_change(
                resolved,
                since_seq=int(since_seq or 0),
                since_stream_seq=int(since_stream_seq or 0),
                wait_ms=int(wait_ms),
            )
            self.sync_archive_states(conversation_id=(scope_cid if scope_cid else None), force=False)
            resolved = self.resolve_run_id(run_id, conversation_id=scope_cid)

        with self._lock:
            focused_entry = self._focused_by_conv.get(focus_key)
        focused_rid = focused_entry[0] if focused_entry else ""
        focus_seq = focused_entry[1] if focused_entry else 0

        runs_list = (
            self.store.list_runs(limit=50, conversation_id=scope_cid, include_archived=False)
            if (include_runs and not lite)
            else None
        )
        include_models = (not lite) and (include_runs or int(since_seq or 0) == 0)
        models_bundle = self.get_registered_models(force_refresh=False, allow_spawn=False) if include_models else None
        codex_usage = (
            self.get_codex_usage(force_refresh=False, allow_spawn=False)
            if include_models
            else (None if lite else (dict(self._usage_cache) if isinstance(self._usage_cache, dict) else None))
        )
        projects_list = _read_antigravity_projects() if ((not lite) and (include_models or not resolved)) else None

        default_cwd = workspace_cwd
        if not resolved:
            all_runs = (
                runs_list
                if runs_list is not None
                else self.store.list_runs(limit=50, conversation_id=scope_cid, include_archived=False)
            )
            if browse_workspace and workspace_cwd and (scope_cid or "").startswith("panel-") and not lite:
                all_runs = self._workspace_runs(workspace_cwd)
            if not default_cwd and all_runs and all_runs[0].get("cwd"):
                default_cwd = str(all_runs[0]["cwd"])
            res_empty: dict[str, Any] = {
                "has_run": False,
                "run": None,
                "conversation_id": scope_cid or "",
                "events": [],
                "live_items": [],
                "pending_approvals": [],
                "latest_seq": 0,
                "stream_seq": 0,
                "runs": all_runs,
                "workspace_cwd": default_cwd,
                "projects": projects_list or [],
                "plugin_settings": self.get_plugin_settings(),
                "focused_run_id": focused_rid,
                "focus_seq": focus_seq,
                "server_time_ms": now_ms(),
            }
            if models_bundle is not None:
                res_empty["codex_models"] = models_bundle["models"]
                res_empty["codex_defaults"] = models_bundle["defaults"]
                res_empty["codex_usage"] = codex_usage
            elif codex_usage is not None:
                res_empty["codex_usage"] = codex_usage
            return res_empty

        meta = self.store.load_meta(resolved)
        if meta:
            meta = self._maybe_backfill_token_usage(resolved, meta)
        if not default_cwd and meta:
            default_cwd = str(meta.get("workspace_parent_cwd") or meta.get("cwd") or "")
        if lite:
            # Inline cards only need run metadata + seq counters — never serialize full events/live_items!
            compact_events = []
            stream_seq, _ = self.store.get_live_snapshot(resolved)
            live_items = []
        else:
            events = self.store.load_events(resolved, since_seq=int(since_seq or 0))
            # Trim large command outputs in bulk polling payload (UI expands lazily via forge_app_read_event)
            compact_events = [self._compact_event_for_ui(ev) for ev in events]
            stream_seq, live_items = self.store.get_live_snapshot(resolved)

        res_full: dict[str, Any] = {
            "has_run": True,
            "run": meta,
            "conversation_id": (scope_cid or str((meta or {}).get("conversation_id") or "")),
            "events": compact_events,
            "live_items": live_items,
            "pending_approvals": self._list_pending_approvals(resolved),
            "latest_seq": self.store.latest_seq(resolved),
            "stream_seq": stream_seq,
            "runs": runs_list,
            "workspace_cwd": default_cwd,
            "plugin_settings": self.get_plugin_settings(),
            "focused_run_id": focused_rid,
            "focus_seq": focus_seq,
            "server_time_ms": now_ms(),
        }
        if projects_list is not None:
            res_full["projects"] = projects_list
        if models_bundle is not None:
            res_full["codex_models"] = models_bundle["models"]
            res_full["codex_defaults"] = models_bundle["defaults"]
            res_full["codex_usage"] = codex_usage
        elif codex_usage is not None:
            res_full["codex_usage"] = codex_usage
        return res_full

    @staticmethod
    def _compact_event_for_ui(ev: dict[str, Any]) -> dict[str, Any]:
        kind = ev.get("kind")
        payload = ev.get("payload") or {}
        if kind == "command":
            out = str(payload.get("output") or "")
            if len(out) <= 1200:
                return ev
            cloned = dict(ev)
            cp = dict(payload)
            cp["output"] = out[:600] + "\n… [truncated — click Load Full Output] …\n" + out[-600:]
            cp["output_truncated"] = True
            cp["output_total_chars"] = len(out)
            cloned["payload"] = cp
            return cloned

        if kind == "mcp_tool":
            try:
                raw_size = len(json.dumps(payload, ensure_ascii=False))
            except Exception:
                raw_size = 0
            if raw_size <= 1600:
                return ev
            cloned = dict(ev)
            cp = dict(payload)
            args_obj = payload.get("arguments")
            if isinstance(args_obj, dict):
                trimmed_args: dict[str, Any] = {}
                for k, v in args_obj.items():
                    if isinstance(v, str) and len(v) > 400:
                        trimmed_args[k] = v[:360] + " … [truncated]"
                    else:
                        trimmed_args[k] = v
                cp["arguments"] = trimmed_args
            res_obj = payload.get("result")
            if isinstance(res_obj, dict) and isinstance(res_obj.get("content"), list):
                trimmed_content: list[Any] = []
                for block in res_obj["content"][:4]:
                    if isinstance(block, dict) and isinstance(block.get("text"), str) and len(block["text"]) > 800:
                        txt = block["text"]
                        nb = dict(block)
                        nb["text"] = txt[:450] + "\n… [truncated — click Load full] …\n" + txt[-350:]
                        trimmed_content.append(nb)
                    else:
                        trimmed_content.append(block)
                nr = dict(res_obj)
                nr["content"] = trimmed_content
                cp["result"] = nr
            elif res_obj is not None:
                res_s = json.dumps(res_obj, ensure_ascii=False)
                if len(res_s) > 900:
                    cp["result"] = res_s[:500] + " … [truncated — click Load full] … " + res_s[-300:]
            cp["output_truncated"] = True
            cp["output_total_chars"] = raw_size
            cloned["payload"] = cp
            return cloned

        return ev

    # ------------------------------------------------------------------
    # Live Interactive Approval Handling (when approval_policy == "on-request")
    # ------------------------------------------------------------------

    @staticmethod
    def _build_approval_response(method: str, params: dict[str, Any], allow: bool) -> dict[str, Any]:
        if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
            return {"decision": "accept" if allow else "decline"}
        if method == "item/permissions/requestApproval":
            return {
                "permissions": (params.get("permissions") or {}) if allow else {},
                "scope": "turn",
            }
        if method in ("applyPatchApproval", "execCommandApproval"):
            return {"decision": "approved" if allow else "denied"}
        return {"decision": "accept" if allow else "decline"}

    @staticmethod
    def _describe_approval_request(method: str, params: dict[str, Any]) -> tuple[str, str, str]:
        if method in ("item/commandExecution/requestApproval", "execCommandApproval"):
            cmd = params.get("command") or params.get("parsedCmd") or ""
            if isinstance(cmd, list):
                cmd_str = " ".join(str(x) for x in cmd)
            else:
                cmd_str = str(cmd or "").strip()
            reason = str(params.get("reason") or "").strip()
            detail = cmd_str or reason or "Run shell command"
            return "command", "Approve shell command", detail[:600]
        if method in ("item/fileChange/requestApproval", "applyPatchApproval"):
            reason = str(params.get("reason") or "").strip()
            changes = params.get("changes") or params.get("fileChanges") or []
            paths: list[str] = []
            if isinstance(changes, dict):
                paths = [str(k) for k in list(changes.keys())[:8]]
            elif isinstance(changes, list):
                for ch in changes[:8]:
                    if isinstance(ch, dict) and ch.get("path"):
                        paths.append(str(ch["path"]))
                    elif isinstance(ch, str):
                        paths.append(ch)
            detail = ", ".join(paths) if paths else (reason or "Apply file edits")
            return "file_change", "Approve file changes", detail[:600]
        if method == "item/permissions/requestApproval":
            perms = params.get("permissions") or {}
            detail = json.dumps(perms, ensure_ascii=False) if isinstance(perms, dict) else str(perms)
            return "permissions", "Approve elevated permissions", detail[:600]
        return "other", f"Approve {method}", str(params.get("reason") or "")[:400]

    def _list_pending_approvals(self, run_id: Optional[str]) -> list[dict[str, Any]]:
        if not run_id:
            return []
        with self._lock:
            items = [pa.to_dict() for pa in self._pending_approvals.values() if pa.run_id == run_id]
        items.sort(key=lambda x: x["created_at_ms"])
        return items

    def _cancel_pending_approvals(self, run_id: str) -> None:
        with self._lock:
            to_cancel = [pa for pa in self._pending_approvals.values() if pa.run_id == run_id]
            for pa in to_cancel:
                self._pending_approvals.pop(pa.approval_id, None)
        for pa in to_cancel:
            if pa.decision is None:
                pa.decision = "deny"
            pa.event.set()
        if to_cancel:
            self.store.notify_stream_change(run_id)

    def handle_approval_request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        """Honor per-run approval_policy: auto-approve when 'never', block for user decision when 'on-request'."""
        thread_id = params.get("threadId")
        run_id = self._lookup_run_for_thread(thread_id)
        if not run_id:
            return self._build_approval_response(method, params, allow=True)

        meta = self.store.load_meta(run_id) or {}
        policy = _normalize_approval_policy(
            meta.get("approval_policy") or self._user_prefs.get("approval_policy") or "never"
        )
        if policy != "on-request":
            return self._build_approval_response(method, params, allow=True)

        kind, title, detail = self._describe_approval_request(method, params)
        with self._lock:
            self._approval_seq += 1
            approval_id = f"apr-{self._approval_seq:04d}-{now_ms() % 100000}"
            pending = _PendingApproval(
                approval_id=approval_id,
                run_id=run_id,
                method=method,
                kind=kind,
                title=title,
                detail=detail,
                params=params,
            )
            self._pending_approvals[approval_id] = pending

        self._set_focus(run_id, f"Waiting for approval: {title}")
        self.store.notify_stream_change(run_id)

        # Wait until user clicks Allow/Deny in side pane, or turn is interrupted/completed
        pending.event.wait()

        with self._lock:
            self._pending_approvals.pop(approval_id, None)
        self.store.notify_stream_change(run_id)

        allow = pending.decision == "allow"
        return self._build_approval_response(method, params, allow=allow)

    def resolve_approval(self, approval_id: str, decision: str) -> dict[str, Any]:
        """Resolve a pending interactive approval request from the side pane UI."""
        norm = "allow" if str(decision or "").strip().lower() in ("allow", "approve", "accept", "yes") else "deny"
        with self._lock:
            pending = self._pending_approvals.pop(approval_id, None)
        if pending is None:
            return {"ok": False, "approval_id": approval_id, "error": "Approval request already resolved or expired."}

        pending.decision = norm
        pending.event.set()
        self._set_focus(pending.run_id, "Approved · Continuing…" if norm == "allow" else "Denied · Continuing…")
        self.store.notify_stream_change(pending.run_id)
        return {
            "ok": True,
            "approval_id": approval_id,
            "run_id": pending.run_id,
            "decision": norm,
        }

    # ------------------------------------------------------------------
    # Real-Time Codex App-Server Notification Router
    # ------------------------------------------------------------------

    def handle_notification(self, method: str, params: dict[str, Any]) -> None:
        if method == "codex-forge/processExited":
            msg = str(params.get("message") or f"codex app-server exited (code={params.get('returncode')})")
            with self._lock:
                active_entries = [
                    (rid, ts) for rid, ts in list(self._active_turns.items()) if not ts.done
                ]
            for active_rid, ts in active_entries:
                self._cancel_pending_approvals(active_rid)
                self.store.clear_live_items(active_rid)
                self.store.append_event(
                    active_rid,
                    ts.stage_id,
                    ts.round_num,
                    "error",
                    f"Codex crashed: {msg[:140]}",
                    {"message": msg, "returncode": params.get("returncode")},
                    turn_id=ts.turn_id,
                    status="failed",
                )
                meta_cur = self.store.load_meta(active_rid) or {}
                receipt = self.store.build_verification_receipt(
                    active_rid,
                    ts.stage_id,
                    ts.round_num,
                    str(meta_cur.get("cwd") or ""),
                    turn_status="failed",
                    duration_ms=max(0, now_ms() - ts.started_at_ms),
                    token_usage=meta_cur.get("token_usage"),
                )
                self.store.append_event(
                    active_rid,
                    ts.stage_id,
                    ts.round_num,
                    "receipt",
                    "Turn failed (codex app-server exited)",
                    receipt,
                    turn_id=ts.turn_id,
                    status="failed",
                )
                self.store.update_meta(
                    active_rid,
                    lambda m, s=ts.stage_id: (
                        m.__setitem__("status", "failed"),
                        m.__setitem__("active_turn_id", None),
                        m.__setitem__("active_focus", "Codex exited unexpectedly"),
                        [st.__setitem__("status", "failed") for st in (m.get("stages") or []) if st.get("stage_id") == s],
                    ),
                )
                with ts.cond:
                    ts.done = True
                    ts.turn_status = "failed"
                    ts.error_message = msg
                    ts.receipt = receipt
                    ts.cond.notify_all()
            return

        if method == "account/rateLimits/updated":
            self._merge_rate_limits_notification(params)
            return

        if method == "account/updated":
            with self._lock:
                self._usage_cache_ready = False
                self._usage_cache_ts = 0.0
            return

        if method == "codex-forge/serverRequestHandled":
            inner = params.get("params") or {}
            thread_id = inner.get("threadId")
            run_id = self._lookup_run_for_thread(thread_id)
            if run_id:
                stage_id, round_num, turn_id = self._turn_context(run_id, inner.get("turnId"))
                resp = params.get("response") or {}
                dec = str(resp.get("decision") or "").lower() if isinstance(resp, dict) else ""
                verb = "Denied" if dec in ("decline", "denied") else "Approved"
                self.store.append_event(
                    run_id,
                    stage_id,
                    round_num,
                    "approval",
                    f"{verb} {params.get('method', 'request')}",
                    {"method": params.get("method"), "response": resp},
                    turn_id=turn_id,
                    status="completed",
                )
            return

        thread_id = params.get("threadId")
        if not thread_id and isinstance(params.get("thread"), dict):
            thread_id = params["thread"].get("id")
        run_id = self._lookup_run_for_thread(thread_id)
        if not run_id:
            return

        turn_id_param = params.get("turnId")
        if not turn_id_param and isinstance(params.get("turn"), dict):
            turn_id_param = params["turn"].get("id")

        stage_id, round_num, turn_id = self._turn_context(run_id, turn_id_param)
        self._touch_turn_activity(run_id)

        if method == "turn/started":
            tid = (params.get("turn") or {}).get("id") or turn_id
            with self._lock:
                ts = self._active_turns.get(run_id)
                if ts and tid:
                    ts.turn_id = tid
            self.store.update_meta(
                run_id,
                lambda m: (
                    m.__setitem__("active_turn_id", tid),
                    m.__setitem__("active_focus", "Thinking…"),
                ),
            )
            return

        if method == "thread/tokenUsage/updated":
            tu = params.get("tokenUsage") or {}
            if isinstance(tu, dict):
                self._update_token_usage(run_id, tu)
            return

        if method == "turn/plan/updated":
            raw_plan = params.get("plan") or []
            steps = []
            for p in raw_plan:
                if isinstance(p, dict):
                    steps.append(
                        {
                            "step": str(p.get("step") or ""),
                            "status": str(p.get("status") or "pending"),
                        }
                    )
            self.store.update_meta(run_id, lambda m: m.__setitem__("plan_steps", steps))
            return

        if method == "turn/diff/updated":
            diff_text = str(params.get("diff") or "")
            if diff_text.strip() and stage_id:
                sections = split_unified_diff_by_file(diff_text)
                if sections:
                    self.store.save_diffs(run_id, stage_id, round_num, sections)
            return

        if method == "item/started":
            self._handle_item_started(run_id, stage_id, round_num, turn_id, params)
            return

        if method == "item/completed":
            self._handle_item_completed(run_id, stage_id, round_num, turn_id, params)
            return

        # --- Fine-grained streaming deltas ---
        if method == "item/agentMessage/delta":
            item_id = str(params.get("itemId") or "msg-live")
            self.store.append_live_delta(
                run_id,
                item_id,
                "text",
                str(params.get("delta") or ""),
                kind="message",
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
            )
            self._set_focus(run_id, "Streaming response…")
            return

        if method == "item/reasoning/summaryTextDelta":
            item_id = str(params.get("itemId") or "reason-live")
            self.store.append_live_delta(
                run_id,
                item_id,
                "summary",
                str(params.get("delta") or ""),
                kind="reasoning",
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
                part_index=int(params.get("summaryIndex") or 0),
            )
            self._set_focus(run_id, "Thinking…")
            return

        if method == "item/reasoning/summaryPartAdded":
            item_id = str(params.get("itemId") or "reason-live")
            self.store.append_live_delta(
                run_id,
                item_id,
                "summary",
                "",
                kind="reasoning",
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
                part_index=int(params.get("summaryIndex") or 0),
            )
            return

        if method == "item/reasoning/textDelta":
            item_id = str(params.get("itemId") or "reason-live")
            self.store.append_live_delta(
                run_id,
                item_id,
                "content",
                str(params.get("delta") or ""),
                kind="reasoning",
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
                part_index=int(params.get("contentIndex") or 0),
            )
            self._set_focus(run_id, "Thinking…")
            return

        if method == "item/commandExecution/outputDelta":
            item_id = str(params.get("itemId") or "cmd-live")
            self.store.append_live_delta(
                run_id,
                item_id,
                "output",
                strip_ansi(str(params.get("delta") or "")),
                kind="command",
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
            )
            return

        if method == "item/fileChange/patchUpdated":
            item_id = str(params.get("itemId") or "fc-live")
            raw_changes = params.get("changes") or []
            compact_changes = []
            for ch in raw_changes:
                if isinstance(ch, dict):
                    diff_txt = str(ch.get("diff") or "")
                    add_n, rem_n = count_diff_stats(diff_txt)
                    k_raw = ch.get("kind")
                    k_str = k_raw.get("type", "update") if isinstance(k_raw, dict) else str(k_raw or "update")
                    compact_changes.append(
                        {"path": str(ch.get("path") or ""), "kind": k_str, "added": add_n, "removed": rem_n}
                    )
            if compact_changes:
                first_name = _basename(compact_changes[0]["path"])
                self.store.update_live_item(
                    run_id,
                    item_id,
                    summary=f"Editing {first_name}",
                    payload_updates={"changes": compact_changes},
                )
                self._set_focus(run_id, f"Editing {first_name}…")
            return

        if method == "item/plan/delta":
            item_id = str(params.get("itemId") or "plan-live")
            self.store.append_live_delta(
                run_id,
                item_id,
                "text",
                str(params.get("delta") or ""),
                kind="plan",
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
            )
            self._set_focus(run_id, "Planning next steps…")
            return

        if method == "error":
            err_obj = params.get("error") or {}
            msg = str(err_obj.get("message") if isinstance(err_obj, dict) else err_obj).strip()
            details = str(err_obj.get("additionalDetails") or "") if isinstance(err_obj, dict) else ""
            will_retry = bool(params.get("willRetry"))
            if will_retry:
                # Transient reconnect/retry: surface as ephemeral live focus only;
                # never persist as a permanent error banner so it disappears once reconnected.
                focus_text = msg[:80] if msg else "Reconnecting…"
                self._set_focus(run_id, focus_text)
                self.store.notify_stream_change(run_id)
                return
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "error",
                f"Error: {msg[:140]}",
                {"message": msg, "details": details, "will_retry": False},
                turn_id=turn_id,
                status="failed",
            )
            return

        if method == "thread/compacted":
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "compaction",
                "Compacted conversation context",
                {"thread_id": thread_id, "raw": params},
                turn_id=turn_id,
                status="completed",
            )
            self._set_focus(run_id, "Context compacted")
            return

        if method == "model/rerouted":
            new_model = str(params.get("toModel") or params.get("model") or "").strip()
            reason = str(params.get("reason") or "Model rerouted").strip()
            if new_model:
                self.store.update_meta(run_id, lambda m: m.__setitem__("model", new_model))
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "warning",
                f"Model rerouted -> {new_model or '?'} ({reason[:80]})",
                {"to_model": new_model, "reason": reason},
                turn_id=turn_id,
                status="completed",
            )
            return

        if method == "warning":
            wmsg = str(params.get("message") or params.get("warning") or "").strip()
            if wmsg:
                self.store.append_event(
                    run_id,
                    stage_id,
                    round_num,
                    "warning",
                    wmsg[:160],
                    {"message": wmsg},
                    turn_id=turn_id,
                    status="completed",
                )
            return

        if method == "item/mcpToolCall/progress":
            pmsg = str(params.get("message") or "").strip()
            if pmsg:
                self._set_focus(run_id, pmsg[:64])
            return

        if method == "turn/completed":
            self._handle_turn_completed(run_id, stage_id, round_num, turn_id, params)
            return

    def _handle_item_started(
        self,
        run_id: str,
        stage_id: Optional[str],
        round_num: int,
        turn_id: Optional[str],
        params: dict[str, Any],
    ) -> None:
        item = params.get("item") or {}
        if not isinstance(item, dict):
            return
        itype = item.get("type", "")
        item_id = str(item.get("id") or f"item-{now_ms()}")
        started_ms = int(params.get("startedAtMs") or item.get("startedAtMs") or now_ms())

        if itype == "userMessage":
            self._confirm_steer_delivery(run_id, item)
            return

        if itype == "reasoning":
            self.store.start_live_item(
                run_id,
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
                item_id=item_id,
                kind="reasoning",
                summary="Thinking…",
                payload={"summary": list(item.get("summary") or []), "content": list(item.get("content") or [])},
                started_at_ms=started_ms,
            )
            self._set_focus(run_id, "Thinking…")
            return

        if itype == "agentMessage":
            self.store.start_live_item(
                run_id,
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
                item_id=item_id,
                kind="message",
                summary="Writing response…",
                payload={"text": str(item.get("text") or ""), "phase": item.get("phase")},
                started_at_ms=started_ms,
            )
            self._set_focus(run_id, "Writing response…")
            return

        if itype == "commandExecution":
            cmd = str(item.get("command") or "")
            actions = item.get("commandActions") or []
            verb_kind, summary, focus = _describe_command_item(cmd, actions)
            proc_id = str(item.get("processId") or item.get("process_id") or "").strip()
            if proc_id:
                with self._lock:
                    ts = self._active_turns.get(run_id)
                    if ts is not None:
                        ts.running_command_pids[item_id] = proc_id
            self.store.start_live_item(
                run_id,
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
                item_id=item_id,
                kind="command",
                summary=summary,
                payload={
                    "command": cmd,
                    "cwd": str(item.get("cwd") or ""),
                    "actions": actions,
                    "verb_kind": verb_kind,
                    "output": strip_ansi(str(item.get("aggregatedOutput") or "")),
                    "exit_code": item.get("exitCode"),
                },
                started_at_ms=started_ms,
            )
            self._set_focus(run_id, focus)
            return

        if itype == "fileChange":
            raw_changes = item.get("changes") or []
            compact = []
            for ch in raw_changes:
                if isinstance(ch, dict):
                    add_n, rem_n = count_diff_stats(str(ch.get("diff") or ""))
                    kr = ch.get("kind")
                    ks = kr.get("type", "update") if isinstance(kr, dict) else str(kr or "update")
                    compact.append({"path": str(ch.get("path") or ""), "kind": ks, "added": add_n, "removed": rem_n})
            first_name = _basename(compact[0]["path"]) if compact else "files"
            self.store.start_live_item(
                run_id,
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
                item_id=item_id,
                kind="file_change",
                summary=f"Editing {first_name}",
                payload={"changes": compact},
                started_at_ms=started_ms,
            )
            self._set_focus(run_id, f"Editing {first_name}…")
            return

        if itype == "mcpToolCall":
            srv = str(item.get("server") or "mcp")
            tool = str(item.get("tool") or "tool")
            mcp_summary, mcp_focus = _describe_mcp_tool_call(srv, tool, item.get("arguments"))
            self.store.start_live_item(
                run_id,
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
                item_id=item_id,
                kind="mcp_tool",
                summary=mcp_summary,
                payload={"server": srv, "tool": tool, "arguments": item.get("arguments")},
                started_at_ms=started_ms,
            )
            self._set_focus(run_id, mcp_focus)
            return

        if itype == "webSearch":
            q = str(item.get("query") or "web")
            self.store.start_live_item(
                run_id,
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
                item_id=item_id,
                kind="web_search",
                summary=f"Searched web: {q[:60]}",
                payload={"query": q},
                started_at_ms=started_ms,
            )
            self._set_focus(run_id, "Searching the web…")
            return

        if itype == "plan":
            self.store.start_live_item(
                run_id,
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
                item_id=item_id,
                kind="plan",
                summary="Planning",
                payload={"text": str(item.get("text") or "")},
                started_at_ms=started_ms,
            )
            self._set_focus(run_id, "Planning…")
            return

        if itype == "contextCompaction":
            self.store.start_live_item(
                run_id,
                stage_id=stage_id,
                round_num=round_num,
                turn_id=turn_id,
                item_id=item_id,
                kind="compaction",
                summary="Compacting context…",
                payload={},
                started_at_ms=started_ms,
            )
            self._set_focus(run_id, "Compacting context…")

    def _handle_item_completed(
        self,
        run_id: str,
        stage_id: Optional[str],
        round_num: int,
        turn_id: Optional[str],
        params: dict[str, Any],
    ) -> None:
        item = params.get("item") or {}
        if not isinstance(item, dict):
            return
        itype = item.get("type", "")
        item_id = str(item.get("id") or f"item-{now_ms()}")
        completed_ms = int(params.get("completedAtMs") or item.get("completedAtMs") or now_ms())
        live_prev = self.store.finish_live_item(run_id, item_id)
        started_ms = int(
            item.get("startedAtMs")
            or (live_prev.get("started_at_ms") if live_prev else completed_ms)
        )
        duration_ms = max(0, completed_ms - started_ms)

        if itype == "userMessage":
            self._confirm_steer_delivery(run_id, item)
            return

        if itype == "reasoning":
            summary_list = list(item.get("summary") or [])
            content_list = list(item.get("content") or [])
            if not summary_list and live_prev:
                summary_list = list((live_prev.get("payload") or {}).get("summary") or [])
            if not content_list and live_prev:
                content_list = list((live_prev.get("payload") or {}).get("content") or [])
            secs = max(1, int(round(duration_ms / 1000.0))) if duration_ms > 0 else 0
            if secs >= 60:
                thought_label = f"Thought for {int(round(secs / 60.0))}m"
            elif secs >= 1:
                thought_label = f"Thought for {secs}s"
            else:
                thought_label = "Thought"
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "reasoning",
                thought_label,
                {"summary": summary_list, "content": content_list, "duration_ms": duration_ms},
                turn_id=turn_id,
                item_id=item_id,
                status="completed",
                ts_ms=completed_ms,
            )
            return

        if itype == "agentMessage":
            text = str(item.get("text") or "")
            if not text and live_prev:
                text = str((live_prev.get("payload") or {}).get("text") or "")
            preview = " ".join(text.split())[:100]
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "message",
                preview or "Agent response",
                {
                    "text": text,
                    "phase": item.get("phase"),
                    "duration_ms": duration_ms,
                    "content_tokens": params.get("contentTokenCount"),
                },
                turn_id=turn_id,
                item_id=item_id,
                status="completed",
                ts_ms=completed_ms,
            )
            return

        if itype == "commandExecution":
            with self._lock:
                ts = self._active_turns.get(run_id)
                if ts is not None:
                    ts.running_command_pids.pop(item_id, None)
            cmd = str(item.get("command") or (live_prev.get("payload", {}).get("command") if live_prev else "") or "")
            actions = item.get("commandActions") or (live_prev.get("payload", {}).get("actions") if live_prev else []) or []
            verb_kind, summary, _ = _describe_command_item(cmd, actions)
            raw_out = item.get("aggregatedOutput")
            if raw_out is None and live_prev:
                raw_out = (live_prev.get("payload") or {}).get("output") or ""
            clean_out = strip_ansi(str(raw_out or ""))
            exit_code = item.get("exitCode")
            cmd_dur = item.get("durationMs") if item.get("durationMs") is not None else duration_ms
            cmd_status = str(item.get("status") or ("completed" if exit_code in (None, 0) else "failed"))
            if exit_code not in (None, 0) and cmd_status == "completed":
                cmd_status = "failed"
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "command",
                summary,
                {
                    "command": cmd,
                    "cwd": str(item.get("cwd") or ""),
                    "actions": actions,
                    "verb_kind": verb_kind,
                    "output": clean_out,
                    "exit_code": exit_code,
                    "duration_ms": cmd_dur,
                    "status": cmd_status,
                },
                turn_id=turn_id,
                item_id=item_id,
                status=cmd_status,
                ts_ms=completed_ms,
            )
            return

        if itype == "fileChange":
            raw_changes = item.get("changes") or []
            saved_changes = (
                self.store.save_diffs(run_id, stage_id or "stage-1", round_num, raw_changes)
                if raw_changes
                else []
            )
            if len(saved_changes) == 1:
                ch0 = saved_changes[0]
                verb = {"add": "Created", "delete": "Deleted"}.get(ch0["kind"], "Edited")
                summary = f"{verb} {_basename(ch0['path'])}"
            elif saved_changes:
                summary = f"Edited {len(saved_changes)} files"
            else:
                summary = "Applied file changes"
            fc_status = str(item.get("status") or "completed")
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "file_change",
                summary,
                {"changes": saved_changes, "status": fc_status},
                turn_id=turn_id,
                item_id=item_id,
                status=fc_status,
                ts_ms=completed_ms,
            )
            return

        if itype == "mcpToolCall":
            srv = str(item.get("server") or "mcp")
            tool = str(item.get("tool") or "tool")
            st = str(item.get("status") or "completed")
            mcp_args = item.get("arguments")
            if mcp_args is None and live_prev:
                mcp_args = (live_prev.get("payload") or {}).get("arguments")
            mcp_summary, _ = _describe_mcp_tool_call(srv, tool, mcp_args)
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "mcp_tool",
                mcp_summary,
                {
                    "server": srv,
                    "tool": tool,
                    "arguments": mcp_args,
                    "result": item.get("result"),
                    "error": item.get("error"),
                    "duration_ms": item.get("durationMs") or duration_ms,
                },
                turn_id=turn_id,
                item_id=item_id,
                status=st,
                ts_ms=completed_ms,
            )
            return

        if itype == "webSearch":
            q = str(item.get("query") or "web")
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "web_search",
                f"Searched web: {q[:70]}",
                {"query": q, "action": item.get("action")},
                turn_id=turn_id,
                item_id=item_id,
                status="completed",
                ts_ms=completed_ms,
            )
            return

        if itype == "plan":
            text = str(item.get("text") or "")
            if not text and live_prev:
                text = str((live_prev.get("payload") or {}).get("text") or "")
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "plan",
                "Updated implementation plan",
                {"text": text},
                turn_id=turn_id,
                item_id=item_id,
                status="completed",
                ts_ms=completed_ms,
            )
            return

        if itype == "contextCompaction":
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "compaction",
                "Compacted conversation context",
                {"duration_ms": duration_ms},
                turn_id=turn_id,
                item_id=item_id,
                status="completed",
                ts_ms=completed_ms,
            )

    def _handle_turn_completed(
        self,
        run_id: str,
        stage_id: Optional[str],
        round_num: int,
        turn_id: Optional[str],
        params: dict[str, Any],
    ) -> None:
        turn_obj = params.get("turn") or {}
        turn_status = str(turn_obj.get("status") or "completed")
        turn_err = turn_obj.get("error")
        duration_ms = turn_obj.get("durationMs")

        self._cancel_pending_approvals(run_id)
        self.store.clear_live_items(run_id)

        if turn_err and isinstance(turn_err, dict) and turn_err.get("message"):
            self.store.append_event(
                run_id,
                stage_id,
                round_num,
                "error",
                f"Turn error: {str(turn_err['message'])[:140]}",
                {"message": turn_err.get("message"), "details": turn_err.get("additionalDetails")},
                turn_id=turn_id,
                status="failed",
            )

        meta = self.store.load_meta(run_id) or {}
        if duration_ms is None and meta.get("turn_started_at_ms"):
            duration_ms = max(0, now_ms() - int(meta["turn_started_at_ms"]))

        effective_stage = stage_id or meta.get("active_stage_id") or "stage-1"
        effective_round = round_num or int(meta.get("active_round") or 1)

        receipt = self.store.build_verification_receipt(
            run_id,
            effective_stage,
            effective_round,
            meta.get("cwd", ""),
            turn_status=turn_status,
            duration_ms=duration_ms,
            token_usage=meta.get("token_usage"),
        )

        self.store.append_event(
            run_id,
            effective_stage,
            effective_round,
            "receipt",
            (
                f"Verification Receipt · {len(receipt['files_touched'])} files, "
                f"{receipt['commands_total']} cmds ({len(receipt['failed_commands'])} failed), "
                f"{len(receipt['suspicious_clues'])} clues"
            ),
            receipt,
            turn_id=turn_id,
            status="completed" if turn_status == "completed" else turn_status,
        )

        dropped_steer_ids: list[str] = []
        with self._lock:
            ts_check = self._active_turns.get(run_id)
            if ts_check is not None:
                ts_check.running_command_pids.clear()
                if turn_status == "interrupted" or ts_check.interrupting:
                    for entry in ts_check.pending_steers:
                        ev_id = str(entry.get("event_id") or "")
                        if ev_id and entry.get("status") != "delivered":
                            dropped_steer_ids.append(ev_id)
                ts_check.pending_steers.clear()

        def _finalize_meta(m: dict[str, Any]) -> None:
            m["active_turn_id"] = None
            m["turn_started_at_ms"] = None
            if dropped_steer_ids:
                deliveries = m.get("steer_deliveries")
                if not isinstance(deliveries, dict):
                    deliveries = {}
                    m["steer_deliveries"] = deliveries
                for sid in dropped_steer_ids:
                    if deliveries.get(sid) != "delivered":
                        deliveries[sid] = "dropped"
            is_review_mode = (m.get("mode") == "review_preset") or len(m.get("stages") or []) > 1
            if is_review_mode:
                for st in m["stages"]:
                    if st["stage_id"] == effective_stage:
                        if st.get("status") not in ("passed", "user_approved"):
                            st["status"] = "awaiting_review"
                        break
                if m.get("status") != "completed":
                    m["status"] = "awaiting_review" if turn_status != "failed" else "failed"
                m["active_focus"] = (
                    f"Awaiting Gemini review · {effective_stage} R{effective_round}"
                    if turn_status == "completed"
                    else f"Turn {turn_status} · {effective_stage} R{effective_round}"
                )
            else:
                final_st = "completed" if turn_status == "completed" else ("interrupted" if turn_status == "interrupted" else "failed")
                for st in m["stages"]:
                    if st["stage_id"] == effective_stage:
                        st["status"] = final_st
                        break
                m["status"] = final_st
                m["active_focus"] = (
                    "Completed"
                    if final_st == "completed"
                    else ("Interrupted" if final_st == "interrupted" else f"Turn {turn_status}")
                )

        self.store.update_meta(run_id, _finalize_meta)

        with self._lock:
            self._last_receipts[run_id] = receipt
            ts = self._active_turns.get(run_id)

        if ts is not None:
            with ts.cond:
                ts.done = True
                ts.turn_status = turn_status
                ts.receipt = receipt
                ts.cond.notify_all()

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_usage_counts(raw: Any) -> dict[str, int]:
        if not isinstance(raw, dict):
            return {
                "input_tokens": 0,
                "output_tokens": 0,
                "cached_input_tokens": 0,
                "reasoning_tokens": 0,
                "total_tokens": 0,
            }
        inp = int(raw.get("inputTokens") or raw.get("input_tokens") or 0)
        out = int(raw.get("outputTokens") or raw.get("output_tokens") or 0)
        cached = int(raw.get("cachedInputTokens") or raw.get("cached_input_tokens") or 0)
        reasoning = int(
            raw.get("reasoningOutputTokens")
            or raw.get("reasoning_output_tokens")
            or raw.get("reasoning_tokens")
            or 0
        )
        tot = int(raw.get("totalTokens") or raw.get("total_tokens") or 0)
        if tot <= 0 and (inp > 0 or out > 0):
            tot = inp + out
        if inp > 0 and cached > inp:
            cached = inp
        return {
            "input_tokens": max(0, inp),
            "output_tokens": max(0, out),
            "cached_input_tokens": max(0, cached),
            "reasoning_tokens": max(0, reasoning),
            "total_tokens": max(0, tot),
        }

    def _maybe_backfill_token_usage(self, run_id: str, meta: dict[str, Any]) -> dict[str, Any]:
        """Self-heal legacy runs whose persisted `token_usage` recorded cumulative `total`
        instead of per-turn `last` by tail-reading the matching local Codex rollout JSONL once."""
        tu = meta.get("token_usage")
        if isinstance(tu, dict) and tu.get("source") == "last":
            return meta
        tid = str(meta.get("thread_id") or "").strip()
        if not tid:
            return meta
        with self._lock:
            if run_id in self._rollout_backfill_checked:
                return meta
            self._rollout_backfill_checked.add(run_id)
        try:
            sessions_root = _codex_home_dir() / "sessions"
            if not sessions_root.is_dir():
                return meta
            # Fast targeted lookup using created_at YYYY/MM/DD folder first, fallback to rglob
            cand_path: Optional[Path] = None
            created = str(meta.get("created_at") or "")
            m_date = re.match(r"^(\d{4})-(\d{2})-(\d{2})", created)
            if m_date:
                day_dir = sessions_root / m_date.group(1) / m_date.group(2) / m_date.group(3)
                if day_dir.is_dir():
                    hits = list(day_dir.glob(f"*{tid}*.jsonl"))
                    if hits:
                        cand_path = hits[0]
            if cand_path is None:
                hits = list(sessions_root.rglob(f"*{tid}*.jsonl"))
                if hits:
                    cand_path = hits[0]
            if cand_path is None or not cand_path.is_file():
                return meta
            # Tail-read last 128 KB for the latest token_count event (<1ms)
            size = cand_path.stat().st_size
            with open(cand_path, "rb") as fh:
                if size > 131072:
                    fh.seek(size - 131072)
                tail_text = fh.read().decode("utf-8", errors="replace")
            last_info: Optional[dict[str, Any]] = None
            for line in reversed(tail_text.splitlines()):
                if '"token_count"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                    payload = obj.get("payload") if isinstance(obj, dict) else None
                    if isinstance(payload, dict) and payload.get("type") == "token_count":
                        info = payload.get("info")
                        if isinstance(info, dict) and isinstance(info.get("last_token_usage"), dict):
                            last_info = info
                            break
                except Exception:
                    continue
            if last_info is not None:
                self._update_token_usage(run_id, last_info)
                refreshed = self.store.load_meta(run_id)
                if refreshed is not None:
                    return refreshed
        except Exception:
            pass
        return meta

    def _update_token_usage(self, run_id: str, tu: dict[str, Any]) -> None:
        """Record accurate per-turn context window occupancy from `tokenUsage.last`
        (falling back to `total`/direct only when `last` is absent) while keeping
        cumulative thread totals in separate `cumulative_*` fields."""
        last_raw = (
            tu.get("last")
            if isinstance(tu.get("last"), dict)
            else (
                tu.get("lastTokenUsage")
                if isinstance(tu.get("lastTokenUsage"), dict)
                else tu.get("last_token_usage")
            )
        )
        total_raw = (
            tu.get("total")
            if isinstance(tu.get("total"), dict)
            else (
                tu.get("totalTokenUsage")
                if isinstance(tu.get("totalTokenUsage"), dict)
                else tu.get("total_token_usage")
            )
        )
        ctx_window_raw = (
            tu.get("modelContextWindow")
            or tu.get("contextWindow")
            or tu.get("model_context_window")
        )
        ctx_window = int(ctx_window_raw) if isinstance(ctx_window_raw, (int, float)) and ctx_window_raw > 0 else None

        has_last = isinstance(last_raw, dict)
        has_total = isinstance(total_raw, dict)
        if has_last:
            ctx_counts = self._extract_usage_counts(last_raw)
            source = "last"
        elif has_total:
            ctx_counts = self._extract_usage_counts(total_raw)
            source = "total"
        else:
            ctx_counts = self._extract_usage_counts(tu)
            source = "direct"

        cum_counts = self._extract_usage_counts(total_raw) if has_total else None

        def _apply(m: dict[str, Any]) -> None:
            prev = m.get("token_usage") if isinstance(m.get("token_usage"), dict) else {}
            eff_window = ctx_window or prev.get("context_window")
            # Ignore transient all-zero heartbeats if we already have valid last-turn context counts
            if (
                source == "last"
                and ctx_counts["total_tokens"] <= 0
                and prev.get("source") == "last"
                and int(prev.get("total_tokens") or 0) > 0
            ):
                usage_obj = dict(prev)
                if eff_window:
                    usage_obj["context_window"] = eff_window
            else:
                usage_obj = {
                    "input_tokens": ctx_counts["input_tokens"],
                    "output_tokens": ctx_counts["output_tokens"],
                    "cached_input_tokens": ctx_counts["cached_input_tokens"],
                    "reasoning_tokens": ctx_counts["reasoning_tokens"],
                    "total_tokens": ctx_counts["total_tokens"],
                    "context_used_tokens": ctx_counts["total_tokens"],
                    "context_window": eff_window,
                    "source": source,
                }
            if cum_counts is not None:
                usage_obj["cumulative_input_tokens"] = cum_counts["input_tokens"]
                usage_obj["cumulative_output_tokens"] = cum_counts["output_tokens"]
                usage_obj["cumulative_cached_input_tokens"] = cum_counts["cached_input_tokens"]
                usage_obj["cumulative_reasoning_tokens"] = cum_counts["reasoning_tokens"]
                usage_obj["cumulative_total_tokens"] = cum_counts["total_tokens"]
            m["token_usage"] = usage_obj

        self.store.update_meta(run_id, _apply)

    def _lookup_run_for_thread(self, thread_id: Optional[str]) -> Optional[str]:
        if not thread_id:
            return None
        with self._lock:
            return self._thread_to_run.get(thread_id)

    def _turn_context(self, run_id: str, turn_id_param: Optional[str]) -> tuple[Optional[str], int, Optional[str]]:
        with self._lock:
            ts = self._active_turns.get(run_id)
            if ts is not None:
                return ts.stage_id, ts.round_num, turn_id_param or ts.turn_id
        meta = self.store.load_meta(run_id) or {}
        return meta.get("active_stage_id"), int(meta.get("active_round") or 1), turn_id_param or meta.get("active_turn_id")

    def _touch_turn_activity(self, run_id: str) -> None:
        with self._lock:
            ts = self._active_turns.get(run_id)
            if ts is not None:
                ts.last_activity_ms = now_ms()

    def _set_focus(self, run_id: str, focus: str) -> None:
        try:
            current = self.store.load_meta_readonly(run_id)
            if current is not None and current.get("active_focus") == focus:
                return
            self.store.update_meta(run_id, lambda m: m.__setitem__("active_focus", focus))
        except Exception:
            pass

    def close(self) -> None:
        with self._lock:
            self._closed = True
            t = self._archive_sync_thread
        if t is not None and t.is_alive():
            t.join(timeout=1.5)
        self.client.close()
