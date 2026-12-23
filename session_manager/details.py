"""Selected session metadata and inline actions. The actions stay outside the scroller."""

from datetime import datetime
from math import ceil

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QKeySequence, QTextOption
from PyQt5.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QShortcut,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .catalog import hint
from .design import DANGER, INK, MUTED, agent_logo, button, font, icon, label, size_text, text_font
from .listing import workspace_text
from .model import LABELS, title_text
from .storage import Refused


def timestamp(value):
    try:
        return datetime.fromtimestamp(value).strftime("%Y-%m-%d  %H:%M") if value else "—"
    except (OSError, OverflowError, ValueError):
        return "—"


class WrappedText(QTextEdit):
    """Keep unbroken IDs and Windows paths selectable, even in a narrow pane."""

    def __init__(self, face, wrap=QTextOption.WrapAnywhere):
        super().__init__()
        self.setReadOnly(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFont(face)
        self.setStyleSheet("background:transparent; color:" + INK)
        self.setWordWrapMode(wrap)
        self.document().setDocumentMargin(0)
        self.document().documentLayout().documentSizeChanged.connect(
            lambda size: self.setFixedHeight(ceil(size.height()))
        )

    def wheelEvent(self, event):
        event.ignore()  # The surrounding metadata pane owns the scrollbar.


class Details(QFrame):
    rename_requested = pyqtSignal(object, str)
    delete_requested = pyqtSignal()
    copy_requested = pyqtSignal()
    cancelled = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setObjectName("details")
        self.setAccessibleName("会话详情")
        self.item = None
        self.editing = False
        self.busy = False
        area = QVBoxLayout(self)
        area.setContentsMargins(28, 26, 26, 24)
        area.setSpacing(14)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.metadata())
        area.addWidget(self.scroll, 1)
        self.note = label("", 13, MUTED)
        self.note.setWordWrap(True)
        area.addWidget(self.note)
        actions = QHBoxLayout()
        actions.setSpacing(12)
        self.rename = button("重命名", self.begin_edit, "edit", "primary")
        self.remove = button("删除", self.delete_requested, "bin", "remove")
        self.cancel = button("取消", self.cancel_edit)
        self.save = button("保存名称", self.submit, "done", "primary")
        for control in (self.rename, self.remove, self.cancel, self.save):
            control.setFixedHeight(42)
            actions.addWidget(control, 1)
        area.addLayout(actions)
        QShortcut(QKeySequence("Esc"), self, activated=self.cancel_edit, context=Qt.WidgetWithChildrenShortcut)
        self.editor.textChanged.connect(self.validate)
        self.editor.returnPressed.connect(self.submit)
        self.set_item(None)

    def metadata(self):
        body = QWidget()
        area = QVBoxLayout(body)
        area.setContentsMargins(0, 0, 6, 0)
        area.setSpacing(0)
        origin = QHBoxLayout()
        origin.setSpacing(9)
        self.logo = QLabel()
        self.logo.setFixedSize(22, 22)
        origin.addWidget(self.logo)
        self.source = label("", 14, "#CFD6E2", True)
        origin.addWidget(self.source, 1)
        area.addLayout(origin)
        area.addSpacing(18)
        self.title = WrappedText(font(22, True), QTextOption.WrapAtWordBoundaryOrAnywhere)
        area.addWidget(self.title)
        self.editor = QLineEdit()
        self.editor.setAccessibleName("新名称")
        self.editor.setFont(font(16))
        self.editor.setMinimumHeight(44)
        area.addWidget(self.editor)
        area.addSpacing(24)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(15)
        grid.setColumnMinimumWidth(0, 68)
        grid.setColumnStretch(1, 1)
        self.state, self.updated, self.usage = label(""), label(""), label("")
        self.path = WrappedText(font(14))
        self.sid = WrappedText(font(14, family="Consolas"), QTextOption.WrapAtWordBoundaryOrAnywhere)
        values = (self.state, self.updated, self.usage, self.path, self.sid)
        for i, (key, value) in enumerate(zip(("状态", "最近更新", "文件占用", "工作区", "完整 ID"), values)):
            value.setAccessibleName(key)
            grid.addWidget(label(key, 14, MUTED), i, 0, Qt.AlignTop)
            grid.addWidget(value, i, 1, 1, 1 if value is self.sid else 2)
        self.copy_id = button("", self.copy_requested, "copy", "quiet")
        self.copy_id.setFixedSize(28, 26)
        self.copy_id.setAccessibleName("复制完整会话 ID")
        self.copy_id.setToolTip("复制完整会话 ID（Ctrl+C）")
        grid.addWidget(self.copy_id, 4, 2, Qt.AlignTop)
        area.addLayout(grid)
        area.addStretch()
        return body

    def set_item(self, item):
        self.item = item
        # A press that began on a different selection must not fire on release.
        for control in (self.rename, self.remove, self.save, self.cancel):
            control.setDown(False)
        self.editor.clear()
        self.set_editing(False)
        if not item:
            self.logo.clear()
            for value in (self.title, self.source, self.state, self.updated, self.usage, self.path, self.sid):
                value.clear()
            return
        self.logo.setPixmap(agent_logo(item.agent).pixmap(22, 22))
        self.source.setText("   ·   ".join(filter(None, (LABELS[item.agent], item.profile))))
        self.title.setFont(text_font(item.title, 22, True))
        self.title.setPlainText(item.title)
        self.state.setText(item.state)
        self.updated.setText(timestamp(item.updated))
        self.usage.setText(size_text(item.size) if item.size else "—")
        workspace = workspace_text(item.project)
        self.path.setFont(text_font(workspace))
        self.path.setPlainText(workspace)
        self.sid.setPlainText(item.sid)
        self.remove.setText("删除这条残留" if item.is_residue else "删除")
        self.remove.setIcon(icon("bin", DANGER) if item.can_delete else icon("lock", MUTED))
        self.remove.setToolTip("" if item.can_delete else hint(item))
        self.scroll.verticalScrollBar().setValue(0)

    def set_busy(self, busy):
        self.busy = busy
        self.rename.setEnabled(not busy and bool(self.item and self.item.can_rename))
        self.remove.setEnabled(not busy and bool(self.item and self.item.can_delete))

    def set_editing(self, editing):
        self.editing = editing
        self.title.setVisible(not editing)
        self.rename.setVisible(not editing and bool(self.item and not self.item.is_residue))
        self.remove.setVisible(not editing)
        self.editor.setVisible(editing)
        self.save.setVisible(editing)
        self.cancel.setVisible(editing)
        self.set_busy(self.busy)
        self.validate()

    def begin_edit(self):
        if not self.rename.isEnabled() or self.editing:
            return
        self.editor.setText(self.item.title)
        self.set_editing(True)
        self.scroll.verticalScrollBar().setValue(0)
        self.editor.setFocus()
        self.editor.selectAll()

    def cancel_edit(self):
        if self.editing:
            self.set_editing(False)
            self.cancelled.emit()

    def validate(self):
        text = hint(self.item) if self.item else ""
        color = MUTED
        self.save.setEnabled(False)
        if self.editing:
            self.editor.setFont(text_font(self.editor.text(), 16))
            try:
                title = title_text(self.editor.text())
            except Refused as exc:
                text, color = str(exc), DANGER
            else:
                self.save.setEnabled(title != self.item.title)
                text = "按 Enter 保存，按 Esc 取消。"
        self.note.setText(text)
        self.note.setStyleSheet(f"color:{color};background:transparent;")

    def submit(self):
        if self.editing and self.save.isEnabled() and not self.busy:
            title = title_text(self.editor.text())
            self.set_editing(False)
            self.rename_requested.emit(self.item, title)
