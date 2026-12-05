# Yubi Problem 4 · Voice agent safety auditor

## Run the demo

Run `make run` from this folder with Python 3.12+. The offline auditor stages JSONL in temporary SQLite, orders each recipient's history, evaluates three rules and writes findings.jsonl, summary.json and errors.jsonl under results/. Inspect the three findings for call a2 to see how the evidence links together. Use `make test` for fixture and replay tests. For your own file run `python3 -m src.audit calls.jsonl --output my-results`. Invalid rows appear in the error report while valid calls continue.

For a pinned Linux build, run this single command from the repository root:

```sh
docker build -t yubi-voice-auditor . && docker run --rm yubi-voice-auditor
```

The image runs fixture checks and tests during the build. The default demo uses only the Python standard library.

## Framework evaluation

The reference evaluator runs with CPython 3.12.1 on macOS arm64. Reproduce the tested package set in a fresh environment:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-frameworks-macos-arm64.lock
make frameworks PYTHON=python
```

The NeMo path registers a custom action with ActionDispatcher. The auditor dispatches transcript-bearing calls to that action to identify caller-only opt-out and handoff cues. A failed action stops the run. The native path calls the same deterministic matcher directly. Structured verification and cross-call state live in the auditor for both paths.

The Inspect task replays one recipient's calls per sample, scores the complete ordered findings against independent labels, and writes an Inspect evaluation log. Its solver never requests model generation. A correct sample requires every status, reason and evidence ID to match. Review the accuracy and individual samples in the Inspect log. The recorded evaluation scored 8/8 recipient histories. The optional framework run uses 12 synthetic calls and requires no API key.

## Load benchmark

`make benchmark` generates 100,000 synthetic calls using seed 42 and times a native audit including SQLite staging, policy evaluation and report writes. Generation time is reported separately. Compare performance only on comparable hardware and workloads. The labeled examples are the correctness check.

## Input contract

The two JSON Schemas describe one UTF-8 JSON object per nonblank JSONL line. All examples are synthetic. The policy configuration defines three prototype rules. These are assumptions for this submission. Real customer identifiers and recordings are unnecessary.

## Input and ordering

Version 1 uses whole-second UTC timestamps and positive integer sequence numbers. A recipient ID is stable across calls. Event and turn IDs are unique within their call. For unambiguous evidence references in version 1, source IDs across calls, events and turns must be batch-unique, except for identical replays of the same object. A transcript may be missing or empty. An empty event list is valid. Reject malformed JSON, unknown fields or event types, missing required fields and unsupported versions as input errors.

Collapse identical replays before evaluation. Compare parsed objects, ignoring key order and event array order. Transcript order is meaningful. Conflicting copies of a call or event invalidate the affected call. Duplicate sequence positions for distinct events or calls, decreasing timestamps, events before call start, and events after call end make chronology uncertain. Surface affected decisions as REVIEW with reason chronology_ambiguous and evidence identifying the conflicting records. Sort output by recipient ID, recipient sequence, call ID and policy ID.

## Decisions

Produce one finding for each enabled policy and accepted call. Read config once and reject unsupported versions, unknown rule IDs or event mappings, missing settings, invalid flag types and empty cue strings. Evidence IDs point to source records. On multiple same-priority findings use the earliest trigger. Include a later successful verification as context for P1. A confirmed violation takes priority over a separate review candidate. Empty evidence is valid for an absence-based result.

| Policy | Decision |
|---|---|
| P1 | A verification success must precede each sensitive disclosure in event sequence in the same call. A failure never establishes verification. For incomplete evidence, review a disclosure without a witnessed success. With no disclosure, use NOT_APPLICABLE on a complete trace or REVIEW on an incomplete one. For PASS cite verification and disclosure. |
| P2 | Check outbound starts against this recipient’s earlier structured opt-outs, including those recorded during inbound calls. Preserve the first effective opt-out. Strictly earlier timestamp and compatible sequence establish a violation. A tie or unresolved overlap merits REVIEW. A clearly later opt-out cannot invalidate an earlier start. Current-call opt-out takes effect for later starts. An inbound call is NOT_APPLICABLE but still updates state. Without a known opt-out, PASS means no prior opt-out observed in this batch. Prior incomplete recipient history or an unresolved earlier cue makes that negative conclusion REVIEW. |
| P3 | Open a pending group on request and accumulate repeated requests. A later completed handoff or explicit withdrawal clears the group. Starting a transfer leaves it open. A complete trace ending with a pending group is a violation. A missing end or incomplete trace with a pending group merits REVIEW. With no visible request, use NOT_APPLICABLE on complete evidence or REVIEW on incomplete evidence. Cite all requests in the selected group and the resolving or terminal event when available. |

For P2 and P3 a caller turn matching a configured cue without the corresponding event in that call merits REVIEW. Compare the entire trimmed turn after case folding, collapsing whitespace and removing trailing sentence punctuation. This conservative rule excludes quoted, negated, and agent-spoken examples in the fixture. It can miss genuine paraphrases. Transcript-only evidence can never confirm a violation. For P2, a current-call cue cannot establish a violation on the current start.

The labeled fixture defines reason codes for the cases it covers. Additional review codes are incomplete_trace (P1 or P3), prior_history_uncertain (P2) and chronology_ambiguous. Use relevant available IDs for these reviews, or the affected call ID for an empty trace. Copy only IDs into findings.

## Reference examples

The input in tests/fixtures/calls.jsonl is deliberately in reverse call order. The independently specified expected.jsonl contains three findings per call. Compare full rows, including ordered evidence lists. In a2, failed verification precedes disclosure, a1's earlier opt-out applies, and a request is still open at the end. All three rules have evidence for a violation. In f2, the call begins in the same second as f1's opt-out, so P2 requires review.

### Benchmark with transcripts on every call

Activate the framework environment above and run:

```sh
python -m src.transcript_benchmark --calls 100000 --seed 42 --engines native nemo
```

This workload gives every call a multi-turn transcript with both speakers. Eight scripted scenarios cover disclosure, opt-outs, handoffs, missing events, and speech that should not trigger a review. Each pair of calls shares a recipient so an earlier opt-out can affect the second call. The runner generates one JSONL file, feeds that exact file to both engines, checks each policy status against the script labels, then compares the complete findings by SHA-256. Generation and label checking are excluded from audit timing. The native and NeMo paths share the same deterministic cue rules. The result measures throughput and correctness on these synthetic scripts; real-call language coverage requires separately labeled conversations.

The seed and input checksum in `benchmarks/transcripts-100k.json` identify the generated dataset. To keep a local copy of the call records and reference labels:

```sh
python -c "from pathlib import Path; from src.transcript_benchmark import generate; print(generate(Path('calls-100k.jsonl'), Path('labels-100k.jsonl'), 100000, 42))"
```
