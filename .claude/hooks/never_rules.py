#!/usr/bin/env python3
"""PreToolUse guard for this repo's NEVER rules (see AGENTS.md and the nested AGENTS.md files).

Hook mode (stdin = Claude Code hook JSON): exit 2 + stderr blocks the edit and tells Claude why.
Only ADDED, non-comment lines are checked, so docs and "# never do X" comments stay legal. The Claude
settings template is the exception: its whole new content is parsed and `permissions.allow` judged.
An edit of any settings source (SETTINGS_SOURCE) additionally answers `ask`: the user approves it. The hook
never renders proposed content (chezmoi functions can run commands).
  --scan      check every tracked file as if it were newly written, and render the settings for every
              os x develop x sshd and judge the rendered allow list (CI: the repo must be clean; needs chezmoi)
  --selftest  run the built-in cases
Keep each rule's text in sync with the AGENTS.md section it points to.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

SOURCE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# (id, file regex on the repo-relative path, line regex, message)
RULES = [
    ("mise-env", r"",
     r"(export\s+|\$env:|setx\s+|^\s*)MISE_(GLOBAL_CONFIG_FILE|CONFIG_DIR)\s*=|setx\s+MISE_(GLOBAL_CONFIG_FILE|CONFIG_DIR)\b"
     r"|SetEnvironmentVariable\(\s*['\"]MISE_(GLOBAL_CONFIG_FILE|CONFIG_DIR)['\"]\s*,\s*(?!\s|\$null)",
     "NEVER set MISE_GLOBAL_CONFIG_FILE / MISE_CONFIG_DIR: it silently stops mise's conf.d discovery "
     "outside $HOME. Only unset/remove them. See dot_config/mise/AGENTS.md."),
    ("pwsh-path", r"^\.chezmoi\.toml\.tmpl$",
     r"lookPath\s+\"pwsh\"|[\\/]pwsh(\.exe)?[\"']",
     "NEVER bake an absolute pwsh path into .chezmoi.toml.tmpl: pwsh moves between install sources. "
     "[cd] uses bare `pwsh`, [interpreters.ps1] the fixed WinPS 5.1 path. See AGENTS.md -> OS gate."),
    ("conhost-headless", r"^(run_.*|dot_config/komorebi/.*)$",
     r"conhost(\.exe)?['\"]?\s+--headless|-Execute\s+['\"]?conhost|['\"]--headless\s",
     "NEVER run a logon task/launcher under `conhost.exe --headless` (any spelling: inline, "
     "`-Execute 'conhost.exe'`, or an '--headless ...' argument string): it dies with 0x80070003 at "
     "LOGON while working on demand. Use pwsh/powershell -WindowStyle Hidden. See dot_config/komorebi/AGENTS.md."),
    ("agentmemory-connect", r"^run_",
     r"agentmemory(@\S+)?\s+connect",
     "Do NOT add `agentmemory connect`: the marketplace plugin already ships its hooks + MCP, and "
     "connect writes a second copy into the managed settings.json / ~/.claude.json (double capture, "
     "every tool twice). See dot_claude/AGENTS.md."),
    ("claude-install", r"^run_",
     r"winget\s+install.*Anthropic\.ClaudeCode|brew\s+install\s+--cask\s+claude-code"
     r"|npm\s+(i|install)\s+(-g|--global)\s+@anthropic-ai/claude-code",
     "Install Claude Code only with the native one-liner: winget/brew/npm installs do NOT auto-update. "
     "See dot_claude/AGENTS.md."),
    ("nanazip", r"^run_",
     r"use_external_7zip|scoop\s+install[^\n]*\bnanazip\b",
     "Do NOT re-add NanaZip / use_external_7zip to the bootstrap: the extractor is installed by hand. "
     "See AGENTS.md -> Tools split."),
    ("fzf-tab-menu", r"^dot_config/zsh/",
     r"zstyle[^\n]*\bmenu\s+select\b",
     "fzf-tab REQUIRES `zstyle ':completion:*' menu no`, never `menu select`. See AGENTS.md -> Tools split."),
    ("yasb-hex-alpha", r"^dot_config/yasb/.*\.css$",
     r"#[0-9a-fA-F]{8}\b",
     "Write yasb alpha as rgba(), NEVER 8-digit hex: yasb 2.0.7 passes #RRGGBBAA to Qt raw, which reads "
     "it alpha-first. See dot_config/yasb/AGENTS.md."),
]
COMMENT = re.compile(r"^\s*(#|//|;|<#|\{\{-?\s*/\*)")

# claude-allow-risky: the settings template is parsed, not scanned by line (layouts fooled a line scan).
SETTINGS = r"^\.chezmoitemplates/claude-settings\.json$"
# Every `permissions.allow` string must fullmatch the pattern in .chezmoitemplates/allow-ok: the one copy,
# also read by dot_claude/modify_settings.json at apply time (Go regexp, so ASCII classes). Missing = refuse all.
try:
    with open(os.path.join(SOURCE, ".chezmoitemplates", "allow-ok"), encoding="utf-8") as _f:
        ALLOW_OK = re.compile(_f.read().strip(), re.ASCII)
except (OSError, re.error):
    ALLOW_OK = re.compile(r"(?!)")
ALLOW_MSG = ("NEVER allow-list a command outside the read-only allowlist (ls, wc, printf, eza whole; git, gh, "
             "mise, codegraph as read-only subcommands only): an allow rule skips auto mode's safety check, and "
             "rtk's hook auto-allows whatever it matches, so a file reader, writer, installer, shell, downloader, "
             "deleter or logged-in browser must never match. Read/Write/exec rules a project needs go in ITS "
             "settings. See dot_claude/AGENTS.md -> Settings.")
# Directives that emit nothing: comments, if/else/end, variable assignment. range/with/`else with` rebind
# `.`, so `.chezmoi.homeDir` inside them could emit anything: refused like any other directive.
SILENT = re.compile(r"\{\{-?\s*(/\*|if\b|else\s*(if\b|-?\}\})|end\s*-?\}\}|\$\w+\s*:?=)")
# The only text-emitting directives allowed, and only inside a JSON string: their output can't hold `"` or
# `\`, so it can't close the string and inject entries. Any other emitting directive blocks the edit.
EMIT_OK = re.compile(r'\{\{-?\s*(\.chezmoi\.homeDir|includeTemplate\s+"agentmemory-port"\s+\.)\s*-?\}\}')
# Where Go ends a directive: a `}}` inside a comment or a "…", `…`, '…' literal does not end it.
GO_COMMENT = re.compile(r"\{\{(-\s)?\s*/\*.*?\*/\s*(\s-)?\}\}", re.S)
GO_ACTION = re.compile(r"""\{\{(?:"(?:\\.|[^"\\])*"|`[^`]*`|'(?:\\.|[^'\\])*'|[^"`'}]|\}(?!\}))*\}\}""", re.S)
TEMPLATED = "{{templated}}"  # stands in for emitted text inside a string: never an allowlisted form


class Pairs(list):
    """A JSON object as its (key, value) pairs: a duplicated key keeps every value, so each is judged."""


def settings_json(text):
    """The template with its {{ }} directives removed, parsed to Pairs. Raises ValueError (callers fail closed).
    Both branches of an if/else are kept; a directive that emits text outside a JSON string is refused,
    since what it emits cannot be judged."""
    out, i, in_str = [], 0, False
    while i < len(text):
        if text.startswith("{{", i):
            comment = re.match(r"\{\{(-\s)?\s*/\*", text[i:])
            m = (GO_COMMENT if comment else GO_ACTION).match(text, i)
            if not m:
                raise ValueError(f"unclosed directive at `{text[i:i + 40]}`")
            d = m.group(0)
            if not SILENT.match(d):
                if not (in_str and EMIT_OK.fullmatch(d)):
                    raise ValueError(f"`{d}` emits text the hook can't judge (allowed: .chezmoi.homeDir and "
                                     "includeTemplate \"agentmemory-port\" ., inside a JSON string)")
                out.append(TEMPLATED)
            i = m.end()
            continue
        c = text[i]
        if in_str and c == "\\":
            out.append(text[i:i + 2])
            i += 2
            continue
        in_str ^= c == '"'
        out.append(c)
        i += 1
    doc = json.loads("".join(out), object_pairs_hook=Pairs)
    if not isinstance(doc, Pairs):
        raise ValueError("top level is not an object")
    return doc


def allow_violations(text):
    try:
        allow = []
        for k, perms in settings_json(text):
            if k == "permissions":
                if not isinstance(perms, Pairs):
                    raise ValueError("permissions is not an object")
                for k2, a in perms:
                    if k2 == "allow":
                        if type(a) is not list:
                            raise ValueError("permissions.allow is not an array")
                        allow += a
    except ValueError as e:
        return [("claude-allow-risky", "(file)",
                 f"Blocked: the new content can't be checked ({e}). It must be valid JSON once its {{{{ }}}} "
                 "directives are removed, so every permissions.allow entry can be judged.")]
    return [("claude-allow-risky", json.dumps(a), ALLOW_MSG) for a in allow
            if not (isinstance(a, str) and ALLOW_OK.fullmatch(a))]


def violations(rel, lines):
    rel = rel.replace("\\", "/")
    if rel.endswith(".md"):  # docs describe the rules; never police prose
        return []
    if rel.endswith(".css"):  # multi-line /* */ comments
        lines = re.sub(r"/\*.*?\*/", "", "\n".join(lines), flags=re.S).splitlines()
    out = []
    for rid, fre, lre, msg in RULES:
        if not re.search(fre, rel):
            continue
        for line in lines:
            if not COMMENT.match(line) and re.search(lre, line):
                out.append((rid, line.strip(), msg))
                break
    return out


def apply_edits(text, inp):
    """The file after an Edit/MultiEdit, as Claude Code would write it."""
    for e in inp.get("edits") or [inp]:
        old, new = e.get("old_string", ""), e.get("new_string", "")
        if old not in text:
            raise ValueError("old_string is not in the file")
        text = text.replace(old, new) if e.get("replace_all") else text.replace(old, new, 1)
    return text


def added_lines(tool, inp):
    if tool == "Write":
        return inp.get("content", "").splitlines()
    edits = inp.get("edits") or [inp]
    new = []
    for e in edits:
        old = set(e.get("old_string", "").splitlines())
        new += [l for l in e.get("new_string", "").splitlines() if l not in old]
    return new


def managed_target(path):
    """A $HOME file with a source file of the same name -> that source path, else None. By name only: the hook
    runs no chezmoi (it renders `.chezmoiignore` as a template, which can run commands).
    shortcut: dot_ on every part, modify_/executable_/private_/readonly_ and .tmpl on the file only; exact_/
    private_ directories and ignored repo files are not modelled, upgrade when one is edited in $HOME."""
    home = os.path.abspath(os.path.expanduser("~"))
    p = os.path.abspath(path)
    nc = os.path.normcase
    if not nc(p).startswith(nc(home) + os.sep) or nc(p).startswith(nc(ROOT) + os.sep):
        return None
    parts = [("dot_" + c[1:] if c.startswith(".") else c) for c in os.path.relpath(p, home).split(os.sep)]
    for pre in ("", "modify_", "executable_", "private_", "readonly_"):
        for suf in ("", ".tmpl"):
            f = os.path.join(SOURCE, *parts[:-1], pre + parts[-1] + suf)
            if os.path.isfile(f):
                return f
    return None


# Files that feed the rendered ~/.claude/settings.json; an edit of one is the user's call (`ask`).
SETTINGS_SOURCE = re.compile(
    r"(^|/)(\.chezmoitemplates/(claude-settings\.json|agentmemory-port|allow-ok)|dot_claude/(modify_)?settings\.json"
    r"|\.chezmoidata\.[^/]+|\.chezmoidata/.+|\.chezmoi\.(toml|yaml|json)\.tmpl|\.chezmoiroot|\.chezmoiignore"
    r"|\.chezmoiexternal\.[^/]+|\.chezmoiremove|\.chezmoiscripts/.+)$", re.I)
# This repo's own guard: the hook and its settings (matched on the repo-relative path only). run_* scripts are
# NOT asked about: they are edited often and are not a settings source.
REPO_SOURCE = re.compile(r"^\.claude/(hooks/never_rules\.py|settings[^/]*\.json)$", re.I)


SETTINGS_TPL = re.compile(r"(^|/)\.chezmoitemplates/claude-settings\.json$", re.I)


def canonical(path):
    """The path as the OS resolves it (long name, real case, drive form: 8.3, volume GUID, GLOBALROOT and a
    ::$DATA stream all name the same file), else as given."""
    path = re.sub(r"::\$DATA$", "", path, flags=re.I)
    try:
        return os.path.realpath(path)
    except (OSError, ValueError):
        return path


ROOT = canonical(SOURCE)
FIXED = [".chezmoitemplates/claude-settings.json", ".chezmoitemplates/agentmemory-port", ".chezmoitemplates/allow-ok",
         "dot_claude/modify_settings.json", "dot_claude/settings.json", ".chezmoiroot", ".chezmoiignore",
         ".chezmoiremove", ".chezmoi.toml.tmpl", ".chezmoi.yaml.tmpl", ".chezmoi.json.tmpl",
         ".claude/hooks/never_rules.py", ".claude/settings.json", ".claude/settings.local.json"]
GLOBS = [".chezmoidata.*", ".chezmoidata/**", ".chezmoiexternal.*", ".chezmoiscripts/**"]


def file_id(path):
    """(device, inode): equal for hard links of one file, else None."""
    try:
        s = os.stat(path)
    except (OSError, ValueError):
        return None
    return (s.st_dev, s.st_ino) if s.st_ino else None


def source_ids():
    """File identities of the existing settings sources in this tree: a hard link to one is that source."""
    paths = [os.path.join(SOURCE, f) for f in FIXED]
    for g in GLOBS:
        paths += glob.glob(os.path.join(glob.escape(SOURCE), g), recursive=True)
    return {i for i in map(file_id, paths) if i}


def ask(path):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "ask",
        "permissionDecisionReason": f"{os.path.basename(path)} is a settings source ({path}): it renders into "
                                    "~/.claude/settings.json and every machine's permissions. Review the change "
                                    "before it is written. See dot_claude/AGENTS.md -> Settings."}}))


def hook():
    data = json.load(sys.stdin)
    tool, inp = data.get("tool_name", ""), data.get("tool_input") or {}
    given = inp.get("file_path", "")
    if not given:
        return 0
    path = canonical(given)
    src = managed_target(path)
    if src:
        print(f"{path} is chezmoi-managed and `apply` overwrites it. Edit the source instead: {src} "
              "(then `chezmoi apply`). See AGENTS.md -> Commands.", file=sys.stderr)
        return 2
    norm = lambda p: p.replace("\\", "/")  # noqa: E731
    ident = file_id(path)
    settings_src = any(SETTINGS_SOURCE.search(norm(p)) for p in (path, given)) or (
        ident is not None and ident in source_ids())
    try:
        rel = os.path.relpath(path, ROOT)
    except ValueError:  # other drive on Windows
        rel = ".."
    inside = not rel.startswith("..")
    settings_src = settings_src or (inside and bool(REPO_SOURCE.search(norm(rel))))
    found = violations(rel, added_lines(tool, inp)) if inside else []
    if any(SETTINGS_TPL.search(norm(p)) for p in (path, given)) or (
            ident is not None and ident == file_id(os.path.join(SOURCE, FIXED[0]))):
        try:
            if tool == "Write":
                text = inp.get("content", "")
            else:
                with open(path, encoding="utf-8") as f:
                    text = apply_edits(f.read(), inp)
            found += allow_violations(text)
        except (OSError, UnicodeDecodeError, ValueError) as e:  # fail closed
            found.append(("claude-allow-risky", "(file)", f"Blocked: can't build the edited file to check it ({e})."))
    for rid, line, msg in found:
        print(f"[never-rules:{rid}] {rel}: `{line}`\n{msg}", file=sys.stderr)
    if found:
        return 2
    if settings_src:
        ask(path)
    return 0


# Live file the scan renders against: retired broad entries must be dropped, so none reaches the judge.
LIVE = {"permissions": {"allow": ["Bash(git:*)", "PowerShell(Remove-Item:*)", "Bash(npx:*)"]}}
COMBOS = [(o, d, s) for o in ("windows", "linux", "darwin") for d in (False, True) for s in (False, True)]


def render_violations():
    """Render ~/.claude/settings.json from the sources for every os x develop x sshd (empty config, temp
    state and destination: chezmoi writes only there; it reads the source, and templates run as committed) and judge each rendered
    permissions.allow. Scan only: rendering runs the templates, so never feed it unapproved content."""
    tmp, procs, found = tempfile.mkdtemp(prefix="never-rules-"), [], []
    try:
        t = tmp.replace("\\", "/")
        open(os.path.join(tmp, "chezmoi.toml"), "w").close()
        for i, (o, d, s) in enumerate(COMBOS):
            live = f"{t}/d{i}/.claude/settings.json"
            os.makedirs(os.path.dirname(live))
            with open(live, "w", encoding="utf-8") as f:
                json.dump(LIVE, f)
            procs.append((f"os={o} develop={str(d).lower()} sshd={str(s).lower()}", subprocess.Popen(
                ["chezmoi", "--config", f"{t}/chezmoi.toml", "--persistent-state", f"{t}/s{i}.boltdb",
                 "--cache", f"{t}/c{i}", "--source", SOURCE.replace("\\", "/"), "--destination", f"{t}/d{i}",
                 "--override-data", json.dumps({"chezmoi": {"os": o}, "develop": d, "sshd": s}), "cat", live],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                encoding="utf-8", errors="replace")))
        for label, p in procs:
            out, err = p.communicate(timeout=120)
            if p.returncode:
                found.append(("claude-allow-risky", label, f"render failed: {err.strip()[:300]}"))
                continue
            try:
                allow = json.loads(out)["permissions"]["allow"]
                assert type(allow) is list
            except (ValueError, KeyError, TypeError, AssertionError):
                found.append(("claude-allow-risky", label, "no permissions.allow array in the render"))
                continue
            found += [("claude-allow-risky", f"{json.dumps(a)} ({label})", ALLOW_MSG) for a in allow
                      if not (isinstance(a, str) and ALLOW_OK.fullmatch(a))]
    except (OSError, subprocess.TimeoutExpired) as e:  # chezmoi missing or hung: fail closed
        found.append(("claude-allow-risky", "(render)", f"can't render the settings to check them ({e})"))
    finally:
        for _, p in procs:
            if p.poll() is None:
                p.kill()
                p.communicate()
        shutil.rmtree(tmp, ignore_errors=True)
    return found


def scan():
    files = subprocess.run(["git", "-C", SOURCE, "ls-files"], capture_output=True, text=True, check=True).stdout.split()
    bad = 0
    for rel in files:
        if rel == ".claude/hooks/never_rules.py":  # its selftest cases ARE violations
            continue
        try:
            with open(os.path.join(SOURCE, rel), encoding="utf-8") as f:
                text = f.read()
        except (UnicodeDecodeError, OSError):
            continue
        for rid, line, msg in violations(rel, text.splitlines()) + (
                allow_violations(text) if re.search(SETTINGS, rel) else []):
            print(f"{rel}: [{rid}] `{line}`", file=sys.stderr)
            bad += 1
    for rid, what, msg in render_violations():
        print(f"(rendered settings): [{rid}] {what}: {msg}", file=sys.stderr)
        bad += 1
    return 1 if bad else 0


def selftest():
    bad = [
        ("dot_config/zsh/conf.d/10-env.zsh", "export MISE_GLOBAL_CONFIG_FILE=~/.config/mise/config.toml"),
        ("dot_config/powershell/profile.ps1", "$env:MISE_CONFIG_DIR = \"$HOME\\.config\\mise\""),
        ("run_x.ps1.tmpl", "[Environment]::SetEnvironmentVariable('MISE_GLOBAL_CONFIG_FILE', $p, 'User')"),
        (".chezmoi.toml.tmpl", "command = {{ lookPath \"pwsh\" | quote }}"),
        (".chezmoi.toml.tmpl", "command = \"C:/Program Files/PowerShell/7/pwsh.exe\""),
        ("run_onchange_after_10-install-packages.ps1.tmpl", "$exe = 'conhost.exe' --headless powershell.exe"),
        ("run_onchange_after_10-install-packages.ps1.tmpl", "  $a = New-ScheduledTaskAction -Execute conhost.exe --headless"),
        ("run_onchange_after_20-install-claude.ps1.tmpl", "      -Action (New-ScheduledTaskAction -Execute 'conhost.exe' -Argument $amArgs) `"),
        ("run_onchange_after_20-install-claude.ps1.tmpl", "$amArgs = '--headless pwsh.exe -NoLogo -NoProfile -Command x'"),
        ("run_onchange_after_20-install-claude.sh.tmpl", "mise exec -- agentmemory connect claude-code --with-hooks"),
        ("run_onchange_after_20-install-claude.ps1.tmpl", "winget install Anthropic.ClaudeCode"),
        ("run_onchange_after_20-install-claude.sh.tmpl", "npm i -g @anthropic-ai/claude-code"),
        ("run_onchange_after_10-install-packages.ps1.tmpl", "scoop config use_external_7zip true"),
        ("dot_config/zsh/conf.d/50-completions.zsh", "zstyle ':completion:*' menu select"),
        ("dot_config/yasb/styles.css", "  background-color: #11111b8c;"),
    ]
    ok = [
        ("dot_config/zsh/conf.d/10-env.zsh", "unset MISE_GLOBAL_CONFIG_FILE MISE_CONFIG_DIR"),
        ("dot_config/powershell/profile.ps1", "Remove-Item env:MISE_GLOBAL_CONFIG_FILE -ErrorAction Ignore"),
        ("run_x.ps1.tmpl", "[Environment]::SetEnvironmentVariable('MISE_CONFIG_DIR', $null, 'User')"),
        ("run_x.ps1.tmpl", "# NOTE: deliberately DO NOT set MISE_GLOBAL_CONFIG_FILE=anything"),
        ("AGENTS.md", "export MISE_GLOBAL_CONFIG_FILE=x"),
        (".chezmoi.toml.tmpl", "command = \"pwsh\""),
        ("run_onchange_after_10-install-packages.ps1.tmpl", "# Never `conhost.exe --headless` a logon launcher"),
        ("dot_config/zsh/conf.d/50-completions.zsh", "zstyle ':completion:*' menu no"),
        ("dot_config/yasb/styles.css", "  color: #ff5189;  --crust-glass: rgba(17, 17, 27, 0.55);"),
        ("dot_config/yasb/styles.css", "/* never #11111b8c,\n   it is read alpha-first */"),
        ("dot_config/komorebi/AGENTS.md", "NEVER wrap it in `conhost.exe --headless`"),
    ]
    for rel, line in bad:
        assert violations(rel, [line]), f"missed: {rel}: {line}"
    for rel, line in ok:
        assert not violations(rel, [line]), f"false positive: {rel}: {line}"
    assert added_lines("Edit", {"old_string": "a\nmenu select", "new_string": "a\nmenu select\nb"}) == ["b"]

    # claude-allow-risky: refused in `allow`, legal in `deny` / `ask`
    risky = ["PowerShell(scoop:*)", "Bash(npx:*)", "PowerShell(Remove-Item:*)", "Bash", "Bash(*)", "Bash(git:*)",
             "Bash(git push:*)", "Bash(git *)", "Bash(git push *)", "PowerShell(gh api:*)", "Bash(mise install:*)",
             "Bash(rg:*)", "PowerShell(jq:*)", "Bash(agent-desktop:*)", "Bash(git diff:*)",
             "PowerShell(git blame:*)", "Bash(bash:*)", "PowerShell(pwsh:*)", "Bash(env:*)", "Bash(xargs:*)",
             "Bash(claude:*)", "Bash(chezmoi:*)", "Bash(ssh:*)", "PowerShell(Set-Content:*)",
             "Bash(npx skills list:*)", "PowerShell(git config --get:*)", "Bash(git config --list:*)",
             "Bash(rm -rf *)", "Bash(git status:*) && rm", "mcp__other__tool", "mcp__beeper__*",
             "mcp__codegraph_evil__run", "Bash(git *--output*)", "Bash(fd -x *)", "Bash(git blame *--contents*)",
             "Bash(agent-browser *--args*)", "PowerShell(*AGENT_BROWSER_ARGS*)"]
    safe = ["Bash(mise ls:*)", "PowerShell(gh pr view:*)", "Bash(git branch --list:*)", "Bash(git status:*)",
            "Bash(git status --porcelain:*)", "PowerShell(mise ls:*)", "Bash(codegraph explore:*)",
            "Bash(eza:*)", "mcp__codegraph__*"]

    def doc(allow=(), deny=()):
        return json.dumps({"permissions": {"allow": list(allow), "deny": list(deny), "ask": list(deny)}}, indent=2)

    for e in risky:
        assert allow_violations(doc(allow=["Bash(ls:*)", e])), f"missed allow entry: {e}"
        assert not allow_violations(doc(deny=[e])), f"deny entry refused: {e}"
    for e in safe:
        assert not allow_violations(doc(allow=[e])), f"false positive: {e}"
    with open(os.path.join(SOURCE, ".chezmoitemplates", "claude-settings.json"), encoding="utf-8") as f:
        real = f.read()
    assert not allow_violations(real) and not allow_violations(real.replace("\n", "\r\n")), "real template refused"

    # round 3: layouts a line scan misjudged, and template directives
    r, s = '"Bash(rm -rf:*)"', '"Bash(git status:*)"'
    layouts = [  # (text, blocked?)
        (f'{{"permissions": {{"allow": [{r}, {s}], "deny": []}}}}', True),
        (f'{{"permissions": {{"allow": [{s}, {r}], "deny": []}}}}', True),
        (f'{{"permissions": {{"allow": [{s}], "deny": [{r}, {s}]}}}}', False),
        (f'{{"permissions": {{\n "deny": [{r}], "allow": [\n {s}\n ]}}}}', False),
        (f'{{"permissions": {{\n "deny": [], "allow": [{r}],\n "ask": []}}}}', True),
        (f'{{"permissions": {{\n "allow": [{r},\n {s}], "deny": [\n {s}]}}}}', True),
        (f'{{"permissions": {{\n "allow": [\n {s},\n {r}], "deny": [\n {s}\n ]}}}}', True),
        (f'{{"permissions": {{\n "allow": [\n {s}\n ],\n "deny": [\n {s},\n {r}]}}}}', False),
        (f'{{"permissions": {{"allow": [{s}{{{{ if .develop }}}}, "Bash(ls:*)"{{{{ end }}}}]}}}}', False),
        (f'{{"permissions": {{"allow": [{s}{{{{- /* "Bash(rm:*)" */ -}}}}]}}}}', False),
        (f'{{"env": {{"U": "x:{{{{ includeTemplate "agentmemory-port" . }}}}"}}, "permissions": {{"allow": [{s}]}}}}', False),
        (f'{{"permissions": {{"allow": [{s}{{{{ if .x }}}}, {r}{{{{ end }}}}]}}}}', True),
        (f'{{"permissions": {{"allow": [{s}, {{{{ .extra }}}}]}}}}', True),
        (f'{{"permissions": {{"allow": ["Bash(git status{{{{ .x }}}}:*)"]}}}}', True),
        (f'{{"permissions": {{"allow": [{s},]}}}}', True),
        (f'{{"permissions": {{"allow": [{r}]}}, "permissions": {{"allow": [{s}]}}}}', True),
        (f'{{"permissions": {{"allow": [{r}], "allow": [{s}]}}}}', True),
        (f'{{"permissions": {{"allow": [{s}], "allow": [{r}]}}}}', True),
        (f'{{"permissions": {{"deny": [{r}], "allow": [{s}], "deny": [{r}]}}}}', False),
        (f'{{"permissions": {{"allow": [], "deny": [{r}], "allow": [{s}]}}}}', False),
        (f'{{"permissions": {{"allow": [{{"x": 1}}]}}}}', True),
        (f'{{"permissions": {{"allow": [1]}}}}', True),
        (f'{{"permissions": {{"allow": "Bash"}}}}', True),
        ('["Bash(rm:*)"]', True),
        (f'{{"permissions": {{"allow": [{s}{{{{ if .x }}]}}}}', True),
        # a `}}` inside a Go comment / string literal does not end the directive: the entry after it is in allow
        ('{"permissions": {"allow": ["Bash(ls:*)", "Bash(wc:*){{/* }}", "Bash(ls:*)"], '
         '"deny": ["a */}}", "Bash(rm:*)"]}}', True),
        ('{"permissions": {"allow": ["Bash(ls:*)", "Bash(wc:*){{ if eq "a" `}}", "Bash(ls:*)"], '
         '"deny": ["b` }}{{ end }}", "Bash(rm:*)"]}}', True),
        ('{"permissions": {"allow": ["Bash(ls:*)"{{ if eq "}}" "x" }}, "Bash(rm:*)"{{ end }}]}}', True),
        ('{"permissions": {"allow": ["Bash(ls:*)"{{/* "}}" */}}]}}', False),
        # an in-string directive whose output holds `"` would inject entries the parser never sees
        ('{"env": {"X": "{{ "\\", \\"Bash(rm -rf:*)" }}"}, "permissions": {"allow": ["Bash(ls:*)"]}}', True),
        ('{"env": {"X": "{{ print `", "` }}"}, "permissions": {"allow": ["Bash(ls:*)"]}}', True),
        ('{"env": {"X": "{{ with $h := "q" }}{{ .chezmoi.homeDir }}{{ end }}"}, "permissions": {"allow": []}}', True),
        ('{"env": {"X": "{{ range .l }}{{ .chezmoi.homeDir }}{{ end }}"}, "permissions": {"allow": []}}', True),
        ('{"env": {"X": "{{ if .a }}{{ .chezmoi.homeDir }}{{ else }}y{{ end }}"}, "permissions": {"allow": []}}', False),
        ('{"env": {"X": 1{{ .chezmoi.homeDir }}}, "permissions": {"allow": []}}', True),
    ]
    for text, blocked in layouts:
        assert bool(allow_violations(text)) == blocked, f"{'missed' if blocked else 'false positive'}: {text}"
    for p in (".chezmoitemplates/allow-ok", "x/dot_claude/modify_settings.json", "Q:/n/.chezmoidata/a.yaml",
              ".chezmoidata/sub/b.toml", ".CHEZMOI.toml.tmpl", ".chezmoitemplates/claude-settings.json::$DATA",
              ".chezmoiroot", "a/.chezmoiscripts/s/x.sh", "a/dot_claude/settings.json", ".chezmoiexternal.toml"):
        assert SETTINGS_SOURCE.search(canonical(p).replace("\\", "/")), p
    assert not SETTINGS_SOURCE.search("README.md") and not SETTINGS_SOURCE.search("dot_claude/CLAUDE.md")
    assert apply_edits("a b a", {"old_string": "a", "new_string": "c"}) == "c b a"
    assert apply_edits("a b a", {"old_string": "a", "new_string": "c", "replace_all": True}) == "c b c"
    print(f"selftest ok ({len(bad) + len(risky)} blocked, {len(ok) + len(safe)} allowed, {len(layouts)} layouts)")
    return 0


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.exit(selftest() if arg == "--selftest" else scan() if arg == "--scan" else hook())
