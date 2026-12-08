from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache

from . import config

STORAGE_FREE_DAYS = 4
STORAGE_RATE = {20: 30.0, 40: 60.0}


@lru_cache
def tariff() -> dict:
    rows = list(csv.DictReader(io.StringIO(
        (config.EXPORTS_DIR / "REF_carrier_free_time_and_tariff.csv").read_text(encoding="utf-8"))))
    out: dict = {}
    for r in rows:
        if not r.get("carrier") or not (r.get("import_combined_free_days") or "").isdigit():
            continue
        c = out.setdefault(r["carrier_code"], {"carrier": r["carrier"],
                                               "import_free": int(r["import_combined_free_days"]),
                                               "export_free": int(r["export_empty_detention_free_days"]),
                                               "tiers": []})
        c["tiers"].append({"days": None if r["tier_days"] == "thereafter" else int(r["tier_days"]),
                           20: float(r["rate_20ft_RM_per_day"]), 40: float(r["rate_40ft_RM_per_day"])})
    return out


def tier_amount(carrier: str, size: int, days: int) -> tuple[float, list[str]]:
    left, total, lines = days, 0.0, []
    for t in tariff()[carrier]["tiers"]:
        if left <= 0:
            break
        n = left if t["days"] is None else min(left, t["days"])
        rate = t[40 if size >= 40 else 20]
        total += n * rate
        lines.append(f"{n} day(s) x RM{rate:,.0f}")
        left -= n
    return round(total, 2), lines


@dataclass
class ContainerDD:
    cntr: str
    size: int
    start: str | None
    end: str | None
    end_is_estimate: bool
    free_days: int
    used_days: int | None = None
    chargeable: int = 0
    amount: float = 0.0
    working: list[str] = field(default_factory=list)


def container_dd(carrier: str, direction: str, cntr: dict, today: str | None = None) -> ContainerDD:
    t = tariff()[carrier]
    if direction == "IMPORT":
        start, end, free = cntr.get("disch"), cntr.get("empty_rtn"), t["import_free"]
    else:
        start, end, free = cntr.get("gate_out"), cntr.get("gate_in"), t["export_free"]
    est = False
    if start and not end:
        end, est = (today or config.TODAY), True
    r = ContainerDD(cntr["cntr_no"], int(cntr.get("size") or 20), start, end, est, free)
    if not start:
        return r
    r.used_days = (date.fromisoformat(end) - date.fromisoformat(start)).days
    r.chargeable = max(0, r.used_days - free)
    r.amount, r.working = tier_amount(carrier, r.size, r.chargeable)
    return r


def storage(cntr: dict, sailing: str | None) -> tuple[int, float]:
    if not (cntr.get("gate_in") and sailing):
        return 0, 0.0
    days = (date.fromisoformat(sailing) - date.fromisoformat(cntr["gate_in"])).days - STORAGE_FREE_DAYS
    days = max(0, days)
    return days, days * STORAGE_RATE[40 if int(cntr.get("size") or 20) >= 40 else 20]


def split_by_cause(total: float, chargeable: int, holds: list[dict]) -> list[dict]:
    out, used = [], 0
    for h in holds:
        if chargeable <= 0:
            break
        d = min(chargeable, max(0, int(h.get("hold_days") or 0)))
        d = min(d, chargeable - used)
        if d <= 0:
            continue
        used += d
        out.append({**h, "days": d, "amount": round(total * d / chargeable, 2)})
    if chargeable > used:
        d = chargeable - used
        out.append({"cause": None, "label": "No recorded cause", "party": "Unknown", "payer": "To be confirmed",
                    "days": d, "amount": round(total * d / chargeable, 2)})
    return out
