"""Voice commands that turn what you dictate into a finished prompt, email or call to action.

    "create a detailed prompt: I want a telegram bot where users share payment screenshots ..."
    "tell Rahul that the meeting is moved to Friday at 4 pm, in email format"
    "call to action: join my free live class on video editing this Sunday"

What is typed is the structured text, not the command. The words stay yours: the sentences are sorted into goal,
background, requirements, constraints and questions by rules, then laid out in a fixed professional format. The local
AI model is only asked for short lines (an email subject, a CTA headline) and its answer is thrown away unless every
meaningful word in it was in what you said, because the installed 0.6B model otherwise drifts ("shoot" -> "meeting").

Triggers (English and Roman Hinglish; Devanagari is converted to Roman before this runs):
  start of the dictation   "create / make / write / generate (me) a (full detailed) prompt | email | call to action | CTA"
                           "prompt banao", "email likho", "call to action banao"
  end of the dictation     "... in prompt format", "... email format", "... make it a detailed prompt"
A command with fewer than MIN_BODY_WORDS words after it is ignored and dictated as normal text.
"""

import re
from dataclasses import dataclass
from typing import Callable

MIN_BODY_WORDS = 4

# -- triggers ---------------------------------------------------------------------------------------------

_KW = r"(?P<kw>prompts?|e-?mails?|mail|call[\s-]*to[\s-]*actions?|cta)"
_FORMAT = r"(?:format|style|template|form)"
_ADJ = (r"(?:very|more|full|fully|detailed|detail|complete|proper|professional|structured|long|short|good|nice|"
        r"perfect|best|clear|clean|great|big|advanced|ready(?:[\s-]to[\s-]use)?|step[\s-]by[\s-]step)")
_NOT_COMMAND = r"(?!\s+(?:reply|response|payment|delivery|action|service|attention|answer|resolution|support|help|decision|notice)\b)"
_PREAMBLE = r"(?:(?:ok(?:ay)?|hey|so|now|please|alright|and)\W+)*"

LEAD_RE = re.compile(
    rf"^\W*{_PREAMBLE}(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?"
    rf"(?:create|make|write|generate|prepare|draft|build|compose|craft|give\s+me)\s+(?:me\s+)?"
    rf"(?:(?:a|an|the|one|my|this|that|some)\s+)?(?:{_ADJ}[\s,-]+(?:and\s+)?){{0,5}}"
    rf"{_KW}\b{_NOT_COMMAND}(?:\s+{_FORMAT}\b)?\s*(?P<conn>(?:for|about|on|to|regarding|saying|that|of)\b)?[\s,:;.\-–—]*(?P<body>.*)$",
    re.I | re.S)
# The keyword on its own at the start: "email format: ...", "prompt format, ...", "call to action: ...".
LEAD_BARE_RE = re.compile(
    rf"^\W*{_PREAMBLE}(?:(?:in|as)\s+)?(?:{_ADJ}\s+)*"
    rf"(?:(?P<kw>prompts?|e-?mails?|mail|call[\s-]*to[\s-]*actions?|cta)\s+{_FORMAT}(?=\s*[:,\-–—.])|"
    rf"(?P<kw2>call[\s-]*to[\s-]*actions?|cta)(?=\s*[:,\-–—]))[\s,:;.\-–—]*(?P<body>.*)$", re.I | re.S)
LEAD_HI_RE = re.compile(
    rf"^\W*(?:(?:ek|mujhe|mere\s+liye|please|ab|abhi)\s+)*(?:{_ADJ}\s+)*{_KW}\s+(?:{_FORMAT}\s+(?:mein|me|main)\s+)?"
    rf"(?:banao|bana\s+do|banado|likho|likh\s+do|likhdo|tayyar\s+karo)\b[\s,:;.\-–—]*(?P<body>.*)$", re.I | re.S)
TRAIL_RE = re.compile(
    rf"^(?P<body>.*?)[\s,.;:\-–—]*(?:(?:please|now|okay|ok)\W+)?"
    rf"(?:(?:and\s+)?(?:make|write|convert|turn|put|give|format|create|prepare)\s+(?:it|this|that|them|me)?\s*)?"
    rf"(?:in|into|as|using)\s+(?:a|an|the)?\s*(?:{_ADJ}\s+)*{_KW}\s*{_FORMAT}(?:\s+(?:mein|me|main))?[.?!\s]*$", re.I | re.S)
TRAIL_VERB_RE = re.compile(
    rf"^(?P<body>.*?)[\s,.;:\-–—]*(?:(?:please|now|okay|ok)\W+)?(?:and\s+)?(?:make|turn|convert|write|put)\s+"
    rf"(?:it|this|that|them)\s+(?:(?:in|into|as)\s+)?(?:a|an|the)?\s*(?:{_ADJ}\s+)*{_KW}\b[.?!\s]*$", re.I | re.S)


# "summarize this" and "give it with bullet points", at the start or the end of what was said.
_THIS = r"(?:this|it|that|everything|all\s+of\s+(?:this|it|that)|the\s+above)"
_POLITE = r"(?:(?:ok(?:ay)?|so|now|and|please|then)\W+)*"
SUMMARY_LEAD_RE = re.compile(
    rf"^\W*{_POLITE}(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?"
    rf"(?:summari[sz]e|(?:give|write|make|create)\s+(?:me\s+)?(?:a\s+)?(?:short\s+|quick\s+|brief\s+)?summary\s+(?:of|for))"
    rf"\s+{_THIS}\b[\s,:;.\-–—]*(?P<body>.*)$", re.I | re.S)
SUMMARY_TRAIL_RE = re.compile(
    rf"^(?P<body>.*?)[\s,.;:\-–—]*{_POLITE}(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?"
    rf"(?:summari[sz]e\s+{_THIS}|(?:give|write|make|create)\s+(?:me\s+)?(?:a\s+)?(?:short\s+|quick\s+|brief\s+)?"
    rf"summary(?:\s+(?:of|for)\s+{_THIS})?|{_THIS}\s+(?:ka|ki)\s+summary\s+(?:banao|bana\s+do|do|likho)|"
    rf"summari[sz]e\s+(?:karo|kar\s+do))(?:\s+please)?[.?!\s]*$", re.I | re.S)
_BULLETS = r"bullet(?:ed)?[\s-]*(?:points?|list|format|form)"
BULLETS_LEAD_RE = re.compile(
    rf"^\W*{_POLITE}(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?"
    rf"(?:give|write|make|put|show|format|convert|turn)\s+(?:me\s+)?{_THIS}\s+(?:with|in|as|into|to)\s+(?:a\s+)?{_BULLETS}"
    rf"[\s,:;.\-–—]*(?P<body>.*)$", re.I | re.S)
BULLETS_TRAIL_RE = re.compile(
    rf"^(?P<body>.*?)[\s,.;:\-–—]*{_POLITE}(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?"
    rf"(?:(?:give|write|make|put|show|format|convert|turn)\s+(?:me\s+)?{_THIS}\s+(?:with|in|as|into|to)\s+(?:a\s+)?{_BULLETS}|"
    rf"(?:{_THIS}\s+)?{_BULLETS}\s+(?:mein|me|main)\s+(?:do|likho|likh\s+do|bana\s+do|banao))(?:\s+please)?[.?!\s]*$",
    re.I | re.S)
# "... write a full detailed prompt for this" at the end.
PROMPT_TRAIL_RE = re.compile(
    rf"^(?P<body>.*?)[\s,.;:\-–—]*{_POLITE}(?:(?:can|could|will|would)\s+you\s+)?(?:please\s+)?"
    rf"(?:create|make|write|generate|prepare|draft|give\s+me)\s+(?:me\s+)?(?:(?:a|an|the)\s+)?(?:{_ADJ}[\s,-]+(?:and\s+)?){{0,5}}"
    rf"prompt(?:\s+(?:for|from|of|about|on|with)\s+{_THIS})?[.?!\s]*$", re.I | re.S)


@dataclass
class Command:
    mode: str      # "prompt" | "email" | "cta" | "summary" | "bullets"
    body: str


def _mode(keyword: str) -> str:
    k = keyword.lower().replace("-", "").replace(" ", "")
    return "prompt" if k.startswith("prompt") else "email" if "mail" in k else "cta"


def detect(text: str) -> Command | None:
    """The command at the start or end of `text`, with the text it applies to; None for ordinary dictation."""
    for mode, pattern in (("summary", SUMMARY_LEAD_RE), ("summary", SUMMARY_TRAIL_RE), ("bullets", BULLETS_LEAD_RE),
                          ("bullets", BULLETS_TRAIL_RE), ("prompt", PROMPT_TRAIL_RE)):
        m = pattern.match(text.strip())
        if m:
            body = m.group("body").strip(" ,.;:-–—\n")
            body = re.sub(r"[\s,]+(?:to|so|and|then|now|aur|toh|phir)$", "", body, flags=re.I)
            if len(re.findall(r"[\w']+", body)) >= MIN_BODY_WORDS:
                return Command(mode, body)
    for pattern in (LEAD_RE, LEAD_BARE_RE, LEAD_HI_RE, TRAIL_RE, TRAIL_VERB_RE):
        m = pattern.match(text.strip())
        if m:
            groups = m.groupdict()
            body = m.group("body").strip(" ,.;:-–—\n")
            mode = _mode(groups.get("kw") or groups.get("kw2"))
            conn = (groups.get("conn") or "").lower()
            if conn in ("for", "of", "about", "on"):
                body = re.sub(r"^(?:this|it|that)\b[\s,:;.\-–—]*", "", body, flags=re.I)  # "... a prompt for this: ..."
            if mode == "email" and conn in ("to", "about", "regarding", "saying", "that"):
                body = f"{conn} {body}"   # "write an email to Priya about ..." needs its "to": it names the recipient
            if len(re.findall(r"[\w']+", body)) >= MIN_BODY_WORDS:
                return Command(mode, body)
    return _detect_natural_tail(text)


# -- the command said naturally at the end ------------------------------------------------------------------
# People don't use fixed wording: "create this text as a summarize format", "make it in bullet point",
# "bullet point this", "convert all of this into a full detail prompt". The last sentence (or the last clause
# after a comma) is read as a command when it is short, names a format, and asks for it. Sentences that talk
# ABOUT commands ("if I say summarize this, ...") are not commands.
_TAIL_SUMMARY = re.compile(r"\bsummar(?:y|ies|i[sz]e[sd]?|i[sz]ing|i[sz]ation)\b", re.I)
_TAIL_BULLETS = re.compile(r"\bbullet(?:ed|s)?\b|\bpoint[\s-]*wise\b|\bin\s+points\b", re.I)
_TAIL_PROMPT = re.compile(r"\bprompts?\b", re.I)
_TAIL_ASK = re.compile(r"\b(?:create|make|write|generate|prepare|draft|build|give|convert|turn|put|format|do|"
                       r"summari[sz]e|bullet|banao|bana\s+do|likho|karo|kar\s+do)\b|\b(?:as|in|into|to)\s+(?:a\s+|an\s+)?"
                       r"(?:\w+\s+){0,3}(?:summar|bullet|prompt|points)", re.I)
_TAIL_NOT = re.compile(r"^(?:and\s+|so\s+|but\s+|then\s+)*(?:if|when|whenever|because|why|what|how|whether|once)\b|"
                       r"\b(?:i|you|we)\s+(?:say|said|tell|told|speak|mention(?:ed)?)\b|\b(?:don't|do\s+not|never|not)\b",
                       re.I)
_TAIL_MAX_WORDS = 16


def _tail_mode(clause: str) -> str | None:
    if not _TAIL_ASK.search(clause) or _TAIL_NOT.search(clause.strip()):
        return None
    if _TAIL_PROMPT.search(clause):
        return "prompt"
    if _TAIL_SUMMARY.search(clause):
        return "summary"
    if _TAIL_BULLETS.search(clause):
        return "bullets"
    return None


def _detect_natural_tail(text: str) -> Command | None:
    s = text.strip()
    # the last sentence, and the last clause of it after a comma
    sentences = [m for m in re.finditer(r"[^.?!\n]+[.?!]*", s) if m.group().strip(" .?!")]
    if not sentences:
        return None
    last = sentences[-1]
    candidates = [(last.start(), last.group())]
    comma = last.group().rfind(",")
    if comma > 0:
        candidates.append((last.start() + comma + 1, last.group()[comma + 1:]))
    for start, clause in candidates:
        words = re.findall(r"[\w']+", clause)
        if not words or len(words) > _TAIL_MAX_WORDS:
            continue
        mode = _tail_mode(clause)
        if mode is None:
            continue
        body = s[:start].strip(" ,.;:-–—\n")
        body = re.sub(r"[\s,]+(?:to|so|and|then|now|lastly|finally|aur|toh|phir)$", "", body, flags=re.I)
        if len(re.findall(r"[\w']+", body)) >= MIN_BODY_WORDS:
            return Command(mode, body)
    return None


# -- analysing the dictation --------------------------------------------------------------------------------

_META_RE = re.compile(r"[,;]?\s*\b(?:whatever|what\s*ever|everything|anything)\s+(?:i|we)\s+(?:say|speak|said|tell|mention)\b[,;]?",
                      re.I)
_LEAD_FILLER_RE = re.compile(r"^(?:(?:so|okay|ok|well|and|also|then|like|basically|actually|yeah|alright|now)\b[,\s]*)+", re.I)
_WANT_RE = re.compile(r"^(?:(?:i|we)\s+(?:also\s+)?(?:want|need|would\s+like|'d\s+like)(?:\s+you)?\s+to\s+|"
                      r"(?:please\s+)?(?:can|could|will|would)\s+you\s+(?:please\s+)?|please\s+|let's\s+)", re.I)
_WANT_NOUN_RE = re.compile(r"^(?:i|we)\s+(?:want|need|would\s+like)\s+(?=(?:a|an|the|some|one)\s)", re.I)
_ACTION_VERBS = ("create build make write design generate develop add fix change update explain help prepare plan analyze "
                 "analyse summarize summarise translate improve edit remove set show find give tell check review teach "
                 "solve convert automate send list compare suggest recommend draft code implement optimize debug "
                 "test research record publish launch teach describe").split()
_ACTION_RE = re.compile(rf"^(?:{'|'.join(_ACTION_VERBS)})\b", re.I)
_CONSTRAINT_RE = re.compile(r"\b(?:don't|do not|doesn't|never|only|must not|should not|shouldn't|avoid|without|not allowed|"
                            r"except|at most|at least|no more than|maximum|minimum|limit|cannot|can't|won't)\b", re.I)
_REQUIREMENT_RE = re.compile(r"\b(?:should|must|need|needs|want|wants|have to|has to|make sure|ensure|add|remove|show|hide|"
                             r"send|create|include|use|keep|change|fix|allow|let|when|if|after|before|every|always|can|will|"
                             r"make|build|write|design|generate|update|set|display|notify|reply|share|accept|reject|approve)\b", re.I)


def _capitalize(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def _terminal(s: str) -> str:
    s = s.strip()
    return s if not s or s[-1] in ".!?।" else s + "."


def _tidy_sentence(s: str) -> str:
    s = _LEAD_FILLER_RE.sub("", s.strip(" ,;"))
    s = re.sub(r"\bi\b", "I", s)
    return _terminal(_capitalize(s.strip()))


def sentences(body: str) -> list[str]:
    """The dictation as clean sentences; run-on sentences are split at commas and "also"/"but"."""
    body = _META_RE.sub(" ", body)
    parts = [p for p in re.split(r"(?<=[.!?।])\s+|\n+", body.strip()) if p.strip()]
    out: list[str] = []
    for part in parts:
        pieces = [part]
        if len(part.split()) > 22:
            pieces = [p for p in re.split(r",\s+|\s+(?:and also|also|but)\s+", part) if p.strip()]
            merged: list[str] = []
            for piece in pieces:   # tiny pieces ("so", "okay") belong to the one before them
                if merged and len(piece.split()) < 4:
                    merged[-1] += ", " + piece
                else:
                    merged.append(piece)
            pieces = merged
        out.extend(_tidy_sentence(p) for p in pieces)
    seen, unique = set(), []
    for s in out:
        key = re.sub(r"\W+", " ", s.lower()).strip()
        if len(key) > 1 and key not in seen:
            seen.add(key)
            unique.append(s)
    return unique


def _imperative(sentence: str) -> str | None:
    """"I want to change X" -> "Change X.", "I want a bot that..." -> "Create a bot that..."; None if neither fits."""
    s = sentence.rstrip(".!?। ")
    stripped = _WANT_RE.sub("", s)
    if stripped != s and _ACTION_RE.match(stripped):
        return _terminal(_capitalize(stripped))
    if _ACTION_RE.match(s):
        return _terminal(_capitalize(s))
    noun = _WANT_NOUN_RE.sub("", s)
    if noun != s:
        return _terminal("Create " + noun)
    return None


@dataclass
class Analysis:
    objective: str
    background: list[str]
    requirements: list[str]
    constraints: list[str]
    questions: list[str]


def analyse(body: str) -> Analysis:
    sents = sentences(body)
    objective, rest = "", sents
    for i, s in enumerate(sents):
        imp = _imperative(s)
        if imp and not s.endswith("?"):
            objective, rest = imp, sents[:i] + sents[i + 1:]
            break
    if not objective and sents:
        first = sents[0]
        objective = "Help me with the following: " + (first if first.startswith("I ") else first[:1].lower() + first[1:])
        rest = sents[1:]
    background, requirements, constraints, questions = [], [], [], []
    for s in rest:
        if s.endswith("?"):
            questions.append(s)
        elif _CONSTRAINT_RE.search(s):
            constraints.append(s)
        elif _REQUIREMENT_RE.search(s):
            requirements.append(s)
        else:
            background.append(s)
    if not requirements and background:   # nothing sounded like a rule: the remaining sentences are the brief
        requirements, background = background, []
    return Analysis(objective, background, requirements, constraints, questions)


# -- domain: role and output format ----------------------------------------------------------------------------

_DOMAINS = (
    ("a senior software engineer", "Complete, working code with short comments, then a brief explanation of how it works "
     "and how to run it.",
     "bot app website api code script python javascript html css database backend frontend telegram discord software "
     "program function bug server react django flask node admin button menu payment login"),
    ("a professional video editor and motion designer", "A clear step-by-step production plan: scenes, timing, on-screen text, "
     "music and effects.",
     "video reel reels edit editing animation caption captions footage premiere capcut shorts youtube thumbnail motion"),
    ("an expert content strategist and copywriter", "Ready-to-use copy, with two or three alternative versions to choose from.",
     "post blog article ad marketing brand social instagram linkedin newsletter story hook audience followers"),
    ("a senior UI/UX and graphic designer", "A concrete design direction: layout, colours, typography and the reasoning "
     "behind each choice.", "logo poster ui ux design banner colour color layout figma mockup"),
    ("an experienced business analyst", "A structured plan with clear steps, priorities and measurable outcomes.",
     "business sales plan strategy report data excel analysis startup customers revenue market"),
    ("a patient expert teacher", "A simple explanation with examples, then a short summary of the key points.",
     "explain learn teach lesson exam study homework concept understand"),
)
_DEFAULT_DOMAIN = ("an expert assistant with deep knowledge of this topic", "A clear, well-organised answer that I can use "
                   "straight away.")


def _domain(text: str) -> tuple[str, str]:
    words = set(re.findall(r"[a-z]+", text.lower()))
    best, score = _DEFAULT_DOMAIN, 0
    for role, output, keys in _DOMAINS:
        hits = len(words & set(keys.split()))
        if hits > score:
            best, score = (role, output), hits
    return best


# -- builders -------------------------------------------------------------------------------------------------------

def _numbered(items: list[str]) -> str:
    return "\n".join(f"{i}. {s}" for i, s in enumerate(items, 1))


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {s}" for s in items)


def _section(title: str, body: str) -> str:
    return f"**{title}:**\n{body}"


def build_prompt(body: str) -> str:
    a = analyse(body)
    role, output = _domain(body)
    sections = [_section("Role", f"You are {role}."), _section("Objective", a.objective)]
    if a.background:
        sections.append(_section("Background", " ".join(a.background)))
    if a.requirements:
        sections.append(_section("Requirements", _numbered(a.requirements)))
    if a.constraints:
        sections.append(_section("Constraints", _bullets(a.constraints)))
    if a.questions:
        sections.append(_section("Questions to answer", _bullets(a.questions)))
    sections.append(_section("Output format", output))
    sections.append(_section("Quality checks", _bullets([
        "Cover every requirement above and do not add anything I did not ask for.",
        "If something is unclear or missing, ask me a clarifying question before you start.",
        "Check your answer against these requirements before you send it."])))
    return "\n\n".join(sections)


_NOT_NAMES = {"my", "our", "the", "a", "an", "all", "every", "everyone", "team", "your", "his", "her", "their", "this", "that"}
_EMAIL_VERBS = (
    # verb pattern, first-person sentence ("{r}" = the rest of the request)
    (r"(?:tell|inform|notify|update)\b", "I am writing to let you know {r}"),
    (r"let\s+(?P<who>.+?)\s+know\b", "I am writing to let you know {r}"),
    (r"remind\b", "I am writing to remind you {r}"),
    (r"ask\b", "I am writing to ask you {r}"),
    (r"request\b", "I am writing to request {r}"),
    (r"thank\b", "Thank you {r}"),
    (r"invite\b", "I would like to invite you {r}"),
    (r"(?:apologi[sz]e\s+to|say\s+sorry\s+to)\b", "I apologize {r}"),
)
_CONNECTORS = {"that", "to", "about", "for", "if", "whether", "regarding", "because", "and", "on", "saying", "asking"}


def _who(words: list[str]) -> tuple[str | None, list[str]]:
    """The recipient at the front of `words` (up to a connector) and the words after it."""
    head: list[str] = []
    for i, w in enumerate(words):
        if w.lower() in _CONNECTORS and head:
            return _name(head), words[i:]
        head.append(w)
        if len(head) >= 3:
            break
    return None, words


def _name(words: list[str]) -> str | None:
    if not words or words[0].lower() in _NOT_NAMES or len(words) > 2:
        return None
    return " ".join(w[:1].upper() + w[1:] for w in words)


def _first_person(sentence: str) -> tuple[str | None, str | None, str]:
    """(recipient name, topic, first-person sentence) for "tell Rahul that the meeting is on Friday"."""
    core = _WANT_RE.sub("", sentence.rstrip(".!? "))      # "I want to ask the client ..." -> "ask the client ..."
    words = core.split()
    low = core.lower()
    m = re.match(r"^(?:to|for)\s+(.+)$", low)
    if m:   # "to Rahul about the meeting ..."
        name, rest = _who(words[1:])
        return name, None, _first_person_rest(name, rest)
    for pattern, template in _EMAIL_VERBS:
        m = re.match(rf"^{pattern}\s*", low)
        if not m:
            continue
        remainder = words[len(core[:m.end()].split()):]
        name, rest = _who(remainder)
        rest_text = " ".join(rest)
        if rest and rest[0].lower() in ("about", "regarding"):
            return name, " ".join(rest[1:]), f"I am writing regarding {' '.join(rest[1:])}."
        if rest and rest[0].lower() == "that" and not template.startswith("Thank"):
            return name, rest_text[5:], template.format(r="that " + rest_text[5:]) + "."
        if rest and rest[0].lower() in ("for", "to", "if", "whether"):
            return name, None, template.format(r=rest_text) + "."
        return name, None, template.format(r=rest_text) + "."
    return None, None, sentence


def _first_person_rest(name: str | None, rest: list[str]) -> str:
    if not rest:
        return ""
    head = rest[0].lower()
    text = " ".join(rest[1:])
    if head in ("about", "regarding"):
        return f"I am writing regarding {text}."
    if head in ("that", "saying"):
        return f"I am writing to let you know that {text}."
    if head in ("asking", "to"):
        return f"I am writing to ask you to {text}." if head == "to" else f"I am writing to ask {text}."
    return _terminal(" ".join(rest))


_STOP_END = {"and", "or", "the", "to", "a", "an", "of", "for", "with", "that", "is", "are", "was", "were", "on", "in", "at", "by"}


def _short_title(text: str, limit: int = 8) -> str:
    """A subject-line style summary: no leading "the", no "is moved" / "which was", at most `limit` words."""
    text = re.sub(r"^(?:(?:for|about|regarding|that|to|the|a|an)\s+)+", "", text.strip(), flags=re.I)
    text = re.sub(r"\bwhich\s+(?:was|is|are|were)\s+", "", text, flags=re.I)
    text = re.sub(r"\b(?:is|are|was|were)\s+(?=\w+(?:ed|en)\b)", "", text, flags=re.I)
    words = re.findall(r"[\w'’/:.-]+", text)
    cut = words[:limit]
    if len(words) > limit and re.fullmatch(r"(?:am|pm|a\.m\.|p\.m\.)", words[limit], re.I):
        cut.append(words[limit])   # keep "4 PM" together
    while cut and cut[-1].lower() in _STOP_END:
        cut.pop()
    return _capitalize(" ".join(cut))


def _subject_from(topic: str | None, first_line: str, asked: bool) -> str:
    base = topic or re.sub(r"^I am writing (?:to (?:let you know|ask you|remind you|request) )?(?:that |regarding )?", "",
                           first_line.rstrip("."))
    title = _short_title(base, 8)
    return f"Request for {title[:1].lower() + title[1:]}" if asked and not topic and base.lower().startswith("for ") else title


def _grounded(candidate: str, source: str, max_words: int) -> str | None:
    """The model's short line, only if it adds no meaning: every long word in it must come from `source`."""
    line = candidate.strip().splitlines()[0].strip().strip("\"'“”") if candidate.strip() else ""
    line = re.sub(r"^(?:subject|headline|title)\s*:\s*", "", line, flags=re.I).rstrip(".")
    if not line or len(line.split()) > max_words:
        return None

    def stem(w: str) -> str:
        return re.sub(r"(?:ing|ed|es|s|ly)$", "", w.lower())
    known = {stem(w) for w in re.findall(r"[A-Za-z']+", source)}
    allowed = {"update", "regarding", "reminder", "invitation", "follow", "reschedul", "confirm", "thank",
               "join", "today", "free", "learn", "start", "book", "your", "with", "this", "that", "from", "about",
               "pleas", "need", "action", "new", "daily", "next", "final", "pending"}
    if re.search(r"\b(?:ask|asks|asking|request|requests|need|needs|please|send)\b", source, re.I):
        allowed.add("request")   # "Request for ..." only when the person actually asked for something
    for w in re.findall(r"[A-Za-z']{4,}", line):
        if stem(w) not in known and stem(w) not in allowed:
            return None
    return line


_SUBJECT_SYSTEM = ("Write a short email subject line (max 8 words) for this email request. Use only facts from the request. "
                   "Output only the subject.")
_SUBJECT_EXAMPLES = [("tell rahul that the meeting is moved to friday at 4 pm", "Meeting moved to Friday at 4 PM"),
                     ("ask the client for the final logo files and the brand colors",
                      "Request for final logo files and brand colors")]
_HEADLINE_SYSTEM = ("Write a short call to action headline (max 8 words) for this offer. Use only facts from the request. "
                    "Output only the headline.")
_HEADLINE_EXAMPLES = [("join my free live class on video editing this sunday", "Join my free live video editing class this Sunday"),
                      ("subscribe to my channel for daily AI tips", "Subscribe for daily AI tips")]

Writer = Callable[[str, list, str], str]


def _ask(writer: Writer | None, system: str, examples: list, text: str, max_words: int) -> str | None:
    if writer is None:
        return None
    try:
        return _grounded(writer(system, examples, text), text, max_words)
    except Exception:   # the local model is optional: never let it break a dictation
        return None


def build_email(body: str, tone: str = "formal", writer: Writer | None = None) -> str:
    sents = sentences(body)
    name = topic = None
    lines: list[str] = []
    for i, s in enumerate(sents):
        who, subject, line = _first_person(s) if i == 0 else (None, None, s)
        if i == 0:
            name, topic = who, subject
        if line:
            lines.append(line)
    if not lines:
        lines = sents
    casual = tone in ("casual", "very_casual", "excited")
    greeting = (f"Hi {name}," if casual else f"Dear {name},") if name else ("Hi," if casual else "Hello,")
    paragraphs = [greeting]
    if not casual and not lines[0].lower().startswith(("hi", "hello", "i hope")):
        paragraphs.append("I hope you are doing well.")
    paragraphs.append(" ".join(lines[:2]))
    paragraphs.extend(lines[2:])
    paragraphs.append("Thanks," if casual else "Thank you for your time.\n\nBest regards,")
    subject = (_ask(writer, _SUBJECT_SYSTEM, _SUBJECT_EXAMPLES, body, 8)
               or _subject_from(topic, lines[0], lines[0].startswith("I am writing to ask")))
    return f"**Subject:** {subject}\n\n" + "\n\n".join(p for p in paragraphs if p)


_CTA_VERBS = ("join subscribe follow buy book register sign\\s+up signup download comment share call contact order learn "
              "start try get visit watch click enroll enrol apply donate save reserve message dm reply tag like grab claim "
              "shop install check\\s+out").split()
_CTA_VERB_RE = re.compile(rf"\b(?P<verb>{'|'.join(_CTA_VERBS)})\b(?P<obj>(?:\s+[\w'’-]+){{0,4}})", re.I)
_OBJ_STOP = {"for", "to", "and", "or", "so", "because", "if", "when", "that", "which", "by", "before", "after", "on", "at",
             "in", "this", "next", "now", "today", "tomorrow", "from", "with", "via", "using", "is", "are", "will", "can"}


def _action(text: str) -> tuple[str, str]:
    """(verb, object) of the action the call to action asks for, e.g. ("join", "my free class")."""
    m = _CTA_VERB_RE.search(text)
    if not m:
        return "", ""
    obj: list[str] = []
    for w in m.group("obj").split():
        if w.lower() in _OBJ_STOP:
            break
        obj.append(w)
    return re.sub(r"\s+", " ", m.group("verb").lower()), " ".join(obj)


def _title(s: str) -> str:
    return " ".join(w[:1].upper() + w[1:] for w in s.split())


def build_cta(body: str, writer: Writer | None = None) -> str:
    sents = sentences(body)
    verb, obj = _action(body)
    headline = (_ask(writer, _HEADLINE_SYSTEM, _HEADLINE_EXAMPLES, body, 9)
                or _short_title(sents[0].rstrip(".!?"), 10) if sents else "")
    support = " ".join(sents[1:3])
    button = _title(f"{verb} {obj}".strip()) if verb else "Get Started"
    button = " ".join(button.split()[:5])
    phrase = f"{verb} {obj}".strip() if verb else "get started"
    alt = [f"{_capitalize(phrase)} today.", f"Don't wait. {_capitalize(phrase)} now.", f"Ready? {_capitalize(phrase)}."]
    parts = [_section("Headline", headline)]
    if support:
        parts.append(_section("Supporting line", support))
    parts.append(_section("Button", button))
    parts.append(_section("Alternative calls to action", _bullets(alt)))
    return "\n\n".join(parts)


# -- public entry -----------------------------------------------------------------------------------------------------

def build_bullets(body: str) -> str:
    """Every sentence of what was said as its own bullet point, in the speaker's order and words."""
    return _bullets(sentences(body))


_FORMAT_SYSTEM = {
    "prompt": "Turn the speaker's words into a clear, complete, detailed prompt for an AI assistant: the goal, the "
              "context, each requirement, the constraints, and the output wanted, under short bold headings.",
    "bullets": "Rewrite the speaker's words as bullet points, one idea per bullet, each starting with '- '.",
    # the same instructions as OnlyFlow Mobile (TextAI.FORMAT_SYSTEM)
    "email": "Write the speaker's words as an email: a subject line, a greeting, the body and a closing. The body "
             "says only what the speaker said.",
    "cta": "Write the speaker's words as a call to action: a short headline, one supporting line and the button text.",
}
_FORMAT_RULES = (" Use only what the speaker said: add no ideas, requirements or examples of your own and do not "
                 "change the meaning. Fix grammar. Output only the result.")


KIND_WORDS = (("email", ("email", "e-mail", "mail", "letter", "message to")),
              ("cta", ("call to action", "cta", "promo", "announcement", "advert")),
              ("prompt", ("prompt", "instruction", "ai ", "chatgpt", "detailed request")),
              ("summary", ("summar", "short version", "shorten", "brief", "recap", "tldr", "gist", "main points")),
              ("bullets", ("bullet", "point", "list", "checklist", "steps", "todo", "to-do")))


def kind_from(description: str) -> str:
    """What kind of output a command described in the user's own words should make."""
    d = f" {description.lower()} "
    for kind, words in KIND_WORDS:
        if any(w in d for w in words):
            return kind
    return "bullets"


def _custom(text: str, commands: list[dict]) -> Command | None:
    """A command the user added: its phrase at the start or the end of what was said, the rest is the body."""
    for c in commands:
        phrase = " ".join(re.findall(r"[\w']+", c.get("phrase", "").lower()))
        if not c.get("enabled", True) or not phrase:
            continue
        words = r"[\s,.;:\-–—]+".join(re.escape(w) for w in phrase.split())
        kind = c.get("kind") or kind_from(c.get("describe", "") or phrase)
        for pattern in (rf"^\W*(?:(?:please|ok(?:ay)?|now|so)\W+)*{words}\b[\s,:;.\-–—]*(?P<body>.*)$",
                        rf"^(?P<body>.*?)[\s,.;:\-–—]*{words}[.?!\s]*$"):
            m = re.match(pattern, text.strip(), re.I | re.S)
            if m:
                body = m.group("body").strip(" ,.;:-–—\n")
                if len(re.findall(r"[\w']+", body)) >= MIN_BODY_WORDS:
                    return Command(kind, body)
    return None


def run(text: str, settings: dict, writer: Writer | None = None, chain=None) -> tuple[str, str] | None:
    """(mode, composed text with **bold** markers) when `text` holds a command, else None.

    `chain` (llm.Chain) is used when an API key is set; without one, or if every key fails, the fixed local
    formats are used, which only rearrange the speaker's own sentences."""
    if not settings.get("cleanup", {}).get("compose", False):
        return None
    cmd = _custom(text, settings.get("custom_commands", []))
    if cmd is None:
        cmd = detect(text)
        if cmd is not None and settings.get("commands", {}).get(cmd.mode, True) is False:
            return None              # this command is switched off: what was said stays normal text
    if cmd is None:
        return None
    target = settings.get("output_language", "spoken")
    if cmd.mode == "summary":
        from . import textai
        return cmd.mode, textai.summarize(cmd.body, target, chain)[0]
    if cmd.mode in _FORMAT_SYSTEM and chain is not None and chain.available:
        from . import textai
        from .llm import LLMError
        language = "" if target == "spoken" else f" Write in {textai.LANGUAGE_NAMES.get(target, target)}."
        if cmd.mode == "email":
            language += f" Tone: {settings.get('styles', {}).get('email', 'formal').replace('_', ' ')}."
        try:
            return cmd.mode, chain.ask(_FORMAT_SYSTEM[cmd.mode] + _FORMAT_RULES + language, cmd.body,
                                       max_tokens=2500, timeout=30.0)
        except LLMError:
            pass
    if cmd.mode == "bullets":
        return cmd.mode, build_bullets(cmd.body)
    if cmd.mode == "prompt":
        return cmd.mode, build_prompt(cmd.body)
    if cmd.mode == "email":
        return cmd.mode, build_email(cmd.body, settings.get("styles", {}).get("email", "formal"), writer)
    return cmd.mode, build_cta(cmd.body, writer)
