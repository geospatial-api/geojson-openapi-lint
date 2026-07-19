"""Rule registration.

Rule ids are a stable, public contract. A published id is never re-used for a
different check and never renumbered; retired rules are tombstoned instead.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from ..model import CheckFn, Finding, Rule, Severity

REGISTRY: dict[str, Rule] = {}


def rule(
    rule_id: str,
    *,
    name: str,
    summary: str,
    description: str,
    severity: Severity,
    docs_url: str,
) -> Callable[[CheckFn], CheckFn]:
    """Register a check function under a stable rule id."""

    def decorator(fn: CheckFn) -> CheckFn:
        if rule_id in REGISTRY:
            raise RuntimeError(f"duplicate rule id {rule_id}")
        REGISTRY[rule_id] = Rule(
            id=rule_id,
            name=name,
            summary=summary,
            description=description,
            severity=severity,
            docs_url=docs_url,
            check=fn,
        )
        return fn

    return decorator


def emit(rule_id: str, location: str, message: str, remediation: str) -> Finding:
    """Build a finding pre-filled with the rule's default severity and docs link."""
    definition = REGISTRY[rule_id]
    return Finding(
        rule_id=definition.id,
        severity=definition.severity,
        location=location,
        message=message,
        remediation=remediation,
        docs_url=definition.docs_url,
    )


def all_rules() -> list[Rule]:
    """Every registered rule, ordered by id."""
    return [REGISTRY[key] for key in sorted(REGISTRY)]


def get_rule(rule_id: str) -> Rule | None:
    return REGISTRY.get(rule_id.strip().upper())


def rule_ids() -> Iterable[str]:
    return sorted(REGISTRY)
