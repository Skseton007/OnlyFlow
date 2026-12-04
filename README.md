# OnlyFlow

**Hold a key, speak, release. Your words are typed wherever your cursor is.**

OnlyFlow is a free, open-source voice typing app for Windows. It works in any app you can type in: WhatsApp,
Gmail, Word, your browser, a code editor, an AI chat. It cleans up what you said (fillers, repeats, grammar,
punctuation), understands English, Hinglish, Hindi, Bengali and more, and can also record a class or a call and
write the summary.

You choose where the work happens: **on your own PC** with open models, or **online** with your own API key.

![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Platform: Windows 10 and 11](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-blue)
![Python 3.11](https://img.shields.io/badge/python-3.11-blue)

![OnlyFlow home screen](docs/images/home.png)

> Looking for the phone version? [OnlyFlow for Android](https://github.com/Skseton007/onlyflow-mobile)

---

## Contents

- [What you can do](#what-you-can-do)
- [How it works](#how-it-works)
- [What you need](#what-you-need)
- [Install](#install)
- [Your first dictation](#your-first-dictation)
- [Shortcuts](#shortcuts)
- [Things you can say](#things-you-can-say)
- [The screens](#the-screens)
- [API mode and Local mode](#api-mode-and-local-mode)
- [Privacy: what is read, stored and sent](#privacy-what-is-read-stored-and-sent)
- [Languages](#languages)
- [How your text is cleaned up](#how-your-text-is-cleaned-up)
- [Recording classes and calls](#recording-classes-and-calls)
- [Use it from Claude Code (MCP)](#use-it-from-claude-code-mcp)
- [Troubleshooting](#troubleshooting)
- [For developers](#for-developers)
- [Known limits](#known-limits)
- [Credits and licenses](#credits-and-licenses)

---

## What you can do

| Feature | What it means |
| --- | --- |
| **Type by voice anywhere** | Hold a key, speak, release. The text is pasted at the cursor, replacing any selected text |
| **Hands-free** | Double-tap the key to talk as long as you like, tap again to stop |
| **Automatic cleanup** | Removes "um" and repeats, understands "scratch that", fixes common grammar, adds punctuation |
| **Lists and paragraphs** | Spoken lists become real lists; long dictations are split into paragraphs |
| **Voice commands** | "write an email to …", "give it with bullet points", "write a detailed prompt for this", "summarize this" |
| **Tone per app** | Formal, casual, very casual or excited for personal messages, work messages, email and other apps |
| **Your dictionary** | Names and jargon spelled your way. It also learns from words you fix by hand |
| **Snippets** | Say a short cue, get a long text (your email, address, sign-off) |
| **Recordings** | Record laptop sound and/or your microphone; get a summary, clean text and full transcript |
| **Insights** | Speaking speed, total words, streak calendar, the apps you dictate into |
| **Stays out of the way** | Lives in the tray, can start with Windows, uses no GPU in API mode or while idle |

![Insights screen](docs/images/insights.png)

While you speak, a small pill at the bottom of the screen shows what is happening (listening, working, done, or
a short message):

![The recording pill](docs/images/pill.png)

## How it works

```mermaid
flowchart LR
    A[Hold the key] --> B[Microphone]
    B --> C{Mode}
    C -->|API| D[Groq Whisper<br/>online]
    C -->|Local| E[faster-whisper<br/>on your PC]
    D --> F[Rules: fillers, repeats,<br/>grammar, lists]
    E --> F
    F --> G[Optional AI: your API key<br/>or a small local model]
    G --> H[Your dictionary,<br/>snippets and tone]
    H --> I[Pasted at your cursor]
```

## What you need

| | |
| --- | --- |
| **System** | Windows 10 or 11, 64-bit |
| **Python** | 3.11 |
| **Microphone** | Any. A real microphone works better than a virtual "noise removal" one |
| **For API mode** | A free or paid API key. For online voice-to-text it must be a [Groq](https://console.groq.com/keys) key |
| **For Local mode** | About 1.6 GB (minimum) to 3.5 GB (all models) of disk, plus the Python packages (several GB) |
| **GPU (optional)** | An NVIDIA GPU makes Local mode much faster. Without one the CPU is used |

OnlyFlow is developed on a Windows 11 laptop with an NVIDIA RTX 4050 (6 GB). It is **not** available for macOS or
Linux.

## Install

Open **PowerShell** and run these one at a time. You need [Git](https://git-scm.com/download/win) and
[Python 3.11](https://www.python.org/downloads/release/python-3119/).

**1. Get the code**

```powershell
git clone https://github.com/Skseton007/OnlyFlow.git
```

```powershell
cd OnlyFlow
```

**2. Create its own Python environment and install the packages**

```powershell
py -3.11 -m venv .venv
```

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**3. Only if you have an NVIDIA GPU**

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-gpu.txt
```

**4. Download the speech model** (needed for Local mode and for recordings; skip it if you will only dictate with a
Groq key)

```powershell
.venv\Scripts\python.exe scripts\download_models.py --all
```

Without `--all` you get only the required model (1.6 GB), which is enough for dictation without a key and for
recordings. The **Local** button also needs the AI polish model, so use `--all` if you want it.

| Folder in `models/` | Hugging Face repository | Size | License | Used for |
| --- | --- | --- | --- | --- |
| `whisper-large-v3-turbo` (required) | [dropbox-dash/faster-whisper-large-v3-turbo](https://huggingface.co/dropbox-dash/faster-whisper-large-v3-turbo) | 1.6 GB | MIT | Speech to text |
| `whisper-small` | [Systran/faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small) | 0.5 GB | MIT | Faster on the CPU |
| `bn-sayedshaun-medium` | [SayedShaun/bengali-whisper-medium-ct2](https://huggingface.co/SayedShaun/bengali-whisper-medium-ct2) | 0.7 GB | Apache-2.0 | Bengali |
| `lid-voxlingua107` | [speechbrain/lang-id-voxlingua107-ecapa](https://huggingface.co/speechbrain/lang-id-voxlingua107-ecapa) | 0.1 GB | Apache-2.0 | Telling languages apart |
| `llm-qwen3-0.6b` | [jncraton/Qwen3-0.6B-ct2-int8](https://huggingface.co/jncraton/Qwen3-0.6B-ct2-int8) | 0.6 GB | Apache-2.0 | AI polish on your PC |

**5. Start it**

Double-click **`OnlyFlow.bat`**. OnlyFlow opens its window and puts an icon in the system tray (next to the
clock). Closing the window does not quit it; use the tray icon → **Quit OnlyFlow**.

If you skipped step 4, the status box may say a speech model was not found until you add a Groq key.

**6. Add your API key (for API mode)**

**Settings → API keys → Add an API key** → choose the provider → paste the key → **Test**.
Providers: Groq, xAI, OpenRouter, OpenAI, Google Gemini, Anthropic, or any OpenAI-compatible address. You can add
up to 30 keys; if one fails, the next takes over.

**7. Optional: start with Windows**

**Settings → System → Start with Windows, in the background.**

To also restart OnlyFlow by itself if it ever closes, install the keep-alive task (it checks every 3 minutes and
does nothing while OnlyFlow runs):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-keepalive.ps1
```

Remove it with `Unregister-ScheduledTask -TaskName "OnlyFlow keep-alive"`.

**Updating** to a newer version: `git pull`, then step 2's install command again.

**Uninstalling:** quit from the tray, switch off "Start with Windows", remove the keep-alive task if you installed
it, then delete the folder, `%APPDATA%\OnlyFlow` and the `OnlyFlow-settings-backup` folder next to the program.

## Your first dictation

1. Click in any text box.
2. Hold **Tab** and speak.
3. Release. Your words appear.

A quick tap of Tab still types a normal Tab. Press **Esc** while holding to cancel. One dictation can be up to
5 minutes.

The full user guide is in [docs/HOW-TO-USE.md](docs/HOW-TO-USE.md), and inside the app under **Help**.

## Shortcuts

| What | Default keys |
| --- | --- |
| Dictate | Hold **Tab** |
| Hands-free | Double-tap **Tab**, tap again to stop |
| Paste the last dictation | **Tab + Q** |
| Open OnlyFlow | **Tab + Caps Lock + Q** |
| Start or stop a recording | **Tab + R** |
| Cancel | **Esc** |

Change them in **Settings → General → Shortcuts**. You can use another key (such as F8 or the backtick key) or
modifiers (such as Alt, or Ctrl + Win), and have more than one dictation shortcut. Alt+Tab, Shift+Tab and Ctrl+Tab
keep working.

The tray icon menu also has: paste the last dictation (final, without AI cleanup, or exactly as heard), pause the
shortcuts, switch GPU/CPU, and quit.

## Things you can say

| Say | What happens |
| --- | --- |
| "new line", "new paragraph" | Breaks the line |
| "scratch that" | Removes the sentence before it |
| "forget everything", "start over" | Drops everything said before |
| "first … second …", "bullet point …" | Makes a list |
| "start bold … stop bold" | Bold in apps that support it |
| "summarize this" | A summary of what you said |
| "give it with bullet points" | Bullet points |
| "write a detailed prompt for this", "prompt banao" | A structured prompt |
| "write an email to Priya about …", "email likho" | Subject, greeting, body, closing |
| "call to action: …" | Headline, supporting line, button text and alternatives |

A command counts only when it is said as an instruction, at the start or the end. "I'll send it in an email" is
typed as normal text. You can switch each command off, and add your own, in **Settings → Voice commands**.

## The screens

| Screen | What it is for |
| --- | --- |
| **Home** | Your dictations by day, with search. Point at one to copy it, copy the original, or delete it |
| **Insights** | Words per minute, total words, streak calendar, apps you use most |
| **Dictionary** | Words to spell your way, replacements, Hinglish spellings |
| **Snippets** | Cue → full text |
| **Style** | Tone per kind of app, and the cleanup switches |
| **Recordings** | Start and stop recordings, read the results |
| **Help** | How to use OnlyFlow, with your own shortcuts |
| **Settings** | General, Voice commands, Recorder, API keys, System, MCP |

The box at the bottom left shows the status, with **Stop** (dictation off, GPU free), **Restart**, and the
**API | Local** switch.

![Style screen](docs/images/style.png)

![Settings window](docs/images/settings.png)

## API mode and Local mode

| | API (normal once you add a key) | Local |
| --- | --- | --- |
| Voice to text | Groq `whisper-large-v3-turbo` | Whisper on your PC |
| Text cleanup and summaries | Your API key's provider | Rules, plus an optional 0.6 B model on your PC |
| Needs | A key and internet | The downloaded models |
| GPU | Not used | Used if you have an NVIDIA GPU |

- Every start is on **API**. Click **Local** to keep everything on your PC until you click API again.
- Local mode needs **Style → Auto cleanup → AI polish (local)** to be switched on and its model downloaded.
- With no key, or no internet, OnlyFlow uses the models on your PC by itself.
- With a key from a provider other than Groq, your voice is transcribed on your PC and only the text is sent.
- Providers have their own prices, free limits and data rules. Check them before you add a key.

## Privacy: what is read, stored and sent

A voice typing app sees a lot, so here is all of it.

**What it reads**

- **Your keyboard:** it uses a Windows keyboard hook to notice your shortcuts. It does not store or send what you
  type.
- **Your microphone:** only while you hold the key (or in hands-free or recording mode). To start instantly, one
  microphone stream is kept ready but not started; switch off **Keep the microphone ready** if you prefer.
- **The name of the app in front**, to choose the tone and to show it in your history.
- **The text box you dictated into**, for up to 2 minutes, to learn words you correct (never password boxes).
  Switch it off in **Dictionary → Replacements → Learn from my corrections**.
- **The clipboard:** text is pasted with it, your previous clipboard is put back, and dictations are kept out of
  Windows clipboard history.

**What it stores, on your PC only**

| Where | What |
| --- | --- |
| `%APPDATA%\OnlyFlow\settings.json` | Settings. API keys are encrypted with Windows (DPAPI) |
| `%APPDATA%\OnlyFlow\history.db` | Your dictation history (delete in **Settings → System**) |
| `%APPDATA%\OnlyFlow\recordings\` | Audio of your **last 10 dictations, on by default** (switch off: **Settings → System → Keep my last 10 recordings**) |
| `%APPDATA%\OnlyFlow\recordings.db` | Recording mode: transcripts and summaries |
| `%APPDATA%\OnlyFlow\*.log` | Technical logs: timings, app names and errors. They are not meant to hold your words |
| `%APPDATA%\OnlyFlow\backups\` and `OnlyFlow-settings-backup\` next to the program | Copies of your settings |

**What goes online**

- **Nothing**, if you have added no API key.
- In **API mode**: your text goes to your key's provider (including the text of a recording, to summarize it),
  and with a Groq key **your dictation audio goes to Groq**.
- While keys are set, OnlyFlow also checks that the key's server can be reached, keeps the connection warm with a
  request for the model list (no cost), and checks each key once at start.
- Downloading models contacts Hugging Face, only when you run the download script.
- There is no account, no analytics and no server of ours.

## Languages

Choose the languages you speak in **Settings → General → My languages**, and the **Output language** (what gets
written):

- **Hinglish** (default): Hindi in Roman letters with English kept as it is
- English, Bengali, Hindi (Devanagari), Urdu, Spanish, French, German, Arabic
- "Same as I speak": no conversion

Without an API key, Hindi and Bengali can be written in Roman letters but nothing else is translated. In Local
mode, Whisper picks the language of each dictation, a separate language-ID model helps when it is unsure, and
Bengali uses a model trained on Bengali.

The rule-based cleanup is written mainly for English and Hinglish.

## How your text is cleaned up

1. **Rules** (instant, no AI): fillers, repeats, restarted sentences, "scratch that", self-corrections
   ("five no no six" → "six"), spoken line breaks, lists, common grammar slips.
2. **Voice command**, if you gave one: builds the prompt, email or list from your words.
3. **Optional AI:** your API provider, or the local model. Its answer is thrown away if it changes your meaning too
   much, translates when it should not, or adds things you did not say.
4. **Your rules last:** dictionary, replacements, snippets and the tone for that app.

The raw transcript is kept: **Home → Original**, or the tray menu.

The local model's instructions are in [docs/cleanup-prompt.md](docs/cleanup-prompt.md); edit and restart.

## Recording classes and calls

Open **Recordings**, choose laptop sound, your microphone, or both, and press **Start recording**. The audio is
transcribed on your PC piece by piece (so you need the downloaded model), and when you stop you get a bullet-point
summary, clean text, a list of fixes and the full transcript, which you can save as a file. The summary is written
by your API provider if you use one.

**Recording other people:** the law in many places requires their consent. Tell them first.

## Use it from Claude Code (MCP)

`onlyflow_mcp.py` is a small read-only [MCP](https://modelcontextprotocol.io) server. It lets an AI tool list,
search and read your recordings and search your dictations. Connect it from **Settings → MCP**, or:

```powershell
claude mcp add onlyflow --scope user -- "C:\path\to\OnlyFlow\.venv\Scripts\python.exe" "C:\path\to\OnlyFlow\onlyflow_mcp.py"
```

Whatever the AI tool reads this way is handled under that tool's own data rules.

## Troubleshooting

| Problem | Try |
| --- | --- |
| Nothing happens when you hold the key | Look at the status box. If it says **Stopped**, press **Restart** |
| Does not work in one app | Windows does not let a normal app hear keys in apps running as Administrator |
| Words wrong or cut off | **Settings → General → Microphone**: pick your real microphone |
| Windows shows the mic in use while idle | Switch off **Keep the microphone ready** |
| "Speech model not found" | Run `scripts\download_models.py`, or add a Groq key |
| Local mode is slow | Install `requirements-gpu.txt`; on battery some laptops switch the GPU off |
| First dictation is slow in Local mode | The models are loading. **Settings → System** sets how long they stay loaded |
| A word is always wrong | **Dictionary → Replacements** |
| The window freezes | `onlyflow.log` notes "The window has not responded" with the place; please open an issue |

Logs are in `%APPDATA%\OnlyFlow` (**Settings → System → Open folder**). When you report a problem, look through a
log before you attach it.

## For developers

**Stack:** Python 3.11, PySide6 (Qt), faster-whisper / CTranslate2, SpeechBrain, Win32 through ctypes.

**Run the tests**

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -t .
```

**Design choices worth knowing**

- The speech models run in a **separate process** (`engine.py`) that exists only while needed, so an NVIDIA laptop
  GPU can power off.
- The keyboard hook, the window and the microphone are kept apart so that the dictation key reacts at once.
- Slow work (loading, network, resampling, opening devices) stays off the window's thread.
- Settings are written safely and backed up, because losing them is the worst mistake.

**Where things are**

| File | What it does |
| --- | --- |
| `run.pyw`, `OnlyFlow.bat` | Start the app |
| `onlyflow/__main__.py` | Start-up: tray, pill, window, hook |
| `onlyflow/controller.py` | Key held → record → transcribe → clean → paste |
| `onlyflow/hotkey.py` | Keyboard hook and shortcuts |
| `onlyflow/audio.py`, `micstate.py` | Microphone |
| `onlyflow/stt.py`, `engine.py` | Speech to text on this PC, in its own process |
| `onlyflow/cloudstt.py`, `llm.py`, `netstate.py` | Online speech to text, API keys, internet check |
| `onlyflow/cleanup.py`, `grammar.py`, `selfcorrect.py`, `structure.py`, `guard.py` | Rule-based cleanup |
| `onlyflow/hinglish.py`, `hinglishfix.py`, `translit.py` | Hindi and Hinglish |
| `onlyflow/compose.py`, `textai.py`, `correction.py` | Voice commands, output language, AI cleanup |
| `onlyflow/paste.py`, `richtext.py`, `appcontext.py`, `textfocus.py` | Typing into other apps |
| `onlyflow/learn.py`, `learnwatch.py` | Learning your corrections |
| `onlyflow/recsession.py`, `recstore.py` | Recording mode |
| `onlyflow/hub.py`, `home_ui.py`, `insights_ui.py`, `library_ui.py`, `help_ui.py` | Main window and pages |
| `onlyflow/settings_ui.py`, `rec_ui.py`, `shortcuts_ui.py`, `pill.py`, `widgets.py`, `theme.py` | Settings, dialogs, pill, shared controls |
| `onlyflow/config.py`, `vault.py`, `history.py` | Settings, backups, history |
| `onlyflow/power.py`, `priority.py`, `stallwatch.py`, `startup.py`, `sandbox.py`, `winapi.py` | Windows integration |
| `scripts/` | Model download, keep-alive task, model evaluation |
| `tests/` | Test suite |

**Contributing:** issues and pull requests are welcome. Please run the tests, keep new dependencies free to use,
and never commit API keys, logs or recordings.

## Known limits

- Windows only.
- Dictation needs a key you can hold; it does not reach apps running as Administrator unless OnlyFlow does too.
- Text is typed after you release the key; there is no live preview while you speak.
- The install is for people comfortable with a few PowerShell commands. There is no installer yet.
- The install steps list the versions the app is developed with; they have not been tested on a clean PC.
- Apps in some remote desktops or secure boxes may not accept pasted text.

## Credits and licenses

OnlyFlow's own code is released under the [MIT License](LICENSE).

It builds on [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and
[CTranslate2](https://github.com/OpenNMT/CTranslate2), [OpenAI Whisper](https://github.com/openai/whisper) models,
[SpeechBrain](https://speechbrain.github.io/), [Qwen3](https://huggingface.co/Qwen/Qwen3-0.6B),
[PySide6 / Qt for Python](https://doc.qt.io/qtforpython-6/) (LGPL), and the other packages in
`requirements.txt`. Packages and models are downloaded separately and keep their own licenses.

OnlyFlow is an independent project. It is **not** affiliated with or endorsed by Wispr (the maker of Wispr Flow),
Groq, OpenAI or any other company named here. Product names belong to their owners.
