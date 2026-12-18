#!/usr/bin/env python3
"""Development check: run the agent on the 37 sample requests and compare with the worked plans.

The sample plans are used ONLY to check this agent; nothing from sample_output.csv is read by the agent.
"""
import csv
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


def key_alloc(cell):
    return sorted((x["ad_variant_id"], x["scope"]["scope_id"], x["allocation_usd"]) for x in json.loads(cell))


def main():
    tmp = tempfile.mkdtemp()
    out = os.path.join(tmp, "s.csv")
    subprocess.check_call([sys.executable, os.path.join(ROOT, "code", "main.py"), "--requests", os.path.join(ROOT, "dataset", "sample_marketing_requests.csv"),
                           "--out", out, "--traces", os.path.join(tmp, "t.jsonl"), "--usage", os.path.join(tmp, "u.md")], stdout=subprocess.DEVNULL)
    mine = {r["case_id"]: r for r in csv.DictReader(open(out, encoding="utf-8"))}
    ref = {r["case_id"]: r for r in csv.DictReader(open(os.path.join(ROOT, "dataset", "sample_output.csv"), encoding="utf-8"))}
    ok_alloc = ok_un = 0
    diffs = []
    for c, r in ref.items():
        ok_alloc += key_alloc(r["allocations_json"]) == key_alloc(mine[c]["allocations_json"])
        ok_un += float(r["unallocated_budget_usd"]) == float(mine[c]["unallocated_budget_usd"])
        R = {(x["ad_variant_id"], x["scope"]["scope_id"]): x for x in json.loads(r["decision_metrics_json"])}
        M = {(x["ad_variant_id"], x["scope"]["scope_id"]): x for x in json.loads(mine[c]["decision_metrics_json"])}
        for k, x in R.items():
            y = M.get(k)
            if y is None:
                diffs.append((c, k, "missing"))
                continue
            for part in ("primary", "secondary"):
                for f in ("value", "status", "meets_limit"):
                    if f in x[part] and x[part][f] != y[part].get(f):
                        diffs.append((c, k, part, f, x[part][f], y[part].get(f)))
    n = len(ref)
    print(f"allocations identical: {ok_alloc}/{n}; unallocated identical: {ok_un}/{n}; metric field differences: {len(diffs)}")
    open(os.path.join(HERE, "sample_check_results.md"), "w", encoding="utf-8", newline="\n").write(
        f"# Development check against the 37 worked samples\n\n- Allocations identical to the worked plans: {ok_alloc}/{n}\n- Unallocated budget identical: {ok_un}/{n}\n"
        f"- Differences in primary/secondary value, status or meets_limit for rows the worked plans list: {len(diffs)}\n\n"
        "The agent never reads `sample_output.csv`; it is used only here, to check the implementation.\n")
    return 0 if ok_alloc == n and not diffs else 1


if __name__ == "__main__":
    sys.exit(main())
