"""Learn and replay a Gauntlet save postcondition using the app's own ledger."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from experiments.gauntlet.score import parse_count_rows


@dataclass(frozen=True)
class ExpectSave:
    value: str


@dataclass(frozen=True)
class Observation:
    saved: tuple[str, ...]
    wrong: int


def rows(data: bytes) -> list[str]:
    if data and not data.endswith(b"\n"):
        raise ValueError("Incomplete Gauntlet ledger")
    return data.decode("utf-8-sig").splitlines()


def observe(before: bytes | None, after: bytes | None) -> Observation | None:
    """Examine only events appended during an isolated trial."""
    if before is None or after is None or not after.startswith(before):
        return None
    try:
        prior = rows(before)
        subsequent = rows(after)
        saved_before, _, wrong_before = parse_count_rows(line.split("\t") for line in prior)
        saved_after, _, wrong_after = parse_count_rows(line.split("\t") for line in subsequent)
    except ValueError:
        return None
    return Observation(tuple(saved_after[len(saved_before):]), wrong_after - wrong_before)


def learn(samples: list[tuple[bytes, dict]]) -> ExpectSave:
    values = set()
    for ledger, report in samples:
        observation = observe(b"", ledger)
        if (
            report.get("designer_idle") is not True or report.get("errors") != []
            or report.get("events") != rows(ledger)
            or observation is None or observation.wrong or len(observation.saved) != 1
        ):
            raise ValueError("A reference PAD run must finish and independently record exactly one save")
        values.add(observation.saved[0])
    if len(values) != 1:
        raise ValueError("Reference PAD runs must agree on the saved value")
    return ExpectSave(values.pop())


def bind_saved_input(reference: ExpectSave, *, reference_input: str, planned_input: str) -> ExpectSave:
    """Bind the saved-input candidate only if PAD's reference save supports it."""
    if reference.value != reference_input:
        raise ValueError("The PAD reference did not save the planned input")
    return ExpectSave(planned_input)


def bind_from_native_runs(samples: list[tuple[bytes, dict]], *, planned_input: str) -> ExpectSave:
    """Require the saved-input hypothesis to hold across distinct fresh PAD runs."""
    inputs = set()
    for ledger, report in samples:
        reference = learn([(ledger, report)])
        value = report.get("input_after")
        commits = report.get("eventpipe_events")
        if (
            report.get("eventpipe_ready_before_run") is not True or report.get("input_before") != ""
            or value != reference.value or not isinstance(commits, list) or len(commits) != 1
            or not isinstance(commits[0], dict) or commits[0].get("value") != value
            or commits[0].get("count") != 1
        ):
            raise ValueError("Fresh PAD UIA, EventPipe and ledger observations did not agree")
        inputs.add(value)
    if len(inputs) < 2:
        raise ValueError("Use at least two distinct PAD inputs")
    if planned_input in inputs:
        raise ValueError("The validation input must differ from the PAD reference inputs")
    return ExpectSave(planned_input)


def read_native_archive(path: Path) -> tuple[bytes, dict]:
    with ZipFile(path) as archive:
        return archive.read("reported-count.tsv"), json.loads(archive.read("report.json"))


def verdict(expected: ExpectSave, observation: Observation | None) -> str:
    if observation is None:
        return "unobserved"
    if observation.wrong or len(observation.saved) > 1:
        return "refuted"
    if not observation.saved:
        return "unobserved"
    return "confirmed" if observation.saved == (expected.value,) else "refuted"


def read_ledger(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def record(expected, observation, dispatch: str) -> dict:
    return {
        "version": 1,
        "expected": asdict(expected),
        "observation": asdict(observation) if observation is not None else None,
        "dispatch": dispatch,
        "verdict": verdict(expected, observation),
    }


def replay(entry: dict) -> str:
    if entry["version"] != 1:
        raise ValueError("Unknown oracle record version")
    data = entry["observation"]
    fact = None if data is None else Observation(tuple(data["saved"]), data["wrong"])
    result = verdict(ExpectSave(**entry["expected"]), fact)
    if result != entry["verdict"]:
        raise ValueError("Oracle verdict diverged")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archives", type=Path, nargs="+")
    args = parser.parse_args()
    samples = [read_native_archive(path) for path in args.archives]
    print(json.dumps({
        "oracle": asdict(learn(samples)),
        "sources": {path.name: sha256(sample[0]).hexdigest() for path, sample in zip(args.archives, samples)},
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
