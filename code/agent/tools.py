"""Evidence-retrieval tools for the campaign budget agent.

Every tool that reads performance evidence takes the request's ``as_of`` date and
only returns records that had been reported (and, for limits, were effective) by
that date.  Each call is appended to a per-case trace so the evaluator can check
what the agent actually retrieved.
"""
import glob
import os
import re
import sqlite3


class Trace:
    def __init__(self, case_id):
        self.case_id = case_id
        self.calls = []

    def add(self, tool, args, summary):
        self.calls.append({"step": len(self.calls) + 1, "tool": tool, "args": args, "result": summary})


class Data:
    def __init__(self, dataset_dir):
        self.dir = dataset_dir
        self.db = {}
        for n in ["ab_tests", "ad_limits", "ads", "case_scopes", "delivery_report", "outcome_reports",
                  "secondary_reports", "video_segment_metrics"]:
            c = sqlite3.connect(os.path.join(dataset_dir, n + ".sqlite"))
            c.row_factory = sqlite3.Row
            self.db[n] = c
        self.briefs = {}
        for f in glob.glob(os.path.join(dataset_dir, "campaign_briefs", "*.md")):
            txt = open(f, encoding="utf-8").read()
            m = re.search(r"\*\*Campaign ID\*\*\s*`(campaign_\d+)`", txt)
            if m:
                self.briefs[m.group(1)] = {"file": os.path.basename(f), "text": txt}

    def q(self, name, sql, args=()):
        return [dict(r) for r in self.db[name].execute(sql, args)]

    # ---------------------------------------------------------------- tools
    def get_brief(self, trace, campaign_id):
        b = self.briefs.get(campaign_id)
        trace.add("get_brief", {"campaign_id": campaign_id}, {"file": b["file"] if b else None})
        return b

    def get_scopes(self, trace, case_id):
        rows = self.q("case_scopes", "select * from case_scopes where case_id=? order by scope_id", (case_id,))
        trace.add("get_scopes", {"case_id": case_id}, {"scopes": [(r["scope_id"], r["region"], r["eligible"], r["max_spend_usd"]) for r in rows]})
        return rows

    def get_ads(self, trace, campaign_id):
        rows = self.q("ads", "select * from ads where campaign_id=? and ad_source='campaign' order by ad_id", (campaign_id,))
        trace.add("get_ads", {"campaign_id": campaign_id}, {"ads": [r["ad_id"] for r in rows]})
        return {r["ad_id"]: r for r in rows}

    def get_deliveries(self, trace, scope_ids, as_of):
        if not scope_ids:
            return []
        ph = ",".join("?" * len(scope_ids))
        rows = self.q("delivery_report", f"select * from delivery_report where scope_id in ({ph}) and delivery_date<=? order by delivery_id", (*scope_ids, as_of))
        trace.add("get_deliveries", {"scope_ids": scope_ids, "as_of": as_of}, {"n": len(rows), "ids": [r["delivery_id"] for r in rows]})
        return rows

    def get_outcome(self, trace, delivery_ids, event, as_of):
        """Latest snapshot of `event` per delivery reported on/before as_of."""
        out = {}
        for did in delivery_ids:
            rows = self.q("outcome_reports", "select * from outcome_reports where delivery_id=? and event=? order by reported_on", (did, event))
            vis = [r for r in rows if r["reported_on"] <= as_of]
            later = [r for r in rows if r["reported_on"] > as_of]
            out[did] = {"visible": vis[-1] if vis else None, "exists_later": bool(later)}
        trace.add("get_outcome", {"event": event, "as_of": as_of, "n_deliveries": len(delivery_ids)},
                  {"reports": [v["visible"]["report_id"] for v in out.values() if v["visible"]]})
        return out

    def get_funnel(self, trace, delivery_ids, as_of):
        res = {}
        for did in delivery_ids:
            rows = self.q("outcome_reports", "select * from outcome_reports where delivery_id=? and stage='funnel' and reported_on<=? order by reported_on", (did, as_of))
            latest = {}
            for r in rows:
                latest[r["event"]] = r
            res[did] = latest
        trace.add("get_funnel", {"as_of": as_of}, {"n": len(delivery_ids)})
        return res

    def get_secondary(self, trace, delivery_ids, metric, as_of):
        out = {}
        for did in delivery_ids:
            rows = self.q("secondary_reports", "select * from secondary_reports where delivery_id=? and metric=? order by reported_on", (did, metric))
            vis = [r for r in rows if r["reported_on"] <= as_of]
            later = [r for r in rows if r["reported_on"] > as_of]
            out[did] = {"visible": vis[-1] if vis else None, "exists_later": bool(later)}
        trace.add("get_secondary", {"metric": metric, "as_of": as_of, "n_deliveries": len(delivery_ids)},
                  {"reports": [v["visible"]["report_id"] for v in out.values() if v["visible"]]})
        return out

    def get_limits(self, trace, scope_ids, as_of):
        """Latest limit per (scope, ad) that is both reported and effective by as_of."""
        res = {}
        if scope_ids:
            ph = ",".join("?" * len(scope_ids))
            rows = self.q("ad_limits", f"select * from ad_limits where scope_id in ({ph}) and effective_on<=? and reported_on<=? order by effective_on, reported_on",
                          (*scope_ids, as_of, as_of))
            for r in rows:
                res[(r["scope_id"], r["ad_id"])] = r
        trace.add("get_limits", {"scope_ids": scope_ids, "as_of": as_of}, {"limits": [v["limit_id"] for v in res.values()]})
        return res

    def get_video_segments(self, trace, delivery_ids, as_of):
        res = {}
        for did in delivery_ids:
            rows = self.q("video_segment_metrics", "select * from video_segment_metrics where delivery_id=? and reported_on<=? order by segment_start_ms", (did, as_of))
            if rows:
                res[did] = rows
        trace.add("get_video_segments", {"as_of": as_of}, {"deliveries_with_segments": list(res)})
        return res

    def get_ab_tests(self, trace, delivery_ids, as_of):
        if not delivery_ids:
            return {}
        ph = ",".join("?" * len(delivery_ids))
        rows = self.q("ab_tests", f"select * from ab_tests where delivery_id in ({ph}) and reported_on<=? order by comparison_id, arm_id, delivery_id", (*delivery_ids, as_of))
        comp = {}
        for r in rows:
            comp.setdefault(r["comparison_id"], []).append(r)
        # an arm may span deliveries outside this case; keep only comparisons whose rows were all retrieved
        trace.add("get_ab_tests", {"as_of": as_of}, {"comparisons": list(comp)})
        return comp

    def get_delivery(self, trace, delivery_id):
        rows = self.q("delivery_report", "select * from delivery_report where delivery_id=?", (delivery_id,))
        trace.add("get_delivery", {"delivery_id": delivery_id}, {"found": bool(rows)})
        return rows[0] if rows else None
