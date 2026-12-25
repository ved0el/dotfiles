#!/usr/bin/env python3
"""Behaviour test for part 2's git-orphans reaper (dot_config/powershell/git-orphans.ps1).

One pass of the script stops the git.exe processes that never ran: no CPU time, every thread
suspended, older than a minute, and a parent that is gone (its pid free, or reused by a process that
started later). This runs one pass with Get-Process, Get-CimInstance and Stop-Process replaced by
fakes, under Windows PowerShell 5.1 (what the task runs) where it exists, else pwsh, and checks
which fake processes it tried to stop.

    python -I tests/test_git_orphans.py

Exit 0 = every check passed, 1 = a check failed, 2 = it cannot run (no PowerShell).
Standard library only.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "dot_config" / "powershell" / "git-orphans.ps1"

# Fake process id -> (what it is, whether the pass must stop it). The harness builds them.
CASES = {
    101: ("never ran, parent pid free", True),
    102: ("never ran, parent alive and older", False),
    103: ("never ran, parent pid reused by a newer process", True),
    104: ("a thread is running", False),
    105: ("a thread waits, not suspended", False),
    106: ("one of two threads is not suspended", False),
    107: ("it used CPU time", False),
    108: ("younger than a minute", False),
    109: ("its parent cannot be read", False),
    110: ("missing from the CIM list (exited meanwhile)", False),
    111: ("it cannot be read itself", False),
    112: ("never ran, its stop fails (exited meanwhile)", True),
    113: ("never ran, parent gone, not git", False),
}

HARNESS = r"""
param([string]$Script)
$old = (Get-Date).AddMinutes(-10)
function T([string]$State, [string]$Reason) { [pscustomobject]@{ ThreadState = $State; WaitReason = $Reason } }
function P([int]$Id, [string]$Name = 'git', [timespan]$Cpu = [timespan]::Zero, [datetime]$Start = $old,
           [object[]]$Threads = @((T 'Wait' 'Suspended')), [switch]$Unreadable) {
  $p = [pscustomobject]@{ Id = $Id; ProcessName = $Name; TotalProcessorTime = $Cpu; StartTime = $Start; Threads = $Threads }
  if ($Unreadable) { $p | Add-Member -Force -MemberType ScriptProperty -Name StartTime -Value { throw 'Access is denied' } }
  $p
}
$global:fakeProcs = @(
  (P 101), (P 102), (P 103),
  (P 104 -Threads @((T 'Running' ''))),
  (P 105 -Threads @((T 'Wait' 'UserRequest'))),
  (P 106 -Threads @((T 'Wait' 'Suspended'), (T 'Wait' 'Executive'))),
  (P 107 -Cpu ([timespan]::FromMilliseconds(15))),
  (P 108 -Start (Get-Date).AddSeconds(-5)),
  (P 109), (P 110), (P 111 -Unreadable), (P 112), (P 113 -Name 'node'),
  (P 902 -Name 'claude' -Start $old.AddMinutes(-1)),
  (P 903 -Name 'svchost' -Start $old.AddMinutes(1)),
  (P 909 -Name 'elevated' -Unreadable)
)
# pid -> parent pid; 901 is not running. 110 is missing on purpose.
$global:fakeParents = @{ 101 = 901; 102 = 902; 103 = 903; 104 = 901; 105 = 901; 106 = 901; 107 = 901
                         108 = 901; 109 = 909; 111 = 901; 112 = 901; 113 = 901 }
$global:stopped = [Collections.Generic.List[int]]::new()
function Get-Process { $global:fakeProcs }
function Get-CimInstance {
  [CmdletBinding()] param([Parameter(Position = 0)] $ClassName, $Filter, $Property)
  foreach ($k in $global:fakeParents.Keys) { [pscustomobject]@{ ProcessId = $k; ParentProcessId = $global:fakeParents[$k] } }
}
function Stop-Process {
  [CmdletBinding()] param([int]$Id, [switch]$Force)
  $global:stopped.Add($Id)
  if ($Id -eq 112) { throw "Cannot find a process with the process identifier $Id." }
}
& $Script
'STOPPED ' + (($global:stopped | Sort-Object) -join ',')
"""


def find_powershell():
    """Windows PowerShell 5.1 by its System32 path (what the task runs), else pwsh; None if neither."""
    winps = Path(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    return str(winps) if winps.is_file() else shutil.which("pwsh")


def main():
    ps = find_powershell()
    if not ps:
        print("CANNOT RUN: neither Windows PowerShell 5.1 nor pwsh found")
        return 2
    with tempfile.TemporaryDirectory(prefix="git-orphans-test-") as tmp:
        harness = Path(tmp, "harness.ps1")
        harness.write_text(HARNESS, encoding="utf-8")
        cmd = [ps, "-NoLogo", "-NoProfile"] + (["-ExecutionPolicy", "Bypass"] if os.name == "nt" else [])
        try:
            r = subprocess.run(cmd + ["-File", str(harness), "-Script", str(SCRIPT)],
                               capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            print("FAIL run: timed out")
            return 1
    line = next((ln for ln in r.stdout.splitlines() if ln.startswith("STOPPED")), None)
    failed = 0
    if r.returncode != 0 or r.stderr.strip() or line is None:
        print(f"FAIL run: exit {r.returncode}, stderr {r.stderr.strip()!r}, stdout {r.stdout.strip()!r}")
        failed += 1
    got = {int(x) for x in (line or "STOPPED").split()[1:2] for x in x.split(",") if x}
    for pid, (desc, want) in CASES.items():
        ok = (pid in got) == want
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'} {pid} {desc}: {'stopped' if pid in got else 'left alone'}")
    extra = got - CASES.keys()
    if extra:
        failed += 1
        print(f"FAIL stopped a process that is not a git case: {sorted(extra)}")
    print(f"{'ok' if not failed else f'{failed} failed'} ({Path(ps).name})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
