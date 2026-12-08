import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fha import auth, db

if len(sys.argv) < 2:
    sys.exit("usage: python scripts/reset_password.py <username> | --all")
c = db.connect()
users = [r[0] for r in c.execute("SELECT username FROM users")] if sys.argv[1] == "--all" else [sys.argv[1].lower()]
if not users or not c.execute("SELECT 1 FROM users WHERE username=?", (users[0],)).fetchone():
    sys.exit("No such user. Run: python scripts/setup.py --users")
pw = getpass.getpass("New password (min 10 characters, typing is hidden): ")
if len(pw) < 10:
    sys.exit("Too short.")
for u in users:
    c.execute("UPDATE users SET pw_hash=?, failed=0, locked_until=NULL WHERE username=?", (auth.hash_pw(pw), u))
    db.audit("setup", "-", "PASSWORD_RESET", None, u)
    print("password changed for", u)
