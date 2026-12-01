# Upgrading to 0.8

Keep the existing source configuration at `schema_version=2`. Install the updated
package and restart notebook kernels or processes that already imported Sheetbend.
There are no new runtime dependencies or new GitHub Actions workflows.

## Portable System One tasks

`Source.system_one(task, ...)` now accepts a version-1 JSON task with `state` and
named `questions`. Applications use one contract for `predicate`, `choice`,
`score`, `rank`, `extract`, and `compose`. The returned version-1 result contains
source/model/implementation metadata and `{type, value}` for each answer.
Native answers additionally preserve provider evidence under `native`.

```python
from sheetbend import Registry, load_task

source = Registry.from_file().source("studio", allowed_scopes=("local",))
task = load_task("examples/system-one/all-six.task.json")
result = source.system_one(task, implementation="json_schema")
print(result["answers"]["filename"]["value"])
```

The path above is relative to the repository root. See the complete
[System One guide](system-one.md) and [README examples](../README.md#portable-system-one-tasks)
for authoring tasks, schemas, and expected-answer cases.

## Selection and behavior

- A user task requires a configured model and declared support for the selected
  interface. Built-in synthetic diagnostics retain their explicit probing exception.
- Automatic selection chooses native only when all questions are native-compatible
  and the model declares `system_one`. Otherwise it selects JSON-schema chat,
  requiring `chat` and `json_schema`. One task is one request; it is never split
  across interfaces and a failure does not trigger another implementation.
- `capabilities.system_one` still describes the native `/systemone` endpoint.
  Qwen/chat deployments do not need that flag for portable tasks.
- Native `predicate` maps to `noul`; exact probability 0.5 fails as ambiguous.
  Scores use zero-based criterion positions and may be fractional.
- A native task rejects explicit chat reasoning controls. JSON-schema tasks use
  the existing model-specific resolver and configured default.
- Embedded Draft 2020-12 output schemas support bounded acyclic local references;
  remote references and schema retrieval are not allowed. `format` is annotation,
  not an enabled assertion. Application correctness remains separate from shape.
- `TaskValidationError` identifies invalid definitions before inference;
  `TaskResponseError` identifies request/response failures or invalid output.
  Existing selection, credential, and dependency errors remain available.

`Source.connect()` and the raw native `Source.decide()` API remain available.
There is no new task HTTP endpoint or generated-tool execution.

## Evaluation and diagnostics

`Source.evaluate_system_one(case, ...)` runs a task against local expected values.
A case contains `schema_version=1`, `task`, `expected`, and optional per-score
`tolerances`. Expected answers are not sent to the provider. Results contain
`ok`, per-question Boolean `checks`, and the full normalized task `result`.

The built-in six-primitive checks now use this shared task/evaluation path.
Existing `check`, `--suite system_one`, and dashboard commands retain their public
output formats and one-shot behavior. Score-case tolerance 0.25 on the 0-2 scale
now applies consistently to JSON-schema and native answers.

```bash
sheetbend system-one studio --task-file examples/system-one/all-six.task.json --implementation json_schema
sheetbend evaluate studio --case-file examples/system-one/request.case.json --implementation json_schema
```

Both commands print JSON; evaluation mismatches exit 1. Actual task-file state is
sent during these explicit commands. Fixed `check` probes still use synthetic data.

Four additional packaged schemas are available through `load_schema()` and
`sheetbend schema --name`: `system-one-task`, `system-one-result`,
`system-one-case`, and `system-one-evaluation`. Their format version is 1,
independent of the source configuration version. Public loaders/validators also
check relationships that JSON Schema alone cannot express.

Tests/builds remain local. The existing GitHub Actions workflow is removed in
accordance with the current project policy; all local test commands remain usable.
