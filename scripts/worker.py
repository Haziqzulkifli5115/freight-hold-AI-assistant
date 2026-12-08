from __future__ import annotations

import logging
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fha import config, db, telegram, tickets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("worker")
STOP = threading.Event()
OFFSET_KEY = f"tg_offset:{config.TELEGRAM_API_BASE}"


def poll_loop():
    log.info("Telegram polling %s token %s", config.TELEGRAM_API_BASE, telegram.safe_token_hint())
    backoff = 1
    while not STOP.is_set():
        try:
            off = db.kv_get(OFFSET_KEY)
            ups = telegram.get_updates(int(off) if off else None)
            for u in ups:
                tid = tickets.intake(u)
                db.kv_set(OFFSET_KEY, u["update_id"] + 1)
                if tid:
                    log.info("ticket #%s created", tid)
            backoff = 1
        except Exception as e:
            log.warning("poll error: %s: %s (retry in %ss)", type(e).__name__, str(e)[:150], backoff)
            time.sleep(backoff)
            backoff = min(30, backoff * 2)


def agent_loop(pool: ThreadPoolExecutor):
    while not STOP.is_set():
        tid = tickets.claim_next()
        if tid is None:
            time.sleep(1)
            continue
        pool.submit(_process, tid)


def _process(tid: int):
    try:
        tickets.process(tid)
        log.info("ticket #%s processed", tid)
    except Exception:
        log.exception("ticket #%s failed", tid)


def housekeeping_loop():
    while not STOP.is_set():
        try:
            n = tickets.send_outbox(telegram.send_message)
            if n:
                log.info("sent %s approved repl(ies)", n)
            r = tickets.send_reminders()
            if r:
                log.info("sent %s reminder e-mail(s)", r)
        except Exception:
            log.exception("housekeeping error")
        STOP.wait(5)


def main():
    db.connect()
    try:
        telegram.call("deleteWebhook")
    except Exception:
        pass
    pool = ThreadPoolExecutor(max_workers=4)
    threads = [threading.Thread(target=poll_loop, daemon=True),
               threading.Thread(target=agent_loop, args=(pool,), daemon=True),
               threading.Thread(target=housekeeping_loop, daemon=True)]
    for t in threads:
        t.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        STOP.set()
        pool.shutdown(wait=True)


if __name__ == "__main__":
    main()
