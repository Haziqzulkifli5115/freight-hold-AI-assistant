# Assumptions (business and legal rules not stated exactly in the material)

| # | Assumption | Why / evidence |
|---|---|---|
| A1 | D&D days used = end date − start date (calendar days); chargeable = used − free days. | Matches all 39 carrier D&D invoice e-mails (e.g. discharge 19/08, empty return 30/08, 5 free → 6 chargeable). TAR-01 says free time "starts on the day of discharge". |
| A2 | Import clock: discharge → empty return. Export clock: empty pick-up (container list "GATE OUT") → full gate-in. | TAR-01 s.1.2–1.3; reproduces the legacy DEM/DET charges exactly. |
| A3 | Tiers apply per container: first `tier_days` chargeable days at the tier rate, the rest at the "thereafter" rate. | TAR-01 s.3.1; matches invoices. |
| A4 | Port storage for rolled/late export boxes: gate-in → actual sailing, minus 4 free days, RM30/RM60. | TAR-01 s.4; reproduces legacy STO lines (e.g. EX260014: 6 days, RM360). |
| A5 | "Days of the hold" (POL-01 s.2.2) = from the first record of the hold to its resolution (release e-mail / approval date / date stated in the e-mail), counted only inside the D&D clock. | POL-01 gives no counting rule for the hold itself; clipping avoids charging pre-arrival days. |
| A6 | Several causes: days are allocated in order of the cause ranking, never more than the chargeable days in total; days nobody explains are shown as "No recorded cause", never guessed. | POL-01 s.2.2 applies per cause; the sum must not exceed what was billed. |
| A7 | An export hold that made the box miss its vessel (permit, K2 query, late documents, VGM, empty shortage) counts until the full gate-in. | The box could not enter the port before the next vessel's window. |
| A8 | A carrier "did not make cut-off" notice is a consequence, not a cause. If the box was gated in before the cut-off and the K2 was approved, a roll notice (space) is the cause. | EX260014, EX260031, EX260088. |
| A9 | Vessel delay is never a D&D cause (free time starts at discharge) and is the answer only if nothing else explains the delay. | Carrier notices, SOP-IMP-08 s.6. |
| A10 | A tracker remark alone is weak evidence; remarks contradicted by SE16 / REF data are ignored and reported as conflicts. | IM260042, IM260032, IM260013. |
| A11 | An e-mail whose job number disagrees with the containers / B/L it names, or that is with a different customer's domain, is mislabelled and not used for that job. | 16 such e-mails (e.g. IM260001 vs IM260002). |
| A12 | D&D explanation questions are answered (with sources); disputes, waiver/refund requests and legal threats always go to a person. | POL-02 s.5 lists "complaints about money" as needing a person; we read a factual "why is it so high" as a question, not a dispute. |
| A13 | The chat linked to a party may see all that party's shipments (imports as consignee, exports as shipper), nothing else. | POL-02 s.1. |
| A14 | Company names (Sdn Bhd) are not personal data under PDPA but are masked anyway (data minimisation); sole-proprietor names ("Lim Siew Lan Enterprise") are personal data. | PDPA protects individuals; sole proprietorships carry a person's name. |
| A15 | "Today" is 20/11/2026; running clocks are counted to that date and marked as estimates. | README. |
| A16 | Weight differences ≤ 2 % and spelling/case/punctuation differences are cosmetic. | Real mismatches in the data are ≥ 10 %; OCR adds small noise. |
