"""Human-readable terminal output, grouped by spec and operation."""

from __future__ import annotations

from ..config import Config
from ..linter import LintResult
from ..model import Severity

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"

COLORS = {
    Severity.ERROR: "\033[31m",
    Severity.WARNING: "\033[33m",
    Severity.INFO: "\033[36m",
}

SYMBOLS = {
    Severity.ERROR: "error",
    Severity.WARNING: "warning",
    Severity.INFO: "info",
}


def _paint(text: str, code: str, color: bool) -> str:
    return f"{code}{text}{RESET}" if color else text


def format_pretty(result: LintResult, config: Config, *, color: bool = False) -> str:
    lines: list[str] = []

    for error in result.errors:
        lines.append(_paint(f"error: {error}", COLORS[Severity.ERROR], color))
    if result.errors:
        lines.append("")

    grouped = result.by_spec()
    for spec_path in result.specs:
        findings = grouped.get(spec_path, [])
        header = _paint(spec_path, BOLD, color)
        if not findings:
            lines.append(f"{header}  {_paint('no findings', DIM, color)}")
            continue
        lines.append(header)
        for finding in findings:
            level = SYMBOLS[finding.severity]
            painted_level = _paint(f"{level:<7}", COLORS[finding.severity], color)
            rule_id = _paint(finding.rule_id, BOLD, color)
            location = _paint(finding.location, DIM, color)
            lines.append(f"  {painted_level} {rule_id}  {location}")
            lines.append(f"    {finding.message}")
            lines.append(f"    {_paint('fix:', DIM, color)} {finding.remediation}")
            lines.append(f"    {_paint('docs:', DIM, color)} {finding.docs_url}")
            lines.append("")
        if lines and lines[-1] == "":
            lines.pop()
        lines.append("")

    while lines and lines[-1] == "":
        lines.pop()

    counts = result.counts()
    total = sum(counts.values())
    if total == 0 and not result.errors:
        summary = f"Checked {len(result.specs)} spec(s): no findings."
    else:
        summary = (
            f"Checked {len(result.specs)} spec(s): {total} finding(s) "
            f"({counts['error']} error, {counts['warning']} warning, {counts['info']} info)."
        )
    if lines:
        lines.append("")
    lines.append(_paint(summary, BOLD, color))

    if config.fail_on is not None and total:
        threshold = config.fail_on.label
        failing = sum(1 for f in result.findings if config.fails(f.severity))
        lines.append(
            _paint(
                f"fail-on = {threshold}: {failing} finding(s) at or above the threshold.",
                DIM,
                color,
            )
        )

    return "\n".join(lines) + "\n"
