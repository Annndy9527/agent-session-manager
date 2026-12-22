"""Archiving alone must never allow deletion."""

import json
import sqlite3
from contextlib import closing

import pytest

from session_manager.codex import Codex
from session_manager.claude import Claude
from session_manager.service import Manager
from session_manager.zcode import ZCode
from session_manager.storage import Refused
from tests.samples import database, write, dump
from tests.test_storage import uid, local


@pytest.fixture()
def z(tmp_path):
    a = ZCode(tmp_path)
    old, shared, live, unmarked = ["sess_" + uid() for _ in range(4)]
    desktop = database(
        a.desktop,
        """
    CREATE TABLE tasks(task_id TEXT,title TEXT,archived INT,workspace_path TEXT,updated_at INT);
    CREATE TABLE task_purge(task_id TEXT,state TEXT);
    """,
    )
    desktop.execute("insert into tasks values(?,'still here',1,'project',0)", (live,))
    desktop.executemany("insert into task_purge values(?,'deleted')", [(old,), (shared,), (live,)])
    desktop.commit()
    desktop.close()
    cli = database(
        a.database,
        """
    CREATE TABLE session(id TEXT,title TEXT,directory TEXT,time_updated INT,parent_id TEXT);
    CREATE TABLE session_purge(session_id TEXT,workspace_path TEXT,retained_artifacts TEXT,state TEXT);
    CREATE TABLE session_runtime_presence(session_id TEXT);
    CREATE TABLE part(data TEXT);
    CREATE TABLE message(data TEXT);
    CREATE TABLE session_entry(data TEXT);
    CREATE TABLE input_history(attachments TEXT,text TEXT);
    """,
    )
    cli.execute("INSERT INTO session VALUES(?,'preserve','project',0,NULL)", (live,))
    cli.executemany(
        "INSERT INTO session_purge VALUES(?,'project',?,'deleted')",
        [(old, "[]"), (shared, '["KEEP"]'), (live, "[]"), (unmarked, "[]")],
    )
    cli.execute("INSERT INTO part VALUES('retained/shared.png')")
    cli.commit()
    cli.close()
    for sid in (old, shared, live, unmarked):
        write(a.cli / "image-cache" / sid / "image.png", "image-cache")
    write(a.cli / "artifacts" / shared / "KEEP-1.json", "other")
    write(a.cli / "artifacts" / shared / "output.log", "private")
    write(a.cli / "image-cache" / old / "shared.png", "other session")
    write(a.cli / "pdf-cache" / old / "private.pdf", "pdf")
    write(a.cli / "exec/bash-startup" / old / "session.sh", "shell")
    write(a.rollout(old), "user prompt")
    return a, old, shared, live, unmarked


def test_zcode_distinct_archive_vs_purge(z):
    a, old, shared, live, unmarked = z
    rows = {x.sid: x for x in a.scan()}
    assert rows[live].state == "已归档"
    with pytest.raises(Refused):
        local(a).preview(rows[live])
    assert rows[unmarked].is_residue
    assert {x.sid for x in rows.values() if x.can_delete} == {old, shared, unmarked}


def test_group_only_exact_files(z):
    a, old, shared, live, unmarked = z
    m = local(a)
    batch = m.preview_residues([x for x in a.scan() if x.can_delete])
    (p,) = batch.plans
    assert len(p.protected) == 3
    assert a.rollout(old) in p.changes
    assert a.cli / "pdf-cache" / old / "private.pdf" in p.changes
    m.commit(batch)
    assert not any(path.exists() for path in p.changes)
    assert (a.cli / "image-cache" / old / "shared.png").exists()
    assert (a.cli / "artifacts" / shared / "KEEP-1.json").exists()
    assert not (a.cli / "image-cache" / unmarked / "image.png").exists()
    for i in (live, shared):
        assert (a.cli / "image-cache" / i / "image.png").is_file()
    with closing(sqlite3.connect(a.database)) as db:
        assert db.execute("select count(*) from session_purge").fetchone()[0] == 4


def test_changed_zcode_marker(z):
    a, old, *_ = z
    m = local(a)
    row = next(x for x in a.scan() if x.sid == old)
    p = m.preview(row)
    with closing(sqlite3.connect(a.desktop)) as db:
        db.execute("update task_purge set state='restored' where task_id=?", (old,))
        db.commit()
    with pytest.raises(Refused):
        m.commit(p)
    with pytest.raises(Refused):
        m.preview(row)
    assert a.rollout(old).exists()


def test_zcode_deleted_script_mentioned_in_a_tool_log(z):
    a, old, _, live, _ = z
    script = a.cli / "exec/bash-startup" / old / "session.sh"
    sibling = write(a.cli / "exec/bash-startup" / live / script.name, "same name")
    output = json.dumps({"type": "tool", "state": {"output": f"previous run: {old}\n---\n"}})
    with closing(sqlite3.connect(a.database)) as db:
        db.execute("INSERT INTO part VALUES(?)", (output,))
        db.commit()
    m = local(a)
    row = next(x for x in a.scan() if x.sid == old)
    plan = m.preview(row)
    assert script in plan.changes and sibling not in plan.changes
    m.commit(plan)
    assert not script.exists() and sibling.read_text() == "same name"
    with closing(sqlite3.connect(a.database)) as db:
        assert db.execute("SELECT 1 FROM part WHERE data=?", (output,)).fetchone()


def test_zcode_rechecks_retained_snapshots_and_pdf(z):
    a, _, _, live, _ = z
    sid = "sess_" + uid()
    keys = ["tool-result-" + uid() for _ in range(3)]
    pdf = write(a.cli / "pdf-cache" / sid / "pdf-sample.pdf", "copy")
    original = write(a.root / "work" / "original.pdf", "original")
    snapshots = [
        dump(
            a.cli / "artifacts" / sid / f"call_{i}-{key}.json",
            {
                "kind": "workspace_file_before_change",
                "toolCallId": f"call_{i}",
                "files": [{"path": str(original), "existedBefore": False}],
                "version": 1,
            },
        )
        for i, key in enumerate(keys)
    ]
    with closing(sqlite3.connect(a.desktop)) as app, closing(sqlite3.connect(a.database)) as db:
        app.execute("INSERT INTO task_purge VALUES(?,'deleted')", (sid,))
        app.commit()
        db.execute("INSERT INTO session_purge VALUES(?,'work',?,'deleted')", (sid, json.dumps(keys)))
        db.execute("CREATE TABLE session_input(session_id TEXT, payload TEXT)")
        db.commit()
        m = local(a)
        row = next(x for x in a.scan() if x.sid == sid)
        preview = m.preview_residues([row])
        assert set(preview.plans[0].changes) == {pdf, *snapshots}
        assert all(preview.plans[0].changes[f].label == "文件改动快照" for f in snapshots)
        assert not preview.plans[0].protected
        db.execute(
            "INSERT INTO session_input VALUES(?,?)",
            (live, json.dumps({"uri": f"zcode-artifact://{sid}/{keys[0]}"})),
        )
        db.commit()
        with pytest.raises(Refused):
            m.commit(preview)
        assert snapshots[0] not in m.preview(row).changes
        assert all(p.is_file() for p in (pdf, *snapshots))
        db.execute("DELETE FROM session_input WHERE session_id=?", (live,))
        db.execute("INSERT INTO session_input VALUES(?,?)", (live, json.dumps({"artifactId": keys[1]})))
        db.commit()
        assert snapshots[1] not in m.preview(row).changes
        db.execute("DELETE FROM session_input WHERE session_id=?", (live,))
        db.commit()
        m.commit(m.preview_residues([row]))
        assert not any(p.exists() for p in (pdf, *snapshots))
        assert not any(r.sid == sid for r in a.scan())
        assert original.read_text() == "original"
        assert db.execute(
            "SELECT state,retained_artifacts FROM session_purge WHERE session_id=?", (sid,)
        ).fetchone() == ("deleted", json.dumps(keys))


def test_zcode_direct_script_path_still_protected(z):
    a, old, *_ = z
    path = a.cli / "exec/bash-startup" / old / "session.sh"
    with closing(sqlite3.connect(a.database)) as db:
        db.execute("INSERT INTO part VALUES(?)", (json.dumps({"path": str(path)}),))
        db.commit()
    item = next(r for r in a.scan() if r.sid == old)
    assert path not in local(a).preview(item).changes


@pytest.fixture()
def cx(tmp_path):
    a = Codex(tmp_path)
    old, archived, other, history, active = [uid() for _ in range(5)]
    main = database(
        a.state,
        "CREATE TABLE threads(id TEXT,archived INT,name TEXT,title TEXT,cwd TEXT,updated_at INT,rollout_path TEXT);",
    )
    main.execute(
        "INSERT INTO threads VALUES (?,1,'original','existing','project',1,?)",
        (archived, str(tmp_path / "archived_sessions" / f"rollout-x-{archived}.jsonl")),
    )
    main.execute(
        "INSERT INTO threads VALUES (?,0,'new','compressed','project',1,?)",
        (active, str(tmp_path / "sessions" / f"rollout-x-{active}.jsonl")),
    )
    main.commit()
    main.close()
    write(tmp_path / "sessions" / f"rollout-x-{active}.jsonl.zst", "compressed")
    db = database(
        a.history,
        """
        CREATE TABLE thread_items(thread_id TEXT);
        CREATE TABLE thread_turns(thread_id TEXT);
        CREATE TABLE thread_history_projection_state(thread_id TEXT);
        CREATE TABLE thread_realtime_items(thread_id TEXT);""",
    )
    db.execute("INSERT INTO thread_items values(?)", (history,))
    db.commit()
    db.close()
    database(
        a.catalog,
        "CREATE TABLE active_chat_turns(thread_id TEXT);CREATE TABLE local_thread_catalog(thread_id TEXT);",
    ).close()
    # This paginated thread is present in the desktop catalog, even without a main row.
    with closing(sqlite3.connect(a.catalog)) as db:
        db.execute("INSERT INTO local_thread_catalog VALUES(?)", (history,))
        db.commit()
    for sid in (old, archived, other, history):
        dump(
            tmp_path / "archived_sessions" / f"rollout-x-{sid}.jsonl",
            {"type": "session_meta", "payload": {"id": sid, "cwd": "project"}},
        )
    dump(
        tmp_path / "state-repair-quarantine" / f"rollout-demo-{old}_{other}.jsonl",
        {"type": "session_meta", "payload": {"id": old, "session_id": old}},
    )
    write(tmp_path / "generated_images" / old / "result.png", "generated")
    write(a.index, "\n".join(json.dumps({"id": sid}) for sid in (old, archived, history)))
    return a, old, archived, other, history, active


def test_codex_protects_archived_active_and_paginated(cx):
    a, old, archived, other, history, active = cx
    m = local(a)
    rows = {r.sid: r for r in a.scan()}
    assert {i for i, r in rows.items() if r.can_delete} == {old, other}
    assert rows[active].size == 10 and rows[other].is_residue
    assert history not in rows
    for sid in (active, archived):
        with pytest.raises(Refused):
            m.preview(rows[sid])


def test_codex_orphans_without_writing_block_storage(cx):
    a, old, archived, other, *_ = cx
    assert not (a.root / ".codex-global-state.sqlite").exists()
    sid = uid()
    picture = write(a.root / "generated_images" / sid / "only.png", "pixel")
    backup = dump(
        a.root / "repair-backups" / f"rollout-{sid}.jsonl",
        {"type": "session_meta", "payload": {"id": sid}},
    )
    m = local(a)
    rows, errors = m.scan()
    assert not errors
    items = {row.sid: row for row in rows if row.is_residue}
    assert set(items) == {old, other, sid}
    plan = m.preview_residues((items[other], items[sid]))
    assert picture in plan.plans[0].changes and backup in plan.plans[0].changes
    m.commit(plan)
    assert not picture.exists() and not backup.exists()
    assert (a.root / "archived_sessions" / f"rollout-x-{archived}.jsonl").exists()
    assert old in a.index.read_text()


def test_zcode_no_purge_record_and_session_returns(z):
    a, *_ = z
    sid = "sess_" + uid()
    path = write(a.rollout(sid), "sample")
    item = next(x for x in a.scan() if x.sid == sid)
    assert item.is_residue
    m = local(a)
    preview = m.preview(item)
    assert path in preview.changes
    with closing(sqlite3.connect(a.database)) as db:
        db.execute("INSERT INTO session VALUES(?,'restored','project',0,NULL)", (sid,))
        db.commit()
    with pytest.raises(Refused):
        m.commit(preview)
    with pytest.raises(Refused):
        m.preview(item)
    assert path.exists()


def test_codex_single_confirmation_includes_private_repair_and_images(cx):
    a, old, archived, other, history, active = cx
    m = local(a)
    old_item = next(x for x in a.scan() if x.sid == old)
    p = m.preview(old_item)
    assert not p.protected
    assert {c.label for c in p.changes.values()} >= {"历史修复副本", "生成图片"}
    m.commit(p)
    assert old not in a.index.read_text()
    assert archived in a.index.read_text() and history in a.index.read_text()
    assert not (a.root / "generated_images" / old / "result.png").exists()
    assert not any(x.sid == old for x in a.scan())
    for id_ in (other, archived, history):
        assert (a.root / "archived_sessions" / f"rollout-x-{id_}.jsonl").exists()


def test_codex_picture_referenced_by_a_different_thread(cx):
    a, *_, active = cx
    sid = uid()
    image = write(a.root / "generated_images" / sid / "shared-result.png", "kept")
    with closing(sqlite3.connect(a.history)) as db:
        db.execute("ALTER TABLE thread_items ADD COLUMN item_json TEXT")
        db.execute("INSERT INTO thread_items VALUES (?,?)", (active, json.dumps({"image": str(image)})))
        db.commit()
    row = next(r for r in a.scan() if r.sid == sid)
    assert row.is_residue
    m = local(a)
    plan = m.preview(row)
    assert not plan.changes and plan.protected
    with pytest.raises(Refused):
        m.commit(plan)
    assert image.read_text() == "kept"


def test_zcode_runtime_or_desktop_restored_without_purge_record(z):
    a, *_ = z
    running, restored, shared = ("sess_" + uid() for _ in range(3))
    paths = [write(a.rollout(sid), "test") for sid in (running, restored, shared)]
    rows = {r.sid: r for r in a.scan()}
    assert all(rows[s].is_residue for s in (running, restored, shared))
    with closing(sqlite3.connect(a.database)) as db:
        db.execute("INSERT INTO session_runtime_presence VALUES (?)", (running,))
        db.execute("INSERT INTO message VALUES (?)", (json.dumps({"sid": shared}),))
        db.commit()
    with closing(sqlite3.connect(a.desktop)) as db:
        db.execute("INSERT INTO tasks VALUES (?,'restored',1,'project',1)", (restored,))
        db.commit()
    mgr = local(a)
    for sid in (running, restored):
        with pytest.raises(Refused):
            mgr.preview(rows[sid])
    ids = {r.sid for r in a.scan() if r.is_residue}
    assert not ids & {running, restored} and shared in ids
    plan = mgr.preview(rows[shared])
    assert plan.protected and not plan.changes
    assert all(p.is_file() for p in paths)


def test_codex_catalog_restored_before_confirmation(cx):
    a, old, *_ = cx
    m = local(a)
    item = next(x for x in a.scan() if x.sid == old)
    p = m.preview(item)
    with closing(sqlite3.connect(a.catalog)) as db:
        db.execute("insert into active_chat_turns values(?)", (old,))
        db.commit()
    with pytest.raises(Refused):
        m.commit(p)
    with pytest.raises(Refused):
        m.preview(item)
    assert all(f.exists() for f in p.changes)


def test_codex_unknown_schema_is_readonly(cx):
    a, old, *_ = cx
    item = next(x for x in a.scan() if x.sid == old)
    write(a.root / "state_6.sqlite", "new")
    with pytest.raises(Refused):
        local(a).preview(item)


def test_cross_agent_batch_merges_both_shared_indexes(tmp_path, z, cx):
    codex, old, archived, *_ = cx
    extra = uid()
    with codex.index.open("a", encoding="utf-8") as f:
        f.write("\n" + json.dumps({"id": extra}))
    claude = Claude(tmp_path / "cc")
    a, b, keep = uid(), uid(), uid()
    lines = [json.dumps({"sessionId": i}) + "\n" for i in (a, keep, b, a)]
    history = write(claude.root / "history.jsonl", "".join(lines))
    mgr = Manager([claude, codex, z[0]], busy=lambda _: False)
    rows, errors = mgr.scan()
    assert not errors
    targets = [r for r in rows if r.state == "删除残留" and r.sid != keep]
    batch = mgr.preview_residues(targets)
    assert len(batch.plans) == 3
    assert [len(p.changes) for p in batch.plans if p.session.agent == "claude"] == [1]
    assert len(history.read_text().splitlines()) == 4
    assert mgr.commit(batch) == sum(p.reclaim for p in batch.plans)
    assert history.read_text() == lines[1]
    assert archived in codex.index.read_text()
    assert all(sid not in codex.index.read_text() for sid in (old, extra))
    assert not z[0].rollout(z[1]).exists()
    assert (z[0].cli / "artifacts" / z[2] / "KEEP-1.json").exists()
    assert not (codex.root / "generated_images" / old / "result.png").exists()


def test_busy_source_does_not_join_confirmed_batch_after_exit(cx, z):
    busy = {"codex"}
    mgr = Manager([cx[0], z[0]], busy=busy.__contains__)
    rows, _ = mgr.scan()
    batch = mgr.preview_residues(r for r in rows if r.state == "删除残留")
    assert len(batch.skipped) == 1 and "Codex" in batch.skipped[0]
    busy.clear()
    mgr.commit(batch)
    assert cx[1] in cx[0].index.read_text()
    assert not z[0].rollout(z[1]).exists()


def test_batch_rechecks_all_sources_before_writing(tmp_path, cx):
    history = dump(tmp_path / "cc/history.jsonl", {"sessionId": uid()})
    cc = Claude(history.parent)
    mgr = Manager([cc, cx[0]], busy=lambda _: False)
    archived = next(r for r in cx[0].scan() if r.state == "已归档")
    first = next(cc.scan())
    with pytest.raises(Refused):
        mgr.preview_residues([first, archived])
    with pytest.raises(Refused):
        mgr.preview_residues([first, first])
    other = next(r for r in cx[0].scan() if r.sid == cx[1])
    batch = mgr.preview_residues([first, other])
    with closing(sqlite3.connect(cx[0].catalog)) as db:
        db.execute("insert into active_chat_turns values(?)", (other.sid,))
        db.commit()
    with pytest.raises(Refused):
        mgr.commit(batch)
    assert first.sid in history.read_text()
    assert cx[1] in cx[0].index.read_text()
