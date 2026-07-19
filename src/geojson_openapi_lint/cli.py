"""Command line interface.

Exit codes:

* ``0`` -- clean (or only findings below the fail threshold)
* ``1`` -- at least one finding at or above the fail threshold
* ``2`` -- usage error, unreadable spec, or bad configuration
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from .config import Config, ConfigError, apply_cli_overrides, config_from_file, discover_config
from .formatters import FORMAT_CHOICES, render
from .linter import lint_paths
from .rules import all_rules
from .version import __version__

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_USAGE = 2

EPILOG = """\
examples:
  geojson-openapi-lint openapi.yaml
  geojson-openapi-lint --format sarif -o results.sarif specs/*.yaml
  geojson-openapi-lint --select GEO003,GEO004 --fail-on warning openapi.json
  geojson-openapi-lint --list-rules

Rule documentation: https://www.geospatial-api.com/
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="geojson-openapi-lint",
        description=(
            "Lint OpenAPI 3.0/3.1 documents that expose GeoJSON and other spatial "
            "endpoints."
        ),
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("specs", nargs="*", metavar="SPEC", help="OpenAPI documents (JSON or YAML)")
    parser.add_argument(
        "--format",
        "-f",
        default="pretty",
        choices=FORMAT_CHOICES,
        help="output format (default: pretty)",
    )
    parser.add_argument(
        "--output",
        "-o",
        metavar="FILE",
        help="write the report to FILE instead of stdout",
    )
    parser.add_argument(
        "--config",
        "-c",
        metavar="FILE",
        help="path to a config file (.geojson-openapi-lint.toml or pyproject.toml)",
    )
    parser.add_argument(
        "--no-config",
        action="store_true",
        help="ignore any discovered config file and use built-in defaults",
    )
    parser.add_argument(
        "--select",
        metavar="IDS",
        help="comma-separated rule ids to run exclusively (e.g. GEO001,GEO004)",
    )
    parser.add_argument(
        "--ignore",
        metavar="IDS",
        help="comma-separated rule ids to skip",
    )
    parser.add_argument(
        "--fail-on",
        metavar="LEVEL",
        choices=["error", "warning", "info", "never"],
        help="minimum severity that makes the run fail (default: error)",
    )
    parser.add_argument(
        "--color",
        choices=["auto", "always", "never"],
        default="auto",
        help="colourise pretty output (default: auto)",
    )
    parser.add_argument(
        "--list-rules",
        action="store_true",
        help="print the rule reference and exit",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _split_ids(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [part.strip() for part in value.replace(",", " ").split() if part.strip()]


def _use_color(mode: str, stream: TextIO) -> bool:
    if mode == "never" or os.environ.get("NO_COLOR"):
        return False
    if mode == "always":
        return True
    return bool(getattr(stream, "isatty", lambda: False)())


def _print_rules(stream: TextIO) -> None:
    stream.write(f"{'ID':<8} {'SEVERITY':<9} RULE\n")
    for rule in all_rules():
        stream.write(f"{rule.id:<8} {rule.severity.label:<9} {rule.name}\n")
        stream.write(f"{'':<18}{rule.summary}\n")
        stream.write(f"{'':<18}{rule.docs_url}\n")


def resolve_config(args: argparse.Namespace) -> Config:
    if args.no_config:
        config = Config()
    elif args.config:
        config = config_from_file(args.config)
    else:
        start = Path(args.specs[0]).parent if args.specs else None
        config = discover_config(start)
    return apply_cli_overrides(
        config,
        select=_split_ids(args.select),
        ignore=_split_ids(args.ignore),
        fail_on=args.fail_on,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    stdout = sys.stdout
    stderr = sys.stderr

    if args.list_rules:
        _print_rules(stdout)
        return EXIT_OK

    if not args.specs:
        parser.print_usage(stderr)
        stderr.write("error: at least one SPEC is required (or use --list-rules)\n")
        return EXIT_USAGE

    missing = [spec for spec in args.specs if not Path(spec).is_file()]
    if missing:
        for spec in missing:
            stderr.write(f"error: no such file: {spec}\n")
        return EXIT_USAGE

    try:
        config = resolve_config(args)
    except ConfigError as exc:
        stderr.write(f"error: {exc}\n")
        return EXIT_USAGE

    result = lint_paths(list(args.specs), config)

    color = _use_color(args.color, stdout) and not args.output
    report = render(result, config, args.format, color=color)

    if args.output:
        try:
            Path(args.output).write_text(report, encoding="utf-8")
        except OSError as exc:
            stderr.write(f"error: cannot write {args.output}: {exc}\n")
            return EXIT_USAGE
    else:
        stdout.write(report)

    if result.errors:
        for message in result.errors:
            stderr.write(f"error: {message}\n")

    return result.exit_code(config)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
