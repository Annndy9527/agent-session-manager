"""Recognized, ID-owned CLI data left after the session body has disappeared."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field

from .model import UUID, Session
from .storage import inside, walk


@dataclass
class Record:
    labels: set[str] = field(default_factory=set)
    project: str = ""
    updated: float = 0
    size: int = 0


class CliResidues:
    """Group auxiliary files by ID for display. Plans re-check ownership separately."""

    def __init__(self, adapter, live):
        self.adapter = adapter
        self.live = live
        self.entries = defaultdict(Record)

    def add(self, sid, label, *, project="", size=0, updated=0):
        if not isinstance(sid, str) or not re.fullmatch(UUID, sid) or sid in self.live:
            return
        item = self.entries[sid]
        item.labels.add(label)
        item.project = item.project or project
        item.updated = max(item.updated, updated)
        item.size += size

    def file(self, sid, path, label):
        if sid in self.live:
            return
        paths = walk(self.adapter.root, path) if path.is_dir() else (path,)
        for f in paths:
            stat = f.stat()
            self.add(sid, label, size=stat.st_size, updated=stat.st_mtime)

    def history(self, field):
        path = inside(self.adapter.root, self.adapter.root / "history.jsonl")
        if path.is_file():
            with path.open("rb") as stream:
                for line in stream:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    timestamp = row.get("timestamp")
                    self.add(
                        row.get(field),
                        "输入历史",
                        project=row.get("project") or row.get("workspace") or "",
                        size=len(line),
                        updated=timestamp / 1000 if isinstance(timestamp, (int, float)) else 0,
                    )

    def rows(self, reason):
        for sid, item in self.entries.items():
            yield Session(
                self.adapter.agent,
                sid,
                " · ".join(sorted(item.labels)),
                item.project,
                item.updated,
                item.size,
                "删除残留",
                self.adapter.profile,
                reason,
            )
