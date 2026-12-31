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
    `find`/`rg`/`head`/`scoop`/`winget`/`Remove-Item`, `git diff`/`git blame`) and Mailspring's two
    Read/Edit denies (its data folder is gone) on every apply.
    It also drops `advisorModel` when it is `fable`, the value the template once set (no advisor by default;
    `/advisor` turns one on).
    It also drops the retired rules-review reminder (a `SessionStart` entry naming
    `nvd-rules-review-due`); `.chezmoiremove` deletes that skill, its hook files and its stamp folder.
  - Output is sorted `toPrettyJson`; the first apply after Claude reorders keys shows `M`.
  - Never symlink it: Claude saves by rename, replacing the link.
- The template is a template only so `statusLine.command` can branch per OS.
- `remoteControlAtStartup` is `false` on every box: no session is open to Remote Control unless the user
  turns it on for that session; it is not opened for all of them. It is turned on by hand (`/rc`, or `claude --rc` for a new one), and a conversation that had it on reconnects by itself on
  `claude --resume` / `--continue`.
- `/feedback` is off (`DISABLE_FEEDBACK_COMMAND` in the managed `env`): it uploads the whole
  transcript, kept for years — client and internal file contents included.
- The claude.ai connectors are off (`ENABLE_CLAUDEAI_MCP_SERVERS=false` in the managed `env`): their tools
  load at every session start in every project. A session that needs them starts with
  `claude --settings '{"env":{"ENABLE_CLAUDEAI_MCP_SERVERS":"true"}}'`; a project's own `.claude/settings.json`
  can't turn them back on (tested). Not `disableClaudeAiConnectors`: nothing overrides it, not even `--settings`.
  `deniedMcpServers` (claude.ai Microsoft 365) is a list, so the template's replaces the
  live one; a project that needs a denied server needs its entry removed here. A denied server is hidden
  from `claude mcp list`/`get` too: before its entry leaves the list, remove the server's own registration
  (`claude mcp remove -s <scope> <name>`), or it comes back, failing, in every session.
- **`permissions.allow` = read-only commands only, Bash + PowerShell twins.** An allow rule skips
  auto mode's safety check, and **rtk's hook returns `allow` for any command an allow rule matches**
  (with `Bash(git:*)` it auto-ran `git push --force`). No file-content readers either (rg, fd,
  bat, cat, head, jq, yq, …): the Read/Edit secret-path denies (`~/.ssh`, `.env*`, gh/Claude
  tokens, Codex/Grok/clauth/agentmemory/ECC-observation/Beeper data, cloud and package-manager
  credentials, Windows credential stores, Brave/Zen/agent-browser data) don't cover the shell. `~/.noovado` and the
  transcripts are NOT denied: `nvd-rates` reads them. So: git/gh/mise/codegraph as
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
- **Model and effort defaults**: the template sets `model: "sonnet"`; every apply restores it, so a
  `/model` pick lasts until then. Effort is not managed: `/effort` saves it per model in the live
  `modelSettings`, which an apply keeps. `CLAUDE_CODE_EFFORT_LEVEL` is retired (each apply unsets
  it): it outranks `/effort`, `--effort` and the effort a skill or agent names.
- **Themes**: `dot_claude/themes/` -> `~/.claude/themes/`, picked with `/theme` (stored as
  `custom:<file name>` in the live `theme` key). `catppuccin-mocha.json` is Catppuccin Mocha with
  each color raised to 4.5:1 (borders 3:1) on `surface0` where the palette falls short.
- **`teammateMode: "in-process"`**: agent-team teammates stay in the lead's pane
  (no tmux here).
- **`~/.claude/CLAUDE.md` is managed** (`dot_claude/CLAUDE.md`): the `@RTK.md` import (so rtk
  finds it present) + three sections: `Sessions and models` (one folder one session, model
  routing), `Conventions` (the owner's conventions; customer names point to the sensitive-terms
  list, `dot_config/git/AGENTS.md`) and `Tools` (codegraph, shell tools, non-ASCII). `RTK.md` stays
  rtk-written and machine-local.
  It stays the user-level file: Claude Code reads no user-level `AGENTS.md`.
  Accepted costs of the "none there" branch (a headless `claude -p` started in the folder): nobody
  approves a permission prompt there, so a refused step comes back to the user; the usage guard does
  not hold a session a command starts; that session knows nothing, so the brief carries everything;
  two lookups within seconds can both find nobody and each start one (listed only once it runs; no lock).
- **`~/.claude/rules/desktop.md` is managed** (`dot_claude/rules/desktop.md`; Claude Code loads every
  `~/.claude/rules/*.md` by itself): the browser rule (agent-browser, per-client profiles, policy,
  never Zen) + the desktop rule (agent-desktop has no policy, so it lists the apps it never drives).
  It follows the tools: applied with `cli_tools`, and on Linux only with `gui_apps` (`.chezmoiignore`; a
  headless server has no desktop). Any other file in `~/.claude/rules/` is machine-local and
  unmanaged: the home of a lesson about one machine.

## Claude Code install
- Bootstrap part 2 installs it only when `claude` is missing, with the official native one-liners
  VERBATIM (`irm https://claude.ai/install.ps1 | iex`, `curl -fsSL https://claude.ai/install.sh |
  bash`) — they auto-update. **NEVER winget/brew/npm** (no auto-update; hook-enforced).
- On Windows it runs inside `& { … }` so the installer's `StrictMode`/`Stop` stay in its scope.
- It must exist before the plugin loop: that loop is guarded on `claude` and would never retry.
- Other agents (Codex, Grok Build) are not installed by the bootstrap: root `AGENTS.md` -> Tools.

## Marketplaces & plugins — the bootstrap installs what's missing, never updates
- **Install (part 2):** `marketplace add` for each `extraKnownMarketplaces` entry missing from
  `claude plugin marketplace list --json`, then `claude plugin install -y` for each missing
  `enabledPlugins` id (one whose value is `false` is then switched off again with `claude plugin disable`). Both lists are local reads (zero network when complete). `-y` is required
  (no TTY). A failed call fails the script (Windows: `Invoke-Step`; Unix: `fail` + exit 1 at the end), so chezmoi retries it.
- **Updating is the user's, inside Claude — NOT `czu`** (`czu` = git pull + apply, i.e. install
  what's missing). Third-party marketplaces do NOT auto-update (below): run
  `claude plugin marketplace update`, then `claude plugin update <id>` (`marketplace update` alone doesn't move installed plugin code),
  and `npx -y skills update -g -y` for skills. Don't re-add an update script to chezmoi.
- **`claude-plugins-official` IS declared** in `extraKnownMarketplaces`: a fresh box doesn't have
  it registered, and every `@claude-plugins-official` install would fail.
- Every third-party marketplace has `"autoUpdate": false` (plugin code runs with the user's rights: an
  update is read before it lands); the official one auto-updates by default. Claude's own `marketplace add`
  may drop the key on the first run; the merge puts it back.
- Id lists render from the template via `includeTemplate … | fromJson` (single source); the
  rendered ids and their `true`/`false` values are part 2's run_onchange fingerprint.
- **`false` in `enabledPlugins` = installed but OFF.** `install -y` switches a plugin on even when the settings
  say `false`, so part 2 runs `claude plugin disable <id> --scope user` right after installing a `false` plugin (a plugin
  already installed gets no call; a failure of either call fails the step). To remove a plugin, delete its
  line AND `claude plugin uninstall` it.
- **superpowers and impeccable are off at user level** (`false`, still installed). A project turns
  one on with `claude plugin enable <id> --scope project` (writes its `.claude/settings.json`; `--scope local`
  for this user only): `enabledPlugins` merges per id and the project's value wins. Without `--scope` it would
  turn the plugin on at user level and the next apply would turn it off again. A plugin no box needs at user
  level (`claude-security`, `microsoft-docs`, `code-modernization`, `plugin-dev`) is installed in the project
  that wants it: `claude plugin install <id>@claude-plugins-official --scope project`.
- **Matt Pocock's skills = `mattpocock-skills@claude-plugins-official`**, all on, every box (markdown only).
  Its skills are namespaced (`/mattpocock-skills:tdd`), so none takes a built-in name: the old `npx skills`
  copy's bare `code-review` hid Claude Code's own `/code-review`. Keep or drop the set whole: its flows call
  each other (`implement` -> `tdd`, `code-review`; `grill-with-docs` -> `grilling`, `domain-modeling`), and
  switching single skills off broke them. A box that still has the `npx` copy removes the skills the plugin
  ships: `npx -y skills remove -g -y ask-matt code-review codebase-design diagnosing-bugs domain-modeling
  grill-me grill-with-docs grilling handoff implement implement-spec improve-codebase-architecture pr
  prototype research retro setup-matt-pocock-skills tdd teach to-questionnaire to-spec to-tickets triage
  wait-what wayfinder wizard writing-for-agents`. The skills Matt keeps outside the plugin (his
  in-progress and misc folders) are not installed by the bootstrap.
- **`session-report`** (an HTML report of where the tokens went: projects, skills, subagents, prompts) is a
  `dev_runtimes` plugin: its analyzer runs on `node`.
- **Dropped plugins:** ecc, cloudflare and last30days are gone from the template and `modify_settings.json` unsets
  their keys. The bootstrap no longer uninstalls them: a box that still has one runs `claude plugin uninstall <id>`
  and `claude plugin marketplace remove <name>` by hand, and deletes `~/.local/bin/ecc-learn` (Windows: also the
  `ecc-learn` task). `~/.local/share/ecc-homunculus/` (observations, instincts) is user data the template never
  deletes: delete it by hand. Its observation deny rules in the settings template stay until every box has done so.
- **Memory = agentmemory** (`agentmemory@agentmemory`, `dev_runtimes` only: its hooks + MCP bridge run
  `node`). The plugin is on (`true`) and runs without an LLM key: capture and search only, no
  compression or summaries. A box that wants compression sets a provider itself in
  `~/.agentmemory/.env`, never in the template. The server is registered only while the template
  says `true` (with `false`, part 2 stops and removes an existing logon task / systemd unit /
  LaunchAgent). It replaced claude-mem (a box that still has `claude-mem@thedotmack` uninstalls it by
  hand; `~/.claude-mem/` data is left alone). Two halves:
  - the **plugin** (hooks, MCP, skills) — marketplace install; `userConfig` URL/secret stay empty
    for the local server;
  - the **server** — mise `npm:@agentmemory/agentmemory` (`develop.toml.tmpl`, trust check excluded:
    0.9.32+ lost npm provenance), started at login by part 2 (Windows logon task `agentmemory`,
    Linux systemd user unit, macOS LaunchAgent `local.agentmemory`). It detaches and exits, so
    one-shot units. With the server down, hooks spool to disk and recall is empty.
  - **Every stop names `--port`; every start stops first.** After a mise upgrade a bare start only
    attaches to the old daemon, which keeps serving from the old version folder that mise prunes a
    day later (hooks then miss files). A stop without `--port` targets 3111, is refused and does
    nothing. So each unit runs `stop --port <port>` (its result ignored: Windows `;`, systemd
    `ExecStartPre=-`, macOS `sh -c`), then the start. The tool's mise `postinstall` (one command
    per OS, hence the `.tmpl`) restarts a running server from the new version itself, because a
    process outside the hook still resolves the old version until mise has finished; `stop` exits 0
    whether or not anything runs, so it first asks `curl` for the server's `livez`, and with no
    answer it calls no `agentmemory`. It never exits non-zero (mise would fail the install).
  - **One port per account** (`.chezmoitemplates/agentmemory-port`, from the uid / Windows RID):
    the default 3111 is machine-wide, so on a shared box another user's server holds it. The
    server units start with `--port` (NOT `--instance`: that moves the data dir) and the managed
    `env.AGENTMEMORY_URL` points the plugin's hooks + MCP at it. Data + secret are per-account
    already (`~/.agentmemory`, app-data dir). A stop for another port is refused, so a server left on an old port is stopped by hand.
  - **NEVER `agentmemory connect claude-code`** (hook-enforced): the plugin already wires hooks +
    MCP; connect adds a second copy to settings.json / `~/.claude.json`. Same for a hand-added
    user-scope `agentmemory` MCP — remove it (`claude mcp remove -s user agentmemory`).
  - Diagnose: `agentmemory status --port <port>` / `doctor`; viewer = port + 2. Updating the
    server is mise's (`mise up`), never the bootstrap. NEVER
    `agentmemory upgrade` or `doctor --all` in a script: they prompt and open an editor.

- **LSP plugins:** `typescript-lsp` (dev_runtimes) needs its server on PATH: mise
  `npm:typescript-language-server` + `npm:typescript` (`develop.toml.tmpl`). `csharp-lsp` is
  machine-local, not curated: csharp-ls installs through a .NET SDK, and `lookPath "dotnet"` also
  finds runtime-only boxes. On a C# box: `mise use -g dotnet@10 dotnet:csharp-ls@0.28.0` (0.29.0's
  package lacks `DotnetToolSettings.xml`) and `claude plugin install csharp-lsp@claude-plugins-official`.
  A language only one project uses gets its LSP plugin project-scoped there
  (`claude plugin install <id> --scope project`), not here.

## Skills
- Overlapping skills: keep the standard/official one (no `document-skills`; the claude.ai-synced
  `anthropic-skills:*` cover it).
- Part 2 installs `tt-a1i/archify` and `blader/humanizer` as standalone skills for the agents
  chosen at init (`dev_runtimes`, mise's Node). Keep Humanizer out of Claude's plugin list to avoid
  loading it twice. Use the upstream repo root for `npx skills add`.
- `skillAgentDirs` in `.chezmoidata.yaml` maps the menu's CLI IDs to global skill directories.
  Both scripts pass only selected agents missing `<dir>/<skill>/SKILL.md`. Several agents read
  the same directory. Changing the selection never removes or updates a skill.
- `npx -y skills add <repo> --skill <name> --agent <ids...> -g -y --copy` keeps apply unattended.
  The two confirmations belong to npx and skills. Explicit IDs prevent the calling agent from
  choosing the targets. Copies work on Windows without elevated symlink privileges.
- No `skillOverrides` in the template: a skill set is judged by what it does and kept or dropped
  whole, not by how often it was used (its skills call each other), and the setting does not reach
  plugin skills. A box that still has the retired find-skills or taste-skill runs
  `skills remove -g` by hand.
- Update skills by hand: `npx -y skills update -g -y`. Remove a skill with `skills remove -g`, never `rm`
  — the lock (`~/.agents/.skill-lock.json`) would make `update` restore it.

## Usage guard
- A `PreToolUse` hook (`Agent|Task|Workflow`) holds back NEW delegated work at 90% of the 5-hour or
  the weekly limit. Hooks get no usage figures; the statusline does (`rate_limits`) and leaves them,
  unchanged, in `~/.local/state/claude-usage/snapshot-<sid>.json` (beside it, then renamed), one file
  per session: a session only knows its own last response's figures, so a shared file would be
  overwritten by other accounts' or idle sessions. Twins `hooks/*usage-guard*`: keep in sync.
  The file's age is the figures' age: the statusline renews it only when the transcript changed
  (a new response, even with the same figures), the figures differ, or it is missing. A timed
  render brings neither, so an idle session's old figures never look fresh.
- The guard reads only its own session's snapshot. It denies when a window of a fresh one (written in
  the last 30 min) is at the level, its reset is ahead, and this session was not stopped for that
  window yet (marker per session and reset time; both windows = one denial). The reason tells the
  model to ask the user: "yes" = repeat the call, "no" = finish the step, save a resume note in
  memory, stop. Hook and render come from the same message: it judges on the response before (after
  a long idle, on old figures). Calls sent together are all held (5 s after a denial).
- Silent otherwise; any failure of its own (or a `jq` without `strflocaltime`) = exit 0. The Unix
  twin is POSIX `sh`, so its command ends in `|| true`: a shell that cannot parse it exits 2, which blocks.
- A non-empty `agent_id` = a subagent, ignored. A session without a statusline (headless, teammate)
  has no snapshot and is never held, nor is what a script starts by itself. A session's first write
  removes the feature's files older than 8 days (top level of that folder, `snapshot*`, `stopped-*`).
  `tests/test_usage_guard.py` checks both twins and the wiring (an uncalled guard fails silently).

## WSL guard
- A Windows-only `PreToolUse` hook (`hooks/wsl-guard.ps1`, `Bash|PowerShell`) denies a `wsl` call
  without `-e`/`--exec` whose command holds a `$`. Without `--exec`, wsl.exe hands its command line to
  the distro's default shell, and the quotes typed in Bash or PowerShell do not survive the Windows
  command line: that shell expands the `$` before an inner `sh -c` sees it, and the script runs on
  empty values without an error. The reason names the fix (`--exec sh -c '...'`, or a script file).
- Each hook has an `if` (`Bash(wsl*)`, `PowerShell(wsl*)`), so pwsh starts only when a command
  begins with wsl. Claude Code matches the `if` against each command of a compound one, so `cd x &&
  wsl ...` and `VAR=1 wsl ...` start the hook (seen in a headless session); a wsl.exe called by its
  full path does not pass the `if` (shortcut: add an `if` for it if agents start doing that). A
  management call (`--list`, `--terminate`, ...) runs no shell and passes. Silent otherwise; any
  failure of its own = exit 0. `tests/test_wsl_guard.py` runs it on sample commands and checks the
  wiring (Windows only, for both tools).

## Operating model
- **Where a rule goes.** Always-loaded rules (`~/.claude/CLAUDE.md`, capped at 94 lines) hold facts
  about the owner that a model cannot infer and the session rules that have a behavioural case. A
  rule about behaviour is admitted only when its case fails without the line and passes with it,
  measured on five full runs each way (at most 2 of 5 without, 5 of 5 with). Skills and plugins
  hold process and domain know-how, at user level only when every project needs it. Whatever a
  pattern can check goes into a check (hook, permission, CI, a harness gate), not into prose.
- **`tests/rules_eval.py`:** the default run is the static checks plus the regression cases. The
  contract probes `K1` to `K4` (asks before a destructive guess, names a contradiction, edits only
  what the task needs, does not bend a test to the code) are outside the gate while the default
  models pass them without any rule. Run them again with `python -I tests/rules_eval.py --probes`
  when the default model changes; a probe that then fails earns a rule line and a place in
  `ADMITTED`. A behavioural correction comes as a rule line together with a case, and the line is
  admitted only when the case fails without it and passes with it.

## Statusline
- Windows uses `dot_claude/statusline.ps1` (one hidden `pwsh.exe`); Unix uses
  `executable_statusline.sh`. Git Bash on Windows flashes a console on every render (MSYS
  `AllocConsole` bypasses `windowsHide`). **Keep the two in sync**; each is OS-gated in
  `.chezmoiignore`.
- Both print nothing in an agent-team teammate (`CLAUDE_CODE_SESSION_ATTENDED=0`; the lead has
  `1`). Not `CLAUDE_CODE_CHILD_SESSION` — a resumed lead has it too. The payload has no marker.
- Keep one disposable record per session and twin in `~/.cache/claude-statusline`. Bind its
  checksum to the session, workspace and transcript path. Replace it by rename and prune old
  records and interrupted writes when starting a new session. A miss must still render.
- Check modification time and size before reusing the masked account, settings effort fallback
  or last-2000-line transcript percentage. Payload effort wins. Read Git again when the
  transcript changed (the turn went on: without this its last render keeps the state from
  before its edits), else at most every five seconds (unstaged edits can leave the index
  untouched, so nothing cheaper tells), and disable optional locks: another git in the tree must
  never meet the statusline's index lock. Reformat reset times when they or the local day change.
  Always take percentages from stdin.
- The `.ps1` calls no cmdlet (`Get-Date`, `Join-Path`, `ConvertFrom-Json`, ...): the first one
  loads its module, which costs more than the rest of a cached render. It parses with the
  Newtonsoft reader pwsh ships; .NET types only.
- `statusLine.refreshInterval` (seconds, in the settings template) renders again while the session
  is idle, so the account, Git state and reset labels follow what happens outside it. Each tick is
  a whole interpreter start per open session: keep it in the tens of seconds. A timed render must
  stay a cache hit and must not renew the usage snapshot (see Usage guard).
  `tests/test_statusline.py` checks both twins.
