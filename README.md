# ⚓ Freight Hold Assistant

**Turns "Why is my container stuck, and why am I paying for it?" from a 35-minute hunt into a 3-minute, evidence-backed answer, without letting a single customer's personal data reach the AI.**

Built for Selat Bestari Logistics, a fictional freight forwarder at Port Klang.
By **Haziq bin Zulkifli** · Generative AI Training, Capstone 2

---

## The problem it solves

Every forwarder knows this message:

> *"Tolong check, kenapa container saya masih tahan? Dan kenapa caj demurrage tinggi sangat?"*

Behind that one line, an operations executive has to:

- open the legacy job system;
- check the customs portal and the permit status;
- dig through hundreds of shipping-line e-mails and squint at scanned documents;
- cross-check an Excel tracker full of half-English, half-Malay remarks ("lesen eksport tunggu", "pls chase");
- work out demurrage tiers by hand.

That takes **about 35 minutes per question**, and the answer is often wrong. Meanwhile the customer waits, the money keeps ticking, and nobody can say for certain *whose fault it is*.

## What it does for you

**Ask about any shipment and get the full story in seconds.** Type a job number, a B/L, or a container number in any messy format (`HRDU 148509 0`, `hrdu-1485090`, …). The system tells you:

| You get | What it means |
|---|---|
| 🎯 **The most likely cause** | Customs query, permit, duty, document mismatch, D/O hold, congestion, haulier, rolled cargo, VGM, …, with a confidence level |
| ⚖️ **Who is responsible and who pays** | Consignee, shipper, carrier or the company itself, straight from the company's D&D policy |
| 🕒 **A clean timeline** | Every event from ETA to empty return, each one traceable to its source |
| 🔍 **The evidence** | The exact e-mail, tracker cell, customs record or scanned page behind each claim |
| 💰 **Demurrage & detention to the cent** | Per container, per tariff tier, split by cause. **It matches all 39 real carrier invoices exactly** |
| 📄 **Document mismatches** | A consignee or weight that differs between the B/L, invoice and packing list, even on rotated, blurry scans |

**It answers your customers on Telegram, safely.** A customer messages your Telegram bot and the assistant drafts a short, polite reply in English or Malay. The reply comes with its sources: the evidence, and the exact page of the company procedure it follows.

**A person always approves before anything is sent.** Edits are recorded. Anything risky goes straight to a human with the reason stated. That covers:
- an unknown sender;
- another customer's shipment;
- a dispute, a waiver request or a legal threat;
- a vague question;
- an attempt to trick the bot.

**Your team gets a knowledge assistant.** Ask *"Who pays D&D when customs examines a container?"* and get the answer with a clickable citation that opens the procedure PDF **at the right page**. Answers come only from the current version of each procedure, and past cases are clearly marked as history, never as rules.

**Nothing falls through the cracks.**
- An in-app counter shows the drafts waiting for approval.
- An e-mail reminder goes out once a draft has waited too long: one per ticket, even across restarts.
- A supervisor dashboard shows response times, overdue tickets, the most common causes and who approved what.

## Demo video


https://github.com/user-attachments/assets/06d715ae-98fd-422e-8aed-0b1697aaacd4



## Why you can trust it

**🧠 The AI writes; the code decides.** Causes, payers, day counts and every ringgit are worked out by transparent rules taken from the company's own policies. The AI only turns those facts into friendly wording. Every draft is then checked before a human sees it: sources must exist, every amount must match the calculation, and no promises of waivers or dates are allowed.

**🔒 Privacy by design (PDPA).** Names, IC numbers, phone numbers and e-mails are replaced with tokens *before* anything reaches the AI or the search index. A guard refuses any request that still contains personal data. ID-card scans are detected and locked away, and images never leave the machine. Only staff can see real names, and every reveal is logged.

**Leak test: 0 leaks** across 1,750 texts and every stored prompt, answer and log.

**🙋 It admits what it doesn't know.** When the evidence is thin or contradictory, it says *"not enough evidence"* or flags the conflict instead of guessing. Examples: a tracker remark that contradicts the permit record, an e-mail carrying the wrong job number, a carrier notice that hides a roll.

## Results

| Measure | Result |
|---|---|
| Correct cause on 33 unseen test shipments, including 14 deliberate traps | **33 / 33** |
| D&D days and amounts vs real carrier invoices | **39 / 39** |
| Right decision (draft vs hand to a person) on 20 test messages | **20 / 20** |
| Right procedure section found (hybrid search) | **15 / 16** |
| Personal-data leaks | **0** |
| Time from customer message to ready draft | **1.0 s** (median, measured) |
| Staff review time per reply | **2.8 min** (median, measured) |
| AI cost per customer message | **$0.00032**, under $1 a month |

## Architecture

```
exports + company files --(clean, OCR, link)--> evidence store --> evidence engine (rules) --+
procedures + closed cases --(MASK)--> local search index ---------------------------------+--> masked facts --> OpenAI --> validator --> draft
Telegram --> worker --(MASK)--> ticket ---------------------------------------------------+                                          |
staff app (roles) <-- evidence, citations, draft <------------------------------------------------------------------------------------+
   approve --> outbox --(real names restored only at send time)--> Telegram       privacy boundary: only masked text leaves the machine
```

The full diagram, component list and what is done by code, by the AI or by a person are in [docs/DESIGN.md](docs/DESIGN.md).

**Built and working:** data cleaning and linking, OCR with rotation and bundle splitting, the cause/timeline/evidence engine, the D&D calculator, mismatch detection, RAG with page-level citations, the privacy gateway with its token vault and image redaction, Telegram (simulator and real bot), roles, approval, reminders, the staff chatbot, the dashboard, the leak test, the load test and the evaluation.

**Designed only:** automatic retention purge, prompt caching and the Batch API, customer self-verification in the bot, production hosting (HTTPS, SSO).

## How to run

1. **Prerequisites:** Windows/macOS/Linux, Python 3.10+, and Docker Desktop for the course system and Telegram simulator. Tesseract is optional, because OCR results for the provided scans are cached.
2. **Install:**
   ```
   python -m venv .venv
   .venv\Scripts\activate            (macOS/Linux: source .venv/bin/activate)
   pip install -r requirements.txt
   ```
3. **Settings:** copy `.env.example` to `.env`. Set `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL` and the Telegram settings, and set `FHA_VAR_DIR` to a folder outside cloud-synced storage.
4. **Data:** place this folder inside the course folder, next to `exports/` and `company_files/` (or set `FHA_DATA_DIR`). No data is included in this repository.
5. **Check everything:** `python scripts/check_setup.py`
6. **Build the data and accounts:** `python scripts/setup.py`. It creates admin, supervisor, ops1 and ops2 with random passwords printed once; `scripts/reset_password.py` sets new ones.
7. **Start:** run `system_start.bat` in the course folder, then `run_all.bat` (document server, worker, web app). Open http://localhost:8501.
8. **First use:** as admin, open *Telegram links* and import the verified contact list. Then message the bot and approve the draft as ops1 or supervisor.
9. **Real Telegram:** set `TELEGRAM_API_BASE=https://api.telegram.org` with your BotFather token, then link your own chat id as admin. Use made-up data only.
10. **Checks:** `python tests/test_core.py`, `python scripts/leak_test.py`, `python scripts/evaluate.py`, `python scripts/load_test.py`

## See it in action

A customer writes on Telegram: *"Tolong check, kenapa container IM260036 masih tahan?"*

In about one second, the reviewer sees:

- **Cause:** duty and tax payment pending. **Responsible:** consignee. **Procedure:** SOP-IMP-05.
- **Evidence:** the customs e-mail of 20 Aug ("Import duty and SST payable; release only after payment") and the K1 approval of 22 Aug.
- **Timeline:** K1 submitted 14/08 → ETA 16/08 → Northport congestion advisory 18/08 → discharged 19/08 → duty demand 20/08 → released 22/08 → gate out 28/08 → empty returned 30/08.
- **D&D:** a 40ft box at 6 chargeable days = 5 × RM160 + 1 × RM260 = RM1,060, plus a 20ft box at RM600. **Total RM1,660, exactly the carrier's invoice.**
- **Who pays:** duty, 2 days RM553.33, paid by the consignee. Port congestion, 4 days RM1,106.67, claimable from the carrier. The system also spots the RM830 waiver credit note already posted.
- **Sources:** SOP-IMP-05 v3 s.6 p.3 and POL-01 v2 s.3 p.2, each opening the PDF at that page.
- **Draft:** a short Malay reply. The reviewer checks it, clicks **Approve and send**, and it arrives in the customer's Telegram.

## Roles

| Role | Can |
|---|---|
| Operations executive | Own and unassigned tickets, evidence and citations, approve / edit / reject, shipment lookup, reveal names (logged), staff assistant |
| Supervisor | Everything above for all tickets, plus the overdue view, reassignment, the dashboard and the audit log |
| Admin | Users and roles, Telegram chat links, publishing new procedure versions, the audit log. **Cannot approve replies or see real names.** |

Every permission is checked on the server, so a hidden button is never the only protection.

## Procedures, cases and citations

- **Current versions only:** only the current version of each procedure (from `PROCEDURE_REGISTER.csv`) is searched, so superseded copies can never be cited.
- **Page-level chunks:** procedures are split by numbered section with page numbers, and every citation opens that exact page.
- **Cases are history, not rules:** the 180 closed cases are searched separately, shown only as history, and flagged when they show bad practice or are incomplete.
- **Masked before indexing:** personal data is removed before anything is indexed. The embeddings are multilingual and computed locally, so Malay questions work too.
- **Hybrid search:** combines meaning-based and keyword search, and says *"No matching procedure or case"* when nothing fits. The comparison is in [docs/EVALUATION.md](docs/EVALUATION.md).

## Privacy and PDPA

- **Data map:** a personal data map covering the party master, e-mails, Excel, text PDFs and scanned images: handwriting, signatures and ID cards.
- **Privacy gateway:** dictionary, patterns, context rules for unseen names, OCR line removal and image redaction. A token vault stays on the company machine.
- **Cross-border transfer:** only masked text goes to the OpenAI API, which does not train on API data and keeps logs up to 30 days. Telegram replies are approved and limited to the customer's own shipment.
- **Governance:** retention schedule, breach plan (72 hours to the Commissioner), access control, human review and a DPIA.

Full details: [docs/PRIVACY.md](docs/PRIVACY.md) · leak test: [docs/LEAK_TEST.md](docs/LEAK_TEST.md)

## Security, load and AI harness

- **Security:** hashed passwords with lock-out, server-side roles, secrets only in `.env`, and prompt-injection defence (untrusted input, no AI tools, decisions in code, validated output). Safe file handling and a full audit log.
- **Load:** idempotent queue and outbox, rate limits, caching, timeouts, retries, and a code-template fallback when the AI is slow or down. **Load test:** 250 deliveries against a deliberately flaky AI, with none lost and none answered twice.
- **AI harness:** versioned prompts, structured JSON output, validation, a leak guard, and tracing of every call.

Details: [docs/SECURITY_LOAD_HARNESS.md](docs/SECURITY_LOAD_HARNESS.md) · [docs/LOAD_TEST.md](docs/LOAD_TEST.md)

## Time saved

| Step | Before (min) | After (min) |
|---|---|---|
| Identify the shipment | 1 | 0 |
| Job system, customs portal, permits | 7 | 0 |
| E-mails, scans, tracker | 13 | 0 |
| Procedure lookup | 3 | 0 |
| D&D calculation | 6 | 0 |
| Write the reply | 4 | 0.02 |
| Review, edit, approve | 1 | 2.8 (measured) |
| **Total** | **35** | **≈ 2.8** |

**About 32 minutes saved per question (92 %).** Assumptions and method: [docs/TIME_SAVED.md](docs/TIME_SAVED.md).

## Cost

The model is OpenAI `gpt-6-luna`, at $0.10 per million input tokens and $0.50 per million output tokens (OpenAI API pricing, checked 8 Dec 2026). **Measured:** 1,676 input and 747 output tokens per draft, $0.00032 per customer message. Embeddings and OCR run locally for free.

At 50 messages and 100 staff questions a day, that is **about $0.04 a day, under $1 a month**. Details: [docs/COST.md](docs/COST.md).

## Evaluation

The test set has 45 labelled shipments (33 held out, 14 with traps), 39 real D&D invoices, 19 retrieval questions in English and Malay, and 20 customer messages, including injections, disputes and strangers. The results are in the table above.

The full report, with every error found and how it was fixed, is in [docs/EVALUATION.md](docs/EVALUATION.md).

## Assumptions, risks and limits

- **Business rules:** D&D day counting, hold days, roll vs cut-off and the other rules are written down in [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md).
- **Don't trust the answer blindly when:**
  - the confidence is low;
  - a note says the evidence conflicts;
  - the D&D clock is still running;
  - a document is a poor scan or only weakly linked.

  Most of these go to a person automatically.
- **New e-mail wording:** the rules know this company's e-mail templates. New wording falls back to "not enough evidence", never to a wrong cause.
- **Poor scans:** about 37 scans are too poor to read. They are flagged, and OCR-read mismatches are marked "verify".
- **Unusual names:** an unusual name could slip past the masker. The leak guard and human review are the backstops.

## Improvement plan

**1. Close the prototype's gaps**
- **New e-mail wordings:** an "unknown e-mail" queue where staff label new wordings, which grows a training set for a small local classifier (about 1 week).
- **OCR:** a re-scan request workflow and better OCR on a local GPU (about 1 week).
- **Accuracy tracking:** two operations staff label 100 real questions a month, so accuracy is tracked by cause.
- **Production:** Postgres instead of SQLite, SSO and HTTPS, the worker running as a service, and an automated retention purge.

**2. Fix the root cause in how the company works** (the biggest win)
- **Record why, not just "HLD":** record the cause as a code plus start and end dates when a hold begins. D&D splitting then needs no inference at all.
- **Structured feeds:** ask carriers and brokers for structured status feeds instead of free-text e-mails, and stop scanning documents that already exist digitally.
- **Collect less personal data:** no ID-card copies by e-mail, role addresses instead of personal mobiles, and haulier references instead of driver IC numbers on D/Os.
- **Replace the Excel tracker:** a status dropdown instead of free-text remarks, so remarks cannot go stale.

**3. Rollout order**
1. Cause codes in the job system (2–4 weeks, IT and operations).
2. A 4-week pilot with two executives, measuring time and accuracy (AI cost under RM5 a month).
3. Telegram rollout with call-back verification of chats.
4. Carrier and broker feeds (months, depending on the partners).

The DPO signs off the DPIA before step 3.

## AI assistance

Claude (Anthropic) was used as an AI coding assistant to help write code and documentation; I directed, reviewed and tested the work. It worked only with the course's fictional data, and the running system sends only masked text to the model.

## License

MIT — see [LICENSE](LICENSE).
