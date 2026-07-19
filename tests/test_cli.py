"""CLI behaviour: arguments, exit codes and end-to-end runs over ``examples/``."""

from __future__ import annotations

import json

import pytest
import yaml

from geojson_openapi_lint.cli import main
from geojson_openapi_lint.linter import lint_paths

from .conftest import geojson_response, make_document

CLEAN_DOC = make_document(
    {
        "/v1/features": {
            "get": {
                "operationId": "listFeatures",
                "parameters": [
                    {
                        "name": "bbox",
                        "in": "query",
                        "schema": {
                            "type": "array",
                            "items": {"type": "number"},
                            "minItems": 4,
                            "maxItems": 4,
                        },
                    },
                    {"name": "limit", "in": "query", "schema": {"type": "integer", "maximum": 100}},
                    {"name": "cursor", "in": "query", "schema": {"type": "string"}},
                ],
                "responses": geojson_response(),
            }
        }
    }
)


@pytest.fixture
def clean_file(tmp_path):
    path = tmp_path / "clean.yaml"
    path.write_text(yaml.safe_dump(CLEAN_DOC), encoding="utf-8")
    return path


@pytest.fixture
def error_file(tmp_path):
    doc = make_document({}, {"Geometry": {"type": "object"}})
    path = tmp_path / "errors.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# exit codes
# ---------------------------------------------------------------------------
def test_exit_zero_for_a_clean_spec(clean_file, capsys):
    assert main([str(clean_file), "--no-config"]) == 0
    assert "no findings" in capsys.readouterr().out


def test_exit_one_when_errors_are_found(error_file, capsys):
    assert main([str(error_file), "--no-config"]) == 1
    assert "GEO006" in capsys.readouterr().out


def test_exit_zero_when_only_warnings_and_threshold_is_error(bad_spec_path, capsys):
    code = main([str(bad_spec_path), "--no-config", "--ignore", "GEO004,GEO006,GEO008"])
    capsys.readouterr()
    assert code == 0


def test_exit_one_when_threshold_is_lowered(bad_spec_path, capsys):
    code = main(
        [str(bad_spec_path), "--no-config", "--select", "GEO014", "--fail-on", "info"]
    )
    capsys.readouterr()
    assert code == 1


def test_fail_on_never_always_exits_zero(bad_spec_path, capsys):
    assert main([str(bad_spec_path), "--no-config", "--fail-on", "never"]) == 0
    capsys.readouterr()


def test_exit_two_for_a_missing_file(tmp_path, capsys):
    assert main([str(tmp_path / "absent.yaml")]) == 2
    assert "no such file" in capsys.readouterr().err


def test_exit_two_without_arguments(capsys):
    assert main([]) == 2
    assert "at least one SPEC is required" in capsys.readouterr().err


def test_exit_two_for_an_unparseable_spec(tmp_path, capsys):
    path = tmp_path / "broken.yaml"
    path.write_text("openapi: 3.0.0\npaths: [oops\n", encoding="utf-8")
    assert main([str(path), "--no-config"]) == 2
    assert "cannot parse" in capsys.readouterr().err


def test_exit_two_for_a_non_openapi_document(tmp_path, capsys):
    path = tmp_path / "notes.yaml"
    path.write_text("hello: world\n", encoding="utf-8")
    assert main([str(path), "--no-config"]) == 2
    capsys.readouterr()


def test_exit_two_for_a_broken_config(tmp_path, clean_file, capsys):
    config = tmp_path / "bad.toml"
    config.write_text('fail-on = "sideways"\n', encoding="utf-8")
    assert main([str(clean_file), "--config", str(config)]) == 2
    assert "error:" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# flags
# ---------------------------------------------------------------------------
def test_list_rules_prints_every_rule(capsys):
    assert main(["--list-rules"]) == 0
    out = capsys.readouterr().out
    for number in range(1, 17):
        assert f"GEO{number:03d}" in out


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    assert "geojson-openapi-lint" in capsys.readouterr().out


def test_select_restricts_the_rule_set(bad_spec_path, capsys):
    main([str(bad_spec_path), "--no-config", "--select", "GEO003", "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert {finding["rule"] for finding in payload["findings"]} == {"GEO003"}


def test_ignore_removes_a_rule(bad_spec_path, capsys):
    main([str(bad_spec_path), "--no-config", "--ignore", "GEO003", "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert "GEO003" not in {finding["rule"] for finding in payload["findings"]}


def test_output_file_is_written(bad_spec_path, tmp_path, capsys):
    target = tmp_path / "report.sarif"
    main([str(bad_spec_path), "--no-config", "--format", "sarif", "-o", str(target)])
    assert capsys.readouterr().out == ""
    assert json.loads(target.read_text(encoding="utf-8"))["version"] == "2.1.0"


def test_color_never_produces_plain_output(bad_spec_path, capsys):
    main([str(bad_spec_path), "--no-config", "--color", "never"])
    assert "\033[" not in capsys.readouterr().out


def test_color_always_produces_ansi(bad_spec_path, capsys, monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    main([str(bad_spec_path), "--no-config", "--color", "always"])
    assert "\033[" in capsys.readouterr().out


def test_no_color_environment_variable_wins(bad_spec_path, capsys, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    main([str(bad_spec_path), "--no-config", "--color", "always"])
    assert "\033[" not in capsys.readouterr().out


def test_config_file_is_honoured(bad_spec_path, tmp_path, capsys):
    config = tmp_path / "geolint.toml"
    config.write_text('select = ["GEO012"]\nfail-on = "never"\n', encoding="utf-8")
    code = main([str(bad_spec_path), "--config", str(config), "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert {finding["rule"] for finding in payload["findings"]} == {"GEO012"}


def test_discovered_config_applies_when_not_disabled(tmp_path, capsys):
    spec = tmp_path / "openapi.yaml"
    spec.write_text(yaml.safe_dump(make_document({}, {"Geometry": {"type": "object"}})),
                    encoding="utf-8")
    (tmp_path / ".geojson-openapi-lint.toml").write_text(
        'ignore = ["GEO006"]\n', encoding="utf-8"
    )
    assert main([str(spec), "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert "GEO006" not in {finding["rule"] for finding in payload["findings"]}


def test_no_config_bypasses_a_discovered_file(tmp_path, capsys):
    spec = tmp_path / "openapi.yaml"
    spec.write_text(yaml.safe_dump(make_document({}, {"Geometry": {"type": "object"}})),
                    encoding="utf-8")
    (tmp_path / ".geojson-openapi-lint.toml").write_text(
        'ignore = ["GEO006"]\n', encoding="utf-8"
    )
    assert main([str(spec), "--no-config"]) == 1
    capsys.readouterr()


# ---------------------------------------------------------------------------
# multiple specs / examples
# ---------------------------------------------------------------------------
def test_multiple_specs_are_reported_together(bad_spec_path, clean_spec_path, capsys):
    main([str(bad_spec_path), str(clean_spec_path), "--no-config", "--format", "json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["specs"] == 2
    assert {finding["spec"] for finding in payload["findings"]} == {str(bad_spec_path)}


def test_example_clean_spec_has_no_findings(clean_spec_path):
    assert lint_paths([str(clean_spec_path)]).findings == []


def test_example_bad_spec_triggers_every_rule(bad_spec_path):
    triggered = {finding.rule_id for finding in lint_paths([str(bad_spec_path)]).findings}
    assert triggered == {f"GEO{n:03d}" for n in range(1, 17)}


def test_example_bad_spec_findings_carry_full_metadata(bad_spec_path):
    for finding in lint_paths([str(bad_spec_path)]).findings:
        assert finding.message and finding.remediation
        assert finding.docs_url.startswith("https://www.geospatial-api.com/")
        assert finding.spec_path == str(bad_spec_path)
        assert finding.location
        assert finding.line and finding.line >= 1


def test_findings_are_sorted_by_severity_then_rule(bad_spec_path):
    findings = lint_paths([str(bad_spec_path)]).findings
    severities = [int(finding.severity) for finding in findings]
    assert severities == sorted(severities, reverse=True)
