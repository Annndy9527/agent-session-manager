"""ZCode task index, CLI sessions and ID-owned files."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
import json
from pathlib import Path
import re

import psutil

from .model import ZID, UUID, Artifact, Plan, Session, short
from .storage import Refused, column, contents, encode, fields, files_under, inside, readonly, tables

PRIVATE = (
    "part",
    "message",
    "session_entry",
    "todo",
    "input_history",
    "turn_usage",
    "model_usage",
    "tool_usage",
    "session_input",
    "session_target",
    "session_runtime_presence",
)
INTERNAL = {
    "subagent_child": "子代理",
    "subagent": "子代理",
    "test": "测试",
    "image_generation": "生图",
    "image_gen": "生图",
    "delegate": "委托任务",
}
DELEGATE = (
    "You are handling a local read-only task delegated by ",
    "You are handling public web research delegated by ",
)

# ZCode stores artifact URIs in the message, input and workflow records. A
# session ID occurring in a tool's printed text is not a link to its files.
REFERENCE_FIELDS = {
    "part": ("data",),
    "message": ("data",),
    "session_entry": ("data",),
    "input_history": ("attachments", "text"),
    "session_input": ("payload",),
    "session": ("revert",),
    "workflow_run": ("args_json", "stats_json", "failure_json"),
    "workflow_activity": ("prompt", "opts_json", "result_json", "error_json"),
    "workflow_event": ("payload_json",),
    "dwf_run": ("args_json", "result_json", "failure_json"),
    "dwf_node": ("input_json", "result_json", "error_json", "artifact_id"),
    "dwf_event": ("payload_json",),
    "dwf_actor": ("persona_json",),
}
TOOL_KEY = re.compile(rf"tool-result-{UUID}")
SESSION_PATH = re.compile(rf"({ZID})[\\/]")


def session_links(value):
    # Parse the record first: an escaped newline after an ID in JSON looks
    # like the start of a Windows file path in the raw bytes.
    if isinstance(value, dict):
        for key, child in value.items():
            if key in ("sid", "session_id", "sessionId") and isinstance(child, str):
                yield child
            yield from session_links(child)
    elif isinstance(value, list):
        for child in value:
            yield from session_links(child)
    elif isinstance(value, str):
        yield from SESSION_PATH.findall(value)


def reference_data(cli, ids):
    for table, candidates in REFERENCE_FIELDS.items():
        columns = fields(cli, table)
        keys = [k for k in candidates if k in columns]
        if not keys:
            continue
        owner = "id" if table == "session" else "session_id" if "session_id" in columns else "NULL"
        for sid, *values in cli.execute(f"SELECT {owner},{','.join(keys)} FROM {table}"):
            if sid not in ids:
                yield from (s for s in values if isinstance(s, str) and s)


@dataclass
class Inventory:
    tasks: dict
    sessions: dict
    hidden: dict
    blocked: set
    purges: dict
    leftovers: set


def internal(row, interactive):
    if row["parent_id"] or row["id"].startswith("sess_subagent_agent_"):
        return "子代理"
    if row.get("task_type") in INTERNAL:
        return INTERNAL[row["task_type"]]
    # Old headless delegates used the 'interactive' type. Require all provenance
    # signals together, never a fuzzy search for words in a user's title.
    if (
        row["id"] not in interactive
        and row.get("title_source") == "first_input"
        and not row.get("owner_project_path")
        and (row.get("version") or "").startswith("0.17.")
        and (
            (row["title"] or "").startswith(DELEGATE)
            or Path(row["directory"] or "").name == "zcode-delegate"
        )
    ):
        return "委托任务"
    return ""


class ZCode:
    agent = "zcode"
    profile = ""

    def __init__(self, root: Path):
        self.root = root
        self.desktop = root / "v2/tasks-index.sqlite"
        self.cli = root / "cli"
        self.database = self.cli / "db/db.sqlite"

    def rollout(self, sid):
        return self.cli / "rollout" / f"model-io-{sid}.jsonl"

    def artifacts(self):
        # One walk per known store, never one recursive walk per session.
        groups = defaultdict(list)
        for folder, label in (
            ("image-cache", "图片缓存"),
            ("pdf-cache", "PDF 缓存"),
            ("exec/bash-startup", "Shell 启动脚本"),
            ("artifacts", "工具输出"),
            ("agents", "子代理输出"),
            ("rollout", "模型交互记录"),
        ):
            base = self.cli / folder
            for path, info in files_under(self.root, base):
                parts = path.relative_to(base).parts
                if folder == "rollout":
                    match = re.fullmatch(rf"model-io-({ZID})\.jsonl", path.name)
                    if match and len(parts) == 1:
                        groups[match[1]].append(Artifact(path, label, info))
                    continue
                sid = parts[0]
                if len(parts) < 2 or not re.fullmatch(ZID, sid):
                    continue
                owner = base / sid
                if folder == "agents" and len(parts) >= 3 and re.fullmatch("agent_" + UUID, parts[1]):
                    owner /= parts[1]
                    sid = "sess_subagent_" + parts[1]
                groups[sid].append(Artifact(path, label, info, owner))
        return groups

    def inventory(self, app, cli):
        tasks = {}
        for r in app.execute("SELECT * FROM tasks"):
            if r["task_id"] in tasks:
                raise Refused("多个工作区使用同一任务 ID，已停止操作")
            tasks[r["task_id"]] = dict(r)
        rows = {r["id"]: dict(r) for r in cli.execute("SELECT * FROM session")}
        sessions = {i: r for i, r in rows.items() if not r.get("time_deleted")}
        live = {i: t for i, t in tasks.items() if not t.get("deleted") and not t.get("cli_deleted")}
        blocked = set(live)
        blocked.update(column(app, "SELECT task_id FROM task_purge WHERE state IS NOT 'deleted'"))
        blocked.update(column(cli, "SELECT session_id FROM session_purge WHERE state IS NOT 'deleted'"))
        for entry in cli.execute("SELECT * FROM session_runtime_presence"):
            if (
                "process_id" not in entry.keys()
                or not entry["process_id"]
                or psutil.pid_exists(entry["process_id"])
            ):
                blocked.add(entry["session_id"])
        blocked.update(r["parent_id"] for r in sessions.values() if r["parent_id"])
        for table, key in (
            ("workflow_run", "parent_session_id"),
            ("workflow_activity", "child_session_id"),
            ("dwf_run", "parent_session_id"),
            ("dwf_actor", "session_id"),
        ):
            if key in fields(cli, table):
                blocked.update(column(cli, f"SELECT DISTINCT {key} FROM {table}"))
        interactive = set()
        linked = set(rows)
        for table in PRIVATE:
            if "session_id" in fields(cli, table) and table != "session_runtime_presence":
                owners = column(cli, f"SELECT DISTINCT session_id FROM {table}")
                linked.update(owners)
                if table in ("session_input", "input_history"):
                    interactive.update(owners)
        purges = {
            r["session_id"]: dict(r)
            for r in cli.execute("SELECT * FROM session_purge WHERE state='deleted'")
        }
        hidden = {}
        for sid, row in sessions.items():
            kind = internal(row, interactive)
            if kind and sid not in blocked and not row.get("time_archived"):
                hidden[sid] = kind
            else:
                blocked.add(sid)
        return Inventory(live, sessions, hidden, blocked, purges, linked - blocked)

    def scan(self):
        with readonly(self.root, self.desktop) as app, readonly(self.root, self.database) as cli:
            inv = self.inventory(app, cli)
        files = self.artifacts()
        for sid, row in inv.sessions.items():
            if not re.fullmatch(ZID, sid) or sid in inv.hidden:
                continue
            task = inv.tasks.get(sid, {})
            archived = task.get("archived") or row.get("time_archived")
            state = "已归档" if archived else "未归档"
            if row["parent_id"] and not task:
                state = "只读"
            yield Session(
                self.agent,
                sid,
                short(task.get("title") or row["title"], 100) or "无标题会话",
                row["directory"] or "",
                (row["time_updated"] or 0) / 1000,
                sum(f.info.st_size for f in files[sid]),
                state,
            )
        for sid in sorted((files.keys() | inv.leftovers) - inv.blocked - {None}):
            if not sid or not re.fullmatch(ZID, sid):
                continue
            row = inv.sessions.get(sid)
            group = files[sid]
            title = " · ".join(sorted({f.label for f in group})) or "历史记录"
            if row:
                title = inv.hidden[sid] + " · " + (short(row["title"]) or sid[-8:])
            project = row["directory"] if row else inv.purges.get(sid, {}).get("workspace_path")
            yield Session(
                self.agent,
                sid,
                title,
                project or "",
                max(
                    (f.info.st_mtime for f in group),
                    default=(row["time_updated"] or 0) / 1000 if row else 0,
                ),
                sum(f.info.st_size for f in group),
                "删除残留",
                reason="客户端未显示的后台会话" if row else "ZCode 中已无此会话",
            )

    def plan(self, item, title):
        if title is None:
            return self.residues((item,))
        plan = Plan(self.root, item, title)
        sid = item.sid
        plan.watch_db(self.desktop)
        plan.watch_db(self.database)
        with readonly(self.root, self.desktop) as app, readonly(self.root, self.database) as cli:
            inv = self.inventory(app, cli)
        row = inv.sessions.get(sid)
        if not row or sid in inv.hidden or item.is_residue or row["parent_id"]:
            raise Refused("会话状态已变化，请刷新")
        clock = (
            ",time_title_updated=CAST((julianday('now')-2440587.5)*86400000 AS INTEGER)"
            if "time_title_updated" in row
            else ""
        )
        plan.statement(
            self.database,
            "UPDATE {db}.session SET title=?,title_source='custom'" + clock + " WHERE id=?",
            title,
            sid,
        )
        task = inv.tasks.get(sid)
        if task:
            meta = json.loads(task["meta_json"] or "{}")
            if meta.get("taskId", sid) != sid:
                raise Refused("桌面会话 ID 不一致")
            meta.update(title=title, titleOverridden=True)
            plan.statement(
                self.desktop,
                "UPDATE {db}.tasks SET title=?,title_overridden=1,cli_title=?,cli_title_source='custom',meta_json=? WHERE task_id=?",
                title,
                title,
                encode(meta).decode(),
                sid,
            )

        def verify():
            with readonly(self.root, self.database) as db:
                if column(
                    db, "SELECT title FROM session WHERE id=? AND title_source='custom'", (sid,)
                ) != {title}:
                    raise Refused("ZCode 原生名称未通过回读")
            if task:
                with readonly(self.root, self.desktop) as db:
                    if column(
                        db,
                        "SELECT title FROM tasks WHERE task_id=? AND title_overridden=1 AND title=cli_title",
                        (sid,),
                    ) != {title}:
                        raise Refused("ZCode 桌面标题未通过回读")

        plan.verify = verify
        return plan

    @staticmethod
    def shared(cli, ids, files):
        # Look outside the selected rows. An event mentioning a child ID is not
        # a second copy of its transcript. Preserve actual shared file references.
        blocked = set()
        referenced = set()
        names = {
            f.path.name
            for i in ids
            for f in files[i]
            if f.path.suffix.lower() != ".sh" and f.label != "子代理输出"
        }
        tokens = re.compile(r"[\w.\-]+")
        special = {n for n in names if not tokens.fullmatch(n)}
        for data in reference_data(cli, ids):
            if "sess_" in data or "session_" in data:
                try:
                    value = json.loads(data)
                except json.JSONDecodeError:
                    value = data
                referenced.update(session_links(value))
            if "tool-result-" in data:
                blocked.update(TOOL_KEY.findall(data))
            if names and "." in data:
                blocked.update(names.intersection(tokens.findall(data)))
                blocked.update(n for n in special if n in data)
        return referenced, blocked

    def retained(self, purge, group, blocked):
        """Recheck deletion-time snapshots against the references that still exist."""
        keys = json.loads(purge.get("retained_artifacts") or "[]")
        if not isinstance(keys, list) or not all(isinstance(k, str) and k for k in keys):
            raise Refused("无法识别文件保留规则")
        keep = set(keys)
        snapshots = set()
        for key in keys:
            if not TOOL_KEY.fullmatch(key) or key in blocked:
                continue
            matches = [f.path for f in group if key in f.path.name]
            if not matches:
                # An earlier partial cleanup can leave just the session cache.
                keep.discard(key)
                continue
            if len(matches) != 1 or matches[0].suffix != ".json":
                continue
            path = matches[0]
            record = json.loads(contents(inside(self.root, path)))
            if (
                isinstance(record, dict)
                and record.get("kind") == "workspace_file_before_change"
                and record.get("version") == 1
                and record.get("toolCallId")
                and path.name == f"{record.get('toolCallId')}-{key}.json"
            ):
                keep.discard(key)
                snapshots.add(path)
        return keep, snapshots

    def residues(self, items):
        if any(not i.is_residue or i.agent != self.agent for i in items):
            raise Refused("请先在 ZCode 归档并永久删除")
        ids = {i.sid for i in items}
        plan = Plan(self.root, items[0], group=tuple(items))
        plan.watch_db(self.desktop)
        plan.watch_db(self.database)
        files = self.artifacts()
        with readonly(self.root, self.desktop) as app, readonly(self.root, self.database) as cli:
            inv = self.inventory(app, cli)
            if ids & inv.blocked:
                raise Refused("ZCode 中存在普通、归档或运行中的会话，请刷新")
            referenced, blocked = self.shared(cli, ids, files)
            for sid in sorted(ids):
                keep, snapshots = self.retained(inv.purges.get(sid, {}), files[sid], blocked)
                for f in files[sid]:
                    if f.label == "子代理输出" and f.path.name == "metadata.json":
                        meta = json.loads(contents(inside(self.root, f.path)))
                        if (
                            meta.get("childSessionId") != sid
                            or meta.get("parentSessionId") != f.folder.parent.name
                        ):
                            raise Refused("子代理输出与会话 ID 不一致")
                    if (
                        (sid in referenced and not sid.startswith("sess_subagent_agent_"))
                        or f.path.name in blocked
                        or (keep and f.label in ("PDF 缓存", "图片缓存"))
                        or any(k in f.path.name for k in keep)
                    ):
                        plan.protected.append(f"保留引用 · {f.path.relative_to(self.root)}")
                    else:
                        plan.remove(replace(f, label="文件改动快照") if f.path in snapshots else f)
            for table in PRIVATE:
                if "session_id" in fields(cli, table):
                    plan.erase(cli, self.database, table, "session_id", ids)
            if "session_task_link" in tables(cli):
                plan.erase(cli, self.database, "session_task_link", "child_session_id", ids)
            plan.erase(cli, self.database, "session", "id", ids & inv.leftovers)
        return plan
