"""Claude Code JSONL. Preserve historical events and never change session IDs."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .cli_residues import CliResidues
from .model import UUID, Plan, Session, short
from .storage import Refused, contents, encode, inside


def describe(path: Path, strict=False):
    name = generated = prompt = cwd = ""
    matched = False
    malformed = False
    with path.open("rb") as fp:
        for line in fp:
            if not line.strip():
                continue
            if (
                not strict
                and matched
                and cwd
                and prompt
                and b"custom-title" not in line
                and b"ai-title" not in line
            ):
                continue
            try:
                record = json.loads(line)
                if not isinstance(record, dict):
                    raise ValueError
            except ValueError:
                malformed = True
                continue
            kind = record.get("type")
            sid = record.get("sessionId")
            if sid and sid != path.stem:
                # Forked transcripts may include ancestors. Never retarget a different file.
                continue
            if sid == path.stem:
                matched = True
            cwd = cwd or record.get("cwd", "")
            if kind == "custom-title":
                name = record.get("customTitle") or ""
            if kind == "ai-title":
                generated = record.get("aiTitle") or ""
            if kind == "user" and not record.get("isMeta") and not prompt:
                content = (record.get("message") or {}).get("content")
                if isinstance(content, str):
                    prompt = short(content, 54)
    if strict and (not matched or malformed):
        raise Refused("会话内容不完整，或文件与会话 ID 不一致")
    return name or generated or prompt or "无标题会话", cwd, matched and not malformed


class Claude:
    agent = "claude"

    def __init__(self, root: Path, profile="主目录"):
        self.root, self.profile = root, profile

    def projects(self):
        parent = inside(self.root, self.root / "projects")
        if parent.is_dir():
            for project in sorted(parent.iterdir()):
                if inside(self.root, project).is_dir():
                    yield project

    def files(self):
        # /resume is workspace-scoped. Check *all* project directories in this profile.
        for project in self.projects():
            for path in project.iterdir():
                if (
                    path.suffix == ".jsonl"
                    and re.fullmatch(UUID, path.stem)
                    and inside(self.root, path).is_file()
                ):
                    yield path

    def auxiliary_paths(self):
        for directory, label in (
            ("file-history", "文件修改历史"),
            ("session-env", "会话环境"),
            ("tasks", "任务数据"),
            ("todos", "会话待办"),
            ("debug", "调试记录"),
            ("sessions", "会话记录"),
        ):
            parent = inside(self.root, self.root / directory)
            if not parent.is_dir():
                continue
            suffix = {
                "debug": r"\.txt",
                "sessions": r"\.json",
                "todos": rf"(?:-agent-{UUID}\.json)?",
            }.get(directory, "")
            for path in parent.iterdir():
                match = re.fullmatch(rf"({UUID}){suffix}", path.name)
                if not match:
                    continue
                inside(self.root, path)
                if (path.suffix and path.is_file()) or (not path.suffix and path.is_dir()):
                    yield match[1], path, label
        for project in self.projects():
            for path in project.iterdir():
                if re.fullmatch(UUID, path.name) and inside(self.root, path).is_dir():
                    yield path.name, path, "子会话与工具输出"

    def indexes(self):
        for project in self.projects():
            path = inside(self.root, project / "sessions-index.json")
            if path.is_file():
                data = json.loads(contents(path))
                if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
                    raise Refused("无法识别旧版会话索引")
                yield path, data

    def scan(self):
        seen = set()
        for path in self.files():
            seen.add(path.stem)
            title, cwd, valid = describe(path)
            stat = path.stat()
            yield Session(
                self.agent,
                path.stem,
                title,
                cwd or path.parent.name,
                stat.st_mtime,
                stat.st_size,
                "本地" if valid else "只读",
                self.profile,
                "" if valid else "会话文件损坏或身份无法确认",
            )
        orphan = CliResidues(self, seen)
        orphan.history("sessionId")
        for sid, path, label in self.auxiliary_paths():
            orphan.file(sid, path, label)
        for _, data in self.indexes():
            for entry in data["entries"]:
                orphan.add(
                    entry.get("sessionId"), "旧版会话索引", project=entry.get("projectPath") or ""
                )
        yield from orphan.rows("所有工作区均无对应的 Claude Code 主会话文件。")

    def plan(self, item, title):
        if item.is_residue and title is None:
            return self.residues((item,))
        sid = item.sid
        matches = [p for p in self.files() if p.stem == sid]
        if len(matches) != 1 or item.is_residue:
            raise Refused("会话位置不唯一或已变化，请重新扫描")
        plan = Plan(self.root, item, title)
        path = matches[0]
        current, _, _ = describe(path, strict=True)
        if title is not None:
            if current == title:
                raise Refused("新名称与当前名称相同")
            with path.open("rb") as stream:
                stream.seek(-1, 2)
                prefix = b"" if stream.read(1) == b"\n" else b"\n"
            event = {"type": "custom-title", "customTitle": title, "sessionId": sid}
            plan.change(path, "原生显示名称", "追加", prefix + encode(event) + b"\n")

            def verify():
                if describe(path, strict=True)[0] != title:
                    raise Refused("原生标题未生效")

            plan.verify = verify
            return plan

        self.clean_related(plan, {sid})
        plan.change(path, "会话正文")
        return plan

    def residues(self, items):
        if any(i.agent != self.agent or not i.is_residue or i.profile != self.profile for i in items):
            raise Refused("会话来源或配置目录不一致")
        ids = {item.sid for item in items}
        if ids.intersection(file.stem for file in self.files()):
            raise Refused("Claude Code 主会话已恢复，请重新扫描")
        plan = Plan(self.root, items[0], group=tuple(items))
        self.clean_related(plan, ids)
        return plan

    def clean_related(self, plan, ids):
        plan.history(self.root / "history.jsonl", lambda row: row.get("sessionId") in ids)
        for sid, path, label in self.auxiliary_paths():
            if sid in ids:
                if path.is_dir():
                    plan.tree(path, label)
                else:
                    plan.change(path, label)
        for index, data in self.indexes():
            entries = data["entries"]
            kept = [e for e in entries if e.get("sessionId") not in ids]
            if len(kept) != len(entries):
                data["entries"] = kept
                plan.change(index, "旧版会话索引", "更新", encode(data))
