"""Measure a local correction model on the acceptance cases (needs the GPU models).

Usage: .venv\\Scripts\\python.exe scripts\\eval_correction.py models\\llm-gemma-3-1b-it [more model dirs...]
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

import onlyflow.stt  # noqa: F401,E402  registers the CUDA DLLs
from onlyflow.config import DEFAULTS
from onlyflow.cleanup import prepare
from onlyflow.correction import Corrector

# (language, raw, expected or None when only "don't break it" matters)
CASES = [
    # Taken from this user's real dictations (none of these are in the prompt's examples)
    ("en", "hi how are you yeah I tell something like hi hi hi hello yeah so many time like this type of problem came "
           "so many yeah so many time I this problem yeah I try so many time still I can't fix this yeah it's "
           "problematic so many time I try", None),
    ("en", "it's still the same problem it not make sure the filler word", None),
    ("en", "if I say something like i am saying one to three no no no i am saying two to three but the one to three "
           "also they capture and two to three also capture", None),
    ("en", "First, create a full detailed prompt, whatever I say, then create.", "First, create a full detailed prompt, whatever I say, then create."),
    # Same speaking style, new content
    ("en", "um so the price is like five hundred no no six hundred rupees you know", "The price is six hundred rupees."),
    ("en", "can you can you send me the the file by by tomorrow", "Can you send me the file by tomorrow?"),
    ("en", "I'll call you at five uh actually make it six", "I'll call you at six."),
    ("en", "basically I want to like create an app that you know helps people learn English",
     "I want to create an app that helps people learn English."),
    ("en", "the meeting is on monday sorry tuesday at ten", "The meeting is on Tuesday at ten."),
    ("en", "yeah so I was thinking we should we should launch next week yeah next week", "I was thinking we should launch next week."),
    ("en", "she don't know how to make this video", "She doesn't know how to make this video."),
    ("en", "No, no, don't delete the file.", None),
    ("en", "what is the capital of france", "What is the capital of France?"),
    ("hi", "yaar matlab main kal aaunga nahi nahi parso aaunga", "Yaar, main parso aaunga."),
    ("bn", "আমি আমি কাল অফিসে যাব না না পরশু যাব", "আমি পরশু অফিসে যাব।"),
    ("hi", "मुझे मुझे एक app बनाना है नहीं मतलब website बनानी है", "मुझे एक website बनानी है।"),
]


def norm(s: str) -> str:
    return " ".join(s.lower().replace(",", "").replace(".", "").replace("।", "").split())


def run(model_dir: str) -> None:
    c = Corrector(model_dir)
    t0 = time.perf_counter()
    c.load()
    print(f"\n===== {Path(model_dir).name}  (load {time.perf_counter() - t0:.1f}s, {c.error or 'ok'})")
    exact = rejected = 0
    times = []
    for lang, raw, expected in CASES:
        pre = prepare(raw, DEFAULTS)
        r = c.correct(pre, lang)
        times.append(r.seconds)
        ok = expected is not None and norm(r.text) == norm(expected)
        exact += ok
        rejected += not r.accepted
        mark = "OK " if ok else ("REJ" if not r.accepted else ("-- " if expected is None else "DIF"))
        print(f"{mark} {r.seconds:4.2f}s [{lang}] {raw}\n          -> {r.text}" + (f"   ({r.reason})" if r.reason else ""))
    scored = sum(1 for *_, e in CASES if e is not None)
    print(f"exact match {exact}/{scored}, rejected {rejected}/{len(CASES)}, "
          f"median {sorted(times)[len(times) // 2]:.2f}s, max {max(times):.2f}s")


if __name__ == "__main__":
    for d in sys.argv[1:]:
        run(d)
