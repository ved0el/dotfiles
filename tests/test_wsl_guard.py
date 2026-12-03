#!/usr/bin/env python3
"""Behaviour test for the WSL guard (dot_claude/hooks/wsl-guard.ps1) and its wiring.

The guard is a Windows-only PreToolUse hook: it denies a wsl call that hands a `$` to the distro's
default shell (no -e/--exec) and stays silent on everything else. This runs it with pwsh on sample
hook inputs, then checks per os in a chezmoi sandbox (temp folders only) that only Windows registers
it, for Bash and for PowerShell, behind an `if` that starts it only for a command beginning with wsl,
and that only Windows gets the script.

    python -I tests/test_wsl_guard.py

Exit 0 = every check passed, 1 = a check failed, 2 = it cannot run (pwsh or chezmoi missing).
Standard library only.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
GUARD = REPO / "dot_claude" / "hooks" / "wsl-guard.ps1"
IFS = {"Bash(wsl*)", "PowerShell(wsl*)"}
# The default shell would expand these `$` before the inner shell sees them.
DENY = [
    ("Bash", "wsl.exe -d box -- sh -c 'for f in ~/in/*; do wc -l \"$f\"; done'"),
    ("Bash", "wsl -d box sh -c 'echo $HOME'"),
    ("Bash", "cd /tmp && wsl.exe -d box -u root -- echo $PATH"),
    ("Bash", '"C:/Windows/System32/wsl.exe" -d box -- echo $SHELL'),
    ("PowerShell", "wsl -d box --cd ~ -- sh -c 'echo $x'"),
    ("PowerShell", "& wsl.exe --distribution box bash -lc 'ls $dir'"),
    ("Bash", "MSYS_NO_PATHCONV=1 wsl.exe -d box -- sh -c 'echo $x'"),
]
# --exec, no `$` in the command, a `$` only in an option value, a management call (no shell), or no wsl call.
ALLOW = [
    ("Bash", "wsl.exe -d box --exec sh -c 'for f in ~/in/*; do wc -l \"$f\"; done'"),
    ("Bash", "wsl -d box -e sh -c 'echo $HOME'"),
    ("Bash", "wsl.exe -d box --exec sh /mnt/c/tmp/check.sh"),
    ("Bash", "wsl -d box -- sh /mnt/c/tmp/check.sh"),
    ("Bash", "wsl -l -q"),
    ("Bash", 'wsl.exe --terminate "$d"'),
    ("PowerShell", "wsl -d $distro -- ls /tmp"),
    ("Bash", "wslpath -w /tmp; echo $HOME"),
    ("Bash", "echo wsl $HOME"),
]


class Fail(Exception):
    pass


def run_guard(pwsh, stdin):
    try:
        r = subprocess.run([pwsh, "-NoLogo", "-NoProfile", "-File", str(GUARD)], input=stdin.encode("utf-8"),
                           capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise Fail("the guard timed out")
    return r.returncode, r.stdout.decode("utf-8", "replace").strip(), r.stderr.decode("utf-8", "replace").strip()


def guard_check(pwsh, tool, command, want_deny):
    def f():
        rc, out, err = run_guard(pwsh, json.dumps({"tool_name": tool, "tool_input": {"command": command}}))
        if rc != 0:
            return f"exit {rc} (a hook must exit 0): {err[-200:]!r}"
        if not want_deny:
            return f"wrote {out[:200]!r} (want nothing)" if out else None
        try:
            hso = json.loads(out)["hookSpecificOutput"]
        except (ValueError, KeyError, TypeError):
            return f"no deny decision on stdout: {out[:200]!r}"
        if hso.get("permissionDecision") != "deny" or "--exec" not in str(hso.get("permissionDecisionReason")):
            return f"want a deny whose reason names --exec, got {hso!r}"
        return None
    return f


def chezmoi(chez, tmp, o, *args, stdin=b""):
    d = Path(tempfile.mkdtemp(prefix=f"chezmoi-{o}-", dir=tmp))
    (d / "chezmoi.toml").write_text("", encoding="utf-8")
    t = d.as_posix()
    cmd = [chez, "--config", f"{t}/chezmoi.toml", "--persistent-state", f"{t}/state.boltdb", "--cache", f"{t}/cache",
           "--source", REPO.as_posix(), "--destination", f"{t}/dest",
           "--override-data", json.dumps({"chezmoi": {"os": o}}), *args]
    try:
        r = subprocess.run(cmd, input=stdin, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise Fail(f"chezmoi {args[0]} (os={o}) timed out")
    if r.returncode:
        raise Fail(f"chezmoi {args[0]} (os={o}) failed: {r.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return r.stdout.decode("utf-8", "replace")


def wiring_check(chez, tmp, o):
    def f():
        out = chezmoi(chez, tmp, o, "execute-template", stdin=b'{{ includeTemplate "claude-settings.json" . }}')
        try:
            pre = (json.loads(out).get("hooks") or {}).get("PreToolUse") or []
        except (ValueError, AttributeError):
            return f"rendered settings are not a JSON object: {out[:200]!r}"
        found = [(e.get("matcher"), h) for e in pre for h in (e.get("hooks") or []) if "wsl-guard" in str(h.get("command"))]
        if o != "windows":
            return f"registers the guard: {found}" if found else None
        errs = []
        if {h.get("if") for _, h in found} != IFS or len(found) != len(IFS):
            errs.append(f"want one guard hook per `if` in {sorted(IFS)}, got {[h.get('if') for _, h in found]}")
        for m, h in found:
            tool = str(h.get("if")).split("(")[0]
            if tool not in str(m).split("|"):
                errs.append(f"the {h.get('if')} hook sits under matcher {m!r}, which does not run for {tool}")
            if h.get("type") != "command" or not str(h.get("command")).startswith("pwsh ") \
                    or "/.claude/hooks/wsl-guard.ps1" not in str(h.get("command")):
                errs.append(f"{h!r} does not run ~/.claude/hooks/wsl-guard.ps1 with pwsh")
        listed = {p.strip() for p in chezmoi(chez, tmp, o, "managed", "--path-style", "relative").splitlines()}
        if ".claude/hooks/wsl-guard.ps1" not in listed:
            errs.append("chezmoi managed does not list .claude/hooks/wsl-guard.ps1")
        return "; ".join(errs) or None
    return f


def managed_check(chez, tmp, o):
    def f():
        listed = {p.strip() for p in chezmoi(chez, tmp, o, "managed", "--path-style", "relative").splitlines()}
        return "lists .claude/hooks/wsl-guard.ps1" if ".claude/hooks/wsl-guard.ps1" in listed else None
    return f


def main():
    pwsh, chez = shutil.which("pwsh"), shutil.which("chezmoi")
    missing = [n for n, p in (("pwsh", pwsh), ("chezmoi", chez)) if not p]
    if missing:
        print(f"CANNOT RUN: missing tool(s): {', '.join(missing)}")
        return 2
    tmp = tempfile.mkdtemp(prefix="wsl-guard-test-")
    try:
        checks = [(f"deny.{i}", f"{t}: {c}", guard_check(pwsh, t, c, True)) for i, (t, c) in enumerate(DENY, 1)]
        checks += [(f"allow.{i}", f"{t}: {c}", guard_check(pwsh, t, c, False)) for i, (t, c) in enumerate(ALLOW, 1)]
        checks.append(("allow.bad-input", "input that is not JSON: silent, exit 0",
                       lambda: (lambda rc, out, err: None if rc == 0 and not out else f"exit {rc}, wrote {out!r}")(
                           *run_guard(pwsh, "not json"))))
        checks.append(("wiring.windows", "Windows: a guard hook for Bash and for PowerShell, each behind its `if`, "
                       "running the script with pwsh; the script is managed", wiring_check(chez, tmp, "windows")))
        for o in ("linux", "darwin"):
            checks.append((f"wiring.{o}", f"{o}: no guard hook", wiring_check(chez, tmp, o)))
            checks.append((f"managed.{o}", f"{o}: the script is not managed", managed_check(chez, tmp, o)))

        def run_one(check):
            try:
                return check[2]()
            except Fail as e:
                return str(e)

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(run_one, checks))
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
