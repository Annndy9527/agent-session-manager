"""Drive real mouse coordinates and keyboard shortcuts on the rendered Qt model."""

from time import monotonic
import pytest

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QCheckBox, QLabel, QLineEdit, QPushButton

from session_manager.catalog import Action
from session_manager.claude import Claude
from session_manager.controls import FilterBar
from session_manager.design import STYLE, font
from session_manager.dialogs import RenameDialog, DeleteDialog
from session_manager.listing import ACTION_COLUMN, action_boxes
from session_manager.window import MainWindow
from session_manager.model import Session, Plan, ResidueBatch
from session_manager.service import Manager
from tests.test_storage import uid, cc, local
from tests.samples import write


def wait_for(condition):
    until = monotonic() + 6
    while not condition() and monotonic() < until:
        QTest.qWait(10)
    assert condition()


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    a.setStyle("Fusion")
    a.setFont(font())
    a.setStyleSheet(STYLE)
    return a


def show(mgr, app, start=True):
    w = MainWindow(mgr, start=start)
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.resize(920, 600)
    w.show()
    app.setActiveWindow(w)
    app.processEvents()
    wait_for(lambda: not w.busy)
    return w


def button_position(w, item, action):
    row = w.table.data_model.rows.index(item)
    index = w.table.data_model.index(row, ACTION_COLUMN)
    w.table.scrollTo(index)
    QApplication.processEvents()
    pos = dict(action_boxes(w.table.visualRect(index), item))[action].center()
    assert w.table.viewport().rect().contains(pos)
    return pos


def click(w, item, action):
    QTest.mouseClick(w.table.viewport(), Qt.LeftButton, pos=button_position(w, item, action))


def test_native_rename_and_delete_with_exactly_one_confirmation(tmp_path, app):
    target = cc(tmp_path, uid(), "同名")
    other = cc(tmp_path, uid(), "同名")
    kept = other.read_bytes()
    w = show(local(Claude(tmp_path)), app)
    errors = []
    w.message = lambda *args: errors.append(args)
    w.source.buttons["claude"].click()
    assert len(w.rows) == 2
    w.table.selectRow(next(i for i, r in enumerate(w.table.data_model.rows) if r.sid == other.stem))
    assert w.selected().sid == other.stem
    checked = []

    def rename():
        d = app.activeModalWidget()
        if isinstance(d, RenameDialog):
            checked.append(any(target.stem in x.text() for x in d.findChildren(QLabel)))
            checked.append(not d.save.isEnabled())
            d.edit.setText("   ")
            checked.append(not d.save.isEnabled())
            d.edit.setText("中文新名称")
            QTest.keyClick(d.edit, Qt.Key_Return)

    QTimer.singleShot(35, rename)
    click(w, next(r for r in w.rows if r.sid == target.stem), Action.RENAME)
    wait_for(lambda: not w.busy)
    assert not errors and checked == [True] * 3
    assert w.selected().title == "中文新名称" and w.selected().sid == target.stem
    assert other.read_bytes() == kept
    for approve in (False, True):
        click(w, w.selected(), Action.DELETE)
        d = app.activeModalWidget()
        assert isinstance(d, DeleteDialog)
        wait_for(lambda: not w.busy)
        buttons = {b.text(): b for b in d.findChildren(QPushButton)}
        assert set(buttons) == {"取消", "永久删除"} and not d.findChildren(QCheckBox)
        assert d.remove.isEnabled() and not d.remove.isDefault()
        assert buttons["取消"].isDefault()
        assert any(target.stem in l.text() for l in d.findChildren(QLabel))
        QTest.mouseClick(buttons["永久删除" if approve else "取消"], Qt.LeftButton)
        wait_for(lambda: not w.busy)
        assert target.exists() != approve and other.read_bytes() == kept
        assert not errors
    assert w.selected().sid == other.stem and w.source.current == "claude"
    w.close()


@pytest.fixture()
def panel(app):
    w = show(Manager([]), app, start=False)
    w.rows = [
        Session(a, ("sess_" if a == "zcode" else "") + uid(), title, "示例工作区", i, 10, state)
        for i, (a, title, state) in enumerate(
            [
                ("codex", "C", "未归档"),
                ("zcode", "Z", "已归档"),
                ("agy", "B", "使用中"),
                ("claude", "D", "只读"),
                ("claude", "F", "本地"),
                ("agy", "A", "已归档"),
                ("codex", "G", "删除残留"),
                ("zcode", "Y", "删除残留"),
                ("claude", "Q", "删除残留"),
                ("agy", "R", "删除残留"),
            ]
        )
    ]
    w.filter()
    app.processEvents()
    yield w
    w.close()


def test_session_counts_and_one_shared_residue_view(panel, app):
    w = panel
    assert w.windowTitle() == "Agent Sessions Manager"
    assert not w.findChildren(QLineEdit)
    assert w.findChildren(FilterBar) == [w.source]
    assert not any(l.text() == "会话管家" for l in w.findChildren(QLabel))
    totals = {"all": 6, "claude": 2, "agy": 2, "codex": 1, "zcode": 1, "residues": 4}
    assert list(w.source.buttons) == list(totals)
    assert w.table.data_model.rows == w.rows[:6]
    assert w.table.rowHeight(0) == 72
    assert w.table.y() == w.source.parentWidget().geometry().bottom() + 1
    calls = []
    w.delete = calls.append
    for key in ("all", "claude", "residues", "agy", "codex", "zcode", "residues"):
        QTest.mouseClick(w.source.buttons[key], Qt.LeftButton)
        app.processEvents()
        assert {k: int(b.count.text()) for k, b in w.source.buttons.items()} == totals
        assert w.width() == 920
        assert w.table.isVisible()
        assert w.table.isColumnHidden(1) == (key not in ("all", "residues"))
        assert w.table.isColumnHidden(2) == (key == "residues")
        calls.clear()
        if key == "residues":
            assert w.table.data_model.rows == w.rows[6:]
            assert w.batch.isVisible()
            w.batch.click()
            assert calls == [tuple(w.rows[6:])]
        else:
            assert w.table.data_model.rows == [r for r in w.rows[:6] if key in ("all", r.agent)]
            w.bulk()
            assert not calls and not w.batch.isVisible()
    w.reset_filters()
    assert w.source.current == "all" and w.table.data_model.rows == w.rows[:6]


def test_only_residues_and_rescan(panel, app):
    w = panel
    sessions, residues = w.rows[:6], w.rows[6:]
    w.rows = residues
    w.filter()
    assert not w.table.isVisible() and w.selected() is None
    for key, tab in w.source.buttons.items():
        assert tab.count.text() == ("4" if key == "residues" else "0")
    w.source.buttons["residues"].click()
    assert w.table.data_model.rows == residues and w.batch.isVisible()
    w.manager.scan = lambda: (sessions, [])
    w.rescan.click()
    wait_for(lambda: not w.busy)
    assert w.source.current == "residues" and w.source.buttons["residues"].count.text() == "0"
    assert not w.batch.isVisible() and w.selected() is None
    assert w.empty.text() == "没有残留" and w.reset.isVisible()
    w.reset.click()
    assert w.table.data_model.rows == sessions and w.source.current == "all"


def test_actions_and_desktop_delete_guard(panel, app):
    w = panel
    calls = []
    w.delete = calls.append
    for row in w.rows[:2]:
        click(w, row, Action.DELETE)
        assert row == w.selected() and "归档" in w.note.text()
        QTest.keyClick(w.table, Qt.Key_Delete)
        assert not calls
        pos = button_position(w, row, Action.RENAME)
        assert w.table.hit(w.table.indexAt(pos), pos) == (row, Action.RENAME)
    for row in w.rows[2:4]:
        assert not list(action_boxes(w.table.viewport().rect(), row))
    click(w, w.rows[4], Action.DELETE)
    assert calls == [(w.rows[4],)]
    w.source.buttons["residues"].click()
    for r in w.rows[6:]:
        click(w, r, Action.DELETE)
        assert calls[-1] == (r,)


def test_large_list_scroll_and_stale_press(panel, app):
    w = panel
    w.rows = [Session("claude", uid(), "重名", "示例工作区", i, i) for i in range(1000)]
    w.filter(reset_position=True)
    w.table.selectRow(763)
    app.processEvents()
    item = w.selected()
    pos = button_position(w, item, Action.DELETE)
    offset = w.table.verticalScrollBar().value()
    calls = []
    w.delete = calls.append
    QTest.mousePress(w.table.viewport(), Qt.LeftButton, pos=pos)
    w.filter()
    QTest.mouseRelease(w.table.viewport(), Qt.LeftButton, pos=pos)
    assert not calls
    assert w.selected() == item and w.table.verticalScrollBar().value() == offset
    click(w, item, Action.DELETE)
    assert calls == [(item,)]
    assert not w.table.findChildren(QPushButton)


def test_batch_enter_cancels_and_one_click_removes_only_orphans(tmp_path, app):
    sid = uid()
    active = cc(tmp_path, sid, "保留")
    history = write(
        tmp_path / "history.jsonl", "".join('{"sessionId":"' + uid() + '"}\n' for i in range(3))
    )
    w = show(local(Claude(tmp_path)), app)
    w.source.buttons["residues"].click()
    assert w.batch.text() == "清理全部残留" and w.source.buttons["residues"].count.text() == "3"
    for approve in (False, True):
        w.batch.click()
        d = app.activeModalWidget()
        wait_for(lambda: not w.busy)
        assert isinstance(d, DeleteDialog) and d.remove.isEnabled()
        if approve:
            d.remove.click()
        else:
            QTest.keyClick(d, Qt.Key_Return)
        wait_for(lambda: not w.busy)
        assert active.exists() and bool(history.stat().st_size) != approve
    assert not w.batch.isVisible() and w.empty.isVisible()
    w.close()


def test_cancel_during_inspection(tmp_path, app):
    import time

    path = cc(tmp_path, uid(), "test")
    w = show(local(Claude(tmp_path)), app)
    old = w.manager.preview

    def slow(*args):
        time.sleep(0.12)
        return old(*args)

    w.manager.preview = slow
    click(w, w.rows[0], Action.DELETE)
    d = app.activeModalWidget()
    assert not d.remove.isEnabled()
    d.reject()
    wait_for(lambda: not w.busy)
    assert path.exists() and not app.activeModalWidget()
    w.close()


def test_skipped_source_is_clear(panel):
    item = panel.rows[6]
    d = DeleteDialog(panel, (item,))
    d.ready(ResidueBatch((item,), (), ("Codex 正在运行",)))
    assert "Codex 正在运行" in d.warning.text() and not d.remove.isEnabled()
    d.close()


def test_confirmation_lists_only_included_sources(panel, tmp_path):
    skipped, target = panel.rows[6:8]
    action = Plan(tmp_path, target, group=(target,))
    action.change(write(tmp_path / "data.txt", "example"), "工具输出")
    action.background_count = 1
    d = DeleteDialog(panel, (skipped, target))
    d.ready(ResidueBatch((skipped, target), (action,), ("Codex 正在运行",)))
    assert "Codex" not in d.names.toPlainText() and target.sid[-8:] in d.names.toPlainText()
    assert "1 个后台会话的正文" in d.scope.text()
    assert "Codex" in d.warning.text() and d.remove.isEnabled()
    d.close()


def test_scan_failure_recovery(panel):
    w = panel
    old = w.rows
    w.manager.scan = lambda: ([], ["测试来源读取失败"])
    w.rescan.click()
    wait_for(lambda: not w.busy)
    assert "读取失败" in w.empty.text() and w.health.isVisible()
    w.manager.scan = lambda: (old, [])
    w.rescan.click()
    wait_for(lambda: not w.busy)
    assert w.table.isVisible() and not w.health.isVisible()
