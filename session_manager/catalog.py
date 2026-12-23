"""Session counts by agent and one shared list of residues."""

from collections import Counter

from .model import LABELS

VIEWS = {"all": "全部来源", **LABELS, "residues": "残留"}


def catalog(rows, view):
    counts = Counter()
    visible = []
    for row in rows:
        if row.is_residue:
            counts["residues"] += 1
            matches = view == "residues"
        else:
            counts["all"] += 1
            counts[row.agent] += 1
            matches = view == "all" or view == row.agent
        if matches:
            visible.append(row)
    return visible, counts


def hint(item):
    if item.is_residue:
        return item.reason or "删除后无法恢复"
    if not item.can_rename:
        return item.reason or "请先结束关联任务"
    if not item.can_delete:
        step = "永久删除" if item.state == "已归档" else "归档并永久删除"
        return f"请先在 {LABELS[item.agent]} 中{step}，再到「残留」清理。"
    return "重命名后，可在 /resume 中查看新名称。"
