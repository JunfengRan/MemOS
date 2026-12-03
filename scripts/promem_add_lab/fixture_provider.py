"""Network-only synthetic provider for the Add lab."""

import base64
import hashlib
import json

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


EMBEDDING_DIMENSION = 1024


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
    if any(isinstance(message.get("content"), list) for message in body.get("messages", [])):
        content = "Synthetic attachment showing a blue circle on a white background."
    else:
        content = json.dumps(result)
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
    if "ADD_LAB_MODEL_UNAVAILABLE" in json.dumps(body.get("messages", [])):
        return HTTPStatus.SERVICE_UNAVAILABLE, {
            "error": {"message": "Lab requested a model outage", "type": "fixture_unavailable"},
        }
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
                self.reply(HTTPStatus.OK, embeddings(body))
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
