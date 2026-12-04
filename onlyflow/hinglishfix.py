"""Roman Hinglish spelling, made consistent by fixed rules (no AI, instant): "nahin / nhi / nai" -> "nahi",
"kia" -> "kya", "cloud code" -> "Claude Code", "api key" -> "API key".

The list is the user's: settings["hinglish_words"] starts with BUILT_IN and can be edited in Dictionary ->
Hinglish spellings. Each entry is {"heard": "...", "written": "..."}; "heard" may hold several words and is matched
as whole words, ignoring capital letters. Only used when the output is Hinglish. Words that are also common English
words with another meaning ("main", "mein", "he", "or", "ai", "bhi") are deliberately not in the list.

The same words are given to the voice-to-text model as a hint (prompt_for), so it writes them right in the first
place.
"""

import re

_H = "Hindi word"
_T = "English / name"

# (heard, written, kind). Kept short and safe: every "heard" here is a misspelling or a known mishearing.
BUILT_IN: list[tuple[str, str, str]] = [
    # not "nai" (also "new": nai car), not "kia" (also "kiya": maine kia), not "mujhko" (a real form)
    ("nahin", "nahi", _H), ("nhi", "nahi", _H), ("nahee", "nahi", _H), ("nahii", "nahi", _H),
    ("kyaa", "kya", _H),
    ("hy", "hai", _H), ("haii", "hai", _H),
    ("kese", "kaise", _H), ("kaisay", "kaise", _H), ("kaese", "kaise", _H), ("kesa", "kaisa", _H),
    ("muje", "mujhe", _H), ("mujhay", "mujhe", _H), ("mujhey", "mujhe", _H),
    ("kyon", "kyun", _H), ("kiyon", "kyun", _H), ("kyu", "kyun", _H),
    ("kyuki", "kyunki", _H), ("kyonki", "kyunki", _H), ("kyuke", "kyunki", _H),
    ("chahie", "chahiye", _H), ("chaiye", "chahiye", _H), ("chahiey", "chahiye", _H), ("chaahiye", "chahiye", _H),
    ("acha", "accha", _H), ("achha", "accha", _H), ("achchha", "accha", _H),
    ("thik", "theek", _H), ("teek", "theek", _H), ("thick hai", "theek hai", _H),
    ("bohot", "bahut", _H), ("bahot", "bahut", _H), ("bohut", "bahut", _H),
    ("abhee", "abhi", _H), ("yar", "yaar", _H), ("sahee", "sahi", _H), ("bilkool", "bilkul", _H),
    ("matlb", "matlab", _H),
    ("api", "API", _T), ("api key", "API key", _T), ("api keys", "API keys", _T),
    ("only flow", "OnlyFlow", _T), ("onlyflow", "OnlyFlow", _T), ("only-flow", "OnlyFlow", _T),
    ("cloud code", "Claude Code", _T), ("claude code", "Claude Code", _T), ("clode code", "Claude Code", _T),
    ("telegram", "Telegram", _T), ("whatsapp", "WhatsApp", _T), ("whats app", "WhatsApp", _T),
    ("youtube", "YouTube", _T), ("you tube", "YouTube", _T), ("gmail", "Gmail", _T),
    ("gpu", "GPU", _T), ("cpu", "CPU", _T), ("url", "URL", _T), ("pdf", "PDF", _T),
    ("lap top", "laptop", _T), ("short cut", "shortcut", _T), ("shotcut", "shortcut", _T),
    ("promt", "prompt", _T), ("prompet", "prompt", _T), ("key board", "keyboard", _T),
]


def default_words() -> list[dict]:
    """The built-in list in the settings format (only entries that change something)."""
    return [{"heard": h, "written": w} for h, w, _k in BUILT_IN if h.lower() != w.lower() or h != w]


_cache: dict[tuple, list] = {}


def _rules(words: list[dict]) -> list[tuple[re.Pattern, str]]:
    key = tuple((w.get("heard", ""), w.get("written", "")) for w in words)
    hit = _cache.get(key)
    if hit is not None:
        return hit
    rules = []
    # longest first, so "api key" wins over "api"
    for heard, written in sorted(key, key=lambda hw: -len(hw[0])):
        parts = re.findall(r"[\w'?]+", heard.lower())
        if not parts or not written.strip():
            continue
        body = r"[\s\-]+".join(re.escape(p) for p in parts)
        rules.append((re.compile(rf"(?<![\w'])({body})(?![\w'])", re.I), written.strip()))
    if len(_cache) > 8:
        _cache.clear()
    _cache[key] = rules
    return rules


def fix(text: str, words: list[dict] | None = None) -> str:
    """Apply the list once to `text` (each word at most one replacement, so a chain can't loop)."""
    if not text:
        return text
    words = default_words() if words is None else words
    for pattern, written in _rules(words):
        def swap(m: re.Match, written=written) -> str:
            found = m.group(1)
            if written[:1].islower() and found[:1].isupper():
                return written[:1].upper() + written[1:]     # keep a capital at the start of a sentence
            return written
        text = pattern.sub(swap, text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return re.sub(r"\s+([,.!?;:])", r"\1", text)


# A sample in the style wanted (Roman Hindi + English words in English) is the strongest hint Whisper takes: it
# continues the style of its prompt, so the Hindi comes out in Roman letters instead of Devanagari.
_STYLE = "Haan bhai, mujhe ye kaam aaj karna hai. Kya tum check kar sakte ho? Theek hai, main abhi bhejta hoon."


def echoes_prompt(text: str, prompt: str) -> bool:
    """Whisper sometimes writes its own hint back when it hears (almost) nothing: "Theek hai, main abhi bhejta
    hoon." True when every word of `text` is a run of words from the hint."""
    words = re.findall(r"[\w']+", (text or "").lower())
    if not words or not prompt:
        return False
    hint = " " + " ".join(re.findall(r"[\w']+", prompt.lower())) + " "
    return len(words) >= 3 and (" " + " ".join(words) + " ") in hint


def prompt_for(words: list[dict] | None, extra: list[str] | None = None, limit: int = 400) -> str:
    """The hint for the voice-to-text model: the style sample plus the user's names and English words."""
    words = default_words() if words is None else words
    names = [w["written"] for w in words if w.get("written") and not w["written"].islower()]
    vocab = list(dict.fromkeys([*(extra or []), *names]))
    # The names first and the sample sentence last: Whisper continues from the end of its hint, and a hint that ended
    # with a word list once added a stray "Only..." after the speech.
    room = limit - len(_STYLE) - 2
    picked: list[str] = []
    for v in vocab:
        if sum(len(p) + 2 for p in picked) + len(v) + 2 > room:
            break
        picked.append(v)
    return (", ".join(picked) + ". " if picked else "") + _STYLE
