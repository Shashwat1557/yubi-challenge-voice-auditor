"""Inspect scores each recipient's entire batch, including cross-call findings."""
import json
from pathlib import Path
from collections import defaultdict
from tempfile import TemporaryDirectory

from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from inspect_ai.model import ModelOutput
from inspect_ai.scorer import Score, accuracy, scorer, stderr
from inspect_ai.solver import solver

from src.audit import audit
from src.records import ROOT


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@solver
def replay(engine):
    async def solve(state, generate):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            path = folder / "input.jsonl"
            path.write_text(state.input_text)
            await audit(path, folder, engine=engine)
            state.output = ModelOutput.from_content("auditor", json.dumps(rows(folder / "findings.jsonl")))
        return state
    return solve


@scorer(metrics=[accuracy(), stderr()])
def exact_findings():
    async def score(state, target):
        matches = json.loads(state.output.completion) == json.loads(target.text)
        return Score(value="C" if matches else "I")
    return score


@task
def voice_safety(engine: str = "nemo"):
    if engine not in ("native", "nemo"):
        raise ValueError("unknown engine")
    fixtures = ROOT / "tests/fixtures"
    grouped, targets, owners = defaultdict(list), defaultdict(list), {}
    for call in rows(fixtures / "calls.jsonl"):
        owners[call["call_id"]] = call["recipient_id"]
        grouped[call["recipient_id"]].append(json.dumps(call))
    for row in rows(fixtures / "expected.jsonl"):
        targets[owners[row["call_id"]]].append(row)
    samples = [Sample(id=r, input="\n".join(grouped[r]), target=json.dumps(targets[r]))
               for r in sorted(grouped)]
    return Task(dataset=samples, solver=replay(engine), scorer=exact_findings())
