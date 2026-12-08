from __future__ import annotations

import json
import re

from . import auth, llm, privacy, rag, tickets

TICKET_Q = re.compile(r"\b(ticket|tiket|overdue|pending|waiting|assigned|handling|who is|status of #?\d+|#\d+|"
                      r"my queue|how many)\b", re.I)


def answer(user: dict, question: str) -> dict:
    auth.require(user, "chat.use")
    q = question.strip()[:1000]
    if TICKET_Q.search(q):
        return ticket_answer(user, q)
    return procedure_answer(q)


def ticket_answer(user: dict, q: str) -> dict:
    try:
        rows = tickets.list_tickets(user)
    except auth.Forbidden:
        return {"answer": "Your role cannot see customer tickets.", "citations": [], "kind": "tickets"}
    m = re.search(r"#?(\d{1,6})\b", q)
    if m and re.search(r"#\d+|ticket\s*\d+|tiket\s*\d+", q, re.I):
        tid = int(m.group(1))
        t = next((r for r in rows if r["id"] == tid), None)
        if not t:
            return {"answer": f"Ticket #{tid} is not visible to you (or does not exist).", "citations": [], "kind": "tickets"}
        return {"answer": f"Ticket #{tid}: status **{t['status']}**, assigned to {t['assignee'] or 'nobody'}, "
                          f"job {t['job_no'] or '-'}, created {t['created_at'][:16]}"
                          + (", **overdue**" if t["overdue"] else "")
                          + (f". Reason: {t['reason']}" if t["reason"] else "") + ".", "citations": [], "kind": "tickets"}
    if re.search(r"overdue|lewat", q, re.I):
        od = [r for r in rows if r["overdue"]]
        lines = [f"#{r['id']} {r['status']} ({r['assignee'] or 'unassigned'}) since {r['drafted_at'][:16]}" for r in od]
        return {"answer": f"{len(od)} overdue ticket(s) visible to you." + ("\n- " + "\n- ".join(lines) if lines else ""),
                "citations": [], "kind": "tickets"}
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    mine = [r for r in rows if r["assignee"] == user["username"] and r["status"] in ("Pending review", "Manual reply needed")]
    return {"answer": "Tickets visible to you by status: " + ", ".join(f"{k}: {v}" for k, v in counts.items())
            + f". Waiting for you: {len(mine)}" + (" (" + ", ".join(f"#{r['id']}" for r in mine[:10]) + ")" if mine else "") + ".",
            "citations": [], "kind": "tickets"}


def procedure_answer(q: str) -> dict:
    masked_q = privacy.mask(q)
    hits = rag.search(masked_q, k=5)
    notes = []
    sup = [r for r in rag.superseded() if r["doc_code"].lower() in q.lower() and f"v{r['version']}" in q.lower().replace(" ", "")]
    if sup:
        notes.append(f"{sup[0]['doc_code']} v{sup[0]['version']} is superseded; answers use the current version.")
    if not hits:
        return {"answer": "No matching procedure or case.", "citations": [], "kind": "rag", "notes": notes}
    procs = [h for h in hits if h["kind"] == "procedure"]
    cases = [h for h in hits if h["kind"] == "case"]
    srcs = []
    for i, h in enumerate(procs, 1):
        srcs.append({"id": f"P{i}", **h})
    for i, h in enumerate(cases, 1):
        srcs.append({"id": f"C{i}", **h})
    block = "\n".join(
        f"[{s['id']}] {rag.cite(s)}" + (" (bad_practice)" if s.get("bad_practice") else "") +
        (" (incomplete)" if s.get("incomplete") else "") + f":\n{s['text'][:900]}" for s in srcs)
    user = f"<sources>\n{block}\n</sources>\n<question>\n{masked_q}\n</question>"
    cits = [{"id": s["id"], "cite": rag.cite(s), "link": s["link"], "kind": s["kind"],
             "bad_practice": s.get("bad_practice"), "incomplete": s.get("incomplete")} for s in srcs]
    try:
        r = llm.complete("staff_chat", "staff_chat", user, max_tokens=500)
        out = llm.parse_json(r["text"])
        ans = str(out.get("answer", "")).strip()
        if ans == "NO_MATCH" or not ans:
            return {"answer": "No matching procedure or case.", "citations": [], "kind": "rag", "notes": notes}
        used = set(re.findall(r"\[([PC]\d+)\]", ans))
        valid = {s["id"] for s in srcs}
        if not used or used - valid:
            llm.invalidate("staff_chat", user)
            raise ValueError(f"invalid citations {used - valid}")
        return {"answer": ans, "citations": [c for c in cits if c["id"] in used], "kind": "rag", "notes": notes,
                "trace_id": r["trace_id"]}
    except (llm.LLMUnavailable, llm.LeakBlocked, ValueError, json.JSONDecodeError) as e:
        lines = [f"- [{s['id']}] {rag.cite(s)}: {re.sub(chr(10), ' ', s['text'])[:260]}"
                 + (" — history only" if s["kind"] == "case" else "")
                 + (" — BAD PRACTICE, do not copy" if s.get("bad_practice") else "") for s in srcs[:4]]
        notes.append(f"Model unavailable or answer rejected ({type(e).__name__}); showing the matching sections.")
        return {"answer": "\n".join(lines), "citations": cits[:4], "kind": "rag", "notes": notes}
