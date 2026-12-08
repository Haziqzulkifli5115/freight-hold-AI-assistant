# Cost estimation per run

## Model and price
- Model: **OpenAI `gpt-6-luna`**: **$0.10 per million input tokens, $0.50 per million output tokens**
  (cached input $0.01). Source: OpenAI API pricing (developers.openai.com/api/docs/pricing), checked 8 Dec 2026.
- The provider and model are settings (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_PRICE_IN_PER_MTOK`, `LLM_PRICE_OUT_PER_MTOK`);
  Claude Haiku 5.5 has the same list price ($0.10 / $0.50) and also works.
- Embeddings: **$0** — computed locally (fastembed multilingual MiniLM). OCR: $0 (local Tesseract).

## Measured on the prototype (`python scripts/reports.py cost 50 100`, 8 Dec 2026)
| Call | Calls | Avg tokens in | Avg tokens out | Avg cost USD | Avg latency |
|---|---|---|---|---|---|
| Customer reply draft | 3 | 1,676 | 747 | $0.000541 | 6.8 s |
| Setup check (tiny prompt) | 6 | 243 | 54 | $0.000051 | 2.9 s |

- Model calls per drafted message: 0.60 — manual hand-overs, "no hold" replies and cache hits need no call.
- **Cost per customer message: $0.00032** (measured).
- The output is longer than planned (747 vs ~200 tokens) because the model also spends tokens on reasoning; it is still cheap.

## Staff chatbot question (estimate until measured)
Prompt ≈ 900 input tokens (system 840 chars + ≈ 2,300 chars of retrieved sections); output ≈ 400 tokens incl.
reasoning → (900 × 0.10 + 400 × 0.50) / 1,000,000 = **$0.00029**. Measure by asking 5 questions on the Staff
assistant page and re-running the report.

## Per day at expected volume
Volume: the exports show 100 jobs in ~5.5 months and ~90 customer "where is my container" e-mails; Telegram
makes asking easier. Assumed **50 customer messages** and **100 staff chatbot questions** per working day.

| Item | Per day | Per month (22 days) |
|---|---|---|
| 50 customer messages × $0.00032 (measured) | $0.016 | $0.35 |
| 100 chatbot questions × $0.00029 (≈ 30 % cache hits → 70 calls) | $0.020 | $0.45 |
| **Total** | **≈ $0.04** | **≈ $0.80** |

The earlier plan estimated $0.0003 per customer message; the measured $0.00032 is within 7 %.
Even at 10× the volume the cost stays below $0.50 a day.

## How the cost is kept low
1. Code does the expensive thinking (cause, timeline, D&D); the model only words the reply.
2. Manual hand-overs and no-hold replies make no model call.
3. Small, minimised prompts (masked facts, only the needed SOP sections, 3 cases at most).
4. Validated answers are cached (`llm_cache`); OCR and embeddings are cached locally.
5. Cheapest capable model; further options: OpenAI cached input ($0.01/MTok) for the fixed system prompt and the Batch API for non-urgent work.
