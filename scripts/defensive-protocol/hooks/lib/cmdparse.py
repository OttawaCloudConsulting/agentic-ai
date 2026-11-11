#!/usr/bin/env python3
"""cmdparse.py — shell-command parsing and the two Bash policies of the defensive protocol.

Invoked by the hook wrappers, never directly by a user:

    python3 -I cmdparse.py hard-block   < payload.json   # exit 2 + stderr reason = block
    python3 -I cmdparse.py high-risk    < payload.json   # stdout permissionDecision "ask"
    python3 -I cmdparse.py segments     < payload.json   # debug: one JSON line per segment

Matching rule. Deny and ask rules look at every token position of a segment (an IaC
binary followed anywhere later by a mutating verb, git push with a force marker, ...),
never only at the leading word. Segmentation exists for precision only: it keeps
"terraform state list | grep apply" allowed. A mis-split can produce a false positive,
never a pass. The leading word is used only for the read-only allowlist that guards
protected paths, where an unrecognised leader (if, then, {, !, time, xargs, eval ...)
blocks.

Path checks (protected paths, wrapper scripts, redirect targets, cd targets) go through
one expansion step: brace expansion, $HOME / $PWD / $CLAUDE_PROJECT_DIR substitution,
filesystem globbing under every candidate working directory, and, when a word still
holds an unresolved expansion, the text from a protected literal prefix onward.

Scope boundary. Literal shell syntax in the command text is in scope. A command whose
binary is not a literal token ($TF apply, an alias, python -c, base64 | sh, a script
written then run), a string piped into a shell, option abbreviations, and tree-wide git
operations that name no path are documented gaps: see docs/templates/control-matrix.md.

Standard library only. Run with python3 -I so nothing on the current directory or
PYTHONPATH can shadow a module.
"""

import fnmatch
import glob as globmod
import itertools
import json
import os
import re
import shlex
import signal
import sys

# ── Tokenising and segmentation ──────────────────────────────────────────────

PUNCT = ";&|()<>`\n"
# Longest first. A punctuation run from shlex is split into these operators.
OPERATORS = ["&>>", "<<<", "<<-", ";;&", "&&", "||", "|&", ";;", ";&", ">>", "<<", ">|", ">&", "<&",
             "&>", "<>", "<(", ">(", ">", "<", "|", "&", ";", "(", ")", "`", "\n"]
SEPARATORS = {"&&", "||", "|&", ";;", ";;&", ";&", "|", "&", ";", "(", ")", "`", "\n", "<(", ">("}
NON_FILE_REDIRECTS = {"<<", "<<-", "<<<"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}


def _split_ops(run):
    out, i = [], 0
    while i < len(run):
        for op in OPERATORS:
            if run.startswith(op, i):
                out.append(op)
                i += len(op)
                break
        else:  # unreachable for PUNCT-only runs; keep the char
            out.append(run[i])
            i += 1
    return out


def _is_punct(tok):
    return tok != "" and all(c in PUNCT for c in tok)


def tokenize(cmd):
    """Return (kind, text) tokens: kind is 'word' or 'op'. Never raises."""
    cmd = cmd.replace("\\\n", "")  # backslash-newline continuation
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=PUNCT)
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        raw = list(lex)
    except ValueError:
        # Unbalanced quoting: weaker, not absent. Split on whitespace and punctuation.
        raw = [t for t in re.split(r"([;&|()<>`\n]+)|[ \t\r]+", cmd) if t]
    out = []
    for t in raw:
        if _is_punct(t):
            out.extend(("op", o) for o in _split_ops(t))
        else:
            out.append(("word", t))
    return out


class Segment:
    __slots__ = ("words", "redirects")

    def __init__(self):
        self.words = []       # argv-like words (redirect targets excluded)
        self.redirects = []   # (operator, target)


def segments(cmd, depth=0):
    """Split a command into simple-command segments, re-parsing shell bodies.

    Re-parsed as further segments: the string after a shell's -c option, the arguments
    of eval, and a herestring (<<<) fed to a shell.
    """
    out = []
    cur = Segment()
    pending = None
    for kind, tok in tokenize(cmd):
        if kind == "op":
            if tok in SEPARATORS:
                pending = None
                if cur.words or cur.redirects:
                    out.append(cur)
                cur = Segment()
            else:
                pending = tok
            continue
        if pending is not None:
            cur.redirects.append((pending, tok))
            pending = None
            continue
        cur.words.append(tok)
    if cur.words or cur.redirects:
        out.append(cur)

    if depth < 4:
        extra = []
        for seg in out:
            w = seg.words
            has_shell = False
            for i, tok in enumerate(w):
                base = os.path.basename(tok)
                if base in SHELLS:
                    # every later word may be the command string (bash -c --, bash -o x -c,
                    # bash --norc -c ...): re-parse them all; a mis-parse only over-blocks
                    has_shell = True
                    for later in w[i + 1:]:
                        if not later.startswith("-"):
                            extra.extend(segments(later, depth + 1))
                    break
                if base == "eval" and i + 1 < len(w):
                    extra.extend(segments(" ".join(w[i + 1:]), depth + 1))
            if has_shell:
                for op, target in seg.redirects:
                    if op == "<<<":
                        extra.extend(segments(target, depth + 1))
            # command substitution inside a word, quoted or not: "$(...)" and `...`
            for text in w + [t for _, t in seg.redirects]:
                if "$(" in text or "`" in text:
                    for body in substitution_bodies(text):
                        extra.extend(segments(body, depth + 1))
        out.extend(extra)
    return out


def substitution_bodies(text):
    """Bodies of balanced $( ... ) and backtick pairs found anywhere in text."""
    bodies = []
    i = 0
    while i < len(text):
        if text.startswith("$(", i) and not text.startswith("$((", i):
            depth, j = 1, i + 2
            while j < len(text) and depth:
                if text.startswith("$(", j):
                    depth += 1
                    j += 2
                    continue
                if text[j] == "(":
                    depth += 1
                elif text[j] == ")":
                    depth -= 1
                j += 1
            bodies.append(text[i + 2:j - 1] if depth == 0 else text[i + 2:])
            i = j
            continue
        if text[i] == "`":
            j = text.find("`", i + 1)
            bodies.append(text[i + 1:j] if j > 0 else text[i + 1:])
            i = j + 1 if j > 0 else len(text)
            continue
        i += 1
    return [b for b in bodies if b.strip()]


# ── Expansion and working directories ────────────────────────────────────────

GLOB_CHARS = "*?["


def _unresolved(tok):
    return "$" in tok or "`" in tok


def brace_expand(tok, limit=64):
    m = re.search(r"\{([^{}]*,[^{}]*)\}", tok)
    if not m:
        return [tok]
    out = []
    for alt in m.group(1).split(","):
        for e in brace_expand(tok[:m.start()] + alt + tok[m.end():], limit):
            out.append(e)
            if len(out) >= limit:
                return out
    return out


def substitute_vars(tok, cwds, root, home):
    """Replace $HOME, $PWD and $CLAUDE_PROJECT_DIR (with or without braces)."""
    outs = []
    for pwd in cwds:
        t = tok
        for name, val in (("HOME", home), ("PWD", pwd), ("CLAUDE_PROJECT_DIR", root)):
            t = t.replace("${%s}" % name, val)
            t = re.sub(r"\$%s(?![A-Za-z0-9_])" % name, lambda _m, v=val: v, t)
        if t not in outs:
            outs.append(t)
    return outs


def expand_paths(tok, cwds, root, home):
    """Absolute path candidates for one word, after the expansion step."""
    results = []
    for b in brace_expand(tok):
        for t in substitute_vars(b, cwds, root, home):
            t = os.path.expanduser(t)
            bases = [""] if os.path.isabs(t) else cwds
            for c in bases:
                p = os.path.join(c, t) if c else t
                if any(ch in p for ch in GLOB_CHARS):
                    for g in itertools.islice(globmod.iglob(p), 64):
                        results.append(os.path.realpath(g))
                    # the literal directory before the first glob character
                    lit = re.split(r"[*?\[]", p, maxsplit=1)[0]
                    results.append(os.path.realpath(os.path.dirname(lit) if not lit.endswith("/") else lit))
                else:
                    results.append(os.path.realpath(p))
    return results


DIR_OPTS = {"-C", "--work-tree", "--git-dir", "--working-dir", "--terragrunt-working-dir", "-chdir", "--chdir"}
GIT_DIR_OPTS = {"-C", "--work-tree", "--git-dir", "--chdir"}


def candidate_cwds(segs, cwd, home, root):
    """The payload cwd plus every literal cd/pushd target and every -C / --work-tree /
    -chdir= / --working-dir value (over-approximation).

    Returns (cwds, unresolvable): unresolvable is True when some cd target cannot be
    known statically.
    """
    cands = [os.path.realpath(cwd)]
    unresolvable = False

    def add(target, strict=True):
        nonlocal unresolvable
        if target == "-" or _unresolved(substitute_vars(target, cands[:1], root, home)[0]):
            # cd and git -C / --work-tree with an unknown target: later relative paths
            # cannot be resolved. IaC directory options (-chdir, --working-dir) are
            # covered by the IaC verb rules, so an unknown value there is not counted.
            if strict:
                unresolvable = True
            return
        for p in expand_paths(target, list(cands), root, home):
            if p not in cands and len(cands) < 64:
                cands.append(p)

    for seg in segs:
        w = seg.words
        for i, tok in enumerate(w):
            if tok in ("cd", "pushd"):
                args = [a for a in w[i + 1:] if not a.startswith("-") or a == "-"]
                add(args[0] if args else home)
            elif tok in DIR_OPTS and i + 1 < len(w):
                add(w[i + 1], strict=tok in GIT_DIR_OPTS)
            elif "=" in tok and tok.split("=", 1)[0] in DIR_OPTS:
                add(tok.split("=", 1)[1], strict=tok.split("=", 1)[0] in GIT_DIR_OPTS)
    # Any other word (or =value) naming an existing directory may be a working directory
    # for some option this parser does not know (make -C, tar --directory, yarn --cwd ...).
    for seg in segs:
        for tok in seg.words:
            for part in _path_words(tok):
                if _unresolved(part) or any(c in part for c in GLOB_CHARS + "{"):
                    continue
                for c in list(cands):
                    d = os.path.realpath(os.path.join(c, os.path.expanduser(part)))
                    if d not in cands and len(cands) < 64 and os.path.isdir(d):
                        cands.append(d)
    return cands, unresolvable


# ── Shared token helpers ─────────────────────────────────────────────────────

GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env"}


def git_subcommand(words, i):
    """For words[i] == git, return (subcommand, index) skipping global options."""
    j = i + 1
    while j < len(words):
        t = words[j]
        if t in GIT_VALUE_OPTS:
            j += 2
            continue
        if t.startswith("-"):
            j += 1
            continue
        return t, j
    return None, len(words)


def short_flags(tok):
    """Letters of a short-option cluster (-rf -> {r,f}); empty for long options."""
    if tok.startswith("-") and not tok.startswith("--") and len(tok) > 1:
        return set(tok[1:])
    return set()


# ── Config ───────────────────────────────────────────────────────────────────

DEFAULT_IAC_BINARIES = ["terraform", "terragrunt", "tofu"]
DEFAULT_IAC_VERBS = ["apply", "destroy", "import", "taint", "untaint", "refresh", "force-unlock"]
STATE_MUTATING = {"rm", "mv", "push", "replace-provider"}
WORKSPACE_MUTATING = {"delete", "new"}
IAC_SAFE_SUBCOMMANDS = {
    "plan", "validate", "init", "fmt", "show", "output", "version", "providers", "graph",
    "get", "console", "test", "hclfmt", "render-json", "render", "info", "dag", "find",
    "list", "terragrunt-info", "validate-inputs", "graph-dependencies", "output-module-groups",
}
IAC_VALUE_FLAGS = {
    "-var", "-var-file", "-out", "-target", "-replace", "-state", "-backend-config",
    "-lock-timeout", "-parallelism", "--parallelism", "--working-dir", "--terragrunt-working-dir",
    "--config", "--terragrunt-config", "--tf-path", "--download-dir", "--source",
    "--iam-assume-role", "--log-level", "--queue-include-dir", "--queue-exclude-dir", "--filter",
}
CODEX_VALUE_FLAGS = {"--commit", "--base", "-c", "--config", "--title", "-m", "--model"}
READ_ONLY_LEADERS = {
    "cat", "head", "tail", "grep", "egrep", "fgrep", "ls", "ll", "wc", "stat", "realpath",
    "dirname", "basename", "echo", "printf", "cut", "tr", "test", "[", "cd", "pushd", "popd",
    "pwd", "true", "false",
}
GIT_READ_ONLY = {"diff", "log", "show", "status", "blame", "ls-files", "check-ignore"}
GIT_WRITE_OPTS = ("--output", "--ext-diff", "--textconv")
LEADER_SKIP = {"env", "command", "nice", "timeout", "sudo"}
# Programs that act on a whole directory: naming an ancestor of a protected path is enough.
DIR_PROGRAMS = {"rm", "rmdir", "mv", "rsync", "chmod", "chown", "chgrp", "shred", "xargs"}
FIND_ACTIONS = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls"}
GIT_DIR_SUBCOMMANDS = {"rm", "clean", "checkout", "restore", "mv", "stash"}


class ConfigError(Exception):
    pass


def project_root():
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env:
        return os.path.realpath(env)
    # <root>/scripts/defensive-protocol/hooks/lib/cmdparse.py
    here = os.path.realpath(__file__)
    return os.path.realpath(os.path.join(os.path.dirname(here), "..", "..", "..", ".."))


def load_config(root):
    path = os.path.join(root, ".claude", "toolkit.config.json")
    if not os.path.exists(path):
        return {}, path
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise ConfigError("cannot read %s: %s" % (path, exc))
    if not isinstance(data, dict):
        raise ConfigError("%s is not a JSON object" % path)
    hb = data.get("hardBlock", {})
    if not isinstance(hb, dict):
        raise ConfigError("hardBlock in %s is not an object" % path)
    for key in ("iacBinaries", "iacMutatingVerbs", "protectedPaths", "protectedPathExemptions", "wrapperScripts"):
        v = hb.get(key, [])
        if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
            raise ConfigError("hardBlock.%s in %s must be a list of strings" % (key, path))
    for key in ("forcePush", "codexUncommitted"):
        if key in hb and not isinstance(hb[key], bool):
            raise ConfigError("hardBlock.%s in %s must be true or false" % (key, path))
    if "controlMatrix" in hb and not isinstance(hb["controlMatrix"], str):
        raise ConfigError("hardBlock.controlMatrix in %s must be a string" % path)
    return hb, path


# ── Protected paths ──────────────────────────────────────────────────────────

def _anchor(g):
    """Permission-rule anchoring: '//x' is absolute ('/x'), '/x' and 'x' are project-rooted ('x')."""
    if g.startswith("//"):
        return g[1:]
    return g.lstrip("/") if g.startswith("/") else g


class Protected:
    def __init__(self, root, globs, exemptions):
        self.root = root
        self.globs = [_anchor(g) for g in globs]
        self.exemptions = [_anchor(g) for g in exemptions]

    def _match(self, path, globs):
        rel = os.path.relpath(path, self.root)
        inside = not rel.startswith("..")
        p, relp = path, rel
        while True:
            for g in globs:
                if g.startswith("/"):
                    if fnmatch.fnmatchcase(p, g):
                        return True
                elif inside and fnmatch.fnmatchcase(relp, g.rstrip("/")):
                    return True
            parent = os.path.dirname(p)
            if parent == p:
                return False
            p = parent
            relp = os.path.dirname(relp) if inside else relp
            if inside and relp in ("", "."):
                inside = False

    def hit(self, path):
        return bool(self.globs) and self._match(path, self.globs) and not self._match(path, self.exemptions)

    def ancestor(self, path):
        """True when path is a directory that contains (or could contain) a protected path."""
        for g in self.globs:
            lit = re.split(r"[*?\[]", g, maxsplit=1)[0]
            target = lit if g.startswith("/") else os.path.join(self.root, lit)
            parent = path.rstrip("/") + "/"
            if target.startswith(parent) or os.path.normpath(target) == path:
                return True
        return False

    def literal_prefixes(self):
        out = []
        for g in self.globs:
            m = re.split(r"[*?\[]", g, maxsplit=1)[0]
            if len(m) >= 3:
                out.append(m)
        return out


def _path_words(tok):
    """A word can carry a path after = (--file=x) or hold several words (quoted)."""
    parts = [tok]
    if "=" in tok:
        parts.append(tok.split("=", 1)[1])
    if any(c.isspace() for c in tok):
        parts.extend(tok.split())
    return [p for p in parts if p and not p.startswith("-")]


def _seg_paths(seg, cwds, root, home, with_redirects=True):
    words = list(seg.words)
    if with_redirects:
        words += [t for op, t in seg.redirects if op not in NON_FILE_REDIRECTS]
    for tok in words:
        for part in _path_words(tok):
            for p in expand_paths(part, cwds, root, home):
                yield part, p


def touches_protected(cmd, segs, cwds, prot, root, home):
    if not prot.globs:
        return False
    for seg in segs:
        for _, p in _seg_paths(seg, cwds, root, home):
            if prot.hit(p):
                return True
    # Literal mention inside an opaque token (a python -c body, an awk program).
    stop = set(" \t\r\n'\";|&()<>`=,")
    for pre in prot.literal_prefixes():
        start = 0
        while True:
            k = cmd.find(pre, start)
            if k < 0:
                break
            a = k
            while a > 0 and cmd[a - 1] not in stop:
                a -= 1
            b = k + len(pre)
            while b < len(cmd) and cmd[b] not in stop:
                b += 1
            runs = [cmd[a:b]]
            head = cmd[a:k]
            # a path glued to a flag (-o<path>) or after an unresolved expansion ($X/<path>)
            if head.startswith("-") or _unresolved(head):
                runs.append(cmd[k:b])
            for run in runs:
                if any(prot.hit(p) for p in expand_paths(run, cwds, root, home)):
                    return True
            start = k + 1
    return False


def leading_word(words):
    i = 0
    while i < len(words):
        t = words[i]
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", t, re.S):
            i += 1
            continue
        if os.path.basename(t) in LEADER_SKIP:
            i += 1
            # skip that wrapper's own options and arguments that are not a command
            while i < len(words) and (words[i].startswith("-") or re.fullmatch(r"[0-9.]+[smhd]?", words[i])
                                      or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[i], re.S)):
                i += 1
            continue
        return t, i
    return None, len(words)


def segment_read_only(seg):
    word, i = leading_word(seg.words)
    if word is None:
        return True
    base = os.path.basename(word)
    if base == "git":
        sub, j = git_subcommand(seg.words, i)
        if sub not in GIT_READ_ONLY:
            return False
        return not any(t.startswith(GIT_WRITE_OPTS) for t in seg.words[j + 1:])
    return base in READ_ONLY_LEADERS


def _dir_program(seg):
    """True when the segment runs a program that acts on whole directories."""
    word, i = leading_word(seg.words)
    if word is None:
        return False
    base = os.path.basename(word)
    if base in DIR_PROGRAMS:
        return True
    if base == "find":
        return any(t in FIND_ACTIONS for t in seg.words[i + 1:])
    if base == "git":
        sub, _ = git_subcommand(seg.words, i)
        return sub in GIT_DIR_SUBCOMMANDS
    return False


def _destination_words(seg):
    """For mv and rsync, the destination argument: writing INTO an ancestor is not an
    operation on it (a destination inside a protected path is still caught as a touch)."""
    word, i = leading_word(seg.words)
    if word is None or os.path.basename(word) not in ("mv", "rsync"):
        return set()
    args = seg.words[i + 1:]
    for k, t in enumerate(args):
        if t in ("-t", "--target-directory") and k + 1 < len(args):
            return {args[k + 1]}
        if t.startswith("--target-directory="):
            return {t.split("=", 1)[1]}
    operands = [t for t in args if not t.startswith("-")]
    return {operands[-1]} if len(operands) >= 2 else set()


_WRITE_REDIRECTS = {">", ">>", ">|", "&>", "&>>", "<>"}


def _writes_a_file(seg):
    for op, target in seg.redirects:
        if op in _WRITE_REDIRECTS:
            return True
        if op in (">&", "<&") and not (target.isdigit() or target == "-"):
            return True
    return False


# ── Policy: hard-block ───────────────────────────────────────────────────────

def _iac_violation(seg, bins, verbs):
    w = seg.words
    for i, tok in enumerate(w):
        if os.path.basename(tok) not in bins:
            continue
        rest = w[i + 1:]
        prev = ""
        seen_safe = False
        unresolved = False
        for k, t in enumerate(rest):
            if _unresolved(t) and not t.startswith("-"):
                flag_value = k > 0 and rest[k - 1] in IAC_VALUE_FLAGS
                if not flag_value and not seen_safe:
                    return "%s with a computed argument (%s) — the verb cannot be known statically" % (os.path.basename(tok), t)
                unresolved = True
            if t.startswith("-"):
                continue
            if prev == "state":
                if t in STATE_MUTATING:
                    return "%s state %s" % (os.path.basename(tok), t)
                if t in ("list", "show", "pull"):
                    seen_safe = True
                prev = ""
                continue
            if prev == "workspace":
                if t in WORKSPACE_MUTATING:
                    return "%s workspace %s" % (os.path.basename(tok), t)
                if t in ("list", "show", "select"):
                    seen_safe = True
                prev = ""
                continue
            if t in verbs:
                return "%s %s" % (os.path.basename(tok), t)
            if t in ("state", "workspace"):
                prev = t
                continue
            if t in IAC_SAFE_SUBCOMMANDS:
                seen_safe = True
        if unresolved and not seen_safe:
            return "%s with a computed argument and no literal read-only subcommand" % os.path.basename(tok)
    return None


def _force_push(seg):
    w = seg.words
    for i, tok in enumerate(w):
        if os.path.basename(tok) != "git":
            continue
        sub, j = git_subcommand(w, i)
        if sub != "push":
            continue
        for t in w[j + 1:]:
            if t in ("--force", "--mirror", "--force-if-includes") or t.startswith("--force-with-lease"):
                return True
            if "f" in short_flags(t):
                return True
            if t.startswith("+") or ":+" in t:
                return True
    return False


def _codex_uncommitted(seg):
    w = seg.words
    for i, tok in enumerate(w):
        if os.path.basename(tok) != "codex":
            continue
        rest = w[i + 1:]
        if "review" not in rest:
            continue
        after = rest[rest.index("review") + 1:]
        if "--uncommitted" in after:
            return "codex review --uncommitted — transmits untracked files externally"
        for k, t in enumerate(after):
            if _unresolved(t) and not t.startswith("-") and not (k > 0 and after[k - 1] in CODEX_VALUE_FLAGS):
                return "codex review with a computed argument (%s)" % t
    return None


def hard_block(payload, root, hb):
    tool = payload.get("tool_name", "")
    tin = payload.get("tool_input") or {}
    if not isinstance(tin, dict):
        raise ValueError("tool_input is not an object")
    cwd = payload.get("cwd") or root
    if not isinstance(cwd, str):
        raise ValueError("cwd is not a string")
    home = os.path.expanduser("~")
    prot = Protected(root, hb.get("protectedPaths", []), hb.get("protectedPathExemptions", []))

    if tool in ("Edit", "Write", "NotebookEdit", "MultiEdit"):
        fp = tin.get("file_path") or tin.get("notebook_path") or ""
        if not isinstance(fp, str):
            raise ValueError("file path is not a string")
        if fp and any(prot.hit(p) for p in expand_paths(fp, [cwd], root, home)):
            return "edit of a protected path (%s)" % fp
        return None
    if tool != "Bash":
        return None

    cmd = tin.get("command") or ""
    if not isinstance(cmd, str):
        raise ValueError("command is not a string")
    if not cmd.strip():
        return None
    segs = segments(cmd)
    # absent -> defaults; an explicit empty list switches the IaC rule off
    bins = set(hb["iacBinaries"] if "iacBinaries" in hb else DEFAULT_IAC_BINARIES)
    verbs = set(hb["iacMutatingVerbs"] if "iacMutatingVerbs" in hb else DEFAULT_IAC_VERBS)

    for seg in segs:
        why = _iac_violation(seg, bins, verbs)
        if why:
            return "%s — apply, destroy, import and state surgery are CI/CD or human decisions" % why
        if hb.get("forcePush", True) and _force_push(seg):
            return "git force-push"
        if hb.get("codexUncommitted", True):
            why = _codex_uncommitted(seg)
            if why:
                return why

    all_read_only = all(segment_read_only(s) for s in segs)
    if all_read_only and not any(_writes_a_file(s) for s in segs):
        return None  # nothing here can write or run a wrapper: skip the path expansion
    cwds, unresolvable = candidate_cwds(segs, cwd, home, root)

    wrappers = [os.path.realpath(os.path.join(root, p)) for p in hb.get("wrapperScripts", [])]
    if wrappers and not all_read_only:
        # a wrapper named anywhere — argument, redirect source, pipeline input — while any
        # segment runs something that is not read-only (bash < w, cat w | bash, bash w)
        for seg in segs:
            for part, p in _seg_paths(seg, cwds + [root], root, home):
                if p in wrappers:
                    return "deploy wrapper script %s — it runs state-changing commands the hook cannot see" % part

    if prot.globs:
        if unresolvable and not all_read_only:
            return "a non-read-only command after a cd whose target cannot be resolved, with protected paths configured"
        for seg in segs:
            if _dir_program(seg):
                skip = _destination_words(seg)
                for part, p in _seg_paths(seg, cwds, root, home, with_redirects=False):
                    if part in skip:
                        continue
                    if prot.ancestor(p) and not prot.hit(p):
                        return "%s on %s, which contains a protected path" % (leading_word(seg.words)[0], part)
        if touches_protected(cmd, segs, cwds, prot, root, home):
            for seg in segs:
                for op, target in seg.redirects:
                    if op in NON_FILE_REDIRECTS:
                        continue
                    if any(prot.hit(p) for p in expand_paths(target, cwds, root, home)):
                        return "redirect into a protected path (%s)" % target
            for seg in segs:
                if not segment_read_only(seg):
                    lead, _ = leading_word(seg.words)
                    return "non-read-only command (%s) touching a protected path" % (lead or "?")
    return None


# ── Policy: high-risk (ask) ──────────────────────────────────────────────────

def high_risk(payload):
    tin = payload.get("tool_input") or {}
    if not isinstance(tin, dict):
        raise ValueError("tool_input is not an object")
    cmd = tin.get("command") or ""
    if not isinstance(cmd, str):
        raise ValueError("command is not a string")
    if not cmd.strip():
        return None
    segs = segments(cmd)
    for seg in segs:
        w = seg.words
        for i, tok in enumerate(w):
            base = os.path.basename(tok)
            if base == "rm":
                flags = set()
                for t in w[i + 1:]:
                    flags |= short_flags(t)
                    if t == "--recursive":
                        flags.add("r")
                    if t == "--force":
                        flags.add("f")
                if ("r" in flags or "R" in flags) and ("f" in flags or "F" in flags):
                    return "rm with recursive/force flags"
            elif base == "git":
                sub, j = git_subcommand(w, i)
                args = w[j + 1:]
                flags = set()
                for t in args:
                    flags |= short_flags(t)
                if sub == "push":
                    if _force_push(seg) or "--delete" in args or "d" in flags \
                            or any(t.startswith(":") for t in args):
                        return "git push with force/delete flag, +refspec or :refspec"
                    if any(_unresolved(t) for t in args):
                        return "git push with a computed argument (a force refspec cannot be ruled out)"
                elif sub == "reset" and "--hard" in args:
                    return "git reset --hard"
                elif sub == "rebase":
                    return "git rebase"
                elif sub == "branch" and ("D" in flags or ("d" in flags and "f" in flags)
                                          or ("--delete" in args and ("--force" in args or "f" in flags))
                                          or ("d" in flags and "--force" in args)):
                    return "git branch -D (force delete)"
                elif sub == "commit" and "--amend" in args:
                    return "git commit --amend (rewrites history)"
            elif base == "codex" and "exec" in w[i + 1:]:
                return "CODEX"
    if re.search(r"(^|[^A-Za-z])drop\s", cmd, re.I):
        return "DROP statement detected"
    if re.search(r"(^|[^A-Za-z])migrate([^A-Za-z]|$)", cmd, re.I):
        return "migrate command"
    return None


# ── Entry point ──────────────────────────────────────────────────────────────

def _ask(reason):
    if reason == "CODEX":
        text = ("CODEX: bare codex exec detected. The sanctioned path for review is bash "
                ".claude/scripts/codex-review.sh. Confirm this exec is a targeted non-review "
                "action, not a review workaround.")
    else:
        text = ("HIGH-RISK: %s. Stop. State DOING/EXPECT/IF-MISMATCH and wait for user "
                "confirmation (defensive-protocol-v2-epistemology)." % reason)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                             "permissionDecision": "ask",
                                             "permissionDecisionReason": text}},
                     separators=(",", ":")))


def _block(reason, matrix):
    sys.stderr.write("BLOCKED by hard-block: %s\n" % reason)
    sys.stderr.write("See %s for what is blocked and why.\n" % (matrix or "the project's control matrix"))
    sys.exit(2)


def _read_payload():
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else None
    except ValueError:
        payload = None
    return payload if isinstance(payload, dict) else None


class _Overrun(Exception):
    pass


def _alarm(_signum, _frame):
    raise _Overrun("inspection exceeded its time budget")


def main(argv):
    mode = argv[1] if len(argv) > 1 else ""
    payload = _read_payload()
    if hasattr(signal, "setitimer"):
        # stay inside the 5 s hook timeout: an overrun becomes a block (or an ask), not a pass
        signal.signal(signal.SIGALRM, _alarm)
        signal.setitimer(signal.ITIMER_REAL, 3.5)

    if mode == "segments":
        if payload is None:
            return 2
        cmd = (payload.get("tool_input") or {}).get("command") or ""
        segs = segments(cmd)
        cwds, unres = candidate_cwds(segs, payload.get("cwd") or os.getcwd(),
                                     os.path.expanduser("~"), project_root())
        for s in segs:
            lead, _ = leading_word(s.words)
            print(json.dumps({"argv": s.words, "redirects": s.redirects, "cwds": cwds,
                              "unresolvable_cd": unres, "leading": lead}))
        return 0

    if mode == "high-risk":
        if payload is None:
            _ask("unparseable or empty hook input — cannot inspect the command")
            return 0
        try:
            reason = high_risk(payload)
        except Exception as exc:  # inspection failure: ask, never allow silently
            reason = "the gate could not inspect this command (%s)" % exc.__class__.__name__
        if reason:
            _ask(reason)
        return 0

    if mode == "hard-block":
        root = project_root()
        if payload is None:
            _block("unparseable or empty hook input — failing closed", None)
        try:
            hb, _ = load_config(root)
        except ConfigError as exc:
            # Lockout escape: the one call still allowed is an edit of the config itself.
            tin = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
            fp = tin.get("file_path") or ""
            if payload.get("tool_name") in ("Edit", "Write") and isinstance(fp, str) and fp:
                cfg = os.path.realpath(os.path.join(root, ".claude", "toolkit.config.json"))
                base = payload.get("cwd") if isinstance(payload.get("cwd"), str) else root
                if os.path.realpath(os.path.join(base or root, fp)) == cfg:
                    return 0
            _block("%s — every Bash call is blocked until it is fixed; edit "
                   ".claude/toolkit.config.json with the Edit tool, or fix it outside the session" % exc, None)
        try:
            reason = hard_block(payload, root, hb)
        except Exception as exc:  # inspection failure: block, never allow silently
            reason = "the hook could not inspect this call (%s: %s) — failing closed" % (exc.__class__.__name__, exc)
        if reason:
            _block(reason, hb.get("controlMatrix"))
        return 0

    sys.stderr.write("usage: cmdparse.py hard-block|high-risk|segments < payload.json\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
