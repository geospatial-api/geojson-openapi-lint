"""The lint engine: run every enabled rule over one or more specs."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import rules as rules_pkg
from .config import Config
from .context import IGNORE_EXTENSION, LintContext
from .model import Finding, Rule, Severity
from .spec import Spec, SpecError

PATH_LOCATION = re.compile(r"^paths\.(/.*?)\.(?=get|put|post|delete|options|head|patch|trace)")


@dataclass
class LintResult:
    """The outcome of linting one or more documents."""

    findings: list[Finding] = field(default_factory=list)
    specs: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        counts = {level.label: 0 for level in Severity}
        for finding in self.findings:
            counts[finding.severity.label] += 1
        return counts

    def by_spec(self) -> dict[str, list[Finding]]:
        grouped: dict[str, list[Finding]] = {spec: [] for spec in self.specs}
        for finding in self.findings:
            grouped.setdefault(finding.spec_path, []).append(finding)
        return grouped

    def exit_code(self, config: Config) -> int:
        if self.errors:
            return 2
        if any(config.fails(finding.severity) for finding in self.findings):
            return 1
        return 0


def openapi_path_of(location: str) -> str | None:
    """Extract the OpenAPI path from a finding location, if it has one."""
    match = PATH_LOCATION.match(location)
    if match:
        return match.group(1)
    if location.startswith("paths.") and len(location) > 6:
        remainder = location[6:]
        if remainder.startswith("/"):
            return remainder.split(".")[0] if "." in remainder else remainder
    return None


def collect_inline_ignores(spec: Spec) -> list[tuple[str, set[str]]]:
    """Find every ``x-geolint-ignore`` in the document, with its dotted location.

    A suppression applies to the node it sits on and everything beneath it, so
    an ignore at the document root disables a rule everywhere, one on a path
    item covers all of its operations, and one on a single parameter covers only
    that parameter.
    """
    found: list[tuple[str, set[str]]] = []

    def parse(value: Any) -> set[str]:
        if isinstance(value, str):
            parts = value.replace(",", " ").split()
        elif isinstance(value, list):
            parts = [str(item) for item in value]
        else:
            return set()
        return {part.strip().upper() for part in parts if part.strip()}

    def walk(location: str, node: Any) -> None:
        if isinstance(node, dict):
            if IGNORE_EXTENSION in node:
                ids = parse(node[IGNORE_EXTENSION])
                if ids:
                    found.append((location, ids))
            for key, child in node.items():
                if key == IGNORE_EXTENSION:
                    continue
                child_location = str(key) if not location else f"{location}.{key}"
                walk(child_location, child)
        elif isinstance(node, list):
            for index, child in enumerate(node):
                walk(f"{location}[{index}]", child)

    walk("", spec.data)
    return found


def _suppressed(location: str, ignores: list[tuple[str, set[str]]], rule_id: str) -> bool:
    for prefix, ids in ignores:
        if rule_id not in ids:
            continue
        if prefix == "":
            return True
        if location == prefix or location.startswith(prefix + ".") or location.startswith(
            prefix + "["
        ):
            return True
    return False


def enabled_rules(config: Config) -> list[Rule]:
    return [rule for rule in rules_pkg.all_rules() if config.is_enabled(rule.id)]


def lint_spec(spec: Spec, config: Config | None = None) -> list[Finding]:
    """Run every enabled rule against a single already-loaded spec."""
    config = config or Config()
    ctx = LintContext(spec=spec)
    inline = collect_inline_ignores(spec)
    findings: list[Finding] = []

    for rule in enabled_rules(config):
        for finding in _safe_run(rule, ctx):
            if _suppressed(finding.location, inline, rule.id):
                continue
            api_path = openapi_path_of(finding.location)
            if api_path and rule.id in config.path_ignores(api_path):
                continue
            severity = config.severity_for(rule.id, finding.severity)
            findings.append(
                dataclasses.replace(
                    finding,
                    severity=severity,
                    spec_path=spec.path,
                    line=spec.line_for(finding.location),
                )
            )

    findings.sort(key=lambda f: f.sort_key())
    return findings


def _safe_run(rule: Rule, ctx: LintContext) -> Iterator[Finding]:
    """Run a rule, converting an unexpected crash into a single info finding.

    One malformed corner of a document should never stop the other fifteen rules
    from reporting.
    """
    try:
        yield from rule(ctx)
    except Exception as exc:  # pragma: no cover - defensive
        yield Finding(
            rule_id=rule.id,
            severity=Severity.INFO,
            location="$",
            message=f"rule {rule.id} could not run against this document: {exc}",
            remediation="This is a linter bug or an unusual document shape; please report it.",
            docs_url=rule.docs_url,
        )


def lint_paths(paths: list[str] | list[Path], config: Config | None = None) -> LintResult:
    """Load and lint a list of spec files."""
    config = config or Config()
    result = LintResult()
    for raw_path in paths:
        path = Path(raw_path)
        result.specs.append(str(path))
        try:
            spec = Spec.from_file(path)
        except SpecError as exc:
            result.errors.append(str(exc))
            continue
        result.findings.extend(lint_spec(spec, config))
    result.findings.sort(key=lambda f: f.sort_key())
    return result
