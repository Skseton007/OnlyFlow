"""Lay out dictated text for reading: numbered lists, bullets and paragraphs.

Only line breaks, list numbers and dashes are added; the speaker's words are never changed.
  - "first ..., second ..., third ..." (also "number one", "point two", पहला/দ্বিতীয়/pehla ...) -> a
    numbered list, with what came before the first item as an introduction line.
  - "bullet point ... bullet point ..." -> "- " items.
  - Long dictations (5+ sentences) -> paragraphs, split at natural turns ("Also", "But", "Now", ...).
"""

import re

_EN_ORDINALS = [
    ("first", "firstly", "first of all", "number one", "point one", "step one", "item one"),
    ("second", "secondly", "number two", "point two", "step two", "item two"),
    ("third", "thirdly", "number three", "point three", "step three", "item three"),
    ("fourth", "fourthly", "number four", "point four", "step four", "item four"),
    ("fifth", "fifthly", "number five", "point five", "step five", "item five"),
    ("sixth", "number six", "point six", "step six"),
    ("seventh", "number seven", "point seven", "step seven"),
    ("eighth", "number eight", "point eight", "step eight"),
    ("ninth", "number nine", "point nine", "step nine"),
    ("tenth", "number ten", "point ten", "step ten"),
]
_INDIC_ORDINALS = [
    ("pehla", "pehli", "pehle", "पहला", "पहली", "प्रथम", "প্রথম", "প্রথমত", "এক নম্বর"),
    ("dusra", "doosra", "dusri", "doosri", "दूसरा", "दूसरी", "द्वितीय", "দ্বিতীয়", "দ্বিতীয়ত", "দুই নম্বর"),
    ("teesra", "tisra", "teesri", "तीसरा", "तीसरी", "तृतीय", "তৃতীয়", "তৃতীয়ত", "তিন নম্বর"),
    ("chautha", "chauthi", "चौथा", "चौथी", "চতুর্থ", "চার নম্বর"),
    ("paanchva", "पांचवां", "पाँचवाँ", "পঞ্চম", "পাঁচ নম্বর"),
]
_LAST_MARKERS = ("finally", "lastly", "and finally", "and lastly")
_WORD = r"[\wऀ-৿']"


def _ordinal_pattern() -> re.Pattern:
    alternatives = []
    for rank, words in enumerate(_EN_ORDINALS, 1):
        for w in words:
            alternatives.append((w, rank))
    for rank, words in enumerate(_INDIC_ORDINALS, 1):
        for w in words:
            alternatives.append((w, rank))
    alternatives.sort(key=lambda a: -len(a[0]))  # longest first: "first of all" before "first"
    _ordinal_pattern.ranks = {w.lower(): r for w, r in alternatives}
    body = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w, _ in alternatives)
    return re.compile(rf"(?<!{_WORD})(?:{body})(?!{_WORD})[,:.]?\s*", re.I)


ORDINAL_RE = _ordinal_pattern()
_LAST_ALTERNATIVES = "|".join(m.replace(" ", r"\s+") for m in _LAST_MARKERS)
LAST_RE = re.compile(rf"(?<!{_WORD})(?:{_LAST_ALTERNATIVES})(?!{_WORD})[,:]?\s*", re.I)
# Only the singular "bullet point" is a command: "automatic bullet points" is a person talking about
# bullets (and used to leave a stray "s"), and a bare "bullet" is just a word.
BULLET_RE = re.compile(rf"(?<!{_WORD})(?:(?:next|new)\s+bullet(?:\s+point)?|bullet\s+point)(?!{_WORD})[,:.]?\s*", re.I)
SENTENCE_END_RE = re.compile(r"(?<=[.!?।])\s+")
TURN_RE = re.compile(r"^(?:also|and also|another thing|another|next|now|then|but|however|so|anyway|on top of that|"
                     r"apart from that|besides|plus|finally|lastly|in the end|overall|aur|lekin|tobe|kintu|আর|কিন্তু|"
                     r"और|लेकिन)\b", re.I)
WORDS_RE = re.compile(rf"{_WORD}+")


def _rank(match: re.Match) -> int:
    key = re.sub(r"\s+", " ", match.group(0).strip(" ,:.")).lower()
    return _ordinal_pattern.ranks.get(key, 0)


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


def _starts_clause(text: str, pos: int) -> bool:
    """True if a list marker at `pos` begins the text, a sentence or a clause ("..., second ...")."""
    before = text[:pos].rstrip()
    if not before or before[-1] in ",.;:!?।\n":
        return True
    last = re.findall(rf"{_WORD}+", before)[-1].lower()
    return last in {"and", "then", "also", "okay", "ok", "so", "now", "next"}


def _trim_item(item: str) -> str:
    """List items carry no trailing comma/semicolon/full stop ("?" and "!" are kept)."""
    return item.strip().rstrip(".,;:").strip()


def _heading(intro: str) -> str:
    """The line introducing a list, in bold: "**Here is the plan:**" (the ** markers become real bold
    when pasting into rich-text apps and are stripped for plain-text boxes; see richtext.py)."""
    return f"**{_cap(intro.rstrip(' .,;:'))}:**"


def _numbered_list(text: str) -> str | None:
    chain, want, clean_start = [], 1, True
    for m in ORDINAL_RE.finditer(text):  # first -> second -> third, in order; ignore stray "a second"
        # Later markers needn't start a clause: speech engines add no commas in Hindi/Bengali.
        if _rank(m) == want:
            if want == 1:
                clean_start = _starts_clause(text, m.start())
            chain.append(m)
            want += 1
    # "I need first create ..." (no clause break before "first") only counts with 3+ items, so
    # "I came first and she came second" stays a sentence.
    if len(chain) < 2:
        return None
    # "... and finally X" after the last numbered item becomes one more item.
    last = LAST_RE.search(text, chain[-1].end())
    marks = chain + ([last] if last else [])
    if len(marks) < (2 if clean_start else 3):
        return None
    intro = text[:marks[0].start()].strip(" ,")
    items = [text[a.end():b.start()].strip() for a, b in zip(marks, marks[1:])]
    items.append(text[marks[-1].end():].strip())
    if any(not WORDS_RE.search(i) for i in items):
        return None
    # Words after the final item that start a new sentence are a closing remark, not part of the item.
    closing = ""
    parts = SENTENCE_END_RE.split(items[-1], maxsplit=1)
    if len(parts) == 2 and len(WORDS_RE.findall(parts[1])) >= 3:
        items[-1], closing = parts
    items = [_trim_item(i) for i in items]
    lines = ([_heading(intro)] if intro else []) + [f"{n}. {_cap(item)}" for n, item in enumerate(items, 1)]
    return "\n".join(lines) + (f"\n\n{_cap(closing)}" if closing else "")


def _bullets(text: str) -> str | None:
    markers = list(BULLET_RE.finditer(text))
    # Two markers must open a clause ("my list, bullet point milk, bullet point eggs"); with three or
    # more, speech without commas is still clearly a list.
    if len(markers) < 2 or (len(markers) < 3 and not _starts_clause(text, markers[0].start())):
        return None
    intro = text[:markers[0].start()].strip(" ,")
    edges = [m.end() for m in markers] + [len(text)]
    starts = [m.start() for m in markers[1:]] + [len(text)]
    items = [_trim_item(text[a:b]) for a, b in zip(edges, starts)]
    items = [i for i in items if WORDS_RE.search(i)]
    if len(items) < 2:
        return None
    return "\n".join(([_heading(intro)] if intro else []) + [f"- {_cap(i)}" for i in items])


# Openers that people repeat while listing what they want: "I need voice access, I need message access..."
_PRONOUN_LEADS = ("i need", "i want", "we need", "we want", "you need", "i'd like", "i would like", "it should have",
                  "it should", "it must", "there should be", "you should", "we should", "i require")
# These always begin a new sentence, even when Whisper left out the full stop before them.
_SENTENCE_STARTERS = {"it should", "it should have", "it must", "there should be", "you should", "we should"}
# "Add a login page, add a settings page, add ..." only counts when each one starts a clause.
_IMPERATIVE_LEADS = ("add", "include", "create", "build", "make", "write", "generate", "show", "support")
_ITEM_LEAD_INS = re.compile(
    r"^(?:and|also|then|plus|one\s+more\s+thing|another\s+thing|another|something\s+like|something|like|"
    r"first(?:ly)?|second(?:ly)?|third(?:ly)?|next|finally|lastly|more)\b[,:]?\s*", re.I)
_CLOSING_VERBS = {"create", "make", "build", "write", "generate"}


def _clean_item(segment: str) -> str:
    item = segment.strip(" ,;.")
    while True:
        stripped = _ITEM_LEAD_INS.sub("", item).strip(" ,;.")
        if stripped == item:
            break
        item = stripped
    return re.sub(r"\s+(?:and|or|also)$", "", item, flags=re.I)


def _clean_item_keep_verb(segment: str) -> str:
    """For "add a login page add a settings page": drop trailing connectors but keep the leading verb."""
    return re.sub(r"\s+(?:and|or|also|then)$", "", segment.strip(" ,;."), flags=re.I)


def _split_item(item: str) -> list[str]:
    """One spoken item may hold several: "AI video generation, audio generation" (commas) or, without
    commas, "AI video generation audio generation" (the last word repeats: split after each occurrence)."""
    parts = [p.strip() for p in item.split(",")]
    if len(parts) > 1 and all(0 < len(p.split()) <= 5 for p in parts):
        return parts
    words = item.split()
    tail = words[-1].lower() if words else ""
    ends = [i for i, w in enumerate(words) if w.lower() == tail]
    if len(words) >= 4 and len(ends) >= 2 and ends[0] >= 1:
        pieces, start = [], 0
        for end in ends:
            pieces.append(" ".join(words[start:end + 1]))
            start = end + 1
        if all(2 <= len(p.split()) <= 4 for p in pieces):
            return pieces
    return [item]


def _implicit_list(text: str) -> str | None:
    """A list from a repeated opener, no "first/second" needed.

    "Create an AI studio and inside it I need something like first I need voice access I need message
    access I need AI video generation, audio generation I need also one more thing like prompt generation.
    Create a full prompt." -> a bold heading, the five needs as bullets, then the closing sentence.
    """
    best, imperative, best_lead = None, False, ""
    for lead in (*_PRONOUN_LEADS, *_IMPERATIVE_LEADS):
        pattern = re.compile(rf"(?<!{_WORD})" + lead.replace(" ", r"\s+") + rf"(?!{_WORD})", re.I)
        hits = list(pattern.finditer(text))
        if lead in _IMPERATIVE_LEADS and hits and not _starts_clause(text, hits[0].start()):
            continue  # "add a login page add a settings page ...": the first verb must open a clause
        if len(hits) >= 3 and (best is None or len(hits) > len(best)):
            best, imperative, best_lead = hits, lead in _IMPERATIVE_LEADS, lead
    if best is None:
        return None
    # Pronoun leads ("I need") become the heading; imperative leads ("add") stay in each item.
    cut_from = (lambda m: m.start()) if imperative else (lambda m: m.end())
    segments = [text[cut_from(a):b.start()] for a, b in zip(best, best[1:])] + [text[cut_from(best[-1]):]]
    # The last item runs to the end of its sentence; what follows is a closing remark.
    last, closing = segments[-1], ""
    cut = re.search(r"(?<=[.!?])\s+", last)
    if cut:
        last, closing = last[:cut.start()], last[cut.end():]
    else:  # no punctuation: a new imperative ("... prompt generation create a full prompt") starts the closing
        words = last.split()
        for i, word in enumerate(words):
            if i >= 1 and word.lower().strip(",.") in _CLOSING_VERBS:
                last, closing = " ".join(words[:i]), " ".join(words[i:])
                break
    segments[-1] = last
    items: list[str] = []
    longest = 8 if imperative else 14
    for segment in segments:
        item = _clean_item(segment) if not imperative else _clean_item_keep_verb(segment)
        if not item:
            continue
        if len(item.split()) > longest:
            return None  # these are sentences, not list items
        items.extend(_split_item(item))
    items = [i for i in items if WORDS_RE.search(i)]
    if len(items) < 3:
        return None
    intro = text[:best[0].start()].strip(" ,")
    # Earlier whole sentences stay as a normal paragraph; only the clause that leads into the list
    # becomes the heading ("I want an app." then "**It should:**").
    sentences = re.split(r"(?<=[.!?])\s+", intro) if intro else []
    if intro and (intro[-1] in ".!?" or best_lead in _SENTENCE_STARTERS):
        # the opener starts a new sentence ("... for my shop. It should:"): all of the intro is "before"
        before, lead_in = " ".join(sentences), ""
    else:
        before = " ".join(sentences[:-1]) if len(sentences) > 1 else ""
        lead_in = sentences[-1] if sentences else ""
    heading = lead_in if imperative else (lead_in + " " + text[best[0].start():best[0].end()]).strip()
    lines = ([_heading(heading)] if heading else []) + [f"- {_cap(_trim_item(i))}" for i in items]
    closing = closing.strip()
    return ((_cap(before) + "\n\n") if before else "") + "\n".join(lines) + (f"\n\n{_cap(closing)}" if closing else "")


def _paragraphs(text: str, max_sentences: int = 4) -> str:
    sentences = SENTENCE_END_RE.split(text)
    if len(sentences) < 5 or len(WORDS_RE.findall(text)) < 60:
        return text
    paragraphs, current = [], []
    for s in sentences:
        if current and (len(current) >= max_sentences or (len(current) >= 2 and TURN_RE.match(s))):
            paragraphs.append(" ".join(current))
            current = []
        current.append(s)
    paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs)


# -- bold for what matters ----------------------------------------------------------------------

# A label that opens a sentence: "Important, don't delete the file" -> "**Important:** don't delete the file".
_LABEL_WORDS = "important|note|warning|caution|remember|reminder|urgent|attention|tip"
_LABEL_RE = re.compile(rf"(?:(?<=^)|(?<=[.!?\n]\s)|(?<=[.!?\n]))({_LABEL_WORDS})\s*[:,.\-]\s+(?=\S)", re.I)
# Phrases people stress out loud.
_STRESS_RE = re.compile(
    rf"(?<!{_WORD})((?:very|most|extremely|super|really|so)\s+important|(?:don't|dont|do\s+not)\s+forget|"
    rf"must\s+not|never\s+ever)(?!{_WORD})", re.I)
# Spoken commands: "start bold ... stop bold" (also "bold on ... bold off", "end bold").
_COMMAND_RE = re.compile(
    rf"(?<!{_WORD})(?:start\s+bold|bold\s+on)(?!{_WORD})[,.:]?\s*(.+?)\s*(?<!{_WORD})(?:stop\s+bold|end\s+bold|bold\s+off)"
    rf"(?!{_WORD})[,.]?", re.I | re.S)


def _outside_bold(text: str, fn) -> str:
    """Apply `fn` only to the parts of `text` that are not already inside **bold**."""
    parts = re.split(r"(\*\*.+?\*\*)", text, flags=re.S)
    return "".join(part if part.startswith("**") else fn(part) for part in parts)


def emphasize(text: str) -> str:
    """Add **bold** markers for what the speaker marked as important. Words are never changed or removed
    (apart from the spoken "start bold / stop bold" commands themselves)."""
    if not text:
        return text
    text = _COMMAND_RE.sub(lambda m: f"**{m.group(1).strip(' ,')}**", text)

    def label(part: str) -> str:
        return _LABEL_RE.sub(lambda m: f"**{m.group(1).capitalize()}:** ", part)

    def stress(part: str) -> str:
        return _STRESS_RE.sub(lambda m: f"**{m.group(1)}**", part)

    text = "\n".join(_outside_bold(line, label) for line in text.split("\n"))
    return _outside_bold(text, stress)


def is_list(text: str) -> bool:
    """True if structure() would turn this dictation into a numbered or bulleted list."""
    return any(_numbered_list(b) or _bullets(b) or _implicit_list(b) for b in re.split(r"\n\s*\n", text))


def structure(text: str) -> str:
    """Format each block the speaker separated (by "new paragraph" or a blank line) on its own."""
    if not text or "\n- " in text or re.search(r"(?m)^\d+\. ", text):
        return text  # already laid out
    blocks = re.split(r"\n\s*\n", text)
    out = []
    for block in blocks:
        block = block.strip()
        out.append(_numbered_list(block) or _bullets(block) or _implicit_list(block) or _paragraphs(block))
    return "\n\n".join(out)
