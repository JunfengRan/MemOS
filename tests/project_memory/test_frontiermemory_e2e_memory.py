import json

from evaluation.frontiermemory_e2e.add_task import add_request, model_seconds, usage_delta
from evaluation.frontiermemory_e2e.memory import render_memory


def test_add_request_strips_manifest_fields():
    turn = {
        "turn_id": "t-m001",
        "conversation_id": "c",
        "user_id": "u",
        "trace": 1,
        "trace_url": "https://example",
        "messages": [{"role": "user", "content": "hi", "message_id": "t-m001", "extra": 1}],
    }
    request = add_request(turn)
    assert request.task_id == "t-m001"
    assert request.space_ids == ["frontier-pilot"]
    assert request.messages == [{"message_id": "t-m001", "role": "user", "content": "hi"}]


def test_model_seconds_sums_reserve_to_settle_after_a_mark(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    events = [
        {"at": "2026-11-26T00:00:00+00:00", "event": "reserve", "id": "a"},
        {"at": "2026-11-26T00:00:02+00:00", "event": "settle", "id": "a"},
        {"at": "2026-11-26T00:00:10+00:00", "event": "reserve", "id": "b"},
        {"at": "2026-11-26T00:00:13.5+00:00", "event": "settle", "id": "b"},
    ]
    ledger.write_text("\n".join(json.dumps(e) for e in events) + "\n")
    assert model_seconds(ledger) == 5.5
    assert model_seconds(ledger, "2026-11-26T00:00:05+00:00") == 3.5


def test_usage_delta_subtracts_the_previous_snapshot():
    before = {
        "requests": 2,
        "input_tokens": 10,
        "cached_input_tokens": 0,
        "output_tokens": 4,
        "estimated_usd": 0.5,
    }
    after = {
        "requests": 5,
        "input_tokens": 30,
        "cached_input_tokens": 6,
        "output_tokens": 9,
        "estimated_usd": 0.75,
    }
    assert usage_delta(after, before) == {
        "requests": 3,
        "input_tokens": 20,
        "cached_input_tokens": 6,
        "output_tokens": 5,
        "estimated_usd": 0.25,
    }
    assert usage_delta(after, None)["requests"] == 5


def test_render_memory_lists_entries_by_kind():
    text = render_memory(
        [
            {
                "topic_name": "Release tiers",
                "topic_summary": "Tier policy.",
                "topic_description": "",
                "decisions": [
                    {
                        "content": "Tiers 6-8 bump minor.",
                        "conflicts": [{"content": "Tier 8 is major."}],
                        "history": [{"content": "Tier 6 is patch."}],
                    }
                ],
                "experiences": [{"content": "Confirm the version after bumping."}],
                "timeline": [{"time": "2026-11-26T01:00:00", "content": "Bumped returns."}],
            }
        ]
    )
    assert "## Release tiers\n\nTier policy.\n" in text
    assert "- Tiers 6-8 bump minor.\n  - Open disagreement: Tier 8 is major." in text
    assert "  - Earlier (superseded): Tier 6 is patch." in text
    assert "### Experiences\n\n- Confirm the version after bumping." in text
    assert "- 2026-11-26: Bumped returns." in text
    assert "No stored memory matched" in render_memory([])
