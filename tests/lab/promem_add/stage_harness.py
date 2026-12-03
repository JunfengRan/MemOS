"""Fixtures for documented worker seams and the public Add path."""

import json
import os

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from importlib import import_module
from time import monotonic, sleep
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import httpx
import pytest


@dataclass
class WorkerDatabase:
    """Small transactional recorder for the queue's documented storage methods."""

    stage: int
    failure: str
    lease_error: type[Exception]
    events: list[tuple[str, int]] = field(default_factory=list)
    committed: dict[str, int | bool] = field(init=False)
    error: dict[str, Any] | None = None
    active: dict[str, int | bool] | None = None

    def __post_init__(self) -> None:
        self.committed = {"stage": self.stage, "business_write": False}

    @contextmanager
    def transaction(self, snapshot: bool = False) -> Iterator[dict[str, int | bool]]:
        self.events.append(("begin", snapshot))
        self.active = self.committed.copy()
        try:
            yield self.active
        except BaseException:
            self.events.append(("rollback", self.stage))
            raise
        else:
            self.committed = self.active
            self.events.append(("commit", int(self.committed["stage"])))
        finally:
            self.active = None

    def advance_job(
        self, cur: dict[str, int | bool], job: SimpleNamespace, target_stage: int
    ) -> None:
        assert self.active is cur
        assert job.stage == self.stage
        self.events.append(("advance", target_stage))
        if self.failure == "lease":
            raise self.lease_error("lab forced an expired lease")
        cur["stage"] = target_stage

    def fail_job(self, job: SimpleNamespace, error: dict[str, Any]) -> None:
        assert self.active is None
        assert job.stage == self.stage
        self.events.append(("fail", self.stage))
        self.error = error


@dataclass
class WorkerStep:
    db: WorkerDatabase
    stage: int
    result: Any

    def run(self, job: SimpleNamespace) -> Any:
        assert self.db.active is None
        assert job.stage == self.stage
        self.db.events.append(("run", self.stage))
        if self.db.failure == "run":
            raise ValueError("lab forced a processing failure")
        return self.result

    def save(self, tx: dict[str, int | bool], job: SimpleNamespace, result: Any) -> None:
        assert self.db.active is tx
        assert job.stage == self.stage
        assert result is self.result
        self.db.events.append(("save", result.target))
        tx["business_write"] = True
        if self.db.failure == "save":
            raise ValueError("lab forced a write failure")


def get_worker(stage: int, failure: str = "") -> tuple[Any, SimpleNamespace, WorkerDatabase]:
    try:
        worker_module = import_module("memos.project_memory.add_queue.worker")
        base_step = import_module("memos.project_memory.add_queue.base_step")
        lease_error = worker_module.LeaseLostError if failure == "lease" else RuntimeError
        db = WorkerDatabase(stage, failure, lease_error)
        step = WorkerStep(db, stage, base_step.StepResult(target=stage + 1))
        worker = worker_module.Worker(db, step, threads=1, lease=timedelta(seconds=30))
        worker.run_job  # noqa: B018
    except (ImportError, AttributeError, TypeError) as error:
        pytest.fail(
            f"documented Worker(db, step, threads, lease)/run_job(job) seam unavailable: "
            f"{type(error).__name__}: {error}",
            pytrace=False,
        )
    now = datetime.now(timezone.utc)
    job = SimpleNamespace(
        episode_id="lab-episode",
        project_id="lab-project",
        space_id="lab-space",
        conversation_key="lab-conversation",
        previous_episode_id=None,
        user_id="lab-user",
        task_ids=["lab-task"],
        stage=stage,
        outcome="pending",
        attempt=0,
        lease_token="lab-lease",
        lease_until=now + timedelta(seconds=30),
        accept_time=now,
        close_due_time=None,
        next_retry_time=None,
        drafts=[],
        organize_result=None,
        topic_ids=[],
        error=None,
        stage_events=[],
        update_time=now,
    )
    return worker, job, db


class StageDatabase:
    """Use a new synthetic project for each case in the disposable lab database."""

    def __init__(self, conn: Any, cursor_factory: Any) -> None:
        self.conn = conn
        self.cursor_factory = cursor_factory
        self.project = f"lab-project-{uuid4().hex}"
        self.space = self.create_space()

    def query(self, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        with self.conn.cursor(cursor_factory=self.cursor_factory) as cursor:
            cursor.execute(sql, params)
            return [dict(row) for row in cursor.fetchall()] if cursor.description else []

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        self.conn.autocommit = False
        try:
            with self.conn, self.conn.cursor(cursor_factory=self.cursor_factory) as cursor:
                yield cursor
        finally:
            self.conn.autocommit = True

    def create_space(self, project: str | None = None) -> str:
        space = f"lab-space-{uuid4().hex}"
        try:
            self.query(
                "INSERT INTO project_memory.spaces (id, project_id, space_name) VALUES (%s, %s, %s)",
                (space, self.project if project is None else project, "Add lab synthetic space"),
            )
        except Exception as error:
            pytest.fail(f"could not seed the documented spaces table: {error}", pytrace=False)
        return space


class LiveStage(StageDatabase):
    def __init__(self, client: httpx.Client, conn: Any, cursor_factory: Any) -> None:
        super().__init__(conn, cursor_factory)
        self.client = client
        self.user = f"lab-user-{uuid4().hex}"

    def add(
        self,
        messages: list[dict[str, Any]],
        *,
        task: str,
        session: str | None = None,
        user: str | None = None,
        spaces: list[str] | None = None,
        info: dict[str, str] | None = None,
    ) -> httpx.Response:
        payload: dict[str, Any] = {
            "project_id": self.project,
            "user_id": self.user if user is None else user,
            "task_id": task,
            "space_ids": [self.space] if spaces is None else spaces,
            "allow_memory_view": ["project"],
            "messages": messages,
        }
        if session is not None:
            payload["session_id"] = session
        if info is not None:
            payload["info"] = info
        return self.client.post("/product/add", json=payload)

    @staticmethod
    def require_accepted(response: httpx.Response) -> None:
        assert response.status_code == 200, response.text[:1000]
        body = response.json()
        assert body["code"] == 200, body
        assert isinstance(body["data"], list)

    def add_media(self, text: str, path: str, *, task: str, session: str) -> httpx.Response:
        # The candidate resolves the fixture hostname inside its isolated service network.
        origin = os.environ.get("PROMEM_ADD_LAB_MEDIA_URL", "http://provider:8080").rstrip("/")
        return self.add(
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": text},
                        {
                            "type": "file",
                            "file": {"filename": path, "file_data": f"{origin}/{path}"},
                        },
                    ],
                }
            ],
            task=task,
            session=session,
        )

    def task_status(self, task: str) -> dict[str, Any]:
        response = self.client.get(
            "/product/scheduler/status", params={"task_id": task, "user_id": self.user}
        )
        assert response.status_code == 200, response.text[:1000]
        body = response.json()
        assert body["code"] == 200, body
        [match] = [row for row in body["data"] if row["task_id"] == task]
        return match

    def messages(self, session: str) -> list[dict[str, Any]]:
        return self.query(
            """SELECT message_id, message_seq, role, agent_id, content, chat_time
               FROM project_memory.messages
               WHERE project_id = %s AND conversation_key = %s ORDER BY message_seq""",
            (self.project, session),
        )

    def jobs(self, task: str) -> list[dict[str, Any]]:
        return self.query(
            """SELECT j.episode_id, j.space_id, j.user_id, j.stage, j.outcome, j.drafts, j.topic_ids,
                      j.error, e.message_seq_start, e.message_seq_end, e.topic_id, e.episode_summary
               FROM project_memory.add_jobs j INNER JOIN project_memory.episodes e
                    ON j.episode_id=e.id
               WHERE j.project_id = %s AND %s = ANY(j.task_ids) ORDER BY j.space_id""",
            (self.project, task),
        )

    def chunks(self, session: str) -> list[dict[str, Any]]:
        return self.query(
            """SELECT chunk_kind, content, message_seq_start, message_seq_end, source_refs,
                      token_count FROM project_memory.message_chunks
               WHERE project_id=%s AND conversation_key=%s ORDER BY chunk_seq""",
            (self.project, session),
        )

    def attachment_rows(self, session: str) -> list[dict[str, Any]]:
        return self.query(
            """SELECT message_id, content, attachments FROM project_memory.messages
               WHERE project_id=%s AND conversation_key=%s ORDER BY message_seq""",
            (self.project, session),
        )

    def turns(self, session: str) -> list[dict[str, Any]]:
        return self.query(
            """SELECT turn_id, message_ids, content FROM project_memory.turns
               WHERE project_id=%s AND conversation_key=%s""",
            (self.project, session),
        )

    def seed_verified_draft(self, task: str, session: str, quote: str) -> None:
        [job] = self.jobs(task)
        assert job["stage"] == 0, job
        [message] = self.messages(session)
        message_id = message["message_id"]
        episode_id = job["episode_id"]
        source = {
            "task_id": task,
            "episode_id": episode_id,
            "turn_ids": [message_id],
            "message_ids": [message_id],
            "user_id": self.user,
            "conversation_id": session,
        }
        ref = {"message_id": message_id, "source_path": "/content", "start": 0, "end": len(quote)}
        chat_time = message["chat_time"].isoformat()
        draft = {
            "draft_id": f"lab-draft-{uuid4().hex}",
            "episode_id": episode_id,
            "origin_task_id": task,
            "source": source,
            "kind": "timeline",
            "content": quote,
            "source_refs": [ref],
            "authors": [self.user],
            "chat_time": chat_time,
            "evidence": [
                {
                    "kind": "member_authored",
                    "quote": quote,
                    "source_ref": ref,
                    "author_id": self.user,
                    "chat_time": chat_time,
                    "owner": source,
                }
            ],
            "key_values": [],
            "anchor_ids": [],
            "current_state_clues": [],
        }
        with self.transaction() as cursor:
            cursor.execute(
                "UPDATE project_memory.episodes SET episode_summary=%s WHERE id=%s",
                (quote, episode_id),
            )
            cursor.execute(
                """UPDATE project_memory.add_jobs SET stage=3, close_due_time=NULL,
                          drafts=%s::jsonb,
                          organize_result=COALESCE(organize_result, '{}'::jsonb) || %s::jsonb
                   WHERE episode_id=%s AND stage=0""",
                (
                    json.dumps([draft]),
                    json.dumps({"extraction": {"anchors": [], "anchor_keys": []}}),
                    episode_id,
                ),
            )
            assert cursor.rowcount == 1


@contextmanager
def connect_db() -> Iterator[tuple[Any, Any]]:
    dsn = os.environ.get("PROMEM_ADD_LAB_DSN")
    if not dsn:
        pytest.skip("set PROMEM_ADD_LAB_DSN for stage integration")
    psycopg2 = pytest.importorskip("psycopg2")
    extras = import_module("psycopg2.extras")
    connection = psycopg2.connect(dsn, connect_timeout=5)
    connection.autocommit = True
    try:
        yield connection, extras.RealDictCursor
    finally:
        connection.close()


@contextmanager
def connect_stage_db() -> Iterator[StageDatabase]:
    with connect_db() as (connection, cursor_factory):
        yield StageDatabase(connection, cursor_factory)


def connect_live_stage() -> Iterator[LiveStage]:
    base_url = os.environ.get("PROMEM_ADD_LAB_BASE_URL")
    if not base_url:
        pytest.skip("set PROMEM_ADD_LAB_BASE_URL for live stage integration")
    with (
        connect_db() as (connection, cursor_factory),
        httpx.Client(base_url=base_url, timeout=10, trust_env=False) as client,
    ):
        yield LiveStage(client, connection, cursor_factory)


def poll_row(
    lab: LiveStage, task: str, condition: Callable[[dict[str, Any]], bool]
) -> dict[str, Any]:
    deadline = monotonic() + 20
    rows = lab.jobs(task)
    while not (len(rows) == 1 and condition(rows[0])):
        if monotonic() >= deadline or any(row["outcome"] == "failed" for row in rows):
            pytest.fail(f"task did not reach the expected stage: {rows!r}", pytrace=False)
        sleep(0.1)
        rows = lab.jobs(task)
    return rows[0]


def poll_attachment(
    lab: LiveStage, session: str, status: str, *, wait_for_chunks: bool = False
) -> tuple[dict[str, Any], dict[str, Any]]:
    deadline = monotonic() + 35
    while monotonic() < deadline:
        rows = lab.attachment_rows(session)
        if len(rows) == 1 and len(rows[0]["attachments"]) == 1:
            [attachment] = rows[0]["attachments"]
            if attachment["status"] == status and (
                not wait_for_chunks
                or any(chunk["chunk_kind"] == "attachment" for chunk in lab.chunks(session))
            ):
                return rows[0], attachment
            if attachment["status"] in {"failed", "unsupported"}:
                pytest.fail(f"expected attachment {status}, observed {attachment!r}", pytrace=False)
        sleep(0.1)
    pytest.fail(
        f"attachment did not reach {status} or write its chunks: {lab.attachment_rows(session)!r}",
        pytrace=False,
    )
