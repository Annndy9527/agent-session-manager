"""Local Claude native picker acceptance test, using isolated dummy chat data."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import threading
import time
import uuid
import tempfile

from session_manager.claude import Claude
from tests.samples import dump, write


def capture(command, cwd, env, keys=(), seconds=4):
    from winpty import PtyProcess

    child = PtyProcess.spawn(command, cwd=str(cwd), env=env, dimensions=(38, 130))
    text = []

    def read():
        try:
            while True:
                data = child.read(4096)
                if not data:
                    break
                text.append(data)
        except (OSError, EOFError, RuntimeError):
            pass

    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    try:
        time.sleep(seconds)
        for key in keys:
            child.write(key)
            time.sleep(1.4)
    finally:
        if child.isalive():
            child.close(force=True)
        thread.join(timeout=2)
    return re.sub(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\].*?(?:\x07|\x1b\\))", "", "".join(text))


def lab_env(home):
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in (
            "SYSTEMROOT",
            "COMSPEC",
            "WINDIR",
            "SYSTEMDRIVE",
            "PATH",
            "PATHEXT",
        )
    }
    env.update(
        USERNAME="demo",
        USERPROFILE=str(home),
        HOME=str(home),
        TEMP=str(home),
        TMP=str(home),
        LOCALAPPDATA=str(home / "local"),
        APPDATA=str(home / "roaming"),
        TERM="xterm-256color",
        CLAUDE_CONFIG_DIR=str(home / "cc"),
        DISABLE_AUTOUPDATER="1",
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        ANTHROPIC_BASE_URL="http://127.0.0.1:1",
        HTTPS_PROXY="http://127.0.0.1:1",
        HTTP_PROXY="http://127.0.0.1:1",
        NO_PROXY="localhost,127.0.0.1",
    )
    return env


def main():
    exe = Path(os.environ.get("ASM_CLAUDE_EXE", ""))
    if not exe.is_absolute() or exe.name.lower() != "claude.exe" or not exe.is_file():
        raise SystemExit("Set ASM_CLAUDE_EXE to the absolute path of a trusted claude.exe")
    base = Path(__file__).resolve().parents[1] / "runtime"
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="picker-", dir=base) as lab:
        verify(Path(lab), str(exe))


def verify(home, exe):
    work = home / "workspace"
    work.mkdir(exist_ok=True, parents=True)
    env = lab_env(home)
    root = home / "cc"
    dump(
        root / ".claude.json",
        {
            "hasCompletedOnboarding": True,
            "theme": "dark",
            "projects": {str(work): {"hasTrustDialogAccepted": True}},
        },
    )
    sid = str(uuid.uuid4())
    folder = re.sub("[^a-zA-Z0-9]", "-", str(work))
    event = dict(
        parentUuid=None,
        isSidechain=False,
        type="user",
        cwd=str(work),
        sessionId=sid,
        uuid=str(uuid.uuid4()),
        timestamp=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        version="2.0.0",
        message={"role": "user", "content": "SYNTHETIC SAMPLE TEXT ONLY"},
    )
    file = write(root / "projects" / folder / (sid + ".jsonl"), json.dumps(event) + "\n")
    adapter = Claude(root)
    name = f"示例会话-{sid[:8]}"
    item = next(x for x in adapter.scan() if x.sid == sid)
    adapter.plan(item, name).apply()
    output = capture([exe, "--resume"], work, env, seconds=2.5)
    if "Trustthisfolder?" in output.replace(" ", "") and not list(work.iterdir()):
        output = capture([exe, "--resume"], work, env, keys=("\x1b[B", "\r"), seconds=2.5)
    if name not in output:
        raise RuntimeError("Title not visible in the native picker")
    print("Native Claude picker title", name in output)
    assert file.resolve().is_relative_to(home) and file.exists()
    adapter.plan(item, None).apply()
    assert not file.exists()
    output = capture([exe, "--resume"], work, env, seconds=3.0)
    assert name not in output and "SYNTHETIC SAMPLE" not in output
    print("Deleted test transcript. No matching item in picker.", len(output))


if __name__ == "__main__":
    main()
