# AGENTS.md — Claude Code (dot_claude/ + the Claude parts of the bootstraps)

Scoped to `dot_claude/`, `.chezmoitemplates/claude-settings.json`,
and `run_onchange_after_20-install-claude.*`. The "why"
behind each rule is in its commit (`git log -S`). Repo-wide rules: root `AGENTS.md`.

## Settings
- **`~/.claude/settings.json` is MERGED, not replaced.** `dot_claude/modify_settings.json` (a
  `chezmoi:modify-template`) merges the curated keys from `.chezmoitemplates/claude-settings.json`
  into the live file: objects merge one level deep with the curated entry winning,
  `permissions.allow` is a union, `hooks` and scalars are replaced, live-only keys are kept.
  - Machine-local edits survive `cza`; a curated value Claude overwrote (e.g. a marketplace's
    `autoUpdate`) comes back.
  - Deleting a curated entry does NOT delete it live — remove it by hand too.
  - Output is sorted `toPrettyJson`; the first apply after Claude reorders keys shows `M`.
  - Never symlink it: Claude saves by rename, replacing the link.
- The template is a template only so `statusLine.command` can branch per OS.
- **`permissions.allow` = read-only commands only, Bash + PowerShell twins.** An allow rule skips
  auto mode's safety check, and **rtk's hook returns `allow` for any command an allow rule matches**
  (with `Bash(git:*)` it auto-ran `git push --force`). No file-content readers either (rg, fd,
- `/feedback` is off (`DISABLE_FEEDBACK_COMMAND` in the managed `env`): it uploads the whole
  transcript, kept for years — client and internal file contents included.
  bat, cat, head, jq, yq, …): the Read/Edit secret-path denies (`~/.ssh`, `.env*`, gh/Claude
  tokens, Brave/Zen/agent-browser data) don't cover the shell. So: git/gh/mise/codegraph as
  read-only SUBCOMMANDS (`git status`, `gh pr view`, `mise ls`, `codegraph explore`, …), `ls`/`wc`/
  `eza` whole, and `deny` (also guards the classifier path) for exec/write/escape flags (`rg --pre`,
  `fd -x/--exec`, `bat --pager`, `yq -i`, `git --output/--ext-diff/--no-index`, agent-browser
  policy overrides). NEVER allow a whole git/gh, package managers, runtimes, downloaders, deletes,
  file readers, `rtk` (proxies anything), `agent-browser` or `agent-desktop` — hook-enforced.
  Write/exec rules a project needs go in ITS `.claude/settings.json` (or `settings.local.json`).
  Union merge: remove a dropped entry from the live file by hand too.
  Test what rtk auto-allows: `printf '{"tool_name":"Bash","tool_input":{"command":"git push"}}' | rtk hook claude`
  (`"permissionDecision":"allow"` = runs unchecked).
- **No `model` key**: picking "Default" in `/model` deletes the key, so a tracked value drifts.
- **`teammateMode: "in-process"`**: agent-team teammates stay in the lead's pane
  (no tmux here).
- **`~/.claude/CLAUDE.md` is managed** (`dot_claude/CLAUDE.md`): the `@RTK.md` import (so rtk
  finds it present) + the codegraph rule + the shell-tools rule (built-in Read/Grep/Glob first; rg/fd/… preferred if installed, never
  auto-allowed) + the browser rule (agent-browser, per-client profiles, policy, never Zen) + the desktop rule
  (agent-desktop has no policy, so the rule lists the apps it never drives). `RTK.md` stays rtk-written and machine-local.

## Claude Code install
- Bootstrap part 2 installs it only when `claude` is missing, with the official native one-liners
  VERBATIM (`irm https://claude.ai/install.ps1 | iex`, `curl -fsSL https://claude.ai/install.sh |
  bash`) — they auto-update. **NEVER winget/brew/npm** (no auto-update; hook-enforced).
- On Windows it runs inside `& { … }` so the installer's `StrictMode`/`Stop` stay in its scope.
- It must exist before the plugin loop: that loop is guarded on `claude` and would never retry.

## Marketplaces & plugins — the bootstrap installs what's missing, never updates
- **Install (part 2):** `marketplace add` for each `extraKnownMarketplaces` entry missing from
  `claude plugin marketplace list --json`, then `claude plugin install -y` for each missing
  `enabledPlugins` id. Both lists are local reads (zero network when complete). `-y` is required
  (no TTY). A failed call fails the script (Windows: `Invoke-Step`; Unix: `fail` + exit 1 at the end), so chezmoi retries it.
- **Updating is the user's, inside Claude — NOT `czu`** (`czu` = git pull + apply, i.e. install
  what's missing). Marketplaces auto-update (below); by hand: `claude plugin marketplace update`
  then `claude plugin update <id>` (`marketplace update` alone doesn't move installed plugin code),
  and `npx -y skills update -g -y` for skills. Don't re-add an update script to chezmoi.
- **`claude-plugins-official` IS declared** in `extraKnownMarketplaces`: a fresh box doesn't have
  it registered, and every `@claude-plugins-official` install would fail.
- Every third-party marketplace has `"autoUpdate": true`; the official one auto-updates by default.
- Id lists render from the template via `includeTemplate … | fromJson` (single source); the
  rendered ids are part 2's run_onchange fingerprint.
- **`false` in `enabledPlugins` = installed but OFF** (both loops ignore the value). To remove a
  plugin, delete its line AND `claude plugin uninstall` it. `ecc@ecc` and
  `cloudflare@cloudflare` are installed AND enabled everywhere like the rest; ECC's hooks run at
  `ECC_HOOK_PROFILE=minimal` with GateGuard off (`ECC_GATEGUARD=off`), both in the managed `env`.
  ECC's rules aren't in the plugin — copy only what a project needs:
  `cp -r ~/.claude/plugins/cache/ecc/ecc/*/rules/{common,<lang>} .claude/rules/ecc/`
  (never globally: ~4.4k tokens per session).
- **Memory = agentmemory** (`agentmemory@agentmemory`, `develop` only: its hooks + MCP bridge run
  `node`). It replaced claude-mem (part 2 uninstalls `claude-mem@thedotmack` once; `~/.claude-mem/`
  data is left alone). Two halves:
  - the **plugin** (hooks, MCP, skills) — marketplace install; `userConfig` URL/secret stay empty
    for the local server;
  - the **server** — mise `npm:@agentmemory/agentmemory` (`develop.toml`, trust check excluded:
    0.9.32+ lost npm provenance), started at login by part 2 (Windows logon task `agentmemory`,
    Linux systemd user unit, macOS LaunchAgent `local.agentmemory`). It detaches and exits, so
    one-shot units. With the server down, hooks spool to disk and recall is empty.
  - **One port per account** (`.chezmoitemplates/agentmemory-port`, from the uid / Windows RID):
    the default 3111 is machine-wide, so on a shared box another user's server holds it. The
    server units start with `--port` (NOT `--instance`: that moves the data dir) and the managed
    `env.AGENTMEMORY_URL` points the plugin's hooks + MCP at it. Data + secret are per-account
    already (`~/.agentmemory`, app-data dir). Changing the port stops the old server first.
  - **NEVER `agentmemory connect claude-code`** (hook-enforced): the plugin already wires hooks +
    MCP; connect adds a second copy to settings.json / `~/.claude.json`. Same for a hand-added
    user-scope `agentmemory` MCP — remove it (`claude mcp remove -s user agentmemory`).
  - Diagnose: `agentmemory status --port <port>` / `doctor`; viewer = port + 2. Updating the
    server is the user's (`agentmemory upgrade` after a backup), never the bootstrap.

## Skills
- Overlapping skills: keep the standard/official one (no `document-skills`; the claude.ai-synced
  `anthropic-skills:*` cover it).
- Repos with no marketplace are `repo:skillspec:anchor` triples in part 2:
  `tt-a1i/archify:archify:archify`, `mattpocock/skills:*:ask-matt`.
  - `skillspec` = the `--skill` value (`*` tracks upstream; pinned names rot).
  - `anchor` = the `~/.claude/skills/<dir>` whose presence means "done"; `rm -rf` it to reinstall.
- `npx -y skills add <repo> --skill <spec> --agent claude-code -g -y --copy` — every flag is
  load-bearing: two different prompts need `npx -y` and `-y`; **without `--agent claude-code`
  Claude never sees the skill**; `--copy` because Windows symlinks need elevation.
- npx is mise's node, so skills are part of the **`develop` profile** (template-gated in both
  part 2s); on Unix the step tries PATH → `mise exec` → warn, on Windows a failure fails part 2.
  `~/.claude/skills/` is not chezmoi-managed.
- `skillOverrides` turns off unused `mattpocock/skills` entries. A repo whose skills would ALL be
  off is dropped instead (humanizer, find-skills, taste-skill; part 2 has a one-shot
  `skills remove` for them).
- Update skills by hand: `npx -y skills update -g -y`. Remove a skill with `skills remove -g`, never `rm`
  — the lock (`~/.agents/.skill-lock.json`) would make `update` restore it.

## Statusline
- Windows uses `dot_claude/statusline.ps1` (one hidden `pwsh.exe`); Unix uses
  `executable_statusline.sh`. Git Bash on Windows flashes a console on every render (MSYS
  `AllocConsole` bypasses `windowsHide`). **Keep the two in sync**; each is OS-gated in
  `.chezmoiignore`.
- Both print nothing in an agent-team teammate (`CLAUDE_CODE_SESSION_ATTENDED=0`; the lead has
  `1`). Not `CLAUDE_CODE_CHILD_SESSION` — a resumed lead has it too. The payload has no marker.
