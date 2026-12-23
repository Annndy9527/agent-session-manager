"""Session browser and asynchronous native operations."""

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

from .catalog import catalog
from .controls import FilterBar
from .design import ACCENT, APP_NAME, MUTED, button, dark_caption, icon, label
from .details import Details
from .dialogs import DeleteDialog
from .listing import SessionList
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
        self.resize(min(1100, available.width() - 40), min(700, available.height() - 55))

        host = QWidget()
        self.setCentralWidget(host)
        main = QVBoxLayout(host)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)
        main.addWidget(self.build_header())

        self.sessions = SessionList()
        self.details = Details()
        self.panes = QWidget()
        panes = QHBoxLayout(self.panes)
        panes.setContentsMargins(0, 0, 0, 0)
        panes.setSpacing(0)
        panes.addWidget(self.sessions, 52)
        panes.addWidget(self.details, 48)
        main.addWidget(self.panes, 1)
        self.panes.hide()
        self.sessions.selectionModel().currentChanged.connect(self.selection_changed)
        self.sessions.doubleClicked.connect(self.details.begin_edit)
        self.details.rename_requested.connect(self.rename)
        self.details.delete_requested.connect(self.delete_selected)
        self.details.copy_requested.connect(self.copy)
        self.details.cancelled.connect(self.sessions.setFocus)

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

        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        for key in ("F2", "Return", "Enter"):
            QShortcut(QKeySequence(key), self.sessions, activated=self.details.begin_edit, context=Qt.WidgetShortcut)
        QShortcut(QKeySequence("Delete"), self.sessions, activated=self.delete_selected, context=Qt.WidgetShortcut)
        QShortcut(QKeySequence.Copy, self.sessions, activated=self.copy, context=Qt.WidgetShortcut)
        if start:
            self.refresh()

    def build_header(self):
        frame = QFrame()
        frame.setObjectName("top")
        line = QHBoxLayout(frame)
        line.setContentsMargins(10, 0, 16, 0)
        line.setSpacing(8)
        self.source = FilterBar()
        self.source.changed.connect(self.change_filter)
        line.addWidget(self.source)
        line.addStretch()
        self.rescan = button("重新扫描", self.refresh, "refresh")
        self.rescan.setAccessibleName("重新扫描")
        self.rescan.setToolTip("重新读取四个来源的本机记录（F5）")
        line.addWidget(self.rescan)
        return frame

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 1000
        self.source.set_compact(compact)
        self.rescan.setText("" if compact else "重新扫描")

    def build_footer(self):
        frame = QFrame()
        frame.setObjectName("footer")
        frame.setFixedHeight(48)
        row = QHBoxLayout(frame)
        row.setContentsMargins(20, 0, 18, 0)
        row.setSpacing(12)
        self.identity = label("", 13, MUTED)
        row.addWidget(self.identity)
        self.badge = label("", 13, ACCENT, True)
        row.addWidget(self.badge)
        row.addStretch()
        self.keys = label("", 13, MUTED)
        row.addWidget(self.keys)
        self.batch = button("清理全部残留", self.bulk, "bin", "remove")
        self.batch.setFixedHeight(32)
        self.batch.hide()
        row.addWidget(self.batch)
        self.health = button("读取异常", self.show_status, kind="quiet")
        self.health.hide()
        row.addWidget(self.health)
        return frame

    def set_busy(self, busy):
        self.busy = busy
        self.progress.setVisible(busy)
        self.rescan.setEnabled(not busy)
        self.batch.setEnabled(not busy)
        self.details.set_busy(busy)

    def closeEvent(self, event):
        if self.busy:
            self.badge.setText("请等待本次操作结束")
            event.ignore()
        else:
            event.accept()

    def task(self, fn, callback, text, *, mutation=False, dialog=None):
        if self.busy:
            return
        self.set_busy(True)
        self.badge.setText(text)
        job = Task(fn)

        def finish(result, error):
            self.set_busy(False)
            self.badge.clear()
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
                (self.sessions if self.sessions.rows else self.rescan).setFocus()

        job.signals.completed.connect(finish, Qt.QueuedConnection)
        self.jobs.start(job)

    def message(self, title, text, info=False):
        dialog = QMessageBox(self)
        dialog.setWindowTitle(title)
        dialog.setTextFormat(Qt.PlainText)
        dialog.setIcon(QMessageBox.Information if info else QMessageBox.Warning)
        dialog.setText(text)
        dark_caption(dialog)
        dialog.exec_()

    def show_status(self):
        self.message("读取异常", "\n".join(self.errors))

    def toast(self, msg):
        self.badge.setText(msg)

        def clear():
            if self.badge.text() == msg:
                self.badge.clear()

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
        if self.sessions.rows:
            self.sessions.setFocus()

    def filter(self, *_, reset_position=False):
        view = self.source.current
        shown, counts = catalog(self.rows, view)
        self.source.counts(counts)
        self.batch.setDown(False)
        self.batch.setVisible(view == "residues" and bool(shown))
        self.batch.setText(f"清理全部残留 ({counts['residues']})")
        message = "没有残留" if view == "residues" else "没有会话"
        if self.errors:
            message = "部分数据源读取失败，请查看右下角的读取异常。"
        self.empty.setText(message)
        self.reset.setVisible(view != "all" and counts["all"] > 0)
        self.placeholder.setVisible(not shown)
        self.panes.setVisible(bool(shown))
        self.sessions.set_rows(shown, reset_position)
        if not shown:
            self.selection_changed()

    def selected(self):
        return self.sessions.selected()

    def selection_changed(self, *_):
        item = self.selected()
        self.details.set_item(item)
        self.identity.setText(f"{LABELS[item.agent]}    ·    {item.state}" if item else "")
        shortcuts = []
        if item and item.can_rename:
            shortcuts.append("F2  重命名")
        if item and item.can_delete and not item.is_residue:
            shortcuts.append("Del  删除")
        self.keys.setText("      ".join(shortcuts))

    def copy(self):
        if self.selected():
            QApplication.clipboard().setText(self.selected().sid)
            self.toast("已复制会话 ID")

    def rename(self, item, title):
        if self.busy or item is not self.selected() or not item.can_rename:
            return
        self.task(
            lambda: self.manager.rename(item, title),
            lambda _: self.refresh(notification="已重命名"),
            "正在保存…",
            mutation=True,
        )

    def delete_selected(self):
        item = self.selected()
        if self.busy or not item or item is not self.details.item or self.details.editing:
            return
        if item.can_delete:
            self.delete((item,))

    def bulk(self):
        items = tuple(self.sessions.rows)
        if self.source.current == "residues" and items and all(i.is_residue for i in items):
            self.delete(items)

    def delete(self, items):
        if self.busy:
            return
        dialog = DeleteDialog(self, items)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dark_caption(dialog)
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
