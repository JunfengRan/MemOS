"""Disposable PostgreSQL state for driving the actual Add and S1 storage seams."""

from __future__ import annotations

import os

from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import pytest


@contextmanager
def isolated_add():
    dsn = os.environ.get("PROMEM_ADD_LAB_DSN")
    if not dsn:
        pytest.fail("Direct S1 probes require an isolated PROMEM_ADD_LAB_DSN")
    from psycopg2 import sql

    from memos.configs.project_db import PostgresProjectDBConfig
    from memos.project_dbs.postgres import PostgresProjectDB
    from memos.project_memory.add_acceptance import AddAcceptance
    from memos.project_memory.add_store import PostgresAddStore

    schema = f"lab_review_a_{uuid4().hex}"
    target = urlsplit(dsn)
    config = PostgresProjectDBConfig(
        host=target.hostname,
        port=target.port or 5432,
        user=unquote(target.username or ""),
        password=unquote(target.password or ""),
        db_name=unquote(target.path.lstrip("/")),
        schema_name=schema,
        embedding_dimension=1024,
        text_search_parser="simple",
        auto_init=True,
    )
    db = PostgresProjectDB(config)
    try:
        store = PostgresAddStore({"schema_name": schema, "embedding_dimension": 1024}, pool=db.pool)
        with store.transaction() as cursor:
            cursor.execute(
                "INSERT INTO spaces (id, project_id, space_name) VALUES ('s','p','test')"
            )
        yield db, store, AddAcceptance(store, db=db)
    finally:
        with db.transaction(snapshot=False) as cursor:
            cursor.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        db.close()


def accept(acceptance, task, *messages, session="scope"):
    return acceptance.accept(
        SimpleNamespace(
            task_id=task,
            user_id="fixture",
            space_ids=["s"],
            session_id=session,
            messages=list(messages),
        )
    )


def pair(name, question=None, answer=None):
    return (
        {"role": "user", "message_id": f"{name}-u", "content": question or f"Review {name}."},
        {"role": "assistant", "message_id": f"{name}-a", "content": answer or f"Reported {name}."},
    )


def snapshot(store):
    with store.transaction(readonly=True) as cur:
        cur.execute("""
            SELECT to_jsonb(e) AS episode, to_jsonb(j) AS job
            FROM add_jobs j JOIN episodes e ON j.episode_id=e.id
            ORDER BY e.message_seq_start
        """)
        return cur.fetchall()


def step_s1(db, store, hub):
    from memos.project_memory.add_queue import Worker
    from memos.project_memory.add_queue.steps import SegmentStep, StepContext

    step = SegmentStep(db, StepContext(store, hub))
    lease = timedelta(seconds=60)
    job = db.claim_job(step.stage, lease)
    assert job is not None, "expected a closed Episode at stage 1"
    Worker(db, step, 1, lease).run_job(job)
    return job
