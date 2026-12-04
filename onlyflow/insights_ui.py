"""The Insights page, worked out from the dictation history already saved on this PC: speaking speed, words, streaks,
a calendar of the last weeks and the apps you dictate into most."""

import datetime as dt

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QSizePolicy, QToolTip, QVBoxLayout, QWidget

from . import theme
from .widgets import Page, card, clear_layout, label, plain_label

TYPING_WPM = 40               # the typing speed history.stats() compares with
WEEKS = 20
ALL = 10_000_000
SHADES = ("#E9E6DE", "#BFE3DD", "#7CC4BA", "#3E9E93", "#14766E")


def streaks(days: set[dt.date], today: dt.date) -> tuple[int, int]:
    """(current, longest). The current streak still counts when today has nothing yet but yesterday does."""
    day = today if today in days else today - dt.timedelta(days=1)
    current = 0
    while day in days:
        current += 1
        day -= dt.timedelta(days=1)
    longest = run = 0
    previous = None
    for d in sorted(days):
        run = run + 1 if previous == d - dt.timedelta(days=1) else 1
        longest, previous = max(longest, run), d
    return current, longest


def summarize(rows: list[dict], today: dt.date) -> dict:
    """Totals from history rows ({"ts", "app", "words"})."""
    per_day: dict[dt.date, int] = {}
    per_app: dict[str, int] = {}
    for r in rows:
        day = dt.date.fromisoformat(r["ts"][:10])
        per_day[day] = per_day.get(day, 0) + (r["words"] or 0)
        app = r["app"] or "Unknown"
        per_app[app] = per_app.get(app, 0) + (r["words"] or 0)
    current, longest = streaks(set(per_day), today)
    week_start = today - dt.timedelta(days=6)
    return {"dictations": len(rows), "per_day": per_day, "current": current, "longest": longest,
            "today": per_day.get(today, 0),
            "week": sum(w for d, w in per_day.items() if week_start <= d <= today),
            "apps": sorted(per_app.items(), key=lambda item: -item[1])}


class Gauge(QWidget):
    """A half circle filled up to the speaking speed (full at 220 words per minute)."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(168, 92)
        self.value = 0

    def set_value(self, value: int) -> None:
        self.value = value
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(10, 10, 148, 148)
        p.setPen(QPen(QColor(SHADES[0]), 13, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect, 0, 180 * 16)
        share = max(0.0, min(1.0, self.value / 220))
        if share:
            p.setPen(QPen(QColor(theme.LAGOON), 13, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(rect, 180 * 16, int(-180 * share * 16))
        p.setPen(QColor(theme.TEXT))
        font = QFont(theme.FONT_SERIF)
        font.setPixelSize(30)
        p.setFont(font)
        p.drawText(QRectF(0, 40, 168, 44), Qt.AlignCenter, str(self.value) if self.value else "–")


class Calendar(QWidget):
    """One square per day for the last weeks (a column is a week, Sunday on top); darker = more words."""

    CELL, GAP, LEFT = 15, 4, 34

    def __init__(self) -> None:
        super().__init__()
        self.setMouseTracking(True)
        self.per_day: dict[dt.date, int] = {}
        self.today = dt.date.today()
        self.setFixedSize(self.LEFT + WEEKS * (self.CELL + self.GAP), 18 + 7 * (self.CELL + self.GAP))

    def set_data(self, per_day: dict, today: dt.date) -> None:
        self.per_day, self.today = per_day, today
        self.update()

    def start(self) -> dt.date:
        sunday = self.today - dt.timedelta(days=(self.today.weekday() + 1) % 7)
        return sunday - dt.timedelta(weeks=WEEKS - 1)

    def day_at(self, x: float, y: float) -> dt.date | None:
        week, row = int((x - self.LEFT) // (self.CELL + self.GAP)), int((y - 18) // (self.CELL + self.GAP))
        if x < self.LEFT or y < 18 or not (0 <= week < WEEKS and 0 <= row < 7):
            return None
        day = self.start() + dt.timedelta(days=week * 7 + row)
        return day if day <= self.today else None

    def mouseMoveEvent(self, event) -> None:
        day = self.day_at(event.position().x(), event.position().y())
        if day is None:
            QToolTip.hideText()
        else:
            QToolTip.showText(event.globalPosition().toPoint(),
                              f"{day.strftime('%d %B')}: {self.per_day.get(day, 0):,} words", self)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        font = QFont(theme.FONT_UI)
        font.setPixelSize(10)
        p.setFont(font)
        p.setPen(QColor(theme.TEXT_3))
        step = self.CELL + self.GAP
        for row, name in enumerate(("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")):
            p.drawText(QRectF(0, 18 + row * step, self.LEFT - 6, self.CELL), Qt.AlignVCenter | Qt.AlignLeft, name)
        start, month = self.start(), None
        for week in range(WEEKS):
            first = start + dt.timedelta(weeks=week)
            if first.month != month:
                if month is not None or first.day <= 14:
                    p.setPen(QColor(theme.TEXT_3))
                    p.drawText(QRectF(self.LEFT + week * step, 0, 40, 14), Qt.AlignLeft, first.strftime("%b"))
                month = first.month
        best = max(self.per_day.values(), default=0)
        p.setPen(Qt.NoPen)
        for week in range(WEEKS):
            for row in range(7):
                day = start + dt.timedelta(days=week * 7 + row)
                if day > self.today:
                    continue
                words = self.per_day.get(day, 0)
                level = 0 if not words else min(4, 1 + int(3.999 * words / best))
                p.setBrush(QColor(SHADES[level]))
                p.drawRoundedRect(QRectF(self.LEFT + week * step, 18 + row * step, self.CELL, self.CELL), 3, 3)


class Bar(QWidget):
    def __init__(self, share: float) -> None:
        super().__init__()
        self.share = share
        self.setFixedHeight(14)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(SHADES[0]))
        p.drawRoundedRect(QRectF(0, 0, self.width(), 14), 4, 4)
        p.setBrush(QColor(theme.LAGOON))
        p.drawRoundedRect(QRectF(0, 0, max(6.0, self.width() * self.share), 14), 4, 4)


def _tile(*widgets) -> QWidget:
    lay = QVBoxLayout()
    lay.setContentsMargins(20, 18, 20, 18)
    lay.setSpacing(6)
    for w in widgets:
        lay.addWidget(w)
    lay.addStretch(1)
    return card(lay)


class InsightsPage(Page):
    def __init__(self, history) -> None:
        super().__init__("Insights", "Worked out on this PC from your saved dictation history. Deleting history "
                                     "changes these numbers.", width=940)
        self.history = history
        top = QHBoxLayout()
        top.setSpacing(14)
        self.gauge = Gauge()
        self.speed = label("", "rowMeta", wrap=True)
        top.addWidget(_tile(label("WORDS PER MINUTE", "sectionLabel"), self.gauge, self.speed), 1)
        self.words, self.saved = label("0", "bigValue"), label("", "bodyText", wrap=True)
        self.count = label("", "rowMeta", wrap=True)
        top.addWidget(_tile(label("TOTAL WORDS", "sectionLabel"), self.words, self.saved, self.count), 1)
        self.today, self.week = label("0", "bigValue"), label("", "bodyText", wrap=True)
        top.addWidget(_tile(label("WORDS TODAY", "sectionLabel"), self.today, self.week), 1)
        self.body.addLayout(top)

        self.streak = label("", "statValue")
        self.longest = label("", "rowMeta")
        self.calendar = Calendar()
        head = QHBoxLayout()
        head.addWidget(self.streak)
        head.addStretch(1)
        head.addWidget(self.longest)
        lay = QVBoxLayout()
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)
        lay.addLayout(head)
        lay.addWidget(self.calendar, 0, Qt.AlignHCenter)
        self.body.addWidget(card(lay))

        apps = QVBoxLayout()
        apps.setContentsMargins(20, 18, 20, 18)
        apps.setSpacing(10)
        apps.addWidget(label("WHERE YOU DICTATE", "sectionLabel"))
        self.apps = QGridLayout()
        self.apps.setHorizontalSpacing(14)
        self.apps.setVerticalSpacing(9)
        self.apps.setColumnStretch(1, 1)
        apps.addLayout(self.apps)
        self.body.addWidget(card(apps))
        self.finish()

    def refresh(self) -> None:
        today = dt.date.today()
        stats = self.history.stats()
        data = summarize(self.history.recent(ALL), today)
        self.gauge.set_value(stats["wpm"])
        self.speed.setText(f"About {stats['wpm'] / TYPING_WPM:.1f}× the speed of typing at {TYPING_WPM} words a minute."
                           if stats["wpm"] else "Dictate a little to see your speed.")
        self.words.setText(f"{stats['words']:,}")
        minutes = max(0, stats["minutes_saved"])
        spent = f"{minutes / 60:.1f} hours" if minutes >= 90 else f"{minutes} minutes"
        self.saved.setText(f"About {spent} saved compared with typing.")
        self.count.setText(f"{data['dictations']:,} dictations")
        self.today.setText(f"{data['today']:,}")
        self.week.setText(f"{data['week']:,} words in the last 7 days.")
        self.streak.setText(f"{data['current']} day streak")
        self.longest.setText(f"LONGEST STREAK: {data['longest']} DAYS")
        self.calendar.set_data(data["per_day"], today)

        clear_layout(self.apps)
        total = sum(words for _app, words in data["apps"]) or 1
        if not data["apps"]:
            self.apps.addWidget(label("Nothing yet.", "rowMeta"), 0, 0)
        for row, (app, words) in enumerate(data["apps"][:6]):
            name = plain_label(app, "rowText", wrap=False)
            name.setMaximumWidth(180)
            self.apps.addWidget(name, row, 0)
            self.apps.addWidget(Bar(words / total), row, 1)
            self.apps.addWidget(label(f"{round(100 * words / total)}% · {words:,} words", "rowMeta"), row, 2)

    def showEvent(self, event) -> None:
        self.refresh()
        super().showEvent(event)
