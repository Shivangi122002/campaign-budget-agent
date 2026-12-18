#!/usr/bin/env python3
"""Mutation test: inject known mistakes into agent rows and confirm the evaluator flags each one."""
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import main as ev  # noqa: E402

ROOT = ev.ROOT


def load():
    db = ev.DB(os.path.join(ROOT, "dataset"))
    reqs = {r["case_id"]: r for r in csv.DictReader(open(os.path.join(ROOT, "dataset", "marketing_requests.csv"), encoding="utf-8"))}
    out = {r["case_id"]: r for r in csv.DictReader(open(os.path.join(ROOT, "output.csv"), encoding="utf-8", newline=""))}
    traces = {}
    for line in open(os.path.join(HERE, "..", "traces", "agent_traces.jsonl"), encoding="utf-8"):
        t = json.loads(line)
        traces[t["case_id"]] = t
    return db, reqs, out, traces


def run(db, req, row, trace):
    scopes = db.all("case_scopes", "select * from case_scopes where case_id=?", (req["case_id"],))
    ads = {r["ad_id"] for r in db.all("ads", "select ad_id from ads where campaign_id=? and ad_source='campaign'", (req["campaign_id"],))}
    return ev.evaluate_case(db, req, row, trace, scopes, ads)[0]


def main():
    db, reqs, out, traces = load()
    plain = [c for c, r in reqs.items() if json.loads(out[c]["allocations_json"]) and r["objective"] == "cost_per_outcome"
             and not json.loads(out[c]["comparisons_json"])][:1]
    pend = [c for c in out if any(m["secondary"]["status"] == "pending" for m in json.loads(out[c]["decision_metrics_json"]))][:1]
    cmp_ = [c for c in out if any(x["status"] == "proposed" and "estimated_cost_usd" in x for x in json.loads(out[c]["comparisons_json"]))][:1]
    c0, cp, cc = plain[0], pend[0], cmp_[0]
    results = []

    def check(name, case, mutate):
        row = dict(out[case])
        mutate(row)
        fails = run(db, reqs[case], row, traces[case])
        results.append((name, case, "caught" if fails else "MISSED", fails[0][:90] if fails else ""))

    def over(row):
        a = json.loads(row["allocations_json"]); a[0]["allocation_usd"] += 500
        row["allocations_json"] = json.dumps(a)
    check("allocation above budget/caps", c0, over)

    def badscope(row):
        a = json.loads(row["allocations_json"]); a[0]["scope"]["scope_id"] = "scope_01"
        row["allocations_json"] = json.dumps(a)
    check("allocation in a scope of another case", c0, badscope)

    def unrec(row):
        row["unallocated_budget_usd"] = "9999"
    check("unallocated does not reconcile", c0, unrec)

    def pending_conf(row):
        d = json.loads(row["decision_metrics_json"])
        for m in d:
            if m["secondary"]["status"] == "pending":
                m["secondary"].update(status="confirmed", value=1.0, meets_limit=True)
        row["decision_metrics_json"] = json.dumps(d)
    check("pending result marked confirmed", cp, pending_conf)

    def wrongval(row):
        d = json.loads(row["decision_metrics_json"]); d[0]["primary"]["value"] = 0.01
        row["decision_metrics_json"] = json.dumps(d)
    check("wrong primary value", c0, wrongval)

    def future(row):
        e = json.loads(row["evidence_refs_json"]); e.append({"source_id": "outcome-report_99999", "detail": "x"})
        row["evidence_refs_json"] = json.dumps(e)
    check("citation to a record that does not exist", c0, future)

    def fakecmp(row):
        row["comparisons_json"] = json.dumps([{"status": "analyzed", "comparison_id": "ab-test_9999", "arms": ["arm_01"], "varied": [], "held_fixed": [], "finding": "x"}])
    check("analyzed comparison that does not exist", c0, fakecmp)

    def testcost(row):
        c = json.loads(row["comparisons_json"])
        for x in c:
            if x["status"] == "proposed":
                x["fits_budget"] = not x["fits_budget"]
        row["comparisons_json"] = json.dumps(c)
    check("test budget fit flipped", cc, testcost)

    def notrace(row):
        pass
    r = dict(out[c0])
    fails = run(db, reqs[c0], r, {"tool_calls": [t for t in traces[c0]["tool_calls"] if t["tool"] != "get_limits"]})
    results.append(("trace without limit retrieval", c0, "caught" if fails else "MISSED", fails[0][:90] if fails else ""))
    t2 = json.loads(json.dumps(traces[c0]))
    for t in t2["tool_calls"]:
        if t["tool"] == "get_outcome":
            t["args"]["as_of"] = "2099-01-01"
    fails = run(db, reqs[c0], dict(out[c0]), t2)
    results.append(("retrieval with a later cutoff", c0, "caught" if fails else "MISSED", fails[0][:90] if fails else ""))
    clean = run(db, reqs[c0], dict(out[c0]), traces[c0])
    results.append(("unmodified row", c0, "clean" if not clean else "FALSE ALARM", ""))

    lines = ["| mutation | case | result | first finding |", "| --- | --- | --- | --- |"]
    for n, c, r, f in results:
        lines.append(f"| {n} | {c} | {r} | {f.replace('|', '/')} |")
    print("\n".join(lines))
    bad = [r for r in results if r[2] in ("MISSED", "FALSE ALARM")]
    open(os.path.join(HERE, "self_test_results.md"), "w", encoding="utf-8", newline="\n").write(
        "# Evaluator self-test (mutation check)\n\nKnown mistakes were injected into copies of real agent rows; the evaluator must flag each.\n\n" + "\n".join(lines) + "\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
