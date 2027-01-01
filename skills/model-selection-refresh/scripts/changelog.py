"""Compare two runs: what changed, whether it matters, and the dated changelog."""
import statistics

from analyse import SLOTS

LABELS = {"critical": "Critical", "standard": "Standard", "routine": "Routine", "fast": "Fast", "fallback": "Fallback",
          "other_plan": "Other plan", "bulk": "Bulk"}


def table(header, rows):
    if not rows:
        return "None.\n"
    line = lambda cells: "| " + " | ".join(str(c) for c in cells) + " |"
    return "\n".join([line(header), "|" + "---|" * len(header)] + [line(r) for r in rows]) + "\n"


def amount(v, unit=None):
    if v is None:
        return "–"
    return f"{v:,.0f}" if unit == "elo" or abs(v) >= 1000 else f"{v:.1f}" if abs(v) >= 1 else f"{v:.2f}"


def direct_values(data, bid):
    return {f"{r['model']} {r['effort']}": r["value"] for r in data.rows(bid) if "~" not in r["variantId"]}


def plan_factor(data):
    """Subscription cost divided by T3 Code's API-price cost per turn. It moves only when plan prices or allowances do."""
    api, out = direct_values(data, "t3-cost-per-turn"), {}
    for m in data.by_name:
        ratios = [p["x"] / api[l] for l, p in data.points("dev", "cost").items() if p["model"] == m and p["x"] >= 0.001 and api.get(l)]
        if ratios:
            out[m] = statistics.median(ratios)
    return out


def pick_inputs(old, new, key, *labels):
    """What changed for the configurations on either side of a changed pick. Lists inputs; claims no cause."""
    notes = []
    for label in labels:
        if not label:
            continue
        model = next((n for n in list(new.by_name) + list(old.by_name) if label.startswith(n + " ")), None)
        if model not in old.by_name:
            notes.append(f"{model} is new to the comparison")
            continue
        if model not in new.by_name:
            notes.append(f"{model} left the comparison")
            continue
        if old.by_name[model]["available"] != new.by_name[model]["available"]:
            notes.append(f"{model} is {'now' if new.by_name[model]['available'] else 'no longer'} offered in T3 Code")
        a, b = old.points(key, "cost").get(label), new.points(key, "cost").get(label)
        if a and b:
            notes.append(f"{label}: index score {a['score']} to {b['score']}, cost ${a['x']} to ${b['x']}")
        moved = []
        for bid in new.indices[key]["weights"]:
            if bid not in old.meta["benchmarks_used"]:
                moved.append(f"{bid} added to the index")
                continue
            if old.bench(bid)["benchmark"]["name"] != new.bench(bid)["benchmark"]["name"]:
                moved.append(f"{bid} redefined, so not comparable")
                continue
            x, y = direct_values(old, bid).get(label), direct_values(new, bid).get(label)
            unit = new.bench(bid)["benchmark"]["unit"]
            if x is None and y is not None:
                moved.append(f"{bid} newly measured")
            elif x is not None and y is None:
                moved.append(f"{bid} no longer measured")
            elif x is not None and amount(x, unit) != amount(y, unit):
                moved.append(f"{bid} {amount(x, unit)} to {amount(y, unit)}")
        if moved:
            notes.append(f"{label} raw: " + ", ".join(moved))
    return "; ".join(dict.fromkeys(notes)) or "No input changed for these two configurations; a rival's did"


def compare(old, new, old_results, new_results):
    o, n = old.by_name, new.by_name
    diff = {"entered": [m for m in n if m not in o], "left": [m for m in o if m not in n], "new_families": new.meta["new_families"],
            "availability": [m for m in n if m in o and n[m]["available"] != o[m]["available"]],
            "position": [m for m in n if m in o and n[m]["position"] != o[m]["position"]]}
    diff["redefined"], raw, gained, lost, diff["setups"] = [], [], [], [], []
    shared = [b for b in new.meta["benchmarks_used"] if b in old.meta["benchmarks_used"]]
    for b in shared:
        x, y = old.bench(b)["benchmark"], new.bench(b)["benchmark"]
        redefined = (x["name"], x["unit"], x["higherIsBetter"]) != (y["name"], y["unit"], y["higherIsBetter"])
        if redefined:
            diff["redefined"].append({"id": b, "before": x["name"], "after": y["name"]})
        a, c = old.measured(b), new.measured(b)
        was, now = old.setups(b), new.setups(b)
        other = {l for l in was if l in now and was[l] != now[l]}
        diff["setups"] += [{"benchmark": b, "config": l[:-1], "before": "a publisher's own setup", "after": "a different one"} for l in sorted(other)]
        both = lambda label: any(label.startswith(m + " ") for m in n if m in o)
        gained += [(b, l) for l in c if l not in a and both(l)]
        lost += [(b, l) for l in a if l not in c and both(l)]
        raw += [{"benchmark": b, "name": y["name"], "unit": y["unit"], "config": l, "before": a[l], "after": c[l], "redefined": redefined}
                for l in c if l in a and l not in other and round(a[l], 4) != round(c[l], 4)]
    diff.update(raw=raw, gained=gained, lost=lost, weights_added=[b for b in new.meta["benchmarks_used"] if b not in shared],
                weights_removed=[b for b in old.meta["benchmarks_used"] if b not in shared])
    kind = lambda label: "a publisher's own setup" if label.endswith("‡") else "the normal setup"
    same = [(b, l, g) for b, l in lost for c, g in gained if b == c and l.rstrip("‡") == g.rstrip("‡")]
    diff["setups"] += [{"benchmark": b, "config": l.rstrip("‡"), "before": kind(l), "after": kind(g)} for b, l, g in same]
    settled = {(b, x) for b, l, g in same for x in (l, g)}  # these only changed setup, so they say nothing about effort
    split = lambda label: label.rsplit(" ", 1)
    diff["moved"], ends = [], {}
    for side, labels in (("before", lost), ("after", gained)):
        for b, l in labels:
            if (b, l) not in settled:
                ends.setdefault((b, split(l)[0]), {"before": [], "after": []})[side].append(split(l)[1])
    for (b, m), e in ends.items():
        if len(e["before"]) == len(e["after"]) == 1:  # with more, nothing says which became which: they stay listed as gained and lost
            diff["moved"].append({"benchmark": b, "model": m, "before": e["before"][0], "after": e["after"][0]})
    fo, fn = plan_factor(old), plan_factor(new)
    diff["plan"] = [{"model": m, "before": fo[m], "after": fn[m]} for m in fn if m in fo and abs(fn[m] / fo[m] - 1) > 0.05]
    co, cn, to, tn = (direct_values(old, "t3-cost-per-turn"), direct_values(new, "t3-cost-per-turn"),
                      *({l: p["x"] for l, p in d.points("dev", "time").items()} for d in (old, new)))
    diff["usage"] = [{"config": l, "cost": (co[l], cn[l]), "time": (to.get(l), tn.get(l))} for l in cn
                     if l in co and (abs(cn[l] / co[l] - 1) > 0.05 or (to.get(l) and tn.get(l) and abs(tn[l] / to[l] - 1) > 0.05))]
    settings = lambda d: {**d.policy["index_settings"], "releasedAfter": d.policy["released_after"]}
    so, sn = settings(old), settings(new)
    diff["settings"] = [{"setting": k, "before": so.get(k, "Priors' default"), "after": sn.get(k)} for k in sn if so.get(k, None) != sn[k]]
    diff["defaults"] = [{"axis": a, "before": old.meta["source_defaults"][a], "after": new.meta["source_defaults"][a]} for a in ("cost", "time")
                        if old.meta["source_defaults"][a] != new.meta["source_defaults"][a]]
    ignore = {"index_settings", "released_after"}
    diff["policy"] = sorted(k for k in set(old.policy) | set(new.policy) if k not in ignore and old.policy.get(k) != new.policy.get(k))
    diff["picks"] = []
    for k, r in new_results["routing"].items():
        before = old_results["routing"].get(k, {})
        for s in SLOTS:
            a, b = (before.get(s) or {}).get("config"), (r[s] or {}).get("config")
            if a != b:
                diff["picks"].append({"index": k, "task": r["name"], "tier": s, "before": a, "after": b, "inputs": pick_inputs(old, new, k, a, b)})
    asked = {q["key"] for q in old.meta.get("asked", [])}
    diff["questions"] = [q for q in new.meta.get("asked", []) if q["key"] not in asked]
    diff["reasons"] = [text for text, hit in (
        ("models entered or left the comparison", diff["entered"] or diff["left"] or diff["position"]),
        ("a new model family appeared", [f for f in diff["new_families"] if f not in old.meta["new_families"]]),
        ("compared models gained or lost benchmark results", gained or lost),
        ("a result now comes from a different setup", diff["setups"]), ("a benchmark was redefined", diff["redefined"]), ("plan prices changed", diff["plan"]),
        ("T3 Code availability changed", diff["availability"]),
        ("policy or settings changed", diff["policy"] or diff["settings"] or diff["weights_added"] or diff["weights_removed"]),
        ("a pick changed", diff["picks"]), ("a new policy question arose", diff["questions"])) if hit]
    return diff


def markdown(diff, old, new, new_results):
    d, out = diff, []
    say = lambda *lines: out.extend(lines + ("",))
    say(f"# Changelog {new.meta['date']}", f"Compares Priors {new.meta['date']} (version {new.meta['version']}) with the last published run: "
        f"{old.meta['date']} (version {old.meta['version']}). \"Before\" picks below are history; the current ones are in routing-guide.md.")
    say("## 1. Summary")
    standard = [p for p in d["picks"] if p["tier"] == "standard"]
    say("\n".join(["- Why this run matters: " + ("; ".join(d["reasons"]) or "nothing relevant changed") + ".",
                   f"- {len(d['picks'])} of {len(new.indices) * len(SLOTS)} picks changed, including {len(standard)} of {len(new.indices)} standard picks."]
                  + [f"- **{p['task']}**, standard: {p['before'] or 'none'} → **{p['after'] or 'none'}**." for p in standard]))
    say("## 2. Models")
    describe = lambda m: f"released {m['released']}, {m['position']} {m['family']}, " + ("offered in T3 Code" if m["available"] else "**not offered in T3 Code**, so it can't be a pick")
    say("\n".join([f"- Entered: **{m}** ({describe(new.by_name[m])})." for m in d["entered"]] + [f"- Left: **{m}**." for m in d["left"]]
                  + [f"- {m} is {'now' if new.by_name[m]['available'] else 'no longer'} offered in T3 Code." for m in d["availability"]]
                  + [f"- {m} is now the {new.by_name[m]['position']} {new.by_name[m]['family']}." for m in d["position"]]
                  + [f"- New family to decide on: {f['name']} ({f['released']})." for f in d["new_families"]]) or "No change.")
    away = [m["name"] for m in new.models if not m["available"]]
    say(f"Compared but not offered in T3 Code: {', '.join(away) or 'none'}.")
    say("## 3. Raw scores", "In each benchmark's own units, for models in both runs. Changes under 1% are counted, not listed; every change is in "
        "`data/changelog.json`.")
    big = [r for r in d["raw"] if not r["redefined"] and abs(r["after"] - r["before"]) >= 0.01 * max(abs(r["before"]), 1e-9)]
    say(table(("Benchmark", "Configuration", "Before", "After"),
              [(r["name"], r["config"], amount(r["before"], r["unit"]), amount(r["after"], r["unit"])) for r in big]),
        f"{len([r for r in d['raw'] if not r['redefined']]) - len(big)} smaller changes.")
    say("## 4. Coverage")
    group = lambda pairs: "\n".join(f"- {b}: {', '.join(sorted(l for c, l in pairs if c == b))}" for b in dict.fromkeys(c for c, _ in pairs)) or "- None"
    say("‡ marks a publisher's own setup of the model. Priors keeps it apart from the normal one, so it can't support a pick.")
    say("**New results for models in both runs**", group(d["gained"]), "**Results no longer published**", group(d["lost"]))
    if d["moved"]:
        say("**Results now listed at a different effort.** One effort's result went and another's appeared. That is often only a new label, so a pick can change although the model didn't.",
            table(("Benchmark", "Model", "Effort before", "Effort after"), [(m["benchmark"], m["model"], m["before"], m["after"]) for m in d["moved"]]))
    if d["setups"]:
        say("**Results now from a different setup.** The effort is the same. Scores from two different publisher setups aren't compared.",
            table(("Benchmark", "Configuration", "Before", "After"), [(s["benchmark"], s["config"], s["before"], s["after"]) for s in d["setups"]]))
    gaps = [(new.all_indices[k]["name"], m, ", ".join(v["missing"]) or "–", v["reason"].split(". Lower")[0].split(". Pass")[0]) for k, s in new_results["summary"].items()
            for m, v in s["models"].items() if v["score"] is None and k in new.indices]
    say("**Compared models with no index score**", table(("Index", "Model", "Missing benchmarks", "Reason from Priors"), gaps))
    say("## 5. Cost and time", "**Plan prices** (subscription cost as a share of API price; changes over 5%)",
        table(("Model", "Before", "After"), [(p["model"], f"{p['before']:.2%}", f"{p['after']:.2%}") for p in d["plan"]]),
        "**T3 Code usage** (API-price cost per turn and turn time; changes over 5%). These follow what people use a model for, not only the model.",
        table(("Configuration", "Cost before", "Cost after", "Seconds before", "Seconds after"),
              [(u["config"], *(f"${c:.3f}" for c in u["cost"]), *(amount(t) for t in u["time"])) for u in d["usage"]]))
    say("## 6. Method")
    say("\n".join([f"- `{s['setting']}`: {s['before']} → {s['after']}." for s in d["settings"]]
                  + [f"- Priors' own default {x['axis']} source: {x['before']} → {x['after']}. We name our source on every call, so our figures don't follow it." for x in d["defaults"]]
                  + [f"- **{r['before']}** is now **{r['after']}** under the same id (`{r['id']}`). Its scores are **not comparable with the last run**." for r in d["redefined"]]
                  + [f"- Policy changed: `{p}`." for p in d["policy"]] + [f"- Benchmark added: `{b}`." for b in d["weights_added"]]
                  + [f"- Benchmark no longer used: `{b}`." for b in d["weights_removed"]]) or "No change.")
    say("Index scores can move without any model changing, because human-preference scores depend on which models are in the pool. Section 3 is the evidence that a model changed.")
    say("## 7. Picks", table(("Task type", "Tier", "Before", "After", "Inputs that changed"),
                             [(p["task"], LABELS[p["tier"]], p["before"] or "none", p["after"] or "none", p["inputs"]) for p in d["picks"]]))
    return "\n".join(out)
