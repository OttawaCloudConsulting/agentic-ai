"""The whole process against a synthetic Priors and an in-memory notebook. No network, no real scores.

    python3 -m unittest discover -s skills/model-selection-refresh/tests
"""
import contextlib
import os
import shutil
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import artifacts  # noqa: E402
import docs  # noqa: E402
import fetch  # noqa: E402
import publish  # noqa: E402
from common import ASSETS, Data, Stop, read, write  # noqa: E402
from refresh import Run  # noqa: E402

POLICY = read(os.path.join(ASSETS, "policy.json"))
INDICES = {**POLICY["domain_indices"], **POLICY["task_indices"]}
BENCHMARKS = sorted({b for ix in INDICES.values() for b in ix["weights"]} | {b for _, b, _ in POLICY["skills"]} | set(POLICY["extra_benchmarks"]))
MODELS = [  # id, name, lab, released
    ("claude-opus-5", "Opus 5", "anthropic", "2026-07-24"), ("claude-opus-5.5", "Opus 5.5", "anthropic", "2026-09-22"),
    ("claude-sonnet-10.22", "Sonnet 10.22", "anthropic", "2024-10-22"), ("claude-sonnet-5", "Sonnet 5", "anthropic", "2026-07-01"),
    ("claude-sonnet-5.5", "Sonnet 5.5", "anthropic", "2026-09-28"), ("claude-haiku-4.5", "Haiku 4.5", "anthropic", "2025-10-15"),
    ("claude-haiku-5.5", "Haiku 5.5", "anthropic", "2026-10-07"), ("claude-fable-5.0", "Fable 5.0", "anthropic", None),
    ("claude-fable-5.2", "Fable 5.2", "anthropic", "2026-11-09"), ("gpt-6.2-astra", "GPT-6.2 Astra", "openai", "2026-11-17"),
    ("gpt-6.2-astra-pro", "GPT-6.2 Astra Pro", "openai", "2026-11-18"), ("gpt-6.2-sol", "GPT-6.2 Sol", "openai", "2026-11-17"),
    ("gpt-6.1-terra", "GPT-6.1 Terra", "openai", "2026-10-26"), ("gemini-4-neon", "Gemini 4 Neon", "google", "2026-11-18"),
    ("gemini-4-helium", "Gemini 4 Helium", "google", "2026-12-18")]
EFFORTS = ["low", "medium", "high", "max"]
CATALOG = {"models": ["claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2", "gpt-6.2-astra",
                      "gpt-6.2-sol", "gemini-4-neon", "gemini-helium"]}
QUIET = lambda *_: None


def value(*key):
    return zlib.crc32(repr(key).encode()) % 1000 / 1000


class FakePriors:
    """Answers like Priors, including its habit of ignoring a source name it doesn't know."""

    def __init__(self, models=MODELS, version="v1"):
        self.models, self.version = list(models), version
        self.ignore_cost = self.ignore_time = self.empty = False
        self.publish_during = 0
        self.removed, self.renamed, self.bump = set(), {}, {}

    def score(self, model, effort, bench):
        return round(30 + 30 * value(model, bench) + 5 * EFFORTS.index(effort) + self.bump.get((model, bench), 0), 2)

    def cost(self, model, effort):
        return round((0.1 + value(model, "cost")) * 2 ** EFFORTS.index(effort), 4)

    def get(self, path):
        if path == "status":
            return {"date": "2026-12-20", "version": self.version, "published": "published-" + self.version}
        if path == "subsidies":
            return {"plans": []}
        if self.publish_during:
            self.publish_during -= 1
            self.version += "+"
        rows = []
        for mid, *_ in self.models:
            if mid == "gemini-4-helium":
                rows.append({"benchmarkId": "t3-cost-per-turn", "variantId": mid + "@default", "value": 0.3, "details": {"users": 7}})
            for e in EFFORTS:
                for b in BENCHMARKS:
                    if b not in self.removed:
                        rows.append({"benchmarkId": b, "variantId": f"{mid}@{e}", "value": self.score(mid, e, b), "costUsd": self.cost(mid, e) * 3})
                if mid != "gemini-4-helium":
                    rows.append({"benchmarkId": "t3-cost-per-turn", "variantId": f"{mid}@{e}", "value": self.cost(mid, e), "details": {"users": 900}})
                    rows.append({"benchmarkId": "t3-turn-time", "variantId": f"{mid}@{e}", "value": 1, "durationSec": self.cost(mid, e) * 100})
        bench = lambda b: {"id": b, "name": self.renamed.get(b, b.title()), "unit": "percent", "higherIsBetter": True, "categories": ["coding"],
                           "url": "https://example.com", "description": "Synthetic"}
        return {"generatedAt": "published-" + self.version, "labs": [{"id": i, "name": n} for i, n in (("anthropic", "Anthropic"), ("openai", "OpenAI"), ("google", "Google"))],
                "models": [{"id": i, "name": n, "labId": lab, "releaseDate": d} for i, n, lab, d in self.models],
                "variants": [{"id": f"{m[0]}@{e}", "modelId": m[0], "effort": e} for m in self.models for e in EFFORTS + ["default"]],
                "benchmarks": [bench(b) for b in BENCHMARKS + ["t3-cost-per-turn", "t3-turn-time"] if b not in self.removed], "observations": rows}

    def tool(self, name, body):
        if name == "guide":
            return {"guide": "# Guide"}
        ix = body["index"]
        if name == "get_model":
            return {"status": "Not ranked: released before this index's cutoff."}
        echo = {"settings": {"strictness": ix["strictness"], "releasedAfter": ix["releasedAfter"], "excludeModels": ix["excludeModels"],
                             "costBasis": ix["costBasis"], "planReading": ix["planReading"], "planResets": "not counted"}}
        rows = []
        for mid, label, lab, released in self.models:
            if not released or released < ix["releasedAfter"] or mid not in body.get("models", [mid]):
                continue
            for e in EFFORTS:
                score = sum(w * self.score(mid, e, b) for b, w in ix["weights"].items()) / sum(ix["weights"].values())
                rows.append({"model": label, "modelId": mid, "effort": e, "lab": lab.title(), "score": round(score, 2), "label": f"{label} {e}", "measuredPct": 100})
        rows.sort(key=lambda r: -r["score"])
        if name == "rank_models":
            if body.get("efforts") != "all":
                rows = list({r["modelId"]: r for r in reversed(rows)}.values())[::-1]
            rows = [dict(r, rank=i + 1) for i, r in enumerate(rows)]
            return {**echo, "rows": rows, "total": len(rows), "returned": len(rows)}
        points = []
        for r in rows:
            if r["modelId"] == "gemini-4-helium" or self.empty:
                continue
            api = self.cost(r["modelId"], r["effort"])
            if body["x"] == "cost":
                x = api * (0.02 if ix["costBasis"] == "subscription" else 1)
                if self.ignore_cost or ix.get("costSource") != "t3-code":
                    x = value(r["label"], "other source") + 0.01
            else:
                x = api * 100 if body["x"] == "time" and not self.ignore_time else value(r["label"]) * 50 + 1
            points.append(dict(r, x=x))
        return {**echo, "points": points}


class Interrupted(Exception):
    pass


class FakeNlm:
    """A notebook in memory. `break_after` raises once that many changes have been made."""

    def __init__(self):
        self.nb, self._title, self.ids = "dev", "Test notebook", 0
        self._sources, self._artifacts, self._labels = {"old-1": ["old.md", "old text"], "old-2": ["data/old.json", "{}"]}, {}, {"l0": {"id": "l0", "name": "auto"}}
        self._artifacts["old-art"] = {"id": "old-art", "type": "report", "status": "completed"}
        self._notes, self._chats, self.changes, self.break_after = [], [{"conversation_id": "c", "turn_count": 2}], 0, None
        self.corrupt, self.bad, self.allowance = set(), set(), 90

    def _change(self):
        if self.break_after is not None and self.changes >= self.break_after:
            raise Interrupted()
        self.changes += 1

    def _id(self, kind):
        self.ids += 1
        return f"{kind}-{self.ids}"

    title = lambda self: self._title
    usage = lambda self: self.allowance
    sources = lambda self: {i: s[0] for i, s in self._sources.items()}
    artifacts = lambda self: list(self._artifacts.values())
    notes = lambda self: self._notes
    chats = lambda self: self._chats
    labels = lambda self: dict(self._labels)
    content = lambda self, i: self._sources[i][1]
    export_chat = lambda self, s: "{}"

    def add(self, path):
        self._change()
        with open(path, encoding="utf-8") as f:
            text = f.read()
        i = self._id("s")
        self._sources[i] = [os.path.basename(path), text]
        return i

    def rename(self, i, title):
        self._change()
        self._sources[i][0] = title
        if title in self.corrupt:
            self.corrupt.discard(title)
            self._sources[i][1] = self._sources[i][1][:40]

    def delete_sources(self, ids):
        self._change()
        for i in ids:
            del self._sources[i]

    def delete_artifact(self, i):
        self._change()
        del self._artifacts[i]

    def delete_note(self, i):
        self._notes = [n for n in self._notes if n["id"] != i]

    def delete_chats(self):
        self._chats = []

    def delete_label(self, i):
        del self._labels[i]

    def create_label(self, name):
        i = self._id("l")
        self._labels[i] = {"id": i, "name": name}
        return i

    def move(self, *_):
        self._change()

    def create(self, args):
        self._change()
        i = self._id("a")
        self._artifacts[i] = {"id": i, "type": {"slides": "slide_deck", "mindmap": "mind_map", "data-table": "data_table_xlsx"}.get(args[0], args[0]), "status": "completed"}
        return i

    def rename_artifact(self, i, title):
        self._artifacts[i]["title"] = title

    def download(self, i, kind, stem):
        write(stem, "x")
        return stem


@contextlib.contextmanager
def folder():
    with tempfile.TemporaryDirectory() as root:
        write(os.path.join(root, "local.json"), {"notebook": {"id": "dev", "title": "Test notebook"}, "refuse": ["production"]})
        yield root


class Case(unittest.TestCase):
    def setUp(self):
        self._folder = folder()
        self.root = self._folder.__enter__()
        self.addCleanup(self._folder.__exit__, None, None, None)
        self.priors, self.nlm = FakePriors([m for m in MODELS if m[0] not in ("claude-opus-5.5", "gemini-4-helium")] + [
            ("gemini-3-helium", "Gemini 3 Helium", "google", "2026-08-01"), ("claude-opus-4.8", "Opus 4.8", "anthropic", "2026-07-01")]), FakeNlm()
        fetch.validate(fetch.fetch(os.path.join(self.root, "current", "data"), CATALOG, self.priors, QUIET))
        self.priors = FakePriors(version="v2")

    def new(self):
        return Run(self.root, self.priors, self.nlm, QUIET)

    def staged(self):
        r = self.new()
        r.run(CATALOG)
        return r

    def marker(self):
        return read(os.path.join(self.root, "current", "data", "meta.json"))["version"]


class Data_(Case):
    def test_models_follow_release_dates(self):
        self.staged()
        models = {(m["family"], m["position"]): m for m in Data(os.path.join(self.root, "staging", "data")).models}
        self.assertEqual(models["Opus", "current"]["name"], "Opus 5.5")
        self.assertEqual(models["Opus", "previous"]["name"], "Opus 5", "a whole-number release counts as the previous version")
        self.assertEqual(models["Sonnet", "previous"]["name"], "Sonnet 5", "date-like ids must not look like high versions")
        self.assertNotIn(("Fable", "previous"), models, "an undated duplicate isn't a version")
        self.assertFalse(models["Haiku", "previous"]["available"])
        self.assertFalse({"Terra"} & {f for f, _ in models})

    def test_questions_and_reasons(self):
        r = self.new()
        diff = r.run(CATALOG)
        keys = {q["key"].split(":")[0] for q in diff["questions"]}
        self.assertLessEqual({"cutoff", "effort"}, keys)
        self.assertIn("Opus 5.5", diff["entered"])
        self.assertIn("Opus 4.8", diff["left"])
        self.assertTrue(all(c["config"].split(" ")[0] != "Gemini" or "Helium" not in c["config"]
                            for k in r_routing(self.root).values() for c in [k["standard"], k["bulk"]] if c), "an unpriced model can't win a slot")

    def test_unknown_family_is_asked_about(self):
        self.priors.models.append(("gemini-4-xenon", "Gemini 4 Xenon", "google", "2026-12-19"))
        self.assertIn("family:gemini-4-xenon", {q["key"] for q in self.new().run(CATALOG)["questions"]})

    def test_bad_data_stops_the_run(self):
        for change, message in ((dict(ignore_cost=True), "costSource"), (dict(ignore_time=True), "timeSource"), (dict(empty=True), "cost"),
                                (dict(removed={"bughunt"}), "bughunt"), (dict(publish_during=9), "kept changing")):
            with self.subTest(change):
                self.priors = FakePriors(version="v2")
                vars(self.priors).update(change)
                with self.assertRaisesRegex(Stop, message):
                    self.new().run(CATALOG)
                self.assertEqual(self.marker(), "v1")
                with self.assertRaises(Stop):
                    self.new().approve()

    def test_data_published_midway_is_fetched_again(self):
        self.priors.publish_during = 1
        self.assertIsNotNone(self.new().run(CATALOG))

    def test_redefined_benchmark_is_flagged(self):
        self.priors.renamed["bughunt"] = "Bughunt v2"
        self.assertEqual([d["id"] for d in self.new().run(CATALOG)["redefined"]], ["bughunt"])

    def test_missing_catalog_models_cannot_be_picked(self):
        r = self.new()
        r.run({"models": [m for m in CATALOG["models"] if "opus" not in m]})
        self.assertFalse([c for k in r_routing(self.root).values() for c in k.values() if isinstance(c, dict) and "Opus" in c.get("config", "")])

    def test_notes_may_only_use_our_figures(self):
        self.staged()
        data = Data(os.path.join(self.root, "staging", "data"))
        res = {n: read(os.path.join(data.folder, f"{n}.json")) for n in ("coverage", "routing")}
        pick = res["routing"]["build"]["standard"]
        docs.check_note("README", f"{pick['config']} scores {pick['score']:.1f} on build.", data, res)
        with self.assertRaises(Stop):
            docs.check_note("README", f"{pick['config']} scores 99.9 on build.", data, res)


def r_routing(root):
    return read(os.path.join(root, "staging", "data", "routing.json"))


class Publishing(Case):
    def finish(self, r):
        r.publish()
        self.assertEqual(self.marker(), "v2")
        titles = sorted(self.nlm.sources().values())
        self.assertEqual(titles, sorted(publish.source_files(os.path.join(self.root, "current"))))
        self.assertFalse([t for t in titles if "old" in t])

    def test_publish_replaces_everything(self):
        r = self.staged()
        r.approve()
        self.finish(r)
        self.assertEqual({l["name"] for l in self.nlm.labels().values()}, {"documents", "data"})
        self.assertFalse(self.nlm.artifacts() or self.nlm.chats())
        self.assertEqual(len(os.listdir(os.path.join(self.root, "changelogs"))), 1)

    def test_nothing_is_deleted_without_approval_or_on_the_wrong_notebook(self):
        r = self.staged()
        with self.assertRaises(Stop):
            r.publish()
        r.approve()
        for break_it, message in ((lambda: setattr(self.nlm, "_title", "Another"), "titled"), (lambda: setattr(self.nlm, "nb", "production"), "target"),
                                  (lambda: setattr(self.nlm, "allowance", 5), "allowance"), (lambda: self.nlm._notes.append({"id": "n"}), "notes"),
                                  (lambda: write(os.path.join(self.root, "staging", "README.md"), "edited"), "changed after you approved")):
            self.nlm = FakeNlm()
            break_it()
            with self.assertRaisesRegex(Stop, message):
                self.new().publish()
            self.assertEqual(self.nlm.changes, 0)
            self.assertEqual(self.marker(), "v1")

    def test_every_interruption_resumes(self):
        self.staged().approve()
        saved = {f: read(os.path.join(self.root, f)) for f in ("state.json",)}
        total = None
        for stop in (1, 2, 3, 5, 40, 200, 10 ** 6):
            with self.subTest(stop), tempfile.TemporaryDirectory() as root:
                shutil.copytree(self.root, root, dirs_exist_ok=True)
                write(os.path.join(root, "state.json"), saved["state.json"])
                nlm = FakeNlm()
                nlm.break_after = stop
                try:
                    Run(root, self.priors, nlm, QUIET).publish()
                    total = nlm.changes
                except Interrupted:
                    self.assertEqual(read(os.path.join(root, "current", "data", "meta.json"))["version"], "v1", "current/ changed before verification")
                    with self.assertRaises(Stop):
                        Run(root, self.priors, nlm, QUIET).run(CATALOG, force=True)
                nlm.break_after = None
                if read(os.path.join(root, "state.json"))["stage"] != "artifacts":
                    Run(root, self.priors, nlm, QUIET).publish()
                self.assertEqual(sorted(nlm.sources().values()), sorted(publish.source_files(os.path.join(root, "current"))))
                self.assertEqual(read(os.path.join(root, "current", "data", "meta.json"))["version"], "v2")
        self.assertGreater(total, 200)

    def test_a_cut_off_upload_is_caught_and_replaced(self):
        r = self.staged()
        r.approve()
        self.nlm.corrupt = {"routing-guide.md"}
        with self.assertRaisesRegex(Stop, "routing-guide.md"):
            r.publish()
        self.assertEqual(self.marker(), "v1")
        self.finish(self.new())

    def test_same_data_ends_early_after_publishing(self):
        r = self.staged()
        r.approve()
        r.publish()
        r.state["stage"] = "done"
        r.save()
        self.assertIsNone(self.new().run(CATALOG))
        diff = self.new().run(CATALOG, force=True, check_only=True)
        self.assertEqual(diff["reasons"], [], "comparing a run with itself must report nothing")


class Artifacts(Case):
    def setUp(self):
        super().setUp()
        r = self.staged()
        r.approve()
        r.publish()
        self.results = {}
        originals = {n: getattr(artifacts.Checker, n) for n in ("report", "table", "mindmap", "playable")}
        for n in originals:
            setattr(artifacts.Checker, n, lambda _, path, n=n: list(self.results.get(n, [])))
        self.addCleanup(lambda: [setattr(artifacts.Checker, n, f) for n, f in originals.items()])

    def test_interruption_then_reading_then_done(self):
        self.nlm.break_after = self.nlm.changes + 3
        with self.assertRaises(Interrupted):
            self.new().artifacts(poll=0)
        self.nlm.break_after = None
        self.nlm._artifacts["orphan"] = {"id": "orphan", "type": "audio", "status": "completed"}
        status = self.new().artifacts(poll=0)
        self.assertEqual(len(self.nlm.artifacts()), 8)
        waiting = [k for k, v in status.items() if v == "needs reading"]
        self.assertEqual(sorted(waiting), ["infographic-routing", "slides-briefing", "slides-review"])
        for k in waiting:
            self.new().verdict(k, True, [])
        self.assertEqual(self.new().state["stage"], "done")
        self.assertFalse(os.path.exists(os.path.join(self.root, "backup")))

    def test_failures_are_retried_twice_then_labelled(self):
        self.results["report"] = ["wrong pick"]
        for _ in range(4):
            status = self.new().artifacts(poll=0)
        self.assertEqual(status["report-brief"], "failed")
        journal = self.new().state["artifacts"]["report-brief"]
        self.assertEqual(len(journal["attempts"]), 3)
        reports = [a for a in self.nlm.artifacts() if a["type"] == "report"]
        self.assertEqual([a["title"] for a in reports], ["FAILED CHECK: Reviewer's brief"])
        for k in ("infographic-routing", "slides-briefing", "slides-review"):
            self.new().verdict(k, True, [])
        self.assertEqual(self.new().state["stage"], "artifacts")
        self.new().accept(["report-brief"])
        self.assertEqual(self.new().state["stage"], "done")


class Checks(Case):
    """The artifact checker finds wrong picks, wrong figures, blanks and overstated pairing."""

    def setUp(self):
        super().setUp()
        self.staged()
        self.checker = artifacts.Checker(os.path.join(self.root, "staging"))
        header = "| Task type | " + " | ".join(artifacts.LABELS[s] for s in artifacts.SLOTS) + " |\n|" + "---|" * 8 + "\n"
        cell = lambda c: f"{c['config']} {c['score']:.1f} (${c['cost']:.4f}, {c['time']:.0f} s)" if c else "None"
        self.good = header + "".join(f"| {r['name']} | " + " | ".join(cell(r[s]) for s in artifacts.SLOTS) + " |\n" for r in self.checker.routing.values())

    def errors(self, text):
        path = os.path.join(self.root, "report.md")
        write(path, text)
        return self.checker.report(path)

    def test_report(self):
        self.assertEqual(self.errors(self.good), [])
        pick = self.checker.routing["build"]["critical"]
        self.assertTrue(self.errors(self.good.replace(pick["config"], "Haiku 5.5 low", 1)))
        self.assertTrue(self.errors(self.good.replace(f"{pick['cost']:.4f}", "9.9999", 1)))
        self.assertTrue(self.errors(self.good.replace(f"| {pick['config']} {pick['score']:.1f} (${pick['cost']:.4f}, {pick['time']:.0f} s) |", "| |", 1)))
        self.assertTrue(self.errors(self.good + "\nPairing is mandatory for critical work, as proposed."))

    def test_mind_map(self):
        pick = self.checker.routing["research"]["standard"]["config"]
        tree = lambda config: {"name": "Routing", "children": [{"name": "Research and knowledge", "children": [{"name": f"Standard: {config}"}]}]}
        path = os.path.join(self.root, "map.json")
        write(path, tree(pick))
        self.assertEqual(self.checker.mindmap(path), [])
        write(path, tree("Haiku 5.5 low"))
        self.assertEqual(len(self.checker.mindmap(path)), 1)


if __name__ == "__main__":
    unittest.main()
