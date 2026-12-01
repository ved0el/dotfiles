# AGENTS.md — Claude Code (dot_claude/ + the Claude parts of the bootstraps)

Scoped to `dot_claude/`, `.chezmoitemplates/claude-settings.json`,
and `run_onchange_after_20-install-claude.*`. The "why"
behind each rule is in its commit (`git log -S`). Repo-wide rules: root `AGENTS.md`.

## Settings
- **`~/.claude/settings.json` is MERGED, not replaced.** `dot_claude/modify_settings.json` (a
  `chezmoi:modify-template`) merges the curated keys from `.chezmoitemplates/claude-settings.json`
  into the live file: objects merge one level deep with the curated entry winning,
  `permissions.allow`, `permissions.deny` and each `hooks` event are unions (a hook a tool's own installer added
  survives a curated one on the same event; a live-only deny survives too), scalars are replaced, live-only keys
  are kept.
  - Machine-local edits survive `cza`; a curated value Claude overwrote (e.g. a marketplace's
    `autoUpdate`) comes back.
  - Deleting a curated entry, or changing a hook's command, does NOT delete the old one live —
    remove it by hand too. Exception: the `$retired` block of `modify_settings.json` unsets keys and
    drops retired `permissions.allow` entries (the broad ones this list once had: whole `git`/`npx`/
    `find`/`rg`/`head`/`scoop`/`winget`/`Remove-Item`, `git diff`/`git blame`) on every apply.
  - Output is sorted `toPrettyJson`; the first apply after Claude reorders keys shows `M`.
  - Never symlink it: Claude saves by rename, replacing the link.
- The template is a template only so `statusLine.command` can branch per OS.
- `remoteControlAtStartup` is `false` on every box: no session is open to Remote Control unless the user
  turns it on for that session; it is not opened for all of them. It is turned on by hand (`/rc`, or `claude --rc` for a new one), and a conversation that had it on reconnects by itself on
  `claude --resume` / `--continue`.
- `/feedback` is off (`DISABLE_FEEDBACK_COMMAND` in the managed `env`): it uploads the whole
  transcript, kept for years — client and internal file contents included.
- **`permissions.allow` = read-only commands only, Bash + PowerShell twins.** An allow rule skips
  auto mode's safety check, and **rtk's hook returns `allow` for any command an allow rule matches**
  (with `Bash(git:*)` it auto-ran `git push --force`). No file-content readers either (rg, fd,
  bat, cat, head, jq, yq, …): the Read/Edit secret-path denies (`~/.ssh`, `.env*`, gh/Claude
  tokens, Codex/agentmemory/ECC-observation/Mailspring/Beeper data, cloud and package-manager
  credentials, Windows credential stores, Brave/Zen/agent-browser data) don't cover the shell. `~/.noovado` and the
  transcripts are NOT denied: `nvd-rates` and `nvd-rules-review` read them. So: git/gh/mise/codegraph as
  read-only SUBCOMMANDS (`git status`, `gh pr view`, `mise ls`, `codegraph explore`, …), `ls`/`wc`/
  `eza` whole, and `deny` (also guards the classifier path) for exec/write/escape flags (`rg --pre`,
  `fd -x/--exec`, `bat --pager`, `yq -i`, `git --output/--ext-diff/--no-index`, `git blame --contents`,
  agent-browser policy overrides and its `--init-script/--extension/--args/--enable` flags + env
  twins). `git diff`/`git blame` are NOT allowed: they read files outside the repo. NEVER allow a whole git/gh, package managers, runtimes, downloaders, deletes,
  file readers, `rtk` (proxies anything), `agent-browser` or `agent-desktop` — hook-enforced as an
  ALLOWLIST: the hook builds the template's new content, drops its `{{ }}` directives (keeping both
  if/else branches), parses it as JSON and checks every string in every `permissions.allow` (line
  layout doesn't matter). Each must be `<tool>(<form>:*)` with `ls`/`wc`/
  `printf`/`eza` whole or git/gh/mise/codegraph + a read-only subcommand (optional flags after it),
  or `mcp__codegraph__*`, so a new shell, `env`, `xargs`, `claude`, `chezmoi`, `ssh`, `Set-Content`,
  `npx …` or a pattern like `Bash(git push *)` is refused. Entries in `deny`/`ask` are never refused.
  Fail closed: content that doesn't parse, an allow entry with a directive in it, `range`/`with`, or
  any text-emitting directive other than `.chezmoi.homeDir` / `includeTemplate "agentmemory-port" .`
  inside a JSON string blocks the edit (other output could hold a `"` and inject entries).
  `git config` is NOT allowed (`--file`/`--blob` read any file) and `gh auth status` is, with
  `--show-token` / `-t` denied (they print the token).
  Write/exec rules a project needs go in ITS `.claude/settings.json` (or `settings.local.json`).
  **Three layers.** The allowlist pattern is ONE file,
  `.chezmoitemplates/allow-ok` (a Go regexp; the hook and the apply both read it).
  1. *Hook* (`.claude/hooks/never_rules.py`, edit time): the static check above (exit 2), and any
     edit of a settings source (any `.chezmoi*` file or directory, e.g. `.chezmoitemplates/**`, `.chezmoidata*`,
     `.chezmoiscripts/**`; any `dot_claude/{modify_,}settings.json`; every file under `.claude/hooks/`,
     `.claude/settings*.json`; not `run_*`) prints the `ask` decision, so the user approves it. A path matches by its resolved
     form (8.3, volume GUID, `::$DATA`), by file identity (a hard link to a source counts) and, when it resolves nowhere,
     by its name. It parses but never renders the proposed content and runs no chezmoi command.
     Anything that bypasses the hook (a shell `sed -i`) is caught only by `--scan`/apply.
  2. *Apply* (`modify_settings.json`): after the merge every `permissions.allow` entry that was not
     already in the live file must match `allow-ok`, else the apply `fail`s listing the entries.
     Live-only entries are kept unjudged (they are the user's).
  3. *`--scan`* (CI `lint`, and by hand): renders the sources for every os x dev_runtimes x ssh_server (empty
     config, temp state and destination; chezmoi reads the committed source and runs its templates) and
     judges the rendered allow list.
  Union merge: remove a dropped entry from the live file by hand too (or add it to `$retired`).
  Test what rtk auto-allows: `printf '{"tool_name":"Bash","tool_input":{"command":"git push"}}' | rtk hook claude`
  (`"permissionDecision":"allow"` = runs unchecked).
- **No `model` key**: picking "Default" in `/model` deletes the key, so a tracked value drifts.
- **`teammateMode: "in-process"`**: agent-team teammates stay in the lead's pane
  (no tmux here).
- **`~/.claude/CLAUDE.md` is managed** (`dot_claude/CLAUDE.md`): the `@RTK.md` import (so rtk
  finds it present) + the working rules (English by default, doc standards, `AGENTS.md` per
  project, one scope per piece of information, customer names (the sensitive-terms list,
  `dot_config/git/AGENTS.md`), replies, pasted text, one folder one session (a foreign folder's
  live session does the writing), model routing (rate the request, a below-Opus session hands work
  above its tier up to Opus; an agent given a brief just does it), tool choice, non-ASCII by bytes;
  kept current by `nvd-rules-review`, below) + the
  codegraph rule + the shell-tools rule (built-in Read/Grep/Glob first; rg/fd/… preferred if installed, never
  auto-allowed). `RTK.md` stays rtk-written and machine-local.
  It stays the user-level file: Claude Code reads no user-level `AGENTS.md`.
- **`~/.claude/rules/desktop.md` is managed** (`dot_claude/rules/desktop.md`; Claude Code loads every
  `~/.claude/rules/*.md` by itself): the browser rule (agent-browser, per-client profiles, policy,
  never Zen) + the desktop rule (agent-desktop has no policy, so it lists the apps it never drives).
  It follows the tools: applied with `cli_tools`, and on Linux only with `gui_apps` (`.chezmoiignore`; a
  headless server has no desktop). Any other file in `~/.claude/rules/` is machine-local and
  unmanaged: the home of a lesson about one machine (`nvd-rules-review` writes it there).

## Claude Code install
- Bootstrap part 2 installs it only when `claude` is missing, with the official native one-liners
  VERBATIM (`irm https://claude.ai/install.ps1 | iex`, `curl -fsSL https://claude.ai/install.sh |
  bash`) — they auto-update. **NEVER winget/brew/npm** (no auto-update; hook-enforced).
- On Windows it runs inside `& { … }` so the installer's `StrictMode`/`Stop` stay in its scope.
- It must exist before the plugin loop: that loop is guarded on `claude` and would never retry.
- The Codex CLI follows the same rule (vendor installer, never mise/npm): root `AGENTS.md` -> Tools.

## Marketplaces & plugins — the bootstrap installs what's missing, never updates
- **Install (part 2):** `marketplace add` for each `extraKnownMarketplaces` entry missing from
  `claude plugin marketplace list --json`, then `claude plugin install -y` for each missing
  `enabledPlugins` id. Both lists are local reads (zero network when complete). `-y` is required
  (no TTY). A failed call fails the script (Windows: `Invoke-Step`; Unix: `fail` + exit 1 at the end), so chezmoi retries it.
- **Updating is the user's, inside Claude — NOT `czu`** (`czu` = git pull + apply, i.e. install
  what's missing). Third-party marketplaces do NOT auto-update (below): `nvd-rules-review` runs
  `claude plugin marketplace update` and proposes each plugin update; by hand: the same, then
  `claude plugin update <id>` (`marketplace update` alone doesn't move installed plugin code),
  and `npx -y skills update -g -y` for skills. Don't re-add an update script to chezmoi.
- **`claude-plugins-official` IS declared** in `extraKnownMarketplaces`: a fresh box doesn't have
  it registered, and every `@claude-plugins-official` install would fail.
- Every third-party marketplace has `"autoUpdate": false` (plugin code runs with the user's rights: an
  update is read before it lands); the official one auto-updates by default. Claude's own `marketplace add`
  may drop the key on the first run; the merge puts it back.
- Id lists render from the template via `includeTemplate … | fromJson` (single source); the
  rendered ids are part 2's run_onchange fingerprint.
- **`false` in `enabledPlugins` = installed but OFF** (both loops ignore the value). To remove a
  plugin, delete its line AND `claude plugin uninstall` it. `ecc@ecc` and
  `cloudflare@cloudflare` are installed AND enabled everywhere like the rest; ECC's hooks run at
  `ECC_HOOK_PROFILE=standard` with GateGuard off (`ECC_GATEGUARD=off`), both in the managed `env`;
  its continuous-learning observer can't run on native Windows (it dies with the starting hook's
  Job Object), so part 2's hourly `ecc-learn` task runs the analysis there (`dot_local/bin/executable_ecc-learn`,
  idle gate off: Remote Control/ssh work looks idle; a `claude` shim isolates the unattended
  analyzer: `--setting-sources ""`, no MCP, no shell/web tools, Read of that project's folder and
  writes to its instinct folder only, `--permission-mode dontAsk`; the shim exits 1 unless exactly one
  argument is `Read,Write`, so a changed ECC flag fails instead of running unscoped); on Unix `dot_local/share/ecc-homunculus/config.json`
  turns ECC's own observer on (60 min). The global bucket (sessions outside a git repo) is skipped.
  `ECC_INSTINCT_CONFIDENCE_THRESHOLD=1` (managed `env`): ECC injects no instinct into sessions (its
  default is 0.7, up to 6); a lesson takes effect only as a rule the user approved in
  `nvd-rules-review`. Lower it (e.g. 0.9) once instincts prove good.
  ECC's rules aren't in the plugin — copy only what a project needs:
  `cp -r ~/.claude/plugins/cache/ecc/ecc/*/rules/{common,<lang>} .claude/rules/ecc/`
  (never globally: ~4.4k tokens per session).
- **Memory = agentmemory** (`agentmemory@agentmemory`, `dev_runtimes` only: its hooks + MCP bridge run
  `node`). **Plugin OFF for now (`false`)**: it hooked every tool call like ECC's observer and had
  distilled nothing after 65 sessions; Claude's own memory + ECC instincts cover the job. The
  server is registered only while the template says `true` (while `false`, part 2 stops and removes an
  existing logon task / systemd unit / LaunchAgent); `true` turns the plugin and the server back on. It replaced claude-mem (part 2 uninstalls `claude-mem@thedotmack` once; `~/.claude-mem/`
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

- **LSP plugins:** `typescript-lsp` (dev_runtimes) needs its server on PATH: mise
  `npm:typescript-language-server` + `npm:typescript` (`develop.toml`). `csharp-lsp` is
  machine-local, not curated: csharp-ls installs through a .NET SDK, and `lookPath "dotnet"` also
  finds runtime-only boxes. On a C# box: `mise use -g dotnet@10 dotnet:csharp-ls@0.28.0` (0.29.0's
  package lacks `DotnetToolSettings.xml`) and `claude plugin install csharp-lsp@claude-plugins-official`.
  A language only one project uses gets its LSP plugin project-scoped there
  (`claude plugin install <id> --scope project`), not here.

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
- npx is mise's node, so skills are part of the **`dev_runtimes` profile** (template-gated in both
  part 2s); on Unix the step tries PATH → `mise exec` → warn, on Windows a failure fails part 2.
  `~/.claude/skills/` is not chezmoi-managed, except `nvd-rules-review/` (`dot_claude/skills/`, below).
- `skillOverrides` turns off unused `mattpocock/skills` entries. A repo whose skills would ALL be
  off is dropped instead (humanizer, find-skills, taste-skill; part 2 has a one-shot
  `skills remove` for them).
- Update skills by hand: `npx -y skills update -g -y`. Remove a skill with `skills remove -g`, never `rm`
  — the lock (`~/.agents/.skill-lock.json`) would make `update` restore it.

## Rules review
- `dot_claude/skills/nvd-rules-review/` turns what sessions taught (auto-memory, agentmemory, ECC
  instincts) and the first-party plugins of `claude-plugins-official` into a numbered proposal,
  one target scope per item; it changes nothing the user hasn't approved.
- The reminder is the curated SessionStart hook (`startup` only): `dot_claude/hooks/nvd-rules-review-due.ps1`
  on Windows, `executable_nvd-rules-review-due.sh` on Unix, each OS-gated in `.chezmoiignore`. **Keep
  the two in sync.** Due when `~/.local/state/nvd-rules-review/last-review` (per machine; the skill
  writes it) is 30+ days old or missing, or once 5+ ECC instinct files are newer than it; silent
  in agent-team teammates (`CLAUDE_CODE_SESSION_ATTENDED=0`). An instinct promoted to a rule moves
  to `instincts/retired/`, so ECC stops injecting it into sessions.
- No scheduler and no headless run: an unattended review would need the write/exec permissions
  the read-only allow list forbids.

## Statusline
- Windows uses `dot_claude/statusline.ps1` (one hidden `pwsh.exe`); Unix uses
  `executable_statusline.sh`. Git Bash on Windows flashes a console on every render (MSYS
  `AllocConsole` bypasses `windowsHide`). **Keep the two in sync**; each is OS-gated in
  `.chezmoiignore`.
- Both print nothing in an agent-team teammate (`CLAUDE_CODE_SESSION_ATTENDED=0`; the lead has
  `1`). Not `CLAUDE_CODE_CHILD_SESSION` — a resumed lead has it too. The payload has no marker.
