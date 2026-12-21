"""Card attachments are inert, approved content separate from recall evidence."""
import contextlib
import io
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import study


class CardMetadata(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.store = self.home / "events.jsonl"
        self.now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for guard in (patch.dict(os.environ, HOME=tmp.name, STUDY_MODE_HOME=tmp.name),
                      patch.object(study, "utc_now", side_effect=lambda: self.now)):
            guard.start()
            self.addCleanup(guard.stop)
        self.enroll = ["enroll", "--topic", "Math", "--title", "Chain rule", "--eid", "start",
                       "--understanding", "Multiply slopes.", "--recall", "How?", "--level", "3"]

    def cli(self, *args, code=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = study.main(["--json", "--store", str(self.store), *args])
        self.assertEqual(rc, code, out.getvalue())
        return json.loads(out.getvalue(), parse_constant=self.fail)

    def create(self, *args):
        result = self.cli(*self.enroll, "--confirmed", *args)
        self.assertNotIn("metadata", result["concept"])
        return result["concept"]["id"]

    def test_inert_file_and_inline_round_trip_and_visibility(self):
        marker = self.home / "never"
        url = "https://example.invalid/secret-answer"
        obj = {"extra": {"numbers": [1, None, False, 0.25]}, "resources": [
            {"type": "link", "author": "learner", "url": url, "side": "front"},
            {"type": "html", "author": "tutor", "html": "<script>alert('π')</script>"},
            {"type": "illustration", "author": "tutor", "svg": "<svg><circle/></svg>"},
            {"type": "file", "author": "learner", "path": str(marker)},
            {"type": "code", "author": "tutor", "code": f"open({str(marker)!r}, 'w')"},
            {"type": "custom", "author": "learner", "data": {"grade": "easy"}}]}
        src = self.home / "card.json"
        src.write_text(json.dumps(obj), encoding="utf-8")
        with patch("socket.socket.connect", side_effect=AssertionError):
            cid = self.create("--metadata-json", "@" + str(src))
            src.unlink()
            for resource in obj["resources"]:
                resource.setdefault("side", "back")
            retry = self.cli(*self.enroll, "--confirmed", "--metadata-json", json.dumps(obj))
            self.assertTrue(retry["deduplicated"])
            detail = self.cli("find", cid)["concept"]
            self.assertEqual(detail["metadata"], obj)
            self.assertEqual(detail["review_count"], 0)
            self.assertEqual(study.parse_ts(detail["due_at"]), self.now + timedelta(days=1))
            self.now += timedelta(days=2)
            before = self.store.read_bytes()
            brief = self.cli("status", "--brief")
            self.assertEqual(brief["next"]["front_resources"], 1)
            self.assertNotIn(url, json.dumps(brief))
            front = self.cli("find", cid, "--front")
            self.assertEqual(front["resources"], obj["resources"][:1])
            for payload in (front, brief):
                for private in ("<script>", "Multiply slopes", "custom", "learner_note"):
                    self.assertNotIn(private, json.dumps(payload))
            self.cli("find", detail["slug"], "--front", code=3)
            self.cli("find", cid, "--front", "--topic", "Other", code=3)
            self.assertEqual(before, self.store.read_bytes())
            for args in [("find",), ("find", detail["slug"]), ("find", "Chain rule"),
                         ("find", "secret-answer"), ("find", cid.upper()), ("status",),
                         ("status", "--topic", "Math"), ("topic",), ("lookup", "--topic", "Math")]:
                output = json.dumps(self.cli(*args))
                self.assertNotIn("metadata", output)
                self.assertNotIn(url, output)
            self.assertFalse(marker.exists())

    def test_replacement_retry_and_replay_preserve_schedule(self):
        cid = self.create("--metadata-json", '{"old":true}')
        self.now += timedelta(days=2)
        self.cli("review", "--id", cid, "--grade", "good", "--depth", "recall", "--evidence", "ok")
        self.now += timedelta(hours=1)
        before = self.cli("find", cid)["concept"]
        edit = ["learn", "--id", cid, "--confirmed", "--eid", "edit",
                "--revision", before["metadata_revision"], "--metadata-json"]
        self.assertFalse(self.cli(*edit, '{"new":1}')["deduplicated"])
        self.assertTrue(self.cli(*edit, '{"new": 1}')["deduplicated"])
        self.assertEqual(self.cli(*edit, '{}', code=3)["error"]["code"], "EID_CONFLICT")
        self.cli("learn", "--id", cid, "--alias", "slopes")
        after = self.cli("find", cid)["concept"]
        self.assertEqual(after["metadata"], {"new": 1})
        for key in before.keys() - {"history", "metadata", "metadata_revision", "aliases"}:
            self.assertEqual(before[key], after[key], key)
        retract = ["retract", "--reason", "test", "--yes", "--event-id"]
        undo = self.cli(*retract, "edit")
        self.assertEqual(self.cli("find", cid)["concept"]["metadata"], {"old": True})
        self.cli(*edit, '{"new":1}', code=3)
        self.cli(*retract, undo["eid"])
        self.assertEqual(self.cli("find", cid)["concept"]["metadata"], {"new": 1})
        self.cli("learn", "--id", cid, "--confirmed", "--revision", after["metadata_revision"], "--metadata-json", "{}")
        self.assertEqual(self.cli("find", cid)["concept"]["metadata"], {})

    def test_other_session_cannot_replace_newer_card_back(self):
        cid = self.create()
        old = self.cli("find", cid)["concept"]
        edit = ["learn", "--id", cid, "--confirmed", "--metadata-json"]
        first = [*edit, '{"source":"book"}', "--revision", old["metadata_revision"], "--eid", "first"]
        self.cli(*first)
        rev = self.cli("find", cid)["concept"]["metadata_revision"]
        self.assertNotEqual(rev, old["metadata_revision"])
        before = self.store.read_bytes()
        for flags in ([], ["--revision", old["metadata_revision"]]):
            error = self.cli(*edit, '{"second":2}', "--eid", "other", *flags, code=3)["error"]
            self.assertEqual(error["code"], "REVISION_CONFLICT")
            self.assertIn(cid, error["hint"])
        self.assertEqual(before, self.store.read_bytes())
        self.cli(*edit, '{"source":"book","second":2}', "--revision", rev, "--eid", "other")
        self.assertTrue(self.cli(*first)["deduplicated"])
        self.assertEqual(self.cli("find", cid)["concept"]["metadata"], {"source":"book", "second":2})

    def test_append_one_resource_preserves_unknown_fields_and_later_edits(self):
        cid = self.create("--metadata-json", '{"private":{"field":[1,2,3]}}')
        before = self.cli("find", cid)["concept"]
        link = {"author":"learner", "type":"link", "url":"https://example.org"}
        add = ["learn", "--id", cid, "--add-resource", json.dumps(link)]
        self.cli(*add, "--eid", "one", code=2)
        self.cli(*add, "--confirmed", code=2)
        self.cli(*add, "--confirmed", "--eid", "one", "--metadata-json", "{}", code=2)
        self.cli(*add, "--confirmed", "--eid", "one")
        self.assertEqual(self.cli(*add, "--confirmed", "--eid", "two", code=3)["error"]["code"],
                         "RESOURCE_EXISTS")
        code = {"type":"code", "author":"tutor", "code":"print(1)", "side":"back"}
        self.cli(*add, "--confirmed", "--eid", "two", "--add-resource", json.dumps(code))
        self.assertTrue(self.cli(*add, "--confirmed", "--eid", "one")["deduplicated"])
        after = self.cli("find", cid)["concept"]
        self.assertEqual(after["metadata"], {"private":{"field":[1,2,3]}, "resources":[dict(link, side="back"), code]})
        for key in ("due_at", "review_count", "learner_note", "band"):
            self.assertEqual(before[key], after[key])
        self.cli("retract", "--event-id", "one", "--reason", "remove link", "--yes")
        self.assertEqual(self.cli("find", cid)["concept"]["metadata"]["resources"], [code])

    def test_resource_limit_is_checked_before_write(self):
        cid = self.create("--metadata-json", json.dumps({"large":"x"*65000}))
        initial = self.store.read_bytes()
        for item in ({"type":"link", "author":"tutor"}, {"type":"code", "author":"tutor", "code":"x"*1000}):
            self.cli("learn", "--id", cid, "--confirmed", "--eid", "fail", "--add-resource",
                     json.dumps(item), code=2)
        self.assertEqual(self.store.read_bytes(), initial)

    def test_metadata_only_does_not_reorder_untested_topics(self):
        ids = []
        for topic in ("A", "B"):
            result = self.cli("learn", "--legacy-create", "--topic", topic, "--title", "Example")
            ids.append(result["concept"]["id"])
            self.now += timedelta(minutes=5)
        before = self.cli("status")
        self.assertEqual([c["id"] for c in before["untested"]], ids[::-1])
        args = ["learn", "--id", ids[0], "--confirmed", "--metadata-json", '{"note":1}']
        self.cli(*args)
        self.assertTrue(self.cli(*args)["deduplicated"])
        self.assertEqual(self.cli("status"), before)

    def test_approval_and_invalid_inputs_never_append(self):
        self.cli(*self.enroll, "--metadata-json", "{}", code=2)
        self.cli("learn", "--legacy-create", "--topic", "X", "--title", "Y",
                 "--confirmed", "--metadata-json", "{}", code=2)
        self.assertFalse(self.store.exists())
        cid = self.create()
        initial = self.store.read_bytes()
        edit = ["learn", "--id", cid, "--metadata-json"]
        self.assertEqual(self.cli(*edit, "{}", code=2)["error"]["code"], "CONFIRMATION_REQUIRED")
        source = self.home / "bad"
        for data in (b'{"x":"\xff"}', b'{}' + b' ' * 65536):
            source.write_bytes(data)
            self.cli(*edit, "@" + str(source), "--confirmed", code=2)
        bad = ["@", "@" + str(self.home / "absent"), "{", "[]", "null", '{"resources":{}}',
               '{"a":0,"a":2}', '{"x":NaN}', '{"x":Infinity}', '{"x":1e999}', r'{"x":"\ud800"}',
               '{"x":' + '[' * 1500 + ']' * 1500 + '}', json.dumps({"x": "π" * 33000}, ensure_ascii=False)]
        bad.extend(json.dumps({"resources": [item]}) for item in [
            None, {}, {"type": "code", "code": "x"}, {"type": "html", "author": "other"},
            {"type": "link", "author": "learner", "url": 1},
            {"type": "file", "author": "tutor", "path": " "},
            {"type": "custom", "author": "tutor", "side": "both"}])
        for source in bad:
            self.assertEqual(self.cli(*edit, source, "--confirmed", code=2)["error"]["code"], "INVALID_ARG")
        self.assertEqual(initial, self.store.read_bytes())


if __name__ == "__main__":
    unittest.main()
