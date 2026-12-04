"""On-device speech recognition. Nothing leaves this computer.

Pipeline: pick the language among the ones the user speaks, then transcribe with the best model
for it. Whisper large-v3-turbo handles English and every other language; Bengali and Hindi go to
Whisper models fine-tuned on those languages, because the general model writes Bengali as
misspelled Hindi or Gujarati.

Language choice (tuned on real recordings of the user's speech):
  1. Whisper's guess on the whole clip is reliable for English only when it is near-certain
     (>= 98.5 %): the user's English scores 1.00, their Bengali up to 0.97.
  2. Otherwise a dedicated language-ID model (VoxLingua107) picks among the remaining languages.
     It separates Bengali from Hindi reliably, where Whisper scored the user's Bengali at 0 %; it is
     not used for English because it labels this user's accented English as Hindi.
  Never decide from the first seconds: the user often opens with English words ("Hi", "Hey bro").
"""

import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .power import on_ac_power
from .translit import english_share, sounds_alike

log = logging.getLogger(__name__)

# OnlyFlow never goes online: stop huggingface_hub (used by SpeechBrain/faster-whisper) from
# re-validating files that are already on disk.
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"


def _register_cuda_dlls() -> None:
    """Make pip-installed NVIDIA runtime DLLs (nvidia-cublas-cu12, nvidia-cudnn-cu12) loadable."""
    try:
        import nvidia
    except ImportError:
        return
    for root in nvidia.__path__:
        for sub in ("cublas", "cudnn", "cuda_runtime", "cuda_nvrtc"):
            bin_dir = Path(root, sub, "bin")
            if bin_dir.is_dir():
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


_register_cuda_dlls()

# Hindi and Urdu are one spoken language (we write it in Devanagari); Assamese is close to Bengali
# and shares its script, so language-ID votes for it count toward Bengali.
LANGUAGE_FAMILY = {"ur": "hi", "as": "bn"}
ENGLISH_SURE = 0.985
SMALL_MODEL_ENGLISH = 0.45   # CPU's small model: English when it is the top guess with at least this share
ENGLISH_WORD_SHARE = 0.70   # at least this share of the English transcript must be real English words ...
SOUND_ALIKE = 0.70          # ... and it must sound like the Bengali/Hindi text (just spelled differently)
LID_SHARP = 0.97            # at this language-ID certainty on Bengali/Hindi the English check is skipped
SILENCE = np.zeros(8000, np.float32)


HINDI_SPECIALIST_MAX_SECONDS = 20.0   # beyond this the general model is used for Hindi (~2.7 s per 11 s chunk)
SPECIALIST_CHUNK_SECONDS = 11.0       # the Hindi model returns nothing for chunks over ~16 s


def split_at_pauses(audio: np.ndarray, target: float, rate: int = 16000) -> list[np.ndarray]:
    """Cut long audio at the quietest 100 ms near every `target` seconds (never mid-word if avoidable)."""
    if audio.size <= (target + 3) * rate:
        return [audio]
    cuts, start = [], 0
    while audio.size - start > (target + 3) * rate:
        lo, hi = start + int((target - 3) * rate), start + int((target + 3) * rate)
        best = min(range(lo, hi, 800), key=lambda i: float(np.mean(audio[i:i + 1600] ** 2)))
        cuts.append(best + 800)
        start = cuts[-1]
    edges = [0, *cuts, audio.size]
    return [audio[a:b] for a, b in zip(edges, edges[1:])]


def trim_silence(audio: np.ndarray, rate: int = 16000, pad: float = 0.35) -> np.ndarray:
    """Cut silence before the first and after the last loud frame; nothing in between is touched.

    Trailing silence is where Whisper invents text ("Thank you.", "13."); cutting inside speech is
    what made the VAD lose words, so only the two ends are trimmed, with generous padding.
    """
    frame = int(0.02 * rate)
    n = audio.size // frame
    if n < 5:
        return audio
    rms = np.sqrt(np.mean(audio[: n * frame].reshape(n, frame) ** 2, axis=1))
    floor = np.percentile(rms, 10)
    threshold = max(floor * 3.0, rms.max() * 0.05, 1e-4)
    loud = np.flatnonzero(rms > threshold)
    if loud.size == 0:
        return audio
    start = max(0, loud[0] * frame - int(pad * rate))
    end = min(audio.size, (loud[-1] + 1) * frame + int(pad * rate))
    return audio[start:end]


@dataclass
class Result:
    text: str
    language: str
    model: str


class LanguageID:
    """VoxLingua107 ECAPA language identification (SpeechBrain), on the CPU."""

    def __init__(self, model_dir: Path) -> None:
        import re

        import torch
        from speechbrain.inference.classifiers import EncoderClassifier
        from speechbrain.utils.fetching import LocalStrategy

        self._torch = torch
        # hyperparams.yaml names the Hugging Face repo as pretrained_path, which made every load ask the internet
        # for label_encoder.txt (~1.5 s, and a wait when offline); every file is in model_dir already.
        self._clf = EncoderClassifier.from_hparams(source=str(model_dir), savedir=str(model_dir),
                                                   run_opts={"device": "cpu"}, local_strategy=LocalStrategy.NO_LINK,
                                                   overrides={"pretrained_path": str(model_dir)})
        text = (model_dir / "label_encoder.txt").read_text(encoding="utf-8")
        self._codes = {int(m.group(2)): m.group(1) for m in re.finditer(r"'(\w+): [^']*' => (\d+)", text)}

    def scores(self, audio: np.ndarray) -> dict[str, float]:
        """Probability per language family."""
        with self._torch.inference_mode():
            emb = self._clf.encode_batch(self._torch.from_numpy(audio).unsqueeze(0))
            probs = self._torch.softmax(self._clf.mods.classifier(emb).squeeze(), dim=-1)
        out: dict[str, float] = {}
        for i, p in enumerate(probs.tolist()):
            code = LANGUAGE_FAMILY.get(self._codes.get(i, ""), self._codes.get(i, ""))
            out[code] = out.get(code, 0.0) + p
        return out


class Transcriber:
    def __init__(self, model_dir: str, device: str = "auto", specialists: dict[str, str] | None = None,
                 lid_dir: str | None = None, cpu_model_dir: str | None = None) -> None:
        self.model_dir = model_dir
        # On the CPU the big model needs ~6 s per pass; a smaller one needs ~1.5 s, so dictation stays quick
        self.cpu_model_dir = cpu_model_dir if cpu_model_dir and Path(cpu_model_dir, "model.bin").exists() else None
        self.active_dir = model_dir   # the general model actually loaded
        self.device_pref = device
        self.specialist_dirs = {k: v for k, v in (specialists or {}).items() if Path(v, "model.bin").exists()}
        self.lid_dir = lid_dir
        self.device = None
        self.device_note: str | None = None   # why the CPU is used, when it is
        self.error: str | None = None
        self._model = None
        self._specialists: dict[str, object] = {}
        self._lid: LanguageID | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()
        self._unsure = False
        self._verify_english = False
        self._word_tokenizer = None
        self._extra_ready ={lang: threading.Event() for lang in self.specialist_dirs}
        self._lid_ready = threading.Event()
        self._has_lid = bool(lid_dir and Path(lid_dir, "embedding_model.ckpt").exists())

    @property
    def ready(self) -> bool:
        return self._ready.is_set() and self._model is not None

    def load_async(self, on_done=None) -> None:
        def run():
            self.load()
            if on_done:
                on_done()
        threading.Thread(target=run, name="onlyflow-model", daemon=True).start()

    def _open(self, path: str, specialist: bool):
        from faster_whisper import WhisperModel
        import ctranslate2

        attempts = []
        gpus = ctranslate2.get_cuda_device_count() if self.device_pref in ("auto", "cuda") else 0
        if gpus > 0:
            attempts.append(("cuda", "int8_float16"))  # half the VRAM of float16, so it stays resident
        elif self.device_pref in ("auto", "cuda"):
            ac = on_ac_power()
            self.device_note = ("The NVIDIA GPU isn't available for speech right now" +
                                (" (the laptop is on battery: many laptops switch the GPU off for compute in "
                                 "balanced/eco mode)." if ac is False else " (check the NVIDIA driver)."))
            log.warning("No NVIDIA GPU available for compute (on AC power: %s); using the CPU", ac)
        if self.device_pref != "cuda" or not attempts:
            attempts.append(("cpu", "int8"))
        last = None
        for device, compute in attempts:
            try:
                if device == "cpu" and not specialist and self.cpu_model_dir:
                    path = self.cpu_model_dir
                if not specialist:
                    self.active_dir = path
                model = WhisperModel(path, device=device, compute_type=compute, cpu_threads=min(12, os.cpu_count() or 4))
                list(model.transcribe(np.zeros(16000, np.float32), language="en", beam_size=1)[0])  # warm-up
                log.info("Loaded %s on %s (%s)", Path(path).name, device, compute)
                return model, device
            except Exception as exc:  # e.g. CUDA runtime libraries missing
                log.warning("Could not load %s on %s: %s", Path(path).name, device, exc)
                last = exc
        raise RuntimeError(str(last))

    def load(self) -> None:
        if not Path(self.model_dir, "model.bin").exists():
            self.error = f"Speech model not found in {self.model_dir}"
            log.error(self.error)
            self._ready.set()
            return
        try:
            self._model, self.device = self._open(self.model_dir, specialist=False)
            self.error = None
        except RuntimeError as exc:
            self.error = str(exc)
            self._ready.set()
            self._set_all_loaded()
            return
        # English needs only the general model, so dictation can start now. The Bengali/Hindi models and
        # the language detector load in the background; a clip that needs one waits for just that one.
        self._ready.set()
        threading.Thread(target=self._load_extras, name="onlyflow-extras", daemon=True).start()

    def _load_extras(self) -> None:
        # The language detector first: every clip Whisper isn't sure is English waits for it, and loading it after
        # the Bengali model (while the local text AI also loaded) once kept the first Hinglish dictation 37 s.
        self._load_lid()
        for lang, path in sorted(self.specialist_dirs.items(), key=lambda kv: kv[0] != "bn"):  # small one first
            if lang == "hi" and self.device == "cpu":
                # The 3 GB Hindi model takes minutes to load and ~15-25 s per sentence on a CPU. The general
                # model reads Hindi in about a second, so it is used instead until the GPU is available.
                log.info("On the CPU: skipping the Hindi specialist (the general model reads Hindi instead)")
                self._extra_ready[lang].set()
                continue
            try:
                self._specialists[lang] = self._open(path, specialist=True)[0]
            except RuntimeError:
                log.warning("Falling back to the general model for %s", lang)
            finally:
                self._extra_ready[lang].set()
        self._set_all_loaded()

    def wait_for_language_id(self, timeout: float = 90.0) -> None:
        self._lid_ready.wait(timeout)

    def _load_lid(self) -> None:
        try:
            if self.lid_dir and Path(self.lid_dir, "embedding_model.ckpt").exists():
                self._lid = LanguageID(Path(self.lid_dir))
                log.info("Language ID loaded")
        except Exception:
            log.exception("Language ID unavailable; using Whisper's guess")
        finally:
            self._lid_ready.set()

    def _set_all_loaded(self) -> None:
        for event in (*self._extra_ready.values(), self._lid_ready):
            event.set()

    def _specialist_for(self, lang: str):
        """The fine-tuned model for `lang`, waiting for it if it is still loading in the background."""
        if lang not in self.specialist_dirs:
            return None
        self._extra_ready[lang].wait(timeout=180)
        return self._specialists.get(lang)

    def close(self) -> None:
        """Drop every model so the GPU memory can be reused (the engine process exits after this)."""
        self._specialists.clear()
        self._model = self._lid = None

    # -- transcription -------------------------------------------------------------------

    def warm_up(self) -> None:
        """Touch every model once so Windows pages its GPU memory back in while the user is still talking."""
        if not self.ready:
            return

        def run():
            t0 = time.perf_counter()
            with self._lock:
                for model in (self._model, *list(self._specialists.values())):
                    list(model.transcribe(SILENCE, language="en", beam_size=1, vad_filter=False, temperature=0.0,
                                          without_timestamps=True, max_new_tokens=1)[0])
            log.info("Warm-up %.2fs", time.perf_counter() - t0)
        threading.Thread(target=run, name="onlyflow-warmup", daemon=True).start()

    def transcribe(self, audio: np.ndarray, languages: list[str] | None = None, prompt: str | None = None,
                   language: str | None = None, translate: bool = False) -> Result:
        """Transcribe, choosing the language only among `languages` (any language if empty).
        With translate=True speech in another language comes back in English (Whisper's own translation)."""
        result = self._transcribe(audio, languages, prompt, language)
        if translate and result.language != "en" and result.text.strip():
            t0 = time.perf_counter()
            with self._lock:
                segments, _info = self._model.transcribe(
                    trim_silence(audio), language=result.language, task="translate", beam_size=5, vad_filter=False,
                    temperature=0.0, condition_on_previous_text=False, without_timestamps=True)
                text = " ".join(s.text.strip() for s in segments).strip()
            log.info("Translated %s speech into English in %.2fs", result.language, time.perf_counter() - t0)
            if text:
                return Result(text, "en", Path(self.active_dir).name)
        return result

    def _transcribe(self, audio: np.ndarray, languages: list[str] | None = None, prompt: str | None = None,
                    language: str | None = None) -> Result:
        self._ready.wait()
        if self._model is None:
            raise RuntimeError(self.error or "Speech model unavailable")
        audio = trim_silence(audio)
        seconds = audio.size / 16000
        with self._lock:
            t0 = time.perf_counter()
            self._unsure = False
            self._verify_english = False
            lang = language or self._choose(audio, languages or [])
            t1 = time.perf_counter()
            result = self._decode_language(audio, lang, prompt)
            if lang != "en" and self._verify_english and (not languages or "en" in languages):
                english = self._english_if_transliteration(audio, prompt, result)
                if english is not None:
                    log.info("Transcribed %.1fs of audio as en with %s: the %s text only spelled English words "
                             "in its own letters (language %.2fs, transcription %.2fs)", seconds, english.model,
                             result.language, t1 - t0, time.perf_counter() - t1)
                    return english
            # A model that returns (almost) nothing for real speech has the wrong language or can't
            # handle this clip: try the other options and keep the fuller transcript.
            sparse = self._too_short(result.text, seconds)
            # For English only a very sparse result counts (a Bengali dictation with an English opening
            # came back as 9 words for 25 s); short English phrases must never be re-read as Bengali.
            if (lang != "en" and (sparse or self._unsure)) or (lang == "en" and self._too_short(
                    result.text, seconds, words_per_second=0.4, min_seconds=10.0)):
                alternatives = [l for l in dict.fromkeys([*self.specialist_dirs, lang]) if l != lang and l != "en"]
                tried = [result]
                for alt in alternatives:
                    tried.append(self._decode_language(audio, alt, prompt))
                if sparse and lang != "en":
                    tried.append(self._decode_language(audio, lang, prompt, force_general=True))
                best = max(tried, key=lambda r: len(r.text.split()))
                if best is not result and len(best.text.split()) >= max(2, 1.3 * len(result.text.split())):
                    log.info("Fallback: %s %d words -> %s %d words", result.language, len(result.text.split()),
                             best.language, len(best.text.split()))
                    result = best
            log.info("Transcribed %.1fs of audio as %s with %s: language %.2fs, transcription %.2fs",
                     seconds, result.language, result.model, t1 - t0, time.perf_counter() - t1)
            return result

    def _is_english_word(self, word: str) -> bool:
        """A common English word is a single token in Whisper's vocabulary; romanized Hindi is not."""
        if self._word_tokenizer is None:
            from tokenizers import Tokenizer
            self._word_tokenizer = Tokenizer.from_file(str(Path(self.active_dir, "tokenizer.json")))
        return len(self._word_tokenizer.encode(" " + word, add_special_tokens=False).ids) == 1

    def _english_if_transliteration(self, audio: np.ndarray, prompt: str | None, indic: Result) -> Result | None:
        """If the Bengali/Hindi text merely spells out English words, return the English transcript instead.

        Needs both: the English transcript is made of real English words AND it sounds like the Bengali/Hindi
        text (same consonant skeleton). Measured on this user's accented English: share 1.00 and similarity
        0.84-1.00, against real Hindi: share <= 0.22 or similarity <= 0.53.
        """
        if not indic.text.strip():
            return None
        english = self._decode_language(audio, "en", prompt, force_general=True)
        share = english_share(english.text, self._is_english_word)
        alike = sounds_alike(english.text, indic.text)
        log.info("English check: %.2f of the words are English, sound-alike %.2f", share, alike)
        if share >= ENGLISH_WORD_SHARE and alike >= SOUND_ALIKE:
            return english
        return None

    @staticmethod
    def _too_short(text: str, seconds: float, words_per_second: float = 0.5, min_seconds: float = 6.0) -> bool:
        """Far fewer words than the clip's length allows (normal speech is ~2.5/s): the model lost speech."""
        return seconds >= min_seconds and len(text.split()) < words_per_second * seconds

    def _decode_language(self, audio: np.ndarray, lang: str, prompt: str | None, force_general: bool = False) -> Result:
        """Run the right model for `lang`, working around the Hindi model's limits on long audio."""
        seconds = audio.size / 16000
        model = None if force_general else self._specialist_for(lang)
        general = model is None
        if model is not None and lang == "hi" and seconds > HINDI_SPECIALIST_MAX_SECONDS:
            # The Hindi specialist was trained on short phrases: it returns nothing for audio over
            # ~16 s, and one 12 s chunk costs ~3 s. Long dictations go to the (much faster) general model.
            log.info("%.0f s Hindi: using the general model (the Hindi model is too slow/unreliable this long)", seconds)
            model, general = self._model, True
        elif model is None:
            model = self._model
        name = Path(self.active_dir if general else self.specialist_dirs[lang]).name
        pieces = split_at_pauses(audio, SPECIALIST_CHUNK_SECONDS) if (not general and lang == "hi") else [audio]
        texts = [self._run_model(model, piece, lang, None if not general else prompt) for piece in pieces]
        return Result(" ".join(t for t in texts if t).strip(), lang, name)

    @staticmethod
    def _run_model(model, audio: np.ndarray, lang: str | None, hints: str | None, with_info: bool = False):
        segments, info = model.transcribe(
            audio,
            language=lang,
            beam_size=5,
            # Never let faster-whisper's VAD cut the audio into pieces: words at the joins get
            # mangled or dropped ("The cat sat on the mat. Please send…" became "The cat set on the
            # Mac in the…"). Only leading/trailing silence is removed, by trim_silence().
            vad_filter=False,
            # One decoding pass. faster-whisper's default falls back to 5 more temperatures (x5
            # candidates each) whenever confidence is low, which is normal for Hindi/Bengali and
            # turned a 9 s Hindi clip into 12.7 s of work for the same text.
            temperature=0.0,
            # Cap output length so a stuck decoder can never run on (~2.5x normal speech rate).
            max_new_tokens=min(440, int(audio.size / 16000 * 25) + 40),
            condition_on_previous_text=False,
            initial_prompt=hints or None,
            without_timestamps=True,
        )
        text = " ".join(s.text.strip() for s in segments).strip()
        return (text, info) if with_info else text

    def choose_language(self, audio: np.ndarray, allowed: list[str]) -> str:
        self._ready.wait()
        if self._model is None:
            return allowed[0] if allowed else "en"
        with self._lock:
            return self._choose(audio, allowed)

    def _choose(self, audio: np.ndarray, allowed: list[str]) -> str:
        if len(allowed) == 1:
            return allowed[0]
        # VoxLingua runs on the CPU, so start it now in parallel with Whisper's check on the GPU.
        lid_box: dict = {}
        lid_thread = None
        def run_lid() -> None:
            self._lid_ready.wait(timeout=180)  # it may still be loading right after the engine started
            if self._lid is not None:
                lid_box.update(self._lid.scores(audio))

        def start_lid() -> None:
            nonlocal lid_thread
            lid_thread = threading.Thread(target=run_lid, daemon=True)
            lid_thread.start()
        if self._has_lid and self.device != "cpu":   # on the CPU it would only slow Whisper down: start it later
            start_lid()
        # Whole clip, no VAD: on the first seconds (or VAD-spliced audio) Whisper rated this user's
        # Bengali as 96-99 % English; on the full clip their English is 1.00 and Bengali <= 0.97.
        _l, _p, all_probs = self._model.detect_language(audio, vad_filter=False)
        whisper: dict[str, float] = {}
        for code, p in all_probs:
            code = LANGUAGE_FAMILY.get(code, code)
            whisper[code] = whisper.get(code, 0.0) + p
        if allowed:
            whisper = {c: p for c, p in whisper.items() if c in allowed}
        total = sum(whisper.values()) or 1.0
        best_whisper = max(whisper, key=whisper.get) if whisper else (allowed[0] if allowed else "en")
        p_en = whisper.get("en", 0.0) / total
        log.info("Whisper guess: %s", ", ".join(f"{c}={p / total:.2f}" for c, p in
                                               sorted(whisper.items(), key=lambda kv: -kv[1])[:3]))
        # The small CPU model is less sure of itself than the big one: for it, being the top guess is enough
        sure = ENGLISH_SURE if self.active_dir == self.model_dir else SMALL_MODEL_ENGLISH
        if (not allowed or "en" in allowed) and p_en >= sure and (sure == ENGLISH_SURE or best_whisper == "en"):
            return "en"
        if lid_thread is None and self._has_lid:
            start_lid()
        if lid_thread is not None:
            lid_thread.join()
        lid = lid_box
        if not lid:
            self._verify_english = best_whisper != "en"
            return best_whisper
        pool = [c for c in (allowed or lid) if c != "en"] or ["en"]
        choice = max(pool, key=lambda c: lid.get(c, 0.0))
        # When nearly all of VoxLingua's probability is on languages the user doesn't speak (it called
        # one Bengali clip "Telugu 97 %"), the Bengali/Hindi pick is a coin flip: the caller then also
        # tries the other specialist and keeps the fuller transcript.
        mass = sum(lid.get(c, 0.0) for c in pool)
        self._unsure = mass < 0.5
        # Real Bengali/Hindi gets a sharp language-ID score; this user's accented English never does
        # (its probability is spread over odd languages). Unless the score is sharp, the caller checks the
        # content: is the Bengali/Hindi text just English spelled in other letters?
        self._verify_english = mass < LID_SHARP
        log.info("Language ID: %s -> %s", ", ".join(f"{c}={lid.get(c, 0.0):.2f}" for c in pool[:4]), choice)
        return choice
