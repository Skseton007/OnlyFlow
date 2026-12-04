# How to use OnlyFlow

OnlyFlow types what you say, in any Windows app. Hold a key, speak, release.

The same guide is inside the app (**Help**, bottom left), written with *your* shortcuts. The keys below are the
defaults.

## 1. Start it

- Double-click `OnlyFlow.bat`. OnlyFlow lives in the system tray (next to the clock).
- Closing the window does **not** quit it. To quit, right-click the tray icon → **Quit OnlyFlow**.
- To have it start with Windows: **Settings → System → Start with Windows, in the background**.

## 2. Dictate

1. Click in any text box (WhatsApp, Gmail, Word, a browser, a code editor).
2. Hold **Tab** and speak.
3. Release. Your words are typed where the cursor is.

A quick tap of Tab still types a normal Tab. **Esc** cancels while you hold.

**Hands-free:** double-tap Tab, speak as long as you like, press Tab again to stop.

## 3. Shortcuts

| What | Default keys |
| --- | --- |
| Dictate | Hold Tab |
| Hands-free | Double-tap Tab |
| Paste the last dictation | Tab + Q |
| Open OnlyFlow | Tab + Caps Lock + Q |
| Start or stop a recording | Tab + R |

Change them in **Settings → General → Shortcuts → Change**.

## 4. Things you can say

| Say | What happens |
| --- | --- |
| "new line", "new paragraph" | Breaks the line |
| "scratch that" | Removes the sentence before it |
| "forget everything", "start over" | Drops everything said before |
| "first … second …", "bullet point …" | Makes a list |
| "summarize this" | A summary of what you said |
| "give it with bullet points" | Bullet points |
| "write a detailed prompt for this" | A structured prompt |
| "write an email to …" | An email |
| "call to action: …" | A call to action |

Switch voice commands off in **Settings → Voice commands**, where you can also add your own.

## 5. API mode and Local mode

The **Mode** switch is at the bottom left. Every start is on **API**.

| | API | Local |
| --- | --- | --- |
| Where your voice goes | To your provider (Groq) | Stays on this PC |
| Needs | An API key and internet | The downloaded models |
| GPU | Not used | Used |

**Add a key:** Settings → **API keys** → **Add an API key** → choose Groq → paste the key → **Test**.
Keys are stored encrypted with Windows (DPAPI).

**Use Local mode:** first turn on **Style → Auto cleanup → AI polish (local)**, then click **Local**.

With no key, or no internet, OnlyFlow uses the models on this PC.

## 6. The screens

| Screen | What it does |
| --- | --- |
| Home | Your dictations by day, with search. Point at one to copy it, copy the original, or delete it |
| Insights | Speaking speed, total words, streak calendar, the apps you dictate into |
| Dictionary | Words to spell your way, replacements, Hinglish spellings |
| Snippets | Say a short cue, get a long text |
| Style | Tone for personal, work, email and other apps, and the cleanup switches |
| Recordings | Record a class, call or video and get a summary |
| Settings | Shortcuts, microphone, languages, voice commands, recorder, API keys, system, MCP |

## 7. Record a class or a call

1. Open **Recordings**.
2. Choose **Laptop sound**, **My microphone**, or both.
3. Press **Start recording**. Press **Stop recording** when finished.
4. Open the recording for the summary, clean text, corrections and full transcript.

Tell the people in a call that you are recording.

## 8. If something doesn't work

| Problem | Try |
| --- | --- |
| Nothing happens when you hold the key | Look at the box at the bottom left. If it says **Stopped**, press **Restart** |
| Doesn't work in one app | Windows does not let OnlyFlow hear keys in apps running as Administrator |
| Words wrong or cut off | Settings → General → Microphone: choose your real microphone, not a noise-removal one |
| Windows shows the mic in use while you are not dictating | Settings → General → switch off **Keep the microphone ready** |
| First dictation is slow in Local mode | The models are loading. Settings → System sets how long they stay loaded |
| A word is always wrong | Dictionary → Replacements |

Logs and your data are in `%APPDATA%\OnlyFlow` (Settings → System → **Open folder**).
