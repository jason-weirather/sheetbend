"""Offline fixtures. The integration server only binds loopback."""

from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from typing import Any

import pytest


@pytest.fixture
def config() -> dict[str, Any]:
    return {
        "schema_version": 2,
        "default_source": "local",
        "sources": {
            "local": {
                "protocol": "openai-compatible",
                "base_url": "http://127.0.0.1:8000/v1",
                "default_model": "test-model",
                "scope": "local",
                "auth": {"type": "none"},
                "models": {"test-model": {}, "another-model": {}},
            }
        },
    }


@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("SHEETBEND_CONFIG", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    return tmp_path


@pytest.fixture
def primitive_chat_reply():
    """Independent loopback answers for the documented synthetic primitive tasks."""
    answers = {
        "predicate": {"ready": True, "archived": False},
        "choice": {"listing": "read", "removal": "delete"},
        "score": {"complete": 2, "empty": 0},
        "rank": {"order": ["B", "A", "C"]},
        "extract": {"person": {"name": "Nora Velez", "email": None},
                    "files": ["alpha.csv", "beta.csv"]},
        "compose": {"steps": [{"tool": "sort", "arguments": []},
                              {"tool": "uniq", "arguments": ["-d"]}]},
    }

    def reply(body):
        for message in body.get("messages", []):
            content = message.get("content")
            if not isinstance(content, str):
                continue
            for name, answer in answers.items():
                if content.startswith(f"System One primitive check: {name}.\n"):
                    return json.dumps(answer)
        return None

    return reply


@pytest.fixture
def primitive_native_reply():
    def reply(body):
        answers = {}
        for name, question in body["questions"].items():
            kind = question["type"]
            if kind == "noul":
                answers[name] = {"type": kind, "noul": 0.1 if name == "archived" else 0.75}
            else:
                options = (list(question["criteria"]) if kind == "choice"
                           else [str(i) for i in range(len(question["criteria"]))])
                correct = {"listing": "read", "removal": "delete",
                           "complete": "2", "empty": "0"}.get(name, options[0])
                answers[name] = {
                    "type": kind,
                    "probabilities": {option: float(option == correct) for option in options},
                    "confidence": 1.0,
                    ("choice" if kind == "choice" else "score"):
                        correct if kind == "choice" else float(correct),
                }
        return {"model": body["model"], "answers": answers,
                "usage": {"input_tokens": 8, "output_tokens": 0}}

    return reply


@pytest.fixture
def endpoint(primitive_chat_reply, primitive_native_reply) -> Iterator[dict[str, Any]]:
    state: dict[str, Any] = {"requests": [], "status": 200, "content": None}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: object) -> None:
            pass

        def do_GET(self) -> None:
            self.respond(None)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length))
            self.respond(body)

        def respond(self, body: dict[str, Any] | None) -> None:
            state["requests"].append({
                "method": self.command, "path": self.path,
                "headers": dict(self.headers), "body": body,
            })
            status = state["status"]
            if status != 200:
                payload = {"error": {"message": "DO_NOT_PRINT_PROVIDER_BODY", "type": "test"}}
            elif body is None:
                payload = {"data": [{"id": "test-model"}, {"id": "another-model"}]}
            elif self.path == "/v1/systemone":
                payload = primitive_native_reply(body)
                if state.get("invalid_native"):
                    payload["answers"] = {}
            else:
                content = state["content"]
                if content is None:
                    content = primitive_chat_reply(body)
                if content is None:
                    content = '{"ok":true}' if "response_format" in body else "OK"
                    if any(isinstance(m.get("content"), list) and any(
                        part.get("type") == "image_url" for part in m["content"]
                    ) for m in body["messages"]):
                        content = "green"
                payload = {
                    "id": "chatcmpl-test", "object": "chat.completion", "created": 1,
                    "model": body["model"],
                    "choices": [{"index": 0, "message": {"role": "assistant", "content": content},
                                 "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
                }
                if body.get("tools") and state.get("tool_calls", True):
                    payload["choices"][0]["message"]["tool_calls"] = [{
                        "id": "call-test", "type": "function",
                        "function": {"name": "sheetbend_probe", "arguments": '{"ok":true}'},
                    }]
                    payload["choices"][0]["finish_reason"] = "tool_calls"
            self.send_response(status)
            if "location" in state:
                self.send_header("Location", state["location"])
            if status == 200 and body is not None and body.get("stream"):
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for text in [content, ""]:
                    chunk = {
                        "id": "chatcmpl-test", "object": "chat.completion.chunk", "created": 1,
                        "model": body["model"],
                        "choices": [{"index": 0, "delta": {"content": text},
                                     "finish_reason": None if text else "stop"}],
                    }
                    if not text:
                        chunk["usage"] = payload["usage"]
                    self.wfile.write(("data: " + json.dumps(chunk) + "\n\n").encode())
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
            else:
                data = json.dumps(payload).encode()
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    state["base_url"] = f"http://127.0.0.1:{server.server_port}/v1"
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture(autouse=True)
def isolated_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("SHEETBEND_RUNTIME_DIR", str(tmp_path / "runtime"))


def pytest_sessionstart(session):
    """Local release checks must not report success after skipping the LLM integration."""
    import os
    if os.environ.get("SHEETBEND_REQUIRE_LLM_TESTS") == "1":
        try:
            import llm  # noqa: F401
            import openai  # noqa: F401
        except ImportError as exc:
            raise pytest.UsageError("The release gate requires the real LLM and OpenAI packages.") from exc


@pytest.fixture(scope="session", autouse=True)
def require_gateway_in_release_gate():
    import os
    if os.environ.get("SHEETBEND_REQUIRE_GATEWAY_TESTS") == "1":
        try:
            import uvicorn  # noqa: F401
        except ImportError as exc:
            raise pytest.UsageError("The release gate requires the real Uvicorn package.") from exc
