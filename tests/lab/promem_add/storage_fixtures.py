"""Fixtures for tests against candidate-initialized PostgreSQL."""

from __future__ import annotations

import importlib
import os

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest


if TYPE_CHECKING:
    from collections.abc import Iterator


LAB_ENABLED = pytest.mark.skipif(
    os.getenv("PROMEM_ADD_LAB") != "1", reason="Set PROMEM_ADD_LAB=1 for the Add lab"
)
REFERENCE_TIME = datetime(2025, 1, 1, tzinfo=timezone.utc)


def require_dsn(value: str | None) -> str:
    """Never fall back to the developer's default database."""
    if not value or not value.strip():
        raise ValueError("Set PROMEM_ADD_LAB_DSN to the dedicated Add lab database")
    return value


@pytest.fixture(scope="session", name="dsn")
def fixture_dsn() -> str:
    return require_dsn(os.getenv("PROMEM_ADD_LAB_DSN"))


def connect(dsn: str) -> Any:
    """Support the installed PostgreSQL driver without installing test dependencies."""
    try:
        driver = importlib.import_module("psycopg")
    except ModuleNotFoundError as exc:
        if exc.name != "psycopg":
            raise
        driver = importlib.import_module("psycopg2")
    return driver.connect(dsn, connect_timeout=5, options="-c statement_timeout=5000")


@pytest.fixture(name="connection")
def fixture_connection(dsn: str) -> Iterator[Any]:
    conn = connect(dsn)
    try:
        yield conn
    finally:
        conn.close()


def load_documented_store(dsn: str) -> Any:
    """Bind the storage adapter independently from its implementation details."""
    entrypoint = os.getenv("PROMEM_ADD_LAB_STORE_FACTORY")
    if entrypoint:
        module_name, separator, factory_name = entrypoint.partition(":")
        if not separator or not module_name or not factory_name:
            raise ValueError("PROMEM_ADD_LAB_STORE_FACTORY must be module:factory")
        return getattr(importlib.import_module(module_name), factory_name)(dsn)

    db_url = urlsplit(dsn)
    if db_url.scheme not in {"postgresql", "postgres"} or not db_url.hostname:
        raise ValueError("The default storage adapter requires a PostgreSQL URL")
    db_config = importlib.import_module("memos.configs.project_db").PostgresProjectDBConfig
    db_class = importlib.import_module("memos.project_dbs.postgres").PostgresProjectDB
    return db_class(
        db_config(
            host=db_url.hostname,
            port=db_url.port or 5432,
            user=unquote(db_url.username or ""),
            password=unquote(db_url.password or ""),
            db_name=unquote(db_url.path.lstrip("/")),
            schema_name="project_memory",
            auto_init=False,
        )
    )


def rows(conn: Any, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def execute(conn: Any, sql: str, params: tuple[Any, ...] = ()) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)


@contextmanager
def expect_sqlstate(conn: Any, expected: str) -> Iterator[None]:
    """Keep the transaction usable after testing a rejected write."""
    execute(conn, "SAVEPOINT test_rejection")
    try:
        with pytest.raises(Exception) as error:
            yield
        actual = getattr(error.value, "sqlstate", None) or getattr(error.value, "pgcode", None)
        assert actual == expected, f"Expected SQLSTATE {expected}, got {actual}: {error.value}"
    finally:
        execute(conn, "ROLLBACK TO SAVEPOINT test_rejection")
        execute(conn, "RELEASE SAVEPOINT test_rejection")


@dataclass(frozen=True)
class Scope:
    """Unique synthetic IDs for one test's independent space and conversation."""

    project: str
    conversation: str
    task: str
    primary: str
    secondary: str


@pytest.fixture(name="scope")
def fixture_scope(connection: Any) -> Scope:
    prefix = uuid4().hex
    result = Scope(
        f"project_{prefix}",
        f"conversation_{prefix}",
        f"task_{prefix}",
        f"space_a_{prefix}",
        f"space_b_{prefix}",
    )
    for space in (result.primary, result.secondary):
        execute(
            connection,
            "INSERT INTO project_memory.spaces (id, project_id, space_name) VALUES (%s, %s, %s)",
            (space, result.project, "Storage lab"),
        )
    return result


def seed_episode(
    conn: Any,
    scope: Scope,
    label: str,
    start: int,
    end: int,
    *,
    space: str | None = None,
    conversation: str | None = None,
    previous: str | None = None,
) -> str:
    episode_id = f"episode_{scope.project}_{label}"
    execute(
        conn,
        """INSERT INTO project_memory.episodes
            (id, space_id, conversation_key, message_seq_start, message_seq_end,
             first_chat_time, last_chat_time, previous_episode_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
        (
            episode_id,
            space or scope.primary,
            conversation or scope.conversation,
            start,
            end,
            REFERENCE_TIME,
            REFERENCE_TIME,
            previous,
        ),
    )
    return episode_id


def seed_job(
    conn: Any,
    scope: Scope,
    episode: str,
    stage: int,
    *,
    accepted_at: datetime = REFERENCE_TIME,
    close_due: datetime | None = None,
) -> None:
    execute(
        conn,
        """INSERT INTO project_memory.add_jobs
           (episode_id, project_id, space_id, conversation_key, previous_episode_id,
            user_id, task_ids, stage, accept_time, close_due_time)
           SELECT id, %s, space_id, conversation_key, previous_episode_id,
                  %s, %s, %s, %s, %s
           FROM project_memory.episodes WHERE id = %s""",
        (scope.project, "synthetic_author", [scope.task], stage, accepted_at, close_due, episode),
    )


def seed_message(
    conn: Any, scope: Scope, mid: str, seq: int, *, project: str | None = None
) -> None:
    execute(
        conn,
        """INSERT INTO project_memory.messages
           (project_id, conversation_key, message_id, message_seq, role, content,
            chat_time, accept_time, task_id)
           VALUES (%s, %s, %s, %s, 'user', %s, %s, %s, %s)""",
        (
            project or scope.project,
            scope.conversation,
            mid,
            seq,
            "合成正文 🐾",
            REFERENCE_TIME,
            REFERENCE_TIME,
            scope.task,
        ),
    )


@pytest.fixture(name="store")
def fixture_store(dsn: str) -> Iterator[Any]:
    adapter = load_documented_store(dsn)
    try:
        yield adapter
    finally:
        adapter.close()


@pytest.fixture(name="queue_scope")
def fixture_queue_scope(connection: Any, scope: Scope) -> Iterator[Scope]:
    assert rows(connection, "SELECT count(*) FROM project_memory.add_jobs") == [(0,)], (
        "Queue contract tests require a fresh, dedicated database with workers stopped"
    )
    try:
        yield scope
    finally:
        connection.rollback()
        execute(
            connection, "DELETE FROM project_memory.spaces WHERE project_id = %s", (scope.project,)
        )
        execute(
            connection,
            "DELETE FROM project_memory.messages WHERE project_id = %s",
            (scope.project,),
        )
        connection.commit()


def seed_chunks(conn: Any, scope: Scope, spans: list[tuple[int, int]]) -> None:
    for seq, (start, end) in enumerate(spans, start=1):
        execute(
            conn,
            """INSERT INTO project_memory.message_chunks
               (id, project_id, conversation_key, chunk_seq, chunk_kind,
                message_seq_start, message_seq_end, source_refs, content, token_count)
               VALUES (%s, %s, %s, %s, 'dialog', %s, %s, '[]', 'Fixture', 1)""",
            (f"chunk_{scope.project}_{seq}", scope.project, scope.conversation, seq, start, end),
        )
