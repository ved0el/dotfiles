#!/usr/bin/env python3
"""Behaviour tests for the usage guard (R1 statusline snapshot, R2 PreToolUse guard, R3 wiring).

Runs BOTH twins of the statusline and of the guard hook, each with a temp folder as home,
and checks only what they do (exit code, stdout, files under the temp home), never how.
Where a `dash` exists and is not the program `sh` is, every guard check of the Unix twin
runs under `dash` too (ids `R2.dash.*`). The wiring (rendered settings, `chezmoi managed`)
is checked per os in a chezmoi sandbox that writes only into temp folders.

    python -I tests/test_usage_guard.py

Exit 0 = every check passed, 1 = a check failed, 2 = it cannot run (a needed tool is
missing: pwsh, sh, bash, jq or chezmoi). Standard library only.

USAGE_GUARD_SCRIPTS_DIR (optional) = a folder laid out like dot_claude/ to test instead
of the repo's (statusline.ps1, executable_statusline.sh, hooks/usage-guard.ps1,
hooks/executable_usage-guard.sh). The wiring checks always read this repo.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SRC = Path(os.environ.get("USAGE_GUARD_SCRIPTS_DIR") or REPO / "dot_claude")
REAL_HOME = Path.home()
TOKEN = uuid.uuid4().hex[:12]  # in every session id, to spot a write under the real home
R1_PCTS = (12.3456, 87.6543)  # distinctive figures, same reason
TIMEOUT = 60
STATE = Path(".local", "state", "claude-usage")
# The 5-second hold, with wide margins for a slow pwsh start and whole-second clocks:
# "passes" is asserted only WAIT seconds after the last denied call returned, "denied
# within 5 seconds" only for calls started GAP seconds (or less) after the previous returned.
WAIT = 6.5
GAP = 0.5
MATCHER = "Agent|Task|Workflow"
# Checks that sleep: started first so their waits overlap the rest of the run.
TIMED = {"repeat-silent", "both-one-denial", "second-session", "reset-changed", "burst-held",
         "window-restarts"}

SCRIPTS = {
    ("statusline", "ps1"): "statusline.ps1",
    ("statusline", "sh"): "executable_statusline.sh",
    ("guard", "ps1"): "hooks/usage-guard.ps1",
    ("guard", "sh"): "hooks/executable_usage-guard.sh",
}


class Missing(Exception):
    pass


class Fail(Exception):
    pass


# --- environment ------------------------------------------------------------------------

# Prints dash's path (as sh sees it) when one exists and is not the program `sh` is.
DASH_LOOKUP = ('d=$(command -v dash) || exit 1; '
               '[ "$(readlink -f "$d")" = "$(readlink -f "$(command -v sh)")" ] && exit 1; '
               'printf %s "$d"')


SH_BIN = None  # Windows: sh's own /usr/bin as a Windows path, put in front of every sh child's PATH


def sh_path(path=None):
    """The PATH for an sh/dash child. On Windows, Git's sh started from a Windows PATH has no
    coreutils (`find` is System32's, `cut`/`date` missing); a real Unix always has /usr/bin."""
    p = os.environ.get("PATH", "") if path is None else path
    return f"{SH_BIN}{os.pathsep}{p}" if SH_BIN else p


def find_sh_bin(sh):
    # /usr/bin/cygpath runs by its absolute path even with /usr/bin off PATH; sh may be a shim.
    r = subprocess.run([sh, "-c", "/usr/bin/cygpath -w /usr/bin"], capture_output=True)
    d = r.stdout.decode(errors="replace").strip() if r.returncode == 0 else ""
    return d if d and Path(d).is_dir() else str(Path(sh).resolve().parent)


def find_interpreters():
    """Return (pwsh, sh, dash or None, chezmoi), or exit 2 naming what is missing."""
    global SH_BIN
    pwsh, sh, chez = shutil.which("pwsh"), shutil.which("sh"), shutil.which("chezmoi")
    missing = [n for n, p in (("pwsh", pwsh), ("sh", sh), ("chezmoi", chez)) if not p]
    dash = None
    if sh:
        if os.name == "nt":
            SH_BIN = find_sh_bin(sh)
            # The real sh.exe there, not a shim: a scoop shim plus Git's bin\sh.exe wrapper cost
            # about 4x the start time, enough to stretch back-to-back guard calls past 5 s.
            if Path(SH_BIN, "sh.exe").is_file():
                sh = str(Path(SH_BIN, "sh.exe"))
        env = {**os.environ, "PATH": sh_path()}
        # bash, jq and dash are looked up through sh: on Windows `bash` on PATH can be WSL's
        # launcher, and Git's dash sits in sh's own /usr/bin.
        for tool in ("bash", "jq"):
            r = subprocess.run([sh, "-c", f"command -v {tool}"], capture_output=True, env=env)
            if r.returncode != 0:
                missing.append(tool)
        r = subprocess.run([sh, "-c", DASH_LOOKUP], capture_output=True, env=env)
        dash = r.stdout.decode(errors="replace").strip() if r.returncode == 0 else None
    if missing:
        print(f"CANNOT RUN: missing tool(s): {', '.join(missing)}")
        sys.exit(2)
    return pwsh, sh, dash or None, chez


def path_without_jq(tmp, sh):
    """A PATH with every jq removed but everything else kept; exit 2 if it cannot be built."""
    names = {"jq", "jq.exe", "jq.cmd", "jq.bat", "jq.ps1", "jq.shim"}
    out = []
    for i, d in enumerate(os.environ.get("PATH", "").split(os.pathsep)):
        p = Path(d) if d else None
        if not p or not p.is_dir() or not any((p / n).exists() for n in names):
            out.append(d)
            continue
        if os.name == "nt":
            continue  # sh is called by its absolute path and gets its own /usr/bin (no jq) in front
        farm = Path(tmp, f"nojq-{i}")
        farm.mkdir()
        for child in p.iterdir():
            if child.name not in names:
                try:
                    os.symlink(child, farm / child.name)
                except OSError:
                    pass
        out.append(str(farm))
    path = os.pathsep.join(out)
    r = subprocess.run([sh, "-c", "command -v jq"], capture_output=True, env={**os.environ, "PATH": sh_path(path)})
    if r.returncode == 0:
        print("CANNOT RUN: could not build a PATH without jq (found: "
              f"{r.stdout.decode(errors='replace').strip()})")
        sys.exit(2)
    return path


def child_env(home, path=None, attended="1"):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("XDG_") and k not in ("DEBUG_STATUSLINE", "CLAUDE_CODE_SESSION_ATTENDED")}
    env["CLAUDE_CODE_SESSION_ATTENDED"] = attended
    env["LC_ALL"] = "C"  # weekday names as the C locale gives them, whatever the box's locale
    env["HOME"] = env["USERPROFILE"] = str(home)
    if os.name == "nt":
        drive, rest = os.path.splitdrive(str(home))
        env["HOMEDRIVE"], env["HOMEPATH"] = drive, rest
    if path is not None:
        env["PATH"] = path
    return env


class Ctx:
    def __init__(self, pwsh, sh, dash, chez, tmp, nojq_path):
        self.pwsh, self.sh, self.dash, self.chez = pwsh, sh, dash, chez
        self.tmp, self.nojq_path = Path(tmp), nojq_path

    def home(self):
        h = Path(tempfile.mkdtemp(prefix="home-", dir=self.tmp))  # thread-safe, checks run in parallel
        (h / "project").mkdir()
        return h

    def run(self, kind, twin, home, stdin, path=None, attended="1", shell=None, nohome=False):
        """Run one twin (the Unix guard under `dash` when shell="dash"); return (exit code,
        stdout text). Raise Missing if the script is absent."""
        script = SRC / SCRIPTS[(kind, twin)]
        if not script.is_file():
            shown = script.relative_to(REPO).as_posix() if REPO in script.parents else str(script)
            raise Missing(f"script missing: {shown}")
        posix = str(script).replace("\\", "/")
        if twin == "ps1":
            cmd = [self.pwsh, "-NoLogo", "-NoProfile", "-File", str(script)]
        elif kind == "statusline":
            cmd = [self.sh, "-c", 'exec bash "$0"', posix]
        elif shell == "dash":
            cmd = [self.sh, "-c", 'exec "$1" "$0"', posix, self.dash]  # dash's path is sh's
        else:
            cmd = [self.sh, posix]
        if twin == "sh":
            path = sh_path(path)
        data = stdin if isinstance(stdin, bytes) else stdin.encode("utf-8")
        env = child_env(home, path, attended)
        if nohome:  # no home folder: every home variable empty
            for k in ("HOME", "USERPROFILE") + (("HOMEDRIVE", "HOMEPATH") if os.name == "nt" else ()):
                env[k] = ""
        try:
            r = subprocess.run(cmd, input=data, capture_output=True, cwd=home / "project",
                               env=env, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            return None, f"timed out after {TIMEOUT}s"
        return r.returncode, r.stdout.decode("utf-8", errors="replace")


# --- fixtures ---------------------------------------------------------------------------

def safe_sid(session):
    """The file-name form of a session id: every character outside [A-Za-z0-9_-] removed."""
    return re.sub(r"[^A-Za-z0-9_-]", "", session)


def snap_path(home, session=None):
    """The session's snapshot; session=None = the shared `snapshot.json` of the first version."""
    return home / STATE / ("snapshot.json" if session is None else f"snapshot-{safe_sid(session)}.json")


SL_SID = f"ugtest-{TOKEN}-sl"
NO_SID = object()  # statusline_input(session=NO_SID): an input without session_id


def statusline_input(home, rate_limits=None, session=SL_SID):
    proj = str(home / "project")
    j = {
        "session_id": session,
        "hook_event_name": "Status",
        "cwd": proj,
        "model": {"id": "claude-opus-4-1", "display_name": "Opus"},
        "workspace": {"current_dir": proj, "project_dir": proj},
        "version": "2.1.0",
        "output_style": {"name": "default"},
        "cost": {"total_cost_usd": 1.27, "total_duration_ms": 754000, "total_api_duration_ms": 120000,
                 "total_lines_added": 12, "total_lines_removed": 3},
        "context_window": {"total_input_tokens": 41000, "total_output_tokens": 5200,
                           "context_window_size": 200000, "used_percentage": 23.5,
                           "remaining_percentage": 76.5},
        "exceeds_200k_tokens": False,
    }
    if session is NO_SID:
        del j["session_id"]
    if rate_limits is not None:
        j["rate_limits"] = rate_limits
    return json.dumps(j)


def minute(offset_min):
    """An epoch (seconds, on a whole minute) offset_min minutes from now."""
    return (int(time.time()) // 60 + offset_min) * 60


def reset_value(epoch, form="s"):
    if form == "ms":
        return epoch * 1000
    if form == "iso":
        return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return epoch


def write_snapshot(home, session, five=None, seven=None, form="s", age_min=0, raw=None):
    """Write the snapshot of `session` (None = the shared `snapshot.json`)."""
    f = snap_path(home, session)
    f.parent.mkdir(parents=True, exist_ok=True)
    if raw is not None:
        f.write_bytes(raw)
    else:
        rl = {}
        for key, w in (("five_hour", five), ("seven_day", seven)):
            if w:
                rl[key] = {"used_percentage": w[0], "resets_at": reset_value(w[1], form)}
        f.write_text(json.dumps(rl), encoding="utf-8")
    if age_min:
        t = time.time() - age_min * 60
        os.utime(f, (t, t))
    return f


def hook_input(home, sid, tool="Agent", **extra):
    tool_input = {"description": "Write the tests", "prompt": "Do the brief.", "subagent_type": "general-purpose"}
    j = {"session_id": sid, "transcript_path": str(home / "t.jsonl"), "cwd": str(home / "project"),
         "permission_mode": "default", "hook_event_name": "PreToolUse", "tool_name": tool,
         "tool_input": tool_input, **extra}
    return json.dumps(j)


def sid(name):
    return f"ugtest-{TOKEN}-{name}-{uuid.uuid4().hex[:6]}"


def age_file(path, days):
    t = time.time() - days * 86400
    os.utime(path, (t, t))


# --- assertions -------------------------------------------------------------------------

WINDOW_RX = {
    "five_hour": r"5[\s-]*h(ou)?r?s?\b|five[\s-]*hours?",
    "seven_day": r"week|7[\s-]*d(ay)?s?\b|seven[\s-]*days?",
}

# The ideas the reason must hold, in this order (each searched after the previous match).
# A third element names a piece added after the review: only the checks that ask for it
# (expect_deny's `need`) demand it, so each shows up as its own failing check.
REASON_IDEAS = [
    ("do not start new delegated work",
     r"\b(not|n't|no|nothing)\b[^.\n]{0,80}?(delegat|sub-?agent|workflow)"),
    ("ask the user now", r"\bask\w*\b[^.\n]{0,80}?\buser"),
    ("yes = repeat the call", r"\byes\b[\s\S]{0,160}?\b(repeat|retry|re-?run|re-?issue|again)"),
    ("yes: a repeat within 5 seconds is still held",
     r"\b(within|inside|under|less than|before)\s+(5|five)[\s-]*(s|secs?|seconds?)\b", "5s"),
    ("no = start nothing new",
     r"\bno\b[\s\S]{0,160}?(nothing new|no new|not start|n't start|start nothing|anything new)"),
    ("finish the step in hand", r"\b(finish|complete|wrap up)\w*"),
    ("save a resume note in the project's memory", r"\bmemor(y|ies)\b"),
    ("note: what was asked", r"\b(ask(ed)?|request\w*|task)\b"),
    ("note: what is done", r"\b(done|completed?|finished)\b"),
    ("note: how it was checked", r"\b(check|verif|test)\w*"),
    ("note: what is in flight", r"in[\s-]flight|in progress|running|under ?way"),
    ("note: the work not started", r"not (yet )?started|not begun|yet to start|unstarted"),
    ("note: ... including this call",
     r"\b(this|the denied|the blocked|the held)\b[^.\n]{0,20}\b(call|agent|workflow|task|request|delegation)"),
    ("note: the next steps", r"\bnext\b"),
    ("say where the note is", r"\b(where|path|location)\b"),
    ("stop", r"\bstop\b|\bhalt\b"),
]


def clock_forms(epoch):
    dt = datetime.fromtimestamp(epoch)  # local time, as the hooks must show it
    return {dt.strftime("%H:%M"), f"{dt.hour % 12 or 12}:{dt.minute:02d}"}


def reset_text(epoch):
    """The local weekday and clock time, as `%a %H:%M` gives them in the C locale (`Thu 14:50`)."""
    dt = datetime.fromtimestamp(epoch)  # local time, as the hooks must show it
    return f"{('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')[dt.weekday()]} {dt:%H:%M}"


def expect_silent(res):
    rc, out = res
    if rc != 0:
        return f"exit {rc} (want 0, no output); stdout: {out.strip()[:200]!r}"
    if out.strip():
        return f"output where silence was expected: {out.strip()[:300]!r}"
    return None


def expect_deny(res, windows, need=()):
    """windows = [(key, pct, reset_epoch)]; need = the review's pieces to demand too ("weekday",
    "5s"). Return None or what was wrong."""
    rc, out = res
    if rc != 0:
        return f"exit {rc} (want 0 with a deny JSON); stdout: {out.strip()[:200]!r}"
    text = out.lstrip("﻿").strip()
    if not text:
        return "no output (want a deny JSON)"
    try:
        obj = json.loads(text)
    except ValueError:
        return f"stdout is not one JSON object: {text[:200]!r}"
    hso = obj.get("hookSpecificOutput") if isinstance(obj, dict) else None
    if not isinstance(hso, dict):
        return f"no hookSpecificOutput object: {text[:200]!r}"
    if hso.get("hookEventName") != "PreToolUse" or hso.get("permissionDecision") != "deny":
        return (f"hookEventName={hso.get('hookEventName')!r} permissionDecision="
                f"{hso.get('permissionDecision')!r} (want 'PreToolUse', 'deny')")
    reason = hso.get("permissionDecisionReason")
    if not isinstance(reason, str) or not reason.strip():
        return "permissionDecisionReason empty"
    pos = 0
    for key, pct, reset in windows:
        for what, rx in ((f"{key} limit named", WINDOW_RX[key]),
                         (f"{pct}%", rf"(?<![\d.]){pct}(\.0+)?\s*%")):
            m = re.search(rx, reason, re.I)
            if not m:
                return f"reason lacks {what}: {reason!r}"
            pos = max(pos, m.end())
        if "weekday" in need:
            when = reset_text(reset)
            if when not in reason:
                return f"reason lacks the local reset weekday and time {when!r} for {key}: {reason!r}"
        else:
            when = next((t for t in clock_forms(reset) if t in reason), None)
            if not when:
                return f"reason lacks the local reset time {sorted(clock_forms(reset))} for {key}: {reason!r}"
        pos = max(pos, reason.index(when) + len(when))
    for idea, rx, *piece in REASON_IDEAS:
        if piece and piece[0] not in need:
            continue
        m = re.compile(rx, re.I).search(reason, pos)
        if not m:
            return f"reason lacks (or has out of order) '{idea}': {reason!r}"
        pos = m.end()
    return None


# --- checks -----------------------------------------------------------------------------

def snapshot_names(home):
    """Names of the files in the state folder that start with `snapshot` (sorted)."""
    d = home / STATE
    return sorted(p.name for p in d.iterdir() if p.name.startswith("snapshot")) if d.is_dir() else []


def read_json(f):
    if not f.is_file():
        return None, f"no snapshot at ~/{f.relative_to(f.parents[3]).as_posix()}"
    try:
        return json.loads(f.read_bytes().decode("utf-8-sig")), None
    except ValueError:
        return None, f"snapshot is not JSON: {f.read_bytes()[:200]!r}"


def r1_checks(ctx, twin):
    rl_any = {"five_hour": {"used_percentage": 33, "resets_at": minute(97)},
              "seven_day": {"used_percentage": 21, "resets_at": minute(3 * 1440 + 41)}}

    def snapshot_written():
        h = ctx.home()
        rl = {"five_hour": {"used_percentage": R1_PCTS[0], "resets_at": minute(97)},
              "seven_day": {"used_percentage": R1_PCTS[1], "resets_at": minute(3 * 1440 + 41)}}
        rc, out = ctx.run("statusline", twin, h, statusline_input(h, rl))
        if rc != 0 or len(out.strip().splitlines()) != 3:
            return f"exit {rc}, {len(out.strip().splitlines())} line(s) printed (want 0 and 3 lines)"
        if not all(s in out for s in ("Opus", "5h", "7d")):
            return f"the printed lines lack the model or a rate-limit segment: {out!r}"
        got, err = read_json(snap_path(h, SL_SID))
        return err or (None if got == rl else f"snapshot holds {got!r}, want {rl!r}")

    def file_per_session():
        h = ctx.home()
        rc, _ = ctx.run("statusline", twin, h, statusline_input(h, rl_any))
        want = [snap_path(h, SL_SID).name]
        names = snapshot_names(h)
        return None if rc == 0 and names == want else f"exit {rc}, state folder holds {names} (want exactly {want})"

    def odd_session_id():
        h = ctx.home()
        odd = f"ug/te st:{TOKEN}.é-x_y"
        rc, _ = ctx.run("statusline", twin, h, statusline_input(h, rl_any, session=odd))
        want = [f"snapshot-ugtest{TOKEN}-x_y.json"]
        names = snapshot_names(h)
        if rc != 0 or names != want:
            return f"session_id {odd!r}: exit {rc}, state folder holds {names} (want exactly {want})"
        got, err = read_json(h / STATE / want[0])
        return err or (None if got == rl_any else f"snapshot holds {got!r}, want {rl_any!r}")

    def no_session_id():
        for what, session in (("no session_id", NO_SID), ("a session_id empty once sanitized", "/:. é")):
            h = ctx.home()
            rc, _ = ctx.run("statusline", twin, h, statusline_input(h, rl_any, session=session))
            names = snapshot_names(h)
            if rc != 0 or names:
                return f"{what}: exit {rc}, state folder holds {names} (want 0 and no snapshot)"
        return None

    def prune_setup(h):
        """Old (8.5 days: "more than 8 days" to the hour, not to the whole day) and recent (7.5
        days) files of other sessions, plus the fence: 9-day-old files and 30-day-old EMPTY
        folders named like the feature's files, which must stay. Return (to go, to stay)."""
        d = h / STATE
        old, new = safe_sid(sid("old")), safe_sid(sid("recent"))
        go = [d / f"snapshot-{old}.json", d / f"stopped-{old}.txt"]
        recent = [d / f"snapshot-{new}.json", d / f"stopped-{new}.txt"]
        fence = [d / f"notes-snapshot-stopped-{old}.txt",  # another name, however old
                 d / f"snapshot-sub-{old}" / f"snapshot-{old}.json",  # in a subfolder (named like a snapshot)
                 h / "project" / f"snapshot-{old}.json",  # the workspace folder the statusline runs in
                 h / "project" / f"stopped-{old}.txt"]
        empty_dirs = [d / f"snapshot-emptydir-{old}", d / f"stopped-emptydir-{old}"]  # never a folder
        for f in go + recent + fence:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text('{"five_hour": {"used_percentage": 50, "resets_at": 1700000000}}\n', encoding="utf-8")
        for p in empty_dirs:
            p.mkdir()
            age_file(p, 30)
        for f in go:
            age_file(f, 8.5)
        for f in fence + [fence[1].parent]:
            age_file(f, 9)
        for f in recent:
            age_file(f, 7.5)
        return go, recent + fence + [fence[1].parent] + empty_dirs

    def show(h, paths):
        return [p.relative_to(h).as_posix() for p in paths]

    def first_write_prunes():
        h = ctx.home()
        go, stay = prune_setup(h)
        rc, _ = ctx.run("statusline", twin, h, statusline_input(h, rl_any))
        if rc != 0 or not snap_path(h, SL_SID).is_file():
            return f"exit {rc}; the session's own snapshot was not written"
        left = [p for p in go if p.exists()]
        lost = [p for p in stay if not p.exists()]
        errs = ([f"still there (8.5 days old, want removed): {show(h, left)}"] if left else []) + \
               ([f"removed (want kept): {show(h, lost)}"] if lost else [])
        return "; ".join(errs) or None

    def later_write_keeps():
        h = ctx.home()
        go, stay = prune_setup(h)
        write_snapshot(h, SL_SID, (20, minute(60)))
        rc, _ = ctx.run("statusline", twin, h, statusline_input(h, rl_any))
        lost = [p for p in go + stay if not p.exists()]
        if rc != 0:
            return f"exit {rc}"
        return f"removed although the session's snapshot was already there: {show(h, lost)}" if lost else None

    def no_home():
        h = ctx.home()
        ws, x = h / "project", safe_sid(sid("nohome"))
        planted = [ws / f"snapshot-{x}.json", ws / f"stopped-{x}.txt",
                   ws / STATE / f"snapshot-{x}.json", ws / STATE / f"stopped-{x}.txt"]
        for f in planted:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("{}\n", encoding="utf-8")
            age_file(f, 30)
        rc, out = ctx.run("statusline", twin, h, statusline_input(h, rl_any), nohome=True)
        lines = len(out.strip().splitlines())
        lost = [p for p in planted if not p.exists()]
        new = [p for p in ws.rglob("snapshot*") if p not in planted]
        errs = ([f"exit {rc}, {lines} line(s) printed (want 0 and 3 lines)"] if rc != 0 or lines != 3 else []) + \
               ([f"removed (want kept): {show(h, lost)}"] if lost else []) + \
               ([f"written under the workspace: {show(h, new)}"] if new else [])
        return "; ".join(errs) or None

    def no_rl_no_write():
        h = ctx.home()
        rc, out = ctx.run("statusline", twin, h, statusline_input(h))
        if rc != 0 or len(out.strip().splitlines()) != 3:
            return f"exit {rc}, {len(out.strip().splitlines())} line(s) printed (want 0 and 3 lines)"
        names = snapshot_names(h)
        return f"a snapshot was written: {names}" if names else None

    def no_rl_keeps_existing():
        h = ctx.home()
        before = b'{"five_hour": {"used_percentage": 55, "resets_at": 1700000000}}\n'
        f = write_snapshot(h, SL_SID, raw=before)
        rc, out = ctx.run("statusline", twin, h, statusline_input(h))
        if rc != 0 or len(out.strip().splitlines()) != 3:
            return f"exit {rc}, {len(out.strip().splitlines())} line(s) printed (want 0 and 3 lines)"
        after = f.read_bytes() if f.exists() else None
        return None if after == before else f"existing snapshot changed: {after!r}"

    def same_lines():
        h = ctx.home()
        rl = {"five_hour": {"used_percentage": 41, "resets_at": minute(97)},
              "seven_day": {"used_percentage": 17, "resets_at": minute(3 * 1440 + 41)}}
        outs = []
        for label, data in (("without rate_limits", None), ("with rate_limits", rl)):
            rc, out = ctx.run("statusline", twin, h, statusline_input(h, data))
            lines = out.strip("\r\n").splitlines()
            if rc != 0 or len(lines) < 2:
                return f"{label}: exit {rc}, {len(lines)} line(s) printed (want 0 and 3 lines)"
            outs.append(lines[:2])
        if outs[0] != outs[1]:
            return f"the first two lines differ: without {outs[0]!r}, with {outs[1]!r}"
        return None if "project" in outs[0][0] else f"the first line does not name the workspace folder: {outs[0][0]!r}"

    def teammate_silent():
        h = ctx.home()
        rl = {"five_hour": {"used_percentage": 20, "resets_at": minute(60)}}
        rc, out = ctx.run("statusline", twin, h, statusline_input(h, rl), attended="0")
        return None if rc == 0 and not out.strip() else f"exit {rc}, output {out.strip()[:200]!r} (want 0, none)"

    return [
        (f"R1.{twin}.snapshot-written", "a render with rate_limits writes them to the session's snapshot",
         snapshot_written),
        (f"R1.{twin}.file-per-session", "the state folder gets snapshot-<sid>.json and no snapshot.json",
         file_per_session),
        (f"R1.{twin}.odd-session-id", "an odd session_id is written under its sanitized name", odd_session_id),
        (f"R1.{twin}.no-session-id", "no session_id, or one empty once sanitized: no write", no_session_id),
        (f"R1.{twin}.first-write-prunes", "first write: other sessions' 8.5-day-old snapshot and marker go; "
         "7.5-day-old ones, the fenced files and empty feature-named folders stay", first_write_prunes),
        (f"R1.{twin}.later-write-keeps", "the session's snapshot already there: nothing is removed",
         later_write_keeps),
    ] + ([
        (f"R1.{twin}.no-home", "home variables empty: old feature-named files in the workspace (and its "
         ".local/state/claude-usage) stay, nothing written, three lines printed", no_home),
    ] if twin == "ps1" or os.name != "nt" else []) + [  # Git's MSYS turns an empty HOME into "<cwd>/="
        (f"R1.{twin}.no-rate-limits-no-write", "a render without rate_limits writes no snapshot", no_rl_no_write),
        (f"R1.{twin}.no-rate-limits-keeps-existing", "a render without rate_limits leaves the snapshot byte-identical",
         no_rl_keeps_existing),
        (f"R1.{twin}.same-lines", "with and without rate_limits the first two lines are equal and name the "
         "workspace folder", same_lines),
        (f"R1.{twin}.teammate-early-exit", "an agent-team teammate still prints nothing", teammate_silent),
    ]


def r2_checks(ctx, twin, shell=None):
    """shell="dash": the Unix twin run under dash, ids R2.dash.*."""
    label = shell or twin

    def guard(h, stdin, path=None):
        return ctx.run("guard", twin, h, stdin, path=path, shell=shell)

    def deny_case(five=None, seven=None, tool="Agent", form="s", extra=None, need=()):
        def f():
            h, s = ctx.home(), sid("d")
            write_snapshot(h, s, five, seven, form=form)
            want = [(k, w[0], w[1]) for k, w in (("five_hour", five), ("seven_day", seven)) if w and w[0] >= 90]
            return expect_deny(guard(h, hook_input(h, s, tool, **(extra or {}))), want, need)
        return f

    def silent_case(setup, stdin_fn=None, path=None):
        """setup(h, s) prepares the home for session s; stdin_fn(h, s) gives the hook input."""
        def f():
            h, s = ctx.home(), sid("s")
            setup(h, s)
            stdin = stdin_fn(h, s) if stdin_fn else hook_input(h, s)
            return expect_silent(guard(h, stdin, path))
        return f

    def repeat_silent():
        h = ctx.home()
        five = (92, minute(137))
        s = sid("r")
        write_snapshot(h, s, five, (20, minute(4000)))
        err = expect_deny(guard(h, hook_input(h, s)), [("five_hour", *five)])
        if err:
            return f"first call: {err}"
        time.sleep(WAIT)
        err = expect_silent(guard(h, hook_input(h, s)))
        return f"repeated call ({WAIT}s after the denial): {err}" if err else None

    def both_once():
        h = ctx.home()
        five, seven = (93, minute(151)), (96, minute(2 * 1440 + 23))
        s = sid("b")
        write_snapshot(h, s, five, seven)
        err = expect_deny(guard(h, hook_input(h, s)), [("five_hour", *five), ("seven_day", *seven)])
        if err:
            return f"first call: {err}"
        time.sleep(WAIT)
        err = expect_silent(guard(h, hook_input(h, s)))
        return f"repeated call ({WAIT}s after the denial): {err}" if err else None

    def second_session():
        h = ctx.home()
        five = (91, minute(121))
        s1, s2 = sid("a"), sid("b")
        for s in (s1, s2):  # each session sees the same figures in its own snapshot
            write_snapshot(h, s, five, (30, minute(5000)))
        for step, s, want in (("session 1", s1, "deny"),
                              (f"session 1 repeated ({WAIT}s after its denial)", s1, "silent"),
                              ("session 2", s2, "deny")):
            if want == "silent":
                time.sleep(WAIT)
            res = guard(h, hook_input(h, s))
            err = expect_deny(res, [("five_hour", *five)]) if want == "deny" else expect_silent(res)
            if err:
                return f"{step}: {err}"
        return None

    def reset_changed():
        h = ctx.home()
        s = sid("c")
        first, second = (94, minute(77)), (91, minute(77 + 300))
        write_snapshot(h, s, first, (30, minute(5000)))
        err = expect_deny(guard(h, hook_input(h, s)), [("five_hour", *first)])
        if err:
            return f"first call: {err}"
        time.sleep(WAIT)
        err = expect_silent(guard(h, hook_input(h, s)))
        if err:
            return f"repeated call ({WAIT}s after the denial): {err}"
        write_snapshot(h, s, second, (30, minute(5000)))
        err = expect_deny(guard(h, hook_input(h, s)), [("five_hour", *second)])
        return f"after the reset time changed: {err}" if err else None

    hot = lambda h, s: write_snapshot(h, s, (95, minute(140)), (95, minute(3000)))  # noqa: E731
    cool = lambda h, s: write_snapshot(h, s, (40, minute(140)), (40, minute(3000)))  # noqa: E731
    week = minute(4 * 1440 + 13)

    def other_hot():
        h, s = ctx.home(), sid("me")
        cool(h, s)
        hot(h, sid("other"))
        return expect_silent(guard(h, hook_input(h, s)))

    def own_hot_other_cool():
        h, s = ctx.home(), sid("me")
        five = (95, minute(139))
        write_snapshot(h, s, five, (40, week))
        cool(h, sid("other"))
        return expect_deny(guard(h, hook_input(h, s)), [("five_hour", *five)])

    def burst_held():
        h = ctx.home()
        five = (95, minute(143))
        s = sid("burst")
        write_snapshot(h, s, five, (40, week))
        for i in (1, 2, 3):
            err = expect_deny(guard(h, hook_input(h, s)), [("five_hour", *five)])
            if err:
                return f"call {i} of 3 sent back to back: {err}"
        time.sleep(WAIT)
        err = expect_silent(guard(h, hook_input(h, s)))
        return f"a call {WAIT}s after the last denial: {err}" if err else None

    def window_restarts():
        h = ctx.home()
        five = (95, minute(147))
        s = sid("win")
        write_snapshot(h, s, five, (40, week))
        err = expect_deny(guard(h, hook_input(h, s)), [("five_hour", *five)])
        if err:
            return f"first call: {err}"
        t0, n, started = time.monotonic(), 1, 0.0
        while started < WAIT:  # until a denied call starts well past 5 s after the FIRST denial
            time.sleep(GAP)
            started, n = time.monotonic() - t0, n + 1
            err = expect_deny(guard(h, hook_input(h, s)), [("five_hour", *five)])
            if err:
                return (f"call {n}, {GAP}s after the previous denial ({started:.1f}s after the "
                        f"first): {err}")
        time.sleep(WAIT)
        err = expect_silent(guard(h, hook_input(h, s)))
        return f"a call {WAIT}s after the last of {n} denials: {err}" if err else None

    checks = [
        (f"R2.{label}.fresh-89", "89% in both windows: silent", silent_case(
            lambda h, s: write_snapshot(h, s, (89, minute(130)), (89, week)))),
        (f"R2.{label}.isolated-other-hot", "this session cool, another session's snapshot at 95%: silent",
         other_hot),
        (f"R2.{label}.isolated-own-hot", "this session at 95%, another session's snapshot cool: deny",
         own_hot_other_cool),
        (f"R2.{label}.isolated-shared-ignored", "a hot snapshot.json without session id and no snapshot of "
         "its own: silent", silent_case(lambda h, s: hot(h, None))),
        (f"R2.{label}.fresh-90", "90% in the 5-hour window: deny", deny_case((90, minute(130)), (40, week))),
        (f"R2.{label}.fresh-95", "95% in the 5-hour window: deny", deny_case((95, minute(130)), (40, week))),
        (f"R2.{label}.weekly-90", "90% in the weekly window alone: deny", deny_case((50, minute(130)), (90, week))),
        (f"R2.{label}.weekly-95", "95% in the weekly window alone: deny", deny_case((50, minute(130)), (95, week))),
        (f"R2.{label}.both-one-denial", "both windows at 90%+: one denial names both, then silent", both_once),
        (f"R2.{label}.repeat-silent", "the repeated call of the same session: silent", repeat_silent),
        (f"R2.{label}.second-session", "a second session gets its own denial", second_session),
        (f"R2.{label}.reset-changed", "same session, new reset time, again at 90%: deny again", reset_changed),
        (f"R2.{label}.burst-held", f"three calls back to back: all denied; {WAIT}s later: silent", burst_held),
        (f"R2.{label}.window-restarts", f"calls {GAP}s apart stay denied past 5s after the first denial "
         f"(each denial restarts the 5s); {WAIT}s after the last: silent", window_restarts),
        (f"R2.{label}.silent-no-snapshot", "no snapshot: silent", silent_case(lambda h, s: None)),
        (f"R2.{label}.silent-not-json", "a snapshot that is not JSON: silent",
         silent_case(lambda h, s: write_snapshot(h, s, raw=b"{not json"))),
        (f"R2.{label}.silent-stale", "a 95% snapshot older than 30 minutes: silent",
         silent_case(lambda h, s: write_snapshot(h, s, (95, minute(140)), (95, week), age_min=40))),
        (f"R2.{label}.silent-subagent", "a call carrying agent_id: silent", silent_case(
            hot, lambda h, s: hook_input(h, s, agent_id="a1b2c3", agent_type="general-purpose"))),
        (f"R2.{label}.agent-id-null", "agent_id null is the main session: deny",
         deny_case((95, minute(130)), (40, week), extra={"agent_id": None})),
        (f"R2.{label}.agent-id-empty", "agent_id empty is the main session: deny",
         deny_case((95, minute(130)), (40, week), extra={"agent_id": ""})),
        (f"R2.{label}.reason-weekday", "both windows: each reset named as weekday and time ('Thu 14:50')",
         deny_case((96, minute(131)), (92, week), need=("weekday",))),
        (f"R2.{label}.reason-repeat-5s", "in the 'if yes' part: a repeat within 5 seconds is still held",
         deny_case((95, minute(130)), (40, week), need=("5s",))),
        (f"R2.{label}.tool-Workflow", "tool Workflow behaves like Agent", deny_case((95, minute(130)), (40, week),
                                                                                  tool="Workflow")),
        (f"R2.{label}.tool-Task", "tool Task behaves like Agent", deny_case((95, minute(130)), (40, week), tool="Task")),
        (f"R2.{label}.never-2-empty-stdin", "empty stdin: exit 0, silent", silent_case(hot, lambda h, s: b"")),
        (f"R2.{label}.never-2-garbage-stdin", "stdin that is not JSON: exit 0, silent",
         silent_case(hot, lambda h, s: b"\x00not json {{")),
    ]
    for form in ("s", "ms", "iso"):
        checks.append((f"R2.{label}.resets-at-{form}", f"resets_at as {form}: deny with its local time",
                       deny_case((95, minute(133)), (40, week), form=form)))
        checks.append((f"R2.{label}.silent-reset-passed-{form}", f"95% whose reset ({form}) has passed: silent",
                       silent_case(lambda h, s, form=form: write_snapshot(h, s, (95, minute(-61)), (40, week),
                                                                          form=form))))
    if twin == "sh":
        checks.append((f"R2.{label}.silent-no-jq", "jq missing from PATH: silent",
                       silent_case(hot, path=ctx.nojq_path)))
    return checks


def chezmoi(ctx, o, *args, stdin=b""):
    """Run chezmoi on THIS repo for os o in a sandbox (empty config; state, cache and
    destination in a temp folder); return stdout text or raise Fail."""
    d = Path(tempfile.mkdtemp(prefix=f"chezmoi-{o}-", dir=ctx.tmp))
    (d / "chezmoi.toml").write_text("", encoding="utf-8")
    t = d.as_posix()
    cmd = [ctx.chez, "--config", f"{t}/chezmoi.toml", "--persistent-state", f"{t}/state.boltdb",
           "--cache", f"{t}/cache", "--source", REPO.as_posix(), "--destination", f"{t}/dest",
           "--override-data", json.dumps({"chezmoi": {"os": o}}), *args]
    try:
        r = subprocess.run(cmd, input=stdin, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise Fail(f"chezmoi {args[0]} (os={o}) timed out")
    if r.returncode:
        raise Fail(f"chezmoi {args[0]} (os={o}) failed: {r.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return r.stdout.decode("utf-8", "replace")


def r3_checks(ctx):
    def settings(o):
        def f():
            out = chezmoi(ctx, o, "execute-template", stdin=b'{{ includeTemplate "claude-settings.json" . }}')
            try:
                rendered = json.loads(out)
                hooks = rendered.get("hooks") or {}
                status_cmd = str((rendered.get("statusLine") or {}).get("command"))
            except (ValueError, AttributeError):
                return f"rendered settings are not a JSON object: {out[:200]!r}"
            # Windows: the statusline's pwsh command with the guard's script (it names the home
            # folder the render used); elsewhere a fixed sh command that never exits 2.
            if o == "windows":
                if "/.claude/statusline.ps1" not in status_cmd:
                    return f"cannot derive the expected command from the statusline's {status_cmd!r}"
                want = status_cmd.replace("/.claude/statusline.ps1", "/.claude/hooks/usage-guard.ps1")
            else:
                want = "sh $HOME/.claude/hooks/usage-guard.sh || true"
            pre = hooks.get("PreToolUse") or []
            entries = [e for e in pre if e.get("matcher") == MATCHER]
            if len(entries) != 1:
                return (f"{len(entries)} PreToolUse entries with matcher {MATCHER!r} (want exactly 1; "
                        f"matchers present: {[e.get('matcher') for e in pre]})")
            hk = entries[0].get("hooks")
            if not isinstance(hk, list) or len(hk) != 1:
                return f"the {MATCHER!r} entry holds hooks {hk!r} (want exactly one)"
            if hk[0].get("type") != "command" or hk[0].get("command") != want:
                return f"its hook is {hk[0]!r}; want type 'command' and command {want!r}"
            return None
        return f

    def managed(o):
        def f():
            listed = {p.strip() for p in chezmoi(ctx, o, "managed", "--path-style", "relative").splitlines()}
            errs = []
            for p, want in ((".claude/hooks/usage-guard.ps1", o == "windows"),
                            (".claude/hooks/usage-guard.sh", o != "windows")):
                if (p in listed) != want:
                    errs.append(f"{p} {'not listed' if want else 'listed'} (want {'listed' if want else 'not listed'})")
            return "; ".join(errs) or None
        return f

    checks = []
    for o in ("windows", "linux", "darwin"):
        twin = "usage-guard.ps1" if o == "windows" else "usage-guard.sh"
        checks.append((f"R3.wiring.{o}.settings", f"rendered settings (os={o}): one PreToolUse {MATCHER} hook "
                       "running the guard's own command",
                       settings(o)))
        checks.append((f"R3.wiring.{o}.managed", f"chezmoi managed (os={o}) lists .claude/hooks/{twin} only",
                       managed(o)))
    return checks


def real_home_check():
    d = REAL_HOME / STATE
    if not d.is_dir():
        return None
    marks = [TOKEN.encode()] + [repr(p).encode() for p in R1_PCTS]
    for f in d.rglob("*"):
        if TOKEN in f.name:
            return f"written under the real home: {f}"
        try:
            if f.is_file() and f.stat().st_size < 1_000_000 and any(m in f.read_bytes() for m in marks):
                return f"test data found under the real home: {f}"
        except OSError:
            continue  # live sessions replace their snapshots while this reads
    return None


def main():
    pwsh, sh, dash, chez = find_interpreters()
    tmp = tempfile.mkdtemp(prefix="usage-guard-test-")
    try:
        ctx = Ctx(pwsh, sh, dash, chez, tmp, path_without_jq(tmp, sh))
        checks = []
        for twin in ("ps1", "sh"):
            checks += r1_checks(ctx, twin) + r2_checks(ctx, twin)
        if dash:
            checks += r2_checks(ctx, "sh", shell="dash")
        checks += r3_checks(ctx)

        def run_one(check):
            name, desc, fn = check
            try:
                return fn()
            except (Missing, Fail) as e:
                return str(e)

        first = sorted(range(len(checks)), key=lambda i: checks[i][0].rsplit(".", 1)[-1] not in TIMED)
        with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 2) * 2)) as pool:
            futures = {i: pool.submit(run_one, checks[i]) for i in first}
            results = [futures[i].result() for i in range(len(checks))]
        checks.append(("HOME.real-untouched", "nothing written under the real home", None))
        results.append(real_home_check())
        failed = 0
        for (name, desc, _), err in zip(checks, results):
            if err:
                failed += 1
                print(f"FAIL {name} {desc}: {err}")
            else:
                print(f"PASS {name} {desc}")
        print(f"{len(checks) - failed}/{len(checks)} passed")
        return 1 if failed else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
