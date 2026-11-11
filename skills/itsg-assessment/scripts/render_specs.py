"""Render exhibit specs into the phase outputs (Phase 1 discovery, Phase 2 mapping, Phase 3 gap analysis, Phase 4 documents).

usage: python3 render_specs.py check SPEC.json|SPEC_DIR [...] [--root ROOT]   validate only
       python3 render_specs.py apply SPEC_DIR [--root ROOT]                   validate all, then write

ROOT is the assessment root (default: current directory). Spec format: references/exhibit-specs.md.
"""
import json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import safe_query  # noqa: E402  (no shell: queries come from documents)

LANG = {'.ts':'ts','.js':'js','.tf':'hcl','.hcl':'hcl','.json':'json','.md':'markdown','.yml':'yaml','.yaml':'yaml','.conf':'nginx','.sh':'sh','.tfvars':'hcl'}


def fence_for(body):
    runs = [len(m) for m in re.findall(r'`{3,}', body)]
    return '`' * max(3, (max(runs) + 1) if runs else 3)


def norm(s):
    return re.sub(r'\s+', ' ', s).strip()


class Ex:
    def __init__(self, title, body, lang):
        self.title, self.body, self.lang = title, body, lang

    def render(self, n, level):
        f = fence_for(self.body)
        return f"{'#' * level} Exhibit {n} — {self.title}\n\n{f}{self.lang}\n{self.body}\n{f}\n"


EV = 'docs/evidence/'
MAX = 40
TOKEN = re.compile(r'\[\[([A-Za-z0-9_,\- ]+)\]\]')
ROOT = P1 = P2 = P3 = DOCS = None


def set_root(root):
    global ROOT, P1, P2, P3, DOCS
    ROOT = Path(root).resolve()
    P1 = ROOT / 'docs/compliance/phase1-discovery.md'
    P2 = ROOT / 'docs/compliance/phase2-control-mapping.md'
    P3 = ROOT / 'docs/compliance/phase3-gap-analysis.md'
    DOCS = ROOT / 'docs/compliance/package/documents'


def file_lines(base, path):
    return (ROOT / base / path).read_text().splitlines()


def exhibit(spec_ex, key, out):
    """out: 'p4' shows docs/evidence/ and docs/ prefixes; 'p23' shows paths as Phase 2/3 conventions."""
    x = spec_ex[key]
    if x.get('root') == 'docs' and str(x.get('file', '')).startswith('compliance/'):
        raise ValueError(f"{key}: exhibits may not quote assessment outputs under docs/compliance/")
    base = 'docs/' if x.get('root') == 'docs' else EV
    shown_prefix = base if out == 'p4' else ''
    suffix = f" {x['note']}" if x.get('note') else ''
    if 'query' in x:
        cmd = x['query']
        if out == 'p4':
            shown, cwd = cmd.replace('{ev}', EV).replace('{docs}', 'docs/'), ROOT
        else:
            shown, cwd = cmd.replace('{ev}', '').replace('{docs}', '../'), ROOT / EV
        try:
            res = safe_query.run(shown, cwd)
        except safe_query.UnsafeQuery as exc:
            raise ValueError(f"{key}: query refused: {exc}")
        if res.returncode != 0 and not res.stdout:
            raise ValueError(f"{key}: query failed: {res.stderr.strip()[:200]}")
        return Ex(f"`{shown_prefix}{x['on']}` — query{suffix}", f"$ {shown}\n{res.stdout.rstrip()}", 'sh')
    L = file_lines(base, x['file'])
    a, b = x['start'], x['end']
    if not (1 <= a <= b <= len(L)):
        raise ValueError(f"{key}: range {a}-{b} outside {x['file']} ({len(L)} lines)")
    body = '\n'.join(L[a - 1:b])
    for s in x.get('redact', []):
        if s not in body:
            raise ValueError(f"{key}: redact value not found")
        body = body.replace(s, '<redacted>')
    rng = f"{a}" if a == b else f"{a}-{b}"
    lang = LANG.get(Path(x['file']).suffix, '')
    return Ex(f"`{shown_prefix}{x['file']}:{rng}`{suffix}", body, lang)


class Numbering:
    def __init__(self, spec, out):
        self.spec, self.out, self.n, self.ex = spec, out, {}, {}

    def sub(self, text):
        def rep(m):
            keys = [k.strip() for k in m[1].split(',')]
            nums = []
            for k in keys:
                if k not in self.spec['exhibits']:
                    raise ValueError(f"unknown exhibit key {k}")
                if k not in self.n:
                    self.n[k] = len(self.n) + 1
                    self.ex[self.n[k]] = exhibit(self.spec['exhibits'], k, self.out)
                nums.append(self.n[k])
            return '(' + ', '.join(f'Exhibit {x}' for x in nums) + ')'
        return TOKEN.sub(rep, text)

    def check(self, where):
        if len(self.n) > MAX:
            raise ValueError(f"{where}: {len(self.n)} exhibits; limit {MAX}")


def fence_mask(L):
    """True for lines inside a fenced code block (including the fence lines)."""
    mask, fence = [], None
    for l in L:
        m = re.match(r'^(`{3,})', l)
        if fence:
            mask.append(True)
            if m and m[1] == fence and not l[len(fence):].strip():
                fence = None
        elif m:
            fence = m[1]
            mask.append(True)
        else:
            mask.append(False)
    return mask


def nums_in(text):
    return [int(n) for g in re.findall(r'\((Exhibit \d+(?:, Exhibit \d+)*)\)', text) for n in re.findall(r'\d+', g)]


def strip_exhibits(lines):
    """Drop an existing trailing exhibits block (first '#### ' heading onward) from a section."""
    fm = fence_mask(lines)
    for i, l in enumerate(lines):
        if l.startswith('#### ') and not fm[i]:
            return lines[:i]
    return lines


# ---------- Phase 4 ----------
def render_p4(spec, apply):
    if not spec.get('phase4'):
        return
    doc = next(DOCS.glob(f"{spec['control'][:2]}/{spec['doc']}"), None) if spec.get('doc') else None
    if doc is None:
        raise ValueError("phase4: 'doc' filename missing or not found")
    t = doc.read_text()
    # an APPROVED document is never modified (the same rule as evidence_docs.py)
    if re.search(r'^Status:\s*APPROVED\s*$', t, re.M):
        print(f"APPROVED, not modified: {doc}")
        return
    if '### Exhibits\n' in t:
        t = t[:t.index('### Exhibits\n')] + t[t.index('### References\n'):]
    num = Numbering(spec, 'p4')
    art = t[t.index('### Artifacts'):t.index('### References')]
    rows = re.findall(r'^\| \*\*(.*)\*\* \| (.*) \|$', art, re.M)
    labels = {re.match(r'^\(([A-Za-z0-9]+)\)', r).group(1) if re.match(r'^\(([A-Za-z0-9]+)\)', r) else '': r for r, _ in rows}
    new_rows = []
    for r, resp in rows:
        lab = re.match(r'^\(([A-Za-z0-9]+)\)', r)
        lab = lab.group(1) if lab else ''
        hit = [p for p in spec['phase4'] if p['req'] == lab]
        if len(hit) > 1:
            raise ValueError(f"phase4: requirement {lab} listed twice")
        if hit:
            resp = num.sub(hit[0]['response'])
            if '|' in resp.replace('\\|', ''):
                raise ValueError(f"phase4 {lab}: unescaped pipe in response")
        new_rows.append((r, resp))
    for p in spec['phase4']:
        if p['req'] not in labels:
            raise ValueError(f"phase4: requirement label {p['req']!r} not in document {sorted(labels)}")
    num.check('phase4')
    for (r, old), (_, new) in zip(rows, new_rows):
        t = t.replace(f"| **{r}** | {old} |", f"| **{r}** | {new} |", 1)
    if num.n:
        out = ['### Exhibits', '']
        for r, resp in new_rows:
            ns = list(dict.fromkeys(nums_in(resp)))
            if not ns:
                continue
            out += [f"#### {norm(r.replace('<br>', ' '))}", '']
            out += [num.ex[n].render(n, 5) for n in ns]
        t = t.replace('\n### References\n', '\n' + '\n'.join(out).rstrip('\n') + '\n\n### References\n', 1)
    if apply:
        doc.write_text(t)


# ---------- Phase 2 ----------
def section_bounds(L, cid):
    head = re.compile(rf'^### {re.escape(cid)}: ')
    fm = fence_mask(L)
    s = next((i for i, l in enumerate(L) if head.match(l) and not fm[i]), None)
    if s is None:
        raise ValueError(f"phase2: no ### {cid}: section")
    e = next(i for i in range(s + 1, len(L)) if not fm[i] and (L[i].startswith('### ') or L[i].startswith('## ')))
    return s, e


def render_p2(spec, L):
    p2 = spec.get('phase2')
    if not p2:
        return L
    s, e = section_bounds(L, spec['control'])
    sec = strip_exhibits(L[s:e])
    while sec and sec[-1] == '':
        sec.pop()
    num = Numbering(spec, 'p23')
    groups, seen = [], set()
    for row in p2.get('rows', []):
        comp = row['component']
        idx = [i for i, l in enumerate(sec) if re.match(rf'^\|\s*{re.escape(comp)}\s*\|', l)]
        if 'nth' in row:
            if not 1 <= row['nth'] <= len(idx):
                raise ValueError(f"phase2: component {comp!r} has {len(idx)} rows; nth {row['nth']} out of range")
            idx = [idx[row['nth'] - 1]]
        if len(idx) != 1:
            raise ValueError(f"phase2: component row {comp!r} found {len(idx)} times; add \"nth\"")
        cells = re.match(r'^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*(.*?)\s*\|\s*([^|]+?)\s*\|\s*$', sec[idx[0]])
        if not cells:
            raise ValueError(f"phase2: cannot parse row {comp}")
        ev = num.sub(row['evidence'])
        if '|' in ev.replace('\\|', ''):
            raise ValueError(f"phase2 {comp}: unescaped pipe")
        sec[idx[0]] = f"| {cells[1].strip()} | {cells[2].strip()} | {ev} | {cells[4].strip()} |"
        prev = next((g for g in groups if g[0] == comp), None)
        if prev:
            prev[1].extend(nums_in(ev))
        else:
            groups.append((comp, nums_in(ev)))
    notes_nums = []
    for r in p2.get('replace', []):
        hits = [i for i, l in enumerate(sec) if r['old'] in l]
        if len(hits) != 1 or sec[hits[0]].count(r['old']) != 1:
            raise ValueError(f"phase2 replace: {r['old'][:60]!r} found {len(hits)} lines")
        new = num.sub(r['new'])
        sec[hits[0]] = sec[hits[0]].replace(r['old'], new)
        notes_nums += nums_in(new)
    shown = {n for _, ns in groups for n in ns}
    rest = [n for n in dict.fromkeys(notes_nums) if n not in shown]
    if rest:
        groups.append(('Notes', rest))
    num.check('phase2')
    if num.n:
        block = []
        for label, ns in groups:
            ns = list(dict.fromkeys(ns))
            if ns:
                block += [f"#### {label}", ''] + [num.ex[n].render(n, 5) for n in ns]
        sec += [''] + '\n'.join(block).rstrip('\n').split('\n')
    sec.append('')
    return L[:s] + sec + L[e:]


# ---------- Phase 3 ----------
def render_p3(spec, t):
    p3 = spec.get('phase3')
    if not p3:
        return t
    head = f"### {spec['control']}: "
    T = t.split('\n')
    fm = fence_mask(T)
    starts = [i for i, l in enumerate(T) if l.startswith(head) and not fm[i]]
    if not starts:
        raise ValueError("phase3: no entry for control")
    si = starts[0]
    ei = next((i for i in range(si + 1, len(T)) if not fm[i] and (T[i].startswith('### ') or T[i].startswith('## '))), len(T))
    s = sum(len(l) + 1 for l in T[:si])
    e = sum(len(l) + 1 for l in T[:ei]) - 1 if ei < len(T) else len(t)
    ent = t[s:e]
    cut = re.search(r'^#### Exhibit ', ent, re.M)
    if cut:
        ent = ent[:cut.start()]
    num = Numbering(spec, 'p23')
    for r in p3:
        if ent.count(r['old']) != 1:
            raise ValueError(f"phase3 replace: {r['old'][:60]!r} found {ent.count(r['old'])} times")
        ent = ent.replace(r['old'], num.sub(r['new']))
    num.check('phase3')
    ent = ent.rstrip('\n') + '\n'
    if num.n:
        ent += '\n' + '\n'.join(num.ex[n].render(n, 4) for n in range(1, len(num.n) + 1)).rstrip('\n') + '\n'
    return t[:s] + ent + t[e:]


# ---------- Phase 1 ----------


def render_p1(spec, apply):
    reps = spec.get('phase1')
    if not reps:
        return
    L = P1.read_text().split('\n')
    fm = fence_mask(L)
    heads = [i for i, l in enumerate(L) if l.startswith('#') and not fm[i]]
    bounds = {}
    for n, i in enumerate(heads):
        bounds.setdefault(L[i], (i, heads[n + 1] if n + 1 < len(heads) else len(L)))
    for r in reps:
        if r['section'] not in bounds:
            raise ValueError(f"phase1: no section heading {r['section']!r}")
    num = Numbering(spec, 'p23')
    out, last = [], 0
    for h in sorted({r['section'] for r in reps}, key=lambda s: bounds[s][0]):
        s, e = bounds[h]
        sec = L[s:e]
        ns = []
        for r in [r for r in reps if r['section'] == h]:
            hits = [i for i, l in enumerate(sec) if r['old'] in l]
            if len(hits) != 1 or sec[hits[0]].count(r['old']) != 1:
                raise ValueError(f"phase1 replace in {h}: {r['old'][:60]!r} found {len(hits)} lines")
            new = num.sub(r['new'])
            sec[hits[0]] = sec[hits[0]].replace(r['old'], new)
            ns += nums_in(new)
        while sec and sec[-1] == '':
            sec.pop()
        level = len(h) - len(h.lstrip('#')) + 1
        ns = list(dict.fromkeys(ns))
        if len(ns) > MAX:
            raise ValueError(f"phase1 section {h}: {len(ns)} exhibits; limit {MAX}")
        if ns:
            sec += [''] + '\n'.join(num.ex[n].render(n, min(level, 5)) for n in ns).rstrip('\n').split('\n')
        sec.append('')
        out += L[last:s] + sec
        last = e
    out += L[last:]
    if apply:
        P1.write_text('\n'.join(out))


def run(specs, apply):
    L = P2.read_text().split('\n')
    t3 = P3.read_text()
    errors = 0
    for path in specs:
        spec = json.loads(Path(path).read_text())
        try:
            render_p4(spec, apply)
            render_p1(spec, apply)
            L = render_p2(spec, L)
            t3 = render_p3(spec, t3)
        except (ValueError, StopIteration, OSError) as e:
            errors += 1
            print(f"ERROR {spec.get('control', path)}: {e}")
    if apply and not errors:
        P2.write_text('\n'.join(L))
        P3.write_text(t3)
    print(f"specs: {len(specs)}  errors: {errors}  {'written' if apply and not errors else 'not written'}")
    return errors


if __name__ == '__main__':
    argv = sys.argv[1:]
    root = '.'
    if '--root' in argv:
        i = argv.index('--root')
        root = argv[i + 1]
        del argv[i:i + 2]
    set_root(root)
    mode, *args = argv
    specs = sorted(str(p) for a in args for p in (Path(a).glob('*.json') if Path(a).is_dir() else [Path(a)]))
    if run(specs, False):
        sys.exit(1)
    sys.exit(1 if mode == 'apply' and run(specs, True) else 0)
