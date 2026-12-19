"""Source indexing is diagnostic only. Loaders decide what is valid."""
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from typewright.lint_positions import Positions
from typewright.models import Decision


def test_json_token_locations_survive_escapes_bom_and_unicode():
    text = '\ufeff{\r\n "array": [ null, {"a\\u0022b":"🦊", "other":false} ]\r\n}'
    positions = Positions(text)
    assert positions.at(("array",), key=True) == (2, 2)
    assert positions.at(("array", 0)) == (2, 13)
    assert positions.at(("array", 1, 'a"b')) == (2, 31)
    assert positions.at(("array", 1, "other")) == (2, 44)
    assert positions.at(("array", 1, "absent"), key=True) == positions.at(("array", 1))


def test_row_index_uses_physical_line_number():
    positions = Positions(' {"id":"demo","state":{"a":3}}', line_offset=9)
    assert positions.example_id == "demo"
    assert positions.at(("id",), key=True) == (10, 3)
    assert positions.at(("state", "a")) == (10, 28)
    assert Positions('  {"id": }', line_offset=9).error == (10, 10)


def test_nested_pydantic_container_branch_points_to_invalid_criterion():
    text = '{"type":"choice","goal":"Decide","criteria":{\n  "a":3,"b":"ok"}}'
    with pytest.raises(ValidationError) as error:
        Decision.model_validate_json(text)
    positions = Positions(text)
    paths = [item["loc"] for item in error.value.errors() if "a" in item["loc"]]
    assert paths and all(positions.at(path) == (2, 7) for path in paths)


@pytest.mark.parametrize("text, expected", [
    ('{"x": 1,\n "\\u0078": 2}', (2, 2)),
    ('{"value": [1, NaN]}', (1, 15)),
    ('{"value": 1e400}', (1, 11)),
    ('{"value": -Infinity}', (1, 11)),
    ('{"foo": 0}\n  {}', (2, 3)),
    ('[1,2,]', (1, 6)),
    ('{"x": "unterminated', (1, 7)),
    ('{"x": \n  }', (2, 3)),
])
def test_json_load_error_location(text, expected):
    assert Positions(text).error == expected


def test_yaml_marks_aliases_and_missing_fields():
    positions = Positions('\ufeffa: &fields\n  b: [1, 2]\nc: *fields\n', yaml=True)
    assert positions.at(("a",), key=True) == (1, 1)
    assert positions.at(("a", "b")) == (2, 6)
    assert positions.at(("a", "b", 1)) == (2, 10)
    assert positions.at(("c", "b", 1)) == (2, 10)
    assert positions.at(("c",)) == (3, 4)
    assert positions.at(("c",), key=True) == (3, 1)
    assert positions.at(("a", "b", 2)) == positions.at(("a", "b"))


def test_yaml_scalar_aliases_have_distinct_key_value_and_item_marks():
    positions = Positions("name: &n demo\n*n: *n\nitems: [*n, *n]\n", yaml=True)
    assert positions.at(("demo",), key=True) == (2, 1)
    assert positions.at(("demo",)) == (2, 5)
    assert positions.at(("items", 0)) == (3, 9)
    assert positions.at(("items", 1)) == (3, 13)


@pytest.mark.parametrize("text, expected", [
    ("a: 1\na: 2", (2, 1)),
    ("criteria:\n  true: description", (2, 3)),
    ("date: 2026-01-01", (1, 7)),
    ("number: .inf", (1, 9)),
    ("bad: !unsupported value", (1, 6)),
    ("bad: !unsupported [1]", (1, 6)),
    ("bad: !!bool invalid", (1, 6)),
    ("bad: !!int ''", (1, 6)),
    ("bad: !!timestamp invalid", (1, 6)),
    ("bad: \x00", (1, 6)),
    ("ok: [1,\n  }", (2, 3)),
])
def test_yaml_load_error_location(text, expected):
    assert Positions(text, yaml=True).error == expected


def test_nested_graph_and_pydantic_union_paths():
    source = (Path(__file__).resolve().parents[1] / "examples/hierarchy/nested/source.json").read_text()
    positions = Positions(source)
    path = ("definitions", "check_note", "stages", 0)
    assert positions.stage("check_note", "check") == positions.at((*path, "id"))
    assert positions.stage("check_note", "review") == positions.at((*path[:2], "final", "review"), key=True)
    assert positions.at((*path, "leaf", "inputs", "note", "RootRef", "root")) == positions.at(
        (*path, "inputs", "note", "root"))
    first = json.loads(source)["graph"]["stages"][0]["id"]
    assert positions.stage("root", first + ",other") == positions.at(("graph", "stages", 0, "id"))


def test_frozen_graph_and_deep_input():
    positions = Positions('{"artifact": {"nodes": [\n  {"id":"child.stage"}]}}')
    assert positions.stage("artifact", "child.stage") == (2, 9)
    assert Positions("[" * 10000).at(()) == (1, 1)
    assert Positions("loop: &anchor [*anchor]", yaml=True).at(("loop",), key=True) == (1, 1)
