"""Where the time of one dictation goes: a one-line report in onlyflow.log after every dictation.

    Timing dictation #1 since start: hold->mic 0.02s | release->audio 0.05s | voice 0.61s (groq: new connection,
    dns 0.01s, connect+tls 0.15s, upload 0.04s, server 0.40s) | polish 0.48s (reused connection) | paste 0.06s |
    release->text 1.21s

The first and second dictation after a start are compared with the "#n since start" number. Network details are
collected from llm.post_raw through a thread-local, so no function needs an extra argument.
"""

import logging
import threading
import time
from contextlib import contextmanager

log = logging.getLogger(__name__)

_local = threading.local()
_count = 0
_count_lock = threading.Lock()


class Timeline:
    def __init__(self) -> None:
        global _count
        with _count_lock:
            _count += 1
            self.number = _count
        self.steps: list[tuple[str, float, str]] = []
        self._net: list[str] | None = None
        self.released = time.perf_counter()

    def add(self, name: str, seconds: float, detail: str = "") -> None:
        self.steps.append((name, seconds, detail))

    @contextmanager
    def step(self, name: str):
        """Time a block; network requests made inside it are described next to it."""
        outer, self._net = self._net, []
        started = time.perf_counter()
        try:
            yield
        finally:
            net, self._net = self._net, outer
            self.add(name, time.perf_counter() - started, "; ".join(net or ()))

    def network(self, detail: str) -> None:
        if self._net is not None:
            self._net.append(detail)

    def report(self, total: float | None = None) -> str:
        parts = [f"{n} {s:.2f}s" + (f" ({d})" if d else "") for n, s, d in self.steps]
        if total is not None:
            parts.append(f"release->text {total:.2f}s")
        return f"Timing dictation #{self.number} since start: " + " | ".join(parts)


def use(timeline: Timeline | None) -> None:
    """Make `timeline` the one this thread reports network details to."""
    _local.timeline = timeline


def current() -> Timeline | None:
    return getattr(_local, "timeline", None)


def network(detail: str) -> None:
    tl = current()
    if tl is not None:
        tl.network(detail)
