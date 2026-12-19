"""Flat declaration checks."""
from pathlib import Path

from pydantic import ValidationError

from .lint_checks import validation_errors
from .lint_positions import Positions
from .lint_report import Finding
from .models import UseCase


def declaration(file: Path, data: dict, positions: Positions, findings: list[Finding]) -> UseCase | None:
    try:
        return UseCase.model_validate(data)
    except ValidationError as error:
        findings.extend(validation_errors(file, "D002", error, positions,
                                          skipped=" Dependent checks skipped."))
        return None
