"""The two independent filters for the session list."""

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QPushButton, QWidget

from .design import ACCENT, AGENT_LOGOS, MUTED, agent_logo, font, label


class FilterButton(QPushButton):
    def __init__(self, key, caption, source):
        super().__init__()
        self.setObjectName("source" if source else "state")
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        self.setFixedHeight(36 if source else 48)
        self.setAccessibleName(caption)
        box = QHBoxLayout(self)
        box.setContentsMargins(8, 0, 7, 0)
        box.setSpacing(6)
        if key in AGENT_LOGOS:
            mark = QLabel()
            mark.setPixmap(agent_logo(key).pixmap(18, 18))
            box.addWidget(mark)
        self.caption = label(caption, 13 if source else 14, "#405568", True)
        self.count = label("", 12, MUTED)
        # Keep the buttons stationary when switching between one- and three-digit counts.
        self.count.setMinimumWidth(self.count.fontMetrics().horizontalAdvance("888"))
        box.addWidget(self.caption)
        box.addWidget(self.count)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.toggled.connect(self.highlight)

    def sizeHint(self):
        return self.layout().sizeHint()

    def highlight(self, checked):
        self.caption.setStyleSheet(f"color:{ACCENT if checked else '#405568'}; background:transparent")
        self.count.setStyleSheet(f"color:{ACCENT if checked else MUTED}; background:transparent")


class FilterBar(QWidget):
    changed = pyqtSignal()

    def __init__(self, choices, *, sources=False):
        super().__init__()
        self.choices = choices
        self.group = QButtonGroup(self)
        self.buttons = {}
        self.setAccessibleName("会话来源" if sources else "会话状态")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4 if sources else 8)
        for key, caption in choices.items():
            tab = FilterButton(key, caption, sources)
            self.buttons[key] = tab
            self.group.addButton(tab)
            layout.addWidget(tab)
        self.reset()
        self.group.buttonClicked.connect(self.changed)

    @property
    def current(self):
        return next(key for key, tab in self.buttons.items() if tab.isChecked())

    def reset(self):
        next(iter(self.buttons.values())).setChecked(True)

    def counts(self, totals):
        for key, caption in self.choices.items():
            tab = self.buttons[key]
            count = totals[key]
            tab.count.setText(str(count))
            tab.setAccessibleName(f"{caption}，{count} 条")
            tab.setToolTip(f"显示{caption}的记录，共 {count} 条")
