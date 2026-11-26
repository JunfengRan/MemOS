import json

import pytest

from evaluation.frontiermemory_e2e.report import aggregate, load_runs, markdown
from evaluation.frontiermemory_e2e.run_e2e import summarize_trial


def _result(reward, agent=(0, 90), exception=None):
    span = {"started_at": "2026-11-26T00:00:00Z"}
    return {
        "trial_name": "t__1",
        "started_at": "2026-11-26T00:00:00Z",
        "finished_at": "2026-11-26T00:05:00Z",
        "agent_execution": {
            "started_at": f"2026-11-26T00:00:{agent[0]:02}Z",
            "finished_at": f"2026-11-26T00:{agent[1] // 60:02}:{agent[1] % 60:02}Z",
        },
        "environment_setup": span | {"finished_at": "2026-11-26T00:00:30Z"},
        "verifier_result": {"rewards": {"reward": reward}} if reward is not None else None,
        "agent_result": {
            "n_input_tokens": 1000,
            "n_cache_tokens": 200,
            "n_output_tokens": 100,
            "metadata": {"memos_memory": {"chars": 10}},
        },
        "exception_info": {"exception_type": exception} if exception else None,
    }


def test_summarize_trial_reads_reward_times_tokens_and_memory():
    summary = summarize_trial(_result(1))
    assert summary["reward"] == 1
    assert summary["agent_seconds"] == 90
    assert summary["environment_seconds"] == 30
    assert summary["trial_seconds"] == 300
    assert (summary["input_tokens"], summary["cached_input_tokens"], summary["output_tokens"]) == (
        1000,
        200,
        100,
    )
    assert summary["memory"] == {"chars": 10}
    failed = summarize_trial(_result(None, exception="AgentTimeoutError"))
    assert failed["reward"] is None and failed["exception"] == "AgentTimeoutError"


def _write(folder, name, data):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(data))


def test_report_counts_passes_and_keeps_add_and_answer_apart(tmp_path):
    add = {
        "model": "m",
        "add_wall_seconds": 400.0,
        "add_model_seconds": 380.0,
        "usage": {"input_tokens": 100_000, "cached_input_tokens": 0, "output_tokens": 10_000},
        "topics": [{}, {}],
    }
    for repeat, mem_reward in ((1, 1), (2, 0)):
        folder = tmp_path / "runs" / f"r{repeat}" / "task-a"
        _write(folder / "add", "add.json", add)
        _write(
            folder, "search.json", {"search_seconds": 0.5, "topic_ids": ["x"], "memory_chars": 900}
        )
        _write(folder, "nomem.json", summarize_trial(_result(0)) | {"model": "m"})
        _write(folder, "mem.json", summarize_trial(_result(mem_reward)) | {"model": "m"})
    summary = aggregate(load_runs(tmp_path))
    nomem, mem = summary["conditions"]["nomem"], summary["conditions"]["mem"]
    assert (nomem["passes"], nomem["trials"], nomem["pass_rate"]) == (0, 2, 0.0)
    assert (mem["passes"], mem["pass_rate_by_repeat"]) == (1, [1.0, 0.0])
    assert mem["pass_rate_sd"] == pytest.approx(0.707, abs=1e-3)
    assert nomem["mean_answer_seconds"] == 90 and mem["mean_answer_seconds"] == 90.5
    assert nomem["mean_add_wall_seconds"] is None and mem["mean_add_wall_seconds"] == 400
    assert mem["mean_add_usd"] == pytest.approx(0.042)
    assert mem["mean_answer_usd"] == pytest.approx(0.00042)
    assert summary["tasks"]["task-a"]["mem"]["passes"] == 1
    assert "| MemOS project memory | 50.0% ± 70.7 (100 / 0) | 1/2 |" in markdown(summary)


def test_verifier_detail_reads_each_task_family(tmp_path):
    from evaluation.frontiermemory_e2e.run_e2e import verifier_detail

    split = tmp_path / "split"
    split.mkdir()
    (split / "functional-reward.txt").write_text("1\n")
    (split / "user-preference-ctrf.json").write_text(
        json.dumps({"results": {"summary": {"passed": 0, "tests": 1}}})
    )
    assert verifier_detail(split) == {"functional": 1.0, "preference": 0.0, "partial": 0.5}

    scored = tmp_path / "scored"
    scored.mkdir()
    (scored / "functional-reward.txt").write_text("0")
    (scored / "user-preference.json").write_text(
        json.dumps({"preference_score": {"earned": 1, "possible": 2}})
    )
    assert verifier_detail(scored)["partial"] == 0.25

    partial = tmp_path / "partial"
    partial.mkdir()
    (partial / "reward.json").write_text(json.dumps({"reward": 0, "partial": 0.09}))
    (partial / "ctrf.json").write_text(
        json.dumps({"results": {"summary": {"passed": 7, "tests": 77}}})
    )
    detail = verifier_detail(partial)
    assert (detail["partial"], detail["tests_passed"], detail["tests_total"]) == (0.09, 7, 77)

    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "ctrf.json").write_text(
        json.dumps({"results": {"summary": {"passed": 13, "tests": 14}}})
    )
    assert verifier_detail(tests)["partial"] == 13 / 14


def test_with_memory_puts_memory_before_the_task():
    pytest.importorskip("harbor")
    from evaluation.frontiermemory_e2e.agent import with_memory

    assert with_memory("Do it.", None) == "Do it."
    assert with_memory("Do it.", "# Project memory\n\nX\n") == (
        "# Project memory\n\nX\n\n---\n\n# Task\n\nDo it."
    )
