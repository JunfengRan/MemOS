"""Checks for the evaluator using only synthetic inputs and no MemOS imports."""

import importlib.util
import sys

from pathlib import Path

import pytest


def load_lab_module(name):
    directory = Path(__file__).resolve().parents[3] / "scripts" / "promem_add_lab"
    spec = importlib.util.spec_from_file_location(name, directory / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    sys.path.insert(0, str(directory))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


def test_embedding_fixture_is_repeatable_and_discriminates_inputs():
    provider = load_lab_module("fixture_provider")
    result = provider.embeddings({"input": ["合成片段", "另一片段", "合成片段"]})["data"]
    assert [row["index"] for row in result] == [0, 1, 2]
    assert len(result[0]["embedding"]) == 1024
    assert result[0]["embedding"] == result[2]["embedding"]
    assert result[0]["embedding"] != result[1]["embedding"]


def test_report_preserves_blocked_suite_separately_from_failure(tmp_path):
    lab = load_lab_module("run")
    xml = tmp_path / "suite.xml"
    xml.write_text('<testsuite tests="3" failures="1" errors="0" skipped="1"/>')
    assert lab.read_junit(xml) == {"passed": 1, "failed": 1, "errors": 0, "skipped": 1}
    assert lab.read_junit(tmp_path / "missing.xml") is None


def test_judge_runs_without_candidate_image_or_database_credentials(tmp_path, monkeypatch):
    from types import SimpleNamespace

    lab = load_lab_module("run")
    args = []

    def run(command, **kwargs):
        args.extend(command)
        (tmp_path / "blackbox.junit.xml").write_text('<testsuite tests="1"/>')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(lab.subprocess, "run", run)
    docker = lab.DockerLab(["docker"], tmp_path, 10)
    groups = docker.run_tests("blackbox", "untrusted-candidate-image", tmp_path / "cases")

    assert lab.JUDGE_IMAGE in args
    assert "untrusted-candidate-image" not in args
    assert not any("PROJECT_MEMORY_DSN" in arg for arg in args)
    assert groups["blackbox"]["counts"]["passed"] == 1


@pytest.mark.parametrize("interruption", ["skipped", "errors"])
def test_required_probe_interruption_produces_blocked_exit_code(interruption):
    lab = load_lab_module("run")
    counts = {"passed": 1, "failed": 0, "errors": 0, "skipped": 0, interruption: 1}
    report = {"suites": {"whitebox": {"groups": {"storage": {"exit_code": 1, "counts": counts}}}}}
    assert lab.outcome(report) == 2


def test_fixture_can_fail_only_the_requested_model_call():
    provider = load_lab_module("fixture_provider")
    ok, data = provider.chat_response({"messages": [{"content": "synthetic conversation"}]})
    failed, error = provider.chat_response({"messages": [{"content": "ADD_LAB_MODEL_UNAVAILABLE"}]})
    assert ok == 200 and data["choices"]
    assert failed == 503 and error["error"]["type"] == "fixture_unavailable"


def test_review_judge_mounts_only_http_cases_and_results(tmp_path, monkeypatch):
    from types import SimpleNamespace

    lab = load_lab_module("run")
    args = []

    def run(command, **kwargs):
        args.extend(command)
        (tmp_path / "blackbox.junit.xml").write_text('<testsuite tests="1"/>')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(lab.subprocess, "run", run)
    docker = lab.DockerLab(["docker"], tmp_path, 10)
    assert (
        docker.run_tests("blackbox", "candidate", None, contract="review")["blackbox"]["counts"][
            "passed"
        ]
        == 1
    )
    assert lab.JUDGE_IMAGE in args
    assert "candidate" not in args
    assert any("target=/judge,readonly" in arg for arg in args)
    assert not any("DSN" in arg or "target=/private" in arg for arg in args)


def test_review_report_requires_a_result_for_each_declared_probe(tmp_path):
    coverage = load_lab_module("review_coverage")
    xml = tmp_path / "stage.junit.xml"
    xml.write_text(
        '<testsuite><testcase classname="tests.test_case" name="test_example[yes]"/>'
        '<testcase classname="tests.test_case" name="test_example[no]"><failure/>'
        "</testcase></testsuite>"
    )
    manifest = tmp_path / "coverage.json"
    manifest.write_text(
        '[{"figure":"01","id":"a","branch":"accept","nodeids":["test_case.py::test_example[yes]"]},'
        '{"figure":"02","id":"b","branch":"reject","nodeids":["test_case.py::test_example[no]"]},'
        '{"figure":"03","id":"c","branch":"rollback","nodeids":["test_case.py::test_rollback"]}]'
    )
    report = coverage.coverage_report([manifest], coverage.junit_cases([xml]), require_figures=True)
    assert report["counts"] == {"passed": 1, "failed": 1, "error": 0, "skipped": 0, "not_run": 1}
    assert report["missing_figures"] == [f"{n:02d}" for n in range(4, 17)]


def test_review_report_requires_every_diagram_exit(tmp_path):
    coverage = load_lab_module("review_coverage")
    source = b"""<mxfile><diagram name="01 intake"><mxGraphModel><root>
      <mxCell id="gate" style="rhombus" value="valid?"/>
      <mxCell id="a" edge="1" source="gate" value="yes"/>
      <mxCell id="b" edge="1" source="gate" value="no"/>
    </root></mxGraphModel></diagram><diagram name="17 new page"><mxGraphModel><root>
      <mxCell id="new" style="rhombus" value="covered?"/>
      <mxCell id="a" edge="1" source="new" value="yes"/>
    </root></mxGraphModel></diagram></mxfile>"""
    mapping = tmp_path / "edges.json"
    mapping.write_text('{"01/gate":{"yes":"accepted","obsolete":"unknown"}}')
    report = coverage.diagram_coverage(source, [mapping], [{"id": "accepted", "status": "passed"}])
    assert report["counts"]["passed"] == 1 and report["counts"]["not_run"] == 2
    assert report["stale_mappings"] == ["01/gate obsolete"]


def test_embedding_fixture_fault_is_searchable_by_lexical_fallback():
    provider = load_lab_module("fixture_provider")
    assert provider.embedding_response({"input": "ordinary source"})[0] == 200
    assert provider.embedding_response({"input": ["ADD_LAB_EMBED_UNAVAILABLE"]})[0] == 503


def test_projection_model_fixture_returns_the_supplied_evidence_id():
    provider = load_lab_module("fixture_provider")
    messages = [
        {"role": "system", "content": "Return drafts."},
        {
            "role": "user",
            "content": '{"episode":[{"id":"submitted","role":"user",'
            '"content":"ReviewLedger export uses weekly snapshots."}]}',
        },
    ]
    [draft] = provider.review_output(messages)["drafts"]
    assert draft["message_id"] == "submitted"
