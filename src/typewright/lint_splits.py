"""Collect privacy-safe JSONL diagnostics while indexing split isolation."""
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from .data import MAX_LINE_LENGTH, Example, SplitIndex, gold_errors, iter_records
from .errors import DataError
from .io import fingerprint
from .lint_checks import finding, validation_errors
from .lint_positions import Point, Positions
from .lint_report import Finding, Location, Split
from .models import UseCase, project_state

_COLLISIONS = {
    "id": ("S004", "Duplicate example ID."),
    "state": ("S005", "Duplicate model-visible state."),
    "group": ("S006", "Group spans multiple splits."),
}
_PROJECTION_ERRORS = (DataError, ValueError, TypeError, OverflowError, RecursionError)


def _check_row(row: Example, source: UseCase, split: Split, file: Path, positions: Positions,
               findings: list[Finding]) -> str | None:
    """Return the digest only when all projected fields are safe to compare."""
    for key in row.state.keys() - source.state.keys():
        findings.append(finding(file, "S007", "Undeclared state field dropped by projection.",
                                positions.at(("state", key), key=True), split=split))
    try:
        digest = fingerprint(project_state(source.state, row.state))
    except _PROJECTION_ERRORS:
        digest = None
        # Reuse the projection authority per field only on a failed projection.
        for key, spec in source.state.items():
            try:
                project_state({key: spec}, row.state)
            except _PROJECTION_ERRORS:
                message = ("Required state field missing." if key not in row.state else "Invalid state field.")
                findings.append(finding(file, "S002", message + " Projected-state comparison skipped.",
                                        positions.at(("state", key)), split=split))
    for key, _ in gold_errors(row, source):
        if key not in row.expected:
            message = "Required gold label missing."
        elif key not in source.decisions:
            message = "Unexpected gold label."
        else:
            message = "Invalid gold label."
        at = positions.at(("expected", key), key=key not in source.decisions)
        findings.append(finding(file, "S002", message, at, split=split))
    return digest


def check_splits(files: dict[Split, Path], source: UseCase, minimum: int,
                 findings: list[Finding], *, row_type: type[Example] = Example,
                 on_row: Callable[[Split, Example, Positions], None] | None = None) -> None:
    """Index only field positions, IDs, digests and groups across physical rows."""
    index = SplitIndex[dict[str, Point]]()
    for split, file in files.items():
        nonempty = False
        valid = 0
        for number, line, result in iter_records(file, row_type):
            nonempty = True
            if len(line) > MAX_LINE_LENGTH:
                findings.append(finding(file, "S001", "Oversize record. Row checks skipped.",
                                        (number, 1), split=split))
                continue
            positions = Positions(line.rstrip("\r\n"), line_offset=number - 1)
            if isinstance(result, ValidationError):
                errors = validation_errors(file, "S001", result, positions, split=split,
                                           skipped=" Row checks skipped.")
                if row_type is not Example:
                    for item, detail in zip(errors, result.errors(include_input=False), strict=True):
                        if detail["loc"][:1] == ("annotations",):
                            item.rule = "H003"
                findings.extend(errors)
            elif isinstance(result, Exception):
                findings.append(finding(file, "S001", "Invalid record. Remaining row checks skipped.",
                                        positions.error, split=split))
            else:
                start = len(findings)
                digest = _check_row(result, source, split, file, positions, findings)
                # Stage annotations can fail independently of state and final labels.
                if on_row:
                    on_row(split, result, positions)
                if not any(f.severity == "error" for f in findings[start:]):
                    valid += 1
                site = {key: positions.at((key,), key=True) for key in _COLLISIONS}
                for field, previous, other in index.collisions(split, result, digest, site):
                    rule, message = _COLLISIONS[field]
                    issue = finding(file, rule, message, site[field], split=split)
                    line_no, column = other[field]
                    issue.related.append(Location(file=str(files[previous]), line=line_no, column=column))
                    findings.append(issue)
        if not nonempty:
            findings.append(finding(file, "S003", "Empty split.", split=split))
        if split == "calibration" and valid < minimum:
            findings.append(finding(file, "S008", "Fewer valid calibration rows than the configured minimum.",
                                    split=split))
