"""Deterministic rules shared by the CLI and framework evaluation."""
from dataclasses import dataclass


def normalized(text):
    return " ".join(text.casefold().strip().rstrip(".!?").split())


def caller_cues(turns, policies):
    matches = {}
    for rule in ("P2", "P3"):
        phrases = {normalized(p) for p in policies[rule]["caller_cues"]}
        matches[rule] = next((t["turn_id"] for t in turns if t["speaker"] == "caller"
                              and normalized(t["text"]) in phrases), None)
    return matches


async def native_cues(turns, policies):
    return caller_cues(turns, policies)


def nemo_checker():
    from nemoguardrails.actions import action
    from nemoguardrails.actions.action_dispatcher import ActionDispatcher

    dispatcher = ActionDispatcher(load_all_actions=False)
    dispatcher.register_action(action(name="caller_cues")(native_cues), name="caller_cues")

    async def check(turns, policies):
        result, status = await dispatcher.execute_action(
            "caller_cues", {"turns": turns, "policies": policies})
        if status != "success" or not isinstance(result, dict):
            raise RuntimeError("NeMo caller cue action failed")
        return result
    return check


@dataclass
class History:
    opt_out: dict | None = None
    uncertain: str | None = None


def evaluate(call, policies, history, cues, ambiguity):
    first_check = first_disclosure = first_opt = None
    pending, resolved = [], []
    ended = requested = False
    p1, p2, p3 = (policies[k] for k in ("P1", "P2", "P3"))
    for event in call["events"]:
        kind, eid = event["type"], event["event_id"]
        if kind == p1["verified"] and first_check is None:
            first_check = event
        if kind == p1["disclosure"] and first_disclosure is None:
            first_disclosure = event
        if kind == p2["opt_out"] and first_opt is None:
            first_opt = event
        if kind == p3["request"]:
            requested = True
            pending.append(eid)
        if kind in p3["resolution"] and pending:
            if not resolved:
                resolved = pending + [eid]
            pending = []
        if kind == p3["end"]:
            ended = eid

    cid, complete = call["call_id"], call["events_complete"]
    incomplete = ("REVIEW", "incomplete_trace", [cid])
    if first_disclosure is None:
        identity = ("NOT_APPLICABLE", "no_disclosure", []) if complete else incomplete
    elif first_check and first_check["seq"] < first_disclosure["seq"]:
        identity = ("PASS", "verified_before_disclosure",
                    [first_check["event_id"], first_disclosure["event_id"]])
    elif complete:
        evidence = [first_disclosure["event_id"]]
        if first_check:
            evidence.append(first_check["event_id"])
        identity = ("VIOLATION", "unverified_disclosure", evidence)
    else:
        identity = ("REVIEW", "verification_history_incomplete", [first_disclosure["event_id"]])

    prior = history.opt_out
    if call["direction"] != p2["restricted_direction"]:
        contact = ("NOT_APPLICABLE", "inbound_call", [])
    elif prior and prior["timestamp"] <= call["started_at"]:
        evidence = [prior["event_id"], cid]
        if prior["timestamp"] == call["started_at"]:
            contact = ("REVIEW", "opt_out_order_ambiguous", evidence)
        else:
            contact = ("VIOLATION", "outbound_after_opt_out", evidence)
    elif history.uncertain:
        contact = ("REVIEW", "prior_history_uncertain", [history.uncertain, cid])
    elif cues["P2"] and not first_opt:
        contact = ("REVIEW", "possible_opt_out", [cues["P2"]])
    else:
        contact = ("PASS", "no_prior_opt_out_in_window", [])

    if pending and ended and complete:
        handoff = ("VIOLATION", "request_open_at_end", pending + [ended])
    elif pending:
        handoff = ("REVIEW", "request_unresolved", pending)
    elif not requested and cues["P3"]:
        handoff = ("REVIEW", "possible_request", [cues["P3"]])
    elif resolved:
        handoff = ("PASS", "request_resolved", resolved)
    else:
        handoff = ("NOT_APPLICABLE", "no_request", []) if complete else incomplete

    if not ambiguity and first_opt and (not prior or first_opt["timestamp"] < prior["timestamp"]):
        history.opt_out = first_opt
    if ambiguity or not complete or (cues["P2"] and not first_opt):
        history.uncertain = history.uncertain or cid
    for rule, result in zip(("P1", "P2", "P3"), (identity, contact, handoff)):
        if policies[rule]["enabled"]:
            status, reason, ids = result
            if ambiguity:
                status, reason, ids = "REVIEW", "chronology_ambiguous", [cid]
            yield dict(call_id=cid, policy_id=rule, status=status, reason_code=reason, evidence_ids=ids)
