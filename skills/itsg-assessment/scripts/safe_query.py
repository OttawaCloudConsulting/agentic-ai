"""Run an exhibit query without a shell.

Exhibit specs and rendered phase outputs carry query strings such as
    jq -r '.Buckets[].Name' aws/s3.list-buckets.json | wc -l
Those strings come from documents, so they must never reach a shell. This module
tokenises one itself and runs it as a plain pipeline:

- stages are joined only by `|`; any other shell operator (`;`, `&`, `&&`, `||`,
  redirection, subshells) is rejected;
- every stage's program is a bare name from a fixed read-only allowlist. The safety
  argument rests on the list, not on option filtering: none of jq, grep, ls, wc, zcat,
  cat, head, tail, cut or tr has an option that writes a file or runs another program
  (zcat always decompresses to stdout). `sort` and `uniq` are excluded because both can
  write a file (`sort -o`, `uniq`'s output operand) under spellings too varied to filter;
- the option checks below only give a fast refusal for `tail -f` and jq module loading;
  they are not the boundary;
- command substitution (`$(...)`, backticks) and parameter expansion (`$X`, `${X}`)
  outside single quotes are rejected, because without a shell they would silently mean
  something else (jq variables inside single-quoted filters are fine);
- unquoted glob patterns are expanded against the working directory, as the shell
  would; quoted patterns are passed through literally;
- each stage runs with a minimal environment, so a query cannot print the caller's;
- captured output is capped (MAX_OUTPUT): the last stage writes to a temporary file under
  a file-size limit, and an overrun is refused.

Reads are not confined: a query can read any file the user can. The exhibit secret scan
in verify_exhibits.py is the backstop for what ends up in a committed exhibit. CPU,
memory and stalls are bounded only by the timeout.

Usage from the scripts:  result = safe_query.run(query, cwd)
Returns an object with stdout, stderr and returncode; raises UnsafeQuery for anything
outside these rules. Standard library only.
"""

import glob
import os
import subprocess

ALLOWED = {"jq", "grep", "ls", "wc", "zcat", "cat", "head", "tail", "cut", "tr"}
# options that write a file, execute another program, load code, or follow forever
REJECTED_OPTIONS = {
    "grep": ("--pre",),
    "tail": ("-f", "-F", "--follow", "--retry"),
    "jq": ("-L", "--library-path", "-f", "--from-file"),
}
TIMEOUT = 60
MAX_OUTPUT = 8 * 1024 * 1024  # bytes of captured output
OPERATORS = set(";&|<>()")


class UnsafeQuery(ValueError):
    pass


class Result:
    def __init__(self, stdout, stderr, returncode):
        self.stdout, self.stderr, self.returncode = stdout, stderr, returncode


def tokenize(query):
    """Return tokens as (text, kind): kind is 'op', 'word' (no quoting) or 'quoted'."""
    toks, cur, quoted, have, i = [], [], False, False, 0
    n = len(query)

    def flush():
        nonlocal cur, quoted, have
        if have:
            toks.append(("".join(cur), "quoted" if quoted else "word"))
        cur, quoted, have = [], False, False

    while i < n:
        c = query[i]
        if c in " \t\r\n":
            flush()
            i += 1
        elif c in OPERATORS:
            flush()
            j = i
            while j < n and query[j] in OPERATORS:
                j += 1
            toks.append((query[i:j], "op"))
            i = j
        elif c == "'":
            j = query.find("'", i + 1)
            if j < 0:
                raise UnsafeQuery("unbalanced single quote")
            cur.append(query[i + 1:j])
            quoted, have, i = True, True, j + 1
        elif c == '"':
            j, buf = i + 1, []
            while j < n and query[j] != '"':
                if query[j] == "\\" and j + 1 < n and query[j + 1] in '"\\$`':
                    buf.append(query[j + 1])
                    j += 2
                    continue
                if query[j] in "$`":
                    raise UnsafeQuery("substitution or expansion inside double quotes is not allowed")
                buf.append(query[j])
                j += 1
            if j >= n:
                raise UnsafeQuery("unbalanced double quote")
            cur.append("".join(buf))
            quoted, have, i = True, True, j + 1
        elif c == "\\" and i + 1 < n:
            cur.append(query[i + 1])
            quoted, have, i = True, True, i + 2
        elif c in "$`":
            raise UnsafeQuery("command substitution or parameter expansion is not allowed")
        else:
            cur.append(c)
            have = True
            i += 1
    flush()
    return toks


def parse(query):
    """Return a list of stages, each a list of (text, kind) arguments, or raise UnsafeQuery."""
    if not query or not query.strip():
        raise UnsafeQuery("empty query")
    stages, cur = [], []
    for text, kind in tokenize(query):
        if kind == "op":
            if text != "|":
                raise UnsafeQuery("shell operator %r is not allowed; only | between stages" % text)
            if not cur:
                raise UnsafeQuery("empty pipeline stage")
            stages.append(cur)
            cur = []
            continue
        cur.append((text, kind))
    if not cur:
        raise UnsafeQuery("empty pipeline stage")
    stages.append(cur)
    for stage in stages:
        prog, kind = stage[0]
        if kind != "word" or prog not in ALLOWED:
            raise UnsafeQuery("program %r is not allowed (allowed: %s)" % (prog, ", ".join(sorted(ALLOWED))))
        args = [t for t, _ in stage[1:]]
        for arg in args:
            name = arg.split("=", 1)[0]
            for bad in REJECTED_OPTIONS.get(prog, ()):
                # exact, attached value (-ofile, -L/x, --output=x), or a GNU abbreviation (--outp)
                exact = name == bad or (len(bad) == 2 and arg.startswith(bad) and not arg.startswith("--"))
                abbrev = bad.startswith("--") and name.startswith("--") and len(name) >= 4 and bad.startswith(name)
                if exact or abbrev:
                    raise UnsafeQuery("option %r of %s is not allowed" % (arg, prog))
    return stages


def _expand(stage, cwd):
    out = [stage[0][0]]
    for text, kind in stage[1:]:
        if kind == "word" and not text.startswith("-") and any(c in text for c in "*?["):
            matches = sorted(glob.glob(os.path.join(cwd, text)))
            if matches:
                for m in matches:
                    m = m if os.path.isabs(text) else os.path.relpath(m, cwd)
                    out.append(m if not m.startswith("-") else "./" + m)
                continue
        out.append(text)
    return out


def _env():
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
    for k in ("LANG", "LC_ALL", "LC_CTYPE"):
        if k in os.environ:
            env[k] = os.environ[k]
    return env


def _limit_output():
    import resource
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT, MAX_OUTPUT))


def run(query, cwd):
    import signal
    import tempfile
    stages = [_expand(stage, str(cwd)) for stage in parse(query)]
    procs, prev = [], None
    with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
        try:
            for i, argv in enumerate(stages):
                last = i == len(stages) - 1
                # the last stage writes to files under a size limit; upstream stages pipe
                # forward and their stderr goes nowhere, so nothing can stall on a full pipe
                p = subprocess.Popen(argv, cwd=str(cwd), env=_env(),
                                     stdin=prev if prev is not None else subprocess.DEVNULL,
                                     stdout=out_f if last else subprocess.PIPE,
                                     stderr=err_f if last else subprocess.DEVNULL,
                                     preexec_fn=_limit_output if last else None)
                if prev is not None:
                    prev.close()  # let the upstream stage see SIGPIPE
                prev = None if last else p.stdout
                procs.append(p)
            procs[-1].wait(timeout=TIMEOUT)
            for p in procs[:-1]:
                p.wait(timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            for p in procs:
                p.kill()
            raise UnsafeQuery("query exceeded %d s" % TIMEOUT)
        finally:
            for p in procs:
                if p.stdout and not p.stdout.closed:
                    p.stdout.close()
        last = procs[-1]
        if last.returncode == -signal.SIGXFSZ or out_f.tell() >= MAX_OUTPUT:
            for p in procs:
                if p.poll() is None:
                    p.kill()
            raise UnsafeQuery("query output exceeded %d bytes" % MAX_OUTPUT)
        out_f.seek(0)
        err_f.seek(0)
        return Result(out_f.read().decode("utf-8", "replace"), err_f.read().decode("utf-8", "replace"),
                      last.returncode)
