"""Join the design branch inventory to actual pytest results."""

import json
import re
import xml.etree.ElementTree as ET

from pathlib import Path
from typing import Any


def reference_ddl(markdown: str) -> str:
    """Extract the reviewed PostgreSQL DDL into a separate schema in the lab database."""
    blocks = re.findall(r"(?ms)^\x60{3}postgresql\s*\n(.*?)^\x60{3}", markdown)
    ddl = "\n".join(blocks)
    tables = set(re.findall(r"CREATE TABLE IF NOT EXISTS project_memory\.(\w+)", ddl))
    required = {"spaces", "topics", "project_entries", "messages", "episodes", "add_jobs"}
    if tables != required:
        raise ValueError(f"Review DDL tables changed: {sorted(tables)}")
    return "CREATE SCHEMA review_reference;\n" + ddl.replace("project_memory.", "review_reference.")


def junit_cases(paths: list[Path]) -> dict[str, str]:
    results = {}
    for path in paths:
        for case in ET.parse(path).iter("testcase"):
            module = case.get("classname", "").rsplit(".", 1)[-1]
            node = f"{module}.py::{case.get('name', '')}"
            state = next(
                (
                    value
                    for tag, value in (
                        ("error", "error"),
                        ("failure", "failed"),
                        ("skipped", "skipped"),
                    )
                    if case.find(tag) is not None
                ),
                "passed",
            )
            if node in results:
                raise ValueError(f"Duplicate pytest result for {node}")
            results[node] = state
    return results


def coverage_report(
    manifests: list[Path], results: dict[str, str], *, require_figures: bool
) -> dict[str, Any]:
    if not manifests:
        raise ValueError("No review branch manifests found")
    branches = []
    ids = set()
    figures = set()
    for path in sorted(manifests):
        for branch in json.loads(path.read_text()):
            ident = branch["id"]
            nodes = branch["nodeids"]
            if ident in ids or not nodes or len(set(nodes)) != len(nodes):
                raise ValueError(f"Invalid or duplicate branch mapping: {ident}")
            ids.add(ident)
            figure = str(branch["figure"]).split(maxsplit=1)[0].zfill(2)
            figures.add(figure)
            probes = {Path(node).name: results.get(Path(node).name, "not_run") for node in nodes}
            states = set(probes.values())
            status = next(
                (state for state in ("not_run", "skipped", "error", "failed") if state in states),
                "passed",
            )
            branches.append({**branch, "status": status, "probes": probes})
    missing_figures = (
        sorted({f"{n:02d}" for n in range(1, 17)} - figures) if require_figures else []
    )
    counts = {
        state: sum(branch["status"] == state for branch in branches)
        for state in ("passed", "failed", "error", "skipped", "not_run")
    }
    return {"counts": counts, "missing_figures": missing_figures, "branches": branches}
