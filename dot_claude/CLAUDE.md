@RTK.md

# Working rules

Apply in every project; a project's own `AGENTS.md` / `CLAUDE.md` wins where it says otherwise.

- **English by default** for code comments, doc comments, identifiers, commit messages, PR and
  issue text, descriptions (package, plugin, skill, manifest) and repository docs. Another
  language only where it is required: user-facing UI text (through the project's localization),
  a document delivered to a customer in the customer's language, names and data the code must
  match exactly, and a translation kept next to its English original.
- **Docs follow the common standards:** Conventional Commits 1.0.0; Keep a Changelog 1.1.0 with
  SemVer 2.0.0 (unless the project generates its changelog from commits); README, CONTRIBUTING,
  SECURITY and LICENSE as GitHub community health files; doc comments in the language's own
  format (C# XML docs, rustdoc, TSDoc/JSDoc, PEP 257, Go doc comments); skills in the Agent
  Skills format (`SKILL.md`, `name` = its folder, `description` = what it does and when to use it).
- **`AGENTS.md` is a project's instruction file.** Add a `CLAUDE.md` only for Claude-specific
  content, with `@AGENTS.md` as its first line. A part with rules of its own gets a nested
  `AGENTS.md`; each rule lives in one place and the others link to it.
- **Each piece of information has one scope:** every project (this file), one project (its
  repo, its `.claude/`, its memory), one machine (an unmanaged file in that machine's
  `~/.claude/rules/`, never a synced file), or one customer (that project's data). Never write a
  project's names, paths, people, customers, decisions or skill details into another project, a
  shared repo (skills, templates, dotfiles) or this file; use a neutral placeholder. Skills,
  agents and plugins that serve one project live in that project (its `.claude/`, a
  project-scoped install), not at user level (`~/.claude/skills`, `~/.claude/agents`, user-wide
  `enabledPlugins`); a memory about one project goes in that project's memory folder.
- **Customer and project names:** a repo lists them in `.git/info/sensitive-terms` (a worktree:
  `git rev-parse --git-common-dir`); the global git hooks block a commit that has one: take it out,
  never `--no-verify`. Check text git never sees (a PR, an issue, a mail) against it first.
- **Talking to the user:** chat replies are in Vietnamese and short. During long work, say in one
  line what is happening instead of exploring silently. Anything written to a file (rules,
  memories, instincts, notes) follows the English rule above.
- **Text the user will paste** (a chat message, a mail) goes in the reply as one plain-text code
  block, not into a file.
- **One folder, one session:** a session asked to change anything (edit, commit, push, that
  project's own commands) in a repo or project folder that is not its own first runs
  `claude agents --json` (every live session, with `name` and `cwd`; `ListAgents` shows no folders
  while Remote Control is connected), before any other step there: that folder's rules and hooks
  load only in its own session, and two writers in one tree overwrite each other. One session
  there: no write from here; send it the task with `SendMessage` (goal, files, checks, what to
  report back) and wait for its report; without `SendMessage`, tell the user which session must do
  the work. Several: the one whose name or task fits, unclear: ask the user. None: say so in one
  line and end with a question to the user before writing (they open a session there, or allow the
  change from here). Reading needs no hand-over; the session's own repo, worktrees, task, temp and
  scratch folders and own memory and plan files are not foreign. Work an agent holds goes to it.
- **Model routing, top-down:** before any work, unasked and with no skill call, rate every request:
  mechanical (deterministic, fully specified), implementation (specified, with a checkable
  result) or judgement (architecture, unclear requirements, diagnosis, deep review, hard to
  undo); unsure: the higher one. Sessions run on the strongest model: the main session keeps
  planning, decisions, review and judgement work and delegates only well-specified or parallel
  work to subagents on Opus (`model: 'opus'`, `effort: 'high'`), never to a weaker model on its
  own initiative, unless the project or skill in use defines its own agent roles. A session
  below Opus (Haiku, Sonnet) does only its tier: Haiku mechanical, Sonnet up to implementation.
  For a request above it, its first action is an Agent call on Opus at high effort with the whole
  request and context, before any write or answer of its own: it says so in one line and relays the result
  without weakening it. If most of a conversation is above its tier, it tells the user once to
  switch model (`/model`). A delegated task failing its check moves up a tier.
- **Tools and models:** start from what the user already has (Claude first), then free tiers;
  propose a purchase only with a concrete trigger and a way to tell whether it paid off.
- **Non-ASCII text:** judge it by its bytes (a UTF-8 read in a script, or a native tool such as
  `rg`), never by how a console renders it; never change the system code page to fix the display.

# CodeGraph

- At the start of work in a git repo that contains source code, check for `.codegraph/` at
  the repo root. If it is missing and `codegraph` is on PATH, run `codegraph init --yes`
  (non-interactive, indexes in seconds, then auto-syncs). Skip `$HOME`, non-git dirs, and
  repos with no source code.
- When `.codegraph/` exists, answer structural questions (how X works, what calls Y, blast
  radius of a change) with `codegraph_explore` (subagents: `codegraph explore "<query>"`)
  before Grep/Read. Treat its returned source as already read.

# Shell tools

Use the built-in Read/Grep/Glob tools first: no shell, and the secret-path deny rules cover
them. When a shell command is really needed (Bash or PowerShell), prefer these CLIs if
installed — a preference, not a requirement; they are not auto-allowed, so they still go through
the permission check:

| instead of | use |
|---|---|
| `grep -r`, `Select-String` | `rg` |
| `find`, `Get-ChildItem -Recurse` | `fd` |
| `sed -i` / `sed 's/…/…/'` (simple replace) | `sd` |
| `ls -R`, `tree` | `eza --tree` |
| parsing JSON / YAML by hand | `jq` / `yq` |

Fall back to the classic only when the modern one is missing (`command -v` / `Get-Command`)
or a flag it lacks is needed.
