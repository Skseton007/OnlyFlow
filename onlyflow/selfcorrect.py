"""Resolve spoken self-corrections deterministically, so only the speaker's final version is kept.

The small local LLM sometimes kept the wrong half ("five hundred no no six hundred" -> "five
hundred"), so the two common shapes are handled by rule before the LLM ever sees the text:

  Restatement:  "I am saying one to three no no no I am saying two to three"
                -> the phrase after the cue restarts a phrase before it: keep from the restart.
  Swap:         "the price is five hundred no no six hundred rupees", "kal office jaunga nahi parso"
                -> the cue is followed by a number / day / time word that replaces the same kind of
                   word shortly before the cue.

Anything that doesn't clearly fit one of these is left untouched ("I have no idea", "main kal nahi
jaunga", "আমি যাব না").
"""

import re

# Correction cues as token sequences (normalized). Bengali/Hindi single negations ("না", "नहीं")
# double as ordinary negation, so they only count when the swap/restatement shapes also match.
CUES = [
    ("नहीं", "सॉरी", "सॉरी"), ("नहीं", "सॉरी"), ("सॉरी", "सॉरी"), ("nahi", "sorry", "sorry"), ("nahi", "sorry"),
    ("sorry", "sorry"), ("no", "sorry"), ("सॉरी",),
    ("no", "no", "no"), ("no", "no"), ("no", "wait"), ("actually", "no"), ("sorry", "i", "mean"),
    ("i", "mean"), ("make", "that"), ("scratch", "that"), ("or", "rather"), ("no",), ("sorry",),
    ("actually",), ("wait",), ("rather",), ("nahi", "nahi"), ("nahin", "nahin"), ("nahi",), ("nahin",),
    ("matlab",), ("না", "না"), ("না",), ("মানে",), ("নাহ",), ("नहीं", "नहीं"), ("नहीं",), ("मतलब",),
    ("सॉरी", "मेरा", "मतलब"), ("sorry", "mera", "matlab"), ("सॉरी", "मतलब"), ("sorry", "matlab"),
    ("रुको",), ("ruko",), ("ruk", "jao"), ("रुक", "जाओ"), ("मेरा", "मतलब"), ("mera", "matlab"), ("সরি",),
]
# Cues that can only mean "I take that back" (a bare "no" or "nahi" can be a real answer): the word(s) right after one
# replace the last content word(s) before it even when they do not repeat anything ("I want apple sorry I mean banana").
STRONG = {("sorry",), ("matlab",), ("मतलब",), ("रुको",), ("ruko",), ("सॉरी",), ("সরি",),
          ("i", "mean"), ("sorry", "i", "mean"), ("make", "that"), ("scratch", "that"), ("or", "rather"),
          ("mera", "matlab"), ("मेरा", "मतलब"), ("ruk", "jao"), ("रुक", "जाओ")}
# Lead-ins after a cue that only introduce the replacement: "no make it six" -> "six".
LEAD_INS = [("make", "it"), ("make", "that"), ("it's",), ("it", "is"), ("i", "said"), ("i", "meant"), ("i", "mean"),
            ("मेरा", "मतलब"), ("mera", "matlab"), ("मतलब",), ("matlab",)]

NUMBER_WORDS = {
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
    "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty",
    "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "lakh",
    "half", "ek", "do", "teen", "char", "paanch", "panch", "chhe", "saat", "aath", "nau", "das",
    "এক", "দুই", "তিন", "চার", "পাঁচ", "ছয়", "সাত", "আট", "নয়", "দশ",
    "एक", "दो", "तीन", "चार", "पांच", "पाँच", "छह", "सात", "आठ", "नौ", "दस",
}
DAY_WORDS = {
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "today", "tomorrow",
    "tonight", "yesterday", "morning", "evening", "afternoon", "night", "aaj", "kal", "parso", "parson",
    "আজ", "কাল", "পরশু", "সকাল", "বিকাল", "রাত", "आज", "कल", "परसों", "सुबह", "शाम", "रात",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
    "november", "december",
}
_PUNCT = re.compile(r"^[^\wऀ-৿]+|[^\wऀ-৿']+$")


def _norm(token: str) -> str:
    return _PUNCT.sub("", token).lower()


def _kind(word: str) -> str | None:
    if re.fullmatch(r"\d+(?:[.:]\d+)?(?:am|pm|%|k)?", word) or word in NUMBER_WORDS:
        return "number"
    if word in DAY_WORDS:
        return "day"
    return None


def _match_cue(norm: list[str], i: int) -> int:
    """Length of the correction cue starting at token i (0 if none)."""
    return max((len(cue) for cue in CUES if tuple(norm[i:i + len(cue)]) == cue), default=0)


def _resolve_once(tokens: list[str]) -> list[str] | None:
    norm = [_norm(t) for t in tokens]
    for i in range(1, len(tokens)):
        n = _match_cue(norm, i)
        if not n:
            continue
        left, right = tokens[:i], tokens[i + n:]
        nl, nr = norm[:i], norm[i + n:]
        for lead in LEAD_INS:
            if tuple(nr[:len(lead)]) == lead and len(nr) > len(lead):
                right, nr = right[len(lead):], nr[len(lead):]
                break
        if not right:
            continue

        # Swap: a number/day word right after the cue replaces the same kind of word just before it.
        kind = _kind(nr[0])
        if kind:
            for p in range(len(nl) - 1, max(-1, len(nl) - 9), -1):
                if _kind(nl[p]) == kind:
                    while p > 0 and _kind(nl[p - 1]) == kind:  # "five hundred": swap the whole number
                        p -= 1
                    tail = nl[p + 1:]
                    rest = nr[1:]
                    if rest and all(w in tail for w in rest):
                        # "kal office jaunga nahi parso jaunga" -> keep the sentence, swap the word
                        return left[:p] + [right[0]] + left[p + 1:] + _after_restated(right, nr, tail)
                    # "five hundred no no six hundred rupees" -> replace from the swapped word on
                    return left[:p] + right
            continue

        swapped = _swap_object(left, nl, right, nr)
        if swapped:
            return swapped
        cue = tuple(norm[i:i + n])
        # Only where it is clear: "scratch that" / "sorry I mean" always; other take-backs when the speaker paused
        # before them (a comma), and a one-word cue ("sorry") also after them ("I want apple, sorry, banana").
        before = tokens[i - 1].endswith((",", ";", ":"))
        after = tokens[i + n - 1].endswith((",", ";", ":"))
        clear = cue in {("scratch", "that"), ("sorry", "i", "mean"), ("सॉरी", "मेरा", "मतलब"),
                        ("sorry", "mera", "matlab"), ("सॉरी", "मतलब"), ("sorry", "matlab")} or (
            cue in STRONG and before and (n >= 2 or after))
        if clear:
            tail = _replace_tail(left, nl, right, nr, 3 if n >= 2 else 2)
            if tail:
                return tail

        # Restatement: the words after the cue restart a phrase that began before it. A single
        # matching word is enough only after an unambiguous cue ("no no", "actually no") and when
        # it replaces just the last few words ("I go to school no no to college").
        best = None
        for start in range(len(nl)):
            m = 0
            while start + m < len(nl) and m < len(nr) and nl[start + m] == nr[m]:
                m += 1
            if m >= 2 or (m == 1 and n >= 2 and len(nr) > 1 and len(nl) - start <= 4):
                if best is None or m > best[1] or (m == best[1] and start > best[0]):
                    best = (start, m)
        if best:
            return left[:best[0]] + right
    return None


def _replace_tail(left, nl, right, nr, most=3):
    """After a clear take-back ("sorry", "I mean", "wait") a short new phrase replaces the last content word(s) of the
    clause before it: "I want apple sorry I mean banana" -> "I want banana"; "मेरा नाम राहुल है सॉरी मेरा मतलब
    इब्राहिम" -> "मेरा नाम इब्राहिम है". Nothing is removed unless there is something to put in its place."""
    k = len(right)
    if not 1 <= k <= most or nr[0] in _NEG or all(w in _FILL or w in _PLAIN for w in nr):
        return None
    start = 0
    for q in range(len(left) - 1, -1, -1):
        if left[q][-1:] in ".?!।":
            start = q + 1
            break
    p = len(nl) - 1
    while p >= start and (nl[p] in _FILL or nl[p] in _PLAIN or nl[p] in _NEG):
        p -= 1                      # keep trailing "hai", "chahiye": they belong to the sentence
    if p - k + 1 < start or len(nl[start:]) <= k:
        return None
    out = left[:p - k + 1] + right + left[p + 1:]
    if out[-1][-1:] in ",;:":
        out[-1] = out[-1][:-1]      # the pause before the take-back is gone with it
    return out


# "ek ball le aao, nahi ball nahi chahiye, mujhe ek bat chahiye" / "buy a ball, sorry I don't need ball, I need
# bat": the thing named before the cue is taken back and another thing is named in its place.
_NEG = {"nahi", "nahin", "not", "नहीं", "नही", "না"}
_NEG_BEFORE = {"don't", "dont", "do", "not", "need", "want", "i", "a", "an", "the", "that"}
_FILL = {"i", "need", "want", "a", "an", "the", "but", "just", "only", "chahiye", "chaiye", "mujhe", "ek", "toh", "to",
         "चाहिए", "मुझे", "एक", "तो", "লাগবে", "আমার", "একটা"}
_NEG_AFTER = _NEG - {"not"}           # "ball nahi" is Hindi word order; in English "not" comes first
_PLAIN = {"is", "it", "it's", "am", "are", "was", "were", "be", "this", "that", "he", "she", "we", "you", "they",
          "me", "my", "hai", "hain", "ho", "tha", "thi", "main", "mai", "tum", "aap", "ye", "yeh", "wo", "woh", "kya",
          "है", "हैं", "हूँ", "हूं", "हो", "था", "मैं", "तुम", "आप", "ये", "वो", "क्या"}
_WANT = {"need", "want", "chahiye", "chaiye", "चाहिए", "লাগবে"}


def _swap_object(left, nl, right, nr):
    for k, x in enumerate(nr[:5]):
        if x in _FILL or x in _NEG or x not in nl[-10:]:
            continue
        if x in _PLAIN:
            continue
        negated = k + 1 < len(nr) and nr[k + 1] in _NEG_AFTER
        english_neg = any(w in ("don't", "dont", "not") for w in nr[max(0, k - 3):k]) and \
            all(w in _NEG_BEFORE for w in nr[:k])
        if not (negated or english_neg):
            continue
        j = k + (2 if negated else 1)
        skipped = []
        while j < len(nr) and (nr[j] in _FILL or nr[j] in _PLAIN):
            skipped.append(nr[j])
            j += 1
        if j >= len(nr) or nr[j] in _NEG or nr[j] == x or nr[j] in nl:
            continue
        only_dont = "not" not in nr[max(0, k - 3):k]
        if english_neg and not negated and only_dont and not any(w in _WANT for w in skipped):
            continue            # "sorry I don't need the ball anymore": nothing named in its place
        p = len(nl) - 1 - nl[::-1].index(x)
        tail = [w for w in right[j + 1:]]
        tail_norm = [w for w in nr[j + 1:] if w not in _FILL]
        if tail_norm and sum(w in nl for w in tail_norm) / len(tail_norm) < 0.6:
            return left[:p] + [right[j]] + left[p + 1:] + tail      # new words after it: keep them
        word = right[j]
        if left[p][-1:] in ",.?!" and word[-1:] not in ",.?!":
            word += left[p][-1]
        out = left[:p] + [word] + left[p + 1:]
        if out[-1].endswith(","):
            out[-1] = out[-1][:-1] + "."
        return out
    return None


def _after_restated(right: list[str], nr: list[str], tail: list[str]) -> list[str]:
    """Tokens after the cue that go beyond what the left side already said."""
    last = max((k for k, w in enumerate(nr) if w in tail), default=0)
    return right[last + 1:]


def resolve(text: str) -> str:
    """Apply every self-correction in the text, left to right."""
    for line_no, line in enumerate(lines := text.split("\n")):
        tokens = line.split()
        for _ in range(5):  # a dictation rarely has more than a few corrections
            out = _resolve_once(tokens)
            if out is None or out == tokens:
                break
            tokens = out
        lines[line_no] = " ".join(tokens)
    return "\n".join(lines)
