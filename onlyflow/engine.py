"""The speech engine in its own process, so the GPU is free whenever OnlyFlow isn't dictating.

Why a separate process: a CUDA context keeps an Optimus laptop's NVIDIA GPU awake for as long as the
process lives, even with every model unloaded. Only ending the process lets Windows power the GPU off.
So the main OnlyFlow process (tray, keyboard hook, pill, window) never touches CUDA; it starts this engine
when a dictation begins and stops it after a quiet period (settings: idle_unload_minutes).

Protocol (multiprocessing pipe, local only): the parent sends {"id", "op", ...}; the engine answers
{"id", "ok", "value" | "error"}. The engine also pushes {"event": "ready", ...} once Whisper turbo is loaded.
"""

import logging
import multiprocessing as mp
import os
import sys
import threading
import time
from typing import Callable

import numpy as np

from .config import DATA_DIR

log = logging.getLogger(__name__)

START_TIMEOUT = 240.0
REQUEST_TIMEOUT = 600.0


class EngineError(RuntimeError):
    """The engine process died or could not be started."""


# -- the engine process ------------------------------------------------------------------------

def engine_main(conn, cfg: dict) -> None:
    """Entry point of the engine process (run via multiprocessing 'spawn')."""
    if sys.stdout is None:  # started by pythonw: there is no console
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    log_path = DATA_DIR / "engine.log"
    if log_path.exists() and log_path.stat().st_size > 1_000_000:
        log_path.unlink(missing_ok=True)
    logging.basicConfig(level=logging.INFO, handlers=[logging.FileHandler(log_path, encoding="utf-8")],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    elog = logging.getLogger("onlyflow.engine")
    elog.info("Engine process %d starting", os.getpid())

    from .correction import Corrector
    from .stt import Transcriber

    transcriber = Transcriber(cfg["model_dir"], cfg["device"], cfg["specialist_models"], cfg["language_id_dir"],
                              cfg.get("cpu_model_dir"))
    corrector = Corrector(cfg["ai_model_dir"] if cfg.get("ai", True) else None, cfg["device"])
    ai_ready = threading.Event()
    started = time.perf_counter()
    transcriber.load()
    conn.send({"event": "ready", "device": transcriber.device, "error": transcriber.error,
               "note": transcriber.device_note})
    elog.info("General model ready after %.1fs", time.perf_counter() - started)

    def load_ai() -> None:
        try:
            # after the language detector: loading both at once slowed the one the first dictation waits for
            transcriber.wait_for_language_id()
            if cfg.get("ai", True):
                corrector.load()
        finally:
            ai_ready.set()
            try:
                conn.send({"event": "ai", "available": corrector.provider is not None})
            except (OSError, ValueError):
                pass
    threading.Thread(target=load_ai, name="onlyflow-ai-load", daemon=True).start()

    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            break  # the main process is gone
        op = msg.get("op")
        if op == "shutdown":
            break
        try:
            if op == "transcribe":
                result = transcriber.transcribe(msg["audio"], msg["languages"], msg["prompt"],
                                                translate=msg.get("translate", False))
                value = (result.text, result.language, result.model)
            elif op == "correct":
                ai_ready.wait(timeout=120)
                value = corrector.correct(msg["text"], msg["language"])
            elif op == "write":
                ai_ready.wait(timeout=120)
                value = corrector.write(msg["system"], msg["examples"], msg["text"])
            elif op == "warm":
                transcriber.warm_up()
                corrector.warm_up()
                value = None
            else:
                raise ValueError(f"unknown request {op!r}")
            reply = {"id": msg["id"], "ok": True, "value": value}
        except Exception as exc:  # report it; the engine keeps running
            elog.exception("request %s failed", op)
            reply = {"id": msg["id"], "ok": False, "error": f"{type(exc).__name__}: {exc}"}
        try:
            conn.send(reply)
        except (OSError, ValueError):
            break
    elog.info("Engine process stopping")
    transcriber.close()
    os._exit(0)  # skip interpreter teardown: it can hang on CUDA libraries


# -- the client in the main process ----------------------------------------------------------------

class Engine:
    """Starts the engine on demand, talks to it, and stops it when it has been idle long enough."""

    def __init__(self, config: Callable[[], dict], on_state: Callable[[str, str], None] = lambda s, t: None,
                 target: Callable = engine_main, idle_check_seconds: float = 5.0) -> None:
        self._config = config
        self._on_state = on_state
        self._target = target                  # tests substitute a fake engine process
        self._idle_check_seconds = idle_check_seconds
        self._ctx = mp.get_context("spawn")
        self._lock = threading.RLock()
        self._proc = None
        self._conn = None
        self._send_lock = threading.Lock()
        self._ready = threading.Event()
        self._pending: dict[int, dict] = {}
        self._next_id = 0
        self._stopping = False
        self._last_used = time.monotonic()
        self._busy = 0
        self._holds: set[str] = set()   # who needs the engine right now ("dictation", "recording")
        self.device: str | None = None
        self.device_note: str | None = None   # why the CPU is in use, when it is
        self.error: str | None = None
        self.has_ai = False
        self.ai_tried = False                 # the engine has finished trying to load the local text AI model
        self.starts = 0
        threading.Thread(target=self._idle_loop, name="onlyflow-engine-idle", daemon=True).start()

    # -- state ----------------------------------------------------------------------------

    @property
    def keep_awake(self) -> bool:
        """True while a dictation or a recording is running: the idle timer must not stop the engine."""
        return bool(self._holds)

    @keep_awake.setter
    def keep_awake(self, on: bool) -> None:
        self.hold("dictation", on)

    def hold(self, who: str, on: bool) -> None:
        (self._holds.add if on else self._holds.discard)(who)
        self.touch()

    @property
    def running(self) -> bool:
        proc = self._proc
        return proc is not None and proc.is_alive()

    @property
    def ready(self) -> bool:
        return self.running and self._ready.is_set()

    def touch(self) -> None:
        """Record activity so the idle timer starts from now."""
        self._last_used = time.monotonic()

    # -- lifecycle --------------------------------------------------------------------------

    def ensure_started(self) -> None:
        """Start the engine if it isn't running (returns immediately; models load in the child)."""
        with self._lock:
            self.touch()
            if self.running:
                return
            self._cleanup()
            cfg = dict(self._config()["engine"])
            parent, child = self._ctx.Pipe(duplex=True)
            self._ready.clear()
            self._stopping = False
            self.error = None
            self._proc = self._ctx.Process(target=self._target, args=(child, cfg), name="onlyflow-engine", daemon=True)
            self._proc.start()
            child.close()  # keep only the parent's end so the reader sees EOF when the engine exits
            self._conn = parent
            self.starts += 1
            threading.Thread(target=self._reader, args=(parent, self._proc), name="onlyflow-engine-reader",
                             daemon=True).start()
            log.info("Engine process %s started (#%d)", self._proc.pid, self.starts)
        self._on_state("loading", "Loading speech models…")

    def stop(self, reason: str = "") -> None:
        """Stop the engine so the GPU is released. Safe to call at any time."""
        with self._lock:
            proc, conn = self._proc, self._conn
            if proc is None:
                return
            self._stopping = True
            try:
                if conn is not None:
                    with self._send_lock:
                        conn.send({"op": "shutdown"})
            except (OSError, ValueError):
                pass
            proc.join(timeout=8)
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=5)
            log.info("Engine process stopped%s", f" ({reason})" if reason else "")
            self._cleanup()
        self._on_state("asleep", "Ready · models asleep (GPU free)")

    def restart(self, reason: str = "") -> None:
        """Stop the engine and start it again in the background (e.g. to pick up the GPU after plugging in)."""
        def go() -> None:
            self.stop(reason)
            try:
                self.ensure_started()
            except Exception:
                log.exception("could not restart the engine")
        threading.Thread(target=go, name="onlyflow-engine-restart", daemon=True).start()

    def _cleanup(self) -> None:
        conn, self._conn = self._conn, None
        self._proc = None
        self._ready.clear()
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass
        for slot in list(self._pending.values()):
            slot["error"] = "the speech engine stopped"
            slot["event"].set()
        self._pending.clear()

    def _idle_loop(self) -> None:
        while True:
            time.sleep(self._idle_check_seconds)
            try:
                minutes = float(self._config().get("idle_unload_minutes", 0))
                if (minutes > 0 and self.running and self._busy == 0 and not self.keep_awake
                        and time.monotonic() - self._last_used > minutes * 60):
                    self.stop(f"idle for {minutes:g} min")
            except Exception:
                log.exception("idle check failed")

    # -- messages -----------------------------------------------------------------------------

    def _reader(self, conn, proc) -> None:
        while True:
            try:
                msg = conn.recv()
            except (EOFError, OSError):
                break
            if "event" in msg:
                if msg["event"] == "ready":
                    self.device, self.error = msg.get("device"), msg.get("error")
                    self.device_note = msg.get("note")
                    self._ready.set()
                    label = f"Ready · voice on this PC · {'GPU' if self.device == 'cuda' else 'CPU'}"
                    self._on_state("ready" if not self.error else "error", label if not self.error else self.error)
                elif msg["event"] == "ai":
                    self.has_ai = bool(msg.get("available"))
                    self.ai_tried = True
                continue
            slot = self._pending.pop(msg.get("id"), None)
            if slot is not None:
                slot["reply"] = msg
                slot["event"].set()
        # the engine process ended
        with self._lock:
            if self._proc is proc:
                crashed = not self._stopping
                self._cleanup()
                if crashed:
                    log.error("Engine process exited unexpectedly (code %s)", proc.exitcode)
                    self._on_state("asleep", "Ready · models asleep (GPU free)")

    def _request(self, op: str, timeout: float = REQUEST_TIMEOUT, **fields):
        for attempt in (1, 2):  # a crashed engine is restarted once, transparently
            self.ensure_started()
            slot = {"event": threading.Event(), "reply": None, "error": None}
            with self._lock:
                self._next_id += 1
                request_id = self._next_id
                self._pending[request_id] = slot
                conn = self._conn
            self._busy += 1
            try:
                try:
                    with self._send_lock:
                        conn.send({"id": request_id, "op": op, **fields})
                except (OSError, ValueError, AttributeError) as exc:
                    slot["error"] = f"could not reach the speech engine ({exc})"
                    slot["event"].set()
                if not slot["event"].wait(timeout):
                    raise EngineError(f"the speech engine did not answer within {timeout:.0f} s")
            finally:
                self._busy -= 1
                self.touch()
            if slot["error"] and attempt == 1:
                log.warning("Engine request %s failed (%s); restarting the engine", op, slot["error"])
                with self._lock:
                    self._cleanup()
                continue
            if slot["error"]:
                raise EngineError(slot["error"])
            reply = slot["reply"]
            if not reply["ok"]:
                raise EngineError(reply["error"])
            return reply["value"]
        raise EngineError("the speech engine could not be started")

    def transcribe(self, audio: np.ndarray, languages: list[str], prompt: str, translate: bool = False):
        from .stt import Result
        text, language, model = self._request("transcribe", audio=audio, languages=languages, prompt=prompt,
                                              translate=translate)
        return Result(text, language, model)

    def correct(self, text: str, language: str):
        return self._request("correct", text=text, language=language)

    def write(self, system: str, examples: list, text: str) -> str:
        """One short line from the local AI model (email subject, CTA headline); see compose.py."""
        return self._request("write", timeout=60, system=system, examples=examples, text=text)

    def warm(self) -> None:
        """Ask a running engine to touch its models (non-blocking; ignored when it isn't running)."""
        if not self.running:
            return

        def go() -> None:
            try:
                self._request("warm", timeout=60)
            except EngineError:
                pass
        threading.Thread(target=go, daemon=True).start()
