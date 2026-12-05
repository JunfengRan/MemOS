"""Connect Add request identity and committed Episode data to the Get status read model."""

from types import SimpleNamespace

import pytest

from review_accept_runtime import accept, isolated_add, pair, snapshot, step_s1
from storage_fixtures import LAB_ENABLED
from test_review_extract import EMPTY_EXTRACT, Script, draft, release_retry_gate, run_stage
from test_review_topics import formation_cluster

from memos.project_dbs.item import AddStage
from memos.project_memory.add_queue.steps import EntryStep, ExtractStep, TopicStep
from memos.project_memory.add_view import RelationalProjectView
from memos.project_memory.judge import Answer, ModelError
from memos.project_memory.service import ProjectMemoryService
from memos.project_memory.store import RetrievalStore, Scope
from memos.project_memory.types import ProjectTaskStatus


pytestmark = LAB_ENABLED


def status(db, store, task_id):
    result = ProjectMemoryService(RelationalProjectView(store), db).task_status(task_id)
    assert result is not None
    return ProjectTaskStatus.model_validate(result)


def submit(acceptance, task_id, user_id, space_ids, *messages):
    return acceptance.accept(
        SimpleNamespace(
            task_id=task_id,
            user_id=user_id,
            space_ids=space_ids,
            session_id="scope",
            messages=list(messages),
        )
    )


def assert_status(db, store, task_id, expected_phase, open_messages, memory_ids=()):
    result = status(db, store, task_id)
    assert (result.task_id, result.status) == (task_id, expected_phase)
    project = result.memory_views.project
    assert (project.open_episode_messages, project.memory_ids) == (open_messages, list(memory_ids))
    assert project.metrics is not None
    return project


def test_merged_episode_status_counts_only_each_tasks_messages():
    with isolated_add() as (db, store, acceptance):
        mirror = db.create_space("p", "Mirror").id
        submit(acceptance, "first", "writer-a", ["s", mirror, "s"], *pair("first"))
        submit(acceptance, "second", "writer-b", ["s"], pair("second")[0])

        jobs = db.get_task_jobs("first")
        assert {job.space_id for job in jobs} == {"s", mirror}
        [shared] = [job for job in jobs if job.space_id == "s"]
        assert set(shared.task_ids) == {"first", "second"}
        assert acceptance.status("first", "writer-b") is None
        assert acceptance.status("second", "writer-a") is None
        assert acceptance.status("first", "writer-a")["task_id"] == "first"
        assert acceptance.status("second", "writer-b")["task_id"] == "second"
        assert ProjectMemoryService(RelationalProjectView(store), db).task_status("missing") is None

        assert_status(db, store, "first", "completed", 2)
        assert_status(db, store, "second", "completed", 1)
        assert acceptance.close_open("s", conversation_id="scope") == [shared.episode_id]

        first = assert_status(db, store, "first", "running", 2)
        second = assert_status(db, store, "second", "running", 0)
        assert first.metrics["closed_at"] is None
        assert second.metrics["closed_at"] is not None


def test_open_message_count_excludes_filtered_system_rows():
    with isolated_add() as (db, store, acceptance):
        ask, reply = pair("visible")
        accept(
            acceptance,
            "task",
            ask,
            {"role": "system", "message_id": "system", "content": "Synthetic instruction."},
            reply,
        )
        with store.transaction(readonly=True) as cursor:
            cursor.execute(
                "SELECT DISTINCT message_seq, message_id FROM messages ORDER BY message_seq"
            )
            assert [row["message_id"] for row in cursor.fetchall()] == [
                ask["message_id"],
                reply["message_id"],
            ]
        assert_status(db, store, "task", "completed", 2)


@pytest.mark.parametrize(
    ("switch_turn", "expected_ranges"),
    [
        pytest.param(
            "t1", [{"A": [1, 1]}, {"B": [2, 3], "C": [4, 4], "D": [5, 5]}], id="between-adds"
        ),
        pytest.param(
            "t2",
            [{"A": [1, 1], "B": [2, 2]}, {"B": [3, 3], "C": [4, 4], "D": [5, 5]}],
            id="inside-second-add",
        ),
    ],
)
def test_status_keeps_all_four_accepted_tasks_after_episode_split(switch_turn, expected_ranges):
    tasks = {
        "A": ("Start the export.",),
        "B": ("Retry the export.", "Switch to the migration."),
        "C": ("Verify the migration.",),
        "D": ("Record the migration result.",),
    }

    def judge(scope, state, questions):
        assert scope == "episode.switch"
        return {key: Answer(key, "yes" if key == switch_turn else "no") for key in questions}

    with isolated_add() as (db, store, acceptance):
        for task, contents in tasks.items():
            messages = [
                pair(f"{task}-{index}", question=text)[0] for index, text in enumerate(contents)
            ]
            assert accept(acceptance, task, *messages).task_id == task
        for task, contents in tasks.items():
            assert_status(db, store, task, "completed", len(contents))

        [original] = acceptance.close_open("s", conversation_id="scope")
        step_s1(db, store, SimpleNamespace(judge=judge))
        jobs = [row["job"] for row in snapshot(store)]
        assert jobs[0]["episode_id"] == original
        assert [job["organize_result"]["task_ranges"] for job in jobs] == expected_ranges

        service = ProjectMemoryService(RelationalProjectView(store), db)
        statuses = {task: service.task_status(task) for task in tasks}
        missing = [task for task, result in statuses.items() if result is None]
        assert missing == [], f"Accepted task IDs missing from Status after S1 split: {missing}"
        assert [(result["task_id"], result["status"]) for result in statuses.values()] == [
            (task, "running") for task in tasks
        ]
        assert [set(job["task_ids"]) for job in jobs] == [set(ranges) for ranges in expected_ranges]


def split_task(db, store, acceptance):
    first = pair("initial", question="Quartz cache migration finished the backend check.")
    second = pair("next", question="Quartz cache migration finished the load check.")
    accept(acceptance, "task", *first, *second)
    [original] = acceptance.close_open("s", conversation_id="scope")

    def judge(scope, state, questions):
        assert scope == "episode.switch"
        return {name: Answer(name, "yes") for name in questions}

    step_s1(db, store, SimpleNamespace(judge=judge))
    jobs = db.get_task_jobs("task")
    assert len(jobs) == 2
    assert original in {job.episode_id for job in jobs}
    assert all(job.stage == AddStage.EXTRACT and job.task_ids == ["task"] for job in jobs)
    assert [
        [row["episode"]["message_seq_start"], row["episode"]["message_seq_end"]]
        for row in snapshot(store)
    ] == [[1, 2], [3, 4]]
    assert sorted(
        job.organize_result.model_dump(mode="json")["task_ranges"]["task"] for job in jobs
    ) == [[1, 2], [3, 4]]
    return jobs, (first[0], second[0])


def test_split_task_status_stays_running_until_both_episodes_finish():
    with isolated_add() as (db, store, acceptance):
        jobs, _ = split_task(db, store, acceptance)
        first = assert_status(db, store, "task", "running", 0)
        assert {row["episode_id"] for row in first.metrics["episodes"]} == {
            job.episode_id for job in jobs
        }
        assert first.metrics["accepted_at"] is not None
        assert first.metrics["closed_at"] is not None
        assert first.metrics["completed_at"] is None

        run_stage((db, store), ExtractStep, AddStage.EXTRACT, Script(EMPTY_EXTRACT))
        assert_status(db, store, "task", "running", 0)
        run_stage((db, store), ExtractStep, AddStage.EXTRACT, Script(EMPTY_EXTRACT))

        result = assert_status(db, store, "task", "completed", 0)
        assert (
            result.metrics["accepted_at"]
            <= result.metrics["closed_at"]
            <= result.metrics["completed_at"]
        )
        assert [row["task_turns"] for row in result.metrics["episodes"]] == [1, 1]


@pytest.fixture
def formation_lifecycle():
    with isolated_add() as (db, store, acceptance):
        jobs, prompts = split_task(db, store, acceptance)

        def extraction(inputs):
            grounded = [row for row in prompts if row["content"] in str(inputs["episode"])]
            [row] = grounded
            return {
                "episode_summary": row["content"],
                "drafts": [draft(row["message_id"], row["content"], kind="timeline")],
            }

        for _ in jobs:
            run_stage((db, store), ExtractStep, AddStage.EXTRACT, Script(extraction))

        run_stage((db, store), TopicStep, AddStage.ORGANIZE_TOPICS, Script(), formation_count=2)
        hub = Script(
            {
                "clusters": [
                    formation_cluster(
                        [job.episode_id for job in jobs],
                        name="Quartz cache",
                        deliverable="Quartz cache migration",
                    )
                ]
            },
            {"summary": "Cache check", "description": "Quartz cache migration checks completed."},
        )
        run_stage((db, store), TopicStep, AddStage.ORGANIZE_TOPICS, hub, formation_count=2)
        yield db, store, acceptance


def publish(db, store):
    run_stage((db, store), EntryStep, AddStage.ORGANIZE_ENTRIES, Script())
    [topic] = db.list_topics("s").items
    return topic


def test_split_topic_receipt_uses_only_committed_topics_and_deduplicates(formation_lifecycle):
    db, store, acceptance = formation_lifecycle
    assert {job.stage for job in db.get_task_jobs("task")} == {
        AddStage.ORGANIZE_ENTRIES,
        AddStage.DONE,
    }
    assert_status(db, store, "task", "running", 0)

    topic = publish(db, store)
    assert topic.topic_name == "Quartz cache"
    assert {entry.content for entry in db.list_entries(topic.id, "timeline").items} == {
        "Quartz cache migration finished the backend check.",
        "Quartz cache migration finished the load check.",
    }
    assert [job.topic_ids for job in db.get_task_jobs("task")] == [[topic.id], [topic.id]]
    result = assert_status(db, store, "task", "completed", 0, [topic.id])
    assert result.metrics["completed_at"] is not None
    private = acceptance.status("task", "fixture")["memory_views"]
    assert (private["added"], private["updated"], private["deleted"]) == (0, 1, 0)


def test_get_hides_new_topic_until_publish(formation_lifecycle):
    db, store, _ = formation_lifecycle
    scope = Scope("p", ("s",))
    retrieval = RetrievalStore(db)
    before = retrieval.list_topics(scope, page=1, size=10, filters={})
    topic = publish(db, store)
    stored = retrieval.get(scope, topic.id)
    assert stored is not None
    assert stored["topic_summary"] == "Cache check"
    assert before["topic_detail_list"] == [], "S3 plan must remain hidden from List"


def test_public_counters_match_the_unique_committed_topic_receipt(formation_lifecycle):
    db, store, _ = formation_lifecycle
    topic = publish(db, store)
    result = status(db, store, "task")
    assert result.status == "completed"
    assert result.memory_views.project.memory_ids == [topic.id]
    views = result.memory_views.model_dump()
    assert {name: views.get(name) for name in ("added", "updated", "deleted")} == {
        "added": 0,
        "updated": 1,
        "deleted": 0,
    }


def test_failed_episode_is_reported_after_other_space_finishes():
    with isolated_add() as (db, store, acceptance):
        mirror = db.create_space("p", "Mirror").id
        submit(acceptance, "task", "writer", ["s", mirror], *pair("work"))
        acceptance.close_open("s", conversation_id="scope")
        acceptance.close_open(mirror, conversation_id="scope")
        job = step_s1(db, store, SimpleNamespace())
        for attempt in (1, 2, 3):
            run_stage(
                (db, store),
                ExtractStep,
                AddStage.EXTRACT,
                Script(ModelError("Synthetic extraction failure")),
            )
            [failed_space] = [
                item for item in db.get_task_jobs("task") if item.episode_id == job.episode_id
            ]
            if attempt < 3:
                assert failed_space.stage == AddStage.EXTRACT
                assert failed_space.attempt == attempt
                release_retry_gate((db, store), job.episode_id)
        assert failed_space.stage == AddStage.FAILED

        running = assert_status(db, store, "task", "running", 0)
        assert running.error is None
        assert running.metrics["completed_at"] is None

        step_s1(db, store, SimpleNamespace())
        run_stage((db, store), ExtractStep, AddStage.EXTRACT, Script(EMPTY_EXTRACT))
        failed = assert_status(db, store, "task", "failed", 0)
        assert failed.error is not None
        assert failed.error["message"] == "Synthetic extraction failure"
        assert failed.metrics["completed_at"] is not None


@pytest.mark.parametrize(
    ("personal", "project", "expected"),
    [
        ("completed", "completed", "completed"),
        ("failed", "completed", "failed"),
        ("waiting", "failed", "running"),
        ("completed", "running", "running"),
    ],
    ids=["complete", "failure", "waiting-priority", "running-project"],
)
def test_combined_status_and_receipts_fit_the_response_contract(personal, project, expected):
    from memos.api.handlers.project_view import merge_task_status

    personal_views = {"added": 3, "updated": 4, "deleted": 1}
    project_view = {"memory_ids": ["committed"], "open_episode_messages": 2}
    merged = merge_task_status(
        {"task_id": "task", "status": project, "memory_views": {"project": project_view}},
        SimpleNamespace(data=[{"status": personal, "memory_views": personal_views}]),
    )
    assert merged["memory_views"] == {**personal_views, "project": project_view}
    assert merged["status"] == expected
    assert ProjectTaskStatus.model_validate(merged).task_id == "task"
