"""Evaluation definitions reuse actual tasks and never become provider prompts."""

from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace

from click.testing import CliRunner
from jsonschema import Draft202012Validator
import pytest

from sheetbend import Registry
from sheetbend.cases import evaluate_task_response, load_case, validate_case
from sheetbend.cli import main
from sheetbend.config import load_schema
from sheetbend.errors import TaskResponseError, TaskValidationError
from sheetbend.source import Source
from sheetbend.tasks import load_task, validate_task


def case():
    return {
        "schema_version": 1,
        "task": {"schema_version": 1, "state": "A complete submission.", "questions": {
            "ready": {"type": "predicate", "instructions": "It is ready."},
            "grade": {"type": "score", "instructions": "Rate completeness.",
                      "criteria": ["Absent", "Partial", "Complete"]},
        }},
        "expected": {"ready": True, "grade": 2},
        "tolerances": {"grade": 0.25},
    }


def result(grade=1.8, ready=True):
    return {"schema_version": 1, "source": "local", "model": "test-model",
            "implementation": "json_schema", "answers": {
                "ready": {"type": "predicate", "value": ready},
                "grade": {"type": "score", "value": grade},
            }}


def test_tolerated_and_wrong_answers_return_separate_check_outcomes():
    passed = evaluate_task_response(case(), result())
    assert passed["ok"] is True
    assert passed["checks"] == {"ready": True, "grade": True}
    failed = evaluate_task_response(case(), result(grade=1.74))
    assert failed["ok"] is False
    assert failed["checks"] == {"ready": True, "grade": False}
    assert failed["result"] == result(grade=1.74)
    Draft202012Validator(load_schema("system-one-evaluation")).validate(failed)


def test_tolerance_boundary_is_inclusive_and_equality_is_default():
    assert evaluate_task_response(case(), result(grade=1.75))["ok"]
    exact = case()
    del exact["tolerances"]
    assert not evaluate_task_response(exact, result(grade=1.8))["ok"]
    assert evaluate_task_response(exact, result(grade=2.0))["ok"]


def test_json_equality_distinguishes_booleans_from_numbers_inside_extract():
    definition = {"schema_version": 1, "task": {
        "schema_version": 1, "state": "Return the provided data.", "questions": {
            "data": {"type": "extract", "instructions": "Extract data.", "schema": True}}},
        "expected": {"data": {"items": [True]}}}
    observation = {"schema_version": 1, "source": "local", "model": "test-model",
                   "implementation": "json_schema", "answers": {
                       "data": {"type": "extract", "value": {"items": [1]}}}}
    assert not evaluate_task_response(definition, observation)["ok"]
    observation["answers"]["data"]["value"] = {"items": [True]}
    assert evaluate_task_response(definition, observation)["ok"]


@pytest.mark.parametrize("field,value", [
    ("expected", {"ready": True}),
    ("expected", {"ready": True, "grade": 2, "extra": 1}),
    ("expected", {"ready": 1, "grade": 2}),
    ("expected", {"ready": True, "grade": 3}),
    ("tolerances", {"ready": 0.25}),
    ("tolerances", {"unknown": 0.25}),
    ("tolerances", {"grade": -0.1}),
    ("tolerances", {"grade": float("nan")}),
    ("tolerances", {"grade": True}),
    ("extra", "unexpected"),
])
def test_invalid_case_fails_before_inference(config, monkeypatch, field, value):
    source = Registry.from_dict(config).source()
    definition = case()
    definition[field] = value

    def forbidden(*args, **kwargs):
        pytest.fail("A malformed expected answer/rubric must not incur inference.")

    monkeypatch.setattr(source, "system_one", forbidden)
    with pytest.raises(TaskValidationError):
        source.evaluate_system_one(definition)


def test_invalid_response_raises_instead_of_becoming_a_semantic_mismatch():
    observation = result()
    observation["answers"]["ready"]["value"] = "true"
    with pytest.raises(TaskResponseError):
        evaluate_task_response(case(), observation)


def test_evaluation_does_not_send_expected_answers_or_tolerances(config, monkeypatch):
    config["sources"]["local"]["models"]["test-model"] = {
        "capabilities": {"json_schema": True}, "reasoning": {"control": "fixed-off"}}
    source = Registry.from_dict(config).source()
    definition = case()
    definition["task"]["questions"]["note"] = {
        "type": "extract", "instructions": "Extract the note.", "schema": {"type": "string"}}
    definition["expected"]["note"] = "EVALUATION_ONLY_NEVER_SEND_THIS"
    original = deepcopy(definition)
    prompts = []

    @contextmanager
    def connect(*args, **kwargs):
        def prompt(text, **options):
            prompts.append(text)
            return SimpleNamespace(text=lambda: '{"ready":true,"grade":2,"note":"observed"}')
        yield SimpleNamespace(prompt=prompt)

    monkeypatch.setattr(source, "_connect", connect)
    report = source.evaluate_system_one(definition, reasoning="off")
    assert report["ok"] is False and report["checks"]["note"] is False
    assert len(prompts) == 1 and "EVALUATION_ONLY_NEVER_SEND_THIS" not in prompts[0]
    serialized = json.loads(prompts[0].split("\n\nTASK:\n", 1)[1])
    assert serialized == definition["task"]
    assert definition == original


def test_json_files_and_packaged_schema_examples_are_valid():
    root = Path(__file__).parents[1]
    paths = sorted((root / "examples" / "system-one").glob("*.json"))
    assert paths, "The public API must ship executable task examples."
    for path in paths:
        definition = json.loads(path.read_text())
        if "task" in definition:
            assert load_case(path) == validate_case(definition)
            schema_name = "system-one-case"
        else:
            assert load_task(path) == validate_task(definition)
            schema_name = "system-one-task"
        Draft202012Validator(load_schema(schema_name)).validate(definition)
    for name in ("system-one-task", "system-one-result", "system-one-case", "system-one-evaluation"):
        schema = load_schema(name)
        Draft202012Validator.check_schema(schema)
        for example in schema.get("examples", []):
            Draft202012Validator(schema).validate(example)


@pytest.mark.parametrize("standalone_name,container_name,embedded_name", [
    ("system-one-task", "system-one-case", "task"),
    ("system-one-result", "system-one-evaluation", "result"),
])
def test_embedded_schemas_match_their_standalone_contracts(
    standalone_name, container_name, embedded_name,
):
    standalone = load_schema(standalone_name)
    container = load_schema(container_name)
    embedded = container["$defs"][embedded_name]
    expected = {key: value for key, value in standalone.items()
                if key not in {"$schema", "$id", "$defs"}}
    assert embedded == expected
    # Local references resolve against the container root, so every referenced
    # definition must be copied there unchanged as well as the envelope above.
    assert {key: value for key, value in container["$defs"].items()
            if key != embedded_name} == standalone["$defs"]


def _files(tmp_path, *, scope="local"):
    config = tmp_path / "config.toml"
    config.write_text(f'''schema_version = 2
[sources.test]
protocol = "openai-compatible"
base_url = "http://127.0.0.1:8000/v1"
scope = "{scope}"
default_model = "test-model"
auth = {{type = "none"}}
[sources.test.models.test-model]
capabilities = {{chat = true, json_schema = true}}
''')
    task_path, case_path = tmp_path / "task.json", tmp_path / "case.json"
    task_path.write_text(json.dumps(case()["task"]))
    case_path.write_text(json.dumps(case()))
    return config, task_path, case_path


def test_cli_task_invocation_outputs_versioned_json(tmp_path, monkeypatch):
    config, task_path, _ = _files(tmp_path)
    seen = []

    def invoke(self, definition, **kwargs):
        seen.append((definition, kwargs))
        return result()

    monkeypatch.setattr(Source, "system_one", invoke)
    command = ["--config-path", str(config), "system-one", "test", "--task-file", str(task_path),
               "--implementation", "json_schema", "--reasoning", "off"]
    invoked = CliRunner().invoke(main, command)
    assert invoked.exit_code == 0, invoked.output
    assert json.loads(invoked.output) == result()
    assert seen[0][0] == case()["task"]
    assert seen[0][1]["implementation"] == "json_schema"
    assert seen[0][1]["reasoning"] == "off"


@pytest.mark.parametrize("grade,exit_code", [(1.8, 0), (1.0, 1)])
def test_cli_case_retains_json_for_failed_evaluation(tmp_path, monkeypatch, grade, exit_code):
    config, _, case_path = _files(tmp_path)
    monkeypatch.setattr(Source, "system_one", lambda *a, **k: result(grade=grade))
    invoked = CliRunner().invoke(main, ["--config-path", str(config), "evaluate", "test",
                                      "--case-file", str(case_path)])
    assert invoked.exit_code == exit_code, invoked.output
    report = json.loads(invoked.output)
    assert report["ok"] is (exit_code == 0)
    Draft202012Validator(load_schema("system-one-evaluation")).validate(report)


def test_cli_arbitrary_task_obeys_external_scope_boundary(tmp_path, monkeypatch):
    config, task_path, _ = _files(tmp_path, scope="external")
    calls = []

    def invoke(*args, **kwargs):
        calls.append(True)
        return result()

    monkeypatch.setattr(Source, "system_one", invoke)
    command = ["--config-path", str(config), "system-one", "test", "--task-file", str(task_path)]
    blocked = CliRunner().invoke(main, command)
    assert blocked.exit_code == 1 and calls == []
    accepted = CliRunner().invoke(main, [*command, "--allow-external"])
    assert accepted.exit_code == 0, accepted.output
    assert calls == [True]


def test_shipped_python_example_loads_task_relative_to_script(
    config, tmp_path, monkeypatch, capsys,
):
    script = Path(__file__).parents[1] / "examples" / "system-one-program.py"
    namespace = runpy.run_path(str(script))
    registry = Registry.from_dict(config)
    calls = []
    monkeypatch.setattr(Registry, "from_file", classmethod(lambda cls, path=None: registry))

    def invoke(self, definition, **kwargs):
        calls.append((definition, kwargs))
        return result()

    monkeypatch.setattr(Source, "system_one", invoke)
    monkeypatch.setattr(sys, "argv", [str(script), "--source", "local"])
    monkeypatch.chdir(tmp_path)
    assert namespace["main"]() == 0
    assert json.loads(capsys.readouterr().out) == result()
    assert {q["type"] for q in calls[0][0]["questions"].values()} == {
        "predicate", "choice", "score", "rank", "extract", "compose",
    }
    assert calls[0][1]["application"] == "system-one-example"
