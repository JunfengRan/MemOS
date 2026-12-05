"""Observable S4 merge, transaction and status branches of the 04 Dec review."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest

from stage_harness import connect_stage_db
from stage_writer import EntryWriter
from storage_fixtures import LAB_ENABLED

from memos.project_dbs.exceptions import SpaceClearedError, TopicNotFoundError, VersionConflictError
from memos.project_memory.add_merge import prepare_merge
from memos.project_memory.judge import ModelError


pytestmark = LAB_ENABLED
TIME = datetime(2026, 12, 1, tzinfo=timezone.utc)


class MergeModel:
    """Script the model's decision; the candidate still applies every business rule."""

    def __init__(self, *, decision=None, experience=None, same_object="yes"):
        self.decision = decision
        self.experience = experience
        self.same_object = same_object
        self.calls = []

    def write(self, scope, _prompt, inputs, *_args):
        self.calls.append((scope, deepcopy(inputs)))
        if scope == "dec.update":
            if callable(self.decision):
                return {"results": [self.decision(inputs)]}
            return {"results": [self.decision]}
        if scope == "exp.merge":
            return self.experience
        pytest.fail(f"Unexpected S4 model call: {scope}")

    def judge(self, scope, inputs, _questions):
        self.calls.append((scope, deepcopy(inputs)))
        assert scope == "dec.same_object"
        if self.same_object == "error":
            raise ModelError("synthetic same-object provider outage")
        return {"same": SimpleNamespace(value=self.same_object)}


def _draft(text, *, kind="decision", user="owner", ident="now", hour=10, **options):
    return {
        "draft_id": ident,
        "kind": kind,
        "content": text,
        "quote": text,
        "chat_time": (TIME + timedelta(hours=hour)).isoformat(),
        "authors": [user],
        "author_name": user,
        "reason_quote": "The project accepted the change.",
        "origin": "member",
        "source_refs": [
            {"message_id": ident, "source_path": "/content", "start": 0, "end": len(text)}
        ],
        **options,
    }


def _episode(ident, *drafts, conversation="conversation-new"):
    return {
        "id": ident,
        "space_id": "space",
        "conversation_id": conversation,
        "drafts": list(drafts),
        "first_chat_time": TIME.isoformat(),
        "last_chat_time": TIME.isoformat(),
    }


def _plan(*episodes, topic=None, metadata=None):
    return {
        "episode_id": episodes[0]["id"],
        "space_id": "space",
        "assignments": [
            {
                "topic": topic
                or {
                    "id": "topic_fixture",
                    "space_id": "space",
                    "version": 5,
                    "topic_name": "Backup policy",
                    "topic_summary": "Current backup policy",
                    "topic_description": "Review fixture",
                },
                "episodes": list(episodes),
                "metadata": metadata or {},
            }
        ],
        "staging": None,
        "staged_updates": [],
        "formation": None,
        "warnings": [],
    }


def _decision_topic(*, conflict=False, historical=False):
    topic = _plan(_episode("episode"))["assignments"][0]["topic"]
    entry = {
        "id": "decision-backup",
        "content": "Take one backup daily.",
        "time": TIME.isoformat(),
        "user_ids": ["owner"],
        "sources": [{"message_id": "original-daily", "quote": "Take one backup daily."}],
        "history": [],
        "conflicts": [],
    }
    if conflict:
        entry["conflicts"].append(
            {
                "id": "conflict-hourly",
                "seq": 1,
                "content": "Take one backup hourly.",
                "time": TIME.isoformat(),
                "user_ids": ["dissenter"],
                "sources": [{"message_id": "original-hourly", "quote": "Take one backup hourly."}],
            }
        )
    if historical:
        entry["history"].append(
            {
                "id": "archived-quarterly",
                "seq": 1,
                "content": "Take one backup quarterly.",
                "time": TIME.isoformat(),
                "user_ids": ["owner"],
                "sources": [
                    {"message_id": "original-quarterly", "quote": "Take one backup quarterly."}
                ],
            }
        )
    topic["decisions"] = [entry]
    return topic


def _reply(action, target="decision-backup", same_as=None):
    return {"n": 1, "action": action, "decision_id": target, "same_as": same_as}


def _result_topic(change):
    (edit,) = change["topics"]
    return edit["topic"]


@pytest.mark.parametrize("disabled", ["decision", "experience", "timeline"])
def test_disabled_entry_has_no_merge_or_commit_lane(disabled):
    kinds = ("decision", "experience", "timeline")
    plan = _plan(
        _episode("episode", *(_draft(f"synthetic {kind}", kind=kind, ident=kind) for kind in kinds))
    )
    model = MergeModel()
    changeset = prepare_merge(model, plan, entry_types=set(kinds) - {disabled})
    topic = _result_topic(changeset)
    for kind, key in (
        ("decision", "decisions"),
        ("experience", "experiences"),
        ("timeline", "timeline"),
    ):
        assert bool(topic[key]) == (kind != disabled)
        assert changeset["lanes"][kind] == ("skipped" if kind == disabled else "committed")
    assert model.calls == []


def test_drafts_are_sorted_by_time_then_episode_and_id_and_use_updated_snapshot():
    def rewrite(inputs):
        (current,) = inputs["decisions"]
        return _reply("rewrite", target=current["id"])

    model = MergeModel(decision=rewrite)
    plan = _plan(
        _episode("episode-z", _draft("Last by episode.", ident="first-id")),
        _episode(
            "episode-a",
            _draft("Second by draft ID.", ident="draft-z"),
            _draft("Oldest by time.", ident="draft-old", hour=1),
            _draft("First at tied time.", ident="draft-a"),
        ),
    )
    before = deepcopy(plan)
    (current,) = _result_topic(prepare_merge(model, plan, entry_types=("decision",)))["decisions"]
    merge_inputs = [inputs for scope, inputs in model.calls if scope == "dec.update"]
    assert [inputs["new"][0]["content"] for inputs in merge_inputs] == [
        "First at tied time.",
        "Second by draft ID.",
        "Last by episode.",
    ]
    assert [inputs["decisions"][0]["items"][0]["text"] for inputs in merge_inputs] == [
        "Oldest by time.",
        "First at tied time.",
        "Second by draft ID.",
    ]
    assert current["content"] == "Last by episode."
    assert plan == before


def test_timeline_replay_uses_stable_id_and_deduplicates_source():
    draft = _draft("Snapshot was published.", kind="timeline")
    plan = _plan(_episode("episode", draft))
    model = MergeModel()
    (first,) = _result_topic(prepare_merge(model, plan))["timeline"]
    (replay,) = _result_topic(prepare_merge(model, plan))["timeline"]
    assert first["id"] == replay["id"]
    second = {**draft, "draft_id": "another-extraction-id"}
    combined = _result_topic(prepare_merge(model, _plan(_episode("episode", draft, second))))
    assert len(combined["timeline"]) == 1, "Same original SourceRef must not add a second timeline"
    assert combined["timeline"][0]["source_refs"] == draft["source_refs"]
    assert model.calls == []


@pytest.mark.parametrize(
    "basis", ["no-candidate", "different-matter", "different-object", "sibling"]
)
def test_adds_distinct_decision_with_provenance(basis):
    topic = None if basis == "no-candidate" else _decision_topic()
    reply = _reply("rewrite")
    if basis == "different-matter":
        reply = _reply("add", target=None)
    same_object = "no" if basis == "different-object" else "yes"
    if basis == "sibling":
        topic["decisions"][0]["sources"].append({"message_id": "now", "quote": "Both clauses."})
        topic["decisions"][0]["source"] = {"message_id": "now", "quote": "Both clauses."}
    draft = _draft("Encrypt backups.", citations=["observed-key"])
    model = MergeModel(decision=reply, same_object=same_object)
    plan = _plan(_episode("current-episode", draft), topic=topic)
    decisions = _result_topic(prepare_merge(model, plan))["decisions"]
    assert [row["content"] for row in decisions] == [
        *(["Take one backup daily."] if topic else []),
        "Encrypt backups.",
    ]
    new = decisions[-1]
    assert new["citations"] == ["observed-key"]
    assert new["sources"][0]["message_id"] == "now"
    assert new["sources"][0]["quote"] == "Encrypt backups."
    assert (
        new["id"]
        == _result_topic(prepare_merge(MergeModel(decision=reply, same_object=same_object), plan))[
            "decisions"
        ][-1]["id"]
    )


@pytest.mark.parametrize("target", ["current", "existing-conflict"])
def test_support_is_added_to_the_matching_conclusion(target):
    basis = _decision_topic(conflict=True)
    conflict = target == "existing-conflict"
    quote = "Take one backup hourly." if conflict else "Take one backup daily."
    draft = _draft(quote, user="supporter")
    model = MergeModel(decision=_reply("join", same_as="c1" if conflict else "current"))
    (current,) = _result_topic(
        prepare_merge(model, _plan(_episode("episode", draft), topic=basis))
    )["decisions"]
    assert current["id"] == "decision-backup"
    assert current["content"] == "Take one backup daily."
    assert current["user_ids"] == (["owner"] if conflict else ["owner", "supporter"])
    (dissent,) = current["conflicts"]
    assert dissent["user_ids"] == (["dissenter", "supporter"] if conflict else ["dissenter"])
    if conflict:
        assert current["sources"] == basis["decisions"][0]["sources"]


def test_switching_support_archives_the_empty_conclusion():
    basis = _decision_topic(conflict=True)
    draft = _draft("Take one backup daily.", user="dissenter")
    model = MergeModel(decision=_reply("join", same_as="current"))
    (decision,) = _result_topic(
        prepare_merge(model, _plan(_episode("episode", draft), topic=basis))
    )["decisions"]
    assert set(decision["user_ids"]) == {"owner", "dissenter"}
    assert decision["conflicts"] == []
    (archived,) = decision["history"]
    assert archived["content"] == "Take one backup hourly."
    assert archived["user_ids"] == ["dissenter"]
    assert any(source["message_id"] == "original-hourly" for source in archived["sources"])


@pytest.mark.parametrize(
    ("user", "has_conflict", "adopt"),
    [
        ("owner", False, False),
        ("owner", True, False),
        ("different-member", False, False),
        ("different-member", True, False),
        ("different-member", True, True),
    ],
    ids=[
        "same-no-conflict",
        "same-has-conflict",
        "other-no-conflict",
        "other-has-conflict",
        "adopt",
    ],
)
def test_update_keeps_decision_id_and_archives_all_superseded_conclusions(
    user, has_conflict, adopt
):
    basis = _decision_topic(conflict=has_conflict)
    new = "Take one backup hourly." if adopt else "Take one backup weekly."
    model = MergeModel(
        decision=_reply("resolve" if adopt else "rewrite", same_as="c1" if adopt else None)
    )
    final = user != "owner"
    quote = f"We have settled on this policy: {new}" if final else new
    draft = _draft(quote, user=user, content=new, final=final)
    (current,) = _result_topic(
        prepare_merge(model, _plan(_episode("episode", draft), topic=basis))
    )["decisions"]
    assert current["id"] == "decision-backup"
    assert current["content"] == new
    assert set(current["user_ids"]) == ({user, "dissenter"} if adopt else {user})
    assert current["conflicts"] == []
    history = {row["content"]: row for row in current["history"]}
    assert len(current["history"]) == 1 + has_conflict
    assert history.keys() == {
        *(["Take one backup hourly."] if has_conflict else []),
        "Take one backup daily.",
    }
    if has_conflict:
        archived = history["Take one backup hourly."]
        assert archived["id"] == "conflict-hourly"
        assert archived["user_ids"] == ["dissenter"]
        assert archived["source"]["message_id"] == "original-hourly"
        assert archived["change_source"]["message_id"] == "now"
        assert archived["reason"]
    assert any(source["message_id"] == "now" for source in current["sources"])


@pytest.mark.parametrize("has_conflict", [False, True], ids=["no-conflict", "has-conflict"])
def test_ordinary_non_owner_statement_keeps_the_current_conclusion(has_conflict):
    basis = _decision_topic(conflict=has_conflict)
    draft = _draft("Take one backup weekly.", user="different-member")
    model = MergeModel(decision=_reply("rewrite"))
    (current,) = _result_topic(
        prepare_merge(model, _plan(_episode("episode", draft), topic=basis))
    )["decisions"]
    assert current["id"] == "decision-backup"
    assert (current["content"], current["user_ids"]) == ("Take one backup daily.", ["owner"])
    assert current["history"] == []
    conflicts = {row["content"]: row["user_ids"] for row in current["conflicts"]}
    expected = {draft["quote"]: ["different-member"]}
    if has_conflict:
        expected["Take one backup hourly."] = ["dissenter"]
    assert conflicts == expected


def test_ordinary_support_for_another_option_does_not_settle_the_disagreement():
    basis = _decision_topic(conflict=True)
    draft = _draft("Take one backup hourly.", user="different-member", final=False)
    model = MergeModel(decision=_reply("resolve", same_as="c1"))
    (current,) = _result_topic(
        prepare_merge(model, _plan(_episode("episode", draft), topic=basis))
    )["decisions"]
    assert (current["content"], current["user_ids"]) == ("Take one backup daily.", ["owner"])
    assert current["history"] == []
    (conflict,) = current["conflicts"]
    assert conflict["id"] == "conflict-hourly"
    assert set(conflict["user_ids"]) == {"dissenter", "different-member"}


def test_explicit_rewrite_archives_the_conflict_it_absorbs():
    basis = _decision_topic(conflict=True)
    draft = _draft(
        "We have settled on hourly backups with verification.", user="different-member", final=True
    )
    model = MergeModel(decision={**_reply("rewrite"), "adopts": "c1"})
    (current,) = _result_topic(
        prepare_merge(model, _plan(_episode("episode", draft), topic=basis))
    )["decisions"]
    assert (current["id"], current["content"]) == ("decision-backup", draft["content"])
    assert current["conflicts"] == []
    assert set(current["user_ids"]) == {"different-member", "dissenter"}
    old, absorbed = current["history"]
    assert old["content"] == "Take one backup daily."
    assert (absorbed["id"], absorbed["content"]) == ("conflict-hourly", "Take one backup hourly.")
    assert absorbed["source"]["message_id"] == "original-hourly"
    assert absorbed["change_source"]["message_id"] == "now"
    assert absorbed["reason"]


@pytest.mark.parametrize(
    "existing", [False, True], ids=["new-conflict", "rewrite-existing-conflict"]
)
def test_conflict_is_durable_and_replaced_statement_is_archived(existing):
    basis = _decision_topic(conflict=existing)
    draft = _draft("Take one backup weekly.", user="dissenter")
    model = MergeModel(decision=_reply("conflict"))
    (current,) = _result_topic(
        prepare_merge(model, _plan(_episode("episode", draft), topic=basis))
    )["decisions"]
    assert current["content"] == "Take one backup daily."
    assert current["user_ids"] == ["owner"]
    (conflict,) = current["conflicts"]
    assert conflict["content"] == draft["quote"]
    assert conflict["user_ids"] == ["dissenter"]
    conflict_sources = conflict.get("sources") or [conflict.get("source", {})]
    assert any(source.get("message_id") == "now" for source in conflict_sources)
    if existing:
        assert conflict["id"] == "conflict-hourly"
        (archived,) = current["history"]
        assert archived["content"] == "Take one backup hourly."
        archived_sources = archived.get("sources") or [archived.get("source", {})]
        assert any(source.get("message_id") == "original-hourly" for source in archived_sources)


def test_history_is_visible_for_matching_only():
    basis = _decision_topic(historical=True)
    model = MergeModel(decision=_reply("join", same_as="archived-quarterly"))
    plan = _plan(_episode("episode", _draft("Take one backup quarterly.")), topic=basis)
    try:
        (current,) = _result_topic(prepare_merge(model, plan))["decisions"]
    except ModelError:
        pass  # explicit rejection also prevents targeting the historical row
    else:
        assert current["id"] == "decision-backup"
        assert current["history"][0] == basis["decisions"][0]["history"][0]
        assert current["content"] == basis["decisions"][0]["content"]
    inputs = next(payload for scope, payload in model.calls if scope == "dec.update")
    (snapshot,) = inputs["decisions"]
    assert [row["text"] for row in snapshot["history"]] == ["Take one backup quarterly."]
    assert {row["item"] for row in snapshot["items"]} == {"current"}


@pytest.mark.parametrize(
    "signal",
    ["test", "build", "review", "user", "missing-witness", "agent-note"],
)
def test_experience_validation_and_new_confidence(signal):
    card = {
        "principle": "Run the verification.",
        "validation": "Fixture passed",
        "validation_witnessed": signal not in ("missing-witness", "agent-note"),
        "signal": "test" if signal == "missing-witness" else signal,
        "status": "verified",
    }
    draft = _draft(
        "Run the verification.",
        kind="experience",
        card=card,
        signal="agent_note" if signal == "agent-note" else "",
    )
    (result,) = _result_topic(prepare_merge(MergeModel(), _plan(_episode("episode", draft))))[
        "experiences"
    ]
    assert result["confidence"] == pytest.approx(0.5)
    assert result["exp_status"] == ("verified" if card["validation_witnessed"] else "candidate")
    if signal == "agent-note":
        assert result["sources"][-1]["signal"] == "agent_note"


def _experience_plan(action, *, same_conversation=False, confidence=0.5, proof=True, steps=2):
    initial = _draft(
        "Write checks.",
        kind="experience",
        ident="old",
        hour=1,
        card={
            "principle": "Write checks.",
            "validation": "Fixture passed",
            "validation_witnessed": True,
            "signal": "test",
            "status": "verified",
        },
    )
    old_plan = _plan(_episode("old-episode", initial, conversation="initial"))
    current = _result_topic(prepare_merge(MergeModel(), old_plan))
    (card,) = current["experiences"]
    card["confidence"] = confidence
    new = _draft(
        "Write extra checks.",
        kind="experience",
        ident="new",
        card={
            "principle": "Write extra checks.",
            "validation": "New fixture passed",
            "validation_witnessed": proof,
            "signal": "test",
            "status": "verified",
        },
    )
    merged = {"principle": "\n".join(f"{i}. Check item {i}" for i in range(1, steps + 1))}
    response = {"action": action, "target_id": card["id"], "card": merged, "reason": "review"}
    episode = _episode("episode", new, conversation="initial" if same_conversation else "another")
    return _plan(episode, topic=current), MergeModel(experience=response), card["id"]


@pytest.mark.parametrize(
    ("action", "same", "initial", "expected"),
    [
        ("confirm", False, 0.5, 0.55),
        ("confirm", True, 0.5, 0.5),
        ("update", False, 0.5, 0.60),
        ("update", False, 0.92, 0.95),
        ("refute", False, 0.5, 0.30),
    ],
    ids=["cross-conversation", "same-conversation", "update", "confidence-cap", "refute"],
)
def test_experience_confidence_and_history(action, same, initial, expected):
    plan, model, ident = _experience_plan(action, same_conversation=same, confidence=initial)
    (card,) = _result_topic(prepare_merge(model, plan))["experiences"]
    assert card["id"] == ident and card["confidence"] == pytest.approx(expected)
    assert len(card["history"]) == (0 if action == "confirm" else 1)
    if action != "confirm":
        assert card["history"][0]["card"]["principle"] == "Write checks."


@pytest.mark.parametrize(
    ("action", "proof", "steps"),
    [("refute", False, 2), ("update", False, 2), ("update", True, 9)],
    ids=["unwitnessed-refutation", "unwitnessed-update-of-verified", "more-than-eight-steps"],
)
def test_experience_guard_retains_existing_card_and_stores_independent_candidate(
    action, proof, steps
):
    plan, model, ident = _experience_plan(action, proof=proof, steps=steps)
    cards = _result_topic(prepare_merge(model, plan))["experiences"]
    old, new = sorted(cards, key=lambda card: card["id"] != ident)
    assert old["id"] == ident and old["card"]["principle"] == "Write checks."
    assert old["confidence"] == new["confidence"] == pytest.approx(0.5)
    assert new["id"] != ident and new["exp_status"] == "candidate"


@pytest.fixture
def writer():
    with connect_stage_db() as db:
        yield EntryWriter(db)


def _write(writer, change):
    with writer.db.transaction() as cursor:
        return writer.write_change_set(cursor, change, entry_lanes=True)


def _timeline(writer, content="Verification completed.", *, ident=None, time=TIME, version=1):
    return writer.models.Timeline(
        id=ident or f"timeline-{uuid4().hex}",
        content=content,
        chat_time=time,
        user_ids=["owner"],
        version=version,
    )


def _experience(writer, *, ident=None, version=1, principle="Verify backup restore."):
    return writer.models.Experience(
        id=ident or f"experience-{uuid4().hex}",
        content=principle,
        chat_time=TIME,
        user_ids=["owner"],
        version=version,
        extra={
            "card": {"task_intent": "Restore", "problem": "Slow backups", "principle": principle}
        },
    )


def _stored_decision(writer, *, version=1, **options):
    return writer.models.Decision(
        id=writer.decision_id,
        content="Weekly backup",
        chat_time=TIME,
        user_ids=["owner"],
        version=version,
        **options,
    )


def test_s4_versioned_lanes_and_timeline_replay(writer):
    writer.seed_decision("Daily backup", TIME, version=4)
    experience = _experience(writer)
    timeline = _timeline(writer)
    _write(writer, writer.change([_stored_decision(writer, version=4), experience, timeline]))
    rows = {row["id"]: row for row in writer.entries()}
    assert rows[writer.decision_id]["content"] == "Weekly backup"
    assert rows[writer.decision_id]["version"] == 5
    assert rows[experience.id]["version"] == 1
    updated = _experience(writer, ident=experience.id, principle="Restore and verify backup.")
    replay = _timeline(writer, "Replays must not edit history.", ident=timeline.id, version=999)
    _write(writer, writer.change([updated, replay]))
    rows = {row["id"]: row for row in writer.entries()}
    assert rows[experience.id]["version"] == 2
    assert "Restore and verify backup." in rows[experience.id]["content"]
    assert rows[timeline.id]["content"] == timeline.content and rows[timeline.id]["version"] == 1


@pytest.mark.parametrize("lane", ["decision", "experience"])
def test_optimistic_entry_failure_rolls_back_successful_other_lanes_and_header(writer, lane):
    writer.seed_decision("Daily backup", TIME, version=3)
    experience = _experience(writer)
    _write(writer, writer.change([experience]))
    before = writer.entries()
    topic = writer.topic_row()
    change = writer.change(
        [
            _stored_decision(writer, version=2 if lane == "decision" else 3),
            _experience(writer, ident=experience.id, version=2 if lane == "experience" else 1),
            _timeline(writer),
        ],
        source_session="failed-source",
        last_chat_time=TIME + timedelta(days=1),
    )
    with pytest.raises(VersionConflictError, match=lane):
        _write(writer, change)
    assert writer.entries() == before
    assert writer.topic_row() == topic


def test_s4_has_separate_savepoints_in_one_transaction(writer, monkeypatch):
    from contextlib import contextmanager

    from memos.project_dbs import postgres_writer

    observed = []
    underlying = postgres_writer.tuple_cursor

    class CursorRecorder:
        def __init__(self, cur):
            self.cur = cur

        def __getattr__(self, name):
            return getattr(self.cur, name)

        def execute(self, statement, *args):
            if isinstance(statement, str) and "SAVEPOINT" in statement:
                observed.append(statement)
            return self.cur.execute(statement, *args)

    @contextmanager
    def recorder(cur):
        with underlying(cur) as real:
            yield CursorRecorder(real)

    monkeypatch.setattr(postgres_writer, "tuple_cursor", recorder)
    _write(
        writer, writer.change([_stored_decision(writer), _experience(writer), _timeline(writer)])
    )
    assert len(writer.entries()) == 3
    savepoints = [command for command in observed if command.startswith("SAVEPOINT ")]
    assert len(savepoints) == 3 and len(set(savepoints)) == 3
    assert [command for command in observed if command.startswith("RELEASE ")] == [
        f"RELEASE {command}" for command in savepoints
    ]


@pytest.mark.parametrize("when", ["before", "equal", "after"])
def test_writer_checks_space_clear_time_including_equal_boundary(writer, when):
    writer.db.query(
        "UPDATE project_memory.spaces SET clear_time=%s WHERE id=%s", (TIME, writer.db.space)
    )
    change = writer.change([_timeline(writer)], source_session="post-clear")
    change.accept_time = TIME + timedelta(seconds={"before": -1, "equal": 0, "after": 1}[when])
    if when == "after":
        _write(writer, change)
        assert len(writer.entries()) == 1
        assert writer.topic_row()["conversation_ids"] == ["post-clear"]
    else:
        before = writer.topic_row()
        with pytest.raises(SpaceClearedError):
            _write(writer, change)
        assert writer.entries() == [] and writer.topic_row() == before


def test_writer_drops_plan_for_missing_topic(writer):
    change = writer.change([_timeline(writer)])
    writer.db.query("DELETE FROM project_memory.topics WHERE id=%s", (writer.topic_id,))
    with pytest.raises(TopicNotFoundError):
        _write(writer, change)
    assert writer.entries() == []


def _conflict(writer):
    ident = f"conflict-{uuid4().hex}"
    writer.db.query(
        """INSERT INTO project_memory.project_entries
           (id,topic_id,space_id,entry_type,status,parent_decision_id,content,chat_time,user_ids,extra)
           VALUES (%s,%s,%s,'decision',2,%s,'Hourly backup',%s,ARRAY['dissenter'],
                   '{"source":{"message_id":"hourly","quote":"Hourly backup","user_ids":["dissenter"]}}')""",
        (ident, writer.topic_id, writer.db.space, writer.decision_id, TIME),
    )
    return ident


def _history_card(writer, *, ident=None, content="Daily backup", user="owner", message="daily"):
    source = {"message_id": message, "quote": content, "user_ids": [user]}
    change_source = {"message_id": "weekly", "quote": "Weekly backup"}
    if "change_source" in writer.models.DecisionCard.model_fields:
        provenance = {"source": source, "change_source": change_source}
    else:
        provenance = {"sources": [source], "change_sources": [change_source]}
    return {
        "id": ident,
        "content": content,
        "chat_time": TIME,
        "user_ids": [user],
        "reason": "Decision was replaced.",
        **provenance,
    }


def test_writer_archives_resolved_conflict_in_place(writer):
    writer.seed_decision("Daily backup", TIME)
    ident = _conflict(writer)
    before = next(row for row in writer.entries() if row["id"] == ident)
    change = _stored_decision(
        writer,
        history=[
            _history_card(writer),
            _history_card(
                writer, ident=ident, content="Hourly backup", user="dissenter", message="hourly"
            ),
        ],
    )
    _write(writer, writer.change([change]))
    rows = {row["id"]: row for row in writer.entries()}
    assert rows[writer.decision_id]["status"] == 0
    assert rows[ident]["status"] == 1 and rows[ident]["parent_decision_id"] == writer.decision_id
    assert rows[ident]["content"] == before["content"]
    assert rows[ident]["user_ids"] == before["user_ids"]
    assert rows[ident]["extra"]["source"] == before["extra"]["source"]
    assert rows[ident]["extra"]["change_source"]["message_id"] == "weekly"
    assert rows[ident]["extra"]["reason"] == "Decision was replaced."
    assert len(rows) == 3


def test_writer_revises_existing_conflict_and_keeps_old_content_in_history(writer):
    writer.seed_decision("Daily backup", TIME)
    ident = _conflict(writer)
    current, _ = writer.entries()
    source = {"message_id": "two-hours", "quote": "Backup every two hours"}
    if "source" in writer.models.ConflictCard.model_fields:
        provenance = {"source": source}
    else:
        provenance = {"sources": [source]}
    change = writer.models.Decision(
        id=writer.decision_id,
        content=current["content"],
        chat_time=TIME,
        user_ids=["owner"],
        version=current["version"],
        history=[
            _history_card(writer, content="Hourly backup", user="dissenter", message="hourly")
        ],
        conflicts=[
            {
                "id": ident,
                "content": "Backup every two hours",
                "chat_time": TIME + timedelta(hours=1),
                "user_ids": ["dissenter"],
                **provenance,
            }
        ],
    )
    _write(writer, writer.change([change]))
    after, archived, revised = writer.entries()
    assert after["content"] == "Daily backup"
    assert revised["id"] == ident and revised["content"] == "Backup every two hours"
    assert archived["id"] != ident and archived["content"] == "Hourly backup"
    assert revised["extra"].get("source", {}).get("message_id") == "two-hours"


def test_writer_rejects_same_member_in_current_and_conflict(writer):
    writer.seed_decision("Daily backup", TIME)
    before = writer.entries()
    with pytest.raises((ValueError, AssertionError)):
        change = _stored_decision(
            writer,
            conflicts=[{"content": "Hourly backup", "chat_time": TIME, "user_ids": ["owner"]}],
        )
        _write(writer, writer.change([change]))
    assert writer.entries() == before


def test_topic_header_changes_version_while_sources_and_time_merge_independently(writer):
    newer = TIME + timedelta(hours=1)
    first = writer.change([_timeline(writer)], source_session="session-new", last_chat_time=newer)
    first.updates[0].topic_summary = "Restore checked."
    first.updates[0].topic_description = "Published after verification."
    first.updates[0].anchors = [
        writer.models.JsonPart.model_validate(
            {"key": "backup", "observation_id": "observed-new", "source_refs": [{"id": "new"}]}
        )
    ]
    _write(writer, first)
    assert writer.topic_row()["version"] == writer.topic_version + 1
    second = writer.change([_timeline(writer)], source_session="session-old", last_chat_time=TIME)
    second.updates[0].anchors = [
        writer.models.JsonPart.model_validate(
            {"key": "backup", "observation_id": "observed-old", "source_refs": [{"id": "old"}]}
        ),
        writer.models.JsonPart.model_validate({"key": "restore", "observation_id": "restore"}),
    ]
    _write(writer, second)
    assert writer.topic_row() == {
        "conversation_ids": ["session-new", "session-old"],
        "last_chat_time": newer,
        "version": writer.topic_version + 1,
    }
    [topic] = writer.db.query(
        "SELECT anchors, anchor_keys FROM project_memory.topics WHERE id=%s", (writer.topic_id,)
    )
    assert set(topic["anchor_keys"]) == {"backup", "restore"}
    anchors = {anchor["key"]: anchor for anchor in topic["anchors"]}
    assert set(anchors) == {"backup", "restore"}
    assert set(anchors["backup"]["observation_ids"]) == {"observed-new", "observed-old"}
    assert {ref["id"] for ref in anchors["backup"]["source_refs"]} == {"new", "old"}


def test_experience_below_threshold_is_not_a_merge_candidate():
    plan, model, ident = _experience_plan("refute", confidence=0.25)
    after = _result_topic(prepare_merge(model, plan))
    (retired,) = after["experiences"]
    assert retired["confidence"] == pytest.approx(0.05)
    fresh = _draft("Validate the plan from scratch.", kind="experience", ident="new-candidate")
    following = MergeModel()
    result = _result_topic(prepare_merge(following, _plan(_episode("next", fresh), topic=after)))
    assert following.calls == [], "A retired card must not reach the experience matcher"
    assert sorted(card["confidence"] for card in result["experiences"]) == pytest.approx(
        [0.05, 0.5]
    )
    assert any(card["id"] == ident for card in result["experiences"])


@pytest.fixture
def live_status():
    from stage_harness import connect_live_stage

    yield from connect_live_stage()


def test_status_counts_open_message_once_across_spaces_without_completion_time(live_status):
    lab = live_status
    other = lab.create_space()
    task, session = f"task-{uuid4().hex}", f"session-{uuid4().hex}"
    lab.require_accepted(
        lab.add(
            [
                {"role": "user", "content": "A synthetic status request stays open."},
                {"role": "assistant", "content": "The response belongs to the same task."},
            ],
            task=task,
            session=session,
            spaces=[lab.space, other],
        )
    )
    task_status = lab.task_status(task)
    assert task_status["status"] == "completed"
    details = task_status["memory_views"]["project"]
    assert details.get("open_episode_messages") == 2
    assert details.get("metrics", {}).get("completed_at", "missing metrics") is None
    assert details["memory_ids"] == []


def test_task_metrics_attribute_usage_by_turn_characters_and_finish_time():
    from memos.project_memory.add_metrics import attribute, episode_timeline, turn_weights

    rows = [
        {"episode_id": "episode", "task_id": "small", "turn_id": "a"},
        {"episode_id": "episode", "task_id": "big", "turn_id": "b"},
    ]
    sizes = {("episode", "a"): 10, ("episode", "b"): 30}
    weights, counts, _ = turn_weights(rows, sizes)
    events = [
        {"event": "opened", "at": TIME},
        {"event": "closed", "at": TIME + timedelta(seconds=3)},
        {"event": "published", "at": TIME + timedelta(seconds=3)},
        {
            "event": "claimed",
            "at": TIME + timedelta(seconds=4),
            "stage": "extract",
            "attempt": 0,
            "detail": {"token": "extract-lease"},
        },
        {
            "event": "stage_done",
            "at": TIME + timedelta(seconds=5),
            "stage": "extract",
            "detail": {
                "token": "extract-lease",
                "run_ms": 1000,
                "usage": [
                    {
                        "model": "fixture",
                        "kind": "chat",
                        "total_tokens": 120,
                        "prompt_tokens": 80,
                        "completion_tokens": 40,
                    },
                ],
            },
        },
        {
            "event": "finished",
            "at": TIME + timedelta(seconds=5),
            "detail": {"outcome": "committed"},
        },
    ]
    timeline = episode_timeline({"id": "episode", "state": "done"}, events)
    usage = attribute(timeline["usage"], weights["episode"])
    assert timeline["queue_ms"] == timeline["run_ms"] == 1000
    assert timeline["buffer_ms"] == 3000
    assert timeline["finished_at"] == (TIME + timedelta(seconds=5)).isoformat()
    assert counts["episode"] == {"small": 1, "big": 1}
    assert usage["small"][0]["total_tokens"] == 30
    assert usage["big"][0]["total_tokens"] == 90
