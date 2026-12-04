"""Deterministic grammar fixes for the mistakes that spoken English makes most.

Why this exists: the 0.6B cleanup model only runs when it sees fillers or repeats, and its safety check rejects
most grammar fixes as "reworded too much", so "she don't know" or "so many time" reached the page unchanged.
These rules are fast (microseconds), never invent words, and each one is narrow: it only fires on a pattern
that is wrong in standard English.

Only English words in Latin script are touched. Hinglish ("main kal aaunga"), Devanagari and Bengali never
match any rule. `fix()` is idempotent, so it can run both before and after the AI step.
"""

import re

# -- helpers ----------------------------------------------------------------------------------------

_IRREGULAR_PLURALS = {"person": "people", "child": "children", "man": "men", "woman": "women", "foot": "feet"}


def _plural(noun: str) -> str:
    if noun in _IRREGULAR_PLURALS:
        return _IRREGULAR_PLURALS[noun]
    if re.search(r"(s|x|z|ch|sh)$", noun):
        return noun + "es"
    if re.search(r"[^aeiou]y$", noun):
        return noun[:-1] + "ies"
    return noun + "s"


def _third_person(verb: str) -> str:
    if verb == "have":
        return "has"
    if verb in ("go", "do"):
        return verb + "es"
    if re.search(r"(s|x|z|ch|sh|o)$", verb):
        return verb + "es"
    if re.search(r"[^aeiou]y$", verb):
        return verb[:-1] + "ies"
    return verb + "s"


def _like(source: str, new: str) -> str:
    """Give `new` the capital letter `source` started with."""
    return new[:1].upper() + new[1:] if source[:1].isupper() else new


# Nouns that are countable almost every time this user dictates them (video, button, user...).
COUNTABLE = {
    "video", "button", "user", "admin", "file", "option", "feature", "message", "problem", "question", "idea",
    "example", "change", "mistake", "error", "word", "line", "page", "image", "photo", "member", "channel",
    "group", "link", "post", "thing", "person", "friend", "color", "colour", "issue", "result", "step", "point",
    "part", "task", "reason", "way", "bot", "app", "account", "payment", "order", "screenshot", "comment",
    "reply", "project", "course", "student", "customer", "client", "employee", "character", "effect", "song",
    "clip", "scene", "shot", "frame", "number", "name", "email", "text", "tool", "site", "website", "device",
    "setting", "command", "script", "model", "version", "update", "section", "topic", "story", "reel", "tag",
}
TIME_UNITS = {"time", "day", "week", "month", "year", "hour", "minute", "second"}
_NOUN_ALT = "|".join(sorted(COUNTABLE, key=len, reverse=True))
_TIME_ALT = "|".join(sorted(TIME_UNITS, key=len, reverse=True))
_NUMBER_WORDS = "two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|fifty|hundred|thousand"
_PLURAL_NOUNS = {_plural(n) for n in COUNTABLE} - {"people"}

_BASE_VERBS = (
    "go|do|come|want|need|like|know|say|make|take|get|give|think|work|play|look|live|love|try|use|see|tell|ask|"
    "help|send|show|feel|keep|start|stop|talk|walk|run|eat|read|write|watch|learn|call|put|leave|meet|pay|buy|"
    "sell|speak|sit|stand|wait|open|close|follow|believe|remember|understand|create|add|remove|change|share|post"
)
# "he make it work", "let her go": these verbs after he/she are fine (the pronoun is an object there).
_OBJECT_TRIGGERS = {"make", "makes", "made", "let", "lets", "help", "helps", "helped", "watch", "watched", "see", "saw",
                    "hear", "heard", "have", "had", "want", "wants", "wanted", "need", "needs", "get", "got", "ask",
                    "asked", "tell", "told", "for", "to", "than", "like", "of", "with", "about", "at", "by", "from",
                    "and", "or", "but", "nor", "if"}

PAST_TO_BASE = {
    "went": "go", "came": "come", "saw": "see", "did": "do", "said": "say", "made": "make", "took": "take",
    "got": "get", "gave": "give", "knew": "know", "told": "tell", "found": "find", "thought": "think",
    "wrote": "write", "ate": "eat", "bought": "buy", "began": "begin", "forgot": "forget", "heard": "hear",
    "left": "leave", "met": "meet", "paid": "pay", "understood": "understand", "sent": "send", "spoke": "speak",
    "worked": "work", "played": "play", "needed": "need", "wanted": "want", "created": "create",
    "changed": "change", "updated": "update", "deleted": "delete", "removed": "remove", "added": "add",
    "called": "call", "checked": "check", "fixed": "fix", "used": "use", "opened": "open", "closed": "close",
    "started": "start", "stopped": "stop", "helped": "help", "posted": "post", "shared": "share", "asked": "ask",
    "tried": "try", "liked": "like", "watched": "watch", "clicked": "click", "downloaded": "download",
    "uploaded": "upload", "loaded": "load", "saved": "save", "showed": "show", "looked": "look",
    "waited": "wait", "happened": "happen", "received": "receive", "accepted": "accept", "rejected": "reject",
    "approved": "approve", "missed": "miss", "noticed": "notice", "followed": "follow", "finished": "finish",
    "installed": "install", "tested": "test", "edited": "edit", "worked": "work",
}
_STATIVE_ING = {"knowing": "know", "wanting": "want", "needing": "need", "liking": "like", "loving": "love",
                "understanding": "understand", "believing": "believe"}
_STATIVE_NOUNS = ("doubt|doubts|problem|problems|issue|issues|question|questions|idea|ideas|confusion|trouble|"
                  "difficulty|query|queries|concern|concerns|suggestion|suggestions|request|requests")
_TAIL_REQUEST = (r"(?:please\s+)?(?:tell\s+me|explain(?:\s+it)?(?:\s+to)?\s+me|let\s+me\s+know|show\s+me|help\s+me|"
                 r"suggest(?:\s+to)?\s+me|answer\s+me|reply\s+to\s+me)")
_QUESTION_WH = re.compile(
    r"^(?:what|where|when|why|who|whom|whose|which|how)\s+(?:is|are|was|were|do|does|did|can|could|will|would|"
    r"should|shall|may|might|have|has|had|about|many|much|long|often|far|old|come)\b", re.I)
# Each auxiliary only with the subjects that make it a question: "Do you ..." but never "Do it on yourself",
# "Do the work" or "Do this first" (those are commands).
_QUESTION_AUX = re.compile(
    r"^(?:do\s+(?:i|you|we|they)"
    r"|does\s+(?:he|she|it|this|that|the|my|your|any|anyone|someone|everyone)"
    r"|did\s+(?:i|you|we|they|he|she|it|this|that|the|my|your|any|anyone|someone|everyone)"
    r"|(?:can|could|will|would|should|shall|may|might)\s+(?:i|you|we|they|he|she|it|there|this|that|these|those|anyone|someone)"
    r"|(?:is|was)\s+(?:it|there|this|that|he|she|the|my|your|any|anyone|someone)"
    r"|(?:are|were)\s+(?:you|we|they|there|these|those|the|my|your|any)"
    r"|(?:have|has|had)\s+(?:you|we|they|he|she|it|anyone|someone)"
    r"|am\s+i)\b", re.I)
# Only this many words and no ";" / "then": a long run-on is not safely a single question.
MAX_QUESTION_WORDS = 16
# A plural is only added when the next word cannot be part of a compound ("two button mode", "admin ID").
_FOLLOW_OK = {
    "and", "or", "but", "to", "in", "on", "at", "for", "of", "with", "from", "so", "because", "that", "which", "who",
    "are", "is", "were", "was", "can", "will", "would", "should", "could", "have", "has", "had", "do", "does", "did",
    "i", "you", "we", "they", "he", "she", "it", "the", "a", "an", "my", "your", "his", "her", "our", "their",
    "also", "only", "too", "not", "no", "if", "when", "then", "than", "as", "by", "about", "per", "like", "more",
    "stop", "start", "came", "come", "show", "see", "need", "want", "get", "go", "look", "work", "run", "know",
}
_MORE_NOUNS = ("button|user|admin|file|option|feature|message|problem|question|idea|example|mistake|error|word|line|"
               "page|image|photo|member|channel|link|post|bot|app|account|screenshot|comment|student|customer|clip|"
               "scene|number|reel|tag|setting|command|section|topic")


def _sub(pattern: str, repl, text: str, flags: int = re.I) -> str:
    return re.sub(pattern, repl, text, flags=flags)


# -- word-level rules ---------------------------------------------------------------------------------

def _agreement(text: str) -> str:
    # she/he/it don't -> doesn't ; he have -> he has ; I are / he am ...
    text = _sub(r"(?<![\w'])(he|she|it)\s+don't\b", lambda m: f"{m.group(1)} doesn't", text)
    text = _sub(r"(?<![\w'])(he|she|it)\s+do\s+not\b", lambda m: f"{m.group(1)} does not", text)
    text = _sub(r"(?<![\w'])(he|she)\s+have\b(?!\s+been\b)", lambda m: f"{m.group(1)} has", text)
    text = _sub(r"(?<![\w'])(he|she|it)\s+(?:am|are)\b", lambda m: f"{m.group(1)} is", text)
    text = _sub(r"(?<![\w'])I\s+(?:is|are)\b", "I am", text, 0)
    text = _sub(r"(?<![\w'])(you|we|they)\s+(?:is|am)\b", lambda m: f"{m.group(1)} are", text)

    def verb(m: re.Match) -> str:
        before = re.findall(r"[\w']+", text[:m.start()].lower())[-1:] or [""]
        if before[0] in _OBJECT_TRIGGERS:
            return m.group(0)
        return f"{m.group(1)} {_third_person(m.group(2).lower())}"
    text = re.sub(rf"(?<![\w'])(he|she)\s+({_BASE_VERBS})\b(?!\s*(?:n't|not)\b)", verb, text, flags=re.I)

    # "this video don't have sound", "the file don't open"
    text = _sub(rf"\b(this|that|my|his|her|the|our|your|each|every)\s+({_NOUN_ALT})\s+don't\b",
                lambda m: f"{m.group(1)} {m.group(2)} doesn't", text)
    # "my friend are coming" / "the color are too dark" -> is ; "the users is" -> are
    text = _sub(rf"\b(my|his|her|our|your|the|this|that|each|every)\s+({_NOUN_ALT})\s+are\b",
                lambda m: f"{m.group(1)} {m.group(2)} is", text)
    text = _sub(rf"\b(these|those|many|all\s+the|the|my|our|your)\s+({'|'.join(sorted(_PLURAL_NOUNS, key=len, reverse=True))})\s+is\b",
                lambda m: f"{m.group(1)} {m.group(2)} are", text)
    return text


def _plurals(text: str) -> str:
    strong = r"many|few|several|multiple|various|numerous|these|those|both|" + _NUMBER_WORDS

    def make(m: re.Match) -> str:
        following = re.match(r"\s*([\w']+)", m.string[m.end():])
        if following and following.group(1).lower() not in _FOLLOW_OK:
            return m.group(0)   # "two button mode", "all admin ID": the noun is part of a compound
        return f"{m.group(1)}{_plural(m.group(2).lower())}"
    # "so many time", "two button", "these file"  (not "a two second delay": a number after "a/an/the" is an adjective)
    text = re.sub(rf"(?<![\w'])(?<!\ba )(?<!\ban )((?:{strong})\s+)({_NOUN_ALT})\b", make, text, flags=re.I)
    text = re.sub(rf"(?<![\w'])((?:many|few|several|multiple|various|numerous)\s+)({_TIME_ALT})\b", make, text, flags=re.I)
    # "all user", "all the file", "all other admin": only nouns that are countable in practice
    text = re.sub(rf"(?<![\w'])((?:all\s+(?:(?:the|my|our|your|their|these|those|other)\s+)?))({_NOUN_ALT})\b(?!['’-])",
                  make, text, flags=re.I)
    # "add more video" -> "more videos", but never "one more button", "any more option", "no more file"
    text = re.sub(rf"(?<![\w'])(?<!\bone )(?<!\bany )(?<!\bno )(?<!\ba )(?<!\ban )(?<!\bnot )(?<!\beven )(?<!\bmuch )"
                  rf"(?<!\bonce )(?<!\byet )(?<!\bwhat )(?<!\bhow )(more\s+)({_MORE_NOUNS})\b(?!['’-])",
                  make, text, flags=re.I)
    return text


def _verb_forms(text: str) -> str:
    # "more better" -> "better"; "most best" -> "best"
    text = _sub(r"\b(?:more)\s+(better|easier|faster|bigger|smaller|cheaper|larger|longer|shorter|higher|lower|"
                r"simpler|stronger|cleaner|nicer|worse)\b", r"\1", text)
    text = _sub(r"\bmost\s+(best|worst)\b", r"\1", text)
    # "didn't went" -> "didn't go"
    past = "|".join(sorted(PAST_TO_BASE, key=len, reverse=True))
    text = re.sub(rf"(?<![\w'])(didn't|did not|doesn't|does not|don't|do not|won't|will not|can't|cannot)\s+({past})\b",
                  lambda m: f"{m.group(1)} {PAST_TO_BASE[m.group(2).lower()]}", text, flags=re.I)
    # "I am having a doubt" -> "I have a doubt"; "I am knowing" -> "I know"
    text = _sub(rf"(?<![\w'])(I|you|we|they)\s+(am|are)\s+having\s+((?:a|an|some|any|the|many|few|no)\s+)?({_STATIVE_NOUNS})\b",
                lambda m: f"{m.group(1)} have {m.group(3) or ''}{m.group(4)}", text)
    text = _sub(r"(?<![\w'])(I|you|we|they)\s+(?:am|are)\s+(knowing|wanting|needing|liking|loving|understanding|believing)\b",
                lambda m: f"{m.group(1)} {_STATIVE_ING[m.group(2).lower()]}", text)
    text = _sub(r"(?<![\w'])I\s+am\s+(?:not\s+)?agree\b", lambda m: "I do not agree" if " not " in m.group(0).lower() else "I agree", text)
    # "I want create" -> "I want to create"
    text = re.sub(rf"(?<![\w'])(want|wants|wanted|need|needs|needed|plan|plans|planned|decide|decided|wish|wished|"
                  rf"hope|hoped|prefer|preferred|try|tries|tried)\s+({_BASE_VERBS}|update|improve|test|install|join|"
                  rf"record|publish|launch|design|develop|find|set)\b",
                  lambda m: f"{m.group(1)} to {m.group(2)}", text, flags=re.I)
    text = _sub(r"\bcan\s+able\s+to\b", "can", text)
    return text


def _phrases(text: str) -> str:
    # Phrases Indian English adds an extra word to, or builds with the wrong preposition.
    for pattern, repl in (
        (r"\bsame\s+like\b", "same as"),
        (r"\bdiscuss\s+about\b", "discuss"),
        (r"\b(return|revert|reply|repeat|combine|mention)\s+(?:back|again|together|about)\b", r"\1"),
        (r"\b(explain|describe|suggest|propose|recommend)\s+me\b", r"\1 to me"),
        (r"\b(doubt|doubts|confusion)\s+in\b", r"\1 about"),
        (r"\bby\s+(?:foot|walk)\b", "on foot"),
        (r"\bemphasize\s+on\b", "emphasize"),
        (r"\bcope\s+up\s+with\b", "cope with"),
        (r"\bmore\s+and\s+more\s+better\b", "better and better"),
    ):
        text = _sub(pattern, repl, text)
    # "so look more professional" -> "so it looks more professional"
    text = _sub(r"(?<![\w'])(so(?:\s+that)?)\s+(look|seem|feel|sound)s?\b(?!\s+(?:at|here|there|out|up|into|for|around|over|back|like)\b)",
                lambda m: f"{m.group(1)} it {m.group(2).lower()}s", text)
    # "the file what I sent" / "a bot who can send": relative pronoun that does not fit
    text = _sub(r"\b((?:the|this|that|these|those|my|your|our|his|her|their|a|an|any|every|all)\s+\w+)\s+what\s+"
                r"(?=(?:I|you|we|he|she|they|it|someone|somebody|people|everyone)\b)", r"\1 that ", text)
    text = _sub(r"\b(bot|app|software|tool|button|website|system|video|file|code|feature|program|script|model|server|"
                r"channel|group|page|post|message|function)\s+who\b", r"\1 that", text)
    return text


# -- sentence-level rules ------------------------------------------------------------------------------

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?।])(\s+)")


def _is_question(sentence: str) -> bool:
    body = sentence.strip()
    return bool(_QUESTION_WH.match(body) or _QUESTION_AUX.match(body))


def _sentence(sentence: str) -> str:
    stripped = sentence.rstrip()
    if not stripped or stripped[-1] in "?!:;,":
        return sentence
    core = stripped[:-1] if stripped[-1] in ".।" else stripped
    # "what is the problem in this video tell me" -> "What is the problem in this video? Tell me."
    tail = re.search(rf"\s+({_TAIL_REQUEST})$", core, re.I)
    if tail and len(core[:tail.start()].split()) >= 4:
        head = core[:tail.start()]
        mark = "?" if _is_question(head) else "."
        return f"{head}{mark} {tail.group(1)[:1].upper() + tail.group(1)[1:]}."
    if (_is_question(core) and len(core.split()) <= MAX_QUESTION_WORDS and ";" not in core
            and not re.search(r"\bthen\b", core, re.I)):
        return core + "?"
    return sentence


def _sentences(text: str) -> str:
    parts = _SENTENCE_SPLIT.split(text)
    # A part holding a line break is a list item or a heading ("...mic\n2."): leave it exactly as it is.
    return "".join(p if i % 2 or "\n" in p else _sentence(p) for i, p in enumerate(parts))


def fix(text: str) -> str:
    """Apply every grammar rule to the Latin-script text; returns it unchanged when nothing matches."""
    if not text or not re.search(r"[A-Za-z]", text):
        return text
    out = text
    for step in (_phrases, _verb_forms, _agreement, _plurals, _sentences):
        out = step(out)
    return out
