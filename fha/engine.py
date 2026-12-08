from __future__ import annotations

import json
import re
import sqlite3
from datetime import date, timedelta
from functools import lru_cache

from . import config, dd, mismatch, privacy, rules
from .util import find_bls, find_containers, find_jobs, norm_cntr, parse_date

IMPORT_CUSTOMS_CAUSES = {"HS_QUERY", "VALUATION", "EXAM", "DUTY", "PERMIT", "DOC_MISMATCH", "DO_FREIGHT"}


@lru_cache
def _hs_permits() -> dict:
    import csv
    import io
    rows = csv.DictReader(io.StringIO((config.EXPORTS_DIR / "REF_hs_codes_and_permits.csv").read_text(encoding="utf-8")))
    return {r["hs_code"]: (r.get("permit_or_approval_needed") or "").strip() for r in rows if r.get("hs_code")}


def _con() -> sqlite3.Connection:
    con = sqlite3.connect(config.EVIDENCE_DB, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def _d(s: str | None) -> date | None:
    return date.fromisoformat(s[:10]) if s else None


def _ddmm(text: str, after: str) -> str | None:
    m = re.search(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", text)
    if not m:
        return None
    y = int(m.group(3)) if m.group(3) else int(after[:4])
    try:
        d = date(y, int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None
    if not m.group(3) and d < _d(after) - timedelta(days=60):
        d = date(y + 1, d.month, d.day)
    return d.isoformat()


def resolve(identifier: str) -> list[str]:
    con = _con()
    s = identifier.strip()
    jobs = [j for j in find_jobs(s) if con.execute("SELECT 1 FROM jobs WHERE job_no=?", (j,)).fetchone()]
    for b in find_bls(s):
        jobs += [r[0] for r in con.execute("SELECT job_no FROM jobs WHERE bl_no=?", (b,))]
    cands = find_containers(s)
    c = norm_cntr(s)
    if c:
        cands.append(c)
    for c in cands:
        jobs += [r[0] for r in con.execute("SELECT job_no FROM containers WHERE cntr_no=?", (c,))]
    return list(dict.fromkeys(jobs))


def analyze(job_no: str) -> dict | None:
    con = _con()
    job = con.execute("SELECT * FROM jobs WHERE job_no=?", (job_no,)).fetchone()
    if not job:
        return None
    job = dict(job)
    direction, carrier = job["direction"], job["carrier"]
    cntrs = [dict(r) for r in con.execute("SELECT * FROM containers WHERE job_no=?", (job_no,))]
    customs = [dict(r) for r in con.execute("SELECT * FROM customs WHERE job_no=?", (job_no,))]
    permits = [dict(r) for r in con.execute("SELECT * FROM permits WHERE job_no=?", (job_no,))]
    tracker = [dict(r) for r in con.execute("SELECT * FROM tracker WHERE job_no=?", (job_no,))]
    charges = [dict(r) for r in con.execute("SELECT * FROM charges WHERE job_no=?", (job_no,))]
    emails = [dict(r) for r in con.execute(
        """SELECT e.*, l.via, l.conflict FROM emails e JOIN email_links l ON l.email_id=e.id
           WHERE l.job_no=? ORDER BY e.date""", (job_no,))]
    docs = []
    for r in con.execute("""SELECT d.*, l.via FROM documents d JOIN doc_links l ON l.doc_id=d.id
                            WHERE l.job_no=? AND d.sensitive=0""", (job_no,)):
        d = dict(r)
        d["fields"] = json.loads(d["fields"])
        d["low_quality"] = d["fields"].get("low_quality")
        docs.append(d)

    good = [e for e in emails if not e["conflict"]]
    conflicts = [e for e in emails if e["conflict"]]
    clock_start = min((c["disch"] if direction == "IMPORT" else c["gate_out"]) or "9999" for c in cntrs) if cntrs else "9999"
    clock_start = None if clock_start == "9999" else clock_start
    released = [e for e in good if e["kind"] == "RELEASED"]
    k = (customs or [{}])[0]

    def release_after(start: str) -> tuple[str | None, str | None]:
        for e in released:
            if e["date"][:10] >= start[:10]:
                return e["date"][:10], f"email {e['id']}"
        if direction == "IMPORT" and k.get("appr_dt") and k["appr_dt"] >= start[:10]:
            return k["appr_dt"], f"{k['src']} APPRDT"
        return None, None

    cand: dict[str, dict] = {}

    def add(cause, weight, ev, start=None, end=None, end_src=None):
        c = cand.setdefault(cause, {"cause": cause, **rules.CAUSES[cause], "score": 0.0, "evidence": [],
                                    "start": None, "end": None, "end_src": None})
        c["score"] += weight
        ev = {**ev, "excerpt": privacy.mask(ev.get("excerpt", ""), ocr=ev.get("type") == "document"),
              "subject": privacy.mask(ev.get("subject", "")) if ev.get("subject") else None}
        c["evidence"].append(ev)
        if start and (not c["start"] or start < c["start"]):
            c["start"] = start
        if end and (not c["end"] or end > c["end"]):
            c["end"], c["end_src"] = end, end_src

    for e in good:
        if not e["cause"] or e["cause"] == "VESSEL_DELAY":
            continue
        cause = e["cause"]
        if rules.CAUSES[cause]["dir"] not in (direction, "BOTH"):
            continue
        day = e["date"][:10]
        body = e["body"].split("Best regards")[0]
        ev = {"type": "email", "ref": f"email {e['id']}", "date": e["date"], "kind": e["kind"],
              "subject": e["subject"], "excerpt": re.sub(r"\s+", " ", body).strip()[:300]}
        start, end, end_src = day, None, None
        if cause in IMPORT_CUSTOMS_CAUSES:
            end, end_src = release_after(day)
            if cause == "PERMIT":
                p = next((p for p in permits if p["appr_dt"] and p["appr_dt"] >= day), None)
                if p and (not end or p["appr_dt"] < end):
                    end, end_src = p["appr_dt"], f"{p['src']} APPRDT"
        elif cause in ("CONSIGNEE_NOT_READY", "HAULIER", "EMPTY_SHORTAGE"):
            m = re.search(r"(?:until|pickup)\s+(\d{1,2}/\d{1,2}(?:/\d{4})?)", body)
            end = _ddmm(m.group(1), day) if m else None
            end_src = f"email {e['id']}"
            if cause == "HAULIER":
                r, _ = release_after("0000")
                start = r or day
        elif cause == "K2_QUERY":
            if k.get("appr_dt"):
                end, end_src = k["appr_dt"], f"{k['src']} APPRDT"
        elif cause == "EXPORT_PERMIT":
            p = next((p for p in permits if p["appr_dt"]), None)
            if p:
                end, end_src = p["appr_dt"], f"{p['src']} APPRDT"
        elif cause in ("LATE_DOCS", "VGM"):
            later = [x for x in good if x["kind"] in ("LATE_DOCS", "BOOKING_MISSED") and x["date"] > e["date"]]
            if later:
                end, end_src = later[0]["date"][:10], f"email {later[0]['id']}"
        elif cause == "ROLLED":
            m = re.search(r"next sailing (\d{2}/\d{2}/\d{4})", body)
            end, end_src = (parse_date(m.group(1)) if m else None), f"email {e['id']}"
            start = job["eta_etd"] or day
        add(cause, rules.SOURCE_WEIGHT["email"], ev, start, end, end_src)

    for e in good:
        if e["kind"] == "VESSEL_DELAY":
            m = re.search(r"Revised ETA Port Klang: (\d{2}/\d{2}/\d{4}) \(previously (\d{2}/\d{2}/\d{4})\)", e["body"])
            ev = {"type": "email", "ref": f"email {e['id']}", "date": e["date"], "kind": e["kind"],
                  "subject": e["subject"], "excerpt": re.sub(r"\s+", " ", e["body"].split("Best regards")[0])[:300]}
            if m:
                add("VESSEL_DELAY", rules.SOURCE_WEIGHT["email"], ev, parse_date(m.group(2)), parse_date(m.group(1)),
                    f"email {e['id']}")

    if direction == "IMPORT" and job["terminal"] and cntrs:
        tname = "Westport" if job["terminal"] == "WPT" else "Northpor"
        for e in con.execute("SELECT * FROM emails WHERE kind='CONGESTION' AND subject LIKE ?", (f"%{tname}%",)):
            m = re.search(r"delays of up to (\d+) days", e["body"])
            a0 = e["date"][:10]
            end = (_d(a0) + timedelta(days=int(m.group(1)))).isoformat() if m else a0
            in_port = any(c["disch"] and c["disch"] <= end and (not c["gate_out"] or c["gate_out"] >= a0) for c in cntrs)
            if m and in_port:
                add("CONGESTION", 1.5, {"type": "email", "ref": f"email {e['id']}", "date": e["date"],
                                        "kind": "CONGESTION", "subject": e["subject"],
                                        "excerpt": re.sub(r"\s+", " ", e["body"].split("We apologise")[0])[:300]},
                    a0, end, f"email {e['id']} (advisory: up to {m.group(1)} days)")

    for p in permits:
        late = p["status"] == "PND" or (clock_start and p["appr_dt"] and p["appr_dt"] > clock_start)
        if late:
            cause = "PERMIT" if direction == "IMPORT" else "EXPORT_PERMIT"
            add(cause, rules.SOURCE_WEIGHT["field"],
                {"type": "field", "ref": f"{p['src']}", "date": p["appl_dt"],
                 "excerpt": f"PRMMST {p['permit_type']}: applied {p['appl_dt']}, "
                            f"{'approved ' + p['appr_dt'] if p['appr_dt'] else 'not approved'} (STATUS={p['status']})"},
                p["appl_dt"], p["appr_dt"], f"{p['src']} APPRDT" if p["appr_dt"] else None)

    notes: list[str] = []
    hs_need = _hs_permits()
    for t in tracker:
        h = rules.remark_hint(t["remark"], direction)
        if h in ("PERMIT", "EXPORT_PERMIT"):
            hs = k.get("hs_code")
            if not permits and hs in hs_need and not hs_need[hs]:
                notes.append(f"Tracker remark '{t['remark']}' conflicts with the records: HS {hs} needs no permit "
                             "(REF_hs_codes_and_permits.csv) and PRMMST has no permit for this job. Remark not used.")
                continue
            if permits and all(p["appr_dt"] and clock_start and p["appr_dt"] <= clock_start for p in permits):
                notes.append(f"Tracker remark '{t['remark']}' conflicts with PRMMST: the permit was approved "
                             f"{permits[0]['appr_dt']}, before the clock started. Remark not used.")
                continue
        if h:
            add(h, rules.SOURCE_WEIGHT["remark"], {"type": "remark", "ref": t["src"], "date": None,
                                                   "excerpt": f"Tracker remark: '{t['remark']}' (status {t['status']})"})

    for d in docs:
        if d["doc_type"] in ("DO_HOLD_NOTICE", "PERMIT_STATUS") and d["fields"].get("notice_date"):
            nd = d["fields"]["notice_date"]
            cause = "DO_FREIGHT" if d["doc_type"] == "DO_HOLD_NOTICE" else ("PERMIT" if direction == "IMPORT" else "EXPORT_PERMIT")
            end, end_src = release_after(nd) if direction == "IMPORT" else (None, None)
            label = "D/O release hold notice" if d["doc_type"] == "DO_HOLD_NOTICE" else "Permit application status: PENDING"
            add(cause, rules.SOURCE_WEIGHT["document"] + 0.5,
                {"type": "document", "ref": f"document {d['id']} p.{d['page_from']}", "date": nd,
                 "excerpt": f"{label} dated {nd}" + (f". Reason: {d['fields']['reason']}" if d["fields"].get("reason") else "")
                            + f" (scanned, OCR confidence {d['confidence']:.0f}%)"}, nd, end, end_src)
            if cause == "PERMIT" and any(p["appr_dt"] and p["appr_dt"] < nd for p in permits):
                notes.append(f"Conflicting evidence: PRMMST shows the permit approved {permits[0]['appr_dt']}, but a "
                             f"scanned agency notice dated {nd} still says PENDING (document {d['id']}).")

    mism = mismatch.compare(docs)
    if mism and direction == "IMPORT":
        for mm in mism:
            w = rules.SOURCE_WEIGHT["document"] * (0.4 if mm["note"] else 1.0)
            add("DOC_MISMATCH", w / max(1, len(mism)),
                {"type": "document", "ref": f"{mm['a']} vs {mm['b']}", "date": None,
                 "excerpt": f"{mm['field']}: '{mm['a_val']}' vs '{mm['b_val']}'{mm['note']}"})

    booking_missed = [e for e in good if e["kind"] == "BOOKING_MISSED"]
    if direction == "EXPORT" and booking_missed:
        gate_ins = [c["gate_in"] for c in cntrs if c["gate_in"]]
        on_time = job["cutoff"] and gate_ins and max(gate_ins) <= job["cutoff"] and \
            (not k.get("appr_dt") or k["appr_dt"] <= job["cutoff"])
        if "ROLLED" in cand and on_time:
            notes.append("The carrier's booking notice says the box 'did not make cut-off', but it was gated in "
                         f"by {max(gate_ins)} (cut-off {job['cutoff']}) with the K2 approved: the roll notice "
                         "(space) is taken as the cause.")
            cand["ROLLED"]["score"] += 1.0
        elif not any(c in cand for c in ("LATE_DOCS", "VGM", "K2_QUERY", "EXPORT_PERMIT", "ROLLED", "EMPTY_SHORTAGE")):
            notes.append("The carrier says the cargo missed the cut-off, but no record says why.")

    if direction == "EXPORT" and booking_missed:
        gate_ins = [c["gate_in"] for c in cntrs if c["gate_in"]]
        for code in ("EXPORT_PERMIT", "K2_QUERY", "LATE_DOCS", "VGM", "EMPTY_SHORTAGE"):
            if code in cand and gate_ins and (not cand[code]["end"] or cand[code]["end"] < max(gate_ins)):
                cand[code]["end"], cand[code]["end_src"] = max(gate_ins), "full gate-in after missed vessel (LEGACY_CONTAINER_LIST)"

    def clipped_days(c: dict) -> int:
        if not c["start"]:
            return 0
        s = max(c["start"], clock_start) if (clock_start and c["cause"] != "VESSEL_DELAY") else c["start"]
        e = c["end"] or config.TODAY
        return max(0, (_d(e) - _d(s)).days)

    for c in cand.values():
        c["hold_days"] = clipped_days(c)
        c["ongoing"] = c["end"] is None and c["start"] is not None
        if c["ongoing"] and job["status"] in ("HLD", "OPN", "BKD"):
            c["score"] += 0.5
        types = {e["type"] for e in c["evidence"]}
        c["weak"] = all(e["type"] == "remark" or "read by OCR" in e["excerpt"] or "low-quality" in e["excerpt"]
                        for e in c["evidence"])
        c["confidence"] = ("low" if c["weak"] else
                           "high" if "email" in types and len(c["evidence"]) >= 2 else "medium")
    ranked = sorted(cand.values(), key=lambda c: (c["weak"], c["cause"] == "VESSEL_DELAY", -c["score"], -c["hold_days"]))
    primary = ranked[0] if ranked else None
    if primary and primary["confidence"] == "low":
        notes.append("The only support is weak (an internal tracker remark or values read by OCR): "
                     "treat the cause as unconfirmed and check before replying.")
    if conflicts:
        notes.append(f"{len(conflicts)} e-mail(s) carry this job number but belong to another shipment "
                     "and were not used: " + "; ".join(f"{e['id']} ({e['conflict']})" for e in conflicts[:3]))
    vague = [t for t in tracker if t["remark"] and rules.VAGUE_REMARKS.search(t["remark"])]
    if vague and not primary:
        notes.append("The tracker remark is vague ('" + vague[0]["remark"] + "') and names no cause.")
    outcome = "cause" if primary else "insufficient"
    if not primary:
        charged = any((dd.container_dd(carrier, direction, c).chargeable or 0) > 0 for c in cntrs if
                      (c["disch"] if direction == "IMPORT" else c["gate_out"]))
        if direction == "IMPORT":
            done = bool(released) or k.get("status") in ("REL",)
            fine = done and not charged
            future = job["status"] == "OPN" and job["eta_etd"] and job["eta_etd"] > config.TODAY and \
                not any(p["status"] == "PND" for p in permits)
        else:
            gi = [c["gate_in"] for c in cntrs if c["gate_in"]]
            fine = not booking_missed and not charged and (not job["cutoff"] or (gi and max(gi) <= job["cutoff"]))
            future = job["status"] == "BKD" and not booking_missed
        if fine or future:
            outcome = "no_hold"
            notes.append("No hold or delay is recorded for this shipment" +
                         (f" (released {released[0]['date'][:10]})." if direction == "IMPORT" and released else
                          " (not yet arrived)." if future else " (gated in before the cut-off)."))
        else:
            notes.append("Not enough evidence to state a cause. Manual check needed.")
    if len(ranked) > 1 and primary and ranked[1]["score"] >= primary["score"] - 0.5 and ranked[1]["cause"] != "VESSEL_DELAY":
        notes.append(f"Evidence also points to '{ranked[1]['label']}': the two may have overlapped.")

    dd_out = compute_dd(job, cntrs, ranked, good, charges)

    return {
        "job_no": job_no, "direction": direction, "status": job["status"], "carrier": dd.tariff()[carrier]["carrier"],
        "carrier_code": carrier, "bl_no": job["bl_no"], "vessel": job["vessel"], "eta_etd": job["eta_etd"],
        "terminal": job["terminal"], "cutoff": job["cutoff"], "party_id": job["party_id"],
        "customer": job["customer"],
        "containers": [{k2: c[k2] for k2 in ("cntr_no", "size", "disch", "gate_out", "gate_in", "empty_rtn")} for c in cntrs],
        "customs": [{k2: c[k2] for k2 in ("form_type", "status", "submit_dt", "appr_dt", "src")} for c in customs],
        "permits": [{k2: p[k2] for k2 in ("permit_type", "status", "appl_dt", "appr_dt", "src")} for p in permits],
        "outcome": outcome, "primary": _public(primary), "others": [_public(c) for c in ranked[1:]],
        "timeline": timeline(job, cntrs, customs, permits, good, cand),
        "dd": dd_out, "mismatches": mism,
        "documents": [{"id": d["id"], "type": d["doc_type"], "method": d["method"], "confidence": d["confidence"],
                       "page_from": d["page_from"], "file": d["file"], "low_quality": d["low_quality"]} for d in docs],
        "notes": notes,
    }


def _public(c: dict | None) -> dict | None:
    if not c:
        return None
    return {k: c[k] for k in ("cause", "label", "party", "payer", "sop", "score", "confidence", "start", "end",
                              "end_src", "hold_days", "ongoing", "evidence")}


def compute_dd(job, cntrs, ranked, emails, charges) -> dict:
    direction, carrier = job["direction"], job["carrier"]
    holds = [{"cause": c["cause"], "label": c["label"], "party": c["party"], "payer": c["payer"],
              "hold_days": c["hold_days"]} for c in ranked if c["cause"] != "VESSEL_DELAY"]
    per = []
    total = 0.0
    split: dict[str, dict] = {}
    for c in cntrs:
        r = dd.container_dd(carrier, direction, c)
        total += r.amount
        parts = dd.split_by_cause(r.amount, r.chargeable, holds) if r.chargeable else []
        for p in parts:
            key = p["cause"] or "NONE"
            agg = split.setdefault(key, {"cause": p["cause"], "label": p["label"], "party": p["party"],
                                         "payer": p["payer"], "days": 0, "amount": 0.0})
            agg["days"] = max(agg["days"], p["days"])
            agg["amount"] = round(agg["amount"] + p["amount"], 2)
        per.append({"cntr_no": r.cntr, "size": r.size, "start": r.start, "end": r.end,
                    "end_is_estimate": r.end_is_estimate, "free_days": r.free_days, "used_days": r.used_days,
                    "chargeable_days": r.chargeable, "amount": r.amount, "working": r.working})
    storage = []
    sailing = None
    for e in emails:
        m = re.search(r"next (?:available )?(?:sailing|vessel) (\d{2}/\d{2}(?:/\d{4})?)", e["body"])
        if m:
            sailing = _ddmm(m.group(1), e["date"][:10])
    if direction == "EXPORT" and sailing:
        for c in cntrs:
            days, amt = dd.storage(c, sailing)
            if days:
                storage.append({"cntr_no": c["cntr_no"], "days": days, "amount": amt, "sailing": sailing})
    invoiced = None
    for e in emails:
        m = re.search(r"Total RM ([\d,]+\.\d\d)", e["body"])
        if e["kind"] == "DD_INVOICE" and m:
            invoiced = {"amount": float(m.group(1).replace(",", "")), "ref": f"email {e['id']}"}
    billed = round(sum(c["amount_myr"] for c in charges if c["code"] in ("DEM", "DET")), 2)
    credits = round(sum(c["amount_myr"] for c in charges if c["code"] == "CRD"), 2)
    stor_billed = round(sum(c["amount_myr"] for c in charges if c["code"] == "STO"), 2)
    checks = []
    if invoiced and abs(invoiced["amount"] - total) > 0.5:
        checks.append(f"Carrier invoice RM{invoiced['amount']:,.2f} differs from tariff calculation RM{total:,.2f}.")
    if billed and abs(billed - total) > 0.5:
        checks.append(f"Legacy charges show RM{billed:,.2f} D&D, tariff calculation is RM{total:,.2f}.")
    if credits:
        checks.append(f"A credit note of RM{credits:,.2f} was posted against this job.")
    if any(p["end_is_estimate"] for p in per):
        checks.append(f"Clock still running: days counted to {config.TODAY} (scenario today).")
    return {"rule": "TAR-01 v3 / POL-01 v2", "containers": per, "total": round(total, 2),
            "split": list(split.values()), "storage": storage, "invoiced": invoiced,
            "legacy_billed": billed, "legacy_storage_billed": stor_billed, "credits": credits, "checks": checks}


def timeline(job, cntrs, customs, permits, emails, cand) -> list[dict]:
    ev = []
    if job["eta_etd"]:
        ev.append((job["eta_etd"], ("ETA" if job["direction"] == "IMPORT" else "ETD") + f" {job['vessel']}", "LEGACY_JOB_LIST"))
    if job["cutoff"]:
        ev.append((job["cutoff"], "Vessel cut-off", "Ops_Tracker.xlsx"))
    for c in cntrs:
        for f, lab in (("disch", "Discharged"), ("gate_out", "Gate out" if job["direction"] == "IMPORT" else "Empty picked up"),
                       ("gate_in", "Full gate-in at port"), ("empty_rtn", "Empty returned")):
            if c.get(f):
                ev.append((c[f], f"{lab} {c['cntr_no']}", "LEGACY_CONTAINER_LIST"))
    for k in customs:
        if k["submit_dt"]:
            ev.append((k["submit_dt"], f"{k['form_type']} submitted", k["src"]))
        if k["appr_dt"]:
            ev.append((k["appr_dt"], f"{k['form_type']} approved/released (status {k['status']})", k["src"]))
    for p in permits:
        if p["appl_dt"]:
            ev.append((p["appl_dt"], f"Permit applied: {p['permit_type']}", p["src"]))
        if p["appr_dt"]:
            ev.append((p["appr_dt"], f"Permit approved: {p['permit_type']}", p["src"]))
    skip = {"NOISE", "OTHER", "SHIPMENT_ADVICE", "PRE_ALERT"}
    for e in emails:
        if e["kind"] in skip:
            continue
        lab = e["kind"].replace("_", " ").title()
        if e["cause"]:
            lab = rules.CAUSES[e["cause"]]["label"]
        lab = {"CUSTOMER_CHASE": "Customer chased for an update", "DD_INVOICE": "Carrier D&D invoice received",
               "DD_EXPLAIN": "D&D invoice sent to customer", "DD_INTERNAL": "D&D reviewed internally",
               "RELEASED": "Customs release + D/O issued", "BOOKING_MISSED": "Carrier: did not make cut-off, next vessel",
               "FREE_TIME_WARNING": "Free-time warning sent", "OTHER": "Other e-mail"}.get(e["kind"], lab)
        ev.append((e["date"], lab, f"email {e['id']}"))
    for c in cand.values():
        if c["cause"] == "CONGESTION":
            ev.append((c["start"], "Terminal congestion advisory", c["evidence"][0]["ref"]))
    seen, out = set(), []
    for d, what, src in sorted(ev, key=lambda x: x[0]):
        key = (d[:10], what)
        if key in seen:
            continue
        seen.add(key)
        out.append({"date": d[:10], "event": what, "source": src})
    return out
