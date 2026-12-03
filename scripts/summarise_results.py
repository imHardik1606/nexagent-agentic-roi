#!/usr/bin/env python3
"""Summarise the single-run and repeated evaluation CSVs."""

import argparse
import csv
import random
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SINGLE_RUN_DIR = ROOT / "single_run_results"
REPEATED_RUN_DIR = ROOT / "results"
OUTPUT = ROOT / "results" / "SUMMARY.md"
BOOTSTRAP_DRAWS = 20_000
BOOTSTRAP_SEED = 42
REQUIRED_COLUMNS = {
    "mode",
    "task_id",
    "repeat",
    "passed",
    "total_latency_s",
    "total_cost_usd",
}


def parse_bool(value: str, *, csv_path: Path, row_number: int) -> bool:
    normalised = value.strip().lower()
    if normalised == "true":
        return True
    if normalised == "false":
        return False
    raise ValueError(f"{csv_path}:{row_number}: invalid passed value {value!r}")


def read_runs(csv_path: Path) -> list[dict[str, Any]]:
    with csv_path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"{csv_path}: missing CSV header")
        missing = REQUIRED_COLUMNS.difference(reader.fieldnames)
        if missing:
            raise ValueError(f"{csv_path}: missing columns: {', '.join(sorted(missing))}")

        rows: list[dict[str, Any]] = []
        seen: set[tuple[str, str, int]] = set()
        for row_number, raw in enumerate(reader, start=2):
            try:
                mode = raw["mode"].strip()
                task_id = raw["task_id"].strip()
                repeat = int(raw["repeat"])
                latency = float(raw["total_latency_s"])
                cost = float(raw["total_cost_usd"])
            except (AttributeError, TypeError, ValueError) as exc:
                raise ValueError(f"{csv_path}:{row_number}: invalid run data") from exc

            if not mode or not task_id:
                raise ValueError(f"{csv_path}:{row_number}: mode and task_id must not be blank")
            if repeat < 1:
                raise ValueError(f"{csv_path}:{row_number}: repeat must be positive")
            if latency < 0 or cost < 0:
                raise ValueError(f"{csv_path}:{row_number}: latency and cost must not be negative")

            key = (mode, task_id, repeat)
            if key in seen:
                raise ValueError(f"{csv_path}:{row_number}: duplicate mode/task_id/repeat {key}")
            seen.add(key)

            rows.append(
                {
                    "mode": mode,
                    "task_id": task_id,
                    "repeat": repeat,
                    "category": (raw.get("category") or "").strip(),
                    "passed": parse_bool(raw["passed"], csv_path=csv_path, row_number=row_number),
                    "latency": latency,
                    "cost": cost,
                }
            )

    if not rows:
        raise ValueError(f"{csv_path}: no run rows")
    return rows


def percentile(sorted_values: list[float], quantile: float) -> float:
    index = (len(sorted_values) - 1) * quantile
    lower = int(index)
    upper = min(lower + 1, len(sorted_values) - 1)
    fraction = index - lower
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * fraction


def bootstrap_accuracy(
    outcomes: list[bool],
    *,
    draws: int = BOOTSTRAP_DRAWS,
    seed: int = BOOTSTRAP_SEED,
) -> tuple[float, float]:
    if not outcomes:
        raise ValueError("Cannot bootstrap an empty set of outcomes")
    rng = random.Random(seed)
    sample_size = len(outcomes)
    estimates = [
        sum(outcomes[rng.randrange(sample_size)] for _ in range(sample_size)) / sample_size
        for _ in range(draws)
    ]
    estimates.sort()
    return percentile(estimates, 0.025), percentile(estimates, 0.975)


def accuracy(rows: list[dict[str, Any]]) -> float:
    return sum(row["passed"] for row in rows) / len(rows)


def percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def money(value: float) -> str:
    return f"${value:.6f}"


def summarise_mode(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_repeat: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_repeat[row["repeat"]].append(row)
    repeat_accuracies = [accuracy(by_repeat[repeat]) for repeat in sorted(by_repeat)]
    outcomes = [row["passed"] for row in rows]
    return {
        "n": len(rows),
        "passed": sum(outcomes),
        "pooled_accuracy": accuracy(rows),
        "repeat_mean": statistics.mean(repeat_accuracies),
        "repeat_min": min(repeat_accuracies),
        "repeat_max": max(repeat_accuracies),
        "repeat_accuracies": repeat_accuracies,
        "ci": bootstrap_accuracy(outcomes),
        "median_latency": statistics.median(row["latency"] for row in rows),
        "median_cost": statistics.median(row["cost"] for row in rows),
        "total_cost": sum(row["cost"] for row in rows),
    }


def category_rows(rows: list[dict[str, Any]]) -> list[tuple[str, int, int, float]]:
    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["category"]:
            by_category[row["category"]].append(row)
    return [
        (
            category,
            len(category_runs),
            sum(row["passed"] for row in category_runs),
            accuracy(category_runs),
        )
        for category, category_runs in sorted(by_category.items())
    ]


def render_category_table(rows: list[dict[str, Any]]) -> list[str]:
    categories = category_rows(rows)
    if not categories:
        return ["No category field or populated categories were found."]
    lines = [
        "| Category | Runs | Passed | Accuracy |",
        "|---|---:|---:|---:|",
    ]
    lines.extend(
        f"| {category} | {count} | {passed} | {percent(rate)} |"
        for category, count, passed, rate in categories
    )
    return lines


def display_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(ROOT).as_posix()
    except ValueError:
        return f"[external input]/{path.name}"


def render_summary(
    single_rows: list[dict[str, Any]],
    repeated_rows: list[dict[str, Any]],
    *,
    single_path: Path,
    repeated_path: Path,
) -> str:
    single_by_mode: dict[str, list[dict[str, Any]]] = defaultdict(list)
    repeated_by_mode: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in single_rows:
        single_by_mode[row["mode"]].append(row)
    for row in repeated_rows:
        repeated_by_mode[row["mode"]].append(row)
    modes = sorted(set(single_by_mode) | set(repeated_by_mode))

    lines = [
        "# Evaluation results summary",
        "",
        f"Single-run source: `{display_path(single_path)}`.",
        f"Repeated-run source: `{display_path(repeated_path)}`.",
        "",
        "Accuracy is based on the `passed` field in `runs.csv`. Latency is the median total task latency. "
        "API spend is the median and sum of logged per-task `total_cost_usd`; local calls are recorded as "
        "$0 and this is not total economic cost.",
        "",
        "## Accuracy, latency and logged API spend",
        "",
        "| Mode | Single accuracy | Single median latency (s) | Single median spend/task | Single total spend | "
        "Repeated mean accuracy across repeats (min-max) | Repeated pooled accuracy (95% bootstrap CI) | "
        "Repeated median latency (s) | Repeated median spend/task | Repeated total spend |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    for mode in modes:
        single = single_by_mode.get(mode)
        repeated = repeated_by_mode.get(mode)
        if single:
            single_summary = summarise_mode(single)
            single_accuracy = (
                f"{single_summary['passed']}/{single_summary['n']} "
                f"({percent(single_summary['pooled_accuracy'])})"
            )
            single_latency = f"{single_summary['median_latency']:.2f}"
            single_median_cost = money(single_summary["median_cost"])
            single_total_cost = money(single_summary["total_cost"])
        else:
            single_summary = None
            single_accuracy = single_latency = single_median_cost = single_total_cost = "n/a"

        if repeated:
            repeated_summary = summarise_mode(repeated)
            repeat_range = (
                f"{percent(repeated_summary['repeat_min'])}-"
                f"{percent(repeated_summary['repeat_max'])}"
            )
            mean_and_range = f"{percent(repeated_summary['repeat_mean'])} ({repeat_range})"
            ci_low, ci_high = repeated_summary["ci"]
            pooled = (
                f"{repeated_summary['passed']}/{repeated_summary['n']} "
                f"({percent(repeated_summary['pooled_accuracy'])}; "
                f"95% CI {percent(ci_low)}-{percent(ci_high)})"
            )
            repeated_latency = f"{repeated_summary['median_latency']:.2f}"
            repeated_median_cost = money(repeated_summary["median_cost"])
            repeated_total_cost = money(repeated_summary["total_cost"])
        else:
            repeated_summary = None
            mean_and_range = pooled = repeated_latency = repeated_median_cost = repeated_total_cost = "n/a"

        lines.append(
            f"| {mode} | {single_accuracy} | {single_latency} | {single_median_cost} | "
            f"{single_total_cost} | {mean_and_range} | {pooled} | {repeated_latency} | "
            f"{repeated_median_cost} | {repeated_total_cost} |"
        )

    lines.extend(
        [
            "",
            "The repeated mean and min-max are calculated from each repeat's accuracy. The confidence interval "
            f"is a percentile bootstrap over individual run rows ({BOOTSTRAP_DRAWS:,} draws; seed "
            f"{BOOTSTRAP_SEED}). It does not account for pairing or dependence between repeated runs of the "
            "same task.",
            "",
            "## Single-run category accuracy",
            "",
        ]
    )
    for mode in modes:
        mode_rows = single_by_mode.get(mode, [])
        if mode_rows:
            lines.extend([f"### {mode}", "", *render_category_table(mode_rows), ""])

    lines.extend(["## Repeated-run category accuracy", ""])
    for mode in modes:
        mode_rows = repeated_by_mode.get(mode, [])
        if mode_rows:
            lines.extend([f"### {mode}", "", *render_category_table(mode_rows), ""])

    lines.extend(
        [
            "## Interpretation limits",
            "",
            "These are evaluation-log summaries, not evidence that local inference is safer. Logged local "
            "spend excludes hardware and energy costs. Treat the 20-task single run and 60-run repeated set "
            "as preliminary; the bootstrap resamples runs independently and does not provide a paired "
            "task-level analysis.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--single-run-dir", type=Path, default=SINGLE_RUN_DIR)
    parser.add_argument("--repeated-run-dir", type=Path, default=REPEATED_RUN_DIR)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()

    single_path = args.single_run_dir / "runs.csv"
    repeated_path = args.repeated_run_dir / "runs.csv"
    single_rows = read_runs(single_path)
    repeated_rows = read_runs(repeated_path)
    report = render_summary(
        single_rows,
        repeated_rows,
        single_path=single_path,
        repeated_path=repeated_path,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8", newline="\n")
    print(f"Wrote {args.output}")


if __name__ == "__main__":
    main()
