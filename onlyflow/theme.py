"""OnlyFlow design tokens (warm paper, ink, serif headings) and the programmatic logo.

Only Windows' own fonts are used (nothing to download or ship): Segoe UI Variable for text, Sitka / Georgia for the
serif headings, and Segoe Fluent Icons (Windows 11; Segoe MDL2 Assets on Windows 10) for the icons.
"""

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPixmap

_ASSETS = (Path(__file__).resolve().parent.parent / "assets").as_posix()     # style sheets want forward slashes

INK = "#1A1A1A"
INK_2 = "#33322F"
PAPER = "#F3F1EC"          # window and sidebar
SURFACE = "#FFFFFF"
PANEL = "#FDFDFB"          # the rounded content panel
CARD = "#F6F4EF"           # soft cards inside the panel
HOVER = "#EAE7DF"
BORDER = "#E6E2D9"
TEXT = "#1A1A1A"
TEXT_2 = "#57544E"
TEXT_3 = "#8B877F"
LAGOON = "#14766E"         # success, charts, the logo
LAGOON_BRIGHT = "#2DD4BF"
LAGOON_MINT = "#A7F3D0"
LAGOON_SOFT = "#E2F2EF"
ACCENT = "#7C4DB5"         # selection
ACCENT_SOFT = "#F4EBFD"
BANNER = "#FBF6DE"         # the Home banner
BANNER_BORDER = "#EFE6BC"
AMBER = "#F5A524"
DANGER = "#C9363B"

FONT_UI = "Segoe UI Variable Text"
FONT_DISPLAY = "Segoe UI Variable Display"
FONT_SERIF = "Sitka Heading"
FONT_ICON = "Segoe Fluent Icons"

STYLESHEET = f"""
* {{ font-family: "{FONT_UI}", "Segoe UI"; color: {TEXT}; }}
QMainWindow, #root {{ background: {PAPER}; }}
QDialog {{ background: {PANEL}; }}
#sidebar {{ background: transparent; }}
#panel {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 16px; }}
#brand {{ font-family: "{FONT_SERIF}", "Georgia"; font-size: 21px; }}

#navButton {{ text-align: left; padding: 8px 10px; border: none; border-radius: 8px;
              font-size: 13.5px; color: {TEXT_2}; background: transparent; }}
#navButton:hover {{ background: {HOVER}; color: {TEXT}; }}
#navButton:checked {{ background: {HOVER}; color: {TEXT}; font-weight: 600; }}

#statusCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
#statusChip {{ background: {LAGOON_SOFT}; color: {LAGOON}; border-radius: 8px; padding: 7px 9px;
               font-size: 11.5px; font-weight: 600; }}
#statusChip[state="loading"] {{ background: #FFF1D6; color: #8A5A0B; }}
#statusChip[state="error"] {{ background: #FCE9E9; color: {DANGER}; }}

#pageTitle {{ font-family: "{FONT_SERIF}", "Georgia"; font-size: 30px; }}
#pageSubtitle {{ color: {TEXT_2}; font-size: 13px; }}
#dialogHeading {{ font-family: "{FONT_SERIF}", "Georgia"; font-size: 25px; }}
#groupTitle {{ font-size: 14px; font-weight: 600; }}
#sectionLabel {{ color: {TEXT_3}; font-size: 11px; font-weight: 600; letter-spacing: 0.8px; }}
#rowText {{ font-size: 13.5px; }}
#rowMeta {{ color: {TEXT_3}; font-size: 11.5px; }}
#bodyText {{ color: {TEXT_2}; font-size: 13px; }}
#empty {{ color: {TEXT_3}; font-size: 13px; padding: 24px; }}

#card {{ background: {CARD}; border: none; border-radius: 12px; }}
#listCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; }}
#divider {{ background: {BORDER}; border: none; }}

#banner {{ background: {BANNER}; border: 1px solid {BANNER_BORDER}; border-radius: 14px; }}
#bannerTitle {{ font-family: "{FONT_SERIF}", "Georgia"; font-size: 25px; }}
#bannerText {{ color: {TEXT_2}; font-size: 13px; }}
#kbd {{ background: {SURFACE}; border: 1px solid #D8D2BC; border-bottom: 3px solid #D8D2BC; border-radius: 7px;
        padding: 3px 11px; font-family: "Cascadia Mono", "Consolas"; font-size: 13px; font-weight: 600; }}

#statValue {{ font-family: "{FONT_SERIF}", "Georgia"; font-size: 27px; }}
#bigValue {{ font-family: "{FONT_SERIF}", "Georgia"; font-size: 34px; }}
#statLabel {{ color: {TEXT_3}; font-size: 11.5px; }}

QPushButton#primary {{ background: {INK}; color: white; border: 1px solid {INK}; border-radius: 8px;
                       padding: 7px 16px; font-size: 13px; font-weight: 600; }}
QPushButton#primary:hover {{ background: {INK_2}; }}
QPushButton#primary:disabled {{ background: #BDB9AF; border-color: #BDB9AF; }}
QPushButton#ghost {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px;
                     padding: 6px 12px; font-size: 12.5px; color: {TEXT}; }}
QPushButton#ghost:hover {{ background: {CARD}; border-color: #D5D0C4; }}
QPushButton#ghost:disabled {{ color: #B4B0A7; background: transparent; }}
QPushButton#small {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 7px; padding: 4px 8px;
                     font-size: 12px; }}
QPushButton#small:hover {{ background: {CARD}; }}
QPushButton#small:disabled {{ color: #B4B0A7; background: transparent; }}
QPushButton#iconOnly {{ background: transparent; border: none; border-radius: 7px; padding: 5px; }}
QPushButton#iconOnly:hover {{ background: {HOVER}; }}
QPushButton#link {{ background: transparent; border: none; padding: 2px 0; color: {ACCENT}; font-size: 12.5px;
                    font-weight: 600; text-align: left; }}

QPushButton#segment {{ background: transparent; border: none; border-radius: 6px; padding: 4px 10px;
                       font-size: 12px; color: {TEXT_2}; }}
QPushButton#segment:checked {{ background: {INK}; color: white; font-weight: 600; }}
#segmentBox {{ background: {CARD}; border-radius: 8px; }}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{ background: {SURFACE}; border: 1px solid {BORDER};
    border-radius: 8px; padding: 7px 10px; font-size: 13px; selection-background-color: #DCC7F2;
    selection-color: {TEXT}; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QSpinBox:focus {{ border: 1px solid {ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled {{ background: #EFEDE7; color: {TEXT_3}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url("{_ASSETS}/chevron-down.svg"); width: 12px; height: 12px; }}
QSpinBox {{ padding-right: 26px; min-width: 66px; }}
QSpinBox::up-button, QSpinBox::down-button {{ subcontrol-origin: border; width: 22px; border: none;
    background: transparent; }}
QSpinBox::up-button {{ subcontrol-position: top right; margin: 2px 2px 0 0; }}
QSpinBox::down-button {{ subcontrol-position: bottom right; margin: 0 2px 2px 0; }}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{ background: {HOVER}; border-radius: 4px; }}
QSpinBox::up-arrow {{ image: url("{_ASSETS}/chevron-up.svg"); width: 10px; height: 10px; }}
QSpinBox::down-arrow {{ image: url("{_ASSETS}/chevron-down.svg"); width: 10px; height: 10px; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {BORDER}; outline: none;
    selection-background-color: {ACCENT_SOFT}; selection-color: {TEXT}; padding: 4px; }}

QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ width: 8px; background: transparent; margin: 4px 1px; }}
QScrollBar::handle:vertical {{ background: #D8D4CA; border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QScrollBar:horizontal {{ height: 8px; background: transparent; }}
QScrollBar::handle:horizontal {{ background: #D8D4CA; border-radius: 3px; min-width: 30px; }}

#toneCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px; }}
#toneCard:hover {{ border-color: #C9C2B2; }}
#toneCard:checked {{ border: 2px solid {ACCENT}; background: {ACCENT_SOFT}; }}
#tabButton {{ border: none; border-bottom: 2px solid transparent; padding: 8px 2px; margin-right: 20px;
              font-size: 13.5px; color: {TEXT_3}; background: transparent; }}
#tabButton:hover {{ color: {TEXT}; }}
#tabButton:checked {{ color: {TEXT}; border-bottom: 2px solid {INK}; }}
#chip {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 9px; padding: 8px 10px;
         font-size: 12.5px; color: {TEXT_2}; }}
#chip:hover {{ border-color: #C9C2B2; color: {TEXT}; }}
#chip:checked {{ background: {ACCENT_SOFT}; border: 1px solid {ACCENT}; color: {TEXT}; font-weight: 600; }}

#settingsNav {{ background: {PAPER}; border-right: 1px solid {BORDER}; }}

QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 10px; background: {SURFACE}; top: -1px; }}
QTabBar::tab {{ border: none; border-bottom: 2px solid transparent; padding: 7px 2px; margin: 0 18px 6px 0;
                font-size: 13px; color: {TEXT_3}; background: transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {INK}; }}
QTextBrowser {{ background: {SURFACE}; border: none; padding: 10px; font-size: 13px; }}

QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; padding: 5px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {CARD}; }}
QToolTip {{ background: {INK}; color: white; border: none; padding: 6px 8px; border-radius: 6px; }}
"""


def icon_font(pixel_size: int) -> QFont:
    font = QFont()
    font.setFamilies([FONT_ICON, "Segoe MDL2 Assets"])
    font.setPixelSize(pixel_size)
    return font


def glyph_pixmap(glyph: str, size: int = 16, color: str = TEXT_2) -> QPixmap:
    """One icon of Windows' icon font as a crisp pixmap (drawn 3x and scaled by Qt on high-DPI screens)."""
    scale = 3
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(scale)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setFont(icon_font(size - 1))
    p.setPen(QColor(color))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, glyph)
    p.end()
    return pm


@lru_cache(maxsize=64)          # drawn once: a long list asks for the same icons hundreds of times
def glyph_icon(glyph: str, size: int = 16, color: str = TEXT_2, checked_color: str = "") -> QIcon:
    icon = QIcon()
    icon.addPixmap(glyph_pixmap(glyph, size, color), QIcon.Normal, QIcon.Off)
    icon.addPixmap(glyph_pixmap(glyph, size, checked_color or color), QIcon.Normal, QIcon.On)
    return icon


def logo_pixmap(size: int = 64) -> QPixmap:
    """Ink squircle holding three lagoon 'flow' bars (short, tall, short)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), size * 0.28, size * 0.28)
    p.fillPath(path, QColor(INK))
    grad = QLinearGradient(0, size * 0.2, 0, size * 0.8)
    grad.setColorAt(0, QColor(LAGOON_MINT))
    grad.setColorAt(1, QColor(LAGOON_BRIGHT))
    bar_w = size * 0.12
    for i, h in enumerate((0.30, 0.56, 0.38)):
        x = size * (0.27 + i * 0.19)
        bh = size * h
        p.setBrush(grad)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(x - bar_w / 2, (size - bh) / 2, bar_w, bh), bar_w / 2, bar_w / 2)
    p.end()
    return pm


def app_icon() -> QIcon:
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(logo_pixmap(s))
    return icon
