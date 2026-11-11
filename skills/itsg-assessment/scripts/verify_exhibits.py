"""Verify the exhibits and citations in the assessment outputs.

usage: python3 verify_exhibits.py [assessment-root]   (default: current directory)

Checks:
  1. every file exhibit body equals its source lines (except <redacted> lines)
  2. every query exhibit reproduces its displayed output (Phases 1-3 run from docs/evidence/, Phase 4 from the root)
  3. Phase 2 controls and Phase 3 entries: exhibit markers match exhibit headings
  4. exhibits contain no apparent secret
  5. citation format (phase-templates.md, Citation Format)
"""
import glob, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import safe_query  # noqa: E402  (no shell: queries come from documents)

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path.cwd()
HEAD = re.compile(r'^#{4,6} Exhibit (\d+) — `([^`]+?):(\d+)(?:-(\d+))?`.*$')
QHEAD = re.compile(r'^#{4,6} Exhibit (\d+) — `[^`]+` — query')
SECRET = re.compile(r'AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|(?i:password|secret|token)["\']?\s*[:=]\s*["\'](?!\[REDACTED)[A-Za-z0-9/+=_\-]{12,}["\']')
MARK = re.compile(r'\((Exhibit \d+(?:, Exhibit \d+)*)\)')
PHASE_OUT = r'(?:phase1-discovery|phase2-control-mapping|phase3-gap-analysis)\.md'
LINT = [
    (re.compile(PHASE_OUT + r':\d'), 'line citation into a phase output; cite the section'),
    (re.compile(PHASE_OUT + r'`?[^(|`]{0,80}\((?:e\.g\. )?lines? \d'), 'line citation into a phase output; cite the section'),
    (re.compile(r'`:\d+`–`\d+`|\.\w+:\d+`–`\d+`'), 'en-dash range; use `:a-b` in one code span'),
]
REPO_NO_CODE = re.compile(r'(?<![/\w])`[a-z][a-z0-9-]*@[0-9a-f]{7,8}/[^`\s]*\.\w+(?::\d|`)')
# Documents whose terms forbid excerpts must be cited by page. Default: the AWS Artifact
# assessment reports; a workspace adds its own titles, one regex per line, in
# docs/compliance/restricted-titles.txt.
_RESTRICTED = [r'Assessment\+?Summary\+?Report', r'Assessment Summary Report']
_RT = ROOT / 'docs/compliance/restricted-titles.txt'
if _RT.is_file():
    _RESTRICTED += [t.strip() for t in _RT.read_text().splitlines() if t.strip() and not t.startswith('#')]
PDF = re.compile('|'.join(f'(?:{t})' for t in _RESTRICTED))
QCITE = re.compile(r'questionnaire/([A-Z]{2})-questionnaire\.md:(\d+)')


def resolve(shown):
    for base in ('', 'docs/evidence/', 'docs/'):
        p = ROOT / base / shown
        if p.is_file():
            return p
    return None


def fenced_blocks(L):
    """Yield (heading_index, fence_start, fence_end) for each exhibit heading followed by a fence."""
    i = 0
    while i < len(L):
        if re.match(r'^#{4,6} Exhibit \d+ — ', L[i]):
            j = i + 1
            while j < len(L) and not L[j].startswith('`'):
                j += 1
            fence = re.match(r'^(`{3,})', L[j])[1]
            k = j + 1
            while not (L[k].startswith(fence) and not L[k][len(fence):].strip()):
                k += 1
            yield i, j, k
            i = k + 1
        else:
            i += 1


def unfenced_lines(L):
    out, fence = [], None
    for idx, l in enumerate(L):
        m = re.match(r'^(`{3,})', l)
        if fence:
            if m and m[1] == fence and not l[len(fence):].strip():
                fence = None
            continue
        if m:
            fence = m[1]
            continue
        out.append((idx, l))
    return out


def check_exhibits(path, query_cwd):
    errs, nf, nq = [], 0, 0
    L = Path(path).read_text().split('\n')
    for i, j, k in fenced_blocks(L):
        body = L[j + 1:k]
        m = HEAD.match(L[i])
        if m:
            nf += 1
            shown, a = m[2], int(m[3])
            b = int(m[4] or a)
            src = resolve(shown)
            if src is None:
                errs.append(f"{path}: Exhibit {m[1]}: source {shown} not found")
            else:
                want = src.read_text().splitlines()[a - 1:b]
                if len(want) != len(body) or any(w != g and '<redacted>' not in g for w, g in zip(want, body)):
                    errs.append(f"{path}: Exhibit {m[1]}: body differs from {shown}:{a}-{b}")
        elif QHEAD.match(L[i]) and body and body[0].startswith('$ '):
            nq += 1
            try:
                res = safe_query.run(body[0][2:], query_cwd)
            except safe_query.UnsafeQuery as exc:
                errs.append(f"{path}: Exhibit {QHEAD.match(L[i])[1]}: query refused: {exc}")
                continue
            # a failing command that printed nothing must not "reproduce" an empty exhibit;
            # grep's exit 1 for no match prints nothing on stderr, so it still passes
            if res.returncode != 0 and res.stderr.strip():
                errs.append(f"{path}: Exhibit {QHEAD.match(L[i])[1]}: query failed: {res.stderr.strip()[:120]}")
                continue
            if res.stdout.rstrip() != '\n'.join(body[1:]).rstrip():
                errs.append(f"{path}: Exhibit {QHEAD.match(L[i])[1]}: query output no longer matches")
        for line in body:
            if SECRET.search(line):
                errs.append(f"{path}: {L[i][:40]}: possible secret: {line.strip()[:60]}")
    return nf, nq, errs


def check_markers(path):
    errs = []
    L = Path(path).read_text().split('\n')
    cur, blocks = None, []
    for idx, l in unfenced_lines(L):
        h = re.match(r'^### ([A-Z]{2}-\d+(?:\(\d+\))?): ', l)
        if h:
            cur = [h[1], []]
            blocks.append(cur)
        elif l.startswith('### ') or l.startswith('## '):
            cur = None
        elif cur is not None:
            cur[1].append(l)
    for cid, lines in blocks:
        t = '\n'.join(lines)
        marks = {int(n) for g in MARK.findall(t) for n in re.findall(r'\d+', g)}
        heads = {int(n) for n in re.findall(r'^#{4,5} Exhibit (\d+) — ', t, re.M)}
        if marks != heads:
            errs.append(f"{path}: {cid}: markers without exhibit {sorted(marks - heads)}, exhibits without marker {sorted(heads - marks)}")
    return errs


def lint(path, require_code_prefix):
    errs = []
    L = Path(path).read_text().split('\n')
    qcache = {}
    for idx, l in unfenced_lines(L):
        for rx, msg in LINT:
            if rx.search(l):
                errs.append(f"{path}:{idx + 1}: {msg}")
        if require_code_prefix and REPO_NO_CODE.search(l):
            errs.append(f"{path}:{idx + 1}: repository path without `code/` prefix")
        if l.startswith('|') and PDF.search(l) and not re.search(r'\bp(?:ages?|p?\.)\s*\d', l):
            errs.append(f"{path}:{idx + 1}: restricted document cited without a page")
        for fam, n in QCITE.findall(l):
            q = ROOT / 'docs/compliance/questionnaire' / f'{fam}-questionnaire.md'
            if q.is_file():
                ql = qcache.setdefault(fam, q.read_text().splitlines())
                if 0 < int(n) <= len(ql) and re.match(r'^\s*(?:\*\*)?Response:(?:\*\*)?\s*$', ql[int(n) - 1]):
                    errs.append(f"{path}:{idx + 1}: questionnaire citation points at the Response: label ({fam}:{n})")
    return errs


comp = ROOT / 'docs/compliance'
ev = ROOT / 'docs/evidence'
phases = [(comp / f, ev) for f in ('phase1-discovery.md', 'phase2-control-mapping.md', 'phase3-gap-analysis.md')]
docs = [(Path(p), ROOT) for p in sorted(glob.glob(str(comp / 'package/documents/*/*.md')))]
nf = nq = 0
errors = []
for path, cwd in phases + docs:
    if not path.is_file():
        continue
    a, b, e = check_exhibits(path, cwd)
    nf, nq, errors = nf + a, nq + b, errors + e
    errors += lint(path, require_code_prefix=path.name != 'phase1-discovery.md')
for name in ('phase2-control-mapping.md', 'phase3-gap-analysis.md'):
    if (comp / name).is_file():
        errors += check_markers(comp / name)
for e in errors:
    print('ERROR', e)
print(f"file exhibits: {nf}  query exhibits: {nq}  errors: {len(errors)}")
sys.exit(1 if errors else 0)
