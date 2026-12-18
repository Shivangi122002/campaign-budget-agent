# Are the Campaigns Working? — budget allocation agent

A deterministic, evidence-driven agent that recommends, for each of the 500 requests, which ad variants to fund,
in which scopes, and how much, plus the metrics, creative notes, comparisons, citations and rationale.
It uses **no language model and no network access** (standard-library Python only).

## Setup and run

```bash
# from the repository root (the folder that contains dataset/ and code/)
python3 code/main.py                     # writes ./output.csv, code/traces/agent_traces.jsonl, code/evaluation/usage_report.md
python3 code/evaluation/main.py          # writes code/evaluation/evaluation.md (one verdict per case)
python3 code/evaluation/self_test.py     # mutation test: the evaluator must catch injected mistakes
python3 code/evaluation/sample_check.py  # development check against the 37 worked samples
```

Requirements: Python 3.9+. No packages to install (`requirements.txt` is empty by design). The dataset is read from
`dataset/` next to `code/`; override with `--dataset DIR`. The submitted `output.csv` is exactly what `python3 code/main.py` generates.

## How the agent works

Tools (`code/agent/tools.py`) — every evidence query takes the request's `as_of` and the calls are written to a per-case trace:
`get_brief`, `get_scopes`, `get_ads`, `get_deliveries`, `get_outcome`, `get_secondary`, `get_limits`, `get_video_segments`, `get_ab_tests`, `get_delivery`.

Planning (`code/agent/planner.py`):

1. **Evidence at the cutoff.** Deliveries on/before `as_of`; for each delivery the latest outcome / secondary snapshot reported on/before `as_of`.
   A report with a null count and a `settles_on` date is **pending**, never zero; a report that only exists after `as_of` is treated as pending/unavailable, never used.
   Later snapshots that replace earlier cumulative ones are used only once they are reported.
2. **Metrics per (ad, scope).** Deliveries of the same ad in the same scope are pooled. Cost per outcome = spend / confirmed qualifying outcomes
   (ratio of sums, not mean of ratios). The secondary rate is pooled numerator / denominator. Status is `confirmed`, `partial_window`, `pending` or `unavailable`;
   `meets_limit` is `null` unless the whole pool is confirmed.
3. **Eligibility and caps.** Only eligible scopes of the campaign's own ads. Placement cap = tightest of the scope cap, the latest ad limit that is
   both reported and effective by `as_of` (a "next release" dated after the cutoff is ignored), and remaining capacity × observed cost per outcome.
   Shared caps written in the request are applied across ads. Scope caps are shared by all ads in that scope; unspent room never moves between scopes.
4. **Ranking and fill.** Placements that confirm the secondary limit are ranked by the client's objective (lowest cost per outcome; most confirmed
   outcomes per dollar; highest net contribution per dollar using the signed terms in force at `as_of`) and filled greedily up to their caps.
   Anything unsupported stays in `unallocated_budget_usd`. Minimum-outcome rules in the request ("at least N confirmed outcomes") are applied.
5. **Indivisible blocks / reservations.** When the request says blocks are full-budget alternatives, the agent prices each block from the latest signed
   limit, projects whole outcomes as `floor(price × historical outcomes ÷ historical spend)`, applies the signed contribution (from the limit record) and the
   per-order incentive, books at most one block, and leaves the budget unallocated if none is positive / compliant.
6. **Comparisons.** Completed A/B tests whose deliveries are all visible by `as_of` are reported as `analyzed`: arms, what varied and what was held fixed
   (from the test record), and each arm's pooled primary and secondary result with spend and counts. A proposed test is added only when the request asks for one
   (or, for conditional requests, when the stated condition holds). It states arms, what varies, what stays fixed and a decision rule; when the request prices a test
   it adds the cost of both arms plus fees, the balance left after the rollout, and `fits_budget`. Proposed tests never change today's allocation.
7. **Creative notes.** For video ads the agent points to the later segment with the most CTA clicks per remaining viewer and cites the timestamp window and
   segment record. For "what to keep visible" requests it cites the exact first line of the funded ad's copy. Peer ads supply ideas only (never evidence of lift).

## How comparison results are used

A completed comparison explains why a variant is chosen or rejected (for example a cheaper arm that misses the secondary limit is not funded) and is cited by ID.
It is credited to a specific element only when the record says that element is what changed; otherwise it is described as a full-ad comparison.
Peer deliveries are never funded and are not used as benchmarks unless goal, audience and window are comparable; the agent treats referenced peer extracts as context only.

## How the evaluator reviews decisions (`code/evaluation/main.py`)

It does not import the planner. It re-reads the SQLite files and, for every scored `case_id`, checks **Evidence** (trace shows retrieval with the request's cutoff; every
citation exists, is in the case's scopes and is not newer than `as_of`), **Reasoning** (every decision-metric row recomputed from raw records; no pending value marked
confirmed; analyzed comparisons exist and match; proposed-test cost / balance / `fits_budget` arithmetic) and **Decision** (client ads, eligible scopes, caps, ad limits,
shared caps, budget reconciliation, confirmed pass on the secondary limit, one block at most, and a warning if a proven placement had room while budget stayed unallocated).
`self_test.py` injects known mistakes to show the evaluator catches them. `sample_check.py` compares against the 37 worked samples (used only for checking).

## Known limits (please read)

- The agent does not look at images or watch video. Creative references come from segment metrics and catalog copy; it never describes a scene it has not seen.
- Proposed tests are generic in their design (copy first line, video opening, offer line) and do not model delivery/reporting time, so `fits_deadline` is never emitted.
- Peer-benchmark requests (about 38) are handled conservatively: peer data is cited as context, not converted into an engagement target or allocation.
- Image-crop placement requests ("only the top 76% of the photo is cleared") are not interpreted; they are allocated like any other request.
- The evaluator checks consistency with the evidence; it has no ground truth beyond the 37 samples.

## Reproducibility and cost

Fully deterministic: same inputs give a byte-identical `output.csv`. There are no model calls, so token usage and cost are zero (see `evaluation/usage_report.md`).
Scored agent traces (one JSON line per case listing every tool call and a summary of its result): `traces/agent_traces.jsonl`.
