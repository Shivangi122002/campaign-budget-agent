#!/usr/bin/env python3
"""HTTP API for the campaign budget agent UI.

Design rules
------------
* Standard library only (same as the agent), so nothing new to install.
* Read-only over the artifacts the agent already produces: output.csv,
  code/traces/agent_traces.jsonl, code/evaluation/*.md.  The allocation engine
  (code/agent, code/main.py, code/evaluation) is never imported or modified here;
  re-running it is done by launching `python3 code/main.py` as a subprocess.
* Nothing is invented.  Every number is derived from those files.  If a file is
  missing the endpoint answers 404/409 with a machine-readable reason.

Run:  python3 code/api/server.py [--root REPO_ROOT] [--port 8000]
"""
import argparse
import csv
import io
import json
import os
import hashlib
import re
import sqlite3
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
CODE_DIR = os.path.dirname(HERE)

EXPECTED_COLUMNS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
                    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
JSON_COLUMNS = [c for c in EXPECTED_COLUMNS if c.endswith("_json")] + ["unallocated_budget_usd"]

csv.field_size_limit(10 * 1024 * 1024)

# Public deployments set READ_ONLY=1: every endpoint that writes (run agent, save snapshot) answers 403.
READ_ONLY = os.environ.get("READ_ONLY", "").lower() in ("1", "true", "yes")


class Paths:
    def __init__(self, root):
        self.root = root
        self.output_csv = os.environ.get("OUTPUT_CSV") or os.path.join(root, "output.csv")
        self.traces = os.path.join(root, "code", "traces", "agent_traces.jsonl")
        self.evaluation = os.path.join(root, "code", "evaluation", "evaluation.md")
        self.self_test = os.path.join(root, "code", "evaluation", "self_test_results.md")
        self.sample_check = os.path.join(root, "code", "evaluation", "sample_check_results.md")
        self.usage = os.path.join(root, "code", "evaluation", "usage_report.md")
        self.dataset = os.environ.get("DATASET_DIR") or os.path.join(root, "dataset")
        self.history_db = os.environ.get("HISTORY_DB") or os.path.join(root, "code", "api", "history.db")
        self.main_py = os.path.join(root, "code", "main.py")
        self.eval_py = os.path.join(root, "code", "evaluation", "main.py")


# ---------------------------------------------------------------- mtime cache
_cache = {}
_cache_lock = threading.Lock()


def cached(path, loader):
    try:
        m = os.stat(path).st_mtime_ns
    except OSError:
        return None
    with _cache_lock:
        hit = _cache.get(path)
        if hit and hit[0] == m:
            return hit[1]
    val = loader(path)
    with _cache_lock:
        _cache[path] = (m, val)
    return val


def iso_mtime(path):
    try:
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(os.stat(path).st_mtime))
    except OSError:
        return None


# ---------------------------------------------------------------- loaders
def load_output(path):
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        raw = list(reader)
    cases, parse_errors = [], []
    for r in raw:
        cid = r.get("case_id", "")
        parsed = {"case_id": cid, "rationale": r.get("rationale", "")}
        for col in JSON_COLUMNS:
            try:
                parsed[col] = json.loads(r.get(col, "") or "null")
            except json.JSONDecodeError as e:
                parsed[col] = None
                parse_errors.append(f"{cid}: {col} is not valid JSON ({e.msg})")
        cases.append(parsed)
    return {"header": header, "cases": cases, "parse_errors": parse_errors}


def load_traces(path):
    out = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                t = json.loads(line)
                out[t["case_id"]] = t
    return out


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


REQ_RE = re.compile(r"Request: (\w+) on (\w+), budget \$([\d,]+(?:\.\d+)?), (\w+) (<=|>=|<|>) ([\d.]+)(%?)")
PLACE_RE = re.compile(r"^(.+?) placement, (not eligible|eligible)(?:, (scope cap \$[\d,.]+|no scope cap))?")


def describe_case(c):
    """Flatten one parsed output row into the facts the UI needs (all derived from the row)."""
    allocs = c["allocations_json"] or []
    unalloc = c["unallocated_budget_usd"] or 0
    allocated = round(sum(a.get("allocation_usd", 0) for a in allocs), 2)
    budget = round(allocated + unalloc, 2)  # the evaluator enforces allocations + unallocated == budget
    refs = c["evidence_refs_json"] or []
    campaign = next((e["source_id"] for e in refs if e["source_id"].startswith("campaign_")), None)
    request = next((e["detail"] for e in refs if e["source_id"] == c["case_id"]), None)
    objective = secondary = None
    if request:
        m = REQ_RE.search(request)
        if m:
            objective, secondary = m.group(1), f"{m.group(4)} {m.group(5)} {m.group(6)}{m.group(7)}"
    regions = {}
    for e in refs:
        if e["source_id"].startswith("scope_"):
            m = PLACE_RE.match(e["detail"])
            if m:
                regions[e["source_id"]] = {"name": m.group(1), "eligible": m.group(2) == "eligible",
                                           "cap": m.group(3)}
    if not allocs:
        status = "unallocated"
    elif unalloc > 0:
        status = "partial"
    else:
        status = "full"
    return {"campaign": campaign, "request": request, "objective": objective, "secondary": secondary,
            "regions": regions, "allocated": allocated, "unallocated": unalloc, "budget": budget, "status": status}


def derive(out):
    """Cache-friendly derived structures over the whole output file."""
    cases, rows = [], []
    for c in out["cases"]:
        d = describe_case(c)
        cases.append((c, d))
        metrics = {}
        for m in c["decision_metrics_json"] or []:
            metrics[(m["ad_variant_id"], (m.get("scope") or {}).get("scope_id"))] = m
        for a in c["allocations_json"] or []:
            sid = (a.get("scope") or {}).get("scope_id")
            m = metrics.get((a["ad_variant_id"], sid))
            rows.append({
                "case_id": c["case_id"], "campaign_id": d["campaign"], "ad_variant_id": a["ad_variant_id"],
                "scope_id": sid, "scope_name": (d["regions"].get(sid) or {}).get("name"),
                "allocation_usd": a["allocation_usd"], "case_budget_usd": d["budget"],
                "case_status": d["status"], "allocation_status": "funded",
                "objective": d["objective"], "secondary_limit": d["secondary"],
                "primary_metric": (m or {}).get("primary"), "secondary_metric": (m or {}).get("secondary"),
                "rationale": c["rationale"],
            })
    return cases, rows


def derived(P):
    out = cached(P.output_csv, load_output)
    if out is None:
        return None, None, None
    key = P.output_csv + "#derived"
    m = os.stat(P.output_csv).st_mtime_ns
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] == m:
            return out, hit[1][0], hit[1][1]
    cases, rows = derive(out)
    with _cache_lock:
        _cache[key] = (m, (cases, rows))
    return out, cases, rows


# ---------------------------------------------------------------- markdown parsing (evaluator outputs)
def md_table(text, first_cell_prefix=None):
    rows = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if set("".join(cells)) <= set("-: "):
            continue
        rows.append(cells)
    if first_cell_prefix:
        rows = [r for r in rows if r and r[0].startswith(first_cell_prefix)]
    return rows


def parse_evaluation(text):
    verdicts = []
    for r in md_table(text, "case_"):
        if len(r) >= 3 and r[0] != "case_id":
            verdicts.append({"case_id": r[0], "verdict": r[1], "reason": r[2], "steps": r[3] if len(r) > 3 else ""})
    counts = {k: int(v) for k, v in re.findall(r"^- (PASS|WARN|FAIL): (\d+)", text, re.M)}
    file_checks = re.findall(r"^- (PASS|WARN|FAIL): (header[^\n]*)", text, re.M)
    notes = []
    sec = re.search(r"## Notes and limits.*?\n(.*)", text, re.S)
    if sec:
        notes = [l[2:].strip() for l in sec.group(1).splitlines() if l.startswith("- ")]
    gen = re.search(r"Evaluated `([^`]+)` against (\d+) scored requests", text)
    return {"counts": counts, "verdicts": verdicts, "notes": notes,
            "file_checks": [{"verdict": v, "text": t} for v, t in file_checks],
            "evaluated_file": gen.group(1) if gen else None, "scored_requests": int(gen.group(2)) if gen else None}


def parse_self_test(text):
    rows = []
    for r in md_table(text):
        if len(r) >= 4 and r[0] not in ("mutation",):
            rows.append({"mutation": r[0], "case_id": r[1], "result": r[2], "finding": r[3]})
    return rows


def parse_sample_check(text):
    return [l[2:].strip() for l in text.splitlines() if l.startswith("- ")]


def parse_usage(text):
    model_row = None
    for r in md_table(text):
        if len(r) >= 7 and r[0] not in ("Model provider", "Overall"):
            model_row = {"provider": r[0], "model": r[1], "model_calls": r[2], "input_tokens": r[3],
                         "output_tokens": r[4], "total_tokens": r[5], "cost_usd": r[6]}
            break
    tail = re.search(r"Non-model work for reference: (\d+) local database tool calls \(([\d.]+) per request\), ([\d.]+) s wall time", text)
    run = re.search(r"Run: (.+?), (\d+) requests", text)
    return {"model": model_row,
            "tool_calls": int(tail.group(1)) if tail else None,
            "tool_calls_per_request": float(tail.group(2)) if tail else None,
            "wall_seconds": float(tail.group(3)) if tail else None,
            "requests": int(run.group(2)) if run else None}


# ---------------------------------------------------------------- live structural validation of output.csv
def live_checks(out):
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    add("Header matches the required 8 columns", out["header"] == EXPECTED_COLUMNS,
        "" if out["header"] == EXPECTED_COLUMNS else f"found {out['header']}")
    ids = [c["case_id"] for c in out["cases"]]
    dup = [k for k, v in Counter(ids).items() if v > 1]
    add("case_id values are unique", not dup, f"duplicates: {dup[:5]}" if dup else f"{len(ids)} rows")
    add("All JSON columns parse", not out["parse_errors"], "; ".join(out["parse_errors"][:3]))
    neg = [c["case_id"] for c in out["cases"]
           if any((a.get("allocation_usd") or 0) < 0 for a in (c["allocations_json"] or []))
           or (c["unallocated_budget_usd"] or 0) < 0]
    add("No negative allocations or unallocated amounts", not neg, f"cases: {neg[:5]}" if neg else "")
    dupal = []
    for c in out["cases"]:
        seen = set()
        for a in c["allocations_json"] or []:
            k = (a["ad_variant_id"], (a.get("scope") or {}).get("scope_id"))
            if k in seen:
                dupal.append(c["case_id"])
            seen.add(k)
    add("No ad/scope pair is allocated twice within a case", not dupal, f"cases: {dupal[:5]}" if dupal else "")
    return checks


# ---------------------------------------------------------------- run history (SQLite)
# One row per recorded state of output.csv.  The agent is deterministic, so re-running it on the same data
# yields an identical file: 'run' and 'manual' snapshots are therefore always stored, while 'startup' and 'auto'
# snapshots are skipped when the latest stored snapshot already has the same file hash.
HISTORY_SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    taken_at        TEXT NOT NULL,
    trigger         TEXT NOT NULL,
    output_sha256   TEXT NOT NULL,
    output_modified TEXT,
    cases           INTEGER,
    placements      INTEGER,
    budget          REAL,
    allocated       REAL,
    unallocated     REAL,
    utilization_pct REAL,
    full_cases      INTEGER,
    partial_cases   INTEGER,
    unfunded_cases  INTEGER,
    eval_pass       INTEGER,
    eval_warn       INTEGER,
    eval_fail       INTEGER,
    eval_stale      INTEGER
)
"""
_history_lock = threading.Lock()


def history_connect(P):
    con = sqlite3.connect(P.history_db)
    con.row_factory = sqlite3.Row
    con.execute(HISTORY_SCHEMA)
    return con


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def record_snapshot(P, trigger):
    """Store the current state of output.csv. Returns (row_dict | None, reason)."""
    if not os.path.isfile(P.output_csv):
        return None, "output_missing"
    code, summary = api_summary(P)
    if code != 200:
        return None, "output_unreadable"
    sha = file_sha256(P.output_csv)
    t, sc = summary["totals"], summary["status_counts"]
    ev_text = cached(P.evaluation, read_text)
    ev = parse_evaluation(ev_text)["counts"] if ev_text else {}
    stale = int(bool(ev_text and os.stat(P.evaluation).st_mtime < os.stat(P.output_csv).st_mtime - 1))
    with _history_lock:
        con = history_connect(P)
        try:
            if trigger in ("startup", "auto"):
                last = con.execute("SELECT output_sha256 FROM snapshots ORDER BY id DESC LIMIT 1").fetchone()
                if last and last["output_sha256"] == sha:
                    return None, "unchanged"
            cur = con.execute(
                "INSERT INTO snapshots (taken_at, trigger, output_sha256, output_modified, cases, placements, budget, allocated,"
                " unallocated, utilization_pct, full_cases, partial_cases, unfunded_cases, eval_pass, eval_warn, eval_fail, eval_stale)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), trigger, sha, iso_mtime(P.output_csv), t["cases"],
                 t["placements"], t["budget"], t["allocated"], t["unallocated"], t["utilization_pct"],
                 sc.get("full", 0), sc.get("partial", 0), sc.get("unallocated", 0),
                 ev.get("PASS"), ev.get("WARN"), ev.get("FAIL"), stale))
            con.commit()
            row = con.execute("SELECT * FROM snapshots WHERE id=?", (cur.lastrowid,)).fetchone()
            return dict(row), "recorded"
        finally:
            con.close()


def api_history(P, limit=200):
    try:
        record_snapshot(P, "auto")  # picks up changes made outside the UI (e.g. running main.py in a terminal)
    except Exception as e:  # noqa: BLE001 - history must never break the rest of the UI
        sys.stderr.write(f"[api] history auto-snapshot failed: {e!r}\n")
    with _history_lock:
        con = history_connect(P)
        try:
            rows = [dict(r) for r in con.execute("SELECT * FROM snapshots ORDER BY id DESC LIMIT ?", (limit,))]
            total = con.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
        finally:
            con.close()
    return {"snapshots": rows, "total": total, "db": os.path.relpath(P.history_db, P.root), "read_only": READ_ONLY}


# ---------------------------------------------------------------- run job (re-executes the existing agent as a subprocess)
class RunJob:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"status": "idle", "started_at": None, "finished_at": None, "exit_code": None, "stage": None,
                      "log": []}

    def snapshot(self, tail=400):
        with self.lock:
            s = dict(self.state)
            s["log"] = s["log"][-tail:]
            return s

    def _log(self, line):
        with self.lock:
            self.state["log"].append({"t": time.strftime("%H:%M:%S"), "line": line.rstrip("\n")})

    def start(self, P, with_evaluation):
        with self.lock:
            if self.state["status"] == "running":
                return False, "A run is already in progress."
            self.state = {"status": "running", "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                          "finished_at": None, "exit_code": None, "stage": "agent", "log": []}
        threading.Thread(target=self._work, args=(P, with_evaluation), daemon=True).start()
        return True, "started"

    def _exec(self, cmd, cwd):
        self._log("$ " + " ".join(cmd))
        p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in p.stdout:
            self._log(line)
        return p.wait()

    def _work(self, P, with_evaluation):
        code = 1
        try:
            code = self._exec([sys.executable, P.main_py, "--dataset", P.dataset, "--out", P.output_csv], P.root)
            if code == 0 and with_evaluation:
                with self.lock:
                    self.state["stage"] = "evaluation"
                code = self._exec([sys.executable, P.eval_py], P.root)
        except Exception as e:  # noqa: BLE001 - surfaced to the UI log
            self._log(f"runner error: {e}")
        if code == 0:
            try:
                row, why = record_snapshot(P, "run")
                self._log(f"history: snapshot {why}" + (f" (#{row['id']})" if row else ""))
            except Exception as e:  # noqa: BLE001
                self._log(f"history: could not record snapshot ({e})")
        with self.lock:
            self.state.update(status="succeeded" if code == 0 else "failed", exit_code=code, stage=None,
                              finished_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))


RUN = RunJob()


# ---------------------------------------------------------------- endpoint logic
def api_health(P):
    files = {}
    for k in ("output_csv", "traces", "evaluation", "self_test", "sample_check", "usage"):
        p = getattr(P, k)
        files[k] = {"path": os.path.relpath(p, P.root), "exists": os.path.isfile(p), "modified": iso_mtime(p)}
    files["dataset"] = {"path": os.path.relpath(P.dataset, P.root), "exists": os.path.isdir(P.dataset), "modified": None}
    return {"ok": True, "files": files, "can_run_agent": (not READ_ONLY) and os.path.isdir(P.dataset) and os.path.isfile(P.main_py), "read_only": READ_ONLY}


def api_summary(P):
    out, cases, rows = derived(P)
    if out is None:
        return 404, {"error": "output_missing", "message": f"{os.path.relpath(P.output_csv, P.root)} not found. Run the agent first."}
    tot_budget = sum(d["budget"] for _, d in cases)
    tot_alloc = sum(d["allocated"] for _, d in cases)
    tot_un = sum(d["unallocated"] for _, d in cases)
    status = Counter(d["status"] for _, d in cases)
    by_campaign = defaultdict(lambda: {"allocated": 0.0, "unallocated": 0.0, "cases": 0, "placements": 0})
    by_ad, by_scope, by_obj = defaultdict(float), defaultdict(float), defaultdict(lambda: {"allocated": 0.0, "budget": 0.0, "cases": 0})
    for c, d in cases:
        k = d["campaign"] or "unknown"
        by_campaign[k]["allocated"] += d["allocated"]
        by_campaign[k]["unallocated"] += d["unallocated"]
        by_campaign[k]["cases"] += 1
        by_campaign[k]["placements"] += len(c["allocations_json"] or [])
        o = d["objective"] or "unknown"
        by_obj[o]["allocated"] += d["allocated"]
        by_obj[o]["budget"] += d["budget"]
        by_obj[o]["cases"] += 1
    for r in rows:
        by_ad[r["ad_variant_id"]] += r["allocation_usd"]
        by_scope[r["scope_name"] or r["scope_id"]] += r["allocation_usd"]
    # utilization histogram per case
    bins = [0] * 5  # 0-20,20-40,40-60,60-80,80-100
    for _, d in cases:
        if d["budget"] > 0:
            u = d["allocated"] / d["budget"]
            bins[min(int(u * 5), 4)] += 1
    # metric statuses of ranked placements (evidence quality)
    prim, sec = Counter(), Counter()
    cpo = []
    for c, d in cases:
        for m in c["decision_metrics_json"] or []:
            prim[m["primary"]["status"]] += 1
            s = m.get("secondary")
            if s:
                sec["limit met" if s.get("meets_limit") is True else "limit missed" if s.get("meets_limit") is False else "not confirmed"] += 1
    for r in rows:
        pm = r["primary_metric"]
        if pm and pm["name"] == "cost_per_outcome" and pm.get("status") == "confirmed":
            cpo.append(pm["value"])
    cpo.sort()
    anomalies = {
        "cases_with_no_allocation": [c["case_id"] for c, d in cases if d["status"] == "unallocated"],
        "cases_with_unallocated_budget": status.get("partial", 0),
        "pending_primary_metrics": prim.get("pending", 0),
        "unavailable_primary_metrics": prim.get("unavailable", 0),
        "projected_primary_metrics": prim.get("projected", 0),
        "secondary_limit_missed": sec.get("limit missed", 0),
        "secondary_not_confirmed": sec.get("not confirmed", 0),
        "cases_with_proposed_tests": sum(1 for c, _ in cases if any(x.get("status") == "proposed" for x in (c["comparisons_json"] or []))),
        "cases_with_analyzed_comparisons": sum(1 for c, _ in cases if any(x.get("status") == "analyzed" for x in (c["comparisons_json"] or []))),
    }
    top = lambda d, n=12: [{"name": k, "allocated": round(v, 2)} for k, v in sorted(d.items(), key=lambda kv: -kv[1])[:n]]
    return 200, {
        "generated_from": {"file": os.path.relpath(P.output_csv, P.root), "modified": iso_mtime(P.output_csv)},
        "totals": {"budget": round(tot_budget, 2), "allocated": round(tot_alloc, 2), "unallocated": round(tot_un, 2),
                   "utilization_pct": round(100 * tot_alloc / tot_budget, 2) if tot_budget else None,
                   "cases": len(cases), "campaigns": len(by_campaign), "placements": len(rows)},
        "status_counts": dict(status),
        "by_campaign": sorted(({"campaign": k, **{kk: (round(vv, 2) if isinstance(vv, float) else vv) for kk, vv in v.items()}}
                               for k, v in by_campaign.items()), key=lambda x: -x["allocated"]),
        "by_objective": [{"objective": k, **{kk: (round(vv, 2) if isinstance(vv, float) else vv) for kk, vv in v.items()}} for k, v in by_obj.items()],
        "top_ads": top(by_ad), "top_scopes": top(by_scope),
        "utilization_histogram": [{"range": r, "cases": n} for r, n in zip(["0-20%", "20-40%", "40-60%", "60-80%", "80-100%"], bins)],
        "primary_metric_status": dict(prim), "secondary_limit": dict(sec),
        "cost_per_outcome": {"count": len(cpo), "min": cpo[0] if cpo else None,
                             "median": cpo[len(cpo) // 2] if cpo else None, "max": cpo[-1] if cpo else None},
        "anomalies": anomalies,
    }


def api_allocations(P):
    out, cases, rows = derived(P)
    if out is None:
        return 404, {"error": "output_missing", "message": "output.csv not found."}
    slim = [{k: v for k, v in r.items() if k not in ("primary_metric", "secondary_metric")} for r in rows]
    for s, r in zip(slim, rows):
        s["primary_value"] = (r["primary_metric"] or {}).get("value")
        s["primary_name"] = (r["primary_metric"] or {}).get("name")
        s["primary_status"] = (r["primary_metric"] or {}).get("status")
        s["secondary_meets_limit"] = (r["secondary_metric"] or {}).get("meets_limit")
    unfunded = [{"case_id": c["case_id"], "campaign_id": d["campaign"], "case_budget_usd": d["budget"],
                 "unallocated_usd": d["unallocated"], "rationale": c["rationale"]}
                for c, d in cases if d["status"] == "unallocated"]
    return 200, {"rows": slim, "unfunded_cases": unfunded}


def api_case(P, cid):
    out, cases, rows = derived(P)
    if out is None:
        return 404, {"error": "output_missing", "message": "output.csv not found."}
    for c, d in cases:
        if c["case_id"] == cid:
            traces = cached(P.traces, load_traces) or {}
            return 200, {"case": c, "derived": d, "trace": traces.get(cid)}
    return 404, {"error": "case_not_found", "message": cid}


def api_validation(P):
    out = cached(P.output_csv, load_output)
    res = {"live_checks": live_checks(out) if out else None, "output_modified": iso_mtime(P.output_csv)}
    ev = cached(P.evaluation, read_text)
    res["evaluation"] = parse_evaluation(ev) if ev else None
    res["evaluation_modified"] = iso_mtime(P.evaluation)
    res["evaluation_stale"] = bool(ev and out and os.stat(P.evaluation).st_mtime < os.stat(P.output_csv).st_mtime - 1)
    st = cached(P.self_test, read_text)
    res["self_test"] = parse_self_test(st) if st else None
    sc = cached(P.sample_check, read_text)
    res["sample_check"] = parse_sample_check(sc) if sc else None
    return 200, res


def api_agent(P):
    traces = cached(P.traces, load_traces)
    usage = cached(P.usage, read_text)
    res = {"run": RUN.snapshot(), "usage": parse_usage(usage) if usage else None,
           "output_modified": iso_mtime(P.output_csv), "traces_modified": iso_mtime(P.traces),
           "can_run_agent": (not READ_ONLY) and os.path.isdir(P.dataset) and os.path.isfile(P.main_py),
           "read_only": READ_ONLY, "dataset_path": os.path.relpath(P.dataset, P.root)}
    if traces:
        tool_counts, steps = Counter(), []
        for t in traces.values():
            calls = t["tool_calls"]
            steps.append(len(calls))
            for c in calls:
                tool_counts[c["tool"]] += 1
        # canonical processing pipeline = order of tools in the first trace (every trace follows the same plan)
        first = next(iter(traces.values()))["tool_calls"]
        res["traces"] = {"cases": len(traces), "total_tool_calls": sum(steps),
                         "min_steps": min(steps), "max_steps": max(steps),
                         "tool_counts": [{"tool": k, "calls": v} for k, v in sorted(tool_counts.items(), key=lambda kv: -kv[1])],
                         "pipeline": [c["tool"] for c in first],
                         "case_ids": list(traces.keys())}
    return 200, res


def allocations_csv(P):
    _, rows = api_allocations(P)
    buf = io.StringIO()
    cols = ["case_id", "campaign_id", "ad_variant_id", "scope_id", "scope_name", "allocation_usd", "case_budget_usd",
            "allocation_status", "objective", "secondary_limit", "primary_name", "primary_value", "primary_status",
            "secondary_meets_limit", "rationale"]
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows["rows"]:
        w.writerow(r)
    return buf.getvalue().encode("utf-8")


# ---------------------------------------------------------------- HTTP plumbing
class Handler(BaseHTTPRequestHandler):
    server_version = "CampaignAgentAPI/1.0"
    P = None

    def log_message(self, fmt, *args):  # quieter
        sys.stderr.write("[api] " + fmt % args + "\n")

    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin", "")
        if re.match(r"^http://(localhost|127\.0\.0\.1)(:\d+)?$", origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, ctype, name):
        if not os.path.isfile(path):
            return self._send(404, {"error": "file_missing", "message": f"{os.path.relpath(path, self.P.root)} not found."})
        with open(path, "rb") as f:
            data = f.read()
        self._send(200, data, ctype, {"Content-Disposition": f'attachment; filename="{name}"'})

    MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml",
            ".json": "application/json", ".png": "image/png", ".ico": "image/x-icon", ".woff2": "font/woff2", ".map": "application/json"}

    def _static(self, p):
        """Serve the built React app from frontend/dist (SPA fallback to index.html). Returns False if no build exists."""
        dist = os.path.realpath(os.path.join(self.P.root, "frontend", "dist"))
        if not os.path.isdir(dist):
            return False
        target = os.path.realpath(os.path.join(dist, p.lstrip("/") or "index.html"))
        if not (target == dist or target.startswith(dist + os.sep)):
            return False  # path traversal attempt
        if not os.path.isfile(target):
            if os.path.splitext(p)[1]:  # a missing file such as /assets/x.js is a real 404, not the SPA page
                return False
            target = os.path.join(dist, "index.html")
        with open(target, "rb") as f:
            data = f.read()
        self._send(200, data, self.MIME.get(os.path.splitext(target)[1], "application/octet-stream"))
        return True

    def do_OPTIONS(self):
        self._send(204, b"")

    def do_GET(self):
        P = self.P
        u = urlparse(self.path)
        p = u.path.rstrip("/")
        try:
            if p == "/api/health":
                return self._send(200, api_health(P))
            if p == "/api/summary":
                return self._send(*api_summary(P))
            if p == "/api/allocations":
                return self._send(*api_allocations(P))
            if p.startswith("/api/cases/"):
                return self._send(*api_case(P, p.split("/")[-1]))
            if p == "/api/validation":
                return self._send(*api_validation(P))
            if p == "/api/agent":
                return self._send(*api_agent(P))
            if p == "/api/history":
                return self._send(200, api_history(P))
            if p == "/api/run/status":
                return self._send(200, RUN.snapshot())
            if p == "/api/download/output.csv":
                return self._file(P.output_csv, "text/csv; charset=utf-8", "output.csv")
            if p == "/api/download/evaluation.md":
                return self._file(P.evaluation, "text/markdown; charset=utf-8", "evaluation.md")
            if p == "/api/export/allocation-report":
                fmt = (parse_qs(u.query).get("format") or ["csv"])[0]
                if derived(P)[0] is None:
                    return self._send(404, {"error": "output_missing", "message": "output.csv not found."})
                if fmt == "json":
                    code, body = api_allocations(P)
                    return self._send(200, json.dumps(body, ensure_ascii=False, indent=2).encode(), "application/json",
                                      {"Content-Disposition": 'attachment; filename="allocation_report.json"'})
                return self._send(200, allocations_csv(P), "text/csv; charset=utf-8",
                                  {"Content-Disposition": 'attachment; filename="allocation_report.csv"'})
            if not p.startswith("/api") and self._static(p):
                return None
            return self._send(404, {"error": "not_found", "message": p})
        except Exception as e:  # noqa: BLE001
            self.log_message("error: %r", e)
            return self._send(500, {"error": "server_error", "message": str(e)})

    def do_POST(self):
        P = self.P
        p = urlparse(self.path).path.rstrip("/")
        if READ_ONLY:
            return self._send(403, {"error": "read_only", "message": "This deployment is read-only."})
        if p == "/api/run":
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            if not os.path.isdir(P.dataset):
                return self._send(409, {"error": "dataset_missing",
                                        "message": f"Cannot run the agent: dataset folder '{os.path.relpath(P.dataset, P.root)}' not found. "
                                                   "Place the challenge dataset there (or set DATASET_DIR)."})
            ok, msg = RUN.start(P, bool(body.get("evaluate", True)))
            return self._send(202 if ok else 409, {"ok": ok, "message": msg})
        if p == "/api/history/snapshot":
            row, why = record_snapshot(P, "manual")
            if row is None:
                return self._send(404, {"error": why, "message": "output.csv not found or unreadable."})
            return self._send(201, {"ok": True, "snapshot": row})
        return self._send(404, {"error": "not_found", "message": p})


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=os.path.dirname(CODE_DIR), help="repo root (contains code/, dataset/, output.csv)")
    ap.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))
    a = ap.parse_args()
    Handler.P = Paths(os.path.abspath(a.root))
    try:
        row, why = record_snapshot(Handler.P, "startup")
        print(f"Run history: {os.path.relpath(Handler.P.history_db, Handler.P.root)} (startup snapshot {why})")
    except Exception as e:  # noqa: BLE001
        print(f"Run history unavailable: {e}")
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"Campaign agent API on http://{a.host}:{a.port}  (root: {Handler.P.root}){'  [READ_ONLY]' if READ_ONLY else ''}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
