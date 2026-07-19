"""Config file discovery, parsing, precedence and suppression mechanisms."""

from __future__ import annotations

import pytest

from geojson_openapi_lint import Config, Severity, lint_spec
from geojson_openapi_lint.config import (
    ConfigError,
    apply_cli_overrides,
    config_from_file,
    config_from_mapping,
    discover_config,
)

from .conftest import geojson_response, make_document, make_spec, rule_ids

NOISY = make_document(
    {
        "/features": {
            "get": {
                "operationId": "listFeatures",
                "responses": geojson_response(media_type="application/json"),
            }
        }
    },
    description="Serves features.",
)


def lint_doc(document, config):
    return lint_spec(make_spec(document), config)


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------
def test_defaults_enable_everything_and_fail_on_error():
    config = Config()
    assert config.is_enabled("GEO001")
    assert config.fail_on is Severity.ERROR


def test_disable_and_ignore_are_equivalent():
    a = config_from_mapping({"disable": ["GEO001"]})
    b = config_from_mapping({"ignore": ["geo001"]})
    assert a.ignore == b.ignore == {"GEO001"}


def test_select_limits_the_rule_set():
    config = config_from_mapping({"select": ["GEO003"]})
    assert config.is_enabled("GEO003")
    assert not config.is_enabled("GEO001")


def test_severity_overrides_are_parsed():
    config = config_from_mapping({"severity": {"GEO001": "error"}})
    assert config.severity_for("GEO001", Severity.WARNING) is Severity.ERROR


def test_fail_on_never_disables_failure():
    config = config_from_mapping({"fail-on": "never"})
    assert config.fail_on is None
    assert not config.fails(Severity.ERROR)


def test_fail_on_warning_catches_warnings():
    config = config_from_mapping({"fail-on": "warning"})
    assert config.fails(Severity.WARNING)
    assert not config.fails(Severity.INFO)


def test_underscore_keys_are_accepted():
    config = config_from_mapping({"fail_on": "info", "per_path_ignores": {"/x": ["GEO001"]}})
    assert config.fail_on is Severity.INFO
    assert config.per_path_ignores == {"/x": {"GEO001"}}


def test_unknown_keys_are_rejected():
    with pytest.raises(ConfigError):
        config_from_mapping({"nope": 1})


def test_invalid_severity_is_rejected():
    with pytest.raises(ConfigError):
        config_from_mapping({"severity": {"GEO001": "catastrophic"}})


def test_invalid_fail_on_is_rejected():
    with pytest.raises(ConfigError):
        config_from_mapping({"fail-on": "loud"})


def test_non_list_ignore_is_rejected():
    with pytest.raises(ConfigError):
        config_from_mapping({"ignore": 3})


# ---------------------------------------------------------------------------
# discovery
# ---------------------------------------------------------------------------
def test_discovers_dedicated_config_file(tmp_path):
    (tmp_path / ".geojson-openapi-lint.toml").write_text(
        'ignore = ["GEO001"]\nfail-on = "warning"\n', encoding="utf-8"
    )
    config = discover_config(tmp_path)
    assert config.ignore == {"GEO001"}
    assert config.fail_on is Severity.WARNING


def test_discovers_pyproject_tool_table(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.geojson-openapi-lint]\nignore = ["GEO014"]\n', encoding="utf-8"
    )
    assert discover_config(tmp_path).ignore == {"GEO014"}


def test_dedicated_file_wins_over_pyproject(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.geojson-openapi-lint]\nignore = ["GEO014"]\n', encoding="utf-8"
    )
    (tmp_path / ".geojson-openapi-lint.toml").write_text('ignore = ["GEO001"]\n', encoding="utf-8")
    assert discover_config(tmp_path).ignore == {"GEO001"}


def test_discovery_walks_up_the_tree(tmp_path):
    (tmp_path / ".geojson-openapi-lint.toml").write_text('ignore = ["GEO002"]\n', encoding="utf-8")
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert discover_config(nested).ignore == {"GEO002"}


def test_discovery_accepts_a_file_as_the_starting_point(tmp_path):
    (tmp_path / ".geojson-openapi-lint.toml").write_text('ignore = ["GEO002"]\n', encoding="utf-8")
    spec = tmp_path / "openapi.yaml"
    spec.write_text("openapi: 3.0.0\n", encoding="utf-8")
    assert discover_config(spec).ignore == {"GEO002"}


def test_explicit_config_file_must_exist(tmp_path):
    with pytest.raises(ConfigError):
        config_from_file(tmp_path / "absent.toml")


def test_explicit_pyproject_without_tool_table_is_an_error(tmp_path):
    path = tmp_path / "pyproject.toml"
    path.write_text('[project]\nname = "x"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        config_from_file(path)


def test_dedicated_file_may_nest_under_tool_table(tmp_path):
    path = tmp_path / ".geojson-openapi-lint.toml"
    path.write_text('[tool.geojson-openapi-lint]\nignore = ["GEO005"]\n', encoding="utf-8")
    assert config_from_file(path).ignore == {"GEO005"}


def test_malformed_toml_is_reported(tmp_path):
    path = tmp_path / ".geojson-openapi-lint.toml"
    path.write_text("ignore = [\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        config_from_file(path)


# ---------------------------------------------------------------------------
# precedence
# ---------------------------------------------------------------------------
def test_cli_ignore_adds_to_file_ignore():
    base = config_from_mapping({"ignore": ["GEO001"]})
    merged = apply_cli_overrides(base, ignore=["GEO002"])
    assert merged.ignore == {"GEO001", "GEO002"}


def test_cli_select_reenables_a_disabled_rule():
    base = config_from_mapping({"ignore": ["GEO001"]})
    merged = apply_cli_overrides(base, select=["GEO001"])
    assert merged.is_enabled("GEO001")


def test_cli_ignore_beats_cli_select():
    merged = apply_cli_overrides(Config(), select=["GEO001", "GEO002"], ignore=["GEO001"])
    assert not merged.is_enabled("GEO001")
    assert merged.is_enabled("GEO002")


def test_cli_fail_on_overrides_the_file():
    base = config_from_mapping({"fail-on": "error"})
    assert apply_cli_overrides(base, fail_on="never").fail_on is None


def test_overrides_do_not_mutate_the_original():
    base = config_from_mapping({"ignore": ["GEO001"]})
    apply_cli_overrides(base, ignore=["GEO002"])
    assert base.ignore == {"GEO001"}


# ---------------------------------------------------------------------------
# effect on linting
# ---------------------------------------------------------------------------
def test_ignored_rules_produce_no_findings():
    findings = lint_doc(NOISY, Config(ignore={"GEO001", "GEO003"}))
    assert "GEO001" not in rule_ids(findings)
    assert "GEO003" not in rule_ids(findings)


def test_severity_override_changes_the_reported_level():
    findings = lint_doc(NOISY, Config(select={"GEO001"}, severity={"GEO001": Severity.ERROR}))
    assert findings and findings[0].severity is Severity.ERROR


def test_per_path_ignores_are_glob_matched():
    config = Config(select={"GEO001"}, per_path_ignores={"/feat*": {"GEO001"}})
    assert lint_doc(NOISY, config) == []


def test_per_path_ignores_do_not_affect_other_paths():
    config = Config(select={"GEO001"}, per_path_ignores={"/other": {"GEO001"}})
    assert lint_doc(NOISY, config) != []
