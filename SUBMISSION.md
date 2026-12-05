# Problem 4 – AI Voice Agent Safety & Invariant Verification

**Candidate Name:** Shashwat  
**Institution & Roll Identifier:** VIT Bhopal University | 23BCG10086  
**GitHub Repository Link:** https://github.com/Shashwat1557/yubi-challenge-voice-auditor  
**Target Commit Hash:** 0e44367f9d03cb48a59dfe0014ca0a32ea2ea134

## 1. Problem Definition

At 100,000 calls per day, a reviewer needs to know which call broke which policy and what evidence supports the finding. This prototype audits recorded batches against three assumed policies: verify identity before disclosure, honor recipient opt-outs, and honor requests for a human.

## 2. Solution Approach with usecase

1. Export one JSON record per call and run the auditor on the batch.
2. Inspect a flagged call. Recipient A opts out in call a1. When outbound call a2 starts, the finding cites a1-e3 and a2. The reviewer can reconstruct the violation across both calls.
3. Examine review cases for missing or ambiguous evidence. Structured events support repeatable decisions. Caller phrases cheaply flag possible missing events but can miss paraphrases.

## 3. User Interface Design

Run `make run` for the sample. The CLI prints totals and writes three files: per-call findings with policy, status, reason and evidence IDs; a summary with policy counts; and an input-error log. Reports omit transcript text.

## 4. System Architecture & Technical Approach

The auditor streams records into temporary SQLite tables, deduplicates replays, orders calls by recipient and source sequence, and scans each call’s ordered events. Verification is local to the call. An earlier opt-out applies to a later outbound start only when its timestamp is strictly earlier. A handoff request remains pending until transfer completion or explicit withdrawal. NeMo Guardrails can run the caller-cue check as a custom action. Inspect AI replays each recipient’s history and compares the complete findings with independent labels.

## 5. Invariants, Concurrency & Edge Conditions

Serial processing keeps recipient state consistent within a batch. Each accepted call yields one finding per enabled policy. Tests cover identical retries, reversed input, conflicting duplicates, withdrawal, transfer before request, incomplete traces, timestamp ties and deceptive speech. History starts at the batch boundary. Auditing successive batches in production would require durable opt-out state and idempotent ingestion.

## 6. Empirical Benchmarks & Performance Metrics

On 12 labeled calls, Inspect scored 8/8 recipient histories exactly, including evidence IDs (NeMo 0.24.1, Inspect 0.3.295, Python 3.12.1). Five violations comprised one disclosure, two opt-outs and two handoffs. Each policy had confirmed-violation precision and recall of 1.0 on this fixture. Six of 36 findings required review.

Three native trials on an arm64 Mac, macOS 26.6.2, CPython 3.12.7, processed 100,000 synthetic calls each. Seed 42 produced skewed recipient frequencies and mixed call lengths. Median audit time was 5.236 seconds (19,099 calls/s), with a range of 5.166–11.310 seconds. Each trial wrote 300,000 findings; 3.91% required review. Generation took 27.1–29.4 seconds separately. Raw measurements are in `benchmarks/trial-*.json`.

A separate seed-42 run put both speakers in every transcript: 100,000 calls, 50,000 recipients, 524,988 turns across eight scripts (same Mac, Python 3.12.1). The native engine took 6.413 seconds and NeMo took 7.124 seconds. Each matched 300,000 scripted policy statuses and produced identical findings, including evidence IDs. The reproducible generator and measured results are documented in the README.

## 7. Trade-Off Analysis & Scalability Limits

SQLite trades disk I/O for bounded application memory and deterministic replay. At one million calls the source-ID index, sorting and three million output rows are likely bottlenecks. This workload remains unmeasured. Profile staging and output separately, then partition by recipient so each worker retains a complete ordered history.

## 8. AI Assistance Audit Log

OpenAI ChatGPT and Codex (GPT-6 family) assisted with design, implementation, fixtures and verification. The generated parser silently accepted duplicate JSON fields. A second completeness flag could override the first and change whether a disclosure required review. Replaying an object containing both values reproduced the defect. The parser now rejects duplicate fields before evaluation. A regression test checks that the ambiguous record produces an input error and zero findings.
