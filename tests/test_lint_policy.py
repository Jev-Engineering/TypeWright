from pathlib import Path

import pytest

from typewright.lint_policy import Policy
from typewright.lint_report import Finding


def finding(file: Path, line=1, rule="D003"):
    return Finding(file=str(file), line=line, column=2, rule=rule, severity="error", message="Pin model.")


def test_config_is_project_relative_and_matches_rule_file_and_optional_line(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    root = Path("project")
    root.mkdir()
    (root / "pyproject.toml").write_text("""
[tool.someone-else]
fail_level = "info"
[tool.typewright.lint]
fail_level = "warning"
[[tool.typewright.lint.suppress]]
rule = "S008"
file = "calibration.jsonl"
reason = "Small synthetic demonstration"
[[tool.typewright.lint.suppress]]
rule = "D003"
file = "nested/source.json"
line = 2
reason = "FAKE_PRIVATE_REASON"
""")
    policy = Policy(root, {"D003", "S008"})
    assert policy.fail_level == "warning"
    assert policy.suppressed(finding(root / "calibration.jsonl", 3, "S008"))
    assert policy.suppressed(finding(root.absolute() / "nested/source.json", 2))
    assert not policy.suppressed(finding(root / "nested/source.json", 1))
    assert not policy.suppressed(finding(root / "nested/source.json", 2, "S008"))
    assert not policy.suppressed(finding(root / "source.json", 2))
    assert not policy.suppressed(finding(Path("nested/source.json"), 2))
    assert "FAKE_PRIVATE_REASON" not in repr(vars(policy))


@pytest.mark.parametrize("config", [
    "unknown = 0", "fail_level = false", 'fail_level = "fatal"', "suppress = {}",
    'suppress = [{rule="D003", file="x"}]',
    'suppress = [{rule="D003", file="x", reason="  "}]',
    'suppress = [{rule="D003", file="x", reason=1}]',
    'suppress = [{rule="D003", file="x", reason="test", line=true}]',
    'suppress = [{rule="D003", file="x", reason="test", line=0}]',
    'suppress = [{rule="D003", file="x", reason="test", typo=2}]',
    'suppress = [{rule="D003", file=" ", reason="test"}]',
    'suppress = [{rule="D003", file="../other", reason="test"}]',
    'suppress = [{rule="D003", file="/absolute", reason="test"}]',
    'suppress = [{rule="D999", file="x", reason="FAKE_PRIVATE_REASON"}]',
    'suppress = "FAKE_PRIVATE_REASON',
])
def test_invalid_configuration_is_rejected_without_echo(tmp_path, config):
    (tmp_path / "pyproject.toml").write_text("[tool.typewright.lint]\n" + config)
    with pytest.raises(ValueError, match="^Invalid lint configuration[.]$"):
        Policy(tmp_path, {"D003"})


def test_only_real_yaml_trailing_comments_suppress(tmp_path):
    policy = Policy(tmp_path, {"D003"})
    assert policy.fail_level == "error"
    path = tmp_path / "source.yaml"
    policy.add_yaml(path, """\
model: 'x # typewright: ignore D003 -- fake'
description: |
  x # typewright: ignore D003 -- fake
goal: "quoted
  x # typewright: ignore D003 -- fake"
other: x#typewright:ignore D003 -- fake
note: x  # example # typewright: ignore D003 -- fake
value: "x #"  # typewright: ignore D003 -- FAKE_PRIVATE_REASON
block: >- # typewright: ignore D003 -- example
  text
""")
    for line in range(1, 8):
        assert not policy.suppressed(finding(path, line))
    assert policy.suppressed(finding(path, 8))
    assert policy.suppressed(finding(path, 9))
    assert not policy.suppressed(finding(path.with_suffix(".json"), 8))
    assert "FAKE_PRIVATE_REASON" not in repr(vars(policy))


@pytest.mark.parametrize("directive", ["ignore D003", "ignore D003 --  ", "ignore D099 -- example", "typo"])
def test_malformed_yaml_suppression_is_a_usage_error(tmp_path, directive):
    with pytest.raises(ValueError, match="^Invalid YAML suppression[.]$"):
        Policy(tmp_path, {"D003"}).add_yaml(tmp_path / "spec.yml", f"model: value # typewright: {directive}")


def test_malformed_yaml_remains_a_loader_finding(tmp_path):
    policy = Policy(tmp_path, {"D003"})
    policy.add_yaml(tmp_path / "spec.yml", "model: 'unfinished # typewright: ignore D003 -- ignored")
    assert not policy.suppressed(finding(tmp_path / "spec.yml"))
