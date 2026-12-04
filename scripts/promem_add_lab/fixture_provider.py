"""Network-only synthetic provider for the Add lab."""

import base64
import hashlib
import json
import os
import time

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


EMBEDDING_DIMENSION = 1024
MODEL_OUTAGE = "ADD_LAB_MODEL_UNAVAILABLE"
EMBED_OUTAGE = "ADD_LAB_EMBED_UNAVAILABLE"
SLOW_MODEL = "ADD_LAB_REVIEW_SLOW_MODEL"
REVIEW_DELIVERABLE = "ReviewLedger export"
REVIEW_UNMATCHED = "reviewunmatchedneedle"
REVIEW_BAD_QUOTE = "reviewbadquoteneedle"


def embeddings(body: dict) -> dict:
    inputs = body["input"]
    if isinstance(inputs, str):
        inputs = [inputs]
    rows = []
    for index, value in enumerate(inputs):
        digest = hashlib.shake_128(json.dumps(value, ensure_ascii=False).encode())
        vector = [(byte - 127.5) / 127.5 for byte in digest.digest(EMBEDDING_DIMENSION)]
        rows.append({"object": "embedding", "index": index, "embedding": vector})
    return {"object": "list", "data": rows, "model": body.get("model", "lab-embed")}


def embedding_response(body: dict) -> tuple[HTTPStatus, dict]:
    if EMBED_OUTAGE in json.dumps(body.get("input", [])):
        return HTTPStatus.SERVICE_UNAVAILABLE, {
            "error": {
                "message": "Lab requested an embedding outage",
                "type": "fixture_unavailable",
            },
        }
    return HTTPStatus.OK, embeddings(body)


def review_output(messages: list[dict]) -> dict | None:
    """Script only explicit synthetic conversations, matching dynamic IDs from model inputs."""
    system = next((m["content"] for m in messages if m.get("role") == "system"), "")
    user = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
    if not isinstance(system, str) or not isinstance(user, str):
        return None
    if not any(
        marker in user for marker in (REVIEW_DELIVERABLE, REVIEW_UNMATCHED, REVIEW_BAD_QUOTE)
    ):
        return None
    try:
        inputs = json.loads(user)
    except json.JSONDecodeError:
        return None
    if not isinstance(inputs, dict):
        return None
    if "drafts" in system and isinstance(inputs.get("episode"), list):
        drafts = []
        for row in inputs["episode"]:
            content = row.get("content", "")
            if not any(
                marker in content
                for marker in (REVIEW_DELIVERABLE, REVIEW_UNMATCHED, REVIEW_BAD_QUOTE)
            ):
                continue
            kind, origin = (
                ("decision", "member") if row.get("role") == "user" else ("timeline", "delegated")
            )
            drafts.append(
                {
                    "kind": kind,
                    "origin": origin,
                    "message_id": row.get("id", row.get("message_id")),
                    "content": content,
                    "quote": "different unsubmitted evidence"
                    if REVIEW_BAD_QUOTE in content
                    else content,
                }
            )
        return {
            "episode_summary": REVIEW_DELIVERABLE if REVIEW_DELIVERABLE in user else "",
            "drafts": drafts,
            "carry": "",
        }
    if "clusters" in system and "episodes" in inputs:
        selected = [
            ep["id"]
            for ep in inputs["episodes"]
            if REVIEW_DELIVERABLE in json.dumps(ep, ensure_ascii=False)
        ]
        return {
            "clusters": [
                {
                    "episode_ids": selected,
                    "name": REVIEW_DELIVERABLE,
                    "deliverable": REVIEW_DELIVERABLE,
                    "independently_deliverable": True,
                    "affects_existing_decisions": False,
                }
            ]
            if selected
            else []
        }
    if "action" in system and "candidates" in inputs:
        target = next(
            (
                candidate["id"]
                for candidate in inputs["candidates"]
                if REVIEW_DELIVERABLE in json.dumps(candidate)
            ),
            None,
        )
        if target:
            return {
                "action": "attach",
                "topic_id": target,
                "episode_deliverable": REVIEW_DELIVERABLE,
                "topic_deliverable": REVIEW_DELIVERABLE,
                "same_deliverable": True,
                "relationship": "same_work",
                "positive_basis": "same_goal",
                "independently_deliverable": False,
                "affects_existing_decisions": True,
            }
        return {"action": "stage"}
    if "description" in system and "summary" in system and "drafts" not in system:
        return {"summary": REVIEW_DELIVERABLE, "description": REVIEW_DELIVERABLE}
    return None


def completion(body: dict) -> dict:
    # Empty extraction is useful for lifecycle tests. Stage-specific model outputs
    # are supplied by white-box tests at the model boundary.
    result = {
        "drafts": [],
        "summary": "",
        "episode_summary": "",
        "anchor_keys": [],
        "carry": "",
        "memories": [],
        "items": [],
    }
    messages = body.get("messages", [])
    if any(isinstance(message.get("content"), list) for message in messages):
        if os.getenv("PROMEM_ADD_LAB_REVIEW") == "1":
            content = json.dumps(
                {
                    "summary": "Synthetic blue circle reviewimageproof on a white background.",
                    "memory list": [
                        {"key": "circle", "value": "A blue circle", "tags": ["synthetic"]}
                    ],
                }
            )
        else:
            content = "Synthetic attachment showing a blue circle on a white background."
    else:
        content = json.dumps(review_output(messages) or result)
    return {
        "id": "chatcmpl-lab",
        "object": "chat.completion",
        "created": 0,
        "model": body.get("model", "lab-model"),
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            },
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


def chat_response(body: dict) -> tuple[HTTPStatus, dict]:
    payload = json.dumps(body.get("messages", []))
    if MODEL_OUTAGE in payload:
        return HTTPStatus.SERVICE_UNAVAILABLE, {
            "error": {"message": "Lab requested a model outage", "type": "fixture_unavailable"},
        }
    if SLOW_MODEL in payload:
        time.sleep(1.5)
    return HTTPStatus.OK, completion(body)


class ProviderHandler(BaseHTTPRequestHandler):
    def reply(self, status: HTTPStatus, payload: dict) -> None:
        self.reply_bytes(
            status, "application/json", json.dumps(payload, ensure_ascii=False).encode()
        )

    def reply_bytes(self, status: HTTPStatus, content_type: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 - HTTP handler protocol
        path = urlsplit(self.path).path.rstrip("/")
        if path == "/attachment.txt":
            self.reply_bytes(
                HTTPStatus.OK, "text/plain", b"Synthetic note for the Add verification lab."
            )
        elif path == "/review-delayed-file.md":
            time.sleep(1.5)
            self.reply_bytes(HTTPStatus.OK, "text/markdown", b"# Delayed\nreviewdelayedproof")
        elif path == "/review-long-file.md":
            text = (
                "# Review\n\n"
                + "\n".join(
                    f"## Section {section}\n" + "distinct synthetic deployment evidence " * 130
                    for section in range(10)
                )
                + "\n\n| metric | value |\n|---|---|\n| cache | on |\n\n"
                + "```python\nresult = 42\n```\n"
            )
            self.reply_bytes(HTTPStatus.OK, "text/markdown", text.encode())
        elif path == "/image.png":
            png = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
            )
            self.reply_bytes(HTTPStatus.OK, "image/png", png)
        elif path == "/health":
            self.reply(HTTPStatus.OK, {"ok": True})
        elif path.endswith("/models"):
            self.reply(
                HTTPStatus.OK,
                {
                    "object": "list",
                    "data": [
                        {"id": "lab-model", "object": "model", "created": 0, "owned_by": "lab"},
                    ],
                },
            )
        else:
            self.reply(HTTPStatus.NOT_FOUND, {"error": {"message": "Unsupported fixture route"}})

    def do_POST(self) -> None:  # noqa: N802 - HTTP handler protocol
        path = urlsplit(self.path).path.rstrip("/")
        try:
            length = int(self.headers["Content-Length"])
            if not 0 <= length <= 8 * 1024 * 1024:
                self.reply(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": {"message": "Too large"}})
                return
            body = json.loads(self.rfile.read(length))
            if path.endswith("/embeddings"):
                self.reply(*embedding_response(body))
            elif path.endswith("/chat/completions"):
                self.reply(*chat_response(body))
            else:
                self.reply(
                    HTTPStatus.NOT_FOUND, {"error": {"message": "Unsupported fixture route"}}
                )
        except (KeyError, TypeError, ValueError):
            self.reply(HTTPStatus.BAD_REQUEST, {"error": {"message": "Invalid fixture request"}})

    def log_message(self, *args: object) -> None:
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), ProviderHandler).serve_forever()
