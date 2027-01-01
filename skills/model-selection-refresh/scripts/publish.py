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

CHAT_LIMIT = 100
PROBE_LABEL = "model-selection-refresh check"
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
        found = self._run("chats", "list", self.nb, "--limit", str(CHAT_LIMIT), "--json")["sessions"]
        if len(found) >= CHAT_LIMIT:  # chats are deleted all at once, so one we can't see would go too
            raise Stop(f"the notebook has {CHAT_LIMIT} or more chats, so they can't all be listed, shown and copied. Delete some by hand first.")
        return [s for s in found if s["turn_count"]]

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

    def rename_label(self, label, name):
        self._run("label", "rename", self.nb, label, name, "--json")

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
    """Letters, digits and the markers \u2020 and \u2021 only. NotebookLM drops Markdown marks, list numbers and spacing, but keeps the text."""
    text = re.sub(r"(?m)^[\s#]*\d+\.\s+", "", text)
    text = re.sub(r"[*`]+", "", text)
    text = re.sub(r"(?<=\d)\.(?=\d)", "\u00b7", text)  # keep decimal points and minus signs: 64.2 isn't 6.42 or -64.2
    text = re.sub(r"(?<![\w-])-(?=\d)", "\u2212", text)
    return re.sub(r"[^\w\u00b7\u2212\u2020\u2021]+|_+", "", text)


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


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _note(n):
    return f"{n['id']}:{_hash(json.dumps(n, sort_keys=True))}"


def inventory(nlm):
    """What the notebook holds now, by id. Notes and chats include their text, so an edit or a new question counts as new content."""
    return {"sources": sorted(nlm.sources()), "artifacts": sorted(a["id"] for a in nlm.artifacts()), "notes": sorted(_note(n) for n in nlm.notes()),
            "chats": sorted(f"{c['conversation_id']}:{_hash(nlm.export_chat(c))}" for c in nlm.chats())}


def label_ids(nlm, token):
    """{id: name} of every label but this run's unfinished ones. NotebookLM invents labels when asked to list none, so one is
    added first and removed again, with any this run left when interrupted. Only exact names with this run's token are ours."""
    name = f"{PROBE_LABEL} {token}"
    probe = nlm.create_label(name)
    try:
        found = {i: l["name"] for i, l in nlm.labels().items()}
    finally:
        nlm.delete_label(probe)
    for i in [i for i, n in found.items() if n == name and i != probe]:
        nlm.delete_label(i)
    return {i: n for i, n in found.items() if n not in (name, *_unfinished(token))}


def _unfinished(token):
    """Names our labels carry between being created and being recorded."""
    return [f"{name} {token}" for name in (DOC_LABEL, DATA_LABEL)]


def check_target(nlm, local, approved=None):
    """Refuse to touch anything but the configured notebook. The id and title must match, and be the ones the user approved."""
    if approved is not None and approved != local["notebook"]:
        raise Stop(f"the approval was for {approved}, but local.json now names {local['notebook']}. Nothing was changed.")
    if nlm.nb != local["notebook"]["id"] or nlm.nb in local.get("refuse", []):
        raise Stop(f"notebook {nlm.nb} is not the configured target")
    title = nlm.title()
    if title != local["notebook"]["title"]:
        raise Stop(f"notebook {nlm.nb} is titled {title!r}, not {local['notebook']['title']!r}. Nothing was changed.")


def _upload_name(title, token):
    """Name of the file sent to NotebookLM. The token proves a source is ours if the run stops before recording it.
    NotebookLM rejects .json and strips links from Markdown, so data goes up as text. Every source is renamed afterwards."""
    name = re.sub(r"[^\w.-]", "-", title)
    return f"{token}-{name}" + (".txt" if title.startswith("data" + os.sep) else "")


def additions(nlm, seen, state):
    """What the notebook holds beyond the approved inventory and this run's own uploads, by kind. Also our unrecorded uploads."""
    now, titles, own = inventory(nlm), nlm.sources(), set(state.get("uploaded", {}).values())
    extra = {k: [i for i in now[k] if i not in seen[k] and i not in own] for k in now}
    token = state.get("token")
    ours = [i for i in extra["sources"] if token and titles.get(i, "").startswith(token)]
    extra["sources"] = [i for i in extra["sources"] if i not in ours]
    return {k: v for k, v in extra.items() if v}, ours


def refuse_additions(nlm, state):
    extra, ours = additions(nlm, state["seen"], state)
    if extra:
        raise Stop("the notebook has content you haven't approved deleting: " + ", ".join(f"{len(v)} {k}" for k, v in extra.items())
                   + ". It was left alone. Look at it, then approve again.")
    return ours


def publish(root, folder, state, save, nlm, log=print):
    """Empty the notebook, refill it from `folder`, and read everything back. `save()` stores the journal."""
    local = read(os.path.join(root, "local.json"))
    check_target(nlm, local, state["target"])
    unedited(folder, state)
    files, journal = source_files(folder), state.setdefault("uploaded", {})
    refuse_additions(nlm, state)
    if not state.get("backed_up"):
        left = nlm.usage()
        if left < local.get("min_allowance", 40):
            raise Stop(f"only {left:.0f}% of the NotebookLM allowance is left. Nothing was changed; resume after it resets.")
        backup(root, nlm, log)
        state["backed_up"] = True
    unedited(folder, state)
    refuse_additions(nlm, state)
    state["stage"] = "publishing"  # from here on the notebook changes, so the run can only be finished, not discarded
    save()
    empty(nlm, state, log)
    _upload(files, state, save, nlm, log)
    _label(state, save, nlm, log)
    verify(files, state, save, nlm, log)
    unedited(folder, state)
    state["verified"] = True
    save()


def unedited(folder, state):
    if not os.path.exists(folder) or digest(folder) != state["approved"]:
        raise Stop("the staged files aren't the ones you approved. Restore them, or discard the run if publishing hasn't started.")


def restore(folder, state, save, nlm, log):
    """Put back any of this run's sources that were deleted or renamed after publishing. Touches nothing else."""
    files, journal, present = source_files(folder), state["uploaded"], nlm.sources()
    damaged = [t for t in files if present.get(journal.get(t)) != t or t in state.get("unverified", [])]
    if damaged:
        log(f"putting back {len(damaged)} sources that were deleted, renamed or never checked: {damaged}")
        for t in damaged:
            if journal.get(t) not in present:
                journal.pop(t, None)
        _upload(files, state, save, nlm, log)
        _same_text({t: files[t] for t in damaged}, state, save, nlm)
        names = {l["name"]: i for i, l in nlm.labels().items()}  # people's own labels stay
        for t in damaged:
            if _kind(t) in names:
                nlm.move(journal[t], names[_kind(t)])


def approved_text(title, path, state):
    """A file's text, if it is still exactly what was approved."""
    with open(path, "rb") as f:
        raw = f.read()
    if hashlib.sha256(raw).hexdigest() != state["files"].get(title):
        raise Stop(f"{title} isn't the file you approved. Restore it, then run the same command again.")
    return raw.decode("utf-8")


def file_hashes(folder):
    out = {}
    for title, path in source_files(folder).items():
        with open(path, "rb") as f:
            out[title] = hashlib.sha256(f.read()).hexdigest()
    return out


def backup(root, nlm, log):
    """NotebookLM can't re-import artifacts, so this is the only copy of the old ones."""
    items = nlm.artifacts()
    busy = [a["type"] for a in items if a["status"] not in ("completed", "failed")]
    if busy:
        raise Stop(f"the notebook is still generating {busy}, so it can't be copied yet. Nothing was changed; try again when it's done.")
    folder = os.path.join(root, "backup")
    folder = os.path.join(folder, str(len(os.listdir(folder)) + 1 if os.path.exists(folder) else 1))  # never overwrite an earlier copy
    os.makedirs(folder)
    write(os.path.join(folder, "artifacts.json"), items)
    write(os.path.join(folder, "notes.json"), nlm.notes())
    chats = nlm.chats()
    write(os.path.join(folder, "chats.json"), chats)
    for i, chat in enumerate(chats):
        write(os.path.join(folder, f"chat-{i + 1}.json"), nlm.export_chat(chat))
    ready = [a for a in items if a["status"] == "completed" and a["type"] in DOWNLOADS]
    _pool(lambda a: nlm.download(a["id"], a["type"], os.path.join(folder, f"{a['type']}-{a['id'][:8]}")), ready)
    log(f"backed up {len(ready)} of {len(items)} artifacts, {len(chats)} chats")


def empty(nlm, state, log):
    """Delete only what the user approved, plus unrecorded copies of our own files. Anything else stops the run and stays."""
    seen, journal = state["seen"], state["uploaded"]
    ours = refuse_additions(nlm, state)
    now = inventory(nlm)
    for a in set(now["artifacts"]) & set(seen["artifacts"]):
        nlm.delete_artifact(a)
    for n in set(now["notes"]) & set(seen["notes"]):
        nlm.delete_note(n.split(":")[0])
    present = nlm.sources()
    for title in [t for t, i in journal.items() if i not in present]:
        del journal[title]
    old = [i for i in present if (i in seen["sources"] or i in ours) and i not in journal.values()]
    if old:
        nlm.delete_sources(old)
    if nlm.chats():  # NotebookLM can only delete all chats at once, so look again right before
        refuse_additions(nlm, state)
        nlm.delete_chats()
    refuse_additions(nlm, state)
    now = inventory(nlm)
    left = [k for k, v in now.items() if [i for i in v if i not in journal.values()]]
    if left:
        raise Stop(f"the notebook isn't empty after deletion: {left}. Run publish again.")
    log(f"emptied the notebook ({len(old)} old sources deleted, {len(journal)} already uploaded)")


def _pool(work, items):
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        return list(pool.map(work, items))


def _upload(files, state, save, nlm, log):
    journal, lock = state["uploaded"], threading.Lock()

    def one(item):
        title, path = item
        text = approved_text(title, path, state)
        with tempfile.TemporaryDirectory() as tmp:
            copy = os.path.join(tmp, _upload_name(title, state["token"]))
            write(copy, text)
            source = nlm.add(copy)
        with lock:
            journal[title] = source
            state.setdefault("unverified", []).append(title)
            save()

    todo = [f for f in files.items() if f[0] not in journal]
    _pool(one, todo)
    titles = nlm.sources()
    _pool(lambda t: nlm.rename(journal[t], t), [t for t in journal if titles.get(journal[t]) != t])  # only after processing, or it is overwritten
    log(f"uploaded {len(todo)} sources")


def _kind(title):
    return DATA_LABEL if title.startswith("data" + os.sep) else DOC_LABEL


def _label(state, save, nlm, log):
    """Add our labels, then delete the approved old ones and our own earlier ones. Others stay, and so do renamed ones.
    Each starts with the run's token in its name, so one made just before an interruption is recognised."""
    journal, made, token, ids, kept = state["uploaded"], state.setdefault("made_labels", []), state["token"], {}, []
    for name in (DOC_LABEL, DATA_LABEL):
        ids[name] = nlm.create_label(f"{name} {token}")
        made.append(f"{ids[name]}:{name}")
        save()
        nlm.rename_label(ids[name], name)
    for i, label in nlm.labels().items():
        if i in ids.values():
            continue
        if f"{i}:{label['name']}" in state.get("seen_labels", []) + made or label["name"] in _unfinished(token):
            nlm.delete_label(i)
        else:
            kept.append(label["name"])
    if kept:
        log(f"left these labels alone because they weren't there when you approved: {kept}")
    _pool(lambda item: nlm.move(item[1], ids[_kind(item[0])]), list(journal.items()))


def verify(files, state, save, nlm, log):
    """The notebook must hold exactly the approved files, with nothing cut off and nothing old left."""
    journal, present = state["uploaded"], nlm.sources()
    if present != {i: t for t, i in journal.items()} or set(journal) != set(files):
        extra, absent = sorted(set(present.values()) - set(files)), sorted(set(files) - set(present.values()))
        raise Stop(f"the notebook's sources don't match the approved list. Extra: {extra}. Missing: {absent}. Run publish again.")
    _same_text(files, state, save, nlm)
    log(f"verified {len(files)} sources: titles, count and text match")


def _same_text(files, state, save, nlm):
    journal = state["uploaded"]
    wrong = [t for t, ok in _pool(lambda f: (f[0], plain(approved_text(*f, state)) == plain(nlm.content(journal[f[0]]))), list(files.items())) if not ok]
    state["unverified"] = [t for t in state.get("unverified", []) if t not in files or t in wrong]
    save()
    if wrong:
        nlm.delete_sources([journal.pop(t) for t in wrong])
        save()
        raise Stop(f"these sources read back differently and were removed: {wrong}. Run the same command again to upload them again.")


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
