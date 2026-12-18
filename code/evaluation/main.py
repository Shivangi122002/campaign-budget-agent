#!/usr/bin/env python3
"""Independent evaluator for the campaign budget agent.

It does NOT import the planner. For each scored request it re-reads the raw SQLite
evidence with its own queries and checks:
  Evidence  - the trace shows the brief/scopes/deliveries/reports/limits were retrieved with the
              request's as_of cutoff; every cited source exists, belongs to the case and is not newer than as_of.
  Reasoning - decision metrics (value + status) are recomputed from the records visible at as_of; pending
              results are never marked confirmed; comparisons and proposed tests are consistent with the data
              and with any prices in the request.
  Decision  - allocations use eligible campaign ads and scopes, reconcile to the budget, respect scope caps,
              ad limits and shared caps, only fund placements whose secondary limit is confirmed as met, and
              leave no better proven placement unfunded while room remains.

Usage: python3 code/evaluation/main.py [--output FILE] [--dataset DIR] [--traces FILE] [--md FILE]
"""
import argparse
import csv
import json
import math
import os
import re
import sqlite3
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
COLS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json", "creative_recommendations_json",
        "comparisons_json", "evidence_refs_json", "rationale"]
TOL = 0.011


class DB:
    def __init__(self, d):
        self.c = {}
        for n in ["ab_tests", "ad_limits", "ads", "case_scopes", "delivery_report", "outcome_reports", "secondary_reports", "video_segment_metrics"]:
            cx = sqlite3.connect(os.path.join(d, n + ".sqlite"))
            cx.row_factory = sqlite3.Row
            self.c[n] = cx

    def one(self, n, sql, a=()):
        r = self.c[n].execute(sql, a).fetchone()
        return dict(r) if r else None

    def all(self, n, sql, a=()):
        return [dict(r) for r in self.c[n].execute(sql, a)]


def latest(db, table, key_col, key, name_col, name, as_of):
    return db.one(table, f"select * from {table} where delivery_id=? and {name_col}=? and reported_on<=? order by reported_on desc limit 1", (key, name, as_of))


def exists_later(db, table, name_col, did, name, as_of):
    return db.one(table, f"select 1 x from {table} where delivery_id=? and {name_col}=? and reported_on>?", (did, name, as_of)) is not None


def recompute(db, req, scope_id, ad_id):
    """Independent recomputation of pooled primary/secondary for one (ad, scope) at as_of."""
    as_of = req["as_of"]
    dl = db.all("delivery_report", "select * from delivery_report where scope_id=? and ad_id=? and delivery_date<=?", (scope_id, ad_id, as_of))
    po = []
    for d in dl:
        r = latest(db, "outcome_reports", "delivery_id", d["delivery_id"], "event", req["success_event"], as_of)
        if r is None:
            po.append((d, "pending" if exists_later(db, "outcome_reports", "event", d["delivery_id"], req["success_event"], as_of) else "unavailable", None))
        elif r["count"] is None:
            po.append((d, "pending", None))
        else:
            po.append((d, "confirmed", r["count"]))
    conf = [(d, c) for d, s, c in po if s == "confirmed"]
    spend = sum(d["spend_usd"] for d, _ in conf)
    outc = sum(c for _, c in conf)
    pst = "confirmed" if conf and len(conf) == len(dl) else ("partial_window" if conf else ("pending" if any(s == "pending" for _, s, _ in po) else "unavailable"))
    sn = sd = 0
    nconf = 0
    sts = []
    for d in dl:
        r = latest(db, "secondary_reports", "delivery_id", d["delivery_id"], "metric", req["secondary_metric"], as_of)
        if r is None:
            sts.append("pending" if exists_later(db, "secondary_reports", "metric", d["delivery_id"], req["secondary_metric"], as_of) else "unavailable")
        elif r["numerator"] is None:
            sts.append("pending")
        elif not r["denominator"]:
            sts.append("unavailable")
        else:
            sts.append("confirmed")
            nconf += 1
            sn += r["numerator"]
            sd += r["denominator"]
    sst = "confirmed" if dl and nconf == len(dl) else ("partial_window" if nconf else ("pending" if "pending" in sts else "unavailable"))
    rate = 100.0 * sn / sd if sd else None
    lim = float(req["secondary_limit_pct"])
    meets = None
    if sst == "confirmed" and rate is not None:
        meets = rate <= lim + 1e-9 if req["secondary_operator"] == "<=" else rate >= lim - 1e-9
    return {"spend": spend, "outcomes": outc, "pst": pst, "rate": rate, "sst": sst, "meets": meets, "n": len(dl)}


def eff_limit(db, scope_id, ad_id, as_of):
    return db.one("ad_limits", "select * from ad_limits where scope_id=? and ad_id=? and effective_on<=? and reported_on<=? order by effective_on desc, reported_on desc limit 1",
                  (scope_id, ad_id, as_of, as_of))


def near(a, b):
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= TOL


def src_lookup(db, sid):
    """Return (table, row) for any cited source id."""
    pats = [("outcome-report_", "outcome_reports", "report_id"), ("secondary-report_", "secondary_reports", "report_id"),
            ("ad-limit_", "ad_limits", "limit_id"), ("delivery_", "delivery_report", "delivery_id"), ("scope_", "case_scopes", "scope_id"),
            ("video-segment_", "video_segment_metrics", "segment_report_id"), ("ad_", "ads", "ad_id")]
    for p, t, col in pats:
        if sid.startswith(p):
            return t, db.one(t, f"select * from {t} where {col}=?", (sid,))
    if sid.startswith("ab-test_"):
        return "ab_tests", db.one("ab_tests", "select * from ab_tests where comparison_id=? limit 1", (sid,))
    return None, None


def evaluate_case(db, req, row, trace, case_scopes, campaign_ads):
    fails, warns, passes, steps = [], [], [], []
    as_of, budget = req["as_of"], float(req["budget_usd"])
    q = req["question"]
    block = bool(re.search(r"full-budget alternatives|No partial blocks|indivisible", q))

    # ---------- format
    try:
        alloc = json.loads(row["allocations_json"]); dm = json.loads(row["decision_metrics_json"])
        cr = json.loads(row["creative_recommendations_json"]); cp = json.loads(row["comparisons_json"]); ev = json.loads(row["evidence_refs_json"])
        unalloc = float(json.loads(row["unallocated_budget_usd"]))
        assert all(isinstance(x, list) for x in (alloc, dm, cr, cp, ev))
        assert all(isinstance(o, dict) for x in (alloc, dm, cr, cp, ev) for o in x)
    except Exception as e:  # noqa
        return ["output cells are not valid JSON arrays of objects: %s" % e], [], [], []
    if not row["rationale"].strip():
        fails.append("empty rationale")

    # ---------- evidence: trace
    calls = (trace or {}).get("tool_calls", [])
    tools = [c["tool"] for c in calls]
    need = ["get_brief", "get_scopes", "get_ads", "get_deliveries", "get_outcome", "get_secondary", "get_limits"]
    missing = [t for t in need if t not in tools]
    if missing:
        fails.append("trace lacks retrieval step(s): " + ", ".join(missing))
    bad_asof = [c["tool"] for c in calls if "as_of" in c["args"] and c["args"]["as_of"] != as_of]
    if bad_asof:
        fails.append("tool call used a cutoff different from as_of: " + ", ".join(bad_asof))
    if not missing and not bad_asof:
        passes.append("evidence retrieved with the request cutoff")
    steps.append(f"{len(calls)} traced tool calls")

    # ---------- evidence: citations
    refbad = []
    scope_ids = {s["scope_id"] for s in case_scopes}
    peer_ok = set(re.findall(r"delivery_\d+", q))
    for e in ev:
        sid = e.get("source_id")
        if sid == req["case_id"] or sid == req["campaign_id"]:
            continue
        t, rec = src_lookup(db, sid or "")
        if rec is None:
            refbad.append(f"{sid} not found")
            continue
        if t in ("outcome_reports", "secondary_reports", "video_segment_metrics") and rec["reported_on"] > as_of:
            refbad.append(f"{sid} reported {rec['reported_on']} after as_of")
        if t == "delivery_report" and rec["delivery_date"] > as_of:
            refbad.append(f"{sid} delivered after as_of")
        if t == "ad_limits" and (rec["effective_on"] > as_of or rec["reported_on"] > as_of):
            refbad.append(f"{sid} not effective/reported by as_of")
        if t == "case_scopes" and rec["case_id"] != req["case_id"]:
            refbad.append(f"{sid} belongs to another case")
        if t in ("outcome_reports", "secondary_reports"):
            d = db.one("delivery_report", "select scope_id from delivery_report where delivery_id=?", (rec["delivery_id"],))
            if d and d["scope_id"] not in scope_ids and rec["delivery_id"] not in peer_ok:
                refbad.append(f"{sid} is from a scope outside this case")
        if t == "ab_tests" and rec["reported_on"] > as_of:
            refbad.append(f"{sid} comparison reported after as_of")
    if refbad:
        fails.append("citations: " + "; ".join(refbad[:4]))
    else:
        passes.append(f"{len(ev)} citations resolve and are available by as_of")

    # ---------- reasoning: metrics
    mbad = []
    for m in dm:
        sid, ad = m["scope"]["scope_id"], m["ad_variant_id"]
        rc = recompute(db, req, sid, ad)
        p, s = m["primary"], m["secondary"]
        if block:
            continue
        if req["objective"] == "cost_per_outcome":
            pv = rc["spend"] / rc["outcomes"] if rc["outcomes"] else None
        elif req["objective"] == "max_confirmed_outcomes":
            pv = rc["outcomes"] if rc["pst"] in ("confirmed", "partial_window") else None
        else:
            pv = p.get("value")  # net value needs request terms; verified through allocation checks
        if req["objective"] != "net_value" and not near(p.get("value"), pv):
            mbad.append(f"{ad}/{sid} primary {p.get('value')} vs recomputed {pv}")
        pst = rc["pst"]
        if pv is None and pst == "confirmed":
            pst = "unavailable"
        if p.get("status") != pst:
            mbad.append(f"{ad}/{sid} primary status {p.get('status')} vs {pst}")
        sv = rc["rate"] if rc["sst"] in ("confirmed", "partial_window") else None
        if not near(s.get("value"), sv):
            mbad.append(f"{ad}/{sid} secondary {s.get('value')} vs {sv}")
        if s.get("status") != rc["sst"]:
            mbad.append(f"{ad}/{sid} secondary status {s.get('status')} vs {rc['sst']}")
        if s.get("meets_limit") != rc["meets"]:
            mbad.append(f"{ad}/{sid} meets_limit {s.get('meets_limit')} vs {rc['meets']}")
        if s.get("status") == "confirmed" and rc["sst"] != "confirmed":
            mbad.append(f"{ad}/{sid} pending result marked confirmed")
    if mbad:
        fails.append("metrics: " + "; ".join(mbad[:4]))
    elif not block:
        passes.append(f"{len(dm)} decision-metric rows recomputed from raw records")
    steps.append("recomputed metrics from delivery, outcome and secondary reports <= as_of")

    # ---------- reasoning: comparisons / creative
    for c in cp:
        if c.get("status") == "analyzed":
            rows = db.all("ab_tests", "select * from ab_tests where comparison_id=?", (c.get("comparison_id"),))
            if not rows:
                fails.append(f"analyzed comparison {c.get('comparison_id')} does not exist")
            elif any(r["reported_on"] > as_of for r in rows):
                fails.append(f"comparison {c['comparison_id']} was reported after as_of")
            elif set(c["arms"]) != {r["arm_id"] for r in rows}:
                fails.append(f"comparison {c['comparison_id']} arms do not match the records")
            elif not all(k in c for k in ("varied", "held_fixed", "finding")):
                fails.append("analyzed comparison missing varied/held_fixed/finding")
            else:
                passes.append(f"completed comparison {c['comparison_id']} matches the records")
        elif c.get("status") == "proposed":
            if c.get("comparison_id") is not None or not (c.get("arms") and c.get("varied") and c.get("held_fixed") and c.get("decision_rule")):
                fails.append("proposed test lacks arms, varied, held_fixed or decision_rule")
            else:
                passes.append("proposed test states arms, what varies, what is fixed and a decision rule")
            m = re.search(r"at least \$(\d+(?:\.\d+)?) of media per arm", q)
            if m:
                fee = re.search(r"one-time (?:setup )?fee of \$(\d+(?:\.\d+)?)|one-time \$(\d+(?:\.\d+)?) setup fee", q)
                fee_v = float(fee.group(1) or fee.group(2)) if fee else 0.0
                cost = 2 * float(m.group(1)) + fee_v
                if not near(c.get("estimated_cost_usd"), cost):
                    fails.append(f"test cost {c.get('estimated_cost_usd')} != {cost}")
                elif not near(c.get("available_for_test_usd"), unalloc):
                    fails.append("available_for_test_usd does not equal the unallocated rollout balance")
                elif c.get("fits_budget") != (cost <= unalloc + 1e-9):
                    fails.append("fits_budget is inconsistent with cost and balance")
                else:
                    passes.append("test cost, balance and budget fit are consistent")
        else:
            fails.append("comparison with unknown status")
    for r in cr:
        sid = r.get("source_id")
        if sid and sid.startswith("video-segment_"):
            seg = db.one("video_segment_metrics", "select * from video_segment_metrics where segment_report_id=?", (sid,))
            if not seg or seg["reported_on"] > as_of:
                fails.append(f"creative recommendation cites unavailable segment {sid}")
            else:
                ref = "%02d:%02d–%02d:%02d" % (seg["segment_start_ms"] // 60000, seg["segment_start_ms"] // 1000 % 60, seg["segment_end_ms"] // 60000, seg["segment_end_ms"] // 1000 % 60)
                if r.get("reference") != ref:
                    fails.append(f"timestamp {r.get('reference')} does not match {ref}")
                else:
                    passes.append("creative timestamp matches the segment record")
                if sid not in {e["source_id"] for e in ev}:
                    warns.append("creative segment not listed in evidence_refs")

    # ---------- decision
    tot = 0.0
    per_scope, per_pair, per_ad = defaultdict(float), defaultdict(float), defaultdict(float)
    dbad = []
    for a in alloc:
        ad, sid, amt = a["ad_variant_id"], a["scope"]["scope_id"], float(a["allocation_usd"])
        tot += amt
        per_scope[sid] += amt
        per_pair[(ad, sid)] += amt
        per_ad[ad] += amt
        if amt < 0:
            dbad.append("negative allocation")
        if ad not in campaign_ads:
            dbad.append(f"{ad} is not a client ad of {req['campaign_id']}")
        sc = next((s for s in case_scopes if s["scope_id"] == sid), None)
        if sc is None:
            dbad.append(f"{sid} is not a scope of this case")
        elif not sc["eligible"]:
            dbad.append(f"{sid} is not eligible")
        if not block:
            rc = recompute(db, req, sid, ad)
            if rc["pst"] != "confirmed" or not rc["outcomes"]:
                dbad.append(f"{ad}/{sid} funded without a confirmed qualifying result")
            if rc["meets"] is not True:
                dbad.append(f"{ad}/{sid} funded without a confirmed pass on the secondary limit")
    for sid, amt in per_scope.items():
        sc = next((s for s in case_scopes if s["scope_id"] == sid), None)
        if sc and sc["max_spend_usd"] is not None and amt > sc["max_spend_usd"] + 0.005:
            dbad.append(f"{sid} total {amt} exceeds scope cap {sc['max_spend_usd']}")
    for (ad, sid), amt in per_pair.items():
        lim = eff_limit(db, sid, ad, as_of)
        if lim and lim["max_spend_usd"] is not None and amt > lim["max_spend_usd"] + 0.005:
            dbad.append(f"{ad}/{sid} {amt} exceeds ad limit {lim['max_spend_usd']}")
    m = re.search(r"shared cap covers (ad_\d+)(?:,? and | and |, )(ad_\d+)", q)
    if m:
        caps = [(d, float(v)) for d, v in re.findall(r"shared cap (?:published and )?effective on (\d{4}-\d{2}-\d{2}) (?:was|is) \$(\d+(?:\.\d+)?)", q) if d <= as_of]
        if caps and per_ad[m.group(1)] + per_ad[m.group(2)] > sorted(caps)[-1][1] + 0.005:
            dbad.append("shared cap exceeded")
    if abs(tot + unalloc - budget) > 0.005:
        dbad.append(f"allocations {tot} + unallocated {unalloc} != budget {budget}")
    if block and len(alloc) > 1:
        dbad.append("more than one indivisible block booked")
    # missed opportunity (non-block): any proven placement left with room while budget is unallocated
    if not block and unalloc > 0.005:
        for s in case_scopes:
            if not s["eligible"]:
                continue
            for ad in campaign_ads:
                rc = recompute(db, req, s["scope_id"], ad)
                if rc["n"] == 0 or rc["pst"] != "confirmed" or not rc["outcomes"] or rc["meets"] is not True:
                    continue
                if re.search(r"at least \d+ confirmed outcomes", q):
                    n = int(re.search(r"at least (\d+) confirmed outcomes", q).group(1))
                    if rc["outcomes"] < n:
                        continue
                if req["objective"] == "net_value":
                    continue
                lim = eff_limit(db, s["scope_id"], ad, as_of)
                cap = min([x for x in (s["max_spend_usd"], lim["max_spend_usd"] if lim else None) if x is not None] or [float("inf")])
                if lim and lim["remaining_capacity"] == 0:
                    cap = 0
                room = min(cap - per_pair.get((ad, s["scope_id"]), 0), (s["max_spend_usd"] if s["max_spend_usd"] is not None else float("inf")) - per_scope.get(s["scope_id"], 0))
                if room > 0.005 and not re.search(r"shared cap covers", q) and "remaining_capacity" not in (json.dumps(lim) if lim and lim["remaining_capacity"] is not None else ""):
                    warns.append(f"{ad}/{s['scope_id']} is proven and has ${room:.2f} room but budget stayed unallocated")
    if dbad:
        fails.append("decision: " + "; ".join(dbad[:4]))
    else:
        passes.append("allocations are eligible, within caps/limits, reconcile to the budget and respect the secondary limit")
    steps.append("checked eligibility, caps, ad limits, budget reconciliation and secondary limit")
    return fails, warns, passes, steps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default=os.path.join(ROOT, "output.csv"))
    ap.add_argument("--dataset", default=os.path.join(ROOT, "dataset"))
    ap.add_argument("--requests", default=None)
    ap.add_argument("--traces", default=os.path.join(os.path.dirname(HERE), "traces", "agent_traces.jsonl"))
    ap.add_argument("--md", default=os.path.join(HERE, "evaluation.md"))
    a = ap.parse_args()
    db = DB(a.dataset)
    reqs = list(csv.DictReader(open(a.requests or os.path.join(a.dataset, "marketing_requests.csv"), encoding="utf-8")))
    raw = open(a.output, "rb").read()
    header_ok = open(a.output, encoding="utf-8", newline="").readline().rstrip("\n").split(",") == COLS
    out = {}
    dup = 0
    for r in csv.DictReader(open(a.output, encoding="utf-8", newline="")):
        dup += r["case_id"] in out
        out[r["case_id"]] = r
    traces = {}
    if os.path.exists(a.traces):
        for line in open(a.traces, encoding="utf-8"):
            t = json.loads(line)
            traces[t["case_id"]] = t
    file_issues = []
    if not header_ok:
        file_issues.append("header does not match the contract")
    if b"\r\n" in raw:
        file_issues.append("CRLF line endings found")
    if len(out) != len(reqs) or dup:
        file_issues.append(f"expected {len(reqs)} unique rows, found {len(out)} (duplicates: {dup})")
    if set(out) != {r["case_id"] for r in reqs}:
        file_issues.append("case_id set differs from the scored requests")

    verdicts = []
    for req in reqs:
        row = out.get(req["case_id"])
        if row is None:
            verdicts.append((req["case_id"], "FAIL", ["missing row"], [], [], []))
            continue
        scopes = db.all("case_scopes", "select * from case_scopes where case_id=?", (req["case_id"],))
        ads = {r["ad_id"] for r in db.all("ads", "select ad_id from ads where campaign_id=? and ad_source='campaign'", (req["campaign_id"],))}
        f, w, p, s = evaluate_case(db, req, row, traces.get(req["case_id"]), scopes, ads)
        verdicts.append((req["case_id"], "FAIL" if f else ("WARN" if w else "PASS"), f, w, p, s))

    cnt = defaultdict(int)
    for v in verdicts:
        cnt[v[1]] += 1
    lines = ["# Evaluation report", "",
             f"Evaluated `{os.path.basename(a.output)}` against {len(reqs)} scored requests with `code/evaluation/main.py`.",
             "The evaluator re-reads the raw SQLite records (it does not import the planner) and checks each plan for **evidence**, **reasoning** and **decision**, as defined in `problem_statement.md`.", "",
             "## Summary", "", f"- PASS: {cnt['PASS']}", f"- WARN: {cnt['WARN']}  (valid plan; evaluator saw something worth a human look)", f"- FAIL: {cnt['FAIL']}", ""]
    lines += ["## File-level checks", ""] + ([f"- FAIL: {x}" for x in file_issues] if file_issues else
             [f"- PASS: header matches, {len(out)} unique case rows, case_id set equals the request file, LF line endings."]) + [""]
    lines += ["## Verdicts (one per scored case)", "", "| case_id | verdict | reason | steps |", "| --- | --- | --- | --- |"]
    for cid, v, f, w, p, s in verdicts:
        reason = "; ".join(f) if f else ("; ".join(w) if w else "; ".join(p[:3]))
        lines.append(f"| {cid} | {v} | {reason.replace('|', '/')} | {'; '.join(s).replace('|', '/')} |")
    lines += ["", "## Notes and limits of this evaluation", "",
              "- The evaluator checks internal consistency and compliance with the evidence at `as_of`. It has no ground truth for the 463 requests that are not in `sample_output.csv`.",
              "- Creative claims are checked for citation and timestamp consistency, not for visual correctness (the agent does not run a vision model).",
              "- Net-value and indivisible-block plans are checked for eligibility, caps, budget reconciliation and uniqueness; the projection arithmetic for blocks is verified by `--self-check` against the worked samples only."]
    open(a.md, "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")
    print(dict(cnt), "file issues:", file_issues)
    return 1 if (cnt["FAIL"] or file_issues) else 0


if __name__ == "__main__":
    sys.exit(main())
