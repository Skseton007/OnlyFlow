"""Nothing but what was said: the text that is typed may contain only the speaker's own words.

The speech recognizer invents text on silence and noise ("Thank you.", "Subtitles by ..."), and an AI model sometimes
adds a lead-in ("Sure, here is the text:", "Hello!") or a closing remark. Both are removed here, last of all, so the
output is exactly what was said (with grammar fixed) or nothing at all."""

import re
from difflib import SequenceMatcher

_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)

# What the recognizer writes when it hears silence, music or noise.
NOISE = {"thank you", "thanks for watching", "thank you for watching", "thanks for watching and see you next time",
         "you", "bye", "bye bye", "please subscribe", "subscribe to my channel", "like and subscribe",
         "subtitles by the amaraorg community", "subtitles by amaraorg", "transcribed by", "music", "applause",
         "silence", "blank audio", "inaudible"}


def is_noise(text: str) -> bool:
    """True when `text` is empty, has no words, or is one of the lines a recognizer makes up on silence."""
    words = [w.lower() for w in _WORD.findall(re.sub(r"[\[\(][^\])]*[\]\)]", " ", text))]
    if not words:
        return True
    return " ".join(words).replace("amara org", "amaraorg") in NOISE


def _known(word: str, source_words: list[str]) -> bool:
    w = word.lower()
    return w in source_words or any(SequenceMatcher(None, w, k).ratio() >= 0.8 for k in source_words if abs(len(k) - len(w)) <= 4)


def only_spoken(source: str, out: str) -> str:
    """`out` without words the speaker never said at its start or end.

    An answer that starts or ends with new words AND is longer than what was said had something added: the new words
    at the edge are cut off (never more than the surplus). A grammar fix replaces words in place and keeps the
    length, so it is left alone. An empty source gives an empty result."""
    if not out:
        return out
    src_words = [w.lower() for w in _WORD.findall(source)]
    if not src_words:
        return ""
    out = re.sub(r"^\s*(?:(?:sure|certainly|of course|okay|ok|here(?:'s| is| are))\b[^\n:]{0,60}:\s*\n?)", "", out, flags=re.I)
    tokens = out.split()
    keys = [_WORD.findall(t) for t in tokens]
    surplus = len(_WORD.findall(out)) - len(src_words)
    if surplus <= 0:
        return out
    start, end = 0, len(tokens)
    while surplus > 0 and start < end and (not keys[start] or not _known(keys[start][0], src_words)):
        start += 1
        surplus -= 1
    while surplus > 0 and end > start and (not keys[end - 1] or not _known(keys[end - 1][-1], src_words)):
        end -= 1
        surplus -= 1
    if start == end:
        return out                      # nothing recognisable left: let the caller's own checks decide
    kept = " ".join(tokens[start:end]).rstrip(",;:")
    if start and kept[:1].islower() and out[:1].isupper():
        kept = kept[:1].upper() + kept[1:]
    return kept
