"""P001 inspects literal assignments. Skip blank, reference and explicit fake markers only."""
import json

import pytest

from typewright.cli import main


# Intentionally not a real key. Mere occurrences of "fake" do not exempt a value.
SENTINEL = "synthetic-fake-lint-sentinel"


@pytest.mark.parametrize("name,body,line", [
    (".env", '# note\nexport TYPESAFE_API_KEY = "VALUE" # note\n', 2),
    ("config.yml", 'providers:\n  - typesafe_api_key: VALUE\n', 2),
    ("config.yaml", 'api_key: |-\n  VALUE\n', 1),
    ("config.json", '[\n  {"OPENAI_API_KEY": "VALUE"}\n]', 2),
    ("events.jsonl", '\n{}\n{"state":{"S1_TEACHER_API_KEY":"VALUE"}}\n', 3),
    ("config.json", '{"access\\u005ftoken":"VALUE"}', 1),
])
def test_project_hygiene_is_positioned_without_leaking_input(tmp_path, capsys, name, body, line):
    path = tmp_path / name
    path.write_text(body.replace("VALUE", SENTINEL))
    for fmt in ("text", "json", "sarif"):
        assert main(["lint", str(tmp_path), "--format", fmt]) == 1
        captured = capsys.readouterr()
        assert SENTINEL not in captured.out + captured.err
        assert "P001" in captured.out and "TYPESAFE_API_KEY" not in captured.out
        if fmt == "json":
            finding, = json.loads(captured.out)["findings"]
            assert finding["line"] == line and finding["file"] == str(path)


def test_env_is_standalone_and_ignores_only_explicit_placeholders(tmp_path, capsys):
    path = tmp_path / ".env"
    markers = ["", '""', "fake", "dummy", "placeholder", "changeme", "$NAME", "${NAME}",
               "fake-test-key", "fake-test-key-not-real", "test-key-not-real", "obviously-fake-offline-fixture"]
    path.write_text("# OPENAI_API_KEY=ignored\n" + "".join(f"TYPESAFE_API_KEY={m} # test\n" for m in markers))
    assert main(["lint", str(path)]) == 0
    path.write_text("TYPESAFE_API_KEY=" + SENTINEL)
    assert main(["lint", str(path)]) == 1
    assert SENTINEL not in capsys.readouterr().out


def test_source_and_ancillary_yaml_honor_reasoned_suppression(tmp_path, capsys):
    config = tmp_path / "config.yml"
    config.write_text("api_key: " + SENTINEL + "  # typewright: ignore P001 -- offline fixture\n")
    assert main(["lint", str(tmp_path)]) == 0
    source = tmp_path / "usecase.yaml"
    source.write_text("api_key: " + SENTINEL)
    assert main(["lint", str(source)]) == 1
    output = capsys.readouterr().out
    assert "D002" in output and "P001" in output and SENTINEL not in output


def test_directory_scope_and_output_guard(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    nested = root / "nested"
    nested.mkdir()
    (nested / ".env").write_text("TYPESAFE_API_KEY=" + SENTINEL)
    sidecar = root / "config.json"
    sidecar.write_text("{}")
    assert main(["lint", str(root)]) == 0
    assert main(["lint", str(root), "--out", str(sidecar)]) == 2
    assert sidecar.read_text() == "{}"
    link = root / ".env"
    link.symlink_to(nested / ".env")
    assert main(["lint", str(root)]) == 2
    assert main(["lint", str(sidecar), "--out", str(link)]) == 2
    assert (nested / ".env").read_text().endswith(SENTINEL)


def test_refresh_a_json_report_without_replacing_inputs(tmp_path, capsys):
    path = tmp_path / ".env"
    path.write_text("AUTH_TOKEN=" + SENTINEL)
    report = tmp_path / "report.json"
    args = ["lint", str(tmp_path), "--format", "json", "--out", str(report)]
    assert main(args) == 1
    assert SENTINEL not in report.read_text()
    assert json.loads(report.read_text())["findings"][0]["rule"] == "P001"
    path.write_text("")
    assert main(args) == 0
    assert not json.loads(report.read_text())["findings"]
    hardlink = tmp_path / "other.txt"
    hardlink.hardlink_to(path)
    assert main(["lint", str(tmp_path), "--out", str(hardlink)]) == 2
    assert not path.read_text()


def test_split_hygiene_runs_even_after_source_load_failure(tmp_path, capsys):
    (tmp_path / "usecase.yaml").write_text("bad: [")
    for split in ("train", "validation", "calibration", "test"):
        data = {"state": {"TYPESAFE_API_KEY": SENTINEL}} if split == "test" else {}
        (tmp_path / f"{split}.jsonl").write_text(json.dumps(data))
    assert main(["lint", str(tmp_path)]) == 1
    output = capsys.readouterr().out
    assert "D001" in output and "P001" in output and SENTINEL not in output


@pytest.mark.parametrize("codepoint", ["\x7f", "\x9f", "\x85", "\u2028"])
@pytest.mark.parametrize("name,prefix", [("config.json", ""), ("events.jsonl", "{}\n")])
def test_native_json_unicode_and_physical_coordinates(tmp_path, capsys, codepoint, name, prefix):
    row = json.dumps({"text": f"a{codepoint}b", "api_key": SENTINEL}, ensure_ascii=False)
    (tmp_path / name).write_text(prefix + row, encoding="utf-8")
    assert main(["lint", str(tmp_path), "--format", "json"]) == 1
    output = capsys.readouterr().out
    assert SENTINEL not in output
    finding, = json.loads(output)["findings"]
    assert finding["rule"] == "P001"
    assert finding["line"] == prefix.count("\n") + 1
    assert finding["column"] == row.index(json.dumps(SENTINEL)) + 1


def test_repeated_json_setting_cannot_hide_literal(tmp_path, capsys):
    path = tmp_path / "config.json"
    path.write_text('{"api_key":"' + SENTINEL + '", "api_key":"dummy"}')
    assert main(["lint", str(tmp_path)]) == 1
    assert "P001" in capsys.readouterr().out


def test_unquoted_dotenv_hash_requires_whitespace_to_begin_comment(tmp_path, capsys):
    path = tmp_path / ".env"
    path.write_text("API_KEY=placeholder # ignored\nAPI_KEY=placeholder#" + SENTINEL + "\n")
    assert main(["lint", str(path), "--format", "json"]) == 1
    output = capsys.readouterr().out
    assert SENTINEL not in output
    finding, = json.loads(output)["findings"]
    assert finding["rule"] == "P001" and finding["line"] == 2
