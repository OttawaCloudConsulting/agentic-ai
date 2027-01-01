"""Refresh the model-selection study from live Priors data and publish it to NotebookLM.

    python3 refresh.py --root <folder> run --catalog <t3-catalog.json> [--force] [--notes <notes.json>]
    python3 refresh.py --root <folder> approve
    python3 refresh.py --root <folder> publish
    python3 refresh.py --root <folder> artifacts
    python3 refresh.py --root <folder> verdict <artifact> pass | fail "<error>" ...
    python3 refresh.py --root <folder> accept <artifact> ...
    python3 refresh.py --root <folder> status | check | discard

<folder> holds local.json (the target notebook), current/, staging/, changelogs/ and state.json.
SKILL.md explains when to use each command.
"""
import argparse
import fcntl
import json
import os
import secrets
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import analyse  # noqa: E402
import artifacts  # noqa: E402
import changelog  # noqa: E402
import docs  # noqa: E402
import fetch  # noqa: E402
import publish  # noqa: E402
from common import Data, Stop, read, write  # noqa: E402


class Run:
    def __init__(self, root, priors=None, nlm=None, log=print):
        self.root, self.priors, self.log = root, priors, log
        self.path = lambda *p: os.path.join(root, *p)
        self.state = read(self.path("state.json")) if os.path.exists(self.path("state.json")) else {"stage": "idle"}
        self._nlm = nlm

    @property
    def nlm(self):
        if self._nlm is None:
            self._nlm = publish.Nlm(read(self.path("local.json"))["notebook"]["id"])
        return self._nlm

    def save(self):
        write(self.path("state.json"), self.state)

    def _reset(self, **state):
        """Start a new state. Only the labels we made earlier carry over, so the next run knows them as ours."""
        self.state = {**state, "made_labels": self.state.get("made_labels", [])}
        self.save()

    def need(self, *stages):
        if self.state["stage"] not in stages:
            raise Stop(f"this needs a run at stage {' or '.join(stages)}, but it is at {self.state['stage']!r}")

    def run(self, catalog, force=False, notes=None, check_only=False):
        """Stages 1 to 5: fetch, validate, analyse, compare, write. Nothing leaves this machine."""
        if self.state["stage"] in ("publishing", "artifacts"):
            raise Stop(f"an approved run is unfinished (stage {self.state['stage']!r}). Finish it first: publish, then artifacts.")
        staging, current = self.path("check" if check_only else "staging"), self.path("current")
        priors = self.priors or fetch.Priors()
        if not force and fetch.unchanged(priors.get("status"), fetch.inputs(catalog)[2], current):
            self.log("Nothing changed: same Priors data, T3 Code models, policy and families as the last published run.")
            return None
        if os.path.exists(staging):
            shutil.rmtree(staging)
        if not check_only:
            self._reset(stage="idle")
        try:
            return self._analyse(staging, current, catalog, priors, force, notes, check_only)
        finally:
            if check_only and os.path.exists(staging):
                shutil.rmtree(staging)

    def _analyse(self, staging, current, catalog, priors, force, notes, check_only):
        data = fetch.validate(fetch.fetch(os.path.join(staging, "data"), catalog, priors, self.log))
        if not os.path.exists(os.path.join(current, "data", "meta.json")):
            raise Stop("there is no earlier run in current/ to compare with. Put a baseline there first (see SKILL.md, First run).")
        old = Data(os.path.join(current, "data"))
        results, before = analyse.analyse(data), analyse.analyse(old)
        data.meta["asked"] = fetch.questions(data, results, old)
        write(os.path.join(staging, "data", "meta.json"), data.meta)
        diff = changelog.compare(old, data, before, results)
        if check_only or (not diff["reasons"] and not force):
            self.log("Worth a refresh: " + "; ".join(diff["reasons"]) if diff["reasons"] else "Nothing relevant changed.")
            if not check_only:
                shutil.rmtree(staging)
            return diff
        for name, text in docs.render(data, results, notes).items():
            write(os.path.join(staging, name), text)
        log_name = f"changelog-{data.meta['date'].replace('-', '')}.md"
        write(os.path.join(staging, log_name), changelog.markdown(diff, old, data, results))
        for name, value in {**results, "changelog": diff}.items():
            write(os.path.join(staging, "data", f"{name}.json"), value)
        write(os.path.join(staging, "data", "routing.txt"), analyse.routing_text(results["routing"]))
        self._reset(stage="written", date=data.meta["date"], version=data.meta["version"], staged=publish.digest(staging),
                    target=read(self.path("local.json"))["notebook"], shown=publish.inventory(self.nlm))
        self.log(f"\nReady for approval: {staging}\nWhy: {'; '.join(diff['reasons']) or 'forced'}\n{len(diff['picks'])} picks changed. Questions for the user:")
        for q in data.meta["asked"]:
            self.log(f"- {q['text']}")
        self.holdings()
        return diff

    def holdings(self):
        """What people added to the notebook that publishing would delete."""
        notes, chats = self.nlm.notes(), self.nlm.chats()
        lost = [a["type"] for a in self.nlm.artifacts() if a["type"] not in publish.DOWNLOADS or a["status"] != "completed"]
        if lost:
            self.log(f"These artifacts can't be copied first: {lost}")
        self.log(f"The notebook holds {len(notes)} notes and {len(chats)} used chats. Publishing deletes them, and every source, artifact and label. "
                 "Notes, chats and artifacts are copied first, and the copy is kept until the run is done.")
        for n in notes:
            self.log(f"- note: {n.get('title') or n['id']}")
        for c in chats:
            self.log(f"- chat, {c['turn_count']} turns: {c.get('preview', '')[:100]}"
                     + (". It may be longer: only the latest 20 turns can be read and copied, so older ones would be lost" if c["turn_count"] >= 20 else ""))

    def approve(self):
        self.need("written", "approved", "publishing")
        staging = self.path("staging")
        publish.check_target(self.nlm, read(self.path("local.json")), self.state["target"])
        if publish.digest(staging) != self.state["staged"]:
            raise Stop("the staged files were edited after the run wrote them. Run again instead of editing them.")
        now = publish.inventory(self.nlm)
        extra, _ = publish.additions(self.nlm, self.state["shown"], self.state)
        token = self.state.setdefault("token", f"refresh-{secrets.token_hex(6)}")
        self.save()  # the token must survive an interruption, or a label carrying it isn't recognised as ours
        labels = {f"{i}:{name}": name for i, name in publish.label_ids(self.nlm, token).items()}
        new = {k: n for k, n in labels.items() if k not in self.state.get("shown_labels", []) + self.state.get("made_labels", [])}
        if extra or new:
            self.holdings()
            for name in new.values():
                self.log(f"- label: {name}")
            self.state.update(shown=now, shown_labels=sorted(labels))
            self.save()
            extra.update({"labels": new} if new else {})
            raise Stop("the notebook has content the user hasn't been shown: " + ", ".join(f"{len(v)} {k}" for k, v in extra.items())
                       + ". Show it to them, and approve again if they agree to delete it.")
        self.state.update(seen_labels=sorted(labels), approved=self.state["staged"], files=publish.file_hashes(staging), seen=now, backed_up=False)
        if self.state["stage"] != "publishing":
            self.state["stage"] = "approved"
        self.save()
        self.log("Approved.")

    def publish(self):
        self.need("approved", "publishing")
        if not self.state.get("verified"):
            publish.publish(self.root, self.path("staging"), self.state, self.save, self.nlm, self.log)
        publish.promote(self.root, self.state, self.save)
        self.log("Sources are live and current/ is updated. Next: artifacts.")

    def artifacts(self, **timing):
        self._target()
        publish.restore(self.path("current"), self.state, self.save, self.nlm, self.log)
        return self._finish(artifacts.advance(self.root, self.state, self.save, self.nlm, self.log, **timing))

    def _target(self):
        self.need("artifacts")
        publish.check_target(self.nlm, read(self.path("local.json")), self.state["target"])

    def verdict(self, key, passed, errors):
        self._target()
        artifacts.verdict(self.state, self.save, self.nlm, key, passed, errors)
        return self._finish(artifacts.status(self.state["artifacts"]))

    def accept(self, keys):
        self._target()
        artifacts.accept(self.state, self.save, self.nlm, keys)
        return self._finish(artifacts.status(self.state["artifacts"]))

    def _finish(self, status):
        for key, value in status.items():
            j = self.state["artifacts"][key]
            self.log(f"{key}: {value}" + (f"  read {j['attempts'][-1]['file']}" if value == "needs reading" else ""))
            for e in (j.get("errors") or j["attempts"][-1]["errors"])[:40] if value in ("failed", "accepted") else []:
                self.log(f"    {e}")
        if all(v in ("passed", "accepted") for v in status.values()) and len(status) == len(artifacts.spec()["artifacts"]):
            live = {a["id"] for a in self.nlm.artifacts() if a["status"] == "completed"}
            gone = [k for k, j in self.state["artifacts"].items() if j.get("kept") not in live]
            if gone:
                raise Stop(f"these artifacts are no longer in the notebook: {gone}. Run artifacts again to replace them. The backup is kept.")
            sources = self.nlm.sources()
            if self.state.get("unverified") or [t for t in self.state["files"] if sources.get(self.state["uploaded"].get(t)) != t]:
                raise Stop("some sources are missing, renamed or not checked yet. Run artifacts again to put them back. The backup is kept.")
            others = len(set(sources) - set(self.state["uploaded"].values())), len(live - {j["kept"] for j in self.state["artifacts"].values()})
            if any(others):
                self.log(f"Left alone because this run didn't make them: {others[0]} sources, {others[1]} artifacts. Tell the user.")
            self.state["stage"] = "done"
            self.save()
            if os.path.exists(self.path("backup")):
                shutil.rmtree(self.path("backup"))
            self.log("Finished.")
        elif "failed" in status.values():
            self.log("Run artifacts again to retry failed ones. After three attempts, ask the user whether to accept them.")
        return status

    def discard(self):
        if self.state["stage"] in ("publishing", "artifacts"):
            raise Stop("the notebook is already being replaced. Finish the run instead.")
        if os.path.exists(self.path("staging")):
            shutil.rmtree(self.path("staging"))
        self._reset(stage="idle")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", required=True)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("run", "check"):
        c = sub.add_parser(name)
        c.add_argument("--catalog", required=True)
        c.add_argument("--force", action="store_true")
        c.add_argument("--notes")
    for name in ("approve", "publish", "artifacts", "status", "discard"):
        sub.add_parser(name)
    c = sub.add_parser("verdict")
    c.add_argument("artifact")
    c.add_argument("result", choices=("pass", "fail"))
    c.add_argument("errors", nargs="*")
    sub.add_parser("accept").add_argument("artifact", nargs="+")
    a = p.parse_args()
    root = os.path.abspath(a.root)
    if not os.path.exists(os.path.join(root, "local.json")):
        raise Stop(f"{root} has no local.json, so there is no target notebook")
    with open(os.path.join(root, "lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # the system releases it even after a crash
        except OSError:
            raise Stop("another run is using this folder")
        r = Run(root)
        if a.command in ("run", "check"):
            r.run(read(a.catalog), a.force, read(a.notes) if a.notes else None, check_only=a.command == "check")
        elif a.command == "verdict":
            r.verdict(a.artifact, a.result == "pass", a.errors)
        elif a.command == "accept":
            r.accept(a.artifact)
        elif a.command == "status":
            print(json.dumps({k: v for k, v in r.state.items() if k != "uploaded"}, indent=1))
        else:
            getattr(r, a.command)()


if __name__ == "__main__":
    try:
        main()
    except Stop as e:
        sys.exit(f"STOPPED: {e}")
