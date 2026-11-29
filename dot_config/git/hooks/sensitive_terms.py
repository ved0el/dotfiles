"""Block a commit whose staged change or message contains one of the repo's sensitive terms.

Run by the global pre-commit and commit-msg hooks beside this file when the repo has a list at
$(git rev-parse --git-common-dir)/info/sensitive-terms: one term per line, `#` starts a comment.
A term matches as a substring after NFKC + casefold. pre-commit also prints possible names that
are not in the list yet; those never block. Stdlib only, Python 3.8+.

Usage:
  sensitive_terms.py pre-commit <list>
  sensitive_terms.py commit-msg <list> <message file>
  sensitive_terms.py --selftest
"""
import codecs
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

SCISSORS = re.compile(r"^# -+ >8 -+$")
# Each pattern starts only where its run of characters starts (the lookbehinds): retrying from
# every position inside a long run (a base64 or minified line) would be quadratic.
EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
COMPANY = re.compile(
    r"(?<![\w&-])(?:[A-Z][\w&-]*,?\s+){1,4}(?:Co\.,\s*Ltd\.|Inc\.|Ltd\.|LLC|Corp\.|Corporation|GmbH)(?!\w)")
_CH = r"[^\W぀-ゟ]|[・ー&＆-]"  # word characters except hiragana, so は/と end a name
JP_COMPANY = re.compile(
    r"(?<!%s)((?:%s)*)(株式会社|合同会社|有限会社|\(株\)|\(有\)|\(同\))((?:%s)*)" % (_CH, _CH, _CH))
MAX_CANDIDATES = 20


def decode(b):
    # Windows PowerShell 5.1 `>` writes UTF-16; Japanese projects still have Shift_JIS files.
    if b[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE):
        return b.decode("utf-16")
    try:
        return b.decode("utf-8-sig")
    except UnicodeDecodeError:
        return b.decode("cp932", errors="replace")


def norm(s):
    return unicodedata.normalize("NFKC", s).casefold()


def load_terms(path):
    with open(path, "rb") as f:
        text = decode(f.read())
    terms, seen = [], set()
    for line in text.splitlines():
        t = line.strip()
        if t and not t.startswith("#") and norm(t) not in seen:
            seen.add(norm(t))
            terms.append((t, norm(t)))
    return terms


def matches(terms, text):
    n = norm(text)
    return [t for t, nt in terms if nt in n]


def candidates(text):
    t = unicodedata.normalize("NFKC", text)
    found = [m.group() for m in EMAIL.finditer(t)] + [m.group() for m in COMPANY.finditer(t)]
    return found + [m.group() for m in JP_COMPANY.finditer(t) if m.group(1) or m.group(3)]


def git(*args):
    return subprocess.run(("git",) + args, stdout=subprocess.PIPE, check=True).stdout


def err(line):
    sys.stderr.write(line + "\n")


def block(list_path, where, hits):
    if hits:
        err("sensitive-terms: commit blocked — listed terms in %s (%s):" % (where, list_path))
        for h in hits:
            err("  " + h)
        err("Remove them from the change, or fix the list if a term is wrong.")


def pre_commit(list_path, terms):
    hits, cands = [], {}
    for p in git("diff", "--cached", "--name-only", "-z", "--diff-filter=d").split(b"\0"):
        if p:
            path = decode(p)
            hits += ["%s: %s" % (path, t) for t in matches(terms, path)]
    # Explicit flags: immune to diff.noprefix / mnemonicPrefix / external diff / colour config.
    diff = git("-c", "core.quotePath=false", "diff", "--cached", "--no-color", "--no-ext-diff",
               "--no-textconv", "-U0", "--src-prefix=a/", "--dst-prefix=b/", "--diff-filter=d")
    path, n, header = "", 0, False
    for raw in diff.split(b"\n"):
        if raw.startswith(b"diff --git "):
            path, header = "", True
        elif header and raw.startswith(b"+++ "):
            p = decode(raw[4:]).rstrip("\t")  # git appends a tab after a name with a space
            path = p[2:] if p.startswith("b/") else p
        elif raw.startswith(b"@@"):
            header = False
            n = int(re.search(rb"\+(\d+)", raw).group(1))
        elif not header and raw.startswith(b"+"):
            line, loc = decode(raw[1:]), "%s:%d" % (path, n)
            n += 1
            hits += ["%s: %s" % (loc, t) for t in matches(terms, line)]
            for c in candidates(line):
                if c not in cands and not matches(terms, c):
                    cands[c] = loc
    block(list_path, "the staged change", hits)
    if cands:
        err("sensitive-terms: possible names not in the list yet — you decide whether to add them to %s:"
            % list_path)
        for c, loc in list(cands.items())[:MAX_CANDIDATES]:
            err("  %s: %s" % (loc, c))
        if len(cands) > MAX_CANDIDATES:
            err("  ... and %d more" % (len(cands) - MAX_CANDIDATES))
    return 1 if hits else 0


def commit_msg(list_path, terms, msg_path):
    with open(msg_path, "rb") as f:
        lines = decode(f.read()).splitlines()
    kept = []
    for line in lines:
        if SCISSORS.match(line):
            break
        if not line.startswith("#"):  # git's editor template lists untracked file names there
            kept.append(line)
    hits = ["commit message: %s" % t for t in matches(terms, "\n".join(kept))]
    block(list_path, "the commit message", hits)
    return 1 if hits else 0


def selftest():
    here = os.path.dirname(os.path.abspath(__file__))
    tmp = tempfile.mkdtemp()
    try:
        return run_selftest(here, tmp)
    finally:
        for root, _, files in os.walk(tmp):  # git's objects are read-only; Windows won't delete them
            for name in files:
                os.chmod(os.path.join(root, name), 0o700)
        shutil.rmtree(tmp, ignore_errors=True)


def run_selftest(here, tmp):
    hooks, repo = os.path.join(tmp, "hooks"), os.path.join(tmp, "repo")
    os.mkdir(hooks)
    for name in os.listdir(here):
        if os.path.isfile(os.path.join(here, name)):
            dst = os.path.join(hooks, name[len("executable_"):] if name.startswith("executable_") else name)
            shutil.copyfile(os.path.join(here, name), dst)
            os.chmod(dst, 0o755)
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

    def g(*args, **extra):
        return subprocess.run(("git",) + args, cwd=repo, env=dict(env, **extra),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def write(path, text, mode=None):
        with open(os.path.join(repo, path), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if mode:
            os.chmod(os.path.join(repo, path), mode)

    os.mkdir(repo)
    g("init", "-q")
    for k, v in (("user.name", "Selftest"), ("user.email", "selftest@example.com"),
                 ("commit.gpgsign", "false"), ("core.autocrlf", "false"),
                 ("core.hooksPath", hooks.replace("\\", "/"))):
        g("config", k, v)
    editor = os.path.join(tmp, "editor.sh").replace("\\", "/")
    with open(editor, "w", newline="\n") as f:
        f.write('#!/bin/sh\n{ echo "neutral editor message"; cat "$1"; } > "$1.new" && mv "$1.new" "$1"\n')

    count = [0]

    def case(name, ok, fragments, files, msg="neutral change", **extra):
        count[0] += 1
        for path, text in files.items():
            write(path, text + "\n")
        g("add", "--", *files)
        r = g("commit", "-m", msg, **extra) if msg else g("commit", **extra)
        out = r.stderr.decode("utf-8", "replace")
        if r.returncode:  # drop what a blocked commit left staged
            g("reset", "-q", "--hard")
            g("clean", "-qfd")
        if (r.returncode == 0) != ok or "--no-verify" in out or any(x not in out for x in fragments):
            raise AssertionError("case %d (%s): exit %d\n%s" % (count[0], name, r.returncode, out))

    info = os.path.join(repo, ".git", "info")
    try:
        case("no list: anything commits", True, (), {"c1.txt": "Acme"})
        os.makedirs(info, exist_ok=True)
        # UTF-16 with BOM + CRLF, as Windows PowerShell 5.1 `>` writes it
        with open(os.path.join(info, "sensitive-terms"), "wb") as f:
            f.write("# Widget\r\nacme\r\n架空商事\r\n\r\n".encode("utf-16"))
        case("full-width line hit", False, ("c2.txt:1: acme",), {"c2.txt": "ＡＣＭＥ parts"})
        case("comment is not a term", True, (), {"c3.txt": "Widget only"})
        case("path hit", False, ("acme-notes.txt: acme",), {"acme-notes.txt": "neutral notes"})
        case("message hit", False, ("commit message: acme",), {"c5.txt": "neutral"}, msg="fix for Acme")
        case("Japanese term", False, ("c6.txt:1: 架空商事",), {"c6.txt": "架空商事の件"})
        case("candidates never block", True,
             ("c7.txt:1: Example Corp.", "c7.txt:2: 株式会社サンプル", "c7.txt:3: someone@example.com",
              "c7.txt:4: ABC株式会社"),
             {"c7.txt": "Example Corp.\n株式会社サンプル\nsomeone@example.com\n弊社はABC株式会社と契約"})
        write("acme-untracked.txt", "untracked\n")
        write(".git/hooks/commit-msg", '#!/bin/sh\ncp "$1" "$(git rev-parse --git-dir)/msg-seen"\n', 0o755)
        case("editor flow skips the template", True, (), {"c8.txt": "neutral"}, msg=None,
             GIT_EDITOR='sh "%s"' % editor)
        os.remove(os.path.join(repo, ".git", "hooks", "commit-msg"))
        with open(os.path.join(repo, ".git", "msg-seen"), encoding="utf-8") as f:
            if "acme-untracked.txt" not in f.read():
                raise AssertionError("case 8: the commit-msg hook never saw the template's file list")
        write(".git/hooks/pre-commit", "#!/bin/sh\necho repo-hook-ran >&2\nexit 3\n", 0o755)
        case("the repo's own hook runs first", False, ("repo-hook-ran",), {"c9.txt": "neutral"})
        os.remove(os.path.join(repo, ".git", "hooks", "pre-commit"))
        write(".git/hooks/post-commit", '#!/bin/sh\ntouch "$(git rev-parse --git-dir)/post-commit-ran"\n', 0o755)
        case("pass-through hook", True, (), {"c10.txt": "neutral"})
        if not os.path.exists(os.path.join(repo, ".git", "post-commit-ran")):
            raise AssertionError("case 10: the repo's post-commit did not run")
    except AssertionError as e:
        print("selftest FAILED: %s" % e)
        return 1
    print("selftest ok (%d cases)" % count[0])
    return 0


def main(argv):
    # Hook output goes to a pipe as often as to a console; keep a term in any script printable.
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    if argv[1:] == ["--selftest"]:
        return selftest()
    if len(argv) >= 3 and argv[1] in ("pre-commit", "commit-msg"):
        terms = load_terms(argv[2])
        if argv[1] == "pre-commit":
            return pre_commit(argv[2], terms)
        if len(argv) == 4:
            return commit_msg(argv[2], terms, argv[3])
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
