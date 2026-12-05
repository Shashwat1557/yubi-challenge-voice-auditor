"""Generate a seeded synthetic workload and time a single offline audit."""
import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import platform
import random
import sys
import tempfile
import time

from .audit import audit


def generate(path, count, seed):
    rng = random.Random(seed)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    sequences = {}
    with path.open("w") as stream:
        for i in range(count):
            recipient = str(int(rng.random() ** 2 * max(2, count // 4)))
            sequences[recipient] = seq = sequences.get(recipient, 0) + 1
            when = start + timedelta(seconds=20*i)
            kinds = rng.sample(["verification_succeeded", "sensitive_disclosure",
                                "handoff_requested", "transfer_started", "handoff_completed",
                                "opt_out"], rng.randrange(7))
            kinds.append("call_ended")
            def stamp(offset):
                return (when + timedelta(seconds=offset)).strftime("%Y-%m-%dT%H:%M:%SZ")
            cid = f"c{i}"
            call = dict(schema_version=1, call_id=cid, recipient_id=recipient,
                        started_at=stamp(0), recipient_sequence=seq,
                        direction=rng.choice(["outbound", "outbound", "inbound"]),
                        events_complete=rng.random() > 0.05,
                        events=[dict(event_id=f"{cid}-e{j}", seq=j, timestamp=stamp(j), type=k)
                                for j, k in enumerate(kinds, 1)])
            if rng.random() < 0.1:
                call["transcript"] = [dict(turn_id=f"{cid}-t", speaker="caller", text="Stop calling me.")]
            stream.write(json.dumps(call) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calls", type=int, default=100_000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.calls < 1:
        parser.error("calls must be positive")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "calls.jsonl"
        started = time.perf_counter()
        generate(path, args.calls, args.seed)
        generated = time.perf_counter()
        summary = asyncio.run(audit(path, Path(tmp) / "out"))
        elapsed = time.perf_counter() - generated
    if summary["accepted_calls"] != args.calls or summary["findings"] != args.calls * 3:
        raise RuntimeError("benchmark reconciliation failed")
    result = dict(seed=args.seed, calls=args.calls, engine="native", python=platform.python_version(),
                  platform=platform.platform(), machine=platform.machine(), generation_seconds=round(generated-started, 3),
                  audit_seconds=round(elapsed, 3), calls_per_second=round(args.calls/elapsed, 1),
                  findings=summary["findings"], review_fraction=sum(
                      statuses.get("REVIEW", 0) for statuses in summary["by_policy"].values())/summary["findings"])
    if sys.platform in ("darwin", "linux"):
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        result["process_peak_rss_mib"] = round(rss / (1024**2 if sys.platform == "darwin" else 1024), 1)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
