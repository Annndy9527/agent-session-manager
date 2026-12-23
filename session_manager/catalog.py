"""Session counts by agent and one shared list of residues."""

from collections import Counter
from enum import Enum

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


class Action(Enum):
    RENAME = "重命名"
    DELETE = "删除"


def actions_for(item):
    if item.is_residue:
        return (Action.DELETE,)
    if item.can_rename:
        return Action.RENAME, Action.DELETE
    return ()


def hint(item):
    if item.is_residue:
        return item.reason or "删除后无法恢复"
    if not item.can_rename:
        return item.reason or "请先结束关联任务"
    if not item.can_delete:
        return f"请先在 {LABELS[item.agent]} 归档并永久删除，再清理残留"
    return "F2 重命名    ·    Delete 删除"
