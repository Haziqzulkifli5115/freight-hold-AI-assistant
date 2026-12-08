from __future__ import annotations

import re

CAUSES: dict[str, dict] = {
    "HS_QUERY":   dict(label="Customs query on HS classification", dir="IMPORT", party="Consignee",
                       payer="Consignee", sop="SOP-IMP-01"),
    "VALUATION":  dict(label="Customs query on declared value", dir="IMPORT", party="Consignee",
                       payer="Consignee", sop="SOP-IMP-02"),
    "EXAM":       dict(label="Customs physical examination", dir="IMPORT", party="Consignee",
                       payer="Consignee (a waiver may be requested by a supervisor)", sop="SOP-IMP-03"),
    "PERMIT":     dict(label="Import permit / agency approval not yet issued", dir="IMPORT", party="Consignee",
                       payer="Consignee", sop="SOP-IMP-04"),
    "DUTY":       dict(label="Duty and tax payment pending", dir="IMPORT", party="Consignee",
                       payer="Consignee", sop="SOP-IMP-05"),
    "DO_FREIGHT": dict(label="Delivery order held: freight unpaid / original B/L not surrendered", dir="IMPORT",
                       party="Shipper", payer="Billed to consignee; recoverable from shipper", sop="SOP-IMP-06"),
    "DOC_MISMATCH": dict(label="Document mismatch (B/L vs invoice / packing list) awaiting amendment",
                         dir="IMPORT", party="Shipper",
                         payer="Billed to consignee; recoverable from shipper", sop="SOP-IMP-07"),
    "VESSEL_DELAY": dict(label="Vessel delay (late arrival)", dir="BOTH", party="Carrier",
                         payer="No D&D: free time starts at discharge", sop="SOP-IMP-08"),
    "CONGESTION": dict(label="Port / yard congestion", dir="IMPORT", party="Terminal / carrier",
                       payer="Claim from carrier or terminal", sop="SOP-IMP-08"),
    "CONSIGNEE_NOT_READY": dict(label="Consignee not ready to receive (warehouse full)", dir="IMPORT",
                                party="Consignee", payer="Consignee", sop="SOP-IMP-09"),
    "HAULIER":    dict(label="Haulier shortage (company-booked haulier)", dir="IMPORT", party="Selat Bestari (haulier)",
                       payer="Company, with supervisor approval", sop="SOP-IMP-09"),
    "LATE_DOCS":  dict(label="Missed vessel cut-off: late shipping documents", dir="EXPORT", party="Shipper",
                       payer="Shipper", sop="SOP-EXP-01"),
    "VGM":        dict(label="Missed cut-off: VGM not provided", dir="EXPORT", party="Shipper",
                       payer="Shipper", sop="SOP-EXP-01"),
    "K2_QUERY":   dict(label="K2 export declaration query", dir="EXPORT", party="Shipper",
                       payer="Shipper", sop="SOP-EXP-02"),
    "EXPORT_PERMIT": dict(label="Export permit / licence pending", dir="EXPORT", party="Shipper",
                          payer="Shipper", sop="SOP-EXP-02"),
    "ROLLED":     dict(label="Cargo rolled by carrier (space)", dir="EXPORT", party="Carrier",
                       payer="Claim from carrier", sop="SOP-EXP-03"),
    "EMPTY_SHORTAGE": dict(label="Empty container shortage at depot", dir="EXPORT", party="Carrier",
                           payer="Claim from carrier", sop="SOP-EXP-03"),
}

EMAIL_KINDS: list[tuple[str, str, str | None]] = [
    ("HS_QUERY", r"Tariff classification .* is doubtful|queried the HS classification", "HS_QUERY"),
    ("VALUATION", r"valuation (unit|query)|declared CIF value is lower", "VALUATION"),
    ("EXAM", r"selected for physical examination", "EXAM"),
    ("PERMIT_PENDING", r"has not been approved\. Agency requested", "PERMIT"),
    ("PERMIT_FOLLOWUP", r"Application still processing", "PERMIT"),
    ("DUTY", r"Import duty and SST payable", "DUTY"),
    ("DOC_MISMATCH", r"do not match the invoice / packing list", "DOC_MISMATCH"),
    ("AMENDMENT", r"waiting for the shipper to amend", "DOC_MISMATCH"),
    ("DO_FREIGHT", r"D/O for B/L .* cannot be released|freight under B/L .* is unpaid", "DO_FREIGHT"),
    ("VESSEL_DELAY", r"is delayed due to .* Revised ETA", "VESSEL_DELAY"),
    ("CONGESTION", r"yard utilisation|Yard congestion", "CONGESTION"),
    ("CONSIGNEE_NOT_READY", r"warehouse is full|Gudang penuh", "CONSIGNEE_NOT_READY"),
    ("HAULIER", r"no trailer available", "HAULIER"),
    ("RELEASED", r"Customs release obtained and D/O issued", None),
    ("FREE_TIME_WARNING", r"free time ends .* Demurrage and detention will apply", None),
    ("DD_INVOICE", r"Please find D&D invoice", None),
    ("DD_INTERNAL", r"D&D of RM .* billed by carrier", None),
    ("DD_EXPLAIN", r"attached the carrier D&D invoice", None),
    ("LATE_DOCS", r"still do not have the final invoice|documents received after the cut-off", "LATE_DOCS"),
    ("VGM", r"VGM \(verified gross mass\)", "VGM"),
    ("K2_QUERY", r"K2 export declaration queried", "K2_QUERY"),
    ("EXPORT_PERMIT", r"still pending approval\. K2 cannot be approved", "EXPORT_PERMIT"),
    ("ROLLED", r"rolled to the next sailing", "ROLLED"),
    ("EMPTY_SHORTAGE", r"no empty \w+ available", "EMPTY_SHORTAGE"),
    ("BOOKING_MISSED", r"did not make cut-off for", None),
    ("SHIPMENT_ADVICE", r"We have opened the job", None),
    ("PRE_ALERT", r"ETA Port Klang .* Free time \(combined D&D\)", None),
    ("CUSTOMER_CHASE", r"any update|update status|ETA of delivery|gate out time|pls check this one", None),
    ("NOISE", r"lunch|kopitiam|public holidays|quote 1x|unavailable .* maintenance|revised terminal handling", None),
]
_KIND_RX = [(k, re.compile(p, re.I | re.S), c) for k, p, c in EMAIL_KINDS]


def classify_email(subject: str, body: str) -> tuple[str, str | None]:
    text = f"{subject}\n{body}"
    for kind, rx, cause in _KIND_RX:
        if rx.search(text):
            return kind, cause
    return "OTHER", None


REMARK_HINTS: list[tuple[str, str]] = [
    (r"k1 query|hs\b|tariff|kod", "HS_QUERY"),
    (r"value low|valuation|proof|nilai", "VALUATION"),
    (r"exam|periksa|inspection", "EXAM"),
    (r"permit|lesen|licen[cs]e|approval|kelulusan", "PERMIT"),
    (r"duty|cukai|payment", "DUTY"),
    (r"amend|mismatch|discrepan|b/l salah", "DOC_MISMATCH"),
    (r"freight unpaid|d/o hold|tambang", "DO_FREIGHT"),
    (r"congest|sesak|yard full|yard penuh", "CONGESTION"),
    (r"trailer|haulier|lori", "HAULIER"),
    (r"warehouse|gudang", "CONSIGNEE_NOT_READY"),
    (r"vgm", "VGM"),
    (r"cut-?off|late doc|dokumen lewat", "LATE_DOCS"),
    (r"\bk2\b", "K2_QUERY"),
    (r"roll", "ROLLED"),
    (r"empty|kosong", "EMPTY_SHORTAGE"),
    (r"vessel delay|kapal lewat", "VESSEL_DELAY"),
]
VAGUE_REMARKS = re.compile(r"pls chase|status\?|check w/ customs|on hold|pending$|^delay", re.I)


def remark_hint(remark: str | None, direction: str) -> str | None:
    if not remark:
        return None
    r = remark.lower()
    for pat, cause in REMARK_HINTS:
        if re.search(pat, r):
            if cause == "PERMIT" and direction == "EXPORT":
                return "EXPORT_PERMIT"
            return cause
    return None


SOURCE_WEIGHT = {"email": 3.0, "field": 2.5, "document": 2.0, "remark": 1.0}
