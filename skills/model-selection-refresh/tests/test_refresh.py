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
import analyse  # noqa: E402
import artifacts  # noqa: E402
import changelog  # noqa: E402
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
        self._sources, self._artifacts, self._labels = {"old-1": ["old.md", "old text"], "old-2": ["data/old.json", "{}"]}, {}, {}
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
    content = lambda self, i: self._sources[i][1]
    export_chat = lambda self, s: "{}"

    def labels(self):
        assert self._labels, "listing labels when none exist makes NotebookLM invent some"
        return dict(self._labels)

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

    def rename_label(self, i, name):
        self._labels[i]["name"] = name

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

    def test_one_odd_figure_stops_the_run(self):
        for axis, field, value in (("build-cost", "x", 1e-6), ("build-cost", "score", 100), ("build-time", "x", 0.01), ("dev-cost-api", "x", 99)):
            with self.subTest(axis=axis, field=field):
                out = os.path.join(self.root, "odd")
                shutil.rmtree(out, ignore_errors=True)
                fetch.fetch(out, CATALOG, self.priors, QUIET)
                path = os.path.join(out, "index", axis + ".json")
                chart = read(path)
                next(p for p in chart["points"] if p["label"] == "Opus 5.5 high")[field] = value
                write(path, chart)
                with self.assertRaises(Stop):
                    fetch.validate(Data(out))

    def test_an_odd_cost_on_one_index_only_stops_the_run(self):
        out = os.path.join(self.root, "odd")
        fetch.fetch(out, CATALOG, self.priors, QUIET)
        for name in os.listdir(os.path.join(out, "index")):
            path = os.path.join(out, "index", name)
            chart = read(path)
            for p in list(chart.get("points", [])):
                if p["label"] == "Haiku 5.5 max":
                    p["x"] = 1e-6 if name == "build-cost.json" else p["x"]
                    if not name.startswith("build"):
                        chart["points"].remove(p)
            if "rows" in chart and not name.startswith("build"):
                chart["rows"] = [r for r in chart["rows"] if r["label"] != "Haiku 5.5 max"]
            write(path, chart)
        with self.assertRaisesRegex(Stop, "Haiku 5.5 max"):
            fetch.validate(Data(out))

    def test_bulk_override_needs_its_own_coverage(self):
        self.staged()
        data = Data(os.path.join(self.root, "staging", "data"))
        for b in data.indices["research"]["weights"]:
            data.direct_rows(b).discard(("Gemini 4 Neon", "low"))
        self.assertIsNone(analyse.route_index(data, "research")["bulk"])

    def test_a_separate_setup_is_a_result_but_not_direct_coverage(self):
        self.staged()
        folder = os.path.join(self.root, "staging", "data")
        bid = next(iter(INDICES["build"]["weights"]))
        bench = read(os.path.join(folder, "benchmarks", f"{bid}.json"))
        kept = [r for r in bench["rows"] if r["model"] != "Haiku 4.5"]
        own = dict(bench["rows"][0], model="Haiku 4.5", modelId="claude-haiku-4.5", effort="default", value=12.34, variantId="claude-haiku-4.5@default~own-setup")
        for rows, missing, shown in ((kept, True, "–"), (kept + [own], False, "12.3 default‡")):
            write(os.path.join(folder, "benchmarks", f"{bid}.json"), dict(bench, rows=rows))
            data = Data(folder)
            self.assertEqual(bid in analyse.summary(data)["build"]["models"]["Haiku 4.5"]["missing"], missing)
            self.assertEqual(docs.best_raw(data, bid, "Haiku 4.5", titled=False), shown)
            self.assertNotIn(("Haiku 4.5", "default"), data.direct_rows(bid), "it can't support a pick")
        self.assertEqual(analyse.coverage(data)["benchmarks"][bid]["Haiku 4.5"], ["default‡"])
        old = Data(folder)
        old._cache[os.path.join(folder, "benchmarks", f"{bid}.json")] = dict(bench, rows=kept)
        results = analyse.analyse(data)
        against = lambda rows: (old._cache.update({os.path.join(folder, "benchmarks", f"{bid}.json"): dict(bench, rows=rows)}), changelog.compare(old, data, results, results))[1]
        self.assertIn((bid, "Haiku 4.5 default‡"), against(kept)["gained"])
        another = against(kept + [dict(own, value=40, variantId="claude-haiku-4.5@default~other")])
        self.assertEqual((another["raw"], [s["config"] for s in another["setups"]]), ([], ["Haiku 4.5 default"]), "two setups aren't a score change")
        merged = against(kept + [dict(own, variantId="claude-haiku-4.5@default")])
        self.assertEqual((merged["moved"], len(merged["setups"])), ([], 1), "the effort is the same")
        data._cache[os.path.join(folder, "benchmarks", f"{bid}.json")] = dict(bench, rows=kept + [own, dict(own, effort="none", variantId="claude-haiku-4.5@none~own-setup")])
        both = against(kept + [dict(own, effort=e, variantId=f"claude-haiku-4.5@{e}") for e in ("default", "none")])
        self.assertEqual((both["moved"], len(both["setups"])), ([], 2), "two setup changes aren't effort changes")
        self.assertIn("a result now comes from a different setup", both["reasons"])
        high = lambda e: dict(own, effort=e, variantId=f"claude-haiku-4.5@{e}~own-setup")
        data._cache[os.path.join(folder, "benchmarks", f"{bid}.json")] = dict(bench, rows=kept + [high("high"), high("low")])
        self.assertEqual(against(kept + [high("default"), high("none")])["moved"], [], "nothing says which effort became which")
        self.assertEqual(len(against(kept + [high("default"), high("low")])["moved"]), 1)
        data = Data(folder)
        self.assertIn("| Haiku 4.5 | default | 12.3 |", docs.blocks(data, results)["setups"])
        facts = docs.facts(data, results)
        self.assertIn("12.3", facts["Haiku 4.5 default‡"])
        self.assertNotIn("Haiku 4.5 default", facts)

    def test_a_separate_setup_gets_no_plan_price_and_is_marked_in_profiles(self):
        self.staged()
        folder = os.path.join(self.root, "staging", "data")
        bid = POLICY["same_task_benchmarks"][0]
        bench = read(os.path.join(folder, "benchmarks", f"{bid}.json"))
        row = next(r for r in bench["rows"] if r["model"] == "Opus 5.5" and r["effort"] == "max")
        row["value"] = 99.001
        bench["rows"].insert(0, dict(row, value=99.004, variantId=row["variantId"] + "~own-setup"))  # the same once rounded
        write(os.path.join(folder, "benchmarks", f"{bid}.json"), bench)
        data = Data(folder)
        self.assertNotIn(99.004, [p["score"] for p in analyse.same_task(data)[bid]["points"]])
        self.assertIn("99.0 max‡", docs.blocks(data, analyse.analyse(data))["profile"])

    def test_models_we_cannot_run_raise_no_cap_questions(self):
        self.staged()
        data = Data(os.path.join(self.root, "staging", "data"))
        data.policy["ask"]["cap_gain"], data.policy["known_efforts"] = -99, []
        results = analyse.analyse(data)
        asked = lambda: [q["key"] for q in fetch.questions(data, results) if q["key"].split(":")[0] in ("cap", "effort", "gain", "label")]
        self.assertEqual({k.split(":")[0] for k in asked()}, {"effort", "gain", "label"})
        data.policy["capped"]["Astra"] = []
        self.assertIn("cap:gpt-6.2-astra", asked())
        for m in data.models:
            m["available"] = False
        self.assertEqual(asked(), [])

    def test_added_benchmark_is_described_not_compared(self):
        old, new = (Data(os.path.join(self.root, "current", "data")) for _ in range(2))
        old.meta = dict(old.meta, benchmarks_used=[b for b in old.meta["benchmarks_used"] if b != "bughunt"])
        self.assertIn("bughunt added to the index", changelog.pick_inputs(old, new, "quality", "Opus 5 high"))

    def test_notes_may_only_use_our_figures(self):
        self.staged()
        data = Data(os.path.join(self.root, "staging", "data"))
        pick = r_routing(self.root)["build"]["standard"]
        docs.check_note("README", f"{pick['config']} leads on build.", data)
        for claim in ("ranks 99", "costs $100.0", "takes 42 s"):
            with self.assertRaises(Stop):
                docs.check_note("README", f"{pick['config']} {claim}.", data)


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
                                  (lambda: self.nlm._chats.append({"conversation_id": "new", "turn_count": 1}), "chats"),
                                  (lambda: self.nlm._artifacts.update(x={"id": "x", "type": "report", "status": "completed"}), "artifacts"),
                                  (lambda: write(os.path.join(self.root, "staging", "README.md"), "edited"), "aren't the ones you approved")):
            self.nlm = FakeNlm()
            break_it()
            with self.assertRaisesRegex(Stop, message):
                self.new().publish()
            self.assertEqual(self.nlm.changes, 0)
            self.assertEqual(self.marker(), "v1")
            self.assertEqual(self.new().state["stage"], "approved", "a refusal before deletion must not wedge the run")

    def test_a_label_added_after_approval_stays(self):
        names = lambda: sorted(l["name"] for l in self.nlm._labels.values())
        add = lambda name: self.nlm._labels.update({name: {"id": name, "name": name}})
        add("old")
        with self.assertRaisesRegex(Stop, "1 labels"):
            self.staged().approve()
        self.new().approve()
        self.assertEqual(names(), ["old"], "approving leaves the notebook as it was")
        add("mine")
        self.nlm.move = lambda *_: (_ for _ in ()).throw(Interrupted())  # while sources are being moved to their labels
        with self.assertRaises(Interrupted):
            self.new().publish()
        self.assertEqual(names(), ["data", "documents", "mine"])
        del self.nlm.move
        self.nlm._notes.append({"id": "n"})
        with self.assertRaisesRegex(Stop, "1 notes, 1 labels"):
            self.new().approve()
        self.nlm._labels["mine"]["name"] = "renamed"
        with self.assertRaisesRegex(Stop, "1 labels"):
            self.new().approve()
        self.new().approve()
        add("later")
        self.finish(self.new())
        self.assertEqual(names(), ["data", "documents", "later"])
        write(os.path.join(self.root, "state.json"), dict(self.new().state, stage="done"))
        self.new().run(CATALOG, force=True)
        with self.assertRaisesRegex(Stop, "1 labels"):  # "later", but not the two the last run made
            self.new().approve()

    def test_interrupted_label_creation_leaves_nothing_behind(self):
        names = lambda: sorted(l["name"] for l in self.nlm._labels.values())
        listing = self.nlm.labels
        def fail():
            raise Stop("listing failed")
        self.nlm.labels = fail
        with self.assertRaisesRegex(Stop, "listing failed"):
            self.staged().approve()
        self.assertEqual(names(), [])
        self.nlm.labels = listing
        token = self.new().state["token"]
        self.nlm.create_label(f"{publish.PROBE_LABEL} {token}")  # left by a killed approval
        theirs = [self.nlm.create_label(publish.PROBE_LABEL), self.nlm.create_label(f"Keep {token} archive")]
        with self.assertRaisesRegex(Stop, "2 labels"):
            self.new().approve()
        self.assertEqual(set(self.nlm._labels), set(theirs), "names that only resemble ours are someone else's")
        for i in theirs:
            self.nlm.delete_label(i)
        self.new().approve()
        self.assertEqual(names(), [])
        create = self.nlm.create_label
        def killed(name):
            create(name)
            raise Interrupted()
        self.nlm.create_label = killed
        with self.assertRaises(Interrupted):
            self.new().publish()
        self.nlm.create_label = create
        self.assertEqual(len(names()), 1)
        next(iter(self.nlm._labels.values()))["name"] += " - Keep"
        self.nlm.create_label = killed
        with self.assertRaises(Interrupted):
            self.new().publish()
        self.nlm.create_label = create
        self.new().publish()
        self.assertEqual(names(), ["data", "documents", f"documents {token} - Keep"])

    def test_more_chats_than_can_be_listed_stop_the_run(self):
        nlm = publish.Nlm("dev")
        answer = lambda n: lambda *a, **k: {"sessions": [{"conversation_id": str(i), "turn_count": 1} for i in range(n)]}
        nlm._run = answer(publish.CHAT_LIMIT - 1)
        self.assertEqual(len(nlm.chats()), publish.CHAT_LIMIT - 1)
        nlm._run = answer(publish.CHAT_LIMIT)
        with self.assertRaisesRegex(Stop, "can't all be listed"):
            nlm.chats()

    def test_approval_belongs_to_one_notebook(self):
        self.staged().approve()
        write(os.path.join(self.root, "local.json"), {"notebook": {"id": "other", "title": "Test notebook"}})
        self.nlm.nb = "other"
        with self.assertRaisesRegex(Stop, "approval was for"):
            self.new().publish()
        self.assertEqual(self.nlm.changes, 0)

    def test_a_note_added_midway_is_not_deleted_until_approved(self):
        self.staged().approve()
        self.nlm.break_after = 30
        with self.assertRaises(Interrupted):
            self.new().publish()
        self.nlm.break_after = None
        self.nlm._notes.append({"id": "n", "title": "Keep me"})
        with self.assertRaisesRegex(Stop, "approve again"):
            self.new().publish()
        with self.assertRaisesRegex(Stop, "hasn't been shown"):
            self.new().approve()
        self.assertEqual(len(self.nlm.notes()), 1)
        self.new().approve()
        self.finish(self.new())
        self.assertEqual(len(os.listdir(os.path.join(self.root, "backup"))), 2, "the first backup must survive a second approval")

    def test_content_arriving_during_the_backup_survives(self):
        self.staged().approve()
        download = self.nlm.download
        self.nlm.download = lambda *a: (self.nlm._notes.append({"id": "late"}), self.nlm._sources.update(late=["README.md", "theirs"]), download(*a))[2]
        with self.assertRaises(Stop):
            self.new().publish()
        self.assertEqual((len(self.nlm.notes()), self.nlm._sources["late"][1]), (1, "theirs"))

    def test_additions_during_the_backup_dont_wedge_the_run(self):
        self.staged().approve()
        download = self.nlm.download
        self.nlm.download = lambda *a: (self.nlm._notes.append({"id": "late"}), download(*a))[1]
        with self.assertRaises(Stop):
            self.new().publish()
        self.new().discard()

    def test_an_edited_note_counts_as_new(self):
        self.nlm._notes = [{"id": "n", "content": "first"}]
        self.staged().approve()
        self.nlm._notes[0] = {"id": "n", "content": "edited"}
        with self.assertRaisesRegex(Stop, "notes"):
            self.new().publish()

    def test_a_file_edited_during_deletion_is_never_uploaded(self):
        self.staged().approve()
        delete = self.nlm.delete_sources
        self.nlm.delete_sources = lambda ids: (write(os.path.join(self.root, "staging", "README.md"), "edited"), delete(ids))[1]
        with self.assertRaisesRegex(Stop, "README.md"):
            self.new().publish()
        self.assertNotIn("edited", [t for _, t in self.nlm._sources.values()])

    def test_target_changed_before_approval(self):
        self.staged()
        write(os.path.join(self.root, "local.json"), {"notebook": {"id": "other", "title": "Test notebook"}})
        self.nlm.nb = "other"
        with self.assertRaises(Stop):
            self.new().approve()

    def test_staging_edits_never_reach_current(self):
        r = self.staged()
        write(os.path.join(self.root, "staging", "README.md"), "edited before approval")
        with self.assertRaisesRegex(Stop, "edited"):
            r.approve()
        self.staged().approve()
        download = self.nlm.download
        self.nlm.download = lambda *a: (write(os.path.join(self.root, "staging", "README.md"), "edited"), download(*a))[1]
        with self.assertRaisesRegex(Stop, "approved"):
            self.new().publish()
        self.assertEqual(self.nlm.changes, 0)
        self.new().discard()

    def test_artifact_still_generating_is_not_deleted(self):
        self.nlm._artifacts["old-art"]["status"] = "in_progress"
        self.staged().approve()
        with self.assertRaisesRegex(Stop, "still generating"):
            self.new().publish()
        self.assertEqual(self.nlm.changes, 0)

    def test_lost_staging_is_not_mistaken_for_published(self):
        self.staged().approve()
        shutil.rmtree(os.path.join(self.root, "staging"))
        with self.assertRaises(Stop):
            self.new().publish()
        self.assertNotEqual(self.new().state["stage"], "artifacts")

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

    def test_comparison_ignores_formatting_but_not_content(self):
        sent = "## 1. Which tier?\n\n1. **Adopt** `this`?\n\n| A | 64.2 |\n"
        self.assertEqual(publish.plain(sent), publish.plain("1. Which tier?\n\nAdopt this?\nA\n64.2"))
        self.assertNotEqual(publish.plain(sent), publish.plain("1. Which tier?\n\nAdopt this?\nA\n64.3"))
        self.assertNotEqual(publish.plain("64.2"), publish.plain("6.42"))
        self.assertNotEqual(publish.plain("| -1.2 |"), publish.plain("1.2"))
        self.assertNotEqual(publish.plain("**-1.2**"), publish.plain("**1.2**"))
        self.assertNotEqual(publish.plain("622 default‡"), publish.plain("622 default"))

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
        self.nlm._artifacts["theirs"] = {"id": "theirs", "type": "report", "status": "completed"}
        status = self.new().artifacts(poll=0)
        self.assertEqual(len(self.nlm.artifacts()), 9)
        waiting = [k for k, v in status.items() if v == "needs reading"]
        self.assertEqual(sorted(waiting), ["infographic-routing", "slides-briefing", "slides-review"])
        for k in waiting:
            self.new().verdict(k, True, [])
        self.assertEqual(self.new().state["stage"], "done")
        self.assertIn("theirs", self.nlm._artifacts)
        self.assertFalse(os.path.exists(os.path.join(self.root, "backup")))

    def test_a_lost_source_is_put_back_before_finishing(self):
        status = self.new().artifacts(poll=0)
        lost = next(i for i, t in self.nlm.sources().items() if t == "README.md")
        del self.nlm._sources[lost]
        waiting = [k for k, v in status.items() if v == "needs reading"]
        with self.assertRaisesRegex(Stop, "missing"):
            for k in waiting:
                self.new().verdict(k, True, [])
        self.assertTrue(os.path.exists(os.path.join(self.root, "backup")))
        self.new().artifacts(poll=0)
        self.assertEqual(self.new().state["stage"], "done")
        self.assertIn("README.md", self.nlm.sources().values())

    def test_interrupted_and_damaged_restoration(self):
        self.new().artifacts(poll=0)
        by = {t: i for i, t in self.nlm.sources().items()}
        del self.nlm._sources[by["README.md"]], self.nlm._sources[by["PROCESS.md"]]
        self.nlm._sources[by["pairing-guide.md"]][0] = "renamed by someone"
        add, done = self.nlm.add, []
        self.nlm.add = lambda p: add(p) if not done and not done.append(1) else (_ for _ in ()).throw(Interrupted())
        with self.assertRaises(Interrupted):
            self.new().artifacts(poll=0)
        self.nlm.add, self.nlm.corrupt = add, {"README.md", "PROCESS.md"}
        for _ in range(2):
            with contextlib.suppress(Stop):
                self.new().artifacts(poll=0)
        self.new().artifacts(poll=0)
        expected = publish.source_files(os.path.join(self.root, "current"))
        self.assertEqual(sorted(self.nlm.sources().values()), sorted(expected))
        with open(expected["README.md"], encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(next(s[1] for s in self.nlm._sources.values() if s[0] == "README.md"), text)

    def test_chats_are_never_deleted_after_publishing(self):
        create = self.nlm.create
        self.nlm.create = lambda args: (self.nlm._chats.append({"conversation_id": args[0], "turn_count": 1}) if args[0] == "data-table" else None, create(args))[1]
        for _ in range(2):
            self.new().artifacts(poll=0)
        self.assertEqual(len(self.nlm.chats()), 1)

    def test_interrupted_before_reading_back_a_restored_source(self):
        self.new().artifacts(poll=0)
        del self.nlm._sources[next(i for i, t in self.nlm.sources().items() if t == "README.md")]
        self.nlm._labels["mine"] = {"id": "mine", "name": "personal"}
        content, self.nlm.corrupt = self.nlm.content, {"README.md"}
        self.nlm.content = lambda i: (_ for _ in ()).throw(Interrupted())
        with self.assertRaises(Interrupted):
            self.new().artifacts(poll=0)
        self.nlm.content = content
        with self.assertRaisesRegex(Stop, "README.md"):
            self.new().artifacts(poll=0)
        self.new().artifacts(poll=0)
        self.assertFalse(self.new().state["unverified"])
        self.assertIn("mine", self.nlm._labels)

    def test_settling_keeps_a_surviving_attempt(self):
        self.results["report"] = ["wrong pick"]
        for _ in range(3):
            self.new().artifacts(poll=0)
        attempts = self.new().state["artifacts"]["report-brief"]["attempts"]
        del self.nlm._artifacts[attempts[0]["id"]]
        for _ in range(3):
            status = self.new().artifacts(poll=0)
        self.assertEqual(status["report-brief"], "failed")
        self.assertEqual(len([a for a in self.nlm.artifacts() if a["type"] == "report"]), 1)

    def test_creation_failures_never_count_as_finished(self):
        self.nlm.create = lambda args: (_ for _ in ()).throw(Stop("no"))
        for _ in range(4):
            status = self.new().artifacts(poll=0)
        self.assertEqual(set(status.values()), {"not created"})
        with self.assertRaises(Stop):
            self.new().accept(["report-brief"])

    def test_cleanup_can_be_repeated(self):
        self.results["report"] = ["wrong pick"]
        for _ in range(3):
            self.new().artifacts(poll=0)
        self.nlm.rename_artifact, rename = (lambda *_: (_ for _ in ()).throw(Interrupted())), self.nlm.rename_artifact
        with self.assertRaises(Interrupted):
            self.new().artifacts(poll=0)
        self.nlm.rename_artifact = rename
        self.assertEqual(self.new().artifacts(poll=0)["report-brief"], "failed")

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
        self.assertTrue(self.errors(self.good.replace(f"{pick['config']} {pick['score']:.1f}", f"{pick['config']} (score 1.2)", 1)))
        for wrong in (f"{pick['config']} \u2212{pick['score']:.1f}", f"{pick['config']} -{pick['score']:.1f}", f"{pick['config']} 99", f"{pick['config']} 0", pick["config"]):
            self.assertTrue(self.errors(self.good.replace(f"{pick['config']} {pick['score']:.1f}", wrong, 1)), wrong)
        self.assertTrue(self.errors(self.good.replace(f"| {pick['config']}", f"| Opus 4.8 high or {pick['config']}", 1)))
        build, usual = self.checker.routing["build"], self.checker.routing["build"]["standard"]["config"]
        build["near_miss"], build["fallback_est_alternative"] = {"3": ["Haiku 5.5 low"], "5": ["Haiku 5.5 max"]}, {"config": "Opus 5.5 low", "score": 61.2, "direct": 0.35}
        self.checker.scores["build"].update({"Opus 5.5 low": 61.2, "Haiku 5.5 low": 44.4})
        self.checker.shares["build"].update({"Opus 5.5 low": 0.35, "Haiku 5.5 low": 0.7})
        alternative = lambda text: self.checker.pick("build", "fallback", f"{build['fallback']['config']}. Est. alternative: {text}", need_score=False)
        near = lambda slot, text: self.checker.pick("build", slot, f"{build[slot]['config']}. Near-miss: {text}", need_score=False)
        self.assertEqual(near("standard", "Haiku 5.5 low") + near("routine", "Haiku 5.5 max") + alternative("Opus 5.5 low 61.2 (35% direct)"), [])
        self.assertEqual(near("standard", "Haiku 5.5 low 44.4 (70% direct)") + alternative("Opus 5.5 low, low direct coverage (35%)"), [])
        for slot, wrong in (("standard", "Haiku 5.5 max"), ("standard", "Opus 4.1 max"), ("critical", "Haiku 5.5 low"), ("fallback", "Opus 5.5 low"), ("standard", "Haiku 5.5 low or max"),
                            ("standard", "Haiku 5.5 low 73.2"), ("standard", "Haiku 5.5 low (85% direct)")):
            self.assertTrue(near(slot, wrong), wrong)
        for wrong in ("Haiku 5.5 low", "Opus 5.5 low 68.6 (35% direct)", "Opus 5.5 low 61.2 (100% direct)"):
            self.assertTrue(alternative(wrong), wrong)
        for more in ("/high", " or max", ", high", " to max", "/default", " (or high)"):
            self.assertTrue(self.checker.pick("build", "standard", usual + more, need_score=False), more)
        self.assertEqual(self.checker.pick("build", "standard", f"{usual} - high-stakes work goes elsewhere", need_score=False), [])
        for wrong in (f"{pick['config']}†‡ {pick['score']:.1f}", f"{pick['config']} ‡ {pick['score']:.1f}", f"None or {pick['config']} {pick['score']:.1f}", f"{pick['config']}‡ {pick['score']:.1f}", f"{pick['config']} {pick['score']:.1f} or Opus 4.1 max", f"{pick['config']} {pick['score']:.1f} or Haiku 5.5 low"):
            self.assertTrue(self.errors(self.good.replace(f"{pick['config']} {pick['score']:.1f}", wrong, 1)), wrong)
        self.checker.names["haiku 5.5 none"], build["bulk"] = "Haiku 5.5 none", {"config": "Haiku 5.5 none", "score": 40.0}
        self.checker.pattern = artifacts.re.compile("haiku 5.5 none|" + self.checker.pattern.pattern)
        self.assertEqual(self.checker.pick("build", "bulk", "Haiku 5.5 none 40.0"), [], "none is also an effort")
        self.assertTrue(self.checker.pick("build", "bulk", "None or Haiku 5.5 none 40.0"))
        self.assertTrue(self.errors(self.good + "\nPairing is mandatory for critical work, as proposed."))

    def test_mind_map(self):
        pick = self.checker.routing["research"]["standard"]["config"]
        tree = lambda config: {"name": "Routing", "children": [{"name": "Research and knowledge", "children": [{"name": f"Standard: {config}"}]}]}
        path = os.path.join(self.root, "map.json")
        write(path, tree(pick))
        self.assertEqual(self.checker.mindmap(path), [])
        write(path, {"name": "Research: Haiku 5.5 low (Critical/Standard)"})
        self.assertEqual(len(self.checker.mindmap(path)), 2)
        write(path, {"name": "Research: Opus 4.1 max (Critical/Standard)"})
        self.assertTrue(self.checker.mindmap(path))
        best = self.checker.routing["research"]["critical"]["config"]
        write(path, {"name": f"Research: Opus 4.1 max (Standard), {best} (Critical)"})
        self.assertEqual(len(self.checker.mindmap(path)), 1)
        write(path, {"name": f"Research: Opus 4.1 max or {best} (Critical)"})
        self.assertEqual(len(self.checker.mindmap(path)), 1)
        write(path, {"name": f"Research: {best} or Opus 4.1 max (Critical)"})
        self.assertEqual(len(self.checker.mindmap(path)), 1)
        usual, wrong = self.checker.routing["research"]["standard"]["config"], "Haiku 5.5 low"
        for name, errors in ((f"Critical: {best}; Standard: {usual}", 0), (f"Critical: {best}; Standard: {wrong}", 1), (f"Critical/Standard: {wrong}", 2),
                             (f"Critical and Standard picks: {wrong}", 2), (f"Critical: {best}‡ or {wrong}", 1), (f"Critical: {best} ‡", 1), ("Critical: None", 1),
                             (f"Critical: None or {best}", 1), ("Critical: use when mistakes are expensive", 0)):
            write(path, {"name": "Research and knowledge", "children": [{"name": name}]})
            self.assertEqual(len(self.checker.mindmap(path)), errors, name)
        write(path, {"name": "Research and knowledge", "children": [{"name": "Critical/Standard", "children": [{"name": wrong}]}]})
        self.assertEqual(len(self.checker.mindmap(path)), 2)
        write(path, {"name": "Critical tier", "children": [{"name": "Fable max permitted for critical code review"}]})
        self.assertEqual(self.checker.mindmap(path), [])
        for wrong in ("Haiku 5.5 low", "Opus 4.1 max", "Opus max", f"Opus 4.1 max or {pick}", f"{pick} or Opus 4.1 max", f"{pick} or Haiku 5.5 low"):
            write(path, tree(wrong))
            self.assertEqual(len(self.checker.mindmap(path)), 1, wrong)

    def test_data_table(self):
        import openpyxl
        path = os.path.join(self.root, "table.xlsx")

        def check(change=lambda row: row):
            book = openpyxl.Workbook()
            book.active.append(["Task type", "Tier", "Model", "Effort", "Index score", "Cost per turn", "Time per turn", "Direct coverage", "Est.", "Notes"])
            for r in self.checker.routing.values():
                for s in artifacts.SLOTS:
                    c = r[s]
                    row = [r["name"], artifacts.LABELS[s]] + ([*c["config"].rsplit(" ", 1), round(c["score"], 1), round(c["cost"], 4), round(c["time"]), f"{c['direct']:.0%}"]
                                                              if c else ["None", "", "", "", "", ""])
                    book.active.append(change(row))
            book.save(path)
            return self.checker.table(path)

        self.assertEqual(check(), [])
        self.assertTrue(check(lambda r: r[:5] + [0] + r[6:] if r[2] != "None" else r))
        self.assertTrue(check(lambda r: r[:4] + [f"-{r[4]}"] + r[5:] if r[2] != "None" else r))
        self.assertTrue(check(lambda r: r[:7] + ["1%"] if r[2] != "None" else r))
        self.assertTrue(check(lambda r: r + ["", "Est. alternative: Opus 5.5 max 99.9 (100% direct)"]))
        self.assertTrue(check(lambda r: r[:2] + [f"{r[2]} {r[3]}", "ultra"] + r[4:] if r[2] != "None" else r), "the Effort column disagrees with the model cell")
        self.assertTrue(check(lambda r: r + ["", "Opus 4.1 max is better"]))
        self.assertEqual(check(lambda r: r + ["", "Thin cost data; Override"]), [])
        self.checker.routing["build"]["other_plan"] = None
        self.assertEqual(check(), [])
        self.assertTrue(check(lambda r: r[:3] + ["high", 64.2, 0.02, 300, "70%"] if r[2] == "None" else r))


if __name__ == "__main__":
    unittest.main()
