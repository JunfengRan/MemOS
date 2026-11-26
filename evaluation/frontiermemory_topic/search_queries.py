"""Write new follow-up queries per gold work with a small model, for the Search Recall eval.

For every gold work of the manifest, the model reads that work's Turns (user requests and
truncated assistant replies, never the gold labels) and writes two new requests a
teammate might send later about the same work. The queries are frozen to JSON and shared
by every replay that is searched.
"""

from __future__ import annotations

import argparse
import json
import re

from collections import defaultdict
from pathlib import Path
from typing import Any

from dotenv import dotenv_values


PROFILES = [Path.home() / f".{name}.env" for name in ("claude", "openai", "deepseek")]
QUERIES_PER_WORK = 2
MESSAGE_CHARS = 1200
WORK_CHARS = 9000
PROMPT = """Below are excerpts from a software or business conversation between a team member \
and an AI agent about one piece of work.

Write {n} NEW follow-up requests that a teammate might send to an agent later, in a new \
conversation, to continue, revise or ask about this same piece of work. Rules:
- Each request is 1-3 sentences, in English, written as the teammate would type it.
- Name the work concretely enough that someone with the project history would know which \
work is meant (project, feature, API or document), but do not copy any sentence from the \
excerpts and do not quote message IDs.
- Make the {n} requests different from each other (for example one asks for a change, one \
asks about a decision or status).

Reply with JSON only: {{"queries": ["...", "..."]}}

Excerpts:
{excerpts}"""


def work_excerpts(turns: list[dict[str, Any]]) -> str:
    parts = []
    for turn in turns:
        for message in turn["messages"]:
            text = message["content"].strip()[:MESSAGE_CHARS]
            parts.append(f"[{message['role']}] {text}")
    return "\n\n".join(parts)[:WORK_CHARS]


def parse_queries(text: str) -> list[str]:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("No JSON object in the reply")
    queries = [q.strip() for q in json.loads(match.group(0))["queries"] if q.strip()]
    if len(queries) < QUERIES_PER_WORK:
        raise ValueError("Too few queries")
    return queries[:QUERIES_PER_WORK]


class Writer:
    """Chat completions on the first profile that answers, in fallback order."""

    def __init__(self, profiles: list[Path]) -> None:
        import openai

        self.clients = []
        for path in profiles:
            if path.exists():
                profile = dotenv_values(path, interpolate=False)
                client = openai.OpenAI(
                    api_key=profile["OPENAI_API_KEY"], base_url=profile["OPENAI_API_BASE"]
                )
                self.clients.append((path.name, profile["MODEL"], client))

    def __call__(self, prompt: str) -> tuple[str, str]:
        errors = []
        for name, model, client in self.clients:
            for _ in range(2):
                try:
                    reply = client.chat.completions.create(
                        model=model,
                        messages=[{"role": "user", "content": prompt}],
                        max_completion_tokens=2000,
                    )
                    return reply.choices[0].message.content or "", model
                except Exception as exc:
                    errors.append(f"{name}: {type(exc).__name__}")
        raise RuntimeError(f"No profile answered: {errors}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("--out already exists")
    manifest = json.loads(args.manifest.read_text())
    by_work: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for turn in manifest["turns"]:
        by_work[turn["gold_work"]].append(turn)
    writer = Writer(PROFILES)
    queries = []
    models = set()
    for work, turns in sorted(by_work.items()):
        prompt = PROMPT.format(n=QUERIES_PER_WORK, excerpts=work_excerpts(turns))
        for attempt in range(3):
            text, model = writer(prompt)
            try:
                written = parse_queries(text)
                break
            except (ValueError, KeyError, json.JSONDecodeError):
                if attempt == 2:
                    raise
        models.add(model)
        for index, query in enumerate(written, 1):
            queries.append({"query_id": f"{work}-q{index}", "gold_work": work, "query": query})
        print(f"{work}: {written}", flush=True)
    args.out.write_text(
        json.dumps(
            {"manifest": args.manifest.name, "models": sorted(models), "queries": queries},
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
