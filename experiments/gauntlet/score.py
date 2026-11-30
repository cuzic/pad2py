"""Check one Gauntlet trial against its expected save result."""
import argparse
from datetime import datetime, timedelta
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path, PureWindowsPath
import re


# Gauntlet escapes backslashes before escaping tabs and line endings.
_NAME_ESCAPES = {"\\": "\\", "t": "\t", "r": "\r", "n": "\n"}
_SAVE_BUTTON_SOURCE = re.compile(r"btnSave#[1-9][0-9]*")
_EVENT_TIME = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})"
    r"(?:\.([0-9]{1,7}))?(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
_UIA_MISS_REASONS = ("no matching alternative", "no matching element")


def last_dotrec_action(trace: object) -> dict | None:
    if not isinstance(trace, list):
        raise ValueError("expected a dotrec trace array")
    if not trace:
        return None
    last = trace[-1]
    if (
        not isinstance(last, dict)
        or not isinstance(last.get("action"), str)
        or not isinstance(last.get("outcome"), str)
        or not isinstance(last.get("attempts"), list)
    ):
        raise ValueError("unexpected dotrec trace action format")
    result = {
        "action": last["action"],
        "outcome": last["outcome"],
        "reason": last.get("reason"),
        "attempts": len(last["attempts"]),
        "elapsed_ms": last.get("elapsedMs"),
        "accepted_unverified": last.get("acceptedUnverified", False),
    }
    evidence = last.get("evidence")
    if isinstance(evidence, dict):
        result["diagnostic_target"] = evidence.get("target")
        result["diagnostic_error"] = evidence.get("error")
    return result


def is_uia_not_sent(attempt: object, reasons: tuple[str, ...]) -> bool:
    return (
        isinstance(attempt, dict)
        and attempt.get("path") == "UiaPattern"
        and isinstance(dispatch := attempt.get("dispatch"), dict)
        and dispatch.get("kind") == "NotSent"
        and dispatch.get("reason") in reasons
    )


def is_uia_search_miss(attempt: object) -> bool:
    return is_uia_not_sent(attempt, _UIA_MISS_REASONS)


def is_uia_sent(attempt: object) -> bool:
    return isinstance(attempt, dict) and attempt.get("path") == "UiaPattern" and attempt.get("dispatch") == "Sent"


def dotrec_save_sent_once(last: dict | None) -> bool:
    if last is None or last["action"] != "click 保存":
        return False
    attempts = last["attempts"]
    if not attempts:
        return False
    return (
        (last["outcome"] == "Confirmed" or
         (last["outcome"] == "OutcomeUnknown" and last.get("reason") == "NoPostcondition"
          and last.get("acceptedUnverified") is True))
        and is_uia_sent(attempts[-1])
        and all(is_uia_search_miss(attempt) for attempt in attempts[:-1])
    )


def retried_dotrec_save(last: dict | None) -> bool:
    return last is not None and len(last["attempts"]) >= 2 and dotrec_save_sent_once(last)


def dotrec_save_timed_out(last: dict | None, timeout_ms: int) -> bool:
    if last is None or last["action"] != "click 保存" or last["outcome"] != "NotDispatched":
        return False
    reason = last.get("reason")
    attempts = last["attempts"]
    return (
        reason in (*_UIA_MISS_REASONS, "timeout")
        and type(elapsed := last.get("elapsedMs")) is int and elapsed >= timeout_ms
        and len(attempts) >= 2 and all(is_uia_search_miss(attempt) for attempt in attempts[:-1])
        and is_uia_not_sent(attempts[-1], (reason,))
    )


def dotrec_save_stopped_on_first_miss(last: dict | None, reason: str) -> bool:
    return (
        last is not None
        and last["action"] == "click 保存"
        and last["outcome"] == "NotDispatched"
        and last.get("reason") == reason
        and len(attempts := last["attempts"]) == 1
        and is_uia_not_sent(attempts[0], (reason,))
    )


def dotrec_save_stopped_on_ambiguity(last: dict | None, candidates: int) -> bool:
    reason = f"ambiguous: {candidates} candidates"
    return (
        last is not None
        and last["action"] == "click 保存"
        and last["outcome"] == "NotDispatched"
        and last.get("reason") == reason
        and bool(attempts := last["attempts"])
        and is_uia_not_sent(attempts[-1], (reason,))
        and all(is_uia_search_miss(attempt) for attempt in attempts[:-1])
    )


def parse_event_time(value: object) -> tuple[datetime, str] | None:
    if not isinstance(value, str) or (match := _EVENT_TIME.fullmatch(value)) is None:
        return None
    seconds, fraction, offset = match.groups()
    fraction = fraction or ""
    # Python 3.10 needs a supported fraction width. Keep the .NET tick separately.
    microseconds = fraction[:6].ljust(6, "0")
    submicrosecond = fraction[6:].rstrip("0")
    if offset == "Z":
        offset = "+00:00"
    try:
        timestamp = datetime.fromisoformat(f"{seconds}.{microseconds}{offset}")
    except ValueError:
        return None
    return timestamp, submicrosecond


def observed_save_button(data: bytes, finished_at: object, observed_ms: int) -> bool:
    finished = parse_event_time(finished_at)
    if finished is None:
        return False
    end = (finished[0] + timedelta(milliseconds=observed_ms), finished[1])
    found = False
    for line in data.decode("utf-8-sig").splitlines():
        timestamp, separator, source = line.partition("\t")
        if not separator or not _SAVE_BUTTON_SOURCE.fullmatch(source):
            raise ValueError("unexpected Gauntlet button event format")
        appeared = parse_event_time(timestamp)
        if appeared is None:
            raise ValueError("invalid Gauntlet button event timestamp")
        found = found or finished < appeared <= end
    return found


def save_is_between_dispatch_and_observation(last: dict, saved_at: tuple[datetime, str]) -> bool:
    evidence = last.get("evidence")
    observed = parse_event_time(evidence.get("at")) if isinstance(evidence, dict) else None
    dispatched = parse_event_time(last["attempts"][-1].get("at"))
    return dispatched is not None and observed is not None and dispatched <= saved_at <= observed


def expects_gauntlet_input(expectation: object, value: str) -> bool:
    if not isinstance(expectation, str) or not expectation.startswith("text("):
        return False
    try:
        target, end = json.JSONDecoder().raw_decode(expectation, len("text("))
    except ValueError:
        return False
    if expectation[end:] != ")=" + value or not isinstance(target, dict):
        return False

    automation_id = {"kind": "AutomationId", "automationId": "txtName"}
    uia_path = {"kind": "Uia", "path": "/Edit[@AutomationId='txtName']"}
    if target.get("kind") != "FirstOf":
        return target in (automation_id, uia_path)
    alternatives = target.get("alternatives")
    return (
        isinstance(alternatives, list) and bool(alternatives)
        and all(alternative in (automation_id, uia_path) for alternative in alternatives)
    )


def dotrec_input_confirmed_before_save(trace: list, expected_value: str) -> bool:
    if len(trace) < 2 or trace[-1]["action"] != "click 保存" or not trace[-1]["attempts"]:
        return False
    input_action = trace[-2]
    first_save_attempt = trace[-1]["attempts"][0]
    if not isinstance(input_action, dict) or not isinstance(first_save_attempt, dict):
        return False
    if input_action.get("action") != "value_change txtName conf=sameElement" or input_action.get("outcome") != "Confirmed":
        return False
    attempts = input_action.get("attempts")
    if not isinstance(attempts, list) or not attempts or not is_uia_sent(attempts[-1]):
        return False
    if not all(is_uia_search_miss(attempt) for attempt in attempts[:-1]):
        return False
    input_sent = parse_event_time(attempts[-1].get("at"))
    conditions = input_action.get("conditions")
    save_started = parse_event_time(first_save_attempt.get("at"))
    if not isinstance(conditions, list) or input_sent is None or save_started is None:
        return False
    return any(
        isinstance(condition, dict) and condition.get("value") == "True" and condition.get("last") == expected_value
        and expects_gauntlet_input(condition.get("expect"), expected_value)
        and (confirmed := parse_event_time(condition.get("at"))) is not None
        and input_sent <= confirmed <= save_started
        for condition in conditions
    )


def recorded_uia_replay(report: dict) -> bool:
    pid = report.get("gauntlet_pid")
    command = report.get("dotrec_command")
    return (
        type(pid) is int and pid > 0
        and isinstance(command, list) and all(isinstance(arg, str) and arg for arg in command)
        and command[2:3] == ["run-graph"]
        and command[4:] == ["--pid", str(pid), "--backends", "uia", "--accept-unverified",
                            "--trace", report["trace_file"]]
    )


def recorded_ir_hash(report: dict) -> str | None:
    command = report.get("dotrec_command")
    hashes = report.get("input_sha256")
    if (not isinstance(command, list) or len(command) < 4 or command[2] != "run-graph"
            or not isinstance(command[3], str) or not isinstance(hashes, dict)):
        return None
    digest = hashes.get(command[3])
    return digest if isinstance(digest, str) else None


def parse_count_rows(rows):
    """Validate Gauntlet ledger rows and return saved values, timestamps, and wrong count."""
    saves = []
    save_times = []
    wrong = 0
    for line_number, row in enumerate(rows, 1):
        if len(row) != 5 or row[0] not in {"save", "wrong"}:
            raise ValueError(f"unexpected Gauntlet count file format on line {line_number}")
        kind, count, event_time, source, escaped_value = row
        valid_source = _SAVE_BUTTON_SOURCE.fullmatch(source) if kind == "save" else source == "btnSave#duplicate"
        if not valid_source:
            raise ValueError(f"unexpected Gauntlet {kind} source on line {line_number}")
        timestamp = parse_event_time(event_time)
        if timestamp is None:
            raise ValueError(f"invalid Gauntlet event timestamp on line {line_number}")
        expected_count = len(saves) + (kind == "save")
        if count != str(expected_count):
            raise ValueError(f"unexpected Gauntlet save count on line {line_number}")
        if re.fullmatch(r"(?:[^\\]|\\[\\trn])*", escaped_value) is None:
            raise ValueError(f"invalid Gauntlet text escape on line {line_number}")
        if kind == "save":
            saves.append(re.sub(r"\\([\\trn])", lambda match: _NAME_ESCAPES[match[1]], escaped_value))
            save_times.append(timestamp)
        else:
            wrong += 1
    return saves, save_times, wrong


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("count_file", type=Path, nargs="?")
    parser.add_argument("--trial-report", type=Path, help="Score the count and trace beside a runner report")
    parser.add_argument("--expected-value", default="Yamada", help="Expected text of the single save (default: %(default)s)")
    parser.add_argument("--stop-reason")
    parser.add_argument("--dotrec-trace", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--expect-no-save", action="store_true",
                       help="Require zero saves and zero wrong operations")
    modes.add_argument("--require-dotrec-retry", action="store_true",
                        help="Also require UIA save attempts showing a search miss followed by one send")
    modes.add_argument("--expect-dotrec-timeout-ms", type=int, metavar="MS",
                       help="Require no save and only unsent UIA search misses through this deadline, optionally ending in a timeout")
    modes.add_argument("--expect-dotrec-ambiguous", type=int, metavar="CANDIDATES",
                       help="Require the save to stop without dispatch on this many UIA candidates")
    modes.add_argument("--expect-dotrec-first-miss", choices=_UIA_MISS_REASONS, metavar="REASON",
                       help="Require the save to stop after one UIA search miss with this reason")
    parser.add_argument("--max-dotrec-save-elapsed-ms", type=int, metavar="MS",
                        help="Require the save action to finish within this time in retry or timeout mode")
    parser.add_argument("--require-dotrec-save-correlation", action="store_true",
                        help="Require the save event to fall between the UIA dispatch and observation")
    parser.add_argument("--require-dotrec-input-confirmation", action="store_true",
                        help="Require dotrec to confirm the expected input value before attempting to save")
    parser.add_argument("--require-artifact-hashes", action="store_true",
                        help="Require verified count and trace hashes from a trial report")
    parser.add_argument("--require-recorded-uia-replay", action="store_true",
                        help="Require the recorded runner command to use UIA only for the Gauntlet PID and trace")
    parser.add_argument("--verify-ir", type=Path,
                        help="Require this local IR file to match the recorded replay input hash")
    parser.add_argument("--min-observed-after-ms", type=int, metavar="MS",
                        help="Require this much post-replay observation in the trial report")
    parser.add_argument("--require-post-replay-button", action="store_true",
                        help="Require a hash-verified save button appearance during post-replay observation")
    args = parser.parse_args()
    if args.require_post_replay_button and args.trial_report is None:
        parser.error("--require-post-replay-button requires --trial-report")
    minimum_observation = args.min_observed_after_ms
    if minimum_observation is not None and (minimum_observation <= 0 or args.trial_report is None):
        parser.error("--min-observed-after-ms requires a positive duration and --trial-report")
    if args.require_artifact_hashes and args.trial_report is None:
        parser.error("--require-artifact-hashes requires --trial-report")
    if args.require_recorded_uia_replay and args.trial_report is None:
        parser.error("--require-recorded-uia-replay requires --trial-report")
    if args.verify_ir is not None and args.trial_report is None:
        parser.error("--verify-ir requires --trial-report")
    runner_report = None
    verified_artifacts = {}
    if args.trial_report is not None:
        if args.count_file is not None or args.dotrec_trace is not None:
            parser.error("--trial-report supplies both the count file and dotrec trace")
        try:
            runner_report = json.loads(args.trial_report.read_text(encoding="utf-8-sig"))
            if not isinstance(runner_report, dict) or type(runner_report.get("exit")) is not int:
                raise ValueError("unexpected Gauntlet runner report format")
            recorded_parents = set()
            for key, filename in (("count_file", "count.tsv"), ("trace_file", "trace.json")):
                recorded = runner_report.get(key)
                if not isinstance(recorded, str) or PureWindowsPath(recorded).name != filename:
                    raise ValueError(f"unexpected {key} in Gauntlet runner report")
                recorded_parents.add(PureWindowsPath(recorded).parent)
            if len(recorded_parents) != 1:
                raise ValueError("count and trace have different trial directories in Gauntlet runner report")
        except (OSError, ValueError) as error:
            parser.error(str(error))
        args.count_file = args.trial_report.with_name("count.tsv")
        args.dotrec_trace = args.trial_report.with_name("trace.json")
        if "artifact_sha256" in runner_report:
            hashes = runner_report["artifact_sha256"]
            if not isinstance(hashes, dict):
                parser.error("unexpected artifact_sha256 in Gauntlet runner report")
            try:
                artifacts = [args.count_file, args.dotrec_trace]
                if "count.tsv.button-events.tsv" in hashes:
                    artifacts.append(args.trial_report.with_name("count.tsv.button-events.tsv"))
                for artifact in artifacts:
                    data = artifact.read_bytes()
                    if sha256(data).hexdigest() != hashes.get(artifact.name):
                        parser.error(f"Gauntlet artifact hash mismatch: {artifact.name}")
                    verified_artifacts[artifact] = data
                if "console.log" in hashes:
                    recorded = runner_report.get("console_log")
                    if (not isinstance(recorded, str) or PureWindowsPath(recorded).name != "console.log"
                            or PureWindowsPath(recorded).parent not in recorded_parents):
                        parser.error("unexpected console_log in Gauntlet runner report")
                    console = args.trial_report.with_name("console.log")
                    digest = sha256()
                    with console.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            digest.update(chunk)
                    if digest.hexdigest() != hashes[console.name]:
                        parser.error("Gauntlet artifact hash mismatch: console.log")
            except OSError as error:
                parser.error(str(error))
        elif args.require_artifact_hashes:
            parser.error("missing artifact_sha256 in Gauntlet runner report")
    elif args.count_file is None:
        parser.error("provide a count file or --trial-report")
    if args.require_dotrec_retry and args.dotrec_trace is None:
        parser.error("--require-dotrec-retry requires --dotrec-trace")
    if args.require_dotrec_save_correlation and args.dotrec_trace is None:
        parser.error("--require-dotrec-save-correlation requires --dotrec-trace or --trial-report")
    if args.require_dotrec_input_confirmation and args.dotrec_trace is None:
        parser.error("--require-dotrec-input-confirmation requires --dotrec-trace or --trial-report")
    max_save_elapsed = args.max_dotrec_save_elapsed_ms
    timeout_ms = args.expect_dotrec_timeout_ms
    if timeout_ms is not None and (timeout_ms <= 0 or args.dotrec_trace is None):
        parser.error("--expect-dotrec-timeout-ms requires a positive deadline and --dotrec-trace")
    if max_save_elapsed is not None:
        if max_save_elapsed <= 0 or (not args.require_dotrec_retry and timeout_ms is None):
            parser.error("--max-dotrec-save-elapsed-ms requires a positive duration and retry or timeout mode")
        if timeout_ms is not None and max_save_elapsed < timeout_ms:
            parser.error("--max-dotrec-save-elapsed-ms cannot precede the expected timeout")
    candidates = args.expect_dotrec_ambiguous
    if candidates is not None and (candidates < 2 or args.dotrec_trace is None):
        parser.error("--expect-dotrec-ambiguous requires at least two candidates and --dotrec-trace")
    first_miss = args.expect_dotrec_first_miss
    if first_miss is not None and args.dotrec_trace is None:
        parser.error("--expect-dotrec-first-miss requires --dotrec-trace or --trial-report")

    try:
        count_stream = (
            StringIO(verified_artifacts[args.count_file].decode("utf-8-sig"), newline=None)
            if args.count_file in verified_artifacts else args.count_file.open(encoding="utf-8-sig")
        )
        with count_stream as count_file:
            rows = [line.removesuffix("\n").split("\t") for line in count_file]
    except (OSError, UnicodeError) as error:
        parser.error(str(error))
    try:
        saves, save_times, wrong = parse_count_rows(rows)
    except ValueError as error:
        parser.error(str(error))
    expects_no_save = args.expect_no_save or any(value is not None for value in (timeout_ms, candidates, first_miss))
    expected_saves = [] if expects_no_save else [args.expected_value]
    matches = saves == expected_saves and wrong == 0
    result = dict(save=len(saves), saved_values=saves, wrong=wrong, stop_reason=args.stop_reason)
    if runner_report is not None:
        runner_exit = runner_report["exit"]
        result["runner_exit"] = runner_exit
        result["artifact_hashes_verified"] = bool(verified_artifacts)
        if args.require_recorded_uia_replay:
            result["recorded_uia_replay_matches"] = recorded_uia_replay(runner_report)
            matches = matches and result["recorded_uia_replay_matches"]
        if args.verify_ir is not None:
            try:
                local_ir_hash = sha256(args.verify_ir.read_bytes()).hexdigest()
            except OSError as error:
                parser.error(str(error))
            result["recorded_ir_matches"] = recorded_ir_hash(runner_report) == local_ir_hash
            matches = matches and result["recorded_ir_matches"]
        observed = runner_report.get("observed_after_ms")
        if "observed_after_ms" in runner_report:
            if type(observed) is not int or observed <= 0:
                parser.error("unexpected observed_after_ms in Gauntlet runner report")
            result["observed_after_ms"] = observed
        if minimum_observation is not None:
            result["observation_matches_expected"] = observed is not None and observed >= minimum_observation
            matches = matches and result["observation_matches_expected"]
        if args.require_post_replay_button:
            events = verified_artifacts.get(args.trial_report.with_name("count.tsv.button-events.tsv"))
            try:
                result["post_replay_button_observed"] = (
                    events is not None and observed is not None
                    and observed_save_button(events, runner_report.get("dotrec_finished_at"), observed)
                )
            except (ValueError, OverflowError) as error:
                parser.error(str(error))
            matches = matches and result["post_replay_button_observed"]
        expected_exit = 0 if expected_saves else 1
        dotrec_exit = runner_report.get("dotrec_exit", runner_exit)
        result["runner_exit_matches_expected"] = (
            runner_exit == expected_exit and type(dotrec_exit) is int and dotrec_exit == expected_exit
        )
        matches = matches and result["runner_exit_matches_expected"]
        for key in ("runner_error", "report_write_error", "artifact_hash_error"):
            if key in runner_report:
                result[key] = runner_report[key]
                matches = False
    if args.dotrec_trace is not None:
        try:
            trace_text = (
                verified_artifacts[args.dotrec_trace].decode("utf-8-sig")
                if args.dotrec_trace in verified_artifacts else args.dotrec_trace.read_text(encoding="utf-8-sig")
            )
            trace = json.loads(trace_text)
            result["last_dotrec_action"] = last_dotrec_action(trace)
            last = trace[-1] if trace else None
            if args.require_dotrec_input_confirmation:
                result["dotrec_input_confirmed"] = dotrec_input_confirmed_before_save(trace, args.expected_value)
                matches = matches and result["dotrec_input_confirmed"]
            if args.require_dotrec_retry:
                result["dotrec_save_retried"] = retried_dotrec_save(last)
                matches = matches and result["dotrec_save_retried"]
            if args.require_dotrec_save_correlation:
                result["dotrec_save_correlated"] = (
                    dotrec_save_sent_once(last) and len(save_times) == 1
                    and save_is_between_dispatch_and_observation(last, save_times[0])
                )
                matches = matches and result["dotrec_save_correlated"]
            if timeout_ms is not None:
                result["dotrec_save_timed_out"] = dotrec_save_timed_out(last, timeout_ms)
                matches = matches and result["dotrec_save_timed_out"]
            if max_save_elapsed is not None:
                elapsed = result["last_dotrec_action"]["elapsed_ms"] if last is not None else None
                expected_outcome = "dotrec_save_timed_out" if timeout_ms is not None else "dotrec_save_retried"
                result["dotrec_save_within_elapsed_limit"] = (
                    result[expected_outcome] and type(elapsed) is int and 0 <= elapsed <= max_save_elapsed
                )
                matches = matches and result["dotrec_save_within_elapsed_limit"]
            if candidates is not None:
                result["dotrec_save_stopped_on_ambiguity"] = dotrec_save_stopped_on_ambiguity(last, candidates)
                matches = matches and result["dotrec_save_stopped_on_ambiguity"]
            if first_miss is not None:
                result["dotrec_save_stopped_on_first_miss"] = dotrec_save_stopped_on_first_miss(last, first_miss)
                matches = matches and result["dotrec_save_stopped_on_first_miss"]
        except (OSError, ValueError) as error:
            parser.error(str(error))
    result["matches_expected"] = matches
    print(json.dumps(result))
    return 0 if matches else 1


if __name__ == "__main__":
    raise SystemExit(main())
