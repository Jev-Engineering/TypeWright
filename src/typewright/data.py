from __future__ import annotations
import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Generic, TypeVar

from pydantic import Field

from .errors import DataError
from .io import canonical, fingerprint, json_loads
from .models import StrictModel, UseCase, project_state


MAX_LINE_LENGTH = 1_000_000


class Example(StrictModel):
    id: str = Field(min_length=1)
    state: dict[str, Any]
    expected: dict[str, Any]
    group: str | None = None


def validate_example(example: Example, source: UseCase) -> None:
    project_state(source.state, example.state)
    for _, error in gold_errors(example, source):
        raise error


def gold_errors(example: Example, source: UseCase) -> Iterator[tuple[str, DataError]]:
    """Locate each label problem while preserving the loader's first error."""
    for key in example.expected.keys() ^ source.decisions.keys():
        yield key, DataError(f"{example.id}: expected must contain every declared decision, and nothing else.")
    for key, decision in source.decisions.items():
        if key not in example.expected:
            continue
        y = example.expected[key]
        valid = False
        if decision.type == "choice":
            valid = isinstance(y, str) and y in decision.criteria
        elif decision.type == "noul":
            valid = type(y) is bool
        else:
            valid = type(y) in (int, float) and 0 <= y <= len(decision.criteria) - 1 and math.isfinite(y)
        if not valid:
            yield key, DataError(f"{example.id}: invalid gold label for {key} ({decision.type}).")


def iter_records(path: str | Path, row_type: type[Example]) -> Iterator[tuple[int, str, Example | Exception]]:
    """Read bounded JSONL records with their physical lines before semantic validation."""
    with Path(path).open(encoding="utf-8-sig") as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            if len(line) > MAX_LINE_LENGTH:
                yield line_no, line, DataError(f"JSONL line {line_no} exceeds the 1 MB limit.")
                continue
            try:
                data = json_loads(line)
                # Provenance fingerprints include even the fields dropped by projection.
                # Reject unpaired Unicode escapes and overflowing numbers before training.
                canonical(data).encode("utf-8")
                row = row_type.model_validate(data)
            except Exception as exc:
                yield line_no, line, exc
            else:
                yield line_no, line, row


def iter_jsonl(path: str | Path, source: UseCase, *,
               row_type: type[Example] = Example) -> Iterator[tuple[int, str, Example | Exception]]:
    for number, line, row in iter_records(path, row_type):
        if isinstance(row, Example):
            try:
                validate_example(row, source)
            except Exception as exc:
                yield number, line, exc
                continue
        yield number, line, row


def read_jsonl(path: str | Path, source: UseCase) -> list[Example]:
    rows = []
    for line_no, line, row in iter_jsonl(path, source):
        if isinstance(row, Exception):
            if len(line) > MAX_LINE_LENGTH:
                raise row
            # Avoid printing row content (potentially sensitive) in the default CLI.
            raise DataError(f"Invalid dataset record at line {line_no} of {Path(path).name}.") from row
        rows.append(row)
    if not rows:
        raise DataError(f"Empty dataset: {Path(path).name}")
    return rows


_Site = TypeVar("_Site")


class SplitIndex(Generic[_Site]):
    """Retain the first occurrence of each identity, with optional caller metadata."""

    def __init__(self):
        self._seen: dict[str, dict[str, tuple[str, _Site]]] = {"id": {}, "state": {}, "group": {}}

    def collisions(self, split: str, row: Example, digest: str | None,
                   site: _Site) -> Iterator[tuple[str, str, _Site]]:
        for field, value in (("id", row.id), ("state", digest), ("group", row.group)):
            if value is None or (field == "group" and not value):
                continue
            seen = self._seen[field]
            if value not in seen:
                seen[value] = (split, site)
            else:
                previous, other = seen[value]
                if field != "group" or previous != split:
                    yield field, previous, other


def assert_disjoint(splits: dict[str, list[Example]], source: UseCase) -> None:
    """Reject reused IDs, model-visible states, and cross-split group leakage."""
    index = SplitIndex[None]()
    for split, examples in splits.items():
        if not examples:
            raise DataError(f"Empty split: {split}")
        for row in examples:
            validate_example(row, source)
            digest = fingerprint(project_state(source.state, row.state))
            for field, previous, _ in index.collisions(split, row, digest, None):
                if field == "id":
                    raise DataError(f"Duplicate example ID detected in {split} and {previous}.")
                if field == "state":
                    raise DataError(f"Duplicate model-visible state in {split} and {previous}.")
                raise DataError(f"Group leakage detected between {previous} and {split}.")


def dataset_hash(rows: list[Example]) -> str:
    return fingerprint([r.model_dump(mode="json") for r in rows])
