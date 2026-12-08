from __future__ import annotations

import json
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage

from . import agent, auth, config, db, privacy

PRIVACY_NOTICE = ("\n\n— Selat Bestari Logistics uses your messages only to answer your shipment questions. "
                  "Telegram is an overseas service; please do not send ID card copies or other personal documents here.")

STATUSES = ["New", "Pending review", "Manual reply needed", "Approved", "Sent", "Rejected", "Closed"]


def intake(update: dict) -> int | None:
    msg = update.get("message") or update.get("edited_message")
    if not msg or "text" not in msg:
        return None
    chat_id = str(msg["chat"]["id"])
    text = msg["text"][:4000]
    masked = privacy.mask(text)
    with db.tx() as c:
        cur = c.execute("INSERT OR IGNORE INTO messages(update_id,chat_id,text_masked,received_at) VALUES(?,?,?,?)",
                        (update["update_id"], chat_id, masked, db.now()))
        if cur.rowcount == 0:
            return None
        mid = cur.lastrowid
        link = c.execute("SELECT party_id FROM telegram_links WHERE chat_id=? AND active=1", (chat_id,)).fetchone()
        recent = c.execute("SELECT COUNT(*) FROM messages WHERE chat_id=? AND received_at > ?",
                           (chat_id, (datetime.now().astimezone() - timedelta(minutes=1)).isoformat(timespec="seconds"))).fetchone()[0]
        delay = (datetime.now().astimezone() + timedelta(seconds=60)).isoformat(timespec="seconds") \
            if recent > config.CUSTOMER_MSG_PER_MIN else None
        cur = c.execute("INSERT INTO tickets(message_id,chat_id,party_id,status,created_at,lease_until) VALUES(?,?,?,?,?,?)",
                        (mid, chat_id, link["party_id"] if link else None, "New", db.now(), delay))
        tid = cur.lastrowid
    db.audit("telegram", "system", "TICKET_NEW", tid, {"chat_linked": bool(link)})
    return tid


def _assign(c) -> str | None:
    r = c.execute("""SELECT u.username, (SELECT COUNT(*) FROM tickets t WHERE t.assignee=u.username
                     AND t.status IN ('Pending review','Manual reply needed')) n
                     FROM users u WHERE u.role='ops' AND u.active=1 ORDER BY n, u.username LIMIT 1""").fetchone()
    return r["username"] if r else None


def claim_next() -> int | None:
    lease = (datetime.now().astimezone() + timedelta(minutes=3)).isoformat(timespec="seconds")
    with db.tx() as c:
        r = c.execute("""SELECT id FROM tickets WHERE status='New' AND (lease_until IS NULL OR lease_until < ?)
                         AND attempts < 3 ORDER BY id LIMIT 1""", (db.now(),)).fetchone()
        if not r:
            return None
        c.execute("UPDATE tickets SET lease_until=?, attempts=attempts+1 WHERE id=?", (lease, r["id"]))
        return r["id"]


def process(tid: int):
    c = db.connect()
    t = c.execute("SELECT t.*, m.text_masked FROM tickets t JOIN messages m ON m.id=t.message_id WHERE t.id=?",
                  (tid,)).fetchone()
    if not t or t["status"] != "New":
        return
    res = agent.propose(t["text_masked"], t["party_id"], linked=bool(t["party_id"]))
    analysis = res.get("analysis")
    with db.tx() as w:
        assignee = _assign(w)
        if res["decision"] == "draft":
            first = not w.execute("SELECT 1 FROM tickets WHERE chat_id=? AND status IN ('Sent','Closed') LIMIT 1",
                                  (t["chat_id"],)).fetchone()
            if first:
                res["draft"] += PRIVACY_NOTICE
            w.execute("INSERT INTO drafts(ticket_id,version,text,author,created_at,prompt_version,trace_id) "
                      "VALUES(?,?,?,?,?,?,?)", (tid, 1, res["draft"], "agent", db.now(), res["prompt_version"],
                                                res.get("trace_id")))
            status = "Pending review"
        else:
            status = "Manual reply needed"
        w.execute("""UPDATE tickets SET status=?, reason=?, intent=?, job_no=?, assignee=?, drafted_at=?,
                     analysis=?, sources=?, flags=?, lease_until=NULL WHERE id=? AND status='New'""",
                  (status, res.get("reason"), res.get("intent"), res.get("job_no"), assignee, db.now(),
                   json.dumps(_slim(analysis), default=str) if analysis else None,
                   json.dumps(res.get("sources"), default=str) if res.get("sources") else None,
                   json.dumps(res.get("flags", [])), tid))
    db.audit("agent", "system", "TICKET_" + ("DRAFTED" if status == "Pending review" else "MANUAL"), tid,
             {"reason": res.get("reason"), "flags": res.get("flags"), "mode": res.get("mode")})


def _slim(a: dict | None) -> dict | None:
    if not a:
        return None
    a = json.loads(json.dumps(a, default=str))
    for c in [a.get("primary")] + a.get("others", []):
        if c:
            for e in c["evidence"]:
                e["excerpt"] = privacy.mask(e.get("excerpt", ""))
    a.pop("customer", None)
    return a


def visible_filter(user: dict) -> tuple[str, list]:
    if auth.can(user, "ticket.view_all"):
        return "1=1", []
    if auth.can(user, "ticket.view_own"):
        return "(assignee=? OR assignee IS NULL)", [user["username"]]
    raise auth.Forbidden("no ticket access")


def list_tickets(user: dict, status: str | None = None, overdue_only: bool = False) -> list[dict]:
    where, args = visible_filter(user)
    q = f"SELECT * FROM tickets WHERE {where}"
    if status:
        q += " AND status=?"
        args.append(status)
    rows = [dict(r) for r in db.connect().execute(q + " ORDER BY id DESC", args)]
    for r in rows:
        r["overdue"] = is_overdue(r)
    return [r for r in rows if r["overdue"]] if overdue_only else rows


def is_overdue(t: dict) -> bool:
    if t["status"] not in ("Pending review", "Manual reply needed") or not t["drafted_at"]:
        return False
    age = datetime.now().astimezone() - datetime.fromisoformat(t["drafted_at"])
    return age > timedelta(minutes=config.REVIEW_REMINDER_MINUTES)


def pending_count(user: dict) -> int:
    if not auth.can(user, "ticket.approve"):
        return 0
    where, args = visible_filter(user)
    return db.connect().execute(f"SELECT COUNT(*) FROM tickets WHERE {where} AND status='Pending review'",
                                args).fetchone()[0]


def get(user: dict, tid: int) -> dict:
    where, args = visible_filter(user)
    c = db.connect()
    t = c.execute(f"SELECT * FROM tickets WHERE id=? AND {where}", [tid] + args).fetchone()
    if not t:
        raise auth.Forbidden("ticket not found or not visible to you")
    t = dict(t)
    m = c.execute("SELECT * FROM messages WHERE id=?", (t["message_id"],)).fetchone()
    t["message_masked"] = m["text_masked"]
    t["drafts"] = [dict(d) for d in c.execute("SELECT * FROM drafts WHERE ticket_id=? ORDER BY version", (tid,))]
    t["outbox"] = dict(o) if (o := c.execute("SELECT * FROM outbox WHERE ticket_id=?", (tid,)).fetchone()) else None
    t["analysis"] = json.loads(t["analysis"]) if t["analysis"] else None
    t["sources"] = json.loads(t["sources"]) if t["sources"] else None
    t["flags"] = json.loads(t["flags"]) if t["flags"] else []
    t["history"] = [dict(a) for a in c.execute("SELECT * FROM audit WHERE ticket_id=? ORDER BY id", (tid,))]
    t["overdue"] = is_overdue(t)
    return t


def reveal(user: dict, text: str, tid: int | None = None) -> str:
    auth.require(user, "pii.reveal")
    db.audit(user["username"], user["role"], "PII_REVEAL", tid)
    return privacy.unmask(text)


def approve(user: dict, tid: int, final_text: str | None = None, note: str = ""):
    auth.require(user, "ticket.approve")
    t = get(user, tid)
    if t["status"] not in ("Pending review", "Manual reply needed"):
        raise ValueError(f"ticket is {t['status']}")
    last = t["drafts"][-1]["text"] if t["drafts"] else ""
    text = (final_text if final_text is not None else last).strip()
    if not text:
        raise ValueError("empty reply")
    if t["status"] == "Manual reply needed" and not t["party_id"] and t["job_no"]:
        raise auth.Forbidden("chat not linked: shipment details cannot be sent")
    edited = text != last
    masked_final = privacy.mask(text)
    with db.tx() as c:
        if edited:
            v = (t["drafts"][-1]["version"] + 1) if t["drafts"] else 1
            c.execute("INSERT INTO drafts(ticket_id,version,text,author,created_at,prompt_version) VALUES(?,?,?,?,?,?)",
                      (tid, v, masked_final, user["username"], db.now(), "human-edit"))
        cur = c.execute("UPDATE tickets SET status='Approved', decided_at=?, decided_by=? WHERE id=? AND status IN "
                        "('Pending review','Manual reply needed')", (db.now(), user["username"], tid))
        if cur.rowcount != 1:
            raise ValueError("ticket changed meanwhile")
        c.execute("INSERT INTO outbox(ticket_id,chat_id,text,status,created_at) VALUES(?,?,?,?,?)",
                  (tid, t["chat_id"], masked_final, "queued", db.now()))
    import difflib
    diff = "\n".join(difflib.unified_diff(privacy.mask(last).splitlines(), masked_final.splitlines(), lineterm="", n=0))
    db.audit(user["username"], user["role"], "APPROVED_EDITED" if edited else "APPROVED", tid,
             {"edited": edited, "diff_masked": diff[:2000], "note": note})


def reject(user: dict, tid: int, reason: str):
    auth.require(user, "ticket.reject")
    get(user, tid)
    with db.tx() as c:
        cur = c.execute("UPDATE tickets SET status='Rejected', decided_at=?, decided_by=?, reason=? WHERE id=? AND "
                        "status IN ('Pending review','Manual reply needed')",
                        (db.now(), user["username"], privacy.mask(reason), tid))
        if cur.rowcount != 1:
            raise ValueError("ticket is not awaiting a decision")
    db.audit(user["username"], user["role"], "REJECTED", tid, {"reason": privacy.mask(reason)})


def reassign(user: dict, tid: int, to_user: str):
    auth.require(user, "ticket.reassign")
    with db.tx() as c:
        if not c.execute("SELECT 1 FROM users WHERE username=? AND role IN ('ops','supervisor') AND active=1",
                         (to_user,)).fetchone():
            raise ValueError("no such reviewer")
        c.execute("UPDATE tickets SET assignee=?, reminder_sent_at=NULL WHERE id=?", (to_user, tid))
    db.audit(user["username"], user["role"], "REASSIGNED", tid, {"to": to_user})


def close(user: dict, tid: int):
    auth.require(user, "ticket.reject")
    with db.tx() as c:
        c.execute("UPDATE tickets SET status='Closed' WHERE id=? AND status IN ('Sent','Rejected')", (tid,))
    db.audit(user["username"], user["role"], "CLOSED", tid)


def send_outbox(send_fn) -> int:
    n = 0
    c = db.connect()
    for o in c.execute("SELECT * FROM outbox WHERE status IN ('queued','retry') AND attempts < 5 ORDER BY id").fetchall():
        with db.tx() as w:
            cur = w.execute("UPDATE outbox SET status='sending', attempts=attempts+1 WHERE id=? AND status IN "
                            "('queued','retry')", (o["id"],))
            if cur.rowcount != 1:
                continue
            ok = w.execute("SELECT status FROM tickets WHERE id=?", (o["ticket_id"],)).fetchone()["status"] == "Approved"
        if not ok:
            with db.tx() as w:
                w.execute("UPDATE outbox SET status='blocked', error='ticket not approved' WHERE id=?", (o["id"],))
            continue
        try:
            mid = send_fn(o["chat_id"], privacy.unmask(o["text"]))
            with db.tx() as w:
                w.execute("UPDATE outbox SET status='sent', sent_at=?, tg_message_id=? WHERE id=?", (db.now(), str(mid), o["id"]))
                w.execute("UPDATE tickets SET status='Sent', sent_at=? WHERE id=? AND status='Approved'", (db.now(), o["ticket_id"]))
            db.audit("telegram", "system", "SENT", o["ticket_id"], {"tg_message_id": str(mid)})
            n += 1
        except Exception as e:
            with db.tx() as w:
                w.execute("UPDATE outbox SET status='retry', error=? WHERE id=?", (str(e)[:300], o["id"]))
    return n


def send_reminders() -> int:
    c = db.connect()
    cutoff = (datetime.now().astimezone() - timedelta(minutes=config.REVIEW_REMINDER_MINUTES)).isoformat(timespec="seconds")
    rows = c.execute("""SELECT * FROM tickets WHERE status='Pending review' AND reminder_sent_at IS NULL
                        AND drafted_at < ?""", (cutoff,)).fetchall()
    sups = [r["email"] for r in c.execute("SELECT email FROM users WHERE role='supervisor' AND active=1 AND email IS NOT NULL")]
    n = 0
    for t in rows:
        with db.tx() as w:
            cur = w.execute("UPDATE tickets SET reminder_sent_at=? WHERE id=? AND reminder_sent_at IS NULL", (db.now(), t["id"]))
            if cur.rowcount != 1:
                continue
        rev = c.execute("SELECT email FROM users WHERE username=?", (t["assignee"],)).fetchone()
        to = sorted({x for x in ([rev["email"]] if rev else []) + sups if x})
        msg = EmailMessage()
        msg["From"], msg["To"] = config.SMTP_FROM, ", ".join(to)
        msg["Subject"] = f"[FHA] Ticket #{t['id']} draft waiting for approval"
        msg.set_content(f"A drafted customer reply has waited more than {config.REVIEW_REMINDER_MINUTES:g} minutes.\n\n"
                        f"Ticket: #{t['id']}\nAssigned to: {t['assignee'] or 'unassigned'}\n"
                        f"Open: {config.APP_BASE_URL}/?ticket={t['id']}\n\n"
                        "This e-mail deliberately contains no customer details.")
        try:
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=10) as s:
                s.send_message(msg)
            db.audit("reminder", "system", "REMINDER_SENT", t["id"], {"to": len(to)})
            n += 1
        except OSError as e:
            with db.tx() as w:
                w.execute("UPDATE tickets SET reminder_sent_at=NULL WHERE id=?", (t["id"],))
            db.audit("reminder", "system", "REMINDER_FAILED", t["id"], str(e)[:200])
    return n


def link_chat(user: dict, chat_id: str, party_id: str, method: str):
    auth.require(user, "telegram.link")
    with db.tx() as c:
        c.execute("INSERT INTO telegram_links(chat_id,party_id,verified_by,verified_at,method,active) VALUES(?,?,?,?,?,1) "
                  "ON CONFLICT(chat_id) DO UPDATE SET party_id=excluded.party_id, verified_by=excluded.verified_by, "
                  "verified_at=excluded.verified_at, method=excluded.method, active=1",
                  (str(chat_id), party_id, user["username"], db.now(), method))
    db.audit(user["username"], user["role"], "CHAT_LINKED", None, {"chat": str(chat_id)[-4:], "party": party_id})


def unlink_chat(user: dict, chat_id: str):
    auth.require(user, "telegram.link")
    with db.tx() as c:
        c.execute("UPDATE telegram_links SET active=0 WHERE chat_id=?", (str(chat_id),))
    db.audit(user["username"], user["role"], "CHAT_UNLINKED", None, {"chat": str(chat_id)[-4:]})
