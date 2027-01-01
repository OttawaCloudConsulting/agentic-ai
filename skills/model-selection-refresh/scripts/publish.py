"""Replace a NotebookLM notebook's contents with the approved files, and prove the replacement.

Every step is journaled in state.json, so an interrupted run continues where it stopped.
"""
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

from common import Stop, read, write

DOC_LABEL, DATA_LABEL = "documents", "data"
WORKERS = 4
DOWNLOADS = {"audio": ("audio", "m4a"), "slide_deck": ("slide-deck", "pdf"), "report": ("report", "md"), "infographic": ("infographic", "png"),
             "mind_map": ("mind-map", "json"), "data_table_xlsx": ("data-table", "xlsx"), "data_table": ("data-table", "csv")}


class Nlm:
    """The `nlm` command line. Tests replace this class with an in-memory notebook that has the same methods."""

    def __init__(self, notebook):
        self.nb = notebook

    def _run(self, *args, parse=True, timeout=900):
        for attempt in range(3):
            done = subprocess.run(["nlm", *args], capture_output=True, text=True, timeout=timeout)
            if not done.returncode or args[1] not in ("get", "list", "status", "content"):
                break
            time.sleep(5 * attempt)  # only reads are repeated: a repeated change could happen twice
        if done.returncode:
            raise Stop(f"nlm {' '.join(args[:2])} failed: {(done.stderr or done.stdout).strip()[-400:]}")
        return json.loads(done.stdout) if parse else done.stdout

    def title(self):
        return self._run("notebook", "get", self.nb, "--json")["title"]

    def usage(self):
        """Percent of the allowance left in the tighter of the two windows."""
        return min(w["percent_remaining"] for w in _windows(self._run("usage", "--json")))

    def sources(self):
        return {s["id"]: s["title"] for s in self._run("source", "list", self.nb, "--json")}

    def artifacts(self):
        return self._run("studio", "status", self.nb, "--json")

    def notes(self):
        return self._run("note", "list", self.nb, "--json")["notes"]

    def chats(self):
        """Sessions with at least one turn. NotebookLM always keeps one empty session."""
        return [s for s in self._run("chats", "list", self.nb, "--limit", "100", "--json")["sessions"] if s["turn_count"]]

    def labels(self):
        """Only call this when a label exists: with none, NotebookLM invents some, which is slow and can time out."""
        return {l["id"]: l for l in self._run("label", "list", self.nb, "--json")["labels"]}

    def add(self, path):
        return self._run("source", "add", self.nb, "--file", path, "--wait", "--json")["source_id"]

    def rename(self, source, title):
        self._run("source", "rename", source, title, "--notebook", self.nb, parse=False)

    def content(self, source):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "content")
            self._run("source", "content", source, "--output", out, parse=False)
            with open(out, encoding="utf-8") as f:
                return f.read()

    def delete_sources(self, ids):
        for i in range(0, len(ids), 25):
            self._run("source", "delete", *ids[i:i + 25], "--confirm", "--json")

    def delete_artifact(self, artifact):
        self._run("studio", "delete", self.nb, artifact, "--confirm", parse=False)

    def delete_note(self, note):
        self._run("note", "delete", self.nb, note, "--confirm", parse=False)

    def delete_chats(self):
        self._run("chats", "delete", self.nb, "--confirm", "--json")

    def delete_label(self, label):
        self._run("label", "delete", self.nb, label, "--confirm", "--json")

    def create_label(self, name):
        return self._run("label", "create", self.nb, name, "--json")["label_id"]

    def move(self, source, label):
        self._run("label", "move", self.nb, source, label, "--json")

    def create(self, args):
        """Start an artifact and return its id."""
        kind, *rest = args
        answer = self._run(kind, "create", self.nb, *rest, "--confirm", "--json")
        return answer.get("artifact_id") or answer["id"]

    def rename_artifact(self, artifact, title):
        self._run("studio", "rename", artifact, title, parse=False)

    def download(self, artifact, kind, stem):
        command, extension = DOWNLOADS[kind]
        path = f"{stem}.{extension}"
        self._run("download", command, self.nb, "--id", artifact, "--output", path, parse=False)
        return path

    def export_chat(self, session):
        return self._run("chats", "get", self.nb, session["conversation_id"], "--json", parse=False)


def _windows(answer):
    found = answer if isinstance(answer, list) else answer.get("windows") or [v for v in answer.values() if isinstance(v, dict)]
    windows = [w for w in found if isinstance(w, dict) and "percent_remaining" in w]
    if not windows:
        raise Stop("nlm usage returned no allowance figures")
    return windows


def plain(text):
    """Letters and digits only. NotebookLM drops Markdown marks, list numbers and spacing, but keeps the text."""
    text = re.sub(r"(?m)^[\s#]*\d+\.\s+", "", text)
    text = re.sub(r"(?<=\d)\.(?=\d)", "\u00b7", text)  # keep decimal points and minus signs: 64.2 isn't 6.42 or -64.2
    text = re.sub(r"(?<![\w*-])-(?=\d)", "\u2212", text)
    return re.sub(r"[^\w\u00b7\u2212]+|_+", "", text)


def source_files(folder):
    """{title in the notebook: path} for everything that gets published."""
    out = {}
    for base, _, names in os.walk(folder):
        for n in names:
            path = os.path.join(base, n)
            out[os.path.relpath(path, folder)] = path
    return dict(sorted(out.items()))


def digest(folder):
    h = hashlib.sha256()
    for title, path in source_files(folder).items():
        with open(path, "rb") as f:
            h.update(title.encode() + b"\0" + f.read())
    return h.hexdigest()


def inventory(nlm):
    """What the notebook holds now, by id. Chats include their turns, so a new question in an old chat counts as new."""
    return {"sources": sorted(nlm.sources()), "artifacts": sorted(a["id"] for a in nlm.artifacts()), "notes": sorted(n["id"] for n in nlm.notes()),
            "chats": sorted(f"{c['conversation_id']}:{c['turn_count']}" for c in nlm.chats())}


def check_target(nlm, local, approved=None):
    """Refuse to touch anything but the configured notebook. The id and title must match, and be the ones the user approved."""
    if approved is not None and approved != local["notebook"]:
        raise Stop(f"the approval was for {approved}, but local.json now names {local['notebook']}. Nothing was changed.")
    if nlm.nb != local["notebook"]["id"] or nlm.nb in local.get("refuse", []):
        raise Stop(f"notebook {nlm.nb} is not the configured target")
    title = nlm.title()
    if title != local["notebook"]["title"]:
        raise Stop(f"notebook {nlm.nb} is titled {title!r}, not {local['notebook']['title']!r}. Nothing was changed.")


def _upload_name(title):
    """Name of the file sent to NotebookLM. It rejects .json, so data goes up as text and gets its real name afterwards."""
    name = re.sub(r"[^\w.-]", "-", title)
    return name if name.endswith((".md", ".txt")) else name + ".txt"


def preflight(root, folder, state, nlm):
    """Everything that can refuse a publication, before anything is deleted. Changes nothing."""
    local = read(os.path.join(root, "local.json"))
    check_target(nlm, local, state["target"])
    if digest(folder) != state["approved"]:
        raise Stop("the staged files changed after you approved them. Approve them again.")
    files = source_files(folder)
    missing = [d for d in ("README.md", "PROCESS.md", "model-comparison.md", "effort-and-cost.md", "routing-guide.md", "pairing-guide.md") if d not in files]
    if missing or not any(t.startswith("changelog-") for t in files):
        raise Stop(f"the document set is incomplete: {missing or 'no changelog'}")
    if not state.get("backed_up") and nlm.usage() < local.get("min_allowance", 40):
        raise Stop(f"only {nlm.usage():.0f}% of the NotebookLM allowance is left. Nothing was changed; resume after it resets.")
    now, titles = inventory(nlm), nlm.sources()
    ours = set(state.get("uploaded", {}).values()) | {i for i, t in titles.items() if t in files or t in map(_upload_name, files)}
    added = {k: [i for i in now[k] if i not in state["seen"][k] and not (k == "sources" and i in ours)] for k in now}
    if any(added.values()):
        raise Stop("someone added content to the notebook after you approved: " + ", ".join(f"{len(v)} {k}" for k, v in added.items() if v)
                   + ". Nothing was deleted now. Look at it, then approve again.")
    return files


def publish(root, folder, state, save, nlm, log=print):
    """Empty the notebook, refill it from `folder`, and read everything back. `save()` stores the journal."""
    files = preflight(root, folder, state, nlm)
    journal = state.setdefault("uploaded", {})
    if not state.get("backed_up"):
        backup(root, nlm, log)
        state["backed_up"] = True
        save()
    empty(nlm, journal, log)
    _upload(files, journal, save, nlm, log)
    _label(journal, nlm)
    verify(files, journal, nlm, log)


def backup(root, nlm, log):
    """NotebookLM can't re-import artifacts, so this is the only copy of the old ones."""
    folder = os.path.join(root, "backup")
    folder = os.path.join(folder, str(len(os.listdir(folder)) + 1 if os.path.exists(folder) else 1))  # never overwrite an earlier copy
    os.makedirs(folder)
    items = nlm.artifacts()
    write(os.path.join(folder, "artifacts.json"), items)
    write(os.path.join(folder, "notes.json"), nlm.notes())
    chats = nlm.chats()
    write(os.path.join(folder, "chats.json"), chats)
    for i, chat in enumerate(chats):
        write(os.path.join(folder, f"chat-{i + 1}.json"), nlm.export_chat(chat))
    ready = [a for a in items if a["status"] == "completed" and a["type"] in DOWNLOADS]
    _pool(lambda a: nlm.download(a["id"], a["type"], os.path.join(folder, f"{a['type']}-{a['id'][:8]}")), ready)
    log(f"backed up {len(ready)} of {len(items)} artifacts, {len(chats)} chats")


def empty(nlm, keep, log):
    """Delete everything except sources this run already uploaded, then confirm each list is empty."""
    for a in nlm.artifacts():
        nlm.delete_artifact(a["id"])
    for n in nlm.notes():
        nlm.delete_note(n["id"])
    if nlm.chats():
        nlm.delete_chats()
    present = nlm.sources()
    for title in [t for t, i in keep.items() if i not in present]:
        del keep[title]
    old = [i for i in present if i not in keep.values()]
    if old:
        nlm.delete_sources(old)
    left = {"artifacts": nlm.artifacts(), "notes": nlm.notes(), "chats": nlm.chats(), "sources": [i for i in nlm.sources() if i not in keep.values()]}
    if any(left.values()):
        raise Stop(f"the notebook isn't empty after deletion: {[k for k, v in left.items() if v]}. Run publish again.")
    log(f"emptied the notebook ({len(old)} old sources deleted, {len(keep)} already uploaded)")


def _pool(work, items):
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(work, items))


def _upload(files, journal, save, nlm, log):
    lock = threading.Lock()

    def one(item):
        title, path = item
        with tempfile.TemporaryDirectory() as tmp:
            copy = os.path.join(tmp, _upload_name(title))
            shutil.copy(path, copy)
            source = nlm.add(copy)
        nlm.rename(source, title)  # only after processing: an earlier rename is overwritten
        with lock:
            journal[title] = source
            save()

    todo = [f for f in files.items() if f[0] not in journal]
    _pool(one, todo)
    log(f"uploaded {len(todo)} sources")


def _label(journal, nlm):
    ids = {name: nlm.create_label(name) for name in (DOC_LABEL, DATA_LABEL)}
    for label in nlm.labels():  # the previous run's and any NotebookLM added itself
        if label not in ids.values():
            nlm.delete_label(label)
    _pool(lambda item: nlm.move(item[1], ids[DATA_LABEL if item[0].startswith("data" + os.sep) else DOC_LABEL]), list(journal.items()))


def verify(files, journal, nlm, log):
    """The notebook must hold exactly the approved files, with nothing cut off and nothing old left."""
    present = nlm.sources()
    if present != {i: t for t, i in journal.items()} or set(journal) != set(files):
        extra, absent = sorted(set(present.values()) - set(files)), sorted(set(files) - set(present.values()))
        raise Stop(f"the notebook's sources don't match the approved list. Extra: {extra}. Missing: {absent}. Run publish again.")

    def same(item):
        title, path = item
        with open(path, encoding="utf-8") as f:
            return title, plain(f.read()) == plain(nlm.content(journal[title]))

    wrong = [t for t, ok in _pool(same, list(files.items())) if not ok]
    if wrong:
        nlm.delete_sources([journal.pop(t) for t in wrong])
        raise Stop(f"these sources read back differently and were removed: {wrong}. Run publish again to upload them again.")
    log(f"verified {len(files)} sources: titles, count and text match")


def promote(root, state, save):
    """staging/ becomes current/. Safe to repeat after an interruption."""
    if not state.get("verified"):
        raise Stop("the notebook's sources haven't been verified, so current/ stays as it is")
    staging, current, old = (os.path.join(root, n) for n in ("staging", "current", "current.old"))
    if os.path.exists(staging):
        for name in os.listdir(staging):
            if name.startswith("changelog-"):
                _keep_changelog(os.path.join(staging, name), os.path.join(root, "changelogs", name))
        if os.path.exists(old):
            shutil.rmtree(old)
        if os.path.exists(current):
            os.rename(current, old)
        os.rename(staging, current)
    if not os.path.exists(current) or digest(current) != state["approved"]:
        raise Stop("current/ isn't the approved version and staging/ is gone. Restore staging/ before continuing.")
    if os.path.exists(old):
        shutil.rmtree(old)
    state["stage"] = "artifacts"
    save()


def _keep_changelog(source, target):
    with open(source, encoding="utf-8") as f:
        text = f.read()
    if os.path.exists(target):
        with open(target, encoding="utf-8") as f:
            earlier = f.read()
        text = earlier if text in earlier else f"{earlier}\n---\n\n{text}"
    write(target, text)
