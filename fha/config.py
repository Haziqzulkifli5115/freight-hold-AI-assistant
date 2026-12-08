from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.split(" #", 1)[0]
        values[k.strip()] = v.strip().strip('"').strip("'")
    for k, v in values.items():
        os.environ.setdefault(k, v)


_load_env_file(ROOT / ".env")


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


DATA_DIR = Path(_get("FHA_DATA_DIR", str(ROOT.parent))).resolve()
EXPORTS_DIR = DATA_DIR / "exports"
EMAILS_DIR = EXPORTS_DIR / "emails"
DOCS_DIR = EXPORTS_DIR / "documents"
COMPANY_DIR = DATA_DIR / "company_files"
PROCEDURES_DIR = COMPANY_DIR / "procedures"
CASES_DIR = COMPANY_DIR / "closed_cases"

VAR_DIR = Path(_get("FHA_VAR_DIR", str(ROOT / "var"))).resolve()
VAR_DIR.mkdir(parents=True, exist_ok=True)
EVIDENCE_DB = VAR_DIR / "evidence.db"
APP_DB = VAR_DIR / "app.db"
VAULT_DB = VAR_DIR / "vault.db"
INDEX_DIR = VAR_DIR / "index"

TODAY = _get("FHA_TODAY", "2026-11-20")

LLM_PROVIDER = _get("LLM_PROVIDER", "anthropic").strip().lower()
ANTHROPIC_API_KEY = _get("LLM_API_KEY") or _get("ANTHROPIC_API_KEY") or _get("OPENAI_API_KEY")
if LLM_PROVIDER == "openai":
    ANTHROPIC_BASE_URL = _get("LLM_BASE_URL") or _get("OPENAI_BASE_URL") or "https://api.openai.com"
else:
    ANTHROPIC_BASE_URL = _get("LLM_BASE_URL") or _get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com"
LLM_MODEL = _get("LLM_MODEL", "gpt-5-mini" if LLM_PROVIDER == "openai" else "claude-haiku-5-5")
LLM_TIMEOUT_S = float(_get("LLM_TIMEOUT_S", "30"))
LLM_MAX_RETRIES = int(_get("LLM_MAX_RETRIES", "2"))
LLM_PRICE_IN_PER_MTOK = float(_get("LLM_PRICE_IN_PER_MTOK", "0.10"))
LLM_PRICE_OUT_PER_MTOK = float(_get("LLM_PRICE_OUT_PER_MTOK", "0.50"))
LLM_MAX_CALLS_PER_MIN = int(_get("LLM_MAX_CALLS_PER_MIN", "30"))

EMBED_BACKEND = _get("EMBED_BACKEND", "auto")
EMBED_MODEL = _get("EMBED_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")

TESSERACT_CMD = _get("TESSERACT_CMD")

TELEGRAM_API_BASE = _get("TELEGRAM_API_BASE", "http://127.0.0.1:8082")
TELEGRAM_BOT_TOKEN = _get("TELEGRAM_BOT_TOKEN", "test-token")
TELEGRAM_POLL_TIMEOUT_S = int(_get("TELEGRAM_POLL_TIMEOUT_S", "20"))
CUSTOMER_MSG_PER_MIN = int(_get("CUSTOMER_MSG_PER_MIN", "6"))

REVIEW_REMINDER_MINUTES = float(_get("REVIEW_REMINDER_MINUTES", "120"))
SMTP_HOST = _get("SMTP_HOST", "127.0.0.1")
SMTP_PORT = int(_get("SMTP_PORT", "1026"))
SMTP_FROM = _get("SMTP_FROM", "fha-noreply@selatbestari.example")
APP_BASE_URL = _get("APP_BASE_URL", "http://localhost:8501")

DOC_BASE_URL = _get("DOC_BASE_URL", "http://127.0.0.1:8090")

SESSION_SECRET = _get("SESSION_SECRET", "change-me")
