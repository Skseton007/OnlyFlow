"""Self-learning dictionary (Wispr Flow style): the corrections the user makes by hand are remembered.

Every entry of settings["replacements"] is {"heard": ..., "written": ...}. An entry the app learned also has
  "counts": {replacement: how many times it was chosen}   and   "last": {replacement: when it was chosen last}
and "written" is always the replacement chosen MOST often; on a tie the most recent choice wins, so a newer
replacement takes over only when its count goes higher (or equal and newer).

Matching works on whole words, ignores capital letters in what was heard, writes the replacement exactly as it was
saved (capitals and punctuation), and the longest phrase wins when two rules overlap. Replacements are literal:
nothing here knows about languages, like Wispr Flow.
"""

import re
import time
from difflib import SequenceMatcher

MAX_WORDS = 4            # a correction longer than this is a rewrite, not a corrected word or phrase
MAX_CHANGES = 6          # more separate changes than this = the user rewrote the text: learn nothing
EDGE = ".,;:!?…\"“”"
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
_seq = [0]


def key_of(phrase: str) -> str:
    """The comparable form of a phrase: its words, lower-case, single spaces, no punctuation."""
    return " ".join(w.lower() for w in _WORD.findall(phrase))


def diff_pairs(pasted: str, edited: str) -> list[tuple[str, str]]:
    """(heard, written) for every small replacement the user made when turning `pasted` into `edited`.

    Words are compared without punctuation and capitals, but "written" keeps the exact capitals and punctuation the
    user typed. Pure insertions and deletions are not corrections of a word, so they are ignored; so is a pure
    punctuation change. When the user rewrote the text (too many or too long changes) nothing is learned."""
    a, b = pasted.split(), edited.split()
    ka, kb = [key_of(w) for w in a], [key_of(w) for w in b]
    matcher = SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes()
    ops = [op for op in matcher if op[0] != "equal"]
    changes = [op for op in ops if op[0] == "replace"]
    # same word, different capitals ("ibrahim" -> "Ibrahim"): the words match, so it is found here
    cases = [(a[i].strip(EDGE), b[j].strip(EDGE)) for tag, i1, i2, j1, j2 in matcher if tag == "equal"
             for i, j in zip(range(i1, i2), range(j1, j2)) if a[i].strip(EDGE) != b[j].strip(EDGE)]
    if (not changes and not cases) or len(ops) + len(cases) > MAX_CHANGES:
        return []
    # only a change of capitals counts here; "all" -> "(all" is a bracket typed next to the word, not a new spelling
    pairs = [(h, w) for h, w in cases if key_of(h) and key_of(w) and h.lower() == w.lower()]
    for _tag, i1, i2, j1, j2 in changes:
        old_words, new_words = a[i1:i2], b[j1:j2]
        if not (1 <= len(old_words) <= MAX_WORDS and 1 <= len(new_words) <= MAX_WORDS):
            return []                                   # a longer change = a rewrite
        # the sentence punctuation around the words belongs to the sentence, not to the word that was fixed
        heard = " ".join(old_words).strip(EDGE)
        written = " ".join(new_words).strip(EDGE)
        if not key_of(heard) or not key_of(written):
            continue                                    # only symbols: not a word
        if re.sub(r"[\W_]", "", heard) == re.sub(r"[\W_]", "", written):
            continue                                    # nothing but a punctuation change
        if re.search(r"[.!?][A-Z]", written) and not re.search(r"[.!?][A-Z]", heard):
            continue                                    # "here" -> "here.What": a new sentence typed on, not a word
        pairs.append((heard, written))
    return pairs


def winner(item: dict) -> str:
    """The replacement chosen most often; on a tie the one chosen most recently."""
    counts = item.get("counts") or {}
    if not counts:
        return item.get("written", "")
    last = item.get("last") or {}
    return max(counts, key=lambda w: (counts[w], last.get(w, 0)))


def record(replacements: list[dict], heard: str, written: str) -> dict:
    """Count one choice of `written` for `heard`; the list is changed in place. Returns the entry."""
    k = key_of(heard)
    _seq[0] = max(_seq[0], int(time.time() * 1000)) + 1
    item = next((r for r in replacements if key_of(r.get("heard", "")) == k), None)
    if item is None:
        item = {"heard": heard.strip(), "written": written, "counts": {}, "last": {}}
        replacements.append(item)
    elif "counts" not in item:
        # an entry typed in by hand counts as one choice, so a correction can overtake it only on a tie or more
        item["counts"] = {item.get("written", ""): 1} if item.get("written") else {}
        item["last"] = {item.get("written", ""): _seq[0] - 1}
    item["counts"][written] = item["counts"].get(written, 0) + 1
    item["last"][written] = _seq[0]
    item["written"] = winner(item)
    return item


def learn(replacements: list[dict], pasted: str, edited: str) -> list[tuple[str, str]]:
    """Learn from one edit: returns the (heard, written) pairs that were counted."""
    done = []
    for heard, written in diff_pairs(pasted, edited):
        record(replacements, heard, written)
        done.append((heard, written))
    return done


def is_learned(item: dict) -> bool:
    return bool(item.get("counts"))


def resolve(replacements: list[dict], only_learned: bool = False) -> dict[str, str]:
    """One final answer per heard phrase: {key_of(heard): what to write}, following the whole dictionary.

    - Chains are followed to the end: "taste -> teste" + "teste -> test" writes "test" for "taste".
    - When the user reversed a rule ("can -> cama", later "cama -> can") the newer rule wins and the older one that
      would close the loop is dropped, so "can" stays "can" and "cama" becomes "can".
    - A rule typed in the Dictionary beats a learned one for the same words; among typed rules the lower one in the
      list (added later) wins; among learned ones the most recent choice wins.
    """
    best: dict[str, tuple[tuple, str]] = {}
    for pos, r in enumerate(replacements):
        learned = is_learned(r)
        if only_learned and not learned:
            continue
        k = key_of(r.get("heard", ""))
        w = (winner(r) if learned else r.get("written", "")).strip()
        if not k or not w:
            continue
        rank = (0, (r.get("last") or {}).get(w, 0), pos) if learned else (1, pos, 0)
        if k not in best or rank > best[k][0]:
            best[k] = (rank, w)
    nxt: dict[str, str] = {}          # key -> key of what it is written as (rules that change words)
    written: dict[str, str] = {}
    for k, (_rank, w) in sorted(best.items(), key=lambda kv: kv[1][0], reverse=True):
        t = key_of(w)
        if t and t != k:
            seen, cur = set(), t
            while cur in nxt and cur not in seen:     # would this rule close a loop with newer rules?
                seen.add(cur)
                cur = nxt[cur]
            if cur == k:
                continue                              # yes: an older rule the user has since reversed
            nxt[k] = t
        written[k] = w
    table = {}
    for k in written:
        cur, out, seen = k, written[k], {k}
        while cur in nxt and nxt[cur] not in seen:
            cur = nxt[cur]
            seen.add(cur)
            if cur in written:        # a rule further down the chain (or a capitals-only rule at its end) decides
                out = written[cur]
        table[k] = out
    return table


_SENTENCE_START = re.compile(r"(?:^|[.!?\n]['\"”’)]*\s*)$")


def apply(text: str, replacements: list[dict], only_learned: bool = False) -> str:
    """Whole-word, case-insensitive, literal replacements in ONE pass (what was written is never replaced again);
    the longest phrase wins where two rules overlap. See resolve() for chains and reversed rules."""
    table = resolve(replacements, only_learned)
    if not table:
        return text
    phrases = sorted(table, key=lambda p: (-len(p.split()), -len(p)))
    pattern = re.compile(r"(?<![\w'’])(?:" + "|".join(r"[\s,.\-]+".join(re.escape(w) for w in p.split())
                                                      for p in phrases) + r")(?![\w'’])", re.I | re.UNICODE)

    def repl(m: re.Match) -> str:
        out = table[key_of(m.group(0))]
        # a word fixed to small letters still starts a sentence with a capital ("The" -> "the" mid-sentence only)
        if out[:1].islower() and m.group(0)[:1].isupper() and _SENTENCE_START.search(text, 0, m.start()):
            out = out[0].upper() + out[1:]
        return out

    return pattern.sub(repl, text)


def protected_words(replacements: list[dict]) -> list[str]:
    """The words the user chose (typed or learned): the tone step must not change their capitals."""
    return list(dict.fromkeys(resolve(replacements).values()))
