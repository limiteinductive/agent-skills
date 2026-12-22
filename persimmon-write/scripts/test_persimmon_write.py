"""Thorough unittest suite for persimmon_write.py (stdlib only).

Run with:
    python3 -m unittest discover -s /Users/trom/agent-skills/persimmon-write/scripts -v
"""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import persimmon_write as pw  # noqa: E402

SCRIPT = Path(__file__).with_name("persimmon_write.py")


def sample_beats_spec():
    return {
        "title": "Why DistractionBench Broke",
        "deck": "Models pass needle-in-a-haystack until the haystack argues back.",
        "author": "Benji",
        "voice": "Dry, direct researcher who writes short concrete paragraphs.",
        "beats": [
            {
                "heading": "The quiet failure",
                "widget_before": "<!-- widget:fig1 -->",
                "facts": [
                    "Accuracy dropped from 94% to 31% once we added 1,200 tokens of plausible distractors.",
                    "Latency stayed flat at 18ms per step.",
                ],
                "length": "1 short paragraph (50-80 words)",
                "direction": "Start with the drop right away.",
                "widget_after": "<!-- widget:fig2 -->",
            },
            {
                "heading": "## What happened inside",
                "facts": [
                    "Attention mass shifted onto the fake caveat sentence in 7 out of 10 traces.",
                    "SECRET_BEAT_TWO_MARKER should stay hidden until beat 2.",
                ],
                "direction": "Name the mechanism plainly.",
            },
            {
                "facts": [
                    "FINAL_SPOILER_MARKER: Fixing the prompt template recovered only 4 points.",
                ],
            },
        ],
    }


class FakeClientFactory:
    """Mock PersimmonClient recording every generate() call."""

    def __init__(self, responses, on_call=None):
        self.responses = list(responses)
        self.calls = []
        self.keys_seen = []
        self.on_call = on_call

    def __call__(self, key):
        self.keys_seen.append(key)
        factory = self

        class _Client:
            def generate(self, setup_payload, tier, speaker, max_tokens, turns):
                factory.calls.append(
                    {
                        "setup": setup_payload,
                        "tier": tier,
                        "speaker": speaker,
                        "max_tokens": max_tokens,
                        "turns": turns,
                    }
                )
                if factory.on_call is not None:
                    factory.on_call(len(factory.calls))
                if not factory.responses:
                    raise AssertionError("No fake responses left")
                nxt = factory.responses.pop(0)
                if isinstance(nxt, Exception):
                    raise nxt
                return nxt

        return _Client()


class PersimmonWriteTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.db_dir = self.root / "sessions"
        self.db_dir.mkdir()
        self.prof_dir = self.root / "profile"
        self.orig_dir = os.environ.get("PERSIMMON_WRITE_DIR")
        self.orig_home = os.environ.get("PERSIMMON_WRITE_HOME")
        self.orig_key = os.environ.get("USER_MODEL_API_KEY")
        os.environ["PERSIMMON_WRITE_DIR"] = str(self.db_dir)
        os.environ["PERSIMMON_WRITE_HOME"] = str(self.prof_dir)
        os.environ["USER_MODEL_API_KEY"] = "test-secret-key-xyz"
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        if self.orig_dir is None:
            os.environ.pop("PERSIMMON_WRITE_DIR", None)
        else:
            os.environ["PERSIMMON_WRITE_DIR"] = self.orig_dir
        if self.orig_home is None:
            os.environ.pop("PERSIMMON_WRITE_HOME", None)
        else:
            os.environ["PERSIMMON_WRITE_HOME"] = self.orig_home
        if self.orig_key is None:
            os.environ.pop("USER_MODEL_API_KEY", None)
        else:
            os.environ["USER_MODEL_API_KEY"] = self.orig_key

    def write_beats(self, spec=None, name="beats.json"):
        p = self.root / name
        p.write_text(json.dumps(spec or sample_beats_spec()), encoding="utf-8")
        return p

    def invoke(self, argv, client_factory=pw.PersimmonClient):
        args = pw.build_parser().parse_args(argv)
        return pw.run(args, client_factory=client_factory)

    def test_strict_blinding_start_show_status_read(self):
        beats_file = self.write_beats()
        started = self.invoke(["start", str(beats_file)])
        self.assertEqual(set(started.keys()), {"session", "total_beats", "context", "profile_used", "action"})
        self.assertEqual(started["total_beats"], 3)
        self.assertEqual(started["action"], "show")
        self.assertNotIn("SECRET_BEAT_TWO_MARKER", json.dumps(started))
        self.assertNotIn("FINAL_SPOILER_MARKER", json.dumps(started))
        self.assertNotIn("94%", json.dumps(started))

        sid = started["session"]
        shown = self.invoke(["show", sid])
        self.assertEqual(shown["phase"], "draft")
        self.assertEqual(shown["beat_index"], 1)
        self.assertEqual(shown["total_beats"], 3)
        self.assertIn("94%", json.dumps(shown["current_beat"]))
        self.assertNotIn("SECRET_BEAT_TWO_MARKER", json.dumps(shown))
        self.assertNotIn("FINAL_SPOILER_MARKER", json.dumps(shown))

        st = self.invoke(["status", sid])
        self.assertNotIn("94%", json.dumps(st))
        self.assertNotIn("SECRET_BEAT_TWO_MARKER", json.dumps(st))
        self.assertNotIn("FINAL_SPOILER_MARKER", json.dumps(st))

        factory = FakeClientFactory(
            [
                {
                    "content": "Accuracy fell from 94% to 31% across 1200 distractor tokens, while step latency stayed at 18ms.",
                    "usage": {"prompt_tokens": 120, "completion_tokens": 25},
                    "finish_reason": "stop",
                }
            ]
        )
        drafted = self.invoke(["draft", sid, "--n", "1"], client_factory=factory)
        self.assertTrue(drafted["candidates"][0]["checks"]["clean"])
        self.assertFalse(drafted["candidates"][0]["truncated"])
        reread = self.invoke(["read", sid])
        self.assertNotIn("current_beat", reread)
        self.assertNotIn("SECRET_BEAT_TWO_MARKER", json.dumps(reread))
        self.assertNotIn("FINAL_SPOILER_MARKER", json.dumps(reread))
        self.assertTrue(reread["checks"]["clean"])
        self.assertEqual(len(reread["ticket"]), 12)

    def test_full_loop_export_and_clean(self):
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]
        factory = FakeClientFactory(
            [
                {
                    "content": "Accuracy dropped from 94% to 31% after 1,200 distractor tokens, with latency still at 18ms.",
                    "usage": {"prompt_tokens": 200, "completion_tokens": 30},
                    "finish_reason": "stop",
                },
                {
                    "content": "In 7 out of 10 traces, attention latched onto the fake caveat instead of the answer.",
                    "usage": {"prompt_tokens": 320, "completion_tokens": 28},
                    "finish_reason": "stop",
                },
                {
                    "content": "Changing the prompt template only recovered 4 points.",
                    "usage": {"prompt_tokens": 410, "completion_tokens": 18},
                    "finish_reason": "stop",
                },
            ]
        )

        # Beat 1
        d1 = self.invoke(["draft", sid, "--n", "1", "--tier", "ultra"], client_factory=factory)
        self.assertEqual(d1["phase"], "read")
        r1 = self.invoke(["read", sid])
        self.assertTrue(r1["checks"]["clean"])
        n1 = self.invoke(["next", sid, r1["ticket"]])
        self.assertEqual(n1["beat_index"], 2)
        self.assertIn("SECRET_BEAT_TWO_MARKER", json.dumps(n1["current_beat"]))
        self.assertNotIn("FINAL_SPOILER_MARKER", json.dumps(n1))

        # Beat 2
        self.invoke(["draft", sid, "--n", "1", "--tier", "standard"], client_factory=factory)
        r2 = self.invoke(["read", sid])
        n2 = self.invoke(["next", sid, r2["ticket"]])
        self.assertEqual(n2["beat_index"], 3)

        # Beat 3
        self.invoke(["draft", sid, "--n", "1", "--tier", "ultra"], client_factory=factory)
        r3 = self.invoke(["read", sid])
        with self.assertRaises(pw.Stop):
            self.invoke(["clean", sid])
        done = self.invoke(["next", sid, r3["ticket"]])
        self.assertEqual(done["phase"], "done")
        self.assertEqual(done["action"], "export")

        beat3_turns = factory.calls[2]["turns"]
        self.assertEqual(
            [t["name"] for t in beat3_turns],
            ["Editor", "Benji", "Editor", "Benji", "Editor"],
        )

        exported_raw = self.invoke(["export", sid])["_raw_markdown"]
        expected = (
            "# Why DistractionBench Broke\n\n"
            "Models pass needle-in-a-haystack until the haystack argues back.\n\n"
            "## The quiet failure\n\n"
            "<!-- widget:fig1 -->\n\n"
            "Accuracy dropped from 94% to 31% after 1,200 distractor tokens, with latency still at 18ms.\n\n"
            "<!-- widget:fig2 -->\n\n"
            "## What happened inside\n\n"
            "In 7 out of 10 traces, attention latched onto the fake caveat instead of the answer.\n\n"
            "Changing the prompt template only recovered 4 points.\n"
        )
        self.assertEqual(exported_raw, expected)

        out_md = self.root / "out" / "post.md"
        exp_file = self.invoke(["export", sid, "--out", str(out_md)])
        self.assertEqual(exp_file["accepted_turns"], 3)
        self.assertEqual(out_md.read_text(encoding="utf-8"), expected)

        self.assertAlmostEqual(done["usage"]["est_usd"], 0.005064, places=6)
        self.assertEqual(done["usage"]["calls"], 3)

        db_bytes = (self.db_dir / f"persimmon-write-{sid}.db").read_bytes()
        self.assertNotIn(b"test-secret-key-xyz", db_bytes)

        cleaned = self.invoke(["clean", sid])
        self.assertEqual(cleaned, {"removed": True})
        self.assertFalse((self.db_dir / f"persimmon-write-{sid}.db").exists())

    def test_multi_candidate_select_and_reroll_excludes_rejected_drafts(self):
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]
        factory = FakeClientFactory(
            [
                {
                    "content": "REJECTED_TAKE_ONE: Accuracy fell from 94% to 31%.",
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                    "finish_reason": "stop",
                },
                {
                    "content": "REJECTED_TAKE_TWO: Accuracy fell from 94% to 31%.",
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                    "finish_reason": "length",
                },
                {
                    "content": "ACCEPTED_REROLL: Accuracy fell from 94% to 31% over 1,200 tokens at 18ms latency.",
                    "usage": {"prompt_tokens": 110, "completion_tokens": 22},
                    "finish_reason": "stop",
                },
                {
                    "content": "In 7 of 10 traces, the model followed the fake caveat.",
                    "usage": {"prompt_tokens": 210, "completion_tokens": 18},
                    "finish_reason": "stop",
                },
            ]
        )

        d1 = self.invoke(["draft", sid, "--n", "2"], client_factory=factory)
        self.assertEqual(d1["phase"], "select")
        self.assertEqual(len(d1["candidates"]), 2)
        self.assertTrue(d1["candidates"][1]["truncated"])
        with self.assertRaises(pw.Stop):
            self.invoke(["read", sid])

        sel = self.invoke(["select", sid, "2"])
        self.assertEqual(sel["phase"], "read")
        # select is strictly restricted to phase == "select" (cannot re-select in read/decide)
        with self.assertRaises(pw.Stop):
            self.invoke(["select", sid, "1"])

        r1 = self.invoke(["read", sid])
        self.assertIn("REJECTED_TAKE_TWO", r1["pending"])

        d2 = self.invoke(
            ["draft", sid, "--n", "1", "--note", "Include the 18ms latency number and drop the label."],
            client_factory=factory,
        )
        self.assertEqual(d2["phase"], "read")
        with self.assertRaises(pw.Stop):
            self.invoke(["next", sid, r1["ticket"]])

        reroll_turns = factory.calls[2]["turns"]
        self.assertEqual(len(reroll_turns), 1)
        self.assertIn("Include the 18ms latency number", reroll_turns[0]["content"])
        self.assertNotIn("REJECTED_TAKE_ONE", json.dumps(reroll_turns))
        self.assertNotIn("REJECTED_TAKE_TWO", json.dumps(reroll_turns))

        r2 = self.invoke(["read", sid])
        self.invoke(["next", sid, r2["ticket"]])

        self.invoke(["draft", sid, "--n", "1"], client_factory=factory)
        beat2_turns = factory.calls[3]["turns"]
        serialized = json.dumps(beat2_turns)
        self.assertIn("ACCEPTED_REROLL", serialized)
        self.assertNotIn("REJECTED_TAKE_ONE", serialized)
        self.assertNotIn("REJECTED_TAKE_TWO", serialized)
        self.assertNotIn("Include the 18ms latency number", serialized)

    def test_more_stays_on_same_beat_without_duplicating_heading_or_widgets(self):
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]
        factory = FakeClientFactory(
            [
                {
                    "content": "First paragraph: accuracy fell from 94% to 31%.",
                    "usage": {"prompt_tokens": 100, "completion_tokens": 15},
                    "finish_reason": "stop",
                },
                {
                    "content": "Second paragraph: 1,200 distractor tokens did not change 18ms latency.",
                    "usage": {"prompt_tokens": 160, "completion_tokens": 18},
                    "finish_reason": "stop",
                },
            ]
        )

        self.invoke(["draft", sid, "--n", "1"], client_factory=factory)
        r1 = self.invoke(["read", sid])
        self.assertEqual(r1["draft"].count("## The quiet failure"), 1)
        self.assertEqual(r1["draft"].count("<!-- widget:fig1 -->"), 1)
        self.assertNotIn("<!-- widget:fig2 -->", r1["draft"])

        after_more = self.invoke(["more", sid, r1["ticket"]])
        self.assertEqual(after_more["beat_index"], 1)
        self.assertTrue(after_more["beat_header_emitted"])
        self.assertEqual(after_more["phase"], "draft")

        self.invoke(["draft", sid, "--n", "1"], client_factory=factory)
        self.assertIn("Continue the same beat", factory.calls[1]["turns"][-1]["content"])

        r2 = self.invoke(["read", sid])
        self.assertEqual(r2["draft"].count("## The quiet failure"), 1)
        self.assertEqual(r2["draft"].count("<!-- widget:fig1 -->"), 1)
        self.assertNotIn("<!-- widget:fig2 -->", r2["draft"])

        after_next = self.invoke(["next", sid, r2["ticket"]])
        self.assertEqual(after_next["beat_index"], 2)
        self.assertFalse(after_next["beat_header_emitted"])
        self.assertEqual(after_next["draft"].count("## The quiet failure"), 1)
        self.assertEqual(after_next["draft"].count("<!-- widget:fig1 -->"), 1)
        self.assertEqual(after_next["draft"].count("<!-- widget:fig2 -->"), 1)

    def test_patch_invalidates_ticket_and_blocks_select_clobber(self):
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]
        factory = FakeClientFactory(
            [
                {
                    "content": "Accuracy dropped from 94% to 31% \u2014 brutal.",
                    "usage": {"prompt_tokens": 100, "completion_tokens": 12},
                    "finish_reason": "stop",
                },
                {
                    "content": "Alt take: 94% to 31%.",
                    "usage": {"prompt_tokens": 100, "completion_tokens": 10},
                    "finish_reason": "stop",
                },
            ]
        )
        self.invoke(["draft", sid, "--n", "2"], client_factory=factory)
        self.invoke(["select", sid, "1"])
        r1 = self.invoke(["read", sid])
        self.assertEqual(len(r1["checks"]["em_dashes"]), 1)
        self.assertFalse(r1["checks"]["clean"])
        self.assertEqual(self.invoke(["read", sid])["ticket"], r1["ticket"])

        patched = self.invoke(["patch", sid, r1["ticket"], "Accuracy dropped from 94% to 31%."])
        self.assertEqual(patched["phase"], "read")

        # Attempting select after patch must fail rather than restore unpatched candidate!
        with self.assertRaises(pw.Stop):
            self.invoke(["select", sid, "1"])

        for cmd in (["next", sid, r1["ticket"]], ["more", sid, r1["ticket"]], ["patch", sid, r1["ticket"], "x"]):
            with self.assertRaises(pw.Stop):
                self.invoke(cmd)

        r2 = self.invoke(["read", sid])
        self.assertNotEqual(r2["ticket"], r1["ticket"])
        self.assertTrue(r2["checks"]["clean"])
        self.invoke(["next", sid, r2["ticket"]])

    def test_hygiene_checks_units_versions_exact_decimals_and_scales(self):
        grounded = [
            "Accuracy dropped from 94% to 31% with 10,000 tokens at 18ms using persimmon-v0.1 and GPT-6.1 on 1000001 rows.",
            "See https://example.com/report/9999 for details.",
        ]
        # Valid matches: 10k == 10,000, persimmon-v0.1, GPT-6.1, 18ms == 18 ms, grounded date/time
        ok_text = (
            "On 2026-12-20 at 05:15, persimmon-v0.1 and GPT-6.1 dropped from 94% to 31% "
            "over 10k tokens at 18 ms across 1000001 rows."
        )
        ok_checks = pw.check_hygiene(ok_text, grounded + ["Logged 2026-12-20 at 05:15."])
        self.assertEqual(ok_checks["ungrounded_numbers"], [])
        self.assertTrue(ok_checks["clean"])

        # Mismatches that MUST be caught:
        # - 18s != 18ms (unit mismatch), 18 s != 18 ms
        # - 1000002 != 1000001 (exact decimal, no float :g collision)
        # - bare 1 is NOT grounded by v0.1!
        # - v0.2 is NOT grounded by v0.1!
        # - invented dates/times, hyphen range upper bounds, negatives, min/h units, spaced en dash
        bad_text = "Bare 1 failed in 18s on 1000002 rows with v0.2."
        bad_checks = pw.check_hygiene(bad_text, grounded)
        self.assertEqual(bad_checks["ungrounded_numbers"], ["v0.2", "1", "18s", "1000002"])

        edge_text = "Shipped 2031-04-01 at 06:30 \u2013 between 5-90% and -37% in 20min or 8h (18 s)."
        edge_checks = pw.check_hygiene(edge_text, grounded)
        self.assertEqual(len(edge_checks["em_dashes"]), 1)
        for expected_tok in ("2031-04-01", "06:30", "5%", "90%", "-37%", "20min", "8h", "18 s"):
            self.assertIn(expected_tok, edge_checks["ungrounded_numbers"])

        # General slop, em-dash, and meta chatter check
        slop_text = (
            "Here's the draft: let's delve into a paradigm shift \u2014 "
            "accuracy fell from 94% to 31% and 73% crashed in 400ms. "
            "Let me know if you'd like me to tweak this!"
        )
        checks = pw.check_hygiene(slop_text, grounded)
        self.assertFalse(checks["clean"])
        self.assertGreaterEqual(len(checks["em_dashes"]), 1)
        self.assertGreaterEqual(len(checks["ai_isms"]), 1)
        self.assertGreaterEqual(len(checks["meta_chatter"]), 2)
        self.assertEqual(checks["ungrounded_numbers"], ["73%", "400ms"])

    def test_budget_guard_preserves_completed_candidates_and_blocks_new_calls(self):
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]
        factory = FakeClientFactory(
            [
                {
                    "content": "Take 1: 94% to 31%.",
                    "usage": {"prompt_tokens": 10000, "completion_tokens": 5000},
                    "finish_reason": "stop",
                },
                {
                    "content": "Take 2 should never run.",
                    "usage": {"prompt_tokens": 100, "completion_tokens": 10},
                    "finish_reason": "stop",
                },
            ]
        )
        # Call 1 runs ($0.20), Call 2 is blocked BEFORE API call, and Call 1's paid take is preserved!
        res = self.invoke(["draft", sid, "--n", "2", "--stop-usd", "0.15"], client_factory=factory)
        self.assertTrue(res["partial"])
        self.assertIn("Budget cap reached", res["stopped_reason"])
        self.assertEqual(len(res["candidates"]), 1)
        self.assertEqual(res["phase"], "read")
        self.assertEqual(len(factory.calls), 1)
        st = self.invoke(["status", sid])
        self.assertEqual(st["usage"]["calls"], 1)
        self.assertAlmostEqual(st["usage"]["est_usd"], 0.20, places=6)

        # Next draft call already at cap raises Stop immediately with 0 API calls
        with self.assertRaises(pw.Stop):
            self.invoke(["draft", sid, "--n", "1", "--stop-usd", "0.20"], client_factory=factory)
        self.assertEqual(len(factory.calls), 1)

    def test_concurrent_draft_lock_and_atomic_usage_protection(self):
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]

        # Simulate another process holding an active draft lock when draft is invoked
        nested_err = []

        def _during_call(_call_idx):
            try:
                self.invoke(["draft", sid, "--n", "1"], client_factory=FakeClientFactory([]))
            except pw.Stop as exc:
                nested_err.append(str(exc))
            try:
                self.invoke(["more", sid, "fake"], client_factory=FakeClientFactory([]))
            except pw.Stop as exc:
                nested_err.append(str(exc))

        factory = FakeClientFactory(
            [
                {
                    "content": "Clean take: 94% to 31% at 18ms.",
                    "usage": {"prompt_tokens": 100, "completion_tokens": 15},
                    "finish_reason": "stop",
                }
            ],
            on_call=_during_call,
        )
        res = self.invoke(["draft", sid, "--n", "1"], client_factory=factory)
        self.assertEqual(res["phase"], "read")
        self.assertEqual(len(nested_err), 2)
        self.assertIn("already in progress", nested_err[0])
        self.assertIn("currently in progress", nested_err[1])
        self.assertFalse(self.invoke(["status", sid])["draft_in_progress"])

    def test_dry_run_makes_zero_network_calls_and_needs_no_key(self):
        os.environ.pop("USER_MODEL_API_KEY", None)
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]
        factory = FakeClientFactory([])
        res = self.invoke(["draft", sid, "--dry-run", "--note", "Keep it punchy."], client_factory=factory)
        self.assertTrue(res["dry_run"])
        self.assertEqual(len(factory.calls), 0)
        self.assertEqual(res["setup"]["model"], "persimmon-v0.1")
        self.assertEqual(res["turn_request"]["speaker"], "Benji")
        self.assertIn("Keep it punchy.", res["turn_request"]["turns"][-1]["content"])
        self.assertNotIn("SECRET_BEAT_TWO_MARKER", json.dumps(res))
        self.assertEqual(self.invoke(["status", sid])["phase"], "draft")

    def test_persimmon_client_hides_server_body_and_reports_cleanup_warning(self):
        client = pw.PersimmonClient("super-secret-api-key-999")
        recorded = []

        class _Resp:
            def __init__(self, status, body):
                self.status = status
                self._body = body

            def read(self):
                return self._body

        class _ErrHTTPS:
            def __init__(self, host, timeout=90):
                self.last = None

            def request(self, method, path, body, headers):
                recorded.append((method, path))
                self.last = (method, path)

            def getresponse(self):
                method, path = self.last
                if method == "POST" and path == "/v1/conversations":
                    return _Resp(201, json.dumps({"id": "conv_abc123"}).encode())
                if method == "POST" and path == "/v1/conversations/conv_abc123/turns":
                    return _Resp(
                        500,
                        json.dumps(
                            {
                                "error": {
                                    "code": "server_error",
                                    "message": "PRIVATE_USER_EXCERPT super-secret-api-key-999",
                                }
                            }
                        ).encode(),
                    )
                if method == "DELETE":
                    return _Resp(503, b"archive unavailable")
                raise AssertionError(path)

            def close(self):
                pass

        with patch("http.client.HTTPSConnection", _ErrHTTPS):
            with self.assertRaises(pw.Stop) as ctx:
                client.generate({"model": "persimmon-v0.1"}, "ultra", "Benji", 260, [])
        # Neither key NOR private excerpt from server message leaks; structured code + HTTP status do appear
        self.assertNotIn("super-secret-api-key-999", str(ctx.exception))
        self.assertNotIn("PRIVATE_USER_EXCERPT", str(ctx.exception))
        self.assertIn("500", str(ctx.exception))
        self.assertIn("server_error", str(ctx.exception))
        self.assertEqual(
            recorded,
            [
                ("POST", "/v1/conversations"),
                ("POST", "/v1/conversations/conv_abc123/turns"),
                ("DELETE", "/v1/conversations/conv_abc123"),
            ],
        )

        # Now verify cleanup_warning is surfaced when DELETE fails after a successful turn
        class _CleanupWarnHTTPS:
            def __init__(self, host, timeout=90):
                self.last = None

            def request(self, method, path, body, headers):
                self.last = (method, path)

            def getresponse(self):
                method, path = self.last
                if method == "POST" and path == "/v1/conversations":
                    return _Resp(201, json.dumps({"id": "conv_ok"}).encode())
                if method == "POST" and path == "/v1/conversations/conv_ok/turns":
                    return _Resp(
                        200,
                        json.dumps(
                            {
                                "content": "Clean prose.",
                                "usage": {"prompt_tokens": 50, "completion_tokens": 5},
                                "finish_reason": "stop",
                            }
                        ).encode(),
                    )
                if method == "DELETE":
                    return _Resp(500, b"cleanup error")
                raise AssertionError(path)

            def close(self):
                pass

        with patch("http.client.HTTPSConnection", _CleanupWarnHTTPS):
            out = client.generate({"model": "persimmon-v0.1"}, "ultra", "Benji", 260, [])
        self.assertEqual(out["content"], "Clean prose.")
        self.assertIn("conv_ok", out["cleanup_warning"])

    def test_key_file_and_stdin_patch(self):
        os.environ.pop("USER_MODEL_API_KEY", None)
        key_file = self.root / "key.txt"
        key_file.write_text("file-secret-key\n", encoding="utf-8")
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]
        factory = FakeClientFactory(
            [
                {
                    "content": "Accuracy dropped from 94% to 31%.",
                    "usage": {"prompt_tokens": 80, "completion_tokens": 10},
                    "finish_reason": "stop",
                }
            ]
        )
        self.invoke(["draft", sid, "--n", "1", "--key-file", str(key_file)], client_factory=factory)
        self.assertEqual(factory.keys_seen, ["file-secret-key"])

        r1 = self.invoke(["read", sid])
        with patch.object(sys, "stdin", io.StringIO("Accuracy dropped from 94% to 31% across 1,200 tokens.\n")):
            patched = self.invoke(["patch", sid, r1["ticket"], "-"])
        self.assertEqual(patched["pending"], "Accuracy dropped from 94% to 31% across 1,200 tokens.")

        with self.assertRaises(pw.Stop):
            self.invoke(["draft", sid, "--key-file", str(self.root / "nope.txt")], client_factory=factory)

    def test_keyed_reroll_idempotency_conflict_replace_undo_and_no_profile(self):
        one_a = self.write_beats(
            {
                "author": "Benji",
                "context": "blog",
                "beats": [{"facts": ["Latency stayed flat at 18ms."], "original": "Old A sentence."}],
                "voicee": "typo key should be flagged",
            },
            name="one_a.json",
        )
        one_b = self.write_beats(
            {
                "author": "Benji",
                "context": "x",
                "original": "Old B tweet.",
                "beats": [{"facts": ["Hold rate hit 69.4%."], "directions": "typo beat key"}],
            },
            name="one_b.json",
        )

        # --no-profile does not persist snapshot and returns action=present_choices
        f_no = FakeClientFactory(
            [
                {"content": "No-prof take 1 at 18ms.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
                {"content": "No-prof take 2 at 18ms.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
                {"content": "No-prof take 3 at 18ms.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
            ]
        )
        rr_no = self.invoke(["reroll", str(one_a), "--no-profile"], client_factory=f_no)
        self.assertIsNone(rr_no["reroll_id"])
        self.assertEqual(rr_no["action"], "present_choices")
        self.assertEqual(rr_no["ignored_keys"], ["voicee"])
        self.assertFalse((self.prof_dir / "rerolls").exists())

        # Two consecutive rerolls A and B
        f_ab = FakeClientFactory(
            [
                {"content": "A1 at 18ms.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
                {"content": "A2 at 18ms.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
                {"content": "A3 at 18ms.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
                {"content": "B1 at 69.4%.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
                {"content": "B2 at 69.4%.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
                {"content": "B3 at 69.4%.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
            ]
        )
        rr_a = self.invoke(["reroll", str(one_a)], client_factory=f_ab)
        rr_b = self.invoke(["reroll", str(one_b)], client_factory=f_ab)
        self.assertEqual(rr_b["ignored_keys"], ["beats[0].directions"])

        # Ambiguous record without ID must fail when >1 unrecorded snapshots exist
        with self.assertRaises(pw.Stop):
            self.invoke(["record", "--pick", "1"])

        # Record A explicitly
        rec1 = self.invoke(["record", rr_a["reroll_id"], "--pick", "2"])
        self.assertTrue(rec1["recorded"])
        self.assertEqual(rec1["reroll_id"], rr_a["reroll_id"])
        self.assertEqual(rec1["chosen_preview"], "A2 at 18ms.")
        self.assertEqual(rec1["preference_count"], 1)

        # Identical retry is idempotent (no duplicate row!)
        rec1_retry = self.invoke(["record", rr_a["reroll_id"], "--pick", "2"])
        self.assertTrue(rec1_retry["idempotent"])
        self.assertEqual(rec1_retry["preference_count"], 1)

        # Conflicting retry without --replace is rejected!
        with self.assertRaises(pw.Stop):
            self.invoke(["record", rr_a["reroll_id"], "--keep"])

        # --replace supersedes cleanly using beat-level original
        rec1_rep = self.invoke(["record", rr_a["reroll_id"], "--keep", "--replace"])
        self.assertTrue(rec1_rep["replaced"])
        self.assertEqual(rec1_rep["outcome"], "keep")
        self.assertEqual(rec1_rep["chosen_preview"], "Old A sentence.")
        self.assertEqual(rec1_rep["preference_count"], 1)

        # --undo reverts cleanly
        undone = self.invoke(["record", rr_a["reroll_id"], "--undo"])
        self.assertTrue(undone["undone"])
        self.assertEqual(undone["preference_count"], 0)

    def test_context_isolation_reference_slot_reservation_and_context_prompts(self):
        # Onboarding requires >= 2 references even if preferences exist
        self.invoke(["profile", "add-ref", "--context", "blog", "BLOG_REF_ONE authentic line."])
        st_one = self.invoke(["profile", "status", "--context", "blog"])
        self.assertFalse(st_one["initialized"])
        self.assertEqual(st_one["action"], "onboard_ask_references")

        self.invoke(["profile", "add-ref", "--context", "blog", "BLOG_REF_TWO authentic line."])
        self.invoke(["profile", "add-ref", "--context", "dm", "PRIVATE_DM_REF secret line."])
        self.invoke(["profile", "set-notes", "--context", "general", "- General rule: no em dashes."])
        self.invoke(["profile", "set-notes", "--context", "dm", "- DM-only secret rule."])

        st_two = self.invoke(["profile", "status", "--context", "blog"])
        self.assertTrue(st_two["initialized"])
        self.assertEqual(st_two["action"], "ready")

        # Record 4 DM winners AND 4 blog raw picks
        for i in range(4):
            dm_beat = self.write_beats(
                {"author": "Benji", "context": "dm", "beats": [{"facts": [f"DM fact {i}."]}]},
                name=f"dm_{i}.json",
            )
            rr_dm = self.invoke(
                ["reroll", str(dm_beat), "--n", "1"],
                client_factory=FakeClientFactory(
                    [{"content": f"PRIVATE_DM_WINNER_{i}", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"}]
                ),
            )
            self.invoke(["record", rr_dm["reroll_id"], "--pick", "1"])

        for i in range(4):
            blog_beat = self.write_beats(
                {"author": "Benji", "context": "blog", "beats": [{"facts": [f"Blog fact {i}."]}]},
                name=f"blog_{i}.json",
            )
            rr_b = self.invoke(
                ["reroll", str(blog_beat), "--n", "1"],
                client_factory=FakeClientFactory(
                    [{"content": f"BLOG_RAW_PICK_{i}", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"}]
                ),
            )
            rec = self.invoke(["record", rr_b["reroll_id"], "--pick", "1"])
            self.assertEqual(rec["context_preference_count"], i + 1)

        # 5th blog preference triggers context-scoped distill_notes hint!
        blog_5 = self.write_beats(
            {"author": "Benji", "context": "blog", "beats": [{"facts": ["Blog fact 4."]}]},
            name="blog_4.json",
        )
        rr_b5 = self.invoke(
            ["reroll", str(blog_5), "--n", "1"],
            client_factory=FakeClientFactory(
                [{"content": "BLOG_RAW_PICK_4", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"}]
            ),
        )
        rec5 = self.invoke(["record", rr_b5["reroll_id"], "--pick", "1"])
        self.assertEqual(rec5["action"], "distill_notes")
        self.assertIn("--context blog", rec5["hint"])

        # Now inspect a blog dry-run:
        # 1. ZERO DM references, ZERO DM winners, ZERO DM notes!
        # 2. BOTH authentic blog references preserved (never displaced by 4 raw picks)!
        # 3. Raw picks labeled separately as "Previously author-approved prose", max 2!
        blog_probe = self.write_beats(
            {"author": "Benji", "context": "blog", "beats": [{"facts": ["Latency stayed flat at 18ms."]}]},
            name="blog_probe.json",
        )
        dry_blog = self.invoke(["reroll", str(blog_probe), "--dry-run"])
        desc = dry_blog["setup"]["participants"][0]["description"]
        self.assertIn("BLOG_REF_ONE", desc)
        self.assertIn("BLOG_REF_TWO", desc)
        self.assertIn("Previously author-approved prose", desc)
        self.assertIn("BLOG_RAW_PICK_4", desc)
        self.assertIn("BLOG_RAW_PICK_3", desc)
        self.assertNotIn("BLOG_RAW_PICK_0", desc)
        self.assertIn("General rule: no em dashes.", desc)
        self.assertNotIn("PRIVATE_DM_REF", desc)
        self.assertNotIn("PRIVATE_DM_WINNER", desc)
        self.assertNotIn("DM-only secret rule", desc)

        # Verify context-aware prompts for dm and x do NOT mention "blog"!
        for ctx in ("dm", "x"):
            probe = self.write_beats(
                {"author": "Benji", "beats": [{"facts": ["Happy to chat next week."]}]},
                name=f"probe_{ctx}.json",
            )
            dry = self.invoke(["reroll", str(probe), "--context", ctx, "--dry-run"])
            payload_str = json.dumps({"setup": dry["setup"], "turn": dry["turn_request"]}).lower()
            self.assertNotIn("blog", payload_str, f"Context '{ctx}' leaked blog wording!")

    def test_reroll_preceding_paragraphs_replay_continuity_and_ground_numbers(self):
        one = self.write_beats(
            {
                "author": "Benji",
                "context": "blog",
                "preceding": [
                    "First accepted paragraph mentioning 69.4% hold rate.",
                    "Second accepted paragraph explaining the 36 chats.",
                ],
                "original": "Stiff draft of paragraph 3.",
                "beats": [{"facts": ["Turn 4 dropped to 13.9%."]}],
            },
            name="para3.json",
        )
        dry = self.invoke(["reroll", str(one), "--dry-run"])
        turns = dry["turn_request"]["turns"]
        self.assertEqual([t["name"] for t in turns], ["Editor", "Benji", "Editor", "Benji", "Editor"])
        self.assertIn("69.4%", turns[1]["content"])
        self.assertNotIn("Stiff draft of paragraph 3.", json.dumps(dry))

        factory = FakeClientFactory(
            [
                {
                    "content": "Compared to 69.4% earlier, Turn 4 fell to 13.9% across the 36 chats.",
                    "usage": {"prompt_tokens": 90, "completion_tokens": 16},
                    "finish_reason": "stop",
                }
            ]
        )
        rr = self.invoke(["reroll", str(one), "--n", "1"], client_factory=factory)
        self.assertTrue(rr["candidates"][0]["checks"]["clean"])

    def test_session_next_requires_approved_flag_to_log_preferences(self):
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]
        factory = FakeClientFactory(
            [
                {"content": "Draft A: 94% to 31% at 18ms.", "usage": {"prompt_tokens": 80, "completion_tokens": 10}, "finish_reason": "stop"},
                {"content": "Draft B: dropped from 94% to 31%, latency 18ms.", "usage": {"prompt_tokens": 80, "completion_tokens": 12}, "finish_reason": "stop"},
                {"content": "Draft C: 1,200 distractors cut 94% to 31%.", "usage": {"prompt_tokens": 80, "completion_tokens": 11}, "finish_reason": "stop"},
                {"content": "Beat 2 take 1: 7 of 10 traces.", "usage": {"prompt_tokens": 90, "completion_tokens": 10}, "finish_reason": "stop"},
                {"content": "Beat 2 take 2: 7 out of 10 traces followed the caveat.", "usage": {"prompt_tokens": 90, "completion_tokens": 12}, "finish_reason": "stop"},
            ]
        )
        # Beat 1: autonomous select + next WITHOUT --approved must NOT pollute preferences.jsonl
        self.invoke(["draft", sid], client_factory=factory)
        self.invoke(["select", sid, "2"])
        rd1 = self.invoke(["read", sid])
        self.invoke(["next", sid, rd1["ticket"]])
        self.assertEqual(self.invoke(["profile", "show"])["preference_count"], 0)

        # Beat 2: next WITH --approved logs cleanly to preferences.jsonl
        self.invoke(["draft", sid, "--n", "2"], client_factory=factory)
        self.invoke(["select", sid, "2"])
        rd2 = self.invoke(["read", sid])
        res2 = self.invoke(["next", sid, rd2["ticket"], "--approved", "--note", "human liked take 2"])
        self.assertTrue(res2["preference_recorded"])
        shown = self.invoke(["profile", "show", "--prefs", "5"])
        self.assertEqual(shown["preference_count"], 1)
        pref = shown["recent_preferences"][0]
        self.assertEqual(pref["provenance"], "author")
        self.assertTrue(pref["approved"])
        self.assertEqual(pref["note"], "human liked take 2")

    def test_profile_corrupt_guard_backup_rm_ref_and_parallel_add_ref(self):
        # set-notes creates .bak and reports replaced_lines
        n1 = self.invoke(["profile", "set-notes", "- Line 1\n- Line 2"])
        self.assertEqual(n1["replaced_lines"], 0)
        n2 = self.invoke(["profile", "set-notes", "- New single rule"])
        self.assertEqual(n2["replaced_lines"], 2)
        self.assertTrue(Path(n2["backup_path"]).is_file())

        # Parallel add-ref via 6 concurrent subprocesses must store all 6 under flock!
        env = dict(os.environ, PERSIMMON_WRITE_HOME=str(self.prof_dir))

        def _run_add(i):
            return subprocess.run(
                [sys.executable, str(SCRIPT), "profile", "add-ref", "--context", "blog", f"Parallel excerpt {i}"],
                env=env,
                text=True,
                capture_output=True,
            )

        with ThreadPoolExecutor(max_workers=6) as pool:
            procs = list(pool.map(_run_add, range(6)))
        for p in procs:
            self.assertEqual(p.returncode, 0, p.stderr)
        shown = self.invoke(["profile", "show", "--limit", "3"])
        self.assertEqual(shown["total_references"], 6)
        self.assertEqual(len(shown["references"]), 3)
        self.assertTrue(shown["truncated_references"])

        # rm-ref removes by ID and by 1-based index
        first_id = shown["references"][0]["id"]
        rm1 = self.invoke(["profile", "rm-ref", first_id])
        self.assertEqual(rm1["reference_count"], 5)
        rm2 = self.invoke(["profile", "rm-ref", "1"])
        self.assertEqual(rm2["reference_count"], 4)

        # Corrupt references.json must raise Stop rather than silently overwrite!
        (self.prof_dir / "references.json").write_text("{corrupt json", encoding="utf-8")
        with self.assertRaises(pw.Stop) as ctx:
            self.invoke(["profile", "add-ref", "Should not overwrite"])
        self.assertIn("Malformed", str(ctx.exception))

    def test_cli_subprocess_dry_run_and_force_clean(self):
        beats_file = self.write_beats()
        env = dict(os.environ, PERSIMMON_WRITE_DIR=str(self.db_dir), PERSIMMON_WRITE_HOME=str(self.prof_dir))
        env.pop("USER_MODEL_API_KEY", None)

        def run_cli(*args):
            return subprocess.run(
                [sys.executable, str(SCRIPT), *args],
                env=env,
                text=True,
                capture_output=True,
            )

        p1 = run_cli("start", str(beats_file))
        self.assertEqual(p1.returncode, 0, p1.stderr)
        sid = json.loads(p1.stdout)["session"]

        p2 = run_cli("draft", sid, "--dry-run")
        self.assertEqual(p2.returncode, 0, p2.stderr)
        self.assertTrue(json.loads(p2.stdout)["dry_run"])

        p3 = run_cli("clean", sid)
        self.assertEqual(p3.returncode, 2)

        p4 = run_cli("clean", sid, "--force")
        self.assertEqual(p4.returncode, 0, p4.stderr)
        self.assertEqual(json.loads(p4.stdout), {"removed": True})

    def test_round2_context_onboarding_show_prefs_and_label_separation(self):
        # 2 DM refs only -> blog onboarding MUST still ask for references!
        self.invoke(["profile", "add-ref", "--context", "dm", "DM_REF_1"])
        self.invoke(["profile", "add-ref", "--context", "dm", "DM_REF_2"])
        st_blog = self.invoke(["profile", "status", "--context", "blog"])
        self.assertFalse(st_blog["initialized"])
        self.assertEqual(st_blog["action"], "onboard_ask_references")
        self.assertEqual(st_blog["context_reference_count"], 0)

        # Record a DM pick and verify profile show --context blog --prefs 10 excludes DM prefs!
        dm_spec = self.write_beats(
            {"author": "Benji", "context": "dm", "beats": [{"facts": ["DM secret."]}]},
            name="dm_iso.json",
        )
        rr_dm = self.invoke(
            ["reroll", str(dm_spec), "--n", "1"],
            client_factory=FakeClientFactory(
                [{"content": "PRIVATE_DM_BODY", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"}]
            ),
        )
        self.invoke(["record", rr_dm["reroll_id"], "--pick", "1"])
        show_blog = self.invoke(["profile", "show", "--context", "blog", "--prefs", "10"])
        self.assertEqual(show_blog["preference_count"], 0)
        self.assertEqual(show_blog["recent_preferences"], [])

        # record must not accept --context override
        with patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit):
                pw.build_parser().parse_args(["record", rr_dm["reroll_id"], "--pick", "1", "--context", "blog"])

        # --keep and --edited MUST NOT enter "Real writing excerpts"; they go to "Previously author-approved prose"
        self.invoke(["profile", "add-ref", "--context", "blog", "AUTH_BLOG_REF_1"])
        self.invoke(["profile", "add-ref", "--context", "blog", "AUTH_BLOG_REF_2"])
        blog_spec = self.write_beats(
            {
                "author": "Benji",
                "context": "blog",
                "original": "FRONTIER_FIRST_DRAFT_TEXT",
                "beats": [{"facts": ["Fact 1."]}],
            },
            name="blog_keep.json",
        )
        rr_b = self.invoke(
            ["reroll", str(blog_spec), "--n", "1"],
            client_factory=FakeClientFactory(
                [{"content": "PERSIMMON_TAKE_1", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"}]
            ),
        )
        self.invoke(["record", rr_b["reroll_id"], "--keep"])
        dry = self.invoke(["reroll", str(blog_spec), "--dry-run"])
        desc = dry["setup"]["participants"][0]["description"]
        real_section, approved_section = desc.split("Previously author-approved prose")
        self.assertIn("AUTH_BLOG_REF_1", real_section)
        self.assertIn("AUTH_BLOG_REF_2", real_section)
        self.assertNotIn("FRONTIER_FIRST_DRAFT_TEXT", real_section)
        self.assertIn("FRONTIER_FIRST_DRAFT_TEXT", approved_section)

    def test_round2_interrupted_writes_unicode_u2028_and_session_pref_retry(self):
        one = self.write_beats(
            {"author": "Benji", "context": "blog", "original": "Orig.", "beats": [{"facts": ["Fact."]}]},
            name="u2028.json",
        )
        # Winner with Unicode U+2028 must not break JSONL reading!
        rr = self.invoke(
            ["reroll", str(one), "--n", "2"],
            client_factory=FakeClientFactory(
                [
                    {"content": "Line one\u2028line two.", "usage": {"prompt_tokens": 20, "completion_tokens": 6}, "finish_reason": "stop"},
                    {"content": "Second take.", "usage": {"prompt_tokens": 20, "completion_tokens": 4}, "finish_reason": "stop"},
                ]
            ),
        )
        # Simulate OSError when updating snapshot cache right after ledger append
        real_write = pw._write_private_text
        def _fail_snapshot(path, text):
            if path.parent.name == "rerolls":
                raise OSError("simulated crash on snapshot update")
            return real_write(path, text)

        with patch.object(pw, "_write_private_text", side_effect=_fail_snapshot):
            rec = self.invoke(["record", rr["reroll_id"], "--pick", "1"])
        self.assertTrue(rec["recorded"])
        self.assertIn("warning", rec)

        # Ledger is authoritative even though snapshot update failed:
        # 1. Identical retry -> idempotent!
        rec_dup = self.invoke(["record", rr["reroll_id"], "--pick", "1"])
        self.assertTrue(rec_dup["idempotent"])
        self.assertEqual(rec_dup["preference_count"], 1)
        # 2. Conflicting retry without --replace -> rejected!
        with self.assertRaises(pw.Stop):
            self.invoke(["record", rr["reroll_id"], "--keep"])
        # 3. Interrupted undo -> subsequent pick still records cleanly (NOT idempotent with 0 prefs!)
        with patch.object(pw, "_write_private_text", side_effect=_fail_snapshot):
            undone = self.invoke(["record", rr["reroll_id"], "--undo"])
        self.assertTrue(undone["undone"])
        self.assertEqual(undone["preference_count"], 0)
        rec_again = self.invoke(["record", rr["reroll_id"], "--pick", "1"])
        self.assertNotIn("idempotent", rec_again)
        self.assertEqual(rec_again["preference_count"], 1)

        # Verify U+2028 survived round-trip in profile show
        shown = self.invoke(["profile", "show", "--context", "blog", "--prefs", "5"])
        self.assertEqual(shown["recent_preferences"][0]["chosen"], "Line one\u2028line two.")

        # Session next --approved with corrupt preferences.jsonl commits turn AND queues durable retry!
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]
        self.invoke(
            ["draft", sid, "--n", "2"],
            client_factory=FakeClientFactory(
                [
                    {"content": "Take A: 94% to 31%.", "usage": {"prompt_tokens": 50, "completion_tokens": 8}, "finish_reason": "stop"},
                    {"content": "Take B: 94% to 31% at 18ms.", "usage": {"prompt_tokens": 50, "completion_tokens": 10}, "finish_reason": "stop"},
                ]
            ),
        )
        self.invoke(["select", sid, "2"])
        rd = self.invoke(["read", sid])
        prefs_path = self.prof_dir / "preferences.jsonl"
        good_prefs = prefs_path.read_text(encoding="utf-8")
        prefs_path.write_text(good_prefs + "{corrupt\n", encoding="utf-8")
        nxt = self.invoke(["next", sid, rd["ticket"], "--approved"])
        self.assertEqual(nxt["beat_index"], 2)
        self.assertFalse(nxt["preference_recorded"])
        self.assertIn("preference_warning", nxt)
        self.assertEqual(nxt["pending_preference_count"], 1)
        # Restore valid preferences.jsonl -> next status automatically flushes the pending preference!
        prefs_path.write_text(good_prefs, encoding="utf-8")
        st = self.invoke(["status", sid])
        self.assertEqual(st["flushed_pending_preferences"], 1)
        self.assertEqual(self.invoke(["profile", "show", "--context", "blog"])["preference_count"], 2)

    def test_round2_superseded_draft_stops_spending_and_malformed_usage_guarded(self):
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]

        # During Call 1 of Worker 1 (3 takes), Worker 2 supersedes via --force-unlock!
        def _supersede(call_idx):
            if call_idx == 1:
                self.invoke(
                    ["draft", sid, "--n", "1", "--force-unlock"],
                    client_factory=FakeClientFactory(
                        [{"content": "Worker 2 take: 94% to 31%.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"}]
                    ),
                )

        w1_factory = FakeClientFactory(
            [
                {"content": "Worker 1 take 1.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
                {"content": "Worker 1 take 2 should NEVER run.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
                {"content": "Worker 1 take 3 should NEVER run.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
            ],
            on_call=_supersede,
        )
        with self.assertRaises(pw.Stop) as ctx:
            self.invoke(["draft", sid, "--n", "3"], client_factory=w1_factory)
        self.assertIn("superseded", str(ctx.exception))
        # Worker 1 stopped BEFORE making calls 2 and 3!
        self.assertEqual(len(w1_factory.calls), 1)

        # Missing usage cannot bypass tiny --stop-usd cap
        one = self.write_beats({"author": "Benji", "context": "blog", "beats": [{"facts": ["Fact."]}]}, name="u_bad.json")
        with self.assertRaises(pw.Stop) as ctx2:
            self.invoke(
                ["reroll", str(one), "--n", "2", "--stop-usd", "0.000001"],
                client_factory=FakeClientFactory([{"content": "No usage here.", "finish_reason": "stop"}]),
            )
        self.assertIn("usage", str(ctx2.exception).lower())

        # Valid call 1 followed by completion_tokens: None preserves call 1 via partial result (no TypeError!)
        partial = self.invoke(
            ["reroll", str(one), "--n", "2"],
            client_factory=FakeClientFactory(
                [
                    {"content": "Paid take 1.", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"},
                    {"content": "Bad usage take 2.", "usage": {"prompt_tokens": 20, "completion_tokens": None}, "finish_reason": "stop"},
                ]
            ),
        )
        self.assertTrue(partial["partial"])
        self.assertEqual(len(partial["candidates"]), 1)
        self.assertEqual(partial["candidates"][0]["text"], "Paid take 1.")

    def test_round2_select_batch_reselect_and_reroll_title_with_preceding(self):
        # start flags preceding/original in ignored_keys
        spec = sample_beats_spec()
        spec["preceding"] = ["Ignored in start"]
        spec["original"] = "Ignored in start"
        beats_file = self.write_beats(spec, name="start_ignored.json")
        started = self.invoke(["start", str(beats_file)])
        self.assertEqual(started["ignored_keys"], ["original", "preceding"])
        sid = started["session"]

        drafted = self.invoke(
            ["draft", sid, "--n", "2"],
            client_factory=FakeClientFactory(
                [
                    {"content": "Take 1: 94% to 31%.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"},
                    {"content": "Take 2: 94% to 31% at 18ms.", "usage": {"prompt_tokens": 40, "completion_tokens": 10}, "finish_reason": "stop"},
                ]
            ),
        )
        batch_id = drafted["candidate_batch_id"]
        with self.assertRaises(pw.Stop):
            self.invoke(["select", sid, "1", "--batch-id", "wrong_id"])
        self.invoke(["select", sid, "1", "--batch-id", batch_id])
        # --reselect works BEFORE patch
        re = self.invoke(["select", sid, "2", "--batch-id", batch_id, "--reselect"])
        self.assertEqual(re["choice"], 2)
        rd = self.invoke(["read", sid])
        self.invoke(["patch", sid, rd["ticket"], "Patched take 2: 94% to 31%."])
        # --reselect MUST fail AFTER patch
        with self.assertRaises(pw.Stop):
            self.invoke(["select", sid, "1", "--reselect"])

        # reroll with title + deck + preceding preserves title & deck AND x context uses "an X post or reply"
        rr_spec = self.write_beats(
            {
                "title": "My Real Title",
                "deck": "My Real Deck",
                "author": "Benji",
                "context": "x",
                "preceding": ["Earlier accepted paragraph."],
                "beats": [{"facts": ["New fact."]}],
            },
            name="x_prec.json",
        )
        dry = self.invoke(["reroll", str(rr_spec), "--dry-run"])
        self.assertIn("an X post or reply", dry["setup"]["setting"])
        self.assertIn("My Real Title", dry["turn_request"]["turns"][-1]["content"])
        self.assertIn("My Real Deck", dry["turn_request"]["turns"][-1]["content"])

    def test_round3_before_turn_lease_recheck_and_usage_on_malformed_content(self):
        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]

        # 1. Supersede Worker 1 during POST /conversations BEFORE POST /turns!
        recorded = []

        class _Resp:
            def __init__(self, status, body):
                self.status = status
                self._body = body

            def read(self):
                return self._body

        outer = self

        class _SupersedeDuringConvHTTPS:
            def __init__(self, host, timeout=90):
                self.last = None

            def request(self, method, path, body, headers):
                recorded.append((method, path))
                self.last = (method, path)

            def getresponse(self):
                method, path = self.last
                if method == "POST" and path == "/v1/conversations":
                    # Another worker supersedes via --force-unlock while create_conversation is in flight
                    outer.invoke(
                        ["draft", sid, "--n", "1", "--force-unlock"],
                        client_factory=FakeClientFactory(
                            [{"content": "Worker 2 take: 94% to 31%.", "usage": {"prompt_tokens": 40, "completion_tokens": 8}, "finish_reason": "stop"}]
                        ),
                    )
                    return _Resp(201, json.dumps({"id": "conv_superseded"}).encode())
                if method == "DELETE" and path == "/v1/conversations/conv_superseded":
                    return _Resp(204, b"")
                raise AssertionError(f"Paid turn should NEVER have been called: {method} {path}")

            def close(self):
                pass

        with patch("http.client.HTTPSConnection", _SupersedeDuringConvHTTPS):
            with self.assertRaises(pw.Stop) as ctx:
                self.invoke(["draft", sid, "--n", "1"])
        self.assertIn("superseded", str(ctx.exception))
        # Must have created conversation, aborted BEFORE /turns, and still archived via DELETE!
        self.assertEqual(
            recorded,
            [
                ("POST", "/v1/conversations"),
                ("DELETE", "/v1/conversations/conv_superseded"),
            ],
        )

        # 2. Malformed content: [] with valid usage MUST still record spend and enforce --stop-usd!
        sid2 = self.invoke(["start", str(beats_file)])["session"]
        bad_content_factory = FakeClientFactory(
            [
                {
                    "content": [],
                    "usage": {"prompt_tokens": 2500, "completion_tokens": 1},
                    "finish_reason": "stop",
                    "cleanup_warning": "cleanup failed on conv_x",
                }
            ]
        )
        with self.assertRaises(pw.Stop) as ctx2:
            self.invoke(["draft", sid2, "--n", "1", "--stop-usd", "0.01"], client_factory=bad_content_factory)
        self.assertIn("non-string content", str(ctx2.exception))
        self.assertIn("cleanup failed on conv_x", str(ctx2.exception))
        st2 = self.invoke(["status", sid2])
        self.assertEqual(st2["usage"]["calls"], 1)
        self.assertAlmostEqual(st2["usage"]["est_usd"], 0.010032, places=6)
        # Subsequent draft under --stop-usd 0.01 must now be blocked immediately with 0 API calls!
        next_factory = FakeClientFactory([])
        with self.assertRaises(pw.Stop) as ctx3:
            self.invoke(["draft", sid2, "--n", "1", "--stop-usd", "0.01"], client_factory=next_factory)
        self.assertIn("Budget cap reached", str(ctx3.exception))
        self.assertEqual(len(next_factory.calls), 0)

    def test_round3_jsonl_no_trailing_newline_profile_home_pin_and_clean_recheck(self):
        # 1. Remove final LF from a valid preferences.jsonl, then append via next --approved
        self.prof_dir.mkdir(parents=True, exist_ok=True)
        prefs_path = self.prof_dir / "preferences.jsonl"
        first_entry = json.dumps({"id": "reroll:old1", "ts": "2026-12-20T00:00:00Z", "context": "dm", "outcome": "pick", "chosen": "hi", "rejected": []})
        prefs_path.write_text(first_entry, encoding="utf-8")  # Deliberately NO trailing LF!

        dm_spec = self.write_beats(
            {"author": "Benji", "context": "dm", "beats": [{"facts": ["DM fact."]}]},
            name="dm_sess.json",
        )
        sid = self.invoke(["start", str(dm_spec)])["session"]
        self.invoke(
            ["draft", sid, "--n", "2"],
            client_factory=FakeClientFactory(
                [
                    {"content": "DM A.", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"},
                    {"content": "DM B.", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"},
                ]
            ),
        )
        self.invoke(["select", sid, "2"])
        rd = self.invoke(["read", sid])
        nxt = self.invoke(["next", sid, rd["ticket"], "--approved"])
        self.assertTrue(nxt["preference_recorded"])
        # Ledger must remain valid JSONL with 2 active preferences!
        st_prof = self.invoke(["profile", "status"])
        self.assertEqual(st_prof["preference_count"], 2)

        # 2. Deferred DM preference under Home A MUST NOT flush into Home B, and unforced clean MUST refuse!
        sid_iso = self.invoke(["start", str(dm_spec)])["session"]
        self.invoke(
            ["draft", sid_iso, "--n", "2"],
            client_factory=FakeClientFactory(
                [
                    {"content": "SECRET_HOME_A_1", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"},
                    {"content": "SECRET_HOME_A_2", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"},
                ]
            ),
        )
        self.invoke(["select", sid_iso, "2"])
        rd_iso = self.invoke(["read", sid_iso])
        # Corrupt Home A ledger briefly with invalid UTF-8 bytes so next --approved queues cleanly
        saved_bytes = prefs_path.read_bytes()
        prefs_path.write_bytes(saved_bytes + b"\xff\xfe")
        done_iso = self.invoke(["next", sid_iso, rd_iso["ticket"], "--approved"])
        self.assertEqual(done_iso["phase"], "done")
        self.assertFalse(done_iso["preference_recorded"])
        self.assertEqual(done_iso["pending_preference_count"], 1)

        # Switch PERSIMMON_WRITE_HOME to Home B and call status + clean -> MUST NOT leak into Home B, clean MUST refuse!
        home_b = self.root / "profile_b"
        os.environ["PERSIMMON_WRITE_HOME"] = str(home_b)
        try:
            self.invoke(["status", sid_iso])
            self.assertFalse((home_b / "preferences.jsonl").exists())
            with self.assertRaises(pw.Stop) as ctx_clean:
                self.invoke(["clean", sid_iso])
            self.assertIn("Profile home mismatch", str(ctx_clean.exception))
        finally:
            os.environ["PERSIMMON_WRITE_HOME"] = str(self.prof_dir)

        # Simulate interleaved pending_preferences appearing right before clean's BEGIN IMMEDIATE transaction
        prefs_path.write_bytes(saved_bytes)
        with patch.object(pw, "_flush_pending_session_preferences", return_value=(0, None)):
            with self.assertRaises(pw.Stop) as ctx_recheck:
                self.invoke(["clean", sid_iso])
            self.assertIn("queued", str(ctx_recheck.exception).lower())

        # Normal clean under Home A now flushes cleanly and removes DB!
        cleaned = self.invoke(["clean", sid_iso])
        self.assertEqual(cleaned, {"removed": True})
        self.assertEqual(self.invoke(["profile", "status"])["preference_count"], 3)

    def test_round3_reroll_preserves_paid_candidates_on_snapshot_error_and_hygiene_edge_cases(self):
        one = self.write_beats(
            {"author": "Benji", "context": "blog", "beats": [{"facts": ["Latency stayed flat at 18ms."]}]},
            name="snap_err.json",
        )
        # PermissionError during snapshot save MUST still return the paid candidates!
        with patch.object(pw, "_write_private_text", side_effect=PermissionError("read-only home")):
            rr = self.invoke(
                ["reroll", str(one), "--n", "2"],
                client_factory=FakeClientFactory(
                    [
                        {"content": "Paid take 1 at 18ms.", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"},
                        {"content": "Paid take 2 at 18ms.", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"},
                    ]
                ),
            )
        self.assertIsNone(rr["reroll_id"])
        self.assertEqual(rr["action"], "present_choices")
        self.assertEqual(len(rr["candidates"]), 2)
        self.assertIn("PermissionError", rr["snapshot_warning"])

        # External linter exception falls back cleanly instead of crashing after paid call
        class _BrokenLintMod:
            def lint(self, *args, **kwargs):
                raise RuntimeError("broken external linter")

        with patch.object(pw, "_load_ai_isms_module", return_value=_BrokenLintMod()):
            chk = pw.check_hygiene("Let's delve into 18ms.", ["Latency 18ms."])
            self.assertGreaterEqual(len(chk["ai_isms"]), 1)

        # Hygiene edge cases: AM/PM reversal, ratio 3:1, Unicode minus, shared-scale 5-90M, "4 us engineers", spaced hyphen
        grounded = ["Meeting at 8:35am with 4 engineers, ratio 2:1, range 5-90M, drop of -12%."]
        ok = pw.check_hygiene("At 8:35 AM, 4 us engineers hit 2:1 from 5M to 90M and \u221212%.", grounded)
        self.assertTrue(ok["clean"], ok)
        bad = pw.check_hygiene("Failed - badly at 8:35pm with 3:1 and only 5 users.", grounded)
        self.assertEqual(len(bad["em_dashes"]), 1)
        for tok in ("8:35pm", "3:1", "5"):
            self.assertIn(tok, bad["ungrounded_numbers"])

    def test_round4_exact_decimal_budget_legacy_session_pin_and_relative_dir(self):
        # 1. Exact Decimal --stop-usd 0.01564 blocks turn 2 after turn 1 costs exactly $0.01564 (3110*4 + 100*32 = 15640)
        one = self.write_beats({"author": "Benji", "context": "blog", "beats": [{"facts": ["Fact."]}]}, name="exact_cap.json")
        rr = self.invoke(
            ["reroll", str(one), "--n", "2", "--stop-usd", "0.01564"],
            client_factory=FakeClientFactory(
                [
                    {"content": "Take 1.", "usage": {"prompt_tokens": 3110, "completion_tokens": 100}, "finish_reason": "stop"},
                    {"content": "Take 2 should NEVER run.", "usage": {"prompt_tokens": 3110, "completion_tokens": 100}, "finish_reason": "stop"},
                ]
            ),
        )
        self.assertTrue(rr["partial"])
        self.assertEqual(len(rr["candidates"]), 1)
        self.assertAlmostEqual(rr["usage"]["est_usd"], 0.01564, places=6)

        beats_file = self.write_beats()
        sid = self.invoke(["start", str(beats_file)])["session"]
        dr = self.invoke(
            ["draft", sid, "--n", "2", "--stop-usd", "0.01564"],
            client_factory=FakeClientFactory(
                [
                    {"content": "94% to 31%.", "usage": {"prompt_tokens": 3110, "completion_tokens": 100}, "finish_reason": "stop"},
                    {"content": "Take 2 should NEVER run.", "usage": {"prompt_tokens": 3110, "completion_tokens": 100}, "finish_reason": "stop"},
                ]
            ),
        )
        self.assertTrue(dr["partial"])
        self.assertEqual(len(dr["candidates"]), 1)
        self.assertAlmostEqual(dr["usage"]["est_usd"], 0.01564, places=6)

        # 2. Legacy session missing profile_home refuses automatic flush into another profile home!
        dm_spec = self.write_beats({"author": "Benji", "context": "dm", "beats": [{"facts": ["DM."]}]}, name="leg_dm.json")
        sid_leg = self.invoke(["start", str(dm_spec)])["session"]
        self.invoke(
            ["draft", sid_leg, "--n", "2"],
            client_factory=FakeClientFactory(
                [
                    {"content": "DM1", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"},
                    {"content": "DM2", "usage": {"prompt_tokens": 20, "completion_tokens": 5}, "finish_reason": "stop"},
                ]
            ),
        )
        self.invoke(["select", sid_leg, "2"])
        rd_leg = self.invoke(["read", sid_leg])
        # Simulate pre-upgrade DB by removing profile_home from meta and breaking Home A briefly
        db_file = self.db_dir / f"persimmon-write-{sid_leg}.db"
        db = sqlite3.connect(db_file)
        try:
            with db:
                meta = json.loads(db.execute("SELECT value FROM meta WHERE key='config'").fetchone()[0])
                meta.pop("profile_home", None)
                db.execute("UPDATE meta SET value=? WHERE key='config'", (json.dumps(meta),))
        finally:
            db.close()
        res_leg = self.invoke(["next", sid_leg, rd_leg["ticket"], "--approved"])
        self.assertFalse(res_leg["preference_recorded"])
        self.assertIn("missing originating profile_home", res_leg["preference_warning"])
        home_b = self.root / "home_b_leg"
        os.environ["PERSIMMON_WRITE_HOME"] = str(home_b)
        try:
            self.invoke(["status", sid_leg])
            self.assertFalse((home_b / "preferences.jsonl").exists())
        finally:
            os.environ["PERSIMMON_WRITE_HOME"] = str(self.prof_dir)

        # 3. Relative PERSIMMON_WRITE_DIR works across start -> show; 14us == 14µs and 05:15 == 5:15
        rel_dir = Path("rel_sess_tmp")
        orig_cwd = os.getcwd()
        os.chdir(self.root)
        os.environ["PERSIMMON_WRITE_DIR"] = str(rel_dir)
        try:
            s_rel = self.invoke(["start", str(beats_file)])["session"]
            self.assertEqual(self.invoke(["show", s_rel])["beat_index"], 1)
        finally:
            os.chdir(orig_cwd)
            os.environ["PERSIMMON_WRITE_DIR"] = str(self.db_dir)

        self.assertTrue(pw.check_hygiene("Latency 14\u00b5s at 5:15; in 2024 x was zero.", ["14us at 05:15 in 2024."])["clean"])

    def test_remix_html_markdown_and_record_sources(self):
        b = self.write_beats(
            {"author": "Benji", "context": "x", "beats": [{"facts": ["Fact."]}]},
            name="x_remix.json",
        )
        t1 = "Shared intro. Alpha version one.\n\nBody one.\n\nhttps://example.com"
        t2 = "Shared intro. Beta version two.\n\nBody two.\n\nhttps://example.com"
        t3 = "Shared intro. Gamma version three.\n\nBody three.\n\nhttps://example.com"
        rr = self.invoke(
            ["reroll", str(b)],
            client_factory=FakeClientFactory(
                [
                    {"content": t1, "usage": {"prompt_tokens": 20, "completion_tokens": 10}, "finish_reason": "stop"},
                    {"content": t2, "usage": {"prompt_tokens": 20, "completion_tokens": 10}, "finish_reason": "stop"},
                    {"content": t3, "usage": {"prompt_tokens": 20, "completion_tokens": 10}, "finish_reason": "stop"},
                ]
            ),
        )
        rid = rr["reroll_id"]
        html_path = self.root / "out" / "remix.html"
        rmx = self.invoke(["remix", rid, "--start", "3", "--html", str(html_path)])
        self.assertEqual(rmx["paragraph_count"], 3)
        self.assertEqual(rmx["variable_paragraphs"], 2)
        self.assertFalse(rmx["fallback_whole_post"])
        self.assertIn("**Shared opening:** Shared intro.", rmx["markdown"])
        self.assertIn("`a2`: Beta version two.", rmx["markdown"])
        self.assertTrue(html_path.is_file())
        rendered = html_path.read_text(encoding="utf-8")
        self.assertNotIn("__REMIX_DATA_JSON__", rendered)
        self.assertIn("Copy post", rendered)
        self.assertIn("Gamma version three.", rendered)

        mixed = "Shared intro. Beta version two.\n\nBody three.\n\nhttps://example.com"
        rec = self.invoke(["record", rid, "--sources", "2,3", "--edited", mixed])
        self.assertTrue(rec["recorded"])
        self.assertEqual(rec["outcome"], "mix")
        prefs = [json.loads(line) for line in (self.prof_dir / "preferences.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        last = prefs[-1]
        self.assertEqual(last["sources"], [2, 3])
        self.assertEqual(last["rejected"], [t1])
        self.assertEqual(last["edited"], mixed)

        # Idempotent repeat of the same mix decision
        rec2 = self.invoke(["record", rid, "--sources", "2,3", "--edited", mixed])
        self.assertTrue(rec2["idempotent"])


if __name__ == "__main__":
    unittest.main()
