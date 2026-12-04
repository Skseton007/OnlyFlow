"""Download the speech models from Hugging Face into models/.

    .venv\\Scripts\\python.exe scripts\\download_models.py            the one needed for Local mode and recordings
    .venv\\Scripts\\python.exe scripts\\download_models.py --all      every model OnlyFlow can use
    .venv\\Scripts\\python.exe scripts\\download_models.py --list     show them without downloading

In API mode with a Groq key, dictation needs none of these.
"""

import argparse
from pathlib import Path

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"

# folder, Hugging Face repository, size, needed by default, what it does, license
MODELS = (
    ("whisper-large-v3-turbo", "dropbox-dash/faster-whisper-large-v3-turbo", "1.6 GB", True,
     "speech to text (every language)", "MIT"),
    ("whisper-small", "Systran/faster-whisper-small", "0.5 GB", False, "faster speech to text on the CPU", "MIT"),
    ("bn-sayedshaun-medium", "SayedShaun/bengali-whisper-medium-ct2", "0.7 GB", False, "better Bengali", "Apache-2.0"),
    ("lid-voxlingua107", "speechbrain/lang-id-voxlingua107-ecapa", "0.1 GB", False,
     "tells Bengali, Hindi and others apart", "Apache-2.0"),
    ("llm-qwen3-0.6b", "jncraton/Qwen3-0.6B-ct2-int8", "0.6 GB", False, "AI polish on this PC (Local mode)",
     "Apache-2.0"),
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Download OnlyFlow's speech models.")
    parser.add_argument("--all", action="store_true", help="every model, not only the required one")
    parser.add_argument("--list", action="store_true", help="show the models and exit")
    args = parser.parse_args()

    wanted = [m for m in MODELS if args.all or args.list or m[3]]
    for folder, repo, size, required, what, license_name in wanted:
        have = (MODELS_DIR / folder).is_dir() and any((MODELS_DIR / folder).iterdir())
        print(f"{folder:24} {size:>7}  {'required' if required else 'optional'}  {license_name:10} {what}"
              f"{'  [already there]' if have else ''}")
    if args.list:
        return 0

    from huggingface_hub import snapshot_download

    for folder, repo, size, *_rest in wanted:
        print(f"\nDownloading {repo} ({size}) into models/{folder} ...")
        snapshot_download(repo, local_dir=str(MODELS_DIR / folder))
    print("\nDone. Start OnlyFlow with OnlyFlow.bat")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
