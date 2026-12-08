from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path

import requests

from . import config, db, privacy

PROMPTS = config.ROOT / "prompts"


class LLMUnavailable(RuntimeError):
    pass


class LeakBlocked(RuntimeError):
    pass


def prompt(name: str) -> tuple[str, str]:
    text = (PROMPTS / f"{name}.txt").read_text(encoding="utf-8")
    first, rest = text.split("\n", 1)
    version = first.split(":", 1)[1].strip() if first.startswith("# version") else "unversioned"
    return f"{name}@{version}", rest


def _rate_wait(bucket: str, per_min: int, timeout_s: float = 20.0):
    end = time.time() + timeout_s
    while True:
        with db.tx() as c:
            c.execute("DELETE FROM rate WHERE at < ?", (time.time() - 60,))
            n = c.execute("SELECT COUNT(*) FROM rate WHERE bucket=?", (bucket,)).fetchone()[0]
            if n < per_min:
                c.execute("INSERT INTO rate VALUES(?,?)", (bucket, time.time()))
                return
        if time.time() > end:
            raise LLMUnavailable("rate limit: queue full")
        time.sleep(1.0)


def complete(purpose: str, prompt_name: str, user_content: str, max_tokens: int = 700,
             use_cache: bool = True) -> dict:
    version, system = prompt(prompt_name)
    payload_text = system + "\n" + user_content
    hits = privacy.find_pii(payload_text)
    trace_id = uuid.uuid4().hex[:16]
    if hits:
        _trace(trace_id, purpose, version, "[blocked]", "", 0, 0, 0, "blocked", f"{len(hits)} PII hit(s)")
        raise LeakBlocked(f"request contained {len(hits)} personal data item(s); not sent")
    key = hashlib.sha256(f"{config.LLM_MODEL}|{version}|{user_content}".encode()).hexdigest()
    con = db.connect()
    if use_cache:
        r = con.execute("SELECT output FROM llm_cache WHERE key=?", (key,)).fetchone()
        if r:
            _trace(trace_id, purpose, version, user_content, r[0], 0, 0, 0, "ok", None, cache_hit=1)
            return {"text": r[0], "trace_id": trace_id, "tokens_in": 0, "tokens_out": 0, "cached": True,
                    "prompt_version": version}
    if not config.ANTHROPIC_API_KEY:
        _trace(trace_id, purpose, version, user_content, "", 0, 0, 0, "unavailable", "no API key")
        raise LLMUnavailable("no API key configured")
    _rate_wait("llm", config.LLM_MAX_CALLS_PER_MIN)
    if config.LLM_PROVIDER == "openai":
        url = f"{config.ANTHROPIC_BASE_URL}/v1/chat/completions"
        body = {"model": config.LLM_MODEL, "max_completion_tokens": max(max_tokens, 1500),
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user_content}]}
        headers = {"Authorization": f"Bearer {config.ANTHROPIC_API_KEY}", "content-type": "application/json"}
    else:
        url = f"{config.ANTHROPIC_BASE_URL}/v1/messages"
        body = {"model": config.LLM_MODEL, "max_tokens": max_tokens, "temperature": 0.2, "system": system,
                "messages": [{"role": "user", "content": user_content}]}
        headers = {"x-api-key": config.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01",
                   "content-type": "application/json"}
    last_err = None
    for attempt in range(config.LLM_MAX_RETRIES + 1):
        t0 = time.time()
        try:
            resp = requests.post(url, headers=headers, json=body, timeout=config.LLM_TIMEOUT_S)
            ms = int((time.time() - t0) * 1000)
            if resp.status_code == 200:
                j = resp.json()
                if config.LLM_PROVIDER == "openai":
                    text = j["choices"][0]["message"].get("content") or ""
                    ti, to = j["usage"]["prompt_tokens"], j["usage"]["completion_tokens"]
                else:
                    text = "".join(b.get("text", "") for b in j.get("content", []) if b.get("type") == "text")
                    ti, to = j["usage"]["input_tokens"], j["usage"]["output_tokens"]
                _trace(trace_id, purpose, version, user_content, text, ti, to, ms, "ok", None)
                with db.tx() as c:
                    c.execute("INSERT OR REPLACE INTO llm_cache VALUES(?,?,?)", (key, text, db.now()))
                return {"text": text, "trace_id": trace_id, "tokens_in": ti, "tokens_out": to, "cached": False,
                        "prompt_version": version}
            last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
            if resp.status_code not in (408, 429, 500, 502, 503, 529):
                break
        except requests.RequestException as e:
            last_err = f"{type(e).__name__}: {e}"
        time.sleep(min(8, 1.5 * 2 ** attempt))
    _trace(trace_id, purpose, version, user_content, "", 0, 0, 0, "error", last_err)
    raise LLMUnavailable(last_err or "unknown error")


def invalidate(prompt_name: str, user_content: str):
    version, _ = prompt(prompt_name)
    key = hashlib.sha256(f"{config.LLM_MODEL}|{version}|{user_content}".encode()).hexdigest()
    with db.tx() as c:
        c.execute("DELETE FROM llm_cache WHERE key=?", (key,))


def _trace(tid, purpose, version, inp, out, ti, to, ms, status, err, cache_hit=0):
    cost = ti / 1e6 * config.LLM_PRICE_IN_PER_MTOK + to / 1e6 * config.LLM_PRICE_OUT_PER_MTOK
    with db.tx() as c:
        c.execute("INSERT INTO traces VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (tid, db.now(), purpose, version, config.LLM_MODEL, inp, out, ti, to, ms, round(cost, 6),
                   status, err, cache_hit))


def parse_json(text: str) -> dict:
    s, e = text.find("{"), text.rfind("}")
    if s < 0 or e < 0:
        raise ValueError("no JSON object in model output")
    return json.loads(text[s:e + 1])
