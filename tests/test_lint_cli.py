"""End-to-end contracts independent of individual rule families."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from typewright.cli import main
from typewright.lint_report import LintReport

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "examples/support_triage"


def test_base_lint_is_offline_read_only_and_import_isolated(tmp_path):
    project = tmp_path / "project"
    shutil.copytree(PROJECT, project)
    code = """
import sys
def audit(event, args):
    if event.startswith("socket.") or event in ("os.mkdir", "os.remove", "os.rename"):
        raise AssertionError(event)
    if event == "open" and args[2] & 3:
        raise AssertionError("file opened for writing")
sys.addaudithook(audit)
from typewright.cli import main
assert main(["lint", "project", "--format", "json"]) == 0
assert not {"dspy", "gepa", "typesafe_sdk"} & set(sys.modules)
"""
    run = subprocess.run([sys.executable, "-B", "-c", code], cwd=tmp_path, text=True,
                         env=dict(os.environ, PYTHONPATH=str(ROOT / "src")), capture_output=True)
    assert run.returncode == 0, run.stderr
    LintReport.model_validate_json(run.stdout)


@pytest.mark.parametrize("name,text,position", [
    ("usecase.yaml", "name: okay\nstate: {}\ndecisions: {}\nprivate_input: hidden\n", (4, 1)),
    ("spec.json", '{\n  "name": "okay", "state": {}, "decisions": {},\n  "private_input": "hidden"}', (3, 3)),
])
def test_source_diagnostics_are_positioned_and_private(tmp_path, capsys, name, text, position):
    path = tmp_path / name
    path.write_text(text)
    for fmt in ("text", "json", "sarif"):
        assert main(["lint", str(path), "--format", fmt]) == 1
        capture = capsys.readouterr()
        assert "hidden" not in capture.out + capture.err
        assert "private_input" not in capture.out + capture.err
        if fmt == "json":
            first = LintReport.model_validate_json(capture.out).findings[0]
            assert (first.line, first.column) == position
        if fmt == "sarif":
            assert json.loads(capture.out)["version"] == "2.1.0"


def test_project_discovery_and_jsonl_positions(tmp_path, capsys):
    shutil.copytree(PROJECT, tmp_path, dirs_exist_ok=True)
    (tmp_path / "train.jsonl").write_text('\n{"id": "ok", "state": {}, "expected": {}, "private": 1}\n'
                                          '   {"id": ]\n{"id":\n{}\n')
    result = tmp_path / "report.json"
    assert main(["lint", str(tmp_path), "--format", "json", "--out", str(result)]) == 1
    assert not capsys.readouterr().out
    findings = LintReport.model_validate_json(result.read_text()).findings
    errors = [f for f in findings if f.severity == "error"]
    assert [(f.line, f.column) for f in errors] == [(2, 43), (3, 11), (4, 7), (5, 1), (5, 1), (5, 1)]
    assert all(f.split == "train" for f in errors)


def test_usage_and_io_return_two(tmp_path, capsys):
    assert main(["lint", str(tmp_path)]) == 2
    assert main(["lint", str(tmp_path / "missing.yaml")]) == 2
    assert main(["lint", str(PROJECT / "usecase.yaml"), "--test", "test.jsonl"]) == 2
    assert main(["lint", str(PROJECT), "--min-calibration-samples", "0"]) == 2
    (tmp_path / "pyproject.toml").write_text('[tool.typewright.lint]\nfail_level="private_value"')
    (tmp_path / "usecase.yaml").write_text("bad")
    assert main(["lint", str(tmp_path)]) == 2
    assert "private_value" not in capsys.readouterr().err


def test_no_overwriting_inputs_and_no_unreasoned_suppression(tmp_path):
    file = tmp_path / "usecase.yaml"
    text = (PROJECT / file.name).read_text() + "unexpected: 1  # typewright: ignore D002 -- compatibility\n"
    file.write_text(text)
    assert main(["lint", str(file), "--out", str(file)]) == 2
    assert file.read_text() == text
    assert main(["lint", str(file)]) == 0
    file.write_text(text.replace(" -- compatibility", ""))
    assert main(["lint", str(file)]) == 2


def test_explicit_split_paths_and_graph_discovery(tmp_path):
    options = [item for split in ("train", "validation", "calibration", "test")
               for item in ("--" + split, str(PROJECT / (split + ".jsonl")))]
    assert main(["lint", str(PROJECT / "usecase.yaml"), *options]) == 0
    graph = ROOT / "examples/hierarchy/support"
    assert main(["lint", str(graph)]) == 0
    shutil.copytree(graph, tmp_path, dirs_exist_ok=True)
    (tmp_path / "train.jsonl").write_text("invalid\n")
    assert main(["lint", str(tmp_path)]) == 1


@pytest.mark.parametrize("text", ["name: !!bool other", "name: !!int ''", "name: !!timestamp invalid",
                                  "name: [\n", "name: !!binary a", "name: 1\nname: 2"])
def test_malformed_yaml_produces_safe_report(tmp_path, capsys, text):
    file = tmp_path / "bad.yaml"
    file.write_text(text)
    assert main(["lint", str(file), "--format", "json"]) == 1
    assert json.loads(capsys.readouterr().out)["findings"][0]["rule"] == "D001"


@pytest.mark.parametrize("escape", [r"\U00110000", r"\UFFFFFFFF"])
@pytest.mark.parametrize("comment", ["", "  # typewright: ignore D003 -- test fixture"])
def test_invalid_yaml_escape_is_a_positioned_document_error(tmp_path, capsys, escape, comment):
    file = tmp_path / "bad.yaml"
    file.write_text(f'name: private_marker\nb: "{escape}"{comment}\n')
    assert main(["lint", str(file), "--format", "json"]) == 1
    captured = capsys.readouterr()
    assert "private_marker" not in captured.out + captured.err
    error, = LintReport.model_validate_json(captured.out).findings
    assert (error.rule, error.line, error.column) == ("D001", 2, 7)


def test_yaml_alias_suppression_applies_at_the_use_site(tmp_path, capsys):
    file = tmp_path / "usecase.yaml"
    text = ("name: &name jev-latest\nmodel: *name\nstate: {item: {}}\n"
            "decisions: {label: {type: noul, goal: Decide}}\n")
    directive = "  # typewright: ignore D003 -- test fixture"
    file.write_text(text.replace("jev-latest", "jev-latest" + directive))
    assert main(["lint", str(file), "--format", "json"]) == 1
    error, = LintReport.model_validate_json(capsys.readouterr().out).findings
    assert (error.rule, error.line, error.column) == ("D003", 2, 8)
    file.write_text(text.replace("*name", "*name" + directive))
    assert main(["lint", str(file)]) == 0


def test_yaml_credential_alias_reports_the_setting_line(tmp_path, capsys):
    file = tmp_path / "settings.yaml"
    file.write_text("value: &setting private_marker\napi_key: *setting\n")
    assert main(["lint", str(tmp_path), "--format", "json"]) == 1
    captured = capsys.readouterr()
    assert "private_marker" not in captured.out + captured.err
    error, = LintReport.model_validate_json(captured.out).findings
    assert (error.rule, error.line, error.column) == ("P001", 2, 10)


@pytest.mark.parametrize("option", ["--format", "--fail-level", "--min-calibration-samples", "--unknown"])
def test_invalid_lint_arguments_are_private(capsys, option):
    with pytest.raises(SystemExit) as exc:
        main(["lint", option, "private_value"])
    assert exc.value.code == 2
    assert "private_value" not in capsys.readouterr().err


@pytest.mark.parametrize("name", ["usecase.yaml", "program.s1.json"])
def test_unreadable_bytes_cannot_be_suppressed(tmp_path, name):
    (tmp_path / name).write_bytes(b"\xff")
    (tmp_path / "pyproject.toml").write_text(
        f'[[tool.typewright.lint.suppress]]\nrule="A001"\nfile="{name}"\nreason="test"\n')
    assert main(["lint", str(tmp_path / name)]) == 2
