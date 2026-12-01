"""A named intelligence endpoint, its declarations, and its useful workflow stages."""

from collections.abc import Collection, Iterator, Mapping
from contextlib import contextmanager
from copy import deepcopy
import os
from pathlib import Path
import ssl
from typing import TYPE_CHECKING, Any

import httpx

from .errors import CredentialError, DependencyError, ProbeError, SelectionError
from .credentials import CredentialStore, header_secret
from .config import load_schema, _apply_defaults
from .runtime.runtime import _Admission
from .runtime.process import caller_labels
from .reasoning import ReasoningPlan, resolve_reasoning, validate_reasoning_choice

if TYPE_CHECKING:
    import llm
    from .check_result import CheckResult, CheckReport


class Source:
    """A registry-owned source. Obtain instances with Registry.source().

    Definitions have already passed the registry's validation barrier. Source
    owns no persistent network resources; connect() gives those an explicit scope.
    """

    def __init__(
        self, name: str, definition: Mapping[str, Any], *, base_dir: Path, namespace: str,
        credentials: CredentialStore | None = None,
    ) -> None:
        self._name = name
        self._definition = deepcopy(dict(definition))
        self._base_dir = base_dir
        self._credentials = credentials or CredentialStore({}, base_dir)
        runtime_definition = deepcopy(dict(definition))
        reference = definition["auth"].get("credential")
        if reference is not None:
            spec = self._credentials.definition(reference)
            if spec["provider"] == "file":
                path = Path(spec["path"]).expanduser()
                spec["path"] = str(path if path.is_absolute() else base_dir / path)
            runtime_definition["credential_reference"] = spec
        self._admission = _Admission(namespace, name, runtime_definition)

    @property
    def name(self) -> str:
        return self._name

    @property
    def scope(self) -> str:
        return self._definition["scope"]

    @property
    def organization(self) -> str | None:
        return self._definition.get("organization")

    @property
    def default_model(self) -> str:
        return self._definition["default_model"]

    @property
    def base_url(self) -> str:
        return self._definition["base_url"]

    def to_dict(self) -> dict[str, Any]:
        """Copy the source's normalized definition, not resolved credentials."""
        return deepcopy(self._definition)

    def resolve_auth(self) -> dict[str, str]:
        """Resolve configured auth to HTTP headers; returned values may be secrets.

        Nothing is cached, printed, written, or looked up in another client's key
        store. ``bearer-placeholder`` returns the fixed non-secret value
        ``Authorization: Bearer sheetbend`` for endpoints that require bearer-shaped
        authentication without validating a credential. Reconnect after rotating a
        real secret.
        """
        auth = self._definition["auth"]
        if auth["type"] == "none":
            return {}
        if auth["type"] == "bearer-placeholder":
            return {"Authorization": "Bearer sheetbend"}
        if "credential" in auth:
            secret = self._credentials.resolve(auth["credential"])
        else:
            env = auth["env"]
            secret = os.environ.get(env)
            if not secret:
                raise CredentialError(f"Source {self.name!r}: set environment variable {env}.")
            secret = header_secret(secret)
        if auth["type"] == "bearer":
            return {"Authorization": f"Bearer {secret}"}
        return {auth["header"]: secret}

    def _tls_context(self) -> ssl.SSLContext:
        bundle = self._definition.get("ca_bundle")
        if bundle is None:
            return ssl.create_default_context()
        path = Path(bundle).expanduser()
        if not path.is_absolute():
            path = self._base_dir / path
        try:
            return ssl.create_default_context(cafile=str(path))
        except (OSError, ssl.SSLError) as exc:
            raise CredentialError(f"Source {self.name!r}: cannot load configured CA bundle.") from exc

    @property
    def model_names(self) -> tuple[str, ...]:
        """Configured server model IDs, not a remotely discovered catalog."""
        return tuple(self._definition["models"])

    def _selected_model(self, model: str | None, *, probe: bool = False) -> str:
        selected = self.default_model if model is None else model
        if (not isinstance(selected, str) or not selected.strip()
                or any(ord(c) < 32 or ord(c) == 127 for c in selected)):
            raise ValueError("model must be a printable, nonempty model identifier.")
        if not probe and selected not in self._definition["models"]:
            raise SelectionError(f"Model {selected!r} is not configured for source {self.name!r}.")
        return selected

    def _model_definition(self, model: str, *, probe: bool = False) -> dict[str, Any]:
        selected = self._selected_model(model, probe=probe)
        if selected in self._definition["models"]:
            return deepcopy(self._definition["models"][selected])
        # An explicit probe may try an unconfigured ID, using schema defaults,
        # never another model's declarations.
        definition: dict[str, Any] = {}
        schema = load_schema()
        _apply_defaults(definition, schema["$defs"]["model"], schema)
        return definition

    def resolve_reasoning(
        self, reasoning: str | None = None, *, model: str | None = None,
    ) -> ReasoningPlan:
        """Inspect the selected model's reasoning plan without opening a connection.

        None uses the configured default; "provider" explicitly sends no override.
        Unsupported requirements raise rather than silently changing their meaning.
        The model must be configured. The returned plan owns immutable scalar data.
        """
        selected = self._selected_model(model)
        definition = self._model_definition(selected)
        return resolve_reasoning(
            definition["reasoning"], source=self.name, model=selected, requested=reasoning,
        )

    def list_models(
        self, *, application: str | None = None, tool: str | None = None,
        timeout_seconds: float | None = None, queue_timeout_seconds: float | None = None,
        _headers: Mapping[str, str] | None = None,
    ) -> list[str]:
        """Explicitly GET the endpoint's /models catalog, without generating text.

        A catalog is not proof that a particular model can run. No pagination,
        cross-origin links, redirects, retries, or inferred alternative paths.
        """
        application, tool = caller_labels(application, tool)
        headers = self.resolve_auth() if _headers is None else dict(_headers)
        with httpx.Client(
            headers=headers,
            timeout=self._definition["timeout_seconds"] if timeout_seconds is None else timeout_seconds,
            verify=self._tls_context(),
            trust_env=False,
            follow_redirects=False,
        ) as client, self._admission.acquire(
            model=None, operation="models", application=application, tool=tool,
            wait_timeout=queue_timeout_seconds
        ):
            from .wire import read_json_response
            with client.stream("GET", self.base_url.rstrip("/") + "/models") as response:
                response.raise_for_status()
                body = read_json_response(response, limit=1048576)
        if self._definition["catalog_format"] == "typesafe":
            if not isinstance(body, dict) or not isinstance(body.get("models"), list):
                raise ProbeError("The TypeSafe catalog must contain a models array.")
            rows = body["models"]
            if any(not isinstance(row, dict) or not isinstance(row.get("name"), str) for row in rows):
                raise ProbeError("Each TypeSafe catalog entry must have a string name.")
            return [row["name"] for row in rows]
        if not isinstance(body, dict) or not isinstance(body.get("data"), list):
            raise ProbeError("The model catalog must contain a data array.")
        models = body["data"]
        if any(not isinstance(row, dict) or not isinstance(row.get("id"), str) for row in models):
            raise ProbeError("Each model-catalog entry must have a string id.")
        return [row["id"] for row in models]

    @contextmanager
    def connect(
        self, model: str | None = None, *, requires: Collection[str] = (),
        reasoning: str | None = None,
        application: str | None = None, tool: str | None = None,
    ) -> Iterator["llm.KeyModel"]:
        """Yield an LLM model with explicit lifetime and model capability requirements.

        The model must be configured. Requirements check declarations without
        sending probes; nothing reroutes or falls back. Labels describe the caller
        in host-local telemetry, not model tools or security identities. Consume
        lazy responses inside this context and finish workers before leaving it.
        reasoning=None uses this model's configured default. Explicit choices bind
        the connection; "provider" sends no override. Unsupported choices fail before
        credentials, integration imports, runtime admission, or network requests.
        """
        selected = self._selected_model(model)
        capabilities = self._model_definition(selected)["capabilities"]
        if requires is None or isinstance(requires, str):
            raise TypeError("requires must be a collection of capability names.")
        requirements = set(requires)
        if "system_one" in requirements:
            raise SelectionError("Use Source.decide() for the System One interface, not connect().")
        requirements.add("chat")
        unknown = requirements - capabilities.keys()
        if unknown:
            raise ValueError(f"Unknown capabilities: {sorted(unknown)}")
        missing = {name for name in requirements if not capabilities[name]}
        if missing:
            raise SelectionError(f"Model {selected!r} does not declare: {', '.join(sorted(missing))}.")
        application, tool = caller_labels(application, tool)
        with self._connect(
            selected, reasoning=reasoning, application=application, tool=tool,
        ) as connected:
            yield connected

    @contextmanager
    def _connect(
        self, model: str, *, probe_capability: str | None = None, probe: bool = False,
        reasoning: str | None = None,
        application: str | None = None, tool: str | None = None,
    ) -> Iterator["llm.KeyModel"]:
        definition = self._model_definition(model, probe=probe)
        capabilities = definition["capabilities"]
        plan = resolve_reasoning(
            definition["reasoning"], source=self.name, model=model, requested=reasoning,
        )
        efforts = tuple(definition["reasoning"].get("values", {}).values())
        if probe_capability is not None:
            capabilities[probe_capability] = True
        try:
            from .llm_adapter import connected_model
        except ImportError as exc:
            raise DependencyError("LLM integration requires: pip install 'sheetbend[llm]'") from exc
        with connected_model(
            self, model=model, capabilities=capabilities, reasoning_plan=plan,
            reasoning_efforts=efforts, application=application, tool=tool,
        ) as connected:
            yield connected

    def system_one(
        self, task: Mapping[str, Any], *, model: str | None = None,
        implementation: str | None = None, reasoning: str | None = None,
        application: str | None = None, tool: str | None = None,
    ) -> dict[str, Any]:
        """Execute a versioned System One task through one declared model interface.

        ``task`` contains ``schema_version=1``, JSON ``state``, and named
        ``questions``. See the packaged system-one-task/result schemas and
        docs/system-one.md for the six question types and normalized answers.
        All definitions and capabilities are checked before credentials or IO.

        One task makes one request. None selects native only when every question
        is native-compatible and that capability is declared, otherwise JSON chat.
        Explicit choices are native/json_schema; no splitting, retries, repair,
        fallback, or command execution. The input is never mutated. Reasoning
        controls apply to JSON chat; a native task rejects explicit controls.
        """
        return self._system_one(
            task, model=model, implementation=implementation, reasoning=reasoning,
            application=application, tool=tool,
        )

    def _system_one(
        self, task: Mapping[str, Any], *, model: str | None = None,
        implementation: str | None = None, reasoning: str | None = None,
        application: str | None = None, tool: str | None = None, probe: bool = False,
    ) -> dict[str, Any]:
        """Shared execution path; only fixed diagnostics may probe undeclared support."""
        from .tasks import execute_task

        return execute_task(
            self, task, model=model, implementation=implementation, reasoning=reasoning,
            application=application, tool=tool, probe=probe,
        )

    def evaluate_system_one(
        self, case: Mapping[str, Any], *, model: str | None = None,
        implementation: str | None = None, reasoning: str | None = None,
        application: str | None = None, tool: str | None = None,
    ) -> dict[str, Any]:
        """Execute one task and compare its answers with a separate expected record.

        The versioned case has ``task`` and ``expected`` fields; optional
        ``tolerances`` apply only to score questions. Expected values are validated
        before IO and never sent to the model. Returns the normalized result and
        a Boolean check per answer; invalid definitions/responses raise rather
        than becoming an incorrect-answer score. No content is persisted.
        """
        from .cases import evaluate_case

        return evaluate_case(
            self, case, model=model, implementation=implementation, reasoning=reasoning,
            application=application, tool=tool,
        )

    def check(
        self, *, test: str = "models", model: str | None = None, reasoning: str | None = None,
        implementation: str | None = None,
    ) -> "CheckResult":
        """Run one explicit synthetic diagnostic; it never changes declarations.

        Generation probes may incur cost. Explicit model IDs may be unconfigured.
        Tools only validates a proposed harmless call; it does not execute code.
        reasoning applies only to generation, using the same declared model control
        as connect(). A passing check does not prove that hidden reasoning stopped.
        Primitive checks accept implementation="native" or "json_schema"; None
        selects native for its three supported primitives when declared, otherwise
        JSON chat. Failures never trigger another implementation or model.
        """
        from .checks import check_source
        from .system_one import PRIMITIVES

        validate_reasoning_choice(reasoning)
        if implementation not in {None, "native", "json_schema"}:
            raise ValueError("implementation must be native or json_schema.")
        if implementation is not None and test not in PRIMITIVES:
            raise ValueError("implementation applies only to System One primitive checks.")
        if test in {"models", "credentials", "system_one"} and reasoning is not None:
            raise ValueError("This check does not generate chat; do not set reasoning.")
        return check_source(
            self, test=test, model=self._selected_model(model, probe=True), reasoning=reasoning,
            implementation=implementation,
        )

    def check_system_one(
        self, *, model: str | None = None, reasoning: str | None = None,
        implementation: str | None = None,
    ) -> "CheckReport":
        """Check all six System One primitives, retaining every success and failure.

        Each primitive sends at most one synthetic request. Unsupported primitives
        fail without network access; the full suite never omits them. Reasoning
        applies only to JSON chat members. Results record the selected transport,
        not a certification, and never mutate capability declarations.
        """
        from .check_result import CheckReport
        from .system_one import PRIMITIVES, select_implementation

        validate_reasoning_choice(reasoning)
        if implementation not in {None, "native", "json_schema"}:
            raise ValueError("implementation must be native or json_schema.")
        selected = self._selected_model(model, probe=True)
        results = []
        for test in PRIMITIVES:
            via = select_implementation(self, model=selected, test=test,
                                        implementation=implementation)
            results.append(self.check(
                test=test, model=selected, implementation=via,
                reasoning=reasoning if via == "json_schema" else None,
            ))
        return CheckReport(tuple(results))

    def check_all(
        self, *, model: str | None = None, reasoning: str | None = None,
    ) -> "CheckReport":
        """Run interface and primitive probes applicable to the model's interfaces.

        Unlike ordinary operations this diagnostic intentionally collects failures.
        All capability probes run, including undeclared capabilities. No config edits.
        reasoning applies only to chat probes, never catalogs or native decisions.
        """
        from .check_result import CheckReport
        from .system_one import PRIMITIVES, select_implementation
        validate_reasoning_choice(reasoning)
        selected = self._selected_model(model, probe=True)
        results = []
        for test in self._check_tests(selected):
            native = test in {"models", "system_one"} or (
                test in PRIMITIVES
                and select_implementation(self, model=selected, test=test) == "native"
            )
            results.append(self.check(test=test, model=selected,
                                      reasoning=None if native else reasoning))
        return CheckReport(tuple(results))

    def _check_tests(self, model: str) -> tuple[str, ...]:
        from .system_one import PRIMITIVES, NATIVE_PRIMITIVES

        definition = self._model_definition(model, probe=True)
        caps = definition["capabilities"]
        tests = ("models",)
        if caps["chat"]:
            tests += ("text", "schema", "stream", "tools", "vision")
        if caps["system_one"]:
            tests += ("system_one",)
        if caps["chat"]:
            tests += PRIMITIVES
        elif caps["system_one"]:
            tests += NATIVE_PRIMITIVES
        return tests

    def decide(
        self, state: Any, questions: Mapping[str, Any], *, model: str | None = None,
        application: str | None = None, tool: str | None = None, _probe: bool = False,
    ) -> dict[str, Any]:
        """Call the native System One interface. Probabilities are not a calibration guarantee."""
        from .wire import prepare_system_one, read_json_response, validate_answers, token_usage
        selected = self._selected_model(model, probe=_probe)
        definition = self._model_definition(selected, probe=_probe)
        if not definition["capabilities"]["system_one"] and not _probe:
            raise SelectionError("Selected model does not declare system_one.")
        payload = prepare_system_one({"model": selected, "state": state, "questions": dict(questions)})
        application, tool = caller_labels(application, tool)
        headers = self.resolve_auth()
        with httpx.Client(headers=headers, verify=self._tls_context(), trust_env=False,
                          follow_redirects=False, timeout=self._definition["timeout_seconds"]) as client:
            with self._admission.acquire(model=selected, operation="system_one",
                                         application=application, tool=tool) as request:
                with client.stream("POST", self.base_url.rstrip("/") + "/systemone",
                                   json=payload) as response:
                    if not response.is_success:
                        raise ProbeError(f"Provider returned HTTP {response.status_code}.")
                    result = read_json_response(response)
                validate_answers(payload, result)
                input_tokens, output_tokens = token_usage(result)
                request.finish("done", input_tokens=input_tokens, output_tokens=output_tokens)
                return result

    def __repr__(self) -> str:
        return f"Source(name={self.name!r}, scope={self.scope!r}, model={self.default_model!r})"
