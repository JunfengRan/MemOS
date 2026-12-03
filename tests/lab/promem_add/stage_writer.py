"""Direct S4 acceptance adapter for the revised schema's write_change_set seam."""

from datetime import datetime, timezone
from importlib import import_module
from typing import Any
from uuid import uuid4

import pytest

from stage_harness import StageDatabase


class EntryWriter:
    """Give the real writer a synthetic topic and inspect committed rows afterward."""

    topic_version = 5

    def __init__(self, db: StageDatabase) -> None:
        self.db = db
        self.topic_id = f"topic_{uuid4().hex}"
        self.decision_id = f"lab-decision-{uuid4().hex}"
        try:
            self.models = import_module("memos.project_dbs.item")
            writer = import_module("memos.project_dbs.postgres_writer")
            self.write_change_set = writer.write_change_set
        except (ImportError, AttributeError) as error:
            pytest.fail(f"documented S4 writer seam unavailable: {error}", pytrace=False)
        initial_time = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.db.query(
            """INSERT INTO project_memory.topics
                   (id, space_id, topic_name, topic_summary, topic_description,
                    first_chat_time, last_chat_time, version)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (
                self.topic_id,
                self.db.space,
                "工程样本",
                "用固定数据检查写入",
                "只包含本次 Add 实验的合成数据。",
                initial_time,
                initial_time,
                self.topic_version,
            ),
        )

    def seed_decision(self, content: str, time: datetime, version: int = 1) -> None:
        self.db.query(
            """INSERT INTO project_memory.project_entries
                   (id, topic_id, space_id, entry_type, content, chat_time, version)
               VALUES (%s, %s, %s, 'decision', %s, %s, %s)""",
            (self.decision_id, self.topic_id, self.db.space, content, time, version),
        )

    def change(
        self,
        entries: list[Any],
        *,
        source_session: str | None = None,
        last_chat_time: datetime | None = None,
    ) -> Any:
        sources = []
        if source_session is not None:
            sources.append(
                self.models.Source(conversation_id=source_session, user_id=["lab-owner"])
            )
        return self.models.TopicChangeSet(
            space_id=self.db.space,
            accept_time=datetime.now(timezone.utc),
            updates=[
                self.models.TopicUpdate(
                    topic_id=self.topic_id,
                    expected_version=self.topic_version - 1,
                    upsert_entries=entries,
                    add_sources=sources,
                    last_chat_time=last_chat_time,
                )
            ],
        )

    def write(self, change_set: Any, *, expect_conflict: bool = False) -> str:
        try:
            with self.db.transaction() as cursor:
                self.write_change_set(cursor, change_set, entry_lanes=True)
        except (ImportError, AttributeError, TypeError) as error:
            pytest.fail(f"documented S4 writer seam unavailable: {error}", pytrace=False)
        except Exception as error:
            description = f"{type(error).__name__}: {error}"
            if expect_conflict:
                return description
            pytest.fail(f"S4 writer rejected the ChangeSet: {description}", pytrace=False)
        if expect_conflict:
            pytest.fail("S4 writer committed a stale entry version", pytrace=False)
        return ""

    def entries(self) -> list[dict[str, Any]]:
        return self.db.query(
            """SELECT id, content, chat_time, status, parent_decision_id, user_ids, version, extra
               FROM project_memory.project_entries WHERE topic_id=%s ORDER BY status, id""",
            (self.topic_id,),
        )

    def topic_row(self) -> dict[str, Any]:
        [row] = self.db.query(
            """SELECT conversation_ids, last_chat_time, version FROM project_memory.topics WHERE id=%s""",
            (self.topic_id,),
        )
        return row
