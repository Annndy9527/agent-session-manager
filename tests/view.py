"""Render the UI without opening a window or loading any real titles."""

from pathlib import Path
import os
import uuid
from time import time

os.environ["QT_QPA_PLATFORM"] = "windows"
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication
from session_manager.design import STYLE, font
from session_manager.model import Change, Plan, Session
from session_manager.window import MainWindow
from session_manager.service import Manager
from session_manager.dialogs import DeleteDialog


def sample_rows():
    samples = [
        ("claude", "本地", "组件库整理与表格交互验证", "design-lab"),
        ("agy", "本地", "管理端列表状态与排序逻辑", "portal"),
        ("codex", "未归档", "检查导出文件的命名与路径", "reports"),
        ("zcode", "已归档", "接口日志分析", "reports"),
        ("zcode", "删除残留", "图片缓存 · 工具输出", "design-lab"),
        ("codex", "删除残留", "历史修复副本", "portal"),
        ("claude", "本地", "图标素材打包脚本", "icons"),
        ("agy", "本地", "模拟数据与回归测试", "testing"),
        ("codex", "已归档", "目录结构讨论", "desktop"),
        ("codex", "删除残留", "子代理 · 排查脚本测试失败", "assets"),
        (
            "claude",
            "本地",
            "调整多语言工作区中的长文件名显示和重复会话识别，核对三个环境的兼容情况与导出结果",
            "client-projects\\team-space\\library\\Chinese\\desktop-app",
        ),
    ]
    return [
        Session(
            a,
            ("sess_" if a == "zcode" else "") + str(uuid.uuid4()),
            name,
            "workspace\\" + proj,
            time() - 3000 * n,
            1024 * (n + 1) ** 4,
            state,
            "主目录" if a == "claude" else "",
        )
        for n, (a, state, name, proj) in enumerate(samples)
    ]


def main():
    app = QApplication([])
    app.setStyle("Fusion")
    app.setFont(font())
    app.setStyleSheet(STYLE)
    w = MainWindow(Manager([]), start=False)
    w.rows = sample_rows()
    w.resize(1100, 700)
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.show()
    w.filter()
    out = Path(__file__).resolve().parents[1] / "runtime" / "qa"
    out.mkdir(exist_ok=True, parents=True)

    def capture(target, name):
        target.setAttribute(Qt.WA_DontShowOnScreen)
        target.show()
        app.processEvents()
        assert target.grab().save(str(out / (name + ".png")))

    capture(w, "panel")
    w.source.buttons["claude"].click()
    capture(w, "claude")
    w.reset_filters()
    w.resize(920, 600)
    capture(w, "compact")
    w.source.buttons["residues"].click()
    capture(w, "residues")
    w.source.buttons["zcode"].click()
    capture(w, "small")
    w.rows = [row for row in w.rows if not row.is_residue]
    w.source.buttons["residues"].click()
    capture(w, "empty")
    w.reset_filters()
    w.details.begin_edit()
    w.details.editor.setText("组件库整理与列表交互")
    capture(w, "rename")
    w.details.cancel_edit()
    plan = Plan(out / "samples", w.rows[0])
    path = plan.root / "projects" / "design-lab" / f"{plan.session.sid}.jsonl"
    plan.changes[path] = Change(path, "会话正文", "删除", (0, 0, plan.session.size))
    dialog = DeleteDialog(w, (w.rows[0],))
    dialog.ready(plan)
    capture(dialog, "delete")
    w.close()


if __name__ == "__main__":
    main()
