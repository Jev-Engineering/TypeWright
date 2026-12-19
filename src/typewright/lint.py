"""Offline project discovery and lint dispatch."""
from argparse import Namespace
from dataclasses import dataclass
from pathlib import Path
import sys
from typing import get_args

from .errors import DataError
from .hierarchy import HierarchySource
from .io import parse_document, read_document_text
from .lint_artifacts import artifact
from .lint_checks import LEVELS, RULES, finding
from .lint_declarations import declaration
from .lint_hierarchy import hierarchy
from .lint_policy import Policy
from .lint_positions import Positions
from .lint_render import render
from .lint_report import Finding, LintReport, Split
from .lint_splits import check_splits
from .models import UseCase


@dataclass
class Project:
    root: Path
    source: Path | None
    artifacts: list[Path]
    splits: dict[Split, Path]


def discover(args: Namespace) -> Project:
    paths = args.paths or [Path(".")]
    directory = len(paths) == 1 and paths[0].is_dir()
    root = paths[0] if directory else paths[0].parent
    if directory:
        candidates = ("source.json", "usecase.yaml", "usecase.yml", "usecase.json", "flat_source.json")
        files = [root / name for name in candidates if (root / name).is_file()]
        if root / "source.json" in files:
            files = [p for p in files if p.name != "flat_source.json"]
        files.extend(sorted(root.glob("*.s1.json")))
    else:
        files = list(dict.fromkeys(paths))
    artifacts = [p for p in files if p.name.endswith(".s1.json")]
    sources = [p for p in files if p not in artifacts]
    if (not files or len(sources) > 1 or any(not p.is_file() for p in files)
            or any(p.suffix.lower() not in {".yaml", ".yml", ".json"} for p in sources)):
        raise ValueError("Expected one source or artifact paths.")
    splits = {}
    for name in get_args(Split):
        path = getattr(args, name)
        if path is None and directory and (root / f"{name}.jsonl").is_file():
            path = root / f"{name}.jsonl"
        if path is not None:
            splits[name] = path
    if splits and (len(splits) != 4 or not sources or any(not p.is_file() for p in splits.values())):
        raise ValueError("Provide a source and all four splits.")
    if args.out and args.out.exists() and any(args.out.samefile(p) for p in
                                             [*files, *splits.values(), root / "pyproject.toml"] if p.exists()):
        raise ValueError("Output overlaps an input.")
    return Project(root, sources[0] if sources else None, artifacts, splits)


def check_source(path: Path, policy: Policy, findings: list[Finding],
                 splits: dict[Split, Path], minimum: int) -> UseCase | HierarchySource | None:
    yaml = path.suffix.lower() in {".yaml", ".yml"}
    try:
        text = read_document_text(path)
    except DataError:
        findings.append(finding(path, "D001", "Oversize document. Source and split checks skipped."))
        return None
    if yaml:
        policy.add_yaml(path, text)
    positions = Positions(text, yaml=yaml)
    try:
        data = parse_document(path, text)
    except (DataError, ValueError, TypeError, OverflowError, RecursionError, LookupError, AttributeError):
        findings.append(finding(path, "D001", "Invalid document. Source and split checks skipped.",
                                positions.error))
        return None
    if data.get("format") == "systemone-hierarchy-source/v1":
        return hierarchy(path, data, positions, findings, splits, minimum)
    return declaration(path, data, positions, findings)


def run_lint(args: Namespace) -> int:
    try:
        if args.min_calibration_samples < 1:
            raise ValueError
        project = discover(args)
        policy = Policy(project.root, RULES)
        findings: list[Finding] = []
        source = (check_source(project.source, policy, findings, project.splits, args.min_calibration_samples)
                  if project.source else None)
        if isinstance(source, UseCase) and project.splits:
            check_splits(project.splits, source, args.min_calibration_samples, findings)
        for file in project.artifacts:
            artifact(file, findings)
        visible = sorted((f for f in findings if not policy.suppressed(f)),
                         key=lambda f: (f.file, f.line, f.column, f.rule))
        output = render(LintReport(version=1, findings=visible), args.format)
        if args.out:
            args.out.write_text(output, encoding="utf-8")
        else:
            sys.stdout.write(output)
        threshold = LEVELS.index(args.fail_level or policy.fail_level)
        return int(any(LEVELS.index(f.severity) >= threshold for f in visible))
    except (OSError, ValueError):
        print("typewright lint: check paths, split arguments, configuration and suppressions.", file=sys.stderr)
        return 2
