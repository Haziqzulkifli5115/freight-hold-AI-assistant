from __future__ import annotations

import http.server
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fha import config

ROOTS = {"procedures": config.PROCEDURES_DIR, "closed_cases": config.CASES_DIR, "documents": config.DOCS_DIR}


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        parts = unquote(urlparse(self.path).path).strip("/").split("/", 1)
        if len(parts) != 2 or parts[0] not in ROOTS:
            return self.send_error(404)
        base = ROOTS[parts[0]].resolve()
        f = (base / parts[1]).resolve()
        if base not in f.parents or f.suffix.lower() != ".pdf" or not f.is_file():
            return self.send_error(404)
        data = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    host, port = "127.0.0.1", int(urlparse(config.DOC_BASE_URL).port or 8090)
    print(f"Serving procedures, closed cases and documents on http://{host}:{port}")
    http.server.ThreadingHTTPServer((host, port), H).serve_forever()
