"""Check literal credential settings without evaluating them or reading the environment."""
import json
from pathlib import Path
import re

import yaml

from .data import MAX_LINE_LENGTH
from .lint_checks import finding
from .lint_positions import MarkedLoader, Positions
from .lint_report import Finding

_NAME = re.compile(r"(?:^|[_-])(?:api[_-]?key|(?:access|auth)[_-]?token|client[_-]?secret|"
                   r"(?:secret|private)[_-]?key|password)$", re.IGNORECASE)
_REFERENCE = re.compile(r"\$(?:[A-Za-z_]\w*|\{[A-Za-z_]\w*\})")
_MARKERS = {"", "fake", "dummy", "placeholder", "changeme", "fake-test-key", "fake-test-key-not-real",
            "test-key-not-real", "obviously-fake-offline-fixture"}
_COMMENT = re.compile(r"(?<=\s)#")
_SETTING = re.compile(r"""^\s*(?:export\s+)?(['"]?)([\w-]+)\1\s*=\s*""")


def _literal(value: str) -> bool:
    value = value.strip()
    return value.lower() not in _MARKERS and not _REFERENCE.fullmatch(value)


def _env(text: str):
    for number, line in enumerate(text.split("\n"), 1):
        match = _SETTING.match(line)
        if not match or not _NAME.search(match[2]):
            continue
        value = line[match.end():]
        if value.startswith(('"', "'")):
            # Treat an opening quote without its closing pair as a possibly
            # multiline value, never as an empty setting.
            literal, end, _ = value[1:].partition(value[0])
            if end:
                value = literal
        else:
            # In unquoted settings only whitespace-separated '#' begins a comment.
            if comment := _COMMENT.search(line, match.end()):
                value = line[match.end():comment.start()]
        if _literal(value):
            yield number, match.end() + 1


def _yaml_settings(text: str):
    # Compose nodes only. Mapping marks identify nested assignments, even repeated
    # keys, without constructing Python objects or accepting the input as valid.
    try:
        for root in yaml.compose_all(text, Loader=MarkedLoader):
            pending = [root]
            seen = set()
            while pending:
                node = pending.pop()
                # Aliases share the anchored collection's children.
                if isinstance(node, yaml.ScalarNode) or id(node.value) in seen:
                    continue
                seen.add(id(node.value))
                if isinstance(node, yaml.SequenceNode):
                    pending.extend(node.value)
                elif isinstance(node, yaml.MappingNode):
                    for key, value in node.value:
                        if isinstance(value, yaml.ScalarNode):
                            if (isinstance(key, yaml.ScalarNode) and _NAME.search(key.value)
                                    and value.tag != "tag:yaml.org,2002:null" and _literal(value.value)):
                                mark = value.start_mark
                                yield mark.line + 1, mark.column + 1
                        else:
                            pending.append(value)
    except (yaml.YAMLError, RecursionError, ValueError, OverflowError):
        # Syntax errors belong to the corresponding source, artifact or split reader.
        return


def _json_settings(text: str, offset: int):
    # Tuples of pairs distinguish objects from arrays without discarding duplicate
    # keys. Use native JSON syntax, including Unicode that YAML treats as newlines.
    try:
        root = json.loads(text, object_pairs_hook=tuple)
    except (ValueError, RecursionError):
        return
    positions = None

    def visit(path, node):
        nonlocal positions
        if not isinstance(node, (list, tuple)):
            return
        seen = set()
        for key, value in (enumerate(node) if isinstance(node, list) else node):
            if isinstance(value, (list, tuple)):
                yield from visit((*path, key), value)
            elif (isinstance(key, str) and _NAME.search(key) and value is not None
                  and _literal(str(value))):
                if positions is None:
                    positions = Positions(text, line_offset=offset)
                yield positions.error if key in seen else positions.at((*path, key))
            if isinstance(key, str):
                seen.add(key)

    try:
        yield from visit((), root)
    except RecursionError:
        return


def check_settings(file: Path, text: str, findings: list[Finding], *, offset: int | None = None) -> None:
    lowered = text.lower()
    if not any(hint in lowered for hint in ("key", "token", "secret", "password", "\\")):
        return
    if offset is not None:
        matches = _json_settings(text, offset)
    elif file.name == ".env":
        matches = _env(text)
    elif file.suffix.lower() in {".yaml", ".yml"}:
        matches = _yaml_settings(text)
    else:
        matches = _json_settings(text, 0)
    findings.extend(finding(file, "P001", "Possible embedded credential. Remove the literal value.", point)
                    for point in matches)


def check_jsonl(file: Path, findings: list[Finding]) -> None:
    with file.open(encoding="utf-8-sig") as stream:
        for offset, line in enumerate(stream):
            if len(line) <= MAX_LINE_LENGTH:
                check_settings(file, line, findings, offset=offset)
