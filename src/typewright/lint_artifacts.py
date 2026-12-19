"""Verify the same artifact envelopes as inspect."""
from pathlib import Path

from .errors import DataError
from .hierarchy import load_artifact
from .lint_checks import finding
from .lint_report import Finding


def artifact(file: Path, findings: list[Finding]) -> None:
    try:
        load_artifact(file)
    except UnicodeDecodeError:
        raise
    except (DataError, ValueError, TypeError, OverflowError, RecursionError):
        findings.append(finding(file, "A001", "Invalid artifact. Remaining artifact checks skipped."))
