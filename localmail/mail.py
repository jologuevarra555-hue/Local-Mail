"""Addresses, conversations, sending between local addresses, drafts and labels."""
import re
import time
import uuid

from .store import Problem, clean_name

COLORS = ["#0b6b5f", "#8a4b08", "#4456a6", "#a03553", "#4f6b1f", "#6d4596", "#1f6b8a", "#80511f"]
ADDRESS = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._%+'-]*[A-Za-z0-9_+-])?@(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z][A-Za-z0-9-]*")
MAX_ATTACHMENTS = 25 * 1024 ** 2

VIEWS = {
    "inbox": "m.trashed IS NULL AND m.place='inbox'",
    "starred": "m.trashed IS NULL AND m.starred=1",
    "sent": "m.trashed IS NULL AND m.place='sent'",
    "drafts": "m.trashed IS NULL AND m.place='drafts'",
    "outbox": "m.trashed IS NULL AND m.waiting<>''",
    "all": "m.trashed IS NULL AND m.place NOT IN ('spam','drafts')",
    "spam": "m.trashed IS NULL AND m.place='spam'",
    "trash": "m.trashed IS NOT NULL",
}


def parse_addresses(text):
    found = []
    for part in re.split(r"[,;\n]", text or ""):
        part = part.strip()
        if not part:
            continue
        inside = re.fullmatch(r".*<([^<>]+)>", part)
        address = (inside.group(1) if inside else part).strip()
        if not ADDRESS.fullmatch(address):
            raise Problem(f"“{part}” is not a complete email address.")
        if address.lower() not in [a.lower() for a in found]:
            found.append(address)
    return found


# ---- business emails ----

def identities(s):
    return s.all("""SELECT i.*, (SELECT COUNT(DISTINCT thread) FROM messages m WHERE m.identity_id=i.id
                    AND m.place='inbox' AND m.read=0 AND m.trashed IS NULL) AS unread
                    FROM identities i ORDER BY i.id""")


def save_identity(s, address, name, business="", signature="", id=None):
    address, name = str(address).strip().lower(), str(name).strip()[:100]
    if not name:
        raise Problem("Enter the name people will see.")
    if not ADDRESS.fullmatch(address):
        raise Problem("Enter a full address, like hello@mybusiness.ca.")
    clash = s.one("SELECT id FROM identities WHERE address=?", (address,))
    if clash and clash["id"] != id:
        raise Problem(f"{address} already exists.")
    values = (name, str(business).strip()[:100], str(signature)[:5000])
    if id:
        current = s.one("SELECT address FROM identities WHERE id=?", (id,))
        if not current:
            raise Problem("That business email no longer exists.")
        if current["address"] != address:
            raise Problem("An address can't be changed later. Make a new business email instead.")
        s.run("UPDATE identities SET name=?, business=?, signature=? WHERE id=?", (*values, id))
        return {"id": id}
    count = s.one("SELECT COUNT(*) n FROM identities")["n"]
    cur = s.run("INSERT INTO identities (name,business,signature,address,color,created) VALUES (?,?,?,?,?,?)",
                (*values, address, COLORS[count % len(COLORS)], time.time()))
    return {"id": cur.lastrowid}


def delete_identity(s, id, confirm):
    row = s.one("SELECT address FROM identities WHERE id=?", (id,))
    if not row or str(confirm).strip().lower() != row["address"]:
        raise Problem("Type the address exactly to delete it.")
    s.run("DELETE FROM identities WHERE id=?", (id,))
    return {}


# ---- reading ----

def _search(q):
    where, args = [], []
    for word in re.findall(r'\w+:"[^"]*"|"[^"]*"|\S+', q or ""):
        key, _, value = word.partition(":")
        value = value.strip('"')
        like = lambda v: "%" + re.sub(r"([\\%_])", r"\\\1", v) + "%"
        if word == "is:unread":
            where.append("m.read=0")
        elif word == "is:starred":
            where.append("m.starred=1")
        elif word == "has:attachment":
            where.append("EXISTS (SELECT 1 FROM attachments a WHERE a.message_id=m.id)")
        elif key == "from" and value:
            where.append("(m.from_addr || ' ' || m.from_name) LIKE ? ESCAPE '\\'")
            args.append(like(value))
        elif key == "to" and value:
            where.append("(m.to_addrs || ' ' || m.cc) LIKE ? ESCAPE '\\'")
            args.append(like(value))
        elif key == "subject" and value:
            where.append("m.subject LIKE ? ESCAPE '\\'")
            args.append(like(value))
        else:
            where.append("(m.subject||' '||m.body||' '||m.from_addr||' '||m.from_name||' '||m.to_addrs||' '||m.cc)"
                         " LIKE ? ESCAPE '\\'")
            args.append(like(word.strip('"')))
    return where, args


def threads(s, view="inbox", identity=None, label=None, q="", page=0):
    where, args = _search(q)
    if label:
        where.append("""m.trashed IS NULL AND EXISTS (SELECT 1 FROM thread_labels t WHERE t.thread=m.thread
                        AND t.identity_id=m.identity_id AND t.label_id=?)""")
        args.append(label)
    else:
        if view not in VIEWS:
            raise Problem("That folder doesn't exist.")
        where.append(VIEWS[view])
    if identity:
        where.append("m.identity_id=?")
        args.append(identity)
    size, page = 50, max(0, int(page))
    groups = s.all(f"""SELECT m.thread, m.identity_id, MAX(m.date) AS last FROM messages m
                       WHERE {' AND '.join(where)} GROUP BY m.thread, m.identity_id
                       ORDER BY last DESC LIMIT ? OFFSET ?""", (*args, size + 1, page * size))
    rows = []
    for g in groups[:size]:
        hidden = "m.trashed IS NOT NULL" if view == "trash" and not label else "m.trashed IS NULL"
        ms = s.all(f"""SELECT m.*, (SELECT COUNT(*) FROM attachments a WHERE a.message_id=m.id) files
                       FROM messages m WHERE thread=? AND identity_id=? AND {hidden} ORDER BY date, id""",
                   (g["thread"], g["identity_id"]))
        people = []
        for m in ms:
            if m["place"] == "drafts":
                who = "Draft"
            elif m["place"] == "sent":
                who = "me" if len(ms) > 1 else "To: " + (m["to_addrs"] or m["cc"] or m["bcc"])
            else:
                who = m["from_name"] or m["from_addr"]
            if who not in people:
                people.append(who)
        rows.append({
            "thread": g["thread"], "identity": g["identity_id"], "date": g["last"], "people": people,
            "count": len(ms), "subject": ms[0]["subject"], "snippet": " ".join(ms[-1]["body"].split())[:160],
            "unread": any(not m["read"] for m in ms), "starred": any(m["starred"] for m in ms),
            "files": any(m["files"] for m in ms), "waiting": any(m["waiting"] for m in ms),
            "draft": ms[-1]["id"] if len(ms) == 1 and ms[0]["place"] == "drafts" else None,
            "labels": thread_labels(s, g["thread"], g["identity_id"])})
    return {"rows": rows, "more": len(groups) > size}


def thread_labels(s, thread, identity):
    return s.all("""SELECT l.id, l.name FROM labels l JOIN thread_labels t ON t.label_id=l.id
                    WHERE t.thread=? AND t.identity_id=? ORDER BY l.name""", (thread, identity))


def thread(s, thread, identity, trash=False):
    state = "IS NOT NULL" if trash else "IS NULL"
    ms = s.all(f"SELECT * FROM messages WHERE thread=? AND identity_id=? AND trashed {state} ORDER BY date, id",
               (thread, identity))
    if not ms:
        raise Problem("That conversation is no longer here.")
    s.run(f"UPDATE messages SET read=1 WHERE thread=? AND identity_id=? AND trashed {state}", (thread, identity))
    for m in ms:
        m["attachments"] = s.all("SELECT id,name,mime,size FROM attachments WHERE message_id=?", (m["id"],))
    return {"messages": ms, "labels": thread_labels(s, thread, identity)}


def counts(s, identity=None):
    extra, args = ("AND m.identity_id=?", (identity,)) if identity else ("", ())
    count = lambda where: s.one(f"""SELECT COUNT(*) n FROM (SELECT 1 FROM messages m WHERE {where} {extra}
                                    GROUP BY m.thread, m.identity_id)""", args)["n"]
    return {"inbox": count(VIEWS["inbox"] + " AND m.read=0"), "drafts": count(VIEWS["drafts"]),
            "outbox": count(VIEWS["outbox"]), "spam": count(VIEWS["spam"] + " AND m.read=0")}


ACTIONS = {
    "archive": "place='archive' WHERE place='inbox' AND trashed IS NULL",
    "inbox": "place='inbox' WHERE place IN ('archive','spam') AND trashed IS NULL",
    "spam": "place='spam' WHERE place IN ('inbox','archive') AND trashed IS NULL",
    "read": "read=1 WHERE trashed IS NULL",
    "unread": "read=0 WHERE place NOT IN ('sent','drafts') AND trashed IS NULL",
    "unstar": "starred=0 WHERE 1=1",
    "restore": "trashed=NULL WHERE trashed IS NOT NULL",
}


def act(s, action, threads, label=None):
    for t, identity in threads:
        key = (t, identity)
        if action in ACTIONS:
            s.run(f"UPDATE messages SET {ACTIONS[action]} AND thread=? AND identity_id=?", key)
        elif action == "star":
            s.run("""UPDATE messages SET starred=1 WHERE id=(SELECT id FROM messages WHERE thread=?
                     AND identity_id=? AND trashed IS NULL ORDER BY date DESC, id DESC LIMIT 1)""", key)
        elif action == "trash":
            s.run("UPDATE messages SET trashed=? WHERE trashed IS NULL AND thread=? AND identity_id=?",
                  (time.time(), *key))
        elif action == "delete":
            s.run("DELETE FROM messages WHERE trashed IS NOT NULL AND thread=? AND identity_id=?", key)
        elif action == "label":
            s.run("INSERT OR IGNORE INTO thread_labels VALUES (?,?,?)", (*key, label))
        elif action == "unlabel":
            s.run("DELETE FROM thread_labels WHERE thread=? AND identity_id=? AND label_id=?", (*key, label))
        else:
            raise Problem("That action doesn't exist.")
    return {}


# ---- labels ----

def labels(s):
    return s.all("SELECT * FROM labels ORDER BY name")


def save_label(s, name, id=None):
    name = clean_name(name)[:50]
    clash = s.one("SELECT id FROM labels WHERE name=?", (name,))
    if clash and clash["id"] != id:
        raise Problem(f"There is already a label called {name}.")
    if id:
        s.run("UPDATE labels SET name=? WHERE id=?", (name, id))
        return {"id": id}
    return {"id": s.run("INSERT INTO labels (name) VALUES (?)", (name,)).lastrowid}


def delete_label(s, id):
    s.run("DELETE FROM labels WHERE id=?", (id,))
    return {}


# ---- writing ----

def _attach(s, message_id, items):
    for a in items:
        s.run("INSERT INTO attachments (message_id,name,mime,size,blob) VALUES (?,?,?,?,?)",
              (message_id, a["name"], a["mime"], a["size"], a["blob"]))


def _collect(s, attachments):
    """Turn what the compose window lists into real files. Sizes come from disk, not from the browser."""
    items = []
    for a in attachments or []:
        if a.get("file"):
            row = s.one("SELECT name,mime,blob FROM files WHERE id=? AND is_folder=0", (a["file"],))
        elif a.get("attachment"):
            row = s.one("SELECT name,mime,blob FROM attachments WHERE id=?", (a["attachment"],))
        else:
            row = {"name": clean_name(a.get("name")), "mime": str(a.get("mime") or "")[:100], "blob": a.get("blob")}
        if not row:
            raise Problem("An attachment is no longer available. Remove it and add it again.")
        row["size"] = s.blob_path(row["blob"]).stat().st_size
        items.append(row)
    if sum(i["size"] for i in items) > MAX_ATTACHMENTS:
        raise Problem("Attachments can be 25 MB in total.")
    return items


def _write(s, identity, thread, to, cc, bcc, subject, body, draft, place, waiting=""):
    me = s.one("SELECT * FROM identities WHERE id=?", (identity,))
    if not me:
        raise Problem("Choose which business email to send from.")
    if draft:
        s.run("DELETE FROM messages WHERE id=? AND place='drafts'", (draft,))
    cur = s.run("""INSERT INTO messages (thread,identity_id,from_addr,from_name,to_addrs,cc,bcc,subject,body,date,
                   place,read,waiting) VALUES (?,?,?,?,?,?,?,?,?,?,?,1,?)""",
                (thread or uuid.uuid4().hex, identity, me["address"], me["name"], to, cc, bcc,
                 " ".join(str(subject).split())[:500], str(body), time.time(), place, waiting))
    return cur.lastrowid, me


def save_draft(s, identity, to="", cc="", bcc="", subject="", body="", thread=None, draft=None, attachments=None):
    items = _collect(s, attachments)
    id, _ = _write(s, identity, thread, to, cc, bcc, subject, body, draft, "drafts")
    _attach(s, id, items)
    return {"id": id}


def send(s, identity, to="", cc="", bcc="", subject="", body="", thread=None, draft=None, attachments=None):
    to, cc, bcc = parse_addresses(to), parse_addresses(cc), parse_addresses(bcc)
    everyone = list(dict.fromkeys(a.lower() for a in to + cc + bcc))
    if not everyone:
        raise Problem("Add at least one person to send to.")
    items = _collect(s, attachments)
    local = {i["address"].lower(): i["id"] for i in identities(s)}
    waiting = [a for a in everyone if a not in local]
    id, me = _write(s, identity, thread, ", ".join(to), ", ".join(cc), ", ".join(bcc), subject, body, draft,
                    "sent", ", ".join(waiting))
    _attach(s, id, items)
    sent = s.one("SELECT * FROM messages WHERE id=?", (id,))
    for address in everyone:
        if address in local:
            # The delivered copy never mentions Bcc.
            cur = s.run("""INSERT INTO messages (thread,identity_id,from_addr,from_name,to_addrs,cc,subject,body,date,
                           place) VALUES (?,?,?,?,?,?,?,?,?,'inbox')""",
                        (sent["thread"], local[address], me["address"], me["name"], sent["to_addrs"], sent["cc"],
                         sent["subject"], sent["body"], sent["date"]))
            _attach(s, cur.lastrowid, items)
    return {"id": id, "waiting": waiting, "delivered": len(everyone) - len(waiting)}


def draft(s, id):
    row = s.one("SELECT * FROM messages WHERE id=? AND place='drafts'", (id,))
    if not row:
        raise Problem("That draft is no longer here.")
    row["attachments"] = s.all("SELECT id,name,mime,size FROM attachments WHERE message_id=?", (id,))
    return row


def discard_draft(s, id):
    s.run("DELETE FROM messages WHERE id=? AND place='drafts'", (id,))
    return {}
