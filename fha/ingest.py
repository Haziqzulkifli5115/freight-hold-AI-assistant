from __future__ import annotations

import csv
import email
import io
import json
import re
import sqlite3
from difflib import SequenceMatcher
from email import policy
from email.utils import parsedate_to_datetime
from datetime import date
from pathlib import Path

from . import config, ocr, rules
from .util import (BL_RE, CARRIERS, INV_RE, find_bls, find_containers, find_jobs, norm_cntr,
                   parse_amount, parse_date)

SCHEMA = """
DROP TABLE IF EXISTS jobs; DROP TABLE IF EXISTS containers; DROP TABLE IF EXISTS charges;
DROP TABLE IF EXISTS customs; DROP TABLE IF EXISTS permits; DROP TABLE IF EXISTS parties;
DROP TABLE IF EXISTS tracker; DROP TABLE IF EXISTS emails; DROP TABLE IF EXISTS email_links;
DROP TABLE IF EXISTS documents; DROP TABLE IF EXISTS doc_links; DROP TABLE IF EXISTS refs;
CREATE TABLE jobs(job_no TEXT PRIMARY KEY, direction TEXT, customer_raw TEXT, customer TEXT,
  party_id TEXT, bl_no TEXT, vessel TEXT, eta_etd TEXT, status TEXT, carrier TEXT, terminal TEXT,
  cutoff TEXT, src TEXT);
CREATE TABLE containers(job_no TEXT, cntr_no TEXT, cntr_raw TEXT, size INTEGER, type TEXT, seal TEXT,
  disch TEXT, gate_out TEXT, gate_in TEXT, empty_rtn TEXT, src TEXT);
CREATE TABLE charges(job_no TEXT, line INTEGER, code TEXT, description TEXT, cur TEXT, amount REAL,
  rate REAL, amount_myr REAL, invoice TEXT, posted TEXT, src TEXT);
CREATE TABLE customs(job_no TEXT, form_type TEXT, form_no TEXT, submit_dt TEXT, status TEXT,
  appr_dt TEXT, hs_code TEXT, cif_myr REAL, duty_myr REAL, src TEXT);
CREATE TABLE permits(job_no TEXT, permit_type TEXT, permit_no TEXT, appl_dt TEXT, appr_dt TEXT,
  status TEXT, src TEXT);
CREATE TABLE parties(party_id TEXT PRIMARY KEY, name TEXT, ptype TEXT, country TEXT, addr TEXT,
  regno TEXT, nric TEXT, contact TEXT, phone TEXT, email TEXT);
CREATE TABLE tracker(job_no TEXT, sheet TEXT, row INTEGER, customer TEXT, bl_no TEXT, containers TEXT,
  eta TEXT, cutoff TEXT, status TEXT, remark TEXT, pic TEXT, cust_contact TEXT, src TEXT);
CREATE TABLE emails(id TEXT PRIMARY KEY, file TEXT, date TEXT, from_name TEXT, from_addr TEXT,
  to_name TEXT, to_addr TEXT, subject TEXT, body TEXT, kind TEXT, cause TEXT, sender_org TEXT);
CREATE TABLE email_links(email_id TEXT, job_no TEXT, via TEXT, conflict TEXT);
CREATE TABLE documents(id TEXT PRIMARY KEY, file TEXT, page_from INTEGER, page_to INTEGER,
  doc_type TEXT, method TEXT, confidence REAL, rotation INTEGER, text TEXT, fields TEXT, sensitive INTEGER);
CREATE TABLE doc_links(doc_id TEXT, job_no TEXT, via TEXT);
CREATE TABLE refs(kind TEXT, k TEXT, v TEXT);
"""


def _connect() -> sqlite3.Connection:
    con = sqlite3.connect(config.EVIDENCE_DB)
    con.row_factory = sqlite3.Row
    return con


def _read(path: Path) -> str:
    raw = path.read_bytes()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def load_parties(con):
    lines = _read(config.EXPORTS_DIR / "SE16_PTYMST.txt").splitlines()
    hdr = next(i for i, l in enumerate(lines) if l.startswith("PARTYID"))
    for l in lines[hdr + 1:]:
        f = l.split("\t")
        if len(f) < 10 or not f[0].startswith("P"):
            continue
        con.execute("INSERT OR REPLACE INTO parties VALUES(?,?,?,?,?,?,?,?,?,?)", [x.strip() or None for x in f[:10]])


def _match_party(con, name: str | None, ptype: str | None = None) -> tuple[str | None, str | None]:
    if not name:
        return None, None
    n = re.sub(r"[^a-z0-9 ]", "", name.lower()).strip()
    best, score = None, 0.0
    for r in con.execute("SELECT party_id, name, ptype FROM parties"):
        if ptype and r["ptype"] != ptype:
            continue
        cand = re.sub(r"[^a-z0-9 ]", "", r["name"].lower())
        if cand.startswith(n) and len(n) >= 12:
            return r["party_id"], r["name"]
        s = SequenceMatcher(None, n, cand).ratio()
        if s > score:
            best, score = r, s
    if best is not None and score >= 0.82:
        return best["party_id"], best["name"]
    return None, None


def load_jobs(con):
    src = "LEGACY_JOB_LIST.txt"
    rx = re.compile(r"^((?:IM|EX)26\d{4})\s+([IE])\s+(.*?)\s*((?:PLCN|ORCH|MRDN|TJMR)26\d{6})\s+(.+?)\s+"
                    r"(\d{2}\.\d{2}\.\d{4})\s+(\w+)\s*$")
    for i, l in enumerate(_read(config.EXPORTS_DIR / src).splitlines(), 1):
        m = rx.match(l)
        if not m:
            continue
        job, t, cust, bl, vessel, d, stat = m.groups()
        pid, full = _match_party(con, cust, "LOCAL")
        con.execute("INSERT OR REPLACE INTO jobs(job_no,direction,customer_raw,customer,party_id,bl_no,vessel,"
                    "eta_etd,status,carrier,src) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (job, "IMPORT" if t == "I" else "EXPORT", cust, full or cust, pid,
                     bl.upper(), vessel, parse_date(d), stat, bl[:4].upper(), f"{src}:{i}"))


def load_containers(con):
    src = "LEGACY_CONTAINER_LIST.csv"
    for i, l in enumerate(_read(config.EXPORTS_DIR / src).splitlines(), 1):
        f = l.split(";")
        if len(f) < 9 or not re.match(r"(IM|EX)26\d{4}$", f[0]):
            continue
        con.execute("INSERT INTO containers VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (f[0], norm_cntr(f[1]), f[1], int(f[2]) if f[2].isdigit() else None, f[3], f[4],
                     parse_date(f[5]), parse_date(f[6]), parse_date(f[7]), parse_date(f[8]), f"{src}:{i}"))


def load_charges(con):
    src = "LEGACY_CHARGES.csv"
    for i, l in enumerate(_read(config.EXPORTS_DIR / src).splitlines(), 1):
        f = l.split(";")
        if len(f) < 9 or not re.match(r"(IM|EX)26\d{4}$", f[0]):
            continue
        amt, rate = parse_amount(f[5]), parse_amount(f[6]) or 1.0
        con.execute("INSERT INTO charges VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (f[0], int(f[1]), f[2], f[3], f[4], amt, rate, round((amt or 0) * rate, 2), f[7],
                     parse_date(f[8]), f"{src}:{i}"))


def _se16(name: str):
    lines = _read(config.EXPORTS_DIR / name).splitlines()
    hdr = next(i for i, l in enumerate(lines) if l.startswith("JOBNO"))
    cols = lines[hdr].split("\t")
    for j, l in enumerate(lines[hdr + 1:], hdr + 2):
        f = l.split("\t")
        if len(f) >= len(cols) and re.match(r"(IM|EX)26\d{4}$", f[0]):
            yield dict(zip(cols, [x.strip() for x in f])), f"{name}:{j}"


def load_customs_permits(con):
    for r, src in _se16("SE16_CUSREF.txt"):
        con.execute("INSERT INTO customs VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (r["JOBNO"], r["FORMTYPE"], r["FORMNO"], parse_date(r["SUBMITDT"]), r["CUSSTATUS"],
                     parse_date(r["APPRDT"]), r["HSCODE"], float(r["CIFMYR"] or 0), float(r["DUTYMYR"] or 0), src))
    for r, src in _se16("SE16_PRMMST.txt"):
        con.execute("INSERT INTO permits VALUES(?,?,?,?,?,?,?)",
                    (r["JOBNO"], r["PRMTYPE"], r["PRMNO"], parse_date(r["APPLDT"]), parse_date(r["APPRDT"]),
                     r["STATUS"], src))


def load_refs(con):
    for fn in ("REF_carrier_free_time_and_tariff.csv", "REF_hs_codes_and_permits.csv", "REF_terminals.csv"):
        rows = list(csv.DictReader(io.StringIO(_read(config.EXPORTS_DIR / fn))))
        con.execute("INSERT INTO refs VALUES(?,?,?)", (fn, "rows", json.dumps(rows)))


HEADER_MAP = {
    "job": "job", "job no": "job", "job no.": "job",
    "customer": "customer", "consignee": "customer", "company": "customer", "shipper": "customer",
    "bl": "bl", "b/l no": "bl", "booking/bl": "bl",
    "container": "containers", "cntr no": "containers", "cont #": "containers",
    "eta": "eta", "arrival": "eta", "eta pkl": "eta", "etd": "eta",
    "cut-off": "cutoff", "status": "status", "remarks": "remark", "remark": "remark", "notes": "remark",
    "status / remarks": "status_remark", "pic": "pic", "handler": "pic", "staff": "pic",
    "cust contact": "cust_contact",
}


def load_tracker(con):
    import openpyxl
    wb = openpyxl.load_workbook(config.EXPORTS_DIR / "Ops_Tracker.xlsx", data_only=True)
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        hdr_i = next((i for i, r in enumerate(rows) if r and str(r[0] or "").strip().lower().startswith("job")), None)
        if hdr_i is None:
            continue
        cols = [HEADER_MAP.get(str(c or "").strip().lower()) for c in rows[hdr_i]]
        for k, r in enumerate(rows[hdr_i + 1:], hdr_i + 2):
            d = {c: v for c, v in zip(cols, r) if c}
            job = str(d.get("job") or "").strip().upper()
            if not re.match(r"(IM|EX)26\d{4}$", job):
                continue
            status, remark = d.get("status"), d.get("remark")
            if "status_remark" in d and d["status_remark"]:
                parts = str(d["status_remark"]).split(" - ", 1)
                status = parts[0].strip()
                remark = parts[1].strip() if len(parts) > 1 else None
            cntrs = ",".join(c for c in (norm_cntr(x) for x in re.split(r"[,;/]", str(d.get("containers") or ""))) if c)
            con.execute("INSERT INTO tracker VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (job, ws.title, k, d.get("customer"), (str(d.get("bl") or "").upper() or None), cntrs,
                         parse_date(d.get("eta")), parse_date(d.get("cutoff")), status, remark, d.get("pic"),
                         d.get("cust_contact"), f"Ops_Tracker.xlsx!{ws.title}!row{k}"))


def load_emails(con):
    jobs = {r["job_no"]: dict(r) for r in con.execute("SELECT * FROM jobs")}
    bl2job = {r["bl_no"]: r["job_no"] for r in jobs.values()}
    c2job: dict[str, set] = {}
    for r in con.execute("SELECT job_no, cntr_no FROM containers"):
        c2job.setdefault(r["cntr_no"], set()).add(r["job_no"])
    dom2party = {}
    for r in con.execute("SELECT party_id, email FROM parties WHERE ptype='LOCAL' AND email IS NOT NULL"):
        dom2party[r["email"].split("@")[-1].lower()] = r["party_id"]
    vessel_jobs: dict[str, list] = {}
    for j in jobs.values():
        vessel_jobs.setdefault(j["vessel"], []).append(j)
    voyage: dict[str, str] = {}
    delays = []
    for p in sorted(config.EMAILS_DIR.glob("*.eml")):
        m = email.message_from_bytes(p.read_bytes(), policy=policy.default)
        body = m.get_body(preferencelist=("plain",)).get_content()
        frm, to = m["from"].addresses[0], m["to"].addresses[0]
        subj = str(m["subject"] or "")
        main = body.split("Best regards")[0]
        kind, cause = rules.classify_email(subj, main)
        dt = parsedate_to_datetime(m["date"]).strftime("%Y-%m-%d %H:%M")
        org = frm.addr_spec.split("@")[-1].split(".")[0]
        con.execute("INSERT INTO emails VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (p.stem, p.name, dt, frm.display_name, frm.addr_spec, to.display_name, to.addr_spec, subj,
                     body, kind, cause, org))
        if kind == "NOISE":
            continue
        if kind == "VESSEL_DELAY":
            delays.append((p.stem, main))
            continue
        text_main = subj + "\n" + main
        subj_jobs = [j for j in find_jobs(subj) if j in jobs]
        body_jobs = [j for j in find_jobs(main) if j in jobs]
        bl_jobs = {bl2job[b] for b in find_bls(text_main) if b in bl2job}
        cjobs = set()
        for c in find_containers(text_main):
            cjobs |= c2job.get(c, set())
        parties = {dom2party.get(a.split("@")[-1].lower()) for a in (frm.addr_spec, to.addr_spec)} - {None}
        links: dict[str, str] = {}
        for j in subj_jobs + body_jobs:
            links[j] = "job number"
        for j in bl_jobs:
            links.setdefault(j, "B/L number")
        for j in cjobs:
            links.setdefault(j, "container number")
        mv = re.search(r"([A-Z]+ [A-Z]+) V\.(\w+) / (.+?)(?: - |\)|$)", subj)
        if not links and mv:
            for j in vessel_jobs.get(mv.group(1), []):
                if (j["customer"] or "").lower().startswith(mv.group(3).strip().lower()[:12]):
                    links[j["job_no"]] = "vessel + customer"
        hard = cjobs | bl_jobs
        for j, via in links.items():
            conflict = None
            if via == "job number" and hard and j not in hard:
                conflict = f"subject/body says {j} but containers/B/L belong to {','.join(sorted(hard))}"
            elif parties and jobs[j]["party_id"] and jobs[j]["party_id"] not in parties:
                owner = sorted(k for k, v in jobs.items() if v["party_id"] in parties and
                               (not hard or k in hard))
                conflict = (f"e-mail is with a different customer than the owner of {j}"
                            + (f" (matches {','.join(owner[:3])})" if owner else ""))
            con.execute("INSERT INTO email_links VALUES(?,?,?,?)", (p.stem, j, via, conflict))
            if kind == "SHIPMENT_ADVICE" and not conflict:
                mvv = re.search(r"Vessel ([A-Z]+ [A-Z]+) V\.(\w+)", main)
                if mvv:
                    voyage[j] = f"{mvv.group(1)} V.{mvv.group(2)}"
    for eid, main in delays:
        mv = re.search(r"([A-Z]+ [A-Z]+) V\.(\w+) is delayed", main)
        if not mv:
            continue
        key = f"{mv.group(1)} V.{mv.group(2)}"
        for j, v in voyage.items():
            if v == key:
                con.execute("INSERT INTO email_links VALUES(?,?,?,?)", (eid, j, "vessel + voyage", None))
    for j, v in voyage.items():
        con.execute("UPDATE jobs SET vessel=? WHERE job_no=?", (v, j))


DOC_HEADERS = [
    ("ID_CARD", r"IDENTITY\s*CARD|KAD\s*PENGENALAN|MYKAD"),
    ("DO_HOLD_NOTICE", r"D/?O\s*RELEASE\s*HOLD\s*NOTICE"),
    ("PERMIT_STATUS", r"PERMIT\s*APPLICATION\s*STATUS"),
    ("BL", r"BILL\s*OF\s*LADING"),
    ("INVOICE", r"COMMERCIAL\s*INVOICE"),
    ("PACKING_LIST", r"PACKING\s*LI[S5]T"),
    ("K1", r"DECLARATION\s*FORM\s*K[1Il|]\b"),
    ("K2", r"DECLARATION\s*FORM\s*K2"),
    ("PERMIT", r"^\s*PERMIT(\s*APPLICATION)?\s*$"),
    ("DO", r"DELIVERY\s*ORDER"),
]


def _doc_type(text: str) -> str | None:
    head = "\n".join(text.strip().splitlines()[:6])
    for t, rx in DOC_HEADERS:
        if re.search(rx, head, re.I | re.M):
            return t
    for t, rx in DOC_HEADERS:
        if re.search(rx, text[:600], re.I | re.M):
            return t
    u = text.upper()
    score = {
        "BL": sum(k in u for k in ("LADING", "B/L NO", "8/L NO", "VESSEL / VOYAGE", "NOTIFY PARTY", "PORT OF LOADING")),
        "INVOICE": sum(k in u for k in ("INVOICE NO", "INCOTERM", "SELLER", "UNIT USD", "AMOUNT USD")),
        "PACKING_LIST": sum(k in u for k in ("INVOICE REF", "CARTONS", "NET KG", "GROSS KG", "PACKING")),
        "K1": sum(k in u for k in ("DECLARATION", "IMPORTER", "FORM K1", "FORM KL", "DECLARANT")),
        "K2": sum(k in u for k in ("DECLARATION", "EXPORTER", "FORM K2", "FORM 2", "FORM R2")),
        "PERMIT": sum(k in u for k in ("PERMIT", "APPLICATION NO", "APPLICANT", "LICENCE")),
        "DO": sum(k in u for k in ("DELIVERY", "D/O NO", "DELIVER TO", "HAULIER", "DRIVER")),
    }
    best = max(score, key=score.get)
    return best if score[best] >= 2 else None


OCR_PREFIX = {"BLNU", "HRDU", "KMRU", "TZWU", "XQZU", "FQVU"}


def ocr_fix(t: str) -> str:
    t = re.sub(r"\b(PL[CO0]N|[O0]RCH|MRDN|M[R]DN|T[IJ1l]MR)\s?2[6g]\s?(\d{3}\s?\d{3})\b",
               lambda m: {"PL": "PLCN", "OR": "ORCH", "0R": "ORCH", "MR": "MRDN"}.get(m.group(1)[:2], "TJMR")
               + "26" + m.group(2).replace(" ", ""), t)
    t = re.sub(r"(?<![A-Z0-9])([SE5$§8B])[Il1!|r$]?[Il1!|]?-?26-(\d{4})\b",
               lambda m: ("EI" if m.group(1) in "EB" else "SI") + "-26-" + m.group(2), t)
    def _c(m):
        pre = m.group(1).upper().replace("0", "O")
        for cand in OCR_PREFIX:
            if sum(a == b or {a, b} <= {"O", "Q", "D"} for a, b in zip(pre, cand)) >= 3 and pre[3] == cand[3]:
                return cand + m.group(2)
        return m.group(0)
    t = re.sub(r"\b([A-Z0][A-Z0]{2}U)[\s-]?(\d{3}[\s-]?\d{3}[\s-]?\d)\b", _c, t)
    t = re.sub(r"\bK([12Il])/26/PKL/(\d{7})", lambda m: "K" + ("2" if m.group(1) == "2" else "1") + "/26/PKL/" + m.group(2), t)
    return t


def _num(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return float(s.replace(",", "").replace(" ", ""))
    except ValueError:
        return None


def extract_fields(doc_type: str, text: str, party_names: list[str], other_names: list[str] = ()) -> dict:
    t = re.sub(r"[ \t]+", " ", text)
    f: dict = {}
    bls = find_bls(t.replace("TIMR", "TJMR").replace("0RCH", "ORCH"))
    if bls:
        f["bl_no"] = bls[0]
    jobs = find_jobs(t)
    if jobs:
        f["job_no"] = jobs[0]
    f["containers"] = find_containers(t)
    inv = INV_RE.search(t)
    if inv:
        f["invoice_no"] = inv.group(1)
    label = {"BL": r"SHIPPER\s+CONSIGNEE", "INVOICE": r"SELLER\s+BUYER", "PACKING_LIST": r"CONSIGNEE",
             "K1": r"IMPORTER", "K2": r"EXPORTER", "DO": r"DELIVER\s*TO", "PERMIT": r"APPLICANT"}.get(doc_type)
    if label:
        lines = [l.strip() for l in t.splitlines()]
        for i, l in enumerate(lines):
            if re.search(label, l, re.I):
                nxt = next((x for x in lines[i + 1:] if x), "")
                if doc_type == "PERMIT":
                    nxt = re.sub(r"^PR\S*\s+", "", nxt)
                if re.search(r"DECLARANT|LICENSED|CONTAINER", nxt, re.I):
                    nxt = next((x for x in lines[i + 2:] if x), "")
                for n in sorted(other_names, key=len, reverse=True):
                    nxt = re.sub(re.escape(n), " ", nxt, flags=re.I)
                nxt = re.sub(r"\b[A-Z]{4}\d{7}\b.*$", "", nxt).strip(" ,")
                m = re.search(r"^(.*?\b(?:Sdn\.?\s*Bhd\.?|Sd[an]\s*Bhd|Enterprise|Bhd\.?))", nxt.strip())
                nxt = (m.group(1) if m else nxt).strip(" ,")
                if nxt:
                    f["consignee"] = nxt
                break
    if not f.get("consignee"):
        low = t.lower()
        found = sorted((low.find(n.lower()), n) for n in party_names if low.find(n.lower()) >= 0)
        if found:
            f["consignee"] = found[0][1]
    if doc_type == "BL":
        m = re.search(r"(\d[\d,]*)\s*(CARTONS|PACKAGES|PKGS|CTNS)", t, re.I)
        f["packages"] = _num(m.group(1)) if m else None
        m = re.search(r"(\d{1,3}(?:,\s?\d{3})*\.\d)\s*KGS", t, re.I)
        f["gross_kg"] = _num(m.group(1)) if m else None
        m = re.search(r"Description of goods:\s*(.+)", t, re.I)
        f["goods"] = m.group(1).strip() if m else None
    elif doc_type == "PACKING_LIST":
        m = re.search(r"TOTAL:?\s*(\d[\d,]*)\s*cartons", t, re.I)
        f["packages"] = _num(m.group(1)) if m else None
        m = re.search(r"Gross\s*(\d{1,3}(?:,\s?\d{3})*\.\d)\s*kg", t, re.I)
        f["gross_kg"] = _num(m.group(1)) if m else None
    elif doc_type == "INVOICE":
        rows = re.findall(r"type [A-Z]\s+([\d,]+)\s+[\d.]+\s+([\d,]+\.\d\d)", t)
        m = re.search(r"TOTAL[^:]*:\s*USD\s*([\d,]+\.\d\d)", t)
        f["total_usd"] = _num(m.group(1)) if m else None
        amt = sum(_num(a) or 0 for _, a in rows)
        f["lines_ok"] = bool(rows) and f["total_usd"] is not None and abs(amt - f["total_usd"]) < 1
        f["quantity"] = sum(int(q.replace(",", "")) for q, _ in rows) if f["lines_ok"] else None
    elif doc_type in ("K1", "K2"):
        m = re.search(r"(K[12])/26/PKL/(\d{7})", t)
        f["form_no"] = m.group(0) if m else None
        m = re.search(r"\b(\d{8})\s+(.+?)\s+([\d,]+)\s*$", t, re.M)
        if m:
            f["hs_code"], f["goods"], f["quantity"] = m.group(1), m.group(2), _num(m.group(3))
        m = re.search(r"STATUS:\s*(.+)", t)
        f["status"] = m.group(1).strip() if m else None
    elif doc_type == "PERMIT":
        m = re.search(r"PR[MN]\s?\d{6}", t)
        f["permit_no"] = m.group(0) if m else None
        m = re.search(r"Status:\s*(\w+)", t, re.I)
        f["status"] = m.group(1).upper() if m else None
    elif doc_type == "DO":
        m = re.search(r"DO\d{6}", t)
        f["do_no"] = m.group(0) if m else None
    if doc_type in ("DO_HOLD_NOTICE", "PERMIT_STATUS"):
        m = re.search(r"(\d{2}/\d{2}/20\d{2})", t)
        f["notice_date"] = parse_date(m.group(1)) if m else None
        m = re.search(r"Reason:\s*(.+?)(?:Issu|$)", t.replace("\n", " "))
        f["reason"] = m.group(1).strip()[:200] if m else None
        f["status"] = "PENDING" if "PENDING" in t.upper() else None
    m = re.search(r"RECEIVED\s+(\d{1,2}\s+[A-Z]{3}\s+\d{4})", t)
    if m:
        f["received_stamp"] = m.group(1)
    return f


def load_documents(con):
    jobs = {r["job_no"]: dict(r) for r in con.execute("SELECT * FROM jobs")}
    bl2job = {r["bl_no"]: r["job_no"] for r in jobs.values()}
    c2job: dict[str, set] = {}
    for r in con.execute("SELECT job_no, cntr_no FROM containers"):
        c2job.setdefault(r["cntr_no"], set()).add(r["job_no"])
    prm2job = {r["permit_no"]: r["job_no"] for r in con.execute("SELECT job_no, permit_no FROM permits")}
    form2job = {r["form_no"]: r["job_no"] for r in con.execute("SELECT job_no, form_no FROM customs")}
    party_names = [r["name"] for r in con.execute("SELECT name FROM parties WHERE ptype='LOCAL'")]
    other_names = [r["name"] for r in con.execute("SELECT name FROM parties WHERE ptype='OVERSEAS'")]
    inv_to_bl: dict[str, str] = {}
    pending_inv = []
    for pdf in sorted(config.DOCS_DIR.glob("*.pdf")):
        pages = ocr.read_pdf(pdf)
        parts: list[dict] = []
        for p in pages:
            t = _doc_type(p["text"])
            if t or not parts:
                parts.append({"type": t, "pages": [p]})
            else:
                parts[-1]["pages"].append(p)
        for k, part in enumerate(parts, 1):
            text = "\n".join(p["text"] for p in part["pages"])
            dtype = part["type"] or "UNKNOWN"
            if part["pages"][0]["method"] == "ocr":
                text = ocr_fix(text)
            fields = extract_fields(dtype, text, party_names, other_names)
            did = f"{pdf.stem}#{k}" if len(parts) > 1 else pdf.stem
            conf = min(p["confidence"] for p in part["pages"])
            fields["low_quality"] = conf < 60
            sensitive = 1 if dtype == "ID_CARD" else 0
            con.execute("INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (did, pdf.name, part["pages"][0]["page"], part["pages"][-1]["page"], dtype,
                         part["pages"][0]["method"], conf, max(p["rotation"] for p in part["pages"]), text,
                         json.dumps(fields), sensitive))
            if sensitive:
                continue
            link, via = None, None
            m = re.match(r"(?:K1|K2|PERMIT)_((?:IM|EX)26\d{4})", pdf.stem)
            if m:
                link, via = m.group(1), "file name"
            elif fields.get("bl_no") in bl2job:
                link, via = bl2job[fields["bl_no"]], "B/L number"
            elif fields.get("job_no") in jobs:
                link, via = fields["job_no"], "job number"
            elif fields.get("form_no") in form2job:
                link, via = form2job[fields["form_no"]], "declaration number (SE16 CUSREF)"
            elif fields.get("permit_no") in prm2job:
                link, via = prm2job[fields["permit_no"]], "permit number"
            else:
                for c in fields.get("containers", []):
                    if len(c2job.get(c, ())) == 1:
                        link, via = next(iter(c2job[c])), "container number"
                        break
            if dtype == "PACKING_LIST" and fields.get("invoice_no") and fields.get("bl_no"):
                inv_to_bl[fields["invoice_no"]] = fields["bl_no"]
            if link:
                con.execute("INSERT INTO doc_links VALUES(?,?,?)", (did, link, via))
            elif dtype == "INVOICE":
                pending_inv.append((did, fields))
    for did, fields in pending_inv:
        bl = inv_to_bl.get(fields.get("invoice_no"))
        if bl in bl2job:
            con.execute("INSERT INTO doc_links VALUES(?,?,?)", (did, bl2job[bl], "invoice ref on packing list"))
    linked = {r[0] for r in con.execute("SELECT doc_id FROM doc_links")}
    for r in con.execute("SELECT id, doc_type, text, fields FROM documents WHERE sensitive=0").fetchall():
        if r["id"] in linked or r["doc_type"] not in ("INVOICE", "PACKING_LIST", "DO", "BL"):
            continue
        f = json.loads(r["fields"])
        m = re.search(r"(\d{2}/\d{2}/2026)", r["text"])
        if not (f.get("consignee") and m):
            continue
        dd = parse_date(m.group(1))
        pid, _ = _match_party(con, f["consignee"])
        near = [j for j in jobs.values() if j["party_id"] == pid and j["eta_etd"] and
                -10 <= (date.fromisoformat(j["eta_etd"]) - date.fromisoformat(dd)).days <= 30]
        if len(near) == 1:
            con.execute("INSERT INTO doc_links VALUES(?,?,?)", (r["id"], near[0]["job_no"], "consignee + date (weak)"))


def enrich_jobs(con):
    for j in con.execute("SELECT job_no FROM jobs").fetchall():
        job = j["job_no"]
        r = con.execute("""SELECT e.body FROM emails e JOIN email_links l ON l.email_id=e.id
                           WHERE l.job_no=? AND e.kind IN ('PRE_ALERT','RELEASED') AND l.conflict IS NULL
                           ORDER BY e.date DESC LIMIT 1""", (job,)).fetchone()
        term = None
        if r:
            if "Westports" in r["body"]:
                term = "WPT"
            elif "Northport" in r["body"]:
                term = "NPT"
        t = con.execute("SELECT cutoff FROM tracker WHERE job_no=? AND cutoff IS NOT NULL", (job,)).fetchone()
        con.execute("UPDATE jobs SET terminal=?, cutoff=? WHERE job_no=?", (term, t["cutoff"] if t else None, job))


def build():
    con = _connect()
    con.executescript(SCHEMA)
    load_parties(con)
    load_jobs(con)
    load_containers(con)
    load_charges(con)
    load_customs_permits(con)
    load_refs(con)
    load_tracker(con)
    load_emails(con)
    load_documents(con)
    enrich_jobs(con)
    con.commit()
    for t in ("jobs", "containers", "charges", "customs", "permits", "parties", "tracker", "emails",
              "email_links", "documents", "doc_links"):
        print(f"{t:12s} {con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]}")
    con.close()


if __name__ == "__main__":
    build()
