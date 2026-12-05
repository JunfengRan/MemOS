"""Contract probes for the December Add review, figures 07 to 09."""

import os

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import dumps
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest

from storage_fixtures import LAB_ENABLED, require_dsn

from memos.project_dbs.item import AddStage
from memos.project_dbs.postgres_writer import merge_anchors
from memos.project_memory.add_acceptance import AddAcceptance
from memos.project_memory.add_attachments import AttachmentParser
from memos.project_memory.add_evidence import collect_anchors, text_at
from memos.project_memory.add_extraction import extract_episode
from memos.project_memory.add_queue.steps import ExtractStep, StepContext
from memos.project_memory.add_queue.worker import Worker
from memos.project_memory.add_store import PostgresAddStore
from memos.project_memory.judge import ModelError, ModelHub


pytestmark = LAB_ENABLED
NOW = datetime(2026, 12, 4, 8, tzinfo=timezone.utc)
EMPTY_EXTRACT = {"episode_summary": "", "drafts": []}


class Script:
    """Use predetermined model outputs while exercising each production algorithm."""

    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def write(self, scope, prompt, inputs):
        self.calls.append((scope, prompt, deepcopy(inputs)))
        response = next(self.responses, None)
        if isinstance(response, Exception):
            raise response
        assert response is not None, f"Unexpected call to {scope}"
        return response(inputs) if callable(response) else deepcopy(response)


def message(mid, role, body, **fields):
    return {
        "message_id": mid,
        "role": role,
        "content": body,
        "origin_task_id": "task-synthetic",
        "origin_user_id": "member-synthetic",
        "turn_id": "turn-synthetic",
        "message_seq": 1,
        "turn_seq": 1,
        "chat_time": NOW,
        **fields,
    }


def episode(eid="episode", **fields):
    return {
        "id": eid,
        "space_id": "lab-space",
        "conversation_id": "lab-chat",
        "episode_summary": "Cache migration",
        "drafts": [{"kind": "decision", "origin": "member", "source": {"turn_ids": ["m"]}}],
        **fields,
    }


def draft(mid, quote, *, kind="decision", **fields):
    return {"kind": kind, "message_id": mid, "quote": quote, "content": quote, **fields}


def source_slice(row, ref):
    assert row["message_id"] == ref["message_id"]
    field = text_at(row, ref["source_path"])
    assert field is not None
    return field[ref["start"] : ref["end"]]


def test_e07_anchor_sources_strength_hash_and_ref():
    calls = [
        {"function": {"name": name, "arguments": dumps(args)}}
        for name, args in (
            ("Edit", {"path": "src/cache.py", "start_line": 42, "new_string": "ttl = 30"}),
            ("Read", {"path": "tests/test_cache.py", "offset": 12}),
            ("Shell", {"path": "docs/readme.md"}),
        )
    ]
    rows = [
        message("commit", "tool", "commit 01ab23cdef45"),
        message("body", "user", "🔎 看 src/cache.py，再测 POST /product/search 及 `work.Cache()`."),
        message("branch", "tool", "On branch cache-check"),
        message("calls", "assistant", "", tool_calls=calls),
    ]
    anchors = collect_anchors(rows)
    by_source = {
        (
            a["source_refs"][0]["message_id"],
            a["path"] or a.get("route") or a.get("qualified_name"),
        ): a
        for a in anchors
    }
    prose = by_source["body", "src/cache.py"]
    edit = by_source["calls", "src/cache.py"]
    read = by_source["calls", "tests/test_cache.py"]
    shell = by_source["calls", "docs/readme.md"]
    assert [(a["strength"], a["kind"]) for a in [prose, edit, read, shell]] == [
        ("weak", "file"),
        ("strong", "file"),
        ("strong", "test"),
        ("weak", "file"),
    ]
    assert edit["line_hint"] == 42
    assert edit["snippet_sha256"] == sha256(b"ttl = 30").hexdigest()
    assert (prose["observed_ref"], edit["observed_ref"]) == (
        "commit:01ab23cdef45",
        "branch:cache-check",
    )
    assert {a["kind"] for a in anchors}.issuperset({"api", "symbol"})
    originals = {r["message_id"]: r for r in rows}
    for a in anchors:
        assert a["validation"] == "unchecked"
        assert (a["confirm_count"], a["contradict_count"]) == (0, 0)
        [ref] = a["source_refs"]
        assert source_slice(originals[ref["message_id"]], ref)


@pytest.mark.parametrize(
    ("binding_count", "status", "key"),
    [
        pytest.param(0, "unresolved", "path:src/cache.py", id="unresolved"),
        pytest.param(1, "resolved", "anchor:repo-0:cache", id="resolved"),
        pytest.param(2, "ambiguous", "path:src/cache.py", id="ambiguous"),
    ],
)
def test_e07_anchor_binding(binding_count, status, key):
    bindings = [
        {"binding_id": f"repo-{i}", "paths": {"src/cache.py": "cache"}}
        for i in range(binding_count)
    ]
    [anchor] = collect_anchors([message("m", "user", "Open src/cache.py")], bindings)
    assert (anchor["status"], anchor["key"]) == (status, key)
    assert anchor.get("binding_id") == ("repo-0" if binding_count == 1 else None)


def test_e07_anchor_key_union_keeps_all_observations():
    first, second = [
        collect_anchors([message(mid, "user", "Open src/cache.py")])[0] for mid in ("m", "n")
    ]
    [merged] = merge_anchors([first], [second])
    assert set(merged["observation_ids"]) == {first["observation_id"], second["observation_id"]}
    assert {ref["message_id"] for ref in merged["source_refs"]} == {"m", "n"}
    assert merge_anchors([merged], [second]) == [merged]


def test_e08_greeting_bypasses_the_model():
    hub = Script()
    outcome = extract_episode(hub, episode(), [message("hi", "user", "你好")])
    assert outcome["drafts"] == [] and outcome["extract_status"] == "skipped"
    assert hub.calls == []


@pytest.mark.parametrize(
    "enabled", [True, False], ids=["experience-enabled", "experience-disabled"]
)
def test_e08_agent_note_and_entry_type_filter(enabled):
    source = "运行集成验证并记录台账。"
    note = "保留报告索引"
    rows = [
        message("user", "user", source),
        message("run", "tool", "集成验证通过"),
        message("reply", "assistant", f"<experience_note>{note}</experience_note>"),
    ]
    hub = Script(
        {
            "episode_summary": "运行集成验证",
            "drafts": [
                draft("reply", note, kind="experience"),
                draft("user", source, kind="timeline"),
            ],
        }
    )
    result = extract_episode(
        hub, episode(), rows, entry_types=["experience"] if enabled else ["timeline"]
    )
    args = hub.calls[0][2]
    assert [item["kind"] for item in result["drafts"]] == (
        ["experience"] if enabled else ["timeline"]
    )
    if enabled:
        assert args["experience_notes"][0]["text"] == note
        assert note not in args["episode"][-1]["content"]
        [kept] = result["drafts"]
        assert source_slice(rows[-1], kept["experience_note"]["ref"]) == note
    else:
        assert "experience_notes" not in args
        assert note in args["episode"][-1]["content"]


@pytest.mark.parametrize(
    ("kind", "mid", "quote", "path", "expected"),
    [
        pytest.param("decision", "m", "保留  32 个连接", "/content", "保留  32 个连接", id="exact"),
        pytest.param(
            "decision", "m", "保留 32 个连接", "/wrong", "保留  32 个连接", id="whitespace-fallback"
        ),
        pytest.param("decision", "m", "保留 64 个连接", "/content", None, id="missing-quote"),
        pytest.param("decision", "prior", "改变配置", "/content", None, id="prior-episode"),
        pytest.param("decision", "agent", "编写说明", "/content", None, id="assistant-only"),
        pytest.param(
            "timeline",
            "m",
            "附件校验完成",
            "/attachments/0/text",
            "附件校验完成",
            id="attachment-citation",
        ),
    ],
)
def test_e08_quote_and_authorization(kind, mid, quote, path, expected):
    rows = [
        message(
            "m",
            "user",
            "👩‍💻保留  32 个连接",
            attachments=[
                {"status": "done", "part_index": 0, "type": "file", "text": "📄 附件校验完成"}
            ],
        ),
        message("agent", "assistant", "编写说明"),
    ]
    if mid == "agent":
        rows = rows[1:]
    output = {
        "episode_summary": "配置记录",
        "drafts": [draft(mid, quote, kind=kind, source_path=path)],
    }
    hub = Script(output, output, output)
    result = extract_episode(hub, episode(), rows, [message("prior", "user", "改变配置")])
    if expected is None:
        assert not result["drafts"]
        assert len(hub.calls) == 3
        assert "validation_errors" in hub.calls[1][2]
    else:
        [stored] = result["drafts"]
        [ref] = stored["source_refs"]
        original = next(row for row in rows if row["message_id"] == mid)
        assert stored["quote"] == source_slice(original, ref) == expected


@pytest.mark.parametrize("proposal", ["earlier", "future", "tool", "absent"])
def test_e08_adoption_requires_an_earlier_assistant_proposal(proposal):
    previous = (
        []
        if proposal == "absent"
        else [
            message(
                "proposal",
                "tool" if proposal == "tool" else "assistant",
                "建议保留回退入口",
                chat_time=NOW + timedelta(minutes=1 if proposal == "future" else -1),
            )
        ]
    )
    output = {
        "episode_summary": "回退入口",
        "drafts": [
            draft(
                "user",
                "同意",
                origin="adopted",
                context=[{"message_id": "proposal", "quote": "建议保留回退入口"}],
            )
        ],
    }
    hub = Script(output, output, output)
    result = extract_episode(hub, episode(), [message("user", "user", "同意")], previous)
    assert bool(result["drafts"]) == (proposal == "earlier")
    if proposal == "earlier":
        [kept] = result["drafts"]
        assert {e.get("kind") for e in kept["evidence"]} >= {"assistant_proposal"}


def test_e08_unknown_citation_and_unwitnessed_tokens_are_removed():
    member = message("user", "user", "确认 src/cache.py 只保留 32 个连接。")
    hub = Script(
        {
            "episode_summary": "保留连接",
            "drafts": [
                draft(
                    "user",
                    "只保留 32 个连接",
                    content="改用 src/ghost.py 的 99 个连接",
                    reason_quote="没有写在原文的理由",
                    citations=["a1", "invented"],
                )
            ],
        }
    )
    [kept] = extract_episode(hub, episode(), [member])["drafts"]
    assert kept["content"] == "只保留 32 个连接"
    assert kept.get("reason_quote") is None
    resolved = {a["observation_id"] for a in collect_anchors([member])}
    assert kept["citations"] and set(kept["citations"]) <= resolved


@pytest.mark.parametrize("repair", ["success", "exhausted", "bad-shape"])
def test_e08_invalid_summary_and_model_shape(repair):
    valid_draft = draft("m", "记录队列结果")
    invalid = {"episode_summary": "在 phantom.py 使用 99 个工作线程", "drafts": [valid_draft]}
    if repair == "bad-shape":
        hub = Script({"episode_summary": []})
        with pytest.raises(ModelError):
            extract_episode(hub, episode(), [message("m", "user", "记录队列结果")])
        return
    hub = Script(
        invalid,
        {"episode_summary": "记录队列结果", "drafts": [valid_draft]}
        if repair == "success"
        else invalid,
        invalid,
    )
    result = extract_episode(hub, episode(), [message("m", "user", "记录队列结果")])
    assert "validation_errors" in hub.calls[1][2]
    assert len(hub.calls) == (2 if repair == "success" else 3)
    assert result["episode_summary"] == ("记录队列结果" if repair == "success" else "")


def test_e08_clean_empty_result_does_not_retry():
    hub = Script(EMPTY_EXTRACT)
    result = extract_episode(hub, episode(), [message("m", "user", "描述待审工作")])
    assert result["drafts"] == [] and len(hub.calls) == 1


@pytest.mark.parametrize("budget", [1250, 260], ids=["trim-priority", "remove-oldest"])
def test_e08_compression_preserves_sources(budget):
    body = "合成项目轨迹。" * 250
    prior = message("previous", "user", body)
    rows = [
        message("user", "user", body),
        message("tool", "tool", body),
        message(
            "file",
            "assistant",
            "",
            attachments=[{"status": "done", "type": "file", "part_index": 0, "text": body}],
        ),
        message("agent", "assistant", body),
    ]
    hub = Script(EMPTY_EXTRACT)
    originals = deepcopy([prior, *rows])
    result = extract_episode(hub, episode(), rows, [prior], input_budget=budget)
    assert [prior, *rows] == originals
    assert result["input_truncations"][:3] == ["previous", "tool", "file"]
    if budget == 260:
        assert len(hub.calls[0][2]["episode"]) < len(rows)
        assert not hub.calls[0][2]["prior"]


def test_e09_four_messages_use_one_window_even_when_over_budget():
    rows = [
        message(
            str(i), "user", "Synthetic text. " * 100, message_seq=i, turn_seq=i, turn_id=f"t{i}"
        )
        for i in range(1, 5)
    ]
    hub = Script(*[EMPTY_EXTRACT] * 4)
    outcome = extract_episode(hub, episode(), rows, input_budget=300)
    assert len(hub.calls) == 1
    assert outcome["input_truncations"]


def test_e09_windows_keep_turns_and_pass_only_prior_then_carry():
    text = "核验合成报表。" * 52
    rows = [
        message(f"m{i}", role, text, message_seq=i, turn_seq=turn, turn_id=f"t{turn}")
        for i, role, turn in [
            (1, "user", 1),
            (2, "assistant", 1),
            (3, "tool", 1),
            (4, "user", 2),
            (5, "assistant", 2),
            (6, "tool", 2),
        ]
    ]
    carry = {"unresolved": ["核验状态"], "notes": ["不存在于原文的引文"]}

    def first(inputs):
        assert [m["id"] for m in inputs["episode"]] == ["m1", "m2", "m3"]
        assert [m["id"] for m in inputs["prior"]] == ["previous"]
        return {
            "episode_summary": "报表待核验",
            "drafts": [draft("m1", "核验合成报表。")],
            "carry": carry,
        }

    def second(inputs):
        assert [m["id"] for m in inputs["episode"]] == ["m4", "m5", "m6"]
        assert inputs["prior"] == []
        assert inputs["window"]["carry"] == carry and inputs["running_summary"] == "报表待核验"
        return {
            "episode_summary": "合成报表已核验",
            "drafts": [draft("m4", "核验合成报表。"), draft("m4", "不存在于原文的引文")],
            "carry": None,
        }

    hub = Script(first, second, second, second)
    result = extract_episode(
        hub, episode(), rows, [message("previous", "user", "前段有关报表")], input_budget=750
    )
    assert result["episode_summary"] == "合成报表已核验"
    assert [d["source_refs"][0]["message_id"] for d in result["drafts"]] == ["m1", "m4"]


def test_e09_late_batch_stays_at_the_end_of_the_stored_episode():
    rows = [
        message(
            f"m{seq}",
            role,
            "核验合成报表。" * 52,
            message_seq=seq,
            turn_seq=turn,
            turn_id=f"t{turn}",
            chat_time=NOW + timedelta(minutes=5 if turn == 1 else 0),
        )
        for seq, role, turn in [
            (1, "user", 1),
            (2, "assistant", 1),
            (3, "tool", 1),
            (4, "user", 2),
            (5, "assistant", 2),
            (6, "tool", 2),
        ]
    ]
    hub = Script(EMPTY_EXTRACT, EMPTY_EXTRACT)
    extract_episode(hub, episode(), rows, input_budget=750)
    windows = [[message["id"] for message in inputs["episode"]] for _, _, inputs in hub.calls]
    assert windows == [["m1", "m2", "m3"], ["m4", "m5", "m6"]]


@pytest.fixture(name="review_db")
def review_db_fixture():
    """Candidate production storage in a per-test schema, with no competing Add workers."""
    from psycopg2 import sql
    from psycopg2.extensions import parse_dsn

    from memos.configs.project_db import PostgresProjectDBConfig
    from memos.project_dbs.postgres import PostgresProjectDB

    dsn = require_dsn(os.getenv("PROMEM_ADD_LAB_DSN"))
    params = parse_dsn(dsn)
    schema = f"extract_lab_{uuid4().hex}"
    config = PostgresProjectDBConfig(
        host=params["host"],
        port=int(params.get("port", 5432)),
        user=params["user"],
        password=params.get("password", ""),
        db_name=params["dbname"],
        schema_name=schema,
        auto_init=True,
        text_search_parser="simple",
        embedding_dimension=3,
    )
    db = PostgresProjectDB(config)
    try:
        store = PostgresAddStore({"schema_name": schema, "embedding_dimension": 3}, pool=db.pool)
        with store.transaction() as cur:
            cur.execute(
                "INSERT INTO spaces (id, project_id, space_name) VALUES ('lab-space','lab','Space')"
            )
        yield db, store
    finally:
        with db.transaction() as cur:
            cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        db.close()


def accept_for_extraction(review_db, *requests, label="task"):
    db, store = review_db
    for i, body in enumerate(requests):
        AddAcceptance(store, db=db).accept(
            SimpleNamespace(
                user_id="member",
                task_id=f"{label}-{i}",
                session_id=f"lab-chat-{label}",
                space_ids=["lab-space"],
                messages=list(body),
            )
        )
    [job] = db.get_task_jobs(f"{label}-0")
    with store.transaction() as cur:
        cur.execute(
            "UPDATE add_jobs SET stage=2,close_due_time=NULL WHERE episode_id=%s",
            (job.episode_id,),
        )
    return job.episode_id


def run_stage(review_db, step_class, stage, hub, **settings):
    db, store = review_db
    step = step_class(db, StepContext(store, hub, **settings))
    job = db.claim_job(stage, timedelta(minutes=1))
    assert job is not None, f"expected a claimable stage {stage} job"
    Worker(db, step, threads=1, lease=timedelta(minutes=1)).run_job(job)


def stage_state(review_db, eid):
    _, store = review_db
    with store.transaction(readonly=True) as cur:
        cur.execute(
            """SELECT j.stage,j.attempt,j.lease_token,j.lease_until,j.next_retry_time,
                      j.drafts,j.topic_ids,j.error,j.organize_result,e.episode_summary,e.embedding::text,
                      e.topic_id
               FROM add_jobs j JOIN episodes e ON e.id=j.episode_id WHERE e.id=%s""",
            (eid,),
        )
        return cur.fetchone()


def release_retry_gate(review_db, eid):
    _, store = review_db
    with store.transaction() as cur:
        cur.execute(
            "UPDATE add_jobs SET next_retry_time=now()-interval '1 second' WHERE episode_id=%s",
            (eid,),
        )


def test_e08_pending_attachment_releases_the_lease_without_consuming_attempt(
    review_db, monkeypatch
):
    identifier = accept_for_extraction(
        review_db,
        [
            {
                "role": "user",
                "message_id": "m",
                "content": [
                    {"type": "text", "text": "Attach reference"},
                    {
                        "type": "file",
                        "file": {
                            "filename": "doc.md",
                            "file_data": "http://provider:8080/document.md",
                        },
                    },
                ],
            }
        ],
    )
    _, store = review_db
    parser = AttachmentParser(store, image=None, file=None)
    # An existing parser owns the attachment and has yet to finish it.
    monkeypatch.setattr(parser, "ensure_episode", lambda _episode_id: 0)
    hub = Script(EMPTY_EXTRACT)
    start = datetime.now(timezone.utc)
    run_stage(review_db, ExtractStep, AddStage.EXTRACT, hub, attachments=parser)
    state = stage_state(review_db, identifier)
    assert hub.calls == [], "Pending attachment should defer extraction before invoking the model"
    assert (state["stage"], state["attempt"], state["lease_token"], state["lease_until"]) == (
        2,
        0,
        None,
        None,
    )
    assert start < state["next_retry_time"] <= start + timedelta(seconds=45)
    assert state["drafts"] == [] and state["error"] is None


@pytest.mark.parametrize("state", ["failed", "unsupported"])
def test_e08_failed_and_unsupported_attachments_do_not_delay_extraction(review_db, state):
    identifier = accept_for_extraction(
        review_db,
        [
            {
                "role": "user",
                "message_id": "m",
                "content": [
                    {"type": "text", "text": "Keep the original text"},
                    {
                        "type": "file",
                        "file": {
                            "filename": "doc.md",
                            "file_data": "http://provider:8080/document.md",
                        },
                    },
                ],
            }
        ],
    )
    _, store = review_db
    with store.transaction() as cur:
        cur.execute("SELECT to_jsonb(m) ? 'attachment' AS row_attachment FROM messages m LIMIT 1")
        if cur.fetchone()["row_attachment"]:
            cur.execute(
                "UPDATE messages SET attachment=attachment || jsonb_build_object('status',%s) WHERE attachment IS NOT NULL",
                (state,),
            )
        else:
            cur.execute(
                "UPDATE messages SET attachments=jsonb_set(attachments,'{0,status}',to_jsonb(%s::text)) WHERE attachments <> '[]'::jsonb",
                (state,),
            )
    hub = Script(EMPTY_EXTRACT)
    run_stage(review_db, ExtractStep, AddStage.EXTRACT, hub)
    assert len(hub.calls) == 1
    assert "attachments" not in hub.calls[0][2]["episode"][0]
    job = stage_state(review_db, identifier)
    assert (job["stage"], job["attempt"], job["next_retry_time"]) == (5, 0, None)


def test_e08_valid_handoff_persists_drafts_summary_vector_and_anchors(review_db):
    words = "Keep the generated report at src/report.py"
    identifier = accept_for_extraction(
        review_db, [{"role": "user", "message_id": "m", "content": words}]
    )
    hub = Script({"episode_summary": words, "drafts": [draft("m", words)]})
    run_stage(
        review_db,
        ExtractStep,
        AddStage.EXTRACT,
        hub,
        embedder=lambda texts: [[1, 0, 0] for _ in texts],
    )
    job = stage_state(review_db, identifier)
    assert (job["stage"], job["attempt"], job["episode_summary"], job["embedding"]) == (
        3,
        0,
        words,
        "[1,0,0]",
    )
    assert len(job["drafts"]) == 1
    assert job["drafts"][0]["quote"] == words
    assert job["organize_result"].get("anchors"), (
        "S3 needs the persisted organize_result.anchors handoff"
    )


@pytest.mark.parametrize(
    "status",
    [
        pytest.param(None, id="timeout"),
        pytest.param(429, id="http-429"),
        pytest.param(503, id="http-503"),
    ],
)
@pytest.mark.parametrize("check", ["backoff", "terminal"])
def test_e08_retries_set_future_gate_then_terminal_stage(review_db, status, check):
    identifier = accept_for_extraction(
        review_db, [{"role": "user", "content": "Keep the synthetic report"}]
    )
    request = httpx.Request("POST", "http://provider:8080/v1/chat/completions")
    if status is None:
        failure = httpx.ReadTimeout("synthetic timeout", request=request)
    else:
        failure = httpx.HTTPStatusError(
            f"synthetic HTTP {status}", request=request, response=httpx.Response(status)
        )
    hub = ModelHub(llm=SimpleNamespace(generate=Mock(side_effect=failure)))
    observations = []
    for _ in range(3):
        run_stage(review_db, ExtractStep, AddStage.EXTRACT, hub)
        state = stage_state(review_db, identifier)
        observations.append(state)
        if check == "backoff" and len(observations) < 3:
            assert state["next_retry_time"] is not None
            assert state["lease_token"] is None and state["lease_until"] is None
            db, _ = review_db
            assert db.claim_job(AddStage.EXTRACT, timedelta(minutes=1)) is None
        release_retry_gate(review_db, identifier)
    if check == "terminal":
        assert [(r["stage"], r["attempt"]) for r in observations] == [(2, 1), (2, 2), (6, 3)]
        assert observations[-1]["error"] and not observations[-1]["drafts"]


def test_e09_model_failure_resumes_from_the_persisted_window(review_db):
    text = "核验合成报表。" * 52
    identifier = accept_for_extraction(
        review_db,
        *[
            [
                {"role": "user", "message_id": f"m{i}", "content": text},
                {"role": "assistant", "message_id": f"a{i}", "content": text},
            ]
            for i in range(4)
        ],
    )
    carry = {"unresolved": ["最后一项检查"]}
    hub = Script(
        {
            "episode_summary": "合成报表开始核验",
            "drafts": [draft("m0", "核验合成报表。")],
            "carry": carry,
        },
        ModelError("synthetic outage after the first window"),
    )
    run_stage(review_db, ExtractStep, AddStage.EXTRACT, hub, input_budget=600)
    assert len(hub.calls) == 2
    second_window = hub.calls[1][2]["window"]["index"]
    intermediate = stage_state(review_db, identifier)
    checkpoint = intermediate["organize_result"].get("extract") or {}
    assert intermediate["stage"] == 2 and checkpoint.get("windows_done") == second_window - 1
    assert checkpoint.get("carry") == carry

    def resume(inputs):
        assert inputs["window"]["index"] >= second_window
        mid = next(row["id"] for row in inputs["episode"] if row["role"] == "user")
        return {"episode_summary": "合成报表核验完成", "drafts": [draft(mid, "核验合成报表。")]}

    release_retry_gate(review_db, identifier)
    resumed = Script(*[resume] * 10)
    run_stage(review_db, ExtractStep, AddStage.EXTRACT, resumed, input_budget=600)
    assert resumed.calls[0][2]["window"]["index"] == second_window
    assert resumed.calls[0][2]["window"]["carry"] == carry
    done = stage_state(review_db, identifier)
    assert done["stage"] == 3
    assert any(d["source_refs"][0]["message_id"] == "m0" for d in done["drafts"])


@pytest.mark.parametrize("surface", ["command", "diff", "unrecognized"])
def test_e07_detects_paths_from_commands_and_diff(surface):
    if surface == "command":
        row = message(
            "m",
            "assistant",
            "",
            tool_calls=[
                {
                    "function": {
                        "name": "Shell",
                        "arguments": dumps({"command": "git diff -- src/cache.py"}),
                    }
                }
            ],
        )
        pointer = "/tool_calls/0/function/arguments"
    elif surface == "diff":
        row = message("m", "tool", "diff --git a/src/cache.py b/src/cache.py\n@@ -2,1 +2,1 @@")
        pointer = "/content"
    else:
        assert collect_anchors([message("m", "user", "请简单描述进展")]) == []
        return
    observed = collect_anchors([row])
    assert any(
        "src/cache.py" in source_slice(row, ref) and ref["source_path"] == pointer
        for anchor in observed
        for ref in anchor["source_refs"]
    ), "The design requires paths observable in the command or diff to keep a real source pointer"


def test_e08_quote_does_not_guess_between_two_whitespace_matches():
    m = message("m", "user", "确认  修改缓存。\n确认   修改缓存。")
    output = {
        "episode_summary": "修改缓存",
        "drafts": [draft("m", "确认 修改缓存")],
    }
    hub = Script(output, output, output)
    result = extract_episode(hub, episode(), [m])
    assert not result["drafts"]
    assert "validation_errors" in hub.calls[1][2]


def test_e08_embedding_errors_requeue_and_do_not_publish_a_partial_summary(review_db):
    words = "Attach synthetic report"
    identifier = accept_for_extraction(
        review_db, [{"role": "user", "message_id": "m", "content": words}]
    )
    output = {"episode_summary": words, "drafts": [draft("m", words)]}

    def offline(_texts):
        raise TimeoutError("synthetic embedding outage")

    hub = Script(output)
    run_stage(review_db, ExtractStep, AddStage.EXTRACT, hub, embedder=offline)
    failed = stage_state(review_db, identifier)
    assert (failed["stage"], failed["attempt"], failed["drafts"], failed["episode_summary"]) == (
        2,
        1,
        [],
        None,
    )
    assert failed["next_retry_time"] is not None and failed["lease_token"] is None
    db, _ = review_db
    assert db.claim_job(AddStage.EXTRACT, timedelta(minutes=1)) is None
    release_retry_gate(review_db, identifier)
    run_stage(
        review_db,
        ExtractStep,
        AddStage.EXTRACT,
        Script(output),
        embedder=lambda texts: [[1, 0, 0] for _ in texts],
    )
    done = stage_state(review_db, identifier)
    assert (done["stage"], done["attempt"], done["episode_summary"]) == (3, 0, words)


def test_e08_summary_write_failure_rolls_back_job_and_drafts(review_db, monkeypatch):
    words = "Attach synthetic report"
    identifier = accept_for_extraction(
        review_db, [{"role": "user", "message_id": "m", "content": words}]
    )
    db, _ = review_db
    original = db.update_episode

    def fail_after_update(*args):
        original(*args)
        raise ValueError("synthetic write-side failure")

    monkeypatch.setattr(db, "update_episode", fail_after_update)
    run_stage(
        review_db,
        ExtractStep,
        AddStage.EXTRACT,
        Script(
            {
                "episode_summary": words,
                "drafts": [draft("m", words)],
            }
        ),
    )
    observed = stage_state(review_db, identifier)
    assert (observed["stage"], observed["attempt"]) == (2, 1)
    assert observed["drafts"] == [] and observed["episode_summary"] is None


def test_e09_short_episode_fits_one_model_call_with_previous_context():
    member = message("m", "user", "保留合成报表")
    output = {"episode_summary": "保留合成报表", "drafts": [draft("m", "保留合成报表")]}
    hub = Script(output)
    result = extract_episode(
        hub,
        episode(previous={"episode_summary": "前一段先检查导出"}),
        [member],
        [message("previous", "user", "前一段先检查导出")],
    )
    [call] = hub.calls
    assert "window" not in call[2]
    assert [row["id"] for row in call[2]["prior"]] == ["previous"]
    assert call[2]["previous_summary"] == "前一段先检查导出"
    assert result["input_truncations"] == [] and result["drafts"][0]["quote"] == member["content"]
