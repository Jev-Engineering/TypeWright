"""Offline renderers. Findings already contain privacy-safe messages."""
import json
from pathlib import Path
from urllib.parse import quote

from .lint_report import LintReport, Location

_SARIF_SCHEMA = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/os/schemas/sarif-schema-2.1.0.json"


def _text_location(location: Location) -> str:
    # Keep control characters in filenames from introducing new diagnostics.
    name = location.file if location.file.isprintable() else repr(location.file)
    return f"{name}:{location.line}:{location.column}"


def _physical_location(location: Location) -> dict:
    path = Path(location.file)
    uri = path.as_uri() if path.is_absolute() else quote(path.as_posix())
    return {
        "artifactLocation": {"uri": uri},
        "region": {"startLine": location.line, "startColumn": location.column},
    }


def _sarif(report: LintReport) -> dict:
    indexes = {}
    rules = []
    results = []
    for finding in report.findings:
        level = "note" if finding.severity == "info" else finding.severity
        if finding.rule not in indexes:
            indexes[finding.rule] = len(rules)
            rules.append({
                "id": finding.rule,
                "shortDescription": {"text": finding.message},
                "defaultConfiguration": {"level": level},
            })
        result = {
            "ruleId": finding.rule,
            "ruleIndex": indexes[finding.rule],
            "level": level,
            "message": {"text": finding.message},
            "locations": [{"physicalLocation": _physical_location(finding)}],
        }
        if finding.related:
            result["relatedLocations"] = [
                {"id": i, "physicalLocation": _physical_location(location)}
                for i, location in enumerate(finding.related, 1)
            ]
        results.append(result)
    return {
        "$schema": _SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "typewright", "rules": rules}},
            "columnKind": "unicodeCodePoints",
            "results": results,
        }],
    }


def render(report: LintReport, format: str) -> str:
    """Serialize a sorted report without reading source files or writing output."""
    if format == "text":
        lines = []
        for finding in report.findings:
            lines.append(f"{_text_location(finding)}: {finding.severity} {finding.rule} {finding.message}")
            lines.extend(f"  related: {_text_location(location)}" for location in finding.related)
        return "\n".join(lines) + "\n" if lines else "No findings.\n"
    if format == "json":
        document = report.model_dump(exclude_defaults=True)
    elif format == "sarif":
        document = _sarif(report)
    else:
        raise ValueError("Unknown lint output format.")
    return json.dumps(document, indent=2, allow_nan=False) + "\n"
