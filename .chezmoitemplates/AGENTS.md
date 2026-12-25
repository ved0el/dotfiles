# AGENTS.md — Windows bootstrap (`run_*.ps1.tmpl` + `.chezmoitemplates/bootstrap-steps.ps1`)

Read before editing a `.ps1` bootstrap or any Windows setup step. The fail-the-script rule and the
pointers (PowerShell profile, WM) are in the root `AGENTS.md`; the "why" is in the commits
(`git log -S`).

- Mechanics of that rule: `Invoke-Step` (`bootstrap-steps.ps1`) runs a step under `Continue` and
  counts a throw or non-zero exit; `Complete-Bootstrap` exits 1 if any failed. `install.ps1` (README's one-liner)
  uses `--keep-going` so a failed part 1 doesn't skip part 2; part 2 stops when part 1 left no mise.
- **Stage 1** (fresh box, `SCOOP` not yet in chezmoi's env — `bootstrap-ready`): part 1 runs
  preflight → env/roots → scoop → git → pwsh → VC++, then `Complete-Bootstrap` + the "open a new
  PowerShell 7, `chezmoi apply`" message and `exit 0`. A new step that the next apply doesn't need
  goes AFTER that gate.
- **Preflight, before changing anything** (part 1): exit on an elevated terminal (scoop's
  installer `break`s out mid-way; `$env:CI` is exempt, as in scoop's own check) and, when pwsh is
  missing, on a winget that isn't ready (new account) — NO scoop-pwsh fallback; the user updates
  App Installer and re-runs.
- Part 1 also sets: CurrentUser `RemoteSigned` for WinPS 5.1 (default Restricted blocks its
  profile + scoop shims) only if unset; `CLAUDE_CODE_GIT_BASH_PATH` → scoop's versioned `bash.exe`
  (Claude can't derive it from the `git.exe` shim) if unset or still pointing into scoop's git
  elsewhere (the old `current` junction fails over SSH) — in `run_after_15-git-bash-path.ps1`
  (every apply: under `no_junction` each `scoop update git` moves git to a new versioned dir; the old one
  stays until `scoop cleanup`), which also keeps
  git's `git-core` dir on the User PATH (root `AGENTS.md` -> Windows). `bootstrap-steps.ps1`'s `Set-GitHubToken`
  exports a logged-in gh's token (gh = a mise tool) as `GITHUB_TOKEN` for mise's API calls;
  part 1 calls it again right before `mise install`, once mise's shims are on PATH, and removes it from its own environment right after, so no vendor installer sees it.
- **`SCOOP` / `MISE_DATA_DIR` are User scope, set BEFORE installing** (the installers read them;
  default `~/.local/share/{scoop,mise}`); their shims go on User PATH. An existing root elsewhere
  is kept with a warning — never moved (scoop's shims/junctions hold absolute paths). A root OUTSIDE the user
  profile (another drive inherits "Authenticated Users: Modify") gets `Protect-Root` (part 1, via `Invoke-Step`):
  `icacls /inheritance:r`, full control for SYSTEM, Administrators and the user, `(OI)(CI)RX` for
  `*S-1-5-32-545` and `*S-1-5-11`, skipped once the ACL is protected. **NEVER add `/T`**, nor run
  it by hand with `/T`: `(OI)(CI)` grants don't apply to files, so every file is left with an empty
  DACL and nothing under the root runs (git, mise, python). Without `/T` Windows propagates the
  root's ACL to every child itself. Repair: `icacls "<root>\*" /reset /T /C /Q`. Part 2 is a
  separate process: it reloads both from User env. `MISE_DATA_DIR` is NOT a NEVER var.
- **scoop `no_junction`** — `ssh_server` profile only (its one-time `scoop reset *` fails while an app runs, so clients skip it); set before any install; a junction-era install is `scoop reset *` once:
  sshd runs with RedirectionGuard, which won't follow a non-admin junction, so a shim through
  `apps\<app>\current` fails over SSH (Scoop#6594). So paths are versioned: never hardcode
  `apps\<app>\current` (use `scoop prefix <app>`). An app's `persist` junctions aren't covered.
- **Windows Terminal is not managed.** A font a config names must be one
  the bootstrap installs — check the FAMILY NAME the package registers (its manifest's `-Filter`,
  then the .ttf's name table), not just the files it ships: the bootstrap's `JetBrainsMono-NF-Mono`
  registers only `JetBrainsMono[NL] Nerd Font Mono` (short `… NFM`), so the terminal's face is
  `JetBrainsMono Nerd Font Mono`; `-NF` would register `… Nerd Font`.
- WinPS 5.1 is an OS component — never "remove" it; pwsh's profile only aliases `powershell` → `pwsh`.
- scoop is per-user and never elevated. **pwsh 7 comes from winget: one install, only if missing.**
  - `ssh_server`: the MSI (`--installer-type wix --scope machine`, one UAC prompt) at the FIXED
    `$env:ProgramFiles\PowerShell\7`, on the Machine PATH — sshd needs it, and Task Scheduler looks a
    task's bare exe up on the Machine PATH only (hc-server, autologon-lock). NOT winget's default MSIX,
    whose `WindowsApps\Microsoft.PowerShell_<version>_…` dir moves on every update. `--custom
    'USE_MU=1 ENABLE_MU=1'` opts it into Microsoft Update (patches via Windows Update; a new 7.x line =
    the user's, README: the GitHub MSI if the release ships one, else stay on the LTS line). Guarded on
    that path (an MSIX pwsh doesn't count); success = the file exists.
  - Every other box: winget's default MSIX (`--installer-type msix`, the newest line, `winget upgrade`).
    Guarded on `Get-Command pwsh` (any pwsh counts: a box with the MSI keeps it until the user switches,
    README); success = `Get-AppxPackage Microsoft.PowerShell`. Its alias is on the User PATH, so a task
    there runs WinPS 5.1 by its System32 path, never a bare exe (part 2's `clauth-daemon`, `git-orphans`).
  - Both side by side share the winget id (`winget upgrade` updates only one): reported, never removed
    by the bootstrap (it usually runs from one of them). Flags also
    `--silent --accept-package-agreements --accept-source-agreements --disable-interactivity`.
- Every `.ps1` bootstrap **resets `PSModulePath` to 5.1's own list first** — inherited from pwsh
  7, 5.1 autoloads pwsh's modules and dies (only when pwsh's `$PSHOME` is readable, e.g. CI).
- A module the pwsh profile needs comes **from scoop** (PSFzf = extras `psfzf`): scoop's
  `<scoop>\modules` is on the USER PSModulePath, seen by both 5.1 and 7. NEVER `Install-Module`/
  `Install-PSResource` from the 5.1 bootstrap — 5.1 and 7 don't see each other's CurrentUser modules.
- WinPS 5.1 strips `"` from native args — escape JSON as `\"` (see the codegraph MCP add).
- `Add-Content` writes no newline BEFORE its value: append to a file the user edits (`$PROFILE`,
  git's ignore) with part 1's `Add-Line`, which first ends a last line that has none. The `$PROFILE`
  wiring also splits a line an older run glued on, rewriting the file as Latin-1 (byte for byte).
- Under `$ErrorActionPreference = 'Stop'`, 5.1 turns a native command's REDIRECTED stderr
  (`2>$null`, `*>`) into a terminating error. Probe native exit codes inside
  `& { $ErrorActionPreference = 'Continue'; <cmd> 2>&1 | Out-Null; $LASTEXITCODE -eq 0 }`.
- `powershell.exe` "not recognized" = `System32\WindowsPowerShell\v1.0` fell off PATH; add it to
  the User PATH by hand (not a bootstrap step).
