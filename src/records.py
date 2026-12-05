import json
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schemas/call-v1.schema.json").read_text())
DEFAULT = ROOT / "config/policies-v1.json"


def validate(value, schema):
    kind = schema.get("type")
    if "const" in schema and (type(value) is not int or value != schema["const"]):
        raise ValueError("unsupported version")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("unknown enumeration value")
    if kind == "object":
        if not isinstance(value, dict) or set(schema["required"]) - value.keys() or value.keys() - schema["properties"].keys():
            raise ValueError("invalid object fields")
        for key, item in value.items():
            validate(item, schema["properties"][key])
    if kind == "string":
        if not isinstance(value, str) or not value:
            raise ValueError("expected nonempty string")
        if "pattern" in schema:
            if not re.fullmatch(schema["pattern"], value):
                raise ValueError("expected UTC timestamp")
            try:
                datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                raise ValueError("invalid UTC date") from None
    if kind == "boolean" and type(value) is not bool:
        raise ValueError("expected boolean")
    if kind == "integer" and (type(value) is not int or not 1 <= value <= 2**63-1):
        raise ValueError("expected positive 64-bit integer")
    if kind == "array":
        if not isinstance(value, list):
            raise ValueError("expected array")
        for item in value:
            validate(item, schema["items"])


def load_config(path):
    fields = {
        "P1": {"enabled", "disclosure", "verified"},
        "P2": {"enabled", "opt_out", "restricted_direction", "caller_cues"},
        "P3": {"enabled", "request", "resolution", "end", "caller_cues"},
    }
    config = json.loads(Path(path).read_text())
    if not isinstance(config, dict) or config.keys() != {"policy_version", "schema_version", "policies"} or any(
        type(config[k]) is not int or config[k] != 1 for k in ("schema_version", "policy_version")
    ):
        raise ValueError("invalid config version or fields")
    policies = config["policies"]
    if not isinstance(policies, dict) or policies.keys() != fields.keys():
        raise ValueError("invalid policy IDs")
    types = SCHEMA["properties"]["events"]["items"]["properties"]["type"]["enum"]
    for rule, settings in policies.items():
        if not isinstance(settings, dict) or settings.keys() != fields[rule]:
            raise ValueError("invalid policy settings")
        for key, value in settings.items():
            if key == "enabled":
                valid = type(value) is bool
            elif key == "caller_cues":
                valid = isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)
            elif key == "resolution":
                valid = isinstance(value, list) and value and all(v in types for v in value)
            elif key == "restricted_direction":
                valid = value in ("outbound", "inbound")
            else:
                valid = value in types
            if not valid:
                raise ValueError("invalid " + rule + " " + key)
    return policies


def normalize(call):
    validate(call, SCHEMA)
    events = {}
    for event in call["events"]:
        eid = event["event_id"]
        if eid in events and events[eid] != event:
            raise ValueError("conflicting event duplicate")
        events[eid] = event
    call["events"] = sorted(events.values(), key=lambda e: (e["seq"], e["event_id"]))
    ids = [call["call_id"], *events, *(t["turn_id"] for t in call.get("transcript", []))]
    if len(set(ids)) != len(ids):
        raise ValueError("conflicting source ID")
    return ids
