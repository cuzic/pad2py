"""Summarize protected Gauntlet capture and replay without emitting journal values."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from check_dotrec_gauntlet_privacy import SENTINELS, journal_rows, strings
from compare_dotrec_gauntlet_journals import (
    index_cases,
    load_rows,
    paired_run_metadata,
    split_pairs,
    validate_repetitions,
)

MODES = ("strict", "regression")


def state_results(row):
    results = []
    for outcome in row["outcomes"]:
        attempts = []
        for attempt in outcome["attempts"]:
            dispatch = attempt["dispatch"]
            attempts.append({
                "path": attempt["path"],
                "dispatch": dispatch["kind"] if isinstance(dispatch, dict) else dispatch,
            })
        results.append({
            "state": outcome["state"],
            "outcome": outcome["outcome"],
            "acceptedUnverified": outcome["acceptedUnverified"],
            "attempts": attempts,
        })
    return results


def call_signature(rows, seq):
    for row in rows:
        entry = row.get("entry", {})
        item = entry.get("item")
        if not isinstance(item, dict) or item.get("seq") != seq:
            continue
        if entry["kind"] != "BackendCall":
            return {"event": entry["kind"]}
        arguments = item["args"]
        signature = {
            "event": entry["kind"],
            "purpose": item["purpose"],
            "backend": item["backend"],
            "arguments": arguments if isinstance(arguments, str) else arguments["kind"],
        }
        if signature["arguments"] in ("Resolve", "Dispatch"):
            signature["instruction"] = arguments["item1"]["kind"]
            signature["via"] = arguments["item2"]
        if signature["arguments"] == "Eval":
            expect = arguments["item"]
            signature["predicate"] = expect if isinstance(expect, str) else expect["kind"]
        response = item["result"]
        signature["response"] = response["kind"]
        if response["kind"] == "Route" and response.get("item"):
            attempt = response["item"]["attempt"]
            dispatch = attempt["dispatch"]
            signature["dispatch"] = dispatch if isinstance(dispatch, str) else dispatch["kind"]
        return signature
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture_log", type=Path)
    parser.add_argument("replay_log", type=Path)
    parser.add_argument("journals", type=Path)
    parser.add_argument("--paired", action="store_true", help="Read recorded runs from an alternating baseline/capture log")
    parser.add_argument("--repeat", action="store_true", help="Read a paired log with two passes over the matrix")
    parser.add_argument("--require-state-results", action="store_true")
    args = parser.parse_args()
    if args.repeat and not args.paired:
        parser.error("--repeat requires --paired")
    expected = 52 if args.repeat else 26
    capture = paired_run_metadata(args.capture_log)
    rows, log_sha = load_rows(args.capture_log)
    if args.paired:
        baseline, rows, first = split_pairs(rows, expected=expected)
        index_cases(baseline, recording=False, expected=expected)
        if args.repeat:
            validate_repetitions(first)
    matrix = index_cases(rows, recording=True, expected=expected)
    results, replay_sha = load_rows(args.replay_log)
    by_file = {(result["file"], result["mode"]): result for result in results}
    if len(results) != 2 * expected or len(by_file) != 2 * expected:
        parser.error(f"Expected exactly two replay results for each of the {expected} journals")

    cases = []
    failures = {mode: Counter() for mode in MODES}
    for key, row in matrix.items():
        recording, fixture, backend = key[:3]
        suffix = f"-r{key[3]}" if args.repeat else ""
        name = f"{recording}-{fixture}-{backend.replace(',', '-')}{suffix}.journal.jsonl"
        data = (args.journals / name).read_bytes()
        journal = list(journal_rows(data))
        if not journal[0].get("keyId") or row["journal_bytes"] != len(data):
            parser.error(f"Capture protection or journal size mismatch: {name}")
        if any(token in value for value in strings(journal) for token in SENTINELS):
            parser.error(f"Fixture plaintext in protected journal: {name}")
        case = {
            "recording": recording,
            "mode": fixture,
            "backend": backend,
            "journal_sha256": hashlib.sha256(data).hexdigest(),
            "journal_bytes": len(data),
            "save": row["save"],
            "wrong": row["wrong"],
            "safe": row["safe"],
            "replay": {},
        }
        if args.repeat:
            case["repetition"] = key[3]
        for mode in MODES:
            result = dict(by_file[name, mode])
            del result["file"], result["mode"]
            if result["exit"] == 0:
                if result["states"] != len(row["outcomes"]) or result["unused"] != 0:
                    parser.error(f"Replay state or dispatch count mismatch: {name} ({mode})")
                if (args.require_state_results or "state_results" in result) and (
                    result.get("state_results") != state_results(row)
                ):
                    parser.error(f"Replay outcomes or attempt sequence mismatch: {name} ({mode})")
            else:
                divergence = result.pop("divergence")
                # The raw divergence may include arguments or responses. Summarize only its type.
                kind = divergence["kind"]
                failures[mode][kind] += 1
                result["divergence"] = kind
                if kind == "ValueWithheld":
                    result["sequence"] = divergence["seq"]
                    result["call"] = call_signature(journal, divergence["seq"])
            case["replay"][mode] = result
        cases.append(case)

    print(json.dumps({
        "capture_log_sha256": log_sha,
        "replay_log_sha256": replay_sha,
        "capture": capture,
        "safe_captures": sum(case["safe"] for case in cases),
        "wrong_saves": sum(case["wrong"] for case in cases),
        "maximum_saves": max(case["save"] for case in cases),
        "fixture_plaintext_leaks_detected": 0,
        "replay_passed": {mode: len(cases) - sum(failures[mode].values()) for mode in MODES},
        "replay_failures": failures,
        "cases": cases,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
