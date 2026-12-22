import json
import sqlite3
import uuid
from pathlib import Path

from session_manager import wire


def write(path: Path, value: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, bytes):
        path.write_bytes(value)
    else:
        path.write_text(value, encoding="utf-8")
    return path


def dump(path, value):
    return write(path, json.dumps(value, ensure_ascii=False))


def database(path: Path, sql: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(sql)
    return conn


def agy(root: Path, sid: str, title: str, *, annotated=True):
    traj = str(uuid.uuid4())
    uri = root.parent.as_uri()
    stamp = "2000-01-01 12:00:00+00:00"
    meta = wire.field(3, traj.encode()) + wire.field(6, sid.encode()) + wire.field(7, uri.encode())
    raw = (
        wire.field(1, title.encode())
        + b"\x10\x01"
        + wire.field(4, traj.encode())
        + wire.field(9, wire.field(1, uri.encode()))
        + wire.field(15, wire.field(1, title.encode()) if annotated else b"")
        + wire.field(17, meta)
        + b"\xb0\x01\x04"
    )
    db = database(
        root / "conversation_summaries.db",
        """
        CREATE TABLE IF NOT EXISTS conversation_summaries(
          conversation_id TEXT PRIMARY KEY,title TEXT,preview TEXT,step_count INT,last_modified_time DATETIME,workspace_uris TEXT,
          status TEXT DEFAULT '',source TEXT DEFAULT '',project_id TEXT DEFAULT '',agent_name TEXT DEFAULT '',parent_conversation_id TEXT DEFAULT '',
          nesting_depth INT DEFAULT 0,battle_id TEXT DEFAULT '',winning_conversation_id TEXT DEFAULT '',not_fully_idle numeric DEFAULT 0,
          killed numeric DEFAULT 0,last_user_input_time DATETIME,last_user_input_step_index INTEGER DEFAULT 0,app_data_dir TEXT,raw_summary BLOB,group_id TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS conversation_parents(conversation_id TEXT PRIMARY KEY, parent_id TEXT NOT NULL);
        CREATE VIRTUAL TABLE IF NOT EXISTS conversations_fts USING fts5(conversation_id UNINDEXED,chunk_index UNINDEXED,archived UNINDEXED,title,user_body);
    """,
    )
    db.execute(
        """INSERT INTO conversation_summaries(conversation_id,title,preview,step_count,last_modified_time,workspace_uris,
        last_user_input_time,app_data_dir,raw_summary) VALUES (?,?,?,1,?,?,?,'antigravity-cli',?)""",
        (sid, title, "sample question", stamp, json.dumps([uri]), stamp, raw),
    )
    db.execute("INSERT INTO conversations_fts VALUES (?,-1,0,?,'')", (sid, title))
    db.execute("INSERT INTO conversations_fts VALUES (?,0,0,'','message')", (sid,))
    db.commit()
    db.close()
    db = database(
        root / "conversations" / (sid + ".db"),
        """
        CREATE TABLE trajectory_meta(trajectory_id TEXT PRIMARY KEY,cascade_id TEXT,trajectory_type INTEGER,source INTEGER);
        CREATE TABLE steps(idx INTEGER PRIMARY KEY,step_type INTEGER,status INTEGER,has_subtrajectory NUMERIC,metadata BLOB,error_details BLOB,permissions BLOB,task_details BLOB,render_info BLOB,step_payload BLOB,step_format INTEGER);
        CREATE TABLE trajectory_metadata_blob(id TEXT PRIMARY KEY,data BLOB);
        CREATE TABLE gen_metadata(idx INTEGER PRIMARY KEY,data BLOB,size INTEGER);
        CREATE TABLE executor_metadata(idx INTEGER PRIMARY KEY,data BLOB);
        CREATE TABLE parent_references(idx INTEGER PRIMARY KEY,data BLOB);
        CREATE TABLE battle_mode_infos(idx INTEGER PRIMARY KEY,data BLOB);
    """,
    )
    db.execute("INSERT INTO trajectory_meta VALUES(?,?,4,17)", (traj, sid))
    db.execute("INSERT INTO trajectory_metadata_blob VALUES('main',?)", (meta,))
    db.commit()
    db.close()
    if annotated:
        write(root / "annotations" / f"{sid}.pbtxt", "title:" + json.dumps(title, ensure_ascii=False))
    with (root / "jetbox_summaries_proto.pb").open("ab") as f:
        f.write(wire.field(1, wire.field(1, sid.encode()) + wire.field(2, raw)))
    cache = root / "cache" / "conversation_metadata.json"
    info = json.loads(cache.read_bytes()) if cache.exists() else {"conversations": {}}
    info["conversations"][sid] = {
        "summary": {
            "ID": sid,
            "Title": title,
            "Preview": "sample question",
            "WorkspaceURIs": [uri],
            "AppDataDir": "antigravity-cli",
        },
        "is_internal": False,
        "last_modified_time": stamp,
    }
    dump(cache, info)
    dump(root / "cache" / "last_conversations.json", {str(root.parent): sid})
    with (root / "history.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"conversationId": sid, "display": "private prompt"}) + "\n")
    write(
        root / "brain" / sid / ".system_generated" / "logs" / "transcript.jsonl",
        '{"content":"private"}\n',
    )
