"""Speech-to-text through an API key (Groq's whisper-large-v3-turbo), used when OnlyFlow runs on the CPU (the laptop's
Silent mode / battery) and the internet works: the same model as on the GPU, about a second, and no 6 s model load.

This sends the recording itself (not only text) to the provider. It is used only while settings["cloud_stt"] allows it;
any failure falls back to the local model, so a dictation is never lost.
"""

import io
import json
import logging
import uuid
import wave

import numpy as np

from . import llm

log = logging.getLogger(__name__)

# settings["cloud_stt"]
CLOUD_STT = {"api": "In API mode, when online (no speech model on the GPU)",
             "cpu": "Only when OnlyFlow is on the CPU (Silent mode / battery) and online",
             "always": "Always when online (also on the GPU)", "off": "Never: voice stays on this PC"}
MODELS = {"groq": "whisper-large-v3-turbo"}
# Whisper's language names -> OnlyFlow's codes
_LANG = {"english": "en", "hindi": "hi", "bengali": "bn", "bangla": "bn", "urdu": "ur", "marathi": "mr",
         "nepali": "ne", "punjabi": "pa", "gujarati": "gu", "tamil": "ta", "telugu": "te", "assamese": "as"}


def can_transcribe(entry: dict) -> bool:
    return entry.get("provider") in MODELS


def entry_for(chain) -> dict | None:
    """The key voice to text will try first (the Default key if it can, then the next one round the circle), or
    None when no key's provider offers speech-to-text or there is no internet."""
    if chain is None or not chain.available:
        return None
    order = chain.order("voice", can_transcribe)
    return order[0][1] if order else None


def timeout_for(seconds: float) -> float:
    """How long one key may take before the next key is tried. Groq answers in 0.3-1 s; a key that has not
    answered by then is stuck, and waiting longer only delays the text."""
    return 4.0 + 0.15 * seconds


def transcribe_any(chain, audio: np.ndarray, prompt: str = "", language: str = "") -> tuple[str, str]:
    """(text, language) from the first Groq key that answers, one key at a time round the circle (see
    llm.Chain.rotate). Raises llm.LLMError when every key failed."""
    timeout = timeout_for(audio.size / 16000)
    return chain.rotate(lambda entry: transcribe(entry, audio, prompt, timeout, language), purpose="voice",
                        only=can_transcribe, label="Voice key")


def _wav_bytes(audio: np.ndarray, rate: int = 16000) -> bytes:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm)
    return out.getvalue()


def _flac_bytes(audio: np.ndarray, rate: int = 16000) -> bytes | None:
    """The same 16 kHz mono 16-bit audio, losslessly compressed (about half the size of WAV, so the upload is
    shorter). None when the FLAC encoder is not available."""
    try:
        import soundfile
        out = io.BytesIO()
        soundfile.write(out, np.clip(audio, -1.0, 1.0), rate, format="FLAC", subtype="PCM_16")
        return out.getvalue()
    except Exception:
        log.debug("FLAC encoding failed; sending WAV", exc_info=True)
        return None


def _multipart(fields: dict, file_bytes: bytes, flac: bool = False) -> tuple[bytes, str]:
    boundary = "onlyflow" + uuid.uuid4().hex
    parts = []
    name, ctype = ("speech.flac", "audio/flac") if flac else ("speech.wav", "audio/wav")
    for field, value in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                 f"Content-Type: {ctype}\r\n\r\n".encode() + file_bytes + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def transcribe(entry: dict, audio: np.ndarray, prompt: str = "", timeout: float = 15.0,
               language: str = "") -> tuple[str, str]:
    """(text, language code). `language` forces the language (else Whisper detects it). Raises RuntimeError/OSError
    on any failure."""
    provider = entry.get("provider", "")
    info = llm.PROVIDERS.get(provider, llm.PROVIDERS["custom"])
    base_url = (entry.get("base_url") or info["base_url"]).strip()
    key = llm.reveal_key(entry.get("key", ""))
    if not key or not base_url:
        raise RuntimeError("no key or server")
    fields = {"model": MODELS[provider], "response_format": "verbose_json", "temperature": "0"}
    if prompt:
        fields["prompt"] = prompt[:400]
    if language:
        fields["language"] = language
    flac = _flac_bytes(audio)
    body, content_type = _multipart(fields, flac if flac else _wav_bytes(audio), flac=bool(flac))
    payload = llm.post_raw(base_url, "/audio/transcriptions", {"Authorization": "Bearer " + key}, body,
                           content_type, timeout)
    data = json.loads(payload.decode("utf-8"))
    text = (data.get("text") or "").strip()
    language = str(data.get("language") or "").lower()
    return text, _LANG.get(language, language[:2] if len(language) == 2 else language)
