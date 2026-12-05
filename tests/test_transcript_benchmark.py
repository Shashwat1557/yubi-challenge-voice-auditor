import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from src.audit import audit
from src.transcript_benchmark import SCENARIOS, generate, verify


class TranscriptBenchmarkTests(unittest.TestCase):
    def test_all_calls_have_two_speakers_and_match_script_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            calls, labels = folder / "calls.jsonl", folder / "labels.jsonl"
            result = generate(calls, labels, 200, 42)
            self.assertEqual(set(SCENARIOS), set(result["scenarios"]))
            total_turns = 0
            for line in calls.read_text().splitlines():
                turns = json.loads(line)["transcript"]
                self.assertEqual({t["speaker"] for t in turns}, {"agent", "caller"})
                total_turns += len(turns)
            self.assertEqual(total_turns, result["transcript_turns"])
            summary = asyncio.run(audit(calls, folder))
            self.assertEqual(summary["accepted_calls"], 200)
            verify(labels, folder / "findings.jsonl")
