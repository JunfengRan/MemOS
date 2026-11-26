from evaluation.frontiermemory_e2e.traces import (
    build_task_manifest,
    feedback_text,
    page_name,
    trace_outcome,
    trace_urls,
)


def _step(role: str, index: int, text: str) -> str:
    return (
        f'<article class="trace-step role-{role}"><div class="trace-role">'
        f'<span class="index">{index}</span></div><div class="trace-step-body">'
        f"<section><pre>{text}</pre></section></div></article>"
    )


def _trace(outcome: str, grader: str, steps: list[str]) -> bytes:
    return (
        f'<div class="trace-header"><h1>Sample trace</h1>'
        f'<span class="trace-outcome {outcome}">{outcome}</span></div>'
        f'<div class="trace-full-view">{"".join(steps)}</div>'
        f'<div id="panel-grader"><pre>{grader}</pre></div>'
    ).encode()


TASK = (
    b'<a href="/traces/demo-task/01__first/">a</a><a href="/traces/demo-task/02__second/">b</a>'
    b'<a href="/traces/demo-task/01__first/">dup</a>'
)
FIRST = "https://frontiermemory.com/traces/demo-task/01__first/"
SECOND = "https://frontiermemory.com/traces/demo-task/02__second/"


def test_trace_urls_keep_page_order_without_duplicates():
    assert trace_urls(TASK) == [FIRST, SECOND]
    assert page_name(FIRST) == "demo-task__01__first.html"


def test_outcome_and_feedback_report_the_verifier_tail():
    outcome = trace_outcome(_trace("fail", "1 failed, 5 passed", []))
    assert outcome["outcome"] == "fail"
    assert outcome["title"] == "Sample trace"
    text = feedback_text(outcome)
    assert text.startswith("# Verifier result\n\nOutcome: FAIL")
    assert text.endswith("1 failed, 5 passed")
    assert feedback_text({"outcome": None, "grader": "x", "title": ""}) is None


def test_manifest_orders_traces_and_appends_one_feedback_turn_each():
    pages = {
        FIRST: _trace(
            "pass",
            "ok",
            [_step("user", 1, "Add the API."), _step("assistant", 2, "Done.")],
        ),
        SECOND: _trace(
            "fail",
            "bad",
            [
                _step("user", 3, "Bump the minor version."),
                _step("assistant", 4, "Bumped."),
                _step("user", 5, "Thanks."),
            ],
        ),
    }
    manifest = build_task_manifest("demo-task", TASK, pages)
    ids = [turn["turn_id"] for turn in manifest["turns"]]
    assert ids == [
        "demo-task-t01-m001",
        "demo-task-t01-verifier",
        "demo-task-t02-m003",
        "demo-task-t02-m005",
        "demo-task-t02-verifier",
    ]
    assert {turn["user_id"] for turn in manifest["turns"]} == {"demo-task-user"}
    assert manifest["turns"][2]["conversation_id"] == "demo-task-trace-02"
    assert manifest["turns"][0]["messages"][1] == {
        "role": "assistant",
        "content": "Done.",
        "message_id": "demo-task-t01-m002",
    }
    assert [trace["outcome"] for trace in manifest["traces"]] == ["pass", "fail"]
    assert [trace["turns"] for trace in manifest["traces"]] == [2, 3]
