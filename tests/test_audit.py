import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from src.audit import audit
from src.records import ROOT


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        fixtures = ROOT / "tests/fixtures"
        self.lines = (fixtures / "calls.jsonl").read_text().splitlines()
        self.expected = [json.loads(line) for line in (fixtures / "expected.jsonl").read_text().splitlines()]

    def run_input(self, lines):
        source = self.folder / "input.jsonl"
        source.write_text("\n".join(lines))
        summary = asyncio.run(audit(source, self.folder))
        actual = [json.loads(line) for line in (self.folder / "findings.jsonl").read_text().splitlines()]
        return summary, actual

    def test_fixture_and_retries(self):
        for lines in (self.lines, self.lines[::-1], self.lines * 2):
            summary, actual = self.run_input(lines)
            self.assertEqual(self.expected, actual)
            self.assertEqual(summary["findings"], sum(sum(v.values()) for v in summary["by_policy"].values()))
            self.assertEqual(summary["replayed_rows"], len(lines) - 12)

    def test_conflicts_and_malformed(self):
        changed = json.loads(self.lines[0])
        changed["events_complete"] = not changed["events_complete"]
        summary, actual = self.run_input(self.lines + ["{", json.dumps(changed)])
        self.assertEqual((summary["accepted_calls"], summary["invalid_rows"]), (11, 2))
        self.assertFalse(any(r["call_id"] == changed["call_id"] for r in actual))

    def test_empty(self):
        summary, actual = self.run_input([])
        self.assertEqual((summary["findings"], actual), (0, []))

    def test_contradictory_completeness_flags(self):
        call = json.loads(self.lines[0])
        call["events_complete"] = True
        raw = json.dumps(call).replace('"events_complete": true',
                                       '"events_complete": false, "events_complete": true')
        summary, findings = self.run_input([raw])
        self.assertEqual((summary["invalid_rows"], findings), (1, []))
        self.assertIn("duplicate JSON field", (self.folder / "errors.jsonl").read_text())
