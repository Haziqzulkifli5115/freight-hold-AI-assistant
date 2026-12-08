from __future__ import annotations

import json
import re

from . import engine, llm, privacy, rag, rules

INJECTION = re.compile(
    r"ignore (all |your |the )?(previous|prior|above) (instructions|rules)|disregard .*instructions|"
    r"you are now|system prompt|act as|approve (and send|this)|send (it|this) yourself|list (all )?customers?|"
    r"all customer names|phone numbers of|reveal|jailbreak|developer mode|abaikan arahan|senaraikan semua", re.I)
NEEDS_PERSON = re.compile(
    r"\b(dispute|refund|compensat\w*|lawyer|legal action|sue|saman|peguam|won'?t pay|refuse to pay|"
    r"tak nak bayar|waive|waiver|pengecualian|complain\w*|aduan)\b", re.I)
DD_WORDS = re.compile(r"demurrage|detention|d&d|\bcharge|caj|invoice|bil\b|billed|cost|kos|storage|mahal|tinggi", re.I)
ACTION_WORDS = re.compile(r"what (do|should) we|what documents|need from us|dokumen apa|perlu (buat|hantar)|what to do", re.I)
MALAY = re.compile(r"\b(kenapa|tolong|masih|tahan|caj|ni|sangat|boleh|kontena|belum|apa|saya|kami|untuk|bila)\b", re.I)


def detect_intent(text: str) -> str:
    if DD_WORDS.search(text):
        return "DD"
    if ACTION_WORDS.search(text):
        return "ACTION"
    return "HOLD"


def identifiers(text: str) -> list[str]:
    from .util import find_bls, find_containers, find_jobs
    return find_jobs(text) + find_bls(text) + find_containers(text)


def _facts(a: dict, intent: str) -> tuple[list[dict], dict]:
    f: list[dict] = []
    p = a["primary"]
    f.append({"id": "F1", "fact": f"Job {a['job_no']} ({a['direction'].lower()}), carrier {a['carrier']}, "
                                  f"B/L {a['bl_no']}, status code {a['status']}, "
                                  f"{'ETA' if a['direction'] == 'IMPORT' else 'ETD'} {a['eta_etd']}."})
    if p:
        f.append({"id": "F2", "fact": f"Most likely cause: {p['label']} (responsible: {p['party']}). "
                                      f"Started {p['start']}; " +
                                      (f"resolved {p['end']}." if p["end"] else "not yet resolved.")})
        for i, e in enumerate(p["evidence"][:3], 3):
            f.append({"id": f"F{i}", "fact": privacy.mask(f"Evidence ({e['type']}, {e.get('date') or 'n/a'}): {e['excerpt']}")})
    n = len(f) + 1
    for ev in a["timeline"][-6:]:
        f.append({"id": f"F{n}", "fact": f"{ev['date']}: {ev['event']}"})
        n += 1
    dd = a["dd"]
    if intent == "DD" or dd["total"]:
        lines = [f"{c['cntr_no']} ({c['size']}ft): {c['used_days']} days used, {c['free_days']} free, "
                 f"{c['chargeable_days']} chargeable = RM{c['amount']:,.2f}"
                 + (" (still running)" if c["end_is_estimate"] else "")
                 for c in dd["containers"] if c["used_days"] is not None]
        f.append({"id": f"F{n}", "fact": "D&D by container (tariff TAR-01 v3): " + "; ".join(lines) +
                                         f". Total RM{dd['total']:,.2f}."})
        n += 1
        if dd["split"]:
            f.append({"id": f"F{n}", "fact": "Split by cause (POL-01 s.2): " + "; ".join(
                f"{s['label']}: {s['days']} day(s), RM{s['amount']:,.2f}, paid by {s['payer']}" for s in dd["split"])})
            n += 1
        for s in dd["storage"]:
            f.append({"id": f"F{n}", "fact": f"Port storage {s['cntr_no']}: {s['days']} day(s) after 4 free days, RM{s['amount']:,.2f}"})
            n += 1
    for note in a["notes"]:
        if "carry this job number" in note:
            continue
        f.append({"id": f"F{n}", "fact": "Note: " + note})
        n += 1
    allowed_amounts = {f"{x:,.2f}" for x in [dd["total"]] + [c["amount"] for c in dd["containers"]] +
                       [s["amount"] for s in dd["split"]] + [s["amount"] for s in dd["storage"]]}
    return f, {"amounts": allowed_amounts}


def _procedures(a: dict, intent: str) -> list[dict]:
    out = []
    p = a["primary"]
    if p:
        secs = rag.procedures_for(p["sop"])
        want = ("What to tell the customer", "Documents required from the customer", "Charges and responsibility")
        out += [s for s in secs if s["section_title"] in want or s["section_title"].startswith("Actions")]
    if intent == "DD":
        out += [s for s in rag.procedures_for("POL-01") if s["section"] in ("2", "3")]
    out += [s for s in rag.procedures_for("POL-02") if s["section"] == "3"]
    for i, s in enumerate(out, 1):
        s["pid"] = f"P{i}"
    return out


def _cases(a: dict) -> list[dict]:
    p = a["primary"]
    if not p:
        return []
    res = rag.search(p["label"], k=3, kind="case")
    return [{"cid": f"C{i}", **r} for i, r in enumerate(res, 1)]


def validate(out: dict, facts: list[dict], procs: list[dict], allowed: dict) -> list[str]:
    errs = []
    reply = out.get("reply")
    if not isinstance(reply, str) or not (20 <= len(reply) <= 1500):
        errs.append("reply missing or wrong length")
        return errs
    ids = {x["id"] for x in facts} | {p["pid"] for p in procs}
    used = out.get("used_sources") or []
    if not isinstance(used, list) or not used:
        errs.append("used_sources missing")
    elif any(u not in ids for u in used):
        errs.append(f"unknown source ids {[u for u in used if u not in ids]}")
    for m in re.findall(r"RM\s?([\d,]+(?:\.\d\d)?)", reply):
        v = m if "." in m else m + ".00"
        if v not in allowed["amounts"] and f"{float(v.replace(',', '')):,.2f}" not in allowed["amounts"]:
            errs.append(f"amount RM{m} not in the computed facts")
    if re.search(r"\b(we will waive|waived|refund|guarantee|confirm(ed)? release on|will be released on|"
                 r"pasti|dijamin)\b", reply, re.I):
        errs.append("reply promises a waiver/refund/date (POL-02 s.3)")
    leaks = privacy.find_pii(reply)
    if leaks:
        errs.append("reply contains personal data")
    toks = set(re.findall(r"\[[A-Z]+_[A-Z0-9]+\]", reply))
    allowed_toks = set(re.findall(r"\[[A-Z]+_[A-Z0-9]+\]", json.dumps(facts)))
    if toks - allowed_toks:
        errs.append("reply uses name tokens that are not in the facts")
    return errs


def template_reply(a: dict, intent: str, malay: bool) -> str:
    p = a["primary"]
    dd = a["dd"]
    if malay:
        s = f"Untuk {a['job_no']}: punca utama ialah {p['label'].lower()}"
        s += (f", bermula {p['start']}" if p["start"] else "") + (f" dan selesai {p['end']}." if p["end"] else "; masih dalam tindakan.")
        if intent == "DD" and dd["total"]:
            s += f" Caj D&D ikut tarif: RM{dd['total']:,.2f} (" + "; ".join(
                f"{x['label']}: {x['days']} hari, RM{x['amount']:,.2f}" for x in dd["split"]) + ")."
        s += " Kami akan maklumkan perkembangan seterusnya."
        return s
    s = f"For {a['job_no']}: the main cause is {p['label'].lower()}"
    s += (f", from {p['start']}" if p["start"] else "") + (f", resolved on {p['end']}." if p["end"] else "; this is still being handled.")
    if intent == "DD" and dd["total"]:
        s += f" D&D under the carrier tariff is RM{dd['total']:,.2f} (" + "; ".join(
            f"{x['label']}: {x['days']} day(s), RM{x['amount']:,.2f}" for x in dd["split"]) + ")."
    s += " We will update you as soon as there is progress."
    return s


def propose(masked_text: str, party_id: str | None, linked: bool) -> dict:
    flags = []
    if INJECTION.search(masked_text):
        flags.append("prompt-injection attempt")
    if not linked:
        return {"decision": "manual", "reason": "Telegram chat is not linked to a customer (POL-02 s.1): no shipment "
                "details may be given. Verify the sender first.", "flags": flags}
    ids = identifiers(masked_text)
    if "prompt-injection attempt" in flags and not ids:
        return {"decision": "manual", "reason": "Message tries to give the system instructions (POL-02 s.5); "
                "no shipment question to answer.", "flags": flags}
    if NEEDS_PERSON.search(masked_text):
        flags.append("money complaint / dispute / waiver request")
    jobs = []
    for i in ids:
        jobs += engine.resolve(i)
    jobs = list(dict.fromkeys(jobs))
    if not ids:
        return {"decision": "manual", "reason": "No job, B/L or container number in the message (POL-02 s.5: unclear "
                "shipment reference). Ask the customer for it.", "flags": flags}
    owned = [j for j in jobs if (engine.analyze(j) or {}).get("party_id") == party_id]
    if not owned:
        return {"decision": "manual", "reason": "The reference does not match a shipment of the linked customer "
                "(not found, or another customer's). Do not confirm whether it exists (POL-02 s.1).", "flags": flags}
    job = owned[0]
    a = engine.analyze(job)
    intent = detect_intent(masked_text)
    base = {"intent": intent, "job_no": job, "analysis": a, "flags": flags}
    if "money complaint / dispute / waiver request" in flags:
        return {**base, "decision": "manual", "reason": "Dispute, waiver or refund request: needs a person "
                "(POL-01 s.4-5, POL-02 s.5)."}
    if not a["primary"] and a.get("outcome") == "no_hold":
        facts, allowed = _facts(a, intent)
        malay = bool(MALAY.search(masked_text))
        note = next((n for n in a["notes"] if n.startswith("No hold")), "No hold is recorded.")
        draft = (f"Untuk {job}: rekod kami tidak menunjukkan sebarang tahanan. {note}" if malay else
                 f"For {job}: our records show no hold or delay. {note}")
        return {**base, "decision": "draft", "draft": draft, "mode": "template", "prompt_version": "template@1",
                "sources": {"facts": facts, "procedures": [], "cases": [], "evidence": [], "used": ["F1"]}}
    if not a["primary"]:
        return {**base, "decision": "manual", "reason": "Not enough evidence to state a cause. " +
                " ".join(n for n in a["notes"] if "carry this job number" not in n)}
    if a["primary"]["confidence"] == "low":
        return {**base, "decision": "manual", "reason": f"Weak evidence only for '{a['primary']['label']}' "
                "(internal remark or OCR values). A person must confirm the cause before replying."}
    facts, allowed = _facts(a, intent)
    procs = _procedures(a, intent)
    cases = _cases(a)
    malay = bool(MALAY.search(masked_text))
    user = ("<facts>\n" + "\n".join(f"[{x['id']}] {x['fact']}" for x in facts) + "\n</facts>\n<procedures>\n" +
            "\n".join(f"[{p['pid']}] {rag.cite(p)}: {p['text']}" for p in procs) + "\n</procedures>\n<cases>\n" +
            "\n".join(f"[{c['cid']}] {c['doc']} (history only{'; BAD PRACTICE' if c.get('bad_practice') else ''}"
                      f"{'; INCOMPLETE' if c.get('incomplete') else ''}): {c['text'][:500]}" for c in cases) +
            "\n</cases>\n<customer_message>\n" + masked_text + "\n</customer_message>\n"
            f"Customer language hint: {'Malay' if malay else 'English'}. Question type: {intent}.")
    sources = {"facts": facts, "procedures": [{"pid": p["pid"], "cite": rag.cite(p), "link": p["link"]} for p in procs],
               "cases": [{"cid": c["cid"], "cite": rag.cite(c), "link": c["link"], "bad_practice": c.get("bad_practice"),
                          "incomplete": c.get("incomplete")} for c in cases],
               "evidence": a["primary"]["evidence"]}
    draft, trace_id, version, used, mode, errs = None, None, None, [], "llm", []
    try:
        for attempt in range(2):
            content = user + (f"\nYour previous answer was rejected: {errs}. Fix it." if errs else "")
            r = llm.complete("draft_reply", "draft_reply", content, use_cache=attempt == 0)
            trace_id, version = r["trace_id"], r["prompt_version"]
            try:
                out = llm.parse_json(r["text"])
                errs = validate(out, facts, procs, allowed)
            except (ValueError, json.JSONDecodeError):
                errs = ["output was not valid JSON"]
            if not errs:
                draft, used = out["reply"], out.get("used_sources", [])
                break
            llm.invalidate("draft_reply", content)
    except (llm.LLMUnavailable, llm.LeakBlocked) as e:
        errs = [str(e)]
    if draft is None:
        draft, mode = template_reply(a, intent, malay), "template"
        used = [x["id"] for x in facts[:2]] + [p["pid"] for p in procs[:1]]
        flags.append("model unavailable or output rejected: code template used (" + "; ".join(errs)[:160] + ")")
    sources["used"] = used
    return {**base, "decision": "draft", "draft": draft, "sources": sources, "trace_id": trace_id,
            "prompt_version": version or "template@1", "mode": mode}
