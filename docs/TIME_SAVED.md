# Time saved per question

One customer asks "why is my container held?" or "why was I charged D&D?".

| Step | Before (minutes) | After (minutes) | After: how |
|---|---|---|---|
| Read the message, work out which shipment | 1.0 | 0.0 | ticket created and shipment resolved automatically |
| Open the job system, find the job, read status code | 2.0 | 0.0 | linked evidence store |
| Check the customs portal (K1/K2 status) | 3.0 | 0.0 | SE16 CUSREF in the evidence panel |
| Check permit status | 2.0 | 0.0 | SE16 PRMMST in the evidence panel |
| Search shipping-line, customs, customer e-mails | 6.0 | 0.0 | e-mails classified and linked, conflicts flagged |
| Open scans / PDFs, compare documents | 5.0 | 0.0 | OCR, mismatch table |
| Check the Excel tracker | 2.0 | 0.0 | tracker remark shown, contradictions flagged |
| Look up the procedure / what to tell the customer | 3.0 | 0.0 | SOP sections cited with page links |
| D&D: free time, tiers, split by cause (D&D questions) | 6.0 | 0.0 | computed in code |
| Write the reply | 4.0 | 0.02 | draft ready: median 1.0 s from message to draft (measured) |
| **Review evidence, citations and draft; edit; approve** | 1.0 (re-reading own work) | **2.8** | measured: median of 7 tickets, draft → decision |
| **Total** | **35.0** | **≈ 2.8** | |

**Time saved: ≈ 32 minutes per question (≈ 92 %).** For a pure hold question without D&D: before ≈ 29 min,
after ≈ 2.8 min (≈ 90 %). For manual hand-overs the saving is smaller (the evidence panel is still ready,
but the person writes the reply: ≈ 5–8 min).

## Assumptions
- "Before" minutes are estimates for an experienced operations executive switching between five systems;
  the README says answers are slow and often wrong, so no re-work time is added (a conservative choice).
- "After" system time is **measured** on the prototype: `scripts/evaluate.py` reports the agent time per
  message (median ≈ 7 ms without the model); add the model latency from `traces` (`python scripts/reports.py cost`).
- "After" review time is **measured** with `python scripts/reports.py time`: median 2.8 min from draft to
  decision over 7 tickets (8 Dec 2026). The mean (11.8 min) is higher because some drafts were left waiting on
  purpose to test the reminder e-mail; the median is the fair figure.
