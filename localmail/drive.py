"""Files and folders."""
import mimetypes
import re
import time

from .store import Problem, clean_name

COLUMNS = "id,parent_id,name,is_folder,mime,size,starred,trashed,modified"
# Everything that is not in the bin, directly or because a folder above it is.
LIVE = f"""WITH RECURSIVE live(id) AS (
  SELECT id FROM files WHERE parent_id IS NULL AND trashed IS NULL
  UNION ALL SELECT f.id FROM files f JOIN live ON f.parent_id=live.id WHERE f.trashed IS NULL)
  SELECT {COLUMNS} FROM files WHERE id IN live """


def _get(s, id):
    row = s.one("SELECT * FROM files WHERE id=?", (id,))
    if not row:
        raise Problem("That file is no longer here.")
    return row


def _folder(s, id):
    if id is not None and not _get(s, id)["is_folder"]:
        raise Problem("That is not a folder.")
    return id


def free_name(s, parent, name, skip=None):
    taken = {r["name"].lower() for r in s.all(
        "SELECT name FROM files WHERE parent_id IS ? AND trashed IS NULL AND id IS NOT ?", (parent, skip))}
    stem, ext = re.fullmatch(r"(.+?)(\.[^.]+)?", name, re.S).groups()
    new, n = name, 1
    while new.lower() in taken:
        new, n = f"{stem} ({n}){ext or ''}", n + 1
    return new


def guess(name):
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def listing(s, view="files", folder=None, q=""):
    order = " ORDER BY is_folder DESC, name COLLATE NOCASE"
    path = []
    if q:
        like = "%" + re.sub(r"([\\%_])", r"\\\1", q) + "%"
        rows = s.all(LIVE + "AND name LIKE ? ESCAPE '\\'" + order, (like,))
    elif view == "starred":
        rows = s.all(LIVE + "AND starred=1" + order)
    elif view == "recent":
        rows = s.all(LIVE + "AND is_folder=0 ORDER BY modified DESC LIMIT 50")
    elif view == "trash":
        rows = s.all(f"SELECT {COLUMNS} FROM files WHERE trashed IS NOT NULL ORDER BY trashed DESC")
    else:
        rows = s.all(LIVE + "AND parent_id IS ?" + order, (_folder(s, folder),))
        at = folder
        while at is not None:
            row = _get(s, at)
            path.insert(0, {"id": row["id"], "name": row["name"]})
            at = row["parent_id"]
    return {"rows": rows, "path": path}


def folders(s):
    return s.all(LIVE + "AND is_folder=1 ORDER BY name COLLATE NOCASE")


def usage(s):
    return {"used": sum(p.stat().st_size for p in s.blobs.iterdir() if p.is_file())}


def new_folder(s, name, parent=None):
    name = free_name(s, _folder(s, parent), clean_name(name))
    return {"id": s.run("INSERT INTO files (parent_id,name,is_folder,modified) VALUES (?,?,1,?)",
                        (parent, name, time.time())).lastrowid}


def add_file(s, name, blob, parent=None):
    name = free_name(s, _folder(s, parent), clean_name(name))
    size = s.blob_path(blob).stat().st_size
    return {"id": s.run("INSERT INTO files (parent_id,name,is_folder,mime,size,blob,modified) VALUES (?,?,0,?,?,?,?)",
                        (parent, name, guess(name), size, blob, time.time())).lastrowid}


def save_attachment(s, id):
    row = s.one("SELECT name,blob FROM attachments WHERE id=?", (id,))
    if not row:
        raise Problem("That attachment is no longer here.")
    return add_file(s, row["name"], row["blob"])


def rename(s, id, name):
    row = _get(s, id)
    s.run("UPDATE files SET name=?, modified=? WHERE id=?",
          (free_name(s, row["parent_id"], clean_name(name), id), time.time(), id))
    return {}


def move(s, id, parent=None):
    row, at = _get(s, id), _folder(s, parent)
    while at is not None:
        if at == id:
            raise Problem("A folder can't be moved inside itself.")
        at = _get(s, at)["parent_id"]
    s.run("UPDATE files SET parent_id=?, name=? WHERE id=?", (parent, free_name(s, parent, row["name"], id), id))
    return {}


def star(s, id, on):
    s.run("UPDATE files SET starred=? WHERE id=?", (int(bool(on)), id))
    return {}


def trash(s, id):
    s.run("UPDATE files SET trashed=? WHERE id=?", (time.time(), id))
    return {}


def restore(s, id):
    row, parent = _get(s, id), None
    # If the folder it came from is in the bin or gone, it goes back to the top level.
    if row["parent_id"] and s.one(LIVE + "AND id=?", (row["parent_id"],)):
        parent = row["parent_id"]
    s.run("UPDATE files SET trashed=NULL, parent_id=?, name=? WHERE id=?",
          (parent, free_name(s, parent, row["name"], id), id))
    return {}


def delete(s, id):
    if _get(s, id)["trashed"] is None:
        raise Problem("Move it to the bin first.")
    s.run("DELETE FROM files WHERE id=?", (id,))
    return {}
