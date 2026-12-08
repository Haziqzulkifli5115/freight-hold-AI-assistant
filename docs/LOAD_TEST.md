# Load test

200 distinct Telegram updates + 50 re-deliveries, 8 threads for intake and 8 agent workers.
Simulated model: 0.2–1.5 s latency, 30 % of calls fail with 429/500/529; 1 retry, then code template.
Flood control is on (6 messages/min per chat): extra messages wait about a minute, they are not dropped.

| Check | Result |
|---|---|
| Updates delivered (incl. duplicates) | 250 |
| Messages stored | 200 (expected 200) |
| Tickets created | 200 (expected 200) |
| Tickets processed twice | 0 |
| Tickets still New | 0 |
| Status after processing | {'Manual reply needed': 38, 'Pending review': 162} |
| Replies queued without a person's approval | 0 |
| Model calls by status | {'error': 15, 'ok': 125} |
| Drafts from the code template (model failed) | 37 |
| Intake time | 0.6 s (404 updates/s) |
| Processing time | 70.8 s (2.8 tickets/s with 8 workers) |

Result: **PASS**
