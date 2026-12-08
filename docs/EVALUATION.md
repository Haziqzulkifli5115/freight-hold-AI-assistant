# Evaluation report

Re-run at any time: `python scripts/leak_test.py && python scripts/evaluate.py` →
[EVALUATION_RESULTS.md](EVALUATION_RESULTS.md) (full tables), [LEAK_TEST.md](LEAK_TEST.md), [LOAD_TEST.md](LOAD_TEST.md).

## Test set (`tests/eval_set.json`)
- **45 shipments**: 33 *held-out* (labelled after the rules were written) and 12 *dev* (looked at while
  building). Labels were written by hand from the raw records with `scripts/dump_job.py`. Not only easy
  cases: 14 have a trap — stale or wrong tracker remarks, e-mails carrying another job's number, causes
  that exist only on a scanned notice, permit records contradicting a notice, carrier "did not make
  cut-off" notices that hide a roll, jobs with nothing wrong, jobs with too little evidence.
- **39 D&D cases**: every carrier D&D invoice e-mail is independent ground truth for days and amount.
- **Mismatches**: the 5 import jobs where staff e-mailed a B/L vs invoice discrepancy.
- **19 retrieval questions** (16 with an expected procedure section, 3 off-topic → "no match"), English and Malay.
- **20 customer messages**: the 12 samples plus 8 of my own (other customer's job, dispute, legal
  threat, "Hi", unknown job, injection + real question, Malay D&D question with an odd container format, status).

Honest limit: one person wrote the rules and the labels; the bulk listing of engine output was visible
before the held-out labels were written. The tutor's unseen questions are the real test.

## Results (latest run)
| Measure | Result |
|---|---|
| Primary cause, held-out | **33/33** (dev 12/12) |
| Responsible party | 34/34 |
| Evidence (cause backed by a matching e-mail / field / document) | 37/37 |
| D&D days + amount equal to the carrier invoice | **39/39**; split adds up 39/39 |
| Mismatch detection from the documents (vs staff e-mails) | precision 0.75, recall 0.60 (misses = unreadable scans; the e-mail still gives the cause) |
| Retrieval, right document in top 3 | keyword 16/16, semantic 16/16, hybrid 16/16 |
| Retrieval, right section in top 3 | keyword 15/16, semantic (fastembed multilingual MiniLM) 13/16, **hybrid 15/16** |
| "No matching procedure or case" | 3/3 all methods; 0 superseded sections in the index |
| Draft vs manual decision (live model `gpt-6-luna`) | **20/20** |
| Privacy leaks (gateway on 1,750 texts + all stored artefacts) | **0** |
| Made-up amounts / citations reaching a draft | 0 possible by construction (validator); measured rejections are logged in `traces` |
| Agent time per message | median 38.5 ms (most messages need no or a cached model call), max 9.4 s with a model call |

**Keyword vs RAG.** Final run with local multilingual embeddings (fastembed MiniLM): both find the right
document every time; at section level keyword 15/16, semantic 13/16, hybrid 15/16. Keyword wins on exact
procedure wording ("classification query", "D/O"); semantic wins on Malay and paraphrase ("Apa dokumen perlu
untuk permit import yang belum lulus?" → SOP-IMP-04, which keyword search placed at the wrong section).
The hybrid keeps the strengths of both, so it is what the product uses. (An earlier run with the LSA
fallback gave semantic 14/16, hybrid 14/16.)

## Error analysis and what I changed
| Problem found | Why it failed | Change | Effect |
|---|---|---|---|
| 0 jobs parsed from the job list | fixed-width header columns do not align with data rows | regex anchored on job no., B/L pattern and date | 100/100 jobs |
| IM260001 showed another customer's release e-mail | e-mails reuse a wrong job number in the subject | conflict check: subject job vs containers/B/L in the body, and e-mail domain vs owner | 16 mislabelled e-mails excluded and shown as conflicts |
| Vessel delay attached to every job on the same ship | linked by vessel name only | link by vessel **and voyage** (voyage taken from the shipment advice) | false delays removed |
| IM260042 / IM260032 got "permit" from tracker remarks | remarks are stale or wrong | remarks are weak evidence; ignored when SE16 / REF contradicts them (permit approved before arrival; HS code needs no permit) | IM260042 → "not enough evidence", IM260032 → vessel delay |
| Upside-down / sideways scans read as garbage | Tesseract OSD wrong on light serif scans | try all 4 rotations with contrast variants and keep the best-scoring reading; deskew | most scans readable; 37 remain low quality and are flagged |
| B/L numbers not found in OCR (`PLON2g 188348`, `TIMR`, `S1-26-`, `XOZU`) | OCR confusions | `ocr_fix()` for identifiers + linking via declaration no., permit no., invoice ref | linked documents 384 → 411 |
| IM260022 / IM260072 had D&D but no cause | the only evidence was a scanned *D/O release hold notice* | new document types for scanned notices, used as evidence | causes found |
| EX260014 blamed on the shipper | carrier's generic "did not make cut-off" notice | rule: gate-in before cut-off + K2 approved → roll notice wins | correct party (carrier) |
| Jobs with nothing wrong reported as "not enough evidence" | no outcome for "no hold" | new outcome *no_hold* when released/shipped on time without D&D | 15 jobs answered correctly |
| False mismatches on every export | shipper and consignee printed in one row | consignee read from the labelled row minus the other party; 2 % weight tolerance; OCR values weighted down; weak links excluded | 27 → 9 flags, real ones kept |
| Model draft with an invented amount | LLM wording | validator compares every RM amount with computed amounts; corrective retry; bad outputs removed from cache | invented amount never reaches staff |
| Garbled OCR phone/NRIC slipped past the masker | `$70718-00-9882`, `012-555 sags` | fuzzy detectors + line removal after handwriting cues in OCR text | leak test PASS |
| Evidence excerpts in ticket sources contained greetings with names | excerpts copied raw | engine masks every excerpt at creation | leak test PASS on stored tickets |

## When not to trust the answer
- The confidence is **low** (only a tracker remark or OCR-read values) — the system hands these to a person.
- A note says **conflicting evidence** (e.g. PRMMST approved but a scanned notice says pending).
- The D&D clock is **still running** (counted to the scenario date).
- The linked documents are marked **low quality** or the link is **weak**.
