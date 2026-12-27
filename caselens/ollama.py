"""Ask the local model. Only Ollama on this computer is ever called.

http.client connects straight to the address given: it reads no proxy settings,
no OLLAMA_HOST, and follows no redirects, so nothing can send a question elsewhere.
"""

import http.client
import json
from typing import NamedTuple

HOST, PORT = "127.0.0.1", 11434
MODEL = "mistral:7b"
# Temperature 0 and a fixed seed make answers repeatable, though not guaranteed equal.
OPTIONS = {"temperature": 0, "seed": 0, "num_ctx": 8192, "num_predict": 1000}
TIMEOUT = 300  # seconds; loading the model the first time can take minutes


class Unavailable(Exception):
    """The model cannot be used at all."""


class BadReply(Exception):
    """The model answered, but not in a form that can be checked."""


class Model(NamedTuple):
    name: str
    digest: str


def _call(method, path, body=None):
    connection = http.client.HTTPConnection(HOST, PORT, timeout=TIMEOUT)
    try:
        connection.request(method, path, None if body is None else json.dumps(body),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        data = response.read()
        if response.status != 200:
            raise Unavailable(f"Ollama answered with status {response.status}")
        reply = json.loads(data)
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise Unavailable(f"Ollama on this computer did not answer: {error}") from None
    finally:
        connection.close()
    if not isinstance(reply, dict):
        raise Unavailable("Ollama gave an unexpected answer")
    return reply


class Ollama:
    def identify(self):
        """The model's name and digest. A model that runs elsewhere is refused."""
        for model in _call("GET", "/api/tags").get("models") or []:
            if model.get("name") == MODEL:
                if model.get("remote_host") or model.get("remote_model"):
                    raise Unavailable(f"{MODEL} does not run on this computer")
                if model.get("digest"):
                    return Model(MODEL, model["digest"])
        raise Unavailable(f"Ollama on this computer has no {MODEL}")

    def ask(self, system, user, form):
        """The reply's text. form is a JSON schema that the reply should follow."""
        reply = _call("POST", "/api/chat", {
            "model": MODEL, "stream": False, "format": form, "options": OPTIONS,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}]})
        if reply.get("done_reason") != "stop":
            raise BadReply("the model's reply was cut off")
        content = (reply.get("message") or {}).get("content")
        if not isinstance(content, str):
            raise BadReply("the model's reply was empty")
        return content
