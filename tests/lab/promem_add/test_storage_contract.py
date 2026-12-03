"""Probe PostgreSQL catalog and queue behavior against the Add storage specification."""

from datetime import timedelta
from typing import Any

import pytest

from storage_fixtures import (
    LAB_ENABLED,
    REFERENCE_TIME,
    Scope,
    connect,
    execute,
    expect_sqlstate,
    require_dsn,
    rows,
    seed_chunks,
    seed_episode,
    seed_job,
    seed_message,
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
from storage_spec import REMOVED_COLUMNS, REQUIRED_COLUMNS, REQUIRED_INDEXES


@pytest.mark.parametrize("value", [None, "", "  "])
def test_storage_configuration_requires_an_explicit_dsn(value: str | None) -> None:
    with pytest.raises(ValueError, match="PROMEM_ADD_LAB_DSN"):
        require_dsn(value)


@LAB_ENABLED
@pytest.mark.parametrize("table", REQUIRED_COLUMNS)
def test_candidate_table_columns(connection: Any, table: str) -> None:
    columns = rows(
        connection,
        """SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, a.attgenerated,
                  pg_get_expr(ad.adbin, ad.adrelid)
           FROM pg_attribute a
           JOIN pg_class c ON c.oid = a.attrelid
           JOIN pg_namespace n ON n.oid = c.relnamespace
           LEFT JOIN pg_attrdef ad ON ad.adrelid = c.oid AND ad.adnum = a.attnum
           WHERE n.nspname = 'project_memory' AND c.relname = %s
             AND a.attnum > 0 AND NOT a.attisdropped""",
        (table,),
    )
    assert columns, f"Candidate did not create project_memory.{table}"
    by_name = {name: (kind, required) for name, kind, required, _, _ in columns}
    assert {key: by_name.get(key) for key in REQUIRED_COLUMNS[table]} == REQUIRED_COLUMNS[table]
    assert not REMOVED_COLUMNS.get(table, set()).intersection(by_name)
    if "search_tsv" in REQUIRED_COLUMNS[table]:
        generated, expression = next((col[3], col[4]) for col in columns if col[0] == "search_tsv")
        assert generated == "s" and "project_memory.zh" in expression


@LAB_ENABLED
@pytest.mark.parametrize("table", REQUIRED_INDEXES)
def test_candidate_index_columns_and_methods(connection: Any, table: str) -> None:
    indexes = rows(
        connection,
        """SELECT am.amname, array_agg(a.attname ORDER BY k.position),
                  i.indisunique, pg_get_expr(i.indpred, i.indrelid),
                  pg_get_indexdef(i.indexrelid)
           FROM pg_index i
           JOIN pg_class t ON t.oid = i.indrelid
           JOIN pg_namespace n ON n.oid = t.relnamespace
           JOIN pg_class ix ON ix.oid = i.indexrelid
           JOIN pg_am am ON am.oid = ix.relam
           CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, position)
           LEFT JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
           WHERE n.nspname = 'project_memory' AND t.relname = %s AND i.indisvalid
             AND k.position <= i.indnkeyatts
           GROUP BY am.amname, i.indexrelid, i.indrelid, i.indisunique, i.indpred""",
        (table,),
    )
    signatures = {(method, tuple(keys)) for method, keys, *_ in indexes}
    assert set(REQUIRED_INDEXES[table]) <= signatures
    for method, keys, _, _, definition in indexes:
        if method == "hnsw" and keys == ["embedding"]:
            assert "vector_cosine_ops" in definition
    if table == "add_jobs":
        assert any(
            keys == ["space_id", "conversation_key"] and unique and predicate
            for _, keys, unique, predicate, _ in indexes
        ), "The one-open-episode index must be partial and unique"
        assert any(
            keys == ["stage", "accept_time", "episode_id"] and predicate
            for _, keys, _, predicate, _ in indexes
        ), "Stage claims require the partial queue index"


@LAB_ENABLED
def test_revised_relations_and_chinese_text_search(connection: Any) -> None:
    assert rows(
        connection,
        """SELECT to_regclass('project_memory.domains'),
                  to_regclass('project_memory.add_episode_events')""",
    ) == [(None, None)]
    assert rows(
        connection,
        """SELECT parser.prsname FROM pg_ts_config cfg
           JOIN pg_ts_parser parser ON parser.oid = cfg.cfgparser
           JOIN pg_namespace ns ON ns.oid = cfg.cfgnamespace
           WHERE ns.nspname = 'project_memory' AND cfg.cfgname = 'zh'""",
    ) == [("zhparser",)]


@LAB_ENABLED
def test_message_identity_sequences_and_default_attachment_shape(
    connection: Any, scope: Scope
) -> None:
    seed_message(connection, scope, "message_1", 1)
    seed_message(connection, scope, "message_1", 1, project=f"other_{scope.project}")
    with expect_sqlstate(connection, "23505"):
        seed_message(connection, scope, "message_1", 2)
    with expect_sqlstate(connection, "23505"):
        seed_message(connection, scope, "message_2", 1)
    seed_message(connection, scope, "message_2", 2)
    assert rows(
        connection,
        """SELECT message_seq, attachments FROM project_memory.messages
           WHERE project_id = %s ORDER BY message_seq""",
        (scope.project,),
    ) == [(1, []), (2, [])]
    with expect_sqlstate(connection, "23514"):
        execute(
            connection,
            "UPDATE project_memory.messages SET attachments = '{}'::jsonb WHERE project_id = %s",
            (scope.project,),
        )


@LAB_ENABLED
def test_episode_exclusion_has_inclusive_end_and_space_scope(connection: Any, scope: Scope) -> None:
    seed_episode(connection, scope, "initial", 1, 5)
    with expect_sqlstate(connection, "23P01"):
        seed_episode(connection, scope, "end-overlap", 5, 8)
    with expect_sqlstate(connection, "23514"):
        seed_episode(connection, scope, "reverse", 10, 9)
    seed_episode(connection, scope, "adjacent", 6, 8)
    seed_episode(connection, scope, "same-range-other-space", 1, 5, space=scope.secondary)
    seed_episode(
        connection,
        scope,
        "same-range-other-conversation",
        1,
        5,
        conversation=f"other_{scope.conversation}",
    )


@LAB_ENABLED
def test_open_job_uniqueness_stage_events_and_episode_cascade(
    connection: Any, scope: Scope
) -> None:
    first = seed_episode(connection, scope, "first", 1, 1)
    successor = seed_episode(connection, scope, "next", 2, 2, previous=first)
    other_space = seed_episode(connection, scope, "other-space", 1, 1, space=scope.secondary)
    seed_job(connection, scope, first, 0)
    with expect_sqlstate(connection, "23505"):
        seed_job(connection, scope, successor, 0)
    seed_job(connection, scope, other_space, 0)
    seed_job(connection, scope, successor, 1)
    assert rows(
        connection,
        "SELECT stage_events FROM project_memory.add_jobs WHERE episode_id = %s",
        (first,),
    ) == [([],)]
    with expect_sqlstate(connection, "23514"):
        execute(
            connection,
            "UPDATE project_memory.add_jobs SET stage_events = '{}'::jsonb WHERE episode_id = %s",
            (first,),
        )
    execute(connection, "DELETE FROM project_memory.episodes WHERE id = %s", (first,))
    assert (
        rows(
            connection,
            "SELECT episode_id FROM project_memory.add_jobs WHERE episode_id = %s",
            (first,),
        )
        == []
    )
    for table, identifier in (("episodes", "id"), ("add_jobs", "episode_id")):
        assert rows(
            connection,
            f"SELECT previous_episode_id FROM project_memory.{table} WHERE {identifier} = %s",
            (successor,),
        ) == [(None,)]


def insert_topic(connection: Any, topic_id: str, space_id: str) -> None:
    execute(
        connection,
        """INSERT INTO project_memory.topics
           (id, space_id, topic_name, topic_summary, topic_description,
            first_chat_time, last_chat_time)
           VALUES (%s, %s, 'Lab topic', 'Synthetic', 'Fixture', %s, %s)""",
        (topic_id, space_id, REFERENCE_TIME, REFERENCE_TIME),
    )


def insert_entry(
    connection: Any,
    topic: str,
    space: str,
    label: str,
    status: int,
    parent: str | None = None,
    entry_type: str = "decision",
) -> None:
    execute(
        connection,
        """INSERT INTO project_memory.project_entries
           (id, topic_id, space_id, entry_type, status, parent_decision_id, content, chat_time)
           VALUES (%s, %s, %s, %s, %s, %s, 'Synthetic decision', %s)""",
        (label, topic, space, entry_type, status, parent, REFERENCE_TIME),
    )


@LAB_ENABLED
def test_decision_children_share_topic_and_cascade(connection: Any, scope: Scope) -> None:
    topic = f"topic_{scope.primary}"
    other_topic = f"topic_{scope.secondary}"
    parent = f"decision_{scope.project}"
    insert_topic(connection, topic, scope.primary)
    insert_topic(connection, other_topic, scope.secondary)
    insert_entry(connection, topic, scope.primary, parent, 0)
    insert_entry(connection, topic, scope.primary, f"{parent}_archived", 1, parent)
    insert_entry(connection, topic, scope.primary, f"{parent}_conflict", 2, parent)
    with expect_sqlstate(connection, "23503"):
        insert_entry(connection, other_topic, scope.secondary, f"{parent}_other_topic", 1, parent)
    with expect_sqlstate(connection, "23503"):
        insert_entry(connection, topic, scope.secondary, f"{parent}_other_space", 0)
    with expect_sqlstate(connection, "23514"):
        insert_entry(connection, topic, scope.primary, f"{parent}_orphan", 1)
    with expect_sqlstate(connection, "23514"):
        insert_entry(
            connection, topic, scope.primary, f"{parent}_invalid_conflict", 2, None, "timeline"
        )
    execute(connection, "DELETE FROM project_memory.project_entries WHERE id = %s", (parent,))
    assert (
        rows(
            connection,
            "SELECT id FROM project_memory.project_entries WHERE topic_id = %s",
            (topic,),
        )
        == []
    )


@LAB_ENABLED
def test_turn_foreign_key_cascades_raw_message_delete(connection: Any, scope: Scope) -> None:
    seed_message(connection, scope, "message_1", 1)
    execute(
        connection,
        """INSERT INTO project_memory.turns
           (project_id, conversation_key, turn_id, message_ids, content)
           VALUES (%s, %s, 'message_1', ARRAY['message_1'], 'Fixture')""",
        (scope.project, scope.conversation),
    )
    execute(
        connection, "DELETE FROM project_memory.messages WHERE project_id = %s", (scope.project,)
    )
    assert (
        rows(
            connection,
            "SELECT turn_id FROM project_memory.turns WHERE project_id = %s",
            (scope.project,),
        )
        == []
    )


@LAB_ENABLED
def test_chunks_can_span_messages_but_must_have_valid_ranges(connection: Any, scope: Scope) -> None:
    seed_message(connection, scope, "message_1", 1)
    seed_message(connection, scope, "message_2", 2)
    seed_chunks(connection, scope, [(1, 2)])
    for change in ("message_seq_end = 0", "source_refs = '{}'::jsonb", "embed_status = 'invalid'"):
        with expect_sqlstate(connection, "23514"):
            execute(
                connection,
                f"UPDATE project_memory.message_chunks SET {change} WHERE project_id = %s",
                (scope.project,),
            )
    assert rows(
        connection,
        """SELECT message_seq_start, message_seq_end, embed_status
           FROM project_memory.message_chunks WHERE project_id = %s""",
        (scope.project,),
    ) == [(1, 2, "pending")]


@LAB_ENABLED
@pytest.mark.parametrize("stage", [1, 2, 3, 4])
def test_stage_claim_order_and_cross_space_independence(
    connection: Any, store: Any, queue_scope: Scope, stage: int
) -> None:
    head = seed_episode(connection, queue_scope, "head", 1, 1)
    tail = seed_episode(connection, queue_scope, "tail", 2, 2, previous=head)
    other = seed_episode(connection, queue_scope, "other", 1, 1, space=queue_scope.secondary)
    seed_job(connection, queue_scope, head, stage)
    seed_job(
        connection, queue_scope, tail, stage, accepted_at=REFERENCE_TIME + timedelta(seconds=1)
    )
    seed_job(
        connection, queue_scope, other, stage, accepted_at=REFERENCE_TIME + timedelta(seconds=2)
    )
    connection.commit()

    lease = timedelta(minutes=2)
    first = store.claim_job(stage, lease)
    second = store.claim_job(stage, lease)
    assert first.episode_id == head
    assert second.episode_id == (tail if stage == 2 else other)
    if stage == 2:
        assert store.claim_job(stage, lease).episode_id == other
    else:
        assert store.claim_job(stage, lease) is None
        with store.transaction(snapshot=False) as tx:
            store.advance_job(tx, first, stage + 1)
        assert store.claim_job(stage, lease).episode_id == tail


@LAB_ENABLED
def test_claim_skips_a_locked_row_and_expired_lease_fences_old_owner(
    dsn: str, connection: Any, store: Any, queue_scope: Scope
) -> None:
    locked = seed_episode(connection, queue_scope, "locked", 1, 1)
    available = seed_episode(connection, queue_scope, "available", 2, 2)
    seed_job(connection, queue_scope, locked, 2)
    seed_job(
        connection, queue_scope, available, 2, accepted_at=REFERENCE_TIME + timedelta(seconds=1)
    )
    connection.commit()
    lock_conn = connect(dsn)
    lease = timedelta(minutes=2)
    try:
        rows(
            lock_conn,
            "SELECT episode_id FROM project_memory.add_jobs WHERE episode_id = %s FOR UPDATE",
            (locked,),
        )
        old = store.claim_job(2, lease)
        assert old.episode_id == available
        execute(
            connection,
            "UPDATE project_memory.add_jobs SET lease_until = now() - interval '1 second' WHERE episode_id = %s",
            (available,),
        )
        connection.commit()
        fresh = store.claim_job(2, lease)
        assert fresh.episode_id == available and fresh.lease_token != old.lease_token
        with pytest.raises(Exception) as lost, store.transaction(snapshot=False) as tx:
            store.advance_job(tx, old, 3)
        assert type(lost.value).__name__ == "LeaseLostError"
        with pytest.raises(Exception) as lost:
            store.fail_job(old, {"type": "RuntimeError", "message": "stale worker"})
        assert type(lost.value).__name__ == "LeaseLostError"
        with store.transaction(snapshot=False) as tx:
            store.advance_job(tx, fresh, 3)
        assert rows(
            connection,
            """SELECT stage, attempt, lease_token, lease_until
               FROM project_memory.add_jobs WHERE episode_id = %s""",
            (available,),
        ) == [(3, 0, None, None)]
    finally:
        lock_conn.close()


@LAB_ENABLED
def test_queue_failure_retry_limit_and_advance_reset(
    connection: Any, store: Any, queue_scope: Scope
) -> None:
    episode = seed_episode(connection, queue_scope, "retry", 1, 1)
    seed_job(connection, queue_scope, episode, 1)
    connection.commit()
    lease = timedelta(minutes=2)
    error = {"type": "RuntimeError", "message": "synthetic stage failure"}
    store.fail_job(store.claim_job(1, lease), error)
    with store.transaction(snapshot=False) as tx:
        store.advance_job(tx, store.claim_job(1, lease), 2)
    assert rows(
        connection,
        """SELECT stage, attempt, error, lease_token FROM project_memory.add_jobs
           WHERE episode_id = %s""",
        (episode,),
    ) == [(2, 0, None, None)]
    for count in range(1, 4):
        claimed = store.claim_job(2, lease)
        assert claimed is not None and claimed.episode_id == episode
        store.fail_job(claimed, error)
        expected_outcome = "failed" if count == 3 else "pending"
        assert rows(
            connection,
            """SELECT attempt, outcome, error, lease_token, lease_until, next_retry_time
               FROM project_memory.add_jobs WHERE episode_id = %s""",
            (episode,),
        ) == [(count, expected_outcome, error, None, None, None)]
    assert store.claim_job(2, lease) is None


@LAB_ENABLED
def test_timer_and_explicit_close_are_due_and_scope_sensitive(
    connection: Any, store: Any, queue_scope: Scope
) -> None:
    due = seed_episode(connection, queue_scope, "due", 1, 2)
    future = seed_episode(connection, queue_scope, "future", 1, 1, space=queue_scope.secondary)
    other = seed_episode(
        connection,
        queue_scope,
        "other",
        1,
        1,
        space=queue_scope.secondary,
        conversation=f"other_{queue_scope.conversation}",
    )
    seed_job(connection, queue_scope, due, 0, close_due=REFERENCE_TIME)
    seed_job(connection, queue_scope, future, 0, close_due=REFERENCE_TIME + timedelta(days=70000))
    seed_job(connection, queue_scope, other, 0)
    connection.commit()

    assert store.close_due_episodes(limit=1) == [due]
    assert store.close_open_episodes(queue_scope.secondary, queue_scope.conversation) == [future]
    assert rows(
        connection,
        """SELECT episode_id, stage, close_due_time FROM project_memory.add_jobs
           WHERE project_id = %s ORDER BY episode_id""",
        (queue_scope.project,),
    ) == sorted([(due, 1, None), (future, 1, None), (other, 0, None)])


@LAB_ENABLED
def test_reads_preserve_episode_input_order_and_episode_message_sequence(
    connection: Any, store: Any, queue_scope: Scope
) -> None:
    first = seed_episode(connection, queue_scope, "one", 1, 2)
    second = seed_episode(connection, queue_scope, "two", 3, 3, previous=first)
    seed_message(connection, queue_scope, "message_2", 2)
    seed_message(connection, queue_scope, "message_1", 1)
    seed_message(connection, queue_scope, "message_3", 3)
    seed_message(connection, queue_scope, "other_tenant", 1, project=f"other_{queue_scope.project}")
    seed_job(connection, queue_scope, second, 2, accepted_at=REFERENCE_TIME + timedelta(seconds=2))
    seed_job(connection, queue_scope, first, 2)
    connection.commit()
    try:
        found = store.get_episodes([second, "missing_episode", first, second])
        assert [item.id for item in found] == [second, first]
        messages = store.list_episode_messages(first)
        assert [item.message_id for item in messages] == ["message_1", "message_2"]
        assert [job.episode_id for job in store.get_task_jobs(queue_scope.task)] == [first, second]
        with store.transaction(snapshot=False) as tx:
            store.update_episode(tx, first, "Synthetic summary", [0.1] * 1024)
        assert rows(
            connection,
            """SELECT episode_summary, vector_dims(embedding) FROM project_memory.episodes
               WHERE id = %s""",
            (first,),
        ) == [("Synthetic summary", 1024)]
        with store.transaction(snapshot=False) as tx:
            store.update_episode(tx, first, None, None)
        assert rows(
            connection,
            "SELECT episode_summary, embedding FROM project_memory.episodes WHERE id = %s",
            (first,),
        ) == [(None, None)]
    finally:
        execute(
            connection,
            "DELETE FROM project_memory.messages WHERE project_id = %s",
            (f"other_{queue_scope.project}",),
        )
        connection.commit()


@LAB_ENABLED
def test_split_splices_the_chain_and_moves_new_episode_to_extract(
    connection: Any, store: Any, queue_scope: Scope
) -> None:
    first = seed_episode(connection, queue_scope, "before-split", 1, 3)
    next_episode = seed_episode(connection, queue_scope, "successor", 4, 4, previous=first)
    seed_job(connection, queue_scope, first, 1)
    seed_job(
        connection, queue_scope, next_episode, 1, accepted_at=REFERENCE_TIME + timedelta(seconds=1)
    )
    for seq in range(1, 5):
        seed_message(connection, queue_scope, f"message_{seq}", seq)
    connection.commit()

    claimed = store.claim_job(1, timedelta(minutes=2))
    assert claimed.episode_id == first
    (old,) = store.get_episodes([first])
    new_id = f"episode_{queue_scope.project}_split"
    head = old.model_copy(update={"message_seq_end": 1})
    child = old.model_copy(
        update={"id": new_id, "message_seq_start": 2, "previous_episode_id": first}
    )
    child_job = claimed.model_copy(
        update={
            "episode_id": new_id,
            "previous_episode_id": first,
            "stage": 2,
            "lease_token": None,
            "lease_until": None,
        }
    )
    with store.transaction(snapshot=False) as tx:
        store.advance_job(tx, claimed, 2)
        store.split_episode(tx, head, [child], [child_job])

    assert rows(
        connection,
        """SELECT e.id, e.message_seq_start, e.message_seq_end, e.previous_episode_id,
                  j.previous_episode_id, j.stage, j.task_ids
           FROM project_memory.episodes e JOIN project_memory.add_jobs j ON j.episode_id = e.id
           WHERE e.space_id = %s ORDER BY e.message_seq_start""",
        (queue_scope.primary,),
    ) == [
        (first, 1, 1, None, None, 2, [queue_scope.task]),
        (new_id, 2, 3, first, first, 2, [queue_scope.task]),
        (next_episode, 4, 4, new_id, new_id, 1, [queue_scope.task]),
    ]


@LAB_ENABLED
def test_turn_upsert_requires_complete_membership_and_can_clear_embedding(
    connection: Any, store: Any, queue_scope: Scope
) -> None:
    from memos.project_dbs.item import Turn

    for seq in range(1, 4):
        seed_message(connection, queue_scope, f"message_{seq}", seq)
    connection.commit()
    turn = Turn(
        project_id=queue_scope.project,
        conversation_key=queue_scope.conversation,
        turn_id="message_1",
        message_ids=["message_1", "message_2"],
        content="Synthetic original turn",
        embedding=[0.5] * 1024,
    )
    with store.transaction(snapshot=False) as tx:
        store.upsert_turns(tx, [turn])
        store.upsert_turns(
            tx, [turn.model_copy(update={"message_ids": ["message_1"], "content": "incomplete"})]
        )
    query = """SELECT message_ids, content, vector_dims(embedding) FROM project_memory.turns
               WHERE project_id = %s AND conversation_key = %s AND turn_id = 'message_1'"""
    params = (queue_scope.project, queue_scope.conversation)
    assert rows(connection, query, params) == [
        (["message_1", "message_2"], "Synthetic original turn", 1024)
    ]
    extended = turn.model_copy(
        update={
            "message_ids": ["message_1", "message_2", "message_3"],
            "content": "Synthetic extended turn",
            "embedding": None,
        }
    )
    with store.transaction(snapshot=False) as tx:
        store.upsert_turns(tx, [extended])
    assert rows(connection, query, params) == [
        (["message_1", "message_2", "message_3"], "Synthetic extended turn", None)
    ]


@LAB_ENABLED
def test_delete_messages_and_covering_chunks_share_transaction(
    connection: Any, store: Any, queue_scope: Scope
) -> None:
    for seq in range(1, 4):
        seed_message(connection, queue_scope, f"message_{seq}", seq)
    seed_chunks(connection, queue_scope, [(1, 2), (3, 3)])
    connection.commit()
    message_query = """SELECT message_seq FROM project_memory.messages WHERE project_id = %s
                       ORDER BY message_seq"""
    chunk_query = """SELECT chunk_seq FROM project_memory.message_chunks WHERE project_id = %s
                     ORDER BY chunk_seq"""
    params = (queue_scope.project,)

    class RollbackProbeError(Exception):
        """Force rollback after the store executes both dependent deletes."""

    try:
        with pytest.raises(RollbackProbeError), store.transaction(snapshot=False) as tx:
            assert (
                store.delete_messages(
                    tx, queue_scope.project, queue_scope.conversation, ["message_2"]
                )
                == 1
            )
            raise RollbackProbeError
        assert rows(connection, message_query, params) == [(1,), (2,), (3,)]
        assert rows(connection, chunk_query, params) == [(1,), (2,)]
        with store.transaction(snapshot=False) as tx:
            assert (
                store.delete_messages(
                    tx, queue_scope.project, queue_scope.conversation, ["message_2"]
                )
                == 1
            )
        assert rows(connection, message_query, params) == [(1,), (3,)]
        assert rows(connection, chunk_query, params) == [(2,)]
    finally:
        connection.rollback()
        execute(
            connection, "DELETE FROM project_memory.message_chunks WHERE project_id = %s", params
        )
        connection.commit()
