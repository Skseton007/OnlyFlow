"""Recording mode: capture the laptop's sound, the microphone, or both, for as long as the user wants (a two-hour
class is fine), transcribe it piece by piece while it runs, and write the summary when it is stopped.

Capture uses Windows' loopback (what the speakers play) through the `soundcard` package, at 16 kHz mono, in its own
threads. Nothing is kept in memory for long: every ~28 s the audio is cut at a quiet moment and handed to the speech
engine, and the text is saved to the recording's row straight away, so a crash loses at most the last piece.
"""

import logging
import queue
import threading
import time
import wave
from pathlib import Path
from typing import Callable

import numpy as np

from . import compose, textai
from .cleanup import clean as rule_clean
from .recstore import RecordingStore

log = logging.getLogger(__name__)

RATE = 16000
BLOCK = RATE // 4                 # capture in 250 ms blocks
CHUNK_SECONDS = 28                # a piece handed to the speech engine
CUT_WINDOW_SECONDS = 6            # look for the quietest moment in the last seconds of a piece
SILENT_RMS = 0.0012               # a piece quieter than this has nothing to transcribe


def stamp(seconds: float) -> str:
    seconds = int(seconds)
    h, m, s = seconds // 3600, seconds % 3600 // 60, seconds % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def quiet_cut(audio: np.ndarray, window: int = CUT_WINDOW_SECONDS * RATE, frame: int = RATE // 5) -> int:
    """Index near the end of `audio` where it is quietest, so a piece doesn't end in the middle of a word."""
    start = max(0, audio.size - window)
    best, best_energy = audio.size, None
    for i in range(start, audio.size - frame, frame // 2):
        energy = float(np.mean(audio[i:i + frame] ** 2))
        if best_energy is None or energy < best_energy:
            best, best_energy = i + frame // 2, energy
    return best


class _Source(threading.Thread):
    """Reads one device (loopback or microphone) into a queue of 16 kHz mono blocks."""

    def __init__(self, kind: str, microphone: str | None, stop: threading.Event) -> None:
        super().__init__(name=f"onlyflow-rec-{kind}", daemon=True)
        self.kind, self.microphone, self._stop_flag = kind, microphone, stop
        self.blocks: queue.Queue = queue.Queue()
        self.error: str | None = None
        self.device = ""
        self.opened = threading.Event()

    def _device(self, sc):
        if self.kind == "speaker":
            speaker = sc.default_speaker()
            return sc.get_microphone(speaker.id, include_loopback=True)
        wanted = (self.microphone or "").lower()
        mics = sc.all_microphones()
        for mic in mics:
            if wanted and (mic.name.lower() == wanted or mic.name.lower().startswith(wanted[:28])):
                return mic
        return sc.default_microphone()

    def run(self) -> None:
        try:
            import ctypes
            import warnings
            import soundcard as sc     # initialises COM for the thread that imports it first...
            ctypes.windll.ole32.CoInitializeEx(None, 0)   # ...so every later capture thread does it here
            warnings.filterwarnings("ignore", category=sc.SoundcardRuntimeWarning)
            device = self._device(sc)
            self.device = device.name
            with device.recorder(samplerate=RATE, channels=1, blocksize=BLOCK) as recorder:
                self.opened.set()
                while not self._stop_flag.is_set():
                    data = recorder.record(numframes=BLOCK)
                    self.blocks.put(np.ascontiguousarray(data[:, 0], dtype=np.float32))
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            log.exception("Recording source %s stopped", self.kind)
        finally:
            self.opened.set()


class RecordingSession:
    """One recording from start to the saved summary. Created by the controller; talks back through callbacks."""

    def __init__(self, store: RecordingStore, transcribe: Callable[[np.ndarray], tuple[str, str]], settings: dict,
                 chain, on_state: Callable[[str, int], None] = lambda state, rec_id: None,
                 sources: tuple[str, ...] = ("speaker",)) -> None:
        self.store, self._transcribe, self.settings, self.chain = store, transcribe, settings, chain
        self._on_state = on_state
        self.sources = tuple(s for s in ("speaker", "mic") if s in sources) or ("speaker",)
        self.rec_id = 0
        self.started_at = 0.0
        self.level = 0.0
        self.error: str | None = None
        self._stop = threading.Event()
        self._threads: list[_Source] = []
        self._pieces: queue.Queue = queue.Queue()
        self._raw: list[str] = []
        self._seconds = 0.0
        self._mixer = self._worker = None
        self._wave = None

    # -- lifecycle ------------------------------------------------------------------------------------

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started_at if self.started_at else 0.0

    @property
    def running(self) -> bool:
        return self.started_at > 0 and not self._stop.is_set()

    def start(self) -> None:
        names = {"speaker": "laptop sound", "mic": "microphone"}
        self.rec_id = self.store.create(" + ".join(names[s] for s in self.sources), self.settings["output_language"])
        self._threads = [_Source(kind, self.settings.get("microphone"), self._stop) for kind in self.sources]
        for thread in self._threads:
            thread.start()
        for thread in self._threads:
            thread.opened.wait(timeout=10)
        alive = [t for t in self._threads if not t.error]
        if not alive:
            self.error = self._threads[0].error or "no audio device could be opened"
            self.store.update(self.rec_id, status="failed")
            raise RuntimeError(self.error)
        if self.settings.get("recording_keep_audio"):
            folder = self.store.path.parent / "recordings_audio"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"recording-{self.rec_id}.wav"
            self._wave = wave.open(str(path), "wb")
            self._wave.setnchannels(1)
            self._wave.setsampwidth(2)
            self._wave.setframerate(RATE)
            self.store.update(self.rec_id, audio_path=str(path))
        self.started_at = time.monotonic()
        log.info("Recording %d started from %s", self.rec_id, ", ".join(t.device for t in alive))
        self._mixer = threading.Thread(target=self._mix, name="onlyflow-rec-mix", daemon=True)
        self._worker = threading.Thread(target=self._work, name="onlyflow-rec-text", daemon=True)
        self._mixer.start()
        self._worker.start()
        self._on_state("recording", self.rec_id)

    def stop(self) -> None:
        """Stop capturing. Transcription of what is left and the summary continue in the background."""
        if self._stop.is_set():
            return
        self._seconds = self.elapsed
        self._stop.set()
        self._on_state("processing", self.rec_id)

    # -- capture -> pieces --------------------------------------------------------------------------------

    def _mix(self) -> None:
        pending = np.zeros(0, np.float32)
        offset = 0.0                      # seconds of audio already handed on
        buffers = {t: np.zeros(0, np.float32) for t in self._threads}
        while True:
            stopping = self._stop.is_set()
            for thread in list(buffers):
                while True:
                    try:
                        buffers[thread] = np.concatenate([buffers[thread], thread.blocks.get_nowait()])
                    except queue.Empty:
                        break
                if thread.error and not buffers[thread].size:
                    del buffers[thread]       # that device failed: carry on with the other one
            if not buffers:
                self.error = self.error or "the audio device stopped"
                break
            # with two sources, only mix what both have delivered; a source that has stopped no longer holds it back
            waiting = [b.size for t, b in buffers.items() if t.is_alive() or b.size]
            ready = min(waiting) if waiting else 0
            if ready:
                mixed = np.zeros(ready, np.float32)
                for thread in buffers:
                    part = buffers[thread][:ready]
                    mixed[:part.size] += part
                    buffers[thread] = buffers[thread][ready:]
                np.clip(mixed, -1.0, 1.0, out=mixed)
                rms = float(np.sqrt(np.mean(mixed * mixed)))
                self.level = min(1.0, rms * 9.0)
                if self._wave is not None:
                    self._wave.writeframes((mixed * 32767).astype(np.int16).tobytes())
                pending = np.concatenate([pending, mixed])
            while pending.size >= CHUNK_SECONDS * RATE:
                cut = quiet_cut(pending[:CHUNK_SECONDS * RATE])
                self._pieces.put((offset, pending[:cut]))
                offset += cut / RATE
                pending = pending[cut:]
            if stopping and not any(t.is_alive() for t in self._threads) and not ready:
                break
            time.sleep(0.1)
        if pending.size > RATE // 2:
            self._pieces.put((offset, pending))
        self._pieces.put(None)
        if self._wave is not None:
            self._wave.close()

    # -- pieces -> text -> summary ------------------------------------------------------------------------

    def _work(self) -> None:
        try:
            while (piece := self._pieces.get()) is not None:
                offset, audio = piece
                if float(np.sqrt(np.mean(audio * audio))) < SILENT_RMS:
                    continue
                try:
                    text, _language = self._transcribe(audio)
                except Exception:
                    log.exception("A piece of recording %d could not be transcribed", self.rec_id)
                    continue
                text = text.strip()
                if text:
                    self._raw.append(text)
                    self.store.append_transcript(self.rec_id, f"[{stamp(offset)}] {text}")
            self._finish()
        except Exception:
            log.exception("Recording %d could not be finished", self.rec_id)
            self.store.update(self.rec_id, status="failed" if not self._raw else "ready",
                              seconds=self._seconds or self.elapsed)
            self._on_state("failed", self.rec_id)

    def _finish(self) -> None:
        seconds = self._seconds or self.elapsed
        if not self._raw:
            self.store.update(self.rec_id, status="ready", seconds=seconds, title="Nothing was heard",
                              summary="No speech was found in this recording. Check that sound was playing, or "
                                      "turn the microphone on in the recording settings.")
            self._on_state("ready", self.rec_id)
            return
        made = build_notes(self._raw, self.settings, self.chain)
        self.store.update(self.rec_id, status="ready", seconds=seconds, **made)
        log.info("Recording %d ready: %.0f s, %d pieces, summary by %s", self.rec_id, seconds, len(self._raw),
                 made["made_by"])
        self._on_state("ready", self.rec_id)


def build_notes(raw_pieces: list[str], settings: dict, chain) -> dict:
    """Clean text, corrections, summary and title for a transcript (also used by "Summarize again")."""
    target = settings.get("output_language", "spoken")
    raw = "\n".join(raw_pieces)
    # Rule cleanup piece by piece (grammar, fillers, repeats), then the selected output language.
    cleaned = "\n\n".join(p for p in (rule_clean(piece, settings) for piece in raw_pieces) if p)
    cleaned = textai.to_output(cleaned, target, chain)
    if len(cleaned.split()) <= 1500:            # short spoken notes: let the API fix the grammar too
        cleaned = textai.polish(cleaned, target, chain) or cleaned
    # "... create a full detailed prompt", "give it with bullet points", "write an email to ...": what was asked
    # for out loud is what is written, from the recorded words; otherwise the bullet-point summary.
    made = compose.run(" ".join(cleaned.split()), settings, None, chain)
    if made:
        mode, summary = made
        if mode != "summary":
            headings = {"prompt": "Prompt", "bullets": "Bullet points", "email": "Email", "cta": "Call to action"}
            summary = f"**{headings.get(mode, mode.title())}** (as you asked)\n\n{summary}"
        made_by = "api" if chain is not None and chain.available else "local"
    else:
        summary, made_by = textai.summarize(cleaned, target, chain)
    pairs = textai.corrections(raw, cleaned) if textai.script_of(raw) == textai.script_of(cleaned) else []
    return {"clean": cleaned, "summary": summary, "corrections": textai.corrections_text(pairs),
            "title": textai.make_title(cleaned, chain),
            "made_by": (chain.last_used or "API") if made_by == "api" and chain is not None else "Local model"}


def raw_pieces_of(transcript: str) -> list[str]:
    """The saved transcript ("[mm:ss] text" lines) back into its pieces."""
    import re
    return [p for p in (re.sub(r"^\[\d+:\d{2}(?::\d{2})?\]\s*", "", line).strip() for line in transcript.splitlines()) if p]


def export_text(row: dict) -> str:
    """One recording as a text/Markdown file."""
    parts = [f"# {row['title']}", f"{row['started'].replace('T', ' ')} · {stamp(row['seconds'])} · {row['sources']}"]
    for heading, key in (("Summary", "summary"), ("Clean text", "clean"), ("What was fixed", "corrections"),
                         ("Transcript", "transcript")):
        if row.get(key):
            parts.append(f"## {heading}\n\n{row[key]}")
    return "\n\n".join(parts) + "\n"


def save_export(row: dict, path: str) -> None:
    Path(path).write_text(export_text(row), encoding="utf-8")
