# One pass of part 2's `git-orphans` task (Windows): stops the git.exe processes that never ran.
# A caller that kills git on a timeout (Claude Code's probes, agentmemory, Ovis) can hit the process
# in front of the real git (scoop's shim, Git for Windows' launcher) while it is still creating the
# next one, which then waits suspended for good and keeps a conhost alive. git on PATH is the real
# git.exe (run_after_15), so these come from callers started before that change.
# Windows PowerShell 5.1 runs it (the task starts it by its System32 path): keep it ASCII.
$cut = (Get-Date).AddSeconds(-60)
$all = @{}
foreach ($p in Get-Process) { $all[$p.Id] = $p }
$parent = @{}
foreach ($w in Get-CimInstance Win32_Process -Filter "Name='git.exe'" -Property ProcessId, ParentProcessId) {
  $parent[[int]$w.ProcessId] = [int]$w.ParentProcessId
}
foreach ($p in @($all.Values | Where-Object { $_.ProcessName -eq 'git' })) {
  try {
    # Never ran: older than a minute, no CPU time, every thread still suspended. A process this account
    # may not open (another account, elevated) reads $null here, not an error: it is left alone.
    $start = $p.StartTime
    if ($null -eq $start -or $start -gt $cut -or $p.TotalProcessorTime.Ticks -ne 0 -or -not $parent.ContainsKey($p.Id)) { continue }
    if (@($p.Threads | Where-Object { $_.ThreadState -ne 'Wait' -or $_.WaitReason -ne 'Suspended' }).Count) { continue }
    # Parent gone: its pid is free, or reused by a process that started after this git. A parent whose
    # start time can't be read counts as alive.
    $q = $all[$parent[$p.Id]]
    if ($q -and -not ($q.StartTime -gt $start)) { continue }
    Stop-Process -Id $p.Id -Force -ErrorAction Stop
  } catch { }  # exited meanwhile: leave it
}
