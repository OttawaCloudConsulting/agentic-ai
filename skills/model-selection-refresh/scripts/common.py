"""Shared helpers: JSON files, model labels, and the Data class that reads one run's saved files.

A data folder holds:
  meta.json                 models compared, Priors version, fetch time
  policy.json, families.json, t3-catalog.json   the inputs used for this run
  benchmarks/<id>.json      {"benchmark": {...}, "total": n, "rows": [...]}, one per benchmark
  index/<key>-rank.json     whole field, best effort per model
  index/<key>-scores.json   compared models only, every effort
  index/<key>-{cost,time,tokens}.json            trade-off points
"""
import json
import os

ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")


class Stop(Exception):
    """A check failed or a decision is needed. The run stops and nothing later happens."""


def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write(path, value):
    """Write text or JSON through a temporary file, so an interrupted write never leaves half a file."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write(value if isinstance(value, str) else json.dumps(value, indent=1, ensure_ascii=False) + "\n")
    os.replace(path + ".tmp", path)


def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class Data:
    def __init__(self, folder):
        self.folder = folder
        self.meta = read(os.path.join(folder, "meta.json"))
        self.policy = read(os.path.join(folder, "policy.json"))
        self.models = self.meta["models"]
        self.by_name = {m["name"]: m for m in self.models}
        self._cache = {}

    @property
    def indices(self):
        return self.policy["task_indices"]

    @property
    def all_indices(self):
        return {**self.policy["domain_indices"], **self.policy["task_indices"]}

    def load(self, *parts, default=None):
        path = os.path.join(self.folder, *parts)
        if path not in self._cache:
            if not os.path.exists(path):
                if default is None:
                    raise Stop(f"missing file: {path}")
                return default
            self._cache[path] = read(path)
        return self._cache[path]

    def bench(self, bid):
        return self.load("benchmarks", f"{bid}.json")

    def rows(self, bid):
        """Measured rows for compared models, including separate setups."""
        return [r for r in self.bench(bid)["rows"] if r["model"] in self.by_name and number(r.get("value"))]

    def direct_rows(self, bid):
        """(model, effort) pairs measured directly. Separate setups ("~" in the id) don't count: Priors keeps them apart."""
        key = ("direct", bid)
        if key not in self._cache:
            self._cache[key] = {(r["model"], r["effort"]) for r in self.rows(bid) if "~" not in (r.get("variantId") or "")}
        return self._cache[key]

    def measured(self, bid):
        """{"model effort": value} for every result. A publisher's own setup ("~" in the id) is marked ‡: it is a real result for
        the model, but not for the configuration that has T3 Code's cost and time. The best one counts if there are several."""
        out = {}
        for r in self.rows(bid):
            out.setdefault(f"{r['model']} {r['effort']}" + ("‡" if "~" in (r.get("variantId") or "") else ""), r["value"])
        return out

    def setups(self, bid):
        """{"model effort‡": Priors' id} for the results `measured` marks with ‡, so two different setups are never compared."""
        out = {}
        for r in self.rows(bid):
            if "~" in (r.get("variantId") or ""):
                out.setdefault(f"{r['model']} {r['effort']}‡", r["variantId"])
        return out

    def points(self, index, axis):
        """{label: point} for compared models on one trade-off chart."""
        return {p["label"]: p for p in self.load("index", f"{index}-{axis}.json")["points"]
                if p["model"] in self.by_name and p.get("x") is not None}

    def family(self, name):
        return self.by_name[name]["family"]

    def capped(self, name, effort):
        return self.family(name) in self.policy["capped"] and effort in self.policy["above_cap"]


def share_direct(data, weights, *configs):
    """Share of an index's weight measured directly at every one of the given (model, effort) pairs."""
    hit = sum(w for b, w in weights.items() if all(c in data.direct_rows(b) for c in configs))
    return round(hit / sum(weights.values()), 2)
