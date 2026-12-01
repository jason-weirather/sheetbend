# System One tasks and primitives

Sheetbend 0.8 provides one versioned task format for application inference,
reusable JSON task files, built-in capability checks, and expected-answer cases.
The six primitives are `predicate`, `choice`, `score`, `rank`, `extract`, and
`compose`. A task describes the input and the answers the application needs;
source credentials, model selection, and reasoning remain call/configuration
choices outside that document.

This is Sheetbend's portable task contract. Reusing it across configured sources
means using Sheetbend's adapters for native decisions or structured chat. Embedded
answer schemas use ordinary JSON Schema, and other frameworks can consume the
exported contract with an adapter for their own invocation mechanism.

The public entry points are:

| Entry point | Purpose |
| --- | --- |
| `source.system_one(task, ...)` | Execute a user-defined task and return normalized, validated answers. |
| `source.evaluate_system_one(case, ...)` | Execute a task and compare its answers with local expectations. |
| `load_task(path)` / `validate_task(mapping)` | Read or validate a task offline and return an owned copy. |
| `load_case(path)` / `validate_case(mapping)` | Read or validate an expected-answer case offline. |
| `source.check(test="extract")` | Run one built-in synthetic primitive case. |
| `source.check_system_one(...)` | Run the six built-in cases and retain every diagnostic result. |
| `source.connect(...)` | Use the existing general LLM chat, tools, and attachment interface. |
| `source.decide(state, questions, ...)` | Use the existing native System One wire contract directly. |

`Registry`, `load_task`, `validate_task`, `load_case`, and `validate_case` are
importable from `sheetbend`. Task helpers, including `output_schema(task)` and
`validate_result(task, result)`, are also available from `sheetbend.tasks`.

## A complete application call

Configure the selected source/model with `chat=true` and `json_schema=true` for
the following example. Replace `studio` with your configured source name. Omitting
`model` selects that source's configured default model.

```python
from sheetbend import Registry, validate_task

source = Registry.from_file().source("studio", allowed_scopes=("local",))
task = validate_task({
    "schema_version": 1,
    "state": {"request": "Find duplicate lines in records.txt without changing the file."},
    "questions": {
        "read_only": {
            "type": "predicate",
            "instructions": "The request can be fulfilled without modifying files.",
        },
        "operation": {
            "type": "choice",
            "instructions": "Classify the requested operation.",
            "criteria": {
                "read": "Inspect or report existing data.",
                "write": "Create or modify files.",
                "delete": "Remove files.",
            },
        },
        "filename": {
            "type": "extract",
            "instructions": "Extract the input filename exactly as written.",
            "schema": {"type": "string", "minLength": 1},
        },
    },
})

result = source.system_one(
    task,
    implementation="json_schema",
    application="any",
    tool="interpret-request",
)
read_only = result["answers"]["read_only"]["value"]  # bool
operation = result["answers"]["operation"]["value"]  # one of the criteria names
filename = result["answers"]["filename"]["value"]    # str
print(read_only, operation, filename)
```

This call performs one inference request. It reads neither `records.txt` nor any
other file named inside `state`. Values are model judgments; a `read_only=True`
answer does not authorize execution. Applications such as `any` still validate
commands, arguments, permitted filesystem effects, and any proposed plan.

`validate_task()` is optional before execution because `source.system_one()`
validates again. It is useful when accepting task definitions before selecting an
endpoint. Both validation and execution leave the caller's task unchanged.

A program can reuse the questions with fresh input:

```python
def interpret_request(source, request_text):
    request_task = {**task, "state": {"request": request_text}}
    return source.system_one(request_task, implementation="json_schema")["answers"]

answers = interpret_request(source, "List the lines in report.txt without changing it.")
print(answers["filename"]["value"])
```

This function reuses `task` from the complete example. For dependent decisions,
invoke another task and put the previous result values into its state. The task
language does not provide references between answers or implicit sequencing.

## Task document contract

A task has exactly three top-level fields:

```json
{
  "schema_version": 1,
  "state": "The text or structured input to inspect.",
  "questions": {
    "answer_name": {
      "type": "predicate",
      "instructions": "The input satisfies the condition described here."
    }
  }
}
```

`state` is a string, object, or array containing finite JSON values. It is supplied
as task data. A filename, URL, import statement, or instruction-like string inside
it is not fetched, imported, or executed by Sheetbend. This version has no image,
audio, file-attachment, template-substitution, or tool-execution fields. Use
`Source.connect()` for the existing multimodal/chat interface.

`questions` contains 1-64 independently named answers. Names match
`^[A-Za-z][A-Za-z0-9_]{0,63}$`: start with a letter, then use letters, digits, or
underscores, up to 64 characters. Names are returned unchanged as result keys.
Every question sees the same state. Each requires `type` and nonblank
`instructions`, plus the type-specific fields below. Unknown task/question fields
are rejected.

Use ordinary JSON values when constructing dictionaries in Python. Tuples,
non-string object keys, nonfinite numbers, and other Python-only objects are not
silently converted. `load_task()` also rejects duplicate JSON keys rather than
allowing a later field to replace an earlier one.

### Primitive contracts

| Type | Additional definition | Normalized `value` | Native support |
| --- | --- | --- | --- |
| `predicate` | Optional `criteria` mapping with exactly `"true"` and `"false"` descriptions. | Boolean. | Maps to native `noul`. |
| `choice` | `criteria`: 2-255 distinct labels, as a list or a mapping from label to description/null. | One supplied label. | Yes. |
| `score` | `criteria`: ordered list of 2-255 nonblank level descriptions. | Number from `0` to `len(criteria)-1`, inclusive; fractional scores are allowed. | Yes. |
| `rank` | `criteria`: 2-255 distinct IDs, as a list or an ID-to-description/null mapping. | Array containing every supplied ID exactly once, in the instructed order. | No. |
| `extract` | `schema`: an embedded output JSON Schema. | Any JSON value satisfying that schema. | No. |
| `compose` | `schema`: an embedded output JSON Schema. | Any JSON value satisfying that schema. | No. |

Choice and rank labels must be nonempty strings. The instructions define the
classification criterion or ranking direction. Ranking returns a total order;
state how to break ties if your application needs a consistent tie policy.

A score is the **zero-based position on the supplied scale**. For example,
`["Neither", "One", "Both"]` means the range `0..2`, not `1..3` or `0..1`.
A native expected score and a generated numerical score can be fractional. They
are not automatically equivalent measures of confidence or calibrated quantities.

Extraction recovers information present in the input; composition constructs a
proposal under the supplied instructions. Both use the same schema machinery.
The distinction supplies task intent to the model. JSON Schema validation cannot
prove that extracted content was actually present or that a proposed plan works.

For missing extraction data, allow `null` in the schema and explicitly request it
when the value is absent. Requiring an email-shaped string while asking the model
to recover an absent email is a contradictory task definition.

### Examples of every type

[all-six.task.json](../examples/system-one/all-six.task.json) is one complete task
covering all six primitives. Its scalar extraction and nested composition show
that schemas need not always describe top-level objects. These two definitions
can appear beside any of the predicate/choice questions above:

```json
{
  "completeness": {
    "type": "score",
    "instructions": "Score whether the submission contains a title and a summary.",
    "criteria": ["Neither title nor summary", "Exactly one", "Both title and summary"]
  },
  "priority": {
    "type": "rank",
    "instructions": "Order from most urgent to least urgent. Critical outranks high, then low.",
    "criteria": {"A": "High urgency", "B": "Critical urgency", "C": "Low urgency"}
  }
}
```

The snippet is a **questions mapping**, not a complete task. Supply it under
`questions` and provide `schema_version` and `state` as in the complete example.

### Embedded output schemas

`extract.schema` and `compose.schema` accept JSON Schema Draft 2020-12 object or
Boolean schemas. `true` accepts any JSON value and provides no shape guarantee;
`false` accepts no value. Prefer an explicit type, properties, required fields,
and `additionalProperties=false` for structured application output.

Self-contained, acyclic JSON Pointer references such as `#/$defs/person` are
supported. Sheetbend validates and expands them before embedding the output schema
in the provider's response schema. Each expansion is bounded to 64 schema levels
and 10,000 schema nodes. Remote references, recursive references, `$id`, anchors,
dynamic references, and custom `$vocabulary` declarations are rejected before
credentials or inference. An explicit
`$schema` must select Draft 2020-12. No schema fetches are performed.

```json
{
  "type": "object",
  "$defs": {
    "person": {
      "type": "object",
      "properties": {
        "name": {"type": "string"},
        "email": {"type": ["string", "null"]}
      },
      "required": ["name", "email"],
      "additionalProperties": false
    }
  },
  "properties": {"contact": {"$ref": "#/$defs/person"}},
  "required": ["contact"],
  "additionalProperties": false
}
```

`format` is an annotation in this contract, not an enabled format assertion. Use
constraints such as `pattern`, bounds, and `enum`, or an application validator,
when a format is mandatory. A server may implement only part of JSON Schema;
Sheetbend still validates the returned value locally and fails if it violates the
compiled schema. It does not retry by weakening the schema or stripping fields.

## Results, validation, and native evidence

`source.system_one()` returns a finite JSON-compatible dictionary with this shape:

```json
{
  "schema_version": 1,
  "source": "studio",
  "model": "YOUR_CONFIGURED_MODEL_ID",
  "implementation": "json_schema",
  "answers": {
    "read_only": {"type": "predicate", "value": true},
    "operation": {"type": "choice", "value": "read"},
    "filename": {"type": "extract", "value": "records.txt"}
  }
}
```

That is an illustrative successful result for the earlier task. The returned
`model` is the selected configured model ID; when the source is a gateway, it is
that gateway's configured model alias. Every requested answer must be present
exactly once and match its question type. Sheetbend rejects malformed JSON,
nonfinite values, extra/missing answers, wrong types, unknown choices, and rankings
with duplicates or omissions. It does not coerce `"true"` to `true`, strip Markdown
fences, invent a missing answer, or replace an invalid result with a default.

The normalized `type` and `value` interface is shared across implementations.
For a native response, each answer also contains the original native answer under
`native`, preserving probability distributions and provider fields:

```json
{
  "type": "predicate",
  "value": true,
  "native": {"type": "noul", "noul": 0.9}
}
```

A native predicate maps probability above `0.5` to `true` and below `0.5` to
`false`. An exact `0.5` tie fails as ambiguous. Choice retains the provider's chosen
label; score retains its numerical score. Native probabilities are validated for
structure, finite range, and matching options, not statistical calibration.
Generated JSON answers have no `native` field and no invented confidence values.

`sheetbend schema --name system-one-result` describes the general result envelope.
To validate a saved result against one particular task's choice labels, ranking
IDs, and extraction/composition schemas, use:

```python
from sheetbend.tasks import validate_result

validated = validate_result(task, result)
```

The result may contain sensitive input-derived content. Sheetbend's runtime ledger
records caller labels, source/model, operation state, and reported usage, not task
state or answers. An application that prints or saves results is responsible for
that output. The CLI commands below intentionally print their JSON result.

## Implementation selection and capabilities

Use `implementation="json_schema"` to select structured Chat Completions, or
`implementation="native"` to select the existing `/systemone` endpoint. Omitting
the argument chooses once for the **whole task**:

1. If every question is a `predicate`, `choice`, or `score` and the model declares
   `system_one=true`, use native System One.
2. Otherwise use JSON-schema chat, requiring `chat=true` and `json_schema=true`.

A task mixing native-compatible questions with `extract`, `rank`, or `compose`
uses one JSON-schema request. It is never split across implementations. Explicit
native selection for such a task fails before inference. A failed native request
is never retried as chat. Model/source selection also never changes on failure.

Ordinary task execution requires a configured model and declared interface
support. A passing diagnostic does not alter those declarations. The built-in
`check` commands retain their deliberate ability to probe an undeclared interface
or unconfigured model; this exception does not apply to user tasks or cases.

`capabilities.system_one=true` continues to mean **native endpoint support**. A
chat deployment such as Qwen only needs `chat` and `json_schema` to run all six
primitives. No new capability flags are necessary:

```toml
[sources.studio.models."YOUR_CHAT_MODEL_ID"]
capabilities = { chat = true, json_schema = true }
```

The native-only declaration remains:

```toml
[sources.studio.models."YOUR_NATIVE_MODEL_ID"]
capabilities = { chat = false, streaming = false, system_one = true }
```

### Reasoning controls

The System One name does not force thinking off. JSON-schema tasks use the existing
reasoning resolver; `reasoning=None` uses the model's configured default. Explicit
`reasoning="off"` must be supported by that model's declaration.

Native decisions have no chat reasoning control. If a task selects native,
supplying any `reasoning` argument raises `SelectionError` before a request. To
compare both models using controlled chat generation, choose
`implementation="json_schema", reasoning="off"` on each configured deployment.
The fixed diagnostic suite continues to apply its reasoning argument only to its
chat members; its native members receive no chat reasoning override.

## Expected-answer cases

A case wraps the same task document with local expectations. It is not a second
prompt language:

```python
case = {
    "schema_version": 1,
    "task": task,
    "expected": {
        "read_only": True,
        "operation": "read",
        "filename": "records.txt",
    },
}
evaluation = source.evaluate_system_one(case, implementation="json_schema")
print(evaluation["ok"])
print(evaluation["checks"])  # One Boolean result per question name.
print(evaluation["result"]["answers"]["filename"]["value"])
```

This snippet reuses `task` and `source` from the complete application example.
`expected` must contain exactly the task's question names, with **raw expected
values**, not the `{type, value}` result wrappers. Expected values must themselves
satisfy the task's answer constraints. They are checked before inference and are
never included in the provider request.

Case documents have a general JSON nesting limit of 128 levels in addition to
the embedded output-schema limits described above.

Comparison is exact by default: object-key order does not matter, array order does,
and Boolean values are distinct from numbers. An optional `tolerances` mapping
allows a nonnegative absolute numerical tolerance for individual **score**
questions only. A tolerance of `0.25` for a `0..2` score is 0.25 scale units; it is
not a relative percentage or a calibration guarantee.

[request.case.json](../examples/system-one/request.case.json) contains a complete
native-compatible task, exact predicate/choice expectations, and a score tolerance.
The example program can load reusable definitions without hand-copying dictionaries:

```python
from sheetbend import Registry, load_case

source = Registry.from_file().source("studio", allowed_scopes=("local",))
case = load_case("examples/system-one/request.case.json")  # From the repository root.
evaluation = source.evaluate_system_one(case, implementation="json_schema")
```

Evaluation returns `{schema_version, ok, checks, result}`. `checks` maps every
question name to its comparison outcome, and `result` is the complete normalized
task result. A wrong but well-formed answer produces `ok=false`; an invalid task,
invalid model response, policy violation, or failed request raises an exception.
Nothing is scheduled or retained in a qualification database.

To compare a previously obtained normalized result without another model request:

```python
from sheetbend.cases import evaluate_task_response

evaluation = evaluate_task_response(case, result)
```

Here `result` must answer the task inside `case`. The helper validates both
documents before comparing them; it performs no file or model IO.

For a collection of cases, use ordinary application code to load each case,
execute it, collect successes/errors, and save the desired results. This release
does not add a dataset runner, automatic scoring model, or implicit retry policy.

## Handling errors

```python
from sheetbend.errors import SelectionError, TaskResponseError, TaskValidationError

try:
    result = source.system_one(task, implementation="json_schema")
except TaskValidationError:
    # Fix the task definition or embedded schema; no inference was sent.
    raise
except SelectionError:
    # Fix source/model declarations, implementation, or reasoning requirements.
    raise
except TaskResponseError:
    # The request/response did not yield a valid task result. No fallback was tried.
    raise
```

Existing `CredentialError`, `DependencyError`, and other `SheetbendError` subclasses
remain available for credential access and missing optional integrations. Validate
all application inputs and task definitions before calling the model when possible.
Error messages withhold raw provider response bodies and task/answer contents.

## Task files and the command line

The repository includes [system-one-program.py](../examples/system-one-program.py),
which loads a task relative to the script and shows source selection, caller labels,
error handling, and result serialization. These commands run from the repository
root after installation and after configuring `studio`:

```bash
# Execute all six question types in one user-defined task.
sheetbend system-one studio --task-file examples/system-one/all-six.task.json \
  --implementation json_schema

# Select a model and reasoning mode explicitly when declared by that deployment.
sheetbend system-one studio --task-file examples/system-one/all-six.task.json \
  --model YOUR_MODEL_ID --implementation json_schema --reasoning off

# Compare a task result against local expected answers.
sheetbend evaluate studio --case-file examples/system-one/request.case.json \
  --implementation json_schema

# Equivalent application example using the public Python API.
python examples/system-one-program.py --source studio --model YOUR_MODEL_ID
```

Both commands print JSON. `evaluate` exits 1 for a comparison mismatch; command
errors also have nonzero exit status. External sources require `--allow-external`.
The existing global `--config-path` precedes the subcommand. These commands send
explicitly supplied task state, unlike the fixed synthetic `check` commands.

## Packaged schemas

```bash
sheetbend schema --name system-one-task
sheetbend schema --name system-one-result
sheetbend schema --name system-one-case
sheetbend schema --name system-one-evaluation
```

Python callers use `from sheetbend.config import load_schema` and the same names.
Each format has its own `schema_version=1`; the source configuration remains
`schema_version=2`. Schema descriptions and examples define the portable shapes.
Use the public validation helpers as well as JSON Schema when accepting task/case
files: they also enforce embedded-schema restrictions and relationships such as
expected-answer names matching question names. Unknown versions are rejected.

## Built-in checks and dashboard

```bash
sheetbend check studio --suite system_one --implementation json_schema --reasoning off
sheetbend check studio --test rank
sheetbend dashboard --suite system_one --source studio --model YOUR_MODEL_ID
```

The built-in cases now use the same task invocation and expected-answer validation
as applications. Their public diagnostic output remains `CheckResult`/`CheckReport`;
call `result.to_dict()` or pass `--json` to obtain those diagnostic schemas.
They check both response structure and known answers to small synthetic examples.
Score cases allow absolute error 0.25 on the 0-2 scale for either implementation.

```python
report = source.check_system_one(implementation="json_schema")
for check in report.results:
    print(check.test, check.ok, check.implementation, check.declared)
```

Here `source` is the configured source from the earlier example. A diagnostic's
`declared` field describes the selected transport capability, not certification
of the primitive; it is `null` when the diagnostic model is unconfigured.

The six-case suite returns six individual observations, each making at most one
inference request. It is distinct from the all-six example task, which requests
six answers in a **single** invocation. A native-only model fails the suite's
`rank`, `extract`, and `compose` cases without sending chat requests. `--all` runs
applicable interface checks and primitives; it adds only the first three primitive
cases for a native-only model.

Dashboard tests run once and their observations remain cached during that session.
Watch refreshes and catalog probes do not repeat inference. Passing fixed synthetic
cases does not qualify a deployment for real `any` inputs, guarantee latency, or
establish calibrated probabilities.

## Existing native API and gateway

`Source.decide()` retains its native `state` + `questions` interface with wire types
`noul`, `choice`, and `score`. Its raw responses are unchanged. A portable task is
not itself a native wire request: Sheetbend removes the task envelope, chooses the
configured model, translates `predicate` to `noul`, and normalizes the response.
Use `source.system_one(task)` for the portable contract; use `source.decide()` when
you explicitly want the provider-compatible native response.

A direct native call remains available for deployments declaring `system_one`:

```python
from sheetbend import Registry

source = Registry.from_file().source("studio", allowed_scopes=("local",))
native = source.decide(
    state="The user asks to list the current working directory.",
    questions={
        "read_only": {
            "type": "noul",
            "instructions": "The requested operation is read-only.",
        },
        "operation": {
            "type": "choice",
            "instructions": "Classify the operation.",
            "criteria": {"read": "Inspect existing state", "write": "Modify state"},
        },
    },
    model="YOUR_CONFIGURED_NATIVE_MODEL_ID",
)
print(native["answers"])
```

Native requests accept `model`, `state`, and `questions`. Provider responses must
answer every question with its matching type. Probabilities must be finite and
within `[0,1]`; option sets must match, and distributions must sum to approximately
one with absolute tolerance 0.01. Score distributions use zero-based string level
keys. Providers may impose narrower limits. Original provider fields are retained.
These structural checks do not establish probability calibration.

`sheetbend check --test system_one` retains the original native-interface smoke
test. `sheetbend check --suite system_one` runs the six primitive cases. The new
`sheetbend system-one --task-file ...` command executes the task you supply.

No new HTTP endpoint is introduced. A configured Sheetbend client can point its
source at an authenticated gateway and use the same task API. JSON-schema tasks
use `/v1/chat/completions`; native tasks use `/v1/systemone`. Configure the client's
model ID as the exported gateway alias, and grant that route in the gateway.
Gateway capability declarations and bound reasoning policies still apply. The
portable task document cannot override credentials, endpoint URLs, or route grants.

Use [the gateway guide](gateway.md) for route/client configuration and
[the reasoning guide](reasoning.md) for declared thinking controls. Task version 1
supports text/JSON state only; existing vision support through `connect()` does not
imply multimodal portable tasks.

For a TypeSafe-style catalog using `models[].name`, declare
`catalog_format="typesafe"` on the source. The default remains `openai` with
`data[].id`. Both use the configured `<base_url>/models` path; no alternate path or
catalog format is guessed.
