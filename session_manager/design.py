"""Shared color, typography and vector icons for the Windows UI."""

from functools import cache

from PyQt5.QtCore import Qt, QSize
from PyQt5.QtGui import QColor, QIcon, QPixmap, QPainter, QFont
from PyQt5.QtSvg import QSvgRenderer
from PyQt5.QtWidgets import QLabel, QPushButton

INK = "#19293A"
MUTED = "#5E7084"
ACCENT = "#066F63"
DANGER = "#BB3D41"
AGENT_LOGOS = {
    "claude": ("CC", "#AD4E29"),
    "agy": ("A", "#2454B0"),
    "codex": ("CX", INK),
    "zcode": ("Z", "#6144B8"),
}
STATUS = {
    "只读": "#A24C15",
    "使用中": "#A24C15",
    "本地": "#0B7561",
    "已归档": "#4B6385",
    "未归档": "#0B7561",
}

SHAPES = {
    "logo": "M4 7L12 3L20 7L12 11Z M4 12L12 16L20 12 M4 17L12 21L20 17",
    "bin": "M3 6H21 M9 6V3H15V6 M5.5 6L7 21H17L18.5 6 M10 10V17 M14 10V17",
    "refresh": "M20 11A8 8 0 0 0 6 6L4 9 M4 4V9H9 M4 13A8 8 0 0 0 18 18L20 15 M20 20V15H15",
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
def font(px=14, bold=False, family="Microsoft YaHei UI"):
    result = QFont(family)
    result.setPixelSize(px)
    result.setWeight(QFont.Bold if bold else QFont.Normal)
    return result


def label(text, px=14, color=INK, bold=False):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(text)
    w.setFont(font(px, bold))
    w.setStyleSheet(f"color:{color};background:transparent;")
    return w


def button(text, slot, name=None, kind="normal"):
    w = QPushButton(text)
    w.setObjectName(kind)
    w.setCursor(Qt.PointingHandCursor)
    w.setMinimumHeight(36)
    if name:
        w.setIcon(icon(name, {"primary": "white", "danger": "white", "remove": DANGER}.get(kind, INK)))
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
QWidget {color:#19293A;}
QMainWindow, QDialog {background:white;}
QFrame#top {background:#F5F8FA; border-bottom:1px solid #DEE6EB;}
QFrame#footer {background:#F6F9FA; border-top:1px solid #DCE5E9;}
QFrame#rule {background:#D7DFE4; border:0;}
QPushButton {background:white; border:1px solid #D1DCE3; border-radius:6px; padding:0 12px;}
QPushButton:hover {background:#F2F7FB; border-color:#A1B4C2;}
QPushButton:focus {border-color:#087B71;}
QPushButton:pressed {background:#E5ECEF;}
QPushButton#source {background:transparent; border:1px solid transparent; padding:0;}
QPushButton#source:hover {background:#E8EFF2;}
QPushButton#source:checked {background:#DCEFEB; color:#075E54; border-color:#C1E0D8;}
QPushButton#source:focus {border-color:#087B71;}
QPushButton#state {background:transparent; border:0; border-bottom:3px solid transparent; border-radius:0;
                    padding:0;}
QPushButton#state:hover, QPushButton#state:focus {background:#F2F7F6; color:#066F63;}
QPushButton#state:checked {color:#066F63; border-bottom:3px solid #087B71;}
QPushButton#primary {color:white; background:#066F63; border:none; padding:0 17px;}
QPushButton#primary:hover, QPushButton#primary:focus {background:#045B52;}
QPushButton#remove {color:#B2343C; background:white; border-color:#ECCACD;}
QPushButton#remove:hover, QPushButton#remove:focus {background:#FFF0F1;}
QPushButton#danger {color:white; background:#B63540; border:none; padding:0 18px;}
QPushButton#danger:hover, QPushButton#danger:focus {background:#A52834;}
QPushButton#quiet {background:transparent; color:#3C556F; border:1px solid transparent; padding:0 5px;}
QPushButton#quiet:hover, QPushButton#quiet:focus {background:#E7EEF1; border-color:#CFDBE2;}
QPushButton#primary:disabled, QPushButton#danger:disabled, QPushButton:disabled
  {color:#8B99A7; background:#F2F4F6; border:1px solid #E7EBF1;}
QLineEdit,QPlainTextEdit {
 background:white; border:1px solid #CBD7E0; border-radius:6px; padding:7px 10px;
 selection-background-color:#0A8078; selection-color:white;
}
QLineEdit:focus {border:1px solid #0B887B;}
QTableView {background:white; border:0; outline:0;}
QHeaderView {background:#F1F5F7; border:0;}
QHeaderView::section {background:#F1F5F7; color:#4B6177; border:0; padding:0 12px;}
QPlainTextEdit {background:#F7F9FC; padding:9px;}
QScrollBar:vertical {border:none; background:transparent; width:10px; margin:0;}
QScrollBar::handle:vertical {background:#C4D0D9; min-height:30px; border-radius:4px;}
QScrollBar::handle:vertical:hover {background:#99ADB8;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QToolTip {background:#202F43; color:white; border:none; padding:5px;}
QProgressBar {background:#E7F0F0; border:none;}
QProgressBar::chunk {background:#129688;}
"""
