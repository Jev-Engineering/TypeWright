"""Collect errors across independent JSONL rows."""
from pathlib import Path

from pydantic import ValidationError

from .data import MAX_LINE_LENGTH, iter_jsonl
from .lint_checks import finding, validation_errors
from .lint_positions import Positions
from .lint_report import Finding, Split
from .models import UseCase


def check_splits(files: dict[Split, Path], source: UseCase, minimum: int,
                 findings: list[Finding]) -> None:
    for split, file in files.items():
        nonempty = False
        for number, line, result in iter_jsonl(file, source):
            nonempty = True
            if not isinstance(result, Exception):
                continue
            if len(line) > MAX_LINE_LENGTH:
                findings.append(finding(file, "S001", "Oversize record. Row checks skipped.",
                                        (number, 1), split=split))
                continue
            positions = Positions(line.rstrip("\r\n"), line_offset=number - 1)
            if isinstance(result, ValidationError):
                findings.extend(validation_errors(file, "S001", result, positions,
                                                  split=split, skipped=" Row checks skipped."))
            else:
                findings.append(finding(file, "S001", "Invalid record. Remaining row checks skipped.",
                                        positions.error, split=split))
        if not nonempty:
            findings.append(finding(file, "S003", "Empty split.", split=split))
