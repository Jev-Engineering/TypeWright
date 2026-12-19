"""Check literal credential settings without evaluating them or reading the environment."""
from pathlib import Path
import re

import yaml

from .data import MAX_LINE_LENGTH
from .lint_checks import finding
from .lint_report import Finding

_NAME = re.compile(r"(?:^|[_-])(?:api[_-]?key|(?:access|auth)[_-]?token|client[_-]?secret|"
                   r"(?:secret|private)[_-]?key|password)$", re.IGNORECASE)
_REFERENCE = re.compile(r"\$(?:[A-Za-z_]\w*|\{[A-Za-z_]\w*\})")
_MARKERS = {"", "fake", "dummy", "placeholder", "changeme", "fake-test-key", "fake-test-key-not-real",
            "test-key-not-real", "obviously-fake-offline-fixture"}
_SETTING = re.compile(r"""^\s*(?:export\s+)?(['"]?)([\w-]+)\1\s*=\s*""")


def _literal(value: str) -> bool:
    value = value.strip()
    return value.lower() not in _MARKERS and not _REFERENCE.fullmatch(value)


def _env(text: str):
    for number, line in enumerate(text.splitlines(), 1):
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
            value = value.partition("#")[0]
        if _literal(value):
            yield number, match.end() + 1


def _settings(text: str, offset: int = 0):
    # Compose nodes only. Mapping marks identify nested assignments, even repeated
    # keys, without constructing Python objects or accepting the input as valid.
    lowered = text.lower()
    if not any(hint in lowered for hint in ("key", "token", "secret", "password", "\\")):
        return
    try:
        for root in yaml.compose_all(text, Loader=yaml.SafeLoader):
            pending = [root]
            seen = set()
            while pending:
                node = pending.pop()
                if node in seen:
                    continue
                seen.add(node)
                if isinstance(node, yaml.SequenceNode):
                    pending.extend(node.value)
                elif isinstance(node, yaml.MappingNode):
                    for key, value in node.value:
                        if isinstance(value, yaml.ScalarNode):
                            if (isinstance(key, yaml.ScalarNode) and _NAME.search(key.value)
                                    and value.tag != "tag:yaml.org,2002:null" and _literal(value.value)):
                                mark = value.start_mark
                                yield offset + mark.line + 1, mark.column + 1
                        else:
                            pending.append(value)
    except (yaml.YAMLError, RecursionError, ValueError):
        # Syntax errors belong to the corresponding source, artifact or split reader.
        return


def check_settings(file: Path, text: str, findings: list[Finding], *, offset: int = 0) -> None:
    matches = _env(text) if file.name == ".env" else _settings(text, offset)
    findings.extend(finding(file, "P001", "Possible embedded credential. Remove the literal value.", point)
                    for point in matches)


def check_jsonl(file: Path, findings: list[Finding]) -> None:
    with file.open(encoding="utf-8-sig") as stream:
        for offset, line in enumerate(stream):
            if len(line) <= MAX_LINE_LENGTH:
                check_settings(file, line, findings, offset=offset)
