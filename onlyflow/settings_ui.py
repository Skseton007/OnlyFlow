"""The Settings window: General, Voice commands, Recorder, API keys, System and MCP, chosen from a list on the left.
Every change applies at once."""

import os
import threading

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLineEdit,
                               QMessageBox, QPushButton, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from . import __version__, audio, compose, llm, paste, rec_ui, startup, textai
from .config import DATA_DIR, PROJECT_DIR
from .shortcuts_ui import ShortcutsDialog, describe
from .widgets import (ListEditor, Page, Toggle, button, card, label, nav_button, plain_label, setting_row,
                      stack_card)

LANGUAGES = [("auto", "Detect automatically"), ("en", "English"), ("hinglish", "Hinglish"), ("bn", "Bengali"),
             ("hi", "Hindi"),
             ("ur", "Urdu"), ("ar", "Arabic"), ("es", "Spanish"), ("fr", "French"), ("de", "German"),
             ("pt", "Portuguese"), ("it", "Italian"), ("tr", "Turkish"), ("ru", "Russian"),
             ("ja", "Japanese"), ("ko", "Korean"), ("zh", "Chinese")]
SECTIONS = (("General", "general"), ("Voice commands", "commands"), ("Recorder", "recorder"), ("API keys", "keys"),
            ("System", "system"), ("MCP", "mcp"))
MCP_PYTHON = str(PROJECT_DIR / ".venv" / "Scripts" / "python.exe")
MCP_SCRIPT = str(PROJECT_DIR / "onlyflow_mcp.py")
MCP_COMMAND = f'claude mcp add onlyflow --scope user -- "{MCP_PYTHON}" "{MCP_SCRIPT}"'


def _set_combo(combo: QComboBox, value) -> None:
    blocked = combo.blockSignals(True)
    combo.setCurrentIndex(max(0, combo.findData(value)))
    combo.blockSignals(blocked)


class SettingsDialog(QDialog):
    def __init__(self, settings, controller, history, on_history_cleared, parent=None) -> None:
        super().__init__(parent)
        self.settings, self.controller, self.history = settings, controller, history
        self.on_history_cleared = on_history_cleared
        self.setWindowTitle("OnlyFlow settings")
        self.setModal(True)
        self.resize(960, 660)
        self.setMinimumSize(780, 500)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        nav = QFrame()
        nav.setObjectName("settingsNav")
        nav.setFixedWidth(196)
        side = QVBoxLayout(nav)
        side.setContentsMargins(12, 18, 12, 14)
        side.setSpacing(2)
        side.addWidget(label("SETTINGS", "sectionLabel"))
        side.addSpacing(6)
        self.stack = QStackedWidget()
        self.nav_buttons: dict[str, QPushButton] = {}
        group = QButtonGroup(self)
        for name, icon in SECTIONS:
            b = nav_button(name, icon, lambda _=False, n=name: self.show_section(n))
            group.addButton(b)
            side.addWidget(b)
            self.nav_buttons[name] = b
        side.addStretch(1)
        side.addWidget(label(f"OnlyFlow {__version__}", "rowMeta"))
        root.addWidget(nav)
        root.addWidget(self.stack, 1)

        self.pages: dict[str, Page] = {}
        self._general()
        self._commands()
        self._recorder()
        self._api_keys()
        self._system()
        self._mcp()
        self.show_section("General")

    # -- sections ------------------------------------------------------------------------------------

    def _page(self, name: str, subtitle: str = "") -> QVBoxLayout:
        page = Page(name, subtitle, width=700)
        page.title_label.setObjectName("dialogHeading")
        self.pages[name] = page
        self.stack.addWidget(page)
        return page.body

    def show_section(self, name: str) -> None:
        self.nav_buttons[name].setChecked(True)
        self.stack.setCurrentWidget(self.pages[name])
        self.pages[name].verticalScrollBar().setValue(0)

    def _general(self) -> None:
        body = self._page("General", "API mode: your voice (Groq) and text go to your API keys' providers. Local "
                                     "mode, or no key: everything stays on this PC.")
        settings = self.settings
        body.addWidget(label("SHORTCUTS", "sectionLabel"))
        self.change_shortcuts = button("Change", "primary", self._change_shortcuts)
        self.change_shortcuts.setMinimumWidth(100)
        row = setting_row("Shortcuts", describe(settings["shortcuts"]), self.change_shortcuts)
        self.shortcut_desc = row.layout().itemAt(0).layout().itemAt(1).widget()
        body.addWidget(stack_card([row]))
        body.addSpacing(8)

        body.addWidget(label("DICTATION", "sectionLabel"))
        hold = QSpinBox()
        hold.setRange(150, 900)
        hold.setSingleStep(50)
        hold.setSuffix(" ms")
        hold.setValue(settings["hold_ms"])
        hold.valueChanged.connect(lambda v: self._set("hold_ms", v))
        self.mic = QComboBox()
        self.mic.setFixedWidth(290)
        self._fill_microphones()
        self.mic.activated.connect(lambda _i: self._set("microphone", self.mic.currentData()))
        out_lang = QComboBox()
        for code, name in textai.OUTPUT_LANGUAGES:
            out_lang.addItem(name, code)
        out_lang.setCurrentIndex(max(0, out_lang.findData(settings["output_language"])))
        out_lang.currentIndexChanged.connect(lambda _i: self._set("output_language", out_lang.currentData()))
        out_lang.setFixedWidth(290)
        out_lang.view().setMinimumWidth(340)              # the whole name is readable in the open list
        self.mic.view().setMinimumWidth(420)
        body.addWidget(stack_card([
            setting_row("Hold time", "How long to hold the push-to-talk key before recording starts.", hold),
            setting_row("Microphone", "Every microphone on this PC. The one you pick is remembered and used for "
                        "dictation and for recordings. Virtual noise-removal mics such as NVIDIA Broadcast can "
                        "garble words.", self.mic),
            setting_row("Output language", "What your words are written in, whatever language you speak. Hinglish "
                        "writes Hindi in Roman letters (never Devanagari) and keeps English as it is. Without an "
                        "API key, Hindi and Bengali are written in Roman letters and nothing else is translated; "
                        "with a key, anything is translated into the language you pick.", out_lang),
            setting_row("Listen from the first press", "Starts capturing as the key goes down, so your first word "
                        "isn't cut off. Taps are discarded instantly, but Windows' mic icon may blink.",
                        self._toggle("capture_on_press")),
            setting_row("Keep the microphone ready", "Recording starts the moment you press instead of about half a "
                        "second later. Nothing is captured until you press. Turn it off if Windows shows the mic as "
                        "in use when you are not dictating.", self._toggle("mic_standby")),
            setting_row("Add a space after each dictation", "So back-to-back dictations don't run together.",
                        self._toggle("trailing_space")),
            setting_row("Show the pill when idle", "A small sliver at the bottom of the screen.",
                        self._toggle("show_idle_pill")),
        ]))
        body.addSpacing(8)

        body.addWidget(label("MY LANGUAGES", "sectionLabel"))
        langs = QVBoxLayout()
        langs.setContentsMargins(18, 14, 18, 16)
        langs.setSpacing(12)
        langs.addWidget(label("OnlyFlow detects which of these you're speaking on every dictation, and you can "
                              "switch freely. Choosing only the languages you use stops it from mistaking Bengali "
                              "for Gujarati or Hindi for Urdu. Choose none to let it consider all 99. Hinglish means "
                              "you speak Hindi mixed with English and want it written in Roman letters (“main kal "
                              "office jaunga”); Hindi alone follows the output language above.", "rowMeta",
                              wrap=True))
        chips = QGridLayout()
        chips.setSpacing(8)
        self.lang_chips = {}
        for i, (code, name) in enumerate(c for c in LANGUAGES if c[0] != "auto"):
            chip = button(name, "chip")
            chip.setCheckable(True)
            chip.setChecked(code in settings["languages"])
            chip.toggled.connect(self._save_languages)
            self.lang_chips[code] = chip
            chips.addWidget(chip, i // 4, i % 4)
        langs.addLayout(chips)
        body.addWidget(card(langs))
        self.pages["General"].finish()

    def _commands(self) -> None:
        body = self._page("Voice commands", "Say these at the start or the end of what you dictate. A switched-off "
                                            "command is written as normal speech.")
        self.master = Toggle(bool(self.settings["cleanup"].get("compose", True)))
        body.addWidget(stack_card([setting_row(
            "Voice commands (prompt, summarize, bullet points…)",
            "On: a command said as an instruction (“write a detailed prompt for this”, “summarize this”, “give it "
            "with bullet points”) gives you that format, built only from what you said. Off: everything you say is "
            "typed as normal dictation and no command is used.", self.master)]))
        body.addSpacing(4)
        rows, self.command_toggles = [], {}
        for key, name, desc in (("summary", "Summarize this", "“summarize this”, “give me a summary of this”"),
                                ("bullets", "Bullet points", "“give it with bullet points”, “in bullet points”"),
                                ("prompt", "Write a prompt", "“write a detailed prompt”, “in prompt format”"),
                                ("email", "Write an email", "“write an email to …”, “in email format”"),
                                ("cta", "Call to action", "“call to action: …”")):
            toggle = Toggle(bool(self.settings["commands"].get(key, True)))
            toggle.toggled.connect(lambda on, k=key: self._set("commands", {**self.settings["commands"], k: on}))
            self.command_toggles[key] = toggle
            rows.append(setting_row(name, desc, toggle))
        body.addWidget(stack_card(rows))

        def set_master(on: bool) -> None:
            self._set("cleanup", {**self.settings["cleanup"], "compose": on})
            for t in self.command_toggles.values():
                t.setEnabled(on)
        self.master.toggled.connect(set_master)
        for t in self.command_toggles.values():
            t.setEnabled(self.master.isChecked())

        body.addSpacing(8)
        body.addWidget(label("YOUR OWN COMMANDS", "sectionLabel"))
        body.addWidget(label("The words you will say, and what it should make, in your own words (for example “make "
                             "a to-do list” → “a list of tasks”). Only what you actually said is used.",
                             "pageSubtitle", wrap=True))
        self.customs = ListEditor(
            [("phrase", "What I will say, e.g. make my to-do list"),
             ("describe", "What it should make, e.g. a list of tasks")],
            lambda c: plain_label(f"“{c['phrase']}”  →  {compose.kind_from(c.get('describe', ''))}"
                                  f"  ({c.get('describe', '')})", "rowText"),
            lambda: self.settings["custom_commands"], self._save_custom_commands)
        body.addWidget(self.customs)
        self.pages["Voice commands"].finish()

    def _recorder(self) -> None:
        body = self._page("Recorder", "Recording mode: classes, calls, videos and spoken notes.")
        self.sources = QComboBox()
        for value, name in ((["speaker"], "Laptop sound only"), (["mic"], "My microphone only"),
                            (["speaker", "mic"], "Laptop sound + my microphone")):
            self.sources.addItem(name, value)
        _set_combo(self.sources, self.settings["recording_sources"])
        self.sources.currentIndexChanged.connect(
            lambda _i: self._set("recording_sources", self.sources.currentData()))
        self.indicator = QComboBox()
        for value, name in (("full", "Red dot and timer"), ("timer", "Timer only"), ("hidden", "Hidden")):
            self.indicator.addItem(name, value)
        _set_combo(self.indicator, self.settings["recording_indicator"])
        self.indicator.currentIndexChanged.connect(
            lambda _i: self._set("recording_indicator", self.indicator.currentData()))
        body.addWidget(stack_card([
            setting_row("What to record", "The sound coming out of the laptop (the class, the call, the video), your "
                        "own microphone, or both. You can also change this on the Recordings page.", self.sources),
            setting_row("On-screen indicator", "A small timer in the bottom-left corner of the screen while "
                        "recording.", self.indicator),
            setting_row("Keep the audio too", "Saves each recording's sound as a WAV file in the data folder. Off: "
                        "only the transcript and the summary are kept.", self._toggle("recording_keep_audio")),
            setting_row("Start / stop shortcut", "Set it under Shortcuts (Start / stop recording).",
                        button("Shortcuts", slot=self._change_shortcuts)),
        ]))
        self.pages["Recorder"].finish()

    def _api_keys(self) -> None:
        body = self._page("API keys", "Optional. With a key, text cleanup and (with a Groq key) voice to text run "
                                      "online.")
        lay = QVBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        self.keys_panel = rec_ui.ApiKeysPanel(self.controller, self.settings, Toggle)
        lay.addWidget(self.keys_panel)
        body.addWidget(card(lay))
        self.pages["API keys"].finish()

    def _system(self) -> None:
        body = self._page("System")
        settings, controller = self.settings, self.controller
        body.addWidget(label("SPEECH ENGINE", "sectionLabel"))

        def device_box(key: str) -> QComboBox:
            box = QComboBox()
            for code, name in (("cuda", "NVIDIA GPU (fast)"), ("cpu", "CPU (slower, saves battery)")):
                box.addItem(name, code)
            box.setCurrentIndex(max(0, box.findData(settings[key])))
            box.currentIndexChanged.connect(lambda _i: (self._set(key, box.currentData()),
                                                        controller.device_settings_changed()))
            return box

        follow = Toggle(bool(settings.get("follow_power_mode", True)))
        follow.toggled.connect(lambda on: (self._set("follow_power_mode", on), controller.device_settings_changed()))
        now = QWidget()
        now_lay = QHBoxLayout(now)
        now_lay.setContentsMargins(0, 0, 0, 0)
        now_lay.addWidget(button("Use the GPU", "primary", lambda: controller.use_device("cuda")))
        now_lay.addWidget(button("Use the CPU", "ghost", lambda: controller.use_device("cpu")))
        body.addWidget(stack_card([
            setting_row("Follow the laptop's power mode", "On: when the Windows power plan is Performance or Turbo "
                        "the GPU is used, and Silent uses the CPU, whatever is picked below. Off: the two choices "
                        "below always decide.", follow),
            setting_row("Plugged in: processor", f"{os.path.basename(settings['model_dir']).replace('-', ' ').title()}, "
                        "running locally. Used while the charger is connected. OnlyFlow switches by itself when you "
                        "plug in or unplug.", device_box("device_ac")),
            setting_row("On battery: processor", "The GPU answers in about a second; the CPU takes longer but keeps "
                        "the NVIDIA GPU switched off.", device_box("device_battery")),
            setting_row("Switch now", "Restarts the speech engine on the processor you pick, right away. The choice "
                        "lasts until you plug in or unplug.", now),
            setting_row("Model folder", settings["model_dir"],
                        button("Open", slot=lambda: self._open_folder(settings["model_dir"]))),
        ]))

        body.addSpacing(8)
        body.addWidget(label("SYSTEM", "sectionLabel"))
        self.start_toggle = Toggle(startup.is_enabled())
        self.start_toggle.toggled.connect(self._set_startup)

        def minutes_box(key: str) -> QSpinBox:
            box = QSpinBox()
            box.setRange(0, 240)
            box.setSuffix(" min")
            box.setSpecialValueText("Never")
            box.setValue(int(settings[key]))
            box.valueChanged.connect(lambda v: self._set(key, v))
            return box

        self.idle_ac, self.idle_battery = minutes_box("idle_minutes_ac"), minutes_box("idle_minutes_battery")
        body.addWidget(stack_card([
            setting_row("Start with Windows, in the background", "Runs quietly from the tray as soon as Windows "
                        "starts. No window opens: click the tray icon when you want it.", self.start_toggle),
            setting_row("Plugged in: free the GPU after", "Local mode only: the speech models stay loaded this long "
                        "after your last dictation while the charger is connected. In API mode no speech model is "
                        "loaded at all, so the GPU stays free and these timers don't matter.", self.idle_ac),
            setting_row("On battery: free the GPU after", "The same on battery. When the time is up the models are "
                        "freed and the next dictation waits 15-50 s for them to load again, so keep it long (15 min) "
                        "or pick Never (turn the number down to 0): always instant, but the battery drains faster. "
                        "It switches by itself when you plug in or unplug.", self.idle_battery),
            setting_row("Load the speech models when OnlyFlow starts", "Local mode (or no internet): makes the "
                        "first dictation instant, but keeps the GPU busy for about 20 seconds after each start. "
                        "In API mode nothing is loaded.", self._toggle("preload_on_start")),
            setting_row("Your data", str(DATA_DIR),
                        button("Open folder", slot=lambda: self._open_folder(DATA_DIR, create=True))),
            setting_row("Dictation history", "Remove every saved dictation from this PC.",
                        button("Clear history", slot=self._clear_history)),
            setting_row("Keep my last 10 recordings", "Saved only on this PC, in the data folder's recordings "
                        "folder, so accuracy problems can be checked.", self._toggle("keep_recordings")),
        ]))
        self.pages["System"].finish()

    def _mcp(self) -> None:
        body = self._page("MCP", "Let an AI tool read what OnlyFlow saved.")
        self.mcp_result = label("", "rowMeta", wrap=True)
        command = QLineEdit(MCP_COMMAND)
        command.setReadOnly(True)
        command.setCursorPosition(0)
        box = QVBoxLayout()
        box.setContentsMargins(18, 14, 18, 16)
        box.setSpacing(10)
        box.addWidget(label("Let Claude Code (or any MCP tool) read your recordings", "groupTitle", wrap=True))
        box.addWidget(label("The OnlyFlow MCP server lets an AI tool find a recording by its title, search your "
                            "recordings, and read the full transcript and summary. It only reads what the app saved, "
                            "and it runs only while the AI tool is using it.", "rowMeta", wrap=True))
        box.addWidget(command)
        buttons = QHBoxLayout()
        buttons.addWidget(button("Connect to Claude Code", "primary", self._connect_mcp))
        buttons.addWidget(button("Copy the command", "ghost", lambda: (paste.copy_text(MCP_COMMAND),
                                                                       self.mcp_result.setText("Command copied."))))
        buttons.addStretch(1)
        box.addLayout(buttons)
        box.addWidget(self.mcp_result)
        body.addWidget(card(box))
        self.pages["MCP"].finish()

    # -- actions -------------------------------------------------------------------------------------

    def _connect_mcp(self) -> None:
        """Runs the `claude mcp add` command for the user and shows what it answered."""
        import shutil
        import subprocess
        exe = shutil.which("claude")
        if not exe:
            self.mcp_result.setText("Claude Code (the `claude` command) was not found on this PC. Copy the command "
                                    "and run it in a terminal where Claude Code is installed.")
            return
        try:
            done = subprocess.run([exe, "mcp", "add", "onlyflow", "--scope", "user", "--", MCP_PYTHON, MCP_SCRIPT],
                                  capture_output=True, text=True, timeout=60, creationflags=0x08000000)
            answer = (done.stdout + " " + done.stderr).strip()[:300]
            self.mcp_result.setText(("Connected. " if done.returncode == 0 else "Claude Code answered: ") + answer)
        except Exception as exc:
            self.mcp_result.setText(f"Could not run the command: {exc}")

    def _open_folder(self, folder, create: bool = False) -> None:
        try:
            if create:
                os.makedirs(folder, exist_ok=True)
            os.startfile(folder)
        except OSError as exc:
            QMessageBox.warning(self, "Open folder", f"Couldn't open {folder}: {exc}")

    def _fill_microphones(self) -> None:
        """List every microphone Windows has right now, keeping the saved choice selected."""
        mic = self.mic
        blocked = mic.blockSignals(True)
        mic.clear()
        mic.addItem(f"Automatic: {audio.resolve_device(None)[1]}", None)
        names = audio.input_devices()
        for name in names:
            mic.addItem(name + ("  (noise-processing, can garble words)" if audio.is_processed(name) else ""), name)
        saved = self.settings["microphone"]
        if saved and saved not in names:
            mic.addItem(f"{saved}  (not connected)", saved)
        mic.setCurrentIndex(max(0, mic.findData(saved)))
        mic.blockSignals(blocked)

    def _set(self, key, value) -> None:
        self.settings[key] = value
        self.controller.apply_settings()

    def _toggle(self, key: str) -> Toggle:
        t = Toggle(bool(self.settings[key]))
        t.toggled.connect(lambda on: self._set(key, on))
        return t

    def _change_shortcuts(self) -> None:
        dialog = ShortcutsDialog(self.settings, self.controller.listener, self)
        if dialog.exec() == ShortcutsDialog.Accepted:
            self.controller.apply_settings()
            self.shortcut_desc.setText(describe(self.settings["shortcuts"]))
        dialog.deleteLater()

    def _save_languages(self) -> None:
        self._set("languages", [code for code, chip in self.lang_chips.items() if chip.isChecked()])

    def _save_custom_commands(self, items: list) -> None:
        for c in items:
            c.setdefault("enabled", True)
            c["kind"] = compose.kind_from(c.get("describe", "") or c.get("phrase", ""))
        self._set("custom_commands", items)

    def _clear_history(self) -> None:
        if QMessageBox.question(self, "Clear history", "Delete all saved dictations? This can't be undone.") \
                == QMessageBox.Yes:
            self.history.clear()
            self.on_history_cleared()

    def _set_startup(self, on: bool) -> None:
        try:
            startup.enable() if on else startup.disable()
        except Exception as exc:
            self.start_toggle.sync(startup.is_enabled())          # the switch shows what is really set
            QMessageBox.warning(self, "Start with Windows", f"Couldn't change the startup shortcut: {exc}")
            return
        self.settings["launch_at_startup"] = on

    # -- keeping the window true to what is saved -----------------------------------------------------

    def sync(self) -> None:
        """Some choices can be changed elsewhere (Style, Recordings, the Shortcuts window): show the saved ones."""
        s = self.settings
        self.shortcut_desc.setText(describe(s["shortcuts"]))
        self.master.sync(bool(s["cleanup"].get("compose", True)))
        for key, toggle in self.command_toggles.items():
            toggle.sync(bool(s["commands"].get(key, True)))
            toggle.setEnabled(self.master.isChecked())
        _set_combo(self.sources, s["recording_sources"])
        _set_combo(self.indicator, s["recording_indicator"])
        self.start_toggle.sync(startup.is_enabled())
        self.customs.rebuild()

    def showEvent(self, event) -> None:
        self.sync()
        super().showEvent(event)
        # re-reading the audio devices takes a moment: the window is drawn first
        QTimer.singleShot(60, self, self._refresh_microphones)

    def _refresh_microphones(self) -> None:
        if not self.controller.recorder.active:        # the device list can't be refreshed while the mic is open
            self.controller.recorder.rescan()
            self._fill_microphones()
            threading.Thread(target=self.controller.prepare_microphone, name="onlyflow-mic-prepare",
                             daemon=True).start()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            return          # Enter in a text box must not press some button of the window
        super().keyPressEvent(event)

    def sizeHint(self) -> QSize:
        return QSize(960, 660)
