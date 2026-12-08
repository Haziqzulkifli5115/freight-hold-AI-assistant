from __future__ import annotations

import re
from datetime import date, datetime

CNTR_RE = re.compile(r"\b([A-Za-z]{4})[\s\-]?(\d{3})[\s\-]?(\d{3})[\s\-]?(\d)\b")
CNTR_RE2 = re.compile(r"\b([A-Za-z]{4})[\s\-]?(\d{6})[\s\-]?(\d)\b")
JOB_RE = re.compile(r"\b((?:IM|EX)26\d{4})\b", re.I)
BL_RE = re.compile(r"\b((?:PLCN|ORCH|MRDN|TJMR)26\d{6})\b", re.I)
INV_RE = re.compile(r"\b([SE]I-26-\d{4})\b")

CARRIERS = {"PLCN": "Pelican Shipping", "ORCH": "Orchid Container Line",
            "MRDN": "Meridian Line", "TJMR": "Tanjung Marine"}
MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def norm_cntr(s: str | None) -> str | None:
    if not s:
        return None
    t = re.sub(r"[^A-Za-z0-9]", "", str(s)).upper()
    return t if re.fullmatch(r"[A-Z]{4}\d{7}", t) else None


def find_containers(text: str) -> list[str]:
    out = []
    for rx in (CNTR_RE, CNTR_RE2):
        for m in rx.finditer(text or ""):
            c = norm_cntr("".join(m.groups()))
            if c and c[:4] not in ("PAGE",) and c not in out:
                out.append(c)
    return out


def find_jobs(text: str) -> list[str]:
    return list(dict.fromkeys(j.upper() for j in JOB_RE.findall(text or "")))


def find_bls(text: str) -> list[str]:
    return list(dict.fromkeys(b.upper() for b in BL_RE.findall(text or "")))


def parse_date(v, default_year: int = 2026) -> str | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[ T].*)?", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 100 else y
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{1,2})[\s\-]([A-Za-z]{3})[A-Za-z]*(?:[\s\-](\d{2,4}))?", s)
    if m and m.group(2).lower() in MONTHS:
        y = int(m.group(3)) if m.group(3) else default_year
        y = y + 2000 if y < 100 else y
        return date(y, MONTHS[m.group(2).lower()], int(m.group(1))).isoformat()
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", s)
    if m:
        return date(default_year, int(m.group(2)), int(m.group(1))).isoformat()
    return None


def parse_amount(s) -> float | None:
    if s is None:
        return None
    t = str(s).strip()
    if not t:
        return None
    neg = t.endswith("-") or t.startswith("-")
    t = t.strip("-").replace(".", "").replace(",", ".")
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def days_between(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days
