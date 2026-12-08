"""New-review conformance cases driven entirely through the public service."""

import os

from datetime import datetime

import pytest

from http_driver import HTTPJudge, identifier


pytestmark = pytest.mark.skipif(
    os.getenv("PROMEM_ADD_LAB_HTTP_ONLY") != "1", reason="Run inside the isolated HTTP judge"
)


@pytest.fixture
def judge():
    return HTTPJudge(os.environ["PROMEM_ADD_LAB_BASE_URL"])


def user(text: str, **fields) -> dict:
    return {"role": "user", "content": text, **fields}


@pytest.mark.parametrize(
    ("changes", "remove", "expected"),
    [
        pytest.param({}, "user_id", 422, id="missing-user"),
        pytest.param({"user_id": ""}, None, 422, id="empty-user"),
        pytest.param({}, "space_ids", 422, id="missing-spaces"),
        pytest.param({"space_ids": None}, None, 422, id="null-spaces"),
        pytest.param({"space_ids": []}, None, 422, id="empty-spaces"),
        pytest.param({"space_ids": [""]}, None, 422, id="blank-space"),
        pytest.param({"space_ids": [None]}, None, 422, id="null-member"),
        pytest.param({"space_ids": [f"excess-{n}" for n in range(21)]}, None, 422, id="too-many"),
        pytest.param({"space_ids": "missing-space"}, None, 404, id="unknown-space"),
        pytest.param({"session_id": "task:reserved"}, None, 422, id="reserved-session"),
    ],
)
def test_add_rejects_bad_scope_or_session(judge, changes, remove, expected):
    space = judge.space()
    payload = judge.add_payload(space, [user("scopechecktoken")], **changes)
    if remove:
        payload.pop(remove)
    status, body = judge.request("add", payload)
    assert status == expected, body
    assert judge.request(f"scheduler/status?task_id={payload['task_id']}")[0] == 404
    assert judge.search(space, "scopechecktoken")["messages"] == []


def test_add_writes_all_requested_spaces_once_and_search_excludes_others(judge):
    selected = [judge.space(), judge.space()]
    outside = (judge.space(), judge.space(identifier("other-project-")))
    marker = "sharedinspectionneedle"
    message_id = identifier("review-message-")
    payload = judge.add_payload(
        [*selected, selected[0]],
        [user(f"Source {marker} stays visible.", message_id=message_id)],
        async_mode="sync",
        mode="fine",
    )
    judge.add(payload)
    for space in selected:
        [hit] = judge.search(space, marker)["messages"]
        assert hit["message_id"] == message_id and marker in hit["content"]
    for space in outside:
        assert judge.search(space, marker)["messages"] == []


@pytest.mark.parametrize("field", ["status", "open-count", "completed-at"])
def test_open_episode_status_projection(judge, field):
    task = judge.add(judge.add_payload(judge.space(), [user("Open episode audit.")]))
    status = judge.status(task)
    if field == "status":
        assert status["status"] == "completed"
    elif field == "open-count":
        assert status["memory_views"]["project"]["open_episode_messages"] == 1
    else:
        assert status["memory_views"]["project"]["metrics"]["completed_at"] is None


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        pytest.param("missing", 404, id="mixed-missing"),
        pytest.param("foreign", 422, id="cross-project"),
    ],
)
def test_mixed_invalid_space_is_atomic(judge, kind, expected):
    own = judge.space()
    other = (
        judge.space(identifier("other-project-")) if kind == "foreign" else identifier("missing-")
    )
    payload = judge.add_payload([own, other], [user("atomicwriteneedle")])
    status, response = judge.request("add", payload)
    assert status == expected, response
    assert judge.search(own, "atomicwriteneedle")["messages"] == []
    assert judge.request(f"scheduler/status?task_id={payload['task_id']}")[0] == 404


@pytest.mark.parametrize(
    ("messages", "expected"),
    [
        pytest.param([], 422, id="empty"),
        pytest.param("no role messages", 422, id="string"),
        pytest.param([{"role": "unsupported", "content": "bad"}], 422, id="bad-role"),
        pytest.param([{"role": "system", "content": "ignored"}], 422, id="system-only"),
        pytest.param([user("")], 422, id="missing-content"),
        pytest.param([user([{"type": "unknown_content"}])], 422, id="all-unsupported-parts"),
        pytest.param([{"role": "tool", "content": "call missing"}], 422, id="missing-tool-id"),
        pytest.param(
            [user("first", message_id="one"), user("second", message_id="one")],
            409,
            id="duplicate-id",
        ),
        pytest.param([user("one", message_id=" ")], 409, id="blank-id"),
    ],
)
def test_invalid_messages_do_not_create_task(judge, messages, expected):
    payload = judge.add_payload(judge.space(), messages)
    status, body = judge.request("add", payload)
    assert status == expected, body
    assert judge.request(f"scheduler/status?task_id={payload['task_id']}")[0] == 404


@pytest.mark.parametrize(
    "chat_time",
    [
        pytest.param("昨天", id="relative"),
        pytest.param("2026-01-02", id="date-only"),
        pytest.param("10:00:00", id="time-only"),
        pytest.param("2026-01-02T10:00Z", id="missing-seconds"),
        pytest.param("2026-01-02T10:00:60Z", id="leap-second"),
        pytest.param("2026-01-02T10:00:00+08:60", id="bad-offset"),
    ],
)
def test_invalid_last_date_leaves_no_partial_source(judge, chat_time):
    space = judge.space()
    payload = judge.add_payload(
        space, [user("partialrollbackneedle"), user("time", chat_time=chat_time)]
    )
    status, body = judge.request("add", payload)
    assert status == 422, body
    assert judge.search(space, "partialrollbackneedle")["messages"] == []


@pytest.mark.parametrize(
    "chat_time",
    [
        pytest.param(None, id="missing"),
        pytest.param("2026-01-02T10:00:00.1Z", id="rfc-z"),
        pytest.param("2026-01-02 10:00:00,123456789+0800", id="comma-compact"),
        pytest.param("2026-01-02T10:00:00+08:00", id="colon-offset"),
        pytest.param("2026-01-02T10:00:00", id="deployment-zone"),
    ],
)
def test_valid_times_keep_raw_text_recallable(judge, chat_time):
    space = judge.space()
    message = user("时间 evidenceclockneedle")
    if chat_time is not None:
        message["chat_time"] = chat_time
    judge.add(judge.add_payload(space, [message]))
    assert any(
        "evidenceclockneedle" in hit["content"]
        for hit in judge.search(space, "evidenceclockneedle")["messages"]
    )


@pytest.mark.parametrize(
    "session",
    [
        pytest.param("", id="empty"),
        pytest.param("default_session", id="default"),
        pytest.param(None, id="omitted"),
    ],
)
def test_absent_session_closes_and_completes(judge, session):
    space = judge.space()
    payload = judge.add_payload(space, [user("你好")], session_id=session)
    if session is None:
        payload.pop("session_id")
    task = judge.add(payload)
    terminal = judge.wait_terminal(task)
    assert terminal["status"] == "completed"
    project = terminal["memory_views"]["project"]
    assert (project.get("open_episode_messages"), project.get("memory_ids")) == (0, [])


@pytest.mark.parametrize("state", ["running", "completed"])
def test_task_status_of_closed_episode(judge, state):
    payload = judge.add_payload(
        judge.space(), [user("ADD_LAB_REVIEW_SLOW_MODEL report audit")], session_id=None
    )
    task = judge.add(payload)
    status = judge.status(task) if state == "running" else judge.wait_terminal(task)
    assert status["status"] == state


def test_task_status_unknown_and_missing_are_distinct(judge):
    assert judge.request("scheduler/status?task_id=unknown-review-task")[0] == 404
    assert judge.request("scheduler/status")[0] == 422


@pytest.mark.parametrize("check", ["before-close", "after-close", "terminal-siblings"])
def test_eighth_user_turn_closes_an_open_episode(judge, check):
    space = judge.space()
    session = identifier("capacity-session-")
    seven = judge.add(
        judge.add_payload(space, [user("你好") for _ in range(7)], session_id=session)
    )
    if check == "before-close":
        assert judge.status(seven)["memory_views"]["project"]["open_episode_messages"] == 7
        return
    eighth = judge.add(
        judge.add_payload(
            space, [user("ADD_LAB_REVIEW_SLOW_MODEL report audit")], session_id=session
        )
    )
    active = judge.status(eighth)["status"]
    statuses = [judge.wait_terminal(task) for task in (seven, eighth)]
    if check == "terminal-siblings":
        assert (active, [status["status"] for status in statuses]) == (
            "running",
            ["completed", "completed"],
        )
    else:
        assert [
            status["memory_views"]["project"].get("open_episode_messages") for status in statuses
        ] == [0, 0]


def test_character_budget_can_close_before_eight_turns(judge):
    payload = judge.add_payload(judge.space(), [user("字" * 24_000)])
    task = judge.add(payload)
    terminal = judge.wait_terminal(task)
    assert terminal["status"] == "completed"
    assert terminal["memory_views"]["project"]["open_episode_messages"] == 0


@pytest.mark.parametrize("check", ["failed-receipt", "raw-access"])
def test_provider_outage_reaches_failed_and_keeps_original(judge, check):
    space = judge.space()
    task = judge.add(
        judge.add_payload(
            space, [user("ADD_LAB_MODEL_UNAVAILABLE recoveryneedle")], session_id=None
        )
    )
    terminal = judge.wait_terminal(task, timeout=60)
    if check == "raw-access":
        assert any(
            "recoveryneedle" in hit["content"]
            for hit in judge.search(space, "recoveryneedle")["messages"]
        )
    else:
        assert terminal["status"] == "failed"
        project = terminal["memory_views"]["project"]
        assert project["memory_ids"] == [] and project["open_episode_messages"] == 0
        assert project["error"]["message"]
        metrics = project["metrics"]
        assert metrics["accepted_at"] <= metrics["closed_at"] <= metrics["completed_at"]
        assert judge.status(task, user_id=judge.user) == terminal


def test_no_role_personal_source_leaves_no_project_task(judge):
    payload = judge.add_payload(judge.space(), None, memory_content="personal only")
    payload.pop("messages")
    task = judge.add(payload, expected="completed")
    assert judge.request(f"scheduler/status?task_id={task}")[0] == 404


def test_identical_delivery_may_return_one_or_two_source_rows(judge):
    space = judge.space()
    session_id = identifier("repeat-conversation-")
    marker = "identicaldeliveryneedle"
    original = user(marker, message_id=identifier("repeat-message-"))
    for _ in range(2):
        judge.add(judge.add_payload(space, [original], session_id=session_id))

    rows = judge.search(space, marker)["messages"]
    assert sum(marker in hit["content"] for hit in rows) in (1, 2)

    distinct = "nextdeliveryneedle"
    judge.add(
        judge.add_payload(
            space,
            [user(distinct, message_id=identifier("distinct-message-"))],
            session_id=session_id,
        )
    )
    assert any(distinct in hit["content"] for hit in judge.search(space, distinct)["messages"])


def test_exact_unicode_text_before_episode_closes_and_injection_is_hidden(judge):
    space = judge.space()
    raw = "逐字 🐾 𠮷 preserveunicodeneedle\ntext"
    parts = [
        {
            "type": "text",
            "text": "逐字 🐾 <memos_context>hiddencontext</memos_context>𠮷 preserveunicodeneedle",
        },
        {"type": "unknown_future", "content": "invisiblefuture"},
        {"type": "text", "text": "text"},
    ]
    payload = judge.add_payload(space, [user(parts)])
    judge.add(payload)
    result = judge.search(space, "preserveunicodeneedle")
    assert result["topics"] == []
    [source] = result["messages"]
    assert source["content"] == raw and source["conversation_id"] == payload["session_id"]
    assert judge.search(space, "hiddencontext")["messages"] == []


def test_fulltext_source_survives_embedding_outage(judge):
    space = judge.space()
    marker = "ADD_LAB_EMBED_UNAVAILABLE"
    judge.add(judge.add_payload(space, [user(f"Indexed despite embedding outage {marker}.")]))
    assert any(marker in hit["content"] for hit in judge.search(space, marker)["messages"])


@pytest.mark.parametrize(
    ("block", "query"),
    [
        pytest.param(
            {
                "type": "file",
                "file": {"filename": "inline.md", "file_data": "inlineattachmentneedle"},
            },
            "inlineattachmentneedle",
            id="inline-file",
        ),
        pytest.param(
            {
                "type": "file",
                "file": {
                    "filename": "attachment.txt",
                    "file_data": "http://provider:8080/attachment.txt",
                },
            },
            "Synthetic note",
            id="download-file",
        ),
        pytest.param(
            {"type": "image_url", "image_url": {"url": "http://provider:8080/image.png"}},
            "reviewimageproof",
            id="vision-image",
        ),
    ],
)
def test_attachment_text_becomes_searchable_in_open_episode(judge, block, query):
    space = judge.space()
    judge.add(
        judge.add_payload(
            space, [user([{"type": "text", "text": "originalattachmentneedle"}, block])]
        )
    )
    hits = judge.wait_for_raw(space, query)
    assert any(query in hit["content"] for hit in hits), hits
    assert judge.search(space, "originalattachmentneedle")["messages"]


@pytest.mark.parametrize(
    "block",
    [
        pytest.param(
            {"type": "input_audio", "input_audio": {"data": "AA==", "format": "wav"}},
            id="unsupported-audio",
        ),
        pytest.param(
            {"type": "file", "file": {"file_id": "synthetic-file-id"}}, id="unsupported-file-id"
        ),
        pytest.param(
            {
                "type": "file",
                "file": {
                    "filename": "missing.txt",
                    "file_data": "http://provider:8080/missing.txt",
                },
            },
            id="failed-download",
        ),
    ],
)
def test_unsupported_or_failed_media_preserves_text_and_finishes(judge, block):
    space = judge.space()
    task = judge.add(
        judge.add_payload(
            space, [user([{"type": "text", "text": "mediafallbackneedle"}, block])], session_id=None
        )
    )
    assert judge.wait_terminal(task)["status"] == "completed"
    assert judge.search(space, "mediafallbackneedle")["messages"]


@pytest.mark.parametrize("check", ["raw-access", "remaining-count"])
def test_space_clear_drops_only_its_raw_access(judge, check):
    left, right = judge.space(), judge.space()
    task = judge.add(judge.add_payload([left, right], [user("spacesharedclearneedle")]))
    assert judge.search(left, "spacesharedclearneedle")["messages"]
    assert judge.search(right, "spacesharedclearneedle")["messages"]
    judge.data("delete_memory", {"space_id": left})
    if check == "raw-access":
        assert judge.search(left, "spacesharedclearneedle")["messages"] == []
        assert judge.search(right, "spacesharedclearneedle")["messages"]
    else:
        assert judge.status(task)["memory_views"]["project"]["open_episode_messages"] == 1


def test_unmatched_episode_keeps_raw_source_without_publishing_a_topic(judge):
    space = judge.space()
    task = judge.add(
        judge.add_payload(
            space, [user("We approved reviewunmatchedneedle for this workflow.")], session_id=None
        )
    )
    assert judge.wait_terminal(task)["status"] == "completed"
    assert judge.search(space, "reviewunmatchedneedle")["messages"]
    assert judge.topics(space)["topic_detail_list"] == []


def test_unverified_quote_cannot_publish(judge):
    space = judge.space()
    payload = judge.add_payload(
        space, [user("We approved reviewbadquoteneedle for this workflow.")], session_id=None
    )
    task = judge.add(payload)
    terminal = judge.wait_terminal(task)
    assert terminal["memory_views"]["project"]["memory_ids"] == []
    judge.flush(space)
    assert judge.topics(space)["topic_detail_list"] == []
    assert judge.search(space, "reviewbadquoteneedle")["messages"]


def test_formation_publishes_topic_overview_and_entries_in_the_selected_space(judge):
    written, other = judge.space(), judge.space(identifier("other-project-"))
    decision, progress = (
        "ReviewLedger export uses weekly snapshots.",
        "ReviewLedger export now writes report.json.",
    )
    decision_id, progress_id = identifier("decision-source-"), identifier("progress-source-")
    task = judge.add(
        judge.add_payload(
            written,
            [
                user(decision, message_id=decision_id),
                {"role": "assistant", "content": progress, "message_id": progress_id},
            ],
            session_id=None,
        )
    )
    assert judge.wait_terminal(task)["memory_views"]["project"]["memory_ids"] == []
    assert judge.topics(written)["topic_detail_list"] == []

    judge.flush(written)
    listing = judge.topics(written)
    assert listing["total"] == 1, listing
    [topic] = listing["topic_detail_list"]
    assert topic["space_id"] == written
    assert "ReviewLedger export" in topic["topic_summary"]
    [decision_row] = judge.data("get_memory", {"topic_id": topic["id"], "type": "decision"})[
        "entry_detail_list"
    ]
    [progress_row] = judge.data("get_memory", {"topic_id": topic["id"], "type": "timeline"})[
        "entry_detail_list"
    ]
    assert (decision_row["content"], progress_row["content"]) == (decision, progress)
    assert decision_id in {source["message_id"] for source in decision_row["sources"]}
    assert progress_id in {source["message_id"] for source in progress_row["sources"]}
    assert judge.status(task)["memory_views"]["project"]["memory_ids"] == [topic["id"]]
    assert judge.topics(other)["topic_detail_list"] == []


def test_topic_list_uses_space_id_and_unknown_space_is_not_an_empty_page(judge):
    existing = judge.space()
    assert judge.topics(existing) == {"total": 0, "topic_detail_list": []}
    assert judge.request("get_memory", {"space_id": "missing-review-space"})[0] == 404


def test_open_receipts_and_sources_stay_scoped_to_each_add_request(judge):
    left, right, outside = judge.space(), judge.space(), judge.space()
    session = identifier("receipt-session-")
    first_id, second_id = identifier("first-source-"), identifier("second-source-")
    first_marker, second_marker = "receiptamberneedle", "receiptcedarneedle"
    first = judge.add(
        judge.add_payload(
            [left, right, left],
            [user(first_marker, message_id=first_id), {"role": "assistant", "content": "Noted."}],
            session_id=session,
        )
    )
    second = judge.add(
        judge.add_payload(left, [user(second_marker, message_id=second_id)], session_id=session)
    )
    for task, count in ((first, 2), (second, 1)):
        receipt = judge.status(task)
        assert judge.status(task, user_id=judge.user) == receipt
        project = receipt["memory_views"]["project"]
        assert receipt["status"] == "completed"
        assert (project["open_episode_messages"], project["memory_ids"]) == (count, [])
        assert project["metrics"]["accepted_at"]
        assert project["metrics"]["closed_at"] is None
        assert project["metrics"]["completed_at"] is None

    for marker, source, scopes in (
        (first_marker, first_id, (left, right)),
        (second_marker, second_id, (left,)),
    ):
        for space in (left, right, outside):
            hits = judge.search(space, marker)["messages"]
            found = [row for row in hits if marker in row["content"]]
            assert [row["message_id"] for row in found] == ([source] if space in scopes else [])
            assert all(row["conversation_id"] == session for row in found)


def test_status_times_survive_open_running_and_completed_under_same_task(judge):
    space, session = judge.space(), identifier("receipt-timing-session-")
    first = judge.add(
        judge.add_payload(space, [user("你好") for _ in range(7)], session_id=session)
    )
    opened = judge.status(first)
    opened_metrics = opened["memory_views"]["project"]["metrics"]
    assert opened["status"] == "completed" and opened_metrics["completed_at"] is None
    second = judge.add(
        judge.add_payload(
            space, [user("ADD_LAB_REVIEW_SLOW_MODEL receipt timing")], session_id=session
        )
    )
    running = judge.status(first)
    running_metrics = running["memory_views"]["project"]["metrics"]
    assert running["status"] == "running" and running_metrics["completed_at"] is None
    assert running_metrics["accepted_at"] == opened_metrics["accepted_at"]

    first_terminal = judge.wait_terminal(first)
    second_terminal = judge.wait_terminal(second)
    times = []
    for receipt in (first_terminal, second_terminal):
        project = receipt["memory_views"]["project"]
        assert receipt["status"] == "completed" and project["open_episode_messages"] == 0
        metrics = project["metrics"]
        stamp = tuple(
            datetime.fromisoformat(metrics[name])
            for name in ("accepted_at", "closed_at", "completed_at")
        )
        assert stamp[0] <= stamp[1] <= stamp[2]
        assert metrics["latency_ms"] >= metrics["processing_ms"] >= 0
        times.append(stamp)
    assert (
        first_terminal["memory_views"]["project"]["metrics"]["accepted_at"]
        == (opened_metrics["accepted_at"])
    )
    assert times[0][1:] == times[1][1:]


@pytest.mark.parametrize("check", ["readback", "counters"])
def test_completed_receipt_resolves_published_topic_and_entries(judge, check):
    space = judge.space()
    source_id = identifier("receipt-decision-source-")
    decision = "ReviewLedger export uses the verified weekly snapshot."
    task = judge.add(
        judge.add_payload(space, [user(decision, message_id=source_id)], session_id=None)
    )
    staged = judge.wait_terminal(task)
    staged_project = staged["memory_views"]["project"]
    assert staged["status"] == "completed" and staged_project["memory_ids"] == []
    judge.flush(space)
    completed = judge.status(task, user_id=judge.user)
    assert judge.status(task) == completed
    assert completed["status"] == "completed"
    views = completed["memory_views"]
    [topic_id] = views["project"]["memory_ids"]
    if check == "counters":
        keys = ("added", "updated", "deleted")
        before = tuple(staged["memory_views"].get(key) for key in keys)
        after = tuple(views.get(key) for key in keys)
        assert (before, after) == ((0, 0, 0), (0, 1, 0))
        return

    topic = judge.data(f"get_memory/{topic_id}")
    assert (topic["id"], topic["space_id"]) == (topic_id, space)
    [row] = judge.data("get_memory", {"topic_id": topic_id, "type": "decision"})[
        "entry_detail_list"
    ]
    entry = judge.data(f"get_memory/{row['id']}")
    assert (entry["id"], entry["content"]) == (row["id"], decision)
    assert source_id in {source["message_id"] for source in entry["sources"]}
    hits = judge.search(space, "ReviewLedger export weekly snapshot")["messages"]
    assert any(hit["message_id"] == source_id and hit["content"] == decision for hit in hits)


def test_timeline_appends_late_arrival_and_reads_in_chat_time_order(judge):
    space = judge.space()
    decision = "ReviewLedger export uses the verified weekly snapshot."
    newer = "ReviewLedger export was published."
    older = "ReviewLedger export was verified before publication."
    rejected = "reviewbadquoteneedle should stay available as raw evidence."
    newer_id, older_id, rejected_id = (identifier("timeline-source-") for _ in range(3))
    newer_time = "2026-12-04T12:00:00Z"
    older_time = "2026-12-04T11:00:00Z"

    def submit(member_text, member_id, progress, progress_id, time):
        messages = [
            {"role": "user", "message_id": member_id, "content": member_text, "chat_time": time},
            {
                "role": "assistant",
                "message_id": progress_id,
                "content": progress,
                "chat_time": time,
            },
        ]
        task = judge.add(judge.add_payload(space, messages, session_id=None))
        judge.flush(space)
        assert judge.status(task, user_id=judge.user)["status"] == "completed"
        return task

    first_task = submit(decision, identifier("decision-source-"), newer, newer_id, newer_time)
    [topic] = judge.topics(space)["topic_detail_list"]
    topic_id = topic["id"]
    [first] = topic["timeline"]
    assert first["content"] == newer

    late_task = submit(rejected, rejected_id, older, older_id, older_time)
    detail = judge.data(f"get_memory/{topic_id}")
    assert "topic_detail_list" in detail, detail
    [updated] = detail["topic_detail_list"]
    assert updated["id"] == topic_id
    assert [
        (entry["content"], datetime.fromisoformat(entry["time"])) for entry in updated["timeline"]
    ] == [
        (older, datetime.fromisoformat(older_time)),
        (newer, datetime.fromisoformat(newer_time)),
    ]
    assert updated["timeline"][1]["id"] == first["id"]
    assert [entry["content"] for entry in updated["decisions"]] == [decision]
    assert not updated["experiences"]
    entries = judge.data("get_memory", {"topic_id": topic_id, "type": "timeline"})[
        "entry_detail_list"
    ]
    assert {entry["id"] for entry in entries} == {entry["id"] for entry in updated["timeline"]}
    raw = judge.search(space, "ReviewLedger export")["messages"]
    assert {(older_id, older), (newer_id, newer)} <= {
        (row["message_id"], row["content"]) for row in raw
    }
    rejected_raw = judge.search(space, "reviewbadquoteneedle")["messages"]
    assert any(
        row["message_id"] == rejected_id and row["content"] == rejected for row in rejected_raw
    )
    for task in (first_task, late_task):
        assert judge.status(task, user_id=judge.user)["memory_views"]["project"]["memory_ids"] == [
            topic_id
        ]
