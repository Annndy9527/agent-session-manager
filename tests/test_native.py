"""Native title/hidden-session tests. All data lives in a per-test workspace."""

import json
import sqlite3
from contextlib import closing

import pytest

from session_manager.codex import Codex
from session_manager.zcode import ZCode
from session_manager.storage import Refused
from tests.samples import database, dump, write
from tests.test_storage import uid, local


def sql(path, stmt, *args):
    with closing(sqlite3.connect(path)) as db:
        result = db.execute(stmt, args).fetchall()
        db.commit()
        return result


def test_codex_title_hidden_threads_and_leftovers(tmp_path):
    a = Codex(tmp_path)
    live, sub, old, archive, visible, progress, child = [uid() for _ in range(7)]
    database(
        a.state,
        """
    CREATE TABLE threads(id TEXT PRIMARY KEY,name TEXT,title TEXT,source TEXT,thread_source TEXT,
       archived INTEGER,updated_at INT,cwd TEXT,rollout_path TEXT);
    CREATE TABLE thread_spawn_edges(parent_thread_id TEXT,child_thread_id TEXT,status TEXT);
    CREATE TABLE thread_dynamic_tools(thread_id TEXT);
    CREATE TABLE thread_read_receipts(thread_id TEXT);
    """,
    ).close()
    database(
        a.history,
        """
    CREATE TABLE thread_turns(thread_id TEXT,status TEXT);
    CREATE TABLE thread_items(thread_id TEXT, item_json TEXT);
    CREATE TABLE thread_history_projection_state(thread_id TEXT);
    CREATE TABLE thread_realtime_items(thread_id TEXT);
    """,
    ).close()
    database(
        a.catalog,
        """
    CREATE TABLE active_chat_turns(thread_id TEXT);
    CREATE TABLE local_thread_catalog(thread_id TEXT,host_id TEXT,display_title TEXT,pending_observed_title INT);
    """,
    ).close()
    for sid, source in [
        (live, "user"),
        (sub, "guardian_review"),
        (archive, "agent_created_thread"),
        (visible, "image_generation"),
        (progress, "subagent"),
        (child, "subagent"),
    ]:
        path = tmp_path / "sessions" / ("rollout-x-" + sid + ".jsonl")
        if sid == sub:
            write(path.with_suffix(".jsonl.zst"), "owned compressed rollout")
        else:
            dump(path, {"type": "session_meta", "payload": {"id": sid}})
        sql(
            a.state,
            "INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?)",
            sid,
            "测试生图",
            "prompt",
            "vscode",
            source,
            int(sid == archive),
            42,
            str(tmp_path / "workspace"),
            str(path),
        )
        sql(
            a.history,
            "INSERT INTO thread_turns VALUES(?,?)",
            sid,
            "inProgress" if sid == progress else "completed",
        )
        sql(a.history, "INSERT INTO thread_items VALUES(?,'{}')", sid)
    sql(a.history, "INSERT INTO thread_items VALUES(?,'{}')", old)
    sql(a.state, "INSERT INTO thread_spawn_edges VALUES(?,?,'open')", live, child)
    sql(a.state, "INSERT INTO thread_dynamic_tools VALUES(?)", child)
    for sid in (live, visible):
        sql(a.catalog, "INSERT INTO local_thread_catalog VALUES(?,'local','测试生图',0)", sid)
    write(
        a.index,
        "".join(
            json.dumps({"id": i, "thread_name": "测试生图", "updated_at": "2000"}) + "\n"
            for i in (live, sub, live)
        ),
    )
    image = write(tmp_path / "generated_images" / child / "generated.png", "image")
    rows = {r.sid: r for r in a.scan()}
    assert {r.sid for r in rows.values() if r.is_residue} == {sub, child, old}
    mgr = local(a)
    for i in (live, visible, archive, progress):
        with pytest.raises(Refused):
            mgr.preview(rows[i])
    # A failure in the filesystem phase rolls back both SQLite updates.
    import session_manager.model as model
    from unittest.mock import patch

    with patch.object(model, "atomic", side_effect=OSError("locked")):
        with pytest.raises(OSError):
            mgr.rename(rows[live], "refused")
    assert sql(a.state, "SELECT name FROM threads WHERE id=?", live) == [("测试生图",)]
    assert sql(a.catalog, "SELECT display_title FROM local_thread_catalog WHERE thread_id=?", live) == [
        ("测试生图",)
    ]
    mgr.commit(mgr.preview(rows[live], "原生名 🐱"))
    assert sql(a.state, "SELECT name,title FROM threads WHERE id=?", live) == [("原生名 🐱", "prompt")]
    assert sql(a.catalog, "SELECT display_title FROM local_thread_catalog WHERE thread_id=?", live) == [
        ("原生名 🐱",)
    ]
    assert {
        json.loads(line)["thread_name"]
        for line in a.index.read_bytes().splitlines()
        if json.loads(line)["id"] == live
    } == {"原生名 🐱"}
    mgr.commit(mgr.preview_residues([rows[i] for i in (child, sub, old)]))
    assert not image.exists() and not list((tmp_path / "sessions").glob("*.zst"))
    assert not sql(a.state, "SELECT * FROM thread_spawn_edges")
    assert not sql(a.state, "SELECT * FROM thread_dynamic_tools")
    assert not sql(a.history, "SELECT * FROM thread_items WHERE thread_id IN (?,?,?)", child, sub, old)
    assert {r.sid for r in a.scan()} == {live, visible, archive, progress}
    assert sub not in a.index.read_text(encoding="utf8")
    assert next(r for r in a.scan() if r.sid == live).title == "原生名 🐱"


def test_zcode_native_name_child_and_delegated_cleanup(tmp_path):
    a = ZCode(tmp_path)
    main, trial, other, hidden, returned = ["sess_" + uid() for _ in range(5)]
    child = "sess_subagent_agent_" + uid()
    database(
        a.desktop,
        """
    CREATE TABLE tasks(task_id TEXT PRIMARY KEY,title TEXT,archived INT,workspace_path TEXT,updated_at INT,
       title_overridden INT,cli_title TEXT,cli_title_source TEXT,meta_json TEXT);
    CREATE TABLE task_purge(task_id TEXT,state TEXT);
    """,
    ).close()
    database(
        a.database,
        """
    CREATE TABLE session(id TEXT PRIMARY KEY,title TEXT,directory TEXT,time_updated INT,parent_id TEXT,
       title_source TEXT, task_type TEXT, owner_project_path TEXT,time_archived INT);
    CREATE TABLE session_purge(session_id TEXT,workspace_path TEXT,retained_artifacts TEXT,state TEXT);
    CREATE TABLE session_runtime_presence(session_id TEXT);
    CREATE TABLE part(session_id TEXT,data TEXT);
    CREATE TABLE message(session_id TEXT,data TEXT);
    CREATE TABLE session_entry(session_id TEXT,data TEXT);
    CREATE TABLE model_usage(session_id TEXT);
    CREATE TABLE input_history(session_id TEXT,attachments TEXT,text TEXT);
    CREATE TABLE session_input(session_id TEXT);
    """,
    ).close()
    sql(
        a.desktop,
        "INSERT INTO tasks VALUES(?,'测试',0,'work',1,0,'测试','first_input',?)",
        main,
        json.dumps({"taskId": main, "title": "old", "status": "keep"}),
    )
    for sid, kind, title in [
        (main, "interactive", "测试"),
        (child, "subagent_child", "worker"),
        (trial, "test", "trial"),
        (other, "interactive", "普通测试"),
        (hidden, "image_generation", "image"),
        (returned, "subagent_child", "returned"),
    ]:
        sql(
            a.database,
            "INSERT INTO session VALUES(?,?,'work',0,?,'first_input',?,'work',NULL)",
            sid,
            title,
            main if sid == child else None,
            kind,
        )
        sql(a.database, "INSERT INTO part VALUES(?,?)", sid, child if sid == main else "data")
        sql(a.database, "INSERT INTO model_usage VALUES(?)", sid)
    old = "session_" + uid().replace("-", "")
    script = write(a.cli / "exec/bash-startup" / old / "session.sh", "old")
    output = write(
        a.cli / "agents" / main / child.removeprefix("sess_subagent_") / "output.txt", "child result"
    )
    child_log = write(a.cli / "artifacts" / child / "worker.json", "{}")
    kept = write(a.cli / "artifacts" / main / "mine.json", "{}")
    rows = {r.sid: r for r in a.scan()}
    assert {r.sid for r in rows.values() if r.is_residue} == {old, child, trial, hidden, returned}
    mgr = local(a)
    with pytest.raises(Refused):
        mgr.preview(rows[main])
    sql(a.desktop, "CREATE TRIGGER unexpected AFTER UPDATE ON tasks BEGIN DELETE FROM tasks; END")
    with pytest.raises(sqlite3.DatabaseError):
        mgr.rename(rows[main], "invalid")
    assert sql(a.database, "SELECT title FROM session WHERE id=?", main) == [("测试",)]
    assert sql(a.desktop, "SELECT title FROM tasks") == [("测试",)]
    sql(a.desktop, "DROP TRIGGER unexpected")
    mgr.commit(mgr.preview(rows[main], "新标题"))
    assert sql(a.database, "SELECT title,title_source FROM session WHERE id=?", main) == [
        ("新标题", "custom")
    ]
    assert sql(a.desktop, "SELECT title,title_overridden,cli_title,cli_title_source FROM tasks") == [
        ("新标题", 1, "新标题", "custom")
    ]
    data = json.loads(sql(a.desktop, "SELECT meta_json FROM tasks")[0][0])
    assert data["title"] == "新标题" and data["titleOverridden"] and data["status"] == "keep"
    assert next(r for r in a.scan() if r.sid == main).title == "新标题"
    metadata = output.with_name("metadata.json")
    dump(metadata, {"childSessionId": other, "parentSessionId": main})
    with pytest.raises(Refused):
        mgr.preview(rows[child])
    dump(metadata, {"childSessionId": child, "parentSessionId": main})
    preview = mgr.preview(rows[returned])
    sql(a.desktop, "INSERT INTO tasks(task_id,title,archived) VALUES(?,'back',1)", returned)
    with pytest.raises(Refused):
        mgr.commit(preview)
    mgr.commit(mgr.preview_residues([rows[s] for s in (old, child, trial, hidden)]))
    assert not any(p.exists() for p in (script, output, child_log)) and kept.is_file()
    for table, key in (("session", "id"), ("part", "session_id"), ("model_usage", "session_id")):
        assert {r[0] for r in sql(a.database, f"SELECT {key} FROM {table}")} == {main, returned, other}
    assert not [r for r in a.scan() if r.is_residue]
