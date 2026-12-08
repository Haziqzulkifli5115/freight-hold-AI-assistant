from __future__ import annotations

import re
from difflib import SequenceMatcher


def _norm_name(s: str | None) -> str:
    s = (s or "").lower()
    s = re.sub(r"\bsdn\.?\s*bhd\.?|\bsdn\b|\bbhd\b|\bco\.?,?\s*ltd\.?|\bltd\.?|\bpte\b|\benterprise\b", " ", s)
    return re.sub(r"[^a-z0-9]", "", s)


def same_company(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return True
    x, y = _norm_name(a), _norm_name(b)
    return x == y or SequenceMatcher(None, x, y).ratio() >= 0.85


def compare(docs: list[dict]) -> list[dict]:
    docs = [d for d in docs if "weak" not in (d.get("via") or "")]
    by = {}
    for d in docs:
        by.setdefault(d["doc_type"], []).append(d)
    out: list[dict] = []
    bl = (by.get("BL") or [None])[0]
    others = [d for t in ("INVOICE", "PACKING_LIST", "K1", "K2") for d in by.get(t, [])]
    if not bl:
        return out
    bf = bl["fields"]
    for d in others:
        f = d["fields"]
        note = (" (low-quality scan: check by eye)" if d.get("low_quality") or bl.get("low_quality") else
                " (read by OCR: verify on the scan)" if "ocr" in (d.get("method"), bl.get("method")) else "")
        bad_val = lambda v: v and re.search(r"DECLARANT|LICENSED|IMPORTER|EXPORTER", v, re.I)
        if not bad_val(f.get("consignee")) and not bad_val(bf.get("consignee")) and \
                not same_company(bf.get("consignee"), f.get("consignee")):
            out.append({"field": "consignee", "a": bl["id"], "a_val": bf.get("consignee"),
                        "b": d["id"], "b_val": f.get("consignee"), "note": note})
        if d["doc_type"] == "PACKING_LIST":
            gw_a, gw_b = bf.get("gross_kg"), f.get("gross_kg")
            if gw_a and gw_b and abs(gw_a - gw_b) / max(gw_a, gw_b) > 0.02:
                out.append({"field": "gross weight (kg)", "a": bl["id"], "a_val": gw_a, "b": d["id"],
                            "b_val": gw_b, "note": note})
            pk_a, pk_b = bf.get("packages"), f.get("packages")
            if pk_a and pk_b and pk_a != pk_b:
                out.append({"field": "packages", "a": bl["id"], "a_val": pk_a, "b": d["id"], "b_val": pk_b,
                            "note": note})
    inv = (by.get("INVOICE") or [None])[0]
    dec = (by.get("K1") or by.get("K2") or [None])[0]
    if inv and dec and inv["fields"].get("quantity") and dec["fields"].get("quantity"):
        if inv["fields"]["quantity"] != dec["fields"]["quantity"]:
            out.append({"field": "quantity (units)", "a": inv["id"], "a_val": inv["fields"]["quantity"],
                        "b": dec["id"], "b_val": dec["fields"]["quantity"], "note": ""})
    return out
