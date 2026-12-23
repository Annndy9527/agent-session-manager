"""A virtualized session list. Selection is by native identity, never by title."""

from html import escape

from PyQt5.QtCore import QAbstractListModel, QRect, QSize, Qt
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import QAbstractItemView, QListView, QStyle, QStyledItemDelegate

from .design import INK, MUTED, agent_logo, font, text_font
from .model import LABELS


def workspace_text(path: str) -> str:
    """Format a native workspace for display without changing its stored path."""
    if not path:
        return "未记录工作区"
    if path[:8].upper() == "\\\\?\\UNC\\":
        return "\\\\" + path[8:]
    path = path.removeprefix("\\\\?\\")
    return path.replace("/", "\\") if path[1:2] == ":" else path


class Rows(QAbstractListModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return
        row = self.rows[index.row()]
        if role == Qt.UserRole:
            return row
        if role == Qt.DisplayRole:
            return row.title
        if role == Qt.AccessibleTextRole:
            return f"{LABELS[row.agent]}，{row.title}，{row.state}，{row.sid[-8:]}"
        if role == Qt.ToolTipRole:
            return "<br>".join(escape(s) for s in (row.title, workspace_text(row.project), row.sid))


class DrawRow(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(0, 72)

    def paint(self, painter, option, index):
        item = index.data(Qt.UserRole)
        box = option.rect
        painter.save()
        painter.setClipRect(box)
        painter.setRenderHint(QPainter.Antialiasing)
        selected = index == self.parent().currentIndex()
        if selected or option.state & QStyle.State_MouseOver:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#343E50" if selected else "#282D35"))
            painter.drawRoundedRect(box.adjusted(1, 1, -1, -1), 9, 9)

        x, y = box.x() + 54, box.y()
        w = box.width() - 70
        agent_logo(item.agent).paint(painter, box.x() + 16, y + 24, 24, 24)
        painter.setFont(text_font(item.title, 16, True))
        painter.setPen(QColor(INK))
        title = painter.fontMetrics().elidedText(item.title, Qt.ElideMiddle, w)
        painter.drawText(QRect(x, y + 10, w, 26), Qt.AlignVCenter | Qt.AlignLeft, title)

        painter.setPen(QColor("#C2CCDB" if selected else MUTED))
        painter.setFont(font(13, family="Consolas"))
        short_id = item.sid[-8:]
        id_width = painter.fontMetrics().horizontalAdvance(short_id) + 2
        painter.drawText(QRect(x, y + 37, id_width, 22), Qt.AlignVCenter | Qt.AlignLeft, short_id)
        painter.setFont(font(13))
        painter.drawText(QRect(x + id_width, y + 37, 18, 22), Qt.AlignCenter, "·")
        path = QRect(x + id_width + 18, y + 37, w - id_width - 18, 22)
        workspace = workspace_text(item.project)
        painter.setFont(text_font(workspace, 13))
        text = painter.fontMetrics().elidedText(workspace, Qt.ElideMiddle, path.width())
        painter.drawText(path, Qt.AlignVCenter | Qt.AlignLeft, text)
        painter.restore()


class SessionList(QListView):
    def __init__(self):
        super().__init__()
        self.setModel(Rows(self))
        self.setItemDelegate(DrawRow(self))
        self.setAccessibleName("会话列表")
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    @property
    def rows(self):
        return self.model().rows

    def selected(self):
        return self.currentIndex().data(Qt.UserRole)

    def set_rows(self, rows, reset_position=False):
        previous = self.selected()
        old_row = self.currentIndex().row()
        offset = self.verticalScrollBar().value()
        self.model().replace(rows)
        if not rows:
            return
        target = 0
        if previous and not reset_position:
            target = next(
                (i for i, item in enumerate(rows) if item.key == previous.key),
                min(old_row, len(rows) - 1),
            )
        self.setCurrentIndex(self.model().index(target))
        if reset_position:
            self.scrollToTop()
        elif target == old_row:
            self.verticalScrollBar().setValue(offset)
