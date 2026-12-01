# System One primitives

Sheetbend 0.7 tests six bounded intellectual operations independently of their
transport: `predicate`, `choice`, `score`, `rank`, `extract`, and `compose`.
Each diagnostic sends fixed synthetic input and checks the answer's structure and
correctness. Applications can compare the operations they need without treating
JSON-schema support alone as evidence that a model can perform them.

The existing **`capabilities.system_one` flag still means the native `/systemone`
interface**. It does not declare all six primitives, and a chat model does not need
that flag to run the System One suite. No configuration migration is needed.

| Primitive | Operation | JSON-schema chat | Native System One |
| --- | --- | --- | --- |
| `predicate` | Determine whether something is true. | Supported | Uses `noul` |
| `choice` | Select from enumerated alternatives. | Supported | Uses `choice` |
| `score` | Evaluate against a defined scale. | Supported | Uses `score` |
| `rank` | Order alternatives by a criterion. | Supported | Unsupported |
| `extract` | Recover structured information from unstructured input. | Supported | Unsupported |
| `compose` | Construct a solution within a defined schema and constraints. | Supported | Unsupported |

This release expands **testing**, not the general inference API. Applications
continue to use `Source.connect()` with LLM's schemas/tools for chat, and
`Source.decide()` for native typed decisions. There are no new general-purpose
`predicate()` or `compose()` inference wrappers.

For a chat model, declare the deployed interfaces you have verified:

```toml
[sources.studio.models."YOUR_CHAT_MODEL_ID"]
capabilities = { chat = true, json_schema = true }
```

Leave `system_one` at its default false unless that deployment also implements
the native `/systemone` endpoint. A Qwen model served through Chat Completions can
run all six tests through JSON-schema chat. If you request `reasoning="off"`, also
configure the appropriate [reasoning control](reasoning.md) for its deployment.
Explicit diagnostics can probe JSON-schema support before it has been declared;
a successful test never turns the flag on automatically.

## Run the suite or one primitive

```bash
# Six individual results, in the order shown above.
sheetbend check studio --model YOUR_MODEL_ID --suite system_one
sheetbend check studio --model YOUR_MODEL_ID --suite system_one --json

# One primitive, useful while diagnosing a failure.
sheetbend check studio --model YOUR_MODEL_ID --test rank
sheetbend check studio --model YOUR_MODEL_ID --test extract --json

# Force the same chat implementation when comparing different deployments.
sheetbend check studio --model YOUR_MODEL_ID --suite system_one --implementation json_schema --reasoning off
```

`--test`, `--suite`, and `--all` are mutually exclusive. `--implementation` accepts
`native` or `json_schema` and is valid only for a primitive test or the System One
suite. `--allow-external` is still required for a CLI check against an external
source. The suite keeps every result and exits with failure if any primitive fails.

Without an implementation override, selection is deterministic for each primitive:

1. `predicate`, `choice`, and `score` use the native interface when the selected
   model declares `system_one=true`.
2. Otherwise the primitive uses JSON-schema chat. `rank`, `extract`, and `compose`
   always need this implementation.

There is no retry through a different implementation after a request fails. A
model exposing both interfaces may therefore use native decisions for the first
three primitives and chat for the other three in one default suite. Choose
`--implementation json_schema` to compare all six through chat. Choose
`--implementation native` with an individual `predicate`, `choice`, or `score`
test to exercise the native route explicitly.

A model with `chat=false` cannot run the JSON-schema implementation. The complete
six-primitive suite on a native-only model therefore reports failures for `rank`,
`extract`, and `compose`; it does not silently omit them or send chat requests.
Likewise, forcing `native` for the full suite leaves those three unsupported.
Unsupported routes fail before credential lookup or network work.

`--all` is the broader diagnostic collection. Chat-capable models run the catalog,
the existing text/schema/stream/tools/vision probes, and all six primitives. Models
declaring `system_one` also run the existing native-interface smoke test. A
decision-only model runs the catalog, that native smoke test, and the three
native-compatible primitives. Use `--suite system_one` when the question is
specifically whether all six operations work.

### Reasoning controls

JSON-schema primitive tests use the same declared reasoning controls as
`Source.connect()`. Omitting `--reasoning` uses the model's configured default;
System One testing does not implicitly disable thinking. `--reasoning off` must
be supported by that deployment's reasoning declaration.

Native requests have no chat reasoning parameter. In a suite or `--all` report,
the requested reasoning mode applies only to chat members. When testing one native
primitive, omit `--reasoning`; choose `--implementation json_schema` to test that
primitive with an explicit chat reasoning mode. The legacy `--test system_one`
native smoke test also rejects `--reasoning`.

## Programmatic checks

```python
from sheetbend import Registry

source = Registry.from_file().source("studio", allowed_scopes=("local",))

report = source.check_system_one(
    model="YOUR_MODEL_ID",
    implementation="json_schema",
    reasoning="off",
)
for result in report.results:
    print(result)
    print(result.implementation, result.declared)

if not report.ok:
    print("At least one System One primitive failed.")

one = source.check(test="extract", model="YOUR_MODEL_ID")
record = one.to_dict()
```

`Source.check_system_one()` returns a `CheckReport` containing six `CheckResult`
objects. Each record identifies the primitive, selected implementation, prior
declaration, observation time, elapsed seconds, and pass/fail result. `declared`
refers to the selected transport capability (`system_one` or `json_schema`),
not a certification of the intellectual operation. It is `null` for an
unconfigured diagnostic model. Results do not update model declarations.

The JSON-schema route needs the `llm` extra and uses ordinary Chat Completions with
a schema and streaming disabled. Native checks do not import LLM. Explicit checks
may test undeclared transport support or an unconfigured model ID, using that ID's
own defaults; they never borrow a different model's capabilities or reasoning plan.

All requests use the source's existing authentication, TLS, scope restrictions,
admission limits, and content-free runtime accounting. Each primitive sends one
request, which may contain more than one fixed example. Elapsed seconds cover the
client-observed diagnostic duration, including overhead and waiting.

## What passing establishes

The suite checks a small, fixed set of simple cases:

| Primitive | Synthetic correctness check |
| --- | --- |
| `predicate` | Correctly judge both readiness and a false archival claim about a ready, unarchived package. |
| `choice` | Distinguish listing a directory from deleting a file using the supplied operation labels. |
| `score` | Score the presence of a title and summary on the supplied 0-2 scale, checking both endpoints. |
| `rank` | Order three items by their stated urgency, with every item present exactly once. |
| `extract` | Recover a nested person's name and two filenames, leaving an absent email as `null`. |
| `compose` | Propose a sort-then-duplicate-selection pipeline for unsorted lines without a write or deletion step. |

A valid but incorrect enum, a duplicate ranking item, fabricated extraction data,
or a structurally valid but unsuitable pipeline fails. The expected semantic
answer is not forced by a constant in the response schema. Composition checks
inspect proposed structure and constraints without executing commands or tools.

Native predicate checks require the true answer to be above 0.5 and the false
answer below 0.5; a tie fails. Native score checks allow an absolute error of 0.25
from each expected endpoint on the 0-2 scale. These are fixed diagnostic acceptance
rules, not calibration estimates. Generated chat Booleans and scores are not
treated as probabilities.

A pass does not establish accuracy on real application inputs, robustness, a
latency target, or single-pass execution. Use application-specific datasets to
qualify a model for work in `any` or another consumer. Keep safety and execution
authorization in deterministic application code.

The normal automated test suite verifies these diagnostics with synthetic local
providers. It does not certify a live model. Run the commands above against the
actual endpoint, model, quantization, and reasoning configuration being considered.

## Dashboard

```bash
sheetbend dashboard --suite system_one --source studio --model YOUR_MODEL_ID
sheetbend dashboard --suite system_one --source studio --model YOUR_MODEL_ID --implementation json_schema --reasoning off --json
sheetbend dashboard --test compose --source studio --model YOUR_MODEL_ID --watch
```

The selected test or suite runs once. The dashboard retains separate primitive
results for that session; watch refreshes and catalog probes never rerun inference.
`--probe` continues to read only credential access and catalogs. It does not qualify
models or run the System One suite. Dashboard observations are not a persistent
qualification database. A non-watch invocation with an explicit failed test or
suite exits 1, including when its output is JSON.

## Native interface retained from 0.6

```toml
[sources.studio.models."YOUR_DECISION_MODEL_ID"]
capabilities = { chat = false, streaming = false, system_one = true }
```

`system_one` defaults to false. `chat` defaults to true for existing configurations;
set it false for decision-only models. `system_one=true` declares typed decisions
at `POST <base_url>/systemone`. It does not mean chat with thinking disabled.

The implemented contract is the text/JSON `state` plus named `questions` subset of
the [TypeSafe System One HTTP API](https://api.typesafe.ai/docs). Its question types
remain `noul`, `choice`, and `score`. The diagnostic name `predicate` maps to `noul`
internally; it does not rename the wire contract. Installed server and model support
must be checked. No `rank`, `extract`, or `compose` questions are invented for that
endpoint, and no image assets, box questions, multipart, or `/decisions` translation
are added.

```python
from sheetbend import Registry

source = Registry.from_file().source("studio", allowed_scopes=("local",))
result = source.decide(
    state="The user asks to list the current working directory.",
    questions={
        "read_only": {
            "type": "noul",
            "instructions": "The requested operation is read-only.",
        },
        "operation": {
            "type": "choice",
            "instructions": "Classify the operation.",
            "criteria": {"read": "Read existing state", "write": "Change stored state"},
        },
    },
    model="YOUR_DECISION_MODEL_ID",
    application="any",
    tool="classify-operation",
)
print(result["answers"])
```

`Source.decide()` checks the native declaration before credentials or network work
and records a `system_one` request in `sheetbend top`. Use `Source.connect()` for
chat; `connect(requires={"system_one"})` directs callers to the native interface.

Requests accept exactly `model`, `state`, and `questions`; state is a string,
object, or array. Each of 1-64 questions has a type and string instructions.
`noul` optionally takes true/false description criteria. `choice` takes 2-255
unique names as a list or description mapping. `score` takes an ordered list of
2-255 level descriptions. Providers may impose smaller limits.

Responses must answer every question with its matching type. Noul values and
option probabilities must be finite and in [0,1]. Choice options must match the
request; score distributions use zero-based string level keys. Distributions must
sum to approximately one (absolute tolerance 0.01), and scores must lie on the
requested scale. These are structural checks, not statistical calibration tests.
Provider response fields are retained. Only reported usage counts are recorded;
missing counts remain unknown rather than being guessed as zero.

### Native smoke test versus primitive suite

```bash
sheetbend check studio --model YOUR_DECISION_MODEL_ID --test system_one
sheetbend dashboard --test system_one --source studio --model YOUR_DECISION_MODEL_ID
```

These existing commands retain their original meaning: send one synthetic `noul`
question and validate a native typed response. They do not run the six-primitive
suite or check intellectual correctness. An explicit native smoke test may probe
an undeclared model without changing config. Use `--suite system_one` for the new
per-primitive correctness checks.

## Gateway and catalogs

Add a named route and explicitly grant it to a client:

```toml
[gateway.routes.decision]
source = "studio"
model = "YOUR_DECISION_MODEL_ID"

# Include "decision" in the intended gateway.clients.NAME.routes list.
```

Native decisions use `/v1/systemone` with `model="decision"` and that client's
gateway bearer token. JSON-schema checks use `/v1/chat/completions` through a
route declaring chat and JSON-schema support. The gateway continues to enforce
its route's declared capabilities even when a downstream diagnostic explicitly
probes an undeclared capability. No client-selected upstream model is permitted.
`run --adapter sheetbend` exports the alias `selected` for the chosen model.

The default `catalog_format="openai"` reads `data[].id`. A TypeSafe deployment
using `models[].name` can declare `catalog_format="typesafe"` on the source.
The catalog path remains `<base_url>/models`. No alternate URL or catalog format
is guessed.
