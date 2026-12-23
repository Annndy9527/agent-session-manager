"""Single row of mutually exclusive session and residue views."""

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from .catalog import VIEWS
from .design import ACCENT, AGENT_LOGOS, MUTED, agent_logo, label


class FilterButton(QPushButton):
    def __init__(self, key, caption):
        super().__init__()
        self.setObjectName("view")
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        self.setFixedHeight(36)
        self.setAccessibleName(caption)
        box = QHBoxLayout(self)
        if key in AGENT_LOGOS:
            mark = QLabel()
            mark.setPixmap(agent_logo(key).pixmap(18, 18))
            box.addWidget(mark)
        self.caption = label(caption, 14, "#405568", True)
        self.count = label("", 13, MUTED)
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

    def __init__(self):
        super().__init__()
        self.group = QButtonGroup(self)
        self.buttons = {}
        self.setAccessibleName("会话来源与残留")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        for key, caption in VIEWS.items():
            if key == "residues":
                divider = QFrame()
                divider.setObjectName("rule")
                divider.setFixedSize(1, 20)
                layout.addWidget(divider, 0, Qt.AlignVCenter)
            tab = FilterButton(key, caption)
            self.buttons[key] = tab
            self.group.addButton(tab)
            layout.addWidget(tab)
        self.set_compact(False)
        self.reset()
        self.group.buttonClicked.connect(self.changed)

    def set_compact(self, compact):
        padding = 4 if compact else 9
        for tab in self.buttons.values():
            box = tab.layout()
            box.setContentsMargins(padding, 0, padding, 0)
            box.setSpacing(4 if compact else 6)

    @property
    def current(self):
        return next(key for key, tab in self.buttons.items() if tab.isChecked())

    def reset(self):
        next(iter(self.buttons.values())).setChecked(True)

    def counts(self, totals):
        for key, caption in VIEWS.items():
            tab = self.buttons[key]
            count = totals[key]
            tab.count.setText(str(count))
            tab.setAccessibleName(f"{caption}，{count} 条")
            scope = "全部来源的残留" if key == "residues" else f"{caption}的会话"
            tab.setToolTip(f"显示{scope}，共 {count} 条")
