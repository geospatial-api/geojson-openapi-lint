"""geojson-openapi-lint: a linter for OpenAPI specs that expose spatial endpoints.

Typical programmatic use::

    from geojson_openapi_lint import Config, Spec, lint_spec

    spec = Spec.from_file("openapi.yaml")
    for finding in lint_spec(spec, Config()):
        print(finding.rule_id, finding.location, finding.message)
"""

from __future__ import annotations

from .config import Config, ConfigError, config_from_file, config_from_mapping, discover_config
from .context import LintContext, Operation
from .linter import LintResult, lint_paths, lint_spec
from .model import Finding, Rule, Severity
from .rules import all_rules, get_rule
from .spec import Spec, SpecError
from .version import __version__

__all__ = [
    "Config",
    "ConfigError",
    "Finding",
    "LintContext",
    "LintResult",
    "Operation",
    "Rule",
    "Severity",
    "Spec",
    "SpecError",
    "__version__",
    "all_rules",
    "config_from_file",
    "config_from_mapping",
    "discover_config",
    "get_rule",
    "lint_paths",
    "lint_spec",
]
