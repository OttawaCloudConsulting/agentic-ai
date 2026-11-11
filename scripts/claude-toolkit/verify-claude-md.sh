#!/usr/bin/env bash
# verify-claude-md.sh — decay gate for a CLAUDE.md.
#
# CLI:  bash .claude/scripts/verify-claude-md.sh [PATH]     exit 0 pass, 1 fail
#       (default PATH: $CLAUDE_PROJECT_DIR/CLAUDE.md, else ./CLAUDE.md)
# Hook: PostToolUse "Edit|Write", command: bash ".../verify-claude-md.sh" --hook
#       Reads the hook payload; does nothing unless the edited file is the project-root
#       CLAUDE.md or a path listed in claudeMdGate.files;
#       on failure prints every problem to stderr and exits 2, which Claude Code shows to
#       the model so it can correct the file. (Exit 1 would only be shown to the user.)
#
# Checks, configured by .claude/toolkit.config.json -> claudeMdGate (all optional):
#   maxBytes            size gate (default 10240)
#   volatilePatterns    regexes that must not appear (default: AWS resource IDs, private
#                       IPv4 addresses and CIDRs, 40-hex commit SHAs)
#   staleStrings        literal strings that must not appear (project overlay)
#   requiredLines       literal strings that must appear (project overlay)
#   neverMustCiteDeny   (default true) every rule opened by "Never"/"never" cites the deny
#                       that backs it as "(deny: <rule>)", and <rule> is in permissions.deny
#                       of a settings file the session loads: project settings.json and
#                       settings.local.json, ~/.claude/settings.json, the managed settings
#                       file where readable, and any path in extraSettings. A citation found
#                       only outside the project is a warning; files passed with --settings
#                       cannot be seen. A citation whose command words do not appear in the
#                       rule is a warning ("may not cover the rule").
#   extraSettings       more settings files to read deny rules from
#   sentinels           installer sentinel names to check (default CLAUDE-TOOLKIT,
#                       DEFENSIVE-PROTOCOL-V2, DP2-OVER-ENGINEERING): when either marker of a
#                       pair is present, exactly one BEGIN and one END, BEGIN first
#   Always: every backticked repository path (with a / and a file extension) exists.
#
# Requires python3 (standard library only).
set -uo pipefail

MODE="cli"
TARGET=""
case "${1:-}" in
  --hook) MODE="hook" ;;
  -h|--help) sed -n '2,32p' "$0"; exit 0 ;;
  "") ;;
  *) TARGET="$1" ;;
esac

if ! command -v python3 >/dev/null 2>&1; then
  printf 'decay-gate FAIL: python3 unavailable — cannot verify CLAUDE.md\n' >&2
  [[ "$MODE" == "hook" ]] && exit 2 || exit 1
fi

# The program arrives on fd 3; stdin stays free for the hook payload (which can be far
# larger than an argument may be).
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 -I /dev/fd/3 "$MODE" "$TARGET" "$HERE" 3<<'PY'
import json, os, re, sys, traceback

mode, target, here = sys.argv[1], sys.argv[2], sys.argv[3]
fail_code = 2 if mode == "hook" else 1


def main(target):
    if mode == "hook":
        # project root: CLAUDE_PROJECT_DIR, else <root>/.claude/scripts/ (installed layout)
        proj = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.path.join(here, "..", ".."))
        try:
            payload = sys.stdin.read()
            data = json.loads(payload) if payload.strip() else {}
        except ValueError:
            return 0  # not our payload to judge
        tin = data.get("tool_input") if isinstance(data, dict) else None
        fp = (tin or {}).get("file_path") if isinstance(tin, dict) else None
        if not isinstance(fp, str) or not fp:
            return 0
        cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else proj
        target = os.path.realpath(fp if os.path.isabs(fp) else os.path.join(cwd, fp))
        # Only the project-root CLAUDE.md, plus claudeMdGate.files: a sibling repo's or the
        # user-level CLAUDE.md is not judged against this project's config and denies.
        gated = {os.path.join(proj, "CLAUDE.md")}
        try:
            with open(os.path.join(proj, ".claude", "toolkit.config.json"), encoding="utf-8") as fh:
                for f in ((json.load(fh) or {}).get("claudeMdGate") or {}).get("files") or []:
                    gated.add(os.path.realpath(os.path.join(proj, f)))
        except (OSError, ValueError, AttributeError):
            pass
        if target not in gated:
            return 0
    elif not target:
        target = os.path.join(os.environ.get("CLAUDE_PROJECT_DIR", "."), "CLAUDE.md")
    return check(os.path.realpath(target))


def check(target):
    problems, warnings = [], []
    if not os.path.isfile(target):
        sys.stderr.write("decay-gate FAIL: no such file: %s\n" % target)
        return fail_code

    tdir = os.path.dirname(target)
    if os.path.isdir(os.path.join(tdir, ".claude")):
        root = tdir
    else:
        root = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or tdir)

    cfg = {}
    cfg_path = os.path.join(root, ".claude", "toolkit.config.json")
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, encoding="utf-8") as fh:
                cfg = (json.load(fh) or {}).get("claudeMdGate") or {}
            if not isinstance(cfg, dict):
                raise ValueError("claudeMdGate is not an object")
        except (OSError, ValueError, AttributeError) as exc:
            problems.append("cannot read %s: %s" % (cfg_path, exc))
            cfg = {}

    raw = open(target, "rb").read()
    text = raw.decode("utf-8", errors="replace")

    # ── size ─────────────────────────────────────────────────────────────────────
    max_bytes = cfg.get("maxBytes", 10240)
    if len(raw) > max_bytes:
        problems.append("CLAUDE.md is %d bytes, over the %d-byte gate" % (len(raw), max_bytes))

    # ── volatile identifiers ─────────────────────────────────────────────────────
    volatile = cfg.get("volatilePatterns") or [
        r"\b(?:i|subnet|sg|vpc|rtb|eni|ami|vol|igw|nat|tgw|vpce|acl)-[0-9a-f]{8,17}\b",
        r"\b(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}(?:/\d{1,2})?\b",
        r"\b[0-9a-f]{40}\b",
    ]
    for pat in volatile:
        try:
            m = re.search(pat, text)
        except re.error as exc:
            problems.append("invalid volatilePatterns entry %r: %s" % (pat, exc))
            continue
        if m:
            problems.append("volatile identifier present (%s): %s" % (pat, m.group(0)))

    for s in cfg.get("staleStrings") or []:
        if s in text:
            problems.append("stale string present: %s" % s)
    for s in cfg.get("requiredLines") or []:
        if s not in text:
            problems.append("required line missing: %s" % s)

    sentinel_names = cfg.get("sentinels") or ["CLAUDE-TOOLKIT", "DEFENSIVE-PROTOCOL-V2", "DP2-OVER-ENGINEERING"]
    # Installer blocks are not judged for paths or "Never" rails: a reinstall never rewrites them.
    # Blank them out, keeping newlines so line numbers stay right.
    never_text = text
    for name in sentinel_names:
        pat = re.compile(re.escape("<!-- BEGIN %s -->" % name) + r".*?" + re.escape("<!-- END %s -->" % name), re.S)
        never_text = pat.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), never_text)

    # ── referenced paths exist ───────────────────────────────────────────────────
    for p in sorted(set(re.findall(r"`([A-Za-z0-9_.][A-Za-z0-9_./-]*/[A-Za-z0-9_.-]*\.[A-Za-z0-9]{1,8})`", never_text))):
        if not os.path.exists(os.path.join(root, p)):
            problems.append("referenced path does not exist: %s" % p)

    # ── "Never" rails cite a deny that exists ────────────────────────────────────
    def deny_sources():
        files = [("project", os.path.join(root, ".claude", "settings.json")),
                 ("project", os.path.join(root, ".claude", "settings.local.json")),
                 ("user", os.path.join(os.path.expanduser("~"), ".claude", "settings.json")),
                 ("managed", "/etc/claude-code/managed-settings.json"),
                 ("managed", "/Library/Application Support/ClaudeCode/managed-settings.json")]
        for extra in cfg.get("extraSettings") or []:
            files.append(("extra", extra if os.path.isabs(extra) else os.path.join(root, extra)))
        out = {}
        for scope, f in files:
            try:
                with open(f, encoding="utf-8") as fh:
                    for rule in ((json.load(fh) or {}).get("permissions") or {}).get("deny") or []:
                        out.setdefault(rule, set()).add(scope)
            except (OSError, ValueError, AttributeError):
                continue
        return out

    if cfg.get("neverMustCiteDeny", True):
        denies = deny_sources()
        # a rule opened by Never/never: at the start of a line, a list item or a sentence,
        # optionally bolded. Its text runs to the next blank line or list item (max 400 chars).
        opener = re.compile(r"(?:^|\n)[ \t]*(?:[-*+][ \t]+|\d+\.[ \t]+)?(?:\*\*)?(?=[Nn]ever\b)"
                            r"|(?<=[.!?][ \t])(?:\*\*)?(?=[Nn]ever\b)")
        openers = list(opener.finditer(never_text))
        for k, m in enumerate(openers):
            start = m.end()
            end = len(never_text)
            nxt = re.search(r"\n[ \t]*\n|\n[ \t]*(?:[-*+]|\d+\.)[ \t]", never_text[start:])
            if nxt:
                end = start + nxt.start()
            if k + 1 < len(openers):
                end = min(end, openers[k + 1].start())  # a rule's citation scope ends at the next rule
            rule = never_text[start:min(end, start + 400)]
            line_no = never_text.count("\n", 0, start) + 1
            cites = re.findall(r"\(deny:\s*([^()]*(?:\([^()]*\))?[^()]*)\)", rule)
            if not cites:
                problems.append("line %d: a \"Never\" rule cites no deny: %s" % (line_no, rule.strip().splitlines()[0][:100]))
                continue
            for c in cites:
                c = c.strip()
                scopes = denies.get(c)
                if not scopes:
                    problems.append("line %d: cited deny is not in any loaded settings file: %s" % (line_no, c))
                    continue
                if "project" not in scopes:
                    warnings.append("line %d: cited deny exists only in %s settings: %s" % (line_no, "/".join(sorted(scopes)), c))
                inner = re.sub(r"^[A-Za-z]+\(|\)$", "", c)
                words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z-]{2,}", inner) if not w.startswith("-")]
                before = rule.split("(deny:")[0].lower()
                if words and not any(w in before for w in words):
                    warnings.append("line %d: cited deny %s may not cover the rule's verb" % (line_no, c))
        if re.search(r"\(deny:", text) and not denies:
            warnings.append("no settings file with permissions.deny was readable; files passed with --settings cannot be seen")

    # ── installer sentinel pairs ─────────────────────────────────────────────────
    for name in sentinel_names:
        b, e = "<!-- BEGIN %s -->" % name, "<!-- END %s -->" % name
        nb, ne = text.count(b), text.count(e)
        if nb == 0 and ne == 0:
            continue
        if nb != 1 or ne != 1:
            problems.append("sentinel %s: expected exactly one BEGIN and one END, found %d/%d" % (name, nb, ne))
        elif text.index(b) > text.index(e):
            problems.append("sentinel %s: END precedes BEGIN" % name)

    for w in warnings:
        sys.stderr.write("decay-gate WARN: %s\n" % w)
    if problems:
        for p in problems:
            sys.stderr.write("decay-gate FAIL: %s\n" % p)
        sys.stderr.write("decay-gate: %d problem(s) in %s\n" % (len(problems), target))
        return fail_code
    if mode != "hook":
        print("decay-gate: OK %s (%d bytes)" % (target, len(raw)))
    return 0


try:
    sys.exit(main(target))
except SystemExit:
    raise
except Exception:
    sys.stderr.write("decay-gate FAIL: the gate crashed:\n" + traceback.format_exc())
    sys.exit(fail_code)
PY
