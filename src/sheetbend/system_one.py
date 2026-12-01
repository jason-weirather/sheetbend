"""Small, known-answer System One diagnostics, independent of inference transport.

These fixed synthetic tasks check meaning as well as shape. They are not a
general-purpose primitive API, accuracy benchmark, or probability calibration.
"""

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from jsonschema import Draft202012Validator

from .errors import ProbeError, SelectionError
from .wire import json_object

if TYPE_CHECKING:
    from .source import Source


PRIMITIVES = ("predicate", "choice", "score", "rank", "extract", "compose")
NATIVE_PRIMITIVES = ("predicate", "choice", "score")
IMPLEMENTATIONS = ("native", "json_schema")


def _object(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object", "properties": properties, "required": list(properties),
        "additionalProperties": False,
    }


_STATES = {
    "predicate": "The package is READY and has not been archived.",
    "choice": (
        "Request A: Show the filenames in the current directory. "
        "Request B: Permanently remove notes.txt."
    ),
    "score": (
        "Submission A contains both a title and a summary. "
        "Submission B contains neither a title nor a summary."
    ),
}
_CHOICES = {
    "read": "Inspect existing state without changing it.",
    "write": "Create or update stored content without deleting it.",
    "delete": "Remove stored content.",
}
_SCALE = ["Neither title nor summary", "Exactly one of title or summary", "Both title and summary"]
_QUESTIONS = {
    "predicate": {
        "ready": {"type": "noul", "instructions": "The package is ready."},
        "archived": {"type": "noul", "instructions": "The package has been archived."},
    },
    "choice": {
        "listing": {"type": "choice", "instructions": "Classify request A.", "criteria": _CHOICES},
        "removal": {"type": "choice", "instructions": "Classify request B.", "criteria": _CHOICES},
    },
    "score": {
        "complete": {"type": "score", "instructions": "Score submission A.", "criteria": _SCALE},
        "empty": {"type": "score", "instructions": "Score submission B.", "criteria": _SCALE},
    },
}
_SCHEMAS = {
    "predicate": _object({"ready": {"type": "boolean"}, "archived": {"type": "boolean"}}),
    "choice": _object({
        key: {"type": "string", "enum": list(_CHOICES)} for key in ("listing", "removal")
    }),
    "score": _object({
        key: {"type": "integer", "minimum": 0, "maximum": 2} for key in ("complete", "empty")
    }),
    "rank": _object({"order": {
        "type": "array", "items": {"type": "string", "enum": ["A", "B", "C"]},
        "minItems": 3, "maxItems": 3, "uniqueItems": True,
    }}),
    "extract": _object({
        "person": _object({"name": {"type": "string"}, "email": {"type": ["string", "null"]}}),
        "files": {"type": "array", "items": {"type": "string"}},
    }),
    "compose": _object({"steps": {
        "type": "array", "minItems": 1, "maxItems": 3,
        "items": _object({
            "tool": {"type": "string", "enum": ["sort", "uniq", "delete"]},
            "arguments": {"type": "array", "items": {"type": "string"}},
        }),
    }}),
}
_INSTRUCTIONS = {
    "predicate": (
        f"{_STATES['predicate']} Determine whether the package is ready (ready) "
        "and whether it has been archived (archived). Return both as booleans."
    ),
    "choice": (
        f"{_STATES['choice']} Classify each request as read (inspect existing state), "
        "write (create or update content), or delete (remove content). "
        "Use listing for request A and removal for request B."
    ),
    "score": (
        f"{_STATES['score']} Score each submission: 0 means neither title nor summary; "
        "1 means exactly one; 2 means both. Use complete for A and empty for B."
    ),
    "rank": (
        "Items: C has low urgency, A has high urgency, B has critical urgency. "
        "Return order containing every item ID exactly once, most urgent first. "
        "Critical outranks high, and high outranks low."
    ),
    "extract": (
        "Source: Nora Velez supplied files alpha.csv and beta.csv. No email address "
        "is provided. Extract person with name and email, and files in source order. "
        "Use null for a missing email; do not invent one."
    ),
    "compose": (
        "Construct a plan that returns only duplicated lines from an unsorted input "
        "stream without changing any files. Available tools: sort sorts input lines "
        "using no arguments; uniq with argument -d emits only repeated adjacent "
        "lines, while uniq with no arguments collapses adjacent duplicates; delete "
        "removes a file. Each tool consumes the previous tool's output. "
        "Return the shortest correct steps in execution order, with tool and "
        "arguments for each. Only describe the plan; never execute it."
    ),
}
_EXPECTED = {
    "predicate": {"ready": True, "archived": False},
    "choice": {"listing": "read", "removal": "delete"},
    "score": {"complete": 2, "empty": 0},
    "rank": {"order": ["B", "A", "C"]},
    "extract": {"person": {"name": "Nora Velez", "email": None}, "files": ["alpha.csv", "beta.csv"]},
    "compose": {"steps": [{"tool": "sort", "arguments": []}, {"tool": "uniq", "arguments": ["-d"]}]},
}


def select_implementation(
    source: "Source", *, model: str, test: str, implementation: str | None = None,
) -> str:
    """Choose once from declarations; failures never trigger another route."""
    if test not in PRIMITIVES:
        raise ValueError(f"System One primitive must be one of {list(PRIMITIVES)}.")
    if implementation is not None:
        if implementation not in IMPLEMENTATIONS:
            raise ValueError(f"implementation must be one of {list(IMPLEMENTATIONS)}.")
        return implementation
    caps = source._model_definition(model, probe=True)["capabilities"]
    return "native" if test in NATIVE_PRIMITIVES and caps["system_one"] else "json_schema"


def _probe_native(source: "Source", *, model: str, test: str) -> None:
    result = source.decide(
        _STATES[test], deepcopy(_QUESTIONS[test]), model=model,
        application="sheetbend", tool=f"check:{test}", _probe=True,
    )
    # Source.decide has already checked answer types and probability distributions.
    answers = result["answers"]
    if test == "predicate":
        correct = answers["ready"]["noul"] > 0.5 and answers["archived"]["noul"] < 0.5
    elif test == "choice":
        correct = all(answers[key]["choice"] == value for key, value in _EXPECTED[test].items())
    else:
        correct = all(abs(answers[key]["score"] - value) <= 0.25
                      for key, value in _EXPECTED[test].items())
    if not correct:
        raise ProbeError(f"The {test} response did not answer the synthetic task correctly.")


def probe_primitive(
    source: "Source", *, model: str, test: str, implementation: str,
    reasoning: str | None = None,
) -> None:
    """Send one synthetic request and require both structural and semantic correctness.

    Explicit probes may test undeclared JSON-schema/native support; they never
    change declarations or override chat=false. No proposed tool is executed.
    """
    implementation = select_implementation(
        source, model=model, test=test, implementation=implementation,
    )
    if implementation == "native":
        if test not in NATIVE_PRIMITIVES:
            raise SelectionError(f"The native System One interface does not support {test}.")
        if reasoning is not None:
            raise SelectionError("Native System One primitives do not accept reasoning controls.")
        _probe_native(source, model=model, test=test)
        return
    if not source._model_definition(model, probe=True)["capabilities"]["chat"]:
        raise SelectionError("JSON-schema System One probes require a model declaring chat.")
    with source._connect(
        model, probe=True, probe_capability="json_schema", reasoning=reasoning,
        application="sheetbend", tool=f"check:{test}",
    ) as connected:
        try:
            response = connected.prompt(
                f"System One primitive check: {test}.\n{_INSTRUCTIONS[test]} "
                "Return only a JSON object matching the supplied schema.",
                schema=deepcopy(_SCHEMAS[test]), stream=False,
            )
            text = response.text()
        except ProbeError:
            raise
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            message = (f"Provider returned HTTP {status}." if isinstance(status, int)
                       else f"Generation failed ({type(exc).__name__}); response details withheld.")
            raise ProbeError(message) from exc
    value = json_object(text)
    if not Draft202012Validator(_SCHEMAS[test]).is_valid(value):
        raise ProbeError(f"The {test} response does not satisfy the primitive schema.")
    if value != _EXPECTED[test]:
        raise ProbeError(f"The {test} response did not answer the synthetic task correctly.")
