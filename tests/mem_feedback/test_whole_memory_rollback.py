"""Measure whole-memory update and snapshot restore.

One memory string holds several independent facts. Feedback update and
history restore both write that entire string. The character-set gate does
not require an uncorrected fact to remain in the new text.
"""

from unittest.mock import Mock
from uuid import uuid4

from memos.mem_feedback.feedback import MemFeedback
from memos.mem_feedback.utils import estimate_tokens, should_keep_update
from memos.memories.textual.item import (
    ArchivedTextualMemory,
    TextualMemoryItem,
    TreeNodeTextualMemoryMetadata,
)


IDENTITY = "用户的职业是小学语文教师，在北京市海淀区一所公办小学任教。"
IDENTITY_CORRECTED = "用户的职业是初中数学教师，在北京市海淀区一所公办中学任教。"
PREFERENCE = "用户偏好在周末阅读纸质书，尤其是长篇纪实文学。"
PLAN = "用户计划在2026年5月去杭州看望姐姐，并停留一个周末。"
PLAN_LATER = "用户计划在2026年8月去成都参加教研会，并停留三天。"
RELATION = "用户的姐姐住在杭州西湖区，两人每月通话一次。"
FILLER = (
    "用户在最近几次对话里还谈到备课、课堂提问、学生作文批改、家长会安排、教研组讨论、"
    "阅读清单、图书馆借阅、下班后的步行、晚饭时间、以及把工作笔记整理成周报。"
    "这些内容描述的是日常工作与生活节奏，不包含出行日期，也不包含探望安排。"
) * 2

ORIGINAL = "".join([IDENTITY, PREFERENCE, PLAN, RELATION, FILLER])
JOB_CORRECTED = "".join([IDENTITY_CORRECTED, PREFERENCE, PLAN, RELATION, FILLER])
JOB_AND_PLAN = "".join([IDENTITY_CORRECTED, PREFERENCE, PLAN_LATER, RELATION, FILLER])
PLAN_DROPPED = "".join([IDENTITY, PREFERENCE, RELATION, FILLER])


def _character_change_ratio(old_text: str, new_text: str) -> float:
    """Same character-set Jaccard distance used by should_keep_update."""
    old_chars = set(old_text)
    new_chars = set(new_text)
    union = len(old_chars | new_chars)
    if union == 0:
        return 0.0
    return 1 - (len(old_chars & new_chars) / union)


def _feedback(memory_version_switch: str) -> MemFeedback:
    feedback = MemFeedback.__new__(MemFeedback)
    feedback.embedder = Mock()
    feedback.embedder.config.embedding_dims = 4
    feedback.embedder.embed.return_value = [[0.0, 0.0, 0.0, 0.0]]
    feedback.graph_store = Mock()
    feedback.mem_reader = Mock()
    feedback.mem_reader.memory_version_switch = memory_version_switch
    return feedback


def _item(memory_id: str, text: str, snapshot: str) -> TextualMemoryItem:
    return TextualMemoryItem(
        id=memory_id,
        memory=text,
        metadata=TreeNodeTextualMemoryMetadata(
            memory_type="WorkingMemory",
            key="user profile",
            tags=["profile"],
            background="",
            history=[ArchivedTextualMemory(memory=snapshot, update_type="feedback", version=1)],
        ),
    )


def _written_memory(feedback: MemFeedback, old_text: str, new_text: str, memory_id: str) -> str:
    old_item = _item(memory_id, old_text, ORIGINAL)
    new_item = _item(memory_id, new_text, ORIGINAL)
    written: list[str] = []

    def _record_update(*_args, fields, user_name=None, **_kwargs):
        written.append(fields["memory"])

    feedback.graph_store.update_node.side_effect = _record_update
    result = feedback._single_update_operation(
        old_item,
        new_item,
        user_id="user-1",
        user_name="alice",
        operation={"text": new_text, "operation": "UPDATE", "old_memory": old_text},
    )
    assert result["text"] == new_text
    assert result["origin_memory"] == old_text
    assert written == [new_text]
    return written[0]


def test_correcting_one_fact_replaces_the_whole_memory_and_snapshot_restores_it():
    feedback = _feedback("off")
    memory_id = str(uuid4())

    corrected = _written_memory(feedback, ORIGINAL, JOB_CORRECTED, memory_id)
    assert IDENTITY_CORRECTED in corrected
    assert IDENTITY not in corrected
    assert PREFERENCE in corrected
    assert PLAN in corrected
    assert RELATION in corrected
    assert corrected == JOB_CORRECTED

    later = _written_memory(feedback, JOB_CORRECTED, JOB_AND_PLAN, memory_id)
    assert PLAN_LATER in later
    assert PLAN not in later

    current = _item(memory_id, JOB_AND_PLAN, ORIGINAL)
    snapshot = current.metadata.history[0].memory
    restored = _written_memory(feedback, JOB_AND_PLAN, snapshot, memory_id)

    assert restored == ORIGINAL
    assert IDENTITY in restored
    assert PLAN in restored
    assert PREFERENCE in restored
    assert RELATION in restored
    assert IDENTITY_CORRECTED not in restored
    assert PLAN_LATER not in restored
    print(
        "EXPERIMENT rollback "
        f"snapshot_equals_original={restored == ORIGINAL} "
        f"plan_edit_reverted={PLAN_LATER not in restored} "
        f"preference_from_snapshot={PREFERENCE in restored}"
    )


def test_version_fallback_writes_the_whole_string_and_does_not_append_history():
    feedback = _feedback("on")
    memory_id = str(uuid4())
    old_item = _item(memory_id, ORIGINAL, ORIGINAL)
    new_item = _item(memory_id, JOB_CORRECTED, ORIGINAL)
    written_fields: list[dict] = []

    def _record_update(*_args, fields, user_name=None, **_kwargs):
        written_fields.append(fields)

    feedback.graph_store.update_node.side_effect = _record_update
    feedback._single_update_operation(
        old_item,
        new_item,
        user_id="user-1",
        user_name="alice",
        operation={"text": JOB_CORRECTED, "operation": "UPDATE", "old_memory": ORIGINAL},
    )

    assert written_fields[0]["memory"] == JOB_CORRECTED
    assert "history" not in written_fields[0]
    assert len(old_item.metadata.history) == 1
    assert old_item.metadata.history[0].memory == ORIGINAL
    print(
        "EXPERIMENT version_fallback "
        f"wrote_whole_string={written_fields[0]['memory'] == JOB_CORRECTED} "
        "history_field_written=False "
        f"history_len={len(old_item.metadata.history)}"
    )


def test_should_keep_update_accepts_a_new_text_that_drops_one_fact():
    tokens = estimate_tokens(ORIGINAL)
    change_ratio = _character_change_ratio(ORIGINAL, PLAN_DROPPED)
    kept = should_keep_update(PLAN_DROPPED, ORIGINAL)

    assert tokens >= 200
    assert 0 < change_ratio < 0.2
    assert kept
    assert PLAN not in PLAN_DROPPED
    assert PREFERENCE in PLAN_DROPPED
    assert RELATION in PLAN_DROPPED
    assert IDENTITY in PLAN_DROPPED

    feedback = _feedback("off")
    memory_id = str(uuid4())
    current = _item(memory_id, ORIGINAL, ORIGINAL)
    operations = feedback.standard_operations(
        [
            {
                "id": memory_id,
                "text": PLAN_DROPPED,
                "operation": "UPDATE",
                "old_memory": ORIGINAL,
            }
        ],
        [current],
    )
    assert operations == [
        {
            "id": memory_id,
            "text": PLAN_DROPPED,
            "operation": "UPDATE",
            "old_memory": ORIGINAL,
        }
    ]

    stored = _written_memory(feedback, ORIGINAL, PLAN_DROPPED, memory_id)
    assert PLAN not in stored
    assert stored == PLAN_DROPPED
    print(
        "EXPERIMENT keep_update "
        f"tokens={tokens} change_ratio={change_ratio:.4f} accepted={kept} "
        f"dropped_fact_stored={PLAN not in stored}"
    )
