"""Known-answer primitive diagnostics; HTTP transport is tested separately."""

from contextlib import contextmanager
from copy import deepcopy
import json
from types import SimpleNamespace

from jsonschema import Draft202012Validator
import pytest

from sheetbend import Registry
from sheetbend.errors import ProbeError, SelectionError
from sheetbend.system_one import PRIMITIVES, probe_primitive, select_implementation
from sheetbend.wire import validate_answers


JSON_ANSWERS = {
    "predicate": {"ready": True, "archived": False},
    "choice": {"listing": "read", "removal": "delete"},
    "score": {"complete": 2, "empty": 0},
    "rank": {"order": ["B", "A", "C"]},
    "extract": {"record": {"person": {"name": "Nora Velez", "email": None}, "files": ["alpha.csv", "beta.csv"]}},
    "compose": {"plan": {"steps": [{"tool": "sort", "arguments": []}, {"tool": "uniq", "arguments": ["-d"]}]}},
}
WRONG_ANSWERS = {
    "predicate": {"ready": False, "archived": False},
    "choice": {"listing": "write", "removal": "delete"},
    "score": {"complete": 0, "empty": 2},
    "rank": {"order": ["A", "B", "C"]},
    "extract": {"record": {"person": {"name": "Nora Velez", "email": "invented@example.invalid"},
                           "files": ["alpha.csv", "beta.csv"]}},
    "compose": {"plan": {"steps": [{"tool": "uniq", "arguments": ["-d"]}, {"tool": "sort", "arguments": []}]}},
}
NATIVE_ANSWERS = {
    "predicate": {"answers": {
        "ready": {"type": "noul", "noul": 0.9},
        "archived": {"type": "noul", "noul": 0.1},
    }},
    "choice": {"answers": {
        "listing": {"type": "choice", "choice": "read",
                    "probabilities": {"read": 0.9, "write": 0.05, "delete": 0.05}},
        "removal": {"type": "choice", "choice": "delete",
                    "probabilities": {"read": 0.05, "write": 0.05, "delete": 0.9}},
    }},
    "score": {"answers": {
        "complete": {"type": "score", "score": 1.9,
                     "probabilities": {"0": 0.025, "1": 0.05, "2": 0.925}},
        "empty": {"type": "score", "score": 0.1,
                  "probabilities": {"0": 0.925, "1": 0.05, "2": 0.025}},
    }},
}


def _json_connection(monkeypatch, source, text):
    observed = []

    @contextmanager
    def connect(model, **kwargs):
        def prompt(value, **options):
            observed.append({"model": model, "connection": kwargs,
                             "prompt": value, "options": options})
            return SimpleNamespace(text=lambda: text)
        yield SimpleNamespace(prompt=prompt)

    monkeypatch.setattr(source, "_connect", connect)
    return observed


@pytest.mark.parametrize("primitive", PRIMITIVES)
def test_json_primitive_has_known_answer_and_preserves_declarations(config, monkeypatch, primitive):
    config["sources"]["local"]["models"]["test-model"]["reasoning"] = {"control": "fixed-off"}
    source = Registry.from_dict(config).source()
    before = source.to_dict()
    observed = _json_connection(monkeypatch, source, json.dumps(JSON_ANSWERS[primitive]))
    probe_primitive(source, model="test-model", test=primitive,
                    implementation="json_schema", reasoning="off")
    assert len(observed) == 1
    request = observed[0]
    assert request["model"] == "test-model"
    assert request["connection"] == {
        "probe": True, "probe_capability": "json_schema", "reasoning": "off",
        "application": "sheetbend", "tool": f"check:{primitive}",
    }
    assert request["options"]["stream"] is False
    assert set(request["options"]) == {"schema", "stream"}
    Draft202012Validator.check_schema(request["options"]["schema"])
    assert source.to_dict() == before


@pytest.mark.parametrize("primitive", PRIMITIVES)
def test_valid_schema_does_not_imply_correct_answer(config, monkeypatch, primitive):
    source = Registry.from_dict(config).source()
    observed = _json_connection(monkeypatch, source, json.dumps(WRONG_ANSWERS[primitive]))
    with pytest.raises(ProbeError, match="did not answer the synthetic task correctly"):
        probe_primitive(source, model="test-model", test=primitive, implementation="json_schema")
    # The schema permits the wrong answer: correctness is assessed separately.
    assert Draft202012Validator(observed[0]["options"]["schema"]).is_valid(WRONG_ANSWERS[primitive])


@pytest.mark.parametrize("text", [
    "not JSON", "[]", "null", '{"ready":true,"archived":false} trailing',
    '{"ready":true,"archived":false,"ready":false}',
    '{"ready":NaN,"archived":false}', '{"ready":1e999,"archived":false}',
    '{"ready":true,"archived":false,"extra":1}',
    '{"ready":1,"archived":false}', '{"ready":"true","archived":false}',
])
def test_primitive_rejects_malformed_ambiguous_or_invalid_json(config, monkeypatch, text):
    source = Registry.from_dict(config).source()
    _json_connection(monkeypatch, source, text)
    with pytest.raises(ProbeError):
        probe_primitive(source, model="test-model", test="predicate", implementation="json_schema")


@pytest.mark.parametrize("primitive, answer", [
    ("rank", {"order": ["B", "A", "A"]}),
    ("rank", {"order": ["B", "A"]}),
    ("rank", {"order": ["B", "A", "D"]}),
    ("extract", {"record": {"person": {"name": "Nora Velez"}, "files": ["alpha.csv", "beta.csv"]}}),
    ("compose", {"plan": {"steps": [{"tool": "shell", "arguments": ["rm", "file"]}]}}),
])
def test_primitive_rejects_invalid_structures(config, monkeypatch, primitive, answer):
    source = Registry.from_dict(config).source()
    _json_connection(monkeypatch, source, json.dumps(answer))
    with pytest.raises(ProbeError):
        probe_primitive(source, model="test-model", test=primitive, implementation="json_schema")


@pytest.mark.parametrize("native", [False, True])
def test_selection_uses_declarations_and_allows_explicit_override(config, native):
    config["sources"]["local"]["models"]["test-model"]["capabilities"] = {"system_one": native}
    source = Registry.from_dict(config).source()
    for primitive in PRIMITIVES:
        expected = "native" if native and primitive in {"predicate", "choice", "score"} else "json_schema"
        assert select_implementation(source, model="test-model", test=primitive) == expected
        for override in ("native", "json_schema"):
            assert select_implementation(source, model="test-model", test=primitive,
                                         implementation=override) == override
    # An unconfigured model must not inherit the default model's native declaration.
    assert select_implementation(source, model="unknown-model", test="predicate") == "json_schema"


@pytest.mark.parametrize("primitive", ["predicate", "choice", "score"])
def test_native_probes_use_paired_questions_and_keep_wire_types(config, monkeypatch, primitive):
    source = Registry.from_dict(config).source()
    calls = []

    def decide(state, questions, **kwargs):
        calls.append((state, questions, kwargs))
        result = deepcopy(NATIVE_ANSWERS[primitive])
        validate_answers({"questions": questions}, result)
        return result

    monkeypatch.setattr(source, "decide", decide)
    probe_primitive(source, model="test-model", test=primitive, implementation="native")
    assert len(calls) == 1
    state, questions, options = calls[0]
    assert isinstance(state, str) and state
    assert len(questions) == 2
    assert {question["type"] for question in questions.values()} == {
        "noul" if primitive == "predicate" else primitive,
    }
    assert options == {"model": "test-model", "application": "sheetbend",
                       "tool": f"check:{primitive}", "_probe": True}


@pytest.mark.parametrize("primitive, question, field, wrong_value", [
    ("predicate", "ready", "noul", 0.5),
    ("predicate", "archived", "noul", 0.5),
    ("choice", "listing", "choice", "delete"),
    ("score", "complete", "score", 1.74),
    ("score", "empty", "score", 0.26),
])
def test_native_structurally_valid_wrong_answers_fail(
    config, monkeypatch, primitive, question, field, wrong_value,
):
    source = Registry.from_dict(config).source()

    def decide(state, questions, **kwargs):
        result = deepcopy(NATIVE_ANSWERS[primitive])
        result["answers"][question][field] = wrong_value
        validate_answers({"questions": questions}, result)
        return result

    monkeypatch.setattr(source, "decide", decide)
    with pytest.raises(ProbeError):
        probe_primitive(source, model="test-model", test=primitive, implementation="native")


@pytest.mark.parametrize("primitive, implementation, reasoning, chat", [
    ("rank", "native", None, True),
    ("extract", "native", None, True),
    ("compose", "native", None, True),
    ("predicate", "native", "off", True),
    ("predicate", "json_schema", None, False),
])
def test_unsupported_primitive_routes_fail_before_io(
    config, monkeypatch, primitive, implementation, reasoning, chat,
):
    config["sources"]["local"]["models"]["test-model"]["capabilities"] = {"chat": chat}
    source = Registry.from_dict(config).source()

    def forbidden(*args, **kwargs):
        pytest.fail("Unsupported primitive must fail before credentials, connection, or native IO.")

    monkeypatch.setattr(source, "resolve_auth", forbidden)
    monkeypatch.setattr(source, "_connect", forbidden)
    monkeypatch.setattr(source, "decide", forbidden)
    with pytest.raises(SelectionError):
        probe_primitive(source, model="test-model", test=primitive,
                        implementation=implementation, reasoning=reasoning)


def test_failed_generation_is_redacted_and_not_retried(config, monkeypatch):
    source = Registry.from_dict(config).source()
    calls = []

    @contextmanager
    def connect(*args, **kwargs):
        def prompt(*args, **kwargs):
            calls.append(True)
            raise RuntimeError("DO_NOT_PRINT_PROVIDER_BODY")
        yield SimpleNamespace(prompt=prompt)

    monkeypatch.setattr(source, "_connect", connect)
    with pytest.raises(ProbeError, match="response details withheld") as caught:
        probe_primitive(source, model="test-model", test="predicate", implementation="json_schema")
    assert "DO_NOT_PRINT_PROVIDER_BODY" not in str(caught.value)
    assert len(calls) == 1


@pytest.mark.parametrize("primitive, implementation", [("unknown", None), ("predicate", "auto")])
def test_unknown_primitive_or_implementation_is_not_coerced(config, primitive, implementation):
    source = Registry.from_dict(config).source()
    with pytest.raises(ValueError):
        select_implementation(source, model="test-model", test=primitive, implementation=implementation)
