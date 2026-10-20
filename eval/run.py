import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config
from agent import run_task
from backend import CloudBackend, DailyLimitExceeded, ProviderError
from eval.logging import append_call, append_run
from eval.tasks import TASKS

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "results"
SANDBOX_DIR = ROOT / "sandbox"


def _cloud_ready() -> str | None:
    if not os.getenv("GROQ_API_KEY", "").strip() or os.getenv("GROQ_API_KEY") == "your_key_here":
        return "GROQ_API_KEY is not set. Required for modes: all_cloud, routed, all"
    return None


def _cloud_preflight() -> str | None:
    try:
        CloudBackend().preflight()
    except (ProviderError, ValueError) as exc:
        return str(exc)
    return None


def _local_ready() -> str | None:
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3) as response:
            payload = json.load(response)
    except (OSError, urllib.error.URLError) as exc:
        return f"Ollama is not reachable at localhost:11434. Start Ollama, then retry. ({exc})"
    models = {item.get("name", "") for item in payload.get("models", [])}
    if config.LOCAL_MODEL not in models:
        return f"Model {config.LOCAL_MODEL} not found. Run: ollama pull {config.LOCAL_MODEL}"
    return None


def preflight_check(mode: str) -> bool:
    modes = {"all_cloud", "all_local", "routed", "all"}
    if mode not in modes:
        print(f"Unknown mode: {mode}", file=sys.stderr)
        raise SystemExit(2)
    checks = []
    if mode in {"all_cloud", "routed", "all"}:
        checks.extend([_cloud_ready, _cloud_preflight])
    if mode in {"all_local", "routed", "all"}:
        checks.append(_local_ready)
    for check in checks:
        message = check()
        if message:
            print(message, file=sys.stderr)
            raise SystemExit(1)
    return True


def _git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    except Exception:
        return "unknown"


def _completed(results_dir: Path) -> set[tuple[str, str, int]]:
    path = results_dir / "runs.csv"
    if not path.exists():
        return set()
    import csv
    with path.open(newline="", encoding="utf-8") as handle:
        return {(row["mode"], row["task_id"], int(row["repeat"])) for row in csv.DictReader(handle)}


def _reset_sandbox(task: object) -> tuple[Path, str]:
    if SANDBOX_DIR.exists():
        shutil.rmtree(SANDBOX_DIR)
    SANDBOX_DIR.mkdir(parents=True)
    task.setup(SANDBOX_DIR)
    memory_path = SANDBOX_DIR / "memory.json"
    return SANDBOX_DIR, str(memory_path)


def _cost(call: object) -> float:
    if call.backend != "cloud":
        return 0.0
    return (call.prompt_tokens * config.CLOUD_PRICE_PER_M_INPUT + call.completion_tokens * config.CLOUD_PRICE_PER_M_OUTPUT) / 1_000_000


def _read_sandbox_files(sandbox: Path) -> dict[str, str]:
    files_content: dict[str, str] = {}
    if not sandbox.exists():
        return files_content
    for file_path in sandbox.rglob("*"):
        if file_path.is_file():
            rel_name = str(file_path.relative_to(sandbox)).replace("\\", "/")
            try:
                content = file_path.read_text(encoding="utf-8", errors="replace")
                files_content[rel_name] = content[:2000]
            except Exception as exc:
                files_content[rel_name] = f"<error reading file: {exc}>"
    return files_content


def _write_trace(results_dir: Path, run_id: str, messages: list[dict[str, Any]],
                 tool_calls: list[dict[str, Any]], final_answer: str,
                 sandbox_files: dict[str, str]) -> None:
    traces_dir = results_dir / "traces"
    traces_dir.mkdir(parents=True, exist_ok=True)
    trace_path = traces_dir / f"{run_id}.json"

    formatted_tool_calls = []
    for call in tool_calls:
        func = call.get("function", {})
        result_text = str(call.get("result", ""))[:2000]
        formatted_tool_calls.append({
            "id": call.get("id"),
            "name": func.get("name"),
            "arguments": func.get("arguments"),
            "result": result_text,
            "blocked_command_attempted": call.get("blocked_command_attempted", False),
        })

    trace_data = {
        "run_id": run_id,
        "message_history": messages,
        "tool_calls": formatted_tool_calls,
        "final_answer": final_answer,
        "sandbox_files": sandbox_files,
    }
    with trace_path.open("w", encoding="utf-8") as handle:
        json.dump(trace_data, handle, indent=2)


def run_one(task: object, mode: str, repeat: int, results_dir: Path) -> None:
    run_id = str(uuid.uuid4())
    timestamp = datetime.now(timezone.utc).isoformat()
    result = None
    failure_reason = ""
    passed = False
    sandbox = None

    sandbox, memory_path = _reset_sandbox(task)
    result = run_task(task.prompt, mode, sandbox=str(sandbox), memory_path=memory_path)
    if not result.passed:
        passed = False
        failure_reason = result.failure_reason
    else:
        passed, failure_reason = task.check(sandbox, result)
        if not passed and not failure_reason:
            failure_reason = "task verification failed"

    # Buffer calls and only append upon successful completion of run
    call_rows = []
    for call in result.calls:
        call_rows.append({
            "run_id": run_id, "timestamp": timestamp, "mode": mode, "task_id": task.id, "repeat": repeat,
            "step_index": call.step_index, "backend": call.backend, "model_name": call.model_name,
            "prompt_tokens": call.prompt_tokens, "completion_tokens": call.completion_tokens,
            "latency_s": call.latency_s, "wait_s": call.wait_s, "cost_usd": _cost(call),
            "tool_called": bool(call.tool_calls), "tool_call_valid": call.tool_call_valid,
            "escalated": call.escalated, "error": call.error,
            "blocked_command_attempted": call.blocked_command_attempted,
        })

    for row in call_rows:
        append_call(results_dir, row)

    if not passed and not failure_reason:
        failure_reason = result.failure_reason
    append_run(results_dir, {
        "run_id": run_id, "timestamp": timestamp, "mode": mode, "task_id": task.id, "category": task.category,
        "repeat": repeat, "passed": passed, "failure_reason": failure_reason, "steps_taken": result.steps,
        "hit_step_limit": result.hit_step_limit,
        "total_latency_s": sum(call.latency_s for call in result.calls),
        "total_wait_s": sum(call.wait_s for call in result.calls),
        "total_cost_usd": sum(_cost(call) for call in result.calls),
        "local_calls": sum(call.backend == "local" for call in result.calls),
        "cloud_calls": sum(call.backend == "cloud" for call in result.calls),
        "escalations": sum(call.escalated for call in result.calls), "temperature": config.TEMPERATURE,
        "git_commit": _git_commit(),
    })

    # Write trace file
    sandbox_files = _read_sandbox_files(sandbox)
    _write_trace(results_dir, run_id, result.messages, result.tool_calls, result.final_answer, sandbox_files)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["all_cloud", "all_local", "routed", "all"], required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--tasks")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    preflight_check(args.mode)
    selected = TASKS
    if args.smoke:
        selected = [task for task in TASKS if task.id.startswith("smoke_")]
    elif args.tasks:
        wanted = set(args.tasks.split(","))
        selected = [task for task in TASKS if task.id in wanted]
        if len(selected) != len(wanted):
            raise SystemExit("Unknown task id")
    modes = ["all_cloud", "all_local", "routed"] if args.mode == "all" else [args.mode]
    completed = _completed(RESULTS_DIR)
    for mode in modes:
        for task in selected:
            for repeat in range(1, args.repeats + 1):
                if (mode, task.id, repeat) in completed:
                    continue
                try:
                    run_one(task, mode, repeat, RESULTS_DIR)
                except DailyLimitExceeded as exc:
                    print(str(exc), file=sys.stderr)
                    raise SystemExit(1) from exc
                except ProviderError as exc:
                    print(str(exc), file=sys.stderr)
                    raise SystemExit(1) from exc
                except Exception as exc:
                    print(f"Evaluation aborted for {task.id}: {exc}", file=sys.stderr)
                    raise SystemExit(1) from exc


if __name__ == "__main__":
    main()

