import http.client
import io
import json
import tempfile
import threading
import unittest

from localmail import drive, mail
from localmail.server import App
from localmail.store import Problem, Store


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Store(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.s.close)

    def person(self, address):
        return mail.save_identity(self.s, address, address.split("@")[0].title())["id"]

    def blob(self, data=b"hello"):
        return self.s.save_blob(io.BytesIO(data), len(data), 10 ** 6)


class MailTests(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.person("jobs@one.ca"), self.person("hello@two.ca")

    def inbox(self, who, view="inbox", **k):
        return mail.threads(self.s, view, identity=who, **k)["rows"]

    def test_delivery_reply_and_unread(self):
        mail.send(self.s, self.a, to="Two <HELLO@two.ca>", subject="Hi", body="First")
        [row] = self.inbox(self.b)
        self.assertTrue(row["unread"])
        mail.thread(self.s, row["thread"], self.b)
        self.assertFalse(self.inbox(self.b)[0]["unread"])
        mail.send(self.s, self.b, to="jobs@one.ca", subject="Re: Hi", body="Back", thread=row["thread"])
        self.assertEqual(self.inbox(self.a)[0]["count"], 2)

    def test_bcc_is_hidden_from_everyone_who_receives_it(self):
        mail.send(self.s, self.a, to="hello@two.ca", bcc="secret@out.ca", subject="x")
        got = mail.thread(self.s, self.inbox(self.b)[0]["thread"], self.b)["messages"][0]
        self.assertNotIn("secret", json.dumps(got))

    def test_outside_mail_waits_and_is_never_called_sent(self):
        r = mail.send(self.s, self.a, to="hello@two.ca, boss@out.ca", subject="x")
        self.assertEqual((r["waiting"], r["delivered"]), (["boss@out.ca"], 1))
        self.assertEqual(len(self.inbox(self.a, "outbox")), 1)

    def test_bad_address_sends_nothing(self):
        for bad in ("", "nope", "hello@two.ca, x@", "a@b.ca\r\nBcc: z@z.ca x"):
            with self.assertRaises(Problem):
                mail.send(self.s, self.a, to=bad)
        self.assertEqual(self.inbox(self.a, "sent"), [])

    def test_archive_spam_trash_restore_delete(self):
        mail.send(self.s, self.a, to="hello@two.ca", subject="x")
        t = [[self.inbox(self.b)[0]["thread"], self.b]]
        for action, view in (("archive", "all"), ("spam", "spam"), ("inbox", "inbox"), ("trash", "trash")):
            mail.act(self.s, action, t)
            self.assertEqual(len(self.inbox(self.b, view)), 1, action)
        mail.act(self.s, "restore", t)
        mail.act(self.s, "delete", t)  # only works on things in the bin
        self.assertEqual(len(self.inbox(self.b)), 1)
        mail.act(self.s, "trash", t)
        mail.act(self.s, "delete", t)
        self.assertEqual(self.inbox(self.b, "trash"), [])
        self.assertEqual(len(self.inbox(self.a, "sent")), 1)  # the sender keeps their copy

    def test_search_and_labels(self):
        mail.send(self.s, self.a, to="hello@two.ca", subject="100% off", body="blue whale")
        mail.send(self.s, self.a, to="hello@two.ca", subject="1000 off", body="red")
        for q, n in (("100%", 1), ("from:jobs off", 2), ('"blue whale"', 1), ("is:unread subject:1000", 1), ("has:attachment", 0)):
            self.assertEqual(len(self.inbox(self.b, "all", q=q)), n, q)
        label = mail.save_label(self.s, "Work")["id"]
        mail.act(self.s, "label", [[self.inbox(self.b)[0]["thread"], self.b]], label)
        self.assertEqual(len(self.inbox(self.b, label=label)), 1)

    def test_draft_keeps_attachments_until_sent(self):
        d = mail.save_draft(self.s, self.a, to="hello@two.ca", attachments=[{"name": "cv.txt", "blob": self.blob()}])["id"]
        att = mail.draft(self.s, d)["attachments"][0]["id"]
        d = mail.save_draft(self.s, self.a, to="hello@two.ca", draft=d, attachments=[{"attachment": att}])["id"]
        att = mail.draft(self.s, d)["attachments"][0]["id"]
        mail.send(self.s, self.a, to="hello@two.ca", draft=d, attachments=[{"attachment": att}])
        self.assertEqual(self.inbox(self.a, "drafts"), [])
        self.assertTrue(self.inbox(self.b)[0]["files"])

    def test_delete_identity_needs_the_address(self):
        with self.assertRaises(Problem):
            mail.delete_identity(self.s, self.a, "yes")
        mail.delete_identity(self.s, self.a, "jobs@one.ca")
        self.assertEqual(len(mail.identities(self.s)), 1)


class DriveTests(Base):
    def names(self, **k):
        return [r["name"] for r in drive.listing(self.s, **k)["rows"]]

    def test_same_names_and_moving(self):
        blob = self.blob()
        drive.add_file(self.s, "a.txt", blob)
        two = drive.add_file(self.s, "A.txt", blob)["id"]
        self.assertEqual(self.names(), ["A (1).txt", "a.txt"])
        x = drive.new_folder(self.s, "X")["id"]
        y = drive.new_folder(self.s, "Y", x)["id"]
        with self.assertRaises(Problem):
            drive.move(self.s, x, y)
        drive.move(self.s, two, y)
        self.assertEqual(self.names(folder=y), ["A (1).txt"])

    def test_bin_hides_contents_and_restores(self):
        x = drive.new_folder(self.s, "X")["id"]
        f = drive.add_file(self.s, "in.txt", self.blob(), x)["id"]
        with self.assertRaises(Problem):
            drive.delete(self.s, f)
        drive.trash(self.s, f)
        drive.trash(self.s, x)
        self.assertEqual(self.names(q="in"), [])
        drive.restore(self.s, f)
        self.assertEqual(self.names(), ["in.txt"])

    def test_sweep_keeps_files_in_use(self):
        kept, lost = self.blob(b"kept"), self.blob(b"lost")
        drive.add_file(self.s, "k", kept)
        self.s.sweep(min_age=-1)
        self.s.blob_path(kept)
        with self.assertRaises(Problem):
            self.s.blob_path(lost)
        with self.assertRaises(Problem):
            self.s.blob_path("../localmail.db")


class ServerTests(Base):
    def setUp(self):
        super().setUp()
        self.app = App(self.s, 0)
        thread = threading.Thread(target=self.app.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.app.server_close)
        self.addCleanup(self.app.shutdown)
        self.cookie = ""

    def call(self, path, body=None, method="POST", **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.app.server_port)
        data = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
        c.request(method, path, data if method == "POST" else None,
                  {"X-Local-Mail": "1", "Cookie": self.cookie, **{k.replace("_", "-"): v for k, v in headers.items()}})
        r = c.getresponse()
        out = r.status, r.read(), r.headers
        c.close()
        return out

    def test_nothing_opens_without_the_password(self):
        self.assertEqual(self.call("/api/overview")[0], 401)
        self.assertEqual(self.call("/api/setup", {"password": "short"})[0], 400)
        status, _, headers = self.call("/api/setup", {"password": "long enough pw"})
        self.assertEqual(status, 200)
        self.assertEqual(self.call("/api/setup", {"password": "another password"})[0], 400)
        self.assertEqual(self.call("/api/login", {"password": "wrong password"})[0], 400)
        self.assertEqual(self.call("/file/1", method="GET")[0], 401)
        self.assertEqual(self.call("/upload?name=x", b"x")[0], 401)
        self.cookie = headers["Set-Cookie"].split(";")[0]
        self.assertEqual(self.call("/api/overview")[0], 200)
        self.call("/api/logout")
        self.assertEqual(self.call("/api/overview")[0], 401)

    def test_other_websites_are_refused(self):
        self.assertEqual(self.call("/api/status", Host="evil.example")[0], 403)
        self.assertEqual(self.call("/api/status", Origin="http://evil.example")[0], 403)
        self.assertEqual(self.call("/api/status", X_Local_Mail="0")[0], 403)

    def test_web_pages_in_drive_never_open_in_the_app(self):
        self.cookie = self.call("/api/setup", {"password": "long enough pw"})[2]["Set-Cookie"].split(";")[0]
        id = json.loads(self.call("/upload?to=drive&name=x.html", b"<script>1</script>")[1])["id"]
        status, body, headers = self.call(f"/file/{id}?inline=1", method="GET")
        self.assertEqual((status, body), (200, b"<script>1</script>"))
        self.assertEqual(headers["Content-Type"], "application/octet-stream")
        self.assertTrue(headers["Content-Disposition"].startswith("attachment"))


if __name__ == "__main__":
    unittest.main()
