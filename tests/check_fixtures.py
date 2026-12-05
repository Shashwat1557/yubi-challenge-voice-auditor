"""Check the phase-one examples independently of any auditor."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def records(name):
    path = ROOT / "tests" / "fixtures" / name
    return [json.loads(line) for line in path.read_text().splitlines()]


def main():
    calls = records("calls.jsonl")
    labels = records("expected.jsonl")
    config = json.loads((ROOT / "config/policies-v1.json").read_text())
    schema = json.loads((ROOT / "schemas/call-v1.schema.json").read_text())
    allowed = schema["properties"]["events"]["items"]["properties"]["type"]["enum"]
    owners = {}
    for call in calls:
        assert set(schema["required"]) <= call.keys()
        ids = [call["call_id"]]
        for event in call["events"]:
            assert event["type"] in allowed
            ids.append(event["event_id"])
        ids.extend(turn["turn_id"] for turn in call.get("transcript", []))
        for identifier in ids:
            assert identifier not in owners, identifier
            owners[identifier] = call["recipient_id"]

    expected_keys = {(c["call_id"], p) for c in calls for p in config["policies"]}
    actual_keys = [(r["call_id"], r["policy_id"]) for r in labels]
    assert len(actual_keys) == len(expected_keys) and set(actual_keys) == expected_keys
    statuses = {"PASS", "VIOLATION", "REVIEW", "NOT_APPLICABLE"}
    for rule in config["policies"]:
        assert {r["status"] for r in labels if r["policy_id"] == rule} == statuses
    for row in labels:
        for identifier in row["evidence_ids"]:
            assert owners[identifier] == owners[row["call_id"]], identifier
        if row["status"] in {"VIOLATION", "REVIEW"}:
            assert row["evidence_ids"]
    print(f"{len(calls)} calls, {len(labels)} labels, all integrity checks passed")


if __name__ == "__main__":
    main()
