"""Deterministic campaign planner.

Turns the evidence retrieved by ``tools.Data`` into one output row per request.
No numbers are invented: every figure is computed from records visible at ``as_of``.
"""
import json
import math
import re

from .tools import Data, Trace

REVIEW_STATUS = ("confirmed", "partial_window", "pending", "unavailable")


def r2(x):
    if x is None:
        return None
    x = round(float(x), 2)
    return int(x) if x == int(x) and abs(x) < 1e12 else x


def money(x):
    return f"${x:,.2f}".replace(".00", "")


def fmt_date(d):
    import datetime
    return datetime.date.fromisoformat(d).strftime("%b %-d")


def ms_to_clock(ms):
    s = ms // 1000
    return f"{s // 60:02d}:{s % 60:02d}"


# ------------------------------------------------------------------ request parsing
def parse_request_terms(req):
    """Extract constraints stated in the request text (all optional)."""
    q = req["question"]
    as_of = req["as_of"]
    terms = {"unit_values": {}, "shared_caps": [], "min_outcomes": None, "test_media_per_arm": None,
             "test_fixed_fee": 0.0, "wants_test": False, "benchmark_deliveries": [], "unusable_terms": []}
    # signed contribution per qualifying unit, per ad
    for m in re.finditer(r"effective on (\d{4}-\d{2}-\d{2}) are \$(\d+(?:\.\d+)?) per qualifying unit for (ad_\d+) and \$(\d+(?:\.\d+)?) for (ad_\d+)", q):
        if m.group(1) <= as_of:
            terms["unit_values"][m.group(3)] = float(m.group(2))
            terms["unit_values"][m.group(5)] = float(m.group(4))
        else:
            terms["unusable_terms"].append(f"contribution terms effective {m.group(1)} are after as_of")
    # per-unit amounts stated once as "$X per qualifying unit for ad_N" variants
    for m in re.finditer(r"\$(\d+(?:\.\d+)?) per (?:qualifying|retained|fulfilled)[^.]{0,40}? for (ad_\d+)", q):
        terms["unit_values"].setdefault(m.group(2), float(m.group(1)))
    m = re.search(r"at least (\d+) confirmed outcomes", q)
    if m:
        terms["min_outcomes"] = int(m.group(1))
    # shared caps: "The shared cap ... effective on DATE (was|is) $N" covering ad ids
    grp = re.search(r"shared cap covers (ad_\d+)(?:,? and | and |, )(ad_\d+)", q)
    if grp:
        ads = [grp.group(1), grp.group(2)]
        caps = []
        for m in re.finditer(r"shared cap (?:published and )?effective on (\d{4}-\d{2}-\d{2}) (?:was|is) \$(\d+(?:\.\d+)?)", q):
            caps.append((m.group(1), float(m.group(2))))
        caps = [c for c in caps if c[0] <= as_of]
        if caps:
            terms["shared_caps"].append({"ads": ads, "cap": sorted(caps)[-1][1], "effective_on": sorted(caps)[-1][0]})
    m = re.search(r"at least \$(\d+(?:\.\d+)?) of media per arm", q)
    if m:
        terms["test_media_per_arm"] = float(m.group(1))
    m = re.search(r"one-time (?:setup )?fee of \$(\d+(?:\.\d+)?)|one-time \$(\d+(?:\.\d+)?) setup fee", q)
    if m:
        terms["test_fixed_fee"] = float(m.group(1) or m.group(2))
    terms["block_mode"] = bool(re.search(r"full-budget alternatives|No partial blocks|indivisible", q))
    terms["zero_misroute"] = bool(re.search(r"zero live-mode misroutes", q))
    m = re.search(r"follow-up creative test for (ad_\d+) only if the current cohort has a settled count of zero", q)
    terms["conditional_test_ad"] = m.group(1) if m else None
    terms["peer_idea"] = bool(re.search(r"idea from the peer creative", q))
    terms["cite_creative"] = bool(re.search(r"cite the specific timestamp, image detail, or line of copy|what exactly should we keep visible", q))
    terms["wants_test"] = bool(re.search(
        r"A/B|text-only|next creative test|test slot|how would you test|propos\w+ (?:a |an |one |the )?[^.?]{0,40}test|"
        r"recommend\w* (?:a |an |one |the )?[^.?]{0,40}(?:test|comparison)|design (?:a |an )?[^.?]{0,20}test|"
        r"test the second|later test|follow-up test|single (?:opening|creative)[^.?]{0,20}test", q, re.I))
    terms["benchmark_deliveries"] = re.findall(r"delivery_\d+", q)
    return terms


# ------------------------------------------------------------------ metric construction
def delivery_outcome_status(rep):
    v = rep["visible"]
    if v is not None:
        if v["count"] is not None:
            return "confirmed", v["count"]
        return "pending", None
    return ("pending" if rep["exists_later"] else "unavailable"), None


def delivery_secondary_status(rep):
    v = rep["visible"]
    if v is not None:
        if v["numerator"] is None:
            return "pending", None, None
        if not v["denominator"]:
            return "unavailable", None, None
        return "confirmed", v["numerator"], v["denominator"]
    return ("pending" if rep["exists_later"] else "unavailable"), None, None


def pool(deliveries, outc, sec, req):
    """Aggregate deliveries of one (ad, scope) into primary / secondary metrics."""
    spend_all = sum(d["spend_usd"] for d in deliveries)
    conf_o = []
    st_o = []
    for d in deliveries:
        st, cnt = delivery_outcome_status(outc[d["delivery_id"]])
        st_o.append(st)
        if st == "confirmed":
            conf_o.append((d, cnt))
    spend = sum(d["spend_usd"] for d, _ in conf_o)
    outcomes = sum(c for _, c in conf_o)
    if len(conf_o) == len(deliveries) and deliveries:
        p_status = "confirmed"
    elif conf_o:
        p_status = "partial_window"
    else:
        p_status = "pending" if "pending" in st_o else "unavailable"
    conf_s, st_s, win = [], [], None
    for d in deliveries:
        st, n, dn = delivery_secondary_status(sec[d["delivery_id"]])
        st_s.append(st)
        if st == "confirmed":
            conf_s.append((n, dn))
            win = sec[d["delivery_id"]]["visible"]["window_days"]
    num = sum(n for n, _ in conf_s)
    den = sum(dn for _, dn in conf_s)
    if len(conf_s) == len(deliveries) and deliveries:
        s_status = "confirmed"
    elif conf_s:
        s_status = "partial_window"
    else:
        s_status = "pending" if "pending" in st_s else "unavailable"
    rate = (100.0 * num / den) if den else None
    op, lim = req["secondary_operator"], float(req["secondary_limit_pct"])
    meets = None
    if s_status == "confirmed" and rate is not None:
        meets = (rate <= lim + 1e-9) if op == "<=" else (rate >= lim - 1e-9)
    return {
        "spend_all": spend_all, "spend": spend, "outcomes": outcomes, "p_status": p_status,
        "sec_num": num, "sec_den": den, "sec_rate": rate, "s_status": s_status, "meets": meets,
        "window_days": win, "deliveries": [d["delivery_id"] for d in deliveries],
        "dates": sorted(d["delivery_date"] for d in deliveries),
        "impressions": sum(d["impressions"] for d in deliveries), "clicks": sum(d["clicks"] for d in deliveries),
    }


def primary_value(req, terms, ad_id, m):
    obj = req["objective"]
    if m["p_status"] in ("pending", "unavailable"):
        return None
    if obj == "cost_per_outcome":
        return (m["spend"] / m["outcomes"]) if m["outcomes"] else None
    if obj == "max_confirmed_outcomes":
        return m["outcomes"]
    # net_value
    uv = unit_value(req, terms, ad_id)
    if uv is None:
        return None
    return m["outcomes"] * uv - m["spend"]


def unit_value(req, terms, ad_id):
    if ad_id in terms["unit_values"]:
        return terms["unit_values"][ad_id]
    if req.get("outcome_value_usd"):
        return float(req["outcome_value_usd"]) - float(req.get("incentive_cost_usd") or 0)
    return None


# ------------------------------------------------------------------ planning
def plan_case(data: Data, req: dict):
    trace = Trace(req["case_id"])
    case_id, as_of, budget = req["case_id"], req["as_of"], float(req["budget_usd"])
    terms = parse_request_terms(req)
    brief = data.get_brief(trace, req["campaign_id"])
    scopes = data.get_scopes(trace, case_id)
    scope_by = {s["scope_id"]: s for s in scopes}
    ads = data.get_ads(trace, req["campaign_id"])
    deliveries = [d for d in data.get_deliveries(trace, list(scope_by), as_of) if d["ad_id"] in ads]
    dids = [d["delivery_id"] for d in deliveries]
    outc = data.get_outcome(trace, dids, req["success_event"], as_of)
    sec = data.get_secondary(trace, dids, req["secondary_metric"], as_of)
    limits = data.get_limits(trace, list(scope_by), as_of)
    segments = data.get_video_segments(trace, dids, as_of)
    comps = data.get_ab_tests(trace, dids, as_of)

    groups = {}
    for d in deliveries:
        groups.setdefault((d["ad_id"], d["scope_id"]), []).append(d)
    metrics = {k: pool(v, outc, sec, req) for k, v in groups.items()}

    # optional second safety check: zero live-mode misroutes
    misroute = {}
    if terms["zero_misroute"]:
        mis = data.get_secondary(trace, dids, "live_mode_misrouting_rate", as_of)
        for k, v in groups.items():
            reps = [mis[d["delivery_id"]]["visible"] for d in v]
            misroute[k] = all(r is not None and r["numerator"] == 0 for r in reps)

    # conditional follow-up test (only when the named ad has a settled count of zero)
    if terms["conditional_test_ad"]:
        ad_c = terms["conditional_test_ad"]
        zero = any(m["p_status"] == "confirmed" and m["outcomes"] == 0 for (a, _), m in metrics.items() if a == ad_c)
        terms["wants_test"] = zero
        terms["conditional_ad_zero"] = zero

    if terms["block_mode"]:
        return plan_blocks(data, trace, req, terms, brief, scope_by, ads, metrics, limits, segments, comps, outc, sec, deliveries)

    # ---- candidate screening
    cands, excluded = [], []
    for (ad, sid), m in sorted(metrics.items()):
        sc = scope_by[sid]
        reason = None
        cap = placement_cap(sc, limits.get((sid, ad)), m, req)
        if not sc["eligible"]:
            reason = "scope is not eligible"
        elif cap is not None and cap <= 0:
            reason = "no spend is cleared for this placement"
        elif m["p_status"] != "confirmed":
            reason = f"primary result is {m['p_status']}"
        elif m["outcomes"] <= 0:
            reason = "no confirmed qualifying outcomes"
        elif terms["zero_misroute"] and not misroute.get((ad, sid), False):
            reason = "live-mode misroute check is not zero"
        elif m["meets"] is None:
            reason = f"secondary metric is {m['s_status']}, so the limit is unproven"
        elif not m["meets"]:
            reason = "secondary metric misses the limit"
        elif terms["min_outcomes"] and m["outcomes"] < terms["min_outcomes"]:
            reason = f"fewer than {terms['min_outcomes']} confirmed outcomes"
        pv = primary_value(req, terms, ad, m)
        if reason is None and pv is None:
            reason = "primary value cannot be computed from the supplied terms"
        if reason is None and req["objective"] == "net_value" and pv <= 0:
            reason = "net contribution is not positive"
        (excluded if reason else cands).append({"ad": ad, "scope": sid, "m": m, "pv": pv, "cap": cap, "reason": reason})
    for e in excluded:
        pass

    def score(c):
        obj = req["objective"]
        m = c["m"]
        if obj == "cost_per_outcome":
            return c["pv"]  # lower is better
        if obj == "max_confirmed_outcomes":
            return -(m["outcomes"] / m["spend"]) if m["spend"] else 0
        return -(c["pv"] / m["spend"]) if m["spend"] else 0  # net_value per dollar

    cands.sort(key=lambda c: (score(c), c["ad"], c["scope"]))
    remaining = budget
    scope_left = {sid: (s["max_spend_usd"] if s["max_spend_usd"] is not None else float("inf")) for sid, s in scope_by.items()}
    shared_left = [dict(g, left=g["cap"]) for g in terms["shared_caps"]]
    allocs = []
    for c in cands:
        amt = remaining
        if c["cap"] is not None:
            amt = min(amt, c["cap"])
        amt = min(amt, scope_left[c["scope"]])
        for g in shared_left:
            if c["ad"] in g["ads"]:
                amt = min(amt, g["left"])
        amt = float(int(amt * 100 + 1e-6)) / 100
        c["why_not_more"] = None
        if amt <= 0:
            c["reason"] = "higher-ranked placements used the available budget or caps"
            excluded.append(c)
            continue
        allocs.append({"ad": c["ad"], "scope": c["scope"], "amount": amt, "cand": c})
        remaining -= amt
        scope_left[c["scope"]] -= amt
        for g in shared_left:
            if c["ad"] in g["ads"]:
                g["left"] -= amt
        c["binding"] = binding_limit(c, amt, scope_by[c["scope"]], remaining + amt)
    unalloc = round(budget - sum(a["amount"] for a in allocs), 2)

    out = {
        "case_id": case_id,
        "allocations_json": [{"ad_variant_id": a["ad"], "scope": {"scope_id": a["scope"]}, "allocation_usd": r2(a["amount"])} for a in allocs],
        "unallocated_budget_usd": r2(unalloc),
        "decision_metrics_json": decision_metrics(req, terms, {k: v for k, v in metrics.items() if scope_by[k[1]]["eligible"]}),
    }
    creative = creative_recs(data, trace, req, terms, ads, allocs, metrics, segments, scope_by)
    comparisons = comparison_findings(data, trace, req, terms, comps, outc, sec, deliveries, scope_by, unalloc, creative, allocs, ads)
    out["creative_recommendations_json"] = creative["recs"]
    out["comparisons_json"] = comparisons
    out["evidence_refs_json"] = evidence_refs(req, terms, scope_by, limits, outc, sec, metrics, deliveries, allocs, comps, creative, brief)
    out["rationale"] = rationale(req, terms, allocs, excluded, unalloc, scope_by, metrics, comparisons, brief)
    trace.add("plan", {"case_id": case_id}, {"allocations": out["allocations_json"], "unallocated": out["unallocated_budget_usd"]})
    return out, trace


def placement_cap(scope, limit, m, req):
    """Spend cap for an (ad, scope) placement: the tighter of the scope cap, the ad limit and capacity."""
    caps = []
    if scope["max_spend_usd"] is not None:
        caps.append(scope["max_spend_usd"])
    if limit is not None:
        if limit["max_spend_usd"] is not None:
            caps.append(limit["max_spend_usd"])
        if limit["remaining_capacity"] is not None:
            if limit["remaining_capacity"] == 0:
                caps.append(0.0)
            elif m["outcomes"] and m["spend"] and req["objective"] == "cost_per_outcome":
                caps.append(limit["remaining_capacity"] * m["spend"] / m["outcomes"])
    return min(caps) if caps else None


def binding_limit(c, amt, scope, rem_before):
    if abs(amt - rem_before) < 0.005:
        return "budget"
    return "cap"


# ------------------------------------------------------------------ output sections
def decision_metrics(req, terms, metrics):
    rows = []
    obj = req["objective"]
    for (ad, sid), m in sorted(metrics.items(), key=lambda kv: (kv[1]["dates"][0], kv[0])):
        pv = primary_value(req, terms, ad, m)
        sec_val = r2(m["sec_rate"]) if m["s_status"] in ("confirmed", "partial_window") else None
        rows.append({
            "ad_variant_id": ad, "scope": {"scope_id": sid},
            "spend_usd": r2(m["spend"] if m["spend"] else m["spend_all"]),
            "qualifying_outcomes": m["outcomes"] if m["p_status"] in ("confirmed", "partial_window") else None,
            "primary": {"name": obj, "unit": {"cost_per_outcome": "USD", "max_confirmed_outcomes": "count", "net_value": "USD"}[obj],
                        "value": r2(pv), "status": ("unavailable" if (pv is None and m["p_status"] == "confirmed") else m["p_status"])},
            "secondary": {"name": req["secondary_metric"], "unit": "percent", "value": sec_val, "status": m["s_status"],
                          "limit": float(req["secondary_limit_pct"]), "operator": req["secondary_operator"], "meets_limit": m["meets"]},
        })
    return rows


def creative_recs(data, trace, req, terms, ads, allocs, metrics, segments, scope_by):
    recs, refs, extra_refs = [], [], []
    seen = set()
    funded_ads = [a["ad"] for a in allocs] or []
    # video: point at the later segment with the highest CTA clicks per remaining viewer
    for ad in dict.fromkeys(funded_ads + sorted({k[0] for k in metrics})):
        if ad in seen or not ads[ad]["media_path"].endswith(".mp4"):
            continue
        best = None
        for (a2, sid), m in metrics.items():
            if a2 != ad:
                continue
            for did in m["deliveries"]:
                for seg in segments.get(did, []):
                    if seg["segment_start_ms"] == 0 or not seg["playbacks_at_start"] or seg["cta_clicks"] is None:
                        continue
                    rate = seg["cta_clicks"] / seg["playbacks_at_start"]
                    if best is None or rate > best[0]:
                        best = (rate, seg)
        if best:
            rate, seg = best
            seen.add(ad)
            ref = f"{ms_to_clock(seg['segment_start_ms'])}–{ms_to_clock(seg['segment_end_ms'])}"
            recs.append({
                "ad_variant_id": ad, "element": "video opening", "reference": ref,
                "proposed_change": f"Test opening with the {ref} section of the linked video; it drew the most CTA clicks per remaining viewer ({seg['cta_clicks']} of {seg['playbacks_at_start']}).",
                "reason": f"{seg['playbacks_at_start'] - seg['playbacks_at_end']} of {seg['playbacks_at_start']} viewers dropped during this segment and it had the highest CTA click rate among later segments. This is a lead to test, not proof that the scene caused the clicks.",
                "source_id": seg["segment_report_id"],
            })
            refs.append(seg)
            break
    # copy: when the request asks what to keep visible / which detail to cite, keep the funded ad's first copy line
    if terms["cite_creative"] and not recs and allocs:
        ad = allocs[0]["ad"]
        copy = (ads[ad]["ad_copy"] or "").strip()
        if copy:
            line = split_sentences(copy)[0]
            recs.append({"ad_variant_id": ad, "element": "copy first line", "reference": f"“{line}”",
                         "proposed_change": f"Keep this line visible on the funded placement; it is the claim viewers saw (CTA: {ads[ad]['cta']}).",
                         "reason": "Cited from the ad catalog entry for the funded variant.", "source_id": ad})
            extra_refs.append((ad, f"Catalog copy and CTA for {ad}."))
    # peer idea
    if terms["peer_idea"]:
        peers = data.q("ads", "select * from ads where campaign_id=? and ad_source='peer' order by ad_id", (req["campaign_id"],))
        trace.add("get_peer_ads", {"campaign_id": req["campaign_id"]}, {"peers": [p["ad_id"] for p in peers]})
        if peers:
            pr = peers[0]
            line = split_sentences(pr["ad_copy"] or "")[0] if pr["ad_copy"] else ""
            recs.append({"ad_variant_id": None, "element": "offer line in copy", "reference": f"“{line}”",
                         "proposed_change": f"For the next creative test, try a concrete offer or deadline line modelled on {pr['brand']}'s “{line}” and keep the client's own product claims.",
                         "reason": f"Idea comes from peer ad {pr['ad_id']}; it is not evidence that the client's ad would perform better.",
                         "source_id": pr["ad_id"]})
            extra_refs.append((pr["ad_id"], f"Peer ad ({pr['brand']}) whose copy line inspired the idea."))
    return {"recs": recs, "segments": refs, "extra_refs": extra_refs}


def arm_metrics(deliveries_in_arm, outc, sec, req):
    return pool(deliveries_in_arm, outc, sec, req)


def split_sentences(t):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", t or "") if s.strip()]


def comparison_findings(data, trace, req, terms, comps, outc, sec, deliveries, scope_by, unalloc, creative, allocs, ads):
    res = []
    by_id = {d["delivery_id"]: d for d in deliveries}
    obj = req["objective"]
    for cid, rows in comps.items():
        arms = {}
        for r in rows:
            arms.setdefault(r["arm_id"], []).append(r)
        # only analyse when every delivery of every arm is available inside this case
        if any(r["delivery_id"] not in by_id for rs in arms.values() for r in rs):
            continue
        r0 = rows[0]
        sents = split_sentences(r0["changed_element"])
        varied = [s for s in sents if re.search(r"chang|differ|vari|edit|swap|replace", s, re.I)] or sents[-1:]
        held = re.findall(r"shared ([^.]*)\.", r0["held_fixed"])
        held_items = [x.strip() for x in re.split(r",\s*(?:and\s+)?|\s+and\s+", held[0])] if held else [r0["held_fixed"]]
        parts = []
        for arm, rs in sorted(arms.items()):
            dl = [by_id[r["delivery_id"]] for r in rs]
            m = pool(dl, outc, sec, req)
            pv = primary_value(req, terms, dl[0]["ad_id"], m)
            sec_txt = (f"{r2(m['sec_rate'])}% ({m['sec_num']} of {m['sec_den']}) vs limit {req['secondary_operator']} {float(req['secondary_limit_pct']):g}%, "
                       f"{'meets' if m['meets'] else 'misses'} the limit") if m["s_status"] == "confirmed" and m["meets"] is not None else f"secondary is {m['s_status']}"
            pri_txt = {"cost_per_outcome": f"{money(r2(pv))} per outcome ({money(m['spend'])} over {m['outcomes']} outcomes)" if pv is not None else f"primary is {m['p_status']}",
                       "max_confirmed_outcomes": f"{m['outcomes']} confirmed outcomes on {money(m['spend'])}",
                       "net_value": f"net value {money(r2(pv)) if pv is not None else 'n/a'}"}[obj]
            parts.append(f"{arm} ({', '.join(m['deliveries'])}): {pri_txt}; {req['secondary_metric']} {sec_txt}.")
        res.append({"status": "analyzed", "comparison_id": cid, "arms": sorted(arms), "varied": varied, "held_fixed": held_items,
                    "finding": " ".join(parts) + " A single completed comparison supports the full-ad difference only for the element named as varied."})
    if terms["wants_test"]:
        arms_txt, varied_txt, held_txt, rule, hyp = proposal_text(req, terms, creative, allocs, ads)
        entry = {"status": "proposed", "comparison_id": None, "arms": arms_txt, "varied": varied_txt,
                 "held_fixed": held_txt, "decision_rule": rule}
        if hyp:
            entry["question"] = hyp
        if terms["test_media_per_arm"] is not None:
            cost = 2 * terms["test_media_per_arm"] + terms["test_fixed_fee"]
            entry["estimated_cost_usd"] = r2(cost)
            entry["available_for_test_usd"] = r2(unalloc)
            entry["fits_budget"] = cost <= unalloc + 1e-9
            entry["sample_size_note"] = f"Needs at least {money(terms['test_media_per_arm'])} of media per arm"
            if terms["test_fixed_fee"]:
                entry["sample_size_note"] += f" plus a one-time fee of {money(terms['test_fixed_fee'])}"
        res.append(entry)
    return res


def one_line(t):
    return re.sub(r"\s+", " ", t or "").strip()


def proposal_text(req, terms, creative, allocs, ads):
    """Return (arms, varied, held_fixed, rule, hypothesis) for the proposed test."""
    sec = f"{req['secondary_metric']} stays {req['secondary_operator']} {float(req['secondary_limit_pct']):g}%"
    base = ["audience", "placement", "offer", "CTA", "spend per arm"]
    video = [r for r in creative["recs"] if r["element"] == "video opening"]
    hyp = None
    m = re.search(r"([^.?]*\b(?:test|comparison|A/B)\b[^.?]*[.?])", req["question"])
    if m:
        hyp = one_line(m.group(1))
    rule = f"Switch if the edit lowers the cost per qualifying outcome (or lifts the primary metric) and {sec} after both arms settle."
    if video:
        rec = video[0]
        return (["current opening", f"open with the {rec['reference']} section"], ["video opening"], base + ["copy"], rule, hyp)
    ad = terms.get("conditional_test_ad") or (allocs[0]["ad"] if allocs else None)
    line = split_sentences(one_line((ads.get(ad) or {}).get("ad_copy")))[0][:140] if ad and (ads.get(ad) or {}).get("ad_copy") else ""
    if terms["peer_idea"]:
        return (["current copy", "copy with a concrete offer line"], ["offer line in the copy"], base, rule, hyp)
    return ([f"{ad or 'current'} current copy", "revised first line"],
            [f"first line of the copy (currently: “{line}”)" if line else "ad copy"], base, rule, hyp)


def evidence_refs(req, terms, scope_by, limits, outc, sec, metrics, deliveries, allocs, comps, creative, brief):
    refs, seen = [], set()

    def add(sid, detail):
        if sid and sid not in seen:
            seen.add(sid)
            refs.append({"source_id": sid, "detail": detail})
    add(req["case_id"], f"Request: {req['objective']} on {req['success_event']}, budget {money(float(req['budget_usd']))}, "
                        f"{req['secondary_metric']} {req['secondary_operator']} {float(req['secondary_limit_pct']):g}%, evidence cutoff {fmt_date(req['as_of'])}.")
    if brief:
        add(req["campaign_id"], f"Campaign brief ({brief['file']}) defines the primary metric and qualifying outcome.")
    by_did = {d["delivery_id"]: d for d in deliveries}
    for (ad, sid), m in sorted(metrics.items()):
        sc = scope_by[sid]
        cap = "no scope cap" if sc["max_spend_usd"] is None else f"scope cap {money(sc['max_spend_usd'])}"
        add(sid, f"{sc['region']} placement, {'eligible' if sc['eligible'] else 'not eligible'}, {cap}.")
        lim = limits.get((sid, ad))
        if lim:
            add(lim["limit_id"], f"Limit for {ad} in {sc['region']}: {'max $' + format(lim['max_spend_usd'], 'g') if lim['max_spend_usd'] is not None else 'capacity only'}; {lim['reason']}")
        for did in m["deliveries"]:
            d = by_did[did]
            o, s = outc[did]["visible"], sec[did]["visible"]
            add(did, f"{ad} ran in {sc['region']} on {fmt_date(d['delivery_date'])}; {money(d['spend_usd'])} spent, {d['impressions']:,} impressions, {d['clicks']} clicks.")
            if o:
                add(o["report_id"], f"{ad} in {sc['region']}: " + (f"{o['count']} {req['success_event']} reported {fmt_date(o['reported_on'])}." if o["count"] is not None else f"outcome pending, settles {fmt_date(o['settles_on'])}."))
            if s:
                add(s["report_id"], f"{req['secondary_metric']} for {ad} in {sc['region']}: " + (f"{s['numerator']} of {s['denominator']} over {s['window_days']} days." if s["numerator"] is not None else f"pending, settles {fmt_date(s['settles_on'])}."))
    for cid in comps:
        add(cid, "Completed comparison available by the cutoff.")
    for sid_, det in creative.get("extra_refs", []):
        add(sid_, det)
    for seg in creative["segments"]:
        add(seg["segment_report_id"], f"Playback {seg['playbacks_at_start']}→{seg['playbacks_at_end']} and {seg['cta_clicks']} CTA clicks in {ms_to_clock(seg['segment_start_ms'])}–{ms_to_clock(seg['segment_end_ms'])}.")
    return refs


def rationale(req, terms, allocs, excluded, unalloc, scope_by, metrics, comparisons, brief):
    obj = {"cost_per_outcome": "lowest cost per qualifying outcome", "max_confirmed_outcomes": "most confirmed outcomes per dollar",
           "net_value": "highest net contribution per dollar"}[req["objective"]]
    sec = f"{req['secondary_metric']} {req['secondary_operator']} {float(req['secondary_limit_pct']):g}%"
    if allocs:
        funded = "; ".join(f"{a['ad']} in {scope_by[a['scope']]['region']} {money(a['amount'])}" for a in allocs)
        txt = f"Funded by {obj} among placements that confirm the {sec} limit by {fmt_date(req['as_of'])}: {funded}."
    else:
        txt = f"No placement both has a confirmed result and meets {sec} by {fmt_date(req['as_of'])}, so nothing is funded."
    if unalloc > 0:
        txt += f" {money(unalloc)} stays unallocated because no further eligible, proven placement has cleared room."
    reasons = {}
    for e in excluded:
        reasons.setdefault(e["reason"], []).append(f"{e['ad']}/{scope_by[e['scope']]['region']}")
    for r, who in list(reasons.items())[:3]:
        txt += f" Not funded ({r}): {', '.join(who[:4])}."
    if terms["unusable_terms"]:
        txt += " " + "; ".join(terms["unusable_terms"]).capitalize() + "."
    if terms["wants_test"]:
        txt += " The proposed comparison is a plan for later; it does not change today's allocation, which rests only on evidence available at the cutoff."
    if terms.get("conditional_test_ad") and not terms.get("conditional_ad_zero"):
        txt += f" No follow-up test is proposed for {terms['conditional_test_ad']} because its current cohort does not have a settled count of zero."
    elif terms.get("conditional_test_ad"):
        txt += f" {terms['conditional_test_ad']} has a settled count of zero, so a follow-up creative test is proposed."
    if terms["benchmark_deliveries"]:
        txt += (f" The referenced peer extract {', '.join(terms['benchmark_deliveries'])} is used only as context: "
                "it is not funded from or substituted for this client's own delivery results.")
    return txt


# ------------------------------------------------------------------ CSV serialisation
COLUMNS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json", "creative_recommendations_json",
           "comparisons_json", "evidence_refs_json", "rationale"]


def to_row(out):
    row = {}
    for c in COLUMNS:
        v = out[c]
        if c.endswith("_json"):
            row[c] = json.dumps(v, ensure_ascii=False, separators=(",", ":"))
        elif c == "unallocated_budget_usd":
            row[c] = json.dumps(v)
        else:
            row[c] = v
    return row


# ------------------------------------------------------------------ indivisible block bookings
def plan_blocks(data, trace, req, terms, brief, scope_by, ads, metrics, limits, segments, comps, outc, sec, deliveries):
    """Full-block alternatives: book at most one block at its signed price, using a projection from history."""
    budget = float(req["budget_usd"])
    obj = req["objective"]
    incentive = float(req["incentive_cost_usd"] or 0)
    rows, options, excluded = [], [], []
    for (ad, sid), m in sorted(metrics.items()):
        sc = scope_by[sid]
        if not sc["eligible"]:
            continue
        lim = limits.get((sid, ad))
        price = lim["max_spend_usd"] if lim and lim["max_spend_usd"] is not None else sc["max_spend_usd"]
        contrib = None
        if lim:
            mm = re.search(r"[Cc]ontribution (?:is )?\$(\d+(?:\.\d+)?)", lim["reason"])
            if mm:
                contrib = float(mm.group(1))
        if contrib is None:
            contrib = unit_value(req, terms, ad)
        proj = None
        reason = None
        if not price or price <= 0:
            reason = "no signed block price is cleared"
        elif price > budget + 1e-9:
            reason = "block price exceeds the budget"
        elif m["p_status"] != "confirmed" or not m["spend"]:
            reason = f"historical result is {m['p_status']}"
        else:
            proj = math.floor(price * m["outcomes"] / m["spend"] + 1e-9)
            if m["meets"] is None:
                reason = f"secondary metric is {m['s_status']}, so the limit is unproven"
            elif not m["meets"]:
                reason = "settled secondary rate misses the limit"
        net = None
        if proj is not None and obj == "net_value":
            if contrib is None:
                reason = reason or "no signed contribution is available"
            else:
                net = proj * (contrib - incentive) - price
                if net <= 0 and reason is None:
                    reason = "projected net value is not positive"
        if proj is not None and proj <= 0 and reason is None:
            reason = "projected outcomes round down to zero"
        pval = {"net_value": net, "max_confirmed_outcomes": proj, "cost_per_outcome": (price / proj if proj else None)}[obj]
        row = {"ad_variant_id": ad, "scope": {"scope_id": sid}, "block_price_usd": r2(price), "historical_spend_usd": r2(m["spend"]),
               "historical_outcomes": m["outcomes"], "projected_outcomes": proj,
               "primary": {"name": obj, "unit": {"cost_per_outcome": "USD", "max_confirmed_outcomes": "count", "net_value": "USD"}[obj],
                           "value": r2(pval), "status": "projected" if proj is not None else m["p_status"]},
               "secondary": {"name": req["secondary_metric"], "unit": "percent", "value": r2(m["sec_rate"]) if m["s_status"] in ("confirmed", "partial_window") else None,
                             "status": m["s_status"], "limit": float(req["secondary_limit_pct"]), "operator": req["secondary_operator"], "meets_limit": m["meets"]}}
        if contrib is not None:
            row["contribution_per_order_usd"] = r2(contrib)
        if obj == "net_value":
            row["incentive_per_order_usd"] = r2(incentive)
        rows.append(row)
        if reason:
            excluded.append({"ad": ad, "scope": sid, "reason": reason})
        else:
            options.append({"ad": ad, "scope": sid, "price": price, "pval": pval, "proj": proj})
    if obj == "net_value":
        options.sort(key=lambda o: (-o["pval"], o["price"], o["ad"]))
    elif obj == "max_confirmed_outcomes":
        options.sort(key=lambda o: (-o["proj"], o["price"], o["ad"]))
    else:
        options.sort(key=lambda o: (o["pval"], o["ad"]))
    allocs = []
    for o in options[1:]:
        excluded.append({"ad": o["ad"], "scope": o["scope"], "reason": "a better block was booked and only one block may be used"})
    if options:
        o = options[0]
        allocs = [{"ad": o["ad"], "scope": o["scope"], "amount": float(o["price"]), "cand": None}]
    unalloc = round(budget - sum(a["amount"] for a in allocs), 2)
    creative = creative_recs(data, trace, req, terms, ads, allocs, metrics, segments, scope_by)
    comparisons = comparison_findings(data, trace, req, terms, comps, outc, sec, deliveries, scope_by, unalloc, creative, allocs, ads)
    out = {"case_id": req["case_id"],
           "allocations_json": [{"ad_variant_id": a["ad"], "scope": {"scope_id": a["scope"]}, "allocation_usd": r2(a["amount"])} for a in allocs],
           "unallocated_budget_usd": r2(unalloc), "decision_metrics_json": rows,
           "creative_recommendations_json": creative["recs"], "comparisons_json": comparisons}
    out["evidence_refs_json"] = evidence_refs(req, terms, scope_by, limits, outc, sec, metrics, deliveries, allocs, comps, creative, brief)
    if allocs:
        a = options[0]
        out["rationale"] = (f"Book the single signed block {a['ad']} in {scope_by[a['scope']]['region']} for {money(a['price'])}: its projected result "
                            f"({a['proj']} outcomes from historical outcomes per ad dollar, rounded down) is the best of the eligible blocks and the settled "
                            f"{req['secondary_metric']} meets the {req['secondary_operator']} {float(req['secondary_limit_pct']):g}% limit. {money(unalloc)} stays unallocated.")
    else:
        out["rationale"] = (f"No block qualifies by {fmt_date(req['as_of'])}, so the full {money(budget)} stays unallocated.")
    reasons = {}
    for e in excluded:
        reasons.setdefault(e["reason"], []).append(f"{e['ad']}/{scope_by[e['scope']]['region']}")
    for r, who in list(reasons.items())[:3]:
        out["rationale"] += f" Not booked ({r}): {', '.join(who[:4])}."
    if terms["wants_test"]:
        out["rationale"] += " The proposed comparison is a plan for later and does not change today's booking."
    trace.add("plan", {"case_id": req["case_id"], "mode": "block"}, {"allocations": out["allocations_json"], "unallocated": out["unallocated_budget_usd"]})
    return out, trace
