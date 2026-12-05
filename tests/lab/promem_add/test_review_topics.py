"""Contract probes for the December Add review, figures 10 to 12."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from storage_fixtures import LAB_ENABLED
from test_review_extract import (
    NOW,
    Script,
    accept_for_extraction,
    draft,
    episode,
    run_stage,
    stage_state,
)
from test_review_extract import (
    review_db_fixture as review_db_fixture,
)

from memos.project_dbs.item import AddStage
from memos.project_memory import config
from memos.project_memory.add_algorithm import (
    formation_due,
    organize_episode,
    organize_staged,
    recall_candidates,
)
from memos.project_memory.add_index import ranked_topics
from memos.project_memory.add_limits import LIMITS, count_units
from memos.project_memory.add_merge import topic_metadata
from memos.project_memory.add_queue.steps import EntryStep, ExtractStep, TopicStep
from memos.project_memory.add_runtime import EpisodeAddRuntime
from memos.project_memory.judge import ModelError


pytestmark = LAB_ENABLED


def topic(tid, **fields):
    return {
        "id": tid,
        "space_id": "lab-space",
        "topic_name": "Overview",
        "topic_summary": "",
        "topic_description": "",
        "version": 1,
        **fields,
    }


def choice(tid="topic-cache", **fields):
    return {
        "action": "attach",
        "topic_id": tid,
        "relationship": "same_work",
        "same_deliverable": True,
        "positive_basis": "same_goal",
        "independently_deliverable": False,
        "affects_existing_decisions": False,
        **fields,
    }


def test_e10_rank_fuses_six_lanes_and_preserves_must_consider_hits():
    query = episode(
        episode_summary="Cache migration explicit-topic",
        anchor_keys=["anchor:repo:cache"],
        previous={"result": {"topic_ids": ["previous-topic"]}},
    )
    candidates = [
        topic("overview-topic", topic_name="Cache overview"),
        topic("progress-topic", timeline=[{"content": "migration progress", "time": NOW}]),
        topic("index-topic"),
        topic("anchor-topic", anchor_keys=["anchor:repo:cache"]),
        topic("previous-topic"),
        topic("explicit-topic"),
        topic("same-conversation", sources=[{"conversation_id": "lab-chat"}]),
        topic("foreign-topic", space_id="unrelated", topic_name="Cache migration"),
    ]
    indexed = [(1.0, {"id": "index-topic"}), (0.5, {"id": "foreign-topic"})]
    actual = recall_candidates(query, list(reversed(candidates)), indexed)
    assert [(item["id"], item["recall"]["channels"]) for item in actual] == [
        ("anchor-topic", ["anchors"]),
        ("explicit-topic", ["explicit_reference"]),
        ("previous-topic", ["conversation"]),
        ("same-conversation", ["conversation"]),
        ("index-topic", ["index"]),
        ("overview-topic", ["topic_overview"]),
        ("progress-topic", ["recent_updates"]),
    ]
    limited = recall_candidates(query, candidates, indexed, limit=1)
    assert {item["id"] for item in limited} == {
        "anchor-topic",
        "explicit-topic",
        "previous-topic",
        "same-conversation",
    }


def test_e10_common_anchor_loses_priority_and_index_hits_add_to_text():
    result = recall_candidates(
        episode(anchor_keys=["path:vendor/generated.py"]),
        [topic(f"noise-{i}", anchor_keys=["path:vendor/generated.py"]) for i in range(7)]
        + [
            topic(
                "multi-lane",
                topic_name="Cache migration",
                timeline=[{"content": "Cache migration", "time": NOW}],
            )
        ]
        + [topic("once", topic_name="Cache migration")],
        [(0.01, {"id": "once"}), (0.005, {"id": "multi-lane"})],
    )
    assert result[0]["id"] == "multi-lane"
    assert not any(item["id"].startswith("noise-") for item in result)


@pytest.mark.parametrize("has_vector", [True, False], ids=["hybrid", "lexical-fallback"])
def test_e10_index_recall_uses_real_fulltext_and_optional_vector(review_db, has_vector):
    _, store = review_db
    with store.transaction() as cur:
        cur.execute(
            "INSERT INTO spaces (id,project_id,space_name) VALUES ('elsewhere','lab','Elsewhere')"
        )
        cur.execute("""
            INSERT INTO topics (id,space_id,topic_name,topic_summary,topic_description,
                                first_chat_time,last_chat_time,embedding)
            VALUES ('lexical','lab-space','Ledger','Quartz switch','',now(),now(),NULL),
                   ('semantic','lab-space','Rollout','Warm graph','',now(),now(),'[1,0,0]'),
                   ('foreign','elsewhere','Quartz switch','Quartz switch','',now(),now(),'[1,0,0]')
        """)

    def embed(_):
        if not has_vector:
            raise TimeoutError("synthetic vector timeout")
        return [[1, 0, 0]]

    candidates, degraded = ranked_topics(store, episode(episode_summary="Quartz switch"), embed)
    assert degraded is (not has_vector)
    assert {row["id"] for _, row in candidates} == (
        {"lexical", "semantic"} if has_vector else {"lexical"}
    )


@pytest.mark.parametrize(
    ("mode", "attached"),
    [
        pytest.param("matching", True, id="same-deliverable"),
        pytest.param("different", False, id="different-deliverable"),
        pytest.param("independent", False, id="independent"),
        pytest.param("weak", False, id="unsupported-basis"),
        pytest.param("reference", True, id="witnessed-reference"),
        pytest.param("invented-reference", False, id="unwitnessed-reference"),
        pytest.param("invalid", False, id="foreign-topic"),
        pytest.param("uncertain", False, id="uncertain"),
        pytest.param("no-candidate", False, id="no-candidate"),
    ],
)
def test_e10_assignment_requires_scope_deliverable_and_evidence(mode, attached):
    source = episode(drafts=[{"kind": "decision", "quote": "继续现有缓存迁移"}])
    candidates = (
        []
        if mode == "no-candidate"
        else recall_candidates(source, [topic("topic-cache", topic_name="Cache migration")])
    )
    answers = {
        "matching": choice(),
        "different": choice(same_deliverable=False),
        "independent": choice(independently_deliverable=True),
        "weak": choice(positive_basis="shared_anchor"),
        "reference": choice(positive_basis="explicit_reference", reference_quote="现有缓存迁移"),
        "invented-reference": choice(
            positive_basis="explicit_reference", reference_quote="架构验收大会"
        ),
        "invalid": choice(tid="elsewhere"),
        "uncertain": {"action": "stage"},
    }
    hub = Script(answers[mode]) if mode in answers else Script()
    if mode == "invalid":
        with pytest.raises(ModelError, match="scoped"):
            organize_episode(hub, source, candidates, [], {}, now=NOW)
        return
    plan = organize_episode(hub, source, candidates, [], {}, now=NOW)
    assert bool(plan["assignments"]) is attached
    if attached:
        assert plan["assignments"][0]["topic"]["id"] == "topic-cache"
    else:
        assert plan["staging"]["episode_id"] == "episode"
    if not candidates:
        assert hub.calls == []


@pytest.mark.parametrize(
    ("count", "age_seconds", "staged", "due"),
    [
        pytest.param(99, 99999, False, False, id="no-staged-jobs"),
        pytest.param(9, 7199, True, False, id="below-both"),
        pytest.param(10, 7199, True, True, id="count-boundary"),
        pytest.param(9, 7200, True, True, id="elapsed-boundary"),
    ],
)
def test_e11_formation_triggers_at_count_or_age(count, age_seconds, staged, due):
    rows = [episode(staged_at=NOW - timedelta(seconds=age_seconds))] if staged else []
    assert (
        formation_due(
            {"staged_since_last_formation": count},
            rows,
            NOW,
            formation_count=10,
            formation_interval=7200,
        )
        is due
    )


def formation_cluster(ids, **fields):
    return {
        "episode_ids": ids,
        "name": "Cache migration",
        "deliverable": "Cache migration",
        "independently_deliverable": True,
        "affects_existing_decisions": False,
        **fields,
    }


@pytest.mark.parametrize(
    ("selection", "expected"),
    [
        pytest.param("new", "new", id="new"),
        pytest.param("reuse", "topic-cache", id="reuse"),
        pytest.param("bad-name", None, id="bad-name"),
        pytest.param("duplicate-name", "new", id="one-topic-for-name-collision"),
        pytest.param("outside", None, id="episode-outside-batch"),
    ],
)
def test_e11_formation_validates_groups_targets_and_names(selection, expected):
    staged = [
        episode("alpha", staged_at=NOW),
        episode("beta", staged_at=NOW),
    ]
    topics = [topic("topic-cache", topic_name="Cache migration")] if selection == "reuse" else []
    outputs = {
        "new": [formation_cluster(["alpha", "beta"])],
        "reuse": [
            formation_cluster(["alpha", "beta"], topic_id="topic-cache", same_deliverable=True)
        ],
        "bad-name": [formation_cluster(["alpha", "beta"], name="2026-12-04 Cache migration")],
        "duplicate-name": [
            formation_cluster(["alpha"]),
            formation_cluster(["beta"], name="CACHE MIGRATION"),
        ],
        "outside": [formation_cluster(["not-in-this-space"])],
    }
    hub = Script({"clusters": outputs[selection]})
    plan = organize_staged(hub, staged, {"id": "lab-space"}, topics, now=NOW)
    if expected is None:
        assert plan["assignments"] == []
        if selection == "outside":
            assert "FORMATION_MODEL_UNAVAILABLE" in plan["warnings"]
        else:
            assert plan["formation"]["rejected"][0]["reason"] == "invalid_name"
        return
    [assignment] = plan["assignments"]
    if expected == "new":
        assert assignment["topic"]["version"] is None
        assert assignment["topic"]["topic_name"] == "Cache migration"
    else:
        assert assignment["topic"]["id"] == expected
    by_episode = {row["episode_id"]: row["status"] for row in plan["staged_updates"]}
    assert by_episode["alpha"] == "moved"
    assert by_episode["beta"] == ("active" if selection == "duplicate-name" else "moved")


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        pytest.param("member-decision", True, id="decision"),
        pytest.param("one-timeline", False, id="insufficient"),
        pytest.param("experience-two-turns", True, id="experience-plus-turns"),
        pytest.param("two-response-timeline", True, id="multiple-results"),
        pytest.param("disabled-decision", False, id="disabled"),
    ],
)
def test_e11_new_topic_requires_enabled_facts_and_verified_work(monkeypatch, mode, expected):
    types = {"timeline"} if mode == "disabled-decision" else {"timeline", "experience", "decision"}
    monkeypatch.setattr(config, "ENTRY_TYPES", frozenset(types))
    rows = {
        "member-decision": [
            {"kind": "decision", "origin": "member", "sources": [{"turn_ids": ["t"]}]}
        ],
        "one-timeline": [
            {
                "kind": "timeline",
                "origin": "delegated",
                "sources": [{"turn_ids": ["t"], "message_ids": ["a"]}],
            }
        ],
        "experience-two-turns": [
            {"kind": "experience", "origin": "delegated", "sources": [{"turn_ids": ["t", "v"]}]}
        ],
        "two-response-timeline": [
            {
                "kind": "timeline",
                "origin": "delegated",
                "sources": [{"turn_ids": ["t"], "message_ids": [mid]}],
            }
            for mid in ["a", "b"]
        ],
        "disabled-decision": [
            {"kind": "decision", "origin": "member", "sources": [{"turn_ids": ["t"]}]}
        ],
    }
    hub = Script({"clusters": [formation_cluster(["chosen"])]})
    result = organize_staged(
        hub, [episode("chosen", drafts=rows[mode])], {"id": "lab-space"}, [], now=NOW
    )
    assert bool(result["assignments"]) is expected
    if not expected:
        assert result["formation"]["rejected"][0]["reason"] == "insufficient_evidence"


@pytest.mark.parametrize("reattach", [True, False], ids=["attach", "keep-staging"])
def test_e11_rejected_formation_groups_use_per_episode_fallback(reattach):
    staged = episode("staged")
    hub = Script(
        {"clusters": [formation_cluster(["staged"], independently_deliverable=False)]},
        {
            "assignments": [
                choice(episode_id="staged")
                if reattach
                else {"episode_id": "staged", "action": "stage"}
            ]
        },
    )
    plan = organize_staged(
        hub,
        [staged],
        {"id": "lab-space"},
        [topic("topic-cache", topic_name="Cache migration")],
        now=NOW,
    )
    assert [call[0] for call in hub.calls] == ["episode.formation", "episode.assign.batch"]
    assert bool(plan["assignments"]) is reattach
    assert plan["staged_updates"][0]["status"] == ("moved" if reattach else "active")


@pytest.mark.parametrize(
    ("kind", "attempt", "days", "forced", "status", "observed_attempt"),
    [
        pytest.param("decision", 2, 0, False, "long_unassigned", 3, id="three-runs"),
        pytest.param("experience", 1, 7, False, "long_unassigned", 2, id="seven-days"),
        pytest.param("timeline", 2, 0, False, "archived", 3, id="timeline-archives"),
        pytest.param("timeline", 1, 6, False, "active", 2, id="keep-waiting"),
        pytest.param("timeline", 2, 0, True, "active", 2, id="flush-does-not-age"),
    ],
)
def test_e11_staging_expiration_by_age_or_attempt(
    kind, attempt, days, forced, status, observed_attempt
):
    ep = episode(
        "staged",
        staged_attempts=attempt,
        staged_at=NOW - timedelta(days=days),
        drafts=[{"kind": kind}],
    )
    plan = organize_staged(
        Script({"clusters": []}), [ep], {"id": "lab-space"}, [], now=NOW, count_attempt=not forced
    )
    [update] = plan["staged_updates"]
    assert (update["status"], update["attempts"]) == (status, observed_attempt)


def test_e11_limits_formation_batch_and_recalled_topics():
    rows = [episode(f"e{i}") for i in range(51)]
    candidates = [topic(f"topic-{i:02}", topic_name="Cache migration") for i in range(27)]
    for i, item in enumerate(rows):
        item["episode_summary"] += f" {candidates[i % 27]['id']}"
    hub = Script({"clusters": []})
    organize_staged(hub, rows, {"id": "lab-space"}, candidates, now=NOW)
    sent = hub.calls[0][2]
    assert (len(sent["episodes"]), len(sent["existing_topics"])) == (50, 24)


def test_e11_same_space_formation_lock_does_not_lock_other_spaces(review_db):
    db, store = review_db
    runtime = EpisodeAddRuntime(store, Script(), db)
    lock = runtime._formation_lock("lab-space")
    with lock:
        assert runtime.form_space("lab-space", force=True)["reason"] == "FORMATION_RUNNING"
        assert runtime.form_space("other-space", force=True)["reason"] == "NO_STAGED"


@pytest.mark.parametrize("mode", ["valid", "invalid-then-repair", "too-long", "fallback"])
def test_e12_metadata_validation_repair_truncate_and_fallback(mode):
    limits = replace(
        LIMITS, topic_summary=10, description_base=20, description_per_entry=5, description_cap=35
    )
    target = topic(
        "topic-cache",
        topic_name="缓存工程",
        decisions=[{"content": "缓存采用 32 个连接", "time": NOW}],
    )
    incoming = [
        episode(
            episode_summary="继续检查缓存",
            drafts=[{"kind": "decision", "content": "确认 32 个连接"}],
        )
    ]
    valid = {"summary": "缓存使用32个连接", "description": "继续检查缓存。"}
    invalid = {"summary": "使用 ghost.py 的 999 个连接", "description": "无原文佐证"}
    long = {"summary": "说明。" * 20, "description": "很长的内容。" * 20}
    scripted = {
        "valid": [valid],
        "invalid-then-repair": [invalid, valid],
        "too-long": [long, long],
        "fallback": [invalid, ModelError("synthetic metadata outage")],
    }
    hub = Script(*scripted[mode])
    metadata, warning = topic_metadata(hub, target, incoming, limits)
    assert len(hub.calls) == (1 if mode == "valid" else 2)
    assert "32" in str(hub.calls[0][2]["new_facts"])
    assert "ghost.py" not in str(metadata)
    assert count_units(metadata["topic_summary"]) <= 10
    assert count_units(metadata["topic_description"]) <= 30
    if mode in {"valid", "invalid-then-repair"}:
        assert warning is None and metadata["topic_summary"] == valid["summary"]
    elif mode == "too-long":
        assert warning.startswith("METADATA_TRUNCATED") and "previous_length" in hub.calls[1][2]
    else:
        assert warning.startswith("METADATA_FALLBACK") and "32" in metadata["topic_description"]


def seed_topic_for_plan(review_db):
    words = "Quartz cache migration"
    eid = accept_for_extraction(review_db, [{"role": "user", "message_id": "m", "content": words}])
    _, store = review_db
    with store.transaction() as cur:
        cur.execute("""
            INSERT INTO topics (id,space_id,topic_name,topic_summary,topic_description,
                                first_chat_time,last_chat_time)
            VALUES ('topic-cache','lab-space','Quartz cache migration','Old overview','Original',now(),now())
        """)
    run_stage(
        review_db,
        ExtractStep,
        AddStage.EXTRACT,
        Script({"episode_summary": words, "drafts": [draft("m", words)]}),
    )
    return eid


@pytest.mark.parametrize("fence", ["valid", "formation-race", "cleared", "deleted"])
def test_e12_topic_plan_commit_obeys_snapshot_fences(review_db, fence):
    eid = seed_topic_for_plan(review_db)
    db, store = review_db

    def update_snapshot():
        with store.transaction() as cur:
            if fence == "formation-race":
                cur.execute(
                    "UPDATE spaces SET formation_version=formation_version+1 WHERE id='lab-space'"
                )
            elif fence == "cleared":
                cur.execute("UPDATE spaces SET clear_time=clock_timestamp() WHERE id='lab-space'")
            elif fence == "deleted":
                cur.execute("DELETE FROM topics WHERE id='topic-cache'")

    def assign(_inputs):
        update_snapshot()
        return choice()

    hub = Script(
        assign, {"summary": "Quartz cache migration", "description": "Quartz cache migration"}
    )
    run_stage(review_db, TopicStep, AddStage.ORGANIZE_TOPICS, hub)
    state = stage_state(review_db, eid)
    with store.transaction(readonly=True) as cur:
        cur.execute("SELECT topic_summary,version FROM topics WHERE id='topic-cache'")
        current = cur.fetchone()
    if fence == "valid":
        assert (state["stage"], state["topic_id"]) == (4, "topic-cache")
        assert "episode.metadata" in [call[0] for call in hub.calls]
        plan = state["organize_result"].get("topic_plan")
        assert plan and plan["groups"]
        assert plan["topic_updates"]["topic-cache"]["topic_summary"] == "Quartz cache migration"
        assert (current["topic_summary"], current["version"]) == ("Old overview", 1)
    elif fence == "formation-race":
        assert (state["stage"], state["attempt"], state["topic_id"]) == (3, 0, None)
        assert state["next_retry_time"] is not None and state["lease_token"] is None
        assert current["topic_summary"] == "Old overview"
    elif fence == "cleared":
        assert (state["stage"], state["topic_id"]) == (5, None)
        assert state["error"] is None and current["topic_summary"] == "Old overview"
    else:
        assert state["topic_id"] is None and not (state["organize_result"] or {}).get("topic_plan")
        assert db.get_topics_detail(None, ["topic-cache"]) == []


def test_e11_quiet_formation_runs_on_timer_and_explicit_flush(review_db):
    db, store = review_db
    words = "Keep the synthetic staging ledger"
    identifier = accept_for_extraction(
        review_db, [{"role": "user", "message_id": "m", "content": words}]
    )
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
    run_stage(review_db, TopicStep, AddStage.ORGANIZE_TOPICS, Script())
    assert stage_state(review_db, identifier)["stage"] == 5
    hub = Script({"clusters": []}, {"clusters": []})
    now = datetime.now(timezone.utc)
    runtime = EpisodeAddRuntime(store, hub, db, clock=lambda: now + timedelta(minutes=5))
    assert runtime.form_due_spaces() == []
    assert runtime.flush("lab-space")["formation"]["ran"] is True
    runtime.now = lambda: now + timedelta(hours=3)
    assert runtime.form_due_spaces()[0]["ran"] is True
    assert [call[0] for call in hub.calls] == ["episode.formation", "episode.formation"]


def test_e12_metadata_reads_history_and_only_five_recent_timelines():
    target = topic(
        "topic-cache",
        decisions=[
            {
                "content": "目前采用新的缓存选择",
                "time": NOW.isoformat(),
                "history": [{"content": "以前采用旧版缓存选择", "time": NOW.isoformat()}],
            }
        ],
        timeline=[
            {"content": f"进展阶段第{i}条", "time": (NOW + timedelta(minutes=i)).isoformat()}
            for i in range(6)
        ],
    )
    hub = Script({"summary": "缓存调整", "description": "本批准备验收。"})
    _, warning = topic_metadata(hub, target, [episode(episode_summary="本批准备验收。", drafts=[])])
    assert warning is None
    facts = hub.calls[0][2]["current_facts"]
    assert facts[-5:] == [f"进展阶段第{i}条" for i in range(1, 6)]
    assert "以前采用旧版缓存选择" in facts


@pytest.mark.parametrize(
    ("decision_count", "enabled", "room"),
    [(1, ["decision"], 960), (29, ["decision"], 3000), (29, ["timeline"], 800)],
    ids=["per-entry-and-draft", "description-cap", "disabled-types-dont-add-room"],
)
def test_e12_metadata_limits_count_only_enabled_entries_and_drafts(decision_count, enabled, room):
    current = [
        {"content": "目前确认缓存变更", "time": NOW.isoformat()} for _ in range(decision_count)
    ]
    target = topic(
        "topic-cache",
        decisions=current,
        timeline=[{"content": "部署已完成", "time": NOW.isoformat()}],
    )
    writer = Script({"description": "正在验收", "summary": "缓存管理"})
    topic_metadata(
        writer,
        target,
        [episode(drafts=[{"kind": "decision", "content": "本轮决定更新缓存"}])],
        entry_types=enabled,
    )
    _, prompt, facts = writer.calls[0]
    assert "不超过 160 字" in prompt and f"不超过 {room} 字" in prompt
    assert ("目前确认缓存变更" in facts["current_facts"]) is ("decision" in enabled)
    assert ("本轮决定更新缓存" in facts["new_facts"]) is ("decision" in enabled)


def seed_timeline_episode(review_db, label):
    words = f"Quartz cache migration finished {label} check"
    eid = accept_for_extraction(
        review_db,
        [{"role": "user", "message_id": label, "content": words}],
        label=label,
    )
    run_stage(
        review_db,
        ExtractStep,
        AddStage.EXTRACT,
        Script({"episode_summary": words, "drafts": [draft(label, words, kind="timeline")]}),
    )
    return eid


def test_e10_unassigned_receipt_keeps_draft_without_publication(review_db):
    eid = seed_timeline_episode(review_db, "alpha")
    run_stage(review_db, TopicStep, AddStage.ORGANIZE_TOPICS, Script())
    staged = stage_state(review_db, eid)
    assert (staged["stage"], staged["topic_id"], staged["topic_ids"]) == (5, None, [])
    assert staged["drafts"][0]["source_refs"][0]["message_id"] == "alpha"
    _, store = review_db
    with store.transaction(readonly=True) as cur:
        cur.execute("SELECT count(*) AS count FROM project_entries")
        assert cur.fetchone()["count"] == 0


@pytest.mark.parametrize("checkpoint", ["before-s4", "after-s4"])
def test_e11_formation_carrier_controls_the_receipts_of_moved_episodes(review_db, checkpoint):
    old = seed_timeline_episode(review_db, "alpha")
    run_stage(review_db, TopicStep, AddStage.ORGANIZE_TOPICS, Script())
    carrier = seed_timeline_episode(review_db, "beta")
    hub = Script(
        {
            "clusters": [
                formation_cluster(
                    [old, carrier], name="Quartz cache", deliverable="Quartz cache migration"
                )
            ]
        },
        {"summary": "Quartz cache migration", "description": "Quartz cache migration"},
    )
    run_stage(review_db, TopicStep, AddStage.ORGANIZE_TOPICS, hub, formation_count=2)
    untouched = stage_state(review_db, old)
    planned = stage_state(review_db, carrier)
    assert planned["stage"] == 4 and untouched["stage"] == 5
    _, store = review_db
    if checkpoint == "before-s4":
        assert (untouched["topic_id"], untouched["topic_ids"]) == (None, [])
        plan = planned["organize_result"].get("topic_plan")
        assert plan and plan["groups"]
        with store.transaction(readonly=True) as cur:
            cur.execute("SELECT count(*) AS count FROM project_entries")
            assert cur.fetchone()["count"] == 0
    else:
        run_stage(review_db, EntryStep, AddStage.ORGANIZE_ENTRIES, Script())
        moved, committed = stage_state(review_db, old), stage_state(review_db, carrier)
        assert committed["stage"] == 5
        assert moved["topic_ids"] == committed["topic_ids"] == [committed["topic_id"]]
        assert moved["topic_id"] == committed["topic_id"]
        with store.transaction(readonly=True) as cur:
            cur.execute("SELECT count(*) AS count FROM project_entries WHERE entry_type='timeline'")
            assert cur.fetchone()["count"] == 2


@pytest.mark.parametrize("size", [20, 21], ids=["maximum", "too-long"])
def test_e11_new_topic_name_stops_at_twenty_characters(size):
    requested = "查" * size
    hub = Script({"clusters": [formation_cluster(["staged"], name=requested)]})
    result = organize_staged(hub, [episode("staged")], {"id": "lab-space"}, [], now=NOW)
    if size == 20:
        assert result["assignments"][0]["topic"]["topic_name"] == requested
    else:
        assert not result["assignments"]
        assert result["formation"]["rejected"][0]["reason"] == "invalid_name"
