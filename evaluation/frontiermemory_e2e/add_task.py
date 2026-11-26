"""Run Add over one FrontierMemory task's traces, one trace after another, in a fresh schema.

Every trace is fully processed (its Episodes closed and every stage drained) before the
next trace arrives, so later traces are added on top of what earlier ones left behind.
The Space is flushed after the last trace. `add.json` records wall time and model time
per trace and for the flush, and the Add tokens split by stage.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time

from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from evaluation.frontiermemory_topic.budget import budget_scope, build_budgeted_llm
from evaluation.frontiermemory_topic.replay import (
    DOMAIN,
    SPACE,
    ReplayClock,
    build_runtime,
    drain_work,
    flush_space,
    load_embedder,
    open_store,
)


if TYPE_CHECKING:
    from memos.mem_scheduler.schemas.message_schemas import ScheduleMessageItem


PROFILES = [Path.home() / f".{name}.env" for name in ("deepseek", "openai", "claude")]


def add_request(turn: dict[str, Any]) -> SimpleNamespace:
    """One ordinary Add request for one Turn of a trace."""
    return SimpleNamespace(
        user_id=turn["user_id"],
        conversation_id=turn["conversation_id"],
        task_id=turn["turn_id"],
        space_ids=[SPACE],
        domains=[DOMAIN],
        messages=[
            {key: message[key] for key in ("message_id", "role", "content")}
            for message in turn["messages"]
        ],
    )


def model_seconds(ledger_path: Path, since: str | None = None) -> float:
    """Sum of reserve→settle intervals of the ledger's model calls, optionally after a time."""
    starts: dict[str, datetime] = {}
    total = 0.0
    for line in ledger_path.read_text().splitlines():
        event = json.loads(line)
        at = datetime.fromisoformat(event["at"])
        if event["event"] == "reserve" and (since is None or event["at"] >= since):
            starts[event["id"]] = at
        elif event["event"] == "settle" and event["id"] in starts:
            total += (at - starts.pop(event["id"])).total_seconds()
    return round(total, 3)


def usage_delta(after: dict[str, Any], before: dict[str, Any] | None) -> dict[str, Any]:
    keys = ("requests", "input_tokens", "cached_input_tokens", "output_tokens", "estimated_usd")
    return {
        key: round(after[key] - (before[key] if before else 0), 6)
        if isinstance(after[key], float)
        else after[key] - (before[key] if before else 0)
        for key in keys
    }


def pick_llm(profiles: list[Path], ledger: Path, cap_usd: float) -> tuple[Any, Path]:
    """The first profile whose model answers a probe; fall back in order, never stop early."""
    errors = []
    for profile in profiles:
        if not profile.exists():
            continue
        try:
            llm = build_budgeted_llm(profile, ledger, cap_usd=cap_usd)
            with budget_scope("probe"):
                llm.generate([{"role": "user", "content": "Reply only OK."}], max_tokens=16)
            return llm, profile
        except Exception as exc:
            errors.append(f"{profile.name}: {type(exc).__name__}")
            if ledger.exists():  # a fatal probe stops its ledger; keep it apart from the next
                ledger.rename(ledger.with_name(f"probe-failed-{profile.stem.lstrip('.')}.jsonl"))
    raise RuntimeError(f"No model profile answered: {errors}")


def run_add(
    manifest: dict[str, Any],
    *,
    dsn: str,
    redis_url: str,
    embedding_path: Path,
    ledger_path: Path,
    profiles: list[Path],
    cap_usd: float,
) -> dict[str, Any]:
    from redis import Redis

    started = time.monotonic()
    embed = load_embedder(embedding_path)
    redis = Redis.from_url(redis_url)
    redis.ping()
    schema = f"frontier_e2e_{uuid4().hex[:12]}"
    store = open_store(dsn, schema)
    llm, profile = pick_llm(profiles, ledger_path, cap_usd)
    ledger = llm.ledger
    logging.getLogger("memos.llms.openai").setLevel(logging.CRITICAL)
    clock = ReplayClock(datetime.now(timezone.utc))
    queue: deque[ScheduleMessageItem] = deque()
    runtime = build_runtime(store, llm, redis, queue, clock, embed)
    setup_seconds = round(time.monotonic() - started, 3)
    traces = []
    try:
        before = ledger.summary()
        for trace in manifest["traces"]:
            turns = [turn for turn in manifest["turns"] if turn["trace"] == trace["trace"]]
            mark = datetime.now(timezone.utc).isoformat()
            began = time.monotonic()
            for turn in turns:
                response = runtime.accept(add_request(turn))
                if not response["success"] or response["_duplicate"]:
                    raise RuntimeError(f"Add did not accept {turn['turn_id']} as a new request")
                clock.advance(1)
            clock.advance(runtime.acceptance.settings.idle_seconds + 1)
            while runtime.acceptance.close_due(limit=1):
                drain_work(runtime, queue, clock, ledger)
            after = ledger.summary()
            traces.append(
                {
                    "trace": trace["trace"],
                    "turns": len(turns),
                    "wall_seconds": round(time.monotonic() - began, 3),
                    "model_seconds": model_seconds(ledger_path, mark),
                    "usage": usage_delta(after, before),
                }
            )
            before = after
            print(f"trace {trace['trace']} added in {traces[-1]['wall_seconds']}s", flush=True)
        mark = datetime.now(timezone.utc).isoformat()
        began = time.monotonic()
        flushes = flush_space(runtime, queue, clock, ledger)
        after = ledger.summary()
        flush = {
            "wall_seconds": round(time.monotonic() - began, 3),
            "model_seconds": model_seconds(ledger_path, mark),
            "usage": usage_delta(after, before),
            "formation": flushes[-1]["formation"],
        }
        topics = store.read_topics(SPACE)
        summary = ledger.summary()
        return {
            "task": manifest["task"],
            "schema": schema,
            "profile": profile.name,
            "model": llm.config.model_name_or_path,
            "setup_seconds": setup_seconds,
            "traces": traces,
            "flush": flush,
            "add_wall_seconds": round(
                sum(t["wall_seconds"] for t in traces) + flush["wall_seconds"], 3
            ),
            "add_model_seconds": model_seconds(ledger_path),
            "usage": {key: summary[key] for key in usage_delta(summary, None)},
            "usage_by_stage": summary["by_scope"],
            "topics": [
                {
                    "topic_id": topic["id"],
                    "name": topic["topic_name"],
                    "entries": {
                        field: len(topic.get(field) or [])
                        for field in ("decisions", "experiences", "timeline")
                    },
                }
                for topic in topics
            ],
        }
    finally:
        store.close()
        redis.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="Directory for add.json + ledger")
    parser.add_argument("--embedding-path", type=Path, required=True)
    parser.add_argument("--budget-usd", type=float, default=10.0)
    parser.add_argument("--profile", type=Path, action="append", help="Profiles in fallback order")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if (args.out / "add.json").exists():
        parser.error("add.json already exists")
    result = run_add(
        json.loads(args.manifest.read_text()),
        dsn=os.environ["FRONTIER_PG_DSN"],
        redis_url=os.environ["FRONTIER_REDIS_URL"],
        embedding_path=args.embedding_path,
        ledger_path=args.out / "ledger.jsonl",
        profiles=args.profile or PROFILES,
        cap_usd=args.budget_usd,
    )
    (args.out / "add.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(f"done: {result['add_wall_seconds']}s, {len(result['topics'])} Topics", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
