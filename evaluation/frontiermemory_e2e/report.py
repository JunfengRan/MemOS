"""Aggregate the end-to-end runs into the comparison table: pass rate, time and tokens.

Definitions (per trial, then averaged over tasks and repeats):

- pass: the verifier's strict reward is 1. A trial that never produced a verifier result
  even after its one retry counts as a failure and is listed.
- answer time: agent execution time; with memory it also includes the Search call.
  Environment start-up and verification are reported apart, not in answer time.
- Add time: the asynchronous Add of the task's traces (wall time, and the part spent
  waiting on the model), one per (repeat, task).
- tokens: Add tokens from the Add ledger; answer tokens from the task agent. Dollars
  use the same uncached peak prices for both (input $0.30/M, output $1.20/M).
"""

from __future__ import annotations

import argparse
import json
import statistics

from pathlib import Path
from typing import Any


INPUT_USD = 0.30 / 1e6
OUTPUT_USD = 1.20 / 1e6
CONDITIONS = ("nomem", "mem")
LABELS = {"nomem": "No memory", "mem": "MemOS project memory"}


def _mean(values: list[float]) -> float | None:
    values = [v for v in values if v is not None]
    return round(statistics.fmean(values), 6) if values else None


def _sd(values: list[float]) -> float | None:
    values = [v for v in values if v is not None]
    return round(statistics.stdev(values), 3) if len(values) > 1 else None


def _usd(input_tokens: int | None, output_tokens: int | None) -> float | None:
    if input_tokens is None or output_tokens is None:
        return None
    return round(input_tokens * INPUT_USD + output_tokens * OUTPUT_USD, 6)


def load_runs(results: Path) -> list[dict[str, Any]]:
    """One row per (repeat, task, condition) with Add and Search attached to `mem` rows."""
    rows = []
    for folder in sorted(results.glob("runs/r*/*")):
        repeat = int(folder.parent.name[1:])
        add = folder / "add" / "add.json"
        add = json.loads(add.read_text()) if add.exists() else None
        search = folder / "search.json"
        search = json.loads(search.read_text()) if search.exists() else None
        for condition in CONDITIONS:
            path = folder / f"{condition}.json"
            if not path.exists():
                continue
            trial = json.loads(path.read_text())
            answer = trial.get("agent_seconds")
            if condition == "mem" and answer is not None and search:
                answer = round(answer + search["search_seconds"], 3)
            rows.append(
                {
                    "repeat": repeat,
                    "task": folder.name,
                    "condition": condition,
                    "passed": trial.get("reward") == 1,
                    "partial": (trial.get("verifier") or {}).get("partial"),
                    "functional": (trial.get("verifier") or {}).get("functional"),
                    "preference": (trial.get("verifier") or {}).get("preference"),
                    "reward": trial.get("reward"),
                    "error": trial.get("exception") if trial.get("reward") is None else None,
                    "attempts": trial.get("attempts", 1),
                    "model": trial.get("model"),
                    "answer_seconds": answer,
                    "agent_seconds": trial.get("agent_seconds"),
                    "search_seconds": search["search_seconds"]
                    if condition == "mem" and search
                    else None,
                    "environment_seconds": trial.get("environment_seconds"),
                    "verifier_seconds": trial.get("verifier_seconds"),
                    "answer_input_tokens": trial.get("input_tokens"),
                    "answer_cached_tokens": trial.get("cached_input_tokens"),
                    "answer_output_tokens": trial.get("output_tokens"),
                    "answer_usd": _usd(trial.get("input_tokens"), trial.get("output_tokens")),
                    "memory_chars": search["memory_chars"]
                    if condition == "mem" and search
                    else None,
                    "recalled_topics": len(search["topic_ids"])
                    if condition == "mem" and search
                    else None,
                    "add_model": add["model"] if condition == "mem" and add else None,
                    "add_wall_seconds": add["add_wall_seconds"]
                    if condition == "mem" and add
                    else None,
                    "add_model_seconds": add["add_model_seconds"]
                    if condition == "mem" and add
                    else None,
                    "add_input_tokens": add["usage"]["input_tokens"]
                    if condition == "mem" and add
                    else None,
                    "add_cached_tokens": add["usage"]["cached_input_tokens"]
                    if condition == "mem" and add
                    else None,
                    "add_output_tokens": add["usage"]["output_tokens"]
                    if condition == "mem" and add
                    else None,
                    "add_usd": _usd(add["usage"]["input_tokens"], add["usage"]["output_tokens"])
                    if condition == "mem" and add
                    else None,
                    "add_topics": len(add["topics"]) if condition == "mem" and add else None,
                }
            )
    return rows


NUMERIC = (
    "partial",
    "functional",
    "preference",
    "answer_seconds",
    "agent_seconds",
    "search_seconds",
    "environment_seconds",
    "verifier_seconds",
    "answer_input_tokens",
    "answer_cached_tokens",
    "answer_output_tokens",
    "answer_usd",
    "memory_chars",
    "recalled_topics",
    "add_wall_seconds",
    "add_model_seconds",
    "add_input_tokens",
    "add_cached_tokens",
    "add_output_tokens",
    "add_usd",
    "add_topics",
)


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"conditions": {}, "tasks": {}}
    repeats = sorted({row["repeat"] for row in rows})
    tasks = sorted({row["task"] for row in rows})
    for condition in CONDITIONS:
        mine = [row for row in rows if row["condition"] == condition]
        if not mine:
            continue
        per_repeat = [
            statistics.fmean([row["passed"] for row in mine if row["repeat"] == repeat])
            for repeat in repeats
            if any(row["repeat"] == repeat for row in mine)
        ]
        out["conditions"][condition] = {
            "trials": len(mine),
            "passes": sum(row["passed"] for row in mine),
            "pass_rate": round(statistics.fmean(row["passed"] for row in mine), 4),
            "pass_rate_by_repeat": [round(v, 4) for v in per_repeat],
            "pass_rate_sd": _sd(per_repeat),
            "errors": [
                {key: row[key] for key in ("repeat", "task", "error")}
                for row in mine
                if row["error"]
            ],
            "models": sorted({row["model"] for row in mine if row["model"]}),
            **{f"mean_{key}": _mean([row[key] for row in mine]) for key in NUMERIC},
        }
    for task in tasks:
        out["tasks"][task] = {
            condition: {
                "passes": sum(
                    row["passed"]
                    for row in rows
                    if row["task"] == task and row["condition"] == condition
                ),
                "trials": sum(
                    1 for row in rows if row["task"] == task and row["condition"] == condition
                ),
                **{
                    f"mean_{key}": _mean(
                        [
                            row[key]
                            for row in rows
                            if row["task"] == task and row["condition"] == condition
                        ]
                    )
                    for key in NUMERIC
                },
            }
            for condition in CONDITIONS
        }
    out["repeats"] = repeats
    return out


def _fmt(value: Any, digits: int = 0, scale: float = 1.0) -> str:
    if value is None:
        return "—"
    return f"{value / scale:,.{digits}f}"


def markdown(summary: dict[str, Any]) -> str:
    conditions = summary["conditions"]
    lines = [
        "| Condition | Pass rate (mean ± SD over repeats) | Passes | Verifier partial score "
        "| Answer time per trial (s) "
        "| Answer tokens in / cached / out (k) | Answer $ per trial | Add time per task (s, wall / model) "
        "| Add tokens in / cached / out (k) | Add $ per task |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for condition, item in conditions.items():
        sd = item["pass_rate_sd"]
        lines.append(
            f"| {LABELS[condition]} | {item['pass_rate'] * 100:.1f}%"
            f"{f' ± {sd * 100:.1f}' if sd is not None else ''} "
            f"({' / '.join(f'{v * 100:.0f}' for v in item['pass_rate_by_repeat'])}) "
            f"| {item['passes']}/{item['trials']} "
            f"| {_fmt(item['mean_partial'], 3)} "
            f"| {_fmt(item['mean_answer_seconds'])} "
            f"| {_fmt(item['mean_answer_input_tokens'], 0, 1e3)} / "
            f"{_fmt(item['mean_answer_cached_tokens'], 0, 1e3)} / "
            f"{_fmt(item['mean_answer_output_tokens'], 1, 1e3)} "
            f"| {_fmt(item['mean_answer_usd'], 3)} "
            f"| {_fmt(item['mean_add_wall_seconds'])} / {_fmt(item['mean_add_model_seconds'])} "
            f"| {_fmt(item['mean_add_input_tokens'], 0, 1e3)} / "
            f"{_fmt(item['mean_add_cached_tokens'], 0, 1e3)} / "
            f"{_fmt(item['mean_add_output_tokens'], 1, 1e3)} "
            f"| {_fmt(item['mean_add_usd'], 3)} |"
        )
    lines += [
        "",
        "| Task | Passes (no mem / mem) | Partial (no mem → mem) | Functional (no mem → mem) "
        "| Preference (no mem → mem) | Answer s (no mem → mem) "
        "| Answer tokens in k (no mem → mem) | Add s (wall) | Add tokens in k | Topics | Memory chars |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for task, item in summary["tasks"].items():
        no, me = item["nomem"], item["mem"]
        lines.append(
            f"| {task} | {no['passes']}/{no['trials']} / {me['passes']}/{me['trials']} "
            f"| {_fmt(no['mean_partial'], 2)} → {_fmt(me['mean_partial'], 2)} "
            f"| {_fmt(no['mean_functional'], 2)} → {_fmt(me['mean_functional'], 2)} "
            f"| {_fmt(no['mean_preference'], 2)} → {_fmt(me['mean_preference'], 2)} "
            f"| {_fmt(no['mean_answer_seconds'])} → {_fmt(me['mean_answer_seconds'])} "
            f"| {_fmt(no['mean_answer_input_tokens'], 0, 1e3)} → {_fmt(me['mean_answer_input_tokens'], 0, 1e3)} "
            f"| {_fmt(me['mean_add_wall_seconds'])} | {_fmt(me['mean_add_input_tokens'], 0, 1e3)} "
            f"| {_fmt(me['mean_add_topics'], 1)} | {_fmt(me['mean_memory_chars'])} |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="summary.json path")
    parser.add_argument("--markdown", type=Path, required=True)
    args = parser.parse_args()
    rows = load_runs(args.results)
    summary = aggregate(rows) | {"rows": rows}
    args.out.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n")
    args.markdown.write_text(markdown(summary))
    print(args.markdown.read_text())


if __name__ == "__main__":
    main()
