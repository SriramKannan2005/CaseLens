"""The local model client, against a small fake server on this computer."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from caselens import ollama
from caselens.ollama import BadReply, Ollama, Unavailable

DIGEST = "6577803aa9a0" + "0" * 52


@pytest.fixture
def server(monkeypatch):
    """replies: path -> (status, body). seen: every request made."""
    seen, replies = [], {
        "/api/tags": (200, {"models": [{"name": "other:1", "digest": "f" * 64},
                                       {"name": "mistral:7b", "digest": DIGEST}]}),
        "/api/chat": (200, {"message": {"content": "{}"}, "done_reason": "stop"})}

    class Handler(BaseHTTPRequestHandler):
        def answer(self):
            size = int(self.headers.get("Content-Length") or 0)
            seen.append((self.path, json.loads(self.rfile.read(size) or b"null")))
            status, body = replies[self.path]
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "http://example.invalid/")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = answer

        def log_message(self, *args):
            pass

    running = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    monkeypatch.setattr(ollama, "PORT", running.server_port)
    yield seen, replies
    running.shutdown()
    running.server_close()


def test_it_names_the_model_and_its_digest(server):
    assert Ollama().identify() == ("mistral:7b", DIGEST)


def test_it_asks_at_temperature_0_for_the_given_form(server):
    seen, replies = server
    replies["/api/chat"] = (200, {"message": {"content": "hello"}, "done_reason": "stop"})
    assert Ollama().ask("rules", "question", {"type": "object"}) == "hello"
    path, body = seen[-1]
    assert path == "/api/chat" and body["model"] == "mistral:7b" and body["stream"] is False
    assert body["options"]["temperature"] == 0 and body["format"] == {"type": "object"}
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


def test_only_this_computer_is_ever_called(server, monkeypatch):
    assert ollama.HOST == "127.0.0.1"
    for name in ("OLLAMA_HOST", "HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://example.invalid:1")
    assert Ollama().identify().digest == DIGEST


def test_a_redirect_is_not_followed(server):
    server[1]["/api/tags"] = (302, {})
    with pytest.raises(Unavailable):
        Ollama().identify()


@pytest.mark.parametrize("entry", [
    {"name": "mistral:7b", "digest": DIGEST, "remote_host": "https://ollama.com"},
    {"name": "mistral:7b", "digest": DIGEST, "remote_model": "x"},
    {"name": "mistral:latest", "digest": DIGEST}, {"name": "mistral:7b", "digest": ""}])
def test_a_missing_or_remote_model_is_refused(server, entry):
    server[1]["/api/tags"] = (200, {"models": [entry]})
    with pytest.raises(Unavailable):
        Ollama().identify()


@pytest.mark.parametrize("reply", [(500, {"error": "x"}), (200, b"not json"), (200, [])])
def test_a_broken_server_is_unavailable(server, reply):
    server[1]["/api/tags"] = server[1]["/api/chat"] = reply
    with pytest.raises(Unavailable):
        Ollama().identify()
    with pytest.raises(Unavailable):
        Ollama().ask("a", "b", {})


def test_a_reply_that_was_cut_off_is_not_used(server):
    server[1]["/api/chat"] = (200, {"message": {"content": "{"}, "done_reason": "length"})
    with pytest.raises(BadReply):
        Ollama().ask("a", "b", {})


def test_no_server_is_unavailable(monkeypatch):
    monkeypatch.setattr(ollama, "PORT", 1)
    with pytest.raises(Unavailable, match="Ollama"):
        Ollama().identify()
