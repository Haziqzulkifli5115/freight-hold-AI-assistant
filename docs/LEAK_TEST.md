# Leak test report

Known personal-data values checked: NAME 47, PHONE 596, EMAIL 176, NRIC 33

## 1. Gateway coverage (text masked, then searched)

| Source | Items | Items with a leak after masking | Leak types |
|---|---|---|---|
| e-mail bodies | 575 | 0 | - |
| e-mail signatures | 575 | 0 | - |
| tracker remarks + contacts | 94 | 0 | - |
| OCR text of scans (non-ID) | 209 | 0 | - |
| text PDFs | 279 | 0 | - |
| customer messages (samples) | 12 | 0 | - |
| adversarial messages | 6 | 0 | - |

## 2. Stored artefacts (what was sent to / returned by the model, the index, the app DB)

| Artefact | Items | Items with personal data |
|---|---|---|
| model traces: input | 11 | 0 |
| model traces: output | 11 | 0 |
| LLM cache | 4 | 0 |
| search index chunks | 287 | 0 |
| customer messages stored | 16 | 0 |
| drafts | 6 | 0 |
| outbox (stored form) | 3 | 0 |
| ticket analysis + sources | 16 | 0 |
| audit log | 103 | 0 |

## 3. ID-card copies

- ID-card scans detected: **9** (flagged `sensitive`, never linked as evidence: 0 links)
- ID numbers from those cards found in the index: **0**; in model traces: **0**
- Images are never sent to the model; only masked text is. Staff can view a redacted image (`privacy.redact_image`).

## Result: **PASS**

Residual leaks in gateway coverage (before anything is sent; the LLM leak guard blocks these requests): none

Values are never printed; hashes identify them for follow-up.