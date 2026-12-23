"""One view selector and commands bound to the displayed sessions."""

from __future__ import annotations

from PyQt5 import sip
from PyQt5.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, pyqtSignal
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QShortcut,
    QVBoxLayout,
    QWidget,
)

from .catalog import Action, actions_for, catalog, hint
from .controls import FilterBar
from .design import ACCENT, APP_NAME, MUTED, button, icon, label
from .dialogs import DeleteDialog, RenameDialog
from .listing import ACTION_COLUMN, SessionTable
from .model import LABELS, ResidueBatch
from .service import Manager


class Signals(QObject):
    completed = pyqtSignal(object, object)


class Task(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.signals = Signals()

    def run(self):
        try:
            result = self.fn()
        except Exception as error:
            self.signals.completed.emit(None, str(error) or type(error).__name__)
        else:
            self.signals.completed.emit(result, None)


class MainWindow(QMainWindow):
    def __init__(self, manager=None, start=True):
        super().__init__()
        self.manager = manager or Manager()
        self.rows, self.errors = [], []
        self.busy = False
        self.jobs = QThreadPool(self)
        self.jobs.setMaxThreadCount(1)
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icon("logo", ACCENT, 40))
        available = QApplication.primaryScreen().availableGeometry()
        self.setMinimumSize(920, 600)
        self.resize(min(1160, available.width() - 40), min(780, available.height() - 55))

        host = QWidget()
        self.setCentralWidget(host)
        main = QVBoxLayout(host)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        main.addWidget(self.build_header())
        self.placeholder = QWidget()
        empty = QVBoxLayout(self.placeholder)
        empty.addStretch()
        self.empty = label("正在读取本机会话…", 15, MUTED)
        empty.addWidget(self.empty, 0, Qt.AlignCenter)
        self.reset = button("显示全部会话", self.reset_filters)
        self.reset.hide()
        empty.addWidget(self.reset, 0, Qt.AlignCenter)
        empty.addStretch()
        main.addWidget(self.placeholder, 1)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(2)
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        main.addWidget(self.progress)
        main.addWidget(self.build_footer())
        # Start disk work while Qt initializes the table and native fonts.
        # Worker callbacks are queued to the GUI event loop.
        if start:
            self.refresh()
        self.table = SessionTable()
        self.table.selectionModel().currentRowChanged.connect(self.selection_changed)
        self.table.doubleClicked.connect(self.on_double_click)
        self.table.requested.connect(self.perform)
        main.insertWidget(1, self.table, 1)
        self.table.hide()
        self.selection_changed()

        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        for key in ("F2", "Delete", "Return", "Enter"):
            QShortcut(
                QKeySequence(key),
                self.table,
                activated=lambda k=key: self.shortcut(k),
                context=Qt.WidgetShortcut,
            )
        QShortcut(QKeySequence.Copy, self.table, activated=self.copy, context=Qt.WidgetShortcut)

    def build_header(self):
        frame = QFrame()
        frame.setObjectName("top")
        line = QHBoxLayout(frame)
        line.setContentsMargins(12, 10, 14, 10)
        line.setSpacing(8)
        self.source = FilterBar()
        self.source.changed.connect(self.change_filter)
        line.addWidget(self.source)
        line.addStretch()
        self.batch = button("清理全部残留", self.bulk, kind="remove")
        self.batch.hide()
        line.addWidget(self.batch)
        self.rescan = button("重新扫描", self.refresh, "refresh")
        self.rescan.setAccessibleName("重新扫描")
        self.rescan.setToolTip("重新读取四个来源的本机记录（F5）")
        line.addWidget(self.rescan)
        return frame

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Leave room for four-digit counts and the batch action on one line.
        compact = self.width() < 1080
        self.source.set_compact(compact)
        self.rescan.setText("" if compact else "重新扫描")

    def build_footer(self):
        frame = QFrame()
        frame.setObjectName("footer")
        row = QHBoxLayout(frame)
        row.setContentsMargins(18, 8, 16, 8)
        self.identity = label("", 12, MUTED)
        self.identity.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.identity.setToolTip("Ctrl+C 复制完整会话 ID")
        row.addWidget(self.identity)
        row.addStretch()
        self.note = label("", 13, MUTED)
        row.addWidget(self.note)
        self.badge = label("", 13, ACCENT, True)
        row.addWidget(self.badge)
        self.health = button("读取异常", self.show_status, kind="quiet")
        self.health.hide()
        row.addWidget(self.health)
        return frame

    def closeEvent(self, event):
        if self.busy:
            self.badge.setText("请等待本次操作结束")
            event.ignore()
        else:
            event.accept()

    def task(self, fn, callback, text, *, mutation=False, dialog=None):
        if self.busy:
            return
        self.busy = True
        self.badge.setText(text)
        self.progress.show()
        self.rescan.setEnabled(False)
        self.note.hide()
        job = Task(fn)

        def finish(result, error):
            self.busy = False
            self.rescan.setEnabled(True)
            self.note.show()
            self.progress.hide()
            self.badge.setText("")
            if dialog is not None and (sip.isdeleted(dialog) or not dialog.isVisible()):
                return
            if error:
                if dialog:
                    dialog.reject()
                self.message(
                    "操作未完成", error + ("\n将重新扫描，核对已执行的部分。" if mutation else "")
                )
                if mutation:
                    self.refresh()
            else:
                callback(result)
            if not self.busy and not dialog:
                (self.table if self.table.data_model.rows else self.rescan).setFocus()

        job.signals.completed.connect(finish, Qt.QueuedConnection)
        self.jobs.start(job)

    def message(self, title, text, info=False):
        dialog = QMessageBox(self)
        dialog.setWindowTitle(title)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setIcon(QMessageBox.Information if info else QMessageBox.Warning)
        dialog.setText(text)
        dialog.exec_()

    def show_status(self):
        self.message("读取异常", "\n".join(self.errors))

    def toast(self, msg):
        self.note.hide()
        self.badge.setText(msg)

        def clear():
            if self.badge.text() == msg:
                self.badge.clear()
                self.note.show()

        QTimer.singleShot(2800, clear)

    def refresh(self, *_, notification=""):
        def loaded(result):
            self.rows, self.errors = result
            self.health.setVisible(bool(self.errors))
            self.health.setToolTip("\n".join(self.errors))
            self.filter()
            if notification:
                self.toast(notification)

        self.task(self.manager.scan, loaded, "正在扫描…")

    def reset_filters(self):
        self.source.reset()
        self.change_filter()

    def change_filter(self):
        self.filter(reset_position=True)
        if self.table.data_model.rows:
            self.table.setFocus()

    def filter(self, *_, reset_position=False):
        view = self.source.current
        shown, counts = catalog(self.rows, view)
        self.source.counts(counts)
        residues = view == "residues"
        self.batch.setVisible(residues and bool(shown))
        message = "没有残留" if residues else "没有会话"
        if self.errors:
            message = "部分数据源读取失败，请查看右下角的读取异常。"
        self.empty.setText(message)
        self.reset.setVisible(view != "all" and counts["all"] > 0)
        self.placeholder.setVisible(not shown)
        previous = self.selected()
        current_row = self.table.currentIndex().row()
        bar = self.table.verticalScrollBar()
        offset = bar.value()
        self.table.setVisible(bool(shown))
        self.table.set_rows(shown, single_source=view in LABELS, residues=residues)
        if shown:
            target = 0
            if previous and not reset_position:
                target = next(
                    (i for i, item in enumerate(shown) if item.key == previous.key),
                    min(current_row, len(shown) - 1),
                )
            self.table.selectRow(target)
            if reset_position:
                self.table.scrollToTop()
            elif target == current_row:
                bar.setValue(offset)
        self.selection_changed()

    def selected(self):
        index = self.table.currentIndex()
        return index.data(Qt.UserRole) if index.isValid() else None

    def selection_changed(self, *_):
        item = self.selected()
        self.identity.setText(
            "    ·    ".join(filter(None, (LABELS[item.agent], item.profile, item.sid))) if item else ""
        )
        self.note.setText(hint(item) if item else "")

    def copy(self):
        if self.selected():
            QApplication.clipboard().setText(self.selected().sid)
            self.toast("已复制会话 ID")

    def on_double_click(self, index):
        if index.column() != ACTION_COLUMN:
            self.shortcut("Return")

    def shortcut(self, key):
        item = self.selected()
        if not item:
            return
        self.perform(item, Action.DELETE if key == "Delete" else Action.RENAME)

    def perform(self, item, action):
        if self.busy or item != self.selected():
            return
        if action not in actions_for(item) or (action == Action.DELETE and not item.can_delete):
            self.toast(hint(item))
            return
        if action == Action.RENAME:
            dialog = RenameDialog(self, item)
            if dialog.exec_():
                self.task(
                    lambda: self.manager.rename(item, dialog.title),
                    lambda _: self.refresh(notification="已重命名"),
                    "正在保存…",
                    mutation=True,
                )
        else:
            self.delete((item,))

    def bulk(self):
        items = tuple(self.table.data_model.rows)
        if self.source.current == "residues" and items and all(i.is_residue for i in items):
            self.delete(items)

    def delete(self, items):
        if self.busy:
            return
        dialog = DeleteDialog(self, items)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.open()

        def ready(plan):
            def remove():
                if not dialog.remove.isEnabled():
                    return
                retained = plan.has_retained if isinstance(plan, ResidueBatch) else plan.protected
                result = "已清理，另有保留项" if retained else "已永久删除"
                self.task(
                    lambda: self.manager.commit(plan),
                    lambda _: self.refresh(notification=result),
                    "正在删除…",
                    mutation=True,
                )

            dialog.accepted.connect(remove)
            dialog.ready(plan)

        def inspect():
            if items[0].is_residue:
                return self.manager.preview_residues(items)
            return self.manager.preview(items[0])

        self.task(inspect, ready, "正在核对…", dialog=dialog)
