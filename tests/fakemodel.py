"""Stands in for the local model. reply: a dict, a text, or a function of the prompt."""

import json

from caselens.ollama import Model

DIGEST = "a" * 64


def quoting(*pairs, summary="A summary."):
    return {"quotes": [{"passage": n, "text": text} for n, text in pairs], "summary": summary}


class FakeModel:
    def __init__(self, reply=None, digests=None):
        self.reply, self.asked = reply if reply is not None else quoting(), []
        self.digests = list(digests or [])

    def identify(self):
        return Model("mistral:7b", self.digests.pop(0) if self.digests else DIGEST)

    def ask(self, system, user, form):
        self.asked.append((system, user))
        reply = self.reply(user) if callable(self.reply) else self.reply
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)
