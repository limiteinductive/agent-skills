#!/usr/bin/env python3
"""Run isolated Persimmon conversations on X threads. Offline plan by default."""

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile

MODEL = "persimmon-v0.1"
CHUNKER = Path(__file__).resolve().parents[2] / "causal-read/scripts/causal_chunker.py"
SETTING = (
    "Two friends are exchanging quick texts during a short break. Sam is scrolling X "
    "and pastes text from posts by strangers. Neither friend wrote any of the posts. "
    "Alex has a couple minutes before getting back to work. They are comfortable "
    "dismissing things or changing the subject."
)
FEED = "anything you'd actually open here? got time for one, or we can skip all of them. which number if any?\n\n"
FIRST = "\n\nthat's the first tweet. want the next one or skip? what caught your eye if anything?"
MORE = "\n\nkeep going or leave it there?"
ABSENT = object()


def setup(profile):
    return dict(
        model=MODEL,
        setting=SETTING,
        participants=[
            dict(
                name="Sam",
                description="A friend who shares posts over text.",
                generate_content=False,
            ),
            dict(name="Alex", description=profile, generate_content=True),
        ],
    )


def blocks(path):
    data = re.split(r"(?m)^---[ \t]*$", path.read_text(encoding="utf-8-sig"))
    if not all(x.strip() for x in data):
        raise ValueError("Empty post in " + path.name)
    return [x.strip() for x in data]


def stream(posts):
    # Stage neutral Markdown boundaries and retrieve one post only when requested.
    with tempfile.TemporaryDirectory() as folder:
        doc = Path(folder) / "body.md"
        doc.write_text(
            "".join("# Post\n" + post + "\n\n" for post in posts), encoding="utf-8"
        )
        for index in range(len(posts)):
            raw = subprocess.check_output(
                [
                    sys.executable,
                    str(CHUNKER),
                    "chunk",
                    str(doc),
                    "--index",
                    str(index + 1),
                    "--max-words",
                    "2000",
                ],
                text=True,
            )
            part = json.loads(raw)
            if part["total_chunks"] != len(posts):
                raise ValueError(
                    "Expected one chunk per post. Remove Markdown headings or split long text."
                )
            body = part["text"].removeprefix("# Post\n")
            if body != posts[index]:
                raise ValueError("Chunk changed the post. Check formatting.")
            yield body


def design(panel, drafts, seed, mode):
    """Keep position, competing items, and persona identical within each comparison."""
    rng = random.Random(seed)
    for f, competitors in enumerate(panel["feeds"] if mode != "direct" else []):
        for i, profile in enumerate(panel["readers"]):
            slot = (seed + f + i) % (1 + len(competitors))
            rivals = rng.sample(competitors, len(competitors))
            for key in rng.sample(list(drafts), len(drafts)):
                posts = rivals[:slot] + [drafts[key][0]] + rivals[slot:]
                content = FEED + "\n\n".join(
                    f"{j}. {v}" for j, v in enumerate(posts, 1)
                )
                yield (
                    dict(
                        lane="feed",
                        variant=key,
                        reader=i + 1,
                        feed=f + 1,
                        slot=slot + 1,
                    ),
                    profile,
                    content,
                )
    if mode != "feed":
        for i, profile in enumerate(panel["readers"]):
            for key in rng.sample(list(drafts), len(drafts)):
                yield dict(lane="direct", variant=key, reader=i + 1), profile, None


def explicit_yes(reply):
    # Do not guess at ambiguous turns. Preserve them verbatim in the log.
    s = reply.strip().lower()
    if re.search(
        r"\b(skip|pass|no|nope|nah|stop|leave|don't|not|done|enough|never mind)\b", s
    ):
        return False
    return bool(
        re.fullmatch(
            r"(yes|yep|yeah|yea|ya|sure|ok|okay|yup|pls|please|next|more|go on)[!. ]*",
            s,
        )
        or re.search(
            r"\b(next (one|tweet|post)|keep going|keep (?:'|’)?(?:th)?em coming|"
            r"send it|show me more|(?:love|like|want|send) (?:some )?more (?:results|posts|tweets))\b",
            s,
        )
    )


def exchange(ask, details, posts, feed, depth):
    # The feed trial ends after the choice. A NEW conversation tests continuation.
    history = []
    for n, post in enumerate([feed] if feed is not None else stream(posts[:depth]), 1):
        message = post if feed is not None else post + (FIRST if n == 1 else MORE)
        history.append(dict(name="Sam", content=message))
        answer, usage, finish = ask(history)
        history.append(dict(name="Alex", content=answer))
        advance = (
            feed is None
            and n < min(depth, len(posts))
            and finish == "stop"
            and explicit_yes(answer)
        )
        yield dict(
            **details,
            step=n,
            prompt=message,
            reply=answer,
            finish=finish,
            advance=advance,
            usage=usage,
        )
        if not advance:
            break


class Persimmon:
    def __init__(self, key):
        self.key = key
        self.microdollars = 0
        self.calls = 0

    def call(self, method, path, payload=ABSENT):
        con = http.client.HTTPSConnection("api.persimmon.humansand.ai", timeout=60)
        try:
            body = None if payload is ABSENT else json.dumps(payload).encode()
            con.request(
                method,
                "/v1/" + path,
                body,
                {
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + self.key,
                },
            )
            res = con.getresponse()
            data = res.read()
            if res.status != 200 and res.status != 201:
                raise RuntimeError(
                    f"Persimmon HTTP {res.status} on {method} {path.split('/')[-1] if method != 'DELETE' else 'archive'}. Stopped without retry."
                )
            return json.loads(data)
        finally:
            con.close()

    def turn(self, path, history):
        self.calls += 1
        response = self.call(
            "POST",
            path + "/turns",
            dict(speaker="Alex", turns=history, tier="standard", max_tokens=72),
        )
        u = response["usage"]
        self.microdollars += 2 * u["prompt_tokens"] + 16 * u["completion_tokens"]
        return response.get("content") or "", u, response.get("finish_reason")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("panel", type=Path, help="JSON containing readers and feeds")
    p.add_argument(
        "threads",
        type=Path,
        nargs="+",
        help="Text drafts, separate posts with --- on its own line",
    )
    p.add_argument("--mode", choices=["feed", "direct", "both"], default="both")
    p.add_argument("--seed", type=int, default=16)
    p.add_argument("--depth", type=int, default=3)
    p.add_argument(
        "--run", type=Path, help="Start a billed run, create a new JSONL log"
    )
    p.add_argument(
        "--key-file", type=Path, help="One-use key file instead of USER_MODEL_API_KEY"
    )
    p.add_argument(
        "--stop-usd",
        type=float,
        default=0.12,
        help="Stop threshold at list rates, checked between turns",
    )
    p.add_argument("--max-turns", type=int, default=60)
    args = p.parse_args()
    if not 0 < args.stop_usd < float("inf") or args.depth < 1 or args.max_turns < 1:
        p.error("Limits must be positive and finite.")
    panel = json.loads(args.panel.read_text())
    for arr in [panel["readers"], *panel["feeds"]]:
        if (
            not isinstance(arr, list)
            or not arr
            or not all(isinstance(t, str) and t.strip() for t in arr)
        ):
            p.error("Use nonempty lists of texts for profiles and each feed.")
    if args.mode != "direct" and not panel["feeds"]:
        p.error("Supply competitor posts for feed mode.")
    drafts = {f.stem: blocks(f) for f in args.threads}
    if len(drafts) != len(args.threads):
        p.error("Each draft needs a distinct filename stem.")
    if args.mode != "feed":
        for posts in drafts.values():
            next(stream(posts[: args.depth]))
    runs = list(design(panel, drafts, args.seed, args.mode))
    possible = sum(
        1 if msg else min(len(drafts[d["variant"]]), args.depth) for d, _, msg in runs
    )
    info = dict(
        model=MODEL,
        tier="standard",
        mode=args.mode,
        seed=args.seed,
        depth=args.depth,
        max_turns=args.max_turns,
        stop_usd=args.stop_usd,
        conversations=len(runs),
        potential_turns=possible,
        hashes={
            f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in [args.panel] + args.threads
        },
    )
    print(json.dumps(info), flush=True)
    if not args.run:
        print("Offline plan only. No API requests.")
        return
    if possible > args.max_turns:
        p.error("Plan would exceed the turn limit. Reduce depth, panel or drafts.")
    try:
        key = (
            args.key_file.read_text()
            if args.key_file
            else os.environ.get("USER_MODEL_API_KEY", "")
        ).strip()
    except OSError:
        raise RuntimeError("Could not open the key file.") from None
    if not key or not key.isascii() or any(c.isspace() for c in key):
        raise RuntimeError(
            "Need a single Persimmon key in a private file or USER_MODEL_API_KEY."
        )
    client = Persimmon(key)
    if MODEL not in {r["id"] for r in client.call("GET", "models")["data"]}:
        raise RuntimeError("Persimmon model unavailable for this account.")
    print("Authenticated and verified model.", flush=True)
    os.umask(0o077)
    with args.run.open("x", encoding="utf-8") as log:

        def record(data):
            print(json.dumps(data, ensure_ascii=False), file=log, flush=True)

        record(dict(kind="setup", **info))
        complete = False
        try:
            for details, profile, feed in runs:
                if client.microdollars >= args.stop_usd * 1e6:
                    raise RuntimeError("Reached spending threshold.")
                cid = client.call("POST", "conversations", setup(profile))["id"]
                if not re.fullmatch(r"[a-zA-Z0-9_-]+", cid):
                    raise RuntimeError("Unrecognized conversation identifier.")
                path = "conversations/" + cid

                def ask(history):
                    if (
                        client.calls >= args.max_turns
                        or client.microdollars >= args.stop_usd * 1e6
                    ):
                        raise RuntimeError("Reached run limit.")
                    return client.turn(path, history)

                try:
                    for row in exchange(
                        ask, details, drafts[details["variant"]], feed, args.depth
                    ):
                        record(dict(kind="turn", **row))
                        print(
                            client.calls,
                            details["lane"],
                            details["variant"],
                            row["step"],
                            flush=True,
                        )
                finally:
                    client.call("DELETE", path)
            complete = True
        finally:
            stats = dict(
                kind="totals",
                complete=complete,
                attempts=client.calls,
                known_list_usd=client.microdollars / 1e6,
            )
            record(stats)
            print(json.dumps(stats), flush=True)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        sys.exit(str(e))
    except (OSError, ValueError, KeyError, http.client.HTTPException) as e:
        sys.exit(f"{type(e).__name__}. Check inputs or service. No automatic retries.")
