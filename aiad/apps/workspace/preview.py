"""Local review preview. Run with both draft worktrees on PYTHONPATH."""

from __future__ import annotations

import argparse
import hmac
import json
import secrets
import sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from aiad.context import IndexFailure, RepositoryIndex


def serve(root: Path, state: Path, port: int = 8765) -> HTTPServer:
    token = secrets.token_urlsafe(32)
    index = RepositoryIndex(state)
    project = index.attach(root)
    project_id = project.project_id
    index.close()
    page = Path(__file__).with_name("index.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, status, body, content_type="application/json"):
            payload = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(payload)

        def allowed(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                self.reply(403, {"error": "HOST_DENIED"})
                return False
            if self.headers.get("Origin") not in (
                None,
                f"http://127.0.0.1:{self.server.server_port}",
            ):
                self.reply(403, {"error": "ORIGIN_DENIED"})
                return False
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                self.reply(403, {"error": "ORIGIN_DENIED"})
                return False
            return True

        def do_GET(self):
            if not self.allowed():
                return
            parsed = urlsplit(self.path)
            if parsed.path == "/":
                self.reply(200, page, "text/html; charset=utf-8")
                return
            if not hmac.compare_digest(self.headers.get("X-AIAD-Token", ""), token):
                self.reply(401, {"error": "SESSION_REQUIRED"})
                return
            params = parse_qs(parsed.query)
            current = RepositoryIndex(state)
            try:
                if parsed.path == "/api/project":
                    rows = current.conn.execute(
                        "SELECT path,language,size_bytes,line_count FROM files WHERE project_id=? ORDER BY path",
                        (project_id,),
                    ).fetchall()
                    skips = current.conn.execute(
                        "SELECT path,reason FROM skips WHERE project_id=? ORDER BY path",
                        (project_id,),
                    ).fetchall()
                    self.reply(
                        200,
                        {
                            "project": project.model_dump(mode="json"),
                            "files": [
                                dict(
                                    zip(
                                        ("path", "language", "bytes", "lines"),
                                        row,
                                        strict=True,
                                    )
                                )
                                for row in rows
                            ],
                            "skipped": [{"path": p, "reason": r} for p, r in skips],
                        },
                    )
                elif parsed.path == "/api/search":
                    query = params.get("q", [""])[0]
                    self.reply(
                        200,
                        {
                            "results": [
                                s.model_dump()
                                for s in current.search(project_id, query)
                            ]
                        },
                    )
                elif parsed.path == "/api/source":
                    snippet = current.snippet(project_id, params.get("path", [""])[0])
                    self.reply(200, snippet.model_dump())
                else:
                    self.reply(404, {"error": "NOT_FOUND"})
            except (IndexFailure, ValueError) as error:
                self.reply(
                    400,
                    {
                        "error": str(error)
                        if isinstance(error, IndexFailure)
                        else "INVALID_REQUEST"
                    },
                )
            except (OSError, sqlite3.Error):
                self.reply(500, {"error": "PREVIEW_ERROR"})
            finally:
                current.close()

        def do_POST(self):
            if not self.allowed():
                return
            if not hmac.compare_digest(self.headers.get("X-AIAD-Token", ""), token):
                self.reply(401, {"error": "SESSION_REQUIRED"})
                return
            if self.path != "/api/index":
                self.reply(404, {"error": "NOT_FOUND"})
                return
            # No caller-controlled roots, commands, model IDs or body parameters.
            if (
                self.headers.get("Transfer-Encoding")
                or self.headers.get("Content-Length", "0") != "0"
            ):
                self.reply(400, {"error": "BODY_NOT_ALLOWED"})
                return
            current = RepositoryIndex(state)
            try:
                report = current.index(project_id)
                self.reply(200, report.model_dump())
            except IndexFailure as error:
                self.reply(400, {"error": str(error)})
            except (OSError, sqlite3.Error):
                self.reply(500, {"error": "PREVIEW_ERROR"})
            finally:
                current.close()

    server = HTTPServer(("127.0.0.1", port), Handler)
    server.preview_token = token
    server.preview_url = f"http://127.0.0.1:{server.server_port}/#{token}"
    return server


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--port", default=8765, type=int)
    args = parser.parse_args()
    service = serve(args.root, args.state, args.port)
    print(f"Open local preview: {service.preview_url}", flush=True)
    try:
        service.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        service.server_close()
