"""Two views over one scan. Status is independent of the source filter."""

from collections import Counter
from enum import Enum

from .model import LABELS

SOURCES = {"all": "全部来源", **LABELS}
STATES = ("会话", "残留")


def catalog(rows, source, state):
    sources, states = Counter(), Counter()
    visible = []
    for row in rows:
        group = "残留" if row.is_residue else "会话"
        matches = source == "all" or row.agent == source
        if matches:
            states[group] += 1
        if state == group:
            sources[row.agent] += 1
            sources["all"] += 1
            if matches:
                visible.append(row)
    return visible, sources, states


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
