"""Search one task's project memory with its instruction and render the hits as MEMORY.md.

The search goes through the product read path: `ProjectMemoryService.search_result` over
the relational view of the Add tables, topic format, the same way the plugin's
search/memory call does. The rendered file is what the task agent sees.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from evaluation.frontiermemory_topic.replay import SPACE, load_embedder


TOP_K = 5
HEADER = (
    "# Project memory\n\n"
    "Retrieved from this team's project memory (MemOS) for the request below. It was "
    "learned from earlier work by the same team on related tasks: decisions they agreed "
    "on, experiences from past attempts and verifier results, and progress notes. Use what "
    "applies; the request itself takes precedence when they disagree.\n"
)


def search_topics(store: Any, embed: Any, query: str, limit: int = TOP_K) -> list[dict[str, Any]]:
    """`topic_detail_list` of the product search for one query in the replay Space."""
    from memos.project_memory.add_view import RelationalProjectView
    from memos.project_memory.judge import ModelHub
    from memos.project_memory.service import ProjectMemoryService

    service = ProjectMemoryService(RelationalProjectView(store, embedder=embed), ModelHub())
    request = SimpleNamespace(
        query=query,
        space_ids=[SPACE],
        memory_limit_number=limit,
        model_fields_set={"memory_limit_number"},
        project_result_format="topic",
        project_item_types=None,
        conversation_id=None,
        session_id=None,
        domains=None,
    )
    return service.search_result(request)["topic_detail_list"]


def render_memory(topics: list[dict[str, Any]]) -> str:
    """Markdown for the task agent: one section per recalled Topic, entries by kind."""
    parts = [HEADER]
    if not topics:
        parts.append("\nNo stored memory matched this request.\n")
    for topic in topics:
        parts.append(f"\n## {topic['topic_name']}\n")
        if topic.get("topic_summary"):
            parts.append(f"\n{topic['topic_summary']}\n")
        if topic.get("topic_description"):
            parts.append(f"\n{topic['topic_description']}\n")
        decisions = []
        for item in topic.get("decisions") or []:
            line = f"- {item['content']}"
            for conflict in item.get("conflicts") or []:
                line += f"\n  - Open disagreement: {conflict['content']}"
            for old in item.get("history") or []:
                line += f"\n  - Earlier (superseded): {old['content']}"
            decisions.append(line)
        sections = [
            ("Decisions", decisions),
            ("Experiences", [f"- {item['content']}" for item in topic.get("experiences") or []]),
            (
                "Progress",
                [
                    f"- {item['time'][:10] + ': ' if item.get('time') else ''}{item['content']}"
                    for item in topic.get("timeline") or []
                ],
            ),
        ]
        for title, lines in sections:
            if lines:
                parts.append(f"\n### {title}\n\n" + "\n".join(lines) + "\n")
    return "".join(parts)


def export_memory(
    dsn: str, schema: str, embed: Any, query: str, limit: int = TOP_K
) -> tuple[str, dict[str, Any]]:
    """Search an Add schema and return MEMORY.md plus what the search returned and cost."""
    from memos.project_memory.add_store import PostgresAddStore

    store = PostgresAddStore(
        {
            "dsn": dsn,
            "schema_name": schema,
            "embedding_dimension": 384,
            "text_search_parser": "simple",
        }
    )
    try:
        began = time.monotonic()
        topics = search_topics(store, embed, query, limit)
        seconds = round(time.monotonic() - began, 3)
    finally:
        store.close()
    text = render_memory(topics)
    return text, {
        "search_seconds": seconds,
        "topic_ids": [topic["id"] for topic in topics],
        "relativity": [topic.get("relativity") for topic in topics],
        "entries": sum(
            len(topic.get(field) or [])
            for topic in topics
            for field in ("decisions", "experiences", "timeline")
        ),
        "memory_chars": len(text),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--add", type=Path, required=True, help="add.json of the task's Add")
    parser.add_argument("--instruction", type=Path, required=True)
    parser.add_argument("--embedding-path", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="Directory for MEMORY.md")
    parser.add_argument("--limit", type=int, default=TOP_K)
    args = parser.parse_args()
    began = time.monotonic()
    embed = load_embedder(args.embedding_path)
    load_seconds = round(time.monotonic() - began, 3)
    schema = json.loads(args.add.read_text())["schema"]
    text, info = export_memory(
        os.environ["FRONTIER_PG_DSN"], schema, embed, args.instruction.read_text(), args.limit
    )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "MEMORY.md").write_text(text)
    info |= {"schema": schema, "embedder_load_seconds": load_seconds}
    (args.out.parent / "search.json").write_text(json.dumps(info, indent=2) + "\n")
    print(json.dumps(info), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
