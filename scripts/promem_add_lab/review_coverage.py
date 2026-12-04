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
            normalized = []
            for node in nodes:
                file, separator, case = node.partition("::")
                if not separator or not case:
                    raise ValueError(f"Expected a pytest case ID for {ident}: {node}")
                normalized.append(f"{Path(file).name}::{case}")
            probes = {node: results.get(node, "not_run") for node in normalized}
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


def diagram_coverage(
    source: bytes, mappings: list[Path], branches: list[dict[str, Any]]
) -> dict[str, Any]:
    """Check that each labelled exit from an actual draw.io decision has a mapped probe."""
    statuses = {row["id"]: row["status"] for row in branches}
    declared: dict[str, dict] = {}
    for path in sorted(mappings):
        entries = json.loads(path.read_text())
        if overlap := declared.keys() & entries.keys():
            raise ValueError(f"Duplicate diagram decision maps: {sorted(overlap)}")
        declared.update(entries)
    root = ET.fromstring(source)
    outlets = []
    exercised: set[tuple[str, str]] = set()
    for page in root.findall("diagram"):
        number = (page.get("name") or "")[:2]
        if not re.fullmatch(r"0[1-9]|[1-9][0-9]", number):
            continue
        cells = list(page.iter("mxCell"))
        for cell in cells:
            if "rhombus" not in cell.get("style", ""):
                continue
            key = f"{number}/{cell.get('id')}"
            labels = [
                edge.get("value", "").strip()
                for edge in cells
                if edge.get("edge") == "1" and edge.get("source") == cell.get("id")
            ]
            if not labels or "" in labels or len(set(labels)) != len(labels):
                raise ValueError(f"Review decision {key} needs distinct labelled exits")
            for label in labels:
                exercised.add((key, label))
                ids = declared.get(key, {}).get(label, [])
                if isinstance(ids, str):
                    ids = [ids]
                probes = {ident: statuses.get(ident, "not_run") for ident in ids}
                status = next(
                    (
                        state
                        for state in ("not_run", "skipped", "error", "failed")
                        if state in probes.values()
                    ),
                    "passed" if ids else "not_run",
                )
                outlets.append(
                    {
                        "decision_id": key,
                        "question": cell.get("value"),
                        "outlet": label,
                        "branches": probes,
                        "status": status,
                    }
                )
    stale = sorted(
        f"{key} {label}"
        for key, labels in declared.items()
        for label in labels
        if (key, label) not in exercised
    )
    if not outlets:
        raise ValueError("No review decisions found in the draw.io source")
    counts = {
        state: sum(outlet["status"] == state for outlet in outlets)
        for state in ("passed", "failed", "error", "skipped", "not_run")
    }
    return {"counts": counts, "stale_mappings": stale, "outlets": outlets}
