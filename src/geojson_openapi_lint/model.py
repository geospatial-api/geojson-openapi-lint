"""Core data types: severities, rules and findings."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from enum import IntEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .context import LintContext


class Severity(IntEnum):
    """Ordered severity levels. Higher is more severe."""

    INFO = 10
    WARNING = 20
    ERROR = 30

    @property
    def label(self) -> str:
        return self.name.lower()

    @classmethod
    def parse(cls, value: str | Severity) -> Severity:
        if isinstance(value, Severity):
            return value
        try:
            return cls[str(value).strip().upper()]
        except KeyError as exc:  # pragma: no cover - defensive
            raise ValueError(f"unknown severity: {value!r}") from exc


#: SARIF only knows note/warning/error.
SARIF_LEVELS = {
    Severity.INFO: "note",
    Severity.WARNING: "warning",
    Severity.ERROR: "error",
}

#: GitHub workflow commands only know notice/warning/error.
GITHUB_LEVELS = {
    Severity.INFO: "notice",
    Severity.WARNING: "warning",
    Severity.ERROR: "error",
}


@dataclass(frozen=True)
class Finding:
    """A single rule violation."""

    rule_id: str
    severity: Severity
    location: str
    message: str
    remediation: str
    docs_url: str
    spec_path: str = ""
    line: int | None = None

    def sort_key(self) -> tuple:
        return (self.spec_path, -int(self.severity), self.rule_id, self.location)

    def to_dict(self) -> dict:
        data = {
            "rule": self.rule_id,
            "severity": self.severity.label,
            "spec": self.spec_path,
            "location": self.location,
            "message": self.message,
            "remediation": self.remediation,
            "docs": self.docs_url,
        }
        if self.line is not None:
            data["line"] = self.line
        return data


CheckFn = Callable[["LintContext"], Iterable[Finding]]


@dataclass(frozen=True)
class Rule:
    """A lint rule.

    Rule ids are stable API: once published they are never re-used for a
    different check, and never renumbered.
    """

    id: str
    name: str
    summary: str
    description: str
    severity: Severity
    docs_url: str
    check: CheckFn = field(repr=False, default=lambda ctx: ())

    def __call__(self, ctx: LintContext) -> Iterator[Finding]:
        yield from self.check(ctx)
