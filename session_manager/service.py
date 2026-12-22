"""On-demand discovery, preview and revalidation. No persistent transcript cache."""

from __future__ import annotations

import os
import sqlite3
from collections import defaultdict
from pathlib import Path

import psutil

from .antigravity import Antigravity
from .claude import Claude
from .codex import Codex
from .model import LABELS, Plan, ResidueBatch, Session, title_text
from .storage import Refused
from .zcode import ZCode


def local_adapters():
    home = Path.home()
    primary = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude").resolve()
    fallback = (home / ".claude").resolve()
    if primary.is_dir():
        yield Claude(primary)
    if fallback != primary and fallback.is_dir():
        yield Claude(fallback, "旧目录")
    agy = home / ".gemini/antigravity-cli"
    # Never guess which executable is allowed to clean the user's conversations.
    executable = os.environ.get("ASM_AGY_EXE")
    if agy.is_dir() and executable:
        yield Antigravity(agy.resolve(), Path(executable))
    if (home / ".codex").is_dir():
        yield Codex((home / ".codex").resolve())
    if (home / ".zcode").is_dir():
        yield ZCode((home / ".zcode").resolve())


def writers(agent):
    names = {
        "agy": {"agy", "antigravity", "antigravity-cli"},
        "claude": {"claude", "claude-code"},
        "codex": {"codex", "codex-app-server"},
        "zcode": {"zcode", "zcode-cli", "zcodedesktop"},
    }[agent]
    for proc in psutil.process_iter(["name", "pid"]):
        name = (proc.info["name"] or "").lower().removesuffix(".exe")
        if name in names:
            return True
        if name in ("node", "bun") and agent in ("claude", "zcode", "codex"):
            try:
                args = [arg.lower().replace("\\", "/") for arg in proc.cmdline()[1:5]]
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                continue
            marker = {"claude": "/claude-code/", "zcode": "/zcode.cjs", "codex": "/codex/bin/"}[agent]
            if any(marker in arg for arg in args):
                return True
    return False


class Manager:
    def __init__(self, adapters=None, busy=writers):
        self.local = adapters is None
        self.adapters = {
            (a.agent, a.profile): a for a in (adapters if adapters is not None else local_adapters())
        }
        self.busy = busy

    def scan(self):
        rows, errors = [], []
        for (agent, profile), adapter in self.adapters.items():
            try:
                group = list(adapter.scan())
                if len({s.key for s in group}) != len(group):
                    raise Refused("存在重复会话 ID")
                rows.extend(group)
            except (
                ValueError,
                OSError,
                KeyError,
                TypeError,
                AttributeError,
                IndexError,
                sqlite3.Error,
                Refused,
            ) as exc:
                errors.append(f"{LABELS[agent]} {profile} · 读取失败 · {exc}")
        return sorted(rows, key=lambda x: x.updated, reverse=True), errors

    def preview(self, item: Session, title=None) -> Plan:
        if title is not None:
            title = title_text(title)
            if not item.can_rename:
                raise Refused("此记录不允许改名")
        elif not item.can_delete:
            raise Refused("此记录受保护")
        adapter = self.adapters[item.agent, item.profile]
        return adapter.plan(item, title)

    def rename(self, item, title):
        if self.busy(item.agent):
            raise Refused(f"请先退出 {LABELS[item.agent]}，再重命名")
        return self.commit(self.preview(item, title))

    def preview_residues(self, items) -> ResidueBatch:
        items = tuple(items)
        if not items or any(not x.is_residue for x in items):
            raise Refused("批量清理只接受删除残留")
        if len({x.key for x in items}) != len(items):
            raise Refused("目标重复")
        groups = defaultdict(list)
        for item in items:
            groups[item.agent, item.profile].append(item)
        plans, skipped, paths = [], [], set()
        for key, members in groups.items():
            agent, profile = key
            adapter = self.adapters[key]
            if self.busy(agent):
                source = f"{LABELS[agent]} {profile}".strip()
                skipped.append(f"{source} 正在运行，跳过 {len(members)} 条。请退出后重试。")
                continue
            plan = adapter.residues(members)
            if paths.intersection(plan.changes):
                raise Refused("清理范围发生重叠")
            paths.update(plan.changes)
            plans.append(plan)
        return ResidueBatch(items, tuple(plans), tuple(skipped))

    def rebuild(self, old: Plan):
        if old.group:
            adapter = self.adapters[old.session.agent, old.session.profile]
            return adapter.residues(old.group)
        return self.preview(old.session, old.title)

    def prepare(self, old: Plan):
        item = old.session
        if self.busy(item.agent):
            raise Refused(f"请先退出 {LABELS[item.agent]} 的所有窗口和后台进程，再确认操作")
        if self.local and not any(
            (a.agent, a.profile, a.root) == (item.agent, item.profile, old.root)
            for a in local_adapters()
        ):
            raise Refused("原生数据目录或目录映射已变化，请重新启动")
        # Rebuilding snapshots both data and references. Plan.apply also checks
        # the filesystem again immediately before touching any files.
        new = self.rebuild(old)
        if new.signature != old.signature or new.root != old.root:
            raise Refused("会话或引用已变化，请刷新后重试")
        return new

    def commit(self, old: Plan | ResidueBatch):
        # Never expand a confirmed preview to clients that have since stopped.
        plans = old.plans if isinstance(old, ResidueBatch) else (old,)
        ready = [self.prepare(p) for p in plans if p.changes]
        if not ready:
            raise Refused("没有可安全执行的操作")
        if len(ready) > 1:
            for plan in ready:
                plan.preflight()
        for plan in ready:
            if self.busy(plan.session.agent):
                raise Refused(f"{LABELS[plan.session.agent]} 已启动，已停止清理")
            plan.apply()
            if plan.group and self.rebuild(plan).changes:
                raise Refused("复核仍有残留，可能只完成了部分清理")
        return sum(plan.reclaim for plan in ready)
