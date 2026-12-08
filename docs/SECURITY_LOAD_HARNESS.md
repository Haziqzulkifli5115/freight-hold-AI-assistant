# Security, load management and AI harness

## Security
| Control | Where |
|---|---|
| Sign-in: PBKDF2-SHA256 (240k iterations, per-user salt), lock-out 10 min after 5 failures, 30-min idle sign-out, account re-read on every page so a disabled user is out at once | `fha/auth.py`, `app.py` |
| Role-based authority **checked on the server**: every service function calls `auth.require(user, perm)`; screens only reflect it. Tests call the functions directly with the wrong role and expect `Forbidden`. | `fha/auth.py`, `fha/tickets.py`, `tests/test_core.py::test_roles_enforced_on_server` |
| Ticket visibility: ops see own + unassigned; supervisor all; admin none; a hidden ticket id returns "not visible" | `tickets.visible_filter` |
| Secrets: API key, bot token in `.env` only (git-ignored, `.env.example` has placeholders); the token is never logged (`telegram.safe_token_hint`) | `fha/config.py` |
| Prompt injection (customer messages, e-mails, documents): input is masked and wrapped as `<customer_message>` data; the prompt forbids following it; the model has **no tools** — it cannot approve, send or read data; decisions (draft/manual, recipient, cause, amounts) are made in code; obvious injection attempts are flagged and handed to a person; model output is validated before use | `fha/agent.py`, `prompts/` |
| Safe file handling: procedure upload accepts only `%PDF` files ≤ 20 MB with a sanitised file name; doc server serves only PDFs under three folders, blocks path traversal, binds to 127.0.0.1; e-mails are parsed as text only (no attachment execution) | `app.py`, `scripts/serve_docs.py` |
| Audit log: sign-in/out and failures, denied actions, ticket created/drafted/manual, approvals with masked diff of edits, rejections, reassignments, sends with Telegram message id, reminders, PII reveals, chat links, user/role changes, procedure publications | `db.audit`, page *Audit log* |

## Load management
- **Intake:** Telegram long polling; the offset is stored after each update is saved, `UNIQUE(update_id)` makes re-reads harmless → no message lost, none doubled.
- **Queue:** tickets are claimed with a lease (`claim_next`) by a pool of 4 workers; status changes are guarded (`... WHERE status='New'`), max 3 attempts.
- **Outbox:** `UNIQUE(ticket_id)` + claim (`queued → sending`) → a reply is sent once; failures retry up to 5 times.
- **Rate limits:** model calls per minute across processes (`LLM_MAX_CALLS_PER_MIN`, sliding window in SQLite); per-chat flood control (`CUSTOMER_MSG_PER_MIN`): extra messages wait, they are not dropped.
- **Caching:** identical masked requests are served from `llm_cache` (only after validation); OCR results cached by file hash; the search index is built once.
- **Timeouts / retries / degradation:** 30 s timeout, retries with back-off on 408/429/5xx/529; if the model is still unavailable or its output fails validation, a **code template** draft is produced from the same facts, and the staff chatbot shows the cited sections themselves.
- **Load test** (`scripts/load_test.py`, results in [LOAD_TEST.md](LOAD_TEST.md)): 200 updates + 50 re-deliveries, 8 threads, a simulated model with 0.2–1.5 s latency and 30 % errors → 200 messages, 200 tickets, 0 processed twice, 0 left in New, 0 replies without approval; failed model calls fell back to templates.

## AI harness
| Part | How |
|---|---|
| Prompts | Versioned text files in `prompts/` (`# version: n`); the version is stored with every trace and draft |
| Tool calls | None given to the model on purpose; retrieval and evidence gathering are done by code before the call |
| Retrieval | Hybrid (local embeddings + BM25, reciprocal-rank fusion), current procedures only, thresholds for "no match" |
| Structured output | The model must return JSON (`reply`, `language`, `used_sources`, `notes_for_reviewer`) |
| Validation / guardrails | cited ids exist; every RM amount equals a computed amount; no waiver/refund/date promises (POL-02 s.3); no personal data; no unknown name tokens; length limits. Staff chatbot: every `[P#]/[C#]` citation must be a retrieved source, `NO_MATCH` honoured |
| Retries and fallbacks | one corrective retry with the validation errors; then code template; invalid outputs are removed from the cache |
| Leak guard | request refused if any PII detector or vault value fires |
| Tracing | `traces` table: id, time, purpose, prompt version, model, masked input/output, tokens in/out, latency, cost, status (`ok`/`error`/`blocked`/`unavailable`), cache hit; the trace id is shown on the draft |
