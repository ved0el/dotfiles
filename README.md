# dotfiles

My dotfiles + machine bootstrap, managed with [chezmoi](https://chezmoi.io). One command on a
fresh machine applies the config **and** installs the software and plugins it needs.

## Quick start

Copy the line for your OS into a terminal and press Enter.

**A fresh machine takes two runs.** The first installs only the base (package manager, git/curl,
the shell; Windows: scoop, git, PowerShell 7) and ends with the one manual step, then
`chezmoi apply` installs the rest:

| OS | manual step after run 1 |
|---|---|
| Linux | `chsh -s "$(command -v zsh)"`, then log out and back in (SSH: reconnect) |
| macOS | open a new terminal (Homebrew on PATH); `chsh` too if your shell isn't zsh |
| Windows | close the window, open PowerShell 7 from the Start menu |

A machine that already meets that (zsh login shell, brew on PATH / scoop set up) does it all in one run.
Running `chezmoi apply` again before the manual step does nothing: stage 2 starts only from the new
login / window.

**macOS / Linux** (Terminal):

```sh
sh -c "$(curl -fsLS get.chezmoi.io/lb)" -- init --apply ved0el
```

**Windows** (PowerShell — a normal window, **not** "Run as administrator"; the built-in
Windows PowerShell is fine on a new machine, pwsh 7 too):

```powershell
irm https://raw.githubusercontent.com/ved0el/dotfiles/main/install.ps1 | iex
```

It runs [`install.ps1`](install.ps1): enables TLS 1.2 for the window, installs chezmoi into
`~/.local/bin` (the bootstrap puts that dir on the User PATH), then `chezmoi init --apply
--keep-going` (a failed bootstrap part doesn't skip the other). Safe to run again.

An older, unpatched Windows 10 whose Windows PowerShell still defaults to TLS 1.0 can't even fetch
that file — there, prefix TLS 1.2:

```powershell
[Net.ServicePointManager]::SecurityProtocol='Tls12'; irm https://raw.githubusercontent.com/ved0el/dotfiles/main/install.ps1 | iex
```

Windows: a step that fails (network, GitHub rate limit, …) is reported in red at the end and
the bootstrap exits non-zero, so the next `chezmoi apply` retries only what's missing — fix and
re-run until it's clean. It stops up front, before changing anything, when run as administrator
or when winget isn't ready yet (a new account: update "App Installer" in Microsoft Store). Hit the
GitHub rate limit? `gh auth login` (gh is a mise tool) or set `GITHUB_TOKEN`, then `chezmoi apply`.
When it's done, open a new terminal to load PATH, fonts and profile. If
it can't find `pwsh`, sign out and back in: Explorer still holds the PATH from before pwsh was installed.

It asks which profiles to enable, applies the dotfiles, then installs packages and plugins. The
OS is auto-detected: brew/apt on macOS/Linux, scoop (+ winget for PowerShell 7, as the MSI at the
fixed `C:\Program Files\PowerShell\7`) on Windows.
On Windows it also asks for the scoop and mise install dirs (default `~/.local/share/scoop`,
`~/.local/share/mise`; persisted as User `SCOOP` / `MISE_DATA_DIR`, shims put on PATH). An
existing scoop/mise elsewhere is kept, not moved.

## Profiles

| Profile | Default | Adds |
|---|---|---|
| base | always | zsh + powerlevel10k + sheldon (Unix) or PowerShell + starship (Windows), mise, Claude Code + plugins |
| **cli_tools** | on | CLI tools via mise (bat, eza, fd, ripgrep, fzf, micro, rtk, codegraph, agent-browser, agent-desktop, clauth, vivid, lazygit, yazi + its previewers, …), delta and the global hooks for git; clauth's daemon starts at login and again when it exits |
| **dev_runtimes** | off | language runtimes via mise (`conf.d/develop.toml.tmpl`: node, python, go, bun, pnpm, uv; Cloudflare's `cf` by hand: `pnpm add -g cf`) + the TypeScript language server for Claude's `typescript-lsp` plugin + Claude's `session-report` plugin + Humanizer and Archify for the agents you choose + agentmemory (Claude memory plugin + its server, started at login on a port of its own per account, so several users can share a machine, only while the plugin is enabled in the template; need node) · Windows: scoop `make` (Linux: apt) |
| **gui_apps** | off | essential GUI apps (`.chezmoidata.yaml` `appList`, essentials only — the rest by hand) · Windows: winget (Tailscale, Brave, Zen, Flow Launcher, Everything — its file-name search, ShareX, Windhawk) + the Ovis app (its installer) · macOS: brew casks (Tailscale, Brave, Zen) + the Ovis app (its .dmg) · Linux: vendor repos (Tailscale, Brave Origin) + the Ovis app (its .deb) + JetBrainsMono Nerd Font |
| **tiling** | off (not Linux) | macOS: yabai + skhd · Windows: komorebi + whkd + yasb |
| **ssh_server** | off (Linux + Windows) | this box is an SSH server. Windows: scoop `no_junction` (+ a one-time `scoop reset *`) so scoop's shims work in an sshd session (it won't follow scoop's `current` junctions). Linux: Tailscale (its official script, as with `gui_apps`; you join it, see Ovis below) with your user as its operator, so Ovis can publish itself with `tailscale serve`. Both OSes (with `cli_tools`): herdr-core (`hc`, its official installer; only an SSH server gets it, an Ovis app carries its own) and `hc server start` at boot (what `hc ls`/`hc attach` connect to) — Linux: systemd user unit + linger, plus, without `gui_apps`, the Ovis server (its installer, on that herdr-core's `default` session; user unit `ovis.service`) for the Ovis apps to connect to · Windows: logon task (needs autologon; the console is locked right after it). With `gui_apps` the Ovis app starts at sign-in instead (Windows: a Startup shortcut; Linux: XDG autostart). After a reboot no session comes back by itself: open a terminal and run `clc` / `clr` (Remote Control reconnects by itself for a conversation that had it on). The herdr TUI and `claude remote-control` are retired and the bootstrap does not clean up after them: a box that still has their tasks or units, or herdr's Claude hook, removes them by hand (`AGENTS.md` -> Windows); so does a box with the Ovis herdr plugin (`herdr plugin uninstall devswha.ovis`), or the Ovis installer stops. A box that wants the herdr TUI adds it to its own mise config (`mise use -g herdr`) and installs its Claude hook itself (`herdr integration install claude`) |

Answers are stored in `~/.config/chezmoi/chezmoi.toml`. To change them:
`chezmoi init --prompt`, then `chezmoi apply`.

Per-machine list: the sites yasb's server monitor checks (`tiling`, Windows). Defaults in
`.chezmoidata.yaml` `serverMonitor`; `init` asks for this machine's own list as
`Home NAS=nas.lan, GitHub=github.com`, which REPLACES the defaults (empty = defaults). Change later
with `czi --prompt` (`chezmoi init`), then `cza` and `yasbc reload`.

## Daily use

```sh
chezmoi edit ~/.zshrc        # edit a managed file
chezmoi apply                # apply; re-runs a bootstrap script if it changed
chezmoi update               # git pull + apply (installs what's missing; doesn't update anything)
chezmoi re-add ~/.zshrc      # capture a $HOME edit (not for .tmpl / modify_ targets)
chezmoi cd                   # open the source repo to commit/push
```

Shell aliases: `cz`, `cza`, `czd`, `czs`, `cze`, `czra`, `czu`, `czcd`; `..` / `...` / `....`, `lsal` (`ls -al`), `mkcd`, `reload`, `path`, `e` (editor), git `g` `gs` `gl` `gp` `gsw` `glg`, `cat` → bat without line numbers (plain text when piped), `top` → btm, `clc` / `clr` (claude --continue / --resume), `bp` (browser profile, below) — same on zsh and pwsh (+ `which` on pwsh).

- **Claude statusline** keeps what it worked out (account, cache-hit rate, Git state) per session
  in `~/.cache/claude-statusline` and reads a source again only when it changed, so it can also
  render every 30 seconds while a session is idle (`statusLine.refreshInterval`). The folder can
  be deleted at any time.
- **Usage guard:** at 90% of the 5-hour or the weekly plan limit, Claude is stopped before it starts
  new subagents or workflows and asks you whether to continue; if not, it saves a resume note first.
- **WSL guard (Windows):** Claude is stopped before it runs `wsl ... $VAR` without `--exec`, which
  the distro's default shell would expand to an empty value; the message says how to run it instead.
- **Add a package:** CLI tools go in `dot_config/mise/conf.d/tools.toml.tmpl` (all OSes).
  OS packages go in `run_onchange_after_10-install-packages.{sh,ps1}.tmpl`.
- **Machine-local tools:** `mise use -g <tool>` writes to `~/.config/mise/config.toml`, which
  chezmoi ignores, so it survives `apply`.
- **Claude settings:** `~/.claude/settings.json` is merged with the tracked keys, so changes
  made in Claude Code survive `apply`. Copy a change into
  `.chezmoitemplates/claude-settings.json` to share it. The default model is Sonnet: a
  `/model` pick lasts until the next apply. Effort is not managed: `/effort` sets it per model on
  each machine. The claude.ai connectors (Gmail, Drive, Docs, …) are
  off; a session that needs them starts with
  `claude --settings '{"env":{"ENABLE_CLAUDEAI_MCP_SERVERS":"true"}}'` (a project's own settings
  can't turn them back on).
- **Claude theme:** `/theme` lists "Catppuccin Mocha" (`dot_claude/themes/`), Mocha's colors
  raised where they read too faint.
- **Browsers:** Zen = personal (Firefox-based, so no agent tool can drive it), Brave's default
  profile = your work, and one Brave user-data-dir per agent context or client in
  `~/.local/share/browser-profiles/<name>`. Agents use `agent-browser` (mise; launches Brave via the
  rendered `~/.agent-browser/config.json`, closes an idle headless browser after 15m; agents `close` a headed one); `bp <name>` opens a
  profile by hand, `bp` lists them. Profile dirs are machine-local — cookies are encrypted per OS
  user, so log in once per machine. Agents can't run page JS, download, upload or save/load cookies
  (`~/.agent-browser/policy.json`); moving a login is yours: set `AGENT_BROWSER_ENCRYPTION_KEY`
  (per machine, kept in your password manager) and run `agent-browser --action-policy <a looser policy file> state save` by hand (Claude is denied that flag).
- **Desktop apps:** agents use `agent-desktop` (mise) through the OS accessibility tree. It has no
  policy of its own, so every call goes through Claude's permission prompt and
  `~/.claude/rules/desktop.md` keeps it off terminals, browsers, password managers, mail/chat and
  system settings. That file also holds the `agent-browser` rules; it is applied with the `cli_tools`
  profile, except on a Linux box without `gui_apps` (headless).
- **Claude permissions:** only read-only commands are auto-allowed (git/gh/mise read subcommands,
  `ls`, `wc`, `eza`, codegraph; a hook refuses any other entry); everything else goes through auto mode's check. Secrets,
  other apps' data and browser data (`~/.ssh`, `.env*`, cloud/package-manager credentials, gh/Claude/Codex tokens, mail and chat
  stores, agentmemory observations, Brave/Zen/agent profiles) are denied to Read/Edit.
- **Other agents:** this repo does not install or manage Codex or Grok Build. Install one by hand with
  its vendor's installer and sign in yourself; their homes (`~/.codex`, `~/.grok`) are denied to Claude.
- **Plugins:** from Anthropic's official marketplace where one exists: Matt Pocock's skills
  (`mattpocock-skills`, the whole set on), frontend-design, claude-md-management, security-guidance,
  the TypeScript language server and, with `dev_runtimes`, session-report. superpowers and impeccable
  are installed but off at user level (`enabledPlugins` `false`). A project that wants one turns it
  on in its own settings: `claude plugin enable <id> --scope project` run in that project.
- **Plugin updates:** third-party marketplaces don't auto-update, so no plugin code changes unseen.
  Update by hand inside Claude: `claude plugin marketplace update`, then `claude plugin update <id>`.
- With `dev_runtimes`, choose which agents get [Humanizer](https://github.com/blader/humanizer)
  and [Archify](https://github.com/tt-a1i/archify) during `chezmoi init`. The default is Claude Code.
  `npx skills` installs only missing skills. Codex, Antigravity CLI (`agy`) and Grok Build share
  `~/.agents/skills`, so selecting one makes the skills visible to all three.
  Change `skill_agents` in `chezmoi.toml` or run `chezmoi init --prompt`, then `chezmoi apply`.
  Deselecting an agent keeps its existing skills. Update with `npx -y skills update -g -y`.
- **Working rules:** `~/.claude/CLAUDE.md` holds the rules for every project: how sessions hand work
  over (a session never writes into a folder another live session owns; with none there it starts one) and pick a model (every
  request is rated; the main session runs on Opus, on Fable only for architecture or a hard bug, and gives each subagent its
  task's tier: Haiku, Sonnet or Opus; a session below Opus hands what is above its tier to an Opus subagent), the
  owner's conventions (English by default, common doc standards, `AGENTS.md` per project, no
  project's details in another project) and the tool rules. A note about one machine goes in an
  unmanaged file in that machine's `~/.claude/rules/`, never into a synced file. A change to the file is
  tested with `python -I tests/rules_eval.py` before it is committed.
- **Terminal:** macOS = **Rex** (terminal + multiplexer; installed from its appcast, self-updates;
  config `~/.config/rex/init.lua`). Windows has no managed terminal. fzf, bat, rg, starship, micro,
  vivid use ANSI colours only, so they follow any theme.
- **Ovis** (the agents' client: chats, approvals and terminals, from this computer, a browser or a
  phone), one per box:
  - The **Ovis app** (`gui_apps`; Windows: its installer, unsigned; macOS: its .dmg; Linux: its .deb)
    carries its own server and herdr-core (session `ovis`) and updates itself.
  - The **Ovis server** on a Linux `ssh_server` box without `gui_apps`, reached through Tailscale:
    - The bootstrap installs Tailscale there and makes you its operator; joining the tailnet is
      yours, once: `sudo tailscale up --auth-key=<key>` (a one-off, tagged, pre-approved key from
      the admin console). On the tailnet when the server installs, its installer publishes it
      (`tailscale serve`, no prompt; it prints the command that undoes it); joined later,
      `ovis phone` does it.
    - Another Ovis app adds it by address: `ovis pair` on the server, then Settings -> PCs &
      devices -> Add a connection -> SSH -> **Add by address**, with `https://<box>.<tailnet>.ts.net`
      and that code. A tagged box asks every device for a code; an untagged one lets your own
      Tailscale devices in without one.
    - The Ovis relay (`ovis add` once on the server) is for a device without Tailscale. Not through
      the app's SSH "Install and connect" (its Tailscale tab is SSH too): that path installs herdr
      and a herdr plugin.
  - On a server other people log in to, any local account counts as that PC until
    `OVIS_TOKEN=<token>` is in `~/.config/ovis/env` (then `systemctl --user restart ovis`).
  - The server and its herdr-core don't update themselves: the app's PCs & devices -> Update (or
    the installer again) and `hc update`.
  - A box with both the app and `ssh_server` runs two cores: the app's
    (`ovis`) and the one SSH's `hc` uses (`default`); a session started in one is not in the other.
  - Only an SSH server gets herdr-core now. Another box that has it from an earlier apply removes it
    by hand: `hc server stop`, then `%LOCALAPPDATA%\Programs\herdr-core` (+ its User PATH entry) or
    `~/.local/bin/herdr-core` and `hc`.
  - herdr-app is retired: a box that still has it removes it by hand
    (`%LOCALAPPDATA%\Programs\herdr-app` + its Start-menu shortcut, or `~/.local/share/herdr-app`
    on Linux) and `~/.config/herdr-app`.
- **Secrets:** never commit them — use chezmoi `encrypted_` files or password-manager template
  functions.

## Customer and project names in git

With `cli_tools`, global git hooks (`~/.config/git/hooks`) keep a repo's sensitive names out of its
commits. List them in `.git/info/sensitive-terms` (a worktree: `$(git rev-parse --git-common-dir)/info/`),
one per line, `#` for comments; the list lives inside `.git`, so it is never committed.

- A commit is blocked when its staged paths, added lines or message contain a listed name
  (case-insensitive, full-width letters too).
- The hook also suggests e-mail addresses and company names that are not listed yet; those never block.
- Python 3.8+ is needed only in a repo that has a list.
- `git commit --no-verify` bypasses it, and a repo with its own `core.hooksPath` (husky etc.) turns
  it off. Each repo's own `.git/hooks` keep running; to install a tool's hooks into one repo (git
  lfs, pre-commit) see `dot_config/git/AGENTS.md`.

## Windows notes

- The PowerShell profile (`~/.config/powershell/profile.ps1`) is dot-sourced from both pwsh 7
  and WinPS 5.1 `$PROFILE`s (your own lines there stay; the line an older bootstrap glued onto your
  last one, `Import-Module X. '…'`, is split on the next apply) and loads in ~210ms (cached inits in `~/.cache/pwsh/v2`). Native output is decoded as UTF-8 (a Japanese-locale console is CP932).
- With fzf, PSFzf gives `Tab` completion, `Ctrl+t`, `Ctrl+r`, `Alt+c` (loaded on first use).
- `XDG_CONFIG_HOME=~/.config`, so tools read the same config tree as on Unix.
- `tiling`: komorebi + whkd start at logon via komorebi's own autostart shortcut (no console flash); yasb via its own installer.
- Typing `powershell` in pwsh opens pwsh; WinPS 5.1 stays (an OS component chezmoi's bootstrap runs on).
- **pwsh 7 = one install, from winget.** Which one depends on `ssh_server`:
  - **An SSH server gets the MSI** at `C:\Program Files\PowerShell\7` (`--installer-type wix`): sshd
    and its logon tasks need that fixed path. Patches (7.x.y) come through **Windows Update** (the MSI
    is opted into Microsoft Update). A new release line (7.x → 7.y): winget often lists it as MSIX only
    and then refuses ("install technology is different") — install that line's
    `PowerShell-7.y.z-win-x64.msi` from github.com/PowerShell/PowerShell/releases over the old one
    (never uninstall first: a failed install leaves no pwsh at all). A line with no MSI (7.7: MSIX +
    zip only) is skipped: stay on the LTS line (7.6). A Store/MSIX pwsh beside it shadows it and hides
    the MSI from `winget upgrade` — remove it from Windows PowerShell with every pwsh closed:
    `Get-AppxPackage Microsoft.PowerShell | Remove-AppxPackage`.
  - **Every other box gets winget's default package, the MSIX** — the newest line, updated with
    `winget upgrade Microsoft.PowerShell`. A box that already has the MSI keeps it. To switch: install
    the MSIX first (`winget download --id Microsoft.PowerShell --installer-type msix`, then
    `Add-AppxPackage` the downloaded package: winget itself refuses while the MSI is there), then close every
    pwsh and remove "PowerShell 7-x64" in Settings > Apps.
- Visual C++ 2015-2022 runtimes (x64 + x86) from winget, upgraded to the newest on every
  bootstrap run — the one step that shows a UAC prompt (a system-wide runtime).
- A scoop or mise root outside your user profile (another drive) gets a locked-down ACL: read and execute for
  Users, full control only for you, SYSTEM and Administrators (an inherited "Modify" would let any local account swap a tool you run).
- `gsudo` (scoop) for elevation; ssh = Windows' built-in OpenSSH (git uses it via `core.sshCommand`).
- SSH into the machine (`ssh_server` profile): scoop runs with `no_junction`, so its shims (git,
  starship…) work in an sshd session too (sshd won't follow scoop's `current` junctions).
- Claude Code finds scoop's Git Bash through
  `CLAUDE_CODE_GIT_BASH_PATH`; WinPS 5.1 gets `RemoteSigned` for CurrentUser (its default blocks scripts).
- `git` on PATH is Git for Windows' own `git.exe` (its `git-core` folder, right before scoop's shims,
  refreshed on every apply), not scoop's shim and launcher: a program that stops a slow git on a
  timeout (Claude Code, Ovis) could leave a git stuck for good, each with its own console host. Open
  terminals, Claude Code and Ovis see it after a restart; a logon task (`git-orphans`) stops a stuck
  git every 5 minutes. After `scoop update git`, `cza` points it at the new version.
- Terminal sessions live in the Ovis app's own herdr-core; with `ssh_server`, SSH's `hc` uses a
  separate one (README -> Ovis).

## Layout

```
dot_zshrc, dot_p10k.zsh, dot_config/zsh/     # Unix shell
dot_config/powershell/, dot_config/starship.toml   # Windows shell
dot_config/mise/conf.d/                      # tools + runtimes (all OSes)
dot_config/                                  # other tool configs, gated per profile + OS
dot_local/bin/                               # helper scripts (Unix)
install.ps1                                  # Windows one-line installer (repo-only)
dot_claude/, .chezmoitemplates/              # Claude Code settings, CLAUDE.md, rules/desktop.md, themes, statuslines, usage + WSL guards
.chezmoi.toml.tmpl, .chezmoiignore           # profile prompts, what applies where
run_onchange_after_10-install-packages.*     # bootstrap 1: OS packages, mise, wm
run_onchange_after_20-install-claude.*       # bootstrap 2: Claude Code, plugins, skills
tests/                                       # behavioural test of the working rules (repo-only)
```

Agent/contributor rules: `AGENTS.md`.
