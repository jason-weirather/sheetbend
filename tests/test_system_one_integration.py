"""Primitive probes using the real LLM/OpenAI adapters and loopback HTTP."""

from copy import deepcopy
import json

from jsonschema import Draft202012Validator
import pytest

from sheetbend import Dashboard, Registry, Runtime
from sheetbend.config import load_schema

pytest.importorskip("llm", reason="Optional LLM extra is not installed")

PRIMITIVES = ("predicate", "choice", "score", "rank", "extract", "compose")


def _source(config, endpoint, *, native=False):
    definition = config["sources"]["local"]
    definition["base_url"] = endpoint["base_url"]
    definition["models"]["test-model"]["reasoning"] = {"control": "chat_template_kwargs"}
    definition["models"]["test-model"]["capabilities"] = {"system_one": native}
    return Registry.from_dict(config).source()


def test_json_primitive_suite_uses_schema_reasoning_and_content_free_telemetry(config, endpoint):
    source = _source(config, endpoint)
    original = source.to_dict()
    report = source.check_system_one(reasoning="off")
    assert report.ok, str(report)
    assert [row.test for row in report.results] == list(PRIMITIVES)
    assert all(row.implementation == "json_schema" for row in report.results)
    assert all(row.declared is False for row in report.results)
    Draft202012Validator(load_schema("check-report")).validate(report.to_dict())
    assert source.to_dict() == original
    assert len(endpoint["requests"]) == 6
    for request in endpoint["requests"]:
        assert request["path"] == "/v1/chat/completions"
        assert request["body"]["response_format"]["type"] == "json_schema"
        assert request["body"]["chat_template_kwargs"] == {"enable_thinking": False}
        assert request["body"]["stream"] is False
        assert "tools" not in request["body"]
    activity = Runtime().snapshot()["requests"]
    assert len(activity) == 6
    assert {row["tool"] for row in activity} == {f"check:{test}" for test in PRIMITIVES}
    assert all(row["application"] == "sheetbend" and row["state"] == "done" for row in activity)
    assert "Nora" not in json.dumps(activity)


@pytest.mark.parametrize("primitive,wrong", [
    ("predicate", {"ready": True, "archived": True}),
    ("choice", {"listing": "read", "removal": "write"}),
    ("score", {"complete": 0, "empty": 2}),
    ("rank", {"order": ["A", "B", "C"]}),
    ("extract", {"record": {"person": {"name": "Nora Velez", "email": "invented@example.test"},
                            "files": ["alpha.csv", "beta.csv"]}}),
    ("compose", {"plan": {"steps": [{"tool": "uniq", "arguments": ["-d"]},
                                    {"tool": "sort", "arguments": []}]}}),
])
def test_schema_valid_wrong_answers_fail_once_without_changing_transport(config, endpoint, primitive, wrong):
    source = _source(config, endpoint, native=True)
    endpoint["content"] = json.dumps(wrong)
    result = source.check(test=primitive, implementation="json_schema")
    assert not result.ok
    assert result.implementation == "json_schema"
    assert len(endpoint["requests"]) == 1
    request = endpoint["requests"][0]
    assert request["path"] == "/v1/chat/completions"
    schema = request["body"]["response_format"]["json_schema"]["schema"]
    Draft202012Validator(schema).validate(wrong)
    assert "invented@example.test" not in result.message


def test_mixed_suite_uses_native_decisions_and_json_for_other_primitives(config, endpoint):
    source = _source(config, endpoint, native=True)
    report = source.check_system_one(reasoning="off")
    assert report.ok, str(report)
    assert [row.implementation for row in report.results] == ["native"] * 3 + ["json_schema"] * 3
    requests = endpoint["requests"]
    assert len(requests) == 6
    assert [row["path"] for row in requests] == ["/v1/systemone"] * 3 + ["/v1/chat/completions"] * 3
    assert all(set(row["body"]) == {"model", "state", "questions"} for row in requests[:3])
    assert all(row["body"]["chat_template_kwargs"] == {"enable_thinking": False} for row in requests[3:])
    assert {q["type"] for q in requests[0]["body"]["questions"].values()} == {"noul"}


def test_native_only_suite_reports_unsupported_primitives_without_chat_requests(config, endpoint):
    config["sources"]["local"]["base_url"] = endpoint["base_url"]
    config["sources"]["local"]["models"]["test-model"]["capabilities"] = {
        "chat": False, "system_one": True,
    }
    source = Registry.from_dict(config).source()
    report = source.check_system_one()
    assert not report.ok
    assert [row.ok for row in report.results] == [True, True, True, False, False, False]
    assert len(endpoint["requests"]) == 3
    assert all(row["path"] == "/v1/systemone" for row in endpoint["requests"])
    Draft202012Validator(load_schema("check-report")).validate(report.to_dict())


def test_native_failure_is_not_retried_as_chat(config, endpoint):
    source = _source(config, endpoint, native=True)
    endpoint["invalid_native"] = True
    result = source.check(test="predicate")
    assert not result.ok
    assert result.implementation == "native"
    assert len(endpoint["requests"]) == 1
    assert endpoint["requests"][0]["path"] == "/v1/systemone"


def test_explicit_undeclared_native_probe_does_not_change_config(config, endpoint):
    source = _source(config, endpoint)
    original = source.to_dict()
    result = source.check(test="predicate", implementation="native")
    assert result.ok, result.message
    assert result.declared is False
    assert result.implementation == "native"
    assert source.to_dict() == original
    assert endpoint["requests"][0]["path"] == "/v1/systemone"


def test_unconfigured_model_uses_own_defaults_for_primitive(config, endpoint):
    source = _source(config, endpoint, native=True)
    result = source.check(test="predicate", model="new-model")
    assert result.ok, result.message
    assert result.implementation == "json_schema"
    assert result.declared is None
    assert endpoint["requests"][0]["body"]["model"] == "new-model"
    assert "new-model" not in source.model_names


def test_primitive_provider_errors_are_redacted_and_not_retried(config, endpoint):
    source = _source(config, endpoint)
    endpoint["status"] = 429
    result = source.check(test="extract")
    assert not result.ok
    assert "429" in result.message
    assert "DO_NOT_PRINT_PROVIDER_BODY" not in result.message
    assert len(endpoint["requests"]) == 1


def test_real_dashboard_suite_is_once_only_and_retains_individual_checks(config, endpoint):
    _source(config, endpoint)
    dashboard = Dashboard(Registry.from_dict(deepcopy(config)))
    report = dashboard.test_system_one("local", reasoning="off")
    assert report.ok, str(report)
    assert dashboard.probe()
    assert not dashboard.probe()
    for _ in range(3):
        snapshot = dashboard.snapshot()
        Draft202012Validator(load_schema("dashboard")).validate(snapshot)
    requests = endpoint["requests"]
    assert len([row for row in requests if row["body"] is not None]) == 6
    assert len([row for row in requests if row["body"] is None]) == 1
    row = next(row for row in snapshot["models"] if row["model"] == "test-model")
    assert row["inference_status"] == "passed"
    assert [result["test"] for result in row["inference_results"]] == list(PRIMITIVES)
