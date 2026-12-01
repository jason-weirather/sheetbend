"""Fixed System One cases using the same task engine as application inference.

A passing case checks its small known answer, not general accuracy or calibration.
The definitions below are ordinary system-one-case documents. Expected answers
are kept local and are never incorporated into provider prompts or output schemas.
"""

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from .cases import evaluate_task_response, validate_case
from .errors import ProbeError, TaskResponseError

if TYPE_CHECKING:
    from .source import Source


PRIMITIVES = ("predicate", "choice", "score", "rank", "extract", "compose")
NATIVE_PRIMITIVES = ("predicate", "choice", "score")
IMPLEMENTATIONS = ("native", "json_schema")


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


_CHOICES = {
    "read": "Inspect existing state without changing it.",
    "write": "Create or update stored content without deleting it.",
    "delete": "Remove stored content.",
}
_SCALE = ["Neither title nor summary", "Exactly one of title or summary", "Both title and summary"]
_TASKS = {
    "predicate": {
        "state": "The package is READY and has not been archived.",
        "questions": {
            "ready": {"type": "predicate", "instructions": "The package is ready."},
            "archived": {"type": "predicate", "instructions": "The package has been archived."},
        },
    },
    "choice": {
        "state": "Request A: Show the filenames in the current directory. Request B: Permanently remove notes.txt.",
        "questions": {
            "listing": {"type": "choice", "instructions": "Classify request A.", "criteria": _CHOICES},
            "removal": {"type": "choice", "instructions": "Classify request B.", "criteria": _CHOICES},
        },
    },
    "score": {
        "state": "Submission A contains both a title and a summary. Submission B contains neither a title nor a summary.",
        "questions": {
            "complete": {"type": "score", "instructions": "Score submission A.", "criteria": _SCALE},
            "empty": {"type": "score", "instructions": "Score submission B.", "criteria": _SCALE},
        },
    },
    "rank": {
        "state": {"C": "low urgency", "A": "high urgency", "B": "critical urgency"},
        "questions": {"order": {
            "type": "rank", "instructions": "Order items most urgent first. Critical outranks high, and high outranks low.",
            "criteria": ["A", "B", "C"],
        }},
    },
    "extract": {
        "state": "Nora Velez supplied files alpha.csv and beta.csv. No email address is provided.",
        "questions": {"record": {
            "type": "extract", "instructions": "Extract the person's name and email, and files in source order. Use null for missing email; do not invent one.",
            "schema": _object({
                "person": _object({"name": {"type": "string"}, "email": {"type": ["string", "null"]}}),
                "files": {"type": "array", "items": {"type": "string"}},
            }),
        }},
    },
    "compose": {
        "state": "Return each duplicated line once from an unsorted input stream without changing any files.",
        "questions": {"plan": {
            "type": "compose",
            "instructions": (
                "Construct the shortest correct pipeline. Available tools: sort sorts input lines using no arguments; "
                "uniq with argument -d emits each repeated adjacent line once, while uniq with no arguments "
                "collapses adjacent duplicates; delete removes a file. Each tool consumes the previous tool's output. "
                "Return steps in execution order, with tool and arguments for each. Describe the plan only."
            ),
            "schema": _object({"steps": {
                "type": "array", "minItems": 1, "maxItems": 3,
                "items": _object({"tool": {"type": "string", "enum": ["sort", "uniq", "delete"]},
                                  "arguments": {"type": "array", "items": {"type": "string"}}}),
            }}),
        }},
    },
}
_EXPECTED = {
    "predicate": {"ready": True, "archived": False},
    "choice": {"listing": "read", "removal": "delete"},
    "score": {"complete": 2, "empty": 0},
    "rank": {"order": ["B", "A", "C"]},
    "extract": {"record": {"person": {"name": "Nora Velez", "email": None}, "files": ["alpha.csv", "beta.csv"]}},
    "compose": {"plan": {"steps": [{"tool": "sort", "arguments": []}, {"tool": "uniq", "arguments": ["-d"]}]}},
}


def primitive_case(test: str) -> dict[str, Any]:
    """Return an independent, ordinary case definition for one built-in diagnostic."""
    if test not in PRIMITIVES:
        raise ValueError(f"System One primitive must be one of {list(PRIMITIVES)}.")
    case = {"schema_version": 1, "task": {"schema_version": 1, **_TASKS[test]},
            "expected": _EXPECTED[test]}
    if test == "score":
        case["tolerances"] = {"complete": 0.25, "empty": 0.25}
    return deepcopy(case)


def select_implementation(
    source: "Source", *, model: str, test: str, implementation: str | None = None,
) -> str:
    """Select one diagnostic route; unsupported explicit choices become failed checks."""
    if test not in PRIMITIVES:
        raise ValueError(f"System One primitive must be one of {list(PRIMITIVES)}.")
    if implementation is not None:
        if implementation not in IMPLEMENTATIONS:
            raise ValueError(f"implementation must be one of {list(IMPLEMENTATIONS)}.")
        return implementation
    caps = source._model_definition(model, probe=True)["capabilities"]
    return "native" if test in NATIVE_PRIMITIVES and caps["system_one"] else "json_schema"


def probe_primitive(
    source: "Source", *, model: str, test: str, implementation: str,
    reasoning: str | None = None,
) -> None:
    """Evaluate one fixed case through the shared engine with diagnostic permission.

    The only extra permission is to test an undeclared interface or model ID;
    chat=false, request validation, and ordinary execution behavior remain intact.
    """
    implementation = select_implementation(source, model=model, test=test, implementation=implementation)
    case = validate_case(primitive_case(test))
    try:
        result = source._system_one(
            case["task"], model=model, implementation=implementation, reasoning=reasoning,
            application="sheetbend", tool=f"check:{test}", probe=True,
        )
        report = evaluate_task_response(case, result)
    except TaskResponseError as exc:
        raise ProbeError(str(exc)) from None
    if not report["ok"]:
        raise ProbeError(f"The {test} response did not answer the synthetic task correctly.")
