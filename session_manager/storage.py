"""Filesystem boundaries shared by all adapters. No path comes from the UI."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path


class Refused(RuntimeError):
    """An expected condition that prevents a safe write."""


def inside(root: Path, path: Path) -> Path:
    if not root.is_absolute() or path == root or not path.is_relative_to(root):
        raise Refused("文件不在已登记的数据目录中")
    if root.resolve(strict=True) != root or not root.is_dir():
        raise Refused("数据目录发生变化，请重新启动")
    current = root
    for part in path.relative_to(root).parts:
        if part in ("", ".", "..") or ":" in part or part.endswith((" ", ".")):
            raise Refused("路径格式不安全")
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            continue
        if (
            stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise Refused(f"跳过链接或重解析点 · {current.name}")
        if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
            raise Refused(f"文件有多个硬链接 · {current.name}")
    return path


def files_under(root: Path, folder: Path, folders=None):
    """Read each directory once. No following links. Writes recheck every path."""

    def visit(parent):
        with os.scandir(parent) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if (
                    stat.S_ISLNK(info.st_mode)
                    or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise Refused(f"跳过链接或重解析点 · {entry.name}")
                path = Path(entry.path)
                if stat.S_ISDIR(info.st_mode):
                    if folders is not None:
                        folders.add(path)
                    yield from visit(path)
                elif stat.S_ISREG(info.st_mode):
                    yield path, info
                else:
                    raise Refused("不支持的文件类型")

    if inside(root, folder).exists():
        yield from visit(folder)


def walk(root, folder):
    for path, _ in files_under(root, folder):
        yield path


def require_access(path: Path, append: bool):
    """Check every target before touching the first one. No file data is changed."""
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    open_file.restype = wintypes.HANDLE
    # DELETE for replacement/unlink, GENERIC_WRITE for append. OPEN_EXISTING only.
    if path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
        raise Refused(f"文件为只读 · {path.name}")
    handle = open_file(str(path), 0x40000000 if append else 0x10000, 7, None, 3, 0x00200000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise Refused(f"文件被占用或没有写入权限 · {path.name}")
    kernel.CloseHandle(wintypes.HANDLE(handle))


def contents(path: Path) -> bytes:
    if path.stat().st_size > 64 * 1024**2:
        raise Refused(f"{path.name} 超过安全改写限制，请单独检查")
    return path.read_bytes()


def stamp(path: Path):
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".asm-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def filter_jsonl(path: Path, remove) -> tuple[bytes, int]:
    kept = bytearray()
    count = 0
    for line in contents(path).splitlines(keepends=True):
        if line.strip() and remove(json.loads(line)):
            count += 1
        else:
            kept.extend(line)
    return bytes(kept), count


def encode(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


@contextmanager
def readonly(root: Path, path: Path):
    inside(root, path)
    wal, shm, journal = [inside(root, Path(str(path) + suf)) for suf in ("-wal", "-shm", "-journal")]
    if journal.exists() or (wal.exists() and wal.stat().st_size and not shm.exists()):
        raise Refused(f"{path.name} 的事务尚未完成，请先用原应用正常退出")
    mode = "mode=ro" if wal.exists() and shm.exists() else "mode=ro&immutable=1"
    db = sqlite3.connect(path.as_uri() + "?" + mode, uri=True, timeout=1.5)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only = ON")
        db.execute("PRAGMA temp_store = MEMORY")
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("BEGIN")
        yield db
    finally:
        db.close()


def column(db, sql, args=()):
    return {row[0] for row in db.execute(sql, args)}


def tables(db):
    return column(db, "SELECT name FROM sqlite_master WHERE type='table'")


def fields(db, table):
    return column(db, "SELECT name FROM pragma_table_info(?)", (table,))


@contextmanager
def edit_databases(root, steps):
    """Keep related native indexes in one SQLite transaction through the file edits."""
    if not steps:
        yield
        return
    aliases = {}
    for path, _, _ in steps:
        inside(root, path)
        for suffix in ("-wal", "-shm", "-journal"):
            inside(root, Path(str(path) + suffix))
        if path not in aliases:
            aliases[path] = "main" if not aliases else f"store{len(aliases)}"
    first = next(iter(aliases))
    db = sqlite3.connect(first.as_uri() + "?mode=rw", uri=True, timeout=1)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        for path, alias in aliases.items():
            if alias != "main":
                db.execute(f"ATTACH DATABASE ? AS {alias}", (path.as_uri() + "?mode=rw",))
        db.execute("PRAGMA secure_delete=ON")
        with db:
            db.execute("BEGIN IMMEDIATE")

            # Refuse unrelated trigger writes on unfamiliar client versions.
            def guard(op, table, field, schema, trigger):
                if trigger and op in (
                    sqlite3.SQLITE_UPDATE,
                    sqlite3.SQLITE_DELETE,
                    sqlite3.SQLITE_INSERT,
                ):
                    if not (
                        trigger == "thread_realtime_items_projection_cleanup"
                        and table == "thread_realtime_items"
                        and op == sqlite3.SQLITE_DELETE
                    ):
                        return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            db.set_authorizer(guard)
            for path, query, args in steps:
                db.execute(query.format(db=aliases[path]), args)
            yield
    finally:
        db.close()


def first_record(path: Path) -> dict:
    with path.open("rb") as stream:
        raw = stream.readline(4 * 1024**2)
    return json.loads(raw) if raw else {}
