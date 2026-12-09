"""Isolated workspace lifecycle manager for Codex Forge (`inherit` / `share` / `branch`).

Matches Antigravity's native subagent workspace semantics:
- `inherit`: run directly in the parent workspace directory.
- `share`: isolated working copy sharing the parent Git repository's object storage
  (`git worktree add --detach`), mirroring any uncommitted parent working-tree changes
  and tracking a baseline tree SHA so only the subagent's net delta is diffed/applied.
- `branch`: fully standalone Git clone (`git clone --no-hardlinks`) checked out on a
  dedicated branch `codex-forge/<run_id>` with mirrored dirty state and baseline tree SHA.
- Non-Git directories gracefully fall back to a filtered directory copy with a SHA-256
  baseline manifest so `status`, `diff`, `apply`, and `cleanup` work identically.

Pure Python 3.13 standard library.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

VALID_WORKSPACE_MODES = ("inherit", "share", "branch")

COPY_IGNORE_DIRS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    "target",
    ".next",
    ".nuxt",
}


def normalize_workspace_mode(raw: Optional[str]) -> str:
    val = str(raw or "inherit").strip().lower()
    if val in VALID_WORKSPACE_MODES:
        return val
    return "inherit"


def _safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value or "ws").strip("_") or "ws"


def _run_git(cwd: str | Path, args: list[str], *, env: Optional[dict[str, str]] = None, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=timeout,
    )


def _detect_git_repo(cwd: Path) -> Optional[tuple[Path, str, Path]]:
    """Return `(repo_root, head_sha, rel_subpath)` if `cwd` is inside a Git repo with HEAD."""
    try:
        top = _run_git(cwd, ["rev-parse", "--show-toplevel"], timeout=10)
        if top.returncode != 0 or not top.stdout.strip():
            return None
        repo_root = Path(top.stdout.strip()).resolve()
        head = _run_git(repo_root, ["rev-parse", "--verify", "HEAD"], timeout=10)
        if head.returncode != 0 or not head.stdout.strip():
            return None
        head_sha = head.stdout.strip()
        try:
            rel = cwd.resolve().relative_to(repo_root)
        except ValueError:
            rel = Path(".")
        return (repo_root, head_sha, rel)
    except Exception:
        return None


def _remove_readonly_onexc(func: Any, path: str, _exc: Any) -> None:
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except Exception:
        pass


def _rmtree_force(path: Path) -> None:
    if not path.exists():
        return
    try:
        shutil.rmtree(path, onexc=_remove_readonly_onexc)
    except TypeError:
        # Python <3.12 fallback
        shutil.rmtree(path, onerror=_remove_readonly_onexc)  # type: ignore[call-arg]


def _mirror_git_dirty_state(src_repo: Path, dst_repo: Path) -> None:
    """Mirror uncommitted tracked edits/deletions and untracked non-ignored files from src_repo to dst_repo."""
    status = _run_git(src_repo, ["status", "--porcelain=v1", "-z", "-uall"], timeout=20)
    if status.returncode != 0 or not status.stdout:
        return
    entries = status.stdout.split("\0")
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        xy = entry[:2]
        rel_path = entry[3:]
        # Renamed/copied entries carry an extra NUL-terminated original path
        if "R" in xy or "C" in xy:
            if i < len(entries):
                orig_path = entries[i]
                i += 1
                orig_dst = dst_repo / orig_path
                if orig_dst.exists() and not (src_repo / orig_path).exists():
                    if orig_dst.is_dir():
                        _rmtree_force(orig_dst)
                    else:
                        orig_dst.unlink(missing_ok=True)
        src_file = src_repo / rel_path
        dst_file = dst_repo / rel_path
        if not src_file.exists():
            if dst_file.exists():
                if dst_file.is_dir():
                    _rmtree_force(dst_file)
                else:
                    dst_file.unlink(missing_ok=True)
            continue
        if src_file.is_symlink():
            continue
        if src_file.is_dir():
            dst_file.mkdir(parents=True, exist_ok=True)
            continue
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dst_file)


def _snapshot_git_working_tree(repo_dir: Path) -> str:
    """Capture the exact working-tree state (tracked + untracked non-ignored) as a Git tree SHA
    using a disposable temp index without touching the repo's real index or HEAD."""
    with tempfile.TemporaryDirectory(prefix="codex-forge-ws-idx-") as tmpdir:
        tmp_index = os.path.join(tmpdir, "index")
        env = os.environ.copy()
        env["GIT_INDEX_FILE"] = tmp_index
        _run_git(repo_dir, ["add", "-A"], env=env, timeout=30)
        tree = _run_git(repo_dir, ["write-tree"], env=env, timeout=15)
        if tree.returncode == 0 and tree.stdout.strip():
            return tree.stdout.strip()
    return ""


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _build_copy_manifest(root: Path) -> dict[str, str]:
    manifest: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in COPY_IGNORE_DIRS]
        base = Path(dirpath)
        for fn in filenames:
            fp = base / fn
            if fp.is_symlink():
                continue
            rel = fp.relative_to(root).as_posix()
            try:
                manifest[rel] = _file_sha256(fp)
            except OSError:
                continue
    return manifest


def _copy_workspace_dir(src: Path, dst: Path) -> None:
    def _ignore(_dir: str, names: list[str]) -> set[str]:
        return {n for n in names if n in COPY_IGNORE_DIRS}

    shutil.copytree(src, dst, ignore=_ignore, symlinks=False, dirs_exist_ok=False)


def prepare_workspace(
    parent_cwd: str,
    mode: str,
    run_id: str,
    data_dir: Path,
) -> dict[str, Any]:
    """Prepare the execution workspace for a Codex Forge run (`inherit`, `share`, or `branch`)."""
    norm_mode = normalize_workspace_mode(mode)
    parent_path = Path(parent_cwd or os.getcwd()).resolve()
    if norm_mode == "inherit":
        return {
            "workspace_mode": "inherit",
            "workspace_backend": "inherit",
            "workspace_parent_cwd": str(parent_path),
            "workspace_parent_repo_root": "",
            "workspace_root": "",
            "workspace_cwd": str(parent_path),
            "workspace_branch": "",
            "workspace_base_commit": "",
            "workspace_base_tree": "",
            "workspace_manifest_path": "",
            "workspace_cleaned": False,
        }

    ws_base = Path(data_dir) / "workspaces"
    ws_base.mkdir(parents=True, exist_ok=True)
    safe_rid = _safe_id(run_id)
    ws_root = (ws_base / safe_rid).resolve()
    if ws_root.exists():
        _rmtree_force(ws_root)

    git_info = _detect_git_repo(parent_path)
    if git_info is not None:
        repo_root, head_sha, rel_subpath = git_info
        branch_name = ""
        backend = "worktree"

        if norm_mode == "share":
            res = _run_git(repo_root, ["worktree", "add", "--detach", str(ws_root), head_sha], timeout=60)
            if res.returncode != 0:
                raise RuntimeError(f"Failed to create shared git worktree: {res.stderr.strip() or res.stdout.strip()}")
            backend = "worktree"
        else:
            # `branch`: fully isolated local clone on dedicated branch codex-forge/<run_id>
            branch_name = f"codex-forge/{safe_rid}"
            res = subprocess.run(
                ["git", "clone", "--no-hardlinks", "--no-checkout", str(repo_root), str(ws_root)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
            if res.returncode != 0:
                raise RuntimeError(f"Failed to clone isolated branch workspace: {res.stderr.strip() or res.stdout.strip()}")
            co = _run_git(ws_root, ["checkout", "-B", branch_name, head_sha], timeout=60)
            if co.returncode != 0:
                _rmtree_force(ws_root)
                raise RuntimeError(f"Failed to checkout branch {branch_name}: {co.stderr.strip() or co.stdout.strip()}")
            backend = "clone"

        _mirror_git_dirty_state(repo_root, ws_root)
        base_tree = _snapshot_git_working_tree(ws_root) or head_sha
        effective_cwd = (ws_root / rel_subpath).resolve() if str(rel_subpath) not in ("", ".") else ws_root
        effective_cwd.mkdir(parents=True, exist_ok=True)
        return {
            "workspace_mode": norm_mode,
            "workspace_backend": backend,
            "workspace_parent_cwd": str(parent_path),
            "workspace_parent_repo_root": str(repo_root),
            "workspace_root": str(ws_root),
            "workspace_cwd": str(effective_cwd),
            "workspace_branch": branch_name,
            "workspace_base_commit": head_sha,
            "workspace_base_tree": base_tree,
            "workspace_manifest_path": "",
            "workspace_cleaned": False,
        }

    # Non-Git fallback: filtered directory copy + SHA-256 baseline manifest
    _copy_workspace_dir(parent_path, ws_root)
    manifest = _build_copy_manifest(ws_root)
    manifest_path = ws_base / f"{safe_rid}.baseline.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return {
        "workspace_mode": norm_mode,
        "workspace_backend": "copy",
        "workspace_parent_cwd": str(parent_path),
        "workspace_parent_repo_root": "",
        "workspace_root": str(ws_root),
        "workspace_cwd": str(ws_root),
        "workspace_branch": "",
        "workspace_base_commit": "",
        "workspace_base_tree": "",
        "workspace_manifest_path": str(manifest_path),
        "workspace_cleaned": False,
    }


def _git_delta_from_baseline(ws_root: Path, base_tree: str) -> tuple[list[dict[str, str]], str]:
    """Return `(changed_files, unified_diff)` comparing current `ws_root` working tree against `base_tree`."""
    cur_tree = _snapshot_git_working_tree(ws_root)
    if not cur_tree or not base_tree or cur_tree == base_tree:
        return ([], "")

    ns = _run_git(
        ws_root,
        ["-c", "core.quotepath=false", "diff-tree", "-r", "--name-status", "--no-renames", "-z", base_tree, cur_tree],
        timeout=20,
    )
    changes: list[dict[str, str]] = []
    if ns.returncode == 0 and ns.stdout:
        tokens = [t for t in ns.stdout.split("\0") if t]
        idx = 0
        while idx + 1 < len(tokens):
            code = tokens[idx].strip()
            path = tokens[idx + 1].strip()
            idx += 2
            if code and path:
                changes.append({"status": code, "path": path})

    diff_res = _run_git(ws_root, ["-c", "core.quotepath=false", "diff", "--binary", base_tree, cur_tree], timeout=30)
    # Also compute clean text diff for human/model display
    text_diff_res = _run_git(ws_root, ["-c", "core.quotepath=false", "diff", base_tree, cur_tree], timeout=30)
    diff_text = text_diff_res.stdout if text_diff_res.returncode == 0 else diff_res.stdout
    return (changes, diff_text or "")


def _copy_delta_from_manifest(ws_root: Path, manifest_path: Path) -> tuple[list[dict[str, str]], str]:
    old_manifest: dict[str, str] = {}
    if manifest_path.is_file():
        try:
            old_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            old_manifest = {}
    new_manifest = _build_copy_manifest(ws_root)
    all_keys = sorted(set(old_manifest.keys()) | set(new_manifest.keys()))
    changes: list[dict[str, str]] = []
    for k in all_keys:
        old_h = old_manifest.get(k)
        new_h = new_manifest.get(k)
        if old_h is None and new_h is not None:
            changes.append({"status": "A", "path": k})
        elif old_h is not None and new_h is None:
            changes.append({"status": "D", "path": k})
        elif old_h != new_h:
            changes.append({"status": "M", "path": k})
    return (changes, "")


def inspect_workspace(meta: dict[str, Any]) -> dict[str, Any]:
    mode = normalize_workspace_mode(meta.get("workspace_mode"))
    backend = str(meta.get("workspace_backend") or mode)
    ws_root_str = str(meta.get("workspace_root") or "")
    ws_root = Path(ws_root_str) if ws_root_str else None
    cleaned = bool(meta.get("workspace_cleaned", False))
    exists = bool(ws_root and ws_root.is_dir()) and not cleaned

    changes: list[dict[str, str]] = []
    if mode != "inherit" and exists and ws_root is not None:
        if backend in ("worktree", "clone"):
            base_tree = str(meta.get("workspace_base_tree") or meta.get("workspace_base_commit") or "")
            changes, _ = _git_delta_from_baseline(ws_root, base_tree)
        elif backend == "copy":
            mp = Path(str(meta.get("workspace_manifest_path") or ""))
            changes, _ = _copy_delta_from_manifest(ws_root, mp)

    return {
        "ok": True,
        "action": "status",
        "run_id": meta.get("run_id", ""),
        "workspace_mode": mode,
        "workspace_backend": backend,
        "workspace_parent_cwd": meta.get("workspace_parent_cwd") or meta.get("cwd", ""),
        "workspace_root": ws_root_str,
        "workspace_cwd": meta.get("cwd", ""),
        "workspace_branch": meta.get("workspace_branch", ""),
        "workspace_cleaned": cleaned,
        "exists": exists,
        "changed_files": changes,
        "changed_count": len(changes),
    }


def diff_workspace(meta: dict[str, Any], max_chars: int = 64000) -> dict[str, Any]:
    info = inspect_workspace(meta)
    mode = info["workspace_mode"]
    if mode == "inherit":
        return {**info, "action": "diff", "diff": "", "truncated": False, "note": "Workspace mode is inherit (no isolated workspace)."}
    if not info["exists"]:
        return {**info, "action": "diff", "diff": "", "truncated": False, "note": "Isolated workspace has already been cleaned up."}

    ws_root = Path(info["workspace_root"])
    backend = info["workspace_backend"]
    diff_text = ""
    if backend in ("worktree", "clone"):
        base_tree = str(meta.get("workspace_base_tree") or meta.get("workspace_base_commit") or "")
        changes, diff_text = _git_delta_from_baseline(ws_root, base_tree)
        info["changed_files"] = changes
        info["changed_count"] = len(changes)
    elif backend == "copy":
        parent_root = Path(info["workspace_parent_cwd"])
        pieces: list[str] = []
        for ch in info["changed_files"]:
            rel = ch["path"]
            p_file = parent_root / rel
            w_file = ws_root / rel
            old_lines = p_file.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if p_file.is_file() else []
            new_lines = w_file.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if w_file.is_file() else []
            ud = "".join(difflib.unified_diff(old_lines, new_lines, fromfile=f"a/{rel}", tofile=f"b/{rel}"))
            if ud:
                pieces.append(ud)
        diff_text = "\n".join(pieces)

    truncated = len(diff_text) > max_chars
    if truncated:
        diff_text = diff_text[:max_chars] + f"\n... [truncated {len(diff_text) - max_chars} chars]"
    return {
        **info,
        "action": "diff",
        "diff": diff_text,
        "truncated": truncated,
    }


def apply_workspace(meta: dict[str, Any]) -> dict[str, Any]:
    """Integrate net file changes (add/modify/delete) from the isolated workspace back into the parent workspace."""
    info = inspect_workspace(meta)
    mode = info["workspace_mode"]
    if mode == "inherit":
        return {**info, "action": "apply", "applied_files": [], "deleted_files": [], "note": "Workspace mode is inherit; edits are already in the parent workspace."}
    if not info["exists"]:
        raise RuntimeError("Isolated workspace does not exist or was already cleaned up.")

    ws_root = Path(info["workspace_root"])
    backend = info["workspace_backend"]
    target_root = Path(str(meta.get("workspace_parent_repo_root") or info["workspace_parent_cwd"]))

    changes: list[dict[str, str]]
    if backend in ("worktree", "clone"):
        base_tree = str(meta.get("workspace_base_tree") or meta.get("workspace_base_commit") or "")
        changes, _ = _git_delta_from_baseline(ws_root, base_tree)
    else:
        mp = Path(str(meta.get("workspace_manifest_path") or ""))
        changes, _ = _copy_delta_from_manifest(ws_root, mp)

    applied: list[str] = []
    deleted: list[str] = []
    for ch in changes:
        code = ch["status"]
        rel = ch["path"]
        src = ws_root / rel
        dst = target_root / rel
        if code.startswith("D") or not src.exists():
            if dst.exists():
                if dst.is_dir():
                    _rmtree_force(dst)
                else:
                    dst.unlink(missing_ok=True)
                deleted.append(rel)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            applied.append(rel)

    return {
        "ok": True,
        "action": "apply",
        "run_id": meta.get("run_id", ""),
        "workspace_mode": mode,
        "workspace_backend": backend,
        "target_root": str(target_root),
        "applied_files": applied,
        "deleted_files": deleted,
        "summary": f"Integrated {len(applied)} updated/added and {len(deleted)} deleted file(s) into {target_root}.",
    }


def cleanup_workspace(meta: dict[str, Any]) -> dict[str, Any]:
    """Delete an isolated `share` worktree or `branch` clone cleanly."""
    mode = normalize_workspace_mode(meta.get("workspace_mode"))
    if mode == "inherit":
        return {
            "ok": True,
            "action": "cleanup",
            "run_id": meta.get("run_id", ""),
            "workspace_mode": "inherit",
            "cleaned": False,
            "note": "Workspace mode is inherit; nothing to remove.",
        }

    ws_root_str = str(meta.get("workspace_root") or "")
    ws_root = Path(ws_root_str) if ws_root_str else None
    backend = str(meta.get("workspace_backend") or "")
    parent_repo = str(meta.get("workspace_parent_repo_root") or "")

    if ws_root is not None and ws_root.exists():
        if backend == "worktree" and parent_repo and Path(parent_repo).is_dir():
            _run_git(parent_repo, ["worktree", "remove", "--force", str(ws_root)], timeout=30)
            _run_git(parent_repo, ["worktree", "prune"], timeout=15)
        if ws_root.exists():
            _rmtree_force(ws_root)
    elif backend == "worktree" and parent_repo and Path(parent_repo).is_dir():
        _run_git(parent_repo, ["worktree", "prune"], timeout=15)

    mp_str = str(meta.get("workspace_manifest_path") or "")
    if mp_str:
        Path(mp_str).unlink(missing_ok=True)

    return {
        "ok": True,
        "action": "cleanup",
        "run_id": meta.get("run_id", ""),
        "workspace_mode": mode,
        "workspace_backend": backend,
        "workspace_root": ws_root_str,
        "cleaned": True,
    }
