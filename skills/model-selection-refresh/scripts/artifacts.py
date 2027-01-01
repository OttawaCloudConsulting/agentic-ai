"""Create the eight NotebookLM artifacts and check what they say against the routing data."""
import os
import re
import time

from analyse import SLOTS
from changelog import LABELS
from common import ASSETS, Data, Stop, read
from docs import facts

MAX_ATTEMPTS = 3  # the first try and two retries
TASK_WORDS = {"build": r"build", "quality": r"review|quality", "ui": r"front-?end|\bui\b", "docs": r"documentation|\bdocs\b", "research": r"research",
              "office": r"office", "finance": r"financ", "salesmkt": r"sales", "agentic": r"agentic"}

_TIER = "(?:" + "|".join(LABELS[s] for s in SLOTS) + ")"
HEADING = re.compile(rf"(?:^|[;|.,(]\s*)({_TIER}(?:\s*(?:/|,|&|\+|\band\b)\s*{_TIER})*)(?:\s+(?:picks?|tiers?))?\s*(?::|[–—-]\s|$)", re.I)
ANNOTATION = re.compile(r"[.;,(]?\s*\b(near-?\s?miss(?:es)?|est(?:\.|imated)?\s+alternatives?)\s*:", re.I)
MORE_EFFORTS = re.compile(r"[\s*]*\(?\s*(?:/|,|&|\+|[–—-]|\b(?:or|and|to)\b)\s*(?:none|default|minimal|low|medium|high|xhigh|max|ultra|persistent)\b(?!-|\s+[a-z]{3})", re.I)  # "medium/high"


def slots_in(heading):
    return [s for s in SLOTS if re.search(rf"\b{LABELS[s]}\b", heading, re.I)]


def spec():
    return read(os.path.join(ASSETS, "artifacts.json"))


class Checker:
    """Compares text with the picks and figures of one run."""

    def __init__(self, folder):
        data = Data(os.path.join(folder, "data"))
        res = {n: read(os.path.join(folder, "data", f"{n}.json")) for n in ("routing", "coverage")}
        self.routing, self.facts, self.tolerance = res["routing"], facts(data, res), data.policy["tolerance"]
        self.scores = {k: {f"{r['model']} {r['effort']}": r["score"] for r in data.load("index", f"{k}-scores.json")["rows"]} for k in self.routing}
        self.shares = res["coverage"]["indices"]
        self.costs, self.times = ({l: p["x"] for l, p in data.points("dev", a).items()} for a in ("cost", "time"))
        self.names = {}
        for label in self.facts:
            self.names[label.lower()] = label
            short = re.sub(r"^(GPT-([\d.]+) (\w+)|Gemini ([\d.]+) (\w+)) ", lambda m: f"{m[3]} {m[2]} " if m[2] else f"{m[5]} {m[4]} ", label)
            self.names.setdefault(short.lower(), label)
        self.pattern = re.compile("|".join(rf"(?<![\w.]){re.escape(n)}(?![\w‡])" for n in sorted(self.names, key=len, reverse=True)))

    @staticmethod
    def clean(text):
        text = str(text).replace("\u2212", "-")
        return re.sub(r"\s+", " ", re.sub(r"[*_`\\$]{2,}|[*_`\\]", "", str(text))).strip()

    def configs(self, text):
        """[(configuration, text up to the next one)] in reading order."""
        low = self.clean(text).lower()
        found = list(self.pattern.finditer(low))
        return [(self.names[m[0]], low[m.end():found[i + 1].start() if i + 1 < len(found) else len(low)]) for i, m in enumerate(found)]

    @staticmethod
    def close(text, value):
        decimals = len(text.split(".")[1]) if "." in text else 0
        return value is not None and abs(float(text) - value) <= 0.5001 * 10 ** -decimals

    @classmethod
    def same_cost(cls, text, value):
        """Costs are small, so $0.00 or $0.0 would "match" by rounding. Demand a figure within 10% as well."""
        return cls.close(text, value) and abs(float(text) - value) <= 0.1 * value

    def stranger(self, text):
        """A model name we don't compare, or a model without its version and effort, where a pick should be."""
        return re.search(r"\b(opus|sonnet|haiku|fable|astra|sol|neon|helium|terra|luna|carbon|hydrogen|gpt|gemini|claude)\b", text, re.I)

    def others(self, text):
        """A model named besides the configurations `configs` finds."""
        return self.stranger(self.pattern.sub(" ", self.clean(text).lower()))

    def figures(self, text):
        """Wrong costs, times and scores stated right after a configuration."""
        errors = []
        for label, after in self.configs(text):
            after = after.split("|")[0]
            for m in re.findall(r"\$(\d*\.?\d+)", after)[:1]:
                if not self.same_cost(m, self.costs.get(label)):
                    errors.append(f"{label}: cost ${m}, should be ${self.costs.get(label)}")
            for m in re.findall(r"(?<![\d.])(\d+(?:\.\d+)?) ?(?:s|sec|seconds)\b", after)[:1]:
                if not self.close(m, self.times.get(label)):
                    errors.append(f"{label}: time {m} s, should be {self.times.get(label)} s")
            for m in re.findall(r"^[\s:(\[,–-]*(\d{2}\.\d+)(?![\d%])", after):
                if m not in self.facts[label] and f"{float(m):.1f}" not in self.facts[label]:
                    errors.append(f"{label}: score {m} is not one of its figures")
        return errors

    def annotations(self, key, slot, text):
        """(text before the guide's "Near-miss: ..." and "Est. alternative: ...", errors in those)."""
        r, where = self.routing[key], f"{self.routing[key]['name']}, {LABELS[slot].lower()}"
        body, *rest = ANNOTATION.split(self.clean(text))
        for kind, note in zip(rest[::2], rest[1::2]):
            named, alternative = self.configs(note), r.get(f"{slot}_est_alternative")
            if kind.lower().startswith("near"):
                right = {c for c, _ in named} <= set(r["near_miss"].get(str(self.tolerance.get(slot, "")), []))
            else:
                right = not named or bool(alternative) and [c for c, _ in named] == [alternative["config"]]
            for c, after in named:
                share, score = re.search(r"(\d+(?:\.\d+)?) ?%", after), re.search(r"(?<![$\d.-])(\d+(?:\.\d+)?)(?![\d.]* ?(?:s\b|%))", after)
                right = right and (not share or self.close(share[1], self.shares[key].get(c, 0) * 100)) and (not score or self.close(score[1], self.scores[key].get(c)))
            if not right or self.others(note) or "‡" in note or any(MORE_EFFORTS.match(after) for _, after in named):
                return body, [f"{where}: wrong {kind.lower()}: {note.strip()[:80]!r}"]
        return body, []

    def pick(self, key, slot, cell, need_score=True):
        want = (self.routing[key][slot] or {}).get("config")
        where = f"{self.routing[key]['name']}, {LABELS[slot].lower()}"
        text = self.clean(cell)
        if not text:
            return [f"{where}: blank, should be {want or 'None'}"]
        text, wrong = self.annotations(key, slot, text)
        if wrong:
            return wrong
        found = self.configs(text)
        if want is None:
            return [] if re.match(r"none\b", text, re.I) and not found and not self.others(text) else [f"{where}: {text[:60]!r}, should be None"]
        if not found or found[0][0] != want:
            return [f"{where}: {found[0][0] if found else text[:60]!r}, should be {want}"]
        rest = self.pattern.sub(" ", text.lower())  # an effort can be called "none" too
        if len(found) > 1 or self.others(text) or "‡" in text or re.search(r"\bnone\b", rest) or MORE_EFFORTS.match(found[0][1]):
            return [f"{where}: should be {want} and nothing else: {text[:80]!r}"]
        score = re.search(r"(?<![$\d.-])(\d+(?:\.\d+)?)(?![\d.]* ?(?:s\b|%))", found[0][1])
        if need_score and not score:
            return [f"{where}: no score, should be {self.routing[key][slot]['score']}"]
        if score and not self.close(score[1], self.routing[key][slot]["score"]):
            return [f"{where}: score {score[1]}, should be {self.routing[key][slot]['score']}"]
        return []

    @staticmethod
    def task(text):
        hits = [k for k, words in TASK_WORDS.items() if re.search(words, text, re.I)]
        return hits[0] if len(hits) == 1 else None

    @staticmethod
    def pairing(text):
        if re.search(r"\bpair", text, re.I) and not re.search(r"propos|not (yet )?adopted|hypothes", text, re.I):
            return ["pairing isn't described as a proposal"]
        return [m[0] + ": pairing is only proposed" for m in re.finditer(r"(mandatory|required|must)[^.|\n]{0,20}\bpair\w*|\bpair\w*[^.|\n]{0,20}(mandatory|required)", text, re.I)]

    def report(self, path):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        errors, seen, header = [], set(), None
        for line in text.splitlines():
            if not line.strip().startswith("|"):
                header = None
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            tiers = {i: s for i, c in enumerate(cells) for s in SLOTS if re.match(LABELS[s], self.clean(c), re.I)}
            if header is None:
                header = tiers if len(tiers) >= 3 else {}
                continue
            key = self.task(self.clean(cells[0]))
            if header and key:
                for i, s in header.items():
                    seen.add((key, s))
                    errors += self.pick(key, s, cells[i] if i < len(cells) else "")
        absent = [f"{self.routing[k]['name']}, {LABELS[s].lower()}: missing from the table" for k in self.routing for s in SLOTS if (k, s) not in seen]
        for line in text.splitlines():
            errors += self.figures(line)
        return errors + absent + self.pairing(text)

    def table(self, path):
        import openpyxl
        sheet = openpyxl.load_workbook(path, read_only=True).worksheets[0]
        rows = [["" if v is None else v for v in r] for r in sheet.iter_rows(values_only=True)]
        start = next((i for i, r in enumerate(rows) if any(re.match("tier", str(c), re.I) for c in r)), None)
        if start is None:
            return ["no header row with a Tier column"]
        column = {name: next((i for i, c in enumerate(rows[start]) if re.search(words, str(c), re.I)), None) for name, words in (
            ("task", "task"), ("tier", "tier"), ("model", "model"), ("effort", "effort"), ("score", "score"), ("cost", "cost"), ("time", "time"), ("direct", "direct"))}
        if None in column.values():
            return [f"missing columns: {[k for k, v in column.items() if v is None]}"]
        column["notes"] = next((i for i, c in enumerate(rows[start]) if re.search("note", str(c), re.I)), len(rows[start]))
        errors, seen = [], []
        for r in rows[start + 1:]:
            get = lambda name: self.clean(r[column[name]]) if column[name] < len(r) else ""
            key, slot = self.task(get("task")), next((s for s in SLOTS if re.match(LABELS[s], get("tier"), re.I)), None)
            if not key or not slot:
                if any(str(c).strip() for c in r):
                    errors.append(f"unrecognised row: {[str(c)[:30] for c in r[:4]]}")
                continue
            seen.append((key, slot))
            want, where = self.routing[key][slot], f"{self.routing[key]['name']}, {LABELS[slot].lower()}"
            model, effort = get("model"), get("effort")
            wrong = self.pick(key, slot, model if model.lower().endswith(" " + effort.lower()) or not want else f"{model} {effort}", need_score=False)
            errors += wrong
            if want and not wrong and effort.lower() != want["config"].rsplit(" ", 1)[1].lower():
                errors.append(f"{where}: effort {effort!r}, should be {want['config'].rsplit(' ', 1)[1]}")
            body, bad = self.annotations(key, slot, get("notes"))
            errors += bad
            if {c for c, _ in self.configs(body)} - {(want or {}).get("config")} or self.others(body):
                errors.append(f"{where}: the notes name another model: {body[:80]!r}")
            if not want:
                errors += [f"{where}: {name} is {get(name)!r}, but there is no pick" for name in ("effort", "score", "cost", "time", "direct")
                           if not re.fullmatch(r"(none|n/?a|[–—-])?", get(name), re.I)]
            if wrong or not want:
                continue
            for name, value in (("score", want["score"]), ("cost", want["cost"]), ("time", want["time"]), ("direct", want["direct"])):
                raw = get(name)
                number = re.search(r"-?\d*\.?\d+", raw.replace(",", ""))
                if not number:
                    errors.append(f"{where}: {name} is blank, should be {value}")
                    continue
                text = number[0]
                if name == "direct" and ("%" in raw or float(text) > 1):
                    value *= 100
                if name == "cost" and isinstance(r[column[name]], float):
                    text = f"{float(text):.4f}"  # a spreadsheet number: trailing zeros are lost
                if not (self.same_cost if name == "cost" else self.close)(text, value):
                    errors.append(f"{where}: {name} {raw}, should be {value}")
        errors += [f"{self.routing[k]['name']}, {LABELS[s].lower()}: {seen.count((k, s))} rows, should be 1" for k in self.routing for s in SLOTS if seen.count((k, s)) != 1]
        return errors

    def mindmap(self, path):
        errors, texts = [], []

        def walk(node, above):
            name = self.clean(node.get("name", ""))
            texts.append(name)
            path = above + [name]
            key = next((k for k in (self.task(t) for t in reversed(path)) if k), None)
            parts = [(s, text) for text, tiers in re.findall(r"([^()]*)\(([^()]*)\)", name)  # "Build and ship: Opus 5.6 max (Critical/Fast)"
                     for s in SLOTS if re.search(rf"\b{LABELS[s]}\b", tiers, re.I)]
            if not parts:  # "Critical/Fast: Opus 5.6 max; Bulk: ...", or a parent "Critical" below a task
                heads = list(HEADING.finditer(name))
                parts = [(s, name[h.end():n.start() if n else len(name)]) for h, n in zip(heads, heads[1:] + [None]) for s in slots_in(h[1])]
                parent = HEADING.fullmatch(above[-1]) if above else None
                if not heads and parent and any(self.task(p) for p in above):
                    parts = [(s, name) for s in slots_in(parent[1])]
            if key and not re.search("alternative|near|pair", " ".join(above), re.I) and not re.search("pair", name, re.I):
                for s, text in parts:
                    if self.configs(text) or self.stranger(text) or re.search(r"\bnone\b", text, re.I):
                        errors.extend(self.pick(key, s, text, need_score=False))
            errors.extend(self.figures(name))
            for child in node.get("children", []):
                walk(child, path)

        walk(read(path), [])
        return errors + self.pairing(" | ".join(texts))

    def playable(self, path):
        return [] if os.path.getsize(path) > 500_000 else [f"audio file is only {os.path.getsize(path)} bytes"]


def create(nlm, item, preamble, uploaded):
    wanted = [t for t in uploaded if "/" not in t and not t.startswith("changelog-")] if item["sources"] == "documents" else item["sources"]
    args = [item["kind"]]
    if item["kind"] == "data-table":
        args.append(f"{preamble} {item['focus']}")
    elif item["kind"] == "mindmap":
        args += ["--title", item["title"]]
    else:
        args += ["--prompt" if item["kind"] == "report" else "--focus", f"{preamble} {item['focus']}"]
    return nlm.create(args + item["args"] + ["--source-ids", ",".join(uploaded[t] for t in wanted)])


def advance(root, state, save, nlm, log=print, wait=1500, poll=20):
    """Create what is missing, wait, download and check. Returns the artifacts that still need a person or an agent to read them."""
    plan, journal = spec(), state.setdefault("artifacts", {})
    items = {a["key"]: a for a in plan["artifacts"]}
    live = {a["id"] for a in nlm.artifacts()}
    for j in journal.values():  # deleted by someone since: make it again
        j["attempts"] = [t for t in j["attempts"] if t["id"] in live]
        if j["result"] and j.get("kept") not in live:
            j.update(result=None, kept=None)
    # An artifact made just before an interruption isn't in the journal. Nothing proves it is ours, so it is left alone and reported.
    for key, item in items.items():
        j = journal.setdefault(key, {"attempts": [], "result": None})
        last = j["attempts"][-1] if j["attempts"] else None
        if j["result"] or (last and last["status"] != "failed"):
            continue
        if len(j["attempts"]) >= MAX_ATTEMPTS:
            _settle(nlm, item, j, save)
            continue
        try:
            j["attempts"].append({"id": create(nlm, item, plan["preamble"], state["uploaded"]), "status": "creating", "errors": []})
        except Stop as e:  # nothing was made, so it doesn't count as an attempt
            log(f"{key}: not created: {e}")
        save()
        log(f"{key}: attempt {len(j['attempts'])}")
    checker, deadline = Checker(os.path.join(root, "current")), time.time() + wait
    while True:
        waiting = {k: j["attempts"][-1] for k, j in journal.items() if j["attempts"] and j["attempts"][-1]["status"] == "creating"}
        if not waiting:
            break
        listed = {a["id"]: a for a in nlm.artifacts()}
        for key, attempt in waiting.items():
            found = listed.get(attempt["id"], {"status": "failed", "type": ""})
            if found["status"] == "completed":
                _inspect(root, nlm, checker, items[key], attempt, found["type"], len(journal[key]["attempts"]))
            elif found["status"] in ("failed", "error"):
                journal[key]["attempts"].remove(attempt)  # nothing usable was made, so it doesn't count as an attempt
                if attempt["id"] in listed:
                    nlm.delete_artifact(attempt["id"])
                save()
                log(f"{key}: NotebookLM failed to generate it; run artifacts again")
                continue
            else:
                continue
            log(f"{key}: {attempt['status']}" + (f" ({len(attempt['errors'])} errors)" if attempt["errors"] else ""))
            if attempt["status"] == "passed":
                _settle(nlm, items[key], journal[key], save)
            save()
        if time.time() > deadline:
            raise Stop(f"still generating: {sorted(waiting)}. Run artifacts again.")
        if any(j["attempts"] and j["attempts"][-1]["status"] == "creating" for j in journal.values()):
            time.sleep(poll)
    # Making the data table leaves a question in the chat. It stays until the next run, because all chats go at once and some may be a person's.
    return status(journal)


def _inspect(root, nlm, checker, item, attempt, kind, number):
    os.makedirs(os.path.join(root, "artifacts"), exist_ok=True)
    attempt["file"] = nlm.download(attempt["id"], kind, os.path.join(root, "artifacts", f"{item['key']}-{number}"))
    if item["check"] == "read":
        attempt["status"] = "needs reading"
        return
    attempt["errors"] = getattr(checker, item["check"])(attempt["file"])
    attempt["status"] = "failed" if attempt["errors"] else "passed"


def _settle(nlm, item, j, save):
    """Keep the passing or best attempt and delete the rest. A failed one says so in its title. Safe to repeat."""
    live = {a["id"] for a in nlm.artifacts()}
    made = [a for a in j["attempts"] if a["id"] in live]
    if not made:
        j["attempts"] = []  # all deleted by someone: start again
        save()
        return
    passed = [a for a in made if a["status"] == "passed"]
    keep = passed[0] if passed else min(made, key=lambda a: len(a["errors"]))
    for a in made:
        if a is not keep:
            nlm.delete_artifact(a["id"])
    nlm.rename_artifact(keep["id"], item["title"] if passed else f"FAILED CHECK: {item['title']}")
    j.update(kept=keep["id"], result="passed" if passed else "failed", errors=keep["errors"])
    save()


def verdict(state, save, nlm, key, passed, errors):
    """Record what a reader found in slides or the infographic."""
    item = {a["key"]: a for a in spec()["artifacts"]}[key]
    j = state["artifacts"][key]
    attempt = j["attempts"][-1]
    if attempt["status"] != "needs reading":
        raise Stop(f"{key} isn't waiting to be read (it is {attempt['status']})")
    if not passed and not errors:
        raise Stop("say what is wrong: list each wrong, blank or missing value")
    attempt.update(status="passed" if passed else "failed", errors=[] if passed else errors)
    if passed or len(j["attempts"]) >= MAX_ATTEMPTS:
        _settle(nlm, item, j, save)
    save()


def accept(state, save, nlm, keys):
    """The user accepts failed artifacts as they are."""
    titles = {a["key"]: a["title"] for a in spec()["artifacts"]}
    for key in keys:
        j = state["artifacts"][key]
        if j["result"] == "passed":
            continue
        if j["result"] is None:
            raise Stop(f"{key} isn't finished: run artifacts, or record a verdict, first")
        nlm.rename_artifact(j["kept"], f"{titles[key]} (known errors)")
        j["result"] = "accepted"
    save()


def status(journal):
    return {k: j["result"] or (j["attempts"][-1]["status"] if j["attempts"] else "not created") for k, j in journal.items()}
