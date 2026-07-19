"""Machine-readable JSON output."""

from __future__ import annotations

import json

from ..config import Config
from ..linter import LintResult
from ..version import __version__


def build_json(result: LintResult, config: Config) -> dict:
    counts = result.counts()
    return {
        "version": __version__,
        "specs": list(result.specs),
        "summary": {
            "specs": len(result.specs),
            "findings": len(result.findings),
            "error": counts["error"],
            "warning": counts["warning"],
            "info": counts["info"],
            "failOn": config.fail_on.label if config.fail_on else "never",
            "failing": sum(1 for f in result.findings if config.fails(f.severity)),
        },
        "errors": list(result.errors),
        "findings": [finding.to_dict() for finding in result.findings],
    }


def format_json(result: LintResult, config: Config) -> str:
    return json.dumps(build_json(result, config), indent=2, sort_keys=False) + "\n"
