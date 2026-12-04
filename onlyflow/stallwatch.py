"""If the window thread ever stops responding, write down where it was (code lines only, never any text).

A freeze that happens once a day cannot be reproduced on demand; with this, onlyflow.log says what caused it.
"""

import logging
import sys
import threading
import time
import traceback

from PySide6.QtCore import QObject, QTimer

log = logging.getLogger(__name__)

BEAT_MS = 250
STALL_SECONDS = 1.5
ASLEEP_SECONDS = 60          # a gap this long is the laptop sleeping, not a freeze


class StallWatch(QObject):
    def __init__(self, parent=None, limit: float = STALL_SECONDS) -> None:
        super().__init__(parent)
        self.limit = limit
        self.stalls = 0
        self._ui = threading.get_ident()
        self._beat = time.monotonic()
        self._timer = QTimer(self, interval=BEAT_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._stop = threading.Event()
        threading.Thread(target=self._watch, name="onlyflow-stallwatch", daemon=True).start()

    def _tick(self) -> None:
        self._beat = time.monotonic()

    def stop(self) -> None:
        self._stop.set()
        self._timer.stop()

    def _watch(self) -> None:
        reported = None
        while not self._stop.wait(min(0.5, self.limit / 2)):
            beat = self._beat
            gap = time.monotonic() - beat
            if reported is not None and beat != reported:
                log.warning("The window is responding again after %.1f s", beat - reported)
                reported = None
            if reported is None and self.limit < gap < ASLEEP_SECONDS:
                frame = sys._current_frames().get(self._ui)
                where = "".join(traceback.format_stack(frame, limit=8)) if frame else "unknown"
                log.warning("The window has not responded for %.1f s; it is here:\n%s", gap, where)
                reported = beat
                self.stalls += 1
