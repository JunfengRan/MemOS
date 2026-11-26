"""Freeze each FrontierMemory target task's linked source traces as ordered Add Turns.

A task page links the earlier trajectories that hold the knowledge the task needs. Each
trace becomes one conversation of the task's single user: its user and assistant text in
native order (tool steps dropped, as in the Topic replay), followed by one feedback Turn
with the trace's verifier outcome, which the FrontierMemory corpus also ends every
trajectory with.
"""

from __future__ import annotations

import argparse
import json
import re

from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any

from evaluation.frontiermemory_topic.dataset import fetch_trace, parse_trace


if TYPE_CHECKING:
    from collections.abc import Mapping


SITE = "https://frontiermemory.com"
GRADER_CHARS = 3000
_TRACE_HREF = re.compile(r'href="(/traces/[^"#?]+/)"')


def trace_urls(task_html: bytes) -> list[str]:
    """The task page's trace links, deduplicated, in page order."""
    hrefs = _TRACE_HREF.findall(task_html.decode("utf-8"))
    return [SITE + href for href in dict.fromkeys(hrefs)]


def page_name(url: str) -> str:
    """Local cache file name of a trace page: `<task>__<trace>.html`."""
    path = url.removeprefix(SITE + "/traces/").strip("/")
    return path.replace("/", "__") + ".html"


def trace_outcome(html: bytes) -> dict[str, Any]:
    """The trace's pass/fail badge, its title and the tail of its verifier output."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html.decode("utf-8"), "html.parser")
    badge = soup.select_one(".trace-outcome")
    grader = soup.select_one("#panel-grader")
    title = soup.select_one(".trace-header h1") or soup.select_one(".trace-header")
    outcome = badge.get_text(strip=True).lower() if badge else None
    return {
        "outcome": outcome if outcome in {"pass", "fail"} else None,
        "title": title.get_text(" ", strip=True)[:200] if title else "",
        "grader": grader.get_text("\n", strip=True)[-GRADER_CHARS:] if grader else "",
    }


def feedback_text(outcome: dict[str, Any]) -> str | None:
    """The closing user feedback that reports a trace's verifier result."""
    if outcome["outcome"] is None:
        return None
    text = f"# Verifier result\n\nOutcome: {outcome['outcome'].upper()}"
    if outcome["grader"]:
        text += f"\n\nVerifier output (tail):\n{outcome['grader']}"
    return text


def build_task_manifest(task: str, task_html: bytes, pages: Mapping[str, bytes]) -> dict:
    """Turns of every linked trace, trace by trace, each trace its own conversation."""
    urls = trace_urls(task_html)
    if not urls:
        raise ValueError(f"{task} links no source traces")
    turns: list[dict[str, Any]] = []
    traces = []
    for index, url in enumerate(urls, 1):
        html = pages[url]
        prefix = f"{task}-t{index:02}"
        outcome = trace_outcome(html)
        conversation = []
        for group in parse_trace(html).values():
            conversation.append(
                [
                    {
                        "role": message.role,
                        "content": message.content,
                        "message_id": f"{prefix}-m{message.ordinal:03}",
                    }
                    for message in group
                ]
            )
        if (text := feedback_text(outcome)) is not None:
            conversation.append(
                [{"role": "user", "content": text, "message_id": f"{prefix}-verifier"}]
            )
        for messages in conversation:
            turns.append(
                {
                    "turn_id": messages[0]["message_id"],
                    "conversation_id": f"{task}-trace-{index:02}",
                    "user_id": f"{task}-user",
                    "trace": index,
                    "trace_url": url,
                    "messages": messages,
                }
            )
        traces.append(
            {
                "trace": index,
                "url": url,
                "outcome": outcome["outcome"],
                "title": outcome["title"],
                "turns": len(conversation),
                "page_sha256": sha256(html).hexdigest(),
            }
        )
    return {"task": task, "task_page": f"{SITE}/tasks/{task}/", "traces": traces, "turns": turns}


def load_pages(pages_dir: Path, task: str) -> tuple[bytes, dict[str, bytes]]:
    """Read the task page and its trace pages from the cache, downloading missing ones."""
    pages_dir.mkdir(parents=True, exist_ok=True)

    def cached(name: str, url: str) -> bytes:
        path = pages_dir / name
        if not path.exists():
            path.write_bytes(fetch_trace(url))
        return path.read_bytes()

    task_html = cached(f"task__{task}.html", f"{SITE}/tasks/{task}/")
    return task_html, {url: cached(page_name(url), url) for url in trace_urls(task_html)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=Path, required=True, help="Page cache directory")
    parser.add_argument("--out", type=Path, required=True, help="Manifest directory")
    parser.add_argument("tasks", nargs="+")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for task in args.tasks:
        manifest = build_task_manifest(task, *load_pages(args.pages, task))
        path = args.out / f"{task}.json"
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        print(f"{task}: {len(manifest['traces'])} traces, {len(manifest['turns'])} Turns")


if __name__ == "__main__":
    main()
