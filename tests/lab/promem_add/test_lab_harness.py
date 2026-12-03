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
