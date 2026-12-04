"""The floating OnlyFlow pill: idle sliver -> live waveform -> processing wave -> check / message."""

import ctypes
import math
import time
from ctypes import wintypes

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import theme

IDLE, LISTENING, PROCESSING, DONE, MESSAGE, HIDDEN = "idle", "listening", "processing", "done", "message", "hidden"
BAR_COUNT = 12
SIZES = {IDLE: (34, 6), LISTENING: (120, 30), PROCESSING: (78, 30), DONE: (30, 30), HIDDEN: (16, 4)}
BODY_ALPHA = 0.3     # idle: the ink body is 30 % opaque (70 % see-through) so the screen behind stays visible
ACTIVE_ALPHA = 0.88  # while listening / working / showing a message it must be easy to see
LIFT = 16            # gap between the pill window and the taskbar; the pill sits 14 px above that again


class Spring:
    """Slightly under-damped spring so the pill lands with a small, soft bounce."""

    def __init__(self, value: float, stiffness: float = 520.0, damping_ratio: float = 0.74) -> None:
        self.value, self.target, self.velocity = value, value, 0.0
        self.k = stiffness
        self.c = 2 * math.sqrt(stiffness) * damping_ratio

    def step(self, dt: float) -> None:
        accel = self.k * (self.target - self.value) - self.c * self.velocity
        self.velocity += accel * dt
        self.value += self.velocity * dt

    @property
    def settled(self) -> bool:
        return abs(self.target - self.value) < 0.05 and abs(self.velocity) < 0.05


class Pill(QWidget):
    WIN_W, WIN_H = 320, 96

    def __init__(self, level_source, show_idle: bool = True) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedSize(self.WIN_W, self.WIN_H)
        self._level_source = level_source
        self.show_idle = show_idle
        self.state = IDLE if show_idle else HIDDEN
        w, h = SIZES[self.state]
        self._w, self._h = Spring(w), Spring(h)
        self._alpha = Spring(1.0 if show_idle else 0.0, 260, 1.0)
        self._bars = [0.0] * BAR_COUNT
        self._message = ""
        self._state_since = time.perf_counter()
        self._last = time.perf_counter()
        self._revert_at = None
        self._font = QFont(theme.FONT_UI, 8)
        self._font.setWeight(QFont.DemiBold)
        self._timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._place()
        self.show()
        self._keep_on_top()
        # Other windows can take the top spot (full-screen apps, other "always on top" windows): claim it again
        self._top_timer = QTimer(self, interval=700)
        self._top_timer.timeout.connect(self._keep_on_top)
        self._top_timer.start()

    def _keep_on_top(self) -> None:
        """Put the pill above every other window without taking focus (Qt's flag alone gets outranked)."""
        try:
            ctypes.windll.user32.SetWindowPos(wintypes.HWND(int(self.winId())), wintypes.HWND(-1), 0, 0, 0, 0,
                                              0x0001 | 0x0002 | 0x0010 | 0x0040)  # NOSIZE|NOMOVE|NOACTIVATE|SHOWWINDOW
        except Exception:
            pass

    # -- public API ---------------------------------------------------------------------

    def set_state(self, state: str, message: str = "", hold: float | None = None) -> None:
        if state == IDLE and not self.show_idle:
            state = HIDDEN
        self.state, self._message = state, message
        self._state_since = time.perf_counter()
        self._revert_at = time.perf_counter() + hold if hold else None
        if state == MESSAGE:
            text_w = QFontMetricsF(self._font).horizontalAdvance(message)
            w, h = min(self.WIN_W - 24, text_w + 38), 30
        else:
            w, h = SIZES[state]
        self._w.target, self._h.target = w, h
        self._alpha.target = 0.0 if state == HIDDEN else 1.0
        self._place()
        self._keep_on_top()
        if not self._timer.isActive():
            self._timer.start()

    def set_show_idle(self, show: bool) -> None:
        self.show_idle = show
        if self.state in (IDLE, HIDDEN):
            self.set_state(IDLE)

    # -- animation ---------------------------------------------------------------------

    def _place(self) -> None:
        screen = QGuiApplication.screenAt(self.cursor().pos()) or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        self.move(geo.center().x() - self.WIN_W // 2, geo.bottom() - self.WIN_H - LIFT)

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.033, now - self._last)
        self._last = now
        if self._revert_at and now >= self._revert_at:
            self.set_state(IDLE)
        for spring in (self._w, self._h, self._alpha):
            spring.step(dt)
        if self.state == LISTENING:
            level = max(0.0, min(1.0, self._level_source()))
            t = now - self._state_since
            mid = (BAR_COUNT - 1) / 2
            for i in range(BAR_COUNT):
                profile = math.exp(-((i - mid) / (BAR_COUNT / 3.4)) ** 2)
                wobble = 0.72 + 0.28 * math.sin(t * 7.0 + i * 0.75)
                target = 0.10 + 0.9 * level * profile * wobble
                rate = 0.45 if target > self._bars[i] else 0.18
                self._bars[i] += (target - self._bars[i]) * rate
        idle = self.state in (IDLE, HIDDEN) and all(s.settled for s in (self._w, self._h, self._alpha))
        self.update()
        if idle:
            self._timer.stop()

    # -- painting ------------------------------------------------------------------------

    def paintEvent(self, _event) -> None:
        alpha = max(0.0, min(1.0, self._alpha.value))
        if alpha <= 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(alpha)
        w, h = max(6.0, self._w.value), max(4.0, self._h.value)
        rect = QRectF((self.WIN_W - w) / 2, self.WIN_H - 14 - h, w, h)
        radius = h / 2
        idle_like = self.state in (IDLE, HIDDEN)

        if not idle_like:  # soft layered shadow
            for i, a in enumerate((12, 7, 3)):
                grow = 2 + i * 3
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, a))
                p.drawRoundedRect(rect.adjusted(-grow, -grow + 3, grow, grow + 3), radius + grow, radius + grow)

        body = QColor("#0B0B0B")
        body.setAlphaF(BODY_ALPHA if idle_like else ACTIVE_ALPHA)
        p.setBrush(body)
        p.setPen(QPen(QColor(255, 255, 255, 110 if idle_like else 56), 1))
        p.drawRoundedRect(rect, radius, radius)

        reveal = max(0.0, min(1.0, (time.perf_counter() - self._state_since) / 0.18))
        p.setOpacity(alpha * reveal)
        p.save()
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        p.setClipPath(clip)
        if self.state == LISTENING:
            self._paint_waveform(p, rect)
        elif self.state == PROCESSING:
            self._paint_processing(p, rect)
        elif self.state == DONE:
            self._paint_check(p, rect)
        elif self.state == MESSAGE:
            self._paint_message(p, rect)
        p.restore()
        p.end()

    def _paint_waveform(self, p: QPainter, rect: QRectF) -> None:
        p.setPen(Qt.NoPen)
        bar_w, gap = 2.4, 3.0
        total = BAR_COUNT * bar_w + (BAR_COUNT - 1) * gap
        x0 = rect.center().x() - total / 2
        # white bars, bright while the mic hears you and faint while it is quiet
        p.setBrush(QColor(255, 255, 255) if self._level_source() > 0.05 else QColor(255, 255, 255, 102))
        for i, v in enumerate(self._bars):
            bh = 2.4 + v * (rect.height() - 10)
            x = x0 + i * (bar_w + gap)
            p.drawRoundedRect(QRectF(x, rect.center().y() - bh / 2, bar_w, bh), bar_w / 2, bar_w / 2)

    def _paint_processing(self, p: QPainter, rect: QRectF) -> None:
        t = time.perf_counter() - self._state_since
        sweep = (t * 0.9) % 1.6 - 0.3
        shimmer = QLinearGradient(rect.left(), 0, rect.right(), 0)
        for stop, a in ((max(0, sweep - 0.25), 0), (min(1, max(0, sweep)), 22), (min(1, sweep + 0.25), 0)):
            shimmer.setColorAt(stop, QColor(255, 255, 255, a))
        p.fillRect(rect, shimmer)
        p.setPen(Qt.NoPen)
        for i in range(3):
            lift = max(0.0, math.sin(t * 7.0 - i * 0.9))
            c = QColor(255, 255, 255)
            c.setAlphaF(0.45 + 0.55 * lift)
            p.setBrush(c)
            p.drawEllipse(QPointF(rect.center().x() + (i - 1) * 10, rect.center().y() + 1 - 4 * lift), 2.8, 2.8)

    def _paint_check(self, p: QPainter, rect: QRectF) -> None:
        prog = max(0.0, min(1.0, (time.perf_counter() - self._state_since) / 0.28))
        c = rect.center()
        pts = [QPointF(c.x() - 5.2, c.y() + 0.4), QPointF(c.x() - 1.5, c.y() + 4.1), QPointF(c.x() + 6, c.y() - 4.1)]
        path = QPainterPath(pts[0])
        first = min(1.0, prog / 0.4)
        path.lineTo(pts[0] + (pts[1] - pts[0]) * first)
        if prog > 0.4:
            path.lineTo(pts[1] + (pts[2] - pts[1]) * ((prog - 0.4) / 0.6))
        pen = QPen(QColor(255, 255, 255), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

    def _paint_message(self, p: QPainter, rect: QRectF) -> None:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.AMBER))
        p.drawEllipse(QPointF(rect.left() + 14, rect.center().y()), 2.8, 2.8)
        p.setPen(QColor(255, 255, 255, 225))
        p.setFont(self._font)
        p.drawText(rect.adjusted(24, 0, -8, 0), Qt.AlignVCenter | Qt.AlignLeft, self._message)
