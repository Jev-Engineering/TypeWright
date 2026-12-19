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
from .lint_credentials import check_jsonl, check_settings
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
    hygiene: list[Path]


_DOCUMENTS = {".json", ".yaml", ".yml"}
_SOURCES = {"source.json", "usecase.yaml", "usecase.yml", "usecase.json", "flat_source.json"}


def discover(args: Namespace) -> Project:
    paths = list(dict.fromkeys(args.paths or [Path(".")]))
    directory = len(paths) == 1 and paths[0].is_dir()
    root = paths[0] if directory else paths[0].parent
    config = root / "pyproject.toml"
    if root.is_symlink() or config.is_symlink() or (config.exists() and not config.is_file()):
        raise ValueError("Project symlinks are unsupported.")
    if directory:
        paths = sorted(p for p in root.iterdir() if p.name == ".env" or
                       (not p.name.startswith(".") and p.suffix.lower() in _DOCUMENTS | {".jsonl"}))
    if not paths or any(p.is_symlink() or not p.is_file() for p in paths):
        raise ValueError("Expected regular project files.")
    artifacts = [p for p in paths if p.name.endswith(".s1.json")]
    if directory:
        sources = [p for p in paths if p.name in _SOURCES]
        if root / "source.json" in sources:
            sources = [p for p in sources if p.name != "flat_source.json"]
    else:
        sources = [p for p in paths if p not in artifacts and p.name != ".env"]
    if len(sources) > 1 or any(p.suffix.lower() not in _DOCUMENTS for p in sources):
        raise ValueError("Expected one source or artifact paths.")
    splits = {}
    for name in get_args(Split):
        path = getattr(args, name)
        if path is None and directory and root / f"{name}.jsonl" in paths:
            path = root / f"{name}.jsonl"
        if path is not None:
            splits[name] = path
    if splits and (len(splits) != 4 or not sources or any(p.is_symlink() or not p.is_file()
                                                         for p in splits.values())):
        raise ValueError("Provide a source and all four splits.")
    hygiene = sorted(set(paths).union(splits.values()).difference(sources, artifacts))
    if args.out:
        out = args.out
        if out.is_symlink() or out.name == ".env":
            raise ValueError("Invalid output path.")
        if out.exists():
            if not out.is_file():
                raise ValueError("Expected a regular output file.")
            # An earlier JSON report is also a discovery candidate. Only exempt
            # a verified report at the requested path, never a link to an input.
            if directory and out.suffix.lower() == ".json":
                for path in hygiene:
                    if path.absolute() == out.absolute() and path not in splits.values():
                        LintReport.model_validate_json(read_document_text(out))
                        hygiene.remove(path)
                        break
            inputs = [*sources, *artifacts, *hygiene, config]
            if any(out.samefile(p) for p in inputs if p.exists()):
                raise ValueError("Output overlaps an input.")
    return Project(root, sources[0] if sources else None, artifacts, splits, hygiene)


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
    check_settings(path, text, findings)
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
            try:
                text = read_document_text(file)
            except DataError:
                findings.append(finding(file, "A001", "Oversize artifact. Artifact checks skipped."))
                continue
            check_settings(file, text, findings)
            artifact(file, Positions(text), source if isinstance(source, UseCase) else None, findings)
        for file in project.hygiene:
            if file.suffix.lower() == ".jsonl" or file in project.splits.values():
                check_jsonl(file, findings)
            else:
                text = read_document_text(file)
                if file.suffix.lower() in {".yaml", ".yml"}:
                    policy.add_yaml(file, text)
                check_settings(file, text, findings)
        visible = sorted((f for f in findings if not policy.suppressed(f)),
                         key=lambda f: (f.file, f.line, f.column, f.rule))
        output = render(LintReport(version=1, findings=visible), args.format)
        if args.out:
            args.out.write_text(output, encoding="utf-8")
        else:
            sys.stdout.write(output)
        threshold = LEVELS.index(args.fail_level or policy.fail_level)
        return int(any(LEVELS.index(f.severity) >= threshold for f in visible))
    except (OSError, ValueError, DataError):
        print("typewright lint: check paths, split arguments, configuration and suppressions.", file=sys.stderr)
        return 2
