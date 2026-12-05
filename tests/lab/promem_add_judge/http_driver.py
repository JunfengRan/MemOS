"""HTTP-only controller. The judge image contains no MemOS package or DB driver."""

from __future__ import annotations

import json
import time

from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4


def identifier(prefix: str) -> str:
    return prefix + uuid4().hex


class HTTPJudge:
    def __init__(self, base_url: str) -> None:
        target = urlsplit(base_url)
        if target.scheme != "http" or target.hostname not in {
            "candidate",
            "127.0.0.1",
            "localhost",
        }:
            raise ValueError("The judge needs a disposable lab endpoint")
        self.base_url = base_url.rstrip("/")
        self.project = identifier("review-project-")
        self.user = identifier("review-user-")

    def request(self, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        request = Request(
            self.base_url + "/product/" + path.lstrip("/"),
            data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urlopen(request, timeout=25) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)

    def data(self, path: str, body: dict[str, Any] | None = None) -> Any:
        status, response = self.request(path, body)
        assert status == response["code"] == 200, response
        return response["data"]

    def space(self, project: str | None = None) -> str:
        return self.data(
            "create_space",
            {"project_id": project or self.project, "space_name": identifier("Review-")},
        )["space_id"]

    def add_payload(self, spaces: str | list[str], messages: Any, **overrides: Any) -> dict:
        return {
            "user_id": self.user,
            "space_ids": spaces,
            "allow_memory_view": ["project"],
            "task_id": identifier("review-task-"),
            "session_id": identifier("review-session-"),
            "messages": messages,
            **overrides,
        }

    def add(self, payload: dict, *, expected: str = "running") -> str:
        receipt = self.data("add", payload)
        assert any(
            row["task_id"] == payload["task_id"] and row["status"] == expected for row in receipt
        ), receipt
        return payload["task_id"]

    def search(self, spaces: str | list[str], query: str, **options: Any) -> dict:
        return self.data(
            "search",
            {
                "user_id": self.user,
                "space_ids": spaces,
                "include_memory_view": ["project"],
                "query": query,
                **options,
            },
        )["project_mem"]

    def status(self, task: str, *, user_id: str | None = None) -> dict:
        params = {"task_id": task}
        if user_id is not None:
            params["user_id"] = user_id
        [row] = self.data(f"scheduler/status?{urlencode(params)}")
        assert row["task_id"] == task
        return row

    def wait_terminal(self, task: str, timeout: float = 30) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            row = self.status(task)
            if row["status"] in {"completed", "failed"}:
                return row
            if time.monotonic() >= deadline:
                raise AssertionError(f"Task reached no terminal state: {row}")
            time.sleep(0.25)

    def topics(self, space: str) -> dict:
        return self.data("get_memory", {"space_id": space})

    def flush(self, space: str, conversation: str | None = None) -> dict:
        return self.data(
            "flush_project_memory",
            {"space_id": space, "conversation_id": conversation, "wait_seconds": 12},
        )

    def wait_for_raw(self, space: str, query: str, timeout: float = 12) -> list[dict]:
        deadline = time.monotonic() + timeout
        while True:
            found = self.search(space, query)["messages"]
            if found or time.monotonic() >= deadline:
                return found
            time.sleep(0.25)
