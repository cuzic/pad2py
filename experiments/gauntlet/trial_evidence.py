"""Shared result contract for captured and archived Gauntlet trials."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

SCORER = Path(__file__).with_name("score.py")
DISPATCH_KEYS = ("not_sent", "sent", "unknown")


def file_hash(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_score(input_path: Path, *, runner_report: bool = False, options=()) -> dict:
    command = [sys.executable, str(SCORER)]
    if runner_report:
        command.append("--trial-report")
    command.extend([str(input_path), *options])
    scored = subprocess.run(command, capture_output=True, encoding="utf-8")
    if scored.returncode not in (0, 1):
        raise ValueError(scored.stderr.strip() or "scorer did not return a verdict")
    result = json.loads(scored.stdout)
    if scored.returncode != 0 or not result["matches_expected"]:
        raise ValueError(f"trial failed the existing scorer: {result}")
    return result


def dotrec_dispatch(trace_path: Path) -> dict | None:
    trace = json.loads(trace_path.read_text(encoding="utf-8-sig"))
    if not trace or trace[-1]["action"] != "click 保存":
        return None
    dispatch = dict.fromkeys(DISPATCH_KEYS, 0)
    kinds = {"NotSent": "not_sent", "Sent": "sent", "MaybeSent": "unknown"}
    for attempt in trace[-1]["attempts"]:
        value = attempt["dispatch"]
        kind = value["kind"] if isinstance(value, dict) else value
        if kind not in kinds:
            raise ValueError(f"unrecognized dispatch result: {kind!r}")
        dispatch[kinds[kind]] += 1
    return dispatch


def result_row(scenario, engine, score, artifacts, *, implementation="baseline",
               dispatch=None, dispatch_detail=None, physical_sends=None):
    if dispatch_detail is not None:
        status = dispatch_detail.get("status")
        if status not in DISPATCH_KEYS or dispatch is not None:
            raise ValueError("invalid operation dispatch evidence")
        dispatch = {kind: int(kind == status) for kind in DISPATCH_KEYS}
        if physical_sends is not None and (
            type(physical_sends) is not int or physical_sends != int(status != "not_sent")
        ):
            raise ValueError("physical send count contradicts operation dispatch")
    return {
        "scenario": scenario,
        "engine": engine,
        "implementation": implementation,
        "observation": {"saved_values": score["saved_values"], "wrong": score["wrong"]},
        "save_dispatch": dispatch,
        "dispatch_granularity": (None if dispatch is None else
                                 "operation" if dispatch_detail is not None else "attempt"),
        "dispatch_detail": dispatch_detail,
        "physical_sends": physical_sends,
        "artifact_sha256": artifacts,
        "score": score,
    }


def result_document(evaluation: str, rows: list[dict]) -> dict:
    return {"version": 1, "evaluation": evaluation, "results": rows}


def score_capture(args) -> dict:
    artifacts = {}
    for supplied in args.artifact:
        if supplied.name in artifacts:
            raise ValueError(f"duplicate artifact name: {supplied.name}")
        artifacts[supplied.name] = file_hash(supplied)

    options = []
    if args.engine == "dotrec":
        options.extend(["--require-artifact-hashes", "--require-recorded-uia-replay",
                        "--require-dotrec-input-confirmation"])
        report = json.loads(args.evidence.read_text(encoding="utf-8-sig"))
        names = report["artifact_sha256"]
        artifacts.update({name: file_hash(args.evidence.with_name(name)) for name in names
                          if name in ("count.tsv", "trace.json", "console.log", "count.tsv.button-events.tsv")})
        artifacts["report.json"] = file_hash(args.evidence)
        if args.ir is not None:
            options.extend(["--verify-ir", str(args.ir)])
            artifacts["ir"] = file_hash(args.ir)
        if args.timeout_ms is not None:
            options.extend(["--expect-dotrec-timeout-ms", str(args.timeout_ms)])
        elif args.ambiguous is not None:
            options.extend(["--expect-dotrec-ambiguous", str(args.ambiguous)])
        elif args.expect_no_save:
            options.append("--expect-no-save")
        if args.require_correlation:
            options.append("--require-dotrec-save-correlation")
        score = run_score(args.evidence, runner_report=True, options=options)
        dispatch = dotrec_dispatch(args.evidence.with_name("trace.json"))
        return result_row(args.scenario, args.engine, score, artifacts, dispatch=dispatch)

    if args.expect_no_save:
        options.append("--expect-no-save")
    score = run_score(args.evidence, options=options)
    evidence_hash = file_hash(args.evidence)
    artifacts["count.tsv"] = evidence_hash
    detail, physical = None, None
    if args.dispatch_report is not None:
        report = json.loads(args.dispatch_report.read_text(encoding="utf-8-sig"))
        if report["count_sha256"] != evidence_hash:
            raise ValueError("dispatch report count hash mismatch")
        if artifacts.get("converted.py") != report["generated_sha256"]:
            raise ValueError("dispatch report generated Python hash mismatch")
        detail, physical = report["dispatch"], report.get("physical_sends")
        artifacts["dispatch.json"] = file_hash(args.dispatch_report)
    return result_row(args.scenario, args.engine, score, artifacts,
                      implementation="structured_dispatch" if detail is not None else "baseline",
                      dispatch_detail=detail, physical_sends=physical)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=("pad", "pad2py", "dotrec"))
    parser.add_argument("scenario")
    parser.add_argument("evidence", type=Path, help="live count TSV, or run_dotrec.py report.json")
    parser.add_argument("--artifact", type=Path, action="append", default=[])
    parser.add_argument("--dispatch-report", type=Path, help="structured pad2py dispatch report")
    parser.add_argument("--ir", type=Path)
    parser.add_argument("--require-correlation", action="store_true")
    expectations = parser.add_mutually_exclusive_group()
    expectations.add_argument("--expect-no-save", action="store_true")
    expectations.add_argument("--timeout-ms", type=int)
    expectations.add_argument("--ambiguous", type=int)
    args = parser.parse_args()
    if args.engine != "dotrec" and any((args.ir is not None, args.require_correlation,
                                        args.timeout_ms is not None, args.ambiguous is not None)):
        parser.error("trace and IR checks require dotrec")
    if args.dispatch_report is not None and args.engine != "pad2py":
        parser.error("--dispatch-report requires pad2py")
    try:
        row = score_capture(args)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result_document("new_execution", [row]), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
