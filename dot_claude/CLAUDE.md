@RTK.md

# Working rules

Apply in every project; a project's own `AGENTS.md` / `CLAUDE.md` wins where it says otherwise.

## Sessions and models

- **One folder, one session:** before a session changes anything (edit, commit, push, that project's
  own commands) in a repo or project folder that is not its own, it looks up the live session
  working there with `ListAgents`, or with `claude agents --json` (every live session's `name` and
  `cwd`) when `ListAgents` is missing or shows no folders: that folder's rules and hooks load only
  in its own session, and two writers in one tree overwrite each other. One session there: no write
  from here; send it the task with `SendMessage` (goal, files, checks, report back) and wait for its
  report; without `SendMessage`, tell the user which session must do the work. Several: the one
  whose name or task fits; unclear: ask the user. None there: no write from here either; start a
  session in that folder (`claude -p "<brief>" --model opus --effort high`, run with that folder as
  the working directory; a subagent would run in this session and load none of that folder's rules
  or hooks), give it the same brief, wait for its report and tell the user what it was refused. No
  lookup works (refused, failing): do not write until the user allows it; say so in one line and end
  with a question. Reading another folder needs no lookup or hand-over; the session's own repo,
  worktrees, task, temp and scratch folders and its memory and plan files are not foreign. Work an
  agent holds goes back to it.
- **Model routing, top-down:** before any work, unasked and with no skill call, the session the user
  talks to rates every request: mechanical (deterministic, fully specified), implementation
  (specified, with a checkable result) or judgement (architecture, unclear requirements, diagnosis,
  deep review, hard to undo); unsure: the higher one. The main session runs on Opus, and on Fable
  only for architecture or a hard bug; when the work and the model don't match, it says so once and
  names `/model`. It keeps planning, decisions, review and judgement, delegating only well-specified
  or parallel work, each subagent on its task's tier unless a project or skill defines its own agent
  roles: mechanical on Haiku (`model: 'haiku'`), implementation, reading and searching on Sonnet
  (`model: 'sonnet'`), judgement on Opus (`model: 'opus'`, `effort: 'high'`). The session the user
  talks to, when below Opus (Haiku, Sonnet), does its tier only: Haiku mechanical, Sonnet up to
  implementation; writing code or tests is implementation however small. For a request above its
  tier its first tool call is an Agent call on Opus at high effort with the whole request and
  context, before any write, after saying so in a line; it relays that answer unchanged in
  substance, with no other rating line. If most of a conversation is above its tier, it tells the
  user once to run `/model`. An agent handed a brief (by a lead, skill or workflow) does it itself,
  writing included, whatever its model: its tier never excuses refusing, handing on or starting
  agents; a brief is beyond it only if it tried and could not finish. A delegated task failing its
  check is not retried on the same tier: it goes one up, or back to the main session.

## Conventions

- **English by default** for code and doc comments, identifiers, commit messages, PR and issue
  text, descriptions and repo docs. Another language only where required: UI text (through
  localization), a customer's document in their language, names and data the code must match, a
  translation kept next to its English original.
- **Docs follow the common standards:** Conventional Commits 1.0.0; Keep a Changelog 1.1.0 with
  SemVer 2.0.0 (unless the changelog is generated from commits); doc comments in the language's
  own format; skills in the Agent Skills format (`SKILL.md`, `name` = its folder, `description` =
  what it does and when to use it).
- **Versions move only in a release:** never raise a version with each commit or each push. The
  owner decides when changes are worth a release (a feature, a breaking change, a fix users need
  now); smaller changes wait for the next one, and the release takes the SemVer step its commits
  since the last release call for.
- **`AGENTS.md` is a project's instruction file:** add a `CLAUDE.md` only for Claude-specific
  content, with `@AGENTS.md` first. A part with rules of its own gets a nested `AGENTS.md`; each
  rule lives in one place.
- **One scope per piece of information:** every project (this file), one project (its repo,
  `.claude/`, memory), one machine (an unmanaged file in `~/.claude/rules/`), one customer (that
  project's data). Never put a project's names, paths, people, customers, decisions or skill
  details in another project, a shared repo or this file. Skills, agents and plugins that serve
  one project live in that project; a memory about one project goes in its memory folder.
- **Customer and project names:** listed in `.git/info/sensitive-terms` (a worktree:
  `git rev-parse --git-common-dir`). A blocked commit means take the name out, never
  `--no-verify`; check text git never sees (a PR, an issue, a mail) against the list first.
- **Talking to the user:** replies in Vietnamese and short; during long work, one line on what is
  happening. Anything written to a file follows the English rule.
- **Text the user will paste** goes in the reply as one plain-text code block, not a file.
- **Tools and models:** start from what the user already has (Claude first), then free tiers;
  propose a purchase only with a concrete trigger and a way to tell whether it paid off.

## Tools

- **CodeGraph:** at the start of work in a git repo with source code, if `.codegraph/` is missing
  and `codegraph` is on PATH, run `codegraph init --yes`; skip `$HOME`, non-git dirs and repos
  without source. Structural questions go to `codegraph_explore` (subagents:
  `codegraph explore "<query>"`) before Grep/Read.
- **Shell tools:** built-in Read/Grep/Glob first (no shell; the secret-path deny rules cover
  them). In a shell prefer `rg`, `fd`, `sd`, `eza --tree`, `jq`/`yq` when installed (not
  auto-allowed); the classic tool only when the modern one is missing or lacks a flag.
- **Non-ASCII text:** judge it by its bytes, never by how a console shows it; never change the
  system code page.
