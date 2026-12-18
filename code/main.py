#!/usr/bin/env python3
"""Run the campaign budget agent on every request and write output.csv.

Usage:  python3 code/main.py [--dataset DIR] [--out FILE] [--limit N]
"""
import argparse
import csv
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from agent.planner import COLUMNS, plan_case, to_row  # noqa: E402
from agent.tools import Data  # noqa: E402


def main():
    root = os.path.dirname(HERE)
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=os.path.join(root, "dataset"))
    ap.add_argument("--requests", default=None)
    ap.add_argument("--out", default=os.path.join(root, "output.csv"))
    ap.add_argument("--traces", default=os.path.join(HERE, "traces", "agent_traces.jsonl"))
    ap.add_argument("--usage", default=os.path.join(HERE, "evaluation", "usage_report.md"))
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args()
    req_path = a.requests or os.path.join(a.dataset, "marketing_requests.csv")
    reqs = list(csv.DictReader(open(req_path, encoding="utf-8")))
    if a.limit:
        reqs = reqs[: a.limit]
    data = Data(a.dataset)
    os.makedirs(os.path.dirname(a.traces), exist_ok=True)
    t0 = time.time()
    n_calls = 0
    with open(a.out, "w", encoding="utf-8", newline="") as f, open(a.traces, "w", encoding="utf-8", newline="\n") as tf:
        w = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        for r in reqs:
            out, trace = plan_case(data, r)
            w.writerow(to_row(out))
            n_calls += len(trace.calls)
            tf.write(json.dumps({"case_id": r["case_id"], "as_of": r["as_of"], "tool_calls": trace.calls}, ensure_ascii=False, separators=(",", ":")) + "\n")
    dt = time.time() - t0
    write_usage(a.usage, len(reqs), n_calls, dt)
    print(f"wrote {len(reqs)} rows to {a.out} ({n_calls} tool calls, {dt:.1f}s)")


def write_usage(path, n_req, n_calls, secs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"""# Token usage and cost report

Run: full dataset, {n_req} requests, produced by `python3 code/main.py`.

This agent is fully deterministic. It does not call any language model, so the run made no model calls and used no tokens.

| Model provider | Model | Model calls | Input tokens | Output tokens | Total tokens | Estimated cost (USD) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| none | none (rule-based planner) | 0 | 0 | 0 | 0 | 0.00 |

| Overall | Value |
| --- | ---: |
| Total tokens | 0 |
| Average tokens per request | 0 |
| Estimated total cost (USD) | 0.00 |
| Estimated cost per request (USD) | 0.00 |

Non-model work for reference: {n_calls} local database tool calls ({n_calls / max(n_req, 1):.1f} per request), {secs:.1f} s wall time.
""")


if __name__ == "__main__":
    main()
