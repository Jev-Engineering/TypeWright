"""Hierarchy lint uses the compiler's model, graph, lowering and split checks."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from typewright.cli import main
from typewright.errors import DataError
from typewright.hierarchy import HierarchySource, lower_hierarchy
from typewright.hierarchy_data import read_hierarchy_jsonl
from typewright.hierarchy_validation import validate_hierarchy_compile_inputs
from typewright.lint_positions import Positions

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
CONTRACT = EXAMPLES / "hierarchy_contract"
SPLITS = ("train", "validation", "calibration", "test")


def _lint(path, capsys, status=1):
    assert main(["lint", str(path), "--format", "json"]) == status
    captured = capsys.readouterr()
    assert "private_marker" not in captured.out + captured.err
    return json.loads(captured.out)["findings"]


@pytest.mark.parametrize("name,rule,line,column,hint", [
    ("cycle", "H002", 128, 15, "cycle"),
    ("incomplete", "H001", 289, 14, "final mapping"),
    ("unbound", "H002", 120, 21, "undeclared"),
])
def test_invalid_contract_fixtures(name, rule, line, column, hint, capsys):
    file = CONTRACT / f"invalid_{name}.json"
    with pytest.raises((DataError, ValidationError)):
        lower_hierarchy(HierarchySource.load(file))
    result, = _lint(file, capsys)
    assert (result["rule"], result["line"], result["column"]) == (rule, line, column)
    assert hint in result["message"].lower()
    assert "skipped" in result["message"]


@pytest.mark.parametrize("name", ["chain", "conditional", "diamond", "nested"])
def test_valid_contract_sources(name, capsys):
    file = CONTRACT / f"{name}.json"
    lower_hierarchy(HierarchySource.load(file))
    assert not any(f["severity"] == "error" for f in _lint(file, capsys, 0))


@pytest.mark.parametrize("name", ["support", "pr_risk", "nested"])
def test_valid_project_including_splits(name, capsys):
    findings = _lint(EXAMPLES / "hierarchy" / name, capsys, 0)
    assert not any(f["severity"] == "error" for f in findings)


@pytest.mark.parametrize("name,path,value,rule", [
    ("chain", ("graph", "stages", 1, "inputs", "urgent", "decision"), "private_marker", "H002"),
    ("chain", ("graph", "stages", 1, "inputs", "urgent", "stage"), "private_marker", "H002"),
    ("chain", ("graph", "stages", 1, "program", "model"), "private_marker", "H002"),
    ("chain", ("graph", "stages", 0, "after"), ["signal"], "H002"),
    ("chain", ("graph", "stages", 1, "id"), "signal", "H001"),
    ("chain", ("graph", "stages", 1, "kind"), "private_marker", "H001"),
    ("chain", ("limits", "max_expanded_nodes"), 1, "H002"),
    ("chain", ("limits", "max_native_calls_per_example"), 1, "H002"),
    ("conditional", ("graph", "stages", 1, "when", "all", 0, "value"), "private_marker", "H002"),
    ("conditional", ("graph", "stages", 1, "when", "all", 0, "op"), "private_marker", "H001"),
    ("conditional", ("graph", "final", "resolution", "candidates", 0, "label_map"),
     {"refund": "private_marker"}, "H002"),
    ("nested", ("definitions", "check_note", "stages", 0, "inputs", "note", "root"),
     "private_marker", "H002"),
    ("nested", ("graph", "stages", 0, "definition"), "private_marker", "H001"),
])
def test_location_and_parity_on_source_mutations(tmp_path, capsys, name, path, value, rule):
    data = json.loads((CONTRACT / f"{name}.json").read_text())
    cursor = data
    for part in path[:-1]:
        cursor = cursor[part]
    cursor[path[-1]] = value
    text = json.dumps(data, indent=2)
    file = tmp_path / "source.json"
    file.write_text(text)
    with pytest.raises((DataError, ValidationError)):
        lower_hierarchy(HierarchySource.load(file))
    result, = _lint(file, capsys)
    assert result["rule"] == rule
    assert (result["line"], result["column"]) == Positions(text).at(path)


def test_collect_multiple_pydantic_errors(tmp_path, capsys):
    data = json.loads((CONTRACT / "chain.json").read_text())
    for stage in data["graph"]["stages"]:
        stage["private_marker"] = True
    text = json.dumps(data, indent=2)
    (tmp_path / "source.json").write_text(text)
    results = _lint(tmp_path, capsys)
    assert [(r["line"], r["column"]) for r in results] == [
        Positions(text).at(("graph", "stages", i, "private_marker"), key=True) for i in (0, 1)]


def _project(tmp_path, name, rows):
    file = tmp_path / "source.json"
    file.write_bytes((CONTRACT / f"{name}.json").read_bytes())
    for split, records in rows.items():
        (tmp_path / f"{split}.jsonl").write_text("".join("\n" + json.dumps(r) + "\n" for r in records))
    source = HierarchySource.load(file)
    draft = lower_hierarchy(source)
    with pytest.raises(DataError):
        validate_hierarchy_compile_inputs(source, {
            split: read_hierarchy_jsonl(tmp_path / f"{split}.jsonl", draft) for split in SPLITS})


def test_annotation_errors_continue_across_rows(tmp_path, capsys):
    rows = {s: [{"id": s, "state": {"message": s}, "expected": {"priority": 1}}] for s in SPLITS}
    for i, stage in enumerate(("private_marker", "signal")):
        rows["train"].append({"id": f"extra{i}", "state": {"message": f"extra{i}"},
                              "expected": {"priority": 1}, "annotations": [
                                  {"stage": stage, "decision": "urgent", "value": "private_marker",
                                   "annotator": "private_marker", "source": "human"}]})
    _project(tmp_path, "chain", rows)
    results = _lint(tmp_path, capsys)
    assert [(r["split"], r["line"]) for r in results if r["rule"] == "H003"] == [("train", 4), ("train", 6)]


@pytest.mark.parametrize("priority,suppress,expected", [
    (12, False, ["S008", "S002", "H003"]),
    (12, True, ["S008", "H003"]),
    (1, False, ["S008", "H003"]),
])
def test_annotation_validation_is_independent_of_gold_and_counts_for_calibration(
        tmp_path, capsys, priority, suppress, expected):
    rows = {s: [{"id": s, "state": {"message": s}, "expected": {"priority": 1}}] for s in SPLITS}
    row = rows["calibration"][0]
    row["expected"]["priority"] = priority
    row["annotations"] = [{"stage": "private_marker", "decision": "urgent", "value": True,
                           "annotator": "synthetic", "source": "human"}]
    _project(tmp_path, "chain", rows)
    if suppress:
        (tmp_path / "pyproject.toml").write_text(
            '[tool.typewright.lint]\nsuppress = [{rule="S002", file="calibration.jsonl", reason="fixture"}]\n')
    assert main(["lint", str(tmp_path), "--format", "json", "--min-calibration-samples", "1"]) == 1
    captured = capsys.readouterr()
    assert "private_marker" not in captured.out + captured.err
    results = json.loads(captured.out)["findings"]
    assert [r["rule"] for r in results] == expected
    annotation = results[-1]
    assert (annotation["split"], annotation["line"], annotation["column"]) == (
        "calibration", 2, json.dumps(row).index('{"stage":') + 1)


def test_static_projection_on_distinct_root_states_reports_both_locations(tmp_path, capsys):
    rows = {s: [{"id": s, "state": {"first_note": "private_marker" if s in {"train", "test"} else s,
                                    "second_note": s},
                 "expected": {"first_review": True, "second_review": False}}] for s in SPLITS}
    _project(tmp_path, "nested", rows)
    issue, = [f for f in _lint(tmp_path, capsys) if f["rule"] == "H003"]
    assert (issue["split"], issue["line"]) == ("test", 2)
    assert issue["related"][0]["file"] == str(tmp_path / "train.jsonl")
    assert issue["related"][0]["line"] == 2


def test_shared_row_checks_and_threshold_on_hierarchy(tmp_path, capsys):
    rows = {s: [{"id": s, "state": {"message": s, "extra": "private_marker"},
                 "expected": {"priority": 1}, "group": "private_marker" if s in {"train", "test"} else s}]
            for s in SPLITS}
    _project(tmp_path, "chain", rows)
    results = _lint(tmp_path, capsys)
    assert {"S006", "S007", "S008"} <= {r["rule"] for r in results}
    error, = [f for f in results if f["rule"] == "S006"]
    assert error["related"][0]["file"] == str(tmp_path / "train.jsonl")


def test_invalid_default_on_frozen_port_has_scope_and_stage():
    from typewright.hierarchy_validation import GraphError, validate_hierarchy_artifact

    draft = lower_hierarchy(HierarchySource.load(CONTRACT / "chain.json"))
    node = draft.nodes[1]
    node.program.state["urgent"].required = False
    node.inputs["urgent"].default = "private_marker"
    with pytest.raises(GraphError, match="State field") as error:
        validate_hierarchy_artifact(draft)
    assert (error.value.scope, error.value.stage) == ("artifact", "priority")


@pytest.mark.parametrize("fmt", ["text", "json", "sarif"])
def test_all_formats_hide_sensitive_dynamic_references(tmp_path, capsys, fmt):
    data = json.loads((CONTRACT / "conditional.json").read_text())
    data["graph"]["stages"][1]["when"]["all"][0]["ref"]["stage"] = "private_marker"
    file = tmp_path / "source.json"
    file.write_text(json.dumps(data))
    assert main(["lint", str(file), "--format", fmt]) == 1
    output = capsys.readouterr()
    assert "H002" in output.out
    assert "private_marker" not in output.out + output.err


def test_duplicate_annotations_caught_by_compile_guard(tmp_path, capsys):
    rows = {s: [{"id": s, "state": {"message": s}, "expected": {"priority": 1}}] for s in SPLITS}
    annotation = {"stage": "signal", "decision": "urgent", "value": True,
                  "annotator": "private_marker", "source": "human"}
    rows["train"][0]["annotations"] = [annotation, annotation]
    _project(tmp_path, "chain", rows)
    issue, = [f for f in _lint(tmp_path, capsys) if f["rule"] == "H003"]
    assert (issue["split"], issue["line"]) == ("train", 2)


def test_forward_references_and_non_dominating_edges(tmp_path, capsys):
    file = tmp_path / "source.json"
    data = json.loads((CONTRACT / "chain.json").read_text())
    data["graph"]["stages"].reverse()
    file.write_text(json.dumps(data))
    lower_hierarchy(HierarchySource.load(file))
    assert _lint(file, capsys, 0) == []
    data = json.loads((CONTRACT / "conditional.json").read_text())
    data["graph"]["stages"][2]["inputs"]["message"] = {
        "stage": "billing", "decision": "resolution", "field": "value"}
    file.write_text(json.dumps(data, indent=2))
    with pytest.raises(DataError, match="non-dominating"):
        lower_hierarchy(HierarchySource.load(file))
    issue, = _lint(file, capsys)
    assert (issue["line"], issue["column"]) == Positions(file.read_text()).at(
        ("graph", "stages", 2, "inputs", "message"))


def test_alias_on_root_and_matching_leaves_uses_backend_guard(tmp_path, capsys):
    data = json.loads((CONTRACT / "chain.json").read_text())
    data["source"]["model"] = "jev-latest"
    for stage in data["graph"]["stages"]:
        stage["program"]["model"] = "jev-latest"
    text = json.dumps(data, indent=2)
    file = tmp_path / "source.json"
    file.write_text(text)
    lower_hierarchy(HierarchySource.load(file))  # The offline preflight is deliberately additional.
    issue, = _lint(file, capsys)
    assert issue["rule"] == "D003"
    assert (issue["line"], issue["column"]) == Positions(text).at(("source", "model"))


def test_cycle_location_ignores_downstream_dependents(tmp_path, capsys):
    data = json.loads((CONTRACT / "invalid_cycle.json").read_text())
    consumer = {**data["graph"]["stages"][0], "id": "aaa", "after": ["priority"]}
    data["graph"]["stages"].append(consumer)
    text = json.dumps(data, indent=2)
    file = tmp_path / "source.json"
    file.write_text(text)
    issue, = _lint(file, capsys)
    assert (issue["line"], issue["column"]) == Positions(text).at(("graph", "stages", 1, "id"))


@pytest.mark.parametrize("minimum,status", [(6, 0), (7, 1)])
def test_graph_honors_calibration_minimum(minimum, status, capsys):
    assert main(["lint", str(EXAMPLES / "hierarchy/support"), "--format", "json",
                 "--min-calibration-samples", str(minimum), "--fail-level", "warning"]) == status
    warnings = [f["rule"] for f in json.loads(capsys.readouterr().out)["findings"]
                if f["severity"] == "warning"]
    assert warnings == (["S008"] if status else [])


@pytest.mark.parametrize("problem", ["export_limit", "definition_scope"])
def test_nested_graph_locations(tmp_path, capsys, problem):
    data = json.loads((CONTRACT / "nested.json").read_text())
    if problem == "export_limit":
        data["limits"]["max_expanded_nodes"] = 3
        path = ("limits", "max_expanded_nodes")
    else:
        graph = data["definitions"]["artifact"] = data["definitions"].pop("check_note")
        for stage in data["graph"]["stages"]:
            stage["definition"] = "artifact"
        graph["stages"].append({**graph["stages"][0], "id": "unused"})
        path = ("definitions", "artifact", "stages", 1, "id")
    file = tmp_path / "source.json"
    text = json.dumps(data, indent=2)
    file.write_text(text)
    with pytest.raises((DataError, ValidationError)):
        lower_hierarchy(HierarchySource.load(file))
    issue, = _lint(file, capsys)
    assert issue["rule"] == "H002"
    assert (issue["line"], issue["column"]) == Positions(text).at(path)
