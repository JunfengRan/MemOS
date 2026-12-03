"""Checks for the evaluator using only synthetic inputs and no MemOS imports."""

import importlib.util
import sys

from pathlib import Path


def load_lab_module(name):
    directory = Path(__file__).resolve().parents[3] / "scripts" / "promem_add_lab"
    spec = importlib.util.spec_from_file_location(name, directory / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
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


def test_required_skips_produce_blocked_exit_code():
    lab = load_lab_module("run")
    counts = {"passed": 1, "failed": 0, "errors": 0, "skipped": 1}
    report = {"suites": {"whitebox": {"groups": {"storage": {"exit_code": 0, "counts": counts}}}}}
    assert lab.outcome(report) == 2


def test_fixture_can_fail_only_the_requested_model_call():
    provider = load_lab_module("fixture_provider")
    ok, data = provider.chat_response({"messages": [{"content": "synthetic conversation"}]})
    failed, error = provider.chat_response({"messages": [{"content": "ADD_LAB_MODEL_UNAVAILABLE"}]})
    assert ok == 200 and data["choices"]
    assert failed == 503 and error["error"]["type"] == "fixture_unavailable"
