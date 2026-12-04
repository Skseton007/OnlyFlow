"""Glue: TAB hold -> record -> local Whisper -> cleanup -> paste, driving the pill and history."""

import logging
import os
import threading
import time
import wave

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal, Slot

from . import (appcontext, cloudstt, compose, guard, hinglishfix, learnwatch, micstate, paste, recsession, textai,
               timing)
from .audio import TARGET_RATE, Recorder, resample
from .cleanup import finish, personalize, prepare
from .config import DATA_DIR
from .correction import dominant_script, needs_cleanup
from .hinglish import has_devanagari, to_roman
from .stt import Result, trim_silence
from .engine import Engine
from .llm import Chain, TextChain
from .recstore import RecordingStore
from .hotkey import ShortcutListener
from .pill import DONE, IDLE, LISTENING, MESSAGE, PROCESSING
from .power import gpu_available, mode_device, on_ac_power, power_signature
from .richtext import to_plain
from .structure import is_list

log = logging.getLogger(__name__)

MIN_SECONDS = 0.35
# Whisper turbo cannot translate (a live test returned garbage), so English output from other languages needs an
# API key; without one the text stays in the spoken language.
LOCAL_TRANSLATE = False
MAX_SECONDS = 300
MIC_CHECK_MS = 150          # by then a working microphone has long delivered sound (audio.SILENT_STREAM is 0.12 s)
RECORDINGS_DIR = DATA_DIR / "recordings"
KEEP_RECORDINGS = 10


def leading_silence(audio) -> float:
    """Seconds of exact digital silence at the start of a recording. A real microphone always has a little
    noise, so a long run of zeros means the device was not delivering sound yet."""
    loud = np.flatnonzero(np.abs(audio) > 1e-5)
    return (int(loud[0]) if loud.size else audio.size) / TARGET_RATE


def save_recording(audio) -> None:
    """Keep the last few dictations as WAV files on this PC, for checking accuracy later."""
    RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
    path = RECORDINGS_DIR / f"{time.strftime('%Y%m%d-%H%M%S')}.wav"
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(TARGET_RATE)
        f.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    for old in sorted(RECORDINGS_DIR.glob("*.wav"))[:-KEEP_RECORDINGS]:
        old.unlink(missing_ok=True)


class Controller(QObject):
    _hold_started = Signal()
    _hold_stopped = Signal()
    _hold_cancelled = Signal()
    _pressed = Signal()
    _tapped = Signal()
    _finished = Signal(int, str, str, object, float)
    _failed = Signal(int, str)
    _action = Signal(str)
    _toast = Signal(str)
    open_requested = Signal()
    paused_changed = Signal(bool)
    recording_changed = Signal(str, int)   # "recording" | "processing" | "ready" | "failed", recording id
    model_status = Signal(str, str)  # state ("loading"|"ready"|"error"), label
    history_changed = Signal()
    shortcuts_changed = Signal(dict)

    def __init__(self, settings, history, pill) -> None:
        super().__init__()
        self.settings, self.history, self.pill = settings, history, pill
        self.recorder = Recorder(keep_ready=settings.get("mic_standby", True))
        self._rec_starting = False                   # a recording (class, call) is opening its devices
        self.chain = Chain(settings, watch_network=True)             # cloud API keys, tried in order; empty = local model only
        # The "API / Local" switch beside the status box: memory only, so every start of OnlyFlow begins on API.
        self.text_local = False
        self.text_chain = TextChain(self.chain, lambda: self.text_local)   # what the text AI uses (voice uses chain)
        self.chain.listeners.append(self._network_changed)
        self.store = RecordingStore()            # saved recordings (classes, calls, videos, spoken notes)
        self.store.recover_interrupted()
        self.rec: recsession.RecordingSession | None = None
        # The speech models live in a separate process that exists only while dictating (see engine.py),
        # so the GPU is free the rest of the time.
        self.engine = Engine(self._engine_config, self._engine_state)
        self.listener = ShortcutListener(settings["hold_ms"], settings["shortcuts"], self._hold_started.emit,
                                        self._hold_stopped.emit, self._hold_cancelled.emit,
                                        self._pressed.emit, self._tapped.emit, self._action.emit)
        self._prerolling = False  # mic opened on TAB-down, not yet confirmed as a hold
        self._gpu_retry_after = 0.0
        self._override = None  # a processor picked by hand, until the power source changes
        # The three versions of the last dictation: speech engine output, rules only, final.
        self.last_raw = self.last_rule_text = self.last_text = self.last_rich = ""
        self.paused = False
        self._session = 0
        self._ctx = None
        self._started_at = 0.0
        self._hold_started.connect(self._on_start)
        self._hold_stopped.connect(self._on_stop)
        self._hold_cancelled.connect(self._on_cancel)
        self._pressed.connect(self._on_press)
        self._tapped.connect(self._on_tap)
        self._finished.connect(self._on_finished)
        self._failed.connect(self._on_failed)
        self._action.connect(self._on_action)
        self._toast.connect(lambda msg: self.pill.set_state(MESSAGE, msg, hold=1.5))

    def start(self) -> None:
        self.listener.start()
        threading.Thread(target=self._preload, name="onlyflow-preload", daemon=True).start()
        voice_key = lambda: [e for e in [self.cloud_stt_entry()] if e]       # noqa: E731
        self.chain.start_keeper(lambda: not self.text_local and not self.paused, voice_key)
        threading.Thread(target=self.chain.check_keys, name="onlyflow-key-check", daemon=True).start()
        threading.Thread(target=self._power_watcher, name="onlyflow-power", daemon=True).start()
        threading.Thread(target=self._wake_watcher, name="onlyflow-wake", daemon=True).start()
        if self.settings["preload_on_start"] and not self._voice_online():
            self.engine.ensure_started()
        else:
            self._emit_idle_status()

    def _preload(self) -> None:
        """Off the UI thread, right after start: everything the first dictation would otherwise load on the spot.
        The resampler (torch, ~1-5 s to import on a cold disk) ran on the UI thread at the first key release."""
        started = time.perf_counter()
        try:
            from .audio import resolve_device
            resample(np.zeros(4800, np.float32), 48000)        # imports torch + torchaudio and warms the filter
            resolve_device(self.settings["microphone"])         # the audio device list
            self.prepare_microphone()                           # so the first press starts at once
            from . import richtext, structure, grammar, selfcorrect, hinglish   # noqa: F401  text steps
            log.info("Preloaded audio and text modules in %.2fs", time.perf_counter() - started)
        except Exception:
            log.warning("Preloading failed", exc_info=True)

    def prepare_microphone(self) -> None:
        """Have the microphone ready for the next press (slow: call it off the UI thread)."""
        if not self.paused:
            self.recorder.prepare(self.settings["microphone"])

    def _prepare_later(self) -> None:
        threading.Thread(target=self.prepare_microphone, name="onlyflow-mic-prepare", daemon=True).start()

    def _wake_watcher(self) -> None:
        """After the laptop wakes from sleep, load the speech models again straight away, so the first dictation
        after opening the lid is as fast as any other. (A sleep shows up as a jump in the wall clock.)"""
        last = time.time()
        while True:
            time.sleep(5)
            now = time.time()
            if now - last > 45:
                self.recorder.rescan()                  # the devices may have changed while asleep
                self.prepare_microphone()
            if now - last > 45 and self.settings["preload_on_start"] and not self.paused \
                    and not self._voice_online():
                log.info("The laptop woke up: loading the speech models")
                self.engine.ensure_started()
            last = now

    def snap(self) -> dict:
        """The settings for one piece of work. Hindi is written in Roman letters only for Hinglish output."""
        s = self.settings.snapshot()
        # "Hinglish" in My languages = Hindi speech, written in Roman letters whatever the output language is
        hinglish = "hinglish" in s["languages"]
        s["languages"] = list(dict.fromkeys("hi" if code == "hinglish" else code for code in s["languages"]))
        s["cleanup"]["hinglish"] = hinglish or s["output_language"] == "hinglish"
        return s

    def current_model(self) -> str:
        """What cleans up text and writes summaries right now: an API provider or the local model."""
        return self.text_chain.current()

    def shutdown(self) -> None:
        if self.rec is not None and self.rec.running:
            self.rec.stop()
        self.listener.stop()
        self.recorder.keep_ready = False
        self.recorder.cancel()
        self.recorder.discard()
        self.engine.stop("OnlyFlow is closing")

    def _engine_config(self) -> dict:
        s = self.settings.snapshot()
        return {"idle_unload_minutes": self.idle_minutes(s),
                "engine": {"model_dir": s["model_dir"], "device": self.wanted_device(),
                           "specialist_models": s["specialist_models"], "language_id_dir": s["language_id_dir"],
                           "cpu_model_dir": s["cpu_model_dir"],
                           "ai_model_dir": s["ai_model_dir"], "ai": s["cleanup"].get("ai", True)}}

    def _voice_online(self) -> bool:
        try:
            return self.cloud_stt_entry() is not None
        except Exception:
            return False

    def idle_minutes(self, s) -> float:
        """How long the speech models stay loaded after the last dictation (checked live by the engine). On the
        CPU (Silent mode) the short battery time applies even when plugged in, and when the voice is transcribed
        online the local model is only a fallback, so it is freed after a minute."""
        if self._voice_online():
            return 1
        if on_ac_power() is False or self.wanted_device() == "cpu":
            return s["idle_minutes_battery"]
        return s["idle_minutes_ac"]

    def _engine_state(self, state: str, label: str) -> None:
        if state == "ready" and self.engine.device == "cuda":
            self._gpu_retry_after = 0.0   # the GPU works: forget earlier failed attempts
        if self.paused:
            state, label = "asleep", "Stopped · dictation is off"
        self.model_status.emit(state, label)

    def wanted_device(self) -> str:
        """"cuda" or "cpu": a manual choice if one is active, otherwise the setting for the power source."""
        if self._override:
            return self._override
        if self.settings.get("follow_power_mode", True):
            by_mode = mode_device()        # Performance / Turbo -> GPU, Silent -> CPU
            if by_mode:
                return by_mode
        return self.settings["device_battery" if on_ac_power() is False else "device_ac"]

    def cloud_stt_entry(self, snap=None) -> dict | None:
        """The API key to transcribe with right now, or None for the local model. By default ("api") whenever the
        API | Local switch is on API and the internet works, so no speech model is loaded on the GPU at all; in
        Local mode the voice stays on this PC. ("cpu" = only on the CPU, "always", "off" = never.)"""
        mode = (snap or self.settings).get("cloud_stt", "api")
        if mode == "off" or getattr(self, "text_local", False):
            return None
        chain = getattr(self, "chain", None)
        if chain is None or not chain.available:
            return None
        if mode == "cpu":
            engine = self.engine
            on_cpu = engine.device == "cpu" if getattr(engine, "ready", False) else self.wanted_device() == "cpu"
            if not on_cpu:
                return None
        return cloudstt.entry_for(chain)

    def set_text_local(self, on: bool) -> str | None:
        """The API | Local switch: voice to text and text AI both on the API, or both on this PC. Returns None when
        done, or a short reason the local model can't be used (then it stays on API). Never saved: OnlyFlow always
        starts on API. Switching loads or frees the speech models in the background, so the next dictation is
        instant either way."""
        if on:
            if not self.settings["cleanup"].get("ai", True):
                return "Local model is off: turn on AI polish (Style → Auto cleanup) · staying on API"
            model_dir = self.settings.get("ai_model_dir") or ""
            if not model_dir or not os.path.exists(os.path.join(model_dir, "model.bin")):
                return "Local model not installed · staying on API"
            if getattr(self.engine, "ai_tried", False) and not self.engine.has_ai:
                return "Local model failed to load · staying on API"
        self.text_local = bool(on)
        log.info("Switched by hand to %s", "Local (voice and text on this PC)" if on else "API")
        threading.Thread(target=self._mode_changed, name="onlyflow-mode", daemon=True).start()
        return None

    def _mode_changed(self) -> None:
        """Load what the new mode needs and free what it doesn't."""
        try:
            if self.text_local or not self._voice_online():
                if not self.paused:
                    self.engine.ensure_started()      # Local: models load now, not on the next dictation
                    self.engine.warm()
            else:
                if self.engine.running and not self.engine.keep_awake:
                    self.engine.stop("API mode: the GPU is not needed")
                self.chain.warm()
                self._emit_idle_status()
        except Exception:
            log.exception("switching mode failed")

    def _network_changed(self, online: bool) -> None:
        """API mode and the internet went away: load the local speech model now, so the next dictation (which has to
        run on this PC) doesn't wait for it. When the internet is back the model is freed by the 1-minute timer."""
        if not online and not self.paused and not self.text_local and self.settings["preload_on_start"]:
            log.info("Internet lost in API mode: loading the local speech model")
            self.engine.ensure_started()
        elif online and not self.engine.running:
            self._emit_idle_status()

    def _emit_idle_status(self) -> None:
        if self._voice_online():
            self.model_status.emit("asleep", "Ready · API mode (voice online, GPU free)")
        else:
            self.model_status.emit("asleep", "Ready · models asleep (GPU free)")

    def use_device(self, device: str) -> None:
        """The user picked the processor by hand (until the power source changes): restart the engine on it."""
        self._override = device
        self._gpu_retry_after = 0.0
        log.info("Restarting the speech engine on the %s (requested)", "GPU" if device == "cuda" else "CPU")
        self.engine.restart("processor changed")

    def device_settings_changed(self) -> None:
        self._override = None
        self._gpu_retry_after = 0.0
        self._sync_device()

    def _sync_device(self) -> bool:
        """Restart a running engine when it is on a different processor than wanted (power source changed,
        or the setting did). The GPU is only tried when it is really available, and at most every 30 minutes
        if loading on it fails anyway."""
        e = self.engine
        if not (e.running and e.ready):
            return False
        want = self.wanted_device()
        if e.device == want:
            return False
        if want == "cuda":
            if time.monotonic() < self._gpu_retry_after or not gpu_available():
                return False
            self._gpu_retry_after = time.monotonic() + 1800
        if want == "cpu" and self._voice_online():
            # Silent mode with internet: the voice goes to Groq, so free the GPU instead of loading the CPU model
            log.info("Silent mode: voice to text goes online; unloading the local speech model")
            threading.Thread(target=e.stop, args=("silent mode, voice online",), daemon=True).start()
            return True
        log.info("Switching the speech engine to the %s (%s -> %s)", "GPU" if want == "cuda" else "CPU", e.device, want)
        e.restart("power source / setting")
        return True

    def _power_watcher(self) -> None:
        """React to the charger being plugged in or out, or the Windows power mode changing: the setting for
        the new power source decides CPU or GPU. After a change the GPU can take a few seconds to appear, so
        it is retried for 90 s."""
        seen, watch_until = power_signature(), 0.0
        while True:
            time.sleep(3)
            try:
                now = power_signature()
                if now != seen:
                    seen, watch_until = now, time.monotonic() + 90
                    self._override = None
                    self._gpu_retry_after = 0.0
                if time.monotonic() < watch_until and self._sync_device():
                    watch_until = 0.0
                elif time.monotonic() < watch_until:
                    time.sleep(5)
            except Exception:
                log.debug("power watcher failed", exc_info=True)

    def load_model(self) -> None:
        """Settings changed (e.g. the processor): stop the engine; it restarts with them on the next dictation."""
        threading.Thread(target=self.engine.stop, args=("settings changed",), daemon=True).start()

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self.listener.set_enabled(not paused)
        self.paused_changed.emit(paused)
        self._emit_status()                  # the status box must say "Stopped" even when no model is loaded
        recorder = getattr(self, "recorder", None)
        if recorder is not None:             # "Stopped" lets go of the microphone too
            if paused:
                recorder.discard()
            else:
                self._prepare_later()

    def _emit_status(self) -> None:
        """What the status box should say right now."""
        if self.paused:
            self.model_status.emit("asleep", "Stopped · dictation is off")
        elif self.engine.ready:
            label = "GPU" if self.engine.device == "cuda" else "CPU"
            self.model_status.emit("ready", f"Ready · voice on this PC · {label}")
        elif self.engine.running:
            self.model_status.emit("loading", "Loading speech models…")
        else:
            self._emit_idle_status()

    def stop_service(self) -> None:
        """Stop OnlyFlow from dictating: shortcuts off, speech models unloaded, GPU free. The window stays open."""
        self.set_paused(True)
        threading.Thread(target=self.engine.stop, args=("stopped by the user",), daemon=True).start()

    def restart_service(self) -> None:
        """Turn the shortcuts back on. Local mode (or no internet): reload the speech models. API mode: they are not
        needed, so none is loaded."""
        self.set_paused(False)
        self._gpu_retry_after = 0.0
        if self.text_local or not self._voice_online():
            self.engine.restart("restarted by the user")
        else:
            threading.Thread(target=self._mode_changed, name="onlyflow-mode", daemon=True).start()

    def apply_settings(self) -> None:
        self.listener.hold_ms = self.settings["hold_ms"]
        self.listener.configure(self.settings["shortcuts"])
        self.shortcuts_changed.emit(self.settings["shortcuts"])
        self.pill.set_show_idle(self.settings["show_idle_pill"])
        self.recorder.keep_ready = self.settings.get("mic_standby", True)
        if not self.recorder.keep_ready:
            self.recorder.discard()
        else:
            self._prepare_later()            # (a no-op unless another microphone was picked)

    # -- dictation flow ------------------------------------------------------------------

    @Slot()
    def _on_press(self) -> None:
        """TAB went down. Listen already: most people start talking as they press, and waiting for the
        hold threshold cut off the first syllable ("হ্যালো" was transcribed as "লো")."""
        if not self.settings["capture_on_press"] or self.recorder.active:
            return
        try:
            t0 = time.perf_counter()
            self.recorder.start(self.settings["microphone"])
            self._mic_open = (time.perf_counter() - t0, "on key press")
            self._prerolling = True
            self._watch_mic()
        except Exception:
            log.debug("early capture failed", exc_info=True)

    def _watch_mic(self, again: bool = False) -> None:
        """A good stream delivers within 40-60 ms. Look soon after starting, not only when the hold is confirmed:
        every moment a dead stream goes unnoticed is speech lost."""
        QTimer.singleShot(MIC_CHECK_MS, lambda: self._check_mic(again))

    def _check_mic(self, again: bool = False) -> None:
        if not self.recorder.silent_stream:
            return
        try:
            self._revive_mic(rescan=again)
        except Exception:
            log.warning("Could not reopen the microphone", exc_info=True)
            return
        if not again:
            self._watch_mic(again=True)       # still nothing: re-read the device list too

    def _revive_mic(self, rescan: bool) -> None:
        report = self.recorder.silence_report()
        began = time.perf_counter()
        self.recorder.reopen(self.settings["microphone"], rescan=rescan)
        log.warning("The microphone delivered nothing (%s); opened it again%s in %.2f s", report,
                    " after re-reading the device list" if rescan else "", time.perf_counter() - began)

    @Slot()
    def _on_tap(self) -> None:
        """It was just a Tab keystroke: drop the early audio without looking at it."""
        if self._prerolling:
            self._prerolling = False
            self.recorder.cancel()

    @Slot()
    def _on_start(self) -> None:
        self._session += 1
        self._ctx = appcontext.foreground()
        try:
            if not (self._prerolling and self.recorder.active):
                t0 = time.perf_counter()
                self.recorder.start(self.settings["microphone"])
                self._mic_open = (time.perf_counter() - t0, "after the hold")
                self._watch_mic()
            self._prerolling = False
            if self.recorder.silent_stream:      # unplugged or lost after sleep, and not yet noticed
                self._revive_mic(rescan=False)
                self._watch_mic(again=True)
        except Exception:
            log.exception("microphone start failed")
            self.pill.set_state(MESSAGE, "Microphone unavailable", hold=2.5)
            return
        self._started_at = time.perf_counter()
        log.info("Recording from %s at %d Hz", self.recorder.device_name, self.recorder._rate)
        self.pill.set_state(LISTENING)
        self.engine.keep_awake = True  # a long dictation must never outlast the idle timer
        threading.Thread(target=self._wake_engine, name="onlyflow-wake-engine", daemon=True).start()
        # The language is decided on the whole clip after release, never from the first seconds:
        # an English "Hi" / "Hey bro" before Bengali made Whisper translate the rest into English.
        timer = threading.Timer(MAX_SECONDS, self._hit_limit, args=(self._session,))
        timer.daemon = True
        timer.start()

    def _wake_engine(self) -> None:
        """Off the UI thread: starting the engine process can take a second on a cold disk, and while the UI thread
        waited for it the key release was not handled, so the recording kept running after the key was let go."""
        try:
            if self.chain.available:
                self.chain.warm()              # the HTTPS connection is ready by the time the key is released
            if self.cloud_stt_entry() is not None and not self.engine.running:
                return                         # transcribed online: don't spend 6+ s loading the CPU model
            if not self._sync_device():
                self.engine.ensure_started()   # only a confirmed hold wakes it, never an ordinary Tab keystroke
                self.engine.warm()
        except Exception:
            log.exception("could not start the speech engine")

    def _hit_limit(self, session: int) -> None:
        if self._session == session and self.recorder.active:      # still recording after MAX_SECONDS
            self._hold_stopped.emit()

    @Slot()
    def _on_stop(self) -> None:
        if not self.recorder.active:
            log.info("Key released, but the microphone was not recording")
            return
        peak = self.recorder.peak
        self.pill.set_state(PROCESSING)      # show "stopped" at once; closing the microphone can take a moment
        tl = timing.Timeline()
        mic = getattr(self, "_mic_open", None)
        if mic:
            tl.add("mic open", mic[0], mic[1])
        t0 = time.perf_counter()
        audio, rate = self.recorder.stop_raw()       # resampled in the worker thread: the window stays free
        tl.add("release->audio", time.perf_counter() - t0)
        self.engine.keep_awake = False
        self.engine.touch()
        seconds = audio.size / rate
        if seconds < MIN_SECONDS:
            log.info("Released after %.2fs: too short to transcribe", seconds)
            self.pill.set_state(IDLE)
            return
        if peak < 0.004:
            log.info("Released after %.1fs: the microphone heard nothing (peak %.4f)", seconds, peak)
            reason = micstate.silence_reason(self.recorder.device_name) if peak == 0 else None
            self.pill.set_state(MESSAGE, reason or "Didn't hear anything — check your mic", hold=4.0 if reason else 2.5)
            return
        self.engine.touch()
        if not self.engine.ready and self.cloud_stt_entry() is None:
            self.pill.set_state(MESSAGE, "Waking up speech models…")
        else:
            self.pill.set_state(PROCESSING)
        session, ctx, snap = self._session, self._ctx, self.snap()
        threading.Thread(target=self._process, args=(session, audio, seconds, ctx, snap, tl, rate),
                         name="onlyflow-transcribe", daemon=True).start()

    def _check_start(self, audio) -> None:
        """Exact digital silence at the start means the microphone itself was not delivering sound yet
        (noise-removal microphones such as NVIDIA Broadcast do this): the first words are gone."""
        lost = leading_silence(audio)
        if lost >= 0.6:
            log.warning("The microphone %s delivered %.1f s of pure silence before any sound",
                        self.recorder.device_name, lost)
            self._mic_cut_first_words = True

    def _process(self, session, audio, seconds, ctx, snap, tl=None, rate=TARGET_RATE) -> None:
        tl = tl or timing.Timeline()
        timing.use(tl)
        self._timeline = tl
        try:
            if rate != TARGET_RATE:
                with tl.step("resample"):
                    audio = resample(audio, rate)
            if getattr(self, "recorder", None) is not None:
                self._check_start(audio)
            started = tl.released
            hints = ", ".join(snap["dictionary"])[:400]
            chain = getattr(self, "text_chain", None)   # the Text AI switch decides API or local
            target = snap.get("output_language", "spoken")
            online = chain is not None and chain.available
            with tl.step("voice"):
                result = self._cloud_transcribe(audio, snap, hints)
            if result is None:
                cold = "" if getattr(self.engine, "ready", True) else "engine was loading"
                with tl.step("voice local" + (f" ({cold})" if cold else "")):
                    if LOCAL_TRANSLATE and target == "en" and not online:
                        # English output without an API key: Whisper itself translates other languages into English
                        result = self.engine.transcribe(audio, snap["languages"], hints, translate=True)
                    else:
                        result = self.engine.transcribe(audio, snap["languages"], hints)
            log.info("Transcribed %.1fs of audio as %s with %s in %.2fs", seconds, result.language, result.model,
                     time.perf_counter() - started)
            raw = result.text
            # Hinglish spoken: the API gets the Devanagari itself, so English words and names come out spelled
            # right (बॉल -> ball, not "bol"). The local converter only when no key can answer.
            api_hinglish = online and target == "hinglish" and snap["cleanup"].get("hinglish", True)
            with tl.step("rules"):
                pre = prepare(raw, snap, roman=not api_hinglish)
            converted = None
            if api_hinglish and has_devanagari(pre):
                with tl.step("hinglish"):
                    converted = textai.hinglish_from_hindi(pre, chain)
            if api_hinglish:
                pre = converted or to_roman(pre)
            if pre and target != "spoken":
                with tl.step("output language"):
                    pre = textai.to_output(pre, target, chain, spoken=result.language)   # the selected language
            hinglish_out = target == "hinglish" or snap["cleanup"].get("hinglish", False)
            if pre and hinglish_out:
                pre = hinglishfix.fix(pre, snap.get("hinglish_words"))    # nahin -> nahi, cloud code -> Claude Code
            polished = pre
            # "create a detailed prompt ...", "... in email format", "call to action ...": type the finished
            # prompt/email/CTA instead of the dictation. Built from the rule-cleaned text, never the AI's rewrite.
            with tl.step("command"):
                made = compose.run(pre, snap, self.engine.write if snap["cleanup"].get("ai", True) else None,
                                   chain) if pre else None
            if made:
                log.info("Composed a %s from %d words", made[0], len(pre.split()))
                rich = personalize(made[1], snap)
                text = to_plain(rich)
                self.last_raw, self.last_rule_text, self.last_rich = raw, finish(pre, snap, ctx.category), rich
                out = rich + (" " if snap["trailing_space"] else "")
                self._paste(out, started, getattr(ctx, "hwnd", 0))
                self.history.add(text, raw, ctx.display_name, ctx.category, seconds)
                self._finished.emit(session, text, raw, ctx, seconds)
                if snap["keep_recordings"]:
                    save_recording(audio)
                return
            api_text = None
            if pre and online and not converted:
                with tl.step("polish"):
                    api_text = textai.polish(pre, target, chain)
            if converted:
                api_text = pre           # already cleaned by the API in the same step
            if api_text:
                polished = api_text      # an API key is set: it fixes the grammar (and only the grammar)
            elif api_text == "":
                pass                     # the API answered but changed too much: keep the rule-cleaned text
            elif getattr(self.engine, "device", None) == "cpu" and len(pre.split()) > 12:
                pass                     # the local AI model takes 5-15 s on the CPU: rules only, so the text is instant
            elif (pre and snap["cleanup"].get("ai", True) and dominant_script(pre) in snap["ai_scripts"]
                    and needs_cleanup(pre) and not (snap["cleanup"].get("structure", True) and is_list(pre))):
                with tl.step("local AI cleanup"):
                    fix = self.engine.correct(pre, result.language)
                polished = fix.text  # equals `pre` whenever the model is unavailable or its output is rejected
                log.info("AI cleanup: %s in %.2fs (%d -> %d chars)%s", "changed" if fix.was_modified else
                         "unchanged" if fix.accepted else "skipped", fix.seconds, len(pre), len(fix.text),
                         # the reason may quote dictated words in brackets: keep those out of the log
                         f" [{fix.reason.split(' (')[0]}]" if fix.reason else "")
            if polished != pre:
                polished = guard.only_spoken(pre, polished)   # nothing the speaker did not say, at the start or end
                if hinglish_out:
                    polished = hinglishfix.fix(polished, snap.get("hinglish_words"))   # the API may respell them
            rich = finish(polished, snap, ctx.category, rich=True)   # keeps **bold** for rich-text apps
            text = to_plain(rich)                                      # history, copies and logs never see markers
            self.last_raw, self.last_rule_text = raw, finish(pre, snap, ctx.category)
            self.last_rich = rich
            if text:
                out = rich + (" " if snap["trailing_space"] and not text.endswith("\n") else "")
                self._paste(out, started, getattr(ctx, "hwnd", 0))
                learnwatch.start(text, getattr(self, "settings", None))   # learn the words fixed by hand in this box
                self.history.add(text, raw, ctx.display_name, ctx.category, seconds)
            self._finished.emit(session, text, raw, ctx, seconds)
            if snap["keep_recordings"]:
                save_recording(audio)
        except Exception as exc:
            log.exception("transcription failed")
            self._failed.emit(session, str(exc))

    def _cloud_transcribe(self, audio, snap, hints):
        """Transcribe through the API key (Silent mode + internet), or None to use the local model."""
        entry = self.cloud_stt_entry(snap)
        if entry is None:
            return None
        allowed = set(snap["languages"]) | {"en"}
        if "hi" in allowed:
            allowed.add("ur")              # Whisper sometimes calls Hindi "Urdu"; the script check below decides
        started = time.perf_counter()
        if snap["cleanup"].get("hinglish", False) or snap.get("output_language") == "hinglish":
            # a Roman Hinglish sample + your names: Hindi comes back in Roman letters, names spelled right
            hints = hinglishfix.prompt_for(snap.get("hinglish_words"), snap.get("dictionary"))
        restricted = bool(snap["languages"]) and "auto" not in snap["languages"]
        clip = trim_silence(audio)
        forced = ""
        for attempt in (1, 2):
            try:
                text, language = cloudstt.transcribe_any(self.chain, clip, hints, forced)
                if hinglishfix.echoes_prompt(text, hints):
                    log.info("Online speech-to-text only repeated its hint (no speech heard)")
                    text = ""
            except Exception as exc:
                log.warning("Online speech-to-text failed (%s); using the local model", str(exc)[:160])
                self.chain.net.check_now()
                return None
            if language == "ur":
                language = "hi"            # Hindi in Roman or Devanagari letters that Whisper labelled Urdu
            script = dominant_script(text)
            if script == "latin" and restricted and language not in allowed:
                # Roman letters with a wrong label ("arabic" for Roman Hinglish): the words are fine, only the label
                # is off. Re-asking or loading the local model (15-50 s) would only slow this dictation down.
                log.info("Online speech-to-text labelled Roman text %s; taking it as %s", language,
                         "hi" if "hi" in allowed else "en")
                language = "hi" if "hi" in allowed else "en"
            if script != "arabic" and not (restricted and language not in allowed):
                break
            if attempt == 2:
                log.info("Online speech-to-text still heard %s in %s script; using the local model", language,
                         script)
                return None
            # Urdu script or a language you don't speak: ask once more with your language set (~0.3 s), instead of
            # waking the local model
            forced = "hi" if "hi" in allowed else next((c for c in sorted(allowed) if c != "en"), "en")
            log.info("Online speech-to-text heard %s in %s script; asking again as %s", language, script, forced)
        log.info("Transcribed online with %s in %.2fs", cloudstt.MODELS.get(entry.get("provider"), "API"),
                 time.perf_counter() - started)
        return Result(text, language or "en", "groq " + cloudstt.MODELS.get(entry.get("provider"), ""))

    def _paste(self, text: str, started: float, hwnd: int = 0) -> None:
        """Type the dictation where the cursor is (any selected text is replaced). Always pasted: Windows'
        "is this a text box" answer is wrong for Claude, Chrome and other Electron apps, so it is not asked."""
        tl = getattr(self, "_timeline", None)
        t0 = time.perf_counter()

        def pasted() -> None:
            total = time.perf_counter() - started
            log.info("Release to text on screen: %.2fs", total)
            if tl is not None:
                tl.add("paste", time.perf_counter() - t0)
                log.info("%s", tl.report(total))
        paste.paste_text(text, hwnd=hwnd, on_pasted=pasted)

    @Slot(int, str, str, object, float)
    def _on_finished(self, session, text, raw, ctx, seconds) -> None:
        if not text:
            self.pill.set_state(MESSAGE, "Didn't catch that", hold=2.0)
            return
        self.last_text = text
        log.info("Dictated %d words into %s (%s) in %.1fs", len(text.split()), ctx.exe, ctx.category, seconds)
        if session == self._session and not self.recorder.active:
            if getattr(self, "_mic_cut_first_words", False):
                self._mic_cut_first_words = False
                self.pill.set_state(MESSAGE, "Your microphone cut off the first words: try the laptop mic in Settings",
                                    hold=5.0)
            else:
                self.pill.set_state(DONE, hold=0.7)
        self.history_changed.emit()

    @Slot(int, str)
    def _on_failed(self, session, message) -> None:
        if not self.recorder.active:
            short = "Speech model not ready" if "model" in message.lower() else "Something went wrong"
            self.pill.set_state(MESSAGE, short, hold=2.5)

    @Slot(str)
    def _on_action(self, name: str) -> None:
        """A one-shot shortcut (see hotkey.ACTION_DEFAULTS) was pressed."""
        if name == "open_app":
            self.open_requested.emit()
        elif name == "record_toggle":
            self.toggle_recording()
        elif name == "copy_last":
            recent = self.history.recent(1)
            text = self.last_text or (recent[0]["text"] if recent else "")
            if text:
                threading.Thread(target=self._copy_and_maybe_paste, args=(text,), daemon=True).start()
            else:
                self.pill.set_state(MESSAGE, "Nothing dictated yet", hold=1.5)

    # -- recording mode -----------------------------------------------------------------------------------

    def toggle_recording(self) -> None:
        if self._rec_starting:
            return                      # still opening the devices: a second press must not start another one
        if self.rec is not None and self.rec.running:
            self.stop_recording()
        else:
            self.start_recording()

    def start_recording(self) -> None:
        if self.rec is not None and self.rec.running:
            return
        snap = self.snap()
        hints = ", ".join(snap["dictionary"])[:400]
        online_english = LOCAL_TRANSLATE and snap["output_language"] == "en" and not self.chain.available

        def transcribe(audio):
            if online_english:
                result = self.engine.transcribe(audio, snap["languages"], hints, translate=True)
            else:
                result = self.engine.transcribe(audio, snap["languages"], hints)
            return result.text, result.language

        session = recsession.RecordingSession(self.store, transcribe, snap, self.text_chain, self._recording_state,
                                              tuple(snap["recording_sources"]))
        self.engine.hold("recording", True)
        threading.Thread(target=self.engine.ensure_started, daemon=True).start()
        self.pill.set_state(MESSAGE, "Starting the recording…", hold=1.5)      # at once, while the devices open
        previous, self.rec, self._rec_starting = self.rec, session, True

        def go() -> None:
            try:
                session.start()                 # opening the sound devices can take seconds: not on the UI thread
            except Exception as exc:
                log.exception("could not start recording")
                self.engine.hold("recording", False)
                self.rec = previous
                self._toast.emit("Couldn't start recording: " + str(exc)[:60])
            finally:
                self._rec_starting = False
        threading.Thread(target=go, name="onlyflow-rec-start", daemon=True).start()

    def stop_recording(self) -> None:
        if self.rec is not None and self.rec.running:
            self.rec.stop()

    def _recording_state(self, state: str, rec_id: int) -> None:
        """Called from the recording's threads."""
        if state in ("ready", "failed"):
            self.engine.hold("recording", False)
        self.recording_changed.emit(state, rec_id)
        if state == "processing":
            self._toast.emit("Recording stopped: writing the summary…")
        elif state == "ready":
            self._toast.emit("Your recording summary is ready")
        elif state == "failed":
            self._toast.emit("The recording could not be saved")

    def resummarize(self, rec_id: int) -> None:
        """Write the clean text, summary and title of a saved recording again (e.g. after adding an API key)."""
        def go() -> None:
            row = self.store.get(rec_id)
            if not row or not row["transcript"]:
                return
            try:
                self.store.update(rec_id, status="processing")
                self.recording_changed.emit("processing", rec_id)
                made = recsession.build_notes(recsession.raw_pieces_of(row["transcript"]), self.snap(), self.text_chain)
                made.pop("title")                      # keep the title: the user may have renamed it
                self.store.update(rec_id, status="ready", **made)
                self.recording_changed.emit("ready", rec_id)
            except Exception:
                log.exception("could not summarize recording %d again", rec_id)
                self.store.update(rec_id, status="ready")
                self.recording_changed.emit("failed", rec_id)
        threading.Thread(target=go, name="onlyflow-resummarize", daemon=True).start()

    def _copy_and_maybe_paste(self, text: str) -> None:
        """Paste the last dictation where the cursor is (replacing any selected text) and leave it on the
        clipboard. paste_text waits until the shortcut's keys (Alt, Ctrl...) are released, since Ctrl+V sent
        while Alt is still held is Ctrl+Alt+V, which pastes nothing."""
        paste.paste_text(text, keep=True)
        self._toast.emit("Pasted your last dictation")

    @Slot()
    def _on_cancel(self) -> None:
        self._prerolling = False
        self._session += 1
        self.recorder.cancel()
        self.engine.keep_awake = False
        self.engine.touch()
        self.pill.set_state(IDLE)

    def paste_last(self, version: str = "final") -> None:
        """Re-insert the last dictation: "final", "rules" (without AI cleanup) or "raw" (speech engine output)."""
        text = {"final": self.last_rich or self.last_text, "rules": self.last_rule_text, "raw": self.last_raw}[version]
        if text:
            threading.Thread(target=paste.paste_text, args=(text,), daemon=True).start()
