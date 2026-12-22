"""No test adapter is configured against a real account."""

import json
import os
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

import pytest

from session_manager import wire
from session_manager.antigravity import Antigravity
from session_manager.claude import Claude
from session_manager.service import Manager, local_adapters
from session_manager.storage import Refused, inside
from tests.samples import agy, dump, write
from tests.cli_check import lab_env


def uid():
    return str(uuid.uuid4())


def local(adapter):
    return Manager([adapter], busy=lambda agent: False)


def cc(root, sid, title):
    return write(
        root / "projects" / "project" / f"{sid}.jsonl",
        json.dumps(
            {"type": "user", "sessionId": sid, "cwd": str(root), "message": {"content": "prompt"}}
        )
        + "\n"
        + json.dumps({"type": "custom-title", "sessionId": sid, "customTitle": title}),
    )


@pytest.mark.parametrize("title", ["", "    ", "line\nbreak", "bad\x00name", "a" * 101, "xx\u202e"])
def test_title_validation(tmp_path, title):
    f = cc(tmp_path, uid(), "before")
    orig = f.read_bytes()
    a = Claude(tmp_path)
    with pytest.raises(Refused):
        local(a).preview(next(a.scan()), title)
    assert f.read_bytes() == orig


def test_real_jsonl_format(tmp_path):
    sid, other = uid(), uid()
    target = cc(tmp_path, sid, "相同")
    peer = cc(tmp_path, other, "相同")
    original = target.read_bytes()
    peer_before = peer.read_bytes()
    a = Claude(tmp_path)
    mgr = local(a)
    row = next(x for x in a.scan() if x.sid == sid)
    name = '多语言 / 项目 "X" 🚀'
    mgr.commit(mgr.preview(row, name))
    assert target.read_bytes().startswith(original + b"\n")
    assert json.loads(target.read_bytes().splitlines()[-1]) == {
        "type": "custom-title",
        "sessionId": sid,
        "customTitle": name,
    }
    assert next(x for x in a.scan() if x.sid == sid).title == name
    assert peer.read_bytes() == peer_before


def test_cc_private_files_only(tmp_path):
    sid, other = uid(), uid()
    target = cc(tmp_path, sid, "重名")
    peer = cc(tmp_path, other, "重名")
    preserved = write(tmp_path / "projects" / "project" / "memory" / "rule.md", "keep")
    child = write(target.with_suffix("") / "subagents" / "a.jsonl", "content")
    log = write(tmp_path / "file-history" / sid / "v1", "secret")
    kept = json.dumps({"sessionId": other, "display": sid}) + "\n"
    hist = write(tmp_path / "history.jsonl", json.dumps({"sessionId": sid}) + "\n" + kept)
    before = hist.read_bytes().splitlines(keepends=True)[1]
    index = dump(
        peer.parent / "sessions-index.json", {"entries": [{"sessionId": i} for i in (sid, other)]}
    )
    a = Claude(tmp_path)
    mgr = local(a)
    p = mgr.preview(next(x for x in a.scan() if x.sid == sid))
    assert all(x.exists() for x in [target, child, log])
    mgr.commit(p)
    assert not any(x.exists() for x in [target, child, log])
    assert hist.read_bytes() == before
    assert json.loads(index.read_bytes())["entries"] == [{"sessionId": other}]
    assert peer.is_file() and preserved.read_text() == "keep"


def test_stale_and_busy(tmp_path):
    f = cc(tmp_path, uid(), "safe")
    a = Claude(tmp_path)
    m = local(a)
    p = m.preview(next(a.scan()))
    with pytest.raises(Refused):
        Manager([a], busy=lambda _: True).commit(p)
    assert f.is_file()
    f.write_bytes(f.read_bytes() + b"\n")
    with pytest.raises(Refused):
        m.commit(p)
    assert f.is_file()


def test_claude_detached_files_and_cross_workspace_restore(tmp_path):
    missing, active, history_only = uid(), uid(), uid()
    other = cc(tmp_path, active, "keep")
    protected = write(tmp_path / "file-history" / active / "a", "live")
    auxiliary = write(tmp_path / "tasks" / missing / "a.json", "old")
    output = write(tmp_path / "projects" / "project" / missing / "tool-results" / "a", "old")
    index = dump(
        tmp_path / "projects" / "project" / "sessions-index.json",
        {"entries": [{"sessionId": missing}, {"sessionId": active}]},
    )
    history = write(tmp_path / "history.jsonl", json.dumps({"sessionId": history_only}) + "\n")
    adapter = Claude(tmp_path)
    m = local(adapter)
    detached = [r for r in adapter.scan() if r.is_residue]
    assert {row.sid for row in detached} == {missing, history_only}
    preview = m.preview_residues(detached)
    restored = cc(tmp_path, missing, "restored")
    moved = tmp_path / "projects" / "another" / restored.name
    moved.parent.mkdir()
    restored.rename(moved)
    with pytest.raises(Refused):
        m.commit(preview)
    assert auxiliary.is_file() and output.is_file() and history.stat().st_size
    moved.rename(moved.with_suffix(".inactive"))
    m.commit(m.preview_residues(detached))
    assert not auxiliary.exists() and not output.exists() and not history.stat().st_size
    assert json.loads(index.read_bytes())["entries"] == [{"sessionId": active}]
    assert protected.exists() and other.exists()


def test_file_added_during_preview(tmp_path):
    sid = uid()
    f = cc(tmp_path, sid, "safe")
    a = Claude(tmp_path)
    m = local(a)
    p = m.preview(next(a.scan()))
    new = write(f.with_suffix("") / "subagents" / "escaped", "x")
    with pytest.raises(Refused):
        m.commit(p)
    assert f.exists() and new.exists()


def test_bad_line_blocks_whole_action(tmp_path):
    f = cc(tmp_path, uid(), "safe")
    hist = write(tmp_path / "history.jsonl", "{malformed")
    a = Claude(tmp_path)
    with pytest.raises(ValueError):
        local(a).preview(next(a.scan()))
    assert hist.exists() and f.exists()


def test_hardlinks_and_outside_root(tmp_path):
    root = tmp_path / "safe"
    root.mkdir()
    source = write(tmp_path / "secret", "protected")
    link = root / "link"
    os.link(source, link)
    for p in (source, link, root / ".." / "secret", root):
        with pytest.raises(Refused):
            inside(root, p)
    assert source.read_text() == "protected"


def test_duplicate_identity(tmp_path):
    f = cc(tmp_path, uid(), "safe")
    write(f.parent.parent / "second" / f.name, f.read_bytes())
    rows, errors = local(Claude(tmp_path)).scan()
    assert not rows and errors


def test_wire_preserves_unknown_fields():
    extra = b"\xc0\x02\x87\x01" + wire.field(18, b"more")
    annotated = wire.field(3, b"keep") + wire.field(1, b"before")
    msg = wire.field(1, b"orig") + wire.field(15, annotated) + extra
    out = wire.named(msg, "测试")
    assert out.endswith(extra)
    assert wire.get(wire.get(out, 15), 1).decode() == "测试"
    assert wire.get(wire.get(out, 15), 3) == b"keep"
    with pytest.raises(ValueError):
        wire.named(b"\x0a\xff", "bad")


def test_antigravity_requires_explicit_executable(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("ASM_AGY_EXE", raising=False)
    root = tmp_path / ".gemini" / "antigravity-cli"
    root.mkdir(parents=True)
    assert not list(local_adapters())
    monkeypatch.setenv("ASM_AGY_EXE", "agy.exe")
    with pytest.raises(Refused, match="ASM_AGY_EXE"):
        next(local_adapters()).cli("--version")
    path = tmp_path / "bin" / "agy.exe"
    monkeypatch.setenv("ASM_AGY_EXE", str(path))
    adapter = next(local_adapters())
    assert adapter.root == root.resolve() and adapter.exe == path


@pytest.fixture()
def ag(tmp_path):
    if not os.environ.get("ASM_AGY_EXE"):
        pytest.skip("Set ASM_AGY_EXE to opt into the native Antigravity tests")
    exe = Path(os.environ["ASM_AGY_EXE"])
    home = tmp_path
    root = home / ".gemini" / "antigravity-cli"
    sid, other = uid(), uid()
    agy(root, sid, "before", annotated=False)
    agy(root, other, "neighbor")
    a = Antigravity(root, exe, lab_env(home))
    assert a.root.resolve().is_relative_to(tmp_path)
    assert sid in a.cli("conversations", "list", "--limit", "0")
    row = next(x for x in a.scan() if x.sid == sid)
    return a, row, other


def test_ag_title_and_purge(ag):
    a, row, other = ag
    mgr = local(a)
    title = '中文 "双引号" 🧰'
    mgr.commit(mgr.preview(row, title))
    sid = row.sid
    assert title in a.cli("conversations", "list")
    assert title in (a.root / "cache/conversation_metadata.json").read_text("utf8").replace('\\"', '"')
    assert next(x.title for x in a.scan() if x.sid == sid) == title
    with closing(sqlite3.connect(a.index)) as db:
        assert (
            db.execute(
                "SELECT title FROM conversations_fts WHERE conversation_id=? and chunk_index=-1", (sid,)
            ).fetchone()[0]
            == title
        )
    empty = a.root / "brain" / sid / "scratch"
    empty.mkdir()
    product = write(a.root / "brain" / sid / "plan.md", "result")
    p = mgr.preview(row)
    assert product in p.changes
    outside = write(a.root.parent / "work" / "plan.md", "workspace result")
    mgr.commit(p)
    assert not product.exists()
    assert outside.read_text() == "workspace result"
    assert not empty.exists()
    assert not (a.root / "brain" / sid / ".system_generated").exists()
    assert sid not in a.cli("conversations", "list")
    assert other in a.cli("conversations", "list")
    assert other in (a.root / "history.jsonl").read_text()
    for path in ("jetbox_summaries_proto.pb", "cache/conversation_metadata.json", "history.jsonl"):
        assert sid.encode() not in (a.root / path).read_bytes()
    with closing(sqlite3.connect(a.index)) as db:
        assert db.execute("pragma quick_check").fetchone()[0] == "ok"


def test_ag_native_failure_restores_metadata(ag, monkeypatch):
    a, row, _ = ag
    mgr = local(a)
    plan = mgr.preview(row)
    original = a.cli
    before = {p: p.read_bytes() for p, c in plan.changes.items() if c.op == "更新"}

    def reject(*args):
        if "--yes" in args:
            raise Refused("protected")
        return original(*args)

    monkeypatch.setattr(a, "cli", reject)
    with pytest.raises(Refused):
        mgr.commit(plan)
    assert all(p.read_bytes() == old for p, old in before.items())
    assert (a.root / "conversations" / (row.sid + ".db")).exists()


def test_ag_group_guard(ag):
    a, row, other = ag
    with closing(sqlite3.connect(a.index)) as db:
        db.execute("INSERT INTO conversation_parents VALUES(?,?)", (other, row.sid))
        db.commit()
    with pytest.raises(Refused):
        local(a).preview(row)


def test_ag_missing_body_but_not_missing_summary_is_residue(ag):
    a, row, other = ag
    sid = row.sid
    body = a.root / "conversations" / (sid + ".db")
    absent = body.with_suffix(".absent")
    body.rename(absent)
    with closing(sqlite3.connect(a.index)) as db:
        db.execute("DELETE FROM conversation_summaries WHERE conversation_id=?", (other,))
        db.execute("DELETE FROM conversations_fts WHERE conversation_id=?", (other,))
        db.commit()
    listing = a.cli("conversations", "list", "--limit", "0")
    assert sid not in listing and other in listing
    m = local(a)
    rows = {r.sid: r for r in a.scan()}
    assert rows[sid].is_residue and not rows[other].can_delete
    preview = m.preview(rows[sid])
    absent.rename(body)
    with pytest.raises(Refused):
        m.commit(preview)
    body.rename(absent)
    m.commit(m.preview_residues((rows[sid],)))
    assert sid not in {r.sid for r in a.scan()}
    assert other in a.cli("conversations", "list", "--limit", "0")
    with closing(sqlite3.connect(a.index)) as db:
        for table in ("conversation_summaries", "conversations_fts"):
            assert not db.execute(f"SELECT 1 FROM {table} WHERE conversation_id=?", (sid,)).fetchone()
    assert not (a.root / "brain" / sid).exists()
    for f in ("jetbox_summaries_proto.pb", "cache/conversation_metadata.json", "history.jsonl"):
        assert sid.encode() not in (a.root / f).read_bytes()
        assert other.encode() in (a.root / f).read_bytes()


def test_ag_history_and_caches_only_merge_into_one_preview(ag):
    a, row, other = ag
    ids = {uid(), uid()}
    history = a.root / "history.jsonl"
    with history.open("a", encoding="utf8") as stream:
        for sid in ids:
            stream.write(json.dumps({"conversationId": sid}) + "\n")
            write(a.root / "annotations" / (sid + ".pbtxt"), 'title: "old"')
        stream.write(json.dumps({"display": "unassigned"}) + "\n")
    residues = [r for r in a.scan() if r.is_residue]
    assert {r.sid for r in residues} == ids
    m = local(a)
    m.commit(m.preview_residues(residues))
    assert all(sid not in history.read_text() for sid in ids)
    assert all(sid in history.read_text() for sid in (row.sid, other, "unassigned"))


def test_ag_database_rollback(ag, monkeypatch):
    a, row, other = ag
    mgr = local(a)
    plan = mgr.preview(row, "new name")
    import session_manager.model as model

    real = model.atomic

    def stop(path, data):
        if path.suffix == ".pbtxt":
            raise OSError("access denied")
        real(path, data)

    before = (a.root / "jetbox_summaries_proto.pb").read_bytes()
    monkeypatch.setattr(model, "atomic", stop)
    with pytest.raises(OSError):
        mgr.commit(plan)
    assert (a.root / "jetbox_summaries_proto.pb").read_bytes() == before
    assert next(x.title for x in a.scan() if x.sid == row.sid) == "before"


def test_ag_rejects_unreliable_resume_list(tmp_path, monkeypatch):
    a = Antigravity(tmp_path, tmp_path / "agy.exe")
    sid = uid()
    agy(tmp_path, uid(), "live")
    orphan = write(tmp_path / "annotations" / (sid + ".pbtxt"), 'title:"orphan"')
    monkeypatch.setattr(a, "cli", lambda *args: "Saved conversations: 2\n" + uid() + " test")
    rows, errors = local(a).scan()
    assert not rows and errors and orphan.is_file()
    monkeypatch.setattr(a, "cli", lambda *args: "Saved conversations: 1\n" + sid + " live")
    assert not any(r.is_residue for r in a.scan())
    monkeypatch.setattr(a, "cli", lambda *args: "No saved conversations found.")
    assert {r.sid for r in a.scan() if r.is_residue} == {sid}


def test_ag_stale_summary_cleanup_rolls_back_if_metadata_fails(ag, monkeypatch):
    import session_manager.model as model

    a, row, _ = ag
    sid = row.sid
    body = a.root / "conversations" / (sid + ".db")
    body.rename(body.with_suffix(".absent"))
    target = next(r for r in a.scan() if r.sid == sid)
    assert target.is_residue
    mgr = local(a)
    plan = mgr.preview(target)
    before = {p: p.read_bytes() for p, c in plan.changes.items() if c.op == "更新"}
    real = model.atomic

    def stop(path, data):
        if path.name == "history.jsonl":
            raise OSError("access denied")
        real(path, data)

    monkeypatch.setattr(model, "atomic", stop)
    with pytest.raises(OSError):
        mgr.commit(plan)
    assert all(p.read_bytes() == data for p, data in before.items())
    with closing(sqlite3.connect(a.index)) as db:
        for table in ("conversation_summaries", "conversations_fts"):
            assert db.execute(f"SELECT 1 FROM {table} WHERE conversation_id=?", (sid,)).fetchone()
