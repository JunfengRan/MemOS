"""Public white-box checks derived from the Add review and storage contracts."""

import os

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from stage_harness import (
    connect_live_stage,
    connect_stage_db,
    get_worker,
    poll_attachment,
    poll_row,
)
from stage_writer import EntryWriter


pytestmark = pytest.mark.skipif(
    os.environ.get("PROMEM_ADD_LAB") != "1", reason="set PROMEM_ADD_LAB=1 to run the Add lab"
)


@pytest.fixture
def live_stage():
    yield from connect_live_stage()


@pytest.fixture
def entry_writer():
    with connect_stage_db() as db:
        yield EntryWriter(db)


@pytest.mark.parametrize("stage", [1, 2, 3, 4])
def test_worker_saves_after_advancing_in_the_same_transaction(stage):
    """Storage confirmation §2 documents claim → run → advance → save → commit."""
    worker, job, db = get_worker(stage)

    worker.run_job(job)

    assert db.events == [
        ("run", stage),
        ("begin", False),
        ("advance", stage + 1),
        ("save", stage + 1),
        ("commit", stage + 1),
    ]
    assert db.committed == {"stage": stage + 1, "business_write": True}


def test_worker_lease_loss_discards_the_result_before_any_business_write():
    worker, job, db = get_worker(stage=2, failure="lease")

    worker.run_job(job)

    assert db.events == [("run", 2), ("begin", False), ("advance", 3), ("rollback", 2)]
    assert db.committed == {"stage": 2, "business_write": False}


def test_worker_save_failure_rolls_back_advance_and_records_error_after_rollback():
    worker, job, db = get_worker(stage=4, failure="save")

    worker.run_job(job)

    assert db.events == [
        ("run", 4),
        ("begin", False),
        ("advance", 5),
        ("save", 5),
        ("rollback", 4),
        ("fail", 4),
    ]
    assert db.committed == {"stage": 4, "business_write": False}
    assert db.error and "lab forced a write failure" in str(db.error)


def test_worker_run_failure_never_opens_a_write_transaction():
    worker, job, db = get_worker(stage=3, failure="run")

    worker.run_job(job)

    assert db.events == [("run", 3), ("fail", 3)]
    assert db.committed == {"stage": 3, "business_write": False}
    assert db.error and "lab forced a processing failure" in str(db.error)


def test_s0_orders_and_shares_raw_messages_but_creates_one_job_per_space(live_stage):
    """Review 01 to 04 and revised schema, messages/episodes/add_jobs."""
    lab = live_stage
    other_space = lab.create_space()
    session = f"lab-session-{uuid4().hex}"
    user_id = f"lab-user-{uuid4().hex}"
    task = f"lab-task-{uuid4().hex}"
    first = f"lab-msg-{uuid4().hex}"
    second = f"lab-msg-{uuid4().hex}"
    third = f"lab-msg-{uuid4().hex}"
    message = "  确认 👩‍💻 UTF-8 样本  "
    response = lab.add(
        [
            {
                "message_id": third,
                "role": "assistant",
                "content": "later despite first position",
                "chat_time": "2026-12-02T13:03:01Z",
            },
            {
                "message_id": first,
                "role": "user",
                "content": message,
                "chat_time": "2026-12-02T21:03:00,12345678+0800",
            },
            {
                "message_id": second,
                "role": "assistant",
                "content": "same instant as member message",
                "chat_time": "2026-12-02T13:03:00.123456Z",
            },
        ],
        task=task,
        session=session,
        user=user_id,
        spaces=[lab.space, other_space, lab.space],
        info={"related_id": "lab-agent"},
    )
    lab.require_accepted(response)

    rows = lab.messages(session)
    assert [row["message_seq"] for row in rows] == [1, 2, 3]
    assert [row["message_id"] for row in rows] == [first, second, third]
    assert rows[0]["chat_time"] == rows[1]["chat_time"]
    assert rows[0]["chat_time"].utcoffset() == timedelta(0)
    assert rows[0]["chat_time"].microsecond == 123456
    assert rows[0]["content"] == message
    assert [row["agent_id"] for row in rows] == ["lab-agent"] * 3
    jobs = lab.jobs(task)
    assert len(jobs) == 2
    assert {row["space_id"] for row in jobs} == {lab.space, other_space}
    assert {row["user_id"] for row in jobs} == {user_id}
    assert [(row["stage"], row["message_seq_start"], row["message_seq_end"]) for row in jobs] == [
        (0, 1, 3),
        (0, 1, 3),
    ]

    backfill = f"lab-msg-{uuid4().hex}"
    lab.require_accepted(
        lab.add(
            [
                {
                    "message_id": backfill,
                    "role": "user",
                    "content": "historical message",
                    "chat_time": "2026-12-01T08:00:00",
                }
            ],
            task=f"lab-task-{uuid4().hex}",
            session=session,
            user=user_id,
        )
    )
    rows = lab.messages(session)
    assert [(row["message_id"], row["message_seq"]) for row in rows] == [
        (first, 1),
        (second, 2),
        (third, 3),
        (backfill, 4),
    ]
    assert rows[-1]["chat_time"] < rows[0]["chat_time"]
    assert rows[-1]["chat_time"].isoformat() == "2026-12-01T00:00:00+00:00"


def test_s0_leaves_no_partial_write_when_one_space_is_from_another_project(live_stage):
    lab = live_stage
    task = f"lab-task-{uuid4().hex}"
    session = f"lab-session-{uuid4().hex}"
    foreign_space = lab.create_space(project=f"lab-foreign-{uuid4().hex}")

    response = lab.add(
        [{"role": "user", "content": "a cross-project write must not be accepted"}],
        task=task,
        session=session,
        spaces=[lab.space, foreign_space],
    )

    assert response.status_code == 422
    assert lab.messages(session) == []
    assert lab.jobs(task) == []
    assert lab.chunks(session) == []


def test_s0_public_search_recalls_exact_sources_before_episode_closes(live_stage):
    lab = live_stage
    task = f"lab-task-{uuid4().hex}"
    session = f"lab-session-{uuid4().hex}"
    other_space = lab.create_space()
    user_message = f"lab-msg-{uuid4().hex}"
    assistant_message = f"lab-msg-{uuid4().hex}"
    user_text = "请核对 quartzswitch。🐣\n继续查看原始记录。"
    assistant_text = "quartzswitch 的结果已记录。"
    response = lab.add(
        [
            {"message_id": user_message, "role": "user", "content": user_text},
            {"message_id": assistant_message, "role": "assistant", "content": assistant_text},
        ],
        task=task,
        session=session,
    )
    lab.require_accepted(response)
    assert any(row["status"] == "running" for row in response.json()["data"])

    def search_in(space):
        result = lab.client.post(
            "/product/search",
            json={
                "user_id": lab.user,
                "space_ids": [space],
                "include_memory_view": ["project"],
                "query": "quartzswitch",
            },
        )
        assert result.status_code == 200, result.text
        body = result.json()
        assert body["code"] == 200, body
        return body["data"]["project_mem"]

    project = search_in(lab.space)
    [job] = lab.jobs(task)
    assert job["stage"] == 0
    [chunk] = lab.chunks(session)
    assert [ref["message_id"] for ref in chunk["source_refs"]] == [user_message, assistant_message]
    assert project["topics"] == []
    assert {row["message_id"]: row["content"] for row in project["messages"]} == {
        user_message: user_text,
        assistant_message: assistant_text,
    }
    assert len(project["messages"]) == 2
    assert {row["conversation_id"] for row in project["messages"]} == {session}
    assert search_in(other_space)["messages"] == []


def test_public_get_memory_lists_only_the_selected_space(live_stage):
    lab = live_stage
    other_space = lab.create_space(project=f"lab-foreign-{uuid4().hex}")
    expected = {
        lab.space: [f"topic_{uuid4().hex}"],
        other_space: [f"topic_{uuid4().hex}" for _ in range(2)],
    }
    with lab.transaction() as cursor:
        cursor.executemany(
            """INSERT INTO project_memory.topics
                   (id, space_id, topic_name, topic_summary, topic_description,
                    first_chat_time, last_chat_time)
               VALUES (%s, %s, 'Space boundary', 'Synthetic topic', '', now(), now())""",
            [(topic_id, space) for space, topics in expected.items() for topic_id in topics],
        )

    for space, topics in expected.items():
        result = lab.client.post("/product/get_memory", json={"space_id": space})
        assert result.status_code == 200, result.text
        body = result.json()
        assert body["code"] == 200, body
        data = body["data"]
        assert data["total"] == len(topics)
        assert {row["id"] for row in data["topic_detail_list"]} == set(topics)
        assert {row["space_id"] for row in data["topic_detail_list"]} == {space}


def test_s0_indexes_exact_unicode_raw_slices_and_removes_only_closed_injection(live_stage):
    """Review 03/04 and revised schema, messages.content and message_chunks.source_refs."""
    lab = live_stage
    session = f"lab-session-{uuid4().hex}"
    message_id = f"lab-msg-{uuid4().hex}"
    expected = "始🐣e\u0301 末 <project_index>保留未闭合段\x1b[0m"
    lab.require_accepted(
        lab.add(
            [
                {
                    "message_id": message_id,
                    "role": "user",
                    "content": "始🐣<memos_context>移除内容</memos_context>e\u0301"
                    "<project_index>同样移除</project_index> 末 <project_index>保留未闭合段\x1b[0m",
                }
            ],
            task=f"lab-task-{uuid4().hex}",
            session=session,
        )
    )

    assert [row["content"] for row in lab.messages(session)] == [expected]
    chunks = lab.chunks(session)
    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk["chunk_kind"] == "dialog"
    assert chunk["content"] == expected
    assert chunk["message_seq_start"] == chunk["message_seq_end"] == 1
    assert chunk["source_refs"] == [
        {"message_id": message_id, "source_path": "/content", "start": 0, "end": len(expected)}
    ]
    assert chunk["token_count"] > 0


def test_s1_persists_one_turn_with_user_text_last_reply_and_distinct_tool_names(live_stage):
    """Review 06 and revised schema, turns.content and S1 turn write timing."""
    lab = live_stage
    task = f"lab-task-{uuid4().hex}"
    first = f"lab-msg-{uuid4().hex}"
    user_text = "请校验仪表盘的汇总 A007。"
    last_reply = "已验证所需列和汇总。"
    lab.require_accepted(
        lab.add(
            [
                {"message_id": first, "role": "user", "content": user_text},
                {"role": "system", "content": "system text saved only as original material"},
                {
                    "role": "assistant",
                    "content": "intermediate reply",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "read_file", "arguments": '{"path":"lab.csv"}'},
                        },
                        {
                            "id": "call_2",
                            "type": "function",
                            "function": {"name": "read_file", "arguments": '{"path":"next.csv"}'},
                        },
                    ],
                },
                {"role": "tool", "tool_call_id": "call_1", "content": "private tool output"},
                {"role": "assistant", "content": last_reply},
            ],
            task=task,
        )
    )

    session = f"task:{task}"
    poll_row(lab, task, lambda row: row["stage"] >= 2)
    rows = lab.messages(session)
    assert [row["role"] for row in rows] == ["user", "system", "assistant", "tool", "assistant"]
    turns = lab.turns(session)
    assert len(turns) == 1
    turn = turns[0]
    assert turn["turn_id"] == first
    assert turn["message_ids"] == [row["message_id"] for row in rows if row["role"] != "system"]
    assert turn["content"].splitlines() == [
        f"成员：{user_text}",
        f"Agent：{last_reply}",
        "工具：read_file",
    ]


def test_s2_skips_a_greeting_without_persisting_drafts_or_topics(live_stage):
    """Review 08 terminates a greetings-only episode without drafting."""
    lab = live_stage
    task = f"lab-task-{uuid4().hex}"
    lab.require_accepted(lab.add([{"role": "user", "content": "你好"}], task=task))

    job = poll_row(lab, task, lambda row: row["stage"] == 5 or row["outcome"] == "failed")

    assert job["stage"] == 5
    assert job["outcome"] == "skipped"
    assert job["drafts"] == []
    assert job["topic_ids"] == []
    assert job["topic_id"] is None
    assert job["episode_summary"] is None


def test_status_distinguishes_open_messages_from_a_completed_extract(live_stage):
    """Review 16 and the status wire examples in 项目记忆MemOS接口文档(评审版)."""
    lab = live_stage
    open_task = f"lab-task-{uuid4().hex}"
    closed_task = f"lab-task-{uuid4().hex}"
    greeting = [{"role": "user", "content": "你好"}]
    lab.require_accepted(lab.add(greeting, task=open_task, session=f"lab-session-{uuid4().hex}"))
    lab.require_accepted(lab.add(greeting, task=closed_task))
    poll_row(lab, closed_task, lambda row: row["stage"] == 5)

    open_status = lab.task_status(open_task)
    closed_status = lab.task_status(closed_task)

    assert open_status["status"] == closed_status["status"] == "completed"
    assert open_status["memory_views"]["project"]["open_episode_messages"] == 1
    assert closed_status["memory_views"]["project"]["open_episode_messages"] == 0
    assert closed_status["memory_views"]["project"]["memory_ids"] == []


def test_s0_parses_file_into_attachment_chunks_without_replacing_original_text(live_stage):
    """Review 04/05, use the lab provider's tiny deterministic plain-text file."""
    lab = live_stage
    session = f"lab-session-{uuid4().hex}"
    task = f"lab-task-{uuid4().hex}"
    original = "请保留独立的正文。"
    lab.require_accepted(lab.add_media(original, "attachment.txt", task=task, session=session))

    row, attachment = poll_attachment(lab, session, "done", wait_for_chunks=True)

    assert row["content"] == original
    assert attachment["part_index"] == 1
    parsed = attachment["text"]
    assert isinstance(parsed, str) and parsed.strip()
    chunks = [chunk for chunk in lab.chunks(session) if chunk["chunk_kind"] == "attachment"]
    assert chunks
    for chunk in chunks:
        assert chunk["message_seq_start"] == chunk["message_seq_end"] == 1
        quoted = []
        for ref in chunk["source_refs"]:
            assert ref["message_id"] == row["message_id"]
            assert ref["source_path"] == "/attachments/0/text"
            assert 0 <= ref["start"] < ref["end"] <= len(parsed)
            quoted.append(parsed[ref["start"] : ref["end"]])
        assert chunk["content"] == "".join(quoted)


def test_s0_failed_attachment_stops_at_three_attempts_and_leaves_original_text(live_stage):
    """Review 05, the provider has no route for a fresh missing file name."""
    lab = live_stage
    original = "文件不可用时保留这段原话。"
    session = f"lab-session-{uuid4().hex}"
    task = f"lab-task-{uuid4().hex}"
    lab.require_accepted(
        lab.add_media(original, f"missing-{uuid4().hex}.txt", task=task, session=session)
    )

    row, attachment = poll_attachment(lab, session, "failed")

    assert row["content"] == original
    assert attachment["attempt"] == 3
    assert attachment["error"]
    assert not attachment.get("text")
    assert not any(chunk["chunk_kind"] == "attachment" for chunk in lab.chunks(session))


@pytest.mark.parametrize(
    ("block", "expected_statuses"),
    [
        ({"type": "lab_unknown_content", "value": "must not enter raw text"}, []),
        (
            {"type": "input_audio", "input_audio": {"data": "AA==", "format": "wav"}},
            ["unsupported"],
        ),
    ],
)
def test_s0_ignores_unknown_blocks_and_marks_audio_unsupported(
    live_stage, block, expected_statuses
):
    """Review 02, preserve supported content in a mixed media message."""
    lab = live_stage
    session = f"lab-session-{uuid4().hex}"
    task = f"lab-task-{uuid4().hex}"
    original = "只保存支持的正文。"
    lab.require_accepted(
        lab.add(
            [{"role": "user", "content": [{"type": "text", "text": original}, block]}],
            task=task,
            session=session,
        )
    )

    [row] = lab.attachment_rows(session)

    assert row["content"] == original
    assert [item["status"] for item in row["attachments"]] == expected_statuses
    assert not any(chunk["chunk_kind"] == "attachment" for chunk in lab.chunks(session))


def test_s3_keeps_a_valid_unmatched_draft_staged_without_publishing_an_entry(live_stage):
    """Review 10 and 11, isolate S3 by writing the documented S2 handoff."""
    lab = live_stage
    task = f"lab-task-{uuid4().hex}"
    session = f"lab-session-{uuid4().hex}"
    message_id = f"lab-msg-{uuid4().hex}"
    quote = "验收台账的季度导出已完成。"
    lab.require_accepted(
        lab.add(
            [{"message_id": message_id, "role": "user", "content": quote}],
            task=task,
            session=session,
        )
    )
    lab.seed_verified_draft(task, session, quote)

    job = poll_row(lab, task, lambda row: row["stage"] == 5 or row["outcome"] == "failed")

    assert job["stage"] == 5
    assert job["outcome"] == "staged"
    assert [draft["content"] for draft in job["drafts"]] == [quote]
    assert job["topic_ids"] == []
    assert job["topic_id"] is None
    assert (
        lab.query("SELECT id FROM project_memory.project_entries WHERE space_id=%s", (lab.space,))
        == []
    )


def test_s4_writer_persists_current_history_and_conflict_rows_with_provenance(entry_writer):
    """Review 14/15 and revised project_entries, with the S4 entry-lanes writer."""
    writer = entry_writer
    before = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
    current = before + timedelta(hours=1)
    conflict = current + timedelta(hours=1)
    owner_quote = "用每周快照。"
    conflict_quote = "我选择每月快照。"
    writer.seed_decision("previous", before)
    decision = writer.models.Decision(
        id=writer.decision_id,
        content=owner_quote,
        chat_time=current,
        user_ids=["lab-current-owner"],
        version=1,
        extra={"sources": [{"message_id": "lab-current", "quote": owner_quote}]},
        history=[
            {
                "content": "previous",
                "chat_time": before,
                "user_ids": ["lab-former-owner"],
                "source": {"message_id": "lab-previous", "quote": "previous"},
                "change_source": {"message_id": "lab-current", "quote": owner_quote},
            }
        ],
        conflicts=[
            {
                "content": conflict_quote,
                "chat_time": conflict,
                "user_ids": ["lab-dissent"],
                "source": {"message_id": "lab-conflict", "quote": conflict_quote},
            }
        ],
    )

    writer.write(writer.change([decision]))

    current_row, history_row, conflict_row = writer.entries()
    assert current_row["id"] == writer.decision_id
    assert current_row["version"] == 2
    assert [row["status"] for row in (current_row, history_row, conflict_row)] == [0, 1, 2]
    assert [row["parent_decision_id"] for row in (history_row, conflict_row)] == [
        writer.decision_id
    ] * 2
    assert current_row["extra"]["sources"][0]["quote"] == owner_quote
    assert history_row["extra"]["source"]["message_id"] == "lab-previous"
    assert history_row["extra"]["change_source"]["message_id"] == "lab-current"
    assert conflict_row["extra"]["source"]["quote"] == conflict_quote
    assert {user for row in writer.entries() for user in row["user_ids"]} == {
        "lab-current-owner",
        "lab-former-owner",
        "lab-dissent",
    }


def test_s4_writer_replays_timeline_without_overwriting_and_unions_topic_metadata(entry_writer):
    """Review 15, no topic-level version gate and no version check for timeline."""
    writer = entry_writer
    earlier = datetime(2026, 12, 1, 6, tzinfo=timezone.utc)
    later = earlier + timedelta(hours=4)
    ident = f"lab-timeline-{uuid4().hex}"
    initial = writer.models.Timeline(id=ident, content="initial", chat_time=later, user_ids=[])
    replay = writer.models.Timeline(
        id=ident, content="must not overwrite", chat_time=earlier, user_ids=[]
    )

    writer.write(writer.change([initial], source_session="lab-later", last_chat_time=later))
    writer.write(writer.change([replay], source_session="lab-earlier", last_chat_time=earlier))

    [row] = writer.entries()
    assert (row["id"], row["content"], row["version"]) == (ident, "initial", 1)
    assert row["chat_time"] == later
    topic = writer.topic_row()
    assert set(topic["conversation_ids"]) == {"lab-later", "lab-earlier"}
    assert topic["last_chat_time"] == later
    assert topic["version"] == writer.topic_version


def test_s4_writer_rejects_an_outdated_decision_and_rolls_back_other_lanes(entry_writer):
    writer = entry_writer
    before = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
    later = before + timedelta(hours=1)
    writer.seed_decision("concurrent writer's conclusion", before, version=2)
    stale = writer.models.Decision(
        id=writer.decision_id,
        content="stale draft",
        chat_time=later,
        user_ids=["lab-user"],
        version=1,
    )
    timeline = writer.models.Timeline(
        id=f"lab-timeline-{uuid4().hex}", content="must roll back", chat_time=later, user_ids=[]
    )
    change = writer.change([stale, timeline])

    outcome = writer.write(change, expect_conflict=True)

    assert "version" in outcome.lower() or "conflict" in outcome.lower()
    [row] = writer.entries()
    assert (row["id"], row["content"], row["version"]) == (
        writer.decision_id,
        "concurrent writer's conclusion",
        2,
    )


@pytest.mark.skipif(
    os.environ.get("PROMEM_ADD_LAB_FAULT_PROVIDER") != "1",
    reason="requires the lab's deliberate model outage fixture",
)
def test_s2_provider_outage_uses_three_attempts_without_publishing(live_stage):
    """Review 08 retries the failed extraction, then exposes a terminal error."""
    lab = live_stage
    task = f"lab-task-{uuid4().hex}"
    lab.require_accepted(
        lab.add(
            [
                {
                    "role": "user",
                    "content": "确认采用单独的月度发票导出方案，按税率分组后校验。ADD_LAB_MODEL_UNAVAILABLE",
                }
            ],
            task=task,
        )
    )
    job = poll_row(lab, task, lambda row: row["outcome"] == "failed" or row["stage"] == 5)
    assert job["outcome"] == "failed"
    assert job["stage"] == 2
    assert job["drafts"] == []
    assert job["topic_ids"] == []
    assert job["error"]
    [state] = lab.query(
        "SELECT attempt FROM project_memory.add_jobs WHERE episode_id = %s",
        (job["episode_id"],),
    )
    assert state["attempt"] == 3
