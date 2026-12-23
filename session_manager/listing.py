"""Session table. A command is bound to a particular record, never to a title."""

from datetime import datetime

from PyQt5.QtCore import QAbstractTableModel, QRect, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFontMetrics, QPainter
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QStyledItemDelegate,
    QTableView,
)

from .catalog import Action, actions_for, hint
from .design import ACCENT, INK, MUTED, STATUS, agent_logo, font, size_text
from .model import LABELS

ACTION_COLUMN = 5


def workspace_text(path: str) -> str:
    """Format a native workspace for display without changing its stored path."""
    if not path:
        return "未记录工作区"
    if path[:8].upper() == "\\\\?\\UNC\\":
        return "\\\\" + path[8:]
    path = path.removeprefix("\\\\?\\")
    return path.replace("/", "\\") if path[1:2] == ":" else path


def when(timestamp):
    if not timestamp:
        return "—"
    try:
        dt = datetime.fromtimestamp(timestamp)
    except (OSError, OverflowError, ValueError):
        return "—"
    today = datetime.today()
    return dt.strftime(
        "今天 %H:%M"
        if dt.date() == today.date()
        else "%m-%d %H:%M" if dt.year == today.year else "%Y-%m-%d"
    )


class Rows(QAbstractTableModel):
    headers = ("会话与工作区", "来源", "状态", "最近更新", "文件占用", "操作")

    def __init__(self, parent):
        super().__init__(parent)
        self.rows = []

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=None):
        return len(self.rows)

    def columnCount(self, parent=None):
        return len(self.headers)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return
        r = self.rows[index.row()]
        if role == Qt.TextAlignmentRole and index.column() == 4:
            return Qt.AlignRight | Qt.AlignVCenter
        if role == Qt.UserRole:
            return r
        if role == Qt.ToolTipRole:
            return f"{r.title}\n{LABELS[r.agent]} · {r.state}\n{r.sid} · {workspace_text(r.project)}\n{hint(r)}".strip()
        if role in (Qt.DisplayRole, Qt.AccessibleTextRole):
            return (
                r.title,
                LABELS[r.agent],
                r.state,
                when(r.updated),
                size_text(r.size) if r.size else "—",
                "、".join(a.value for a in actions_for(r) if a == Action.RENAME or r.can_delete),
            )[index.column()]

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.headers[section]
        if orientation == Qt.Horizontal and role == Qt.TextAlignmentRole and section == 4:
            return Qt.AlignRight | Qt.AlignVCenter


class DrawRow(QStyledItemDelegate):
    def __init__(self, table):
        super().__init__(table)
        self.table = table

    def paint(self, painter, option, index):
        rect = option.rect
        x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
        row = index.data(Qt.UserRole)
        col = index.column()
        selected = self.table.currentIndex().row() == index.row()
        painter.save()
        painter.setClipRect(rect)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(
            rect,
            QColor("#EAF6F3" if selected else "#F5F8FA" if self.table.hover == index.row() else "white"),
        )
        painter.fillRect(x, y + h - 1, w, 1, QColor("#E8EDF1"))

        def text(box, msg, px, color, bold=False, align=Qt.AlignLeft, mode=Qt.ElideRight):
            face = font(px, bold)
            painter.setFont(face)
            painter.setPen(QColor(color))
            painter.drawText(
                box, Qt.AlignVCenter | align, QFontMetrics(face).elidedText(msg, mode, box.width())
            )

        if col == 0:
            if selected:
                painter.fillRect(x, y + 7, 3, h - 14, QColor(ACCENT))
            text(QRect(x + 14, y + 10, w - 26, 26), row.title, 16, INK, True, mode=Qt.ElideMiddle)
            # Keep the ID and separator intact when the workspace needs eliding.
            short_id = row.sid[-8:]
            id_width = QFontMetrics(font(13)).horizontalAdvance(short_id) + 2
            text(QRect(x + 14, y + 37, id_width, 22), short_id, 13, MUTED)
            text(QRect(x + 14 + id_width, y + 37, 18, 22), "·", 13, MUTED, align=Qt.AlignCenter)
            path_box = QRect(x + 32 + id_width, y + 37, w - 44 - id_width, 22)
            text(path_box, workspace_text(row.project), 13, MUTED, mode=Qt.ElideMiddle)
        elif col == 1:
            agent_logo(row.agent).paint(painter, x + 12, y + (h - 19) // 2, 19, 19)
            text(QRect(x + 37, y, w - 37, h), LABELS[row.agent], 13, INK)
        elif col == 2:
            color = STATUS.get(row.state, MUTED)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(x + 12, y + h // 2 - 3, 6, 6)
            text(rect.adjusted(26, 0, -2, 0), row.state, 13, color)
        elif col == 4:
            text(rect.adjusted(0, 0, -14, 0), index.data(), 13, "#425570", align=Qt.AlignRight)
        elif col == ACTION_COLUMN:
            for action, box in action_boxes(rect, row):
                enabled = action == Action.RENAME or row.can_delete
                hover = enabled and self.table.hot == (index.row(), action)
                color = ACCENT if action == Action.RENAME else "#BB3542" if enabled else "#8B99A7"
                painter.setPen(
                    QColor(
                        color
                        if hover
                        else (
                            "#B8D9D2" if action == Action.RENAME else "#EDC9CF" if enabled else "#E4E9ED"
                        )
                    )
                )
                painter.setBrush(
                    QColor(
                        "#D9F0E9"
                        if hover and action == Action.RENAME
                        else "#FFECEE" if hover else "white" if enabled else "#F4F6F8"
                    )
                )
                painter.drawRoundedRect(box.adjusted(0, 0, -1, -1), 5, 5)
                text(box, action.value, 13, color, align=Qt.AlignCenter)
            if not actions_for(row):
                text(rect.adjusted(12, 0, -5, 0), "只读", 13, MUTED)
        else:
            text(rect.adjusted(12, 0, -1, 0), index.data(), 13, "#425570")
        painter.restore()


def action_boxes(rect, item):
    x = rect.left() + 12
    for action in actions_for(item):
        width = 66 if action == Action.RENAME else 58
        yield action, QRect(x, rect.center().y() - 15, width, 32)
        x += width + 10


class SessionTable(QTableView):
    requested = pyqtSignal(object, object)

    def __init__(self):
        super().__init__()
        self.hover = -1
        self.hot = self.pressed_action = None
        self.data_model = Rows(self)
        self.setModel(self.data_model)
        self.setItemDelegate(DrawRow(self))
        self.setMouseTracking(True)
        self.setAccessibleName("会话列表")
        self.setTabKeyNavigation(False)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setShowGrid(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(72)
        top = self.horizontalHeader()
        top.setFixedHeight(38)
        top.setFont(font(12, True))
        top.setDefaultAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        top.setSectionResizeMode(QHeaderView.Fixed)
        top.setSectionResizeMode(0, QHeaderView.Stretch)
        for col, size in enumerate((140, 90, 116, 104, 166), 1):
            top.resizeSection(col, size)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_columns()

    def fit_columns(self):
        # A single-source page already identifies the source in the selected tab.
        self.setColumnHidden(
            4, self.width() < 934 and not self.isColumnHidden(1) and not self.isColumnHidden(2)
        )

    def set_rows(self, rows, *, single_source=False, residues=False):
        self.hover = -1
        self.hot = self.pressed_action = None
        self.viewport().unsetCursor()
        self.setColumnHidden(1, single_source)
        self.setColumnHidden(2, residues)
        self.horizontalHeader().resizeSection(ACTION_COLUMN, 98 if residues else 166)
        self.fit_columns()
        self.data_model.replace(rows)

    def hit(self, index, pos):
        if not index.isValid() or index.column() != ACTION_COLUMN:
            return None
        item = index.data(Qt.UserRole)
        for action, box in action_boxes(self.visualRect(index), item):
            if box.contains(pos) and (action == Action.RENAME or item.can_delete):
                return item, action

    def mousePressEvent(self, event):
        self.pressed_action = (
            self.hit(self.indexAt(event.pos()), event.pos()) if event.button() == Qt.LeftButton else None
        )
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        pressed, self.pressed_action = self.pressed_action, None
        super().mouseReleaseEvent(event)
        if (
            pressed
            and event.button() == Qt.LeftButton
            and self.hit(self.indexAt(event.pos()), event.pos()) == pressed
        ):
            self.requested.emit(*pressed)

    def mouseMoveEvent(self, event):
        index = self.indexAt(event.pos())
        hit = self.hit(index, event.pos())
        hot = (index.row(), hit[1]) if hit else None
        if index.row() != self.hover or hot != self.hot:
            self.hover, self.hot = index.row(), hot
            self.viewport().setCursor(Qt.PointingHandCursor if hot else Qt.ArrowCursor)
            self.viewport().update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.hover, self.hot = -1, None
        self.viewport().unsetCursor()
        self.viewport().update()
        super().leaveEvent(event)
