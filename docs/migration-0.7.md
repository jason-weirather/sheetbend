# Upgrading to 0.7

Keep the existing `schema_version=2` configuration. No new capability flags or
inference endpoints are required. Restart notebook kernels and other running
callers after upgrading the package.

## System One primitive diagnostics

Six individually selectable checks are added: `predicate`, `choice`, `score`,
`rank`, `extract`, and `compose`.

```bash
sheetbend check studio --suite system_one --json
sheetbend check studio --test rank
sheetbend check studio --suite system_one --implementation json_schema --reasoning off
sheetbend dashboard --suite system_one --source studio --watch
```

Python callers use `source.check(test="rank")` or
`source.check_system_one()`. The latter returns a `CheckReport` with six results.
Use `implementation="json_schema"` or `implementation="native"` to choose an
implementation explicitly. Without an override, the first three primitives use
native decisions when `system_one` is declared; otherwise they use JSON-schema
chat. The other three always require chat. There is no retry through another
implementation after a failure.

`--test system_one` retains the original native-interface smoke test. The
`capabilities.system_one` flag and `Source.decide()` also keep their native
`/systemone` meaning. Existing wire question types remain `noul`, `choice`, and
`score`. The new test name `predicate` maps to `noul` on that route. Setting
`system_one=true` is unnecessary for chat-based primitive checks. Keeping that
flag specific to the native endpoint avoids claiming that a model server accepts
`/systemone` merely because its chat model can produce a correct structured answer.
A Qwen deployment with Chat Completions and JSON-schema output can run all six
primitives without a native endpoint or a new configuration flag.

## Behavior to account for

- `--all` now runs more inference requests. Chat-capable models add six primitive
  checks. Native-only models add the three native-compatible primitives to catalog
  and native smoke checks. Select individual tests for a smaller diagnostic run.
- The complete System One suite always reports all six primitives. A native-only
  model records unsupported failures for `rank`, `extract`, and `compose`, making
  the limits visible instead of omitting them.
- Reasoning controls apply to JSON-schema generation. A suite passes no chat
  reasoning parameter to native members. For a controlled chat comparison, use
  `--implementation json_schema --reasoning off` with a model that declares a
  compatible reasoning control.
- `--test`, `--suite`, and `--all` are exclusive. `--implementation` is available
  only for an individual primitive or the System One suite.
- The check/report JSON vocabulary includes the new primitive names and
  implementation metadata. Dashboard snapshots retain separate primitive results.
  Consumers validating these outputs must use the updated packaged schemas.
- Dashboard tests and suites run once per explicit invocation. Catalog probes and
  watch refreshes do not repeat inference. A non-watch explicit failed test or
  suite exits 1 in both plain and JSON output modes.

All tests use fixed synthetic inputs and local answer validation. Their correctness
checks are a stronger diagnostic than accepting any well-formed response, but do
not qualify models on real application workloads or estimate calibration. There is
no persistent evaluation store or new general-purpose inference wrapper in this
release. See [System One primitives](system-one.md) for the test tasks and limits.
