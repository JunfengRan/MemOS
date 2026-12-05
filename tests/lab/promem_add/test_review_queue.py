"""Queue and task-status probes for the stage-only 04 Dec storage contract."""

import json

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from storage_fixtures import (
    LAB_ENABLED,
    REFERENCE_TIME,
    Scope,
    connect,
    execute,
    expect_sqlstate,
    rows,
    seed_episode,
)
from storage_fixtures import (
    fixture_connection as fixture_connection,
)
from storage_fixtures import (
    fixture_dsn as fixture_dsn,
)
from storage_fixtures import (
    fixture_queue_scope as fixture_queue_scope,
)
from storage_fixtures import (
    fixture_scope as fixture_scope,
)
from storage_fixtures import (
    fixture_store as fixture_store,
)

from memos.project_dbs.exceptions import LeaseLostError
from memos.project_dbs.item import JsonPart
from memos.project_memory.add_queue.worker import Worker
from memos.project_memory.judge import LLMBackend, ModelError


pytestmark = LAB_ENABLED
LEASE = timedelta(minutes=2)
OWNER = "review-submitter"
JOB_COLUMNS = frozenset(
    [
        "episode_id",
        "space_id",
        "conversation_key",
        "user_id",
        "task_ids",
        "stage",
        "attempt",
        "lease_token",
        "lease_until",
        "accept_time",
        "close_due_time",
        "next_retry_time",
        "drafts",
        "organize_result",
        "topic_ids",
        "error",
        "stage_events",
        "update_time",
    ]
)


def _columns(connection: Any) -> set[str]:
    return {
        name
        for (name,) in rows(
            connection,
            """SELECT column_name FROM information_schema.columns
              WHERE table_schema='project_memory' AND table_name='add_jobs'""",
        )
    }


def _seed_job(
    connection: Any,
    scope: Scope,
    episode_id: str,
    stage: int,
    *,
    offset: int = 0,
    retry: datetime | None = None,
    lease_until: datetime | None = None,
    outcome: str | None = None,
) -> None:
    """Seed the reviewed shape; supply obsolete required fields only on older snapshots."""
    columns = [
        "episode_id",
        "space_id",
        "conversation_key",
        "user_id",
        "task_ids",
        "stage",
        "accept_time",
        "next_retry_time",
        "lease_until",
        "lease_token",
        "organize_result",
    ]
    fields = [
        "e.id",
        "e.space_id",
        "e.conversation_key",
        "%s",
        "%s",
        "%s",
        "%s",
        "%s",
        "%s",
        "%s",
        "%s::jsonb",
    ]
    values = [
        OWNER,
        [scope.task],
        stage,
        REFERENCE_TIME + timedelta(seconds=offset),
        retry,
        lease_until,
        "old-lease" if lease_until else None,
        json.dumps(
            {
                "task_owners": {
                    scope.task: {"user_id": OWNER, "accepted_at": REFERENCE_TIME.isoformat()}
                },
                "task_ranges": {scope.task: [1, 1]},
            }
        ),
    ]
    available = _columns(connection)
    for column, expression, parameter in (
        ("project_id", "%s", scope.project),
        ("previous_episode_id", "e.previous_episode_id", None),
        ("outcome", "%s", outcome or "pending"),
    ):
        if column in available:
            columns.append(column)
            fields.append(expression)
            if expression == "%s":
                values.append(parameter)
    execute(
        connection,
        f"""INSERT INTO project_memory.add_jobs ({",".join(columns)})
            SELECT {",".join(fields)} FROM project_memory.episodes e WHERE e.id=%s""",
        (*values, episode_id),
    )


def test_job_catalog_records_state_only_once(connection):
    actual = _columns(connection)
    assert actual >= JOB_COLUMNS, f"Missing reviewed job columns: {sorted(JOB_COLUMNS - actual)}"
    assert not ({"outcome", "project_id", "previous_episode_id", "domain_ids"} & actual), (
        f"Obsolete Add job fields: {sorted(actual - JOB_COLUMNS)}"
    )


def test_job_indexes_use_stage_and_staged_draft_membership(connection):
    indexes = dict(
        rows(
            connection,
            """SELECT indexname,indexdef FROM pg_indexes
           WHERE schemaname='project_memory' AND tablename='add_jobs'""",
        )
    )
    assert "USING gin (task_ids)" in indexes["idx_add_jobs_tasks"]
    assert "UNIQUE" in indexes["uq_add_jobs_open"]
    assert "stage = 0" in indexes["idx_add_jobs_close_due"]
    ready = indexes["idx_add_jobs_ready"]
    assert "(stage, accept_time, episode_id)" in ready and "outcome" not in ready
    staged = indexes["idx_add_jobs_staged"]
    assert all(
        field in staged for field in ("(space_id, accept_time)", "stage", "topic_ids", "drafts")
    )
    assert "outcome" not in staged


@pytest.mark.parametrize("stage", [-1, 6, 7], ids=["negative", "failed-terminal", "overflow"])
def test_job_catalog_accepts_terminal_stage_and_rejects_invalid_stages(connection, scope, stage):
    episode_id = seed_episode(connection, scope, "stage-boundary", 1, 1)
    if stage == 6:
        try:
            _seed_job(connection, scope, episode_id, 6)
        except Exception as exc:
            assert (getattr(exc, "sqlstate", None) or getattr(exc, "pgcode", None)) != "23514", (
                "Reviewed failed stage 6 is still rejected by add_jobs CHECK"
            )
            raise
        assert rows(
            connection,
            "SELECT stage FROM project_memory.add_jobs WHERE episode_id=%s",
            (episode_id,),
        ) == [(6,)]
    else:
        with expect_sqlstate(connection, "23514"):
            _seed_job(connection, scope, episode_id, stage)


@pytest.mark.parametrize(
    ("gate", "claimable"),
    [
        ("fresh", True),
        ("future-retry", False),
        ("due-retry", True),
        ("active-lease", False),
        ("expired-lease", True),
    ],
)
def test_claim_honors_retry_time_and_lease(connection, queue_scope, store, gate, claimable):
    episode_id = seed_episode(connection, queue_scope, gate, 1, 1)
    now = datetime.now(timezone.utc)
    _seed_job(
        connection,
        queue_scope,
        episode_id,
        2,
        retry={"future-retry": now + LEASE, "due-retry": now - LEASE}.get(gate),
        lease_until={"active-lease": now + LEASE, "expired-lease": now - LEASE}.get(gate),
    )
    connection.commit()
    job = store.claim_job(2, LEASE)
    assert (job is not None) == claimable, f"Unexpected claim decision: {gate}"
    if job is not None:
        assert job.episode_id == episode_id and job.attempt == 0 and job.lease_token != "old-lease"
    else:
        assert rows(
            connection,
            "SELECT attempt FROM project_memory.add_jobs WHERE episode_id=%s",
            (episode_id,),
        ) == [(0,)]


@pytest.mark.parametrize("stage", [1, 2, 3, 4], ids=["segment", "extract", "topic", "entry"])
def test_predecessor_gates_only_s1_s3_s4_and_does_not_set_backoff(
    connection, queue_scope, store, stage
):
    before = seed_episode(connection, queue_scope, "before", 1, 1)
    after = seed_episode(connection, queue_scope, "after", 2, 2, previous=before)
    other = seed_episode(connection, queue_scope, "other-space", 1, 1, space=queue_scope.secondary)
    for offset, episode_id in enumerate((before, after, other)):
        _seed_job(connection, queue_scope, episode_id, stage, offset=offset)
    connection.commit()
    predecessor = store.claim_job(stage, LEASE)
    assert predecessor.episode_id == before
    if stage == 2:
        assert store.claim_job(stage, LEASE).episode_id == after
        assert store.claim_job(stage, LEASE).episode_id == other
    else:
        assert store.claim_job(stage, LEASE).episode_id == other
        assert store.claim_job(stage, LEASE) is None
        assert rows(
            connection,
            "SELECT next_retry_time, attempt FROM project_memory.add_jobs WHERE episode_id=%s",
            (after,),
        ) == [(None, 0)]
        with store.transaction(snapshot=False) as cur:
            store.advance_job(cur, predecessor, stage + 1)
        assert store.claim_job(stage, LEASE).episode_id == after


def test_lock_skipped_and_reclaimed_lease_fences_both_advancing_and_failing(
    connection, dsn, queue_scope, store
):
    locked = seed_episode(connection, queue_scope, "locked", 1, 1)
    available = seed_episode(connection, queue_scope, "free", 2, 2)
    _seed_job(connection, queue_scope, locked, 2)
    _seed_job(connection, queue_scope, available, 2, offset=1)
    connection.commit()
    lock_connection = connect(dsn)
    try:
        rows(
            lock_connection,
            "SELECT episode_id FROM project_memory.add_jobs WHERE episode_id=%s FOR UPDATE",
            (locked,),
        )
        old = store.claim_job(2, LEASE)
        assert old.episode_id == available
        execute(
            connection,
            "UPDATE project_memory.add_jobs SET lease_until=now()-interval '1 second' WHERE episode_id=%s",
            (available,),
        )
        connection.commit()
        new = store.claim_job(2, LEASE)
        assert (
            new.episode_id == available and new.lease_token != old.lease_token and new.attempt == 0
        )
        with pytest.raises(LeaseLostError), store.transaction(snapshot=False) as cur:
            store.advance_job(cur, old, 3)
        with pytest.raises(LeaseLostError):
            store.fail_job(old, {"type": "RuntimeError", "message": "stale result"})
        with store.transaction(snapshot=False) as cur:
            store.advance_job(cur, new, 3)
    finally:
        lock_connection.close()


@pytest.mark.parametrize("action", ["advance", "fail"])
def test_expired_lease_cannot_write_even_before_reclaim(connection, queue_scope, store, action):
    episode_id = seed_episode(connection, queue_scope, "expired", 1, 1)
    _seed_job(connection, queue_scope, episode_id, 2)
    connection.commit()
    stale = store.claim_job(2, LEASE)
    execute(
        connection,
        "UPDATE project_memory.add_jobs SET lease_until=now()-interval '1 second' WHERE episode_id=%s",
        (episode_id,),
    )
    connection.commit()
    with pytest.raises(LeaseLostError):
        if action == "advance":
            with store.transaction(snapshot=False) as cur:
                store.advance_job(cur, stale, 3)
        else:
            store.fail_job(stale, {"type": "RuntimeError", "message": "stale worker result"})
    assert rows(
        connection,
        "SELECT stage, attempt FROM project_memory.add_jobs WHERE episode_id=%s",
        (episode_id,),
    ) == [(2, 0)]


def _fault(kind):
    if kind == "timeout":
        return TimeoutError("fixture provider timeout")
    if kind == "vector":
        return ModelError("fixture vector service 503")
    status = int(kind)
    req = httpx.Request("POST", "http://provider/fixture")
    return httpx.HTTPStatusError(
        "fixture provider status", request=req, response=httpx.Response(status, request=req)
    )


def _fail_provider_call(kind):
    fault = _fault(kind)
    if kind == "vector":
        raise fault

    def generate(_messages):
        raise fault

    LLMBackend(SimpleNamespace(generate=generate), retries=0).generate("fixture", "", None)


def _run_in_worker(store, job, work):
    step = SimpleNamespace(stage=job.stage, run=lambda _job: work())
    Worker(store, step, threads=1, lease=LEASE).run_job(job)


@pytest.mark.parametrize(("stage", "kind"), [(1, "timeout"), (2, "429"), (3, "503"), (4, "vector")])
def test_retryable_provider_failure_consumes_an_attempt_and_sets_backoff(
    connection, queue_scope, store, stage, kind
):
    episode_id = seed_episode(connection, queue_scope, "provider-failure", 1, 1)
    _seed_job(connection, queue_scope, episode_id, stage)
    connection.commit()
    job = store.claim_job(stage, LEASE)
    _run_in_worker(store, job, lambda: _fail_provider_call(kind))
    [(stage_now, attempt, token, lease, backoff, error)] = rows(
        connection,
        """SELECT stage,attempt,lease_token,lease_until,next_retry_time > now(),error
           FROM project_memory.add_jobs WHERE episode_id=%s""",
        (episode_id,),
    )
    assert (stage_now, attempt, token, lease) == (stage, 1, None, None)
    assert error["message"]
    assert backoff is True, "Retryable provider fault must schedule another eligible time"
    assert store.claim_job(stage, LEASE) is None


def test_third_failure_moves_job_to_terminal_stage_6(connection, queue_scope, store):
    episode_id = seed_episode(connection, queue_scope, "exhausted", 1, 1)
    _seed_job(connection, queue_scope, episode_id, 4)
    connection.commit()
    for count in range(1, 4):
        job = store.claim_job(4, LEASE)
        assert job is not None and job.episode_id == episode_id
        _run_in_worker(store, job, lambda: _fail_provider_call("503"))
        [(stage, attempts, token, error)] = rows(
            connection,
            "SELECT stage,attempt,lease_token,error FROM project_memory.add_jobs WHERE episode_id=%s",
            (episode_id,),
        )
        assert attempts == count and token is None and error is not None
        if count < 3:
            assert stage == 4
            execute(
                connection,
                "UPDATE project_memory.add_jobs SET next_retry_time=now()-interval '1 second' WHERE episode_id=%s",
                (episode_id,),
            )
            connection.commit()
        else:
            assert stage == 6, "Terminal failures must not remain at the processing stage"
    assert store.claim_job(4, LEASE) is None


class _MetricCursor:
    """Supply zero metric rows while exercising the actual status derivation."""

    def execute(self, _sql, _args):
        pass

    def fetchall(self):
        return []


class _MetricStore:
    @contextmanager
    def transaction(self, **_kwargs):
        yield _MetricCursor()


def _job_view(stage, *, index=0, receipts=(), owner=OWNER, first_error=False):
    return SimpleNamespace(
        project_id="project",
        space_id=f"space-{index}",
        stage=stage,
        # This deliberately stays pending: the new status calculation must read stage only.
        outcome="pending",
        topic_ids=list(receipts),
        conversation_key="session",
        task_ids=["review-task"],
        user_id=owner,
        organize_result=JsonPart.model_validate(
            {
                "task_owners": {"review-task": {"user_id": owner}},
                "task_ranges": {"review-task": [1, 3]},
            }
        ),
        error=JsonPart.model_validate({"message": f"failure-{index}"}) if first_error else None,
    )


@pytest.mark.parametrize(
    ("stages", "state"),
    [
        ((0,), "completed"),
        ((5,), "completed"),
        ((0, 5), "completed"),
        ((1,), "running"),
        ((2,), "running"),
        ((3,), "running"),
        ((4,), "running"),
        ((6,), "failed"),
        ((0, 6, 5), "failed"),
        ((2, 6), "running"),
        ((6, 6), "failed"),
    ],
    ids=[
        "open",
        "published",
        "open-and-published",
        "segment",
        "extract",
        "topic",
        "entry",
        "failed",
        "failed-and-open",
        "running-wins",
        "first-error",
    ],
)
def test_task_status_is_derived_from_stage_and_prefers_running(stages, state):
    from memos.project_memory.service import ProjectMemoryService

    jobs = [
        _job_view(
            stage, index=i, receipts=("receipt",) if stage == 5 else (), first_error=stage == 6
        )
        for i, stage in enumerate(stages)
    ]
    store = SimpleNamespace(get_task_jobs=lambda task_id: jobs if task_id == "review-task" else [])
    service = ProjectMemoryService(_MetricStore(), store)
    if hasattr(service, "task_status"):
        task = service.task_status("review-task")
    else:
        from memos.project_memory.add_acceptance import AddAcceptance

        task = AddAcceptance(_MetricStore(), db=store).status("review-task", OWNER)
    assert task["status"] == state, "Use 1-4 running, 6 failed, and 0/5 completed"
    evidence = task["memory_views"]["project"]
    assert evidence["memory_ids"] == (["receipt"] if 5 in stages else [])
    if state == "failed":
        assert evidence["error"]["message"] == f"failure-{stages.index(6)}"
    else:
        assert "error" not in evidence


def test_s4_version_conflict_schedules_retry_in_seconds(connection, queue_scope, store):
    from memos.project_memory.add_merge import VersionConflictError

    def conflict():
        raise VersionConflictError("synthetic stale version")

    episode_id = seed_episode(connection, queue_scope, "entry-conflict", 1, 1)
    _seed_job(connection, queue_scope, episode_id, 4)
    connection.commit()
    job = store.claim_job(4, LEASE)
    _run_in_worker(store, job, conflict)
    [(stage, attempt, token, delay)] = rows(
        connection,
        """SELECT stage,attempt,lease_token,extract(epoch FROM next_retry_time-update_time)
           FROM project_memory.add_jobs WHERE episode_id=%s""",
        (episode_id,),
    )
    assert (stage, attempt, token) == (4, 1, None)
    assert delay is not None and 0 < delay <= 30, "S4 conflicts use a short retry delay"
    assert store.claim_job(4, LEASE) is None
    execute(
        connection,
        "UPDATE project_memory.add_jobs SET next_retry_time=now()-interval '1 second' WHERE episode_id=%s",
        (episode_id,),
    )
    connection.commit()
    fresh = store.claim_job(4, LEASE)
    assert (
        fresh.episode_id == episode_id
        and fresh.lease_token != job.lease_token
        and fresh.attempt == 1
    )
    with store.transaction(snapshot=False) as cur:
        store.advance_job(cur, fresh, 5)
    assert rows(
        connection,
        "SELECT stage,attempt,lease_token,error FROM project_memory.add_jobs WHERE episode_id=%s",
        (episode_id,),
    ) == [(5, 0, None, None)]


def test_staged_selection_uses_stage_drafts_and_receipts_even_after_topic_deletion(
    connection,
    queue_scope,
    store,
    dsn,
):
    from memos.project_memory.add_store import PostgresAddStore

    drafts = json.dumps([{"draft_id": "verified", "kind": "timeline", "content": "synthetic"}])
    tasks = {}
    for seq, (case, stage, content, receipts) in enumerate(
        [
            ("staged", 5, drafts, []),
            ("skipped", 5, "[]", []),
            ("committed-topic-deleted", 5, drafts, ["topic_receipt"]),
            ("still-running", 4, drafts, []),
        ],
        start=1,
    ):
        episode_id = seed_episode(connection, queue_scope, case, seq, seq)
        tasks[case] = episode_id
        _seed_job(connection, queue_scope, episode_id, stage)
        execute(
            connection,
            "UPDATE project_memory.add_jobs SET drafts=%s::jsonb,topic_ids=%s WHERE episode_id=%s",
            (content, receipts, episode_id),
        )
    connection.commit()
    view = PostgresAddStore({"dsn": dsn, "schema_name": "project_memory"}, pool=store.pool)
    assert [episode["id"] for episode in view.read_staged(queue_scope.primary)] == [tasks["staged"]]
    jobs = {job.episode_id: job for job in store.get_task_jobs(queue_scope.task)}
    assert jobs[tasks["committed-topic-deleted"]].topic_ids == ["topic_receipt"]


@pytest.mark.parametrize("already_known", [False, True], ids=["unknown-task", "different-user"])
def test_internal_status_does_not_expose_unowned_or_unknown_task(already_known):
    from memos.project_memory.add_acceptance import AddAcceptance

    jobs = [_job_view(0)] if already_known else []
    db = SimpleNamespace(get_task_jobs=lambda _task_id: jobs)
    assert AddAcceptance(_MetricStore(), db=db).status("review-task", "other-caller") is None


@pytest.mark.parametrize("offset", [-1, 0, 1], ids=["before-clear", "equals-clear", "after-clear"])
def test_s4_publication_receipt_and_clear_fence(
    connection,
    queue_scope,
    store,
    dsn,
    offset,
):
    from memos.project_dbs.item import AddStage
    from memos.project_memory.add_queue.steps.common import AddResult, StepContext
    from memos.project_memory.add_queue.steps.entries import EntryStep
    from memos.project_memory.add_store import PostgresAddStore

    episode_id = seed_episode(connection, queue_scope, "space-clear-fence", 1, 1)
    _seed_job(connection, queue_scope, episode_id, 4, offset=offset)
    execute(
        connection,
        "UPDATE project_memory.spaces SET clear_time=%s WHERE id=%s",
        (REFERENCE_TIME, queue_scope.primary),
    )
    connection.commit()

    planned_lanes = {"decision": "skipped", "experience": "skipped", "timeline": "committed"}

    class PreparedStep(EntryStep):
        def work(self, job):
            # Simulate a previously prepared result reaching the real write fence.
            return AddResult(
                target=AddStage.DONE,
                data={
                    "changeset": {
                        "episode_id": job.episode_id,
                        "space_id": job.space_id,
                        "topics": [
                            {
                                "topic": {
                                    "id": "new-topic",
                                    "space_id": job.space_id,
                                    "topic_name": "Synthetic clear fence",
                                    "topic_summary": "Verify a delayed publication.",
                                    "topic_description": "Synthetic publication state.",
                                    "first_chat_time": REFERENCE_TIME.isoformat(),
                                    "last_chat_time": REFERENCE_TIME.isoformat(),
                                    "timeline": [
                                        {"id": "new-entry", "content": "Verified a recovery."},
                                    ],
                                },
                                "expected_version": None,
                                "episode_ids": [job.episode_id],
                            },
                        ],
                        "formation": None,
                        "staged_updates": [],
                        "staging": None,
                        "warnings": [],
                        "linked_topic_ids": ["new-topic"],
                        "created_topic_ids": ["new-topic"],
                        "lanes": planned_lanes,
                    }
                },
            )

    add_store = PostgresAddStore({"dsn": dsn, "schema_name": "project_memory"}, pool=store.pool)
    step = PreparedStep(store, StepContext(store=add_store, hub=None))
    Worker(store, step, threads=1, lease=LEASE).run_job(store.claim_job(4, LEASE))

    [(stage, attempt, error, retry, topic_ids, episode_topic, lane_receipt)] = rows(
        connection,
        """SELECT j.stage,j.attempt,j.error,j.next_retry_time,j.topic_ids,e.topic_id,
                  j.organize_result->'lanes'
           FROM project_memory.add_jobs j JOIN project_memory.episodes e ON e.id=j.episode_id
           WHERE j.episode_id=%s""",
        (episode_id,),
    )
    stored = rows(
        connection,
        """SELECT t.id,e.entry_type,e.content FROM project_memory.topics t
           LEFT JOIN project_memory.project_entries e ON e.topic_id=t.id WHERE t.space_id=%s""",
        (queue_scope.primary,),
    )
    assert (stage, attempt, error, retry) == (5, 0, None, None)
    if offset > 0:
        [topic_id] = topic_ids
        assert stored == [(topic_id, "timeline", "Verified a recovery.")]
        assert episode_topic == topic_id and lane_receipt == planned_lanes
    else:
        assert not topic_ids and episode_topic is None and not lane_receipt and not stored
