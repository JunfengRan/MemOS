import pytest

from evaluation.frontiermemory_topic.search_eval import gold_topics, random_recall, score
from evaluation.frontiermemory_topic.search_queries import parse_queries, work_excerpts


def test_gold_topics_unions_every_topic_a_works_turns_landed_in():
    manifest = {
        "turns": [
            {"turn_id": "a1", "gold_work": "w1"},
            {"turn_id": "a2", "gold_work": "w1"},
            {"turn_id": "b1", "gold_work": "w2"},
        ]
    }
    flushed = {
        "turns": [
            {"turn_id": "a1", "topic_ids": ["t1"]},
            {"turn_id": "a2", "topic_ids": ["t2", "t1"]},
            {"turn_id": "b1", "topic_ids": []},
        ]
    }
    gold = gold_topics(flushed, manifest)
    assert gold["w1"] == {"t1", "t2"}
    assert gold["w2"] == set()


def test_score_recall_at_k_and_mrr():
    ranked = [["t1", "t2"], ["x", "y", "t3"], ["x"] * 10 + ["t4"], ["t5"]]
    gold = [{"t1"}, {"t3"}, {"t4"}, set()]
    result = score(ranked, gold)
    assert result["queries"] == 4
    assert result["recall@1"] == 0.25
    assert result["recall@3"] == 0.5
    assert result["recall@10"] == 0.5
    assert result["mrr"] == pytest.approx((1 + 1 / 3 + 1 / 11) / 4, abs=1e-4)


def test_parse_queries_reads_the_json_reply():
    reply = 'Sure.\n{"queries": ["Update the API.", " Why was it split? ", "extra"]}'
    assert parse_queries(reply) == ["Update the API.", "Why was it split?"]
    with pytest.raises(ValueError):
        parse_queries('{"queries": ["only one"]}')


def test_work_excerpts_never_include_labels():
    turns = [
        {
            "gold_work": "secret-label",
            "messages": [
                {"role": "user", "content": "Add sharding."},
                {"role": "assistant", "content": "Done."},
            ],
        }
    ]
    text = work_excerpts(turns)
    assert text == "[user] Add sharding.\n\n[assistant] Done."
    assert "secret-label" not in text


def test_random_recall_is_the_chance_floor():
    floor = random_recall(10, [1, 0])
    assert floor["recall@1"] == 0.05
    assert floor["recall@10"] == 0.5
