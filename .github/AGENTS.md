# AGENTS.md — CI (.github/) + Renovate

Scoped to `.github/workflows/*` and the root `renovate.json`. The "why" behind each rule is in
its commit (`git log -S`).

## Workflows
- **`lint.yml`** (every push/PR, skips `*.md`-only): renders every `run_onchange_after_*`
  script, `apply --dry-run`, NEVER-rules `--selftest` + `--scan` (run as `python3 -I`, isolated mode), the sensitive-terms git hooks
  `--selftest` (`dot_config/git/AGENTS.md`), `tests/test_usage_guard.py` (both usage-guard twins and
  their wiring; needs `pwsh`, `sh`, `bash`, `jq`, chezmoi; `dot_claude/AGENTS.md` -> Usage guard), `tests/test_statusline.py`
  (both statusline twins: the cache and the snapshot's renewal; needs `pwsh`, `bash`, `jq`, `git`; `dot_claude/AGENTS.md` -> Statusline), `tests/test_clauth_daemon.py` (clauth's daemon set-up per OS, against
  fakes; needs chezmoi, `sh`, `pwsh`), `tests/test_wsl_guard.py` (the WSL guard on sample commands and
  its Windows-only wiring; needs `pwsh`, chezmoi; `dot_claude/AGENTS.md` -> WSL guard), `tests/test_git_orphans.py`
  (one pass of the git-orphans reaper against fake processes; needs `pwsh`). `--scan` renders the Claude settings with chezmoi, so
  the install step pins its version (`-t vX.Y.Z`; bump it together with a render check).
- **`e2e.yml`**: real `chezmoi init --apply` on ubuntu x64, ubuntu arm64 (the Raspberry Pi's
  only check for missing linux-arm64 assets), macOS and Windows. **Path-filtered** to what changes
  installs: `run_*`, `.chezmoi*` (incl. `.chezmoitemplates/`), mise manifests, the sheldon
  plugin list, `dot_claude/modify_settings.json`, the workflow. A new file the bootstrap reads
  goes into `paths`. After the last apply each runner checks clauth's daemon autostart (Windows the task,
  macOS `launchctl print`, Linux x64 the enabled unit, or no unit file when the runner has no systemd user
  session; arm64 nothing); Windows also part 2's `git-orphans` task. Also weekly (every mise tool is `latest`) and `workflow_dispatch`.
- Both cancel a superseded run.
- **The verify step prints `chezmoi status` + `diff` before failing** — bare `chezmoi verify`
  exits 1 silently. Read that step's log first. All three run `--exclude scripts`: a `run_after_`
  script (Windows `15-git-bash-path`) runs on every apply, so it is always "pending" — not drift.
- **Keep `GITHUB_TOKEN` exported in e2e**: mise resolves `github:`/`aqua:` tools through the API,
  and unauthenticated shared-IP runners hit the 60/hour limit mid-install.
- **Run 1 is stage 1 only** (`.chezmoitemplates/bootstrap-ready`): a "Manual step" writes what a
  re-login / new terminal would give into `$GITHUB_ENV` (`SHELL` = zsh; Windows: the User `SCOOP`),
  then "Stage 2 apply" installs the rest. Never exempt CI from the gate: the transition is the test.
- **The third `chezmoi apply --force` before verify is required**: `claude plugin marketplace
  add` drops a new marketplace's `autoUpdate` from the live settings on the first run only; the
  third apply (= the next `cza`) restores it and proves the bootstrap does not re-run.
- **`e2e-windows` runs its steps in `pwsh` on purpose** — it reproduces the PSModulePath leak the
  bootstrap guards against. Don't switch it to `powershell`.

## Renovate (`renovate.json`)
- Updates GitHub Actions only (`enabledManagers: ["github-actions"]`); no Dependabot; mise tools
  stay `latest`/`lts`. Needs the Mend Renovate app installed.
- Lives at the repo root and MUST stay in `.chezmoiignore` (`chezmoi managed | grep -c renovate`
  → 0).
- `helpers:pinGitHubActionDigests`: `uses:` pinned by SHA + `# vX.Y.Z`. Dependency Dashboard on.
- Minor/patch/digest are grouped and merged by RENOVATE after all checks pass
  (`platformAutomerge: false`, `automergeType: pr`); majors wait for a human.
  - **NOT GitHub-native automerge**: no branch protection/required checks, so it would merge
    before CI.
  - **NOT `automergeType: branch`**: CI only runs on `main` pushes and PRs, so there'd be no checks.
- `minimumReleaseAge: 3 days` (supply-chain cooldown).
- Validate: `npx -y --package renovate -- renovate-config-validator renovate.json`.
