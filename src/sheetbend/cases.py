"""Portable, deterministic evaluation cases for the System One task interface.

Expected values remain local. This module neither prompts a judge model nor
executes code from a case, and it does not persist task/answer contents.
"""

from collections.abc import Mapping
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from jsonschema import Draft202012Validator

from .config import load_schema
from .errors import ProbeError, TaskValidationError
from .tasks import output_schema, validate_task, validate_result
from .wire import json_object

if TYPE_CHECKING:
    from .source import Source


def _copy_json(value: Any, depth: int = 0) -> Any:
    """Copy JSON without silently converting tuples or non-string mapping keys."""
    if depth > 128:
        raise TaskValidationError("Evaluation case exceeds the JSON nesting limit.")
    if value is None or type(value) in (str, bool, int, float):
        return value
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            raise TaskValidationError("Evaluation case object keys must be strings.")
        return {key: _copy_json(child, depth + 1) for key, child in value.items()}
    if isinstance(value, list):
        return [_copy_json(child, depth + 1) for child in value]
    raise TaskValidationError("Evaluation cases must contain only finite JSON values.")


def validate_case(case: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and copy a case offline, including expectations and score tolerances.

    ``expected`` must answer every task question, using its normalized raw value
    (not the result's type/value wrapper). ``tolerances`` maps score question names
    to nonnegative absolute error limits. Unspecified comparisons are exact JSON
    value comparisons: Boolean true is distinct from numeric 1, object key order
    does not matter, and array order does. This function performs no IO.
    """
    try:
        owned = json_object(json.dumps(_copy_json(case), allow_nan=False, ensure_ascii=False))
    except (ProbeError, ValueError, TypeError, UnicodeError, RecursionError):
        raise TaskValidationError("Evaluation cases must be finite, unambiguous JSON objects.") from None
    if not Draft202012Validator(load_schema("system-one-case")).is_valid(owned):
        raise TaskValidationError("Evaluation case does not satisfy the system-one-case schema.")
    owned["task"] = validate_task(owned["task"])
    if not Draft202012Validator(output_schema(owned["task"])).is_valid(owned["expected"]):
        raise TaskValidationError("Expected values must match every task question's output contract.")
    questions = owned["task"]["questions"]
    for name in owned.get("tolerances", {}):
        if name not in questions or questions[name]["type"] != "score":
            raise TaskValidationError("Absolute tolerances apply only to named score questions.")
    return owned


def load_case(path: str | Path) -> dict[str, Any]:
    """Read one UTF-8 JSON case, rejecting duplicate keys and non-finite values.

    No files referenced by the task state are read. A loaded case is a normal
    independent dictionary, usable by Source.evaluate_system_one().
    """
    try:
        parsed = json_object(Path(path).read_bytes())
    except (OSError, ProbeError, ValueError, TypeError):
        raise TaskValidationError("Cannot read a finite, unambiguous System One case JSON file.") from None
    return validate_case(parsed)


def _equal_json(left: Any, right: Any) -> bool:
    # Python considers True == 1; the task contract must not.
    if type(left) in (int, float) and type(right) in (int, float):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_equal_json(left[k], right[k]) for k in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_equal_json(a, b) for a, b in zip(left, right))
    return left == right


def evaluate_task_response(case: Mapping[str, Any], result: Mapping[str, Any]) -> dict[str, Any]:
    """Compare a previously obtained result with one case, without model or file IO.

    Raises for malformed cases or result contracts; a structurally valid wrong
    answer instead produces ``ok=False`` and an individual failed check.
    """
    owned = validate_case(case)
    response = validate_result(owned["task"], result)
    checks = {}
    for name, expected in owned["expected"].items():
        actual = response["answers"][name]["value"]
        tolerance = owned.get("tolerances", {}).get(name)
        checks[name] = (abs(actual - expected) <= tolerance if tolerance is not None
                        else _equal_json(actual, expected))
    return {"schema_version": 1, "ok": all(checks.values()), "checks": checks, "result": response}


def evaluate_case(
    source: "Source", case: Mapping[str, Any], *, model: str | None = None,
    implementation: str | None = None, reasoning: str | None = None,
    application: str | None = None, tool: str | None = None,
) -> dict[str, Any]:
    """Validate all expectations before calling the same public task API as applications."""
    owned = validate_case(case)
    result = source.system_one(
        owned["task"], model=model, implementation=implementation, reasoning=reasoning,
        application=application, tool=tool,
    )
    return evaluate_task_response(owned, result)
