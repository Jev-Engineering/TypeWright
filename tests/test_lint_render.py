"""Offline output checks for the public lint report."""
import json
from pathlib import Path

from typewright.lint_render import render
from typewright.lint_report import Finding, LintReport, Location


def _report() -> LintReport:
    return LintReport(version=1, findings=[
        Finding(rule="S004", severity="error", message="Duplicate example ID.",
                file="data/test.jsonl", line=3, column=2, split="test",
                related=[Location(file="data/train.jsonl", line=1, column=8)]),
        Finding(rule="D003", severity="error", message="Pin a versioned model.",
                file="usecase.yaml", line=2, column=8),
    ])


def test_text_and_json_preserve_order_and_related_locations():
    report = _report()
    assert render(report, "text") == (
        "data/test.jsonl:3:2: error S004 Duplicate example ID.\n"
        "  related: data/train.jsonl:1:8\n"
        "usecase.yaml:2:8: error D003 Pin a versioned model.\n"
    )
    encoded = render(report, "json")
    assert encoded.endswith("\n")
    assert LintReport.model_validate_json(encoded) == report
    assert json.loads(encoded)["findings"][0]["split"] == "test"


def test_text_keeps_filenames_on_one_line():
    report = _report()
    report.findings[0].file = "new\nline\x1b.jsonl"
    result = render(report, "text")
    assert len(result.splitlines()) == 3
    assert "\x1b" not in result


def test_sarif_maps_locations_levels_and_unique_rules():
    report = _report()
    report.findings[0].related.append(Location(file="others/é #?%.jsonl", line=4, column=3))
    report.findings.extend([
        Finding(rule="S008", severity="warning", message="Small calibration split.",
                file="calibration.jsonl", line=1, column=1),
        Finding(rule="A004", severity="info", message="Program is not measured.",
                file="my folder/program.s1.json", line=4, column=5),
        report.findings[0].model_copy(update={"line": 9}),
    ])
    encoded = render(report, "sarif")
    assert encoded.endswith("\n")
    document = json.loads(encoded)
    assert document["version"] == "2.1.0"
    run, = document["runs"]
    assert run["columnKind"] == "unicodeCodePoints"
    rules = run["tool"]["driver"]["rules"]
    assert {r["id"] for r in rules} == {"S004", "D003", "S008", "A004"}
    assert len(rules) == 4
    results = run["results"]
    assert [r["level"] for r in results] == ["error", "error", "warning", "note", "error"]
    for result, finding in zip(results, report.findings, strict=True):
        rule = rules[result["ruleIndex"]]
        assert rule["id"] == result["ruleId"] == finding.rule
        assert rule["shortDescription"]["text"]
        assert rule["defaultConfiguration"]["level"] == result["level"]
        assert result["message"]["text"] == finding.message
    assert results[3]["locations"][0]["physicalLocation"] == {
        "artifactLocation": {"uri": "my%20folder/program.s1.json"},
        "region": {"startLine": 4, "startColumn": 5},
    }
    first, second = results[0]["relatedLocations"]
    assert first["id"] != second["id"]
    assert first["physicalLocation"]["region"] == {"startLine": 1, "startColumn": 8}
    assert second["physicalLocation"]["artifactLocation"]["uri"] == "others/%C3%A9%20%23%3F%25.jsonl"


def test_sarif_absolute_path_is_a_file_uri(tmp_path):
    report = _report()
    path = Path(tmp_path) / "my input.jsonl"
    report.findings[0].file = str(path)
    result = json.loads(render(report, "sarif"))["runs"][0]["results"][0]
    assert result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == path.as_uri()


def test_clean_report_is_still_machine_readable():
    report = LintReport(version=1, findings=[])
    assert json.loads(render(report, "json")) == {"version": 1, "findings": []}
    assert json.loads(render(report, "sarif"))["runs"][0]["results"] == []
