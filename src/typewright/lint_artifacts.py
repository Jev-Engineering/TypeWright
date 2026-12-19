"""Verify the same artifact envelopes as inspect and compare available declarations."""
from pathlib import Path

from pydantic import ValidationError

from .errors import CandidateError, DataError
from .hierarchy import GraphShapeError, load_artifact
from .hierarchy_validation import GraphError
from .lint_checks import finding
from .lint_positions import Positions
from .lint_report import Finding
from .models import Program, UseCase, assert_contract


def artifact(file: Path, positions: Positions, source: UseCase | None, findings: list[Finding]) -> None:
    try:
        # The hierarchy loader runs validate_hierarchy_artifact after checking the seal and schema.
        program = load_artifact(file)
    except UnicodeDecodeError:
        raise
    except ValidationError as error:
        root = "program" if error.title == "Program" else "artifact"
        for detail in error.errors(include_input=False, include_url=False):
            cause = detail.get("ctx", {}).get("error")
            if isinstance(cause, GraphShapeError):
                point = positions.at((root, *detail["loc"], *cause.path), key=cause.key)
            else:
                point = positions.at((root, *detail["loc"]), key=detail["type"] == "extra_forbidden")
            findings.append(finding(file, "A001", "Invalid artifact schema. Further artifact checks skipped.",
                                    point))
        return
    except DataError as error:
        if isinstance(error, GraphError):
            findings.append(finding(file, "A003", "Invalid frozen graph. Remaining graph checks skipped.",
                                    positions.stage("artifact", error.stage)))
        elif str(error).startswith(("Artifact content checksum", "Hierarchy artifact checksum")):
            findings.append(finding(file, "A001", "Checksum mismatch. Further artifact checks skipped.",
                                    positions.at(("sha256",))))
        else:
            findings.append(finding(file, "A001", "Invalid artifact envelope. Further artifact checks skipped.",
                                    positions.error))
        return
    except (ValueError, TypeError, OverflowError, RecursionError):
        findings.append(finding(file, "A001", "Invalid artifact. Further artifact checks skipped.",
                                positions.error))
        return

    if isinstance(program, Program):
        root = "program"
        status = program.provenance.get("status")
        if source is not None:
            try:
                assert_contract(program, source)
            except CandidateError:
                # The contract checker decides validity. Locate the first differing section.
                section = next((k for k in ("name", "model", "decisions")
                                if getattr(program, k) != getattr(source, k)), "state")
                findings.append(finding(file, "A002", "Frozen program differs from its declaration.",
                                        positions.at((root, section))))
    else:
        root = "artifact"
        status = program.provenance.status
    if status != "measured":
        findings.append(finding(file, "A004", "Program is not measured.",
                                positions.at((root, "provenance", "status"))))
