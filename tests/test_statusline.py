#!/usr/bin/env python3
"""Exercise both statusline caches under temporary homes. Run with python -I tests/test_statusline.py."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "dot_claude"


def check(home, command):
    project = home / "project"
    project.mkdir()
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), CLAUDE_CODE_SESSION_ATTENDED="1",
               DEBUG_STATUSLINE="0", GIT_CEILING_DIRECTORIES=str(home))
    if os.name == "nt":
        env["HOMEDRIVE"], env["HOMEPATH"] = os.path.splitdrive(str(home))
        env["PATH"] = str(Path(bash).parent) + os.pathsep + env["PATH"]
    subprocess.run(["git", "init", "-q", str(project)], env=env, check=True, capture_output=True)
    settings = home / ".claude/settings.json"
    settings.parent.mkdir()
    settings.write_bytes(b'{"effortLevel":"high"}')
    config = home / ".claude.json"
    config.write_bytes(b'{"oauthAccount":{"emailAddress":"fixture@example.invalid"}}')
    log = home / "sample.jsonl"
    row = b'{"type":"assistant","message":{"usage":{"cache_read_input_tokens":80,"input_tokens":20}}}'
    log.write_bytes(row + b'\n' + b'{"type":"user"}\n' * 1999)
    limits = {"five_hour": {"used_percentage": 42, "resets_at": 1900000000}}
    payload = dict(session_id="sample", cwd=project.as_posix(), transcript_path=log.as_posix(),
                   model={"display_name": "Test"}, rate_limits=limits)

    def render(**changes):
        p = subprocess.run(command, cwd=project, env=env, input=json.dumps({**payload, **changes}).encode(),
                           capture_output=True, timeout=60)
        assert p.returncode == 0 and p.stdout.count(b"\n") == 3 and b"\r" not in p.stdout
        return p.stdout

    cache = home / ".cache/claude-statusline"
    cache.mkdir(parents=True)
    prefix = "ps" if command[-1].endswith(".ps1") else "sh"
    stale = cache / f"{prefix}-old.tmp"
    stale.touch()
    os.utime(stale, (1, 1))
    start = time.monotonic()
    first = render()
    assert b"80%" in first and b"high" in first and not stale.exists()
    record, = cache.iterdir()
    assert b"@example.invalid" not in record.read_bytes()
    stamp = record.stat().st_mtime_ns
    snapshot = home / ".local/state/claude-usage/snapshot-sample.json"
    os.utime(snapshot, (1, 1))
    assert render() == first
    if time.monotonic() - start < 4:
        assert record.stat().st_mtime_ns == stamp
    # A timed render brings no new figures: the guard must still see how old the figures are.
    assert snapshot.stat().st_mtime == 1 and json.loads(snapshot.read_bytes()) == limits
    more = {"five_hour": {"used_percentage": 43, "resets_at": 1900000000}}
    render(rate_limits=more)
    assert snapshot.stat().st_mtime > 1 and json.loads(snapshot.read_bytes()) == more
    render()

    record.write_bytes(record.read_bytes()[:15])
    assert render() == first and record.stat().st_size > 15
    assert b"low" in render(effort={"level": "low"})
    assert render() == first
    config.unlink()
    assert render() != first
    settings.write_bytes(b'{"effortLevel":"medium"}')
    with log.open("ab") as f:  # the first usage row just fell out of the window
        f.write(b'{"type":"assistant","message":{"usage":{"cache_read_input_tokens":20,"input_tokens":60}}}')
    (project / "new.txt").touch()  # the turn's own edit: git is read with the longer transcript,
    os.utime(snapshot, (1, 1))     # not when its period is over
    changed = render()
    assert b"medium" in changed and b"25%" in changed and b"80%" not in changed
    assert "✱".encode() in changed and "✱".encode() not in first
    # A new response with the same figures still renews the snapshot.
    assert snapshot.stat().st_mtime > 1 and json.loads(snapshot.read_bytes()) == limits
    assert render(session_id="second") == changed and len(list(cache.iterdir())) == 2
    # A folder name holding the field separator must not move its text into the next fields
    # (here the agent's name; further on, the ones used as numbers and file names).
    shifted = render(session_id="third", cwd=project.as_posix() + "\x1fagent\x1f" * 8)
    assert "👤".encode() not in shifted and not list(home.rglob("*agent*"))

    shutil.rmtree(cache)
    cache.touch()  # even a privileged test user can't create a file under a regular file
    assert render() == changed


if __name__ == "__main__":
    for tool in ("pwsh", "bash", "jq", "git"):
        if not shutil.which(tool):
            print(f"CANNOT RUN: missing {tool}")
            sys.exit(2)
    # Windows searches System32 before PATH for a bare bash.exe (the WSL launcher).
    bash = shutil.which("bash")
    for cmd in (["pwsh", "-NoLogo", "-NoProfile", "-File", str(SRC / "statusline.ps1")],
                [bash, (SRC / "executable_statusline.sh").as_posix()]):
        with tempfile.TemporaryDirectory() as tmp:
            check(Path(tmp), cmd)
        print(f"PASS {Path(cmd[0]).stem} statusline cache")
