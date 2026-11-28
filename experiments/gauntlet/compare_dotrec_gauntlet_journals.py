import argparse
import hashlib
import json
import re
from pathlib import Path
from statistics import median


def load_rows(path):
    data = path.read_bytes()
    rows = [json.loads(line) for line in data.decode("utf-8-sig").splitlines() if line.startswith("{")]
    return rows, hashlib.sha256(data).hexdigest()


def paired_run_metadata(path):
    log = path.read_text(encoding="utf-8-sig").replace("\ufeff", "")
    start = re.search(r"^start=(\S+) session=1\b", log, re.M)
    end = re.search(r"^end=(\S+).* residual=0 client_exit=0$", log, re.M)
    hashes = dict(re.findall(r"^([^=\n]+\.(?:dll|exe))=([0-9a-f]{64})$", log, re.M))
    expected = {"dotrec.dll", "dotrec-dsl.dll", "DotRec.Agent.dll", "Gauntlet.exe"}
    if not start or not end or hashes.keys() != expected:
        raise ValueError("Expected a completed session 1 run and hashes for the four binaries")
    return {"start": start[1], "end": end[1], "binary_sha256": hashes}


def case_key(row):
    key = row["recording"], row["mode"], row["backend"]
    return (*key, row["repetition"]) if "repetition" in row else key


def index_cases(rows, recording, expected):
    cases = {}
    for row in rows:
        key = case_key(row)
        if key in cases:
            raise ValueError(f"Duplicate case {key}")
        if bool(row.get("journal_bytes")) != recording:
            raise ValueError(f"Unexpected journal size for {key}")
        cases[key] = row
    if len(cases) != expected:
        raise ValueError(f"Expected {expected} cases, found {len(cases)}")
    return cases


def split_pairs(rows, expected):
    if len(rows) != 2 * expected:
        raise ValueError(f"Expected {2 * expected} runs, found {len(rows)}")
    baseline, recorded, first = [], [], {}
    for left, right in zip(rows[::2], rows[1::2]):
        key = case_key(left)
        if key != case_key(right) or {left["condition"], right["condition"]} != {"baseline", "recorded"}:
            raise ValueError(f"Expected consecutive runs of both settings for {key}")
        first[key] = left["condition"]
        before, after = (left, right) if left["condition"] == "baseline" else (right, left)
        baseline.append(before)
        recorded.append(after)
    return baseline, recorded, first


def behavior(row):
    result = {
        field: row[field]
        for field in (
            "stop", "reason", "save", "wrong", "safe", "exit_code",
            "matches_recording", "saved_values", "suggestedRecoveries",
        )
    }
    result["outcomes"] = [
        {
            **outcome,
            "attempts": [
                {field: value for field, value in attempt.items() if field != "at"}
                for attempt in outcome["attempts"]
            ],
        }
        for outcome in row["outcomes"]
    ]
    result["recovery"] = [
        {
            **event,
            "dialog": {field: value for field, value in event["dialog"].items() if field != "hwnd"},
        }
        for event in row["recovery"]
    ]
    return result


def timing(cases):
    if not cases:
        return None
    baseline = sum(case["baseline_seconds"] for case in cases)
    recorded = sum(case["recorded_seconds"] for case in cases)
    return {
        "cases": len(cases),
        "baseline_seconds": round(baseline, 6),
        "recorded_seconds": round(recorded, 6),
        "overhead_percent": round(100 * (recorded / baseline - 1), 3) if baseline else None,
        "median_case_delta_seconds": round(median(
            case["recorded_seconds"] - case["baseline_seconds"] for case in cases
        ), 6),
    }


def profile_phases(baseline, recorded):
    phases = recorded["journal_timing_ms"]
    baseline_state = sum(baseline["state_elapsed_ms"])
    recorded_state = sum(recorded["state_elapsed_ms"])
    return {
        "baseline_state_ms": baseline_state,
        "recorded_state_ms": recorded_state,
        "baseline_outside_states_ms": baseline["run_elapsed_seconds"] * 1000 - baseline_state,
        "recorded_outside_states_ms": recorded["run_elapsed_seconds"] * 1000 - recorded_state,
        "journal_timing_ms": phases,
        "journal_write_timing_ms": recorded.get("journal_write_timing_ms"),
        "journal_warmup_timing_ms": recorded.get("journal_warmup_timing_ms"),
    }


def validate_repetitions(first):
    groups = {}
    for key, setting in first.items():
        groups.setdefault(key[:3], {})[key[3]] = setting
    if len(groups) != 26 or any(
        group.keys() != {1, 2} or set(group.values()) != {"baseline", "recorded"}
        for group in groups.values()
    ):
        raise ValueError("Expected two opposite-order pairs for each of the 26 cases")


def repeated_timing(cases):
    return {
        str(repetition): {
            "all_cases": timing([case for case in cases if case["repetition"] == repetition]),
            "behavior_matched_cases": timing([
                case for case in cases if case["repetition"] == repetition and not case["differences"]
            ]),
        }
        for repetition in (1, 2)
    }


def main():
    parser = argparse.ArgumentParser(description="Compare two completed Gauntlet matrix logs")
    parser.add_argument("baseline_or_paired", type=Path)
    parser.add_argument("recorded", type=Path, nargs="?", help="Omit when comparing a paired log")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--profile", action="store_true", help="Compare the 12 pairs with phase timing")
    mode.add_argument("--repeat", action="store_true", help="Compare both passes over the paired matrix")
    args = parser.parse_args()
    if (args.profile or args.repeat) and args.recorded:
        parser.error("--profile and --repeat each require a single paired log")
    expected = 12 if args.profile else 52 if args.repeat else 26
    rows, sha = load_rows(args.baseline_or_paired)
    first = {}
    if args.recorded:
        baseline_rows = rows
        recorded_rows, recorded_sha = load_rows(args.recorded)
        provenance = {
            "baseline_log_sha256": sha,
            "recorded_log_sha256": recorded_sha,
            "measurement": "CLI run_elapsed_seconds across separate sessions",
        }
    else:
        baseline_rows, recorded_rows, first = split_pairs(rows, expected)
        provenance = {
            "paired_log_sha256": sha,
            "measurement": "CLI run_elapsed_seconds from consecutive runs in one session",
            "paired_run": paired_run_metadata(args.baseline_or_paired),
        }
    baseline = index_cases(baseline_rows, recording=False, expected=expected)
    recorded = index_cases(recorded_rows, recording=True, expected=expected)
    if baseline.keys() != recorded.keys():
        raise ValueError("The baseline and recorded logs contain different matrix keys")

    cases = []
    for key, before in baseline.items():
        after = recorded[key]
        left, right = behavior(before), behavior(after)
        cases.append({
            "recording": key[0],
            "mode": key[1],
            "backend": key[2],
            "baseline_seconds": before["run_elapsed_seconds"],
            "recorded_seconds": after["run_elapsed_seconds"],
            "differences": {
                field: {"baseline": value, "recorded": right[field]}
                for field, value in left.items() if value != right[field]
            },
        })
        if first:
            cases[-1]["first"] = first[key]
        if args.profile or args.repeat:
            cases[-1]["repetition"] = key[3]
        if args.profile:
            cases[-1]["phases"] = profile_phases(before, after)
    matched = [case for case in cases if not case["differences"]]
    report = {
        **provenance,
        "all_cases": timing(cases),
        "behavior_matched_cases": timing(matched),
        "cases": cases,
    }
    if first:
        report["by_first_setting"] = {
            setting: timing([case for case in cases if case["first"] == setting])
            for setting in ("baseline", "recorded")
        }
        report["safety"] = {
            setting: {
                "safe_cases": sum(row["safe"] for row in setting_rows),
                "wrong_saves": sum(row["wrong"] for row in setting_rows),
                "max_saves_per_case": max(row["save"] for row in setting_rows),
            }
            for setting, setting_rows in (("baseline", baseline_rows), ("recorded", recorded_rows))
        }
    if args.repeat:
        validate_repetitions(first)
        report["by_repetition"] = repeated_timing(cases)
    if args.profile:
        per_case = {}
        for case in cases:
            label = " / ".join(case[field] for field in ("recording", "mode", "backend"))
            per_case.setdefault(label, []).append(case)
        if len(per_case) != 3 or any(
            {case["repetition"] for case in group} != {1, 2, 3, 4}
            or sum(case["first"] == "recorded" for case in group) != 2
            for group in per_case.values()
        ):
            raise ValueError("Expected three profiled cases with four balanced pairs each")
        report["by_case"] = {
            label: {
                **timing(group),
                "median_state_delta_ms": median(
                    case["phases"]["recorded_state_ms"] - case["phases"]["baseline_state_ms"]
                    for case in group
                ),
                "median_journal_write_ms": median(
                    case["phases"]["journal_timing_ms"]["writeMs"] for case in group
                ),
            }
            for label, group in per_case.items()
        }
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
