"""Discover shipped projects independently of the linter's own discovery rules."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from typewright.cli import main
from typewright.lint_report import LintReport

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
CONTRACT = EXAMPLES / "hierarchy_contract"
INVALID = {"invalid_cycle.json": "H002", "invalid_incomplete.json": "H001", "invalid_unbound.json": "H002"}


def _valid_examples():
    for directory, children, files in os.walk(EXAMPLES):
        children[:] = sorted(d for d in children if not d.startswith(".") and d != "node_modules")
        base = Path(directory)
        if base in (EXAMPLES, CONTRACT):
            for name in sorted(files):
                if (name != "cases.json" and not name.startswith("invalid_")
                        and Path(name).suffix in {".yaml", ".yml", ".json"}):
                    yield (base / name,)
            continue
        sources = {"usecase.yaml", "usecase.yml", "usecase.json", "source.json", "flat_source.json"}
        if sources.intersection(files) or any(name.endswith(".s1.json") for name in files):
            yield (base,)
        # Graph project discovery selects source.json. Check its flat baseline
        # against its own declaration as well, so contract drift is visible.
        if "source.json" in files and "flat_source.json" in files:
            yield tuple(base / name for name in ("flat_source.json", "flat_baseline.s1.json") if name in files)


@pytest.mark.parametrize("paths", list(_valid_examples()),
                         ids=lambda paths: str(paths[0].relative_to(EXAMPLES)))
def test_shipped_projects_and_standalone_sources(paths, capsys):
    assert main(["lint", *map(str, paths), "--format", "json"]) == 0
    report = LintReport.model_validate_json(capsys.readouterr().out)
    assert not [f for f in report.findings if f.severity == "error"]


def test_every_invalid_contract_fixture_has_an_expected_error(capsys):
    assert {p.name for p in CONTRACT.glob("invalid_*")} == set(INVALID)
    for name, rule in INVALID.items():
        assert main(["lint", str(CONTRACT / name), "--format", "json"]) == 1
        report = LintReport.model_validate_json(capsys.readouterr().out)
        assert [f.rule for f in report.findings if f.severity == "error"] == [rule]


def test_graph_and_frozen_artifact_lint_do_not_import_optional_packages():
    code = """
import sys
from typewright.cli import main
for path in sys.argv[1:]:
    assert main(["lint", path]) == 0
assert not {"dspy", "gepa", "typesafe_sdk"} & set(sys.modules)
"""
    subprocess.run([sys.executable, "-B", "-c", code, "examples/hierarchy/support", "examples/compiled_demo"],
                   cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT / "src")), check=True)
