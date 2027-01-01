"""Download one consistent Priors snapshot, resolve which models to compare, and check the data before anything uses it."""
import datetime
import gzip
import hashlib
import json
import os
import re
import statistics
import time
import urllib.error
import urllib.request

from analyse import SLOTS, configs
from common import ASSETS, Data, Stop, read, share_direct, write

API = "https://mypriors.com/api"


class Priors:
    """The public HTTP API. Tests replace this class with a fake that has the same three methods."""

    def _open(self, request):
        for attempt in range(4):
            try:
                with urllib.request.urlopen(request, timeout=120) as r:
                    return r.read()
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 504) or attempt == 3:
                    raise Stop(f"Priors answered {e.code}: {e.read().decode(errors='replace')[:300]}")
            except OSError as e:
                if attempt == 3:
                    raise Stop(f"Priors could not be reached: {e}")
            time.sleep(2 ** attempt * 2)

    def get(self, path):
        body = self._open(urllib.request.Request(f"{API}/v1/{path}"))
        return json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)

    def tool(self, name, body):
        answer = json.loads(self._open(urllib.request.Request(
            f"{API}/tools/{name}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})))
        if "error" in answer:
            raise Stop(f"Priors rejected {name}: {answer['error']}")
        return answer


def matches(patterns, model_id):
    return any(re.fullmatch(p, model_id) for p in patterns)


def catalog_models(catalog):
    """Model ids T3 Code offers, from a saved orchestrator_capabilities answer or a plain {"models": [...]} list."""
    if "models" in catalog:
        return set(catalog["models"])
    return {m["id"] for p in catalog["providers"] if p.get("canRunChildTask") for m in p["models"]}


def resolve_models(dataset, families, offered):
    """Newest models per family by release date. Never by version number: ids such as claude-sonnet-10.22 are dates."""
    models, questions = [], []
    labs = {lab["id"]: lab["name"] for lab in dataset["labs"]}
    for family, spec in families["families"].items():
        found = [m for m in dataset["models"] if re.fullmatch(spec["pattern"], m["id"]) and m["id"] not in families["duplicate_ids"]
                 and m.get("releaseDate")]
        found.sort(key=lambda m: m["releaseDate"], reverse=True)
        if not found:
            raise Stop(f"no released {family} model in Priors: check its pattern in families.json")
        version = lambda m: re.search(r"[0-9]+(\.[0-9]+)?", m["id"]).group()
        numbers = lambda m: tuple(int(n) for n in version(m).split("."))
        if numbers(found[0]) != max(map(numbers, found)):
            questions.append({"key": f"order:{found[0]['id']}", "text": f"The most recently released {family} model is {found[0]['name']}, "
                              "but another has a higher version number. Is it really the current one?"})
        for i, m in enumerate(found[:families["versions_compared"]]):
            t3 = families["t3_names"].get(m["id"], m["id"])
            models.append({"name": m["name"], "id": m["id"], "family": family, "version": version(m), "lab": labs.get(m["labId"], m["labId"]),
                           "released": m["releaseDate"], "position": "current" if i == 0 else "previous",
                           "available": bool({t3, t3.replace(".", "-")} & offered)})
    known = [s["pattern"] for s in families["families"].values()] + families["dropped"] + families["ignored"]
    cutoff = min(m["released"] for m in models if m["position"] == "current")
    new = [{"id": m["id"], "name": m["name"], "released": m["releaseDate"]} for m in dataset["models"]
           if m.get("labId") in families["labs"] and (m.get("releaseDate") or "") >= cutoff and not matches(known, m["id"])]
    for m in new:
        questions.append({"key": f"family:{m['id']}", "text": f"{m['name']} ({m['released']}) belongs to no known family. Compare it or ignore it?"})
    return models, new, questions


def benchmark_file(dataset, bid):
    """One benchmark's rows in get_benchmark's shape, best first."""
    meta = next(b for b in dataset["benchmarks"] if b["id"] == bid)
    models = {m["id"]: m["name"] for m in dataset["models"]}
    variants = {v["id"]: v for v in dataset["variants"]}
    rows = []
    for o in dataset["observations"]:
        if o["benchmarkId"] != bid:
            continue
        v = variants.get(o["variantId"]) or {"modelId": o["variantId"].split("@")[0], "effort": o["variantId"].split("@")[1].split("~")[0]}
        rows.append({"model": models.get(v["modelId"], v["modelId"]), "modelId": v["modelId"], "variantId": o["variantId"], "effort": v["effort"],
                     "value": o["value"], **{k: o.get(k) for k in ("ci", "costUsd", "outputTokens", "durationSec", "sourceUrl", "observedAt")},
                     "users": (o.get("details") or {}).get("users")})
    rows.sort(key=lambda r: r["value"], reverse=meta.get("higherIsBetter", True))
    keep = ("id", "name", "category", "categories", "unit", "higherIsBetter", "url", "lastUpdated", "description")
    return {"benchmark": {k: meta.get(k) for k in keep}, "total": len(rows), "rows": rows}


def fingerprint(*values):
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:16]


def inputs(catalog):
    policy, families = read(os.path.join(ASSETS, "policy.json")), read(os.path.join(ASSETS, "families.json"))
    return policy, families, fingerprint(policy, families, sorted(catalog_models(catalog)))


def unchanged(status, input_hash, current):
    """True when the last published run already used this exact Priors data, catalog, policy and family list."""
    path = os.path.join(current, "data", "meta.json")
    if not os.path.exists(path):
        return False
    old = read(path)
    return (old["version"], old["published"], old.get("inputs")) == (status["version"], status["published"], input_hash)


def fetch(out, catalog, priors=None, log=print):
    priors = priors or Priors()
    policy, families, input_hash = inputs(catalog)
    for attempt in range(3):
        before = priors.get("status")
        log(f"Priors {before['date']} version {before['version']}, published {before['published']}")
        meta = _download(out, catalog, priors, policy, families, before, input_hash)
        after = priors.get("status")
        if meta["generated"] == before["published"] == after["published"] and before["version"] == after["version"]:
            write(os.path.join(out, "meta.json"), meta)
            return Data(out)
        log("Priors published new data during the download; starting again")
    raise Stop("Priors' data kept changing during the download (3 attempts). Try again later.")


def _download(out, catalog, priors, policy, families, status, input_hash):
    dataset = priors.get("dataset")
    models, new, questions = resolve_models(dataset, families, catalog_models(catalog))
    ids = [m["id"] for m in models]
    settings = {**policy["index_settings"], "releasedAfter": policy["released_after"]}
    indices = {**policy["domain_indices"], **policy["task_indices"]}
    used = sorted({b for ix in indices.values() for b in ix["weights"]} | {b for _, b, _ in policy["skills"]} | set(policy["extra_benchmarks"]))
    gone = set(used) - {b["id"] for b in dataset["benchmarks"]}
    if gone:
        raise Stop(f"Priors no longer has these benchmarks, so our indices can't be computed as defined: {sorted(gone)}. Decide on a replacement in policy.json.")
    for b in used + ["t3-cost-per-turn", "t3-turn-time"]:
        write(os.path.join(out, "benchmarks", f"{b}.json"), benchmark_file(dataset, b))
    not_ranked = {}
    for key, ix in indices.items():
        index = {**ix, **settings}
        save = lambda name, value: write(os.path.join(out, "index", f"{key}-{name}.json"), value)
        save("rank", priors.tool("rank_models", {"top": 200, "index": index}))
        scores = priors.tool("rank_models", {"top": 200, "efforts": "all", "models": ids, "index": index})
        if scores["total"] != scores["returned"]:
            raise Stop(f"{key}: Priors returned {scores['returned']} of {scores['total']} rows for the compared models")
        save("scores", scores)
        for axis in ("cost", "time") + (("tokens",) if key in policy["task_indices"] else ()):
            save(axis, priors.tool("pareto_frontier", {"x": axis, "efforts": "all", "index": index}))
        absent = set(ids) - {r["modelId"] for r in scores["rows"]}
        not_ranked[key] = {i: priors.tool("get_model", {"model": i, "index": index})["status"] for i in sorted(absent)}
    dev = {**indices["dev"], **settings}
    write(os.path.join(out, "index", "dev-cost-api.json"), priors.tool("pareto_frontier", {"x": "cost", "efforts": "all", "index": {**dev, "costBasis": "api"}}))
    defaults = {}
    for axis in ("cost", "time"):  # what Priors would have used if we hadn't named a source
        index = {k: v for k, v in dev.items() if k != f"{axis}Source"}
        ours = {p["label"]: p["x"] for p in read(os.path.join(out, "index", f"dev-{axis}.json"))["points"]}
        theirs = {p["label"]: p["x"] for p in priors.tool("pareto_frontier", {"x": axis, "efforts": "all", "index": index})["points"]}
        both = [l for l in ours if l in theirs]
        defaults[axis] = "t3-code" if both and all(abs(ours[l] - theirs[l]) <= 0.01 * max(ours[l], 1e-9) for l in both) else "another source"
    write(os.path.join(out, "plan-values.json"), priors.get("subsidies"))
    # As JSON, because NotebookLM rearranges Markdown text and the read-back check would fail.
    write(os.path.join(out, "priors-guide.json"), {t: priors.tool("guide", {"topic": t})["guide"] for t in ("start", "data")})
    counts = {}
    for o in dataset["observations"]:
        counts.setdefault(o["benchmarkId"], set()).add(o["variantId"].split("@")[0])
    write(os.path.join(out, "benchmark-catalog.json"), {"total": len(dataset["benchmarks"]), "benchmarks": [
        {**{k: b.get(k) for k in ("id", "name", "categories", "unit", "higherIsBetter", "url", "description")},
         "models": len(counts.get(b["id"], ())), "compared": sorted(counts.get(b["id"], set()) & set(ids))} for b in dataset["benchmarks"]]})
    for name, value in (("policy", policy), ("families", families), ("t3-catalog", {"models": sorted(catalog_models(catalog))})):
        write(os.path.join(out, f"{name}.json"), value)
    return {"date": status["date"], "version": status["version"], "published": status["published"], "generated": dataset["generatedAt"],
            "fetched": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "inputs": input_hash,
            "models": models, "new_families": new, "benchmarks_used": used, "not_ranked": not_ranked, "source_defaults": defaults,
            "questions": questions}


def validate(data):
    """Section "Data checks" of SKILL.md. Raises Stop on the first failure; returns notes for the report."""
    policy, settings = data.policy, data.policy["index_settings"]
    for key, ix in data.all_indices.items():
        for name in ("rank", "scores", "cost", "time"):
            echo = data.load("index", f"{key}-{name}.json")["settings"]
            wanted = {"strictness": ix["strictness"], "releasedAfter": policy["released_after"], "excludeModels": settings["excludeModels"],
                      "costBasis": settings["costBasis"], "planReading": settings["planReading"], "planResets": "not counted"}
            wrong = {k: echo.get(k) for k, v in wanted.items() if echo.get(k) != v}
            if wrong:
                raise Stop(f"{key}-{name}: Priors did not apply our settings: {wrong}")
    cost = _by_config(data, "t3-cost-per-turn", "value")
    seconds = _by_config(data, "t3-turn-time", "durationSec")
    spreads, compared, wrong_time = [], 0, []
    for m in data.by_name:
        ratios = [p["x"] / cost[label] for label, p in data.points("dev", "cost").items()
                  if p["model"] == m and p["x"] >= 0.001 and cost.get(label)]
        if len(ratios) >= 2:
            spreads.append(max(ratios) / min(ratios) - 1)
    if not spreads or statistics.median(spreads) > 0.10:
        raise Stop(f"the costs don't follow T3 Code's cost per turn (median variation {statistics.median(spreads) if spreads else 'unknown'}). "
                   "Priors probably ignored costSource.")
    for label, p in data.points("dev", "time").items():
        if seconds.get(label):
            compared += 1
            if abs(p["x"] - seconds[label]) > 0.01 * seconds[label]:
                wrong_time.append(label)
    if not compared or wrong_time:
        raise Stop(f"the times aren't T3 Code's turn times: {wrong_time or 'none returned'}. Priors probably ignored timeSource.")
    not_priced = {}
    for key in data.all_indices:
        points = {a: data.points(key, a) for a in ("cost", "time")}
        for r in data.load("index", f"{key}-scores.json")["rows"]:
            label = f"{r['model']} {r['effort']}"
            for axis, source in (("cost", cost), ("time", seconds)):
                p = points[axis].get(label)
                if source.get(label) and not (p and (p["x"] > 0 or source[label] < 0.01)):
                    raise Stop(f"{key}: {label} has T3 Code {axis} data, but Priors returned no {axis} for it")
            if label not in points["cost"]:
                not_priced.setdefault(r["model"], set()).add(r["effort"])
        listed = {r["modelId"] for r in data.load("index", f"{key}-scores.json")["rows"]} | set(data.meta["not_ranked"][key])
        lost = {m["id"] for m in data.models} - listed
        if lost:
            raise Stop(f"{key}: no score and no reason for {sorted(lost)}")
    _reconcile(data, cost, seconds)
    users = _by_config(data, "t3-cost-per-turn", "users")
    data.meta["not_priced"] = {m: sorted(e) for m, e in not_priced.items()}
    data.meta["thin"] = sorted(l for l, n in users.items() if n is not None and n < policy["thin_users"])
    write(os.path.join(data.folder, "meta.json"), data.meta)
    return data


def _reconcile(data, api_cost, seconds):
    """T3 Code cost, time and tokens are one figure per configuration, so every index must repeat them. Scores must match the ranking."""
    seen = {}
    for key in data.all_indices:
        scores = {f"{r['model']} {r['effort']}": r["score"] for r in data.load("index", f"{key}-scores.json")["rows"]}
        for axis in ("cost", "time") + (("tokens",) if key in data.indices else ()):
            for label, p in data.points(key, axis).items():
                first = seen.setdefault((axis, label), p["x"])
                if abs(p["x"] - first) > 0.001 * max(abs(first), 1e-9):
                    raise Stop(f"{key}: {axis} of {label} is {p['x']}, but {first} on another index")
                if label not in scores or abs(p["score"] - scores[label]) > 0.011:
                    raise Stop(f"{key}: {label} scores {p['score']} on the {axis} chart but {scores.get(label)} in the ranking")
    factor = {}
    for (axis, label), x in seen.items():
        source = {"cost": api_cost, "time": seconds}.get(axis)
        if source is None:
            continue
        if not source.get(label):
            raise Stop(f"{label} has a {axis}, but T3 Code has no {axis} for it")
        if axis == "time" and abs(x - source[label]) > 0.01 * source[label]:
            raise Stop(f"time of {label} is {x}, but T3 Code says {source[label]}")
        if axis == "cost":
            factor.setdefault(label.rsplit(" ", 1)[0], {})[label] = (x, source[label])
    for model, pairs in factor.items():  # one plan discount per model, so every effort must give the same one
        typical = statistics.median(x / api for x, api in pairs.values())
        for label, (x, api) in pairs.items():
            if abs(x - typical * api) > max(0.1 * typical * api, 0.0001):
                raise Stop(f"cost of {label} is {x}, but {typical * api:.4f} is expected from T3 Code's cost per turn")
    wrong = [l for l, p in data.points("dev", "cost-api").items() if api_cost.get(l) and abs(p["x"] / api_cost[l] - 1) > 0.02]
    if wrong:
        raise Stop(f"API-price costs don't match T3 Code's cost per turn for {wrong}")


def _by_config(data, bid, field):
    return {f"{r['model']} {r['effort']}": r.get(field) for r in data.rows(bid) if "~" not in r["variantId"]}


def _gains(data, model):
    """Points gained above high. From the ranking, not the charts, so efforts without a cost count too."""
    out = []
    for k, ix in data.indices.items():
        at = {r["effort"]: r["score"] for r in data.load("index", f"{k}-scores.json")["rows"] if r["modelId"] == model["id"]}
        for e in data.policy["above_cap"]:
            if "high" in at and e in at:
                out.append({"index": k, "step": f"high->{e}", "gain": round(at[e] - at["high"], 2),
                            "direct_both": share_direct(data, ix["weights"], (model["name"], "high"), (model["name"], e))})
    return out


def questions(data, results, previous=None):
    """Where the data disagrees with policy. The run asks; it never decides."""
    pol, ask, out = data.policy, data.policy["ask"], list(data.meta["questions"])
    add = lambda key, text: out.append({"key": key, "text": text})
    routing = results["routing"]
    for m in data.models:
        fam = m["family"]
        gains = _gains(data, m)
        if fam in pol["capped"] and m["version"] not in pol["capped"][fam] and m["available"]:  # a cap only matters for a model we can run
            full = [f"{e['index']} {e['step'][6:]} {e['gain']:+.1f}" for e in gains if e["direct_both"] >= 1]
            add(f"cap:{m['id']}", f"{m['name']}'s family is capped at high, but you haven't confirmed the cap for this version. It is applied provisionally. "
                f"Fully measured gains above high: {', '.join(full) or 'none measured'}. Keep the cap?")
        elif fam not in pol["capped"] and fam not in pol["uncapped"] and m["available"]:
            add(f"effort:{m['id']}", f"{m['name']} has no effort policy. It runs uncapped until you set one. Cap it at high?")
        if fam in pol["capped"] and m["available"]:
            for e in gains:
                if e["direct_both"] >= 1 and e["gain"] >= ask["cap_gain"]:
                    add(f"gain:{m['id']}:{e['index']}:{e['step']}", f"{m['name']} gains {e['gain']:.1f} points on {data.indices[e['index']]['name']} going "
                        f"{e['step'].replace('->', ' to ')}, measured at both efforts. Lift the cap there?")
        if m["released"] < pol["released_after"]:
            add(f"cutoff:{m['id']}", f"{m['name']} ({m['released']}) is older than the release cutoff ({pol['released_after']}), so it is compared on raw "
                "benchmark values and has no index score. Moving the cutoff would shift every model's preference scores. Keep it unranked?")
        efforts = {r["effort"] for b in data.meta["benchmarks_used"] + ["t3-cost-per-turn"] for r in data.rows(b) if r["model"] == m["name"]}
        for e in sorted(efforts - set(pol["known_efforts"])) if m["available"] else ():
            add(f"label:{m['id']}:{e}", f"{m['name']} has an effort level we haven't seen: {e}. "
                + ("It is treated as above the cap." if e in pol["above_cap"] else "It is treated as within any cap.") + " Is that right?")
    for k, r in routing.items():
        name = data.indices[k]["name"]
        bulk = r["bulk"]
        if bulk:
            better = [c for c in configs(data, k) if c["direct"] >= pol["min_direct"] and data.by_name[c["model"]]["available"]
                      and not data.capped(c["model"], c["effort"]) and c["score"] >= bulk["score"] + ask["cheap_tier_margin"] and c["cost"] <= bulk["cost"]]
            if better:
                top = max(better, key=lambda c: c["score"])
                add(f"cheap:{k}:{top['label']}", f"{name}: {top['label']} scores {top['score'] - bulk['score']:.1f} points above the cheap-tier pick "
                    f"({bulk['config']}) at the same cost or less. Switch the bulk pick?")
    for s in SLOTS:
        empty = [k for k, r in routing.items() if r[s] is None]
        if empty:
            add(f"empty:{s}:{','.join(empty)}", f"Nothing is eligible for the {s.replace('_', ' ')} pick on: "
                f"{'; '.join(data.indices[k]['name'] for k in empty)}. Leave it empty?")
    if previous:
        fresh = []
        old_total = previous.load("benchmark-catalog.json")["total"]
        old = {b["id"]: b for b in previous.load("benchmark-catalog.json")["benchmarks"]}
        categories = {c for b in data.meta["benchmarks_used"] for c in data.bench(b)["benchmark"]["categories"]}
        for b in data.load("benchmark-catalog.json")["benchmarks"]:
            if b["id"] in data.meta["benchmarks_used"] and b["id"] in old and any(old[b["id"]][k] != b[k] for k in ("name", "unit", "higherIsBetter")):
                add(f"redefined:{b['id']}:{b['name']}", f"{old[b['id']]['name']} is now {b['name']} under the same id. Its scores aren't comparable with the last run. Keep its weight?")
            elif len(old) == old_total and b["id"] not in old and set(b["categories"] or []) & categories and len(b["compared"]) >= ask["new_benchmark_share"] * len(data.models):
                fresh.append(b)
        if fresh:
            add("new:" + ",".join(b["id"] for b in fresh), "New benchmarks cover most compared models: "
                + "; ".join(f"{b['name']} ({len(b['compared'])} of {len(data.models)})" for b in fresh) + ". Give any of them weight in an index?")
    return [q for q in {q["key"]: q for q in out}.values() if q["key"] not in pol["settled_questions"]]
