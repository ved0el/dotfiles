# AGENTS.md — git config + global hooks (dot_config/git/)

Scoped to `dot_config/git/` (applied with the `cli_tools` profile). Repo-wide rules: root `AGENTS.md`;
the "why" is in the commits (`git log -S`).

## Global hooks (`hooks/` → `~/.config/git/hooks`)
- **Wired by global `core.hooksPath` = the literal `~/.config/git/hooks`** (git expands `~`), set by
  bootstrap part 1 only if unset, inside its `cli_tools` gate: without `cli_tools` the dir is
  chezmoi-ignored, and a hooksPath to nothing turns off every repo's hooks. Another value set by
  hand wins; the bootstrap prints that the hooks stay off. NEVER create `dot_config/git/config`:
  on a box without `~/.gitconfig`, `git config --global` would write identity into that managed file.
- **Pass-throughs:** a global hooksPath hides `.git/hooks` for EVERY hook name, so each name git
  dispatches gets a hook that runs the repo's own `.git/hooks/<name>` (git-lfs pre-push etc.).
  Find it with `git rev-parse --git-common-dir` + `/hooks/<name>`, never `--git-path hooks` (that
  returns hooksPath: the hook calls itself). Excluded on purpose: `push-to-checkout` (its mere
  presence replaces git's built-in updateInstead), `reference-transaction` and `post-index-change`
  (fire on every ref/index write, an sh spawn each, slow on Windows; the latter on every prompt's
  `git status`), `proc-receive` (only with `receive.procReceiveRefs`; speaks a protocol),
  `fsmonitor-watchman` (not dispatched by name), `p4-*` (git-p4 only). A hook name new to the
  githooks doc: add it only if it is harmless when the repo has none and fires per command, not
  per ref/index write.
- **sensitive-terms** (`pre-commit`, `commit-msg` → `sensitive_terms.py`): the repo's list is
  `$(git rev-parse --git-common-dir)/info/sensitive-terms` (inside `.git`: never committed, shared
  by every worktree). One term per line, `#` = comment. A term matches as a substring after NFKC +
  casefold (full-width letters, `㈱`). The list, the message and each diff line are read as UTF-16
  when BOM'd (WinPS 5.1 `>`), else UTF-8, else cp932. No list = exit 0 before Python starts
  (Python is an optional profile); a list but no Python 3.8+ = blocked.
  - pre-commit checks staged paths and added lines; the diff runs with explicit prefix/colour/
    ext-diff/textconv flags so no user config changes its shape. It also prints possible names
    not listed yet (e-mails, `… Inc.`-style names, `…株式会社`); they never block.
  - commit-msg stops at the scissors line and skips `#` lines (git's editor template lists
    untracked file names there).
  - **NEVER print `--no-verify`** in any output: agents read hook output and take the hint.
  - Limits: `git commit --no-verify` skips every hook; a repo with its own `core.hooksPath`
    (husky etc.) bypasses this dir; binary files are not checked.
- **A tool that installs hooks into one repo** (`git lfs install`; `pre-commit install` and
  `lefthook install` refuse while a global hooksPath is set, so an npm `prepare` running one
  fails): hide the global config for that one command, `GIT_CONFIG_GLOBAL=/dev/null <tool> install`,
  so they land in `.git/hooks`, which the pass-throughs run. NEVER `lefthook install
  --reset-hooks-path` (its error suggests it: it unsets the global hooksPath) or `--force` (writes
  into this dir). git-lfs also writes global filter config, so it needs `--local` there:
  `GIT_CONFIG_GLOBAL=/dev/null git lfs install --local`. Check: in a temp repo, `GIT_CONFIG_GLOBAL=<temp file with hooksPath> git
  rev-parse --git-path hooks` = the global dir, `GIT_CONFIG_GLOBAL=/dev/null …` = `.git/hooks`.
  Never set hooksPath in the real global config to test.
- The hooks are extensionless sh scripts: LF via `.gitattributes`.
- Test: `python dot_config/git/hooks/sensitive_terms.py --selftest` (CI `lint`; runs the real hooks
  in a temp repo, must pass on native Windows and Linux).

## Other files
- `delta.gitconfig`: delta's config, wired by an `include.path` in the unmanaged `~/.gitconfig`
  (root `AGENTS.md` → delta).
