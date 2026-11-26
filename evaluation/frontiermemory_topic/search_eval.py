"""Search Recall@k: does a new query about a known work recall a Topic holding that work?

For each flushed replay, the gold Topics of a work are every Topic that at least one of
the work's Turns ended up in (`flushed.json`). Each frozen query is searched through the
product read path (the same `ProjectMemoryService.search_result` the end-to-end eval
uses) against that replay's schema. A query is a hit at k when any gold Topic is in the
top k; queries whose work has no Topic count as misses and are also reported apart.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time

from collections import defaultdict
from pathlib import Path
from typing import Any


KS = (1, 3, 10)


def gold_topics(flushed: dict[str, Any], manifest: dict[str, Any]) -> dict[str, set[str]]:
    work_of = {turn["turn_id"]: turn["gold_work"] for turn in manifest["turns"]}
    gold: dict[str, set[str]] = defaultdict(set)
    for turn in flushed["turns"]:
        gold[work_of[turn["turn_id"]]].update(turn["topic_ids"])
    return gold


def score(ranked: list[list[str]], gold: list[set[str]]) -> dict[str, Any]:
    """Recall@k and MRR over queries, given each query's ranked Topic IDs and gold set."""
    hits = dict.fromkeys(KS, 0)
    reciprocal = []
    for ids, targets in zip(ranked, gold, strict=True):
        rank = next((i for i, topic in enumerate(ids, 1) if topic in targets), None)
        reciprocal.append(1 / rank if rank else 0.0)
        for k in KS:
            hits[k] += bool(rank and rank <= k)
    n = len(ranked)
    return {
        "queries": n,
        **{f"recall@{k}": round(hits[k] / n, 4) if n else None for k in KS},
        "mrr": round(statistics.fmean(reciprocal), 4) if n else None,
    }


def random_recall(topic_count: int, gold_sizes: list[int]) -> dict[str, float]:
    """Expected Recall@k of a uniformly random ranking, as a floor for the real one."""
    from math import comb

    return {
        f"recall@{k}": round(
            statistics.fmean(
                1 - comb(topic_count - g, k) / comb(topic_count, k) if g else 0.0
                for g in gold_sizes
            ),
            4,
        )
        for k in KS
    }


def evaluate_run(
    run: Path, manifest: dict[str, Any], queries: list[dict[str, Any]], dsn: str, embed: Any
) -> dict[str, Any]:
    from evaluation.frontiermemory_e2e.memory import search_topics
    from memos.project_memory.add_store import PostgresAddStore

    schema = json.loads((run / "replay.json").read_text())["schema"]
    flushed = json.loads((run / "flushed.json").read_text())
    gold = gold_topics(flushed, manifest)
    store = PostgresAddStore(
        {
            "dsn": dsn,
            "schema_name": schema,
            "embedding_dimension": 384,
            "text_search_parser": "simple",
        }
    )
    rows = []
    try:
        for query in queries:
            began = time.monotonic()
            topics = search_topics(store, embed, query["query"], limit=max(KS))
            rows.append(
                {
                    **query,
                    "ranked": [topic["id"] for topic in topics],
                    "gold": sorted(gold.get(query["gold_work"], set())),
                    "seconds": round(time.monotonic() - began, 4),
                }
            )
    finally:
        store.close()
    assigned = [row for row in rows if row["gold"]]
    return {
        "run": run.name,
        "schema": schema,
        "all": score([r["ranked"] for r in rows], [set(r["gold"]) for r in rows]),
        "assigned_only": score([r["ranked"] for r in assigned], [set(r["gold"]) for r in assigned]),
        "unassigned_queries": len(rows) - len(assigned),
        "topics": len(flushed["topics"]),
        "random": random_recall(len(flushed["topics"]), [len(r["gold"]) for r in rows]),
        "mean_seconds": round(statistics.fmean(r["seconds"] for r in rows), 4),
        "rows": rows,
    }


def markdown(results: list[dict[str, Any]]) -> str:
    lines = [
        "| run | queries | Recall@1 | Recall@3 | Recall@10 | MRR | queries without gold Topic "
        "| Recall@1/3/10 on assigned works | Topics | random Recall@1/3/10 | search ms |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for item in results:
        a, b = item["all"], item["assigned_only"]
        lines.append(
            f"| {item['run']} | {a['queries']} | {a['recall@1'] * 100:.1f} | {a['recall@3'] * 100:.1f} "
            f"| {a['recall@10'] * 100:.1f} | {a['mrr']:.3f} | {item['unassigned_queries']} "
            f"| {b['recall@1'] * 100:.1f} / {b['recall@3'] * 100:.1f} / {b['recall@10'] * 100:.1f} "
            f"| {item['topics']} | {' / '.join(f'{v * 100:.1f}' for v in item['random'].values())} "
            f"| {item['mean_seconds'] * 1000:.0f} |"
        )
    if len(results) > 1:
        mean = {
            key: statistics.fmean(item["all"][key] for item in results)
            for key in ("recall@1", "recall@3", "recall@10", "mrr")
        }
        lines.append(
            f"| mean | | {mean['recall@1'] * 100:.1f} | {mean['recall@3'] * 100:.1f} "
            f"| {mean['recall@10'] * 100:.1f} | {mean['mrr']:.3f} | | | | | |"
        )
    return "\n".join(lines) + "\n"


def main() -> None:
    from evaluation.frontiermemory_topic.replay import load_embedder

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--queries", type=Path, required=True)
    parser.add_argument("--embedding-path", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--markdown", type=Path, required=True)
    parser.add_argument("runs", nargs="+", type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text())
    frozen = json.loads(args.queries.read_text())
    embed = load_embedder(args.embedding_path)
    results = [
        evaluate_run(run, manifest, frozen["queries"], os.environ["FRONTIER_PG_DSN"], embed)
        for run in args.runs
    ]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(
            {"query_models": frozen["models"], "results": results}, ensure_ascii=False, indent=2
        )
        + "\n"
    )
    args.markdown.write_text(markdown(results))
    print(args.markdown.read_text())


if __name__ == "__main__":
    main()
