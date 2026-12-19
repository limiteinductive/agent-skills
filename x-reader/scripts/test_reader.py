import json
import unittest
from unittest.mock import patch
import reader


class TestReader(unittest.TestCase):
    def test_feed_is_blind_paired_balanced(self):
        drafts = {"a": ["control", "hidden"], "b": ["variant", "secret"]}
        panel = dict(readers=["one", "two", "three"], feeds=[["rival", "other"]])
        trials = list(reader.design(panel, drafts, 0, "feed"))
        slots = []
        for trial, mirror in zip(trials[::2], trials[1::2]):
            d, profile, text = trial
            e, peer, other = mirror
            self.assertEqual(profile, peer)
            self.assertEqual(d["slot"], e["slot"])
            self.assertEqual(
                text.replace("control", "variant"), other.replace("control", "variant")
            )
            slots.append(d["slot"])
            for s in (text, other):
                self.assertNotRegex(s, "hidden|secret")
                self.assertEqual(s.count("control") + s.count("variant"), 1)
        self.assertEqual(sorted(slots), [1, 2, 3])

    def test_future_and_stop(self):
        records = []

        def ask(history):
            records.append(json.dumps(history))
            return ("next one" if len(records) == 1 else "skip"), {}, "stop"

        rows = list(reader.exchange(ask, {}, ["visible", "later", "withheld"], None, 3))
        self.assertEqual(len(records), 2)
        self.assertNotIn("later", records[0])
        self.assertIn("later", records[1])
        self.assertNotIn("withheld", str(records))
        self.assertEqual([r["advance"] for r in rows], [True, False])

    def test_feed_and_truncation_dont_continue(self):
        for feed, result in [
            ("any?", "stop"),
            (None, "length"),
            (None, "content_filter"),
        ]:
            rows = list(
                reader.exchange(
                    lambda _: ("keep going", {}, result),
                    {},
                    ["start", "later"],
                    feed,
                    2,
                )
            )
            self.assertEqual(len(rows), 1)
            self.assertFalse(rows[0]["advance"])

    def test_requests(self):
        for x in [
            "yessir keep em coming.",
            "Skeptical but next tweet",
            "I'd love some more results",
            "Next one please",
            "sure",
        ]:
            self.assertTrue(reader.explicit_yes(x), x)
        for x in [
            "leave it there",
            "cool test",
            "next one? no thanks",
            "skip",
            "I don't want the next one",
            "Want both",
            "",
        ]:
            self.assertFalse(reader.explicit_yes(x), x)

    def test_turn(self):
        client = reader.Persimmon("fixture")
        body = dict(
            content="next",
            usage=dict(prompt_tokens=100, completion_tokens=10),
            finish_reason="stop",
        )
        with patch.object(client, "call", return_value=body) as request:
            self.assertEqual(client.turn("conversations/example", [])[0], "next")
            self.assertEqual(request.call_args.args[2]["tier"], "standard")
            self.assertEqual(client.microdollars, 360)
            self.assertNotIn("fixture", str(request.call_args))
