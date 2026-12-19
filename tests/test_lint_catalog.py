"""Each documented rule must fire on its own fixture and clear on its control."""
import json
from pathlib import Path
import re

import pytest
from pydantic import ValidationError

from typewright.architect import template_program
from typewright.cli import main
from typewright.data import assert_disjoint, read_jsonl
from typewright.errors import CandidateError, DataError
from typewright.hierarchy import HierarchySource, load_artifact, lower_hierarchy
from typewright.hierarchy_data import read_hierarchy_jsonl
from typewright.hierarchy_validation import validate_hierarchy_compile_inputs
from typewright.io import atomic_json, fingerprint, load_document
from typewright.lint_checks import RULES
from typewright.lint_report import LintReport
from typewright.models import UseCase, assert_contract

ROOT = Path(__file__).resolve().parents[1]
CHAIN = ROOT / "examples/hierarchy_contract/chain.json"
SPLITS = ("train", "validation", "calibration", "test")
NEW = {"D003", "S007", "S008", "A004", "P001"}


def test_catalog_matches_registry_and_fixtures():
    text = (ROOT / "docs/LINT.md").read_text(encoding="utf-8")
    entries = re.findall(r"^\| ([A-Z]\d{3}) \| (\w+) \| (Wrapped|New)\b[^|]+\| ([^|]+) \| ([^|]+) \|$",
                         text, re.MULTILINE)
    assert len(entries) == len(RULES)
    assert {rule: level for rule, level, *_ in entries} == RULES
    assert {rule for rule, _, origin, *_ in entries if origin == "New"} == NEW
    assert all(bad.strip() and good.strip() for _, _, _, bad, good in entries)
    assert FIXTURES.keys() == RULES.keys()


def _declaration(root, rule, failing):
    text = (ROOT / "examples/support_triage/usecase.yaml").read_text(encoding="utf-8")
    if failing:
        if rule == "D001":
            text += "\nname: duplicate\n"
        elif rule == "D002":
            text += "\nunknown_field: true\n"
        else:
            text = text.replace("jev-1.13.0", "jev-preview")
    path = root / "usecase.yaml"
    path.write_text(text, encoding="utf-8")
    return lambda: UseCase.load(path)


def _data(root, rule, failing):
    # A one-row split is valid. Raise the threshold only in the S008 case.
    source = UseCase.model_validate(load_document(CHAIN)["source"])
    atomic_json(root / "usecase.json", source.model_dump(mode="json"))
    for name in SPLITS:
        row = {"id": name, "state": {"message": name}, "group": name, "expected": {"priority": 1}}
        if failing and name == "test":
            if rule == "S002":
                row["expected"]["priority"] = "private_label"
            elif rule in {"S004", "S006"}:
                row["id" if rule == "S004" else "group"] = "train"
            elif rule == "S005":
                row["state"]["message"] = "train"
            elif rule == "S007":
                row["state"]["other"] = "private_extra"
        line = json.dumps(row)
        if failing and name == "test" and rule in {"S001", "S003"}:
            line = "{" if rule == "S001" else ""
        (root / f"{name}.jsonl").write_text(line + "\n", encoding="utf-8")

    def validate():
        splits = {n: read_jsonl(root / f"{n}.jsonl", source) for n in SPLITS}
        assert_disjoint(splits, source)

    return validate


def _graph(root, rule, failing):
    source = root / "source.json"
    data = load_document(CHAIN)
    if failing and rule == "H001":
        data["graph"]["final"] = {}
    if failing and rule == "H002":
        data["graph"]["stages"][0]["after"] = ["priority"]
    atomic_json(source, data)
    if rule == "H003":
        for name in SPLITS:
            row = {"id": name, "state": {"message": name}, "expected": {"priority": 1}}
            if name == "test":
                row["annotations"] = [{"stage": "missing" if failing else "signal", "decision": "urgent",
                                       "value": True, "source": "human", "annotator": "synthetic_fixture"}]
            (root / f"{name}.jsonl").write_text(json.dumps(row), encoding="utf-8")

    def validate():
        graph = HierarchySource.load(source)
        draft = lower_hierarchy(graph)
        if rule == "H003":
            splits = {n: read_hierarchy_jsonl(root / f"{n}.jsonl", draft) for n in SPLITS}
            validate_hierarchy_compile_inputs(graph, splits)

    return validate


def _artifact(root, rule, failing):
    path = root / "program.s1.json"
    if rule == "A003":
        graph = lower_hierarchy(HierarchySource.load(CHAIN)).model_dump(mode="json")
        if failing:
            graph["nodes"][1]["inputs"]["urgent"]["field"] = "p_true"
        atomic_json(path, {"artifact": graph, "sha256": fingerprint(graph)})
        return lambda: load_artifact(path)
    source = UseCase.model_validate(load_document(CHAIN)["source"])
    program = template_program(source)
    if rule == "A004" and not failing:
        # Synthetic status-dispatch control only. Never use this as evidence of measurement.
        program.provenance = {"status": "measured", "fixture_only": True}
    program.save(path)
    if failing and rule == "A001":
        atomic_json(path, {**load_document(path), "sha256": "0" * 64})
    if rule == "A002":
        if failing:
            source.name = "different"
        atomic_json(root / "usecase.json", source.model_dump(mode="json"))
        return lambda: assert_contract(load_artifact(path), source)
    return lambda: load_artifact(path)


def _setting(root, rule, failing):
    setting = "private_synthetic_fixture" if failing else "fake-test-key"
    (root / ".env").write_text(f"TYPESAFE_API_KEY={setting}\n", encoding="utf-8")
    return None  # The compiler never reads .env for lint.


FIXTURES = {
    "D001": _declaration, "D002": _declaration, "D003": _declaration,
    "S001": _data, "S002": _data, "S003": _data, "S004": _data,
    "S005": _data, "S006": _data, "S007": _data, "S008": _data,
    "H001": _graph, "H002": _graph, "H003": _graph,
    "A001": _artifact, "A002": _artifact, "A003": _artifact, "A004": _artifact,
    "P001": _setting,
}


@pytest.mark.parametrize("rule", sorted(FIXTURES))
@pytest.mark.parametrize("failing", [False, True], ids=["control", "finding"])
def test_rule_and_authority_agree(tmp_path, capsys, rule, failing):
    validate = FIXTURES[rule](tmp_path, rule, failing)
    minimum = 2 if failing and rule == "S008" else 1
    status = main(["lint", str(tmp_path), "--min-calibration-samples", str(minimum), "--format", "json"])
    captured = capsys.readouterr()
    assert "private_" not in captured.out + captured.err
    findings = LintReport.model_validate_json(captured.out).findings
    assert [f.severity for f in findings if f.rule == rule] == ([RULES[rule]] if failing else [])
    errors = [f.rule for f in findings if f.severity == "error"]
    assert errors == ([rule] if failing and RULES[rule] == "error" else [])
    assert status == int(bool(errors))

    if validate:
        rejected = False
        try:
            validate()
        except (CandidateError, DataError, ValidationError):
            rejected = True
        assert rejected == (failing and rule not in NEW)
        if rule not in NEW:
            assert rejected == bool(errors)
