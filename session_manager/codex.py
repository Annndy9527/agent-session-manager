"""Codex desktop. User threads belong to the client, private background threads do not."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from .model import UUID, Artifact, Plan, Session, short
from .storage import (
    Refused,
    column,
    contents,
    encode,
    fields,
    files_under,
    first_record,
    inside,
    readonly,
    tables,
)

HISTORY = ("thread_items", "thread_turns", "thread_realtime_items", "thread_history_projection_state")
DEPENDENTS = (
    "thread_attachments",
    "thread_dynamic_tools",
    "thread_read_receipts",
    "guardian_review_feedback",
)
BACKGROUND = {
    "guardian_review": "内部审查",
    "subagent": "子代理",
    "image_generation": "生图",
    "image_gen": "生图",
    "test": "测试",
    "test_session": "测试",
}


def background(row):
    for key in ("thread_source", "source"):
        value = row[key] if key in row.keys() else ""
        if value in BACKGROUND:
            return BACKGROUND[value]
        if key == "source" and value and value.startswith("{") and "subagent" in json.loads(value):
            return "子代理"
    return ""


@dataclass
class Inventory:
    threads: dict
    hidden: dict
    blocked: set
    leftovers: set


class Codex:
    agent = "codex"
    profile = ""

    def __init__(self, root: Path):
        self.root = root
        self.state = root / "state_5.sqlite"
        self.history = root / "thread_history_1.sqlite"
        self.catalog = root / "sqlite/codex.db"
        self.index = root / "session_index.jsonl"

    def inventory(self):
        with readonly(self.root, self.state) as db:
            columns = fields(db, "threads")
            extra = "".join(
                "," + k for k in ("source", "thread_source", "attached_thread_parent_id") if k in columns
            )
            threads = {
                r["id"]: r
                for r in db.execute(
                    "SELECT id,archived,name,title,cwd,updated_at,rollout_path" + extra + " FROM threads"
                )
            }
            linked = set()
            edges = []
            available = tables(db)
            for table in DEPENDENTS:
                if table in available:
                    linked.update(column(db, f"SELECT DISTINCT thread_id FROM {table}"))
            if "thread_spawn_edges" in available:
                edges = list(
                    db.execute("SELECT parent_thread_id,child_thread_id FROM thread_spawn_edges")
                )
                linked.update(child for _, child in edges)
        with readonly(self.root, self.catalog) as db:
            blocked = column(db, "SELECT thread_id FROM local_thread_catalog")
            blocked.update(column(db, "SELECT thread_id FROM active_chat_turns"))
        with readonly(self.root, self.history) as db:
            for table in HISTORY:
                linked.update(column(db, f"SELECT DISTINCT thread_id FROM {table}"))
            if "status" in fields(db, "thread_turns"):
                blocked.update(
                    column(
                        db,
                        "SELECT thread_id FROM thread_turns WHERE status IN ('inProgress','running','pending')",
                    )
                )
        # A replacement thread may still use a file that carries another thread's ID.
        for sid, row in threads.items():
            blocked.update(set(re.findall(UUID, Path(row["rollout_path"] or "").name)) - {sid})
            if row["archived"] or not background(row):
                blocked.add(sid)
            if "attached_thread_parent_id" in columns and row["attached_thread_parent_id"]:
                blocked.add(row["attached_thread_parent_id"])
        blocked.update(parent for parent, child in edges if child in blocked)
        hidden = {sid: background(row) for sid, row in threads.items() if sid not in blocked}
        return Inventory(threads, hidden, blocked, linked - blocked - set(threads))

    def artifacts(self, inv):
        files = defaultdict(list)
        workspaces = {}
        for folder, label in (
            ("sessions", "旧会话正文"),
            ("archived_sessions", "归档正文"),
            ("state-repair-quarantine", "历史修复副本"),
            ("repair-backups", "历史修复副本"),
        ):
            for path, info in files_under(self.root, self.root / folder):
                if not path.name.startswith("rollout-") or not path.name.endswith(
                    (".jsonl", ".jsonl.zst")
                ):
                    continue
                ids = re.findall(UUID, path.name)
                if not ids or inv.blocked.intersection(ids):
                    continue
                if path.suffix == ".zst":
                    if len(ids) != 1:
                        continue
                    sid = ids[0]
                    row = inv.threads.get(sid)
                    if row is not None:
                        native = Path((row["rollout_path"] or "").removeprefix("\\\\?\\"))
                        if path not in (native, Path(str(native) + ".zst")):
                            continue
                    elif not path.name.endswith("-" + sid + ".jsonl.zst"):
                        continue
                else:
                    record = first_record(inside(self.root, path))
                    meta = record.get("payload", {})
                    sid = meta.get("id")
                    # Child rollouts carry the parent's session_id. Their own
                    # payload.id, filename and native path must all agree.
                    parent = meta.get("parent_thread_id")
                    own_child = (
                        parent
                        and meta.get("session_id") == parent
                        and ids == [sid]
                        and (
                            sid not in inv.threads
                            or (sid in inv.hidden and self.body(inv.threads[sid]) == path)
                        )
                    )
                    if (
                        record.get("type") != "session_meta"
                        or sid not in ids
                        or (meta.get("session_id", sid) != sid and not own_child)
                    ):
                        continue
                    workspaces.setdefault(sid, meta.get("cwd") or "")
                files[sid].append(
                    Artifact(
                        path,
                        "后台会话正文" if sid in inv.hidden and folder == "sessions" else label,
                        info,
                    )
                )
        for folder, label in (("generated_images", "生成图片"), ("turn-diff-snapshots", "文件差异快照")):
            base = self.root / folder
            for path, info in files_under(self.root, base):
                sid = path.relative_to(base).parts[0]
                if re.fullmatch(UUID, sid) and sid not in inv.blocked and path.parent != base:
                    files[sid].append(Artifact(path, label, info, base / sid))
        if inside(self.root, self.index).is_file():
            for line in contents(self.index).splitlines():
                if line.strip():
                    sid = json.loads(line).get("id") or ""
                    if re.fullmatch(UUID, sid) and sid not in inv.blocked:
                        files.setdefault(sid, [])
        return files, workspaces

    def body(self, row):
        name = Path((row["rollout_path"] or "").removeprefix("\\\\?\\"))
        if any(name.is_relative_to(self.root / f) for f in ("sessions", "archived_sessions")):
            for path in (name, Path(str(name) + ".zst")):
                if inside(self.root, path).is_file():
                    return path
        return None

    def scan(self):
        inv = self.inventory()
        files, workspaces = self.artifacts(inv)
        for sid, row in inv.threads.items():
            if sid in inv.hidden or not re.fullmatch(UUID, sid):
                continue
            path = self.body(row)
            yield Session(
                self.agent,
                sid,
                short(row["name"] or row["title"], 100) or "无标题会话",
                row["cwd"] or "",
                row["updated_at"],
                path.stat().st_size if path else 0,
                "已归档" if row["archived"] else "未归档",
            )
        for sid in sorted(files.keys() | inv.hidden.keys() | inv.leftovers):
            if not re.fullmatch(UUID, sid):
                continue
            row = inv.threads.get(sid)
            group = files[sid]
            labels = " · ".join(sorted({f.label for f in group}))
            title = (
                inv.hidden[sid] + " · " + (short(row["name"] or row["title"]) or sid[-8:])
                if row
                else labels or ("历史记录" if sid in inv.leftovers else "会话名称索引")
            )
            yield Session(
                self.agent,
                sid,
                title,
                (row["cwd"] if row else workspaces.get(sid)) or "",
                max((f.info.st_mtime for f in group), default=row["updated_at"] if row else 0),
                sum(f.info.st_size for f in group),
                "删除残留",
                reason="客户端未显示的后台会话" if row else "Codex 中已无此会话",
            )

    def plan(self, item, title):
        if title is None:
            return self.residues((item,))
        sid = item.sid
        plan = Plan(self.root, item, title)
        self.watch(plan)
        inv = self.inventory()
        row = inv.threads.get(sid)
        if not row or sid in inv.hidden or item.is_residue:
            raise Refused("会话已变化，请刷新")
        # 'title' stores the first user message. The native user-set title is 'name'.
        plan.statement(self.state, "UPDATE {db}.threads SET name=? WHERE id=?", title, sid)
        with readonly(self.root, self.catalog) as db:
            cataloged = db.execute(
                "SELECT 1 FROM local_thread_catalog WHERE thread_id=?", (sid,)
            ).fetchone()
            if cataloged:
                if not {"display_title", "host_id"} <= fields(db, "local_thread_catalog"):
                    raise Refused("无法确认桌面标题字段")
                if not db.execute(
                    "SELECT 1 FROM local_thread_catalog WHERE thread_id=? AND host_id='local'", (sid,)
                ).fetchone():
                    raise Refused("只支持本地会话改名")
                plan.statement(
                    self.catalog,
                    "UPDATE {db}.local_thread_catalog SET display_title=? WHERE thread_id=? AND host_id='local'",
                    title,
                    sid,
                )
        data = contents(self.index) if inside(self.root, self.index).exists() else b""
        lines = []
        found = False
        for line in data.splitlines(keepends=True):
            entry = json.loads(line) if line.strip() else {}
            if entry.get("id") == sid:
                entry["thread_name"] = title
                line = encode(entry) + b"\n"
                found = True
            lines.append(line)
        if not found:
            stamp = (
                datetime.fromtimestamp(row["updated_at"] or 0, timezone.utc)
                .isoformat()
                .replace("+00:00", "Z")
            )
            if data and not data.endswith(b"\n"):
                lines.append(b"\n")
            lines.append(encode({"id": sid, "thread_name": title, "updated_at": stamp}) + b"\n")
        plan.change(self.index, "会话名称索引", "更新", b"".join(lines))

        def verify():
            with readonly(self.root, self.state) as db:
                if column(db, "SELECT name FROM threads WHERE id=?", (sid,)) != {title}:
                    raise Refused("Codex 原生名称未通过回读")
            if cataloged:
                with readonly(self.root, self.catalog) as db:
                    if column(
                        db,
                        "SELECT display_title FROM local_thread_catalog WHERE thread_id=? AND host_id='local'",
                        (sid,),
                    ) != {title}:
                        raise Refused("Codex 桌面标题未通过回读")

        plan.verify = verify
        return plan

    def watch(self, plan):
        for pattern, known in (
            ("state_*.sqlite", self.state),
            ("thread_history_*.sqlite", self.history),
        ):
            if any(f != known for f in self.root.glob(pattern)):
                raise Refused("发现其他版本的 Codex 数据库，已停止写入")
        for path in (self.state, self.history, self.catalog):
            plan.watch_db(path)

    def residues(self, items):
        if any(item.agent != self.agent or not item.is_residue for item in items):
            raise Refused("请先在 Codex 归档并永久删除")
        ids = {item.sid for item in items}
        plan = Plan(self.root, items[0], group=tuple(items))
        self.watch(plan)
        inv = self.inventory()
        if inv.blocked & ids:
            raise Refused("Codex 中存在普通、归档或运行中的会话，请刷新")
        files, _ = self.artifacts(inv)
        for sid in ids & inv.hidden.keys():
            path = self.body(inv.threads[sid])
            if path and not any(f.path == path for f in files[sid]):
                raise Refused("后台正文与会话 ID 不一致")
        targets = [f for i in sorted(ids) for f in files[i]]
        shared = set()
        with readonly(self.root, self.history) as db:
            images = {f.path.name for f in targets if f.label == "生成图片"}
            if images and "item_json" in fields(db, "thread_items"):
                for owner, data in db.execute(
                    "SELECT thread_id, item_json FROM thread_items WHERE item_json IS NOT NULL"
                ):
                    if owner not in ids:
                        shared.update(name for name in images if name in data)
            for table in HISTORY:
                plan.erase(db, self.history, table, "thread_id", ids)
        with readonly(self.root, self.state) as db:
            available = tables(db)
            for table in DEPENDENTS:
                if table in available:
                    plan.erase(db, self.state, table, "thread_id", ids)
            if "session_model_ids" in available:
                plan.erase(db, self.state, "session_model_ids", "session_id", ids)
            if "thread_spawn_edges" in available:
                plan.erase(db, self.state, "thread_spawn_edges", "child_thread_id", ids)
                plan.erase(db, self.state, "thread_spawn_edges", "parent_thread_id", ids)
            plan.erase(db, self.state, "threads", "id", ids & inv.hidden.keys())
        for f in targets:
            if f.path.name in shared:
                plan.protected.append(f"其他会话引用 · {f.path.name}")
            else:
                plan.remove(f)
        plan.history(self.index, lambda row: row.get("id") in ids, "名称索引")
        return plan
