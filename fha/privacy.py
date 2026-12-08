from __future__ import annotations

import hashlib
import re
import sqlite3
import threading
from functools import lru_cache

from . import config

_lock = threading.Lock()

NRIC_RE = re.compile(r"\b\d{6}-\d{2}-\d{4}\b|\b(?:IC|NRIC|K/P|No\.? KP)\s*:?\s*\d{12}\b", re.I)
EMAIL_RE = re.compile(r"\b[\w.+-]+ ?@ ?[\w-]+(?:\.[\w-]+)+\b")
OCR_CUE_RE = re.compile(
    r"(?im)^(?P<keep>.*?\b(?:[pPbBoO0][il1|I5]?[sS5]\s+call|s call|call|Tel|HP|IC|\[C|1C|Driver(?: signature)?|"
    r"Signed(?: for [^:;]*)?|Attn|Contact|officer|V?[eE]hic\w*|Wehic\w*)\b\s*[:;.)\]]?)(?P<rest>.+)$")
FUZZY_NRIC_RE = re.compile(r"[\dOoSs$lI|]{2}\s?[\dOoSs$lI|]{4}\s?-\s?\d{2}\s?-\s?\d{4}")
FUZZY_PHONE_RE = re.compile(r"(?<![A-Za-z0-9])(?:[+#4]\s?\d{1,3}\)?\s?)?[0OQ]?[\dlZz]{1,2}[\s.-]+5{3,4}[\s.$-]?\w{2,5}")
PHONE_RE = re.compile(r"(?<![\w/])(?:\+\d{1,3}[\s-]?)?(?:\(?0?\d{1,3}\)?[\s-]?)\d{3,4}[\s-]?\d{3,4}(?![\w/])")
BANK_RE = re.compile(r"(?:Bank\s*A/?C|Account(?: No)?\.?)\s*:?\s*[\d-]{6,}", re.I)
REGNO_RE = re.compile(r"\b(?:ID|Reg(?:istration)?\.? ?No\.?)\s*:?\s*\d{12}\b|\b(?:19|20)\d{10}\b")
PLATE_RE = re.compile(r"(Vehicle: ?)([A-Z]{1,3} ?\d{1,4}(?: ?[A-Z]\b)?)")
PATRONYMIC_RE = re.compile(
    r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\s+(bin|binti|bte|a/l|a/p)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})\b")
CONTEXT_RE = re.compile(
    r"(?P<pre>\b(?:Dear|Hi|Hello|Attn:?|Contact|Signed(?: for [^:]+)?:|Driver:|Driver signature:|"
    r"call|I am|I'm|my name is|nama saya|Encik|En\.|Puan|Pn\.|Mr\.?|Ms\.?|Mrs\.?|Cik|Tuan)\s+)"
    r"(?P<name>[A-Z][a-z]+(?:\s+(?:[A-Z][a-z]+|bin|binti|a/l|a/p))*)")
NOT_NAMES = {"Sir", "Madam", "Valued", "Customer", "Customers", "Shipper", "Team", "All", "Boss", "Sir/Madam",
             "Customs", "Selat", "Bestari", "Logistics", "Port", "Klang", "Westports", "Northport", "There",
             "Please", "Pelican", "Orchid", "Meridian", "Tanjung", "Admin", "Staff", "Ops", "The", "Our",
             "Good", "Morning", "Afternoon", "Thanks", "Thank", "Regards", "Operations", "Executive"}
CARRIER_ORG = ("Pelican Shipping", "Orchid Container Line", "Meridian Line", "Tanjung Marine")


def _vault() -> sqlite3.Connection:
    con = sqlite3.connect(config.VAULT_DB, check_same_thread=False)
    con.execute("CREATE TABLE IF NOT EXISTS vault(token TEXT PRIMARY KEY, kind TEXT, value TEXT, h TEXT UNIQUE)")
    return con


def _token(kind: str, value: str, fixed: str | None = None) -> str:
    v = value.strip()
    h = hashlib.sha256(f"{kind}|{v.lower()}".encode()).hexdigest()
    with _lock:
        con = _vault()
        r = con.execute("SELECT token FROM vault WHERE h=?", (h,)).fetchone()
        if r:
            return r[0]
        if fixed:
            tok = f"[{fixed}]"
        else:
            n = con.execute("SELECT COUNT(*) FROM vault WHERE kind=?", (kind,)).fetchone()[0] + 1
            tok = f"[{kind}_{n}]"
        con.execute("INSERT OR IGNORE INTO vault VALUES(?,?,?,?)", (tok, kind, v, h))
        con.commit()
        return tok


def unmask(text: str) -> str:
    if not text:
        return text
    con = _vault()
    toks = set(re.findall(r"\[[A-Z]+_[A-Z0-9]+\]", text))
    for t in toks:
        r = con.execute("SELECT value FROM vault WHERE token=?", (t,)).fetchone()
        if r:
            text = text.replace(t, r[0])
    return text


@lru_cache
def lexicon() -> dict:
    import csv
    import io
    import email
    from email import policy
    people: set[str] = set()
    parties: dict[str, str] = {}
    phones: set[str] = set()
    emails: set[str] = set()
    try:
        ev = sqlite3.connect(config.EVIDENCE_DB)
        for pid, name, contact, phone, mail, nric in ev.execute(
                "SELECT party_id, name, contact, phone, email, nric FROM parties"):
            parties[name] = pid
            if contact:
                people.add(contact)
            for x in (phone,):
                if x:
                    phones.add(x)
            if mail:
                emails.add(mail)
        for (pic, contact) in ev.execute("SELECT pic, cust_contact FROM tracker"):
            for x in (pic, contact):
                if x:
                    people.add(re.sub(r"\+?\d[\d\s-]{6,}", "", str(x)).strip())
        for fn, fa, tn, ta, body in ev.execute("SELECT from_name, from_addr, to_name, to_addr, body FROM emails"):
            for n in (fn, tn):
                if n and not any(o in n for o in CARRIER_ORG) and "Notification" not in n:
                    people.add(re.sub(r"\s+(Haulage|Dispatch)$", "", n))
            emails.update(x for x in (fa, ta) if x)
        ev.close()
    except sqlite3.Error:
        pass
    tc = config.COMPANY_DIR / "telegram_contacts.csv"
    if tc.exists():
        for r in csv.DictReader(io.StringIO(tc.read_text(encoding="utf-8"))):
            people.add(r["contact_name"])
            phones.add(r["phone"])
            parties.setdefault(r["company"], r["party_id"])
    allp = {p.strip() for p in people if p and len(p.strip()) >= 3}
    people = {p for p in allp if " " in p}
    parts: set[str] = set()
    for p in allp:
        toks = re.split(r"\s+(?:bin|binti|a/l|a/p)\s+|\s+", p)
        for t in toks:
            if len(t) >= 3 and t[0].isupper() and t not in NOT_NAMES:
                parts.add(t)
        first = p.split()[0]
        if len(first) >= 2:
            parts.add(first)
    return {"people": sorted(people, key=len, reverse=True), "parts": sorted(parts, key=len, reverse=True),
            "parties": dict(sorted(parties.items(), key=lambda kv: -len(kv[0]))),
            "phones": phones, "emails": emails}


def reset_cache():
    lexicon.cache_clear()
    _name_rx.cache_clear()


@lru_cache
def _name_rx():
    lx = lexicon()
    people = re.compile(r"\b(" + "|".join(re.escape(p) for p in lx["people"]) + r")\b", re.I) if lx["people"] else None
    parts = re.compile(r"\b(" + "|".join(re.escape(p) for p in lx["parts"]) + r")\b") if lx["parts"] else None
    parties = re.compile(r"(" + "|".join(re.escape(p) for p in lx["parties"]) + r")", re.I) if lx["parties"] else None
    return people, parts, parties


def mask(text: str, keep_parties: bool = False, ocr: bool = False) -> str:
    if not text:
        return text
    t = text
    if ocr:
        t = FUZZY_NRIC_RE.sub("[NRIC_REMOVED]", t)
        t = OCR_CUE_RE.sub(lambda m: m.group("keep") + " [REMOVED]", t)
        t = FUZZY_PHONE_RE.sub("[PHONE_REMOVED]", t)
    t = NRIC_RE.sub(lambda m: _token("NRIC", m.group(0)), t)
    t = EMAIL_RE.sub(lambda m: _token("EMAIL", m.group(0)), t)
    t = BANK_RE.sub(lambda m: _token("BANKACC", m.group(0)), t)
    t = REGNO_RE.sub(lambda m: _token("REGNO", m.group(0)), t)
    t = PLATE_RE.sub(lambda m: m.group(1) + _token("PLATE", m.group(2)), t)
    t = PHONE_RE.sub(lambda m: _token("PHONE", m.group(0)) if sum(ch.isdigit() for ch in m.group(0)) >= 9
                     and not re.fullmatch(r"\d{8}", m.group(0).strip()) else m.group(0), t)
    people, parts, parties = _name_rx()
    if parties and not keep_parties:
        low = {k.lower(): v for k, v in lexicon()["parties"].items()}

        def _p(m):
            pid = low.get(m.group(0).lower(), "X")
            return _token("PARTY", m.group(0), f"PARTY_{pid}")
        t = parties.sub(_p, t)
    def _patr(m):
        g = m.group(0)
        lead = re.match(r"(?:(?:Dear|Hi|Hello|Attn|Contact|Encik|Puan|Mr|Ms|Mrs|Cik|Tuan)\.?:?\s+)", g)
        pre = lead.group(0) if lead else ""
        return pre + _token("PERSON", g[len(pre):])
    t = PATRONYMIC_RE.sub(_patr, t)
    if people:
        t = people.sub(lambda m: _token("PERSON", m.group(0)), t)
    t = CONTEXT_RE.sub(lambda m: m.group("pre") + (_token("PERSON", m.group("name"))
                                                   if m.group("name").split()[0] not in NOT_NAMES else m.group("name")), t)
    if parts:
        t = parts.sub(lambda m: _token("PERSON", m.group(0)), t)
    return t


def find_pii(text: str) -> list[str]:
    hits = []
    if not text:
        return hits
    clean = re.sub(r"\[[A-Z]+_[A-Z0-9]+\]", " ", text)
    for rx, kind in ((NRIC_RE, "NRIC"), (EMAIL_RE, "EMAIL")):
        hits += [f"{kind}:{m.group(0)}" for m in rx.finditer(clean)]
    for m in PHONE_RE.finditer(clean):
        if sum(ch.isdigit() for ch in m.group(0)) >= 9 and not re.fullmatch(r"\d{8,9}", m.group(0).strip()):
            hits.append(f"PHONE:{m.group(0)}")
    hits += [f"NRIC~:{m.group(0)}" for m in FUZZY_NRIC_RE.finditer(clean)]
    hits += [f"PHONE~:{m.group(0)}" for m in FUZZY_PHONE_RE.finditer(clean)]
    people, _, _ = _name_rx()
    if people:
        hits += [f"NAME:{m.group(0)}" for m in people.finditer(clean)]
    return hits


def redact_image(img, keep_words: set[str] | None = None):
    import pytesseract
    from PIL import ImageDraw
    if config.TESSERACT_CMD:
        pytesseract.pytesseract.tesseract_cmd = config.TESSERACT_CMD
    out = img.convert("RGB").copy()
    draw = ImageDraw.Draw(out)
    d = pytesseract.image_to_data(out, output_type=pytesseract.Output.DICT)
    lines: dict[tuple, list[int]] = {}
    for i, w in enumerate(d["text"]):
        if w.strip():
            lines.setdefault((d["block_num"][i], d["par_num"][i], d["line_num"][i]), []).append(i)
    full = " ".join(w for w in d["text"] if w.strip())
    id_card = bool(re.search(r"IDENTITY\s*CARD|KAD\s*PENGENALAN", full, re.I))
    for key, idx in lines.items():
        words = [d["text"][i] for i in idx]
        line = " ".join(words)
        boxes = [(d["left"][i], d["top"][i], d["left"][i] + d["width"][i], d["top"][i] + d["height"][i]) for i in idx]
        whole = (id_card and not re.search(r"IDENTITY|CARD|SPECIMEN", line, re.I)) or \
            re.search(r"\b(pls|please)\s+call\b|signature|signed", line, re.I) or \
            (sum(float(d["conf"][i]) for i in idx) / len(idx) < 35 and len(line) > 4)
        if whole:
            x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
            x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
            draw.rectangle([x0 - 4, y0 - 4, x1 + 40, y1 + 4], fill="black")
            continue
        masked = mask(line)
        if masked != line:
            for i, b in zip(idx, boxes):
                w = d["text"][i]
                if mask(w) != w or re.search(r"\d{3,}", w) or w.istitle() and mask(line).count("[") and w in line \
                        and mask(w.strip(",.:")) != w.strip(",.:"):
                    draw.rectangle([b[0] - 2, b[1] - 2, b[2] + 2, b[3] + 2], fill="black")
            for tok_val in re.findall(r"[A-Z][a-z]+", line):
                if mask(tok_val) != tok_val:
                    for i, b in zip(idx, boxes):
                        if d["text"][i].strip(",.:") == tok_val:
                            draw.rectangle([b[0] - 2, b[1] - 2, b[2] + 2, b[3] + 2], fill="black")
    return out
