"""Antigravity CLI 1.6.1: native cleanup plus explicit cache reconciliation."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote

from . import wire
from .cli_residues import CliResidues
from .model import UUID, Plan, Session, short
from .storage import Refused, column, contents, encode, inside, readonly


def annotation(original, title):
    line = b"title:" + encode(title)
    pattern = rb'(?m)^[ \t]*title[ \t]*:[ \t]*"(?:\\.|[^"\\])*"[ \t]*\r?$'
    if re.search(pattern, original):
        return re.sub(pattern, lambda _: line, original, count=1)
    if re.search(rb"\btitle\s*:", original):
        raise Refused("此版本的标题标注格式未知")
    return original.rstrip() + (b"\n" if original else b"") + line + b"\n"


class Antigravity:
    agent = "agy"
    profile = ""

    def __init__(self, root: Path, executable: Path, env=None):
        self.root = root
        self.exe = executable
        self.env = env
        self.index = root / "conversation_summaries.db"

    def cli(self, *args):
        profile = Path((self.env or os.environ)["USERPROFILE"])
        if (profile / ".gemini" / "antigravity-cli").resolve() != self.root:
            raise Refused("Antigravity CLI 指向其他目录")
        if not self.exe.is_absolute() or self.exe.name.lower() != "agy.exe" or not self.exe.is_file():
            raise Refused("请将 ASM_AGY_EXE 设为可信 agy.exe 的绝对路径")
        try:
            run = subprocess.run(
                [str(self.exe), *args],
                capture_output=True,
                cwd=self.root,
                env=self.env,
                timeout=35,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise Refused("Antigravity 未及时响应，请稍后重新扫描") from exc
        if run.returncode:
            raise Refused("Antigravity 拒绝操作，请确认会话已关闭并重新扫描")
        return run.stdout.decode("utf-8", "replace").strip()

    def listed_ids(self):
        output = self.cli("conversations", "list", "--limit", "0")
        if output == "No saved conversations found.":
            return set()
        count = re.search(r"Saved conversations:\s*(\d+)\b", output)
        ids = set(re.findall(rf"(?m)^({UUID})\s", output))
        if not count or not ids or len(ids) != int(count[1]):
            raise Refused("无法核实 Antigravity 的完整恢复列表，已停止清理")
        return ids

    def inventory(self):
        with readonly(self.root, self.index) as db:
            archived = column(db, "SELECT conversation_id FROM conversations_fts WHERE archived=1")
            indexed = column(db, "SELECT DISTINCT conversation_id FROM conversations_fts")
            linked = column(db, "SELECT parent_id FROM conversation_parents")
            linked.update(column(db, "SELECT conversation_id FROM conversation_parents"))
            rows = {}
            for row in db.execute("SELECT * FROM conversation_summaries"):
                sid = row["conversation_id"]
                if re.fullmatch(UUID, sid):
                    rows[sid] = row
                    linked.update((row["parent_conversation_id"], row["winning_conversation_id"]))
                    if (
                        row["parent_conversation_id"]
                        or row["battle_id"]
                        or row["not_fully_idle"]
                        or row["app_data_dir"] not in ("", "antigravity-cli")
                    ):
                        linked.add(sid)
        bodies = {}
        folder = inside(self.root, self.root / "conversations")
        if folder.is_dir():
            for path in folder.iterdir():
                if re.fullmatch(UUID + r"\.db", path.name) and inside(self.root, path).is_file():
                    bodies[path.stem] = path.stat()
        metadata = inside(self.root, self.root / "cache/conversation_metadata.json")
        cached = json.loads(contents(metadata))["conversations"] if metadata.is_file() else {}
        for sid, entry in cached.items():
            summary = entry["summary"]
            if (
                summary.get("ID") != sid
                or summary.get("Cloud")
                or summary.get("AppDataDir", "") not in ("", "antigravity-cli")
            ):
                linked.add(sid)
        return rows, indexed | rows.keys(), archived, linked, bodies, cached

    @staticmethod
    def workspace(row):
        folders = json.loads(row["workspace_uris"] or "[]")
        return unquote(folders[0]).removeprefix("file:///").replace("/", "\\") if folders else ""

    def artifacts(self):
        for directory, suffixes, label in (
            ("annotations", (".pbtxt",), "原生标注"),
            ("conversations_precompact", (".db", ".db-wal", ".db-shm", ".pb"), "压缩前副本"),
            ("conversations", (".db-wal", ".db-shm", ".pb"), "会话附属文件"),
            ("brain", ("",), "会话日志或产物"),
        ):
            folder = inside(self.root, self.root / directory)
            if not folder.is_dir():
                continue
            for path in folder.iterdir():
                if path.suffix not in suffixes or not re.fullmatch(UUID, path.stem):
                    continue
                inside(self.root, path)
                if (directory == "brain" and path.is_dir()) or (directory != "brain" and path.is_file()):
                    yield path.stem, path, label

    def scan(self):
        if not inside(self.root, self.index).is_file():
            if (self.root / "conversations").exists():
                raise Refused("找不到 Antigravity 摘要库，无法确认会话状态")
            return
        rows, indexed, archived, linked, bodies, cached = self.inventory()
        pending = CliResidues(self, linked | archived | bodies.keys())
        for sid in indexed:
            if sid in rows:
                pending.add(sid, "会话摘要", project=self.workspace(rows[sid]))
            else:
                pending.add(sid, "搜索索引")
        for sid in cached:
            pending.add(sid, "恢复列表缓存")
        last = inside(self.root, self.root / "cache/last_conversations.json")
        if last.is_file():
            for sid in json.loads(contents(last)).values():
                pending.add(sid, "最近会话记录")
        jet = inside(self.root, self.root / "jetbox_summaries_proto.pb")
        if jet.is_file():
            for number, entry, _ in wire.fields(contents(jet)):
                if number == 1 and entry is not None:
                    pending.add(wire.get(entry, 1).decode(), "摘要缓存")
        pending.history("conversationId")
        for sid, path, label in self.artifacts():
            pending.file(sid, path, label)
        # Native listing can recover a conversation even when the summary is gone.
        if pending.entries:
            for sid in self.listed_ids():
                pending.entries.pop(sid, None)
        for sid in (rows.keys() | bodies.keys()) - pending.entries.keys():
            row = rows.get(sid)
            stat = bodies.get(sid)
            state = "已归档" if sid in archived else "本地"
            reason = ""
            if not row or not stat:
                state, reason = "只读", "正文和摘要不完整，原生会话或关联记录仍存在"
            elif row["not_fully_idle"]:
                state, reason = "使用中", "请先在 Antigravity 中停止任务"
            elif sid in linked:
                state, reason = "只读", "关联会话需要在原生客户端管理"
            yield Session(
                self.agent,
                sid,
                (row["title"] or short(row["preview"]) if row else "") or "无标题会话",
                self.workspace(row) if row else "",
                stat.st_mtime if stat else 0,
                stat.st_size if stat else 0,
                state,
                reason=reason,
            )
        yield from pending.rows("Antigravity 的恢复列表中没有此会话，本机也没有对应的会话正文。")

    def checked_summary(self, db, sid, deleting):
        row = db.execute(
            "SELECT * FROM conversation_summaries WHERE conversation_id=?", (sid,)
        ).fetchone()
        if not row or row["not_fully_idle"] or row["parent_conversation_id"] or row["battle_id"]:
            raise Refused("会话状态已变化或关联其他会话")
        if row["app_data_dir"] not in ("", "antigravity-cli"):
            raise Refused("仅支持本机 CLI 会话")
        if deleting:
            for sql in (
                "SELECT 1 FROM conversation_parents WHERE parent_id=? OR conversation_id=?",
                "SELECT 1 FROM conversation_summaries WHERE parent_conversation_id=? OR winning_conversation_id=?",
            ):
                if db.execute(sql, (sid, sid)).fetchone():
                    raise Refused("发现关联子会话，请从原生界面核对整组后再删除")
        raw = row["raw_summary"]
        if not raw or wire.get(wire.get(raw, 17), 6) != sid.encode():
            raise Refused("摘要版本或会话身份不匹配")
        return row

    @contextmanager
    def edit_index(self):
        db = sqlite3.connect(self.index.as_uri() + "?mode=rw", uri=True, timeout=1.0)
        try:
            with db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger'").fetchone():
                    raise Refused("摘要库含未知触发器，禁止写入")
                yield db
                db.commit()
        finally:
            db.close()

    @contextmanager
    def rename_db(self, sid, title):
        with self.edit_index() as db:
            row = self.checked_summary(db, sid, False)
            db.execute(
                "UPDATE conversation_summaries SET title=?,raw_summary=? WHERE conversation_id=?",
                (title, wire.named(row["raw_summary"], title), sid),
            )
            db.execute(
                "UPDATE conversations_fts SET title=? WHERE conversation_id=? AND chunk_index=-1",
                (title, sid),
            )
            yield

    @contextmanager
    def remove_index(self, ids):
        with self.edit_index() as db:
            for sid in ids:
                if inside(self.root, self.root / "conversations" / (sid + ".db")).exists():
                    raise Refused("会话已恢复，已停止清理")
                if db.execute(
                    "SELECT 1 FROM conversation_summaries WHERE conversation_id=?", (sid,)
                ).fetchone():
                    self.checked_summary(db, sid, True)
                db.execute("DELETE FROM conversations_fts WHERE conversation_id=?", (sid,))
                db.execute("DELETE FROM conversation_summaries WHERE conversation_id=?", (sid,))
            yield

    def caches(self, plan):
        ids = {item.sid for item in plan.group} or {plan.session.sid}
        title = plan.title
        jet = inside(self.root, self.root / "jetbox_summaries_proto.pb")
        if jet.exists():
            transform = None if title is None else lambda buf: wire.named(buf, title)
            data = contents(jet)
            for sid in ids:
                data = wire.edit_map(data, sid, transform)
            plan.change(jet, "原生摘要缓存", "更新", data)
        metadata = inside(self.root, self.root / "cache" / "conversation_metadata.json")
        if metadata.exists():
            info = json.loads(contents(metadata))
            records = info["conversations"]
            matches = ids & records.keys()
            for sid in matches:
                obj = records[sid]["summary"]
                if obj.get("ID") != sid or obj.get("Cloud"):
                    raise Refused("缓存与本地会话不一致")
                if title is None:
                    del records[sid]
                else:
                    obj["Title"] = title
            if matches:
                plan.change(metadata, "恢复列表缓存", "更新", encode(info))
        if title is None:
            last = inside(self.root, self.root / "cache" / "last_conversations.json")
            if last.exists():
                old = json.loads(contents(last))
                filtered = {k: v for k, v in old.items() if v not in ids}
                if old != filtered:
                    plan.change(last, "最近会话记录", "更新", encode(filtered))
            plan.history(self.root / "history.jsonl", lambda r: r.get("conversationId") in ids)

    def preview_native(self, sid):
        output = self.cli("conversations", "clean", "--dry-run", sid)
        ids = re.findall(UUID, output)
        if (
            ids != [sid]
            or "Dry run only" not in output
            or not re.search(r"Matched 1 (?:main )?conversation", output)
        ):
            raise Refused("原生预演返回多个目标、会话被占用或预演格式发生变化")

    def verify(self, sid, title):
        listing = self.cli("conversations", "list", "--limit", "0")
        line = next((line for line in listing.splitlines() if line.startswith(sid)), "")
        with readonly(self.root, self.index) as db:
            if title is None:
                for table in ("conversation_summaries", "conversations_fts", "conversation_parents"):
                    if db.execute(f"SELECT 1 FROM {table} WHERE conversation_id=?", (sid,)).fetchone():
                        raise Refused("原生删除后仍有索引记录，请重新扫描")
                if line:
                    raise Refused("CLI 仍列出这条会话")
            else:
                row = self.checked_summary(db, sid, False)
                if (
                    row["title"] != title
                    or wire.get(wire.get(row["raw_summary"], 15), 1) != title.encode()
                    or not line
                    or title[:16] not in line
                ):
                    raise Refused("写入后原生 CLI 标题未通过核验，请重新扫描")

    def residues(self, items):
        if any(item.agent != self.agent or not item.is_residue for item in items):
            raise Refused("只能清理 Antigravity 的会话残留")
        if self.cli("--version") != "1.6.1":
            raise Refused("此版本的 Antigravity 未验证，暂时只读")
        ids = {item.sid for item in items}
        plan = Plan(self.root, items[0], group=tuple(items))
        for sid in ids:
            plan.watch(self.root / "conversations" / (sid + ".db"))
        if ids & self.listed_ids():
            raise Refused("Antigravity 仍可恢复此会话，请重新扫描")
        plan.watch_db(self.index)
        rows, indexed, archived, linked, bodies, _ = self.inventory()
        if ids & (archived | linked | bodies.keys()):
            raise Refused("会话正文、归档或关联记录仍存在，请重新扫描")
        stale = ids & indexed
        if stale:
            with readonly(self.root, self.index) as db:
                for sid in stale & rows.keys():
                    self.checked_summary(db, sid, True)
            plan.change(self.index, f"仅移除 {len(stale)} 条会话的摘要与搜索记录", "清理索引")
            plan.transaction = lambda: self.remove_index(stale)
        self.caches(plan)
        for sid, path, label in self.artifacts():
            if sid in ids:
                if path.is_dir():
                    plan.tree(path, "会话日志与产物")
                else:
                    plan.change(path, label)
        return plan

    def plan(self, item, title):
        if item.is_residue:
            return self.residues((item,))
        if self.cli("--version") != "1.6.1":
            raise Refused("此版本的 Antigravity 未验证，暂时只读")
        sid = item.sid
        plan = Plan(self.root, item, title)
        path = inside(self.root, self.root / "conversations" / (sid + ".db"))
        mark = inside(self.root, self.root / "annotations" / (sid + ".pbtxt"))
        with readonly(self.root, path) as db:
            if column(db, "SELECT DISTINCT cascade_id FROM trajectory_meta") != {sid}:
                raise Refused("会话正文与 ID 不一致")
        with readonly(self.root, self.index) as db:
            row = self.checked_summary(db, sid, title is None)
            if title == row["title"]:
                raise Refused("新名称与当前名称相同")
        plan.watch_db(path)
        plan.watch_db(self.index)
        self.caches(plan)
        if title is not None:
            plan.change(
                mark, "手动标题标注", "更新", annotation(contents(mark) if mark.exists() else b"", title)
            )
            plan.transaction = lambda: self.rename_db(sid, title)
        else:
            # Validate even sidecar paths before invoking the native preview.
            targets = [
                inside(self.root, self.root / folder / (sid + suffix))
                for folder in ("conversations", "conversations_precompact")
                for suffix in (".db", ".db-wal", ".db-shm", ".pb")
            ]
            self.preview_native(sid)
            for target in targets:
                plan.change(target, "会话库及原生副本", "原生删除")
            plan.change(mark, "原生标注", "原生删除")
            plan.tree(self.root / "brain" / sid, "会话日志与产物")
            plan.native = lambda: self.cli("conversations", "clean", "--yes", sid)
        plan.verify = lambda: self.verify(sid, title)
        return plan
