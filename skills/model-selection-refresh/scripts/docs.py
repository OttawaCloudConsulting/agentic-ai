"""Fill the document templates. Every table, pick and figure comes from the data; the templates hold only method and policy text."""
import os
import re

from analyse import SLOTS, median
from changelog import LABELS, amount, direct_values, plan_factor, table
from common import ASSETS, Stop

DOCS = ("README", "PROCESS", "model-comparison", "effort-and-cost", "routing-guide", "pairing-guide")


def cell(c, thin=()):
    """One pick: configuration, score, cost, time, and anything the reader should doubt."""
    if not c:
        return "None"
    doubts = ([f"est., {c['direct']:.0%} direct"] if c["direct"] < 1 else []) + (["thin cost data"] if c["config"] in thin else [])
    time = f"{c['time']:.0f} s" if c["time"] is not None else "no time"
    return f"**{c['config']}** {c['score']:.1f} (${c['cost']:.4f}, {time}{'; ' + '; '.join(doubts) if doubts else ''})"


def newest(data, family, effort):
    """'Opus 5.6 max' for the newest version of a family that T3 Code offers."""
    offered = [m for m in data.models if m["family"] == family and m["available"]]
    return f"{max(offered, key=lambda m: m['released'])['name']} {effort}" if offered else None


def blocks(data, res):
    """Every {{placeholder}} the templates may use."""
    pol, meta, routing, thin = data.policy, data.meta, res["routing"], data.meta["thin"]
    names = [m["name"] for m in data.models]
    offered = [m["name"] for m in data.models if m["available"]]
    b = {"date": meta["date"], "version": meta["version"], "published": meta["published"], "changelog": f"changelog-{meta['date'].replace('-', '')}.md",
         "released_after": pol["released_after"], "standard": pol["tolerance"]["standard"], "routine": pol["tolerance"]["routine"],
         "min_direct": f"{pol['min_direct']:.0%}", "capped": ", ".join(pol["capped"]), "thin_users": pol["thin_users"]}
    b["models"] = table(("Model", "Family", "Priors id", "Lab", "Released", "Version", "Offered in T3 Code"),
                        [(m["name"], m["family"], m["id"], m["lab"], m["released"], m["position"], "Yes" if m["available"] else "No, so never a pick") for m in data.models])
    votes = lambda i: "preference" in (data.bench(i)["benchmark"]["categories"] or [])
    def evidence(ix):
        part = sum(w for i, w in ix["weights"].items() if votes(i)) / sum(ix["weights"].values())
        return "Graded" if part == 0 else "Human votes" if part == 1 else f"{part:.0%} human votes, the rest graded"
    b["indices"] = table(("Index", "Benchmarks (weight)", "Evidence", "Strictness"), [
        (ix["name"], ", ".join(f"{data.bench(i)['benchmark']['name']} ({w})" for i, w in ix["weights"].items()), evidence(ix), ix["strictness"]) for ix in data.all_indices.values()])
    b["benchmarks"] = table(("Benchmark", "Unit", "Better", "Publisher", "What it measures"), [
        (x["name"], x["unit"], "higher" if x["higherIsBetter"] else "lower", x["url"], (x["description"] or "").replace("|", "/"))
        for x in (data.bench(i)["benchmark"] for i in meta["benchmarks_used"])])
    b["settings"] = table(("Setting", "Value"), [(f"`{k}`", f"`{v}`") for k, v in {**pol["index_settings"], "releasedAfter": pol["released_after"]}.items()])

    # Model comparison
    def scores(keys):
        rows = []
        for n in names:
            cells = []
            for k in keys:
                s = res["summary"][k]["models"][n]
                cells.append(f"{s['score']:.1f} {s['effort']}" + ("" if s["direct"] == 1 else f" (est., {s['direct']:.0%})") if s["score"] is not None else "not ranked")
            rows.append([n] + cells)
        return table(["Model"] + [data.all_indices[k]["name"] for k in keys], rows)
    keys = list(data.indices)
    b["domain_scores"], b["task_scores"] = scores(list(pol["domain_indices"])), scores(keys[:5]) + "\n" + scores(keys[5:])
    b["not_ranked"] = table(("Index", "Model", "Benchmarks with no direct result", "Raw results it does have"), [
        (data.all_indices[k]["name"], n, ", ".join(data.bench(i)["benchmark"]["name"] for i in s["missing"]) or "none",
         "; ".join(best_raw(data, i, n) for i in data.all_indices[k]["weights"] if i not in s["missing"]) or "none")
        for k in keys for n, s in res["summary"][k]["models"].items() if s["score"] is None])
    raw = []
    for i in meta["benchmarks_used"]:
        x = data.bench(i)["benchmark"]
        raw.append([x["name"]] + [best_raw(data, i, n, titled=False) for n in names])
    half = (len(names) + 1) // 2
    b["raw"] = "\n".join(table(["Benchmark"] + names[a:z], [[r[0]] + r[1 + a:1 + z] for r in raw]) for a, z in ((0, half), (half, len(names))))
    strengths = {n: ([], []) for n in offered}
    for skill, prof in res["profile-uncapped"].items():
        last = max(v["rank"] for v in prof["vals"].values())
        for n, v in prof["vals"].items():
            text = f"{skill} (#{v['rank']}, {v['effort']})"
            if v["rank"] <= 2:
                strengths[n][0].append(text)
            elif v["rank"] >= last - 1:
                strengths[n][1].append(text)
    b["strengths"] = table(("Model", "First or second on", "Last or second to last on"), [(n, "; ".join(g) or "–", "; ".join(w) or "–") for n, (g, w) in strengths.items()])
    b["preference"] = table(("Benchmark", "Model", "Effort", "Rating", "95% interval"), [
        (data.bench(i)["benchmark"]["name"], r["model"], r["effort"], amount(r["value"], "elo"), f"{r['ci'][0]:,.0f} to {r['ci'][1]:,.0f}")
        for i in meta["benchmarks_used"] if votes(i) and data.bench(i)["benchmark"]["unit"] == "elo" for r in data.rows(i) if r.get("ci")])
    b["harness"] = table(("Benchmark", "Model", "Effort", "Result"), [
        (data.bench(i)["benchmark"]["name"], r["model"], r["effort"], amount(r["value"], data.bench(i)["benchmark"]["unit"]))
        for i in meta["benchmarks_used"] for r in data.rows(i) if "~" in r["variantId"] and i != "aa-artificial-analysis-long-context-reasoning"])
    versions = []
    for family in dict.fromkeys(m["family"] for m in data.models):
        pair = sorted((m for m in data.models if m["family"] == family), key=lambda m: m["released"], reverse=True)
        if len(pair) < 2:
            versions.append(f"### {family}\n\n{pair[0]['name']} is the first version of its family, so there is nothing to compare it with.\n")
            continue
        new, old = pair[0]["name"], pair[1]["name"]
        rows = []
        for k in keys:
            a, z = res["summary"][k]["models"][old], res["summary"][k]["models"][new]
            show = lambda s: f"{s['score']:.1f} {s['effort']}" if s["score"] is not None else "not ranked"
            both = a["score"] is not None and z["score"] is not None
            rows.append((data.indices[k]["name"], show(a), show(z), f"{z['score'] - a['score']:+.1f}" if both else "–"))
        same = []
        for i in meta["benchmarks_used"]:
            v, x = direct_values(data, i), data.bench(i)["benchmark"]
            for e in ("high", "max"):
                p, q = v.get(f"{old} {e}"), v.get(f"{new} {e}")
                if p is not None and q is not None:
                    same.append((x["name"], e, amount(p, x["unit"]), amount(q, x["unit"]), "better" if (q > p) == x["higherIsBetter"] and q != p else "same" if q == p else "worse"))
        versions.append(f"### {family}: {new} against {old}\n\nBest index score at any effort:\n\n" + table(("Index", old, new, "Change"), rows)
                        + "\nRaw results at the same effort, high and max:\n\n" + table(("Benchmark", "Effort", old, new, f"{new} is"), same))
    b["versions"] = "\n".join(versions)
    ours = set(names)
    b["alternatives"] = table(("Index", "Models outside our comparison in Priors' top 10"), [
        (s["name"], "; ".join(f"{r['model']} {r['effort']} {r['score']:.1f} ({r['lab']})" for r in s["top_field"] if r["model"] not in ours) or "none")
        for s in res["summary"].values()])
    b["dominance"] = table(("Index", "Undominated on cost", "Undominated on time"), [
        (data.all_indices[k]["name"], ", ".join(res["dominance"][f"{k}-cost"]["undominated"]), ", ".join(res["dominance"][f"{k}-time"]["undominated"])) for k in data.all_indices])
    never = [n for n in names if all(n in d["never"] and n not in d["no_data"] for key, d in res["dominance"].items() if key.endswith("-cost"))]
    b["never_undominated"] = ", ".join(never) or "none"

    # Effort and cost
    api, users = direct_values(data, "t3-cost-per-turn"), {f"{r['model']} {r['effort']}": r.get("users") for r in data.rows("t3-cost-per-turn")}
    cost, secs = data.points("dev", "cost"), data.points("dev", "time")
    order = ["none", "minimal", "low", "medium", "high", "xhigh", "max", "persistent"]
    ranked = sorted(cost.values(), key=lambda p: (names.index(p["model"]), order.index(p["effort"]) if p["effort"] in order else 99))
    b["costs"] = table(("Configuration", "Subscription cost per turn", "API-price cost per turn", "Seconds per turn", "T3 Code users"), [
        (p["label"], f"${p['x']:.4f}", f"${api[p['label']]:.3f}" if p["label"] in api else "–", f"{secs[p['label']]['x']:.0f}" if p["label"] in secs else "–",
         f"{users[p['label']]:,}" + (" (thin)" if p["label"] in thin else "") if users.get(p["label"]) else "–") for p in ranked])
    b["plan_share"] = table(("Model", "Subscription cost as a share of API price"), [(m, f"{v:.2%}") for m, v in plan_factor(data).items()])
    b["not_priced"] = "; ".join(f"{m} ({', '.join(e)})" for m, e in meta["not_priced"].items()) if meta["not_priced"] else "none"
    gains = []
    for n in names:
        for step in ("high->xhigh", "high->max"):
            rows = [e for e in res["effort-check"] if e["model"] == n and e["step"] == step]
            full = [e for e in rows if e["direct_both"] >= 1]
            if rows:
                x = lambda key: f"{median([e[key] for e in rows]):.1f}x" if median([e[key] for e in rows]) else "–"
                gains.append((n, step.replace("->", " to "), "; ".join(f"{e['index']} {e['gain']:+.1f}" for e in full) or "none", x("cost_x"), x("time_x"), x("tokens_x")))
    b["effort_gains"] = table(("Model", "Step", "Index points gained where both efforts are fully measured", "Cost", "Time", "Tokens"), gains)
    b["effort_same_task"] = table(("Benchmark", "Model", "Step", "Score at high", "Gain", "API cost"), [
        (data.bench(e["benchmark"])["benchmark"]["name"], e["model"], e["step"].replace("->", " to "), amount(e["high"], data.bench(e["benchmark"])["benchmark"]["unit"]),
         f"{e['gain']:+.1f}", f"{e['cost_x']:.1f}x" if e["cost_x"] else "–") for e in res["same-task-effort"]])
    b["same_task"] = table(("Benchmark", "Undominated on score and same-task subscription cost"), [
        (data.bench(i)["benchmark"]["name"], "; ".join(f"{l} {amount(p['score'])} at ${p['sub']:.3f}" for l in s["undominated"] for p in s["points"] if p["label"] == l)
         or "no configuration has both a same-task cost and a plan share") for i, s in res["same-task"].items()])
    sens = res["sensitivity"]
    b["sensitivity"] = table(["Standard pick for"] + [f"{c}, {t} points" for c, ts in (("our caps", (2, 3, 5, 8)), ("all at high", (3,)), ("no caps", (3, 5))) for t in ts], [
        [data.indices[k]["name"]] + [sens[f"{c}-tol{t}"][k] or "none" for c, ts in (("model", (2, 3, 5, 8)), ("global", (3,)), ("none", (3, 5))) for t in ts] for k in keys])
    cheap = [n for n in names if data.family(n) == pol["bulk_family"]] + sorted({n for o in pol["bulk_overrides"].values() for n in names if data.family(n) == o["family"]})
    b["cheap_tier"] = table(["Configuration", "Cost per turn"] + [data.indices[k]["name"] for k in keys], [
        [p["label"], f"${p['x']:.4f}"] + [f"{q['score']:.1f}" if (q := data.points(k, "cost").get(p["label"])) else "–" for k in keys]
        for p in ranked if p["model"] in cheap and p["effort"] in ("low", "medium", "high", "max")])

    # Routing
    def full(k, s):
        r = routing[k]
        text = cell(r[s], thin)
        alternative = r.get(f"{s}_est_alternative")
        if alternative:
            text += f". Est. alternative: {alternative['config']} {alternative['score']:.1f} ({alternative['direct']:.0%} direct)"
        near = r["near_miss"].get(str(pol["tolerance"].get(s, "")), [])
        if near:
            text += f". Near-miss: {', '.join(near)}"
        if s == "bulk" and r["bulk_override"]:
            text += ". Override"
        return text
    b["routing"] = "\n".join(table(["Task type"] + [LABELS[s] for s in part], [[f"**{routing[k]['name']}**"] + [full(k, s) for s in part] for k in keys])
                             for part in (SLOTS[:4], SLOTS[4:]))
    b["reference"] = table(("Task type", "Reference", "Score"), [(r["name"], r["reference"]["config"], f"{r['reference']['score']:.1f}") if r["reference"] else (r["name"], "none", "–") for r in routing.values()])
    newest_gaps = []
    for k in keys:
        for m in data.models:
            s = res["summary"][k]["models"][m["name"]]
            why = None
            if m["position"] == "current" and s["score"] is None:
                why = "not ranked: no result on " + (", ".join(data.bench(i)["benchmark"]["name"] for i in s["missing"]) or "enough of the index")
            elif m["position"] == "current" and not s["priced"]:
                why = f"scores {s['score']:.1f} at {s['effort']}, but T3 Code has no cost for a specific effort"
            if why:
                newest_gaps.append((data.indices[k]["name"], m["name"], why))
    b["newest_gaps"] = table(("Task type", "Newest version", "Why it can't be picked"), newest_gaps)
    uses = {}
    for r in routing.values():
        for s in SLOTS:
            if r[s]:
                model = next(n for n in names if r[s]["config"].startswith(n + " "))
                uses.setdefault(model, {}).setdefault(r[s]["config"][len(model) + 1:], []).append(f"{r['name'].split(' (')[0]} ({LABELS[s].lower()})")
    def limit(m):
        if m["family"] in pol["capped"]:
            extra = [f"{e['effort']} for critical {data.indices[e['index']]['name'].lower()} only" for e in pol["critical_exceptions"] if e["family"] == m["family"]]
            return "high or below" + (f"; {extra[0]}" if extra else "") + ("" if m["version"] in pol["capped"][m["family"]] else " (provisional for this version)")
        return "any" if m["family"] in pol["uncapped"] else "any (no policy set yet)"
    b["roster"] = table(("Model", "Effort allowed", "Where it is picked"), [
        (m["name"], limit(m), "; ".join(f"**{e}**: {', '.join(w)}" for e, w in uses.get(m["name"], {}).items()) or "No slot") for m in data.models if m["available"]])
    b["judgement"] = table(("Task type", "Suggested", "Basis"), [
        (j["task"], ", or ".join(filter(None, (newest(data, f, e) for f, e in j["picks"]))), j["basis"]) for j in pol["judgement_picks"]] + [long_context(data)])
    sol = [n for n in offered if data.family(n) == "Sol"]
    fast = {q["label"]: q for q in data.points("build", "cost").values()}
    b["sol"] = f"Use **{sol[0]} medium** as a quick coding pass" + (f" (build {fast[f'{sol[0]} medium']['score']:.1f}, {data.points('build', 'time')[f'{sol[0]} medium']['x']:.0f} s)."
                                                                 if f"{sol[0]} medium" in fast else ".") if sol else "T3 Code offers no Sol model at the moment."
    b["agents_table"] = table(("Task type", "Critical", "Standard", "Routine", "Fallback", "Other plan", "Bulk"), [
        [r["name"]] + [r[s]["config"] if r[s] else "none" for s in ("critical", "standard", "routine", "fallback", "other_plan", "bulk")] for r in routing.values()])

    # Pairing
    def profile_table(prof):
        rows = []
        for label, p in prof.items():
            line = [label]
            for n in offered:
                v = p["vals"].get(n)
                mark = "" if not v or not data.capped(n, v["effort"]) else "*" if v["measured_within_cap"] else "†"
                line.append(f"{'=' if v['tied'] else '#'}{v['rank']} {amount(v['value'])} {v['effort']}{mark}" if v else "–")
            rows.append(line)
        return table(["Skill"] + offered, rows)
    b["profile"], b["profile_uncapped"], b["offered_count"] = profile_table(res["profile"]), profile_table(res["profile-uncapped"]), len(offered)
    rows = []
    for p in res["pairings"]:
        own = "not measured" if p["producer_value"] is None else amount(p["producer_value"])
        partners = " or ".join(f"**{q['config']}** ({amount(q['value'])})" for q in p["partners"]) or "none available"
        costs = " or ".join(f"${p['producer_cost'] + q['cost']:.4f}" for q in p["partners"]) or "–"
        rows.append((p["task"], LABELS[p["tier"]], p["pattern"], f"{p['producer']} ({own})", partners, p["skill"], p["why"], costs))
    b["pairings"] = table(("Task type", "Tier", "Pattern", "Producer (its value on the skill)", "Partner (its value)", "Skill covered", "What the partner does", "Cost, one turn each"), rows)
    open_questions = meta.get("asked", [])
    b["questions"] = "\n".join(f"- {q['text']}" for q in open_questions) or "None."
    return b


def best_raw(data, bid, name, titled=True):
    v, x = {l: s for l, s in direct_values(data, bid).items() if l.startswith(name + " ")}, data.bench(bid)["benchmark"]
    if not v:
        return "–"
    label = (max if x["higherIsBetter"] else min)(v, key=v.get)
    text = f"{amount(v[label], x['unit'])} {label[len(name) + 1:]}"
    return f"{x['name']} {text}" if titled else text


def long_context(data):
    """Best within-cap MLCR result, with AA-LCR beside it because the two disagree."""
    def top(bid):
        v = {l: s for l, s in direct_values(data, bid).items() for n in [l.rsplit(" ", 1)] if data.by_name[n[0]]["available"] and not data.capped(*n)}
        return max(v.items(), key=lambda kv: kv[1]) if v else None
    a, z = top("aa-mlcr-aa"), top("aa-artificial-analysis-long-context-reasoning")
    return ("Long-document reading", a[0] if a else "none measured",
            (f"Best within the caps on MLCR ({amount(a[1])}). " if a else "") + (f"AA-LCR puts {z[0]} first ({amount(z[1])}); the two benchmarks don't always agree" if z else ""))


def render(data, res, notes=None):
    """All six documents as {file name: text}. `notes` is optional extra explanation per document."""
    values, out = blocks(data, res), {}
    for doc in DOCS:
        with open(os.path.join(ASSETS, "templates", f"{doc}.md"), encoding="utf-8") as f:
            text = f.read()
        extra = (notes or {}).get(doc, "").strip()
        check_note(doc, extra, data, res)
        values["notes"] = f"## Notes on this run\n\n{extra}\n" if extra else ""
        unknown = set(re.findall(r"\{\{(\w+)\}\}", text)) - set(values)
        if unknown:
            raise Stop(f"{doc}.md uses unknown placeholders: {sorted(unknown)}")
        out[f"{doc}.md"] = re.sub(r"\{\{(\w+)\}\}", lambda m: str(values[m[1]]).rstrip("\n"), text).rstrip() + "\n"
        out[f"{doc}.md"] = re.sub(r"\n{3,}", "\n\n", out[f"{doc}.md"])
    return out


def facts(data, res):
    """Every figure we hold for each configuration, as the texts a note may use: scores, costs, seconds, shares, raw values."""
    out = {}
    def add(label, *values):
        for v in values:
            if v is not None:
                out.setdefault(label, set()).update({f"{v:.{d}f}" for d in range(5)} | {f"{v:,.0f}"})
    for k in data.all_indices:
        for r in data.load("index", f"{k}-scores.json")["rows"]:
            add(f"{r['model']} {r['effort']}", r["score"])
        for axis in ("cost", "time"):
            for l, p in data.points(k, axis).items():
                add(l, p["x"], p["score"])
        for l, v in res["coverage"]["indices"][k].items():
            add(l, v * 100)
    for i in data.meta["benchmarks_used"]:
        for l, v in direct_values(data, i).items():
            add(l, v)
    return out


def check_note(doc, text, data, res):
    """Stop on any decimal, dollar or percent figure in a note that isn't one of ours for a configuration named in the same sentence."""
    if not text:
        return
    known = facts(data, res)
    labels = sorted(known, key=len, reverse=True)
    for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
        named, rest = [], sentence
        for l in labels:
            if l in rest:
                named.append(l)
                rest = rest.replace(l, " ")
        for n in data.by_name:
            rest = rest.replace(n, " ")
        for raw in re.findall(r"\$?\d[\d,]*(?:\.\d+)?%?|\.\d+", rest):
            figure = raw.strip("$%")
            if (raw != figure or "." in figure or len(figure) > 2) and not any(figure in known[l] for l in named):
                raise Stop(f"note for {doc}: {raw!r} is not a figure we hold for {named or 'any configuration named'} in: {sentence.strip()}")
