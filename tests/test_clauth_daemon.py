#!/usr/bin/env python3
"""Behaviour tests for the clauth daemon's set-up in bootstrap part 2 (run_onchange_after_20-install-claude).

Renders both part-2 templates of THIS checkout per os x arch x cli_tools in a chezmoi sandbox (empty
config; state, cache and destination in temp folders), then:
  - Unix (.sh): runs the whole rendered script with sh, a temp folder as home and a PATH of fakes
    (systemctl, launchctl, mise, clauth, claude, curl, ... log their argv and touch nothing), and
    checks the unit / LaunchAgent it wrote and the calls it made: first run, unchanged re-run,
    changed file, no systemd user session, a service-manager call that fails on run 1 (run 2 must
    redo it), and no kill of a clauth process it did not start. The unit's ExecStart and the
    LaunchAgent's ProgramArguments are run as the service manager would (no shell, its fixed PATH,
    argv[0] a fake) and must start the fake `clauth` with `daemon`; the fake mise runs `exec -- cmd`.
  - Windows (.ps1): parses the render with Windows PowerShell 5.1's parser (else pwsh's), runs the
    top-level statements that set up `clauth daemon` / `clauth-daemon` against fake ScheduledTasks
    cmdlets, then runs the registered action's command against a fake daemon (counted only for
    `clauth daemon`, direct or through a fake `mise exec`) and a fake Start-Sleep.
  - every rendered .sh passes `sh -n`, every rendered .ps1 parses without errors.
  - the other units and LaunchAgents part 2 writes (agentmemory's, hc.service) follow the same retry rule:
    a service-manager call that fails after the write fails the script, and the next run redoes it.

    python -I tests/test_clauth_daemon.py

Exit 0 = every check passed, 1 = a check failed, 2 = it cannot run (chezmoi or sh missing).
Checks that need PowerShell are skipped, with a note, when neither powershell.exe nor pwsh exists.
Standard library only.
"""

import fnmatch
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TEMPLATES = {"sh": REPO / "run_onchange_after_20-install-claude.sh.tmpl",
             "ps1": REPO / "run_onchange_after_20-install-claude.ps1.tmpl"}
REAL_HOME = Path.home()
TOKEN = uuid.uuid4().hex[:8]
TIMEOUT = 120
UNIT_REL = ".config/systemd/user/clauth-daemon.service"
PLIST_REL = "Library/LaunchAgents/local.clauth-daemon.plist"
LABEL = "local.clauth-daemon"
# The other units and LaunchAgents part 2 writes; they follow the same retry rule (R8).
AM_UNIT_REL = ".config/systemd/user/agentmemory.service"
AM_PLIST_REL = "Library/LaunchAgents/local.agentmemory.plist"
HC_UNIT_REL = ".config/systemd/user/hc.service"
FILES = (UNIT_REL, PLIST_REL, AM_UNIT_REL, AM_PLIST_REL, HC_UNIT_REL)  # the fakes log which of these exist
FAKE_UID = "4242"
FAKE_USER = "fakeuser"
FAKE_DOMAIN = "FAKEDOM"
MIN_RESTART_S = 30   # requirement: RestartSec / ThrottleInterval of at least 30 seconds
MAX_LOOP_GAP_S = 90  # requirement: "within about a minute" (Windows); the tolerance this test allows
# The only PATH each service manager searches for argv[0]; no shell, no profile, so no mise or clauth there.
SYSTEMD_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
LAUNCHD_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
# `clauth daemon` as a command: bare, by absolute path, quoted, or behind `mise ... exec --`.
DAEMON_RE = re.compile(r"""(?:^|[\s/\\"'])clauth(?:\.exe)?["']?\s+daemon(?=$|[\s"';)}])""", re.I)
COMBOS = {  # name -> (os, arch, cli_tools[, more template data])
    "windows.on": ("windows", "amd64", True),
    "windows.off": ("windows", "amd64", False),
    "linux-amd64.on": ("linux", "amd64", True),
    "linux-amd64.off": ("linux", "amd64", False),
    "linux-arm64.on": ("linux", "arm64", True),
    "darwin.on": ("darwin", "arm64", True),
    "darwin.off": ("darwin", "arm64", False),
    # agentmemory's unit / LaunchAgent (dev_runtimes) and hc.service (ssh_server); gui_apps keeps the Ovis
    # server's install, a download, out of the Linux run.
    "linux-amd64.services": ("linux", "amd64", True, {"dev_runtimes": True, "ssh_server": True, "gui_apps": True}),
    "darwin.services": ("darwin", "arm64", True, {"dev_runtimes": True}),
}
FAKES = ("systemctl", "launchctl", "loginctl", "sudo", "mise", "clauth", "claude", "rtk", "npx", "curl", "wget",
         "bash", "codegraph", "agentmemory", "herdr-core", "tailscale", "ovis", "plutil", "id", "pkill", "killall",
         "taskkill")
# Commands that stop a process by name or pid (requirement 6: never one the script did not start). In PowerShell
# `kill` and `spps` are aliases of Stop-Process; in sh `kill` is a builtin, so no fake sees it.
KILLERS = ("kill", "pkill", "killall", "taskkill", "Stop-Process", "spps")
KILL_RE = re.compile(r"(?i)(?:^|[\s;&|({`/\\])(?:" + "|".join(KILLERS) + r")(?:\.exe)?(?=$|[\s;)}])")
# systemctl verbs that only read; any other call naming the unit changes something.
SYSTEMCTL_READ = {"is-active", "is-enabled", "is-failed", "status", "show", "cat", "list-units", "list-unit-files"}


class Missing(Exception):
    pass


class Fail(Exception):
    pass


# --- environment ------------------------------------------------------------------------

def find_sh():
    """Return (sh, [system dirs for a fake PATH]) or (None, []). On Windows: Git for Windows' sh,
    never anything under System32 (WSL's bash/sh starts a distro)."""
    if os.name != "nt":
        sh = shutil.which("sh")
        return (sh, ["/usr/bin", "/bin"]) if sh else (None, [])
    cands = []
    w = shutil.which("sh")
    if w and "system32" not in w.lower():
        cands.append(w)
    try:
        ep = subprocess.run(["git", "--exec-path"], capture_output=True, text=True, timeout=30).stdout.strip()
        if ep:
            cands.append(str(Path(ep).parents[2] / "usr" / "bin" / "sh.exe"))
    except (OSError, subprocess.TimeoutExpired, IndexError):
        pass
    for c in cands:
        if not Path(c).is_file():
            continue
        # /usr/bin/cygpath runs by its absolute path; sh itself may be a shim.
        r = subprocess.run([c, "-c", "/usr/bin/cygpath -w /usr/bin"], capture_output=True, timeout=30)
        d = r.stdout.decode(errors="replace").strip() if r.returncode == 0 else ""
        if d and Path(d).is_dir() and "system32" not in d.lower():
            exe = Path(d, "sh.exe")
            return (str(exe) if exe.is_file() else c), [d]
    return None, []


def find_powershell():
    """(parser PowerShell, action PowerShell): WinPS 5.1 where it exists (it runs the bootstrap and the
    task's action), else pwsh. None where neither exists."""
    winps = Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    winps = str(winps) if os.name == "nt" and winps.is_file() else None
    pwsh = shutil.which("pwsh")
    return winps or pwsh, winps or pwsh


class Ctx:
    def __init__(self, chez, sh, sysdirs, ps_parse, ps_run, tmp):
        self.chez, self.sh, self.sysdirs = chez, sh, sysdirs
        self.ps_parse, self.ps_run, self.tmp = ps_parse, ps_run, Path(tmp)
        self.renders = {}
        self._cache, self._lock = {}, threading.Lock()

    def dir(self, prefix):
        return Path(tempfile.mkdtemp(prefix=prefix, dir=self.tmp))

    def once(self, key, fn):
        """fn() once per key (checks run in parallel; a duplicate run is harmless, only slower)."""
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        v = fn()
        with self._lock:
            self._cache.setdefault(key, v)
            return self._cache[key]


def fwd(p):
    return str(p).replace("\\", "/")


# --- rendering ----------------------------------------------------------------------------

def render(ctx, name):
    """Render the part-2 template for COMBOS[name] from THIS checkout; return (kind, path of the render)."""
    o, arch, cli, *more = COMBOS[name]
    kind = "ps1" if o == "windows" else "sh"
    d = ctx.dir(f"render-{name}-")
    (d / "chezmoi.toml").write_text("", encoding="utf-8")
    t = fwd(d)
    data = {"chezmoi": {"os": o, "arch": arch}, "cli_tools": cli, **(more[0] if more else {})}
    cmd = [ctx.chez, "--config", f"{t}/chezmoi.toml", "--persistent-state", f"{t}/state.boltdb",
           "--cache", f"{t}/cache", "--source", fwd(REPO), "--destination", f"{t}/dest",
           "--override-data", json.dumps(data), "execute-template"]
    try:
        r = subprocess.run(cmd, input=TEMPLATES[kind].read_bytes(), capture_output=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise Fail(f"render ({name}) timed out")
    if r.returncode:
        raise Fail(f"render ({name}) failed: {r.stderr.decode('utf-8', 'replace').strip()[:300]}")
    if not r.stdout.strip():
        raise Fail(f"render ({name}) is empty")
    out = d / f"part2.{kind}"
    out.write_bytes(r.stdout)  # as rendered: no newline translation
    return kind, out


def rendered(ctx, name):
    v = ctx.renders[name]
    if isinstance(v, str):
        raise Fail(v)
    return v


def code_lines(path):
    """The render's lines that are not whole-line comments."""
    text = path.read_bytes().decode("utf-8", "replace")
    return [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]


# --- Unix: the rendered script against fakes -----------------------------------------------

FAKE_SH = r"""#!/bin/sh
# Test fake: logs its argv (which of the service files exist first, one 0/1 each) and touches nothing.
f=; for r in %(files)s; do if [ -e "$HOME/$r" ]; then f="${f}1"; else f="${f}0"; fi; done
{ printf '%%s\037%%s' "%(name)s" "$f"; for a in "$@"; do printf '\037%%s' "$a"; done; printf '\n'; } >> "$FAKE_LOG"
# FAKE_FAIL: ';'-separated sh patterns over "name args"; a matching call fails (exit 1).
call="%(name)s $*"
if [ -n "${FAKE_FAIL:-}" ]; then
  set -f; IFS=';'
  for pat in $FAKE_FAIL; do case "$call" in $pat) exit 1 ;; esac; done
  set +f; unset IFS
fi
case "%(name)s" in
  # The service managers keep state in the temp home between runs, so a query reflects a call that failed.
  systemctl) [ "$FAKE_SYSTEMD" = 0 ] || exit 1
    case " $* " in
      *" is-enabled "*) [ -e "$HOME/.fake-enabled" ] || exit 1 ;;
      *" is-active "*) [ -e "$HOME/.fake-active" ] || exit 3 ;;
      *" enable "*" --now "*) : > "$HOME/.fake-enabled"; : > "$HOME/.fake-active" ;;
      *" enable "*) : > "$HOME/.fake-enabled" ;;
      *"start "*) : > "$HOME/.fake-active" ;;
    esac ;;
  launchctl) case " $* " in
      *" print "*|*" list "*) [ -e "$HOME/.fake-loaded" ] || exit 113 ;;
      *" bootstrap "*) : > "$HOME/.fake-loaded" ;;
      *" bootout "*) rm -f "$HOME/.fake-loaded" ;;
    esac ;;
  curl|wget) exit 1 ;;
  # FAKE_MISE_EXEC=1: `mise ... exec [tools] -- cmd...` runs cmd with the fakes on PATH, as the real one does,
  # and refuses any cmd that does not resolve to a fake.
  mise) if [ "${FAKE_MISE_EXEC:-}" = 1 ]; then
      while [ $# -gt 0 ] && [ "$1" != exec ] && [ "$1" != x ]; do shift; done
      while [ $# -gt 0 ] && [ "$1" != -- ]; do shift; done
      [ $# -gt 1 ] || { echo "fake mise: no 'exec ... -- <command>'" >&2; exit 2; }
      shift; d=${0%%/*}; PATH="$d:$PATH"; export PATH
      case "$(command -v "$1")" in "$d"/*) exec "$@" ;; esac
      echo "fake mise: refusing to run '$1': not a fake" >&2; exit 127
    fi ;;
  id) if [ "$1" = "-u" ]; then echo %(uid)s; else echo %(user)s; fi ;;
  claude) case "$*" in *--json*) echo '[]' ;; esac ;;
esac
exit 0
"""


def make_fakes(ctx):
    d = ctx.tmp / f"fakes-{TOKEN}"
    d.mkdir(exist_ok=True)
    for n in FAKES:
        f = d / n
        with open(f, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(FAKE_SH % {"name": n, "files": " ".join(FILES), "uid": FAKE_UID, "user": FAKE_USER})
        f.chmod(0o755)
    return d


def sh_env(ctx, home, log, systemd, fail=None):
    env = {"PATH": os.pathsep.join([str(ctx.fakes)] + ctx.sysdirs), "HOME": fwd(home), "USER": FAKE_USER,
           "LOGNAME": FAKE_USER, "SHELL": "/bin/sh", "LANG": "C", "LC_ALL": "C", "FAKE_LOG": fwd(log),
           "FAKE_SYSTEMD": "0" if systemd else "1", "TMPDIR": fwd(ctx.tmp), "TMP": str(ctx.tmp), "TEMP": str(ctx.tmp)}
    for k in ("SYSTEMROOT", "SystemRoot", "WINDIR"):
        if k in os.environ:
            env[k] = os.environ[k]
    if fail:
        env["FAKE_FAIL"] = fail
    return env


def assert_fakes(ctx):
    """Every faked command must resolve to its fake under the PATH the script gets."""
    def check():
        home = ctx.dir("resolve-")
        env = sh_env(ctx, home, home / "log", True)
        r = subprocess.run([ctx.sh, "-c", 'for n in "$@"; do command -v "$n" || echo "MISSING $n"; done', "sh", *FAKES],
                           capture_output=True, env=env, timeout=60)
        lines = r.stdout.decode(errors="replace").splitlines()
        bad = [f"{n} -> {ln}" for n, ln in zip(FAKES, lines + [""] * len(FAKES))
               if not re.search(rf"fakes-{TOKEN}[/\\]{re.escape(n)}$", ln.strip())]
        return "; ".join(bad) or None
    err = ctx.once("fakes-resolve", check)
    if err:
        raise Fail(f"a fake does not shadow the real command, nothing was run: {err}")


class Run:
    def __init__(self, rc, out, err, calls, fail=None):
        self.rc, self.out, self.err, self.calls = rc, out, err, calls
        # the calls the fakes failed (FAKE_FAIL), matched as the fake does
        self.failed = [c for c in calls if fail and any(
            fnmatch.fnmatchcase(" ".join([c["name"], *c["args"]]), p) for p in fail.split(";"))]

    def of(self, name):
        return [c for c in self.calls if c["name"] == name]

    def brief(self, name):
        return [" ".join(c["args"]) for c in self.of(name)] or "none"


def run_sh(ctx, script, home, systemd=True, fail=None):
    assert_fakes(ctx)
    log = home.parent / f"{home.name}.log"
    log.write_bytes(b"")
    try:
        r = subprocess.run([ctx.sh, str(script)], env=sh_env(ctx, home, log, systemd, fail), cwd=str(home),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise Fail("the rendered script timed out")
    return Run(r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"), read_log(log), fail)


def read_log(log):
    calls = []
    for ln in log.read_bytes().decode("utf-8", "replace").splitlines():
        parts = ln.split("\x1f")
        if len(parts) >= 2:
            present = {rel: parts[1][i:i + 1] == "1" for i, rel in enumerate(FILES)}
            calls.append({"name": parts[0], "unit": present[UNIT_REL], "plist": present[PLIST_REL],
                          "present": present, "args": parts[2:]})
    return calls


def launch_errors(ctx, argv, home, search, who):
    """Run argv as a service manager does: no shell, PATH = its fixed search path, HOME = the test home.
    It must start the fake `clauth` with exactly `daemon`. argv[0] must be a fake, so an absolute path: neither
    mise nor clauth is on the fixed path, and a name found there is a real command, never run."""
    if not argv or not argv[0].startswith("/"):
        return [f"{who} looks {argv[:1]} up only in {search}, where neither mise nor clauth is: {argv}"]
    exe = argv[0]
    if os.name == "nt":  # the script's sh spells the fakes' folder its own way (/tmp/..., /c/...)
        r = subprocess.run([ctx.sh, "-c", '/usr/bin/cygpath -w "$1"', "sh", exe], capture_output=True, timeout=30)
        exe = r.stdout.decode(errors="replace").strip()
    if not (exe and Path(exe).is_file() and any(Path(exe).samefile(ctx.fakes / n) for n in FAKES)):
        return [f"{who} would run {argv[0]!r}, not a fake; not run: {argv}"]
    log = home.parent / f"{home.name}.launch.log"
    log.write_bytes(b"")
    env = {"PATH": search, "HOME": fwd(home), "FAKE_LOG": fwd(log), "FAKE_MISE_EXEC": "1"}
    for k in ("SYSTEMROOT", "SystemRoot"):  # Windows only: Git's sh needs it to start
        if k in os.environ:
            env[k] = os.environ[k]
    cmd = [ctx.sh, *argv] if os.name == "nt" else argv  # Windows has no shebang exec: sh reads the fake
    try:
        r = subprocess.run(cmd, env=env, cwd=str(home), stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return [f"{who}'s command timed out: {argv}"]
    runs = [c["args"] for c in read_log(log) if c["name"] == "clauth"]
    if r.returncode or runs != [["daemon"]]:
        return [f"{who}'s command {argv} does not start `clauth daemon` (exit {r.returncode}, clauth runs {runs}): "
                f"{r.stderr.decode('utf-8', 'replace').strip()[-300:]!r}"]
    return []


def need_ok(run, what):
    if run.rc != 0:
        raise Fail(f"{what}: the script exited {run.rc}: {run.err.strip()[-400:]}")


def verb(args):
    return next((a for a in args if not a.startswith("-")), "")


def names(args, s):
    return any(s in a for a in args)


def retry_check(ctx, name, rel, pat, applied):
    """Run 1: the calls matching pat fail, so the script must exit non-zero (chezmoi re-runs it only then).
    Run 2, same home, every call working: applied(run 2) must be None and ~/rel in place."""
    def f():
        home, script = ctx.dir("home-"), rendered(ctx, name)[1]
        run1 = run_sh(ctx, script, home, fail=pat)
        if not run1.failed:
            return f"run 1 made no call matching {pat!r}, so nothing failed; calls: {[c['name'] for c in run1.calls]}"
        errs = []
        if run1.rc == 0:
            errs.append(f"run 1 exited 0 after {[' '.join(c['args']) for c in run1.failed]} failed "
                        "(chezmoi would never run it again)")
        run2 = run_sh(ctx, script, home)
        need_ok(run2, "run 2")
        e = applied(run2)
        if e:
            errs.append(f"run 2: {e}")
        if not (home / rel).is_file():
            errs.append(f"run 2: no ~/{rel}")
        return "; ".join(errs) or None
    return f


def kill_check(ctx, name):
    """A run that sets the daemon up kills no clauth process by a command a fake sees (pkill, killall, taskkill)."""
    def f():
        run = run_sh(ctx, rendered(ctx, name)[1], ctx.dir("home-"))
        need_ok(run, "first run")
        bad = [" ".join([c["name"], *c["args"]]) for c in run.calls if c["name"] in KILLERS and names(c["args"], "clauth")]
        bad += [" ".join(c["args"]) for c in run.of("clauth") if "--replace" in c["args"]]
        return f"stops a clauth process it did not start: {bad}" if bad else None
    return (f"R6.no-kill-call.{name}", "first run: no pkill/killall/taskkill of clauth, no `clauth daemon --replace`", f)


# systemd

def parse_unit(text):
    """{section: {key: [values]}}; systemd allows a key more than once."""
    out, sec = {}, None
    for raw in text.splitlines():
        ln = raw.strip()
        if not ln or ln[0] in "#;":
            continue
        m = re.fullmatch(r"\[(.+)\]", ln)
        if m:
            sec = out.setdefault(m.group(1), {})
        elif "=" in ln and sec is not None:
            k, v = ln.split("=", 1)
            sec.setdefault(k.strip(), []).append(v.strip())
    return out


def timespan_s(v):
    """A systemd time span in seconds (a bare number is seconds), or None."""
    units = {"us": 1e-6, "usec": 1e-6, "ms": 1e-3, "msec": 1e-3, "": 1, "s": 1, "sec": 1, "second": 1, "seconds": 1,
             "m": 60, "min": 60, "minute": 60, "minutes": 60, "h": 3600, "hr": 3600, "hour": 3600, "hours": 3600}
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*([a-z]*)", v.strip().lower())
    if not parts or re.sub(r"[\d.\sa-z]", "", v.lower()):
        return None
    try:
        return sum(float(n) * units[u] for n, u in parts)
    except KeyError:
        return None


def unit_errors(text):
    u = parse_unit(text)
    svc, inst = u.get("Service", {}), u.get("Install", {})
    errs = []
    starts = svc.get("ExecStart", [])
    if len(starts) != 1 or not DAEMON_RE.search(starts[0]):
        errs.append(f"ExecStart {starts} does not run `clauth daemon`")
    if any("--replace" in s for s in starts):
        errs.append("ExecStart passes --replace")
    if svc.get("Restart") != ["always"]:
        errs.append(f"Restart={svc.get('Restart')} (want always)")
    rs = svc.get("RestartSec", [])
    secs = timespan_s(rs[-1]) if rs else None
    if secs is None or secs < MIN_RESTART_S:
        errs.append(f"RestartSec={rs} (want at least {MIN_RESTART_S} seconds)")
    if svc.get("KillMode") != ["process"]:
        errs.append(f"KillMode={svc.get('KillMode')} (want process)")
    if "default.target" not in " ".join(inst.get("WantedBy", [])).split():
        errs.append(f"WantedBy={inst.get('WantedBy')} (want default.target)")
    return errs


def systemctl_applied(run, unit="clauth-daemon", rel=UNIT_REL):
    """None when the unit was loaded after its write: daemon-reload (file present), enable, (re)start."""
    calls = [c for c in run.of("systemctl") if "show-environment" not in c["args"]]
    reload_i = [i for i, c in enumerate(calls) if verb(c["args"]) == "daemon-reload" and c["present"][rel]]
    enable_i = [i for i, c in enumerate(calls) if verb(c["args"]) == "enable" and names(c["args"], unit)]
    start_i = [i for i, c in enumerate(calls) if names(c["args"], unit) and (
        verb(c["args"]) in ("start", "restart", "reload-or-restart")
        or (verb(c["args"]) == "enable" and "--now" in c["args"]))]
    if not reload_i or not enable_i or not start_i:
        return (f"want daemon-reload (after the write), enable and (re)start of {unit}; systemctl calls: "
                f"{run.brief('systemctl')}")
    if not reload_i[0] < enable_i[-1] <= start_i[-1]:
        return f"wrong order (want daemon-reload, enable, (re)start): {run.brief('systemctl')}"
    if not all(c["args"][0] == "--user" or "--user" in c["args"] for c in calls):
        return f"a systemctl call without --user: {run.brief('systemctl')}"
    return None


def changing_systemctl(run):
    return [" ".join(c["args"]) for c in run.of("systemctl")
            if names(c["args"], "clauth-daemon") and verb(c["args"]) not in SYSTEMCTL_READ]


def fresh_unit(ctx, script, home, systemd=True):
    run = run_sh(ctx, script, home, systemd)
    need_ok(run, "first run")
    f = home / UNIT_REL
    if not f.is_file():
        raise Fail(f"no {UNIT_REL} written (systemctl calls: {run.brief('systemctl')})")
    return run, f


def linux_on_checks(ctx, name):
    def script():
        return rendered(ctx, name)[1]

    def unit():
        home = ctx.dir("home-")
        _, f = fresh_unit(ctx, script(), home)
        text = f.read_text(encoding="utf-8", errors="replace")
        errs = unit_errors(text)
        starts = parse_unit(text).get("Service", {}).get("ExecStart", [])
        v = starts[0] if len(starts) == 1 else ""
        # An exec prefix, a $VAR or a specifier other than %h is systemd syntax this test does not model.
        if not v or v[:1] in "-@+!:" or "$" in v or re.search(r"%[^h]", v):
            errs.append(f"ExecStart {starts} is not one plain command line this test can run")
        else:
            errs += launch_errors(ctx, shlex.split(v.replace("%h", fwd(home))), home, SYSTEMD_PATH, "systemd")
        return "; ".join(errs) or None

    def apply():
        run, _ = fresh_unit(ctx, script(), ctx.dir("home-"))
        return systemctl_applied(run)

    def unchanged():
        home = ctx.dir("home-")
        _, f = fresh_unit(ctx, script(), home)
        before = f.read_bytes()
        os.utime(f, (1_000_000_000, 1_000_000_000))
        run = run_sh(ctx, script(), home)
        need_ok(run, "second run")
        errs = []
        if f.read_bytes() != before or int(f.stat().st_mtime) != 1_000_000_000:
            errs.append("the unchanged unit file was written again")
        if changing_systemctl(run):
            errs.append(f"systemctl changed clauth-daemon anyway: {changing_systemctl(run)}")
        return "; ".join(errs) or None

    def changed():
        home = ctx.dir("home-")
        _, f = fresh_unit(ctx, script(), home)
        want = f.read_bytes()
        f.write_bytes(want.replace(b"[Service]", b"[Service]\nEnvironment=STALE=1", 1) + b"\n# stale\n")
        run = run_sh(ctx, script(), home)
        need_ok(run, "run over a changed unit")
        if f.read_bytes() != want:
            return "the changed unit file was not rewritten to the wanted content"
        return systemctl_applied(run)

    def no_systemd():
        fresh_unit(ctx, script(), ctx.dir("home-"))  # the set-up exists: this case is not vacuous
        home = ctx.dir("home-")
        run = run_sh(ctx, script(), home, systemd=False)
        errs = []
        if run.rc != 0:
            errs.append(f"the script failed (exit {run.rc}): {run.err.strip()[-300:]}")
        if (home / UNIT_REL).exists():
            errs.append(f"{UNIT_REL} was written")
        if changing_systemctl(run):
            errs.append(f"systemctl was asked to change clauth-daemon: {changing_systemctl(run)}")
        if not DAEMON_RE.search(run.err):
            errs.append(f"stderr does not say how to start `clauth daemon` by hand: {run.err.strip()[-300:]!r}")
        return "; ".join(errs) or None

    p = f"R2.{name}"
    return [
        (f"{p}.unit", f"~/{UNIT_REL}: ExecStart, run with no shell on systemd's PATH, starts `clauth daemon`, Restart=always, RestartSec>={MIN_RESTART_S}s, "
                      "KillMode=process, WantedBy=default.target", unit),
        (f"{p}.apply", "first run: unit written, then daemon-reload, enable, (re)start; exit 0", apply),
        (f"{p}.unchanged", "second run with the same unit: not rewritten, no systemctl change", unchanged),
        (f"{p}.changed", "a unit with other content: rewritten, daemon-reload, enable, (re)start", changed),
        (f"{p}.no-systemd", "no systemd user session: nothing written or started, a hint on stderr, exit 0", no_systemd),
    ] + [
        (f"{p}.retry-{what}", f"run 1: `systemctl {what}` fails, exit non-zero; run 2: daemon-reload, enable, "
                              "(re)start again, exit 0, unit in place",
         retry_check(ctx, name, UNIT_REL, pat, systemctl_applied))
        for what, pat in (("daemon-reload", "systemctl *daemon-reload*"),
                          ("enable", "systemctl * enable *"),
                          ("start", "systemctl *start *clauth-daemon*;systemctl * enable *--now*"))
    ]


# launchd

def launchctl_applied(run, need_bootout, rel=PLIST_REL, label=LABEL):
    calls = run.of("launchctl")
    boot_i = [i for i, c in enumerate(calls) if verb(c["args"]) == "bootstrap" and f"gui/{FAKE_UID}" in c["args"]
              and any(fwd(a).endswith(rel) for a in c["args"]) and c["present"][rel]]
    out_i = [i for i, c in enumerate(calls) if verb(c["args"]) == "bootout"
             and (names(c["args"], label) or any(fwd(a).endswith(rel) for a in c["args"]))]
    if not boot_i:
        return f"want `launchctl bootstrap gui/<uid> ~/{rel}` after the write; launchctl calls: {run.brief('launchctl')}"
    if need_bootout and not [i for i in out_i if i < boot_i[-1]]:
        return f"want a bootout of {label} before the bootstrap; launchctl calls: {run.brief('launchctl')}"
    if [i for i in out_i if i > boot_i[-1]]:
        return f"a bootout after the bootstrap: {run.brief('launchctl')}"
    return None


def changing_launchctl(run):
    return [" ".join(c["args"]) for c in run.of("launchctl")
            if names(c["args"], "clauth-daemon") and verb(c["args"]) not in ("print", "list", "blame")]


def plist_errors(data):
    try:
        pl = plistlib.loads(data)
    except Exception as e:  # plistlib raises several types on bad XML
        return [f"not a valid plist: {e}"]
    if not isinstance(pl, dict):
        return ["the plist's root is not a dict"]
    if not data.lstrip().startswith(b"<?xml"):
        return ["not an XML plist"]
    errs = []
    if pl.get("Label") != LABEL:
        errs.append(f"Label={pl.get('Label')!r} (want {LABEL!r})")
    args = pl.get("ProgramArguments")
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args) or not DAEMON_RE.search(" ".join(args)):
        errs.append(f"ProgramArguments {args!r} do not run `clauth daemon`")
    elif "--replace" in " ".join(args):
        errs.append("ProgramArguments pass --replace")
    for k in ("RunAtLoad", "KeepAlive"):
        if pl.get(k) is not True:
            errs.append(f"{k}={pl.get(k)!r} (want true)")
    ti = pl.get("ThrottleInterval")
    if not isinstance(ti, int) or isinstance(ti, bool) or ti < MIN_RESTART_S:
        errs.append(f"ThrottleInterval={ti!r} (want an integer >= {MIN_RESTART_S})")
    return errs


def fresh_plist(ctx, script, home):
    run = run_sh(ctx, script, home)
    need_ok(run, "first run")
    f = home / PLIST_REL
    if not f.is_file():
        raise Fail(f"no ~/{PLIST_REL} written (launchctl calls: {run.brief('launchctl')})")
    return run, f


def darwin_on_checks(ctx, name):
    def script():
        return rendered(ctx, name)[1]

    def plist():
        home = ctx.dir("home-")
        _, f = fresh_plist(ctx, script(), home)
        errs = plist_errors(f.read_bytes())
        try:
            pl = plistlib.loads(f.read_bytes())
        except Exception:  # plist_errors reported it
            pl = None
        args = pl.get("ProgramArguments") if isinstance(pl, dict) else None
        # A Program key would replace argv[0]: not modelled here.
        if isinstance(args, list) and all(isinstance(a, str) for a in args) and "Program" not in pl:
            errs += launch_errors(ctx, args, home, LAUNCHD_PATH, "launchd")
        else:
            errs.append(f"ProgramArguments {args!r} (with no Program key) cannot be run")
        return "; ".join(errs) or None

    def apply():
        run, _ = fresh_plist(ctx, script(), ctx.dir("home-"))
        return launchctl_applied(run, need_bootout=False)

    def unchanged():
        home = ctx.dir("home-")
        _, f = fresh_plist(ctx, script(), home)
        before = f.read_bytes()
        os.utime(f, (1_000_000_000, 1_000_000_000))
        run = run_sh(ctx, script(), home)
        need_ok(run, "second run")
        errs = []
        if f.read_bytes() != before or int(f.stat().st_mtime) != 1_000_000_000:
            errs.append("the unchanged plist was written again")
        if changing_launchctl(run):
            errs.append(f"launchctl changed clauth-daemon anyway: {changing_launchctl(run)}")
        return "; ".join(errs) or None

    def changed():
        home = ctx.dir("home-")
        _, f = fresh_plist(ctx, script(), home)
        want = f.read_bytes()
        f.write_bytes(want + b"\n<!-- stale -->\n")
        run = run_sh(ctx, script(), home)
        need_ok(run, "run over a changed plist")
        if f.read_bytes() != want:
            return "the changed plist was not rewritten to the wanted content"
        return launchctl_applied(run, need_bootout=True)

    p = f"R4.{name}"
    return [
        (f"{p}.plist", f"~/{PLIST_REL}: valid XML plist, Label {LABEL}, ProgramArguments, run with no shell on "
                       f"launchd's PATH, start `clauth daemon`, RunAtLoad, "
                       f"KeepAlive true, ThrottleInterval>={MIN_RESTART_S}", plist),
        (f"{p}.apply", f"first run: plist written, then launchctl bootstrap gui/<uid>; exit 0", apply),
        (f"{p}.unchanged", "second run with the same plist: not rewritten, no launchctl change", unchanged),
        (f"{p}.changed", "a plist with other content: rewritten, bootout of the old one, bootstrap", changed),
        (f"{p}.retry-bootstrap", "run 1: `launchctl bootstrap` fails, exit non-zero; run 2: bootstrap gui/<uid> "
                                 "again, exit 0, plist in place",
         retry_check(ctx, name, PLIST_REL, "launchctl *bootstrap*", lambda r: launchctl_applied(r, need_bootout=False))),
    ]


def service_retry_checks(ctx):
    """R8: the other units and LaunchAgents part 2 writes (agentmemory, hc.service) follow the same retry rule."""
    lx, mac = "linux-amd64.services", "darwin.services"
    out = []
    for unit, rel, pats in (
            ("agentmemory.service", AM_UNIT_REL, (("daemon-reload", "systemctl *daemon-reload*"),
                                                  ("enable", "systemctl * enable *agentmemory*"),
                                                  ("restart", "systemctl *restart *agentmemory*"))),
            ("hc.service", HC_UNIT_REL, (("daemon-reload", "systemctl *daemon-reload*"),
                                         ("enable", "systemctl * enable *hc.service*")))):
        for what, pat in pats:
            out.append((f"R8.{lx}.{unit}.retry-{what}",
                        f"run 1: `systemctl {what}` fails, exit non-zero; run 2: daemon-reload, enable and (re)start "
                        f"of {unit} again, exit 0, ~/{rel} in place",
                        retry_check(ctx, lx, rel, pat, lambda r, u=unit, f=rel: systemctl_applied(r, u, f))))
    out.append((f"R8.{mac}.agentmemory.retry-bootstrap",
                f"run 1: `launchctl bootstrap` fails, exit non-zero; run 2: bootstrap gui/<uid> ~/{AM_PLIST_REL} "
                "again, exit 0, plist in place",
                retry_check(ctx, mac, AM_PLIST_REL, "launchctl *bootstrap*",
                            lambda r: launchctl_applied(r, False, AM_PLIST_REL, "local.agentmemory"))))
    return out


def unix_absent_check(ctx, name, req):
    def f():
        home = ctx.dir("home-")
        run = run_sh(ctx, rendered(ctx, name)[1], home)
        need_ok(run, "run")  # the script ran to its end, so "nothing set up" is not vacuous
        errs = []
        found = [fwd(p.relative_to(home)) for p in home.rglob("*") if "clauth-daemon" in p.name]
        if found:
            errs.append(f"files written: {found}")
        bad = changing_systemctl(run) + changing_launchctl(run)
        if bad:
            errs.append(f"service manager calls for clauth-daemon: {bad}")
        return "; ".join(errs) or None
    return (f"{req}.{name}", "runs to the end and sets up no clauth-daemon unit or LaunchAgent", f)


# --- Windows: the rendered .ps1 ------------------------------------------------------------

PS_INSPECT = r"""
param([string]$Path, [string]$Out)
$tokens = $null; $errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Path, [ref]$tokens, [ref]$errors)
$code = @($tokens | Where-Object { $_.Kind -ne 'Comment' })
$hits = @($code | Where-Object { $_.Text -match 'clauth-daemon' } | ForEach-Object { $_.Text })
$stmts = @($ast.EndBlock.Statements)
$idx = @(for ($i = 0; $i -lt $stmts.Count; $i++) { if ($stmts[$i].Extent.Text -match 'clauth(-|\s+)daemon') { $i } })
$block = ''; $bad = @()
if ($idx.Count) {
  $first = $stmts[$idx[0]]; $last = $stmts[$idx[-1]]
  $block = ($stmts[$idx[0]..$idx[-1]] | ForEach-Object { $_.Extent.Text }) -join "`n"
  $bad = @($code | Where-Object { $_.Extent.StartOffset -ge $first.Extent.StartOffset -and
      $_.Extent.EndOffset -le $last.Extent.EndOffset -and $_.Text -match 'conhost|--headless|--replace' } |
    ForEach-Object { $_.Text })
}
$res = @{ errors = @($errors | ForEach-Object { "line $($_.Extent.StartLineNumber): $($_.Message)" });
          hits = $hits; block = $block; banned = $bad }
[IO.File]::WriteAllText($Out, (ConvertTo-Json -InputObject $res -Depth 4))
"""

# Fake ScheduledTasks cmdlets and every command the block could reach; each call is logged as it happens.
PS_FAKES = r"""
$ErrorActionPreference = 'Stop'
function Write-Call([string]$Cmd, $Data) {
  [IO.File]::AppendAllText($env:FAKE_LOG, (ConvertTo-Json -Compress -Depth 6 -InputObject @{ cmd = $Cmd; data = $Data }) + "`n")
}
function Format-Limit($s) {
  if ($null -eq $s) { return 'default' }
  $v = $s.ExecutionTimeLimit
  if ($v -is [TimeSpan]) { return "TS:$($v.TotalSeconds)" }
  return "$v"
}
function Get-ScheduledTask { param($TaskName, $TaskPath)
  Write-Call 'Get-ScheduledTask' @{ TaskName = "$TaskName" }
  if ("$TaskName" -eq 'clauth-daemon' -and $env:FAKE_EXISTING) {
    $e = $env:FAKE_EXISTING | ConvertFrom-Json
    [pscustomobject]@{ TaskName = 'clauth-daemon'; TaskPath = '\'; State = 'Running'
      Actions = @([pscustomobject]@{ Execute = $e.Execute; Arguments = $e.Arguments; WorkingDirectory = $e.WorkingDirectory }) }
  }
}
function New-ScheduledTaskAction { param($Execute, $Argument, $WorkingDirectory, $Id)
  [pscustomobject]@{ Execute = $Execute; Arguments = $Argument; WorkingDirectory = $WorkingDirectory } }
function New-ScheduledTaskTrigger { param([switch]$AtLogOn, [switch]$AtStartup, [switch]$Once, [switch]$Daily, [switch]$Weekly, $User, $At, $RandomDelay, $RepetitionInterval, $RepetitionDuration)
  [pscustomobject]@{ AtLogOn = [bool]$AtLogOn; User = $User } }
function New-ScheduledTaskSettingsSet { param($ExecutionTimeLimit, $RestartCount, $RestartInterval, $MultipleInstances)
  $o = [pscustomobject]@{ ExecutionTimeLimit = 'PT72H'; RestartCount = $RestartCount; RestartInterval = $RestartInterval; MultipleInstances = $MultipleInstances }
  if ($PSBoundParameters.ContainsKey('ExecutionTimeLimit')) { $o.ExecutionTimeLimit = $ExecutionTimeLimit }
  $o }
function New-ScheduledTaskPrincipal { param($UserId, $LogonType, $RunLevel) [pscustomobject]@{ UserId = $UserId } }
function New-ScheduledTask { param($Action, $Trigger, $Settings, $Principal, $Description)
  [pscustomobject]@{ Actions = @($Action); Triggers = @($Trigger); Settings = $Settings; Principal = $Principal } }
function Register-ScheduledTask { param($TaskName, $Action, $Trigger, $Settings, $InputObject, $Xml, $User, $Principal, $TaskPath, $Description)
  if ($InputObject) { $Action = $InputObject.Actions; $Trigger = $InputObject.Triggers; $Settings = $InputObject.Settings }
  Write-Call 'Register-ScheduledTask' @{ TaskName = "$TaskName"; Xml = [bool]$Xml
    Actions = @(@($Action) | Where-Object { $_ } | ForEach-Object { @{ Execute = "$($_.Execute)"; Arguments = "$($_.Arguments)"; WorkingDirectory = "$($_.WorkingDirectory)" } })
    Triggers = @(@($Trigger) | Where-Object { $_ } | ForEach-Object { @{ AtLogOn = [bool]$_.AtLogOn; User = "$($_.User)" } })
    ExecutionTimeLimit = (Format-Limit $Settings) }
  [pscustomobject]@{ TaskName = $TaskName } }
foreach ($n in 'Start-ScheduledTask', 'Stop-ScheduledTask', 'Unregister-ScheduledTask', 'Enable-ScheduledTask', 'Disable-ScheduledTask', 'Set-ScheduledTask') {
  Set-Item "function:global:$n" ([scriptblock]::Create("param(`$TaskName) Write-Call '$n' @{ TaskName = `"`$TaskName`" }"))
}
foreach ($n in 'schtasks', 'conhost', 'Start-Process', 'mise', 'clauth', 'pwsh', 'powershell', 'cmd', 'wscript', 'python', 'pythonw',
               'Stop-Process', 'taskkill', 'kill', 'spps') {
  Set-Item "function:global:$n" ([scriptblock]::Create("Write-Call '$n' @{ args = @(`$args | ForEach-Object { `"`$_`" }) }"))
}
function Invoke-Step { param($Name, $Block, $Hint)
  try { & $Block | Out-Null } catch { Write-Call 'StepFailed' @{ Name = "$Name"; Error = "$($_.Exception.Message)" } } }
foreach ($n in 'Get-ScheduledTask', 'New-ScheduledTaskAction', 'New-ScheduledTaskTrigger', 'New-ScheduledTaskSettingsSet', 'New-ScheduledTask',
               'Register-ScheduledTask', 'Start-ScheduledTask', 'Stop-ScheduledTask', 'Unregister-ScheduledTask', 'schtasks', 'conhost',
               'Start-Process', 'mise', 'clauth', 'Invoke-Step', 'Stop-Process', 'kill', 'spps', 'taskkill') {
  $c = Get-Command $n
  if ($c.CommandType -eq 'Alias') { $c = Get-Command $c.Definition }
  if ($c.CommandType -ne 'Function') { throw "NOT FAKED: $n" }
}
"""

# The task's action command, run against a fake daemon (exits at once) and a fake Start-Sleep.
PS_LOOP = r"""
$ErrorActionPreference = 'Stop'
$global:Daemons = 0; $global:Sleeps = 0
function Write-Ev([string]$s) { [IO.File]::AppendAllText($env:FAKE_LOG, $s + "`n") }
# The fake daemon counts a run only for the arguments `daemon`, exactly.
function clauth { $a = @($args | ForEach-Object { "$_" })
  if (($a -join ' ') -ne 'daemon') { Write-Ev ("other clauth " + ($a -join ' ')); return }
  Write-Ev 'clauth daemon'; $global:Daemons++; $global:LASTEXITCODE = 0
  if ($global:Daemons -ge 3) { exit 0 } }
# `mise ... exec [--] cmd...` runs cmd, as the real one does; only the fake clauth may be cmd. PowerShell drops a
# bare `--` before a function sees its arguments.
function mise { $a = @($args | ForEach-Object { "$_" })
  $i = [array]::IndexOf($a, 'exec'); if ($i -lt 0) { $i = [array]::IndexOf($a, 'x') }
  $c = @(); if ($i -ge 0 -and $i -lt $a.Count - 1) { $c = @($a[($i + 1)..($a.Count - 1)]) }
  if ($c.Count -and $c[0] -eq '--') { $c = @($c | Select-Object -Skip 1) }
  if ($c.Count -and $c[0] -match '^clauth(\.exe)?$') { $rest = @($c | Select-Object -Skip 1); clauth @rest }
  else { Write-Ev ("other mise " + ($a -join ' ')) } }
function Start-Sleep { param($Seconds, $Milliseconds)
  Write-Ev ("sleep " + ([double]$Seconds + [double]$Milliseconds / 1000)); $global:Sleeps++
  if ($global:Sleeps -ge 10) { exit 0 } }
foreach ($n in 'Start-Process', 'schtasks', 'conhost', 'pwsh', 'powershell', 'cmd') {
  Set-Item "function:global:$n" ([scriptblock]::Create("Write-Ev ('other $n ' + (`$args -join ' '))"))
}
foreach ($n in 'mise', 'clauth', 'Start-Sleep', 'Start-Process') {
  if ((Get-Command $n).CommandType -ne 'Function') { throw "NOT FAKED: $n" }
}
"""


def need_ps(ctx):
    if not ctx.ps_parse:
        raise Missing("neither Windows PowerShell 5.1 nor pwsh found; the .ps1 is not checked")


def ps_env(ctx, log, existing=None):
    env = dict(os.environ)
    empty = ctx.tmp / f"ps-path-{TOKEN}"
    empty.mkdir(exist_ok=True)
    env.update({"PATH": str(empty), "FAKE_LOG": str(log), "USERNAME": FAKE_USER, "USERDOMAIN": FAKE_DOMAIN,
                "FAKE_EXISTING": json.dumps(existing) if existing else ""})
    if not existing:
        env.pop("FAKE_EXISTING")
    return env


def run_ps(exe, script, args, env, timeout=TIMEOUT):
    cmd = [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script), *args]
    try:
        return subprocess.run(cmd, env=env, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise Fail(f"PowerShell timed out after {timeout} s")


def ps_inspect(ctx, name):
    def go():
        need_ps(ctx)
        path = rendered(ctx, name)[1]
        d = ctx.dir("inspect-")
        script, out = d / "inspect.ps1", d / "out.json"
        script.write_text(PS_INSPECT, encoding="utf-8")
        r = run_ps(ctx.ps_parse, script, [str(path), str(out)], dict(os.environ))
        if r.returncode or not out.is_file():
            raise Fail(f"the parser run failed: {r.stderr.decode('utf-8', 'replace').strip()[:300]}")
        return json.loads(out.read_text(encoding="utf-8-sig"))
    return ctx.once(("inspect", name), go)


def ps_block_run(ctx, name, existing=None):
    """Run the rendered clauth-daemon statements against the fakes; return the list of logged calls."""
    need_ps(ctx)
    info = ps_inspect(ctx, name)
    if not info["block"]:
        raise Fail("the rendered .ps1 has no top-level statement naming `clauth daemon` or `clauth-daemon`")
    d = ctx.dir("psrun-")
    script, log = d / "block.ps1", d / "calls.log"
    # The render keeps the template's CRLF; a `\r` left before a newline breaks a backtick continuation.
    script.write_text((PS_FAKES + "\n" + info["block"] + "\n").replace("\r\n", "\n"), encoding="utf-8-sig", newline="\n")
    log.write_text("", encoding="utf-8")
    r = run_ps(ctx.ps_parse, script, [], ps_env(ctx, log, existing))
    err = r.stderr.decode("utf-8", "replace").strip()
    if r.returncode:
        raise Fail(f"the statements failed under fakes (exit {r.returncode}): {err[:400]}")
    calls = [json.loads(ln) for ln in log.read_text(encoding="utf-8-sig").splitlines() if ln.strip()]
    failed = [c["data"] for c in calls if c["cmd"] == "StepFailed"]
    if failed:
        raise Fail(f"a step failed under fakes: {failed}")
    return calls


def ours(calls, cmd):
    return [i for i, c in enumerate(calls) if c["cmd"] == cmd and c["data"].get("TaskName") == "clauth-daemon"]


def first_registration(ctx, name):
    def go():
        calls = ps_block_run(ctx, name)
        reg = ours(calls, "Register-ScheduledTask")
        if len(reg) != 1:
            raise Fail(f"want one Register-ScheduledTask clauth-daemon, got {len(reg)}; calls: {[c['cmd'] for c in calls]}")
        return calls, reg[0]
    return ctx.once(("first", name), go)


def task_action(ctx, name):
    calls, i = first_registration(ctx, name)
    acts = calls[i]["data"]["Actions"]
    if calls[i]["data"]["Xml"] or len(acts) != 1:
        raise Fail(f"want exactly one action passed as -Action / -InputObject, got {acts} (xml={calls[i]['data']['Xml']})")
    return acts[0]


def windows_on_checks(ctx, name):
    def task():
        calls, i = first_registration(ctx, name)
        data, errs = calls[i]["data"], []
        a = task_action(ctx, name)
        exe, args = a["Execute"], a["Arguments"]
        if not re.search(r"(?i)\\System32\\WindowsPowerShell\\v1\.0\\powershell\.exe$", exe):
            errs.append(f"the action runs {exe!r} (want WinPS 5.1 by its System32 path: a task looks a bare exe "
                        "up on the Machine PATH only)")
        if not re.search(r"(?i)(?:^|\s)-w\w*\s+['\"]?hidden\b", args):
            errs.append(f"the action's PowerShell is not hidden: {args!r}")
        if not DAEMON_RE.search(args):
            errs.append(f"the action does not run `clauth daemon`: {args!r}")
        if re.search(r"(?i)conhost|--headless|--replace", exe + " " + args):
            errs.append(f"the action uses conhost/--headless/--replace: {exe} {args}")
        trig = data["Triggers"]
        if not any(t["AtLogOn"] and t["User"] in (FAKE_USER, f"{FAKE_DOMAIN}\\{FAKE_USER}") for t in trig):
            errs.append(f"no logon trigger for the current user: {trig}")
        if data["ExecutionTimeLimit"] not in ("TS:0", "PT0S", "0", "00:00:00"):
            errs.append(f"execution time limit {data['ExecutionTimeLimit']!r} (want none: zero)")
        starts = ours(calls, "Start-ScheduledTask")
        if not [s for s in starts if s > i]:
            errs.append("not started after registering")
        banned = ps_inspect(ctx, name)["banned"]
        if banned:
            errs.append(f"the statements use {banned}")
        return "; ".join(errs) or None

    def restart():
        need_ps(ctx)
        args = task_action(ctx, name)["Arguments"]
        m = re.search(r"(?is)(?:^|\s)-(?:c|command)\s+(.*)$", args)
        enc = re.search(r"(?i)(?:^|\s)-(?:e|ec|encodedcommand)\s+(\S+)", args)
        if m:
            cmd = m.group(1)
        elif enc:
            import base64
            cmd = base64.b64decode(enc.group(1)).decode("utf-16-le")
        else:
            return f"cannot read the action's command (-Command / -EncodedCommand): {args!r}"
        d = ctx.dir("loop-")
        script, log = d / "loop.ps1", d / "events.log"
        script.write_text(PS_LOOP + "\n" + cmd + "\n", encoding="utf-8-sig", newline="\n")
        log.write_text("", encoding="utf-8")
        r = run_ps(ctx.ps_run, script, [], ps_env(ctx, log), timeout=60)
        ev = log.read_text(encoding="utf-8-sig").splitlines()
        if r.returncode:
            return f"the action's command failed (exit {r.returncode}): {r.stderr.decode('utf-8', 'replace').strip()[:300]}"
        if any(e.startswith("other ") for e in ev):
            return f"the action's command ran something else: {[e for e in ev if e.startswith('other ')]}"
        # any other clauth arguments (--replace among them) are an `other` event above
        runs = [i for i, e in enumerate(ev) if e == "clauth daemon"]
        if len(runs) < 2:
            return f"the daemon is not run again after it exits: events {ev}"
        gap = sum(float(e.split()[1]) for e in ev[runs[0]:runs[1]] if e.startswith("sleep "))
        if gap > MAX_LOOP_GAP_S:
            return f"{gap:g} s between an exit and the next run (want about a minute, at most {MAX_LOOP_GAP_S} s)"
        return None

    def unchanged():
        calls = ps_block_run(ctx, name, existing=task_action(ctx, name))
        bad = [calls[i]["cmd"] for cmd in ("Register-ScheduledTask", "Unregister-ScheduledTask", "Start-ScheduledTask",
                                           "Stop-ScheduledTask") for i in ours(calls, cmd)]
        bad += [c["cmd"] for c in calls if c["cmd"] == "schtasks"]
        return f"the task with the same action was touched: {bad}" if bad else None

    def changed(field, stale):
        def f():
            a = dict(task_action(ctx, name))
            if stale(a[field]) == a[field]:
                return f"cannot make a stale {field} from {a[field]!r}"
            a[field] = stale(a[field])
            return reregistered(ps_block_run(ctx, name, existing=a))
        return f

    def reregistered(calls):
        reg = ours(calls, "Register-ScheduledTask")
        if len(reg) != 1:
            return f"want one Register-ScheduledTask clauth-daemon, got {len(reg)}"
        if calls[reg[0]]["data"]["Actions"] != [task_action(ctx, name)]:
            return f"re-registered with {calls[reg[0]]['data']['Actions']} (want the first run's action)"
        if not [s for s in ours(calls, "Start-ScheduledTask") if s > reg[0]]:
            return "not started after re-registering"
        return None

    p = f"R1.{name}"
    return [
        (f"{p}.task", "task clauth-daemon: logon trigger for the user, hidden Windows PowerShell by its System32 path running `clauth daemon` (no conhost "
                      "--headless), no execution time limit, started after registering", task),
        (f"{p}.restart", f"the action's command runs `clauth daemon` (and nothing else), again within "
                                f"{MAX_LOOP_GAP_S} s of each exit", restart),
        (f"{p}.unchanged", "a task with the same action: not registered or started again", unchanged),
        (f"{p}.changed", "a task with other arguments: registered again, then started",
         changed("Arguments", lambda v: v + " -stale")),
        (f"{p}.changed-exe", "a task with the same arguments but another executable: registered again, then started",
         changed("Execute", lambda v: "cmd.exe" if v.lower() == "powershell.exe" else "powershell.exe")),
    ]


def windows_off_check(ctx, name):
    def f():
        info = ps_inspect(ctx, name)
        errs = []
        if info["hits"]:
            errs.append(f"code naming clauth-daemon: {info['hits']}")
        if info["block"]:
            errs.append(f"statements naming the clauth daemon: {info['block'][:200]!r}")
        return "; ".join(errs) or None
    return (f"R5.{name}", "no clauth-daemon task set-up in the rendered .ps1", f)


def windows_kill_check(ctx, name):
    """The clauth statements, on a first run and over a task with another action, stop only their own task."""
    def f():
        a = dict(task_action(ctx, name))
        a["Arguments"] += " -stale"
        runs = {"first run": first_registration(ctx, name)[0], "over a changed task": ps_block_run(ctx, name, existing=a)}
        bad = [f"{w}: {c['cmd']} {c['data']}" for w, calls in runs.items() for c in calls
               if c["cmd"] in KILLERS
               or (c["cmd"] == "Stop-ScheduledTask" and c["data"].get("TaskName") != "clauth-daemon")]
        return f"stops what it did not start: {bad}" if bad else None
    return (f"R6.no-kill-call.{name}", "the clauth-daemon statements call no Stop-Process / taskkill; the only stop "
                                      "is Stop-ScheduledTask clauth-daemon", f)


# --- every render ---------------------------------------------------------------------------

def no_replace_check(ctx, name):
    def f():
        bad = [ln.strip() for ln in code_lines(rendered(ctx, name)[1]) if DAEMON_RE.search(ln) and "--replace" in ln]
        return f"`clauth daemon --replace`: {bad}" if bad else None
    return (f"R6.{name}", "no `clauth daemon --replace` in the rendered script", f)


def no_kill_check(ctx, name):
    """No kill-family command from the first to the last code line naming clauth (a pid can come from a line above)."""
    def f():
        lines = code_lines(rendered(ctx, name)[1])
        idx = [i for i, ln in enumerate(lines) if "clauth" in ln.lower()]
        bad = [ln.strip() for ln in lines[idx[0]:idx[-1] + 1] if KILL_RE.search(ln)] if idx else []
        return f"stops a process by name or pid: {bad}" if bad else None
    return (f"R6.no-kill.{name}", "no kill/pkill/killall/taskkill/Stop-Process in the rendered clauth lines", f)


def syntax_check(ctx, name):
    def f():
        kind, path = rendered(ctx, name)
        if kind == "sh":
            r = subprocess.run([ctx.sh, "-n", str(path)], capture_output=True, timeout=60)
            return f"sh -n: {r.stderr.decode('utf-8', 'replace').strip()[:300]}" if r.returncode else None
        errs = ps_inspect(ctx, name)["errors"]
        return f"parse errors ({Path(ctx.ps_parse).name}): {errs[:5]}" if errs else None
    kind = "ps1" if COMBOS[name][0] == "windows" else "sh"
    return (f"R7.{name}", "the rendered script " + ("passes sh -n" if kind == "sh" else "parses without errors"), f)


def real_paths():
    out = {}
    for rel in FILES:
        p = REAL_HOME / rel
        out[rel] = p.stat().st_mtime if p.exists() else None
    return out


def main():
    chez = shutil.which("chezmoi")
    sh, sysdirs = find_sh()
    missing = [n for n, p in (("chezmoi", chez), ("sh", sh)) if not p]
    if missing:
        print(f"CANNOT RUN: missing tool(s): {', '.join(missing)}")
        return 2
    ps_parse, ps_run = find_powershell()
    before = real_paths()
    tmp = tempfile.mkdtemp(prefix="clauth-daemon-test-")
    try:
        ctx = Ctx(chez, sh, sysdirs, ps_parse, ps_run, tmp)
        ctx.fakes = make_fakes(ctx)
        with ThreadPoolExecutor(max_workers=len(COMBOS)) as pool:
            futs = {n: pool.submit(render, ctx, n) for n in COMBOS}
            for n, fu in futs.items():
                try:
                    ctx.renders[n] = fu.result()
                except Fail as e:
                    ctx.renders[n] = str(e)

        checks = windows_on_checks(ctx, "windows.on") + [windows_off_check(ctx, "windows.off")]
        checks += linux_on_checks(ctx, "linux-amd64.on")
        checks += [unix_absent_check(ctx, "linux-arm64.on", "R3"), unix_absent_check(ctx, "linux-amd64.off", "R5")]
        checks += darwin_on_checks(ctx, "darwin.on") + [unix_absent_check(ctx, "darwin.off", "R5")]
        checks += [windows_kill_check(ctx, "windows.on"), kill_check(ctx, "linux-amd64.on"), kill_check(ctx, "darwin.on")]
        checks += [no_replace_check(ctx, n) for n in COMBOS] + [no_kill_check(ctx, n) for n in COMBOS]
        checks += [syntax_check(ctx, n) for n in COMBOS]
        checks += service_retry_checks(ctx)

        def run_one(check):
            try:
                return check[2]()
            except Missing as e:
                return Missing(str(e))
            except Fail as e:
                return str(e)

        with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 2) * 2)) as pool:
            results = list(pool.map(run_one, checks))
        after = real_paths()
        checks.append(("HOME.real-untouched", "the real home's service files (" + ", ".join(FILES) + ") are untouched",
                       None))
        results.append(None if after == before else f"changed under the real home: {before} -> {after}")

        failed = skipped = 0
        for (name, desc, _), err in zip(checks, results):
            if isinstance(err, Missing):
                skipped += 1
                print(f"SKIP {name} {desc}: {err}")
            elif err:
                failed += 1
                print(f"FAIL {name} {desc}: {err}")
            else:
                print(f"PASS {name} {desc}")
        run = len(checks) - skipped
        print(f"{run - failed}/{run} passed" + (f", {skipped} skipped" if skipped else ""))
        return 1 if failed else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
