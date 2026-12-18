"""Output guard: last line of defense on everything Otto says.

The model never receives names it may not use (AccessPolicy), so this should never fire. If it
does (a visitor typed a name and the model echoed it, or content was mis-approved), the name is
replaced before it reaches the browser and the event is audited.
"""
from __future__ import annotations

import re


class Redactor:
    def __init__(self, names: dict[str, str]):
        self.names = names
        self.hits: list[str] = []
        if names:
            ordered = sorted(names, key=len, reverse=True)
            self.pattern = re.compile("|".join(re.escape(n) for n in ordered), re.IGNORECASE)
            self.lookup = {n.lower(): r for n, r in names.items()}
            self.hold = max(len(n) for n in names) - 1
        else:
            self.pattern = None
            self.hold = 0

    def redact(self, text: str) -> str:
        if not self.pattern:
            return text

        def sub(m: re.Match) -> str:
            self.hits.append(m.group(0))
            return self.lookup[m.group(0).lower()]
        return self.pattern.sub(sub, text)


class StreamRedactor(Redactor):
    """Streaming version: holds back just enough characters that a name split across chunks is caught."""

    def __init__(self, names: dict[str, str]):
        super().__init__(names)
        self.buf = ""

    def feed(self, chunk: str) -> str:
        self.buf = self.redact(self.buf + chunk)
        if self.hold <= 0:
            out, self.buf = self.buf, ""
            return out
        if len(self.buf) <= self.hold:
            return ""
        out, self.buf = self.buf[:-self.hold], self.buf[-self.hold:]
        return out

    def flush(self) -> str:
        out, self.buf = self.redact(self.buf), ""
        return out
