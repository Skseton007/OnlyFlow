"""Deterministic, on-device cleanup of raw speech-to-text output.

Two stages around the optional AI cleanup (correction.py):
  prepare: spoken commands -> backtracking -> fillers -> stutters / restarted sentences -> tidy
  finish:  replacements -> dictionary casing -> snippets -> tidy -> tone for the app category
"""

import re

from . import grammar, guard, hinglish, learn, richtext, selfcorrect, structure

# A filler takes the comma Whisper put before it too: "mujhe, uh, ek" -> "mujhe ek".
FILLER_RE = re.compile(r"(?:,\s*)?(?<![\w'])(?:u+m+|u+h+|u+h+m+|e+r+m+|h+m+|m+h*m+)(?![\w'])[,.…]*\s*", re.I)
SOFT_FILLER_RE = re.compile(r"(?:,\s*)?(?<![\w'])(?:er|ah)(?![\w']),\s*", re.I)
BACKTRACK_RE = re.compile(r"[,.]?\s*\b(?:scratch that|strike that|delete that|cancel that|never mind that|"
                          r"forget that|ignore that)\b[.,!]*", re.I)
# "No, forget everything" / "start over": throw away everything said before it in this dictation.
# Whisper often leaves out the punctuation, so the English form is recognised anywhere unless the word
# before it shows it is part of an ordinary sentence ("I forget everything", "don't forget everything").
RESET_EN_RE = re.compile(
    r"(?<![\w'])(?:(?:no|okay|ok|so|wait|actually)[,.]?\s+)*"
    r"(?:(?:forget|ignore|delete|erase|scrap|clear)\s+(?:about\s+)?(?:everything|all\s+(?:of\s+)?(?:that|this|it)|"
    r"what\s+i\s+(?:just\s+)?(?:said|told\s+you|mentioned|dictated))"
    r"(?:,?\s+i\s+(?:just\s+)?(?:said|told\s+you|mentioned|dictated))?|start\s+(?:over|again|from\s+scratch))"
    r"(?![\w'])[.,!?]*\s*", re.I)
RESET_NOT_AFTER = {"i", "we", "you", "they", "he", "she", "to", "would", "will", "can", "could", "should", "must",
                   "dont", "don't", "not", "never", "always", "often", "just", "and", "or", "gonna", "wanna",
                   "lets", "let's", "cant", "can't", "didnt", "didn't", "might", "may", "who", "that", "if"}
# Hinglish / Hindi / Bengali commands are unambiguous wherever they appear.
RESET_INDIC_RE = re.compile(
    r"(?<![\wऀ-৿])(?:sab\s+(?:bhool|bhul)\s+jao|sab\s+(?:hata|mita)\s+do"
    r"|सब\s+भूल\s+जाओ|सब\s+हटा\s+दो|सब\s+मिटा\s+दो|সব\s+ভুলে\s+যাও|সব\s+বাদ\s+দাও|সব\s+মুছে\s+দাও)"
    r"(?=[\s.,!?।]|$)[.,!।]*\s*", re.I)
NEW_PARAGRAPH_RE = re.compile(r"[,.]?\s*\bnew paragraph\b[,.]?\s*", re.I)
NEW_LINE_RE = re.compile(r"[,.]?\s*\b(?:new ?line|next line)\b[,.]?\s*", re.I)
# Latin-script words only: Python's \w and \b split Bengali/Devanagari words at vowel signs, which
# made "বাদ দাও" look like a repeated "দ" and lose a letter. Indic repeats use INDIC_STUTTER_RE.
STUTTER_RE = re.compile(r"(?<![\wऀ-৿'])([a-z0-9']+)(?:\s+\1)+(?![\wऀ-৿'])", re.I)
INDIC_STUTTER_RE = re.compile(r"(?<!\S)([ऀ-৿]+)(?:\s+\1)+(?![ऀ-৿])")
KEEP_REPEATS = {
    "that", "had", "very", "so", "really", "no", "bye", "ha", "hey", "yeah", "is", "do", "many",
    "more", "far", "long", "again", "knock", "yes", "ok", "okay", "go", "now", "well", "please",
    "there", "round", "over", "on", "out", "away", "around", "little", "much", "tick", "tock",
}
TERMINALS = ".!?…:;\"')।॥。！？؟۔"  # includes Bengali/Hindi danda, CJK and Arabic/Urdu stops
HALLUCINATIONS ={"thank you.", "thanks for watching!", "thank you for watching.", "you", "bye.", "."}


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)
    text = re.sub(r",(?:\s*,)+", ",", text)
    text = re.sub(r",\s*([.!?])", r"\1", text)
    text = re.sub(r"([.!?]),", r"\1", text)
    text = re.sub(r"([.!?])\s+\.(?!\.)", r"\1", text)
    text = re.sub(r"^[\s,.;:]+", "", text)
    text = re.sub(r"\n[,.;:]+\s*", "\n", text)
    return text.strip()


def _capitalize_sentences(text: str) -> str:
    def up(m: re.Match) -> str:
        return m.group(1) + m.group(2).upper()
    text = re.sub(r"(^|(?<!\.)\.\s+|[!?]\s+|\n)([a-z])", up, text)
    return re.sub(r"\bi\b(?=['\s,.!?]|$)", "I", text)


def _last_reset_end(text: str) -> int | None:
    """End position of the last "forget everything"-style command in `text`, if any."""
    end = None
    for m in RESET_INDIC_RE.finditer(text):
        end = m.end()
    for m in RESET_EN_RE.finditer(text):
        before = re.findall(r"[\w']+", text[:m.start()].lower())
        mid_sentence = bool(before) and not re.search(r"[.!?।]\s*$", text[:m.start()])
        if mid_sentence and before[-1] in RESET_NOT_AFTER:
            continue  # "I forget everything when I'm tired"
        end = m.end() if end is None else max(end, m.end())
    return end


def _backtrack(text: str) -> str:
    cut = _last_reset_end(text)
    if cut is not None:
        text = text[cut:]
    while m := BACKTRACK_RE.search(text):
        before = text[:m.start()].rstrip(" ,.!?")
        cut = max(before.rfind(c) for c in ".!?\n")
        text = (before[:cut + 1] if cut >= 0 else "") + " " + text[m.end():].lstrip(" ,.")
    return text


def _destutter(text: str) -> str:
    def repl(m: re.Match) -> str:
        return m.group(0) if m.group(1).lower() in KEEP_REPEATS else m.group(1)
    text = STUTTER_RE.sub(repl, text)
    # Bengali/Devanagari vowel signs aren't \w to Python, so \b splits those words; compare whole
    # space-separated words instead ("আমি আমি" -> "আমি", "मुझे मुझे" -> "मुझे").
    return INDIC_STUTTER_RE.sub(r"\1", text)


def _phrase_re(phrase: str) -> re.Pattern:
    words = [re.escape(w) for w in re.findall(r"[\w']+", phrase)]
    return re.compile(r"(?<![\w'])" + r"[\s,.\-]+".join(words) + r"(?![\w'])[.!?]?", re.I)


def _apply_replacements(text: str, replacements: list[dict]) -> str:
    """Every Dictionary replacement, typed or learned, in ONE pass with chains followed and reversed rules dropped
    (learn.resolve). Running it twice, or typed and learned rules one after the other, chained rules by accident:
    "is -> fixed" then "fixed -> ya" wrote "ya" for "is", and "all -> )all" wrote "))all"."""
    return learn.apply(text, replacements)


def _apply_dictionary(text: str, words: list[str]) -> str:
    for word in words:
        word = word.strip()
        if word:
            text = re.sub(rf"(?<![\w']){re.escape(word)}(?![\w'])", lambda _m, s=word: s, text, flags=re.I)
    return text


def _apply_snippets(text: str, snippets: list[dict]) -> str:
    for item in snippets:
        trigger, expansion = item.get("trigger", "").strip(), item.get("text", "")
        if trigger:
            text = _phrase_re(trigger).sub(lambda _m, s=expansion: s, text)
    return text


def _protected(words: list[str]) -> set[str]:
    return {w.strip() for w in words if w.strip()}


def apply_tone(text: str, tone: str, dictionary: list[str] = ()) -> str:
    if not text:
        return text
    if tone == "very_casual":
        keep = _protected(dictionary)
        text = re.sub(r"[\w']+", lambda m: m.group(0) if m.group(0) in keep or
                      (len(m.group(0)) > 1 and m.group(0).isupper()) else m.group(0).lower(), text)
        return re.sub(r"(?<!\.)\.$", "", text)
    text = _capitalize_sentences(text)
    if "\n" in text and re.match(r"(?:\d+\.|-) ", text.rsplit("\n", 1)[-1]):
        return text  # a list: its last item gets no sentence ending
    if tone == "casual":
        return re.sub(r"(?<!\.)\.$", "", text)
    if tone == "excited":
        text = re.sub(r"(?<!\.)\.$", "!", text)
        return text if text[-1] in TERMINALS else text + "!"
    if text[-1] in TERMINALS:
        return text
    return text + ("।" if "ऀ" <= text[-1] <= "৿" else ".")


def _drop_restarted_sentences(text: str) -> str:
    """"I need a website. I need a website for my business." -> keep only the completed version."""
    parts = re.split(r"(?<=[.!?।])\s+", text)
    kept: list[str] = []
    for part in parts:
        if kept:
            prev = _norm(kept[-1])
            if len(prev.split()) >= 3 and (_norm(part) == prev or _norm(part).startswith(prev + " ")):
                kept.pop()
        kept.append(part)
    return " ".join(kept)


def _norm(sentence: str) -> str:
    return " ".join(re.findall(r"[^\W_]+(?:'[^\W_]+)?", sentence.lower()))


# -- repeated phrases and restarts ---------------------------------------------------------------------
# "I'm not doing anything wrong. I'm not doing anything wrong, so I'm going to fix it." and
# "I'm going to fix it. I'm going to fix my chain TV." say the same thing twice; keep one.

_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z0-9]+)?")
_PHRASE_REPEAT_RE = re.compile(r"(?<![\w'’])((?:[A-Za-z0-9'’]+[ \t]+){1,7}[A-Za-z0-9'’]+)(?:[ \t]*[,;])?[ \t]+\1(?![\w'’])", re.I)
# A restart that only swaps a pronoun for the full phrase: "fix it. I'm going to fix my chain TV." keeps the later one.
_PRONOUN_ENDINGS = {"it", "this", "that", "them", "there", "here", "one", "too", "him", "her"}
_DANGLING = {"of", "to", "the", "a", "an", "and", "or", "in", "on", "at", "for", "with", "by", "that", "is", "are", "was",
             "were", "my", "your", "our", "their", "this", "his", "her", "from", "about", "as", "if", "but", "so"}


def _collapse_phrase_repeats(text: str) -> str:
    """"I'm going to fix it I'm going to fix it" -> "I'm going to fix it" (the same 2-8 words said twice in a row)."""
    def once(m: re.Match) -> str:
        words = [w.lower() for w in re.findall(r"[A-Za-z']+", m.group(1))]
        if all(w in KEEP_REPEATS for w in words) or len(m.group(1)) < 5:
            return m.group(0)
        return m.group(1)
    for _ in range(3):
        new = _PHRASE_REPEAT_RE.sub(once, text)
        if new == text:
            break
        text = new
    return text


def _words_of(sentence: str) -> list[tuple[str, int, int]]:
    """(lowercase word, start, end) for every word of `sentence`."""
    return [(m.group(0).lower().replace("’", "'"), m.start(), m.end()) for m in _WORD_RE.finditer(sentence)]


def _combine(prev: str, nxt: str) -> str | None:
    """What two neighbouring sentences become when the second repeats or restarts the first; None if they differ."""
    pw, nw = _words_of(prev), _words_of(nxt)
    pt, nt = [w for w, _, _ in pw], [w for w, _, _ in nw]
    if len(pt) < 3 or len(nt) < 3:
        return None
    for k in range(min(len(pt), len(nt)), 2, -1):          # the end of `prev` is the start of `nxt`
        # A repeat that stops on "of", "to", "the" ... is an abandoned fragment ("I don't need this type of. This type
        # of is not going to go viral."): gluing the two would make a broken sentence, so leave them as said.
        if pt[-k:] == nt[:k] and pt[-1] not in _DANGLING:
            remainder = nxt[nw[k - 1][2]:]
            if not re.sub(r"[\W_]+", "", remainder):
                return prev                                  # `nxt` was nothing but the repeat
            joiner = "" if remainder[:1] in ",;:. " else " "
            return prev.rstrip(" .!?।") + joiner + remainder
    # "... so I'm going to fix it. I'm going to fix my chain TV.": the end of `prev` ("I'm going to fix it") was said
    # again with the pronoun replaced by the full phrase, so only the later version stays.
    for m in range(min(len(pt), 9), 3, -1):
        tail = pt[-m:]
        if tail[-1] in _PRONOUN_ENDINGS and tail[:-1] == nt[:m - 1] and len(nt) > m - 1:
            head = prev[:pw[-m][1]].rstrip()
            return (head + " " + nxt) if head else nxt
    return None


def _merge_restarts(text: str) -> str:
    parts = re.split(r"(?<=[.!?।])(\s+)", text)
    sentences, separators = parts[0::2], parts[1::2] + [""]
    out_s: list[str] = []
    out_sep: list[str] = []
    for sentence, sep in zip(sentences, separators):
        if out_s and "\n" not in out_sep[-1]:                # never join across a line or paragraph break
            merged = _combine(out_s[-1], sentence)
            if merged is not None:
                out_s[-1], out_sep[-1] = merged, sep
                continue
        out_s.append(sentence)
        out_sep.append(sep)
    return "".join(s + p for s, p in zip(out_s, out_sep))


# -- spoken fillers ("you know", "like", "okay so") ------------------------------------------------------
_MID_FILLERS = (r"you\s+know(?:\s+what\s+i\s+mean)?|i\s+mean|basically|like|actually|literally|honestly|yeah|okay|ok|"
                r"anyway|sort\s+of|kind\s+of")
# Between commas ("I want, like, a website"): a filler for certain.
MID_FILLER_RE = re.compile(rf"(?:,\s*(?:{_MID_FILLERS}))+\s*,\s*", re.I)   # also chains: ", like, yeah,"
# At the end ("it's fine, you know."): "right?" is a real tag question, so it is not in this list.
END_FILLER_RE = re.compile(r",\s*(?:you\s+know(?:\s+what\s+i\s+mean)?|i\s+mean|yeah|okay)\s*([.!?])", re.I)
# At the start of a sentence. "okay / yeah / so / alright" go with or without a comma; "like", "well", "actually",
# "basically", "you know", "I mean" only with one ("Like this video", "Well done", "Right now" are real sentences).
START_FILLER_RE = re.compile(
    r"(^|[.!?।]\s+|\n)(?:(?:(?:(?:okay|ok|yeah|alright),?\s+so|so\s+(?:yeah|okay)|(?:okay|ok|yeah|alright|anyway))\b[,]?"
    r"|(?:so|well|like|actually|basically|you\s+know|i\s+mean|right),)\s+)+", re.I)


def _remove_spoken_fillers(text: str) -> str:
    text = MID_FILLER_RE.sub(" ", text)
    text = END_FILLER_RE.sub(r"\1", text)
    return START_FILLER_RE.sub(r"\1", text)


def prepare(raw: str, settings: dict, roman: bool = True) -> str:
    """Stage 1, before any AI cleanup: deterministic fixes that never change meaning.
    roman=False keeps Hindi in Devanagari, for the API to write it in Roman letters (it knows English words)."""
    text = re.sub(r"[�\x00-\x08\x0b\x0c\x0e-\x1f]", "", raw).strip()
    # A clip cut mid-syllable can start with a dangling vowel sign/conjunct fragment: drop that fragment.
    text = re.sub(r"^[ঁ-ঃ়-্ऀ-ः़-्]+\S*\s*", "", text)
    if text.lower() in HALLUCINATIONS or guard.is_noise(text):
        return ""
    opts = settings.get("cleanup", {})
    if opts.get("spoken_commands", True):
        text = NEW_PARAGRAPH_RE.sub("\n\n", text)
        text = NEW_LINE_RE.sub("\n", text)
    if opts.get("backtrack", True):
        text = _backtrack(text)
    if opts.get("fillers", True):
        text = FILLER_RE.sub(" ", text)
        text = SOFT_FILLER_RE.sub(" ", text)
    if opts.get("backtrack", True):
        # Before stutter removal, which would collapse the "no no" / "না না" cue itself.
        text = selfcorrect.resolve(text)
    if opts.get("fillers", True):
        text = _remove_spoken_fillers(text)
    if opts.get("stutters", True):
        text = _destutter(text)
        text = _collapse_phrase_repeats(text)
        text = _drop_restarted_sentences(text)
        text = _merge_restarts(text)
    text = _tidy(text)
    if opts.get("grammar", True):
        text = grammar.fix(text)   # also runs again in finish(): the AI step can leave the same mistakes
    if roman and opts.get("hinglish", True) and hinglish.has_devanagari(text):
        # Last, because the Hindi self-correction and filler rules above need the Devanagari words.
        text = hinglish.to_roman(text)
    return text


def finish(text: str, settings: dict, category: str = "other", rich: bool = False) -> str:
    """Stage 2, after AI cleanup: the user's own rules (spellings, snippets), layout and per-app tone.

    With rich=True the result keeps **bold** markers for pasting (see richtext.py); by default they are
    stripped, so the text is clean wherever it is shown or stored.
    """
    if not text:
        return ""
    text = _tidy(text)
    if settings.get("cleanup", {}).get("grammar", True):
        text = grammar.fix(text)
    # the user's own rules come AFTER the automatic grammar fix, once, so the Dictionary always has the last word
    text = _apply_replacements(text, settings.get("replacements", []))
    text = _apply_dictionary(text, settings.get("dictionary", []))
    text = _apply_snippets(text, settings.get("snippets", []))
    text = _tidy(text)
    if settings.get("cleanup", {}).get("structure", True):
        text = structure.structure(text)
    if settings.get("cleanup", {}).get("emphasis", True):
        text = structure.emphasize(text)
    tone = settings.get("styles", {}).get(category, "formal")
    text = apply_tone(text, tone, list(settings.get("dictionary", [])) + learn.protected_words(settings.get("replacements", [])))
    return text if rich else richtext.to_plain(text)


def personalize(text: str, settings: dict) -> str:
    """Only the user's own rules (replacements, dictionary spellings, snippets), for text that is already laid out."""
    text = _apply_replacements(text, settings.get("replacements", []))
    text = _apply_dictionary(text, settings.get("dictionary", []))
    return _apply_snippets(text, settings.get("snippets", []))


def clean(raw: str, settings: dict, category: str = "other") -> str:
    """Rule-based cleanup only (used when AI cleanup is off or unavailable). Plain text, no markers."""
    return finish(prepare(raw, settings), settings, category)
