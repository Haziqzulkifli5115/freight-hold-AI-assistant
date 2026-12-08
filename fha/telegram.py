from __future__ import annotations

import requests

from . import config


def _url(method: str) -> str:
    return f"{config.TELEGRAM_API_BASE.rstrip('/')}/bot{config.TELEGRAM_BOT_TOKEN}/{method}"


class TelegramError(RuntimeError):
    pass


def call(method: str, http_timeout: float = 15, **params):
    try:
        r = requests.post(_url(method), json=params, timeout=http_timeout)
    except requests.RequestException as e:
        raise TelegramError(f"{method}: {type(e).__name__}") from None
    if r.status_code != 200:
        hint = " (bot token wrong or revoked)" if r.status_code in (401, 404) else ""
        raise TelegramError(f"{method}: HTTP {r.status_code}{hint}")
    j = r.json()
    if not j.get("ok"):
        raise RuntimeError(f"Telegram {method} failed: {j.get('description')}")
    return j["result"]


def get_me():
    return call("getMe")


def get_updates(offset: int | None, timeout: int | None = None):
    t = config.TELEGRAM_POLL_TIMEOUT_S if timeout is None else timeout
    params = {"timeout": t, "allowed_updates": ["message"]}
    if offset is not None:
        params["offset"] = offset
    return call("getUpdates", http_timeout=t + 10, **params)


def send_message(chat_id: str, text: str) -> int:
    res = call("sendMessage", chat_id=chat_id, text=text[:4096])
    return res.get("message_id")


def safe_token_hint() -> str:
    t = config.TELEGRAM_BOT_TOKEN or ""
    return f"...{t[-4:]}" if len(t) > 8 else "(test token)"
