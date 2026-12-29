# Keeps CLAUDE_CODE_GIT_BASH_PATH and git on PATH (end of file) on scoop's CURRENT git. run_after_
# (every `chezmoi apply`), not part of run_onchange_10: under no_junction (ssh_server profile) the
# path is versioned, so each `scoop update git` moves git to a new dir; the old one stays until
# `scoop cleanup`, after which Claude Code falls back to WSL's bash.exe.
# Claude Code runs its shell tool in Git Bash, found from git.exe's location - scoop's git.exe is
# a shim in <scoop>\shims, so that lookup misses bash. Point it there when unset, or when it
# still points into scoop's git at another path (the old `current` junction — unreachable over
# SSH — or a previous version); a path outside scoop is the user's and stays.
# A git from elsewhere (Git for Windows, a CI runner) has no scoop prefix ('' — and both
# Join-Path and Test-Path throw on ''): skip, Claude Code finds that git's bash itself.

# Same WinPS 5.1 PSModulePath reset as run_onchange_10 (pwsh 7's module dirs break 5.1 cmdlets).
$env:PSModulePath = @(
  (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'WindowsPowerShell\Modules')
  [Environment]::GetEnvironmentVariable('PSModulePath', 'Machine')
) -join ';'

# Separate process: part 1's SCOOP / PATH edits are only in User env on a fresh box.
$ScoopDir = [Environment]::GetEnvironmentVariable('SCOOP', 'User')
if (-not $ScoopDir) { exit 0 }
$env:Path = "$(Join-Path $ScoopDir 'shims');$env:Path"
if (-not (Get-Command scoop -ErrorAction SilentlyContinue)) { exit 0 }

$gitPrefix = "$(scoop prefix git 6>$null)"
$gitBash = if ($gitPrefix) { Join-Path $gitPrefix 'bin\bash.exe' }
$curBash = [Environment]::GetEnvironmentVariable('CLAUDE_CODE_GIT_BASH_PATH', 'User')
if ($gitBash -and (Test-Path $gitBash) -and (-not $curBash -or ($curBash -like "$ScoopDir\apps\git\*" -and $curBash -ne $gitBash))) {
  [Environment]::SetEnvironmentVariable('CLAUDE_CODE_GIT_BASH_PATH', $gitBash, 'User')
  Write-Host "[git-bash] CLAUDE_CODE_GIT_BASH_PATH -> $gitBash (restart Claude Code)"
}

# yazi detects file types with `file`, which Windows lacks: use git's, at its current versioned path.
$fileExe = if ($gitPrefix) { Join-Path $gitPrefix 'usr\bin\file.exe' }
if ($fileExe -and (Test-Path $fileExe)) { [Environment]::SetEnvironmentVariable('YAZI_FILE_ONE', $fileExe, 'User') }

# git on PATH = the real git.exe (Git for Windows' git-core dir), not the shim -> cmd\git.exe launcher
# -> git.exe chain: a caller that kills git on a timeout (Claude Code's probes, agentmemory, Ovis) can
# hit the shim or the launcher while it is still creating the next process, which then waits suspended
# for good (part 2's git-orphans task stops those). The dir goes right before scoop's shims, so the
# entries in front of the shims keep winning over the DLLs it also holds, and it replaces its own entry
# from an older version.
$gitExe = if ($gitPrefix) { Join-Path $gitPrefix 'cmd\git.exe' }
if ($gitExe -and (Test-Path $gitExe)) {
  $gitCore = "$(& $gitExe --exec-path 2>$null)".Replace('/', '\')
  if ($gitCore -and (Test-Path (Join-Path $gitCore 'git.exe'))) {
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    $dirs = [Collections.Generic.List[string]]::new()
    foreach ($d in $userPath -split ';') {
      if ($d -and $d.TrimEnd('\') -ne $gitCore -and $d -notlike "$ScoopDir\apps\git\*\libexec\git-core") { $dirs.Add($d) }
    }
    $shims = Join-Path $ScoopDir 'shims'
    $dirs.Insert([Math]::Max(0, $dirs.FindIndex([Predicate[string]] { param($d) $d.TrimEnd('\') -eq $shims })), $gitCore)
    if (($dirs -join ';') -ne $userPath) {
      [Environment]::SetEnvironmentVariable('Path', ($dirs -join ';'), 'User')
      Write-Host "[git] PATH -> $gitCore (restart terminals, Claude Code and Ovis)"
    }
  }
}
