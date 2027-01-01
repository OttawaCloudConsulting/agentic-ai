"""Turn one run's saved data into rankings, picks and profiles. Pure: reads files, returns values, no network."""
import statistics

from common import number, share_direct

SLOTS = ("critical", "standard", "routine", "fast", "fallback", "other_plan", "bulk")


def undominated(points):
    """Labels no other point beats on score and x together, cheapest or quickest first."""
    keep = [p for p in points if not any(
        q is not p and q["score"] >= p["score"] and q["x"] <= p["x"] and (q["score"] > p["score"] or q["x"] < p["x"])
        for q in points)]
    return [p["label"] for p in sorted(keep, key=lambda p: p["x"])]


def configs(data, key):
    """Every priced configuration on an index, with cost, time and direct coverage."""
    weights = data.all_indices[key]["weights"]
    times = {label: p["x"] for label, p in data.points(key, "time").items()}
    return [dict(p, cost=p["x"], time=times.get(label), direct=share_direct(data, weights, (p["model"], p["effort"])))
            for label, p in data.points(key, "cost").items()]


def slot(c):
    return None if c is None else {"config": c["label"], "score": c["score"], "cost": c["cost"], "time": c["time"], "direct": c["direct"]}


def route_index(data, key, tolerance=None, capped=None):
    """Picks for one task index. `tolerance` and `capped` override policy for the sensitivity table."""
    pol = data.policy
    tol = tolerance or pol["tolerance"]
    capped = capped or data.capped
    floor = pol["min_direct"]
    family = lambda c: data.family(c["model"])
    lab = lambda c: data.by_name[c["model"]]["lab"]
    everything = [c for c in configs(data, key) if data.by_name[c["model"]]["available"]]
    pts = [c for c in everything if not capped(c["model"], c["effort"])]
    ok = [c for c in pts if c["direct"] >= floor]
    out = {"name": data.indices[key]["name"], "reference": None, **{s: None for s in SLOTS},
           "fallback_est_alternative": None, "other_plan_est_alternative": None,
           "bulk_override": key in pol["bulk_overrides"], "near_miss": {}, "ineligible_low_direct": []}
    if not ok:
        return out
    best = lambda cs: max(cs, key=lambda c: (c["score"], -c["cost"])) if cs else None
    extra = [c for c in everything if c["direct"] >= floor and any(
        (e["index"], e["family"], e["effort"]) == (key, family(c), c["effort"]) for e in pol["critical_exceptions"])]
    ref = max(ok, key=lambda c: c["score"])
    within = lambda t: [c for c in ok if c["score"] >= ref["score"] - t]
    std = min(within(tol["standard"]), key=lambda c: c["cost"])
    routine = min(within(tol["routine"]), key=lambda c: c["cost"])
    timed = [c for c in within(tol["standard"]) if c["time"] is not None]
    # Fallback means a different family: an older version shares its successor's limits and weaknesses.
    rivals = {"fallback": [c for c in pts if family(c) != family(std)], "other_plan": [c for c in pts if lab(c) != lab(std)]}
    for name, cs in rivals.items():
        pick, top = best([c for c in cs if c["direct"] >= floor]), best(cs)
        out[name] = slot(pick)
        if top and top["direct"] < floor and (pick is None or top["score"] > pick["score"]):
            out[f"{name}_est_alternative"] = slot(top)
    override = pol["bulk_overrides"].get(key)
    if override:
        newest = {m["name"]: m["released"] for m in data.models}
        named = [c for c in pts if family(c) == override["family"] and c["effort"] == override["effort"] and c["direct"] >= override.get("min_direct", floor)]
        bulk = max(named, key=lambda c: newest[c["model"]]) if named else None
    else:
        bulk = best([c for c in ok if family(c) == pol["bulk_family"]])
    near = lambda t, pick: [c["label"] for c in ok if ref["score"] - t - pol["tolerance"]["near_miss"] <= c["score"] < ref["score"] - t
                            and c["cost"] < pick["cost"]]
    out.update(reference=slot(ref), critical=slot(max(ok + extra, key=lambda c: c["score"])), standard=slot(std), routine=slot(routine),
               fast=slot(min(timed, key=lambda c: c["time"]) if timed else None), bulk=slot(bulk),
               near_miss={str(tol["standard"]): near(tol["standard"], std), str(tol["routine"]): near(tol["routine"], routine)},
               ineligible_low_direct=sorted(c["label"] for c in pts if c["direct"] < floor and c["score"] >= ref["score"] - tol["routine"]))
    return out


def route(data):
    return {k: route_index(data, k) for k in data.indices}


def routing_text(routing):
    lines = []
    for r in routing.values():
        ref = r["reference"]
        lines.append(f"\n{r['name']}  (reference {ref['config']} {ref['score']})" if ref else f"\n{r['name']}  (nothing eligible)")
        for s in SLOTS:
            c = r[s]
            lines.append(f"  {s:<10} " + (f"{c['config']:<22} {c['score']:>6}  ${c['cost']}  {c['time']}s  direct {c['direct']:.0%}"
                                          + ("  est." if c["direct"] < 1 else "") if c else "-"))
        for s in ("fallback_est_alternative", "other_plan_est_alternative"):
            if r[s]:
                lines.append(f"  {s}: {r[s]['config']} {r[s]['score']} ${r[s]['cost']} direct {r[s]['direct']:.0%}")
        if r["bulk_override"]:
            lines.append("  (bulk: documented override)")
        if any(r["near_miss"].values()):
            lines.append(f"  near-miss ties: {r['near_miss']}")
        if r["ineligible_low_direct"]:
            lines.append(f"  not eligible (<50% direct): {r['ineligible_low_direct']}")
    return "\n".join(lines) + "\n"


def sensitivity(data):
    """Standard pick at other tolerances and under other effort caps, all with the coverage rule applied."""
    above = data.policy["above_cap"]
    caps = {"none": lambda m, e: False, "global": lambda m, e: e in above, "model": data.capped}
    out = {}
    for name, cap in caps.items():
        for t in (2, 3, 5, 8):
            picks = {k: route_index(data, k, {"standard": t, "routine": max(t, 5)}, cap)["standard"] for k in data.indices}
            out[f"{name}-tol{t}"] = {k: p and p["config"] for k, p in picks.items()}
    return out


def effort_check(data, models=None):
    """What xhigh and max add over high, per model and index, and how much of that is measured at both efforts."""
    rows = []
    for k, ix in data.indices.items():
        axes = {a: {(p["model"], p["effort"]): p for p in data.points(k, a).values()} for a in ("cost", "time", "tokens")}
        for m in models or [m["name"] for m in data.models]:
            high = axes["cost"].get((m, "high"))
            for e in data.policy["above_cap"]:
                up = axes["cost"].get((m, e))
                if not high or not up:
                    continue
                def times(axis):
                    a, b = axes[axis].get((m, "high")), axes[axis].get((m, e))
                    return b["x"] / a["x"] if a and b and a["x"] else None
                rows.append({"index": k, "model": m, "step": f"high->{e}", "high": high["score"], "up": up["score"],
                             "gain": round(up["score"] - high["score"], 2), "cost_x": times("cost"), "time_x": times("time"),
                             "tokens_x": times("tokens"), "direct_both": share_direct(data, ix["weights"], (m, "high"), (m, e))})
    return rows


def same_task(data):
    """The benchmark's own API cost for the same tasks, scaled to each plan by (subscription cost / API cost)."""
    sub, api = data.points("dev", "cost"), data.points("dev", "cost-api")
    share = {l: sub[l]["x"] / api[l]["x"] for l in sub if l in api and api[l]["x"]}
    out = {}
    for b in data.policy["same_task_benchmarks"]:
        points, unpriced = [], []
        for r in data.rows(b):
            label = f"{r['model']} {r['effort']}"
            if not r.get("costUsd") or "~" in (r.get("variantId") or ""):  # the plan price belongs to the normal setup
                continue
            if label not in share:
                unpriced.append(label)
                continue
            points.append({"label": label, "model": r["model"], "effort": r["effort"], "score": r["value"], "api": r["costUsd"],
                           "sub": r["costUsd"] * share[label]})
        front = lambda ps: undominated([dict(p, x=p["sub"]) for p in ps])
        labs = sorted({m["lab"] for m in data.models})
        out[b] = {"points": points, "unpriced": unpriced, "undominated": front(points),
                  "by_lab": {lab: front([p for p in points if data.by_name[p["model"]]["lab"] == lab]) for lab in labs}}
    return out


def same_task_effort(data):
    """Raw benchmark gain and API cost multiple for high to xhigh and max, from the benchmark's own runs."""
    rows = []
    for b in data.policy["same_task_benchmarks"]:
        at = {(r["model"], r["effort"]): r for r in data.rows(b) if "~" not in (r.get("variantId") or "")}
        for m in data.by_name:
            high = at.get((m, "high"))
            for e in ("xhigh", "max"):
                up = at.get((m, e))
                if high and up:
                    cost = up["costUsd"] / high["costUsd"] if up.get("costUsd") and high.get("costUsd") else None
                    rows.append({"benchmark": b, "model": m, "step": f"high->{e}", "high": high["value"],
                                 "gain": round(up["value"] - high["value"], 2), "cost_x": cost})
    return rows


def profile(data, uncapped=False):
    """Best measured value per model on each skill benchmark, ranked among models T3 Code offers. Ties share a rank."""
    out = {}
    for label, bid, role in data.policy["skills"]:
        rows = [r for r in data.rows(bid) if data.by_name[r["model"]]["available"]]
        best = {}
        for r in rows:
            m, v = r["model"], round(r["value"], 2)
            if (uncapped or not data.capped(m, r["effort"])) and (m not in best or r["value"] > best[m][2]):
                best[m] = (v, r["effort"], r["value"])
        within = {r["model"] for r in rows if not data.capped(r["model"], r["effort"])}
        values = [b[0] for b in best.values()]
        out[label] = {"bid": bid, "role": role, "vals": {m: {
            "value": v, "effort": e, "rank": 1 + sum(o > v for o in values), "tied": values.count(v) > 1,
            "measured_within_cap": m in within} for m, (v, e, _) in best.items()}}
    return out


def coverage(data):
    """Which efforts each compared model is measured at on each benchmark we use (‡ for a separate setup), and the direct share per index."""
    bench = {}
    for b in data.meta["benchmarks_used"]:
        bench[b] = {m: sorted(e for n, e in (l.rsplit(" ", 1) for l in data.measured(b)) if n == m) for m in data.by_name}
    index = {}
    for k, ix in data.all_indices.items():
        efforts = {(m, e) for b in ix["weights"] for (m, e) in data.direct_rows(b)}
        index[k] = {f"{m} {e}": share_direct(data, ix["weights"], (m, e)) for m, e in sorted(efforts)}
    return {"benchmarks": bench, "indices": index}


def summary(data):
    """Per index: every compared model's best score, or the reason it has none."""
    out = {}
    for k, ix in data.all_indices.items():
        ranks = {r["modelId"]: r for r in data.load("index", f"{k}-rank.json")["rows"]}
        scores = data.load("index", f"{k}-scores.json")["rows"]
        reasons = data.meta.get("not_ranked", {}).get(k, {})
        priced = {p["model"] for p in data.points(k, "cost").values()}
        models = {}
        for m in data.models:
            mine = [r for r in scores if r["modelId"] == m["id"]]
            missing = [b for b in ix["weights"] if not any(l.rsplit(" ", 1)[0] == m["name"] for l in data.measured(b))]
            if mine:
                top = max(mine, key=lambda r: r["score"])
                models[m["name"]] = {"score": top["score"], "effort": top["effort"], "field_rank": ranks.get(m["id"], {}).get("rank"),
                                     "direct": share_direct(data, ix["weights"], (m["name"], top["effort"])),
                                     "priced": m["name"] in priced, "missing": missing}
            else:
                models[m["name"]] = {"score": None, "reason": reasons.get(m["id"], "not ranked by Priors"), "missing": missing}
        out[k] = {"name": ix["name"], "models": models,
                  "top_field": [{"model": r["model"], "lab": r["lab"], "effort": r["effort"], "score": r["score"]}
                                for r in data.load("index", f"{k}-rank.json")["rows"][:10]]}
    return out


def dominance(data):
    out = {}
    for k in data.all_indices:
        for axis in ("cost", "time"):
            pts = [p for p in data.points(k, axis).values()]
            front = undominated(pts)
            out[f"{k}-{axis}"] = {"undominated": front, "never": sorted(set(data.by_name) - {p["model"] for p in pts if p["label"] in front}),
                                  "no_data": sorted(set(data.by_name) - {p["model"] for p in pts})}
    return out


def pairings(data, routing, prof):
    """Producer from the routing pick, partner from the best within-cap value on the skill it covers.
    Separate setups are left out: the price shown is for the normal configuration."""
    out = []
    for p in data.policy["pairings"]:
        bid = prof[p["skill"]]["bid"]
        at = {}
        best = {}
        for r in data.rows(bid):
            if "~" in r["variantId"]:
                continue
            at[f"{r['model']} {r['effort']}"] = r["value"]
            if not data.capped(r["model"], r["effort"]) and (r["model"] not in best or r["value"] > best[r["model"]]["value"]):
                best[r["model"]] = {"value": round(r["value"], 2), "effort": r["effort"]}
        cost = {label: q["x"] for label, q in data.points("dev", "cost").items()}
        for tier in p["tiers"]:
            producer = routing[p["index"]][tier]
            if not producer:
                continue
            name = next(n for n in data.by_name if producer["config"].startswith(n + " "))
            ranked = sorted(best.items(), key=lambda kv: -kv[1]["value"])
            rivals, seen = [], set()
            for m, v in ranked:
                model = data.by_name[m]
                if (not model["available"] or model["family"] in seen | {data.family(name)} or f"{m} {v['effort']}" not in cost
                        or (model["lab"] == data.by_name[name]["lab"] and not p.get("same_lab_ok"))):
                    continue
                seen.add(model["family"])
                rivals.append({"config": f"{m} {v['effort']}", "value": v["value"], "cost": cost[f"{m} {v['effort']}"]})
            value = at.get(producer["config"])
            out.append({"task": p["task"], "pattern": p["pattern"], "tier": tier, "skill": p["skill"], "why": p["why"],
                        "partner_first": p.get("partner_first", False), "producer": producer["config"], "producer_cost": producer["cost"],
                        "producer_value": round(value, 2) if number(value) else None, "partners": rivals[:p["partners"]]})
    return out


def analyse(data):
    routing, prof = route(data), profile(data)
    return {"routing": routing, "sensitivity": sensitivity(data), "effort-check": effort_check(data), "same-task": same_task(data),
            "same-task-effort": same_task_effort(data), "profile": prof, "profile-uncapped": profile(data, uncapped=True),
            "coverage": coverage(data), "summary": summary(data), "dominance": dominance(data), "pairings": pairings(data, routing, prof)}


def median(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None
