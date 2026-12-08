# Privacy Design Note and DPIA

Teaching exercise, not legal advice. All data in the project is fictional but is handled as real personal data.
Sources are listed at the end (checked December 2026).

## 1. Personal data map

| Source | Personal data found | Sensitive? | Where it goes in this system |
|---|---|---|---|
| `SE16_PTYMST.txt` (party master) | contact names, mobile numbers, e-mails, addresses, **NRIC numbers** (sole proprietors), company reg. numbers | NRIC = high risk | `evidence.db` (local) and the token vault; **never** sent to the model; never indexed |
| `telegram_contacts.csv` | chat id ↔ person, name, phone | yes | admin import → `telegram_links` (chat id + party id only) |
| `Ops_Tracker.xlsx` | staff names (PIC), customer contact name + phone (AUG sheet), free-text remarks | medium | `evidence.db`; remarks masked before any use |
| `LEGACY_*` reports | customer names (truncated) | low | `evidence.db` |
| `emails/*.eml` | sender/recipient names and addresses, greetings ("Dear Rajendran"), signatures with mobile numbers, names inside forwarded text | medium | `evidence.db`; only masked excerpts leave it |
| Text PDFs (B/L, invoice, PL, K1/K2, DO, permits) | contact names + phones, signatories, **driver name + NRIC + vehicle plate** (D/O), bank account numbers, reg. numbers | NRIC = high | text kept locally; never sent raw |
| Scanned PDFs (images) | the same, plus **handwritten notes** ("pls call <name> <phone>"), **signatures**, **ID-card copies** (9 found: photo, name, NRIC, address) | ID cards = highest | OCR text local; ID cards quarantined (`sensitive=1`), never linked, indexed or sent; images never sent anywhere |
| `closed_cases/*.pdf` | customer contact name, phone, e-mail in some cases; handler names | medium | masked **before** embedding; raw PDF only via the local doc server |
| Customer Telegram messages | anything the customer types (names, IC numbers, phones) | can be high | masked at intake; raw text not stored |
| Staff accounts | name, work e-mail, password hash | low | `app.db` |

## 2. Privacy gateway (built: `fha/privacy.py`)

Everything that can reach the model or the search index passes `mask()`. Values are replaced by stable
tokens (`[PERSON_12]`, `[PHONE_3]`, `[NRIC_1]`, `[EMAIL_5]`, `[BANKACC_1]`, `[REGNO_2]`, `[PLATE_4]`,
`[PARTY_P1007]`); the token ↔ value map is kept only in `var/vault.db` on the company machine.

| Input type | How it is handled |
|---|---|
| Structured fields | The party master, tracker contacts and Telegram contacts are never put in a prompt. Only job numbers, dates, codes and computed amounts are. |
| Free text (e-mails, remarks, cases, customer messages) | 1) dictionary of every known name / phone / e-mail from the company's own records, incl. given names used in greetings; 2) patterns: NRIC (`######-##-####`, `IC: ############`), phones (MY + international), e-mails, bank accounts, reg. numbers, vehicle plates; 3) context rules for **unseen** names: after *Dear, Hi, Attn, Contact, Signed, Driver, call, I am, my name is, Encik, Puan, Mr/Ms* and Malay patronymics (*bin, binti, a/l, a/p*). |
| OCR text | everything above plus **line removal** after handwriting / signature / ID cues (`pls call`, `Driver`, `IC`, `Tel`, `Signed`, `officer`, `Vehicle`), fuzzy NRIC and fuzzy phone patterns for garbled OCR (`$70718-00-9882`, `012-555 sags`). |
| Images | Never sent to any model. ID-card scans are detected (`IDENTITY CARD / KAD PENGENALAN`) and quarantined. For staff viewing, `redact_image()` blacks out personal data, handwriting and signatures (demo: `scripts/redact_demo.py`). |
| Customer messages | masked at intake (`tickets.intake`); the raw text is not stored. Staff see it again through the vault. |

### What the AI must never see — and how it is proven
- NRIC / ID-card images or numbers, phone numbers, e-mail addresses, personal names, bank accounts, the party master.
- **Proof 1 (runtime):** `fha/llm.py` scans every request with the PII detectors and the vault values and **refuses to send** it if anything is found (`LeakBlocked`, traced as `blocked`).
- **Proof 2 (test):** `scripts/leak_test.py` masks every e-mail, remark, OCR page, text PDF, sample and adversarial message and searches the result for every known value; it also scans all stored model inputs/outputs, the cache, the index, tickets, drafts, outbox and audit log. Result: **PASS** — see [LEAK_TEST.md](LEAK_TEST.md).
- **Proof 3:** ID numbers from the 9 ID cards appear in neither the index nor any trace (checked by the same script).

## 3. Data minimisation
The model receives only: job number, direction, carrier, status code, dates, the cause label and party,
2–3 masked evidence excerpts, the last timeline events, computed D&D lines, the relevant SOP sections and
up to 3 masked closed cases, and the masked customer message. No customer name, contact or address is
needed to explain a hold, so none is sent. The staff chatbot sends only the masked question and the
retrieved masked sections.

## 4. Cross-border transfer
| Flow | What leaves Malaysia | Why it is allowed | Safeguards |
|---|---|---|---|
| OpenAI API (`gpt-6-luna`, US) | masked text only: shipment codes, dates, amounts, procedure text, masked customer question | After the leak guard there is no personal data in the payload, so s.129 PDPA is not engaged for these calls. As a fallback position, s.129 (as amended in 2024) allows transfers to places with substantially similar law or adequate protection, or on another basis such as consent or contract necessity, and the CBPDT Guideline asks for a transfer impact assessment (TIA). | leak guard blocks any request with PII; tokens are meaningless without the local vault; API data is not used for training by default and abuse-monitoring logs are kept up to 30 days (OpenAI API data controls; Zero Data Retention can be requested); TLS; key in `.env` only |
| Telegram (overseas service) | the approved reply text and the customer's own messages | The customer chose Telegram and sends their own data through it; replies are needed to perform the service the customer asked for (contract necessity) | replies contain shipment facts only, no third-party data; only to chats an admin verified; nothing sent without approval; POL-02 s.3.4 |
| Embeddings | nothing | computed locally (fastembed / LSA) | — |

**Transfer impact assessment (short):** recipient OpenAI (US). Data: masked operational text, no direct
identifiers; re-identification needs the local vault, which never leaves the company. Risk of harm to
individuals: low. Residual risk: an unknown name the masker misses inside free text (mitigated by context
rules, the leak guard and human review). Telegram: messages are processed by an overseas provider outside
the company's control; we limit content to what the customer needs and tell customers in the bot's
first-contact notice that Telegram is an overseas service. Review the TIA when the model, provider or data changes.

## 5. Re-identification
Staff screens show masked text by default. A role with `pii.reveal` (operations, supervisor) can switch
"Show real names", which calls `tickets.reveal()` → `privacy.unmask()` and writes `PII_REVEAL` to the audit
log. The outgoing Telegram reply is unmasked only at the moment of sending (`tickets.send_outbox`). Admins
cannot reveal. The model never receives the vault.

## 6. Logs, retention, deletion
| Store | Content | Retention (proposal) |
|---|---|---|
| `var/evidence.db`, `var/ocr_cache/` | raw cleaned exports, OCR text | rebuilt from the exports; delete with the exports per the company's records schedule (e.g. 7 years for customs records), keep outside OneDrive / cloud sync (`FHA_VAR_DIR`) |
| `var/vault.db` | token ↔ real value | as long as tickets that use it; purge tokens older than 2 years with the tickets |
| `var/app.db` tickets, drafts, outbox | masked text | 2 years, then delete or anonymise |
| `traces`, `llm_cache` | masked prompts/outputs | 90 days (cost and quality analysis) |
| `audit` | who did what, masked details | 2 years |
| Worker console log | ids and counts only, never message text or tokens | not persisted |

Deletion request from a data subject: find their party id → delete vault rows for their values (tokens
then can no longer be re-identified), delete their tickets/messages, re-run `setup.py` after removing them
from the source exports.

## 7. Access control
Sign-in with PBKDF2-hashed passwords, lock-out after 5 failures, 30-minute idle sign-out, roles checked in
every service function (`fha/auth.require`). Admin manages users, chats and procedures but cannot approve
or reveal. The doc server listens on 127.0.0.1 only. Secrets only in `.env` (git-ignored).

## 8. Human review of AI output
Every customer reply is a draft until a person approves it (`tickets.approve` is the only writer to the
outbox). Edits are stored as a new draft version with a masked diff in the audit log. Manual hand-over
(no draft) for unlinked chats, unclear references, other customers' shipments, weak or missing evidence,
disputes/waivers/legal threats and injection attempts.

## 9. Breach response (short)
1. Contain: revoke API key / bot token, stop the worker, disable affected accounts.
2. Assess within 24 h with the DPO: what data, how many people, is significant harm likely (e.g. NRIC, ID-card images).
3. Notify the PDP Commissioner as soon as practicable and within **72 hours** if the breach causes or is likely to cause significant harm or affects more than 1,000 people; notify affected individuals within **7 days** of that notice where significant harm is likely.
4. Preserve evidence (audit log, traces), fix the cause, rotate secrets, re-run the leak test, record lessons.

## 10. DPIA (short)
| Risk | Likelihood | Impact | Control | Residual |
|---|---|---|---|---|
| Personal data sent to the cloud model | low | high | masking + leak guard + leak test | low |
| ID card image or NRIC exposed | low | very high | quarantine, images never sent, redaction for viewing | low |
| Reply to the wrong customer | low | high | admin-verified chat links, ownership check in code, no detail to unlinked chats, human approval | low |
| Wrong cause or amount told to a customer | medium | medium | code-computed facts, validation, citations, human review, "not enough evidence" path | low–medium |
| Prompt injection via message / e-mail / document | medium | medium | untrusted input tagged, no tools that act, decisions in code, output validation | low |
| Derived data synced to cloud storage (OneDrive) | medium | medium | `FHA_VAR_DIR` outside synced folders | low |
| Excessive retention | medium | low | retention schedule above | low |
| Staff misuse of re-identification | low | medium | role-limited, audited | low |

A DPO (required by the 2024 amendments for controllers above the guideline's thresholds) should sign off
this DPIA and the TIA before go-live.

## Sources
- Personal Data Protection Act 2010 (Act 709) and Personal Data Protection (Amendment) Act 2024 (Act A1727): phased commencement 1 Jan, 1 Apr and 1 Jun 2025 (data processors under the Security Principle, removal of the whitelist for cross-border transfer, DPO, breach notification, portability). Baker McKenzie, *Malaysia: PDPA Amendment Act 2024 to come into force* (2025); Mayer Brown, *Key amendments to Malaysia's PDPA and the launch of Cross-Border Transfer Guidelines* (25 Jul 2025).
- PDP Commissioner, *Guideline on Data Breach Notification* (Feb 2025): 72 hours to the Commissioner, 7 days to data subjects; CMS / DLA Piper / Chambers summaries (2025–2026).
- PDP Commissioner, *Guidelines No. 03/2025 on Cross-Border Personal Data Transfer* (TIA); *Guideline on Appointment of Data Protection Officer* (2025).
- OpenAI, *Data controls in the OpenAI platform* (developers.openai.com/api/docs/guides/your-data): API data not used for training unless opted in; abuse-monitoring logs retained up to 30 days; Zero Data Retention for approved customers.
