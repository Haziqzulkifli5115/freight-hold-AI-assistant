# Design document

## 1. Users and the questions they ask

| Who | Asks / does | Today |
|---|---|---|
| Customer (consignee or shipper staff) | "Why is my container held / delayed / not shipped?", "Why was I charged D&D? Whose fault?" — on Telegram, in English or Malay | Waits for an operations executive to look it up |
| Operations executive | Answers those questions | Opens the job system, customs portal, permit status, shipping-line e-mails, scans and the Excel tracker one by one, then writes the answer from memory of the SOPs |
| Supervisor | Watches response times, approves, reassigns, handles disputes and waivers | No overview |
| Admin | Users, roles, which Telegram chat belongs to which customer, procedure documents | Ad hoc |

## 2. Flow

```mermaid
flowchart LR
  subgraph Customer side - overseas service
    TG[Telegram / simulator]
  end
  subgraph Company machine - personal data stays here
    W[worker.py<br/>getUpdates, queue, outbox, reminders]
    PG[Privacy gateway<br/>mask / token vault]
    ENG[Evidence engine<br/>cause, timeline, D&D, mismatches<br/>plain code]
    RAG[Masked search index<br/>current procedures + closed cases<br/>local embeddings]
    DB[(evidence.db<br/>cleaned + linked exports)]
    APP[(app.db<br/>tickets, drafts, audit, traces)]
    V[(vault.db<br/>token -> real value)]
    UI[Streamlit staff app<br/>roles checked on the server]
    SMTP[SMTP reminders<br/>no customer data]
  end
  subgraph Cloud model - masked text only
    LLM[OpenAI API gpt-6-luna<br/>words the draft / chat answer<br/>provider is a setting]
  end
  EXP[exports/ + company_files/<br/>reports, SE16, Excel, e-mails, PDFs, scans] -->|ingest.py + OCR| DB
  EXP -->|mask before indexing| RAG
  TG -->|customer message| W -->|mask| PG --> APP
  W --> ENG --> DB
  W --> RAG
  ENG -->|masked facts, ids only| LLM
  RAG -->|masked sections| LLM
  LLM -->|JSON draft| VAL{validate:<br/>sources, amounts,<br/>promises, PII}
  VAL -->|ok| APP
  VAL -->|fail twice| TPL[code template] --> APP
  APP --> UI
  UI -->|approve / edit / reject| APP
  APP -->|approved only| W -->|unmask at send time| TG
  V -.->|staff re-identification only| UI
  W --> SMTP
```

The privacy boundary is the arrow into **Cloud model**: only text that has passed the privacy gateway
and the leak guard in `fha/llm.py` crosses it. Images never cross it.

**What is new:** everything inside "Company machine" except the export files; the legacy job system
is used only as a source of exports (display-only, no database access).

## 3. What is done by plain code, by AI, and by a person

| Step | Who | Why |
|---|---|---|
| Parse legacy reports, SE16, Excel, e-mails; normalise container numbers, dates, comma decimals | Code | Deterministic and testable |
| OCR of scans (rotation, deskew, contrast fixes), bundle splitting, document typing, field extraction | Code (Tesseract) | Local; scans can hold personal data and ID cards |
| Link records by job, B/L, container, declaration no., permit no., invoice ref | Code | Exact keys; conflicts are flagged, not guessed |
| Classify e-mails into event kinds (customs query, permit, roll notice, ...) | Code (rules) | The e-mails are templated; rules are explainable and free |
| Pick the most likely cause, responsible party, timeline | Code (weighted evidence + rules from POL-01/SOPs) | A cause must be traceable to evidence; an LLM could invent one |
| D&D days, tiers, split by cause and party | Code | Required by POL-01 s.2.4 ("never estimated by an assistant") |
| Document mismatch (consignee, weight, packages, quantity) | Code with tolerance rules | Cosmetic vs real differences need fixed thresholds |
| Search procedures and cases by meaning | Local embeddings + keyword (hybrid) | Staff and customers phrase things differently, in two languages |
| Word the customer reply from masked facts; answer staff questions from retrieved sections | **AI (OpenAI gpt-6-luna)** | Natural, short, bilingual wording is what the model is good at |
| Check the model's output (sources, amounts, promises, PII) | Code | The model is never trusted blindly |
| Decide draft vs manual hand-over; who may receive what | Code | Policy (POL-02) and PDPA, not a model decision |
| Approve / edit / reject and send | **Person** | Nothing reaches a customer without approval |
| Link a Telegram chat to a customer | **Admin** | Identity verification is a human control |

## 4. Data linking

```
LEGACY_JOB_LIST (job, type, customer[23 chars], B/L, vessel, ETA/ETD, status)
   ├── customer name ──fuzzy prefix match──> SE16_PTYMST.party_id ──> telegram_contacts.party_id (ownership)
   ├── job ──> LEGACY_CONTAINER_LIST (containers, discharge / gate / empty-return dates)
   ├── job ──> LEGACY_CHARGES (DEM / DET / STO / credit notes)
   ├── job ──> SE16_CUSREF (K1/K2 status, dates, HS code) ──form no.──> scanned K1/K2
   ├── job ──> SE16_PRMMST (permits) ──permit no.──> scanned permits
   ├── job ──> Ops_Tracker.xlsx (6 sheets, header mapping per sheet)
   ├── job / B/L / container (any format) / vessel+voyage / vessel+customer ──> e-mails
   │        (conflict check: job no. in subject vs containers in body; e-mail domain vs owner)
   └── B/L / job / container / declaration / permit / invoice ref (via packing list) ──> PDFs
            (last resort, marked weak: consignee + date near ETA; weak links are not used for mismatches)
```

Coverage after cleaning: 100 jobs, 167 containers, 693 charge lines, 575 e-mails (548 job links,
16 e-mails flagged as mislabelled), 497 documents split from 474 PDFs (411 linked, 9 ID-card copies
quarantined), 287 masked search chunks. Assumptions are listed in [ASSUMPTIONS.md](ASSUMPTIONS.md).

## 5. Why not let the model do everything?

- **Correctness:** causes and money must be traceable. Templated carrier/customs e-mails are classified
  exactly by rules; a model would add variance and hallucination risk for no gain.
- **Privacy:** the less the model sees, the less can leak. It receives only masked facts with ids.
- **Cost and resilience:** the engine works without the model. If the API is slow or down, drafts are
  still produced from a code template, and the staff chatbot shows the retrieved sections with citations.

## 6. Components (source)

| File | Purpose |
|---|---|
| `fha/ingest.py`, `fha/ocr.py`, `fha/util.py` | Cleaning, OCR, linking |
| `fha/rules.py`, `fha/engine.py`, `fha/dd.py`, `fha/mismatch.py` | Causes, timeline, D&D, mismatches |
| `fha/privacy.py` | Masking, token vault, image redaction, PII detectors |
| `fha/rag.py` | Masked index, hybrid search, citations |
| `fha/llm.py` | The only door to the model: leak guard, rate limit, retries, cache, tracing |
| `fha/agent.py` | Customer-message agent (draft or manual) + output validation |
| `fha/tickets.py`, `fha/auth.py`, `fha/db.py` | Tickets, approval, outbox, reminders, roles, audit |
| `fha/chatbot.py` | Read-only staff chatbot |
| `app.py` | Streamlit staff screens |
| `scripts/worker.py` | Telegram polling, agent queue, sending, reminders |
