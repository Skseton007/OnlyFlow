"""What OnlyFlow does with text after speech recognition: output language, grammar-only polish, summaries, titles
and the list of corrections.

Everything here has two paths:
  - an API key is set (llm.Chain): the provider does it, with strict "use only the speaker's words" instructions;
  - no key (or every key failed): local rules. They never invent anything: the Hinglish output is a transliteration,
    the summary is made of the speaker's own most important sentences, the title is the first clear sentence.
"""

import difflib
import logging
import re
from collections import Counter

from . import hinglish
from .llm import Chain, LLMError

log = logging.getLogger(__name__)

# (code, name shown in Settings, what the local model can do without an API key)
OUTPUT_LANGUAGES = [
    ("hinglish", "Hinglish (Hindi in Roman letters + English)"),
    ("en", "English"),
    ("bn", "Bengali"),
    ("hi", "Hindi (Devanagari)"),
    ("spoken", "Same as I speak (no conversion)"),
    ("ur", "Urdu"), ("es", "Spanish"), ("fr", "French"), ("de", "German"), ("ar", "Arabic"),
]
LANGUAGE_NAMES = {"hinglish": "Hinglish: Hindi written in Roman (English) letters mixed with English words, the way "
                              "people type it in chats. Never use Devanagari",
                  "en": "English", "bn": "Bengali (Bengali script)", "hi": "Hindi (Devanagari script)",
                  "ur": "Urdu", "es": "Spanish", "fr": "French", "de": "German", "ar": "Arabic"}

_DEVANAGARI = re.compile("[ऀ-ॿ]")
_BENGALI = re.compile("[ঀ-৿]")
_LATIN_WORD = re.compile(r"[A-Za-z]{2,}")


def script_of(text: str) -> str:
    """"bn", "hi" or "latin": the script most of the letters are in."""
    counts = {"hi": len(_DEVANAGARI.findall(text)), "bn": len(_BENGALI.findall(text)),
              "latin": sum(len(w) for w in _LATIN_WORD.findall(text))}
    return max(counts, key=counts.get) if any(counts.values()) else "latin"


# -- Bengali -> Roman, for Hinglish output without an API key ------------------------------------------------

_BN_CONS = {"ক": "k", "খ": "kh", "গ": "g", "ঘ": "gh", "ঙ": "ng", "চ": "ch", "ছ": "chh", "জ": "j", "ঝ": "jh", "ঞ": "n",
            "ট": "t", "ঠ": "th", "ড": "d", "ঢ": "dh", "ণ": "n", "ত": "t", "থ": "th", "দ": "d", "ধ": "dh", "ন": "n",
            "প": "p", "ফ": "ph", "ব": "b", "ভ": "bh", "ম": "m", "য": "j", "র": "r", "ল": "l", "শ": "sh", "ষ": "sh",
            "স": "s", "হ": "h", "ড়": "r", "ঢ়": "rh", "য়": "y", "ৎ": "t"}
_BN_SIGNS = {"া": "a", "ি": "i", "ী": "i", "ু": "u", "ূ": "u", "ৃ": "ri", "ে": "e", "ৈ": "oi", "ো": "o", "ৌ": "ou"}
_BN_VOWELS = {"অ": "o", "আ": "a", "ই": "i", "ঈ": "i", "উ": "u", "ঊ": "u", "ঋ": "ri", "এ": "e", "ঐ": "oi", "ও": "o",
              "ঔ": "ou"}
_BN_OTHER = {"ং": "ng", "ঃ": "h", "ঁ": "n", "।": ".", **{c: str(i) for i, c in enumerate("০১২৩৪৫৬৭৮৯")}}
_BN_WORD = re.compile("[ঀ-৿]+")


def _bengali_word(word: str) -> str:
    out, i, n = [], 0, len(word)
    while i < n:
        two = word[i:i + 2]
        ch = two if two in _BN_CONS else word[i]
        i += len(ch)
        if ch in _BN_CONS:
            out.append(_BN_CONS[ch])
            nxt = word[i] if i < n else ""
            if nxt == "্":                     # hasanta: no vowel, the next consonant joins
                i += 1
            elif nxt in _BN_SIGNS:
                out.append(_BN_SIGNS[nxt])
                i += 1
            elif i < n and nxt not in _BN_OTHER:   # inherent vowel inside a word, dropped at the end
                out.append("o")
        elif ch in _BN_VOWELS:
            out.append(_BN_VOWELS[ch])
        elif ch in _BN_SIGNS:
            out.append(_BN_SIGNS[ch])
        elif ch in _BN_OTHER:
            out.append(_BN_OTHER[ch])
    return "".join(out)


def bengali_to_roman(text: str) -> str:
    return _BN_WORD.sub(lambda m: _bengali_word(m.group(0)), text).replace("।", ".")


# -- output language ------------------------------------------------------------------------------------

_KEEP = ("Keep every idea, name and number exactly as given, in the same order. Do not add anything, do not leave "
         "anything out, do not answer or comment on the text. Output only the cleaned text: no greeting, no lead-in, "
         "no explanation, no notes, no quotes, nothing before or after the speaker's words. Each request is "
         "independent: ignore anything said before.")


def needs_conversion(text: str, target: str) -> bool:
    """Is `text` in a different language than the selected output language?"""
    script = script_of(text)
    if target == "spoken" or not text.strip():
        return False
    if target == "hinglish":
        return script != "latin"
    if target == "en":
        return script != "latin"     # Roman Hinglish can't be told from English by script; see to_output()
    if target in ("bn", "hi"):
        return script != target
    return True


def to_output(text: str, target: str, chain: Chain | None, spoken: str = "") -> str:
    """Bring a transcript into the selected output language.

    With an API key any language is translated. Without one only what can be done faithfully on this PC:
    Hindi and Bengali script -> Roman letters for Hinglish. Other combinations keep the spoken language.
    """
    if target == "spoken" or not text.strip():
        return text
    convert = needs_conversion(text, target) or (target == "en" and spoken not in ("", "en"))
    if not convert:
        return text
    if chain is not None and chain.available:
        try:
            out = chain.ask(f"You convert dictated text into {LANGUAGE_NAMES.get(target, target)}. {_KEEP}", text,
                            max_tokens=max(400, len(text)), timeout=12.0)
            if out and 0.3 < len(out) / max(1, len(text)) < 4.0:
                return out
        except LLMError:
            pass
    if target == "hinglish":
        return bengali_to_roman(hinglish.to_roman(text))
    return text


# -- Hindi (Devanagari) -> Roman Hinglish through the API ---------------------------------------------------

_HINGLISH_SYSTEM = (
    "The text is what a speech recognizer heard from a person speaking Hinglish (Hindi mixed with English). It is "
    "written in Devanagari, including the English words, which are spelled by sound (बॉल = ball, बैट = bat, "
    "हेडफोन = headphone, सॉरी = sorry, प्रॉम्प्ट = prompt). Write it the way Indians type Hinglish in chat: Hindi words "
    "in Roman letters with their usual spelling (main, hoon, kya, nahi, chahiye, kharid, le aao, bol raha), every "
    "English word as the correct English word, and names in their usual spelling (राहुल = Rahul, आयुष = Ayush). "
    "Where the recognizer clearly misheard a word, write the word that the sentence obviously means; when unsure, "
    "keep it. If the speaker corrects themselves (nahi, sorry, I mean, matlab), keep only what they finally want and "
    "drop what they took back. Add punctuation and capital letters. Never translate the Hindi into English or the "
    "English into Hindi, never use Devanagari, do not add, explain or answer anything. Output only the text.")


def hinglish_from_hindi(text: str, chain: Chain | None) -> str | None:
    """Roman Hinglish from Devanagari with the API provider, or None (then the local converter is used)."""
    if chain is None or not chain.available or not hinglish.has_devanagari(text):
        return None
    try:
        out = chain.ask(_HINGLISH_SYSTEM, hinglish.fix_misheard(text), max_tokens=max(400, 2 * len(text)), timeout=8.0).strip()
    except LLMError:
        return None
    src, dst = len(text.split()), len(out.split())
    if not out or hinglish.has_devanagari(out) or not 0.3 <= dst / max(1, src) <= 1.8:
        log.info("API Hinglish rejected (%d -> %d words)", src, dst)
        return None
    return out


# -- grammar-only polish through the API -------------------------------------------------------------------

def polish(text: str, target: str, chain: Chain | None) -> str | None:
    """Fix grammar, spelling and punctuation with the API provider, changing nothing else.
    None when no key could answer; "" when it answered but changed too much (the caller then keeps its own
    rule-based text and does not ask the slower local model as well)."""
    if chain is None or not chain.available or len(text.split()) < 3:
        return None
    if target == "spoken" or not needs_conversion(text, target):
        # already in the right script: never translate (English stays English, Hinglish stays Hinglish)
        language = (" English words stay in English and Hindi words stay in Roman Hindi; never translate between "
                    "them. Misspelled English words get their correct English spelling.") \
            if target == "hinglish" else ""
    else:
        language = f" Write the result in {LANGUAGE_NAMES.get(target, target)}."
    corrects = bool(_CUE.search(text))
    redo = (" If the speaker corrects themselves (sorry, no, I mean, actually, nahi, matlab), keep only the corrected "
            "version and drop what they took back.") if corrects else ""
    system = ("You clean up dictated text. Fix only grammar mistakes, spelling and punctuation. Keep the speaker's own "
              "words, their order and their meaning. Do not rephrase, shorten, expand, translate, or answer the "
              f"text.{language}{redo} {_KEEP}")
    try:
        out = chain.ask(system, text, max_tokens=max(400, len(text)), timeout=8.0)
    except LLMError:
        return None
    src, dst = _content_words(text), _content_words(out)
    if corrects and dst and 0.25 <= len(dst) / max(1, len(src)) < 0.6 and \
            sum((Counter(dst) & Counter(src)).values()) / len(dst) >= 0.8:
        return out          # shorter because the taken-back part was dropped, and nothing new was added
    if not dst or not 0.6 <= len(dst) / max(1, len(src)) <= 1.5:
        log.info("API polish rejected: the length changed too much (%d -> %d words)", len(src), len(dst))
        return ""
    if script_of(text) == script_of(out):          # same script: most of the words must still be there
        kept = sum((Counter(src) & Counter(dst)).values()) / max(1, len(src))
        if kept < 0.6:
            log.info("API polish rejected: only %.0f%% of the words were kept", kept * 100)
            return ""
    return out


# -- corrections: what was fixed ----------------------------------------------------------------------------

_TOKEN = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)
_CUE = re.compile(r"\b(?:sorry|no no|i mean|actually|wait|scratch that|nahi|nahin|matlab|galti se)\b", re.I)


def corrections(raw: str, fixed: str, limit: int = 60) -> list[tuple[str, str]]:
    """(what was said, what it became) for every place the cleaned text differs from the raw transcript.
    An empty second half means the words were removed (a filler, a repeat, the wrong half of a self-correction)."""
    a, b = _TOKEN.findall(raw), _TOKEN.findall(fixed)
    al, bl = [w.lower() for w in a], [w.lower() for w in b]
    found: list[tuple[str, str]] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, al, bl, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        before, after = " ".join(a[i1:i2]), " ".join(b[j1:j2])
        if before.lower() == after.lower() or (not before and len(after.split()) > 6):
            continue
        if (before, after) not in found:
            found.append((before, after))
        if len(found) >= limit:
            break
    return found


def corrections_text(pairs: list[tuple[str, str]]) -> str:
    return "\n".join(f"- “{before}” → “{after}”" if after and before else
                     f"- removed “{before}”" if before else f"- added “{after}”" for before, after in pairs)


# -- summary ----------------------------------------------------------------------------------------------

_STOP = set("""a an the and or but so if then than that this these those is are was were be been being am do does did
have has had having i you he she it we they me him her us them my your his its our their mine yours of to in on at by
for with from into about as not no yes can could will would shall should may might must just very really also too
there here what which who whom when where why how all any some more most other such only own same up down out over
under again once ok okay well like get got go going know think thing things want one two lot hai hain ho tha thi the
ka ki ke ko se me mein par aur ya to bhi hi nahi nahin kya ye yeh wo woh is us ek kar karo karna raha rahi rahe
ek tum aap main hum mera meri mere apna apni ab jo jab tab kuch sab ha na ji""".split())
_SENT = re.compile(r"(?<=[.!?।])\s+|\n+")
_ACTION = re.compile(r"\b(need to|needs to|have to|has to|must|should|make sure|don'?t forget|remember to|deadline|"
                     r"homework|assignment|submit|by (?:tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
                     r"next (?:week|class|step)|todo|to-do|action item|karna hai|karna hoga|karna padega|yaad rakh)\b", re.I)
_KEY = re.compile(r"\b(important|remember|note that|key point|main point|in summary|to summarize|conclusion|because|"
                  r"therefore|the reason|for example|first|second|third|finally|zaroori|matlab|isliye)\b", re.I)


def _content_words(text: str) -> list[str]:
    return [w.lower() for w in _TOKEN.findall(text)]


_JOIN = {"and", "so", "but", "then", "because", "also", "if", "when", "which", "aur", "toh", "lekin", "phir", "kyunki",
         "ki", "to"}
LONG_SENTENCE = 34      # speech often comes without full stops: longer runs are cut at a joining word


def _split_long(sentence: str) -> list[str]:
    words = sentence.split()
    if len(words) <= LONG_SENTENCE:
        return [sentence]
    parts, start = [], 0
    while len(words) - start > LONG_SENTENCE:
        window = range(start + 12, min(start + LONG_SENTENCE, len(words) - 5))
        joins = [i for i in window if words[i].lower().strip(",") in _JOIN]
        cut = min(joins, key=lambda i: abs(i - (start + 20))) if joins else start + 22
        parts.append(" ".join(words[start:cut]))
        start = cut
    parts.append(" ".join(words[start:]))
    return parts


def split_sentences(text: str) -> list[str]:
    return [part.strip() for s in _SENT.split(text) if s.strip() for part in _split_long(s.strip())]


def _bullet(sentence: str) -> str:
    sentence = re.sub(r"^\[\d+:\d{2}(?::\d{2})?\]\s*", "", sentence.strip())
    sentence = re.sub(r"^(?:so|and|but|okay|ok|well|now|toh|to|aur)[,\s]+", "", sentence, flags=re.I)
    return sentence[:1].upper() + sentence[1:]


def local_summary(text: str) -> str:
    """Bullet points made only of the speaker's own sentences: the ones that carry the most of what was said.
    No model, nothing invented. Sections: main points, to do / action items, questions asked."""
    sentences = [s for s in split_sentences(text) if len(s.split()) >= 4]
    if not sentences:
        short = _bullet(text.strip())
        return f"**Main points**\n- {short}" if short else ""
    freq = Counter(w for s in sentences for w in set(_content_words(s)) if w not in _STOP and len(w) > 2)
    total = len(sentences)

    def score(index: int, sentence: str) -> float:
        words = [w for w in _content_words(sentence) if w not in _STOP and len(w) > 2]
        if not words:
            return 0.0
        value = sum(freq[w] for w in set(words)) / (len(words) ** 0.5)
        if re.search(r"\d", sentence):
            value *= 1.25
        if _KEY.search(sentence):
            value *= 1.4
        if index < max(2, total // 12) or index >= total - max(1, total // 20):
            value *= 1.2            # how it starts and how it ends
        length = len(sentence.split())
        if length > 45:
            value *= 0.6
        elif length < 6:
            value *= 0.7
        return value

    words_total = sum(len(s.split()) for s in sentences)
    want = max(3, min(14, round(words_total / 110)))
    ranked = sorted(range(total), key=lambda i: -score(i, sentences[i]))
    chosen: list[int] = []
    for i in ranked:
        mine = set(_content_words(sentences[i])) - _STOP
        if any(len(mine & (set(_content_words(sentences[j])) - _STOP)) / max(1, len(mine)) > 0.6 for j in chosen):
            continue                 # says the same as a point already picked
        chosen.append(i)
        if len(chosen) >= want:
            break
    main = [sentences[i] for i in sorted(chosen)]
    actions = [s for i, s in enumerate(sentences) if _ACTION.search(s) and i not in chosen][:6]
    questions = [s for i, s in enumerate(sentences) if s.endswith("?") and i not in chosen][:5]
    parts = ["**Main points**\n" + "\n".join(f"- {_bullet(s)}" for s in main)]
    if actions:
        parts.append("**To do / important**\n" + "\n".join(f"- {_bullet(s)}" for s in actions))
    if questions:
        parts.append("**Questions asked**\n" + "\n".join(f"- {_bullet(s)}" for s in questions))
    return "\n\n".join(parts)


_SUMMARY_SYSTEM = (
    "You write the notes for a recording (a class, a call, a video, or someone speaking their own thoughts). "
    "Use only what is in the transcript: never add facts, opinions or advice of your own, and never change the "
    "meaning. Write short bullet points under these bold headings, skipping a heading that has nothing: "
    "**Main points**, **What was said** (who said or asked what, the important dialogue), "
    "**Important details** (numbers, names, dates, definitions), **To do / next steps**. "
    "Start every bullet with '- '. No introduction and no closing line.")


def summarize(text: str, target: str, chain: Chain | None) -> tuple[str, str]:
    """(summary in bullet points, "api" | "local")."""
    text = text.strip()
    if not text:
        return "", "local"
    if chain is not None and chain.available:
        language = "" if target == "spoken" else f" Write in {LANGUAGE_NAMES.get(target, target)}."
        try:
            pieces = _pieces(text, 5000)
            if len(pieces) == 1:
                return chain.ask(_SUMMARY_SYSTEM + language, text, max_tokens=1800, timeout=60.0), "api"
            partial = [chain.ask(_SUMMARY_SYSTEM + language + " This is one part of a longer recording.", piece,
                                 max_tokens=1200, timeout=60.0) for piece in pieces]
            merged = chain.ask(_SUMMARY_SYSTEM + language + " You are given the notes of each part of one long "
                               "recording, in order. Merge them into one set of notes, removing repeats.",
                               "\n\n".join(partial), max_tokens=2500, timeout=90.0)
            return merged, "api"
        except LLMError:
            log.info("No API key could summarize; using the local summary")
    return local_summary(text), "local"


def _pieces(text: str, words: int) -> list[str]:
    out, current, count = [], [], 0
    for sentence in split_sentences(text):
        current.append(sentence)
        count += len(sentence.split())
        if count >= words:
            out.append(" ".join(current))
            current, count = [], 0
    if current:
        out.append(" ".join(current))
    return out or [text]


# -- title --------------------------------------------------------------------------------------------------

def local_title(text: str, limit: int = 8) -> str:
    """The first sentence that says something, cut to a few words."""
    for sentence in split_sentences(text)[:8]:
        words = _bullet(sentence).rstrip(".!?।,;:").split()
        if len([w for w in words if w.lower() not in _STOP]) >= 2:
            title = " ".join(words[:limit])
            return title + ("…" if len(words) > limit else "")
    words = text.split()
    return " ".join(words[:limit]) if words else "Untitled recording"


def make_title(text: str, chain: Chain | None) -> str:
    if chain is not None and chain.available and len(text.split()) >= 8:
        try:
            title = chain.ask("Give this recording a title of 3 to 7 words, in the language of the transcript. Use "
                              "only its topic. Output the title only: no quotes, no full stop.",
                              " ".join(text.split()[:600]), max_tokens=40, timeout=10.0)
            title = title.strip().strip('"“”').splitlines()[0][:80]
            if 1 <= len(title.split()) <= 12:
                return title
        except (LLMError, IndexError):
            pass
    return local_title(text)
