from __future__ import annotations

import json
import statistics
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fha import config, db, privacy


def cost(per_day_msgs=50, per_day_chat=100):
    c = db.connect()
    rows = [dict(r) for r in c.execute("SELECT * FROM traces WHERE status='ok' AND cache_hit=0")]
    out = [f"# Measured cost ({config.LLM_MODEL}, ${config.LLM_PRICE_IN_PER_MTOK}/MTok in, "
           f"${config.LLM_PRICE_OUT_PER_MTOK}/MTok out)", ""]
    if not rows:
        print("No successful model calls recorded yet: run the demo with ANTHROPIC_API_KEY set.")
        return
    out += ["| Purpose | Calls | Avg tokens in | Avg tokens out | Avg cost USD | Avg latency ms |", "|---|---|---|---|---|---|"]
    per = {}
    for p in sorted({r["purpose"] for r in rows}):
        rs = [r for r in rows if r["purpose"] == p]
        per[p] = statistics.mean(r["cost_usd"] for r in rs)
        out.append(f"| {p} | {len(rs)} | {statistics.mean(r['tokens_in'] for r in rs):.0f} | "
                   f"{statistics.mean(r['tokens_out'] for r in rs):.0f} | {per[p]:.6f} | {statistics.mean(r['latency_ms'] for r in rs):.0f} |")
    tickets = c.execute("SELECT COUNT(*) FROM drafts WHERE author='agent'").fetchone()[0] or 1
    calls_per_ticket = len([r for r in rows if r["purpose"] == "draft_reply"]) / tickets
    msg_cost = per.get("draft_reply", 0) * calls_per_ticket
    chat_cost = per.get("staff_chat", 0)
    day = per_day_msgs * msg_cost + per_day_chat * chat_cost
    all_t = c.execute("SELECT COUNT(*), SUM(cache_hit) FROM traces WHERE status='ok'").fetchone()
    out += ["", f"- Model calls per drafted message (incl. corrective retries): {calls_per_ticket:.2f}",
            f"- Cost per customer message: **${msg_cost:.5f}**; per staff chatbot question: **${chat_cost:.5f}**; embeddings: $0 (local)",
            f"- Per day at {per_day_msgs} messages + {per_day_chat} chatbot questions: **${day:.4f}** (~${day * 22:.2f} per working month)",
            f"- Cache hits so far: {all_t[1] or 0} of {all_t[0]} successful calls"]
    print("\n".join(out))


def time_report():
    c = db.connect()
    rows = [dict(r) for r in c.execute("SELECT * FROM tickets WHERE drafted_at IS NOT NULL")]
    f = lambda a, b: (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()
    sysd = [f(r["created_at"], r["drafted_at"]) for r in rows]
    rev = [f(r["drafted_at"], r["decided_at"]) / 60 for r in rows if r["decided_at"]]
    print(f"Tickets: {len(rows)}; system time message->draft: median {statistics.median(sysd):.1f} s" if sysd else "no tickets")
    if rev:
        print(f"Review time draft->decision: median {statistics.median(rev):.1f} min, mean {statistics.mean(rev):.1f} min (n={len(rev)})")


def runlog():
    c = db.connect()
    lines = ["# Masked run log", "", "Generated from the app database; all text is masked. No raw personal data.", ""]
    for t in c.execute("SELECT * FROM tickets ORDER BY id DESC LIMIT 30"):
        m = c.execute("SELECT text_masked FROM messages WHERE id=?", (t["message_id"],)).fetchone()
        d = c.execute("SELECT text, prompt_version, trace_id FROM drafts WHERE ticket_id=? ORDER BY version DESC LIMIT 1", (t["id"],)).fetchone()
        lines += [f"## Ticket #{t['id']} — {t['status']} (job {t['job_no'] or '-'}, intent {t['intent'] or '-'})",
                  f"- customer message: `{privacy.mask(m['text_masked'])}`",
                  f"- flags: {t['flags']}", f"- reason: {t['reason'] or '-'}"]
        if d:
            lines += [f"- draft ({d['prompt_version']}, trace {d['trace_id']}): {privacy.mask(d['text'])}"]
        for a in c.execute("SELECT at, actor, action FROM audit WHERE ticket_id=? ORDER BY id", (t["id"],)):
            lines.append(f"  - {a['at']} {a['action']} by {a['actor']}")
        lines.append("")
    lines += ["## Model traces (last 20)", "", "| time | purpose | prompt | model | in | out | ms | status |", "|---|---|---|---|---|---|---|---|"]
    for r in c.execute("SELECT * FROM traces ORDER BY at DESC LIMIT 20"):
        lines.append(f"| {r['at']} | {r['purpose']} | {r['prompt_version']} | {r['model']} | {r['tokens_in']} | {r['tokens_out']} | {r['latency_ms']} | {r['status']} |")
    hits = [l for l in lines if privacy.find_pii(l)]
    p = config.ROOT / "logs" / "run_log_masked.md"
    p.parent.mkdir(exist_ok=True)
    p.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {p} ({len(lines)} lines, PII check: {'CLEAN' if not hits else str(len(hits)) + ' lines flagged - do not publish'})")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "cost"
    if cmd == "cost":
        cost(*(int(x) for x in sys.argv[2:4]))
    elif cmd == "time":
        time_report()
    elif cmd == "runlog":
        runlog()
