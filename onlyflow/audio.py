"""Microphone capture: the real mic, at its native rate through WASAPI, resampled properly to 16 kHz.

Why not simply "the default device at 16 kHz":
- Windows' default input is often a virtual AI-processing mic (NVIDIA Broadcast, Krisp, ...). In a
  controlled test NVIDIA Broadcast erased a whole sentence ("The cat sat on the mat") and smeared
  "Kate at six" into "knet 6", while the raw Realtek mic gave a word-perfect transcript. Whisper
  copes with room noise itself, so "System default" now means the real microphone.
- Recording through MME at 16 kHz leaves sample-rate conversion to the legacy audio stack; recording
  at the device's own rate and resampling with a proper filter keeps the consonants intact.
"""

import logging
import threading
import time

import numpy as np
import sounddevice as sd

log = logging.getLogger(__name__)

TARGET_RATE = 16000
# Virtual inputs that run their own noise suppression / voice effects on top of the real mic.
PROCESSED_INPUT_HINTS = ("nvidia broadcast", "rtx voice", "rtx-audio", "krisp", "voicemod", "voicemeeter",
                         "vb-audio", "cable output", "steam streaming", "nahimic", "sonar", "stereo mix")


def _wasapi_index() -> int | None:
    for i, api in enumerate(sd.query_hostapis()):
        if "WASAPI" in api["name"]:
            return i
    return None


def is_processed(name: str) -> bool:
    return any(h in name.lower() for h in PROCESSED_INPUT_HINTS)


def input_devices() -> list[str]:
    """Names of capture devices (WASAPI if available), real microphones first."""
    api = _wasapi_index()
    names = []
    for dev in sd.query_devices():
        if dev["max_input_channels"] > 0 and (api is None or dev["hostapi"] == api) and dev["name"] not in names:
            names.append(dev["name"])
    return sorted(names, key=is_processed)


def resolve_device(preferred: str | None) -> tuple[int | None, str]:
    """Pick the device index for a saved microphone name; None/unknown -> the real default mic."""
    api = _wasapi_index()
    candidates = [(i, d) for i, d in enumerate(sd.query_devices())
                  if d["max_input_channels"] > 0 and (api is None or d["hostapi"] == api)]
    if isinstance(preferred, str):
        for i, d in candidates:
            if d["name"] == preferred:
                return i, d["name"]
        log.warning("Microphone %r not found; using the default microphone", preferred)
    default = sd.query_hostapis(api)["default_input_device"] if api is not None else sd.default.device[0]
    by_index = dict(candidates)
    if default in by_index and not is_processed(by_index[default]["name"]):
        return default, by_index[default]["name"]
    for i, d in candidates:  # default is a virtual processing mic: use the first real one
        if not is_processed(d["name"]):
            return i, d["name"]
    return (default, by_index[default]["name"]) if default in by_index else (None, "system default")


def refresh_devices() -> None:
    """Re-scan the audio devices (PortAudio only does this when it is re-initialised, and never while a
    stream is open; this is only called when no stream is running)."""
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        log.exception("Could not refresh the audio device list")


def resample(audio: np.ndarray, src_rate: int) -> np.ndarray:
    """Band-limited (windowed-sinc) resampling to 16 kHz; linear interpolation only as a fallback."""
    if src_rate == TARGET_RATE or audio.size == 0:
        return audio.astype(np.float32)
    try:
        import torch
        import torchaudio.functional as F
        return F.resample(torch.from_numpy(np.ascontiguousarray(audio, np.float32)), src_rate, TARGET_RATE).numpy()
    except Exception:
        n = int(round(audio.size * TARGET_RATE / src_rate))
        return np.interp(np.linspace(0, audio.size - 1, n), np.arange(audio.size), audio).astype(np.float32)


_resample = resample  # older name, used by test scripts


STOP_WAIT = 0.5           # a stream that has not stopped by now is stuck: carry on without it
SILENT_STREAM = 0.12      # a recording this old with no sound block at all has a dead stream (normal: 15-30 ms)


class Recorder:
    """The microphone.

    Creating a stream takes Windows 0.2-0.7 s, starting a created one about 2 ms. With `keep_ready` one stream is
    created in advance and started / stopped for each recording, so recording begins the moment the key goes down.
    A stream that is not started captures nothing.
    """

    def __init__(self, keep_ready: bool = False) -> None:
        self.keep_ready = keep_ready
        self.level = 0.0  # smoothed RMS, roughly 0..1 after gain
        self.peak = 0.0
        self.device_name = ""
        self._chunks: list[np.ndarray] = []
        self._stream = None                  # the stream that is recording now
        self._open_info: tuple | None = None   # (microphone, rate, device name, token) of that stream
        self._ready: tuple | None = None       # (stream, info): created, not started
        self._rate = TARGET_RATE
        self._lock = threading.Lock()
        self._device = threading.RLock()     # create / close / re-scan one at a time
        self._token = 0                      # sound from a stream that was given up is ignored
        self._current = 0
        self._blocks = 0
        self._started = 0.0
        self._ready_at = 0.0                 # when the waiting stream was put aside
        self._waited: float | None = None    # how long the recording stream had waited (None: opened just now)

    def silence_report(self) -> str:
        """For the log, when a running stream delivers nothing."""
        try:
            running = self._stream.active
        except Exception as exc:
            running = f"unknown ({exc})"
        origin = "opened just now" if self._waited is None else f"kept ready for {self._waited:.0f} s"
        return (f"{origin}, no sound {(time.perf_counter() - self._started) * 1000:.0f} ms after start, "
                f"Windows says running: {running}")

    @property
    def active(self) -> bool:
        return self._stream is not None

    @property
    def silent_stream(self) -> bool:
        """Recording, but the device has not delivered a single block: it went away without saying so."""
        return self.active and self._blocks == 0 and time.perf_counter() - self._started > SILENT_STREAM

    def start(self, microphone: str | None = None) -> None:
        self.cancel()
        self._chunks, self.level, self.peak, self._blocks = [], 0.0, 0.0, 0
        with self._device:
            ready = self._take_ready(microphone)
            self._waited = None
            if ready is not None:
                self._waited = time.perf_counter() - self._ready_at
                try:
                    self._begin(*ready)
                    return
                except Exception as exc:
                    log.warning("The prepared microphone would not start (%s); opening it again", exc)
                    self._close(ready[0])
                    self._waited = None
            try:
                self._open(microphone)
            except Exception as exc:
                # PortAudio caches the device list: after sleep/resume, docking or a Bluetooth change the cached
                # list is stale and opening the microphone fails. Refresh it once and try again.
                log.warning("Opening the microphone failed (%s); refreshing the audio device list", exc)
                refresh_devices()
                self._open(microphone)

    def _open(self, microphone: str | None) -> None:
        self._begin(*self._create(microphone))

    def _create(self, microphone: str | None) -> tuple:
        index, name = resolve_device(microphone)
        info = sd.query_devices(index, "input")
        rate = int(info["default_samplerate"])
        channels = max(1, min(2, int(info["max_input_channels"])))
        self._token += 1
        token = self._token

        def deliver(indata, frames, time_info, status) -> None:
            if token == self._current:
                self._callback(indata, frames, time_info, status)

        stream = sd.InputStream(samplerate=rate, channels=channels, dtype="float32", device=index,
                                blocksize=int(rate * 0.02), callback=deliver)
        return stream, (microphone, rate, name, token)

    def _begin(self, stream, info: tuple) -> None:
        _microphone, self._rate, self.device_name, self._current = info
        self._started = time.perf_counter()
        stream.start()
        self._stream, self._open_info = stream, info

    def prepare(self, microphone: str | None = None) -> None:
        """Create the stream for the next recording (call it off the UI thread)."""
        with self._device:
            if not self.keep_ready or self._stream is not None:
                return
            if self._ready is not None:
                if self._ready[1][0] == microphone:
                    return
                self.discard()
            try:
                self._ready = self._create(microphone)
                self._ready_at = time.perf_counter()
            except Exception:
                log.debug("could not prepare the microphone", exc_info=True)

    def _take_ready(self, microphone: str | None) -> tuple | None:
        ready, self._ready = self._ready, None
        if ready is not None and ready[1][0] != microphone:
            self._close(ready[0])                 # another microphone was chosen meanwhile
            return None
        return ready

    def discard(self) -> None:
        """Let go of the prepared stream (dictation switched off, device list re-scanned, laptop woke up)."""
        with self._device:
            ready, self._ready = self._ready, None
            if ready is not None:
                self._close(ready[0])

    def rescan(self) -> None:
        """Re-read the list of audio devices; only while nothing is being recorded."""
        with self._device:
            if self._stream is None:
                self.discard()
                refresh_devices()

    def reopen(self, microphone: str | None = None, rescan: bool = True) -> None:
        """The running stream delivers nothing: give it up and record on a new one. Re-reading the device list
        takes extra time, so the first try goes without it."""
        self.cancel(reuse=False)
        if rescan:
            self.rescan()
        self.start(microphone)

    @staticmethod
    def _close(stream) -> None:
        try:
            stream.close()
        except Exception:
            log.debug("closing the microphone failed", exc_info=True)

    def _end(self, reuse: bool = True) -> None:
        """Stop the running stream without ever hanging the caller, then keep it for next time or close it."""
        stream, self._stream = self._stream, None
        if stream is None:
            return
        stopped = threading.Event()

        def halt() -> None:
            try:
                stream.stop()
                stopped.set()
            except Exception:
                log.warning("Stopping the microphone failed", exc_info=True)

        threading.Thread(target=halt, name="onlyflow-mic-stop", daemon=True).start()
        if not stopped.wait(STOP_WAIT):
            log.warning("The microphone did not stop in %.1f s; leaving that stream behind", STOP_WAIT)
            self._current = 0
            return
        delivered = self._blocks > 0 or time.perf_counter() - self._started < SILENT_STREAM
        if reuse and self.keep_ready and delivered:
            with self._device:
                if self._ready is None:
                    self._ready = (stream, self._open_info)
                    self._ready_at = time.perf_counter()
                    return
        threading.Thread(target=self._close_locked, args=(stream,), name="onlyflow-mic-close", daemon=True).start()

    def _close_locked(self, stream) -> None:
        with self._device:
            self._close(stream)

    def _callback(self, indata, frames, time_info, status) -> None:
        chunk = indata.mean(axis=1) if indata.shape[1] > 1 else indata[:, 0].copy()
        with self._lock:
            self._chunks.append(chunk)
        self._blocks += 1
        rms = float(np.sqrt(np.mean(chunk * chunk))) if chunk.size else 0.0
        scaled = min(1.0, rms * 9.0)
        self.level = scaled if scaled > self.level else self.level * 0.82 + scaled * 0.18
        self.peak = max(self.peak, rms)

    def snapshot(self) -> np.ndarray:
        """Audio recorded so far (16 kHz), without stopping."""
        with self._lock:
            audio = np.concatenate(self._chunks) if self._chunks else np.zeros(0, np.float32)
        return resample(audio, self._rate)

    def stop_raw(self) -> tuple[np.ndarray, int]:
        """Stop and hand over what was recorded, at the device's own rate (resampling can take 0.3 s: the caller
        does it off the UI thread)."""
        self._end()
        with self._lock:
            audio = np.concatenate(self._chunks) if self._chunks else np.zeros(0, np.float32)
            self._chunks = []
        self.level = 0.0
        return audio, self._rate

    def stop(self) -> np.ndarray:
        return resample(*self.stop_raw())

    def cancel(self, reuse: bool = True) -> None:
        if self._stream is not None:
            self._end(reuse)
            with self._lock:
                self._chunks = []
            self.level = 0.0
