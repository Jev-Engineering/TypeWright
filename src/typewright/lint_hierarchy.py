"""Map hierarchy validation failures to source and dataset locations."""
from pathlib import Path

from pydantic import ValidationError

from .backends import MODEL_ALIASES
from .errors import DataError
from .hierarchy import GraphShapeError, HierarchyArtifact, HierarchySource, lower_hierarchy
from .hierarchy_data import DuplicateProjection, HierarchyExample, annotation_errors
from .hierarchy_validation import GraphError, validate_hierarchy_compile_inputs
from .lint_checks import finding, validation_detail
from .lint_positions import Positions
from .lint_report import Finding, Location, Split
from .lint_splits import check_splits


def _check_data(file: Path, source: HierarchySource, draft: HierarchyArtifact, files: dict[Split, Path],
                minimum: int, findings: list[Finding]) -> None:
    rows = {split: [] for split in files}
    locations: dict[tuple[str, str], Location] = {}
    nodes = {node.id: node for node in draft.nodes}

    def collect(split: Split, row: HierarchyExample, positions: Positions) -> None:
        rows[split].append(row)
        line, column = positions.at(("state",))
        locations[split, row.id] = Location(file=str(files[split]), line=line, column=column)
        for index, _ in annotation_errors(row, nodes):
            findings.append(finding(files[split], "H003", "Invalid or duplicate stage annotation.",
                                    positions.at(("annotations", index)), split=split))

    start = len(findings)
    check_splits(files, draft.source, minimum, findings, row_type=HierarchyExample, on_row=collect)
    for issue in findings[start:]:
        if issue.severity == "error":
            issue.message += " Graph projection checks skipped."
            return
    try:
        validate_hierarchy_compile_inputs(source, rows)
    except DuplicateProjection as error:
        split, _ = error.current
        site = locations[error.current]
        issue = finding(files[split], "H003", "Duplicate stage projection. Further projections skipped.",
                        (site.line, site.column), split=split)
        issue.related.append(locations[error.previous])
        findings.append(issue)
    except (DataError, ValueError, TypeError, OverflowError, RecursionError):
        findings.append(finding(file, "H003", "Invalid graph data. Remaining projection checks skipped."))


def hierarchy(file: Path, data: dict, positions: Positions, findings: list[Finding],
              splits: dict[Split, Path], minimum: int = 10) -> HierarchySource | None:
    root = data.get("source")
    model = root.get("model") if isinstance(root, dict) else None
    if isinstance(model, str) and model in MODEL_ALIASES:
        findings.append(finding(file, "D003", "Pin a versioned model.", positions.at(("source", "model"))))
    try:
        source = HierarchySource.model_validate(data)
    except ValidationError as error:
        skipped = " Graph and split checks skipped."
        for detail in error.errors(include_input=False, include_url=False):
            message, at = validation_detail(positions, detail["loc"], detail["type"])
            cause = detail.get("ctx", {}).get("error")
            if isinstance(cause, GraphShapeError):
                at = positions.at((*detail["loc"], *cause.path), key=cause.key)
                if cause.path == ("final",):
                    message = "Each output needs exactly one final mapping."
            elif detail["type"] == "union_tag_invalid":
                at = positions.at((*detail["loc"], "kind"))
            findings.append(finding(file, "H001", message + skipped, at))
        return None
    try:
        # Lowering validates all graph scopes, then enforces expansion and frozen limits.
        draft = lower_hierarchy(source)
    except ValidationError as error:
        # The final lowered artifact also counts exports against the source limits.
        for detail in error.errors(include_input=False, include_url=False):
            cause = detail.get("ctx", {}).get("error")
            path = cause.path if isinstance(cause, GraphShapeError) else ("graph",)
            findings.append(finding(file, "H002", "Invalid lowered graph. Split checks skipped.",
                                    positions.at(path)))
        return None
    except GraphError as error:
        at = positions.at(error.path) if error.path else positions.stage(error.scope, error.stage)
        findings.append(finding(file, "H002", error.hint + " Remaining graph and split checks skipped.", at))
        return None
    except (DataError, ValueError, TypeError, OverflowError, RecursionError):
        findings.append(finding(file, "H002", "Invalid graph. Remaining graph and split checks skipped.",
                                positions.at(("graph",))))
        return None
    if splits:
        _check_data(file, source, draft, splits, minimum, findings)
    return source
