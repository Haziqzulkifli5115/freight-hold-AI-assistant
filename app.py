from __future__ import annotations

import html
import json
import time
from datetime import datetime

import pandas as pd
import streamlit as st

from fha import auth, chatbot, config, db, engine, privacy, rag, tickets

st.set_page_config(page_title="Freight Hold Assistant", page_icon="⚓", layout="wide")
SESSION_IDLE_MIN = 30

CSS = """
<style>
:root { --navy:#0f2a44; --navy2:#16395c; --teal:#0e8a7e; --bg:#f4f6f9; --line:#e3e8ef; --muted:#5b6b7f; }
#MainMenu, footer, [data-testid="stToolbar"] {visibility:hidden;}
.block-container {padding-top: 1.6rem; max-width: 1400px;}
h1, h2, h3 {color: var(--navy); letter-spacing: -0.01em;}
[data-testid="stSidebar"] {background: linear-gradient(180deg, var(--navy) 0%, var(--navy2) 100%);}
[data-testid="stSidebar"] * {color: #e8eef5 !important;}
[data-testid="stSidebar"] .stButton button {background: rgba(255,255,255,.08); border: 1px solid rgba(255,255,255,.18);
  color:#fff !important; width:100%; border-radius:8px;}
[data-testid="stSidebar"] .stButton button:hover {background: rgba(255,255,255,.16); border-color:#fff;}
[data-testid="stSidebar"] [role="radiogroup"] label {padding:.45rem .6rem; border-radius:8px; margin-bottom:2px; width:100%;}
[data-testid="stSidebar"] [role="radiogroup"] label:hover {background: rgba(255,255,255,.08);}
[data-testid="stMetric"] {background:#fff; border:1px solid var(--line); border-radius:12px; padding:14px 16px;
  box-shadow: 0 1px 2px rgba(16,42,68,.04);}
[data-testid="stMetricLabel"] {color: var(--muted);}
.stButton button[kind="primary"] {background: var(--teal); border-color: var(--teal);}
.stTabs [data-baseweb="tab-list"] {gap: 4px;}
.stTabs [data-baseweb="tab"] {background:#fff; border:1px solid var(--line); border-radius:8px 8px 0 0; padding:6px 14px;}
.fha-brand {font-size:1.15rem; font-weight:700; color:#fff; margin-bottom:.1rem;}
.fha-sub {font-size:.78rem; opacity:.75; margin-bottom:1rem;}
.fha-user {background: rgba(255,255,255,.08); border-radius:10px; padding:10px 12px; margin:.4rem 0 1rem 0;}
.fha-user b {font-size:.95rem;} .fha-user span {font-size:.75rem; opacity:.8; text-transform:uppercase; letter-spacing:.05em;}
.fha-alert {background:#fff4e5; color:#8a4b00 !important; border-radius:10px; padding:10px 12px; font-weight:600; margin-bottom:.4rem;}
.fha-alert * {color:#8a4b00 !important;}
.fha-okay {background: rgba(14,138,126,.18); border-radius:10px; padding:8px 12px; font-size:.85rem; margin-bottom:.6rem;}
.fha-page-title {font-size:1.6rem; font-weight:700; color:var(--navy); margin:0;}
.fha-page-sub {color:var(--muted); margin:.15rem 0 1.1rem 0;}
.fha-card {background:#fff; border:1px solid var(--line); border-radius:12px; padding:16px 18px; margin-bottom:12px;
  box-shadow: 0 1px 2px rgba(16,42,68,.04);}
.fha-cause {border-left:5px solid var(--teal);}
.fha-warn {border-left:5px solid #d9822b;}
.fha-label {font-size:.72rem; text-transform:uppercase; letter-spacing:.06em; color:var(--muted); margin-bottom:2px;}
.fha-value {font-size:1.05rem; font-weight:600; color:var(--navy);}
.fha-msg {background:#eef3f8; border-radius:12px 12px 12px 2px; padding:12px 14px; font-size:.98rem; color:#1d2b3a;
  white-space:pre-wrap;}
.badge {display:inline-block; padding:2px 10px; border-radius:999px; font-size:.75rem; font-weight:600; margin-right:4px;}
.b-pending {background:#fff1d6; color:#8a5a00;} .b-manual {background:#fde2e1; color:#a42a24;}
.b-approved {background:#dbeafe; color:#1e4fa3;} .b-sent {background:#d7f2ec; color:#0b6b61;}
.b-rejected {background:#eceff3; color:#4b5563;} .b-new {background:#ede9fe; color:#5b3fb8;}
.b-closed {background:#eceff3; color:#4b5563;} .b-overdue {background:#d9822b; color:#fff;}
.b-high {background:#d7f2ec; color:#0b6b61;} .b-medium {background:#fff1d6; color:#8a5a00;} .b-low {background:#fde2e1; color:#a42a24;}
.b-flag {background:#fde2e1; color:#a42a24;}
.fha-evi {font-size:.9rem; padding:6px 0; border-bottom:1px dashed var(--line);}
.fha-evi code {background:#eef3f8; color:var(--navy2);}
.fha-login {max-width:420px; margin: 7vh auto 0 auto;}
.fha-login-head {text-align:center; margin-bottom:1rem;}
.fha-login-head .logo {font-size:2.6rem;} .fha-login-head h2 {margin:.2rem 0 0 0;}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

BADGE = {"Pending review": "pending", "Manual reply needed": "manual", "Approved": "approved", "Sent": "sent",
         "Rejected": "rejected", "New": "new", "Closed": "closed"}


def badge(text: str, kind: str | None = None) -> str:
    return f'<span class="badge b-{kind or BADGE.get(text, "closed")}">{html.escape(str(text))}</span>'


def page_header(title: str, sub: str = ""):
    st.markdown(f'<p class="fha-page-title">{html.escape(title)}</p>'
                + (f'<p class="fha-page-sub">{html.escape(sub)}</p>' if sub else '<div style="height:.8rem"></div>'),
                unsafe_allow_html=True)


def kv(label: str, value) -> str:
    return f'<div class="fha-label">{html.escape(label)}</div><div class="fha-value">{html.escape(str(value))}</div>'


def goto(page: str):
    st.session_state["goto"] = page
    st.rerun()


def current_user():
    u = st.session_state.get("user")
    if not u:
        return None
    if time.time() - st.session_state.get("last_seen", 0) > SESSION_IDLE_MIN * 60:
        st.session_state.clear()
        st.warning("Signed out after 30 minutes without activity.")
        return None
    st.session_state["last_seen"] = time.time()
    r = db.connect().execute("SELECT id,username,full_name,email,role,active FROM users WHERE id=?", (u["id"],)).fetchone()
    if not r or not r["active"]:
        st.session_state.clear()
        return None
    st.session_state["user"] = dict(r)
    return dict(r)


def login_screen():
    st.markdown('<div class="fha-login"><div class="fha-login-head"><div class="logo">⚓</div>'
                '<h2>Freight Hold Assistant</h2><p class="fha-page-sub">Selat Bestari Logistics · staff sign-in</p>'
                '</div></div>', unsafe_allow_html=True)
    _, mid, _ = st.columns([1, 1.2, 1])
    with mid:
        with st.form("login"):
            u = st.text_input("Username", placeholder="e.g. ops1")
            p = st.text_input("Password", type="password")
            if st.form_submit_button("Sign in", type="primary", use_container_width=True):
                user = auth.login(u, p)
                if user:
                    st.session_state["user"] = user
                    st.session_state["last_seen"] = time.time()
                    st.rerun()
                else:
                    st.error("Sign-in failed. After 5 failures the account is locked for 10 minutes.")
        st.caption("Customer data on this screen is personal data under the PDPA. Do not share your sign-in.")


def show(text: str, user, tid=None, reveal=False) -> str:
    if not (reveal and auth.can(user, "pii.reveal")):
        return text
    seen = st.session_state.setdefault("revealed", set())
    if (tid or "lookup") not in seen:
        seen.add(tid or "lookup")
        return tickets.reveal(user, text, tid)
    return privacy.unmask(text)


def evidence_panel(a: dict, user, reveal: bool):
    p = a.get("primary")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Job", a["job_no"])
    c2.metric("Direction · status", f"{a['direction'].title()} · {a['status']}")
    c3.metric("Carrier", a["carrier"])
    c4.metric("D&D (tariff)", f"RM{a['dd']['total']:,.2f}")
    t_over, t_time, t_dd, t_docs = st.tabs(["Overview", "Timeline", "D&D charges", f"Documents ({len(a.get('documents', []))})"])
    with t_over:
        if p:
            st.markdown(
                f'<div class="fha-card fha-cause"><div class="fha-label">Most likely cause</div>'
                f'<div class="fha-value" style="font-size:1.25rem">{html.escape(p["label"])}</div>'
                f'<div style="margin-top:8px">{badge("Confidence: " + p["confidence"], p["confidence"])}'
                f'{badge(p["sop"], "approved")}</div>'
                f'<div style="display:flex;gap:28px;margin-top:12px;flex-wrap:wrap">'
                f'<div>{kv("Responsible", p["party"])}</div><div>{kv("Pays D&D", p["payer"])}</div>'
                f'<div>{kv("Hold", (p["start"] or "?") + " → " + (p["end"] or "ongoing"))}</div>'
                f'<div>{kv("Days on D&D clock", p["hold_days"])}</div></div></div>', unsafe_allow_html=True)
            st.markdown("**Evidence**")
            for e in p["evidence"]:
                st.markdown(f'<div class="fha-evi"><code>{html.escape(e["ref"])}</code> '
                            f'<span style="color:#5b6b7f">{html.escape(str(e.get("date") or "")[:16])}</span><br>'
                            f'{html.escape(show(e["excerpt"], user, reveal=reveal))}</div>', unsafe_allow_html=True)
        elif a.get("outcome") == "no_hold":
            st.markdown('<div class="fha-card fha-cause"><div class="fha-value">No hold or delay recorded</div></div>',
                        unsafe_allow_html=True)
        else:
            st.markdown('<div class="fha-card fha-warn"><div class="fha-value">Not enough evidence to state a cause</div>'
                        '<div class="fha-page-sub">A person must check before anything is said to the customer.</div></div>',
                        unsafe_allow_html=True)
        for o in a.get("others", []):
            st.caption(f"Also seen: {o['label']} (confidence {o['confidence']}; "
                       + ", ".join(e["ref"] for e in o["evidence"][:3]) + ")")
        for n in a.get("notes", []):
            st.info(show(n, user, reveal=reveal))
        if a.get("mismatches"):
            st.markdown("**Document mismatches**")
            st.dataframe(pd.DataFrame(a["mismatches"]).rename(columns={"a": "document A", "a_val": "value A", "b": "document B",
                                                                        "b_val": "value B"}),
                         hide_index=True, use_container_width=True)
    with t_time:
        st.dataframe(pd.DataFrame(a["timeline"]), hide_index=True, use_container_width=True)
    with t_dd:
        dd = a["dd"]
        st.caption(f"Calculated in code from {dd['rule']}: never estimated by the AI.")
        if dd["containers"]:
            st.dataframe(pd.DataFrame([{"container": c["cntr_no"], "size": f"{c['size']}ft", "from": c["start"],
                                        "to": c["end"] + (" (running)" if c["end_is_estimate"] else "") if c["end"] else "-",
                                        "free days": c["free_days"], "days used": c["used_days"],
                                        "chargeable": c["chargeable_days"], "amount RM": c["amount"],
                                        "working": " + ".join(c["working"])} for c in dd["containers"]]),
                         hide_index=True, use_container_width=True)
        if dd["split"]:
            st.markdown("**Who pays (POL-01 s.2–3)**")
            st.dataframe(pd.DataFrame([{"cause": x["label"], "party": x["party"], "paid by": x["payer"], "days": x["days"],
                                        "amount RM": x["amount"]} for x in dd["split"]]),
                         hide_index=True, use_container_width=True)
        if dd["storage"]:
            st.markdown("**Port storage (TAR-01 s.4)**")
            st.dataframe(pd.DataFrame(dd["storage"]), hide_index=True)
        if dd.get("invoiced"):
            st.success(f"Carrier invoice: RM{dd['invoiced']['amount']:,.2f} ({dd['invoiced']['ref']})")
        for c in dd["checks"]:
            st.warning(c)
    with t_docs:
        if not a.get("documents"):
            st.caption("No linked documents.")
        for d in a.get("documents", []):
            st.markdown(f"[{d['id']}]({config.DOC_BASE_URL}/documents/{d['file']}#page={d['page_from']}) &nbsp; "
                        + badge(d["type"], "approved") + badge(f"{d['method']} · {d['confidence']:.0f}%", "closed")
                        + (badge("low quality", "low") if d.get("low_quality") else ""), unsafe_allow_html=True)


def citations(srcs: dict | None):
    if not srcs:
        return
    if srcs.get("procedures"):
        st.markdown("**Procedures** · current versions")
        for p in srcs["procedures"]:
            used = "✅ " if p["pid"] in srcs.get("used", []) else "▫️ "
            st.markdown(f"{used}[{p['cite']}]({p['link']})")
    if srcs.get("cases"):
        st.markdown("**Similar closed cases** · history only, not rules")
        for c in srcs["cases"]:
            flag = (" " + badge("bad practice", "low") if c.get("bad_practice") else "") + \
                   (" " + badge("incomplete", "medium") if c.get("incomplete") else "")
            st.markdown(f"[{c['cite']}]({c['link']}){flag}", unsafe_allow_html=True)
    if srcs.get("facts"):
        with st.expander("Facts given to the AI (masked)"):
            for f in srcs["facts"]:
                st.markdown(f"- **{f['id']}** {f['fact']}")


def page_inbox(user):
    page_header("Inbox", "Customer messages from Telegram. Nothing is sent until a person approves it.")
    tabs = ["Pending review", "Manual reply needed", "Approved", "Sent", "Rejected", "All"]
    counts = {t: len(tickets.list_tickets(user, t)) for t in tabs[:-1]}
    choice = st.radio("Show", tabs, horizontal=True, label_visibility="collapsed",
                      format_func=lambda t: f"{t} ({counts[t]})" if t in counts else t, key="inbox_filter")
    rows = tickets.list_tickets(user, None if choice == "All" else choice)
    if not rows:
        st.markdown('<div class="fha-card" style="text-align:center;color:#5b6b7f">Nothing here 🎉</div>',
                    unsafe_allow_html=True)
        return
    for r in rows[:100]:
        a = json.loads(r["analysis"]) if r["analysis"] else {}
        cause = (a.get("primary") or {}).get("label") or ("No hold recorded" if a.get("outcome") == "no_hold" else r["reason"] or "")
        with st.container(border=True):
            c1, c2, c3 = st.columns([5, 3, 1.2])
            c1.markdown(f"**#{r['id']}** &nbsp; {badge(r['status'])}{badge('overdue', 'overdue') if r['overdue'] else ''}"
                        f"&nbsp; <span style='color:#5b6b7f'>{html.escape(r['job_no'] or 'no shipment')}"
                        f" · {html.escape(r['intent'] or '-')}</span><br>"
                        f"<span style='font-size:.9rem'>{html.escape(str(cause)[:140])}</span>", unsafe_allow_html=True)
            c2.markdown(f"<span style='font-size:.85rem;color:#5b6b7f'>Assigned to <b>{html.escape(r['assignee'] or '-')}</b>"
                        f"<br>{html.escape((r['drafted_at'] or r['created_at'] or '')[:16].replace('T', ' '))}</span>",
                        unsafe_allow_html=True)
            if c3.button("Open", key=f"open{r['id']}", use_container_width=True):
                st.session_state["ticket"] = int(r["id"])
                goto("Ticket")


def page_ticket(user):
    tid = st.session_state.get("ticket")
    if not tid:
        page_header("Ticket")
        st.info("Open a ticket from the Inbox.")
        return
    try:
        t = tickets.get(user, int(tid))
    except auth.Forbidden as e:
        st.error(str(e))
        return
    top1, top2 = st.columns([4, 1.4])
    with top1:
        st.markdown(f'<p class="fha-page-title">Ticket #{t["id"]} &nbsp;{badge(t["status"])}'
                    f'{badge("overdue", "overdue") if t["overdue"] else ""}</p>'
                    f'<p class="fha-page-sub">Chat …{str(t["chat_id"])[-4:]} · customer {t["party_id"] or "NOT LINKED"}'
                    f' · assigned to {t["assignee"] or "-"} · received {t["created_at"][:16].replace("T", " ")}</p>',
                    unsafe_allow_html=True)
    with top2:
        if st.button("← Back to inbox", use_container_width=True):
            goto("Inbox")
        reveal = st.toggle("Show real names (logged)", value=False, key=f"rv{tid}")
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown('<div class="fha-label">Customer message · untrusted input</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="fha-msg">{html.escape(show(t["message_masked"], user, tid, reveal))}</div>',
                    unsafe_allow_html=True)
        st.write("")
        for f in t["flags"]:
            st.markdown(badge("⚑ " + f[:120], "flag"), unsafe_allow_html=True)
        if t["reason"]:
            st.warning(f"**Manual reply needed:** {t['reason']}")
        if t["analysis"]:
            evidence_panel(t["analysis"], user, reveal)
    with right:
        with st.container(border=True):
            st.markdown("#### Reply to customer")
            draft = t["drafts"][-1]["text"] if t["drafts"] else ""
            if t["drafts"]:
                d = t["drafts"][-1]
                st.caption(f"Draft v{d['version']} by {d['author']} · prompt {d['prompt_version']} · trace {d['trace_id'] or '-'}")
            if t["status"] in ("Pending review", "Manual reply needed") and auth.can(user, "ticket.approve"):
                text = st.text_area("The customer receives exactly this text", label_visibility="visible",
                                    value=show(draft, user, tid, True) if draft else "", height=260, key=f"ed{tid}",
                                    placeholder="Write the reply yourself (no draft was made for this ticket).")
                note = st.text_input("Note for the audit log (optional)", key=f"nt{tid}")
                if st.button("✅  Approve and send", type="primary", key=f"ap{tid}", use_container_width=True):
                    try:
                        tickets.approve(user, t["id"], text, note)
                        st.success("Approved. It is sent to Telegram within a few seconds.")
                        st.rerun()
                    except (ValueError, auth.Forbidden) as e:
                        st.error(str(e))
                with st.expander("Reject instead"):
                    why = st.text_input("Reason", key=f"rj{tid}")
                    if st.button("Reject", key=f"rb{tid}", use_container_width=True):
                        try:
                            tickets.reject(user, t["id"], why or "rejected")
                            st.rerun()
                        except (ValueError, auth.Forbidden) as e:
                            st.error(str(e))
            else:
                st.markdown(f'<div class="fha-msg" style="background:#f2fbf9">{html.escape(show(draft, user, tid, reveal) or "-")}</div>',
                            unsafe_allow_html=True)
                if t["outbox"]:
                    st.caption(f"Outbox: {t['outbox']['status']} · sent {(t['outbox']['sent_at'] or '-')[:16].replace('T', ' ')}")
        with st.container(border=True):
            st.markdown("#### Sources")
            citations(t["sources"])
            if not t["sources"]:
                st.caption("No sources: this ticket needs a person.")
        if auth.can(user, "ticket.reassign") and t["status"] in ("Pending review", "Manual reply needed"):
            with st.expander("Reassign"):
                ops = [r["username"] for r in db.connect().execute("SELECT username FROM users WHERE role IN ('ops','supervisor') AND active=1")]
                to = st.selectbox("Reassign to", ops, key=f"ra{tid}")
                if st.button("Reassign", key=f"rab{tid}"):
                    tickets.reassign(user, t["id"], to)
                    st.rerun()
        with st.expander("History (audit)"):
            st.dataframe(pd.DataFrame(t["history"])[["at", "actor", "action", "detail"]], hide_index=True,
                         use_container_width=True)


def page_lookup(user):
    auth.require(user, "shipment.lookup")
    page_header("Shipment lookup", "Cause, evidence, timeline and D&D for any job, B/L or container number.")
    q = st.text_input("Job, B/L or container number (any format)", placeholder="e.g. IM260036 · PLCN26813925 · HRDU 148509 0")
    if not q:
        return
    jobs = engine.resolve(q)
    db.audit(user["username"], user["role"], "LOOKUP", None, {"query": privacy.mask(q), "found": len(jobs)})
    if not jobs:
        st.warning("No job found for that reference.")
        return
    reveal = st.toggle("Show real names (logged)", value=False)
    for j in jobs:
        a = engine.analyze(j)
        a = tickets._slim(a)
        evidence_panel(a, user, reveal)
        st.divider()


def page_chat(user):
    page_header("Staff assistant", "Ask about procedures, closed cases or your tickets. Read-only: it cannot approve or send anything.")
    if not st.session_state.get("chat"):
        st.markdown('<div class="fha-card">Try: <i>Who pays D&D when customs examines a container?</i> · '
                    '<i>What documents do we need for a valuation query?</i> · <i>Which tickets are overdue?</i></div>',
                    unsafe_allow_html=True)
    hist = st.session_state.setdefault("chat", [])
    for role, content, cits in hist:
        with st.chat_message(role):
            st.markdown(content)
            for c in cits or []:
                st.markdown(f"- [{c['id']}] [{c['cite']}]({c['link']})" + (" — history only" if c["kind"] == "case" else "")
                            + (" ⚠ bad practice" if c.get("bad_practice") else ""))
    q = st.chat_input("e.g. Who pays D&D when customs examines a container?")
    if q:
        hist.append(("user", q, None))
        r = chatbot.answer(user, q)
        content = r["answer"] + ("".join(f"\n\n_{n}_" for n in r.get("notes", [])))
        hist.append(("assistant", content, r.get("citations")))
        db.audit(user["username"], user["role"], "CHAT", None, {"kind": r["kind"], "q": privacy.mask(q)[:200]})
        st.rerun()


def page_dashboard(user):
    auth.require(user, "dashboard.view")
    page_header("Dashboard", "Workload, response times and the most common causes.")
    rows = tickets.list_tickets(user)
    df = pd.DataFrame(rows)
    if df.empty:
        st.info("No tickets yet.")
        return
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Pending review", int((df.status == "Pending review").sum()))
    c2.metric("Manual reply needed", int((df.status == "Manual reply needed").sum()))
    c3.metric("Overdue", int(df.overdue.sum()))
    c4.metric("Sent", int((df.status == "Sent").sum()))
    st.subheader("Overdue")
    st.dataframe(df[df.overdue][["id", "status", "assignee", "drafted_at", "job_no"]], hide_index=True)
    st.subheader("Response time (created → sent), minutes")
    sent = df.dropna(subset=["sent_at"]).copy()
    if not sent.empty:
        sent["minutes"] = (pd.to_datetime(sent.sent_at, utc=True) - pd.to_datetime(sent.created_at, utc=True)).dt.total_seconds() / 60
        st.dataframe(sent[["id", "assignee", "decided_by", "minutes"]].round(1), hide_index=True)
        st.caption(f"Median {sent.minutes.median():.1f} min · 90th percentile {sent.minutes.quantile(.9):.1f} min")
    st.subheader("Common causes")
    causes = []
    for r in rows:
        if r["analysis"]:
            a = json.loads(r["analysis"])
            if a.get("primary"):
                causes.append(a["primary"]["label"])
    if causes:
        st.bar_chart(pd.Series(causes).value_counts())
    st.subheader("Who approved what")
    au = pd.DataFrame([dict(r) for r in db.connect().execute(
        "SELECT at, actor, action, ticket_id, detail FROM audit WHERE action LIKE 'APPROVED%' OR action='REJECTED' ORDER BY id DESC LIMIT 200")])
    st.dataframe(au, hide_index=True, use_container_width=True)


def page_audit(user):
    auth.require(user, "audit.view")
    page_header("Audit log", "Every sign-in, approval, edit, send and reveal of personal data.")
    au = pd.DataFrame([dict(r) for r in db.connect().execute("SELECT * FROM audit ORDER BY id DESC LIMIT 500")])
    st.dataframe(au, hide_index=True, use_container_width=True)


def page_admin_users(user):
    auth.require(user, "user.manage")
    page_header("Users and roles", "Admins manage accounts but cannot approve replies.")
    us = pd.DataFrame([dict(r) for r in db.connect().execute("SELECT username, full_name, email, role, active FROM users")])
    st.dataframe(us, hide_index=True)
    with st.form("newuser"):
        st.subheader("Add user")
        c = st.columns(5)
        u, n, e = c[0].text_input("Username"), c[1].text_input("Full name"), c[2].text_input("E-mail")
        r = c[3].selectbox("Role", list(auth.PERMS))
        p = c[4].text_input("Initial password (min 10)", type="password")
        if st.form_submit_button("Create"):
            try:
                auth.create_user(user, u, n, e, r, p)
                st.success("Created")
            except Exception as ex:
                st.error(str(ex))
    c1, c2, c3 = st.columns(3)
    who = c1.selectbox("User", us.username.tolist() if not us.empty else [])
    role = c2.selectbox("New role", list(auth.PERMS), key="nr")
    if c2.button("Change role") and who:
        auth.set_role(user, who, role)
        st.rerun()
    if c3.button("Disable") and who and who != user["username"]:
        auth.set_active(user, who, False)
        st.rerun()
    if c3.button("Enable") and who:
        auth.set_active(user, who, True)
        st.rerun()


def page_admin_telegram(user):
    auth.require(user, "telegram.link")
    page_header("Telegram links", "Only a linked chat receives shipment details, and only about that customer's shipments (POL-02 s.1).")
    links = pd.DataFrame([dict(r) for r in db.connect().execute("SELECT * FROM telegram_links")])
    st.dataframe(links, hide_index=True)
    st.markdown("**Chats that wrote to the bot but are not linked** (message text is not shown here)")
    unl = pd.DataFrame([dict(r) for r in db.connect().execute(
        """SELECT chat_id, COUNT(*) AS messages, MIN(received_at) AS first_seen, MAX(received_at) AS last_seen
           FROM messages WHERE chat_id NOT IN (SELECT chat_id FROM telegram_links WHERE active=1)
           GROUP BY chat_id ORDER BY last_seen DESC LIMIT 50""")])
    if unl.empty:
        st.caption("None.")
    else:
        st.dataframe(unl, hide_index=True)
        st.caption("Verify the sender (e.g. call back the number in the party master) before linking.")
    parties = [dict(r) for r in engine._con().execute("SELECT party_id, name FROM parties WHERE ptype='LOCAL' ORDER BY name")]
    with st.form("link"):
        chat = st.text_input("Telegram chat id")
        party = st.selectbox("Customer (type to search, e.g. P1014 or the company name)",
                             ["— choose a customer —"] + [f"{p['party_id']} — {p['name']}" for p in parties])
        method = st.selectbox("How was the sender verified?", ["call-back to the phone number in the party master",
                                                               "verified contact list (telegram_contacts.csv)",
                                                               "in person / signed form"])
        if st.form_submit_button("Link"):
            if not chat.strip().lstrip("-").isdigit() or party.startswith("—"):
                st.error("Enter the numeric chat id and choose a customer.")
            else:
                tickets.link_chat(user, chat.strip(), party.split(" — ")[0], method)
                st.success(f"Chat …{chat.strip()[-4:]} is now linked to {party}.")
    un = st.text_input("Unlink chat id")
    if st.button("Unlink") and un:
        tickets.unlink_chat(user, un.strip())
        st.rerun()
    if st.button("Import the verified contact list (telegram_contacts.csv)"):
        import csv
        import io
        n = 0
        for r in csv.DictReader(io.StringIO((config.COMPANY_DIR / "telegram_contacts.csv").read_text(encoding="utf-8"))):
            tickets.link_chat(user, r["chat_id"], r["party_id"], "verified contact list (telegram_contacts.csv)")
            n += 1
        st.success(f"{n} chats linked")


def page_admin_procedures(user):
    auth.require(user, "procedures.manage")
    page_header("Procedure documents", "Only the current version of each procedure is searched and cited.")
    reg = pd.DataFrame(rag.register())
    st.dataframe(reg, hide_index=True, use_container_width=True)
    st.caption(f"Search index: {rag.backend()} · {len(rag._load()[0])} masked chunks")
    with st.form("upload"):
        st.subheader("Publish a new version")
        code = st.selectbox("Document", sorted(reg.doc_code.unique()))
        ver = st.number_input("New version number", min_value=1, step=1)
        eff = st.date_input("Effective date")
        f = st.file_uploader("PDF", type=["pdf"])
        if st.form_submit_button("Publish and re-index") and f:
            data = f.getvalue()
            if not data.startswith(b"%PDF") or len(data) > 20 * 1024 * 1024:
                st.error("Not a PDF or larger than 20 MB.")
            else:
                import csv
                import re as _re
                safe = _re.sub(r"[^A-Za-z0-9_.-]", "_", f"{code}_v{int(ver)}_{f.name}")[:120]
                (config.PROCEDURES_DIR / safe).write_bytes(data)
                rows = rag.register()
                title = next(r["title"] for r in rows if r["doc_code"] == code)
                for r in rows:
                    if r["doc_code"] == code:
                        r["status"] = "Superseded"
                rows.append({"doc_code": code, "version": str(int(ver)), "title": title,
                             "effective_date": eff.strftime("%d/%m/%Y"), "status": "Current", "file": safe})
                with open(config.PROCEDURES_DIR / "PROCEDURE_REGISTER.csv", "w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                    w.writeheader()
                    w.writerows(rows)
                info = rag.build_index()
                db.audit(user["username"], user["role"], "PROCEDURE_PUBLISHED", None, {"doc": code, "version": int(ver)})
                st.success(f"Published; index rebuilt ({info})")


def main():
    user = current_user()
    if not user:
        login_screen()
        return
    try:
        qp = st.query_params.get("ticket")
        if qp and not st.session_state.get("ticket_from_link"):
            st.session_state["ticket"], st.session_state["goto"] = int(qp), "Ticket"
            st.session_state["ticket_from_link"] = True
    except Exception:
        pass
    pages = {"ops": ["Inbox", "Ticket", "Shipment lookup", "Staff assistant"],
             "supervisor": ["Dashboard", "Inbox", "Ticket", "Shipment lookup", "Staff assistant", "Audit log"],
             "admin": ["Users", "Telegram links", "Procedures", "Audit log", "Staff assistant"]}[user["role"]]
    icons = {"Inbox": "📥  Inbox", "Ticket": "🧾  Ticket", "Shipment lookup": "🔎  Shipment lookup",
             "Staff assistant": "💬  Staff assistant", "Dashboard": "📊  Dashboard", "Audit log": "🛡️  Audit log",
             "Users": "👥  Users", "Telegram links": "🔗  Telegram links", "Procedures": "📚  Procedures"}
    with st.sidebar:
        st.markdown('<div class="fha-brand">⚓ Freight Hold Assistant</div>'
                    '<div class="fha-sub">Selat Bestari Logistics · Port Klang</div>'
                    f'<div class="fha-user"><b>{html.escape(user["full_name"] or user["username"])}</b><br>'
                    f'<span>{html.escape(user["role"])}</span></div>', unsafe_allow_html=True)
        n = tickets.pending_count(user)
        if auth.can(user, "ticket.approve"):
            if n:
                st.markdown(f'<div class="fha-alert">🔔 {n} draft{"" if n == 1 else "s"} waiting for approval</div>',
                            unsafe_allow_html=True)
                if st.button("Review now"):
                    st.session_state["inbox_filter"] = "Pending review"
                    goto("Inbox")
            else:
                st.markdown('<div class="fha-okay">✓ No drafts waiting</div>', unsafe_allow_html=True)
        if "goto" in st.session_state:
            st.session_state["nav"] = st.session_state.pop("goto")
        if st.session_state.get("nav") not in pages:
            st.session_state["nav"] = pages[0]
        page = st.radio("Menu", pages, key="nav", format_func=lambda x: icons.get(x, x), label_visibility="collapsed")
        st.write("")
        c1, c2 = st.columns(2)
        if c1.button("↻ Refresh"):
            st.rerun()
        if c2.button("Sign out"):
            db.audit(user["username"], user["role"], "LOGOUT")
            st.session_state.clear()
            st.rerun()
        st.caption(f"Scenario date {config.TODAY} · reminders after {config.REVIEW_REMINDER_MINUTES:g} min")
    fn = {"Inbox": page_inbox, "Ticket": page_ticket, "Shipment lookup": page_lookup, "Staff assistant": page_chat,
          "Dashboard": page_dashboard, "Audit log": page_audit, "Users": page_admin_users,
          "Telegram links": page_admin_telegram, "Procedures": page_admin_procedures}[page]
    try:
        fn(user)
    except auth.Forbidden as e:
        st.error(f"Not allowed: {e}")


main()
