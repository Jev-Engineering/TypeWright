"""Flat split lint must follow the compiler across all four splits."""
import json
from pathlib import Path
import shutil

import pytest

from typewright.cli import main
from typewright.data import assert_disjoint, dataset_hash, read_jsonl
from typewright.errors import DataError
from typewright.lint_report import LintReport

PROJECT = Path(__file__).resolve().parents[1] / "examples/support_triage"


@pytest.fixture
def files(tmp_path):
    shutil.copy(PROJECT / "usecase.yaml", tmp_path)
    paths = {}
    for split in ("train", "validation", "calibration", "test"):
        paths[split] = tmp_path / f"{split}.jsonl"
        paths[split].write_text("\n" + json.dumps(row(split)) + "\n")
    return paths


def row(name):
    return {"id": name, "state": {"message": f"private_state_{name}", "customer_plan": "private_plan"},
            "group": f"private_group_{name}",
            "expected": {"department": "technical", "urgent": True, "frustration": 1}}


def lint(root, capsys, code=1, *options):
    assert main(["lint", str(root), "--format", "json", *options]) == code
    return LintReport.model_validate_json(capsys.readouterr().out).findings


def test_independent_field_and_row_failures(files, tmp_path, capsys, source):
    invalid = row("bad")
    invalid["state"] = {"message": 1, "extra": "private_value"}
    invalid["expected"] = {"urgent": 1, "frustration": 10, "extra": False}
    line = json.dumps(invalid)
    files["validation"].write_text("\n" + line + "\n\n{\n")
    files["test"].write_text(" \n")
    for split in ("validation", "test"):
        with pytest.raises(DataError):
            read_jsonl(files[split], source)
    findings = lint(tmp_path, capsys)
    errors = [f for f in findings if f.rule == "S002"]
    assert all(f.line == 2 and f.file == str(files["validation"]) for f in errors)
    assert [f.column for f in errors] == sorted([
        line.index('{"message"') + 1, line.index("1") + 1,
        line.index('{"urgent"') + 1, line.index("1", line.index('"urgent"')) + 1,
        line.index("10") + 1, line.rindex('"extra"') + 1,
    ])
    assert {(f.rule, f.split, f.line) for f in findings if f.rule != "S002"} == {
        ("S001", "validation", 4), ("S003", "test", 1),
        ("S007", "validation", 2), ("S008", "calibration", 1),
    }


@pytest.mark.parametrize("field,rule", [("id", "S004"), ("state", "S005"), ("group", "S006")])
def test_both_collision_sites_and_loader_parity(files, source, tmp_path, capsys, field, rule):
    duplicate = row("holdout")
    duplicate[field] = row("train")[field]
    if field == "state":
        duplicate[field]["ignored"] = "private_dropped"
    files["test"].write_text("\n\n  " + json.dumps(duplicate))
    with pytest.raises(DataError):
        assert_disjoint({key: read_jsonl(file, source) for key, file in files.items()}, source)
    error, = [f for f in lint(tmp_path, capsys) if f.severity == "error"]
    assert (error.rule, error.split, error.file, error.line) == (rule, "test", str(files["test"]), 3)
    assert error.column == files["test"].read_text().splitlines()[2].index(f'"{field}"') + 1
    other, = error.related
    assert (other.file, other.line, other.column) == (
        str(files["train"]), 2, json.dumps(row("train")).index(f'"{field}"') + 1)


@pytest.mark.parametrize("fmt", ["json", "sarif", "text"])
def test_all_collisions_and_bad_labels_are_private(files, tmp_path, capsys, fmt):
    duplicate = row("train")
    duplicate["expected"]["department"] = "private_gold"
    duplicate["state"]["private_key"] = "private_drop"
    files["validation"].write_text(json.dumps(duplicate) + "\n")
    assert main(["lint", str(tmp_path), "--format", fmt]) == 1
    result = capsys.readouterr()
    for rule in ("S002", "S004", "S005", "S006", "S007"):
        assert rule in result.out
    assert "private_" not in result.out + result.err


def test_same_split_and_thresholds(files, tmp_path, capsys):
    second = row("other")
    second["group"] = row("train")["group"]
    second["state"]["unseen"] = "internal"
    with files["train"].open("a") as stream:
        stream.write(json.dumps(second) + "\n")
    assert [(f.rule, f.severity) for f in lint(tmp_path, capsys, 0)] == [("S008", "warning"), ("S007", "info")]
    for level, minimum, code in (("warning", 1, 0), ("warning", 2, 1), ("info", 1, 1)):
        lint(tmp_path, capsys, code, "--fail-level", level, "--min-calibration-samples", str(minimum))
    with files["train"].open("a") as stream:
        stream.write(json.dumps(second) + "\n")
    assert [f.rule for f in lint(tmp_path, capsys) if f.severity == "error"] == ["S004", "S005"]


def test_example_project_is_clean(capsys):
    assert lint(PROJECT, capsys, 0) == []


@pytest.mark.parametrize("bad_record", ['{"id":"private","id":1}', "NaN", "1" * 1_000_001])
def test_bad_jsonl_does_not_hide_following_rows(files, tmp_path, capsys, source, bad_record):
    path = files["train"]
    bad_state = row("invalid")
    bad_state["state"]["message"] = 3
    path.write_text(bad_record + "\n" + json.dumps(bad_state) + "\n")
    with pytest.raises(DataError):
        read_jsonl(path, source)
    assert [(f.rule, f.line) for f in lint(tmp_path, capsys) if f.split == "train"] == [
        ("S001", 1), ("S002", 2)]


@pytest.mark.parametrize("fragment", [r'"\udc84"', r'{"private_\ud800": 1}', "1e400"])
def test_dropped_metadata_must_be_valid_for_provenance(files, tmp_path, capsys, source, fragment):
    # Dropped fields still enter the fingerprint of the full dataset.
    record = row("train")
    record["state"]["unused"] = {"nested": "replace"}
    record["state"]["password"] = "private_synthetic_fixture"
    line = json.dumps(record).replace('"replace"', fragment)
    files["train"].write_text("\n" + line + "\n")
    with pytest.raises(DataError, match="line 2"):
        read_jsonl(files["train"], source)
    issues = [f for f in lint(tmp_path, capsys) if f.file == str(files["train"])]
    assert [(f.rule, f.line, f.column) for f in issues] == [
        ("S001", 2, line.index(fragment.removeprefix("{")) + 1),
        ("P001", 2, line.index('"private_synthetic_fixture"') + 1),
    ]
    assert all("private_" not in f.model_dump_json() for f in issues)


def test_valid_surrogate_pair_preserves_fingerprint(files, tmp_path, capsys, source):
    record = row("train")
    record["state"]["unused"] = "\U0001f98a"
    path = files["train"]
    path.write_text(json.dumps(record), encoding="utf-8")
    escaped = dataset_hash(read_jsonl(path, source))
    assert [f.rule for f in lint(tmp_path, capsys, 0) if f.split == "train"] == ["S007"]
    path.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    assert dataset_hash(read_jsonl(path, source)) == escaped
