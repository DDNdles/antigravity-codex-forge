"""Reactive background waiter for Codex Forge turns.

Pure Python 3.13 standard library.
Launched via Antigravity's native `run_command` background task system after
`forge_invoke` / `forge_run_stage` dispatches a Codex turn asynchronously.
Watches `events.jsonl` and `meta.json` at near-zero CPU/IO until the target
`(stage_id, round)` finishes, prints the deterministic Verification Receipt to
stdout, and exits 0 so Antigravity's native messaging bus wakes the main agent
automatically — zero `forge_wait_stage` polling loops and zero MCP timeouts.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Optional

if __package__ in (None, ""):
    _parent = str(Path(__file__).resolve().parent.parent)
    if _parent not in sys.path:
        sys.path.insert(0, _parent)

from server.conversation_sync import stamp_run_conversation_id, sync_runs_archive_on_disk
from server.trace_store import TraceStore


def format_receipt_markdown(
    receipt: dict[str, Any],
    *,
    thread_id: Optional[str] = None,
    stage_status: str = "completed",
) -> str:
    """Format a compact (<3.5 KB), never-truncated Verification Receipt for the parent agent."""
    dur_ms = receipt.get("duration_ms")
    dur_str = f"{dur_ms / 1000.0:.1f}s" if isinstance(dur_ms, (int, float)) else "-"
    step_range = str(receipt.get("step_range") or "").strip()
    step_part = f" | steps={step_range}" if step_range and step_range != "-" else ""
    lines = [
        f"[Verification Receipt] run_id={receipt['run_id']} | stage={receipt['stage_id']} | round={receipt['round']} | turn_status={receipt['turn_status']} | duration={dur_str}{step_part}",
        f"thread_id: {thread_id or '-'} | stage_status: {stage_status} | events: {receipt.get('events_count', 0)}",
    ]
    tpath = str(receipt.get("transcript_path") or "").strip()
    if tpath:
        lines.append(f"transcript: {tpath}")

    files = receipt.get("files_touched") or []
    lines.append(f"Files touched ({len(files)}):")
    for f in files[:18]:
        sz = f"{f['size_bytes']} B" if f.get("size_bytes") is not None else "n/a"
        flag = f" [ANOMALY: {f['anomaly']}]" if f.get("anomaly") else ""
        lines.append(f"  - {f['kind']} {f['path']} (+{f['added']} -{f['removed']}, {sz}){flag}")
    if len(files) > 18:
        lines.append(f"  … +{len(files) - 18} more files (see transcript)")

    if receipt.get("empty_files"):
        lines.append(f"WARNING empty (0 B) files: {', '.join(receipt['empty_files'][:8])}")
    if receipt.get("missing_files"):
        lines.append(f"WARNING missing files: {', '.join(receipt['missing_files'][:8])}")

    failed_cmds = receipt.get("failed_commands") or []
    lines.append(f"Commands executed: {receipt.get('commands_total', 0)} | Non-zero/failed: {len(failed_cmds)}")
    for fc in failed_cmds[:5]:
        step_lbl = f"step {fc['step']}" if fc.get("step") else fc.get("event_id", "-")
        lines.append(
            f"  - [{step_lbl}] exit={fc['exit_code']} `{str(fc.get('command') or '')[:120]}` tail={str(fc.get('output_tail') or '')[:120]!r}"
        )
    if len(failed_cmds) > 5:
        lines.append(f"  … +{len(failed_cmds) - 5} more failed commands (see transcript)")

    err_evs = receipt.get("error_events") or []
    if err_evs:
        reconnect_cnt = sum(1 for ee in err_evs if "reconnecting" in str(ee.get("message") or "").lower())
        other_errs = [ee for ee in err_evs if "reconnecting" not in str(ee.get("message") or "").lower()]
        if other_errs or reconnect_cnt:
            lines.append(f"Error events ({len(err_evs)}):")
            for ee in other_errs[:5]:
                step_lbl = f"step {ee['step']}" if ee.get("step") else ee.get("event_id", "-")
                lines.append(f"  - [{step_lbl}] {str(ee.get('message') or '')[:160]}")
            if reconnect_cnt:
                lines.append(f"  - transient network reconnects: ×{reconnect_cnt}")

    clues = receipt.get("suspicious_clues") or []
    if clues:
        lines.append(f"Suspicious clues ({len(clues)}):")
        for cl in clues[:6]:
            step_lbl = f"step {cl['step']}" if cl.get("step") else cl.get("event_id", "-")
            lines.append(f"  - [{step_lbl}] ({cl['kind']}/{cl['keyword']}) {str(cl.get('snippet') or '')[:120]}")

    excerpt = receipt.get("codex_reply_excerpt") or ""
    if excerpt:
        lines.append("Codex reply excerpt:")
        lines.append(excerpt)

    hint = receipt.get("search_hint", "")
    if hint:
        lines.append(hint)
    return "\n".join(lines)


def build_wait_command(
    data_dir: str | Path,
    run_id: str,
    stage_id: str,
    round_num: int,
    server_pid: Optional[int] = None,
) -> str:
    """Build a shell-safe (PowerShell 5.1 + POSIX sh) command line to wait for a turn."""
    script_path = str(Path(__file__).resolve())
    data_str = str(Path(data_dir).resolve())
    exe_name = Path(sys.executable).stem.lower()
    py_cmd = "python3" if exe_name.startswith("python3") and os.name != "nt" else "python"

    def _q(val: str) -> str:
        return '"' + val.replace('"', '\\"') + '"'

    parts = [
        py_cmd,
        _q(script_path),
        "--data-dir",
        _q(data_str),
        "--run-id",
        _q(run_id),
        "--stage-id",
        _q(stage_id or "stage-1"),
        "--round",
        str(max(1, int(round_num or 1))),
    ]
    if server_pid and int(server_pid) > 0:
        parts.extend(["--server-pid", str(int(server_pid))])
    return " ".join(parts)


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return True
    if sys.platform == "win32":
        try:
            import ctypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong(0)
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return False
                return int(exit_code.value) == STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return True


def _read_meta(meta_path: Path) -> Optional[dict[str, Any]]:
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _scan_events(
    events_path: Path,
    stage_id: str,
    target_round: int,
) -> tuple[Optional[dict[str, Any]], list[dict[str, Any]], Optional[dict[str, Any]]]:
    receipt_ev: Optional[dict[str, Any]] = None
    error_evs: list[dict[str, Any]] = []
    latest_ev: Optional[dict[str, Any]] = None
    try:
        with open(events_path, "r", encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ev_stage = str(ev.get("stage_id") or "")
                ev_round = int(ev.get("round") or 0)
                if stage_id and ev_stage and ev_stage != stage_id:
                    continue
                if ev_round < target_round:
                    continue
                latest_ev = ev
                kind = ev.get("kind")
                if kind == "receipt":
                    receipt_ev = ev
                elif kind == "error":
                    error_evs.append(ev)
    except OSError:
        pass
    return receipt_ev, error_evs, latest_ev


def _finalize_receipt_output(
    data_dir: str | Path,
    run_id: str,
    payload: dict[str, Any],
    *,
    thread_id: Optional[str],
    stage_status: str,
) -> str:
    receipt = dict(payload)
    stale_server = False
    tpath = Path(data_dir) / "runs" / run_id / "transcript.jsonl"
    if not tpath.exists():
        try:
            TraceStore(data_dir).ensure_transcript(run_id)
        except Exception:
            pass
    if not receipt.get("step_range") or not receipt.get("transcript_path"):
        stale_server = True
        if tpath.exists():
            receipt["transcript_path"] = str(tpath)
    out = format_receipt_markdown(
        receipt,
        thread_id=thread_id,
        stage_status=stage_status,
    )
    if stale_server:
        out += "\nNote: running codex-forge MCP server process is on an older version; refresh codex-forge MCP in Antigravity to activate the latest build."
    return out


def wait_for_run_round(
    data_dir: str | Path,
    run_id: str,
    stage_id: str,
    target_round: int,
    *,
    server_pid: Optional[int] = None,
    poll_sec: float = 0.25,
    progress_interval_sec: float = 0.0,
    on_progress: Optional[Any] = None,
) -> str:
    """Block efficiently until `(run_id, stage_id, target_round)` finishes and return formatted text."""
    run_dir = Path(data_dir) / "runs" / run_id
    events_path = run_dir / "events.jsonl"
    transcript_path = run_dir / "transcript.jsonl"
    meta_path = run_dir / "meta.json"

    started_t = time.monotonic()
    last_ev_sig: Optional[tuple[int, int]] = None
    last_progress_seq = 0
    last_progress_t = started_t
    progress_lines_emitted = 0
    terminal_seen_at: Optional[float] = None
    pid_dead_seen_at: Optional[float] = None
    last_pid_check = 0.0

    while True:
        # 1. Check events.jsonl only when mtime/size changed
        try:
            st = events_path.stat()
            ev_sig: Optional[tuple[int, int]] = (st.st_mtime_ns, st.st_size)
        except OSError:
            ev_sig = None

        now_t = time.monotonic()
        if ev_sig is not None and ev_sig != last_ev_sig:
            last_ev_sig = ev_sig
            receipt_ev, _, latest_ev = _scan_events(events_path, stage_id, target_round)
            if receipt_ev is not None and isinstance(receipt_ev.get("payload"), dict):
                meta = _read_meta(meta_path) or {}
                stage_status = str(meta.get("status") or "completed")
                for st_obj in meta.get("stages") or []:
                    if isinstance(st_obj, dict) and st_obj.get("stage_id") == (stage_id or receipt_ev.get("stage_id")):
                        stage_status = str(st_obj.get("status") or stage_status)
                        break
                return _finalize_receipt_output(
                    data_dir,
                    run_id,
                    receipt_ev["payload"],
                    thread_id=meta.get("thread_id"),
                    stage_status=stage_status,
                )
            if (
                callable(on_progress)
                and progress_interval_sec > 0
                and latest_ev is not None
                and progress_lines_emitted < 25
            ):
                cur_seq = int(latest_ev.get("seq") or 0)
                if cur_seq > last_progress_seq and (now_t - last_progress_t) >= progress_interval_sec:
                    elapsed = int(now_t - started_t)
                    kind = str(latest_ev.get("kind") or "step")
                    summ = str(latest_ev.get("summary") or "")[:100]
                    hint = f" | transcript: {transcript_path}" if progress_lines_emitted == 0 else ""
                    on_progress(f"[step {cur_seq} · {elapsed}s] {kind}: {summ}{hint}")
                    last_progress_seq = cur_seq
                    last_progress_t = now_t
                    progress_lines_emitted += 1

        # 2. Check meta.json for terminal failure/abort before receipt was emitted
        meta = _read_meta(meta_path)
        if meta is not None:
            status = str(meta.get("status") or "")
            active_round = int(meta.get("active_round") or 0)
            active_stage = str(meta.get("active_stage_id") or "")
            stage_matches = (not stage_id) or (not active_stage) or (active_stage == stage_id)
            if stage_matches and active_round >= target_round and status in (
                "failed",
                "interrupted",
                "completed",
                "awaiting_review",
            ):
                if terminal_seen_at is None:
                    terminal_seen_at = now_t
                elif (now_t - terminal_seen_at) >= 0.5:
                    # Final re-scan in case receipt flushed right before meta update
                    receipt_ev, error_evs, _ = _scan_events(events_path, stage_id, target_round)
                    if receipt_ev is not None and isinstance(receipt_ev.get("payload"), dict):
                        return _finalize_receipt_output(
                            data_dir,
                            run_id,
                            receipt_ev["payload"],
                            thread_id=meta.get("thread_id"),
                            stage_status=status,
                        )
                    lines = [
                        f"[Codex Forge · {status.upper()}] run_id={run_id} | stage={stage_id} | round={target_round}",
                        f"thread_id: {meta.get('thread_id') or '-'} | focus: {meta.get('active_focus') or status}",
                        f"transcript: {transcript_path}",
                    ]
                    if error_evs:
                        lines.append("Errors:")
                        for ee in error_evs[-5:]:
                            msg = (ee.get("payload") or {}).get("message") or ee.get("summary") or ""
                            lines.append(f"  - [{ee.get('event_id', '-')}] {msg}")
                    return "\n".join(lines)
            else:
                terminal_seen_at = None

        # 3. Guard against MCP server crash/restart so background waiter never hangs forever
        if server_pid and (now_t - last_pid_check) >= 1.5:
            last_pid_check = now_t
            if not _is_pid_alive(server_pid):
                if pid_dead_seen_at is None:
                    pid_dead_seen_at = now_t
                elif (now_t - pid_dead_seen_at) >= 0.5:
                    receipt_ev, _, _ = _scan_events(events_path, stage_id, target_round)
                    if receipt_ev is not None and isinstance(receipt_ev.get("payload"), dict):
                        meta_final = _read_meta(meta_path) or {}
                        return _finalize_receipt_output(
                            data_dir,
                            run_id,
                            receipt_ev["payload"],
                            thread_id=meta_final.get("thread_id"),
                            stage_status=str(meta_final.get("status") or "completed"),
                        )
                    return (
                        f"[Codex Forge · INTERRUPTED] run_id={run_id} | stage={stage_id} | round={target_round}\n"
                        f"The codex-forge MCP server process (pid={server_pid}) exited before this turn finished."
                    )

        time.sleep(poll_sec)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="Wait for a Codex Forge turn to complete.")
    parser.add_argument("--data-dir", required=True, help="Codex Forge persistent data directory.")
    parser.add_argument("--run-id", required=True, help="Target run_id.")
    parser.add_argument("--stage-id", default="stage-1", help="Target stage_id.")
    parser.add_argument("--round", type=int, default=1, dest="round_num", help="Target round number.")
    parser.add_argument("--server-pid", type=int, default=0, help="Optional MCP server PID for crash detection.")
    parser.add_argument("--poll-ms", type=int, default=250, help="Polling interval in milliseconds.")
    parser.add_argument(
        "--progress-sec",
        type=float,
        default=20.0,
        help="Emit concise 1-line live step progress every N seconds while waiting (0 to disable).",
    )
    args = parser.parse_args()

    # Stamp the real Antigravity conversation ID from shell env if missing, and
    # sync archived status of other bound conversations in the background.
    env_cid = os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "").strip()
    if env_cid:
        stamp_run_conversation_id(args.data_dir, args.run_id, env_cid)
    if os.environ.get("ANTIGRAVITY_LS_ADDRESS") and os.environ.get("ANTIGRAVITY_CSRF_TOKEN"):
        threading.Thread(
            target=sync_runs_archive_on_disk,
            args=(args.data_dir,),
            name="codex-archive-sync",
            daemon=True,
        ).start()

    out = wait_for_run_round(
        data_dir=args.data_dir,
        run_id=args.run_id,
        stage_id=args.stage_id,
        target_round=max(1, args.round_num),
        server_pid=(args.server_pid if args.server_pid > 0 else None),
        poll_sec=max(0.05, args.poll_ms / 1000.0),
        progress_interval_sec=max(0.0, float(args.progress_sec)),
        on_progress=(lambda line: print(line, flush=True)) if float(args.progress_sec) > 0 else None,
    )
    print(out, flush=True)


if __name__ == "__main__":
    main()
