"""SARIF 2.1.0 output, suitable for GitHub code scanning."""

from __future__ import annotations

import json
from pathlib import Path

from ..config import Config
from ..linter import LintResult
from ..model import SARIF_LEVELS, Severity
from ..rules import all_rules
from ..version import __version__

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
INFORMATION_URI = "https://www.geospatial-api.com/"


def _uri(path: str) -> str:
    """Relative POSIX URI, as GitHub expects for source locations."""
    p = Path(path)
    try:
        p = p.resolve().relative_to(Path.cwd().resolve())
    except (ValueError, OSError):
        pass
    return p.as_posix().lstrip("/")


def build_sarif(result: LintResult, config: Config) -> dict:
    rules = all_rules()
    rule_index = {rule.id: index for index, rule in enumerate(rules)}

    driver_rules = []
    for rule in rules:
        severity = config.severity_for(rule.id, rule.severity)
        driver_rules.append(
            {
                "id": rule.id,
                "name": rule.name,
                "shortDescription": {"text": rule.summary},
                "fullDescription": {"text": rule.description},
                "help": {
                    "text": f"{rule.description}\n\nSee: {rule.docs_url}",
                    "markdown": f"{rule.description}\n\n[Further reading]({rule.docs_url})",
                },
                "helpUri": rule.docs_url,
                "defaultConfiguration": {"level": SARIF_LEVELS[severity]},
                "properties": {
                    "tags": ["openapi", "geojson", "gis"],
                    "problem.severity": SARIF_LEVELS[severity],
                },
            }
        )

    results = []
    for finding in result.findings:
        results.append(
            {
                "ruleId": finding.rule_id,
                "ruleIndex": rule_index.get(finding.rule_id, 0),
                "level": SARIF_LEVELS[finding.severity],
                "message": {"text": f"{finding.message} {finding.remediation}".strip()},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": _uri(finding.spec_path)},
                            "region": {"startLine": finding.line or 1},
                        },
                        "logicalLocations": [
                            {"name": finding.location, "kind": "member"},
                        ],
                    }
                ],
                "properties": {"docs": finding.docs_url, "location": finding.location},
            }
        )

    invocation_ok = not result.errors
    notifications = [
        {
            "level": "error",
            "message": {"text": message},
            "descriptor": {"id": "GEOLINT-PARSE"},
        }
        for message in result.errors
    ]

    return {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "geojson-openapi-lint",
                        "informationUri": INFORMATION_URI,
                        "version": __version__,
                        "semanticVersion": __version__,
                        "rules": driver_rules,
                    }
                },
                "invocations": [
                    {
                        "executionSuccessful": invocation_ok,
                        "toolExecutionNotifications": notifications,
                    }
                ],
                "artifacts": [
                    {"location": {"uri": _uri(spec)}} for spec in result.specs
                ],
                "results": results,
            }
        ],
    }


def format_sarif(result: LintResult, config: Config) -> str:
    return json.dumps(build_sarif(result, config), indent=2) + "\n"


__all__ = ["build_sarif", "format_sarif", "SARIF_LEVELS", "Severity"]
