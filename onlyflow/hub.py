"""The OnlyFlow main window: a sidebar (pages, status, Stop / Restart, the API | Local switch, Settings, Help) beside a
rounded panel that shows the page: Home, Insights, Dictionary, Snippets, Style, Recordings or Help."""

import time

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from . import llm, rec_ui, theme
from .help_ui import HelpPage
from .home_ui import HomePage
from .insights_ui import InsightsPage
from .library_ui import DictionaryPage, SnippetsPage, StylePage
from .settings_ui import SettingsDialog
from .widgets import ClickableLabel, Page, Toggle, button, card, label, nav_button  # noqa: F401  Toggle: re-exported


class RecordingsPage(Page):
    def __init__(self, settings, controller) -> None:
        super().__init__("Recordings", "Record a class, a Zoom or Meet call, a YouTube video, or your own thoughts. "
                         "When you stop, you get a bullet-point summary, the cleaned-up text and the full transcript.")
        self.panel = rec_ui.RecordingsPanel(controller, settings)
        self.body.addWidget(self.panel)
        self.finish()


class HubWindow(QMainWindow):
    def __init__(self, settings, history, controller) -> None:
        super().__init__()
        self.setWindowTitle("OnlyFlow")
        self.setWindowIcon(theme.app_icon())
        self.resize(1180, 760)
        self.setMinimumSize(940, 620)
        self.controller = controller
        root = QWidget()
        root.setObjectName("root")
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 8, 8)
        lay.setSpacing(0)

        side = QFrame()
        side.setObjectName("sidebar")
        side.setFixedWidth(216)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(12, 14, 12, 4)
        sl.setSpacing(2)
        brand = QHBoxLayout()
        brand.setContentsMargins(6, 0, 0, 0)
        logo = QLabel()
        logo.setPixmap(theme.logo_pixmap(28))
        brand.addWidget(logo)
        brand.addSpacing(6)
        brand.addWidget(label("OnlyFlow", "brand"))
        brand.addStretch(1)
        sl.addLayout(brand)
        sl.addSpacing(18)

        self.home = HomePage(controller, history)
        self.insights = InsightsPage(history)
        self.dictionary = DictionaryPage(settings)
        self.snippets = SnippetsPage(settings)
        self.style_page = StylePage(settings)
        self.recordings = RecordingsPage(settings, controller)
        self.settings_dialog = SettingsDialog(settings, controller, history, self._history_changed, self)
        self.settings_dialog.finished.connect(self._settings_closed)
        self.help = HelpPage(settings, self.open_settings)

        self.stack = QStackedWidget()
        self.pages: dict[str, QWidget] = {}
        self.nav_buttons = {}
        self._nav_group = QButtonGroup(self)
        for name, icon, page in (("Home", "home", self.home), ("Insights", "insights", self.insights),
                                 ("Dictionary", "dictionary", self.dictionary),
                                 ("Snippets", "snippets", self.snippets), ("Style", "style", self.style_page),
                                 ("Recordings", "recordings", self.recordings)):
            sl.addWidget(self._page_button(name, icon, page))
        help_button = self._page_button("Help", "help", self.help)

        sl.addStretch(1)
        sl.addWidget(self._status_card(controller))
        sl.addSpacing(8)
        self.settings_button = nav_button("Settings", "settings", lambda: self.open_settings())
        self.settings_button.setCheckable(False)
        sl.addWidget(self.settings_button)
        sl.addWidget(help_button)

        panel = QFrame()
        panel.setObjectName("panel")
        panel_lay = QVBoxLayout(panel)
        panel_lay.setContentsMargins(2, 2, 2, 2)
        panel_lay.addWidget(self.stack)
        lay.addWidget(side)
        lay.addWidget(panel, 1)
        self.setCentralWidget(root)
        self.show_page("Home")

        controller.model_status.connect(self.set_status)
        self._last_status = ("loading", "Starting…")
        self._ai_timer = QTimer(self)            # the "Text AI" line follows key changes and failures
        self._ai_timer.timeout.connect(lambda: self.set_status(*self._last_status))
        self._ai_timer.start(3000)
        controller.shortcuts_changed.connect(self.home.show_shortcuts)
        controller.shortcuts_changed.connect(self.help.refresh)
        controller.history_changed.connect(self._history_changed)
        self.home.insights_requested.connect(lambda: self.show_page("Insights"))

    # -- building ------------------------------------------------------------------------------------

    def _page_button(self, name: str, icon: str, page: QWidget):
        self.stack.addWidget(page)
        self.pages[name] = page
        b = nav_button(name, icon, lambda _=False, n=name: self.show_page(n))
        self._nav_group.addButton(b)
        self.nav_buttons[name] = b
        return b

    def _status_card(self, controller) -> QFrame:
        box = QVBoxLayout()
        box.setContentsMargins(9, 9, 9, 9)
        box.setSpacing(7)
        self.status = ClickableLabel("Starting…")
        self.status.setObjectName("statusChip")
        self.status.setWordWrap(True)
        self.status.setProperty("state", "loading")
        self.status.clicked.connect(self._status_clicked)
        box.addWidget(self.status)

        run = QHBoxLayout()
        run.setSpacing(6)
        self.stop_button = button("Stop", "small", controller.stop_service)
        self.restart_button = button("Restart", "small", controller.restart_service)
        self.stop_button.setToolTip("Turn dictation off and free the GPU. The shortcuts stop working until you "
                                    "restart.")
        self.restart_button.setToolTip("Turn dictation on again. In Local mode the speech models are reloaded.")
        run.addWidget(self.stop_button)
        run.addWidget(self.restart_button)
        box.addLayout(run)
        controller.paused_changed.connect(lambda paused: self.stop_button.setEnabled(not paused))
        self.stop_button.setEnabled(not controller.paused)

        # Text AI switch: API (the normal setup) or the local model. Memory only: every start is on API.
        ai = QHBoxLayout()
        ai.setSpacing(6)
        ai.addWidget(label("Mode", "statLabel"))
        ai.addStretch(1)
        segments = card(name="segmentBox")
        seg = QHBoxLayout(segments)
        seg.setContentsMargins(2, 2, 2, 2)
        seg.setSpacing(2)
        self.ai_switch = QButtonGroup(self)
        self.ai_switch.setExclusive(True)
        for key, text, tip in (("api", "API", "Voice to text (Groq) and text AI use your API keys: fastest, and no "
                                              "speech model on the GPU. The default."),
                               ("local", "Local", "Voice to text and text AI run on this PC until you click API or "
                                                  "OnlyFlow restarts. The speech models load right away.")):
            b = button(text, "segment")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setChecked(key == ("local" if controller.text_local else "api"))
            b.clicked.connect(lambda _=False, key=key: self._switch_text_ai(key == "local"))
            self.ai_switch.addButton(b)
            seg.addWidget(b)
            setattr(self, f"ai_{key}_button", b)
        ai.addWidget(segments)
        box.addLayout(ai)
        self._ai_note, self._ai_note_until = "", 0.0
        return card(box, "statusCard")

    # -- pages ---------------------------------------------------------------------------------------

    def show_page(self, name: str) -> None:
        self.nav_buttons[name].setChecked(True)
        self.stack.setCurrentWidget(self.pages[name])

    def open_settings(self, section: str = "General") -> None:
        self.settings_dialog.show_section(section)
        self.settings_dialog.open()

    def _settings_closed(self, _result: int = 0) -> None:
        """Choices that also show on a page behind the window (voice commands, what to record, shortcuts)."""
        self.style_page.sync()
        self.recordings.panel.sync()
        self.help.refresh()

    def _history_changed(self) -> None:
        self.home.history_changed()
        if self.insights.isVisible():
            self.insights.refresh()

    # -- status --------------------------------------------------------------------------------------

    def _status_clicked(self) -> None:
        device = self.controller.engine.device
        # only while it says "Ready · voice on this PC · GPU/CPU": that click switches to the other one
        if device and self._last_status[0] == "ready":
            self.controller.use_device("cpu" if device == "cuda" else "cuda")

    def _switch_text_ai(self, local: bool) -> None:
        problem = self.controller.set_text_local(local)
        self._ai_note, self._ai_note_until = (problem or ""), time.monotonic() + 8
        on_local = self.controller.text_local
        self.ai_local_button.setChecked(on_local)
        self.ai_api_button.setChecked(not on_local)
        self.set_status(*self._last_status)

    def ai_line(self) -> str:
        """Where the text cleanup runs right now: an API key, or the local model on this PC."""
        line = self._ai_line()
        if self._ai_note and time.monotonic() < self._ai_note_until:
            line += "\n" + self._ai_note        # a short message from the Text AI switch
        return line

    def _ai_line(self) -> str:
        c = self.controller
        chain = c.chain
        if c.text_local:                        # the manual switch: voice and text on this PC
            return "Local mode · voice and text AI on this PC (switched by hand)"
        if chain.has_keys and chain.mode != "local":
            if not chain.available:
                return "Text AI: local model (no internet)"
            entry = chain.working()
            if entry is None:
                return "Text AI: local model (API keys failing)"
            voice = ""
            if c.cloud_stt_entry() is not None:
                voice = "\nVoice to text: online (Groq whisper-large-v3-turbo)"
            return "Text AI: API · " + llm.entry_label(entry) + voice
        if not c.settings["cleanup"].get("ai"):
            return "Text AI: off (rules only)"
        return "Text AI: local model on this PC" + (" (your choice)" if chain.has_keys else "")

    def set_status(self, state: str, text: str) -> None:
        self._last_status = (state, text)
        device = self.controller.engine.device if state == "ready" else None
        hint = {"cpu": "  ·  click to use the GPU", "cuda": "  ·  click to use the CPU"}.get(device, "")
        self.status.setText(("● " if state == "ready" else "") + text + hint + "\n" + self.ai_line())
        self.status.setToolTip((self.controller.engine.device_note or "") if device == "cpu" else "")
        self.status.setCursor(Qt.PointingHandCursor if device else Qt.ArrowCursor)
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    # -- window --------------------------------------------------------------------------------------

    def bring_to_front(self) -> None:
        self.showNormal()               # Home brings itself up to date when it is shown
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:  # keep running in the tray
        event.ignore()
        self.hide()

    def sizeHint(self) -> QSize:
        return QSize(1180, 760)
