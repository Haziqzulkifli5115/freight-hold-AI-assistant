from __future__ import annotations

import smtplib
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fha import config, llm, telegram


def ok(m):
    print("  [OK]  ", m)


def bad(m):
    print("  [FAIL]", m)


print("Data")
(ok if (config.EXPORTS_DIR / "LEGACY_JOB_LIST.txt").exists() else bad)(f"exports folder: {config.EXPORTS_DIR}")
(ok if config.PROCEDURES_DIR.exists() else bad)(f"company_files folder: {config.COMPANY_DIR}")
print(f"         derived files go to: {config.VAR_DIR}" + ("   <- inside OneDrive: set FHA_VAR_DIR" if "onedrive" in str(config.VAR_DIR).lower() else ""))

print("Model")
print(f"         provider {config.LLM_PROVIDER}, model {config.LLM_MODEL}, key {'set' if config.ANTHROPIC_API_KEY else 'MISSING'}")
if config.ANTHROPIC_API_KEY:
    try:
        r = llm.complete("setup_check", "staff_chat", "<sources>\n[P1] Test: free time is 5 days.\n</sources>\n"
                         "<question>\nHow many free days?\n</question>", max_tokens=200, use_cache=False)
        ok(f"model answered ({r['tokens_in']} tokens in, {r['tokens_out']} out): {r['text'][:80]!r}")
    except Exception as e:
        bad(f"model call failed: {e}")

print("Telegram")
print(f"         API base {config.TELEGRAM_API_BASE}, token {telegram.safe_token_hint()}")
try:
    me = telegram.get_me()
    ok(f"connected as bot @{me.get('username', '?')}")
except Exception as e:
    bad(f"cannot reach Telegram at {config.TELEGRAM_API_BASE}: {type(e).__name__} "
        "(simulator not started? run system_start.bat)")

print("E-mail (reminders)")
try:
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=5):
        ok(f"SMTP {config.SMTP_HOST}:{config.SMTP_PORT}")
except OSError as e:
    bad(f"SMTP {config.SMTP_HOST}:{config.SMTP_PORT} not reachable ({e}); start the course system")
