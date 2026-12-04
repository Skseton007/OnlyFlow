"""Optional cloud AI: up to 30 API keys, used in order, with automatic fallback to the next key and finally to the
local model.

Each entry in settings["api_keys"] is {"provider", "model", "key", "enabled", "base_url", "default"}. A request goes to
the entry marked default (else the first enabled one); if it fails for any reason (no balance, wrong key, rate limit, network) the next enabled entry is
tried, and when none works the caller falls back to the local model. A key that just failed is skipped for a few
minutes so one dead account doesn't slow every dictation down.

This module sends text (the transcript to clean up or summarize); in API mode cloudstt.py also sends the recording to
Groq for voice to text. Keys are stored encrypted
with Windows DPAPI, so the settings file is useless on another PC or Windows account.
"""

import base64
import ctypes
import http.client
import json
import ssl
import logging
import threading
import time
import urllib.error
import urllib.request
from ctypes import wintypes
from urllib.parse import urlparse

from . import netstate, timing

log = logging.getLogger(__name__)

MAX_KEYS = 30
COOLDOWN_SECONDS = 240          # a key that failed rests this long (then it is back in the rotation by itself)
DEFAULT_COOLDOWN_SECONDS = 120  # the Default key rests less, so it is back in front quickly
KEEP_WARM_SECONDS = 40          # servers close an idle connection after ~60 s; kept-open ones are reused up to 50 s
LOCAL = "Local model (on this PC)"
# settings["ai_source"]: where text AI runs. "auto" = the API keys while the internet works, the local model otherwise.
AI_SOURCES = {"auto": "Automatic: API when online, local model when offline", "api": "Always the API keys",
              "local": "Always the local model (nothing sent)"}

# OpenAI-compatible chat endpoints. The model is whatever the user types; these are only the suggestions shown.
PROVIDERS: dict[str, dict] = {
    "xai": {"label": "xAI (Grok)", "base_url": "https://api.x.ai/v1", "model": "grok-4-fast-non-reasoning"},
    "groq": {"label": "Groq", "base_url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-120b"},
    "openrouter": {"label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "model": "x-ai/grok-4-fast"},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "model": "gpt-5-mini"},
    "gemini": {"label": "Google Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
               "model": "gemini-flash-lite-latest"},
    "anthropic": {"label": "Anthropic (Claude)", "base_url": "", "model": "claude-opus-5-5"},
    "custom": {"label": "Other (OpenAI-compatible URL)", "base_url": "", "model": ""},
}
# Providers retire models often (Groq dropped llama-3.3-70b-versatile). When the chosen model is gone, OnlyFlow asks
# the provider which models the key can use and takes the first match from this list (any chat model otherwise).
PREFERRED_MODELS = {
    "groq": ["openai/gpt-oss-120b", "qwen/", "openai/gpt-oss-20b", "llama"],
    "xai": ["grok-4-fast-non-reasoning", "grok-4-fast", "grok-4", "grok-3-mini", "grok"],
    "openrouter": ["x-ai/grok-4-fast", "openai/gpt-oss-120b", "google/gemini"],
    "openai": ["gpt-5-mini", "gpt-5", "gpt-4.1-mini", "gpt-4o-mini"],
    "gemini": ["gemini-flash-lite-latest", "flash-lite", "gemini-3.8-flash", "gemini-flash", "gemini"],
}
_NOT_CHAT = ("whisper", "guard", "tts", "orpheus", "embed", "audio", "image", "transcribe", "moderation", "realtime",
             "dall-e", "search", "allam", "speech", "imagen", "veo", "live", "omni", "robotics", "computer-use")
_auto_models: dict[tuple[str, str], str] = {}     # (server, model asked for) -> model used instead

# Claude models that take the server-side refusal fallback and the effort setting.
_CLAUDE_FALLBACK = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")


class LLMError(RuntimeError):
    """No API key could answer (none set, all off, or every one failed)."""


# -- key storage (Windows DPAPI) -----------------------------------------------------------------------

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, protect: bool) -> bytes:
    src = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    fn = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(out)):
        raise OSError("Windows could not %s the API key" % ("protect" if protect else "read"))
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def protect_key(key: str) -> str:
    """Encrypt a key for the settings file."""
    key = key.strip()
    if not key or key.startswith("dpapi:"):
        return key
    return "dpapi:" + base64.b64encode(_dpapi(key.encode("utf-8"), True)).decode("ascii")


def reveal_key(stored: str) -> str:
    if not stored.startswith("dpapi:"):
        return stored.strip()
    try:
        return _dpapi(base64.b64decode(stored[6:]), False).decode("utf-8")
    except (OSError, ValueError):
        log.warning("An API key could not be decrypted (saved on another PC or Windows account?)")
        return ""


def mask_key(stored: str) -> str:
    key = reveal_key(stored)
    return ("…" + key[-4:]) if len(key) > 8 else ("set" if key else "")


# -- one request ---------------------------------------------------------------------------------------

# Open HTTPS connections kept between requests: a new connection costs a DNS lookup and a TLS handshake
# (0.2-0.5 s) on every dictation. warm() opens one while the user is still speaking.
_pool: dict[tuple, list] = {}           # (scheme, host, port) -> [(connection, opened at)]
_pool_lock = threading.Lock()


def _server(url: str) -> tuple:
    parsed = urlparse(url)
    return parsed.scheme or "https", parsed.hostname, parsed.port


def _new_connection(host: tuple, timeout: float):
    scheme, name, port = host
    cls = http.client.HTTPConnection if scheme == "http" else http.client.HTTPSConnection
    return cls(name, port, timeout=timeout)


def _take(host: tuple, timeout: float):
    with _pool_lock:
        idle = _pool.get(host) or []
        while idle:
            conn, opened = idle.pop()
            if time.monotonic() - opened < 50:          # servers drop idle connections after ~60 s
                conn.timeout = timeout
                if conn.sock is not None:
                    conn.sock.settimeout(timeout)
                return conn, True
            conn.close()
    return _new_connection(host, timeout), False


def _open_timed(conn, host: tuple, timeout: float) -> str:
    """Open a new connection, timing the DNS lookup and the TCP + TLS handshake separately."""
    import socket
    t0 = time.perf_counter()
    try:
        socket.getaddrinfo(host[1], host[2] or 443, type=socket.SOCK_STREAM)
    except OSError:
        pass                                    # connect() reports the real error
    t1 = time.perf_counter()
    conn.connect()
    return f"new connection, dns {t1 - t0:.2f}s, connect+tls {time.perf_counter() - t1:.2f}s"


def _give_back(host: tuple, conn) -> None:
    with _pool_lock:
        idle = _pool.setdefault(host, [])
        if len(idle) < 2:
            idle.append((conn, time.monotonic()))
            return
    conn.close()


def warm(base_url: str) -> None:
    """Open a connection to the server ahead of the request (called when push-to-talk is held)."""
    host = _server(base_url)
    if not host[1]:
        return
    with _pool_lock:
        if _pool.get(host):
            return
    conn = _new_connection(host, 5)
    try:
        conn.connect()
    except OSError:
        conn.close()
        return
    _give_back(host, conn)


def ping(base_url: str, key: str, timeout: float = 6.0) -> int:
    """GET {base_url}/models over the kept-open connection: no tokens, no credits, but the server sees traffic, so
    the connection (DNS, TCP, TLS) stays open for the next dictation. Returns the HTTP status; raises OSError."""
    host = _server(base_url)
    if not host[1]:
        raise OSError("no server")
    path = (urlparse(base_url).path or "").rstrip("/") + "/models"
    headers = {"Authorization": "Bearer " + key, "User-Agent": "OnlyFlow", "Connection": "keep-alive"}
    conn, reused = _take(host, timeout)
    try:
        if not reused:
            conn.connect()
        conn.request("GET", path, headers=headers)
        response = conn.getresponse()
        response.read()
    except Exception as exc:
        conn.close()
        raise OSError(str(exc) or type(exc).__name__) from None
    if response.getheader("connection", "").lower() == "close":
        conn.close()
    else:
        _give_back(host, conn)
    return response.status


def _post_json(base_url: str, path: str, headers: dict, body: dict, timeout: float) -> dict:
    payload = post_raw(base_url, path, headers, json.dumps(body).encode("utf-8"), "application/json", timeout)
    return json.loads(payload.decode("utf-8"))


def post_raw(base_url: str, path: str, headers: dict, data: bytes, content_type: str, timeout: float) -> bytes:
    """POST over a kept-open connection; returns the body, raises RuntimeError("HTTP ...") or OSError."""
    parsed = urlparse(base_url.rstrip("/") + path)
    host, target = _server(base_url), parsed.path + (("?" + parsed.query) if parsed.query else "")
    headers = {**headers, "Content-Type": content_type, "User-Agent": "OnlyFlow", "Connection": "keep-alive"}
    for attempt in range(2):
        conn, reused = _take(host, timeout)
        try:
            how = "reused connection"
            if not reused and hasattr(conn, "connect") and getattr(conn, "sock", None) is None:
                how = _open_timed(conn, host, timeout)
            elif not reused:
                how = "new connection"
            t0 = time.perf_counter()
            conn.request("POST", target, body=data, headers=headers)
            t1 = time.perf_counter()
            response = conn.getresponse()
            payload = response.read()
            timing.network(f"{host[1]}: {how}, upload {t1 - t0:.2f}s ({len(data) // 1024} KB), "
                           f"server {time.perf_counter() - t1:.2f}s")
        except (http.client.RemoteDisconnected, http.client.CannotSendRequest, ConnectionError,
                http.client.BadStatusLine, ssl.SSLError, OSError) as exc:
            conn.close()
            if reused and attempt == 0 and not isinstance(exc, TimeoutError):
                # the server closed the idle connection ("EOF occurred in violation of protocol"): open a fresh
                # one at once, instead of falling back to the slow local model
                log.info("Kept-open connection was closed by the server (%s); retrying on a new one",
                         type(exc).__name__)
                continue
            raise OSError(str(exc) or type(exc).__name__) from None
        except BaseException:
            conn.close()
            raise
        if response.getheader("connection", "").lower() == "close":
            conn.close()
        else:
            _give_back(host, conn)
        if response.status >= 400:
            raise RuntimeError(f"HTTP {response.status}: {payload.decode('utf-8', 'replace')[:300]}")
        return payload
    raise OSError("could not reach the server")


def _openai_chat(base_url: str, key: str, model: str, system: str, user: str, max_tokens: int, timeout: float) -> str:
    body = {"model": model, "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if "gpt-oss" in model:
        body["reasoning_effort"] = "low"     # these models think before answering; keep cleanup fast
    data = _post_json(base_url, "/chat/completions", {"Authorization": "Bearer " + key}, body, timeout)
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("the provider's answer had no text") from None
    if isinstance(text, list):   # some providers return content parts
        text = "".join(part.get("text", "") for part in text if isinstance(part, dict))
    return (text or "").strip()


def _model_gone(reason: str) -> bool:
    low = reason.lower()
    return reason.startswith("HTTP 404") or any(word in low for word in (
        "model_not_found", "decommissioned", "does not exist", "not a valid model", "invalid model", "unknown model",
        "no longer supported", "deprecated"))


def _pick_models(base_url: str, key: str, provider: str, avoid: tuple = ()) -> list[str]:
    """Chat models this key can use, best first, asked from the provider's /models list. `avoid` are models that
    just failed (a provider can still list a model it no longer gives to new users)."""
    request = urllib.request.Request(base_url.rstrip("/") + "/models",
                                     headers={"Authorization": "Bearer " + key, "User-Agent": "OnlyFlow"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        log.warning("Could not list the provider's models: %s", exc)
        return []
    ids = [str(m.get("id", "")).removeprefix("models/") for m in data.get("data", []) if isinstance(m, dict)]
    ids = [i for i in ids if i and m_ok(i) and i not in avoid]
    ranked: list[str] = []
    for wanted in PREFERRED_MODELS.get(provider, []):
        ranked += [m for m in ids if wanted in m and m not in ranked]
    return ranked + [m for m in ids if m not in ranked]


def _pick_model(base_url: str, key: str, provider: str) -> str | None:
    models = _pick_models(base_url, key, provider)
    return models[0] if models else None


_models_cache: dict[tuple, tuple[float, list[str]]] = {}
MODELS_CACHE_SECONDS = 600


def list_models(entry: dict, force: bool = False) -> list[str]:
    """Every chat model the key of `entry` can use, asked from its provider (cached for 10 minutes).
    Raises RuntimeError with a short reason (wrong key, no internet...)."""
    provider = entry.get("provider", "custom")
    info = PROVIDERS.get(provider, PROVIDERS["custom"])
    key = reveal_key(entry.get("key", ""))
    if not key:
        raise RuntimeError("no API key")
    base_url = ("https://api.anthropic.com/v1" if provider == "anthropic"
                else (entry.get("base_url") or info["base_url"]).strip())
    if not base_url:
        raise RuntimeError("no server address (URL)")
    cache_key = (base_url, hash(key))
    hit = _models_cache.get(cache_key)
    if hit and not force and time.monotonic() - hit[0] < MODELS_CACHE_SECONDS:
        return list(hit[1])
    headers = {"User-Agent": "OnlyFlow"}
    if provider == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    else:
        headers["Authorization"] = "Bearer " + key
    url = base_url.rstrip("/") + "/models" + ("?limit=100" if provider == "anthropic" else "")
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=15) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise RuntimeError(f"could not connect: {exc}") from None
    ids = [str(m.get("id", "")).removeprefix("models/") for m in data.get("data", []) if isinstance(m, dict)]
    models = sorted({i for i in ids if i and m_ok(i)})
    # the provider's own preference first (its best fast model), then A to Z
    best = [m for wanted in PREFERRED_MODELS.get(provider, []) for m in models if wanted in m]
    ordered = list(dict.fromkeys(best)) + [m for m in models if m not in best]
    _models_cache[cache_key] = (time.monotonic(), ordered)
    return list(ordered)


def m_ok(model: str) -> bool:
    return not any(word in model.lower() for word in _NOT_CHAT)


def effective_model(entry: dict) -> str:
    info = PROVIDERS.get(entry.get("provider", "custom"), PROVIDERS["custom"])
    model = (entry.get("model") or info["model"]).strip()
    base_url = (entry.get("base_url") or info["base_url"]).strip()
    return _auto_models.get((base_url, model), model)


def _claude_chat(key: str, model: str, system: str, user: str, max_tokens: int, timeout: float) -> str:
    import anthropic
    client = anthropic.Anthropic(api_key=key, timeout=timeout, max_retries=0)
    messages = [{"role": "user", "content": user}]
    try:
        if model.startswith(_CLAUDE_FALLBACK):
            # Low effort keeps dictation cleanup fast; a safety decline is re-run on the fallback model by the API.
            response = client.beta.messages.create(
                model=model, max_tokens=max_tokens, system=system, messages=messages,
                output_config={"effort": "low"}, betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        else:
            response = client.messages.create(model=model, max_tokens=max_tokens, system=system, messages=messages)
    except anthropic.RateLimitError as exc:
        raise RuntimeError(f"rate limited: {exc.message}") from None
    except anthropic.APIStatusError as exc:
        raise RuntimeError(f"HTTP {exc.status_code}: {exc.message}") from None
    except anthropic.APIConnectionError as exc:
        raise RuntimeError(f"could not connect: {exc}") from None
    if response.stop_reason == "refusal":
        raise RuntimeError("the model declined this request")
    return "".join(block.text for block in response.content if block.type == "text").strip()


def ask_entry(entry: dict, system: str, user: str, max_tokens: int = 2000, timeout: float = 20.0) -> str:
    """One request to one configured key. Raises RuntimeError with a short reason."""
    provider = entry.get("provider", "custom")
    info = PROVIDERS.get(provider, PROVIDERS["custom"])
    key = reveal_key(entry.get("key", ""))
    model = (entry.get("model") or info["model"]).strip()
    if not key:
        raise RuntimeError("no API key")
    if not model:
        raise RuntimeError("no model name")
    if provider == "anthropic":
        return _claude_chat(key, model, system, user, max_tokens, timeout)
    base_url = (entry.get("base_url") or info["base_url"]).strip()
    if not base_url:
        raise RuntimeError("no server address (URL)")
    use = _auto_models.get((base_url, model), model)
    try:
        try:
            return _openai_chat(base_url, key, use, system, user, max_tokens, timeout)
        except RuntimeError as exc:
            if not _model_gone(str(exc)):
                raise
            first = exc
            tried = [use]
            for other in _pick_models(base_url, key, provider, avoid=(use,))[:4]:
                log.warning("Model %s is not available; trying %s instead", tried[-1], other)
                try:
                    text = _openai_chat(base_url, key, other, system, user, max_tokens, timeout)
                except RuntimeError as again:
                    if _model_gone(str(again)):
                        tried.append(other)
                        continue          # also not available to this key: the next candidate
                    raise
                _auto_models[(base_url, model)] = other
                return text
            raise first
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"could not connect: {exc}") from None


def entry_label(entry: dict) -> str:
    info = PROVIDERS.get(entry.get("provider", "custom"), PROVIDERS["custom"])
    return f"{info['label']} · {effective_model(entry) or 'no model'}"


# -- the chain ------------------------------------------------------------------------------------------

class Chain:
    """Tries the enabled keys in order and remembers which one answered last."""

    def __init__(self, settings, watch_network: bool = False) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._failed_until: dict[int, float] = {}
        self._voice_failed: dict[str, dict[int, float]] = {}   # rests for voice to text, apart from text AI
        self.last_used: str | None = None      # label of the key that answered most recently
        self.last_error: dict[int, str] = {}
        self.listeners: list = []              # called with True/False when the internet comes or goes
        self.net = netstate.NetState(self.hosts, self._network_changed)
        if watch_network:
            self.net.start()

    @property
    def mode(self) -> str:
        mode = self._settings.get("ai_source", "auto")
        return mode if mode in AI_SOURCES else "auto"

    @property
    def online(self) -> bool:
        return self.net.online

    def hosts(self) -> list[str]:
        """The servers of the keys that are switched on (checked to tell whether the internet works)."""
        if self.mode == "local":
            return []
        out = []
        for _i, entry in self.active():
            provider = entry.get("provider", "custom")
            info = PROVIDERS.get(provider, PROVIDERS["custom"])
            url = "https://api.anthropic.com" if provider == "anthropic" else (entry.get("base_url") or info["base_url"])
            host = netstate.host_of(url)
            if host:
                out.append(host)
        return out

    def _network_changed(self, online: bool) -> None:
        if online:
            self.reset()            # the keys failed only because there was no internet: try them again at once
        for listener in list(getattr(self, "listeners", ())):
            try:
                listener(online)
            except Exception:
                log.exception("network listener failed")

    def warm(self) -> None:
        """Connect to the first key's server while the user speaks, so the request after release starts at once."""
        entry = self.working()
        if entry is None or entry.get("provider") == "anthropic":
            return
        info = PROVIDERS.get(entry.get("provider", "custom"), PROVIDERS["custom"])
        try:
            warm((entry.get("base_url") or info["base_url"]).strip())
        except Exception:
            pass

    def start_keeper(self, wanted, more_entries=lambda: []) -> None:
        """Keep the HTTPS connection to the servers that will answer next open, all the time: once at start (DNS
        and TLS done before the first dictation) and then a free GET /models every KEEP_WARM_SECONDS, so the
        server never closes it as idle. `wanted()` says whether the API is in use (not in Local mode);
        `more_entries()` adds keys used for other things (the Groq key for voice to text)."""
        def loop() -> None:
            first = True
            while True:
                try:
                    if self.available and wanted():
                        self._warm_once(more_entries(), first)
                        first = False
                except Exception:
                    log.debug("keep-warm failed", exc_info=True)
                time.sleep(KEEP_WARM_SECONDS)
        threading.Thread(target=loop, name="onlyflow-keep-warm", daemon=True).start()

    def _warm_once(self, more: list, log_it: bool = False) -> None:
        seen = set()
        for entry in [self.working(), *more]:
            if not entry or entry.get("provider") == "anthropic":
                continue
            info = PROVIDERS.get(entry.get("provider", "custom"), PROVIDERS["custom"])
            base_url = (entry.get("base_url") or info["base_url"]).strip()
            if not base_url or base_url in seen:
                continue
            seen.add(base_url)
            started = time.perf_counter()
            try:
                status = ping(base_url, reveal_key(entry.get("key", "")))
            except OSError as exc:
                log.info("Keep-warm: %s not reachable (%s)", _server(base_url)[1], exc)
                self.net.check_now()
                continue
            if log_it or status >= 400:
                log.info("Keep-warm: connection to %s open (HTTP %d, %.2fs)", _server(base_url)[1], status,
                         time.perf_counter() - started)

    def entries(self) -> list[dict]:
        return list(self._settings["api_keys"])[:MAX_KEYS]

    def active(self) -> list[tuple[int, dict]]:
        """The keys that are switched on and have a key: the one marked Default first, then the rest in their order.
        The index is the key's place in the saved list."""
        keys = [(i, e) for i, e in enumerate(self.entries()) if e.get("enabled", True) and e.get("key")]
        return sorted(keys, key=lambda item: not item[1].get("default"))      # stable: the order is kept otherwise

    @property
    def has_keys(self) -> bool:
        return bool(self.active())

    @property
    def available(self) -> bool:
        """Should text AI go to the API right now? (Otherwise the local model is used.)"""
        if self.mode == "local" or not self.active():
            return False
        return self.mode == "api" or self.net.online

    def current(self) -> str:
        """What will answer the next request: "xAI (Grok) · model" or the local model."""
        if not self.available:
            return LOCAL
        order = self.order()
        return entry_label(order[0][1]) if order else LOCAL

    def working(self, purpose: str = "text", only=None) -> dict | None:
        """The key that will answer next, or None when there is none or every key failed recently."""
        now = time.monotonic()
        for i, entry in self.order(purpose, only):
            if self._rest(purpose).get(i, 0.0) <= now:
                return entry
        return None

    def reset(self) -> None:
        """Keys changed: forget earlier failures."""
        with self._lock:
            self._failed_until.clear()
            self._voice_failed.clear()
            self.last_error.clear()

    def order(self, purpose: str = "text", only=None) -> list[tuple[int, dict]]:
        """The keys in the order the next request tries them. Circular from the Default key: with 30 keys and key 7
        as Default it is 7, 8 … 30, 1 … 6. Keys resting after a failure are left out of that turn and only tried
        at the very end (soonest back first), so a request never fails while some key might still answer."""
        keys = [(i, e) for i, e in enumerate(self.entries()) if e.get("enabled", True) and e.get("key")
                and (only is None or only(e))]
        if not keys:
            return []
        start = next((n for n, (_i, e) in enumerate(keys) if e.get("default")), 0)
        ring = keys[start:] + keys[:start]
        now = time.monotonic()
        rest = self._rest(purpose)
        fresh = [k for k in ring if rest.get(k[0], 0.0) <= now]
        resting = sorted((k for k in ring if rest.get(k[0], 0.0) > now), key=lambda k: rest[k[0]])
        return fresh + resting

    def _rest(self, purpose: str) -> dict[int, float]:
        if purpose == "text":
            return self._failed_until
        return self._voice_failed.setdefault(purpose, {})

    def cool(self, i: int, entry: dict, purpose: str = "text", reason: str = "") -> None:
        """Rest a failed key for a while (it comes back by itself); the Default key rests the shortest."""
        seconds = DEFAULT_COOLDOWN_SECONDS if entry.get("default") else COOLDOWN_SECONDS
        with self._lock:
            self._rest(purpose)[i] = time.monotonic() + seconds
            if reason:
                self.last_error[i] = reason

    def rotate(self, call, purpose: str = "text", only=None, label: str = "API key"):
        """Run `call(entry)` on one key at a time, in order(): the first answer wins. Any error (a bad key, no
        balance, a rate limit, a server error, no answer in time) moves to the next key at once, with no waiting,
        and that key rests for COOLDOWN_SECONDS. Never sent to two keys at the same time (that would spend the
        credits of every key)."""
        order = self.order(purpose, only)
        if not order:
            raise LLMError("no API key is set")
        for i, entry in order:
            started = time.perf_counter()
            try:
                value = call(entry)
                if not value:
                    raise RuntimeError("empty answer")
            except Exception as exc:   # any failure moves on to the next key
                reason = str(exc)[:200]
                timed_out = "timed out" in reason.lower() or isinstance(exc, TimeoutError)
                if not timed_out and (reason.startswith("could not connect") or isinstance(exc, OSError)):
                    # probably the internet, not the key: look again now instead of resting the key
                    self.net.check_now()
                    with self._lock:
                        self.last_error[i] = reason
                    log.warning("%s %d (%s) could not connect: %s", label, i + 1, entry_label(entry), reason)
                    if not self.net.check():
                        break                   # offline: the local model takes over right away
                    continue
                self.cool(i, entry, purpose, reason)
                log.warning("%s %d (%s) failed: %s; trying the next one", label, i + 1, entry_label(entry), reason)
                continue
            with self._lock:
                self._rest(purpose).pop(i, None)
                self.last_error.pop(i, None)
                if purpose == "text":
                    self.last_used = entry_label(entry)
            log.info("%s %d (%s) answered in %.2fs", label, i + 1, entry_label(entry), time.perf_counter() - started)
            return value
        raise LLMError("every API key failed")

    def ask(self, system: str, user: str, max_tokens: int = 2000, timeout: float = 20.0) -> str:
        return self.rotate(lambda entry: ask_entry(entry, system, user, max_tokens, timeout))

    def check_keys(self) -> None:
        """Once at start, in the background: ask every key's provider for its model list (free: no tokens). A key
        that is refused (wrong, revoked, no access) rests, so the first real dictation doesn't waste time on it."""
        good = bad = 0
        for i, entry in [(i, e) for i, e in enumerate(self.entries()) if e.get("enabled", True) and e.get("key")]:
            try:
                list_models(entry)
                good += 1
            except RuntimeError as exc:
                reason = str(exc)
                if reason.startswith("HTTP 4"):
                    bad += 1
                    self.cool(i, entry, "text", "start-up check: " + reason)
                    for purpose in ("voice",):
                        self.cool(i, entry, purpose)
                    log.warning("Start-up check: API key %d (%s) refused (%s); resting it", i + 1,
                                entry_label(entry), reason)
                elif reason.startswith("could not connect"):
                    log.info("Start-up key check stopped: no internet")
                    return
        log.info("Start-up key check: %d working, %d refused", good, bad)


class TextChain:
    """The chain as the text AI sees it. While `local()` is true (the manual "Local" switch beside the status box,
    kept in memory only) every text step uses the local model; voice to text keeps using the real chain."""

    def __init__(self, chain: Chain, local) -> None:
        self._chain, self._local = chain, local

    def __getattr__(self, name):
        return getattr(self._chain, name)

    @property
    def available(self) -> bool:
        return False if self._local() else self._chain.available

    def current(self) -> str:
        return LOCAL if self._local() else self._chain.current()
