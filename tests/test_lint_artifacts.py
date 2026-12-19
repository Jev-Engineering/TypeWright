"""Offline envelope, graph, contract and provenance diagnostics."""
from pathlib import Path

import pytest

from typewright.cli import main
from typewright.errors import DataError
from typewright.hierarchy import HierarchySource, load_artifact, lower_hierarchy
from typewright.io import atomic_json, fingerprint
from typewright.lint_report import LintReport

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def report(capsys, *paths, code=1):
    assert main(["lint", *map(str, paths), "--format", "json"]) == code
    capture = capsys.readouterr()
    assert not capture.err
    return LintReport.model_validate_json(capture.out).findings


def test_shipped_flat_matches_source_and_is_informational(capsys):
    source = EXAMPLES / "support_triage/usecase.yaml"
    program = EXAMPLES / "compiled_demo/program.s1.json"
    info, = report(capsys, source, program, code=0)
    assert info.rule == "A004" and info.severity == "info"
    line = program.read_text().splitlines()[info.line - 1]
    assert line[info.column - 1:].startswith('"synthetic"')
    assert main(["lint", str(EXAMPLES / "compiled_demo"), "--fail-level", "info"]) == 1


@pytest.mark.parametrize("change", ["name", "model", "decisions", "state"])
def test_drift_reuses_contract_and_draft_stays_visible(tmp_path, capsys, source, program, change):
    program.save(tmp_path / "draft.s1.json")
    if change == "state":
        source.state["message"].description = "changed"
    elif change == "decisions":
        source.decisions["urgent"].goal = "New goal"
    else:
        setattr(source, change, "changed")
    atomic_json(tmp_path / "usecase.json", source.model_dump(mode="json"))
    findings = report(capsys, tmp_path)
    assert {f.rule for f in findings} == {"A002", "A004"}
    drift = next(f for f in findings if f.rule == "A002")
    assert drift.severity == "error" and "architect" not in drift.message.lower()
    assert drift.line > 1


def test_whole_project_continues_after_bad_envelopes(tmp_path, capsys, program):
    program.save(tmp_path / "good.s1.json")
    atomic_json(tmp_path / "bad.s1.json", {"unexpected": "value"})
    body = program.model_dump(mode="json")
    atomic_json(tmp_path / "tampered.s1.json", {"program": body, "sha256": "0" * 64})
    body["model"] = ["private-diagnostic-sentinel"]
    atomic_json(tmp_path / "invalid.s1.json", {"program": body, "sha256": fingerprint(body)})
    findings = {Path(f.file).name: f for f in report(capsys, tmp_path)}
    assert {name: f.rule for name, f in findings.items()} == {
        "bad.s1.json": "A001", "good.s1.json": "A004",
        "invalid.s1.json": "A001", "tampered.s1.json": "A001",
    }
    assert "private-diagnostic-sentinel" not in str(findings)
    for name, key in [("invalid.s1.json", "model"), ("tampered.s1.json", "sha256")]:
        assert key in (tmp_path / name).read_text().splitlines()[findings[name].line - 1]


def test_frozen_graph_is_revalidated_after_rehash(tmp_path, capsys):
    path = tmp_path / "hierarchy.s1.json"
    graph = lower_hierarchy(HierarchySource.load(EXAMPLES / "hierarchy_contract/chain.json"))
    graph.save(path)
    draft, = report(capsys, path, code=0)
    assert draft.rule == "A004"
    data = graph.model_dump(mode="json")
    data["nodes"][1]["inputs"]["urgent"]["field"] = "p_true"
    atomic_json(path, {"artifact": data, "sha256": fingerprint(data)})
    with pytest.raises(DataError, match="input type mismatch"):
        load_artifact(path)
    invalid, = report(capsys, path)
    assert invalid.rule == "A003" and invalid.line > 1
    assert "priority" in path.read_text().splitlines()[invalid.line - 1]


def test_measured_status_only_controls_info_rule(tmp_path, capsys, program):
    # Synthetic test of status dispatch, never measurement evidence.
    program.provenance = {"status": "measured", "fixture_only": True}
    path = tmp_path / "fixture.s1.json"
    program.save(path)
    assert not report(capsys, path, code=0)
