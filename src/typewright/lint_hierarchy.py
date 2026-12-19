"""Hierarchy source validation."""
from pathlib import Path

from pydantic import ValidationError

from .errors import DataError
from .hierarchy import HierarchySource, lower_hierarchy
from .hierarchy_data import read_hierarchy_jsonl
from .hierarchy_validation import validate_hierarchy_compile_inputs
from .lint_checks import finding, validation_errors
from .lint_positions import Positions
from .lint_report import Finding, Split


def hierarchy(file: Path, data: dict, positions: Positions, findings: list[Finding],
              splits: dict[Split, Path]) -> HierarchySource | None:
    try:
        source = HierarchySource.model_validate(data)
    except ValidationError as error:
        findings.extend(validation_errors(file, "H001", error, positions,
                                          skipped=" Graph and split checks skipped."))
        return None
    try:
        draft = lower_hierarchy(source)
    except (DataError, ValueError, TypeError, OverflowError, RecursionError):
        findings.append(finding(file, "H002", "Invalid graph. Remaining graph and split checks skipped.",
                                positions.at(("graph",))))
        return None
    if splits:
        rows = {}
        for split, path in splits.items():
            try:
                rows[split] = read_hierarchy_jsonl(path, draft)
            except DataError:
                findings.append(finding(path, "H003", "Invalid graph split. Remaining rows and isolation checks skipped.",
                                        split=split))
        if len(rows) == len(splits):
            try:
                validate_hierarchy_compile_inputs(source, rows)
            except (DataError, ValueError, TypeError, OverflowError, RecursionError):
                findings.append(finding(file, "H003", "Invalid graph data. Remaining split checks skipped."))
    return source
