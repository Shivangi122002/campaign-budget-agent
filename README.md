# Campaign Budget Agent: Dashboard UI

A React dashboard over the existing **Campaign Budget Allocation Agent** (HackerRank Orchestrate, "Are the Campaigns Working?").
The allocation engine in `code/agent`, `code/main.py` and `code/evaluation` is **unchanged**. The UI reads the files the engine
already produces through a small, standard-library-only Python API.

```
<repo root>
├── code/
│   ├── agent/ main.py evaluation/ traces/    ← your existing engine (untouched)
│   └── api/server.py                         ← NEW: HTTP API (stdlib only, no pip install); creates api/history.db (SQLite)
├── dataset/                                  ← challenge data (only needed to re-run the agent)
├── output.csv                                ← agent output (what the UI shows)
├── frontend/                                 ← NEW: React + Vite + Tailwind + Recharts + Lucide
│   └── src/{lib,components,pages}
├── scripts/capture_screenshots.py            ← NEW: generates docs/screenshots/*.png
└── README.md
```

## Run it locally

Requirements: Python 3.9+, Node 18+.

**Development (two terminals)**

```bash
# 1. API: from the repo root
python3 code/api/server.py --port 8000

# 2. UI
cd frontend
npm install
npm run dev            # http://localhost:5173  (proxies /api to :8000)
```

**Single process (built UI served by the API)**

```bash
cd frontend && npm install && npm run build && cd ..
python3 code/api/server.py --port 8000     # http://localhost:8000
```

Options: `--root DIR` (repo root), `OUTPUT_CSV=...` and `DATASET_DIR=...` env vars, `API_TARGET=http://host:port npm run dev`
if the API runs elsewhere, `VITE_API_BASE` if the built UI is hosted separately from the API.

**Screenshots**: with the app running, `pip install playwright && playwright install chromium && python3 scripts/capture_screenshots.py`
writes desktop and mobile captures to `docs/screenshots/`.

## What each screen shows (and where it comes from)

| Screen | Source |
| --- | --- |
| Dashboard | `output.csv` aggregates; evaluator counts from `code/evaluation/evaluation.md` |
| Allocations | `output.csv` (one row per funded ad variant × scope); row drawer adds metrics, comparisons, evidence and the agent trace |
| Agent monitor | `code/traces/agent_traces.jsonl`, `usage_report.md`, evaluation files, live checks; **Run agent** launches `python3 code/main.py` |
| Analytics | `output.csv` aggregates |
| Outputs | downloads of `output.csv`, a flattened allocation report (CSV/JSON), `evaluation.md`; validation results |

### Derived values (no invented numbers)

* **Request budget** is not a column in `output.csv`. The UI uses `sum(allocation_usd) + unallocated_budget_usd`, which the evaluator already enforces as the request budget.
* **Campaign ID, scope names, objective and secondary limit** are parsed from the row's own `evidence_refs_json` ("Campaign brief…", "Twin Cities placement…", "Request: …").
* **Allocation status** per request: *fully allocated* (nothing left over), *partially allocated* (some unallocated), *unfunded* (no allocation). Every table row is a funded placement.
* **Allocation performance** is the historical evidence (at each request's cutoff) behind the funded placements. The agent does not observe results of its own decisions, so no "realized return" is shown.
* **Anomaly flags** are counts derived from `output.csv` (pending/unavailable metrics, missed secondary limits, unfunded requests). The agent has no anomaly detector.

## Run history (SQLite)

`code/api/history.db` is created automatically (Python's built-in `sqlite3`, nothing to install). Table `snapshots` stores, per snapshot:
time, trigger (`startup`, `auto`, `manual`, `run`), SHA-256 of `output.csv`, request/placement counts, budget, allocated, unallocated,
utilization %, fully/partially/unfunded request counts and the evaluator's pass/warn/fail counts.

* A snapshot is taken at server start and whenever `output.csv` is found changed (`startup`/`auto` are skipped if the file is identical to the last snapshot).
* **Run agent** from the UI adds a `run` snapshot on success, and **Save snapshot** adds a `manual` one. These are always stored, because the agent is deterministic and a re-run on the same data legitimately produces an identical file.
* Runs you do in a terminal are picked up the next time the UI loads the history.
* Only metrics are stored, not the whole CSV. Delete `history.db` to reset; it is git-ignored.

## API (all JSON unless noted)

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | which files exist, modified times, whether the agent can be re-run |
| `GET /api/summary` | totals, status counts, per-campaign/objective/ad/scope aggregates, evidence flags |
| `GET /api/allocations` | flattened placements + requests with no allocation |
| `GET /api/cases/<case_id>` | full row, derived facts and agent trace for one request |
| `GET /api/validation` | live structural checks + parsed evaluator, self-test and sample-check reports |
| `GET /api/agent` | usage, trace statistics, pipeline order, current run state |
| `POST /api/run` `{"evaluate": true}` | re-run `code/main.py` (and optionally the evaluator); `409 dataset_missing` if `dataset/` is absent |
| `GET /api/history` | run history from SQLite (newest first); also records a snapshot if `output.csv` changed |
| `POST /api/history/snapshot` | store a snapshot of the current `output.csv` now |
| `GET /api/run/status` | state and captured stdout of the last UI-started run |
| `GET /api/download/output.csv`, `/api/download/evaluation.md` | file downloads |
| `GET /api/export/allocation-report?format=csv\|json` | flattened report |

Security: the API (and its SQLite file) binds to `127.0.0.1` by default, holds no keys (the agent makes no model calls, and `.env.example` stays unused),
only reads known files, serves static files with path-traversal protection and allows CORS only from localhost origins.
`POST /api/run` overwrites `output.csv` and the traces, exactly as running `python3 code/main.py` yourself would. There is no
authentication, so do not expose this server beyond your machine without adding it.

## Missing backend capabilities (suggested endpoints)

Not faked in the UI; also listed on the Agent monitor screen.

1. **Live run progress.** `main.py` prints one final line. Suggest `--progress` (one JSON line per request) streamed through `POST /api/run`.
2. **Per-request budget.** Suggest `GET /api/requests` exposing `marketing_requests.csv` (budget, objective, `as_of`).
3. **Anomaly detection.** Suggest a detector module plus `GET /api/anomalies`.
4. **Evaluator on demand.** Suggest `POST /api/validate` to run `code/evaluation/main.py` alone.

## Deploy on Render (free)

1. Push this whole folder to a GitHub repo. `frontend/dist/` is already built and committed; `dataset/` is not (git-ignored).
2. On Render: **New > Blueprint**, pick the repo. It reads `render.yaml` and starts `python code/api/server.py --host 0.0.0.0`.
3. Render sets `PORT` itself and the server reads it. Health check: `/api/health`.
4. `READ_ONLY=1` is set, so **Run agent** and **Save snapshot** answer 403 on the public site (there is no dataset there anyway).
5. Free plan notes: the service sleeps after idle time (first load is slow) and `history.db` is on temporary disk, so run history resets on every restart or redeploy.

After changing anything in `frontend/src`, rebuild and commit the UI: `cd frontend && npm install && npm run build`, then commit `frontend/dist`.

## Status of this delivery

* The React app compiles (`vite build`) and the built UI plus every API endpoint were tested against `output.csv` in `READ_ONLY` mode, the way Render runs it.
* `docs/screenshots/` is empty until you run `scripts/capture_screenshots.py`.
