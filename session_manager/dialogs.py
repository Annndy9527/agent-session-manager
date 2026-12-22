"""Native rename and one-step permanent deletion confirmation."""

from collections import Counter

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QDialog, QHBoxLayout, QLineEdit, QPlainTextEdit, QVBoxLayout

from .design import DANGER, INK, MUTED, button, font, label, size_text
from .listing import workspace_text
from .model import LABELS, ResidueBatch, title_text
from .storage import Refused


def add_identity(area, item):
    origin = "    ·    ".join(filter(None, (LABELS[item.agent], item.profile, item.sid)))
    for text in (origin, workspace_text(item.project)):
        field = label(text, 13, MUTED)
        field.setWordWrap(True)
        field.setMinimumWidth(0)
        field.setTextInteractionFlags(Qt.TextSelectableByMouse)
        area.addWidget(field)


class RenameDialog(QDialog):
    def __init__(self, parent, item):
        super().__init__(parent)
        self.setWindowTitle("重命名会话")
        self.original = item.title
        self.agent = item.agent
        self.setMinimumWidth(548)
        area = QVBoxLayout(self)
        area.setContentsMargins(26, 24, 26, 24)
        area.setSpacing(9)
        area.addWidget(label("重命名会话", 21, INK, True))
        add_identity(area, item)
        area.addSpacing(7)
        area.addWidget(label("新名称", 13, INK, True))
        self.edit = QLineEdit(item.title)
        self.edit.setAccessibleName("新名称")
        self.edit.selectAll()
        self.edit.setMinimumHeight(42)
        area.addWidget(self.edit)
        self.info = label("", 13, MUTED)
        area.addWidget(self.info)
        area.addSpacing(10)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button("取消", self.reject))
        self.save = button("保存名称", self.submit, "done", "primary")
        self.save.setDefault(True)
        row.addWidget(self.save)
        area.addLayout(row)
        self.edit.textChanged.connect(self.validate)
        self.validate()
        self.edit.setFocus()

    def validate(self):
        self.save.setEnabled(False)
        try:
            self.title = title_text(self.edit.text())
        except Refused as exc:
            self.info.setText(str(exc))
            self.info.setStyleSheet(f"color:{DANGER}")
            return
        self.info.setStyleSheet(f"color:{MUTED}")
        self.info.setText(
            "保存后可在 /resume 中查看新名称。"
            if self.agent in ("agy", "claude")
            else f"保存后，重新打开 {LABELS[self.agent]} 查看新名称。"
        )
        self.save.setEnabled(self.title != self.original)

    def submit(self):
        if self.save.isEnabled():
            self.accept()


class DeleteDialog(QDialog):
    """Show immediately. Enable deletion only after the exact scope is known."""

    def __init__(self, parent, items):
        super().__init__(parent)
        self.items = items
        self.setWindowTitle("永久删除")
        self.setWindowModality(Qt.WindowModal)
        self.setFixedWidth(558)
        area = QVBoxLayout(self)
        area.setContentsMargins(24, 22, 24, 20)
        area.setSpacing(10)
        item = items[0]
        question = "永久删除这条残留？" if item.is_residue else "永久删除这个会话？"
        if len(items) > 1:
            question = f"清理这 {len(items)} 条残留？"
        self.heading = label(question, 20, INK, True)
        area.addWidget(self.heading)
        if len(items) == 1:
            name = label(item.title, 14, INK, True)
            name.setWordWrap(True)
            area.addWidget(name)
            add_identity(area, item)
        else:
            self.names = QPlainTextEdit()
            self.names.setReadOnly(True)
            self.names.setFont(font(13))
            self.names.setFixedHeight(144)
            self.show_items(items)
            area.addWidget(self.names)
        self.scope = label("正在核对本地文件…", 13, INK)
        self.scope.setWordWrap(True)
        area.addWidget(self.scope)
        self.warning = label("永久删除后无法恢复，文件不会进入回收站。", 13, DANGER)
        self.warning.setWordWrap(True)
        area.addWidget(self.warning)
        row = QHBoxLayout()
        row.addStretch()
        cancel = button("取消", self.reject)
        cancel.setDefault(True)
        row.addWidget(cancel)
        self.remove = button("永久删除", self.accept, "bin", "danger")
        self.remove.setAutoDefault(False)
        self.remove.setEnabled(False)
        row.addWidget(self.remove)
        area.addSpacing(6)
        area.addLayout(row)
        cancel.setFocus()

    def show_items(self, items):
        self.names.setPlainText(
            "\n".join(f"{LABELS[r.agent]}   {r.sid[-8:]}   {r.title}" for r in items)
        )

    def ready(self, plan):
        batch = isinstance(plan, ResidueBatch)
        plans = plan.plans if batch else (plan,)
        warnings = list(plan.skipped) if batch else []
        changes = [c for p in plans for c in p.changes.values()]
        files = Counter(c.label for c in changes if c.op in ("删除", "原生删除"))
        retained = sum(len(p.protected) for p in plans)
        bodies = sum(p.background_count for p in plans)
        if retained:
            warnings.append(f"保留 {retained} 个共享或受保护的文件。")
        if changes:
            if len(self.items) > 1:
                included = {r.key for p in plans if p.changes for r in p.group}
                self.show_items([r for r in self.items if r.key in included])
                self.heading.setText(f"永久清理 {len(included)} 条残留？")
            text = "、".join(f"{k} × {v}" for k, v in files.items())
            if bodies:
                text = f"包含 {bodies} 个后台会话的正文。" + text
            if len(changes) > sum(files.values()):
                text += ("，" if files else "") + "同步清除对应的索引和历史记录"
            size = sum(p.reclaim for p in plans)
            if size:
                text += f"。预计释放 {size_text(size)}"
            self.scope.setText(text)
            self.remove.setEnabled(True)
            warnings.append("永久删除后无法恢复，文件不会进入回收站。")
        else:
            self.heading.setText("请先退出客户端" if batch and plan.skipped else "当前无法清理")
            if not warnings:
                warnings.append("目标已变化，请重新扫描。")
            self.scope.setVisible(False)
        self.warning.setText("\n".join(warnings))
        self.adjustSize()
