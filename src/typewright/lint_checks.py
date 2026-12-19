"""Shared lint diagnostics. Coordinates may use untrusted paths, messages never do."""
from pathlib import Path

from pydantic import ValidationError

from .lint_positions import Point, Positions
from .lint_report import Finding, Severity, Split

LEVELS: tuple[Severity, ...] = ("info", "warning", "error")
RULES: dict[str, Severity] = {
    "D001": "error", "D002": "error", "D003": "error",
    "S001": "error", "S002": "error", "S003": "error", "S004": "error",
    "S005": "error", "S006": "error", "S007": "info", "S008": "warning",
    "H001": "error", "H002": "error", "H003": "error",
    "A001": "error", "A002": "error", "A003": "error", "A004": "info", "P001": "error",
}


def finding(file: Path, rule: str, message: str, at: tuple[int, int] = (1, 1),
            *, split: Split | None = None) -> Finding:
    return Finding(file=str(file), line=at[0], column=at[1], rule=rule, severity=RULES[rule],
                   message=message, split=split)


def validation_detail(positions: Positions, path: tuple, kind: str) -> tuple[str, Point]:
    """Map a Pydantic error to a safe message and source coordinates."""
    message = {
        "extra_forbidden": "Unknown field.",
        "missing": "Required field missing.",
        "literal_error": "Unsupported option.",
    }.get(kind, "Invalid field or document shape.")
    return message, positions.at(path, key=kind == "extra_forbidden")


def validation_errors(file: Path, rule: str, error: ValidationError, positions: Positions,
                      *, split: Split | None = None, skipped: str = "") -> list[Finding]:
    results = []
    for detail in error.errors(include_input=False, include_context=False, include_url=False):
        message, at = validation_detail(positions, detail["loc"], detail["type"])
        results.append(finding(file, rule, message + skipped, at, split=split))
    return results
