<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/sheetbend-logo-dark.svg">
    <img src="docs/assets/sheetbend-logo.svg" width="420" alt="sheetbend">
  </picture>
</h1>

Discover, inspect, and verify intelligence sources from one explicit configuration.
Use the same names in a notebook, command-line application, or Python library,
without teaching every application its own endpoint and credential conventions.

**One registry for Python applications and authenticated HTTP clients.** Sheetbend
owns connection configuration, credential references, caller restrictions, shared
request limits, and diagnostics. Python chat connections yield native
[LLM](https://llm.datasette.io/) models. The optional gateway forwards a bounded
Chat Completions interface and native System One decisions without introducing
another chat prompt language.

Model-specific capabilities and `sheetbend top` provide a content-free view of
applications using your sources on this host. Version 0.4 added explicit reasoning
controls. Version 0.5 makes `allowed_scopes` an ordered source preference: caller
boundaries can select the best permitted scope without hard-coding a source name.

**Version 0.8 makes System One tasks reusable in applications and evaluations.**
Define `predicate`, `choice`, `score`, `rank`, `extract`, and `compose` questions in
one versioned JSON task, then call `source.system_one(task)`. The same task contract
powers the built-in checks and user-defined expected-answer cases. Packaged schemas,
[complete examples](examples/system-one), and the [System One guide](docs/system-one.md)
describe the request, result, and implementation boundaries.

**Gateway delivery keeps provider credentials in Sheetbend.** `sheetbend run` launches
an application with an ephemeral gateway URL/token; `sheetbend serve` exposes
explicitly granted model routes. Upstream keys stay in the gateway. Credentials
can come from environment variables, owner-only text/TOML files, or macOS Keychain.
`sheetbend dashboard` shows configured models, references, and routes offline;
`--probe` adds cheap, cached access/catalog checks. The System One task family
includes six primitives; the `system_one` capability flag continues to identify
the native HTTP/Python decision interface.

Start with the [Mac Studio quickstart](docs/studio-quickstart.md), then see
[credential references](docs/credentials.md), [gateway adapters and HTTP endpoints](docs/gateway.md),
[multi-computer configuration](docs/networking.md), and [System One](docs/system-one.md).
The [0.8 migration notes](docs/migration-0.8.md) describe the portable task API;
[0.7](docs/migration-0.7.md) covers primitive diagnostics and
[0.6](docs/migration-0.6.md) covers gateway compatibility and limits.

## Install

Python 3.13 or later. Registry inspection is cross-platform; inference and shared
runtime coordination currently support Linux and macOS.

```bash
mamba create -n sheetbend_env -c conda-forge python=3.13 pip
mamba activate sheetbend_env
python -m pip install -e '.[llm]'
```

`pip install -e .` is sufficient for configuration inspection, catalog checks, and
runtime inspection. The `llm` extra adds Python chat inference and chat generation
checks. Add `gateway` for the Uvicorn listener and subprocess launcher:

```bash
python -m pip install -e '.[llm,gateway]'
```

The
adapter targets LLM 0.35 and OpenAI Python 3.x, with a deliberately bounded
compatibility range. Sheetbend's data contracts are JSON Schemas, not Pydantic
models; LLM owns any Pydantic dependency inside its inference interface.

**Updating from 0.1?** Read [the 0.2 migration notes](docs/migration-0.2.md).
Configuration schema 1 is deliberately replaced, not silently migrated.

## Configure once per environment

The default file is `${XDG_CONFIG_HOME:-$HOME/.config}/sheetbend/config.toml`, on
Linux and macOS. An explicit `config_path` takes precedence over `SHEETBEND_CONFIG`,
which takes precedence over that default. XDG paths must be absolute. Exactly one
file is selected, never a stack to merge. A relative explicit config path is
resolved from the caller's working directory.

```toml
schema_version = 2
default_source = "laptop"

[sources.laptop]
protocol = "openai-compatible"
base_url = "http://127.0.0.1:11434/v1"
default_model = "qwen3.5:4b"
scope = "local"
auth = { type = "none" }
timeout_seconds = 120

[sources.laptop.rate_limit]
requests_per_minute = 60
max_concurrent = 1

[sources.laptop.models."qwen3.5:4b"]
capabilities = { streaming = true, json_schema = true, vision = true, tools = true }

[sources.laptop.models."qwen3.5:4b".reasoning]
control = "reasoning_effort"
default = "off"
values = { off = "none", on = "medium" }
```

`laptop` is a chosen source name, not a reserved word or privacy rule. `scope` is
its declared processing boundary. Model keys are actual server model IDs, not
Sheetbend aliases. Dotted TOML headers form nested objects; the quoted model key
keeps punctuation inside one ID. Endpoint, auth, scope, and limits belong to the
source; capabilities belong to each model as served through that source.

The example above expects an already running local Ollama server and downloaded
model. Follow [the Mac deployment guide](docs/mac-local-endpoint.md) to install
one. [examples/config.toml](examples/config.toml) shows institutional and external
sources with intentionally placeholder addresses and model IDs.

An explicitly selected missing, unreadable, or malformed configuration is an
error. A missing implicit default is an empty registry. Loading, selecting, and
printing sources creates no config or runtime files, resolves no secrets, and
contacts no endpoints. There is no working-directory discovery, `.env` search,
host guessing, health-based source fallback, or automatic model enrollment.

An existing registry is an owned snapshot. Reopen it after editing the file. A
`default_source` is useful as a tie-breaker, but a caller can also resolve a unique
source from ordered `allowed_scopes` without naming one.

### Authentication and transport

The required `auth` object selects an explicit transport and credential reference:

```toml
auth = { type = "none" }
auth = { type = "bearer-placeholder" }
auth = { type = "bearer", env = "WORK_LLM_API_KEY" }
auth = { type = "header", env = "INFERENCE_API_KEY", header = "api-key" }
auth = { type = "bearer", credential = "omlx" }
```

The named form refers to a top-level declaration such as:

```toml
[credentials.omlx]
provider = "file"
path = "secrets/omlx.txt"
```

That file contains one plaintext development key and must be user-owned, private
(0600/0400), regular, and not a symlink. A `key` field selects one value from a
private TOML file instead. `provider="env"` and `provider="keychain"` use the same
reference contract. Native Azure retrieval is deferred; externally populated
Azure-backed environment variables remain usable. See [credentials](docs/credentials.md).


Choose exactly one form per source. `bearer-placeholder` sends the fixed, non-secret
header `Authorization: Bearer sheetbend` for OpenAI-compatible endpoints that require
a bearer-shaped header but do not validate the token. It accepts no `env` or literal
credential value. Real bearer and custom-header credentials use exactly one of
`env` or a named `credential`. Credentials resolve at connection entry or once per
catalog/decision request. Reconnect after rotating them; restart gateways, which
hold their resolved credentials for their process lifetime. There is no implicit OpenAI environment-key lookup, LLM key store
lookup, shell command, literal secret field, or process-global environment modification.

`source.resolve_auth()` is an explicit escape hatch returning HTTP headers that **may
contain secrets**. Its caller owns their disclosure. Normal `to_dict()`, `repr()`,
and CLI inspection retain only configured references. Keep secrets out of source
names, descriptions, labels, model IDs, and URL paths too. Environment variables
are delivery mechanisms, not a secure vault. Third-party debug logging and Python
tracebacks can expose data outside Sheetbend's telemetry controls.

`protocol = "openai-compatible"` means Chat Completions at
`POST <base_url>/chat/completions` and the catalog at `GET <base_url>/models`.
Models declaring `system_one` also support `POST <base_url>/systemone` through
`Source.decide()` and the gateway. `catalog_format="typesafe"` explicitly selects
`models[].name` instead of the default `data[].id` catalog shape.
No inferred `/v1`, alternate endpoint, Responses routing, or provider plugin.
A missing catalog route does not imply inference is unavailable; try a text check.

HTTPS verifies certificates. Optional `ca_bundle` paths resolve relative to the
selected configuration's directory, or the construction-time working directory
for `Registry.from_dict()`. There is no `verify = false`. Non-loopback HTTP
requires explicit `allow_insecure_http = true`. Redirects and environment HTTP
proxies are disabled. Ambient `OPENAI_CUSTOM_HEADERS` is rejected rather than
silently changing source-bound credentials. SDK retries are disabled.

### Caller boundaries and source priority

```python
from sheetbend import Registry

registry = Registry.from_file()
source = registry.source(
    allowed_scopes=("local", "institutional"),
)
```

`allowed_scopes` is both an allow-list and an **ordered preference**. The first
scope containing an eligible source wins. The default order is
`("local", "institutional")`, so local is preferred over institutional even when
`default_source` names an institutional source. External access must still be
explicitly included. Use a list or tuple when more than one scope is supplied; an
unordered multi-item set is rejected. A one-item set such as `{"local"}` remains
unambiguous and valid. An empty collection permits none; `None` is not an
unrestricted shorthand.

Within the highest-priority eligible scope, the configured `default_source` wins
when it is one of the candidates. Otherwise a single candidate is selected. Multiple
candidates without that tie-breaker raise `SelectionError` and must be named
explicitly. Lower-priority sources are not considered merely to avoid ambiguity.
For example, if `company` is the configured institutional default and `laptop` is
the only local source, `allowed_scopes=("local", "institutional")` selects `laptop`,
while reversing the order selects `company`.

An explicit source name remains absolute rather than becoming a routing hint:

```python
source = registry.source(
    "company",
    allowed_scopes=("local", "institutional"),
    organization="company",
)
```

That selects `company` even though local appears first, provided the explicit source
satisfies the supplied constraints. Naming an institutional source with
`allowed_scopes=("local",)` still fails. `organization` participates in automatic
resolution too, narrowing candidates to that exact institutional boundary before
priority and ambiguity are evaluated.

`local` means processing on the executing Python process's host, not the laptop
showing a remote notebook. A tunnel is not local processing. `institutional`
requires an organization identifier; other scopes must not include one. These
declarations do not certify privacy, institutional approval, model safety, or
absence of onward forwarding. Source resolution is deterministic from caller
constraints and configuration; there is no endpoint-health fallback or automatic
retry through a different privacy boundary.

## Use the native LLM API

```python
from sheetbend import Registry

source = Registry.from_file().source("laptop", allowed_scopes={"local"})
print(source)
print(source.model_names)

with source.connect(
    requires={"json_schema"},
    application="notebook",
    tool="exploration",
) as model:
    response = model.prompt("Say hello in one sentence.", stream=False)
    text = response.text()

print(text)
```

`connect(model="another-configured-id")` selects another declared model at the
same source. Normal connections reject unconfigured IDs. `requires` checks the
selected model's declarations before credentials, network work, or runtime file
creation. It does not run paid probes, infer support, or choose an alternative.

Capability defaults come from the packaged config schema: `chat=streaming=true`,
`system_prompt=true`, and `json_schema=vision=tools=system_one=false`. A probe may explicitly
try an undeclared capability or unconfigured model without changing these values.

Application and tool labels are optional, connection-scoped display metadata.
`tool` means your application operation/subcommand, not a model-requested function.
Unlabeled callers use the Python executable basename. PID and process-instance
identity are collected automatically. Labels are not authenticated identities;
command lines, notebook names, and input paths are not inferred.

**Consume lazy responses inside the context.** Preparing a response need not
send a request. Consuming it does. Completed text may outlive the context, but new
requests and resuming unfinished responses after closure fail. Do not carry an
open connection across a fork. Finish worker threads before closing their shared
connection. Context exit cancels abandoned streams and waiting admissions; it
cannot promise that a remote provider stops already accepted computation.

```python
import json
from jsonschema import Draft202012Validator

schema = {
    "type": "object",
    "properties": {"greeting": {"type": "string"}},
    "required": ["greeting"],
    "additionalProperties": False,
}

with source.connect(requires={"json_schema"}, application="my-app") as model:
    response = model.prompt("Return a greeting.", schema=schema, stream=False)
    result = json.loads(response.text())

Draft202012Validator(schema).validate(result)
```

Conversations remain `model.conversation()`, tools and attachments remain LLM
objects, and no Sheetbend `prompt()` or `generate()` is introduced. Application
validation remains appropriate: an endpoint accepting a schema is not proof of
arbitrary schema enforcement.

## Portable System One tasks

A task is an ordinary JSON-compatible dictionary: `schema_version=1`, input
`state`, and named `questions`. The same document can live in a JSON file and be
used by another application. Model IDs, credentials, and reasoning controls stay
in the source configuration or invocation, outside the task.

Portability means reusing the task with compatible configured Sheetbend sources;
the adapters translate it into chat or native requests. Embedded answer schemas
use ordinary JSON Schema. Other frameworks can consume these exported contracts
and provide an adapter for their own endpoints.

For JSON-schema execution, configure the selected model with `chat=true` and
`json_schema=true`. The following complete example uses the default model of an
already configured `studio` source:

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
read_only = result["answers"]["read_only"]["value"]  # Boolean
operation = result["answers"]["operation"]["value"]  # A criteria label
filename = result["answers"]["filename"]["value"]    # String
print(read_only, operation, filename)
```

`validate_task()` is offline; the invocation validates again before credentials
or inference. It returns an owned copy without changing the input. A filename or
URL in `state` is input data: Sheetbend does not read that file or fetch that URL.
The returned values are model judgments. Your application still validates meaning
and permitted effects before using them to perform work.

To reuse the same questions for new input, replace only the task state:

```python
def interpret_request(source, request_text):
    request_task = {**task, "state": {"request": request_text}}
    return source.system_one(request_task, implementation="json_schema")["answers"]

answers = interpret_request(source, "List the lines in report.txt without changing it.")
print(answers["filename"]["value"])
```

This function reuses `task` from the complete example. Each question sees the
same state. For a sequence of dependent decisions, call another task with the
previous result values as its input.

### Define the answer contract

Every question requires a `type` and nonblank `instructions`:

| Type | Definition beyond instructions | Returned `value` |
| --- | --- | --- |
| `predicate` | Optional `criteria` descriptions for `true` and `false`. | Boolean. |
| `choice` | `criteria`: distinct labels, either a list or label-to-description mapping. | One supplied label. |
| `score` | `criteria`: an ordered list of scale descriptions. | Number on the zero-based scale `0..len(criteria)-1`; fractional values allowed. |
| `rank` | `criteria`: distinct IDs, either a list or ID-to-description mapping. | Every supplied ID exactly once, ordered according to instructions. |
| `extract` | `schema`: JSON Schema for information to recover from the input. | Any JSON value satisfying the supplied schema. |
| `compose` | `schema`: JSON Schema for a proposal to construct under constraints. | Any JSON value satisfying the supplied schema; nothing is executed. |

Tasks have 1-64 questions with names matching `[A-Za-z][A-Za-z0-9_]{0,63}`.
Choice/rank lists and score scales have 2-255 entries. Unknown fields, duplicate
JSON keys, nonfinite numbers, invalid output schemas, and invalid definitions
fail instead of being silently corrected. For missing extraction data, explicitly
allow `null` and instruct the model to use it when information is absent.

[all-six.task.json](examples/system-one/all-six.task.json) demonstrates all six
question types, including scalar extraction and nested pipeline composition.
[native-decisions.task.json](examples/system-one/native-decisions.task.json)
demonstrates the three types supported by a native decision endpoint.
Embedded output schemas use Draft 2020-12, with bounded acyclic local references;
remote references are rejected and `format` is annotation only. See the
[full schema rules](docs/system-one.md#embedded-output-schemas).

### Read results and choose an implementation

A task result contains `schema_version`, `source`, `model`, `implementation`, and
`answers`. Each answer is `{ "type": "choice", "value": "read" }` or its
corresponding primitive. All requested answers are required and locally validated.
For example, a ranking with duplicates or an unknown choice fails. Shape validation
does not establish whether a fact was extracted correctly or a plan will work.

With no implementation override, a task consisting entirely of `predicate`,
`choice`, and `score` uses native decisions when the model declares `system_one`.
Otherwise the complete task uses JSON-schema chat. **One task is one request**:
there is no splitting, fallback to another interface, or automatic repair retry.
Explicit `implementation="native"` rejects unsupported question types before IO.

Native answers retain the original provider answer under their `native` field,
including its probabilities. A native predicate becomes `true` above 0.5 or `false`
below 0.5; a tie fails as ambiguous. Generated JSON answers contain no `native`
field or invented probabilities. `capabilities.system_one` still means the native
`/systemone` interface; a JSON-schema chat model can perform all six primitives
without that flag.

Add `model="EXACT_CONFIGURED_MODEL_ID"` to select a model explicitly. Add
`reasoning="off"` only when the JSON-schema deployment declares a compatible
control. Omitting it uses the configured default. Native tasks reject explicit
chat reasoning controls. The System One name alone does not disable thinking.

`TaskValidationError`, `SelectionError`, and `TaskResponseError` distinguish
invalid task definitions, unsupported selections, and request/response failures.
They are available from `sheetbend.errors`; credential/dependency errors retain
their existing classes. See the [error-handling example](docs/system-one.md#handling-errors).

### Evaluate the same task against expected answers

The following reuses `task` and `source` above. Expected answers are compared
locally and are never sent to the model:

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
print(evaluation["checks"])  # A Boolean result for every question name.
print(evaluation["result"]["answers"])
```

`expected` contains raw values for every question, not `{type, value}` wrappers.
Comparison is exact by default. A nonnegative absolute tolerance can be specified
for a score question as `"tolerances": {"completeness": 0.25}`; tolerances are not
allowed on other types. A valid but wrong answer returns `ok=false`. Invalid output
or failed inference raises an error instead. [request.case.json](examples/system-one/request.case.json)
is a complete case with native-compatible questions and a score tolerance.

### Load, run, and inspect reusable files

```python
from sheetbend import Registry, load_task

source = Registry.from_file().source("studio", allowed_scopes=("local",))
# Run from the repository root, or use an absolute path to your own task file.
task = load_task("examples/system-one/all-six.task.json")
result = source.system_one(task, implementation="json_schema")
```

The corresponding command-line operations print JSON:

```bash
sheetbend system-one studio --task-file examples/system-one/all-six.task.json --implementation json_schema
sheetbend evaluate studio --case-file examples/system-one/request.case.json --implementation json_schema
sheetbend schema --name system-one-task
sheetbend schema --name system-one-result
sheetbend schema --name system-one-case
sheetbend schema --name system-one-evaluation
```

Evaluation mismatches exit 1; explicit external sources require `--allow-external`.
`load_case()` and `validate_case()` provide the same offline loading/validation
pattern for cases. `from sheetbend.config import load_schema` exposes the packaged
schemas by those names. Task/case helpers also enforce cross-field relationships
and embedded-schema restrictions beyond the top-level JSON Schema.

[system-one-program.py](examples/system-one-program.py) is an executable application
example with source/model selection, errors, and result serialization. The
[System One guide](docs/system-one.md) documents exact request/result contracts,
native evidence, schema limits, and use through the existing gateway endpoints.
Version-1 tasks support text/JSON state; use `connect()` for image attachments.

## Reasoning without model-name branches

Applications express a choice on the connection, not a provider-specific body field:

```python
source = Registry.from_file().source("laptop", allowed_scopes={"local"})
print(source.resolve_reasoning("off"))  # Offline plan; no credentials or request.

with source.connect(reasoning="off", application="jupyter", tool="benchmark:off") as model:
    response = model.prompt("Explain B-trees in about 250 words.", stream=False)
    text = response.text()
```

`reasoning=None` (the default) uses the selected model's configured reasoning default.
`"provider"` explicitly omits Sheetbend's reasoning override. `"off"`, `"on"`,
`"low"`, `"medium"`, and `"high"` must be supported by the selected declaration.
**Off never becomes low, and hiding output is not disabling generation.** An
unsupported choice raises before credentials, integration imports, admission, or
network work. No automatic switch to a different source or model occurs.

The laptop example above maps `off` to `reasoning_effort="none"`, and `on` to the
explicit enabling value `"medium"`. It deliberately does not advertise separate
low/medium/high quality tiers for a model used here as an on/off thinker.
Configuring `default="off"` makes ordinary `connect()` calls use that choice;
`connect(reasoning="on")` overrides it for one connection. Existing config files
are not edited and keep their previous provider behavior until you configure this.

For a Qwen deployment using a supported vLLM/SGLang-style chat template instead:

```toml
[sources.work.models."your-served-model".reasoning]
control = "chat_template_kwargs"
default = "off"
```

The same `connect(reasoning="off")` sends
`chat_template_kwargs={"enable_thinking": false}` in the request body. There is
no hostname/model-name guessing. Use this control only when that deployed template
actually honors `enable_thinking`.

`control="fixed-off"` explicitly declares a model with no separate thinking phase;
`off` then needs no request parameter. `control="fixed-on"` cannot satisfy `off`.
An omitted declaration means `control="unknown"`, not fixed-off: provider defaults
remain usable, but explicit reasoning requirements fail until declared.

`source.resolve_reasoning()` returns an immutable, printable `ReasoningPlan` with
`to_dict()` defined by the packaged `reasoning-plan` schema. It records the choice,
its origin, and the exact parameter/value to send. This is a declared request plan,
**not evidence that the server honored it**. Save it alongside a benchmark result.
Diagnostic results identify their primitive implementation but do not record a
reasoning plan; `top` does not add a reasoning column or claim to measure hidden
reasoning tokens.

Reasoning is a structured model property, not a `capabilities.reasoning` boolean.
Use `connect(reasoning="on")` to require an enabled mode; ordinary capabilities
such as `requires={"json_schema"}` work independently.

[The reasoning guide](docs/reasoning.md) covers all declarations, defaults, native
LLM options, provider limitations, and a small comparison benchmark. The same
resolver governs JSON-schema task execution; there is no generic raw-body
configuration, prompt suffix, or hidden retry.

## Inspect and verify

```bash
sheetbend sources
sheetbend inspect laptop --json
sheetbend check laptop                         # Catalog only
sheetbend check laptop --test text
sheetbend check laptop --test text --reasoning off
sheetbend check laptop --test text --reasoning on
sheetbend check laptop --test schema
sheetbend check laptop --test stream
sheetbend check laptop --test tools
sheetbend check laptop --test vision
sheetbend check laptop --all --json            # Transport checks plus applicable primitives
sheetbend check laptop --test credentials       # Credential read only; no endpoint request
sheetbend check laptop --model EXACT_ID --test system_one  # Native interface smoke test
sheetbend check laptop --suite system_one       # All six primitive correctness checks
sheetbend check laptop --test extract           # One primitive
sheetbend check laptop --suite system_one --implementation json_schema --reasoning off --json
sheetbend dashboard                            # Offline inventory
sheetbend dashboard --probe --watch             # Cheap checks, at most once/minute
sheetbend dashboard --test text --source laptop # One explicit inference test
sheetbend dashboard --suite system_one --source laptop  # One suite, separate primitive results
sheetbend dashboard --plain                     # ASCII fallback
sheetbend check external --test text --allow-external
sheetbend schema --name config
sheetbend schema --name check-report
sheetbend schema --name reasoning-plan
sheetbend version
```

Global `--config-path` precedes the subcommand. Offline `sources` and `inspect`
show all configured scopes. Endpoint checks exclude external sources unless
`--allow-external` is supplied. `version`, `schema`, and `top` do not need valid
configuration. A failing check/report exits 1. `--all`, `--test`, and `--suite` are
exclusive. `--reasoning` applies to chat generation probes, including JSON-schema
primitive checks; native members of a suite receive no chat reasoning parameter.
Without it, each chat model's configured default is used. Passing a probe cannot
prove that a server disabled hidden reasoning. Save the resolved reasoning plan
separately when the setting is part of an experiment.

Checks send fixed synthetic data, never user files or notebook variables. Text,
schema, streaming, tools, and vision checks generate responses and may incur
charges. The tools probe verifies one proposed call and its arguments without
executing code. The vision probe sends a generated green PNG and requires the
color to be identified. The six System One primitive checks use the public
task/evaluation path and require correct answers to simple synthetic cases. These
are bounded observations, not benchmarks or certifications. Output includes a
timestamp and the prior capability declaration
(`null` when not applicable or the model was unconfigured). Primitive results also
identify `implementation`: `native` or `json_schema`. Their declaration refers to
the selected transport capability, not a new Boolean flag for each primitive.

`source.list_models()`, `source.check(test="extract")`, `source.check_system_one()`,
and `source.check_all()` are public library stages. Ordinary operations raise at
the first failure; an explicit diagnostic report collects each result. The System
One suite always reports all six primitives. A native-only model fails the three
that require chat; it does not silently omit them.

`--all` runs catalog and chat interface checks plus six primitives for chat-capable
models. A declared native interface adds its existing smoke test; decision-only
models run catalog, native smoke, and the three native-compatible primitives.
Default primitive selection uses native decisions for `predicate`, `choice`, and
`score` when declared, otherwise JSON-schema chat. `--implementation json_schema`
or `--implementation native` explicitly chooses a route for a primitive or suite;
there is no retry through another implementation. See [System One](docs/system-one.md).

Explicit diagnostics can probe undeclared support without changing configuration.
A model declared `chat=false` is never sent a generative primitive probe. There is
no automatic startup probing, config rewriting, or client retry. Probes request
short answers but do not impose a provider-independent token ceiling or cost
guarantee. Dashboard tests and suites run once; watch refreshes retain their results
without repeating inference.

## Shared limits and `sheetbend top`

```bash
sheetbend top
sheetbend top --once
sheetbend top --json
```

The live view identifies PID, application, tool, source, model, state, age, and
provider-reported token counts. One row represents one request, not one process.
It can see requests that began before the viewer opened. Closing the viewer has
no effect on callers. For notebook inspection, use `Runtime().snapshot()`:

```python
from sheetbend import Runtime

activity = Runtime().snapshot()
```

`requests_per_minute` is a rolling 60-second limit on admitted request starts.
`max_concurrent` covers active client requests through response consumption.
Catalog calls and all models of a source share both limits. Failed attempts count.

The bucket is **the canonical config-file path plus source name**, shared across
this user's participating processes on this host. Separate file-backed registries
share it. Symlink paths to the same file share it. Different source entries/config
files are deliberately not deduplicated. `Registry.from_dict()` has no shared file
identity and receives a private registry namespace; its activity is still visible
in `top`. Use a common config file for cross-application quotas.

Conflicting endpoint/auth-reference/boundary/limit definitions cannot reset a busy
bucket. Reload callers consistently and let recent starts age out of the 60-second
window. Different model capability declarations do not create extra request budgets.

The host-local SQLite ledger is also the activity source. Short transactions reserve
slots; no transaction remains open during inference or waiting. Runtime coordination
requires no daemon or background heartbeat thread; the optional gateway is a
separate foreground serving lifecycle. Dead-process cleanup checks PID **and process creation
time**, not an inactivity timeout that could evict a live, paused request. The next
request or snapshot performs cleanup. A runtime failure raises an error rather than
silently allowing unlimited traffic. Coordination is cooperative, not a security
boundary against applications deliberately bypassing Sheetbend.

Runtime directory precedence is `SHEETBEND_RUNTIME_DIR`, then
`$XDG_RUNTIME_DIR/sheetbend`, then the macOS local user temp directory or Linux
`/tmp/sheetbend-<uid>`. It must be a private 0700 directory on a **local** filesystem;
parents must already exist. Known network filesystem types are rejected, but this
check cannot identify every exotic mount. The database is private and boot-scoped; new requests remove prior-boot ledger files.
Do not delete or relocate runtime state while clients are active. All cooperating
applications and viewers must use the same runtime directory.

The ledger stores no prompts, response bodies, resolved credentials, URLs, input
paths, raw command lines, or exception messages. It retains active requests and up
to 1,000 recent completions for ten minutes, pruning during activity. Recent-start
accounting is separate, so pruning the display does not erase a rate budget. SQLite
can retain previously used disk pages; this is bounded operational state, not a
forensic erasure guarantee or an audit log.

`waiting` means waiting for a Sheetbend permit. `running` means admitted;
`streaming` begins after the first yielded upstream event. `done` means the client
consumed the response, not that its content passed application validation. Failed,
cancelled, and abandoned requests remain distinguishable. Token values stay `?`
until reported, usually at completion. No guessed live token counter.

Separate users and cluster nodes have separate coordination domains. A shared NFS
home does not turn this into a cluster-wide quota service. Provider quotas remain
authoritative. No token-per-minute limits, fairness guarantee, or cluster-wide
ledger. Explicit gateway routes may compose multiple hosts, with independent
accounting at each hop; see [networking](docs/networking.md).
`timeout_seconds` is the network operation/inactivity timeout, not a total request
or queue deadline. Consume or close streams before starting work that would exceed
their shared concurrency limit.

## Development

```bash
python -m pip install -e '.[llm,gateway,dev]'
SHEETBEND_REQUIRE_LLM_TESTS=1 SHEETBEND_REQUIRE_GATEWAY_TESTS=1 pytest
ruff check .
python -m pip wheel --no-deps --wheel-dir dist .
```

Tests and builds are run locally; no GitHub Actions workflow is installed.
The commands above require the actual LLM/SDK integration and gateway
dependencies. Gateway tests use actual Uvicorn,
HTTPX, subprocesses, and two-hop HTTP routing, with synthetic loopback upstreams.
Keychain tests substitute the OS command; they are not live macOS access tests.
Core tests use real SQLite, spawned processes, and loopback
HTTP; adapter unit tests are explicitly labeled test doubles. The actual integration
module separately covers LLM prompting, schemas, conversations, streaming, tools,
vision, auth, and telemetry. Without the optional extra it is skipped locally,
which is not an integration pass.

`pyproject.toml` is the sole authored package version. The config, check,
check-report, activity, reasoning-plan, dashboard, and four System One task/result/
case/evaluation schemas are packaged with `py.typed`. The experimental API and
Apache-2.0 license remain. See [the branding notes](docs/branding.md) for
the SVG logo assets and their knot construction.

### Implementation references

- [XDG Base Directory Specification](https://specifications.freedesktop.org/basedir/latest/)
- [LLM Python API](https://llm.datasette.io/en/stable/python-api.html)
- [LLM 0.35 OpenAI-compatible implementation](https://github.com/simonw/llm/blob/0.35/llm/default_plugins/openai_models.py)
- [SQLite WAL and its same-host limitation](https://www.sqlite.org/wal.html)
- [psutil process identity](https://psutil.readthedocs.io/en/latest/)
