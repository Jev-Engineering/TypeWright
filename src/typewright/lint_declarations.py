"""Flat declaration checks."""
from pathlib import Path

from pydantic import ValidationError

from .backends import MODEL_ALIASES
from .lint_checks import finding, validation_detail
from .lint_positions import Point, Positions
from .lint_report import Finding
from .models import ID, UseCase


def _detail(data: dict, positions: Positions, path: tuple, kind: str) -> tuple[str, Point]:
    # Pydantic locates after-model errors at the enclosing object. Only narrow
    # the location after the authoritative validator has rejected that object.
    if kind == "value_error" and not path:  # UseCase.check_ids
        for field in ("state", "decisions"):
            if not data[field]:
                return "Declare at least one state field and decision.", positions.at((field,))
        for field in ("state", "decisions"):
            for key in data[field]:
                if not ID.fullmatch(key):
                    return "Invalid state or decision identifier.", positions.at((field, key), key=True)
    if kind == "value_error" and len(path) == 2 and path[0] == "decisions":  # Decision.validate_decision
        decision = data["decisions"][path[1]]
        criteria = decision.get("criteria")
        target = (*path, "criteria")
        if isinstance(criteria, dict):
            for key in criteria:
                if decision["type"] == "noul" and key not in {"true", "false"}:
                    return "Invalid Noul criterion name.", positions.at((*target, key), key=True)
                if decision["type"] == "choice" and not key.strip():
                    return "Empty Choice option name.", positions.at((*target, key), key=True)
        return "Invalid decision criteria.", positions.at(target)
    return validation_detail(positions, path, kind)


def declaration(file: Path, data: dict, positions: Positions, findings: list[Finding]) -> UseCase | None:
    model = data.get("model")
    if isinstance(model, str) and model in MODEL_ALIASES:
        findings.append(finding(file, "D003", "Pin a versioned model.", positions.at(("model",))))
    try:
        return UseCase.model_validate(data)
    except ValidationError as error:
        for detail in error.errors(include_input=False, include_context=False, include_url=False):
            message, at = _detail(data, positions, detail["loc"], detail["type"])
            findings.append(finding(file, "D002", message + " Dependent checks skipped.", at))
        return None
