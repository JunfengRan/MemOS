"""Acceptance, raw-row and S1 checks against the December 4 Add review."""

from __future__ import annotations

import json
import os

from datetime import datetime, timedelta, timezone
from itertools import pairwise
from time import monotonic, sleep
from unittest.mock import Mock
from uuid import uuid4

import pytest

from stage_harness import connect_live_stage


pytestmark = pytest.mark.skipif(
    os.getenv("PROMEM_ADD_LAB") != "1", reason="set PROMEM_ADD_LAB=1 to run the Add lab"
)


def ident(prefix):
    return f"{prefix}-{uuid4().hex}"


@pytest.fixture
def lab():
    if not os.environ.get("PROMEM_ADD_LAB_BASE_URL") or not os.environ.get("PROMEM_ADD_LAB_DSN"):
        pytest.fail("Acceptance probes require a live candidate and its isolated PostgreSQL DSN")
    yield from connect_live_stage()


def post(lab, task, **overrides):
    return lab.client.post(
        "/product/add",
        json={
            "user_id": lab.user,
            "task_id": task,
            "session_id": task,
            "space_ids": [lab.space],
            "allow_memory_view": ["project"],
            "messages": [{"role": "user", "content": "Review fixture checks the cache."}],
            **overrides,
        },
    )


def jobs(lab, task):
    return lab.query(
        """SELECT e.id, e.conversation_key, e.space_id, e.message_seq_start,
                  e.message_seq_end, e.previous_episode_id, e.first_chat_time, e.last_chat_time,
                  j.stage, j.close_due_time, j.accept_time, j.organize_result,
                  j.stage_events
           FROM project_memory.add_jobs j JOIN project_memory.episodes e ON e.id=j.episode_id
           WHERE j.project_id=%s AND j.task_ids @> ARRAY[%s]
           ORDER BY e.space_id, e.message_seq_start""",
        (lab.project, task),
    )


def rows(lab, session):
    return [
        row["raw"]
        for row in lab.query(
            """SELECT to_jsonb(m) AS raw FROM project_memory.messages m
               WHERE m.project_id=%s AND m.conversation_key=%s
               ORDER BY m.message_seq, (to_jsonb(m)->>'chunk_seq')::int""",
            (lab.project, session),
        )
    ]


def require_raw_rows(values):
    assert values, "accepted input produced no database rows"
    expected = {
        "id",
        "message_id",
        "message_seq",
        "turn_seq",
        "chunk_seq",
        "chunk_kind",
        "source_path",
        "source_start",
        "source_end",
        "embedding",
        "embed_status",
        "turn_embedding",
        "turn_embed_status",
        "attachment",
    }
    assert not (missing := expected - values[0].keys()), f"messages row layout misses {missing}"
    return values


def assert_running(lab, response, task):
    lab.require_accepted(response)
    assert any(item.get("status") == "running" and item.get("task_id") == task
               for item in response.json()["data"]), response.json()  # fmt: skip


def assert_rejected(lab, response, task, expected_status, expected_reason=None):
    assert response.status_code == expected_status, response.text
    body = response.json()
    assert body["code"] == expected_status, body
    if expected_reason is not None:
        assert body.get("reason") == expected_reason, body
    assert jobs(lab, task) == []
    assert rows(lab, task) == []


def test_project_plugin_disabled(monkeypatch):
    from memos.api.handlers import project_view
    from memos.api.product_models import APIADDRequest
    from memos.plugins.hook_defs import H
    from memos.plugins.hooks import _hooks

    monkeypatch.delitem(_hooks, H.PROJECT_MEMORY_ACCEPT, raising=False)
    request = APIADDRequest.model_validate(
        {"user_id": "lab", "allow_memory_view": ["project"], "space_ids": ["space"]}
    )
    with pytest.raises(project_view.ProjectHTTPError) as raised:
        project_view.require_plugin_or_400(request)
    assert (raised.value.status_code, raised.value.reason) == (400, "PROJECT_MEMORY_DISABLED")


def test_personal_only_add_bypasses_project_plugin(monkeypatch):
    from memos.api.handlers.add_handler import AddHandler
    from memos.api.handlers.base_handler import HandlerDependencies
    from memos.api.product_models import APIADDRequest
    from memos.plugins.hook_defs import H
    from memos.plugins.hooks import _hooks

    provider = Mock()
    monkeypatch.setitem(_hooks, H.PROJECT_MEMORY_ACCEPT, [provider])
    monkeypatch.delitem(_hooks, "add.intercept", raising=False)
    monkeypatch.delitem(_hooks, "add.after", raising=False)
    component = Mock()
    handler = AddHandler(
        HandlerDependencies(
            naive_mem_cube=component,
            mem_reader=component,
            mem_scheduler=component,
            feedback_server=component,
        )
    )
    cube = Mock()
    cube.add_memories.return_value = [{"event": "ADD"}]
    monkeypatch.setattr(handler, "_build_cube_view", Mock(return_value=cube))
    request = APIADDRequest.model_validate(
        {"user_id": "lab", "messages": [{"role": "user", "content": "Personal only."}]}
    )

    handler.handle_add_memories(request)

    provider.assert_not_called()
    cube.add_memories.assert_called_once()


@pytest.mark.parametrize("field", ["memory_content", "doc_path"])
def test_personal_fields_are_noop_for_project(lab, field):
    task = ident("project-noop")
    response = post(lab, task, messages=None, **{field: "just-personal.txt"})
    lab.require_accepted(response)
    assert any(item.get("status") == "completed" for item in response.json()["data"])
    assert jobs(lab, task) == [] and rows(lab, task) == []


@pytest.mark.parametrize(
    ("case", "status", "reason"),
    [
        pytest.param("none", 422, "SCOPE_REQUIRED", id="no-spaces"),
        pytest.param("empty", 422, "SCOPE_REQUIRED", id="empty-spaces"),
        pytest.param("over", 422, "INVALID_PARAM", id="twenty-one-spaces"),
        pytest.param("unknown", 404, "SPACE_NOT_FOUND", id="unknown-space"),
        pytest.param("mixed", 422, "INVALID_PARAM", id="mixed-projects"),
        pytest.param("reserved", 422, "INVALID_PARAM", id="reserved-session"),
        pytest.param("no-user", 422, "SCOPE_REQUIRED", id="no-user"),
    ],
)
def test_scope_validation_is_atomic(lab, case, status, reason):
    task = ident("bad-scope")
    values = {
        "none": lambda: {"space_ids": None},
        "empty": lambda: {"space_ids": []},
        "over": lambda: {"space_ids": [ident("space") for _ in range(21)]},
        "unknown": lambda: {"space_ids": [lab.space, ident("space")]},
        "mixed": lambda: {"space_ids": [lab.space, lab.create_space(ident("other-project"))]},
        "reserved": lambda: {"session_id": f"task:{task}"},
        "no-user": lambda: {"user_id": ""},
    }[case]()
    assert_rejected(lab, post(lab, task, **values), task, status, reason)
    if case == "reserved":
        assert rows(lab, f"task:{task}") == []


@pytest.mark.parametrize(
    ("mode", "async_mode", "selected"),
    [
        pytest.param("fine", "async", "scalar", id="scalar-async"),
        pytest.param("fast", "sync", "deduplicate", id="dedupe-sync"),
        pytest.param("fine", "sync", "maximum", id="twenty-spaces"),
    ],
)
def test_space_selection_and_fixed_async_dispatch(lab, mode, async_mode, selected):
    task = ident("space-admission")
    if selected == "scalar":
        spaces, expected = lab.space, {lab.space}
    elif selected == "deduplicate":
        other = lab.create_space()
        spaces, expected = [lab.space, other, lab.space], {lab.space, other}
    else:
        spaces = [lab.space] + [lab.create_space() for _ in range(19)]
        expected = set(spaces)
    assert_running(
        lab,
        post(
            lab,
            task,
            space_ids=spaces,
            async_mode=async_mode,
            mode=mode,
            info={"related_id": "agent"},
        ),
        task,
    )
    assert [(row["agent_id"], row["message_seq"]) for row in rows(lab, task)] == [("agent", 1)]
    receipt = jobs(lab, task)
    assert len(receipt) == len(expected)
    assert {job["space_id"] for job in receipt} == expected
    assert all(job["stage"] == 0 for job in receipt)
    assert all(job["organize_result"]["task_ranges"][task] == [1, 1] for job in receipt)


@pytest.mark.parametrize(
    "session", [None, "", "default_session"], ids=["missing", "empty", "default"]
)
def test_isolated_session_closes_the_episode(lab, session):
    task = ident("no-session")
    assert_running(lab, post(lab, task, session_id=session), task)
    [job] = jobs(lab, task)
    assert job["conversation_key"] == f"task:{task}" and job["stage"] in {1, 2, 3, 4, 5}
    assert job["previous_episode_id"] is None
    assert [row["message_seq"] for row in rows(lab, f"task:{task}")] == [1]


def call(arguments="{}", **changes):
    return {
        "id": "call-review",
        "type": "function",
        "function": {"name": "trace_cache", "arguments": arguments},
        **changes,
    }


@pytest.mark.parametrize(
    ("messages", "status"),
    [
        pytest.param([], 422, id="empty-array"),
        pytest.param("plain string", 422, id="not-array"),
        pytest.param([{"role": "developer", "content": "No"}], 422, id="unknown-role"),
        pytest.param([{"role": "system", "content": "Only system"}], 422, id="system-only"),
        pytest.param([{"role": "user", "content": ""}], 422, id="no-content"),
        pytest.param([{"role": "user", "content": [{"type": "unknown"}]}], 422, id="unknown-only"),
        pytest.param([{"role": "tool", "content": "result"}], 422, id="tool-call-id"),
        pytest.param(
            [{"role": "assistant", "tool_calls": [call(None)]}], 422, id="tool-argument-type"
        ),
        pytest.param(
            [{"role": "assistant", "tool_calls": [call(function={"arguments": "{}"})]}],
            422,
            id="tool-name",
        ),
        pytest.param(
            [{"role": "assistant", "tool_calls": [call(id="")]}], 422, id="blank-invocation-id"
        ),
        pytest.param(
            [{"role": "user", "content": "valid body", "id": "   ", "message_id": "   "}],
            409,
            id="blank-message-id",
        ),
        pytest.param(
            [{"role": "user", "content": "valid", "id": "twice", "message_id": "twice"}] * 2,
            409,
            id="duplicate-message-id",
        ),
        pytest.param(
            [{"role": "user", "content": "valid", "chat_time": "昨天"}], 422, id="relative-time"
        ),
        pytest.param(
            [{"role": "user", "content": "valid", "chat_time": "2026-12-04"}], 422, id="date-only"
        ),
        pytest.param(
            [{"role": "user", "content": "valid", "chat_time": "17:00:00"}], 422, id="time-only"
        ),
        pytest.param(
            [{"role": "user", "content": "valid", "chat_time": "2026-12-04T17:12"}],
            422,
            id="missing-seconds",
        ),
        pytest.param(
            [{"role": "user", "content": "valid", "chat_time": "2026-12-04T17:12:60Z"}],
            422,
            id="leap-second",
        ),
    ],
)
def test_invalid_messages_do_not_leave_writes(lab, messages, status):
    task = ident("invalid-message")
    assert_rejected(lab, post(lab, task, messages=messages), task, status)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("2026-12-04T09:00:00.1Z", "2026-12-04T09:00:00.100000+00:00", id="z-millis"),
        pytest.param(
            "2026-12-04 17:00:00.123456+08:00", "2026-12-04T09:00:00.123456+00:00", id="micros"
        ),
        pytest.param(
            "2026-12-04T17:00:00,123456789+0800", "2026-12-04T09:00:00.123456+00:00", id="truncate"
        ),
        pytest.param(
            "2026-12-04T04:00:00-05:00", "2026-12-04T09:00:00+00:00", id="negative-offset"
        ),
        pytest.param("2026-12-04T17:00:00", "2026-12-04T09:00:00+00:00", id="deployment-zone"),
        pytest.param(None, None, id="acceptance-clock"),
    ],
)
def test_chat_time_normalizes_to_utc(lab, value, expected):
    task = ident("timestamp")
    message = {"role": "user", "content": "Record my calibration."}
    if value is not None:
        message["chat_time"] = value
    assert_running(lab, post(lab, task, messages=[message]), task)
    [row] = lab.messages(task)
    [receipt] = jobs(lab, task)
    assert row["chat_time"] == (
        datetime.fromisoformat(expected) if expected else receipt["accept_time"]
    )


def test_explicit_and_generated_message_identifiers(lab):
    task = ident("identity")
    fixed_id = ident("client-assigned")
    assert_running(
        lab,
        post(
            lab,
            task,
            messages=[
                {"role": "user", "id": fixed_id, "content": "Caller identity."},
                {"role": "assistant", "content": "Server identity."},
            ],
        ),
        task,
    )
    first, second = lab.messages(task)
    assert first["message_id"] == fixed_id and second["message_id"]
    assert second["message_id"] != fixed_id


def test_messages_catalog_uses_one_table_and_two_vector_indexes(lab):
    catalog = lab.query(
        """SELECT a.attname, format_type(a.atttypid, a.atttypmod) AS kind, a.attgenerated
           FROM pg_attribute a WHERE a.attrelid='project_memory.messages'::regclass
                 AND a.attnum>0 AND NOT a.attisdropped""",
        (),
    )
    columns = {row["attname"]: row for row in catalog}
    assert columns.keys() == {
        "id",
        "project_id",
        "conversation_key",
        "message_id",
        "message_seq",
        "turn_seq",
        "chunk_seq",
        "role",
        "agent_id",
        "tool_name",
        "tool_call_id",
        "chunk_kind",
        "prefix",
        "source_path",
        "source_start",
        "source_end",
        "content",
        "token_count",
        "attachment",
        "embedding",
        "embed_status",
        "embed_attempt",
        "turn_embedding",
        "turn_embed_status",
        "turn_embed_attempt",
        "chat_time",
        "accept_time",
        "task_id",
        "search_tsv",
        "create_time",
        "update_time",
    }
    assert columns["embedding"]["kind"] == columns["turn_embedding"]["kind"] == "vector(1024)"
    assert columns["search_tsv"]["attgenerated"] == "s"
    [relations] = lab.query(
        """SELECT to_regclass('project_memory.message_chunks') AS chunks,
                  to_regclass('project_memory.turns') AS turns,
                  (SELECT array_agg(indexdef) FROM pg_indexes
                   WHERE schemaname='project_memory' AND tablename='messages') AS indexes""",
        (),
    )
    assert relations["chunks"] is None and relations["turns"] is None
    indexes = " ".join(relations["indexes"]).lower()
    for clause in (
        "using hnsw (embedding vector_cosine_ops)",
        "using hnsw (turn_embedding vector_cosine_ops)",
        "using gin (search_tsv)",
        "(project_id, conversation_key, message_seq, chunk_seq)",
        "(project_id, conversation_key, message_id, source_path, source_start)",
        "(project_id, conversation_key, turn_seq)",
        "create unique index",
    ):
        assert clause in indexes, clause


def test_acceptance_turns_are_role_split_with_holes_and_request_fences(lab):
    session = ident("turn-scope")
    first_task, second_task = ident("batch1"), ident("batch2")
    ids = {
        name: ident(name)
        for name in ("system", "first", "reply", "empty", "second", "tail", "third")
    }

    def message(name, role, content, time):
        return {
            "role": role,
            "message_id": ids[name],
            "content": content,
            "chat_time": f"2026-12-04T09:00:{time:02}Z",
        }

    first = [
        message("second", "user", "Independent work.", 5),
        message("system", "system", "Scope instructions only.", 1),
        message("first", "user", "Cache settings.", 2),
        message("reply", "assistant", "I saved the first option.", 3),
        message("empty", "user", "<memos_context>discard</memos_context>", 4),
    ]
    second = [
        message("tail", "assistant", "This must not join the first request.", 0),
        message("third", "user", "Start later independent work.", 6),
    ]
    assert_running(lab, post(lab, first_task, session_id=session, messages=first), first_task)
    assert_running(lab, post(lab, second_task, session_id=session, messages=second), second_task)
    actual = require_raw_rows(rows(lab, session))
    assert [(row["message_id"], row["message_seq"], row["turn_seq"]) for row in actual] == [
        (ids[name], message_seq, turn_seq)
        for name, message_seq, turn_seq in (
            ("first", 2, 1),
            ("reply", 3, 1),
            ("second", 5, 2),
            ("tail", 6, 3),
            ("third", 7, 4),
        )
    ]
    assert [row["chunk_seq"] for row in actual] == [1, 2, 3, 4, 5]
    assert actual[0]["turn_embedding"] == actual[1]["turn_embedding"] is not None
    assert actual[3]["turn_embedding"] != actual[1]["turn_embedding"]
    [open_job] = jobs(lab, second_task)
    [episode] = lab.query(
        "SELECT to_jsonb(e) AS row FROM project_memory.episodes e WHERE id=%s", (open_job["id"],)
    )
    assert "content" in episode["row"] and episode["row"]["content"] is None
    assert episode["row"]["episode_summary"] is None


def test_distinct_add_jobs_append_repeated_source_ids(lab):
    session, source_id = ident("repeat-conversation"), ident("repeat-source")
    messages = [{"role": "user", "message_id": source_id, "content": "An intentional repeat."}]
    for _ in range(2):
        task = ident("repeat-task")
        assert_running(lab, post(lab, task, session_id=session, messages=messages), task)
    values = rows(lab, session)
    assert [(row["message_id"], row["message_seq"]) for row in values] == [
        (source_id, 1),
        (source_id, 2),
    ]


def test_equal_chat_times_preserve_upload_order(lab):
    task = ident("tie-order")
    messages = [
        {"message_id": name, "role": role, "content": name, "chat_time": "2026-12-04T09:00:00Z"}
        for name, role in [("member", "user"), ("second", "assistant"), ("first", "assistant")]
    ]
    assert_running(lab, post(lab, task, messages=messages), task)
    assert [row["message_id"] for row in lab.messages(task)] == ["member", "second", "first"]


def test_rollback_on_a_deferred_commit_failure(lab):
    task = ident("rollback-at-commit")
    suffix = uuid4().hex[:12]
    trigger = f"review_reject_{suffix}"
    # Deferrable trigger raises only at commit, after the candidate has attempted all inserts.
    from psycopg2 import sql

    with lab.conn.cursor() as cur:
        cur.execute(
            sql.SQL("""
            CREATE FUNCTION project_memory.{name}() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF {task} = ANY(NEW.task_ids) THEN
                    RAISE EXCEPTION 'review fixture aborts transaction at commit' USING ERRCODE='40001';
                END IF;
                RETURN NULL;
            END;
            $$;
            CREATE CONSTRAINT TRIGGER {name} AFTER INSERT ON project_memory.add_jobs
            DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
            EXECUTE FUNCTION project_memory.{name}();
        """).format(name=sql.Identifier(trigger), task=sql.Literal(task))
        )
    try:
        response = post(lab, task)
        assert_rejected(lab, response, task, 503, "STORE_UNAVAILABLE")
        assert (
            lab.query(
                "SELECT id FROM project_memory.episodes WHERE space_id=%s AND conversation_key=%s",
                (lab.space, task),
            )
            == []
        )
    finally:
        with lab.conn.cursor() as cur:
            cur.execute(
                sql.SQL("""
                DROP TRIGGER {name} ON project_memory.add_jobs;
                DROP FUNCTION project_memory.{name}();
            """).format(name=sql.Identifier(trigger))
            )


def assert_exact_slices(values, original):
    for row in values:
        start, end = row["source_start"], row["source_end"]
        assert 0 <= start <= end <= len(original)
        assert row["content"] == original[start:end]


def test_dialog_and_tool_fields_have_independent_source_rows(lab):
    task = ident("source-rows")
    original = "先核对 🐣\x1b[31m\n第二句。"
    arguments = '{"path":"src/cache.py","command":"audit","extra":"𠮷"}'
    note = "<experience_note>仍保留经验标签</experience_note>"
    messages = [
        {
            "role": "user",
            "message_id": "member",
            "content": [
                {"type": "text", "text": "先核对 🐣\x1b[31m"},
                {"type": "unknown-type", "skip": "never stored"},
                {"type": "text", "text": "<memos_context>removed</memos_context>第二句。"},
            ],
        },
        {
            "role": "assistant",
            "message_id": "agent",
            "content": f"{note}<project_index>open tag",
            "tool_calls": [
                call(arguments.replace('"audit"', '"audit<project_index>hide</project_index>"'))
            ],
        },
        {
            "role": "tool",
            "message_id": "result",
            "tool_call_id": "call-review",
            "content": "Tool OK.",
        },
    ]
    assert_running(lab, post(lab, task, messages=messages), task)
    actual = require_raw_rows(rows(lab, task))
    by_source = {(row["message_id"], row["source_path"]): row for row in actual}
    assert len(actual) == 4
    fields = {
        ("member", "/content"): original,
        ("agent", "/content"): f"{note}<project_index>open tag",
        ("agent", "/tool_calls/0/function/arguments"): arguments,
        ("result", "/content"): "Tool OK.",
    }
    for key, content in fields.items():
        assert_exact_slices([by_source[key]], content)
        assert by_source[key]["content"] == content
    tool = by_source[("agent", "/tool_calls/0/function/arguments")]
    assert tool["embed_status"] == "skipped" and tool["embedding"] is None
    assert tool["chunk_kind"] == "tool" and tool["tool_name"] == "trace_cache"
    result = by_source[("result", "/content")]
    assert result["chunk_kind"] == "tool" and result["tool_call_id"] == "call-review"
    assert all(word in result["prefix"] for word in ("trace_cache", "src/cache.py", "audit"))
    assert len({row["turn_embedding"] for row in actual}) == 1
    assert actual[0]["turn_embedding"] is not None


def test_long_dialog_chunks_keep_overlapping_original_slices(lab):
    task = ident("dialog-overlap")
    content = "\n\n".join(
        f"Paragraph {i}: " + "cache stats memory sample release review " * 30 for i in range(40)
    )
    assert_running(lab, post(lab, task, messages=[{"role": "user", "content": content}]), task)
    chunks = require_raw_rows(rows(lab, task))
    assert len(chunks) > 1 and {chunk["chunk_kind"] for chunk in chunks} == {"dialog"}
    assert_exact_slices(chunks, content)
    assert chunks[0]["source_start"] == 0 and chunks[-1]["source_end"] == len(content)
    for left, right in pairwise(chunks):
        assert (
            left["source_start"] < right["source_start"] < left["source_end"] < right["source_end"]
        )
        assert (left["source_end"] - right["source_start"]) / len(left["content"]) < 0.25


def test_long_log_embeds_edges_and_error_windows_only(lab):
    task = ident("long-log")
    body = [
        f"Execution {i}: sample cache metrics trace normal staging result status.\n"
        for i in range(2500)
    ]
    body[1250] = "ERROR: Review fixture marks this middle window.\n"
    content = "".join(body)
    assert_running(
        lab,
        post(
            lab,
            task,
            messages=[
                {"role": "user", "content": "Check long output."},
                {"role": "assistant", "tool_calls": [call()]},
                {"role": "tool", "content": content, "tool_call_id": "call-review"},
            ],
        ),
        task,
    )
    chunks = [
        row
        for row in require_raw_rows(rows(lab, task))
        if row["role"] == "tool" and row["source_path"] == "/content"
    ]
    assert len(chunks) >= 4
    assert_exact_slices(chunks, content)
    assert chunks[0]["embed_status"] == chunks[-1]["embed_status"] == "done"
    assert any("ERROR:" in row["content"] for row in chunks[1:-1])
    assert any("ERROR:" not in row["content"] for row in chunks[1:-1])
    for row in chunks[1:-1]:
        status = "done" if "ERROR:" in row["content"] else "skipped"
        assert row["embed_status"] == status
        assert (row["embedding"] is not None) == (status == "done")


def test_diff_chunks_do_not_join_different_files(lab):
    task = ident("code-files")
    part = "+" + "changed code value " * 145 + "\n"
    content = "".join(
        f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
        "@@ -1 +1 @@\n-old\n" + part + "@@ -40 +40 @@\n-old\n" + part
        for path in ("src/alpha.py", "src/beta.py")
    )
    assert_running(
        lab,
        post(
            lab,
            task,
            messages=[
                {"role": "user", "content": f"Inspect the proposed changes.\n```diff\n{content}```"}
            ],
        ),
        task,
    )
    original = f"Inspect the proposed changes.\n```diff\n{content}```"
    chunks = [row for row in require_raw_rows(rows(lab, task)) if row["chunk_kind"] == "code"]
    assert len(chunks) >= 2
    assert_exact_slices(chunks, original)
    assert any("src/alpha.py" in row["prefix"] for row in chunks)
    assert any("src/beta.py" in row["prefix"] for row in chunks)
    assert all(
        not ("src/alpha.py" in row["content"] and "src/beta.py" in row["content"]) for row in chunks
    )


def test_embedding_outage_leaves_committed_lexical_rows(lab):
    task = ident("embedding-outage")
    query = "ADD_LAB_EMBED_UNAVAILABLE"
    assert_running(
        lab,
        post(lab, task, messages=[{"role": "user", "content": f"Backup {query} must survive."}]),
        task,
    )
    [message] = require_raw_rows(rows(lab, task))
    assert message["embedding"] is None and message["turn_embedding"] is None
    assert message["embed_status"] in {"pending", "failed"}
    assert message["turn_embed_status"] in {"pending", "failed"}
    [match] = lab.query(
        """SELECT message_id FROM project_memory.messages WHERE project_id=%s AND conversation_key=%s
           AND search_tsv @@ plainto_tsquery('project_memory.zh', %s)""",
        (lab.project, task, query),
    )
    assert match["message_id"] == message["message_id"]
    assert jobs(lab, task)[0]["stage"] == 0


def file_part(data=None, name="review.md", **fields):
    file = {"filename": name, **fields}
    if data is not None:
        file["file_data"] = data
    return {"type": "file", "file": file}


def media_rows(lab, session):
    values = require_raw_rows(rows(lab, session))
    return [row for row in values if row["chunk_kind"] == "attachment"]


def wait_media(lab, session, status, *, minimum=1):
    deadline = monotonic() + 18
    while True:
        values = media_rows(lab, session)
        if len(values) >= minimum and all(row["attachment"]["status"] == status for row in values):
            return values
        if monotonic() >= deadline or any(
            row["attachment"]["status"] == "failed" for row in values
        ):
            pytest.fail(f"Expected {minimum} attachment rows in {status}; observed {values!r}")
        sleep(0.1)


def media_url(path):
    return os.getenv("PROMEM_ADD_LAB_MEDIA_URL", "http://provider:8080").rstrip("/") + "/" + path


def test_attachment_placeholder_is_accepted_before_remote_parser(lab):
    task = ident("attachment-pending")
    original = "Index my attachment."
    assert_running(
        lab,
        post(
            lab,
            task,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": original},
                        file_part(media_url("review-delayed-file.md")),
                    ],
                }
            ],
        ),
        task,
    )
    [pending] = media_rows(lab, task)
    assert pending["attachment"]["status"] == "pending"
    assert pending["content"] == "" and pending["source_start"] == pending["source_end"] == 0
    [done] = wait_media(lab, task, "done")
    assert done["id"] == pending["id"] and done["content"].strip()
    [dialog] = [row for row in rows(lab, task) if row["chunk_kind"] == "dialog"]
    assert dialog["content"] == original and dialog["turn_embedding"] == done["turn_embedding"]


@pytest.mark.parametrize(
    ("part", "status"),
    [
        pytest.param(
            file_part("# Report\nUse the nearby namespace."), "done", id="gateway-markdown"
        ),
        pytest.param(file_part(file_id="remote-file"), "unsupported", id="file-id"),
        pytest.param(
            file_part("data:application/pdf;base64,YQ=="), "unsupported", id="base64-file"
        ),
        pytest.param(
            {"type": "image_url", "image_url": {"url": "relative.png"}},
            "unsupported",
            id="local-image",
        ),
        pytest.param(
            {"type": "input_audio", "input_audio": {"data": "AA==", "format": "wav"}},
            "unsupported",
            id="input-audio",
        ),
    ],
)
def test_inline_and_unsupported_attachments_are_distinguished(lab, part, status):
    task = ident("attachment-shape")
    assert_running(lab, post(lab, task, messages=[{"role": "user", "content": [part]}]), task)
    [row] = media_rows(lab, task)
    assert row["attachment"]["status"] == status
    assert (row["embedding"] is None and row["content"] == "") == (status == "unsupported")
    assert row["attachment"].get("text") is None
    if status == "done":
        assert row["source_path"] == "/attachments/0/text"
        assert_exact_slices([row], part["file"]["file_data"])


@pytest.mark.parametrize("address", ["remote", "data"])
def test_vision_description_is_one_source_row(lab, address):
    task = ident("image-source")
    url = (
        media_url("image.png")
        if address == "remote"
        else (
            "data:image/png;base64,"
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
        )
    )
    assert_running(
        lab,
        post(
            lab,
            task,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Identify the shape from the image."},
                        {"type": "image_url", "image_url": {"url": url}},
                    ],
                }
            ],
        ),
        task,
    )
    [image] = wait_media(lab, task, "done")
    assert image["attachment"]["type"] == "image"
    assert image["source_path"] == "/attachments/1/text" and image["content"].strip()


def test_markdown_attachments_split_and_copy_turn_vector(lab):
    task = ident("long-file")
    assert_running(
        lab,
        post(
            lab,
            task,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Index the document headings."},
                        file_part(media_url("review-long-file.md")),
                    ],
                }
            ],
        ),
        task,
    )
    values = wait_media(lab, task, "done", minimum=2)
    [dialog] = [row for row in rows(lab, task) if row["chunk_kind"] == "dialog"]
    assert dialog["turn_embedding"] is not None
    assert all(row["turn_embedding"] == dialog["turn_embedding"] for row in values)
    assert {row["source_path"] for row in values} == {"/attachments/1/text"}
    assert all(row["source_end"] - row["source_start"] == len(row["content"]) for row in values)
    assert sum(row["content"].count("| metric | value |") for row in values) == 1
    assert any(
        all(marker in row["content"] for marker in ("| metric | value |", "| cache | on |"))
        for row in values
    )
    assert any(
        all(marker in row["content"] for marker in ("```python", "result = 42", "```"))
        for row in values
    )


def test_attachment_stops_after_three_failed_parses(lab):
    task = ident("failed-file")
    assert_running(
        lab,
        post(
            lab,
            task,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Try without changing my words."},
                        file_part(media_url(f"{task}.md")),
                    ],
                }
            ],
        ),
        task,
    )
    [failure] = wait_media(lab, task, "failed")
    assert failure["attachment"]["attempt"] == 3 and failure["attachment"]["error"]
    assert failure["content"] == ""


@pytest.mark.parametrize(
    ("count", "size", "closes"),
    [
        pytest.param(7, 32, False, id="seven-turns"),
        pytest.param(8, 32, True, id="eight-turns"),
        pytest.param(1, 23999, False, id="under-raw-limit"),
        pytest.param(1, 24000, True, id="at-raw-limit"),
    ],
)
def test_acceptance_closes_at_turn_and_raw_character_thresholds(lab, count, size, closes):
    task = ident("close-threshold")
    messages = [{"role": "user", "content": ("x" * size)} for _ in range(count)]
    assert_running(lab, post(lab, task, messages=messages), task)
    [receipt] = jobs(lab, task)
    assert bool(receipt["stage"]) == closes
    assert (receipt["message_seq_start"], receipt["message_seq_end"]) == (1, count)
    assert (receipt["close_due_time"] is None) == closes


def test_tool_arguments_contribute_to_close_boundary(lab):
    task = ident("tool-size-contributes")
    arguments = json.dumps({"command": "x" * 24000})
    assert_running(
        lab,
        post(
            lab,
            task,
            messages=[
                {"role": "user", "content": "Check task inputs."},
                {"role": "assistant", "tool_calls": [call(arguments)]},
            ],
        ),
        task,
    )
    [receipt] = jobs(lab, task)
    assert receipt["stage"] in {1, 2, 3, 4, 5}


def test_interleaved_space_ends_the_previous_episode(lab):
    session = ident("interleaved")
    first, irrelevant, third = [ident("alternating") for _ in range(3)]
    other_space = lab.create_space()
    for task, space in [(first, lab.space), (irrelevant, other_space), (third, lab.space)]:
        assert_running(lab, post(lab, task, session_id=session, space_ids=[space]), task)
    [old] = jobs(lab, first)
    [new] = jobs(lab, third)
    assert old["stage"] in {1, 2, 3, 4, 5} and new["stage"] == 0
    assert old["message_seq_end"] == 1 and new["message_seq_start"] == 3
    assert new["previous_episode_id"] == old["id"]


@pytest.mark.parametrize(("elapsed", "delay"), [(0, 900), (600, 900), (1200, 600)])
def test_close_due_uses_earlier_idle_and_max_wait(elapsed, delay):
    from memos.project_memory.add_boundary import CloseRules

    accepted = datetime(2026, 12, 4, tzinfo=timezone.utc)
    now = accepted + timedelta(seconds=elapsed)
    rules = CloseRules()
    assert rules.close_due(accepted, now) == now + timedelta(seconds=delay)
    assert rules.due_reason(accepted, rules.close_due(accepted, now), now) is None
