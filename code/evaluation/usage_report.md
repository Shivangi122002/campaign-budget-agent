# Token usage and cost report

Run: full dataset, 500 requests, produced by `python3 code/main.py`.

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

Non-model work for reference: 5021 local database tool calls (10.0 per request), 0.6 s wall time.
