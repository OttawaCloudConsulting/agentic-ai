"""Convert the 1 December 2026 study's saved files into the current data layout.

Used as the replay test's input and as the first baseline a changelog compares against.
Usage: python3 december.py <study folder> <output data folder>
"""
import glob
import os
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
from common import ASSETS, read, write  # noqa: E402

ROSTER = [  # name, id, family, lab, released
    ("Fable 5.2", "claude-fable-5.2", "Fable", "Anthropic", "2026-11-09"), ("Opus 5.5", "claude-opus-5.5", "Opus", "Anthropic", "2026-09-22"),
    ("Sonnet 5.5", "claude-sonnet-5.5", "Sonnet", "Anthropic", "2026-09-28"), ("Haiku 5.5", "claude-haiku-5.5", "Haiku", "Anthropic", "2026-10-07"),
    ("GPT-6.2 Astra", "gpt-6.2-astra", "Astra", "OpenAI", "2026-11-17"), ("GPT-6.2 Sol", "gpt-6.2-sol", "Sol", "OpenAI", "2026-11-17"),
    ("Gemini 4 Neon", "gemini-4-neon", "Neon", "Google", "2026-11-18")]
DROPPED = [
    ("GPT-6.1 Terra", "gpt-6.1-terra", "Terra", "OpenAI", "2026-10-26"), ("GPT-6 Luna", "gpt-6-luna", "Luna", "OpenAI", "2026-09-22"),
    ("Gemini 4 Carbon", "gemini-4-carbon", "Carbon", "Google", "2026-10-28"),
    ("Gemini 4 Hydrogen", "gemini-4-hydrogen", "Hydrogen", "Google", "2026-11-12")]


DROPPED_FAMILIES = {m[2] for m in DROPPED}  # compared until December, then dropped: never a pick


def convert(study, out, with_dropped=False):
    src = os.path.join(study, "data")
    os.makedirs(os.path.join(out, "index"), exist_ok=True)
    policy, used = read(os.path.join(ASSETS, "policy.json")), []
    policy["task_indices"]["build"]["weights"] = {"aa-frontiercode-2-0": 40, "aa-terminalbench-v4-1": 30, "vals-vibe-code-v1-1": 15, "vals-code-migration-v1.1": 15}
    policy["task_indices"]["agentic"]["weights"] = {"aa-automationbench-aa": 40, "arena-agent": 30, "arena-agent-steerability": 15, "arena-agent-tool-hallucination": 15}
    policy["same_task_benchmarks"] = ["vals-vibe-code-v1-1" if b == "vals-vibe-code-v1-1-1" else b for b in policy["same_task_benchmarks"]]
    policy["skills"].append(["Tool-hallucination avoidance", "arena-agent-tool-hallucination", "agent"])
    for path in sorted(glob.glob(os.path.join(src, "iter07-bench-*.json")) + glob.glob(os.path.join(src, "iter02-bench-*.json"))
                       + [os.path.join(src, "iter03-bench-t3-cost-per-turn.json")]):
        d = read(path)
        if "benchmark" in d:
            write(os.path.join(out, "benchmarks", d["benchmark"]["id"] + ".json"), d)
            used.append(d["benchmark"]["id"])
    for keys, prefix in ((policy["domain_indices"], "iter01"), (policy["task_indices"], "iter02")):
        for k in keys:
            for name, old in (("rank", f"{prefix}-rank-{k}"), ("scores", f"{prefix}-rank-{k}"), ("cost", f"{prefix}-pareto-{k}-cost"),
                              ("time", f"{prefix}-pareto-{k}-time"), ("cost-api", f"{prefix}-pareto-{k}-cost-api"), ("tokens", f"iter04-pareto-{k}-tokens")):
                if os.path.exists(os.path.join(src, old + ".json")):
                    shutil.copy(os.path.join(src, old + ".json"), os.path.join(out, "index", f"{k}-{name}.json"))
    shutil.copy(os.path.join(src, "iter05-benchmark-catalog.json"), os.path.join(out, "benchmark-catalog.json"))
    policy["released_after"] = "2026-06-01"
    policy["index_settings"].pop("excludeModels")
    skills = {b for _, b, _ in policy["skills"]} | set(policy["extra_benchmarks"])
    weighted = {b for ix in {**policy["domain_indices"], **policy["task_indices"]}.values() for b in ix["weights"]}
    write(os.path.join(out, "policy.json"), policy)
    write(os.path.join(out, "families.json"), read(os.path.join(ASSETS, "families.json")))
    models = [{"name": n, "id": i, "family": f, "lab": lab, "released": r, "position": "current", "available": f not in DROPPED_FAMILIES, "version": i.split("-")[1] if i.startswith("g") else i.split("-")[2]}
              for n, i, f, lab, r in ROSTER + (DROPPED if with_dropped else [])]
    write(os.path.join(out, "t3-catalog.json"), {"models": []})
    write(os.path.join(out, "meta.json"), {
        "date": "2026-12-01", "version": "1 December 2026 study", "published": "2026-12-01", "models": models, "new_families": [],
        "benchmarks_used": sorted((skills | weighted) & set(used)), "not_ranked": {}, "not_priced": [], "source_defaults": {"cost": "t3-code", "time": "t3-code"},
        "questions": [], "thin": []})


if __name__ == "__main__":
    convert(*sys.argv[1:3], with_dropped=True)
