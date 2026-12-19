"""Positioned declaration diagnostics retain loader and backend semantics."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from typewright.cli import main
from typewright.errors import ConfigurationError, DataError
from typewright.models import UseCase

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
BASE = """name: test
state: {item: {}}
decisions:
  label:
    type: noul
    goal: Decide
"""


def _errors(path, capsys):
    assert main(["lint", str(path), "--format", "json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert all(f["severity"] == "error" and f["file"] == str(path) for f in report["findings"])
    return [(f["rule"], f["line"], f["column"]) for f in report["findings"]]


@pytest.mark.parametrize("text,rule,line,column", [
    (BASE + "name: again", "D001", 7, 1),
    (BASE + "    criteria:\n      true: yes", "D001", 8, 7),
    (BASE + "    criteria: {other: Absent}", "D002", 7, 16),
    (BASE.replace("noul", "choice") + "    criteria: {a: First}", "D002", 7, 15),
    (BASE.replace("noul", "choice") + "    criteria: {a: First, '': Empty}", "D002", 7, 26),
    (BASE.replace("noul", "score") + "    criteria: [only]", "D002", 7, 15),
    (BASE.replace("noul", "score") + "    criteria: [" + "item, " * 10 + "item]", "D002", 7, 15),
    (BASE.replace("noul", "score"), "D002", 5, 5),
    (BASE.replace("{item: {}}", "{}"), "D002", 2, 8),
    (BASE.split("decisions:")[0] + "decisions: {}", "D002", 3, 12),
    (BASE.replace("item", "Invalid"), "D002", 2, 9),
    (BASE.replace("label", "not_an_ID"), "D002", 4, 3),
    (BASE + "    unknown: field", "D002", 7, 5),
    (BASE.replace("noul", "box"), "D002", 5, 11),
    (BASE.replace("test", "BadName"), "D002", 1, 7),
    (BASE + "model: []", "D002", 7, 8),
])
def test_positioned_yaml_loader_rejections(tmp_path, capsys, text, rule, line, column):
    path = tmp_path / "spec.yaml"
    path.write_text(text)
    with pytest.raises((DataError, ValidationError)):
        UseCase.load(path)
    assert _errors(path, capsys) == [(rule, line, column)]


def test_json_collects_independent_errors_and_alias_without_values(tmp_path, capsys):
    path = tmp_path / "spec.json"
    path.write_text("""{
  "name": "test",
  "model": "jev-latest",
  "state": {"item": {"type": "private-type"}},
  "decisions": {"flag": {"type": "choice", "goal": "Decide",
    "criteria": {"private-label": "one"}}},
  "private-key": "private-value"
}""")
    with pytest.raises(ValidationError) as rejected:
        UseCase.load(path)
    assert rejected.value.error_count() == 3
    assert _errors(path, capsys) == [
        ("D003", 3, 12), ("D002", 4, 30), ("D002", 6, 17), ("D002", 7, 3), ("P001", 7, 18),
    ]
    for fmt in ("text", "json", "sarif"):
        assert main(["lint", str(path), "--format", fmt]) == 1
        captured = capsys.readouterr()
        assert "private-" not in captured.out + captured.err


@pytest.mark.parametrize("alias", ["jev", "jev-latest", "jev-preview"])
def test_model_alias_matches_backend_guard(tmp_path, capsys, alias, program, backend):
    path = tmp_path / "usecase.yml"
    path.write_text(BASE + f"model: {alias}\n")
    assert UseCase.load(path).model == alias
    assert _errors(path, capsys) == [("D003", 7, 8)]
    program.model = alias
    with pytest.raises(ConfigurationError, match="versioned"):
        backend.evaluate(program, {})
    assert backend.budget.used == 0
    path.write_text(BASE + "model: jev-1.13.0\n")
    assert main(["lint", str(path)]) == 0


@pytest.mark.parametrize("path", [
    EXAMPLES / "support_triage/usecase.yaml", EXAMPLES / "file_organizer.yaml", EXAMPLES / "pr_risk.yaml",
    *sorted(EXAMPLES.glob("hierarchy/*/flat_source.json")),
])
def test_shipped_declarations_pass(path):
    assert main(["lint", str(path)]) == 0
