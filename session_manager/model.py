from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .storage import (
    Refused,
    atomic,
    contents,
    edit_databases,
    files_under,
    filter_jsonl,
    inside,
    require_access,
    stamp,
)

UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
ZID = rf"(?:sess_(?:subagent_agent_)?{UUID}|session_[0-9a-f]{{32}})"
LABELS = {"claude": "Claude Code", "agy": "Antigravity", "codex": "Codex", "zcode": "ZCode"}


def title_text(value: str):
    value = value.strip()
    if (
        not value
        or len(value) > 100
        or any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in value)
    ):
        raise Refused("请输入 1 到 100 个可见字符，不能包含换行或控制字符")
    return value


def short(text: str, length=90) -> str:
    return " ".join(str(text or "").split())[:length]


@dataclass(frozen=True)
class Session:
    agent: str
    sid: str
    title: str
    project: str
    updated: float
    size: int
    state: str = "本地"
    profile: str = ""
    reason: str = ""

    def __post_init__(self):
        if not re.fullmatch(ZID if self.agent == "zcode" else UUID, self.sid):
            raise Refused("不支持的会话 ID 格式")

    @property
    def key(self):
        return self.agent, self.profile, self.sid

    @property
    def is_residue(self):
        return self.state == "删除残留"

    @property
    def can_rename(self):
        return self.state in ("本地", "已归档", "未归档")

    @property
    def can_delete(self):
        return self.is_residue or (self.agent in ("claude", "agy") and self.can_rename)


@dataclass(frozen=True)
class Artifact:
    path: Path
    label: str
    info: os.stat_result
    folder: Path | None = None


@dataclass(frozen=True)
class Change:
    path: Path
    label: str
    op: str
    before: tuple | None
    data: bytes = field(default=b"", repr=False)

    @property
    def size(self):
        return self.before[2] if self.before else 0


@dataclass
class Plan:
    root: Path
    session: Session
    title: str | None = None
    changes: dict[Path, Change] = field(default_factory=dict)
    protected: list[str] = field(default_factory=list)
    background_count: int = 0
    sql: list[tuple] = field(default_factory=list, repr=False)
    watched: dict[Path, tuple | None] = field(default_factory=dict)
    folders: set[Path] = field(default_factory=set)
    group: tuple[Session, ...] = ()
    transaction: Callable = nullcontext
    native: Callable | None = None
    verify: Callable | None = None

    def watch(self, path):
        self.watched[path] = stamp(inside(self.root, path))

    def watch_db(self, path):
        self.watch(path)
        self.watch(Path(str(path) + "-wal"))

    def statement(self, path, query, *params):
        if path not in self.changes:
            if path not in self.watched:
                self.watch_db(path)
            self.change(path, "原生会话记录", "更新索引")
        self.sql.append((path, query, params))

    def erase(self, db, path, table, key, ids):
        # Only schema constants come from adapters. Session IDs are always parameters.
        args = tuple(sorted(ids))
        if not args:
            return
        where = f"{key} IN ({','.join('?' for _ in args)})"
        count = db.execute(f"SELECT count(*) FROM {table} WHERE {where}", args).fetchone()[0]
        if count:
            if table in ("session", "threads"):
                self.background_count += count
            self.statement(path, f"DELETE FROM {{db}}.{table} WHERE {where}", *args)

    def change(self, path, label, op="删除", data=b""):
        inside(self.root, path)
        if path.exists() and not path.is_file():
            raise Refused(f"目标不是普通文件 · {path.name}")
        if op in ("删除", "原生删除") and not path.exists():
            return
        if op == "更新" and path.exists() and contents(path) == data:
            return
        self.changes[path] = Change(path, label, op, stamp(path), data)

    def remove(self, file: Artifact):
        # The inventory already checked the full directory chain. Capture identity
        # once for the preview. Preflight and unlink each revalidate the path.
        info = file.path.lstat()
        if info.st_nlink > 1 or not file.path.is_relative_to(self.root):
            raise Refused("文件归属不唯一，已停止清理")
        before = info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns
        self.changes[file.path] = Change(file.path, file.label, "删除", before)
        if file.folder:
            if not file.path.is_relative_to(file.folder) or not file.folder.is_relative_to(self.root):
                raise Refused("会话目录越界")
            for parent in file.path.parents:
                self.folders.add(parent)
                if parent == file.folder:
                    break

    def tree(self, path, label):
        if not inside(self.root, path).exists():
            return
        for f, _ in files_under(self.root, path, self.folders):
            self.change(f, label)
        self.folders.add(path)

    def history(self, path, predicate, label="输入历史"):
        if inside(self.root, path).is_file():
            data, count = filter_jsonl(path, predicate)
            if count:
                self.change(path, f"{label} · {count} 条", "更新", data)

    @property
    def reclaim(self):
        return sum(
            (
                c.size
                if c.op in ("删除", "原生删除")
                else max(0, c.size - len(c.data)) if c.op == "更新" else 0
            )
            for c in self.changes.values()
        )

    @property
    def signature(self):
        # SQLite updates SHM reader marks during the native dry run. The file
        # identity/size and both database and WAL stamps are still mandatory.
        items = [
            (
                c.path,
                c.before[:3] if c.op == "原生删除" and c.path.name.endswith(".db-shm") else c.before,
                c.op,
                hashlib.sha256(c.data).digest(),
            )
            for c in self.changes.values()
        ]
        return (
            self.session.key,
            self.title,
            self.background_count,
            tuple(self.sql),
            sorted(items),
            sorted(self.watched.items()),
            sorted(self.protected),
            sorted(self.folders),
        )

    def check(self):
        expected = self.watched | {c.path: c.before for c in self.changes.values()}
        for path, old in expected.items():
            if stamp(inside(self.root, path)) != old:
                raise Refused(f"预览已过期 · {path.name} 发生变化，请重新扫描")

    def preflight(self):
        self.check()
        for change in self.changes.values():
            if change.before:
                require_access(change.path, append=change.op == "追加")

    def apply(self):
        """Reversible metadata phase, then native operation, then exact unlinks."""
        self.preflight()
        edits = [c for c in self.changes.values() if c.op in ("更新", "追加")]
        undone = []
        try:
            with self.transaction(), edit_databases(self.root, self.sql):
                for c in edits:
                    inside(self.root, c.path)
                    if stamp(c.path) != c.before:
                        raise Refused("数据已变化，请刷新")
                    if c.op == "追加":
                        with c.path.open("r+b") as out:
                            if out.seek(0, 2) != c.size:
                                raise Refused("会话仍在写入")
                            out.write(c.data)
                            out.flush()
                            os.fsync(out.fileno())
                        undone.append((c, None, stamp(c.path)))
                    else:
                        old = contents(c.path) if c.before else None
                        atomic(c.path, c.data)
                        undone.append((c, old, stamp(c.path)))
            if self.native:
                self.native()
        except Exception:
            for c, old, new in reversed(undone):
                if stamp(inside(self.root, c.path)) != new:
                    raise Refused("有外部写入，已停止回退，请重新检查")
                if c.op == "追加":
                    with c.path.open("r+b") as out:
                        out.truncate(c.size)
                elif old is None:
                    c.path.unlink()
                else:
                    atomic(c.path, old)
            raise

        for c in self.changes.values():
            inside(self.root, c.path)
            if c.op == "删除":
                if stamp(c.path) != c.before:
                    raise Refused(f"数据已变化，部分操作可能已完成 · {c.path.name}")
                c.path.unlink()
            if c.op in ("删除", "原生删除") and c.path.exists():
                raise Refused(f"仍有文件存在 · {c.path.name}")
        for path in sorted(self.folders, key=lambda p: -len(p.parts)):
            if inside(self.root, path).is_dir() and not any(path.iterdir()):
                path.rmdir()
        for c in edits:
            if c.op == "更新" and contents(c.path) != c.data:
                raise Refused(f"未通过回读校验 · {c.path.name}")
            if c.op == "追加":
                with c.path.open("rb") as stream:
                    stream.seek(c.size)
                    if stream.read() != c.data:
                        raise Refused("会话尾部与预期不符")
        if self.verify:
            self.verify()


@dataclass(frozen=True)
class ResidueBatch:
    """One preview, with an independent plan for each physical data root."""

    items: tuple[Session, ...]
    plans: tuple[Plan, ...]
    skipped: tuple[str, ...]

    @property
    def has_retained(self):
        return bool(self.skipped) or any(p.protected for p in self.plans)
