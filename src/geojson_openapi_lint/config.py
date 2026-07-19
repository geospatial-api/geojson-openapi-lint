"""Configuration loading and resolution.

Precedence, lowest to highest:

1. built-in defaults
2. ``[tool.geojson-openapi-lint]`` in ``pyproject.toml``
3. ``.geojson-openapi-lint.toml``
4. an explicit ``--config FILE``
5. CLI flags (``--select``, ``--ignore``, ``--fail-on``)
6. inline ``x-geolint-ignore`` extensions in the spec itself
"""

from __future__ import annotations

import fnmatch
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .model import Severity

if sys.version_info >= (3, 11):  # pragma: no cover - version branch
    import tomllib
else:  # pragma: no cover - version branch
    import tomli as tomllib

CONFIG_FILENAME = ".geojson-openapi-lint.toml"
PYPROJECT = "pyproject.toml"
TOOL_TABLE = "geojson-openapi-lint"


class ConfigError(Exception):
    """Raised when a config file is unreadable or contains invalid values."""


@dataclass
class Config:
    """Resolved linter configuration."""

    #: When non-empty, only these rule ids run.
    select: set[str] = field(default_factory=set)
    #: Rule ids that never run.
    ignore: set[str] = field(default_factory=set)
    #: Rule id -> severity override.
    severity: dict[str, Severity] = field(default_factory=dict)
    #: Glob over the OpenAPI path -> rule ids suppressed for that path.
    per_path_ignores: dict[str, set[str]] = field(default_factory=dict)
    #: Findings at or above this severity make the run fail.
    fail_on: Severity | None = Severity.ERROR
    #: Where the config came from, for ``--show-config`` style debugging.
    source: str = "<defaults>"

    # ------------------------------------------------------------------
    def is_enabled(self, rule_id: str) -> bool:
        rule_id = rule_id.upper()
        if rule_id in self.ignore:
            return False
        return not (self.select and rule_id not in self.select)

    def severity_for(self, rule_id: str, default: Severity) -> Severity:
        return self.severity.get(rule_id.upper(), default)

    def path_ignores(self, spec_path: str) -> set[str]:
        """Rule ids suppressed for an OpenAPI path, by glob match."""
        ignored: set[str] = set()
        for pattern, rules in self.per_path_ignores.items():
            if fnmatch.fnmatch(spec_path, pattern):
                ignored.update(rules)
        return ignored

    def fails(self, severity: Severity) -> bool:
        if self.fail_on is None:
            return False
        return severity >= self.fail_on


def _as_id_set(value: Any, key: str) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        items = [part for part in value.replace(",", " ").split() if part]
    elif isinstance(value, list):
        items = [str(item) for item in value]
    else:
        raise ConfigError(f"'{key}' must be a list of rule ids")
    return {item.strip().upper() for item in items if item.strip()}


def _parse_fail_on(value: Any) -> Severity | None:
    if value is None:
        return Severity.ERROR
    text = str(value).strip().lower()
    if text in {"never", "none", "off"}:
        return None
    try:
        return Severity.parse(text)
    except ValueError as exc:
        raise ConfigError(
            f"invalid fail-on value {value!r}; expected error, warning, info or never"
        ) from exc


def config_from_mapping(data: dict, source: str = "<mapping>") -> Config:
    """Build a :class:`Config` from a parsed TOML table."""
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: configuration must be a table")

    normalised = {str(k).replace("_", "-").lower(): v for k, v in data.items()}
    unknown = set(normalised) - {
        "select",
        "ignore",
        "disable",
        "severity",
        "per-path-ignores",
        "fail-on",
    }
    if unknown:
        raise ConfigError(f"{source}: unknown configuration keys: {', '.join(sorted(unknown))}")

    ignore = _as_id_set(normalised.get("ignore"), "ignore")
    ignore |= _as_id_set(normalised.get("disable"), "disable")

    severity_raw = normalised.get("severity") or {}
    if not isinstance(severity_raw, dict):
        raise ConfigError(f"{source}: 'severity' must be a table of rule -> level")
    severity: dict[str, Severity] = {}
    for rule_id, level in severity_raw.items():
        try:
            severity[str(rule_id).strip().upper()] = Severity.parse(str(level))
        except ValueError as exc:
            raise ConfigError(f"{source}: invalid severity for {rule_id}: {level!r}") from exc

    per_path_raw = normalised.get("per-path-ignores") or {}
    if not isinstance(per_path_raw, dict):
        raise ConfigError(f"{source}: 'per-path-ignores' must be a table of glob -> rule ids")
    per_path = {
        str(pattern): _as_id_set(rules, "per-path-ignores")
        for pattern, rules in per_path_raw.items()
    }

    return Config(
        select=_as_id_set(normalised.get("select"), "select"),
        ignore=ignore,
        severity=severity,
        per_path_ignores=per_path,
        fail_on=_parse_fail_on(normalised.get("fail-on")),
        source=source,
    )


def load_toml(path: Path) -> dict:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"cannot parse {path}: {exc}") from exc


def config_from_file(path: str | Path) -> Config:
    """Load config from an explicit file (``pyproject.toml`` aware)."""
    p = Path(path)
    if not p.exists():
        raise ConfigError(f"config file not found: {p}")
    data = load_toml(p)
    if p.name == PYPROJECT:
        table = (data.get("tool") or {}).get(TOOL_TABLE)
        if table is None:
            raise ConfigError(f"{p}: no [tool.{TOOL_TABLE}] table")
        return config_from_mapping(table, str(p))
    # A dedicated file may still nest under [tool.…] for people who copy/paste.
    table = (data.get("tool") or {}).get(TOOL_TABLE)
    if isinstance(table, dict):
        return config_from_mapping(table, str(p))
    return config_from_mapping(data, str(p))


def discover_config(start: str | Path | None = None) -> Config:
    """Walk up from ``start`` looking for a config file.

    ``.geojson-openapi-lint.toml`` wins over ``pyproject.toml`` in the same
    directory. Returns built-in defaults when nothing is found.
    """
    directory = Path(start or Path.cwd()).resolve()
    if directory.is_file():
        directory = directory.parent
    for candidate_dir in [directory, *directory.parents]:
        dedicated = candidate_dir / CONFIG_FILENAME
        if dedicated.is_file():
            return config_from_file(dedicated)
        pyproject = candidate_dir / PYPROJECT
        if pyproject.is_file():
            data = load_toml(pyproject)
            table = (data.get("tool") or {}).get(TOOL_TABLE)
            if isinstance(table, dict):
                return config_from_mapping(table, str(pyproject))
    return Config()


def apply_cli_overrides(
    config: Config,
    *,
    select: list[str] | None = None,
    ignore: list[str] | None = None,
    fail_on: str | None = None,
) -> Config:
    """Layer CLI flags over a loaded config, returning a new object."""
    merged = Config(
        select=set(config.select),
        ignore=set(config.ignore),
        severity=dict(config.severity),
        per_path_ignores={k: set(v) for k, v in config.per_path_ignores.items()},
        fail_on=config.fail_on,
        source=config.source,
    )
    if select:
        merged.select = _as_id_set(select, "select")
        # An explicit --select re-enables rules the file disabled.
        merged.ignore -= merged.select
    if ignore:
        merged.ignore |= _as_id_set(ignore, "ignore")
        merged.select -= merged.ignore
    if fail_on is not None:
        merged.fail_on = _parse_fail_on(fail_on)
    return merged
