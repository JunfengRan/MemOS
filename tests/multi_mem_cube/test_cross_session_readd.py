"""Reproduction: the same dialogue is extracted and stored again under a new session.

MemOS has no Cursor/Codex capture ledger. ``SingleCubeView`` always calls
``mem_reader.get_memory``, then ``text_mem.add``, then ``mem_scheduler``.
``session_id`` is metadata. A second add with a new session id writes a second
copy and schedules a second task. Adding the same session id twice does the
same. Exact-text dedup happens only after retrieval, in
``Searcher._deduplicate_results``.

Passing means the current code behaves this way. It is not a desired contract.
"""

import logging
import sys
import types
import uuid

from pathlib import Path
from unittest.mock import MagicMock

import pytest


MESSAGES = [
    {"role": "user", "content": "Remember that the deploy window is Tuesday."},
    {"role": "assistant", "content": "Noted. The deploy window is Tuesday."},
]
MEMORY_TEXT = "The deploy window is Tuesday."


def _make_add_req(**overrides):
    from memos.api.product_models import APIADDRequest

    defaults = {
        "user_id": "test_user",
        "messages": MESSAGES,
        "async_mode": "async",
    }
    defaults.update(overrides)
    return APIADDRequest(**defaults)


def _make_memory_item(session_id: str):
    from memos.memories.textual.item import TextualMemoryItem, TreeNodeTextualMemoryMetadata

    return TextualMemoryItem(
        id=str(uuid.uuid4()),
        memory=MEMORY_TEXT,
        metadata=TreeNodeTextualMemoryMetadata(
            user_id="test_user",
            session_id=session_id,
            memory_type="LongTermMemory",
            sources=[],
            info={},
        ),
    )


def _load_single_cube_view():
    """Import SingleCubeView without the handlers package cycle.

    ``single_cube`` imports ``memos.api.handlers.formatters_handler``, which loads
    ``memos.api.handlers`` and then ``add_handler``, which imports ``SingleCubeView``
    before that module has finished initializing. A temporary package stub lets the
    formatter submodule load first. The stub is removed afterwards.
    """
    handlers_key = "memos.api.handlers"
    stubbed = handlers_key not in sys.modules
    if stubbed:
        handlers_dir = Path(__file__).resolve().parents[2] / "src" / "memos" / "api" / "handlers"
        stub = types.ModuleType(handlers_key)
        stub.__path__ = [str(handlers_dir)]
        stub.__package__ = handlers_key
        sys.modules[handlers_key] = stub
    try:
        from memos.multi_mem_cube.single_cube import SingleCubeView
    finally:
        if stubbed:
            sys.modules.pop(handlers_key, None)
    return SingleCubeView


@pytest.fixture()
def cube_view():
    """SingleCubeView whose reader stamps session_id and whose store records writes."""
    single_cube_view = _load_single_cube_view()

    stored: list[list] = []

    mock_mem_reader = MagicMock()
    mock_mem_reader.save_rawfile = False

    def get_memory(*_args, **kwargs):
        session_id = kwargs["info"]["session_id"]
        return [[_make_memory_item(session_id)]]

    mock_mem_reader.get_memory.side_effect = get_memory

    def add(memories, user_name=None):
        del user_name
        stored.append(list(memories))
        return [memory.id for memory in memories]

    mock_text_mem = MagicMock()
    mock_text_mem.mode = "async"
    mock_text_mem.add.side_effect = add

    mock_naive_cube = MagicMock()
    mock_naive_cube.text_mem = mock_text_mem

    view = single_cube_view(
        cube_id="cube_test",
        naive_mem_cube=mock_naive_cube,
        mem_reader=mock_mem_reader,
        mem_scheduler=MagicMock(),
        logger=logging.getLogger("test.cross_session_readd"),
        searcher=None,
        feedback_server=None,
    )
    return view, stored


def _scheduled_session_ids(view) -> list[str]:
    session_ids = []
    for call in view.mem_scheduler.submit_messages.call_args_list:
        messages = call.kwargs["messages"]
        session_ids.append(messages[0].session_id)
    return session_ids


def _extracted_session_ids(view) -> list[str]:
    return [call.kwargs["info"]["session_id"] for call in view.mem_reader.get_memory.call_args_list]


class TestCrossSessionReadd:
    def test_new_session_extracts_writes_and_schedules_again(self, cube_view):
        view, stored = cube_view

        first = view.add_memories(_make_add_req(session_id="cursor-session"))
        second = view.add_memories(_make_add_req(session_id="codex-imported-session"))

        assert view.mem_reader.get_memory.call_count == 2
        assert view.naive_mem_cube.text_mem.add.call_count == 2
        assert view.mem_scheduler.submit_messages.call_count == 2

        assert _extracted_session_ids(view) == ["cursor-session", "codex-imported-session"]
        assert _scheduled_session_ids(view) == ["cursor-session", "codex-imported-session"]

        assert len(stored) == 2
        assert stored[0][0].memory == stored[1][0].memory == MEMORY_TEXT
        assert stored[0][0].metadata.session_id == "cursor-session"
        assert stored[1][0].metadata.session_id == "codex-imported-session"
        assert stored[0][0].id != stored[1][0].id
        assert first[0]["memory_id"] != second[0]["memory_id"]
        assert first[0]["memory"] == second[0]["memory"] == MEMORY_TEXT

    def test_same_session_also_writes_again(self, cube_view):
        view, stored = cube_view

        view.add_memories(_make_add_req(session_id="cursor-session"))
        view.add_memories(_make_add_req(session_id="cursor-session"))

        assert view.mem_reader.get_memory.call_count == 2
        assert view.naive_mem_cube.text_mem.add.call_count == 2
        assert view.mem_scheduler.submit_messages.call_count == 2
        assert _extracted_session_ids(view) == ["cursor-session", "cursor-session"]
        assert len(stored) == 2
        assert stored[0][0].id != stored[1][0].id
        assert stored[0][0].memory == stored[1][0].memory


class TestSearchDedupHidesStoredCopies:
    def test_identical_text_collapses_after_retrieval(self):
        from memos.memories.textual.tree_text_memory.retrieve.searcher import Searcher

        low = _make_memory_item("cursor-session")
        high = _make_memory_item("codex-imported-session")
        assert low.memory == high.memory
        assert low.id != high.id

        searcher = Searcher.__new__(Searcher)
        deduped = searcher._deduplicate_results([(low, 0.2), (high, 0.9)])

        assert len(deduped) == 1
        assert deduped[0][0].id == high.id
        assert deduped[0][1] == 0.9
