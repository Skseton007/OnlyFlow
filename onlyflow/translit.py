"""Tell English speech from Bengali/Hindi speech by looking at what was written, not at a language guess.

Why: for this user's accented English, Whisper's language guess is weak (30-60 % English, sometimes "Turkish")
and the language detector scores English as 0.00, so short English phrases were sent to the Bengali/Hindi
models, which write English words in their own letters ("দিস ইরার গেম ফিক্সড দিস" for "this error game fix this").

Two content checks decide it:
  1. english_share(): how many of the words the *English* transcript contains are real English words.
     Whisper's vocabulary holds every common English word as a single token, while romanized Hindi falls
     apart into several pieces ("mujhe" -> 2, "aapko" -> 3): English 1.00 vs romanized Hindi 0.16.
  2. sounds_alike(): whether the Bengali/Hindi transcript only spells out the English words, i.e. both
     have the same consonant skeleton ("this error game fix this" ~ "দিস ইরার গেম ফিক্সড দিস").
English wins only when both agree.
"""

import re
from difflib import SequenceMatcher
from typing import Callable

# Consonant classes shared by all three scripts: K (k g q hard c), S (s z j ch sh x soft c), T (t d),
# P (p b f v), N (m n), R, L. Vowels, h, w and y are ignored because they differ most between spellings.
_INDIC = {
    # Devanagari
    "क": "K", "ख": "K", "ग": "K", "घ": "K", "ङ": "N", "च": "S", "छ": "S", "ज": "S", "झ": "S", "ञ": "N",
    "ट": "T", "ठ": "T", "ड": "T", "ढ": "T", "ण": "N", "त": "T", "थ": "T", "द": "T", "ध": "T", "न": "N",
    "प": "P", "फ": "P", "ब": "P", "भ": "P", "म": "N", "र": "R", "ल": "L", "व": "P",
    "श": "S", "ष": "S", "स": "S", "क़": "K", "ख़": "K", "ग़": "K", "ज़": "S", "ड़": "R", "ढ़": "R", "फ़": "P",
    "ं": "N",
    # Bengali
    "ক": "K", "খ": "K", "গ": "K", "ঘ": "K", "ঙ": "N", "চ": "S", "ছ": "S", "জ": "S", "ঝ": "S", "ঞ": "N",
    "ট": "T", "ঠ": "T", "ড": "T", "ঢ": "T", "ণ": "N", "ত": "T", "থ": "T", "দ": "T", "ধ": "T", "ন": "N",
    "প": "P", "ফ": "P", "ব": "P", "ভ": "P", "ম": "N", "র": "R", "ল": "L",
    "শ": "S", "ষ": "S", "স": "S", "ড়": "R", "ঢ়": "R", "ৎ": "T", "ং": "N",
}
_NUKTA = "़়"
_LATIN_DIGRAPHS = [("sh", "S"), ("ch", "S"), ("th", "T"), ("ph", "P"), ("kh", "K"), ("gh", "K"), ("dh", "T"),
                   ("bh", "P"), ("ck", "K"), ("qu", "K"), ("ng", "N"), ("wh", ""), ("wr", "R"), ("kn", "N")]
_LATIN = {"k": "K", "g": "K", "q": "K", "c": "K", "s": "S", "z": "S", "j": "S", "x": "KS", "t": "T", "d": "T",
          "p": "P", "b": "P", "f": "P", "v": "P", "m": "N", "n": "N", "r": "R", "l": "L"}


def skeleton(text: str) -> str:
    """The consonant skeleton of `text`, comparable across Latin, Devanagari and Bengali spelling."""
    out: list[str] = []
    for word in text.split():
        part: list[str] = []
        letters = word.lower()
        if re.search(r"[a-z]", letters):
            letters = re.sub(r"[^a-z]", "", letters)
            i = 0
            while i < len(letters):
                pair = letters[i:i + 2]
                digraph = next((cls for g, cls in _LATIN_DIGRAPHS if pair == g), None)
                if digraph is not None:
                    part.append(digraph)
                    i += 2
                    continue
                ch = letters[i]
                if ch == "c" and letters[i + 1:i + 2] in ("e", "i", "y"):
                    part.append("S")      # soft c: "city", "face"
                else:
                    part.append(_LATIN.get(ch, ""))
                i += 1
        else:
            chars = list(word)
            for index, ch in enumerate(chars):
                if ch in _NUKTA:
                    continue
                nxt = chars[index + 1] if index + 1 < len(chars) else ""
                cls = _INDIC.get(ch + nxt if nxt in _NUKTA else ch)
                if cls:
                    part.append(cls)
        out.append(_collapse("".join(part)))
    return " ".join(w for w in out if w)


def _collapse(s: str) -> str:
    return re.sub(r"(.)\1+", r"\1", s)


def sounds_alike(a: str, b: str) -> float:
    """0..1: how similar the consonant skeletons of the two transcripts are (spaces ignored)."""
    sa, sb = skeleton(a).replace(" ", ""), skeleton(b).replace(" ", "")
    if not sa or not sb:
        return 0.0
    return SequenceMatcher(None, sa, sb, autojunk=False).ratio()


def english_share(text: str, is_english_word: Callable[[str], bool]) -> float:
    """Share of the words in `text` that are real English words (non-Latin words count as not English)."""
    words = re.findall(r"[^\s.,!?;:\"“”()]+", text)
    words = [w for w in words if not re.fullmatch(r"[\d.,%:/-]+", w)]
    if not words:
        return 0.0
    ok = 0
    for w in words:
        bare = re.sub(r"^[^A-Za-z]+|[^A-Za-z']+$", "", w)
        if bare and re.fullmatch(r"[A-Za-z']+", bare) and is_english_word(bare.lower()):
            ok += 1
    return ok / len(words)
