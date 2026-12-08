from __future__ import annotations

import secrets
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fha import auth, config, db, ingest, privacy, rag

DEMO = [("admin", "Aisyah Admin", "admin@selatbestari.example", "admin"),
        ("supervisor", "Sam Supervisor", "supervisor@selatbestari.example", "supervisor"),
        ("ops1", "Olivia Ops", "ops1@selatbestari.example", "ops"),
        ("ops2", "Omar Ops", "ops2@selatbestari.example", "ops")]


def users():
    import os
    c = db.connect()
    pw = os.environ.get("FHA_DEMO_PASSWORD")
    for u, name, mail, role in DEMO:
        if c.execute("SELECT 1 FROM users WHERE username=?", (u,)).fetchone():
            continue
        p = pw or secrets.token_urlsafe(9)
        auth.create_user(None, u, name, mail, role, p if len(p) >= 10 else p + "-fha2026")
        print(f"  user {u:10s} role {role:10s} password: {p if len(p) >= 10 else p + '-fha2026'}")


def main():
    if "--users" not in sys.argv:
        print("1/3 cleaning and linking the exports (OCR results are cached in var/ocr_cache) ...")
        ingest.build()
        privacy.reset_cache()
        print("2/3 building the masked search index ...")
        print("   ", rag.build_index())
    print("3/3 staff accounts:")
    users()
    print(f"Done. Data: {config.DATA_DIR}  Derived files: {config.VAR_DIR}")


if __name__ == "__main__":
    main()
