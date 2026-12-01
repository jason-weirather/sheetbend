"""Public suite/report/CLI contracts, independent of optional inference packages."""

from copy import deepcopy
import builtins
import json

from click.testing import CliRunner
from jsonschema import Draft202012Validator
import pytest

from sheetbend import Dashboard, Registry
from sheetbend.check_result import CheckResult
from sheetbend.cli import main
from sheetbend.config import load_schema
from sheetbend.source import Source

PRIMITIVES = ("predicate", "choice", "score", "rank", "extract", "compose")


def _config_file(tmp_path, *, scope="local"):
    path = tmp_path / "config.toml"
    path.write_text(f'''schema_version = 2
[sources.test]
protocol = "openai-compatible"
base_url = "http://127.0.0.1:8000/v1"
default_model = "test-model"
scope = "{scope}"
auth = {{type = "none"}}
[sources.test.models.test-model.reasoning]
control = "fixed-off"
''')
    return path


def _fake_check(seen, *, failure=None):
    def check(self, *, test="models", model=None, reasoning=None, implementation=None):
        seen.append((test, model, reasoning, implementation))
        return CheckResult(
            self.name, model or self.default_model, test, test != failure,
            0.01, "Synthetic test observation.", 123.0, False,
            implementation=implementation or "json_schema",
        )
    return check


def test_suite_keeps_every_result_and_does_not_change_declarations(config, monkeypatch):
    original = deepcopy(config)
    source = Registry.from_dict(config).source()
    seen = []
    monkeypatch.setattr(Source, "check", _fake_check(seen, failure="rank"))
    report = source.check_system_one(reasoning="off", implementation="json_schema")
    assert not report.ok
    assert [r.test for r in report.results] == list(PRIMITIVES)
    assert [r.test for r in report.results if not r.ok] == ["rank"]
    assert all(r.implementation == "json_schema" for r in report.results)
    assert all(row[2:] == ("off", "json_schema") for row in seen)
    Draft202012Validator(load_schema("check-report")).validate(report.to_dict())
    assert config == original


def test_suite_reasoning_goes_only_to_selected_chat_implementation(config, monkeypatch):
    config["sources"]["local"]["models"]["test-model"]["capabilities"] = {
        "system_one": True,
    }
    source = Registry.from_dict(config).source()
    seen = []
    monkeypatch.setattr(Source, "check", _fake_check(seen))
    source.check_system_one(reasoning="off")
    assert [row[0] for row in seen] == list(PRIMITIVES)
    assert [row[2] for row in seen] == [None, None, None, "off", "off", "off"]


def test_native_only_suite_does_not_require_optional_chat_packages(config, endpoint, monkeypatch):
    config["sources"]["local"]["base_url"] = endpoint["base_url"]
    config["sources"]["local"]["models"]["test-model"]["capabilities"] = {
        "chat": False, "system_one": True,
    }
    source = Registry.from_dict(config).source()
    original_import = builtins.__import__
    attempted = []

    def reject_chat_packages(name, *args, **kwargs):
        if name.split(".", 1)[0] in {"llm", "openai"}:
            attempted.append(name)
            raise ImportError("Optional chat packages deliberately unavailable.")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", reject_chat_packages)
    report = source.check_system_one()
    assert [row.ok for row in report.results] == [True, True, True, False, False, False]
    assert attempted == []
    assert len(endpoint["requests"]) == 3
    assert all(row["path"] == "/v1/systemone" for row in endpoint["requests"])


@pytest.mark.parametrize("args", [
    ["--suite", "system_one", "--all"],
    ["--suite", "system_one", "--test", "predicate"],
    ["--suite", "system_one", "--test", "models"],
    ["--implementation", "native"],
    ["--test", "text", "--implementation", "json_schema"],
    ["--all", "--implementation", "native"],
])
def test_cli_rejects_ambiguous_or_inapplicable_primitive_options(args):
    result = CliRunner().invoke(main, ["check", "local", *args])
    assert result.exit_code == 2, result.output


def test_cli_suite_failure_exit_preserves_complete_json_report(tmp_path, monkeypatch):
    path = _config_file(tmp_path)
    seen = []
    monkeypatch.setattr(Source, "check", _fake_check(seen, failure="compose"))
    result = CliRunner().invoke(main, [
        "--config-path", str(path), "check", "test", "--suite", "system_one",
        "--implementation", "json_schema", "--reasoning", "off", "--json",
    ])
    assert result.exit_code == 1, result.output
    report = json.loads(result.output)
    Draft202012Validator(load_schema("check-report")).validate(report)
    assert not report["ok"]
    assert [row["test"] for row in report["results"]] == list(PRIMITIVES)
    assert all(row["implementation"] == "json_schema" for row in report["results"])
    assert len(seen) == 6


def test_cli_primitive_external_boundary_is_checked_before_testing(tmp_path, monkeypatch):
    path = _config_file(tmp_path, scope="external")
    seen = []
    monkeypatch.setattr(Source, "check", _fake_check(seen))
    args = ["--config-path", str(path), "check", "test", "--test", "predicate", "--json"]
    blocked = CliRunner().invoke(main, args)
    assert blocked.exit_code == 1
    assert seen == []
    allowed = CliRunner().invoke(main, [*args, "--allow-external"])
    assert allowed.exit_code == 0, allowed.output
    assert json.loads(allowed.output)["test"] == "predicate"
    assert len(seen) == 1


def test_dashboard_suite_retains_per_primitive_observations_without_reruns(config, monkeypatch):
    seen = []
    monkeypatch.setattr(Source, "check", _fake_check(seen, failure="extract"))
    monkeypatch.setattr(Source, "list_models", lambda self, **kwargs: [self.default_model])
    dashboard = Dashboard(Registry.from_dict(config))
    before = dashboard.snapshot()
    assert all(row["inference_results"] == [] for row in before["models"])
    report = dashboard.test_system_one("local", implementation="json_schema")
    assert not report.ok
    assert len(seen) == 6
    assert dashboard.probe()
    assert not dashboard.probe()
    first = dashboard.snapshot()
    second = dashboard.snapshot()
    assert len(seen) == 6
    Draft202012Validator(load_schema("dashboard")).validate(first)
    row = next(row for row in first["models"] if row["model"] == "test-model")
    again = next(row for row in second["models"] if row["model"] == "test-model")
    assert row["inference_status"] == "failed"
    assert row["inference_test"] == "system_one"
    assert [result["test"] for result in row["inference_results"]] == list(PRIMITIVES)
    assert again["inference_results"] == row["inference_results"]
    row["inference_results"].clear()
    assert dashboard.snapshot()["models"][0]["inference_results"]


@pytest.mark.parametrize("args", [
    ["--suite", "system_one"],
    ["--suite", "system_one", "--source", "local", "--test", "predicate"],
    ["--implementation", "json_schema"],
    ["--reasoning", "off"],
])
def test_dashboard_cli_requires_one_explicit_inference_selection(args):
    result = CliRunner().invoke(main, ["dashboard", *args])
    assert result.exit_code == 2, result.output


@pytest.mark.parametrize("failure,exit_code", [(None, 0), ("rank", 1)])
def test_dashboard_cli_suite_exports_complete_report_once(tmp_path, monkeypatch, failure, exit_code):
    path = _config_file(tmp_path)
    seen = []
    monkeypatch.setattr(Source, "check", _fake_check(seen, failure=failure))
    result = CliRunner().invoke(main, [
        "--config-path", str(path), "dashboard", "--source", "test",
        "--suite", "system_one", "--implementation", "json_schema", "--reasoning", "off",
        "--json",
    ])
    assert result.exit_code == exit_code, result.output
    snapshot = json.loads(result.output)
    Draft202012Validator(load_schema("dashboard")).validate(snapshot)
    assert [row["test"] for row in snapshot["models"][0]["inference_results"]] == list(PRIMITIVES)
    assert snapshot["models"][0]["inference_status"] == ("failed" if failure else "passed")
    assert len(seen) == 6
