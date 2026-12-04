"""Is the internet reachable? Watched in the background so OnlyFlow uses the API keys when it is online and the
local model when it is not, with no waiting for a request to time out.

Every few seconds (only while there are API keys) it opens a TCP connection to the first key's server; that takes a
few milliseconds and sends no data. A failed API request also triggers an immediate re-check.
"""

import logging
import socket
import threading
import time
from typing import Callable
from urllib.parse import urlparse

log = logging.getLogger(__name__)

CHECK_SECONDS = 4.0          # how often to look while online
CHECK_SECONDS_OFFLINE = 2.0  # look more often while offline, so the API comes back quickly
CONNECT_TIMEOUT = 1.5


def host_of(base_url: str) -> str | None:
    host = urlparse(base_url).hostname if base_url else None
    return host or None


def reachable(host: str, timeout: float = CONNECT_TIMEOUT) -> bool:
    try:
        with socket.create_connection((host, 443), timeout=timeout):
            return True
    except OSError:
        return False


class NetState:
    def __init__(self, hosts: Callable[[], list[str]], on_change: Callable[[bool], None] = lambda online: None):
        self._hosts = hosts                  # the API servers to check (empty: nothing to check)
        self._on_change = on_change
        self.online = True                   # until the first check says otherwise
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="onlyflow-net", daemon=True)
            self._thread.start()

    def check_now(self) -> None:
        """Look again right away (an API request just failed to connect)."""
        self._wake.set()

    def check(self) -> bool:
        hosts = self._hosts()
        if not hosts:
            return self.online
        # one reachable server is enough; a second host guards against one provider being down
        now_online = any(reachable(h) for h in list(dict.fromkeys(hosts))[:2])
        self._set(now_online)
        return now_online

    def _set(self, online: bool) -> None:
        if online != self.online:
            self.online = online
            log.info("Internet %s: text AI now uses %s", "connected" if online else "lost",
                     "the API keys" if online else "the local model")
            try:
                self._on_change(online)
            except Exception:
                log.exception("network change handler failed")

    def _run(self) -> None:
        while True:
            try:
                self.check()
            except Exception:
                log.exception("network check failed")
            self._wake.wait(CHECK_SECONDS if self.online else CHECK_SECONDS_OFFLINE)
            self._wake.clear()
            time.sleep(0.05)
