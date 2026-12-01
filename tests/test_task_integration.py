"""Portable tasks over real LLM/OpenAI and HTTPX clients against loopback servers."""

from copy import deepcopy
import json

from jsonschema import Draft202012Validator
import pytest

from sheetbend import Registry, Runtime
from sheetbend.config import load_schema
from sheetbend.errors import TaskResponseError, TaskValidationError

pytest.importorskip("llm", reason="Optional LLM extra is not installed")


def _source(config, endpoint, *, native=False):
    source = config["sources"]["local"]
    source["base_url"] = endpoint["base_url"]
    source["models"]["test-model"] = {
        "capabilities": {"chat": True, "json_schema": True, "system_one": native},
        "reasoning": {"control": "chat_template_kwargs"},
    }
    return Registry.from_dict(config).source()


def _task():
    return {"schema_version": 1, "state": {"private": "TASK_CONTENT_DO_NOT_LOG"}, "questions": {
        "p": {"type": "predicate", "instructions": "The condition is true."},
        "c": {"type": "choice", "instructions": "Choose the matching label.", "criteria": ["A", "B"]},
        "s": {"type": "score", "instructions": "Rate the condition.", "criteria": ["Low", "High"]},
        "r": {"type": "rank", "instructions": "Rank the two labels.", "criteria": ["A", "B"]},
        "e": {"type": "extract", "instructions": "Extract text.", "schema": {"type": "string"}},
        "g": {"type": "compose", "instructions": "Create an array.",
              "schema": {"type": "array", "items": {"type": "integer"}}},
    }}


VALUES = {"p": True, "c": "A", "s": 0.75, "r": ["A", "B"], "e": "text", "g": [1, 2]}


def test_all_six_tasks_share_one_chat_request_and_existing_runtime(config, endpoint):
    source = _source(config, endpoint, native=True)
    endpoint["content"] = json.dumps(VALUES)
    definition = _task()
    original = deepcopy(definition)
    output = source.system_one(definition, reasoning="off", application="any", tool="classify-input")
    assert {k: v["value"] for k, v in output["answers"].items()} == VALUES
    assert output["implementation"] == "json_schema"
    assert definition == original
    assert len(endpoint["requests"]) == 1
    request = endpoint["requests"][0]
    assert request["path"] == "/v1/chat/completions"
    assert request["body"]["response_format"]["type"] == "json_schema"
    assert request["body"]["chat_template_kwargs"] == {"enable_thinking": False}
    assert request["body"]["stream"] is False
    assert "tools" not in request["body"]
    Draft202012Validator(load_schema("system-one-result")).validate(output)
    activity = Runtime().snapshot()["requests"]
    assert len(activity) == 1
    assert activity[0]["application"] == "any" and activity[0]["tool"] == "classify-input"
    assert "TASK_CONTENT_DO_NOT_LOG" not in json.dumps(activity)


def test_native_task_uses_original_wire_and_retains_real_probability_data(config, endpoint):
    source = _source(config, endpoint, native=True)
    definition = _task()
    definition["questions"] = {key: value for key, value in definition["questions"].items()
                               if key in {"p", "c", "s"}}
    endpoint["native_content"] = {"answers": {
        "p": {"type": "noul", "noul": 0.8},
        "c": {"type": "choice", "choice": "A", "probabilities": {"A": 0.7, "B": 0.3}},
        "s": {"type": "score", "score": 0.75, "probabilities": {"0": 0.25, "1": 0.75}},
    }}
    output = source.system_one(definition)
    assert output["implementation"] == "native"
    assert output["answers"]["p"]["value"] is True
    assert output["answers"]["s"]["value"] == 0.75
    assert output["answers"]["c"]["native"]["probabilities"] == {"A": 0.7, "B": 0.3}
    assert len(endpoint["requests"]) == 1
    body = endpoint["requests"][0]["body"]
    assert set(body) == {"model", "state", "questions"}
    assert body["questions"]["p"]["type"] == "noul"
    assert "schema_version" not in body and "reasoning" not in body
    Draft202012Validator(load_schema("system-one-result")).validate(output)


def test_native_invalid_response_never_falls_back_to_chat(config, endpoint):
    source = _source(config, endpoint, native=True)
    definition = {"schema_version": 1, "state": "s", "questions": {
        "p": {"type": "predicate", "instructions": "It is true."}}}
    endpoint["invalid_native"] = True
    with pytest.raises(TaskResponseError):
        source.system_one(definition)
    assert len(endpoint["requests"]) == 1
    assert endpoint["requests"][0]["path"] == "/v1/systemone"


def test_schema_valid_answer_can_fail_evaluation_without_leaking_expected_value(config, endpoint):
    source = _source(config, endpoint)
    endpoint["content"] = json.dumps(VALUES)
    definition = {"schema_version": 1, "task": _task(), "expected": deepcopy(VALUES)}
    definition["expected"]["e"] = "EXPECTED_SECRET_NOT_A_PROMPT"
    output = source.evaluate_system_one(definition)
    assert not output["ok"]
    assert output["checks"]["e"] is False
    assert all(v for k, v in output["checks"].items() if k != "e")
    assert "EXPECTED_SECRET_NOT_A_PROMPT" not in json.dumps(endpoint["requests"])
    Draft202012Validator(load_schema("system-one-evaluation")).validate(output)


def test_entire_task_is_validated_before_first_request(config, endpoint):
    source = _source(config, endpoint)
    definition = _task()
    definition["questions"]["last_invalid"] = {
        "type": "extract", "instructions": "Extract.",
        "schema": {"$ref": "https://example.invalid/forbidden.json"},
    }
    with pytest.raises(TaskValidationError):
        source.system_one(definition)
    assert endpoint["requests"] == []


def test_provider_failure_is_redacted_and_not_retried(config, endpoint):
    source = _source(config, endpoint)
    endpoint["status"] = 429
    with pytest.raises(TaskResponseError) as caught:
        source.system_one(_task())
    assert "429" in str(caught.value)
    assert "DO_NOT_PRINT_PROVIDER_BODY" not in str(caught.value)
    assert len(endpoint["requests"]) == 1
