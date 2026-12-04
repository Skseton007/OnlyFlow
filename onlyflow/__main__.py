"""Start OnlyFlow: tray icon, pill, main window, TAB hook and the local speech model."""

import ctypes
import logging
import os
import sys
import threading
import time
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QAction
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QAbstractScrollArea, QAbstractSpinBox, QApplication, QComboBox, QMenu, QSlider,
                               QSystemTrayIcon)

from . import APP_NAME, priority, rec_ui, theme
from .config import DATA_DIR, PROJECT_DIR, SETTINGS_PATH, Settings
from .controller import Controller
from .history import History
from .hotkey import label as keys_label
from .hub import HubWindow
from .pill import Pill
from .stallwatch import StallWatch

INSTANCE_KEY = "OnlyFlow-single-instance"


class _ReopeningHandler(RotatingFileHandler):
    """A failed write (the folder locked right after Windows logs in) used to leave the log silent for the whole
    day. Close the file instead; the next line opens it again."""

    def handleError(self, record) -> None:
        try:
            if self.stream:
                self.stream.close()
        except Exception:
            pass
        self.stream = None


def _setup_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    handler = _ReopeningHandler(DATA_DIR / "onlyflow.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler, logging.StreamHandler()],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def _diary(text: str) -> None:
    """One line in startup.log (here and on the app's drive), written with plain file calls that do not depend on
    the logging module, so that a start-up where the log stays silent can still be understood afterwards."""
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} pid {os.getpid()} {text}" + chr(10)
    for folder in (DATA_DIR, PROJECT_DIR.parent / "OnlyFlow-settings-backup"):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / "startup.log"
            if path.exists() and path.stat().st_size > 200_000:
                path.replace(path.with_name("startup.old.log"))
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())
        except OSError:
            pass


def _settings_summary(settings) -> str:
    sc = settings["shortcuts"]
    return (f"keys={sum(1 for e in settings['api_keys'] if e.get('key'))} hold={sc['push_to_talk']}+"
            f"{sc.get('push_to_talk_more')} paste_last={sc['copy_last']} locked={settings.locked} "
            f"restored_from={getattr(settings, 'restored_from', None)}")


def _keep_settings_safe(settings, controller) -> None:
    """Every minute: if settings.json was lost or reset behind OnlyFlow's back, write the running settings back."""
    def loop() -> None:
        while True:
            time.sleep(60)
            try:
                if settings.heal():
                    _diary("healed settings.json from the running settings")
            except Exception:
                logging.getLogger("onlyflow").exception("settings check failed")

    threading.Thread(target=loop, name="onlyflow-settings-guard", daemon=True).start()


class _NoWheelChange(QObject):
    """Scrolling a page with the mouse wheel changed the provider, the model or any other choice the pointer happened
    to be over. A wheel turn over a drop-down or a number box now scrolls the page instead and changes nothing; a
    value is only changed by clicking it."""

    _GUARDED = (QComboBox, QAbstractSpinBox, QSlider)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Wheel and isinstance(obj, self._GUARDED):
            parent = obj.parentWidget()
            while parent is not None and not isinstance(parent, QAbstractScrollArea):
                parent = parent.parentWidget()
            if parent is not None:
                QApplication.sendEvent(parent.viewport(), event)
            return True
        return False


def _pipes() -> list[str]:
    """Names of the open pipes, read without connecting to any of them."""
    try:
        return os.listdir("\\\\.\\pipe\\")
    except OSError:
        return []


def _already_running(show_window: bool) -> bool:
    """True if another OnlyFlow runs. Opening OnlyFlow again shows the running copy's window; a second
    background launch (the Windows startup shortcut) does nothing."""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_KEY)
    if sock.waitForConnected(300):
        if show_window:
            sock.write(b"show")
            sock.waitForBytesWritten(300)
        return True
    return False


def _log_uncaught() -> None:
    """Errors in Qt slots and threads were printed to a console that pythonw doesn't have, so a failed dictation
    left no trace. Log them instead."""
    import threading

    def hook(exc_type, exc, tb):
        logging.getLogger("onlyflow").error("Uncaught error", exc_info=(exc_type, exc, tb))

    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)


def main() -> int:
    from . import sandbox
    if sandbox.in_package():
        # started from inside another app's sandbox (e.g. the Claude desktop app): Windows would redirect our
        # settings into that app's private folder. Let Windows start the real copy instead.
        if sandbox.hand_off():
            return 0
    elif INSTANCE_KEY not in _pipes():   # only when no other copy has the files open
        try:
            note = sandbox.import_newer(DATA_DIR)
            if note:
                _diary(note)
        except Exception as exc:  # never block the start
            _diary(f"could not import data from an app container: {exc}")
    _setup_logging()
    _log_uncaught()
    priority.normal()                    # the keep-alive task starts us "below normal": too slow to react
    try:
        st = SETTINGS_PATH.stat()
        _diary(f"starting; APPDATA={os.environ.get('APPDATA')} settings.json {st.st_size} bytes, saved "
               f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(st.st_mtime))}; argv={sys.argv[1:]}")
    except OSError as exc:
        _diary(f"starting; APPDATA={os.environ.get('APPDATA')} settings.json not readable: {exc}")
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OnlyFlow.App")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(theme.app_icon())
    app.setStyleSheet(theme.STYLESHEET)
    wheel_guard = _NoWheelChange(app)
    app.installEventFilter(wheel_guard)
    if _already_running(show_window="--background" not in sys.argv):
        return 0

    try:   # started again (login, keep-alive, by hand): the keep-alive may restart it from now on
        (DATA_DIR / "quit-by-user").unlink(missing_ok=True)
    except OSError:
        pass
    settings, history = Settings(), History()
    _diary("settings loaded: " + _settings_summary(settings))
    controller = None
    pill = Pill(lambda: controller.recorder.level if controller else 0.0, settings["show_idle_pill"])
    controller = Controller(settings, history, pill)
    hub = HubWindow(settings, history, controller)
    hub.indicator = rec_ui.RecIndicator(controller, settings)

    server = QLocalServer()
    QLocalServer.removeServer(INSTANCE_KEY)
    server.listen(INSTANCE_KEY)
    # Only an explicit "show" (OnlyFlow opened again by you) brings the window up. A bare connection (the keep-alive
    # check, a background start at login) must never pop the window onto the screen.
    clients = []

    def on_client() -> None:
        sock = server.nextPendingConnection()
        if sock is None:
            return
        clients.append(sock)

        def read() -> None:
            if b"show" in bytes(sock.readAll()):
                hub.bring_to_front()

        sock.readyRead.connect(read)
        sock.disconnected.connect(lambda: (clients.remove(sock) if sock in clients else None, sock.deleteLater()))
        if sock.bytesAvailable():
            read()

    server.newConnection.connect(on_client)

    controller.open_requested.connect(hub.bring_to_front)
    controller.paused_changed.connect(lambda paused: pause_action.setChecked(paused))
    tray = QSystemTrayIcon(theme.app_icon())
    def tray_tip(paused: bool = False) -> None:
        tray.setToolTip("OnlyFlow: paused" if paused else
                        f"OnlyFlow: hold {keys_label(settings['shortcuts']['push_to_talk'])} to dictate")
    tray_tip()
    controller.shortcuts_changed.connect(lambda _s: tray_tip(controller.paused))
    menu = QMenu()
    open_action = QAction("Open OnlyFlow", menu, triggered=hub.bring_to_front)
    paste_action = QAction("Paste last dictation", menu, triggered=lambda: controller.paste_last("final"))
    paste_rules_action = QAction("Paste last without AI cleanup", menu, triggered=lambda: controller.paste_last("rules"))
    paste_raw_action = QAction("Paste last original transcript", menu, triggered=lambda: controller.paste_last("raw"))
    pause_action = QAction("Pause dictation shortcuts", menu, checkable=True,
                           toggled=lambda on: (controller.set_paused(on), tray_tip(on)))
    gpu_action = QAction("Use the GPU now", menu, triggered=lambda: controller.use_device("cuda"))
    cpu_action = QAction("Use the CPU now", menu, triggered=lambda: controller.use_device("cpu"))
    def quit_by_user() -> None:
        # the keep-alive (scripts/keepalive.pyw) restarts OnlyFlow when it is gone; not after a deliberate Quit
        try:
            (DATA_DIR / "quit-by-user").write_text(time.strftime("%Y-%m-%d %H:%M:%S"), encoding="utf-8")
        except OSError:
            pass
        _diary("quit from the tray menu")
        app.quit()
    quit_action = QAction("Quit OnlyFlow", menu, triggered=quit_by_user)
    for item in (open_action, paste_action, paste_rules_action, paste_raw_action, pause_action, gpu_action, cpu_action):
        menu.addAction(item)
    menu.addSeparator()
    menu.addAction(quit_action)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda reason: reason == QSystemTrayIcon.Trigger and hub.bring_to_front())
    tray.show()

    controller.start()
    _diary("shortcuts and speech engine started; logging works: " + str(logging.getLogger("onlyflow").handlers + logging.getLogger().handlers))
    _keep_settings_safe(settings, controller)
    if "--background" not in sys.argv:
        hub.bring_to_front()
    app.aboutToQuit.connect(controller.shutdown)
    watch = StallWatch(app)              # a frozen window leaves a note in the log saying where
    app.aboutToQuit.connect(watch.stop)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
