# AGENTS.md — dotfiles (chezmoi)

Personal dotfiles managed by [chezmoi](https://chezmoi.io); this source dir is applied to
`$HOME`. Repo: `ved0el/dotfiles`. Rules here are terse on purpose (this file loads into every
session); the measured "why" behind each one is in its commit — `git log -S '<keyword>'`.
Tool-specific rules live in the nested `AGENTS.md` beside the files.

## Commands
**Edit files HERE, never the `$HOME` target** — `apply` overwrites it (the hook enforces this).
`czra` captures a `$HOME` edit back, but not for `.tmpl`/`modify_` targets.

| alias | command | use |
|---|---|---|
| `cza` | `chezmoi apply` | source → `$HOME`; re-runs a bootstrap script whose rendered content changed (installs missing plugins, never updates) |
| `czd` / `czs` | `diff` / `status` | preview; `R` in status = a script will run |
| `czra` | `re-add` | capture a `$HOME` edit |
| `czi` | `init` | re-render `chezmoi.toml` (asks only new prompts; `czi --prompt` = all), then `cza` |
| `czu` | `update` | git pull + apply (installs what's missing; never updates plugins/skills — that's the user's, in Claude) |
| `cz`, `cze`, `czcd` | `chezmoi`, `edit`, `cd` | passthrough / `$EDITOR` / cd into repo |

Aliases: `dot_config/zsh/conf.d/70-aliases.zsh`, `dot_config/powershell/profile.ps1`.
Check before apply: `chezmoi execute-template '{{ .cli_tools }}|{{ .dev_runtimes }}|{{ .tiling }}|{{ .ssh_server }}'`,
`chezmoi cat-config`, `chezmoi apply -n -v` (script text shows in the diff — grep
`^diff --git a/.config/` for real file changes), `chezmoi managed` / `chezmoi ignored`.
Render one template: `chezmoi execute-template < <source-file>`.

## Layout
- `dot_X` → `~/.X`, `executable_` → +x, `private_` → 0600, `*.tmpl` → Go template,
  `.chezmoitemplates/` → shared templates for `includeTemplate` (never applied).
- **Non-`dot_` files (README.md, AGENTS.md) apply to `~/` unless listed in `.chezmoiignore`.**
- **Bootstrap = two `run_onchange_after_` scripts per OS family** (`.sh.tmpl` for brew/apt,
  `.ps1.tmpl` for scoop), run in name order after files apply, each re-running only when ITS
  rendered content changes:
  - `10-install-packages` — OS packages, mise, zsh plugins, git wiring, tiling, pwsh profile.
  - `20-install-claude` — Claude Code, marketplaces/plugins, standalone skills (`dev_runtimes`,
    see `dot_claude/AGENTS.md`), rtk hook, codegraph MCP.
  - Separate processes: part 2 re-adds `~/.local/bin` (+ scoop shims, `XDG_CONFIG_HOME` on
    Windows) to its own env.
  - `.chezmoiignore` ships one set per OS (`*-install-*.ps1` ignored on Unix, `.sh` on Windows);
    a `.sh` can't run on Windows, so it MUST be ignored, not rendered empty.
  - **Two stages on a fresh box** — gate `.chezmoitemplates/bootstrap-ready`, read from chezmoi's
    env at render time (Unix: `$SHELL` = zsh, + brew on PATH on macOS; Windows: `SCOOP` set). Until
    it holds, part 1 runs only its base steps (pkg manager, git/curl, zsh; Windows + pwsh, VC++),
    prints the manual step (chsh + re-login / a new terminal) + `chezmoi apply`, exits 0; part 2 is
    `.chezmoiignore`d. The new login flips the gate = a new fingerprint, so the next apply runs
    stage 2. Stage-1 steps stay ungated (run 2 re-walks their guards); everything else goes after
    the gate. CI flips it in e2e's "Manual step" (`.github/AGENTS.md`).

| path | holds |
|---|---|
| `dot_config/{bat,fd,ripgrep,micro,git}` | CLI tool configs (`cli_tools`) |
| `dot_zshrc`, `dot_p10k.zsh`, `dot_config/{zsh/conf.d,sheldon}` | Unix shell (numbered load order) |
| `dot_config/powershell/profile.ps1`, `dot_config/starship.toml` | Windows shell |
| `dot_config/mise/conf.d/*.toml` | tools/runtimes, all OSes |
| `dot_config/{yabai,skhd}` / `{komorebi,whkd,yasb}` | tiling WM: macOS / Windows |
| `dot_claude/`, `.chezmoitemplates/claude-settings.json` | Claude settings (merged), CLAUDE.md (working rules), `rules/desktop.md` (agent-browser/agent-desktop rules, `cli_tools`; Linux also `gui_apps`), `themes/` (`/theme`), statuslines, usage-guard and WSL-guard hooks (`dot_claude/AGENTS.md`) |
| `dot_local/bin/` | helper scripts (Unix) |
| `tests/` | `rules_eval.py` (behaviour of the working rules), `test_usage_guard.py` (the usage guard), `test_statusline.py` (the statusline's cache and its renewal of the usage snapshot), `test_clauth_daemon.py` (clauth's daemon set-up, and the retry of part 2's other service units), `test_wsl_guard.py` (the WSL guard) and `test_git_orphans.py` (the git-orphans reaper); the last five run in CI `lint`; repo-only, chezmoi-ignored |
| `install.ps1` | Windows one-line installer (`irm …/install.ps1 \| iex`; repo-only, chezmoi-ignored) |

## Profiles & OS
- Profile keys `cli_tools`, `dev_runtimes` (with `skill_agents` for standalone skills), `tiling` (macOS + Windows; Windows sub-key `tiling_autostart`, default true,
  false = komorebi/whkd don't autostart, yasb only), `gui_apps` — plus the
  `ssh_server` (bool, Linux + Windows, opt-in per SSH server, never default: this box is an SSH server; only it gets hc (herdr-core), started at boot; Linux also gets Tailscale (as with `gui_apps`) and, without `gui_apps`, the Ovis server; a `gui_apps` box starts the Ovis app at sign-in;
  Windows also pwsh's MSI at its fixed path and scoop `no_junction`. Nothing else comes back after a reboot but clauth's daemon (`cli_tools`, Tools -> clauth): the user runs `clc` / `clr`, and
  Remote Control reconnects by itself for a conversation that had it on), the Windows strings `scoop_dir`/`mise_data_dir` and, with `tiling` on Windows, `server_monitor_sites` (yasb, `dot_config/yasb/AGENTS.md`) — are prompted by
  `chezmoi init` (`.chezmoi.toml.tmpl` → `~/.config/chezmoi/chezmoi.toml`, which overrides
  `.chezmoidata.yaml`). `apply` never re-prompts: re-run `init` or edit that file.
- Keys are named for what they install (`cli_tools`, `gui_apps`, ...). A config with the pre-rename keys makes `apply` stop
  (guard on the first lines of `.chezmoiignore`) until `chezmoi init` runs once: its one-shot carry-over in
  `.chezmoi.toml.tmpl` moves the old answers to the new names; delete both once every box has run init.
- `.chezmoidata.yaml` must define every key — templates error on a missing one.
- `.chezmoiignore` gates files; the bootstraps gate installs by the same keys.
- OS is auto-detected (`.chezmoi.os` = windows/darwin/linux) — branch on it, never prompt.
- `.ps1` scripts run under **WinPS 5.1** at its fixed System32 path (`[interpreters.ps1]`), never pwsh.
- **NEVER bake an absolute pwsh path** into `.chezmoi.toml.tmpl` (nor `lookPath "pwsh"`): pwsh
  moves between install sources. `[cd]` uses bare `pwsh`, resolved on PATH at runtime.

## Tools
- **mise is the main manager — one tool list for every OS.** Every cross-platform CLI tool and
  runtime goes there (`conf.d/tools.toml.tmpl`, `develop.toml.tmpl`); a cross-platform tool that only
  needs a different BACKEND on Windows goes in `windows.toml` (`eza` is `aqua:` there; registry
  default is cargo). Prefer prebuilt backends (`aqua:`/`github:`); the prefix goes in the KEY.
- **Which manager:** cross-platform CLI/runtime → mise; Windows-only CLI, font, WM, terminal →
  scoop; GUI app / installer / service / system runtime → winget (macOS: brew cask, Linux: apt).
  Never the same package in two managers. GUI apps install at the vendor's default path and
  scope — no `--location`/`--scope` (self-updaters write back to the default); only pin an
  installer (pwsh's MSI, `ssh_server` only) when a config or task hardcodes the exe path.
- **`gui_apps` profile** = the essential GUI apps in `.chezmoidata.yaml` `appList.<os>` (winget ids /
  brew casks; Linux: Tailscale + Brave Origin from vendor repos, hardcoded in the .sh bootstrap;
  Tailscale also with `ssh_server`, the user made its operator so Ovis can `tailscale serve`; joining is by hand).
  Essentials only — anything else is installed by hand. winget runs
  with `--no-upgrade` (installed = `0x8A150061`, success); casks are guarded on `brew list --cask`.
- **scoop/brew/apt (+winget) only for tools ONE OS needs** (starship, psfzf, gsudo, fonts,
  WMs, mole, zsh, …) **and bootstrap prerequisites** that must exist before mise runs (git, curl,
  mise itself). Never move a cross-platform tool off mise on one OS — not even gh: the lists drift.
- OS package managers only for what mise can't do, installed only if missing: brew/apt `git curl`
  (+`zsh` on Linux, `mole`/`yabai`/`skhd` on macOS; mole on Linux/Windows = its official
  installer into `~/.local/share/mole`, never mise — one repo tags all 3 OS builds); scoop `git mise openssl starship gsudo
  JetBrainsMono-NF-Mono psfzf`; winget `Microsoft.PowerShell` (only if missing: the MSI on `ssh_server`, else the MSIX — `.chezmoitemplates/AGENTS.md`) +
  `Microsoft.VCRedist.2015+.{x64,x86}` (+arm64) — always run:
  `winget install` upgrades an installed package, exit `0x8A15002B`/`0x8A150061` = already current. Guard on the
  COMMAND (a module: on `scoop list | Out-String` — `Select-String` on its objects never matches; a
  FONT: on its `.ttf` in the user/system Fonts dir — a registered font file is held open, so
  re-running scoop's font install over it fails "being used by another process").
- **ssh on Windows = the built-in OpenSSH** (System32, pairs with the `ssh-agent` service), never
  scoop `openssh`; git uses it via `core.sshCommand` (set only if unset).
- `chsh` is never run (password prompt hangs the bootstrap); the script prints the command.
- **NanaZip / the archive extractor is NOT managed** — no `scoop install nanazip`, no 7z shim,
  no `use_external_7zip`. scoop pulling its own 7zip is fine.
- **rtk** — `rtk init -g --auto-patch` (`--auto-patch` is required: non-interactive). Its hook
  also ships in the managed settings; `RTK.md` is machine-local. The hook AUTO-ALLOWS any command a
  `permissions.allow` rule matches — keep that list read-only (`dot_claude/AGENTS.md` -> Settings).
- **codegraph** — mise `github:` bundle (own node). NEVER `codegraph install` (it writes into
  managed settings/CLAUDE.md). Bootstrap part 2 does `claude mcp add-json --scope user`
  (`alwaysLoad`; `cmd /c` on Windows — the launcher is a `.cmd`); part 1 appends `.codegraph/`
  to the unmanaged `~/.config/git/ignore`. Permission in `claude-settings.json`; the auto-init
  rule in `dot_claude/CLAUDE.md`.
- **agent-browser** = the agents' browser tool (mise `aqua:`): read `dot_agent-browser/AGENTS.md`.
- **agent-desktop** = the agents' desktop-app tool (mise `github:`; aqua registry lacks it). No
  policy file: NEVER auto-allow it (hook-enforced); its app rules are in `dot_claude/rules/desktop.md`.
- **clauth** = the Claude Code account manager (profiles, usage, switching; mise `github:`, `cli_tools`; its
  releases have no Linux ARM build, so the tool list skips it there). Its profiles and logins are
  machine-local (`~/.clauth`, which holds every account's credentials: denied to Claude's Read/Edit), never managed. The yasb bar shows them: `dot_config/yasb/AGENTS.md`.
  Its daemon (`clauth daemon`; clauth ships no supervisor) is kept running by bootstrap part 2, started at login and again
  60 s after it exits: Windows a logon task `clauth-daemon` (hidden WinPS 5.1 loop by its System32 path: a task looks a bare exe up on the Machine PATH only), Linux the systemd user unit
  `clauth-daemon.service` (`Restart=always`, `KillMode=process`; no user session = a hint on stderr), macOS the
  LaunchAgent `local.clauth-daemon` (`KeepAlive`). Never `--replace`: a daemon started by hand wins.
- **Codex CLI and Grok Build: the bootstrap installs no other agent.** A box that wants one installs
  it by hand with the vendor installer (never mise, never npm) and signs in itself; the homes
  `~/.codex` and `~/.grok` hold the tokens and are denied to Claude (Read/Edit).
- **delta** — wired by an idempotent `include.path` in the UNMANAGED `~/.gitconfig`; never
  manage `~/.gitconfig` (identity/signing stay machine-local).
- **Global git hooks** — global `core.hooksPath` → `~/.config/git/hooks` (`cli_tools`, set only if
  unset): block a commit containing a repo's sensitive terms (`.git/info/sensitive-terms`) and
  pass every other hook through to the repo's own. Read `dot_config/git/AGENTS.md`.
- **Colours follow the terminal theme** — CLI configs use ANSI names only (fzf, bat/delta
  `ansi`, ripgrep, starship palette, micro `simple`, vivid `ansi`); never a hex/`colourNNN`, or a
  terminal theme change breaks them. zsh caches vivid's output and feeds completion `list-colors`.
- fzf-tab REQUIRES `zstyle ':completion:*' menu no` — never `menu select`.
- **Ovis** = the agents' client, one per box. The app (`gui_apps`: Windows installer, macOS .dmg,
  Linux .deb `ovis-desktop`) is guarded on its exe / `.app` / package (a re-run never reinstalls it;
  it updates itself) and carries its own server + herdr-core (session `ovis`); with `ssh_server` it
  starts at sign-in (Startup shortcut / XDG autostart). A Linux `ssh_server` box without `gui_apps`
  gets the Ovis server (part 2, pinned to the separate herdr-core with `OVIS_RUNTIME`/`OVIS_HC_BIN`,
  guarded on its `ovis.service` unit; its installer publishes it with `tailscale serve` when the box
  is on the tailnet, else `ovis phone` after joining; other PCs add it by address, README -> Ovis).
  herdr-core runs its core in a user unit of its own (`hc-serve-*`), so `hc.service` and `ovis.service` need no ordering: a restart of either keeps the
  terminals (measured: three boots, two Ovis restarts). herdr-app is retired (README: by hand).
- **Rex** = the macOS terminal + multiplexer (and is the multiplexer there): `dot_config/rex/AGENTS.md`.
- Claude install / plugins / skills: read `dot_claude/AGENTS.md` before editing them.

## Windows
- **A failed step must fail the script** (both OSes): chezmoi never re-runs a `run_onchange` script
  that exited 0, so a swallowed failure leaves that tool missing for good. Windows: every install/
  network step goes through `Invoke-Step` + `Complete-Bootstrap`; Unix: part 1 `set -e`, part 2
  `fail()` + `exit 1`. Steps stay idempotent so the retry only redoes what's missing. A step that
  writes a unit/plist and then calls the service manager removes the file when the call fails: the
  retry skips a file whose content is current, so it would never redo the call.
- **Before editing a `.ps1` bootstrap or any Windows setup step, read `.chezmoitemplates/AGENTS.md`**
  (preflight, `SCOOP`/`MISE_DATA_DIR`, `no_junction`, pwsh, fonts, WinPS 5.1 quirks).
- **git on PATH = the real `git.exe`, never scoop's shim → `cmd\git.exe` launcher chain**: a caller that
  kills git on a timeout (Claude Code's probes, agentmemory, Ovis) can hit a parent while it creates the
  next process, which then waits suspended for good (with a conhost). `run_after_15` puts Git for
  Windows' `git-core` dir (`git --exec-path`) right before scoop's shims, every apply. Part 2's logon
  task `git-orphans` (hidden WinPS 5.1 loop, every 5 min, `~/.config/powershell/git-orphans.ps1`) stops
  a git.exe that never ran: no CPU time, every thread suspended, over a minute old, parent gone.
- **The herdr TUI is retired** (not in mise; a box that wants it runs `mise use -g herdr` and `herdr integration install claude` itself, machine-local), and
  so are the `claude remote-control` boot server and psmux. The bootstrap no longer cleans up after them: a box that
  still has a `herdr-server` / `claude-rc` / `psmux-restore` task, a `herdr.service` / `claude-rc.service` unit, the herdr
  Claude hook (`herdr integration uninstall claude`) or scoop's psmux removes it by hand.
  **herdr-core (`hc`)** = the terminal-session daemon for SSH: its official installer on a `cli_tools` +
  `ssh_server` box only (an Ovis app carries its own); self-updates (`hc update`).
  NEVER mise: the hc-server task and SSH users run the FIXED path `%LOCALAPPDATA%\Programs\herdr-core`
  (not PATH), and an elevated sshd session won't follow a junction there (RedirectionGuard). Unix: `~/.local/bin` (the Ovis server is pinned to it).
- `XDG_CONFIG_HOME=~/.config` is persisted on Windows and exported on Unix (`10-env.zsh`).
- Profile, PSReadLine/PSFzf, starship, load budget: `dot_config/powershell/AGENTS.md`.
  WM: `dot_config/komorebi/AGENTS.md`, `dot_config/yasb/AGENTS.md`.

## Gotchas
- chezmoi **copies**, never symlinks.
- mise: **NEVER set `MISE_GLOBAL_CONFIG_FILE` / `MISE_CONFIG_DIR`** — it breaks conf.d discovery
  outside `$HOME` (`dot_config/mise/AGENTS.md`). Run mise from scripts as `mise --cd "$HOME"`.
- `cd` → zoxide on both shells is skipped when `CLAUDECODE` is set: a zoxide miss would leak
  `zoxide: no match found` into Claude's piped output.
- `skhdrc` (macOS) and `whkdrc` (Windows) share one mnemonic scheme (alt = focus, ctrl+alt =
  move), but the Mac is low priority now: Windows-first binds are not mirrored (Windows focus/move
  cross monitor edges). Windows has 4
  workspaces per monitor (komorebi.json) — `alt+1..4` jump, `alt+shift+1..4` take the window,
  `ctrl+alt+shift+←/→` cycle; monitor left/right = `alt+shift+a/d` focus, `win+shift+←/→` take the window (`monitor.ps1`); never bind past 4 (`focus/move-to-workspace N` creates workspace N
  on demand). Other divergences: monitor-move `⌃⌘←/→` vs `win+shift+←/→`; macOS-only
  recent-workspace, balance, sticky/pip. yabai Space binds need SIP partly off + the scripting
  addition. Chords must stay ≤ 2 modifiers on a stock US board; the Iris keymap
  (github.com/ved0el/qmk_keymap) adds one-key shortcuts for the rest.
- Window chrome is shared by three tools: Windhawk "Custom Window Corner Radius" (radius 8,
  small 4; not managed by chezmoi), komorebi `border_style: Rounded` + fixed `border_colours`
  (#89B4FA), and yasb's island radii/accent — change them together (`dot_config/yasb/AGENTS.md`).
- CI (workflows, verify, GITHUB_TOKEN, Renovate): `.github/AGENTS.md`. A new file the bootstrap
  reads goes into e2e's `paths`.
- Scripted edits on Windows: Python `write_text` writes CRLF — pass `newline="\n"` (or use Edit);
  a whole-file diff after a small change = line endings. `.gitattributes` keeps bash scripts LF in
  every checkout: `core.autocrlf` would write CRLF, and Git Bash fails on it.

## Enforced NEVER rules (hook)
`.claude/hooks/never_rules.py` (PreToolUse, from the checked-in `.claude/settings.json`) blocks an
Edit/Write that adds a non-comment line breaking a NEVER rule above (mise env vars, baked pwsh
path, `conhost --headless`, `agentmemory connect`, winget/brew/npm Claude Code install, NanaZip,
fzf-tab `menu select`, 8-digit hex alpha in yasb CSS), Claude `permissions.allow` entries outside
the read-only allowlist (the settings template's whole new content is parsed, not its added lines;
see `dot_claude/AGENTS.md` -> Settings), and edits to managed `$HOME` targets. An edit of a settings
source (what feeds `~/.claude/settings.json`: every `.chezmoi*` file or directory (templates, data,
`.chezmoiroot`/`ignore`/`remove`/`external*`, `.chezmoiscripts/**`, configs), `dot_claude/{modify_,}settings.json`,
every file under `.claude/hooks/`, `.claude/settings*.json`; `run_*` scripts are NOT in the set: they change often) also answers `ask`: the user approves it. The hook never
renders and runs no chezmoi; `--scan` renders (every os x dev_runtimes x ssh_server).
`*.md` and comments are exempt. A new rule = `RULES` entry + `selftest` case. `--selftest` and
`--scan` run in CI `lint`; `--scan` also catches `sed -i` edits the hook can't see.

## Before committing
Update docs in the SAME commit: `README.md` (user-facing), this file (conventions, profiles,
tools, gotchas), and the nested `AGENTS.md` beside what changed (`dot_claude/`,
`dot_config/{powershell,komorebi,yasb,mise,git}/`, `dot_agent-browser/`, `.chezmoitemplates/`, `.github/`).
Run `python -I .claude/hooks/never_rules.py --selftest && python -I .claude/hooks/never_rules.py --scan`
(CI `lint` does). A change to `dot_claude/CLAUDE.md` runs `python -I tests/rules_eval.py` first
(needs a signed-in `claude` and starts real sessions; not in CI).

Where a rule goes: root = repo-wide conventions + one-line pointers; a tool with 3+ rules gets a
nested `AGENTS.md` beside its files. One rule, one place — link, never duplicate. AGENTS files are
shared across machines and OSes: no secrets, usernames, hostnames, absolute or drive paths,
versions or measurements that drift — write `~`/`$HOME`, placeholders and the stable rule.
