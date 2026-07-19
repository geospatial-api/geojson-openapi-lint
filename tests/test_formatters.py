"""Output formats: pretty, json, sarif and GitHub workflow commands."""

from __future__ import annotations

import json

from geojson_openapi_lint import Config, Severity
from geojson_openapi_lint.formatters import FORMAT_CHOICES, render
from geojson_openapi_lint.linter import LintResult, lint_paths
from geojson_openapi_lint.model import Finding

FINDING = Finding(
    rule_id="GEO003",
    severity=Severity.WARNING,
    location="paths./features.get",
    message="GET /features returns a FeatureCollection but accepts no bbox/extent filter.",
    remediation="Add a `bbox` query parameter.",
    docs_url=(
        "https://www.geospatial-api.com/advanced-spatial-endpoint-implementation-data-contracts/"
        "bounding-box-spatial-index-queries/"
    ),
    spec_path="examples/bad-spec.yaml",
    line=12,
)

RESULT = LintResult(findings=[FINDING], specs=["examples/bad-spec.yaml"])
EMPTY = LintResult(findings=[], specs=["examples/clean-spec.yaml"])


def test_all_formats_are_registered():
    assert set(FORMAT_CHOICES) == {"pretty", "json", "sarif", "github"}


# ---------------------------------------------------------------------------
# pretty
# ---------------------------------------------------------------------------
def test_pretty_includes_rule_location_message_and_docs():
    out = render(RESULT, Config(), "pretty")
    assert "GEO003" in out
    assert "paths./features.get" in out
    assert "bbox" in out
    assert FINDING.docs_url in out


def test_pretty_is_plain_by_default():
    assert "\033[" not in render(RESULT, Config(), "pretty")


def test_pretty_colourises_on_request():
    assert "\033[" in render(RESULT, Config(), "pretty", color=True)


def test_pretty_reports_a_clean_run():
    out = render(EMPTY, Config(), "pretty")
    assert "no findings" in out


def test_pretty_summarises_the_fail_threshold():
    out = render(RESULT, Config(fail_on=Severity.WARNING), "pretty")
    assert "fail-on = warning" in out


def test_pretty_reports_parse_errors():
    result = LintResult(findings=[], specs=["broken.yaml"], errors=["broken.yaml: bad"])
    assert "broken.yaml: bad" in render(result, Config(), "pretty")


# ---------------------------------------------------------------------------
# json
# ---------------------------------------------------------------------------
def test_json_is_valid_and_carries_the_finding():
    payload = json.loads(render(RESULT, Config(), "json"))
    assert payload["summary"]["findings"] == 1
    assert payload["findings"][0]["rule"] == "GEO003"
    assert payload["findings"][0]["severity"] == "warning"
    assert payload["findings"][0]["line"] == 12


def test_json_summary_counts_by_severity():
    payload = json.loads(render(RESULT, Config(), "json"))
    assert payload["summary"]["warning"] == 1
    assert payload["summary"]["error"] == 0


def test_json_reports_the_fail_threshold():
    payload = json.loads(render(RESULT, Config(fail_on=None), "json"))
    assert payload["summary"]["failOn"] == "never"
    assert payload["summary"]["failing"] == 0


def test_json_is_empty_but_well_formed_for_a_clean_run():
    payload = json.loads(render(EMPTY, Config(), "json"))
    assert payload["findings"] == []
    assert payload["specs"] == ["examples/clean-spec.yaml"]


# ---------------------------------------------------------------------------
# sarif
# ---------------------------------------------------------------------------
def sarif(result=RESULT, config=None):
    return json.loads(render(result, config or Config(), "sarif"))


def test_sarif_declares_version_and_schema():
    payload = sarif()
    assert payload["version"] == "2.1.0"
    assert payload["$schema"].endswith("sarif-2.1.0.json")


def test_sarif_has_exactly_one_run_with_a_driver():
    payload = sarif()
    assert len(payload["runs"]) == 1
    driver = payload["runs"][0]["tool"]["driver"]
    assert driver["name"] == "geojson-openapi-lint"
    assert driver["informationUri"].startswith("https://")


def test_sarif_driver_lists_every_rule_with_a_help_uri():
    driver = sarif()["runs"][0]["tool"]["driver"]
    assert len(driver["rules"]) == 16
    for rule in driver["rules"]:
        assert rule["id"].startswith("GEO")
        assert rule["helpUri"].startswith("https://www.geospatial-api.com/")
        assert rule["defaultConfiguration"]["level"] in {"note", "warning", "error"}
        assert rule["shortDescription"]["text"]
        assert rule["fullDescription"]["text"]


def test_sarif_result_shape_matches_the_spec():
    result = sarif()["runs"][0]["results"][0]
    assert result["ruleId"] == "GEO003"
    assert result["level"] == "warning"
    assert result["message"]["text"]
    location = result["locations"][0]["physicalLocation"]
    assert location["artifactLocation"]["uri"] == "examples/bad-spec.yaml"
    assert location["region"]["startLine"] == 12


def test_sarif_rule_index_points_at_the_right_rule():
    payload = sarif()
    run = payload["runs"][0]
    index = run["results"][0]["ruleIndex"]
    assert run["tool"]["driver"]["rules"][index]["id"] == "GEO003"


def test_sarif_maps_info_severity_to_note():
    import dataclasses

    info_finding = dataclasses.replace(FINDING, severity=Severity.INFO)
    result = LintResult(findings=[info_finding], specs=["examples/bad-spec.yaml"])
    assert sarif(result)["runs"][0]["results"][0]["level"] == "note"


def test_sarif_levels_cover_every_severity():
    from geojson_openapi_lint.model import SARIF_LEVELS

    assert {SARIF_LEVELS[s] for s in Severity} == {"note", "warning", "error"}


def test_sarif_severity_override_is_reflected_in_the_driver():
    payload = sarif(config=Config(severity={"GEO003": Severity.ERROR}))
    rules = {rule["id"]: rule for rule in payload["runs"][0]["tool"]["driver"]["rules"]}
    assert rules["GEO003"]["defaultConfiguration"]["level"] == "error"


def test_sarif_marks_a_failed_invocation_when_a_spec_could_not_be_parsed():
    result = LintResult(findings=[], specs=["broken.yaml"], errors=["broken.yaml: bad"])
    invocation = sarif(result)["runs"][0]["invocations"][0]
    assert invocation["executionSuccessful"] is False
    assert invocation["toolExecutionNotifications"][0]["message"]["text"]


def test_sarif_lists_artifacts():
    payload = sarif()
    assert payload["runs"][0]["artifacts"] == [{"location": {"uri": "examples/bad-spec.yaml"}}]


# ---------------------------------------------------------------------------
# github
# ---------------------------------------------------------------------------
def test_github_emits_a_workflow_command_per_finding():
    lines = render(RESULT, Config(), "github").strip().splitlines()
    assert lines[0].startswith("::warning file=examples/bad-spec.yaml,line=12,title=GEO003")


def test_github_escapes_reserved_characters_in_properties():
    import dataclasses

    finding = dataclasses.replace(FINDING, location="paths./a:b,c.get")
    out = render(LintResult(findings=[finding], specs=["x.yaml"]), Config(), "github")
    title = out.splitlines()[0].split("title=", 1)[1].split("::", 1)[0]
    assert "%3A" in title and "%2C" in title


def test_github_ends_with_a_summary_notice():
    lines = render(RESULT, Config(), "github").strip().splitlines()
    assert lines[-1].startswith("::notice title=geojson-openapi-lint::Checked 1 spec(s)")


def test_github_reports_parse_errors_as_errors():
    result = LintResult(findings=[], specs=["broken.yaml"], errors=["broken.yaml: bad"])
    assert render(result, Config(), "github").startswith("::error title=geojson-openapi-lint::")


def test_github_newlines_in_messages_are_escaped():
    finding = Finding(
        rule_id="GEO001",
        severity=Severity.ERROR,
        location="paths./x.get",
        message="line one\nline two",
        remediation="fix it",
        docs_url="https://www.geospatial-api.com/",
        spec_path="x.yaml",
        line=1,
    )
    out = render(LintResult(findings=[finding], specs=["x.yaml"]), Config(), "github")
    assert "%0A" in out
    assert "line one\nline two" not in out


# ---------------------------------------------------------------------------
# formats over the real examples
# ---------------------------------------------------------------------------
def test_every_format_renders_the_example_specs(bad_spec_path, clean_spec_path):
    result = lint_paths([str(bad_spec_path), str(clean_spec_path)])
    for fmt in FORMAT_CHOICES:
        output = render(result, Config(), fmt)
        assert output.strip()
        if fmt in {"json", "sarif"}:
            json.loads(output)
