#!/usr/bin/env python3
"""Write one sentence, expose the draft alone, then permit a decision."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import tempfile


class Stop(Exception):
    """An actionable failure with no source excerpts."""


# Plain prose only. Use explicit line boundaries for ambiguous source text.
END = re.compile(r"""[.!?…]+['"’”»)\]*_]*?(?=\s|$)|[。！？]+[’”」』）]*""")
ABBR = re.compile(r"(?i)(?:^|\s)(?:mr|mrs|ms|dr|prof|sr|jr|e\.g|i\.e|fig|vs)\.$")


def sentences(text):
    for line in text.splitlines():
        line = line.strip()
        start = 0
        for end in END.finditer(line):
            piece = line[start:end.end()].strip()
            if not piece or (end[0] == "." and ABBR.search(piece)):
                continue
            yield piece
            start = end.end()
        if line[start:].strip():
            yield line[start:].strip()


def source(args):
    if args.blank:
        return []
    raw = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8-sig")
    if "\x00" in raw:
        raise Stop("Use a UTF-8 text source.")
    units = [s.strip() for s in raw.splitlines() if s.strip()] if args.lines else list(sentences(raw))
    if not units:
        raise Stop("Empty source. Supply text or use start --blank.")
    return units


def directory():
    return Path(tempfile.gettempdir())


def start(args):
    units = source(args)
    fd, filename = tempfile.mkstemp(dir=directory(), prefix="causal-write-", suffix=".db")
    os.close(fd)
    try:
        with sqlite3.connect(filename) as db:
            db.execute("CREATE TABLE units (body TEXT)")
            db.executemany("INSERT INTO units VALUES (?)", ((s,) for s in units))
            db.execute("CREATE TABLE run (state TEXT)")
            state = dict(part=1 if units else 0, draft="", phase="write")
            db.execute("INSERT INTO run VALUES (?)", (json.dumps(state),))
        db.close()
    except Exception:
        Path(filename).unlink(missing_ok=True)
        raise
    return {"session": Path(filename).stem.removeprefix("causal-write-"), "action": "show"}


def current(db, state):
    if state["phase"] == "done":
        return {"phase": "done", "draft": state["draft"]}
    result = {"phase": state["phase"]}
    if state["part"]:
        result["source"] = db.execute("SELECT body FROM units WHERE rowid=?", (state["part"],)).fetchone()[0]
    if state["phase"] == "decide":
        result["action"] = "read"
    return result


def one_sentence(args):
    value = args.text if args.text != "-" else sys.stdin.read()
    value = value.strip()
    if not value or len(value.splitlines()) != 1 or len(list(sentences(value))) != 1:
        raise Stop("Submit just one sentence on one line. Split the rest into later writes.")
    return value


def apply(db, s, args):
    op = args.op
    if op == "show":
        return dict(current(db, s), draft=s["draft"])
    if s["phase"] == "done":
        raise Stop("Complete. Use show to retrieve the draft.")
    if op == "read":
        if s["phase"] == "write":
            raise Stop("Write a sentence first.")
        if s["phase"] == "read":
            s.update(phase="decide", ticket=secrets.token_hex(6))
        # No source, author notes, current heading, or planned continuation.
        return {"draft": s["draft"] + s["join"] + s["pending"], "ticket": s["ticket"]}
    if op == "write":
        if s["phase"] != "write":
            raise Stop("A sentence is pending. Use read, then decide.")
        join = "\n\n" if args.paragraph else "\n" if args.line else " "
        s.update(phase="read", pending=one_sentence(args), join=join if s["draft"] else "")
        return {"phase": "read"}
    if s["phase"] != "decide" or args.ticket != s.get("ticket"):
        raise Stop("Missing or stale reread. Use show to resume, then read the pending sentence.")
    if op == "revise":
        s.update(phase="read", pending=one_sentence(args))
        del s["ticket"]
        return {"phase": "read"}
    if op == "finish" and s["part"]:
        raise Stop("For a source file, use next. It finishes at end of input.")
    s["draft"] += s.pop("join") + s.pop("pending")
    del s["ticket"]
    s["phase"] = "write"
    if op == "next" and s["part"]:
        s["part"] += 1
        if not db.execute("SELECT 1 FROM units WHERE rowid=?", (s["part"],)).fetchone():
            s["phase"] = "done"
    if op == "finish":
        s["phase"] = "done"
    return current(db, s)


def run(args):
    if args.op == "start":
        return start(args)
    if not re.fullmatch(r"[a-z0-9_]+", args.session):
        raise Stop("Invalid session ID.")
    path = directory() / f"causal-write-{args.session}.db"
    if path.is_symlink() or not path.is_file():
        raise Stop("Session not found. Check the ID.")
    db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            state = json.loads(db.execute("SELECT state FROM run").fetchone()[0])
            if args.op == "clean":
                if state["phase"] != "done":
                    raise Stop("Session still in progress.")
                path.unlink()
                return {"removed": True}
            result = apply(db, state, args)
            if args.op != "show":
                db.execute("UPDATE run SET state=?", (json.dumps(state, ensure_ascii=False),))
            return result
    finally:
        db.close()


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="op", required=True)
    init = sub.add_parser("start", help="Stage text privately. No content in the response.")
    mode = init.add_mutually_exclusive_group(required=True)
    mode.add_argument("input", nargs="?", help="UTF-8 file, or - for stdin")
    mode.add_argument("--blank", action="store_true", help="Write from a topic alone")
    init.add_argument("--lines", action="store_true", help="Use pre-separated source units, one per line")
    for op, hint in {
        "show": "See the current source unit and accepted draft",
        "write": "Propose one sentence, or - for stdin",
        "read": "Reread only the draft through the proposed sentence",
        "revise": "Replace the proposed sentence and invalidate its reread",
        "next": "Accept and reveal one new unit, or finish at EOF",
        "more": "Accept and stay with the same source unit",
        "finish": "Accept the final sentence in a blank session",
        "clean": "Remove a completed session after delivery",
    }.items():
        p = sub.add_parser(op, help=hint)
        p.add_argument("session")
        if op in ("revise", "next", "more", "finish"):
            p.add_argument("ticket", help="Returned by read for this sentence")
        if op in ("write", "revise"):
            p.add_argument("text")
        if op == "write":
            sep = p.add_mutually_exclusive_group()
            sep.add_argument("--paragraph", action="store_true")
            sep.add_argument("--line", action="store_true")
    return cli


if __name__ == "__main__":
    try:
        print(json.dumps(run(parser().parse_args()), ensure_ascii=False))
    except Stop as exc:
        print(json.dumps({"error": str(exc)}))
        sys.exit(2)
    except (OSError, UnicodeError, sqlite3.Error) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}. Check the input, session ID and temporary storage."}))
        sys.exit(1)
