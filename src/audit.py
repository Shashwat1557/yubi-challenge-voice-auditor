"""Run from the repository root with python3 -m src.audit."""
import argparse
import asyncio
from collections import Counter, defaultdict
import json
from pathlib import Path
import sqlite3
import tempfile

from .policies import History, evaluate, native_cues, nemo_checker
from .records import DEFAULT, ROOT, load_config, normalize


def dump(stream, value):
    stream.write(json.dumps(value, ensure_ascii=True) + "\n")


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON field")
    return obj


def ingest(db, lines, errors, totals):
    db.executescript("""
        CREATE TABLE calls(id TEXT PRIMARY KEY, recipient TEXT, seq INTEGER, body TEXT);
        CREATE INDEX chronology ON calls(recipient,seq,id);
        CREATE TABLE owners(id TEXT, call TEXT, PRIMARY KEY(id,call));
        CREATE TABLE rejected(id TEXT PRIMARY KEY);
    """)
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        totals["input_rows"] += 1
        call = None
        try:
            call = json.loads(line, object_pairs_hook=unique_fields)
            ids = normalize(call)
            body = json.dumps(call, sort_keys=True)
            cid = call["call_id"]
            existing = db.execute("SELECT body FROM calls WHERE id=?", (cid,)).fetchone()
            if existing:
                if existing[0] != body:
                    raise ValueError("conflicting call duplicate")
                totals["replayed_rows"] += 1
                continue
            db.execute("INSERT INTO calls VALUES(?,?,?,?)",
                       (cid, call["recipient_id"], call["recipient_sequence"], body))
            db.executemany("INSERT INTO owners VALUES(?,?)", ((eid, cid) for eid in ids))
        except (ValueError, RecursionError) as exc:
            totals["invalid_rows"] += 1
            if isinstance(call, dict) and isinstance(call.get("call_id"), str):
                db.execute("INSERT OR IGNORE INTO rejected VALUES(?)", (call["call_id"],))
            reason = "malformed JSON" if isinstance(exc, json.JSONDecodeError) else str(exc)
            dump(errors, {"line": number, "error": reason[:120]})
    db.execute("""INSERT OR IGNORE INTO rejected SELECT call FROM owners
                  WHERE id IN (SELECT id FROM owners GROUP BY id HAVING count(*)>1)""")
    for (cid,) in db.execute("SELECT id FROM rejected ORDER BY id"):
        dump(errors, {"call_id": cid, "error": "call rejected"})
    db.commit()


async def audit(source, output, config=DEFAULT, engine="native"):
    policies = load_config(config)
    checker = nemo_checker() if engine == "nemo" else native_cues
    source, output = Path(source), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    names = ("errors.jsonl", "findings.jsonl", "summary.json")
    if any((output / name).resolve() in (source.resolve(), Path(config).resolve()) for name in names):
        raise ValueError("output would replace an input file")
    totals = dict.fromkeys(("input_rows", "invalid_rows", "replayed_rows", "accepted_calls",
                            "rejected_call_ids", "findings"), 0)
    counts = defaultdict(Counter)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        stage = Path(temp)
        db = sqlite3.connect(stage / "records.sqlite")
        try:
            with source.open(encoding="utf-8") as lines, (stage / names[0]).open("w") as errors:
                ingest(db, lines, errors, totals)
            totals["rejected_call_ids"] = db.execute("SELECT count(*) FROM rejected").fetchone()[0]
            previous = None
            query = """SELECT c.body, count(*) OVER (PARTITION BY recipient,seq),
                       r.id IS NOT NULL FROM calls c LEFT JOIN rejected r ON c.id=r.id
                       ORDER BY recipient,seq,c.id"""
            with (stage / names[1]).open("w") as findings:
                for body, siblings, rejected in db.execute(query):
                    call = json.loads(body)
                    if call["recipient_id"] != previous:
                        history, last_start = History(), ""
                        previous = call["recipient_id"]
                    if rejected:
                        history.uncertain = history.uncertain or call["call_id"]
                        continue
                    events = call["events"]
                    time = call["started_at"]
                    ambiguous = siblings > 1 or time < last_start
                    last_start = max(time, last_start)
                    seq, ended = 0, False
                    for event in events:
                        ambiguous |= ended or event["timestamp"] < time or event["seq"] == seq
                        seq, time = event["seq"], event["timestamp"]
                        ended = event["type"] == policies["P3"]["end"]
                    turns = call.get("transcript", [])
                    cues = await checker(turns, policies) if turns else {"P2": None, "P3": None}
                    for finding in evaluate(call, policies, history, cues, ambiguous):
                        dump(findings, finding)
                        counts[finding["policy_id"]][finding["status"]] += 1
                        totals["findings"] += 1
                    totals["accepted_calls"] += 1
        finally:
            db.close()
        summary = {**totals, "cue_engine": engine, "policy_version": 1,
                   "history_scope": "input_window", "by_policy": dict(counts)}
        (stage / names[2]).write_text(json.dumps(summary, indent=2) + "\n")
        for name in names:
            (stage / name).replace(output / name)
    return summary


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path, nargs="?", default=ROOT / "tests/fixtures/calls.jsonl")
    cli.add_argument("--output", type=Path, default=Path("results"))
    cli.add_argument("--config", type=Path, default=DEFAULT)
    cli.add_argument("--engine", choices=["native", "nemo"], default="native")
    args = cli.parse_args()
    try:
        print(json.dumps(asyncio.run(audit(args.input, args.output, args.config, args.engine)), indent=2))
    except (ValueError, ImportError, OSError) as exc:
        cli.exit(2, f"audit failed: {exc}\n")


if __name__ == "__main__":
    main()
