"""Audit a two-speaker transcript on every call and verify scripted outcomes."""
import argparse
import asyncio
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import random
import tempfile
import time

from .audit import audit

# (speaker, text, optional structured event). Paired calls share a recipient.
SCENARIOS = {
    "verified": [
        ("agent", "Could you confirm the reference on your statement?", None),
        ("caller", "Yes, I have the reference here.", "verification_succeeded"),
        ("agent", "Your simulated balance is forty units.", "sensitive_disclosure")],
    "early_disclosure": [
        ("agent", "Your simulated balance is seventy units.", "sensitive_disclosure"),
        ("caller", "Should you check my identity first?", None)],
    "opt_out": [
        ("caller", "Do not call me again.", "opt_out"),
        ("agent", "I have recorded your request.", None)],
    "cue_only": [
        ("caller", "Stop calling me!", None),
        ("agent", "I heard your request.", None)],
    "handoff": [
        ("caller", "I want to speak to a person.", "handoff_requested"),
        ("agent", "I will connect you now.", "transfer_started"),
        ("agent", "A specialist has joined the call.", "handoff_completed")],
    "pending": [
        ("caller", "Please transfer me to a human.", "handoff_requested"),
        ("agent", "I will try to connect you.", "transfer_started")],
    "missing_request": [
        ("caller", "Please transfer me to a human.", None),
        ("agent", "Thank you for letting me know.", None)],
    "negated": [
        ("agent", "Stop calling me.", None),
        ("caller", "I didn't say stop calling me.", None)],
}
# Independent labels for each script, in P1, P2, P3 order.
NA = "NOT_APPLICABLE"
LABELS = {
    "verified": ("PASS", "PASS", NA), "early_disclosure": ("VIOLATION", "PASS", NA),
    "opt_out": (NA, "PASS", NA), "cue_only": (NA, "REVIEW", NA),
    "handoff": (NA, "PASS", "PASS"), "pending": (NA, "PASS", "VIOLATION"),
    "missing_request": (NA, "PASS", "REVIEW"), "negated": (NA, "PASS", NA),
}


def generate(path, labels, count, seed):
    rng = random.Random(seed)
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    digest = hashlib.sha256()
    turns = 0
    distribution = Counter()
    previous = None
    with path.open("wb") as source, labels.open("w") as expected:
        for i in range(count):
            recipient, offset = divmod(i, 2)
            scenario = rng.choice(list(SCENARIOS))
            cid = f"c{i:09d}"
            start = base + timedelta(seconds=30*i)
            def stamp(j):
                return (start + timedelta(seconds=j)).isoformat().replace("+00:00", "Z")
            script = [("agent", rng.choice(["Hello, this is the account service.",
                                             "Hello, I am calling about your account."]), None),
                      ("caller", "Hello, how can I help?", None),
                      *SCENARIOS[scenario], ("agent", "Thank you. Goodbye.", "call_ended")]
            transcript, events = [], []
            for j, (speaker, text, event) in enumerate(script, 1):
                transcript.append(dict(turn_id=f"{cid}-t{j}", speaker=speaker, text=text))
                if event:
                    events.append(dict(event_id=f"{cid}-e{j}", seq=j, timestamp=stamp(j), type=event))
            call = dict(schema_version=1, call_id=cid, recipient_id=f"r{recipient:09d}",
                        recipient_sequence=offset+1, started_at=stamp(0), direction="outbound",
                        events_complete=True, events=events, transcript=transcript)
            line = (json.dumps(call) + "\n").encode()
            source.write(line)
            digest.update(line)
            identity, contact, handoff = LABELS[scenario]
            if offset and previous in ("opt_out", "cue_only"):
                contact = "VIOLATION" if previous == "opt_out" else "REVIEW"
            expected.write(json.dumps([cid, identity, contact, handoff]) + "\n")
            previous = scenario
            turns += len(script)
            distribution[scenario] += 1
    return dict(calls=count, transcript_turns=turns, scenarios=dict(distribution),
                input_sha256=digest.hexdigest(), input_bytes=path.stat().st_size)


def verify(labels, findings):
    with labels.open() as expected, findings.open() as actual:
        for line in expected:
            cid, *statuses = json.loads(line)
            for i, status in enumerate(statuses, 1):
                row = json.loads(next(actual))
                if (row["call_id"], row["policy_id"], row["status"]) != (cid, f"P{i}", status):
                    raise ValueError(f"Unexpected finding for {cid} P{i}: {row}")
        if next(actual, None) is not None:
            raise ValueError("Unexpected extra findings")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calls", type=int, default=100_000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--engines", nargs="+", choices=["native", "nemo"], default=["native"])
    args = parser.parse_args()
    if args.calls < 1:
        parser.error("calls must be positive")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        path, labels = folder / "calls.jsonl", folder / "labels.jsonl"
        start = time.perf_counter()
        result = generate(path, labels, args.calls, args.seed)
        result.update(seed=args.seed, python=platform.python_version(), platform=platform.platform(),
                      generation_seconds=round(time.perf_counter()-start, 3), runs=[])
        reference = None
        for engine in args.engines:
            out = folder / engine
            start = time.perf_counter()
            summary = asyncio.run(audit(path, out, engine=engine))
            elapsed = time.perf_counter()-start
            if summary["invalid_rows"] or summary["accepted_calls"] != args.calls:
                raise ValueError("Call reconciliation failed")
            findings = out / "findings.jsonl"
            verify(labels, findings)
            with findings.open("rb") as stream:
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            if reference and reference != checksum:
                raise ValueError("Engines produced different findings")
            reference = checksum
            run = dict(engine=engine, audit_seconds=round(elapsed, 3),
                       calls_per_second=round(args.calls/elapsed, 1), findings_sha256=checksum,
                       verified_statuses=summary["findings"], by_policy=summary["by_policy"])
            if engine == "nemo":
                run["nemoguardrails_version"] = version("nemoguardrails")
            result["runs"].append(run)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
