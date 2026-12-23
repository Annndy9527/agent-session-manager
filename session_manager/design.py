"""Shared color, typography and vector icons for the Windows UI."""

import ctypes
import sys
from functools import cache

from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QColor, QIcon, QPixmap, QPainter, QFont, QFontMetrics
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import QApplication, QLabel, QPushButton

APP_NAME = "Agent Sessions Manager"
INK = "#F0F1F5"
MUTED = "#A9B2C1"
ACCENT = "#ADC6FF"
DANGER = "#FFA39D"
AGENT_LOGOS = {
    "claude": ("CC", "#AD4E29"),
    "agy": ("A", "#2454B0"),
    "codex": ("CX", "#506582"),
    "zcode": ("Z", "#6144B8"),
}

SHAPES = {
    "logo": "M4 7L12 3L20 7L12 11Z M4 12L12 16L20 12 M4 17L12 21L20 17",
    "bin": "M3 6H21 M9 6V3H15V6 M5.5 6L7 21H17L18.5 6 M10 10V17 M14 10V17",
    "refresh": "M20 11A8 8 0 0 0 6 6L4 9 M4 4V9H9 M4 13A8 8 0 0 0 18 18L20 15 M20 20V15H15",
    "edit": "M14 5L19 10 M4 20L9 19L21 7Q22 6 21 5L19 3Q18 2 17 3L5 15Z",
    "copy": "M8 8H20V21H8Z M4 16V3H16",
    "lock": "M5 10H19V21H5Z M8 10V7A4 4 0 0 1 16 7V10 M12 14V17",
    "done": "M4 12L10 18L20 6",
}


@cache
def agent_logo(agent):
    """Draw initials locally without redistributing vendor artwork."""
    initials, color = AGENT_LOGOS[agent]
    pixmap = QPixmap(40, 40)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(pixmap.rect(), 9, 9)
    painter.setPen(Qt.white)
    painter.setFont(font(20 if len(initials) == 2 else 26, True, "Segoe UI"))
    painter.drawText(pixmap.rect(), Qt.AlignCenter, initials)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def dark_caption(window):
    """Request a native dark title bar, keeping the system frame and snap controls."""
    if sys.platform == "win32" and QApplication.platformName() == "windows":
        enabled = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(int(window.winId())), 20, ctypes.byref(enabled), ctypes.sizeof(enabled)
        )


@cache
def icon(name, color=INK, size=18):
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{SHAPES[name]}" fill="none" stroke="{color}" '
        f'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


@cache
def font(px=14, bold=False, family="Microsoft YaHei UI", *, fallback=False):
    result = QFont(family)
    result.setPixelSize(px)
    result.setWeight(QFont.Bold if bold else QFont.Normal)
    # Qt 5 eagerly discovers Windows fallback fonts even for simple labels.
    if sys.platform == "win32":
        result.setStyleStrategy(QFont.PreferDefault if fallback else QFont.NoFontMerging)
    return result


def text_font(text, px=14, bold=False):
    face = font(px, bold)
    metrics = QFontMetrics(face)
    if any(not metrics.inFontUcs4(ord(c)) for c in text):
        return font(px, bold, fallback=True)
    return face


def label(text, px=14, color=INK, bold=False):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(text)
    w.setFont(text_font(text, px, bold))
    w.setStyleSheet(f"color:{color};background:transparent;")
    return w


def button(text, slot, name=None, kind="normal"):
    w = QPushButton(text)
    w.setObjectName(kind)
    w.setCursor(Qt.PointingHandCursor)
    w.setMinimumHeight(36)
    if name:
        color = {"primary": "#1A2B4A", "danger": "white", "remove": DANGER}.get(kind, INK)
        w.setIcon(icon(name, color))
        w.setIconSize(QSize(16, 16))
    w.clicked.connect(slot)
    return w


def size_text(count):
    if count < 1024:
        return f"{count} B"
    for unit in ("KiB", "MiB", "GiB", "TiB"):
        count = count / 1024
        if count < 1024:
            return f"{count:.1f} {unit}"
    return f"{count:.1f} TiB"


STYLE = """
QWidget {color:#F0F1F5;}
QMainWindow, QDialog, QMessageBox, QListView {background:#1D2026;}
QFrame#top {background:#1D2026; border-bottom:1px solid #373B44;}
QFrame#details {background:#23272E; border-left:1px solid #363B44;}
QFrame#footer {background:#23272E; border-top:1px solid #363B44;}
QFrame#rule {background:#3B404A; border:0;}
QPushButton {background:#2A2F37; border:1px solid #414752; border-radius:7px; padding:0 12px;}
QPushButton:hover {background:#343A45; border-color:#555F70;}
QPushButton:focus {border-color:#A7BDEB;}
QPushButton:pressed {background:#1C2027;}
QPushButton#view {background:transparent; border:0; border-bottom:2px solid transparent;
                  border-radius:0; padding:0;}
QPushButton#view:hover, QPushButton#view:focus {background:#282D36;}
QPushButton#view:checked {border-bottom:2px solid #ADC6FF;}
QPushButton#primary {color:#1A2B4A; background:#DBE6FF; border:1px solid #DBE6FF;}
QPushButton#primary:hover, QPushButton#primary:focus {background:#EFF4FF; border-color:#FFFFFF;}
QPushButton#primary:pressed {background:#B6CDFC;}
QPushButton#remove {color:#FFA39D; background:transparent; border-color:#514146;}
QPushButton#remove:hover, QPushButton#remove:focus {background:#472E34; border-color:#9B5558;}
QPushButton#danger {color:white; background:#B63540; border-color:#B63540; padding:0 18px;}
QPushButton#danger:hover, QPushButton#danger:focus {background:#C6414C; border-color:#FFB5AD;}
QPushButton#quiet {background:transparent; color:#CDDAF4; border:1px solid transparent; padding:0 5px;}
QPushButton#quiet:hover, QPushButton#quiet:focus {background:#333B48; border-color:#586477;}
QPushButton#primary:disabled, QPushButton#danger:disabled,
QPushButton#remove:disabled, QPushButton:disabled
  {color:#8E98A8; background:#242830; border:1px solid #373C45;}
QLineEdit, QPlainTextEdit {
 background:#1A1D23; border:1px solid #424B59; border-radius:6px; padding:7px 10px;
 selection-background-color:#466396; selection-color:white;
}
QLineEdit:focus {border-color:#ADC6FF;}
QListView {border:0; outline:0; padding:8px;}
QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {background:transparent; border:0;}
QScrollBar:vertical {border:none; background:transparent; width:8px; margin:0;}
QScrollBar::handle:vertical {background:#454C59; min-height:30px; border-radius:4px;}
QScrollBar::handle:vertical:hover {background:#636F81;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QToolTip {background:#333944; color:#F0F1F5; border:1px solid #4C5360; padding:5px;}
QProgressBar {background:#2A2F37; border:none;}
QProgressBar::chunk {background:#9EB9EB;}
"""
