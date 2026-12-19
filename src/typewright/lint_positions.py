"""Best-effort source coordinates. Only the existing loaders decide validity."""
from __future__ import annotations

from copy import copy
import json
import math
import re

import yaml as pyyaml

Path = tuple[str | int, ...]
Point = tuple[int, int]
_SPACE = re.compile(r"[ \n\r\t]*")
_SURROGATE = re.compile(r"[\ud800-\udfff]")
_JSON_SCALARS = {"tag:yaml.org,2002:" + kind for kind in ("str", "int", "float", "null", "bool")}


class MarkedLoader(pyyaml.SafeLoader):
    """Keep each alias token's own marks while sharing the anchored contents."""

    def compose_node(self, parent, index):
        event = self.peek_event()
        node = super().compose_node(parent, index)
        if isinstance(event, pyyaml.AliasEvent):
            node = copy(node)
            node.start_mark, node.end_mark = event.start_mark, event.end_mark
        return node


class Positions:
    """Index one document or JSONL record without retaining source snippets."""

    def __init__(self, text: str, *, yaml: bool = False, line_offset: int = 0):
        self._offset = line_offset
        self._values: dict[Path, Point] = {}
        self._keys: dict[Path, Point] = {}
        self._aliases: dict[Path, Path] = {}
        self._ids: dict[Path, Point] = {}
        self.example_id: str | None = None
        self.error = (line_offset + 1, 1)
        # Limit path storage even for deeply nested arrays of tiny values.
        self._budget = 1_000_000
        text = text.removeprefix("\ufeff")
        try:
            if yaml:
                self._yaml(text)
            else:
                self._json(text)
        except (RecursionError, ValueError, OverflowError):
            # Keep locations collected before a malformed or oversized subtree.
            pass

    def at(self, path: Path = (), *, key: bool = False) -> Point:
        """Resolve a field or Pydantic location, falling back to its container."""
        current: Path = ()
        for part in path:
            # Follow an alias only when looking up its children.
            candidate = (*self._aliases.get(current, current), part)
            if candidate in self._values:
                current = candidate
            # Pydantic inserts synthetic union branches between field names.
            elif not (isinstance(part, str) and (part in ("leaf", "subgraph", "RootRef", "StageRef")
                                                or part.startswith(("dict[", "list[")))):
                break
        else:
            if key:
                return self._keys.get(path, self._keys.get(current, self._values.get(current, self.error)))
        return self._values.get(current, self.error)

    def stage(self, scope: str, stage: str) -> Point:
        """Resolve a validator scope and stage ID, cycle list or final output."""
        graph = ("graph",) if scope == "root" else ("definitions", scope)
        groups = ("stages",)
        if scope == "artifact":
            graph, groups = ("artifact",), ("nodes", "exports")
        for name in stage.split(","):
            for group in groups:
                location = self._ids.get((*graph, group, name))
                if location:
                    return location
        return self.at((*graph, "final", stage), key=True)

    def _record(self, path: Path, point: Point) -> None:
        self._budget -= len(path) + 1
        if self._budget < 0:
            raise OverflowError
        self._values[path] = point

    def _id(self, path: Path, value: object) -> None:
        if isinstance(value, str) and path[-1:] == ("id",):
            if len(path) == 1:
                self.example_id = value
            elif isinstance(path[-2], int):
                self._ids[(*path[:-2], value)] = self._values[path]

    def _yaml(self, text: str) -> None:
        seen = {}

        def point(mark):
            return self._offset + mark.line + 1, mark.column + 1

        def visit(path, node):
            self.error = point(node.start_mark)
            self._record(path, self.error)
            if isinstance(node, (pyyaml.MappingNode, pyyaml.SequenceNode)):
                # Shallow copies of a collection share a single list of children.
                identity = id(node.value)
                if identity in seen:  # Includes recursive anchors.
                    self._aliases[path] = seen[identity]
                    return
                seen[identity] = path
            if isinstance(node, pyyaml.MappingNode) and node.tag == "tag:yaml.org,2002:map":
                for key, value in node.value:
                    self.error = point(key.start_mark)
                    if key.tag != "tag:yaml.org,2002:str" or not isinstance(key, pyyaml.ScalarNode):
                        raise ValueError
                    child = (*path, key.value)
                    if child in self._keys:
                        raise ValueError
                    self._keys[child] = self.error
                    visit(child, value)
            elif isinstance(node, pyyaml.SequenceNode) and node.tag == "tag:yaml.org,2002:seq":
                for i, child in enumerate(node.value):
                    visit((*path, i), child)
            elif isinstance(node, pyyaml.ScalarNode):
                if node.tag not in _JSON_SCALARS:
                    raise ValueError
                try:
                    scalar = loader.construct_object(node)
                except (IndexError, KeyError):  # Malformed explicit !!int / !!bool.
                    raise ValueError from None
                if isinstance(scalar, float) and not math.isfinite(scalar):
                    raise ValueError
                self._id(path, scalar)
            else:
                raise ValueError

        try:
            loader = MarkedLoader(text)
        except pyyaml.reader.ReaderError as exc:
            self.error = (self._offset + text.count("\n", 0, exc.position) + 1,
                          exc.position - text.rfind("\n", 0, exc.position))
            return
        try:
            try:
                root = loader.get_single_node()
            except (ValueError, OverflowError):
                # PyYAML can raise directly from chr() on out-of-range escapes.
                self.error = point(loader.get_mark())
                return
            if root:
                visit((), root)
                self.error = self.at()
        except pyyaml.YAMLError as exc:
            if mark := getattr(exc, "problem_mark", None):
                self.error = point(mark)
        finally:
            loader.dispose()

    def _json(self, text: str) -> None:
        # Decode scalars (including escaped keys) with the standard decoder.
        # Walk container delimiters separately to keep offsets lost by loads().
        decoder = json.JSONDecoder()
        line = self._offset + 1
        previous = start = 0
        invalid = None

        def point(index):
            nonlocal previous, start, line
            if breaks := text.count("\n", previous, index):
                line += breaks
                start = text.rfind("\n", previous, index) + 1
            previous = index
            return line, index - start + 1

        def skip(index):
            index = _SPACE.match(text, index).end()
            self.error = point(index)
            return index

        def scalar(index):
            nonlocal invalid
            value, end = decoder.raw_decode(text, index)
            # Keep indexing later fields for independent checks such as P001.
            if invalid is None and ((isinstance(value, str) and _SURROGATE.search(value))
                                    or (isinstance(value, float) and not math.isfinite(value))):
                invalid = self.error
            return value, end

        def visit(path, index):
            index = skip(index)
            self._record(path, self.error)
            token = text[index:index + 1]
            if token not in ("{", "["):
                value, end = scalar(index)
                self._id(path, value)
                return end
            closing = "}" if token == "{" else "]"
            index = skip(index + 1)
            if text.startswith(closing, index):
                return index + 1
            item = 0
            while True:
                if token == "{":
                    if not text.startswith('"', index):
                        raise ValueError
                    key, index = scalar(index)
                    child = (*path, key)
                    if child in self._keys:
                        raise ValueError
                    self._keys[child] = self.error
                    index = skip(index)
                    if not text.startswith(":", index):
                        raise ValueError
                    index += 1
                else:
                    child = (*path, item)
                index = skip(visit(child, index))
                if text.startswith(closing, index):
                    return index + 1
                if not text.startswith(",", index):
                    raise ValueError
                index = skip(index + 1)
                item += 1

        try:
            if skip(visit((), 0)) == len(text):
                self.error = invalid or self.at()
        except json.JSONDecodeError as exc:
            self.error = point(exc.pos)
