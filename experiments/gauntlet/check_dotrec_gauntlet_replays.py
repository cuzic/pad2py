"""Verify Gauntlet journals against the run log and their original graph inputs."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from compare_dotrec_gauntlet_journals import (
    index_cases,
    load_rows,
    paired_run_metadata,
    split_pairs,
    validate_repetitions,
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(cli, mode, journal, graph, metadata, state_count):
    command = ["dotnet", str(cli), "replay", str(journal), "--graph", str(graph), "--verify"]
    if mode == "strict":
        command.append("--strict")
    if metadata["acceptUnverified"]:
        command.append("--accept-unverified")
    for name, value in metadata["variables"].items():
        command.extend(["--var", f"{name}={value}"])
    run = subprocess.run(command, text=True, encoding="utf-8", capture_output=True, timeout=30)
    try:
        result = json.loads(run.stdout)
    except ValueError:
        result = {}
    divergence = result.get("divergence")
    states = len(result.get("outcomes", []))
    unused = result.get("unusedDispatches")
    passed = run.returncode == 0 and divergence is None and states == state_count and unused == []
    if not passed:
        print(f"{journal.name} {mode} failed\n{run.stderr}{run.stdout}", file=sys.stderr)
    return {
        "exit": run.returncode,
        "divergence": divergence["kind"] if divergence else None,
        "states": states,
        "unused_dispatches": len(unused) if unused is not None else None,
        "passed": passed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path, help="Completed --paired --repeat Windows run log")
    parser.add_argument("journals", type=Path, help="Copy of the Windows payload's journals directory")
    parser.add_argument("graphs", type=Path, help="Directory containing the original Gauntlet IR graphs")
    parser.add_argument("recording_cli", type=Path, help="Path to the CLI DLL used during capture")
    parser.add_argument("regression_cli", type=Path, help="Path to the candidate CLI DLL")
    args = parser.parse_args()

    run = paired_run_metadata(args.log)
    rows, log_sha = load_rows(args.log)
    baseline, recorded, first = split_pairs(rows, expected=52)
    index_cases(baseline, recording=False, expected=52)
    cases_by_key = index_cases(recorded, recording=True, expected=52)
    validate_repetitions(first)
    for path, name in (
        (args.recording_cli, "dotrec.dll"),
        (args.recording_cli.with_name("dotrec-dsl.dll"), "dotrec-dsl.dll"),
    ):
        if digest(path) != run["binary_sha256"][name]:
            parser.error(f"Capture binary differs from the run log: {path}")

    modes = {"strict": args.recording_cli, "regression": args.regression_cli}
    cases = []
    paths = []
    for key, row in cases_by_key.items():
        recording, fixture, backend, repetition = key
        journal = args.journals / f"{recording}-{fixture}-{backend.replace(',', '-')}-r{repetition}.journal.jsonl"
        metadata = row["replay_case"]
        graph = args.graphs / metadata["graph"]
        length = journal.stat().st_size
        if length != row["journal_bytes"] or digest(graph) != metadata["graphSha256"]:
            parser.error(f"Journal size or graph hash differs from the run log: {key}")
        paths.append(journal)
        cases.append({
            "recording": recording,
            "mode": fixture,
            "backend": backend,
            "repetition": repetition,
            "journal": {"sha256": digest(journal), "bytes": length},
            "replay": {
                mode: replay(cli, mode, journal, graph, metadata, len(row["outcomes"]))
                for mode, cli in modes.items()
            },
        })
    stats = subprocess.run(
        ["dotnet", str(args.recording_cli), "journal-stats", *map(str, paths)],
        text=True, encoding="utf-8", capture_output=True, timeout=30, check=True,
    )
    sizes = json.loads(stats.stdout)
    if sizes["totalBytes"] != sum(case["journal"]["bytes"] for case in cases):
        parser.error("Journal size total differs from the captured files")
    passed = {mode: sum(case["replay"][mode]["passed"] for case in cases) for mode in modes}
    print(json.dumps({
        "log_sha256": log_sha,
        "run": run,
        "regression_binary_sha256": {
            path.name: digest(path)
            for path in (args.regression_cli, args.regression_cli.with_name("dotrec-dsl.dll"))
        },
        "cases": cases,
        "journal_stats": sizes,
        "replay_passed": passed,
    }, ensure_ascii=False, indent=2))
    return int(any(count != len(cases) for count in passed.values()))


if __name__ == "__main__":
    raise SystemExit(main())
