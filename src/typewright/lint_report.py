"""Public interchange contract for version 1 of the offline lint report."""
from typing import Literal

from pydantic import Field, PositiveInt

from .models import StrictModel

Severity = Literal["error", "warning", "info"]
Split = Literal["train", "validation", "calibration", "test"]


class Location(StrictModel):
    file: str = Field(min_length=1)
    line: PositiveInt
    column: PositiveInt


class Finding(Location):
    rule: str = Field(pattern=r"^[A-Z][0-9]{3}$")
    severity: Severity
    message: str = Field(min_length=1)
    split: Split | None = None
    related: list[Location] = Field(default_factory=list)


class LintReport(StrictModel):
    version: Literal[1]
    findings: list[Finding]
