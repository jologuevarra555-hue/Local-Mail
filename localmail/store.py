"""The database and the folder that holds file contents. Everything stays on this computer."""
import hashlib
import os
import re
import sqlite3
import tempfile
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS identities (
  id INTEGER PRIMARY KEY, address TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
  business TEXT NOT NULL DEFAULT '', signature TEXT NOT NULL DEFAULT '', color TEXT NOT NULL,
  created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, thread TEXT NOT NULL,
  identity_id INTEGER NOT NULL REFERENCES identities(id) ON DELETE CASCADE,
  from_addr TEXT NOT NULL, from_name TEXT NOT NULL DEFAULT '',
  to_addrs TEXT NOT NULL DEFAULT '', cc TEXT NOT NULL DEFAULT '', bcc TEXT NOT NULL DEFAULT '',
  subject TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '', date REAL NOT NULL,
  place TEXT NOT NULL CHECK (place IN ('inbox','archive','sent','drafts','spam')),
  read INTEGER NOT NULL DEFAULT 0, starred INTEGER NOT NULL DEFAULT 0,
  trashed REAL, waiting TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS messages_thread ON messages(thread, identity_id);
CREATE INDEX IF NOT EXISTS messages_place ON messages(place, date);
CREATE TABLE IF NOT EXISTS attachments (
  id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
  name TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL, blob TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS attachments_message ON attachments(message_id);
CREATE TABLE IF NOT EXISTS labels (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS thread_labels (
  thread TEXT NOT NULL, identity_id INTEGER NOT NULL REFERENCES identities(id) ON DELETE CASCADE,
  label_id INTEGER NOT NULL REFERENCES labels(id) ON DELETE CASCADE,
  PRIMARY KEY (thread, identity_id, label_id));
CREATE TABLE IF NOT EXISTS files (
  id INTEGER PRIMARY KEY, parent_id INTEGER REFERENCES files(id) ON DELETE CASCADE,
  name TEXT NOT NULL, is_folder INTEGER NOT NULL, mime TEXT NOT NULL DEFAULT '',
  size INTEGER NOT NULL DEFAULT 0, blob TEXT, starred INTEGER NOT NULL DEFAULT 0,
  trashed REAL, modified REAL NOT NULL);
CREATE INDEX IF NOT EXISTS files_parent ON files(parent_id);
"""


class Problem(Exception):
    """A mistake we can explain to the person using the app."""


class Store:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.blobs = self.folder / "files"
        self.blobs.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.folder, 0o700)
        except OSError:
            pass
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.folder / "localmail.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def all(self, sql, args=()):
        return [dict(r) for r in self.db.execute(sql, args)]

    def one(self, sql, args=()):
        row = self.db.execute(sql, args).fetchone()
        return dict(row) if row else None

    def run(self, sql, args=()):
        return self.db.execute(sql, args)

    def setting(self, key, default=None):
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return row["value"] if row else default

    def set_setting(self, key, value):
        self.run("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))

    # File contents are stored once under their fingerprint, so attaching a Drive file costs no space.
    def save_blob(self, stream, length, limit):
        if length > limit:
            raise Problem(f"That file is too big. The limit is {limit // 1024 ** 2} MB.")
        digest, left = hashlib.sha256(), length
        fd, temp = tempfile.mkstemp(dir=self.blobs, prefix="upload-")
        try:
            with os.fdopen(fd, "wb") as out:
                while left:
                    chunk = stream.read(min(left, 1 << 20))
                    if not chunk:
                        raise Problem("The upload stopped before it finished. Try again.")
                    digest.update(chunk)
                    out.write(chunk)
                    left -= len(chunk)
            name = digest.hexdigest()
            os.replace(temp, self.blobs / name)
            return name
        except BaseException:
            if os.path.exists(temp):
                os.unlink(temp)
            raise

    def blob_path(self, name):
        if not re.fullmatch(r"[0-9a-f]{64}", name or ""):
            raise Problem("That file could not be found.")
        path = self.blobs / name
        if not path.is_file():
            raise Problem("That file could not be found.")
        return path

    def sweep(self, min_age=86400):
        """Delete contents nothing points to any more. New uploads are left alone for a day."""
        used = {r["blob"] for r in self.all(
            "SELECT blob FROM files WHERE blob IS NOT NULL UNION SELECT blob FROM attachments")}
        for path in self.blobs.iterdir():
            if path.name not in used and time.time() - path.stat().st_mtime > min_age:
                path.unlink(missing_ok=True)


def clean_name(name):
    name = re.sub(r"[\x00-\x1f\x7f/\\]", "", str(name or "")).strip()
    if name in ("", ".", ".."):
        raise Problem("Enter a name.")
    return name[:200]
