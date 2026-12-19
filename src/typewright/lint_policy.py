"""Lint thresholds and explicit, file-scoped suppressions."""
from collections.abc import Collection, Iterator
import os
from pathlib import Path
import re
import tomllib

from pydantic import Field, PositiveInt
import yaml

from .lint_report import Finding, Severity
from .models import StrictModel


class _Suppression(StrictModel):
    rule: str
    file: str
    reason: str
    line: PositiveInt | None = None


class _Config(StrictModel):
    fail_level: Severity = "error"
    suppress: list[_Suppression] = Field(default_factory=list)


_COMMENT = re.compile(r"[ \t]+#[ \t]*typewright:([^\r\n\x85\u2028\u2029]*)")
_BLOCK_HEADER = re.compile(r"[|>][1-9+-]*")


def _directives(text: str) -> Iterator[tuple[int, str]]:
    # Only inspect gaps after YAML tokens. A '#' inside a quoted, plain or
    # multiline scalar belongs to the data. Block headers can carry comments.
    try:
        for token in yaml.scan(text, Loader=yaml.SafeLoader):
            if token.start_mark.index == token.end_mark.index:
                continue
            mark = token.end_mark
            offset = mark.index
            if isinstance(token, yaml.ScalarToken) and token.style in ("|", ">"):
                mark = token.start_mark
                offset = _BLOCK_HEADER.match(text, mark.index).end()
            match = _COMMENT.match(text, offset)
            if match:
                yield mark.line + 1, match.group(1).strip()
    except (yaml.YAMLError, ValueError, OverflowError):
        # The document loader owns syntax diagnostics.
        return


class Policy:
    def __init__(self, root: Path, rules: Collection[str]):
        self._rules = rules
        self._ignored: set[tuple[str, str, int | None]] = set()
        try:
            try:
                with (root / "pyproject.toml").open("rb") as stream:
                    project = tomllib.load(stream)
            except FileNotFoundError:
                project = {}
            table = project.get("tool", {}).get("typewright", {}).get("lint", {})
            config = _Config.model_validate(table, strict=True)
            self.fail_level = config.fail_level
            for item in config.suppress:
                path = Path(item.file)
                if (not item.file.strip() or not path.parts or path.anchor or ".." in path.parts
                        or "\0" in item.file or item.rule not in rules or not item.reason.strip()):
                    raise ValueError
                self._ignored.add((os.path.abspath(root / path), item.rule, item.line))
        except (AttributeError, ValueError, RecursionError):
            raise ValueError("Invalid lint configuration.") from None

    def add_yaml(self, file: Path, text: str) -> None:
        if "typewright:" not in text:
            return
        for line, directive in _directives(text):
            match = re.fullmatch(r"ignore\s+(\S+)\s+--\s+\S.*", directive)
            if not match or match.group(1) not in self._rules:
                raise ValueError("Invalid YAML suppression.")
            self._ignored.add((os.path.abspath(file), match.group(1), line))

    def suppressed(self, finding: Finding) -> bool:
        file = os.path.abspath(finding.file)
        return any((file, finding.rule, line) in self._ignored for line in (finding.line, None))
