"""The small web server behind the app. It only listens on this computer."""
import hashlib
import hmac
import json
import os
import secrets
import shutil
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from . import drive, mail
from .store import Problem

WEB = Path(__file__).parent / "web"
PAGES = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/app.css": ("app.css", "text/css; charset=utf-8"), "/icon.svg": ("icon.svg", "image/svg+xml")}
# Only these open inside the app. Anything else (web pages, SVG) could run code, so it is downloaded.
SAFE_INLINE = {"image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf", "text/plain"}
MAX_FILE = 2 * 1024 ** 3
MAX_JSON = 5 * 1024 ** 2


def overview(s, identity=None):
    return {"identities": mail.identities(s), "labels": mail.labels(s), "counts": mail.counts(s, identity),
            "usage": drive.usage(s)}


API = {
    "overview": overview, "threads": mail.threads, "thread": mail.thread, "act": mail.act, "send": mail.send,
    "save_draft": mail.save_draft, "draft": mail.draft, "discard_draft": mail.discard_draft,
    "save_identity": mail.save_identity, "delete_identity": mail.delete_identity,
    "save_label": mail.save_label, "delete_label": mail.delete_label,
    "files": drive.listing, "folders": lambda s: {"rows": drive.folders(s)}, "new_folder": drive.new_folder,
    "save_attachment": drive.save_attachment, "rename": drive.rename, "move": drive.move, "star": drive.star,
    "trash": drive.trash, "restore": drive.restore, "delete": drive.delete,
}


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1).hex()


class App(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, store, port):
        super().__init__(("127.0.0.1", port), Handler)
        self.store, self.sessions = store, set()
        self.login_lock, self.failures = threading.Lock(), 0


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 120

    def log_message(self, *args):
        pass

    def reply(self, status, body=b"", kind="application/json", headers=()):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.common()
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def common(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "SAMEORIGIN")

    def json(self, data, status=200, headers=()):
        self.reply(status, json.dumps(data).encode(), headers=headers)

    def refuse(self, status, text):
        self.close_connection = True
        self.json({"error": text}, status)

    def ours(self):
        """Other websites must not be able to reach the app through the browser."""
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (not origin or origin in {"http://" + h for h in hosts})

    def token(self):
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
        except Exception:
            return None
        return cookie["localmail"].value if "localmail" in cookie else None

    def signed_in(self):
        return self.token() in self.server.sessions

    def do_GET(self):
        url = urlsplit(self.path)
        if not self.ours():
            return self.refuse(403, "Not allowed.")
        if url.path in PAGES:
            name, kind = PAGES[url.path]
            return self.reply(200, (WEB / name).read_bytes(), kind, [(
                "Content-Security-Policy", "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'self'")])
        parts = url.path.strip("/").split("/")
        if len(parts) == 2 and parts[0] in ("file", "attachment") and parts[1].isdigit():
            if not self.signed_in():
                return self.refuse(401, "Sign in first.")
            return self.download(parts[0], int(parts[1]), "inline" in parse_qs(url.query))
        self.refuse(404, "Not found.")

    def download(self, table, id, inline):
        s = self.server.store
        try:
            with s.lock:
                row = s.one(f"SELECT name,mime,blob FROM {table + 's'} WHERE id=?", (id,))
                if not row:
                    raise Problem("That file is no longer here.")
                path = s.blob_path(row["blob"])
        except Problem as e:
            return self.refuse(404, str(e))
        safe = row["mime"] in SAFE_INLINE
        with open(path, "rb") as f:
            self.send_response(200)
            kind = row["mime"] if safe else "application/octet-stream"
            self.send_header("Content-Type", kind + ("; charset=utf-8" if kind == "text/plain" else ""))
            self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
            self.send_header("Content-Disposition",
                             f"{'inline' if inline and safe else 'attachment'}; filename*=UTF-8''{quote(row['name'])}")
            self.common()
            self.end_headers()
            shutil.copyfileobj(f, self.wfile, 1 << 20)

    def do_POST(self):
        # A page on another website cannot add this header without the browser asking us first.
        if not self.ours() or self.headers.get("X-Local-Mail") != "1":
            return self.refuse(403, "Not allowed.")
        url = urlsplit(self.path)
        try:
            length = int(self.headers.get("Content-Length", ""))
            if length < 0:
                raise ValueError
        except ValueError:
            return self.refuse(411, "The request had no size.")
        s = self.server.store
        try:
            if url.path == "/upload":
                return self.upload(url, length)
            if length > MAX_JSON:
                return self.refuse(413, "That message is too long.")
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError
            name = url.path.removeprefix("/api/")
            if name == "status":
                with s.lock:
                    return self.json({"setup": s.setting("password") is None, "signed_in": self.signed_in()})
            if name in ("setup", "login"):
                return self.enter(name, str(data.get("password", "")))
            if not self.signed_in():
                return self.refuse(401, "Sign in first.")
            if name == "logout":
                self.server.sessions.discard(self.token())
                return self.json({})
            if name not in API:
                return self.refuse(404, "Not found.")
            with s.lock, s.db:
                result = API[name](s, **data)
            self.json(result)
        except Problem as e:
            self.refuse(400, str(e))
        except (ValueError, TypeError, KeyError):
            self.refuse(400, "The app sent something it shouldn't have. Refresh the page and try again.")

    def upload(self, url, length):
        if not self.signed_in():
            return self.refuse(401, "Sign in first.")
        s, args = self.server.store, {k: v[0] for k, v in parse_qs(url.query).items()}
        to_drive = args.get("to") == "drive"
        blob = s.save_blob(self.rfile, length, MAX_FILE if to_drive else mail.MAX_ATTACHMENTS)
        if to_drive:
            with s.lock, s.db:
                return self.json(drive.add_file(s, args.get("name"), blob,
                                                int(args["parent"]) if args.get("parent") else None))
        name = args.get("name", "file")
        self.json({"blob": blob, "name": name, "mime": drive.guess(name), "size": length})

    def enter(self, name, password):
        app = self.server
        with app.login_lock:  # one try at a time, slower after each wrong password
            with app.store.lock:
                saved = app.store.setting("password")
            if name == "setup":
                if saved:
                    raise Problem("A password is already set.")
                if len(password) < 10:
                    raise Problem("Use at least 10 characters.")
                with app.store.lock, app.store.db:
                    app.store.set_setting("password", hash_password(password))
            else:
                salt = bytes.fromhex(saved.split(":")[0]) if saved else b""
                if not saved or not hmac.compare_digest(hash_password(password, salt), saved):
                    app.failures += 1
                    time.sleep(min(app.failures * 0.5, 5))
                    raise Problem("That password isn't right.")
                app.failures = 0
            token = secrets.token_urlsafe(32)
            app.sessions.add(token)
        self.json({}, headers=[("Set-Cookie", f"localmail={token}; HttpOnly; SameSite=Strict; Path=/")])
