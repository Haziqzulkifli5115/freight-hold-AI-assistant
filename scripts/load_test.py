from __future__ import annotations

import os
import random
import shutil
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fha import config as _cfg

_src = _cfg.VAR_DIR
tmp = _src / "loadtest"
shutil.rmtree(tmp, ignore_errors=True)
tmp.mkdir(parents=True)
for f in ("evidence.db", "vault.db"):
    shutil.copy(_src / f, tmp / f)
shutil.copytree(_src / "index", tmp / "index")
os.environ["FHA_VAR_DIR"] = str(tmp)
import importlib

importlib.reload(_cfg)

import requests

from fha import auth, config, db, llm, tickets

N = int(sys.argv[1]) if len(sys.argv) > 1 else 200
T = int(sys.argv[2]) if len(sys.argv) > 2 else 8

config.ANTHROPIC_API_KEY = "sk-load-test"
config.LLM_MAX_RETRIES = 1
config.LLM_MAX_CALLS_PER_MIN = 10_000


class _R:
    def __init__(self, code, text=""):
        self.status_code, self._t, self.text = code, text, text

    def json(self):
        return {"content": [{"type": "text", "text": self._t}], "usage": {"input_tokens": 1800, "output_tokens": 160}}


def fake_post(url, headers=None, json=None, timeout=None):
    time.sleep(random.uniform(0.2, 1.5))
    if random.random() < 0.3:
        return _R(random.choice([429, 500, 529]), "overloaded")
    facts = json["messages"][0]["content"]
    job = (facts.split("Job ", 1)[1].split(" ", 1)[0]) if "Job " in facts else "your shipment"
    return _R(200, '{"reply": "Update on ' + job + ': we are handling the hold described in our records and will '
                   'update you as soon as there is progress.", "language": "en", "used_sources": ["F1", "F2"]}')


requests.post = fake_post
import types

_real_sleep = time.sleep
llm.time = types.SimpleNamespace(time=time.time, sleep=lambda s: _real_sleep(min(s, 0.2)))

auth.create_user(None, "lt_ops", "Load Ops", "lt@x.example", "ops", "load-test-pass-1")
auth.create_user(None, "lt_admin", "Load Admin", "lta@x.example", "admin", "load-test-pass-1")
admin = auth.login("lt_admin", "load-test-pass-1")
import csv
import io

contacts = list(csv.DictReader(io.StringIO((config.COMPANY_DIR / "telegram_contacts.csv").read_text(encoding="utf-8"))))
for c in contacts:
    tickets.link_chat(admin, c["chat_id"], c["party_id"], "load test")
samples = [r["text"] for r in csv.DictReader(io.StringIO((config.COMPANY_DIR / "sample_messages.csv").read_text(encoding="utf-8")))]
import sqlite3

ev = sqlite3.connect(config.EVIDENCE_DB)
party_chat = {c["party_id"]: c["chat_id"] for c in contacts}
owned = [(party_chat[p], j) for j, p in ev.execute("SELECT job_no, party_id FROM jobs") if p in party_chat]
forms = ["Why is {j} held?", "Kenapa {j} masih tahan?", "Caj demurrage {j} kenapa tinggi?", "{j} any update? why so long",
         "What documents do you need for {j}?"]


def make(i):
    if random.random() < 0.8:
        chat, job = random.choice(owned)
        text = random.choice(forms).format(j=job) + f" (ref {i})"
    else:
        chat, text = random.choice(contacts)["chat_id"], random.choice(samples)
    return {"update_id": 50_000 + i, "message": {"chat": {"id": int(chat)}, "text": text}}


updates = [make(i) for i in range(N)]
deliveries = updates + random.sample(updates, N // 4)
random.shuffle(deliveries)

t0 = time.time()
with ThreadPoolExecutor(T) as ex:
    created = [x for x in ex.map(tickets.intake, deliveries) if x]
t_intake = time.time() - t0

processed = []
lock = threading.Lock()


def worker():
    while True:
        tid = tickets.claim_next()
        if tid is None:
            if db.connect().execute("SELECT COUNT(*) FROM tickets WHERE status='New' AND attempts<3").fetchone()[0] == 0:
                return
            time.sleep(0.2)
            continue
        tickets.process(tid)
        with lock:
            processed.append(tid)


t1 = time.time()
ths = [threading.Thread(target=worker) for _ in range(T)]
[t.start() for t in ths]
[t.join() for t in ths]
t_proc = time.time() - t1

c = db.connect()
n_msg = c.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
n_tix = c.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
by = dict(c.execute("SELECT status, COUNT(*) FROM tickets GROUP BY status").fetchall())
sent_without_approval = c.execute("SELECT COUNT(*) FROM outbox o JOIN tickets t ON t.id=o.ticket_id WHERE t.decided_by IS NULL").fetchone()[0]
modes = dict(c.execute("SELECT status, COUNT(*) FROM traces GROUP BY status").fetchall())
drafts_template = c.execute("SELECT COUNT(*) FROM drafts WHERE prompt_version LIKE 'template%'").fetchone()[0]
dups = len(processed) - len(set(processed))
report = f"""# Load test

{N} distinct Telegram updates + {N // 4} re-deliveries, {T} threads for intake and {T} agent workers.
Simulated model: 0.2–1.5 s latency, 30 % of calls fail with 429/500/529; 1 retry, then code template.
Flood control is on ({config.CUSTOMER_MSG_PER_MIN} messages/min per chat): extra messages wait about a minute, they are not dropped.

| Check | Result |
|---|---|
| Updates delivered (incl. duplicates) | {len(deliveries)} |
| Messages stored | {n_msg} (expected {N}) |
| Tickets created | {n_tix} (expected {N}) |
| Tickets processed twice | {dups} |
| Tickets still New | {by.get('New', 0)} |
| Status after processing | {by} |
| Replies queued without a person's approval | {sent_without_approval} |
| Model calls by status | {modes} |
| Drafts from the code template (model failed) | {drafts_template} |
| Intake time | {t_intake:.1f} s ({len(deliveries) / max(t_intake, 1e-6):.0f} updates/s) |
| Processing time | {t_proc:.1f} s ({n_tix / max(t_proc, 1e-6):.1f} tickets/s with {T} workers) |

Result: **{'PASS' if n_msg == N and n_tix == N and dups == 0 and by.get('New', 0) == 0 and sent_without_approval == 0 else 'FAIL'}**
"""
print(report)
(ROOT / "docs").mkdir(exist_ok=True)
(ROOT / "docs" / "LOAD_TEST.md").write_text(report, encoding="utf-8")
