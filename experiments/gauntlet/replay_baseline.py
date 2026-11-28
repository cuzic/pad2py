"""Re-score archived Gauntlet trials without starting a Windows session."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from trial_evidence import dotrec_dispatch, file_hash, result_document, result_row, run_score

ROOT = Path(__file__).resolve().parent


def replay(trial: dict) -> dict:
    archive_path = ROOT / "evidence" / trial["archive"]
    with ZipFile(archive_path) as archive, TemporaryDirectory() as directory:
        work = Path(directory)
        artifact_names = {}
        for name, member in trial["artifacts"].items():
            path = work / name
            path.write_bytes(archive.read(member))
            artifact_names[name] = file_hash(path)

        if event_field := trial.get("count_events_field"):
            observation = json.loads((work / "observation.json").read_bytes())
            if mode := trial.get("observation_mode"):
                matching = [row for row in observation["results"] if row["mode"] == mode]
                if len(matching) != 1:
                    raise ValueError(f"expected one recorded result for {mode}")
                generated_hash = matching[0].get("generated_sha256", observation.get("generated_sha256"))
                if generated_hash is None or artifact_names.get("converted.py") != generated_hash:
                    raise ValueError("experimental generated Python hash mismatch")
                observation = matching[0]
            events = observation[event_field]
            if not isinstance(events, list) or not all(isinstance(event, str) for event in events):
                raise ValueError("archived count events must be a list of event lines")
            (work / "count.tsv").write_text("".join(f"{event}\n" for event in events), encoding="utf-8")

        runner_report = "report.json" in artifact_names
        options = list(trial.get("score_options", []))
        if ir := trial.get("ir"):
            options.extend(["--verify-ir", str(ROOT / "evidence" / ir)])
        result = run_score(work / ("report.json" if runner_report else "count.tsv"),
                           runner_report=runner_report, options=options)
        observed = {"saved_values": result["saved_values"], "wrong": result["wrong"]}
        if observed != trial["expected"]:
            raise ValueError(f"unexpected outcome: {observed!r}")

        dispatch = None
        dispatch_detail = None
        physical_sends = None
        if trial.get("observation_mode"):
            dispatch_detail = observation["dispatch"]
            if dispatch_detail != trial["expected_dispatch"]:
                raise ValueError(f"unexpected experimental dispatch: {dispatch_detail!r}")
            if observation.get("post_deadline_button") != trial["post_deadline_button"]:
                raise ValueError("unexpected post-deadline button observation")
            physical_sends = observation.get("physical_sends")
            if physical_sends != trial.get("physical_sends"):
                raise ValueError("unexpected physical send count")
        if "trace.json" in artifact_names:
            dispatch = dotrec_dispatch(work / "trace.json")
        return {
            **result_row(trial["scenario"], trial["engine"], result, artifact_names,
                         implementation=trial.get("implementation", "baseline"), dispatch=dispatch,
                         dispatch_detail=dispatch_detail, physical_sends=physical_sends),
            "source_archive": trial["archive"],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", action="append", help="replay just this scenario (repeatable)")
    parser.add_argument("--include-pilot", action="store_true", help="include experimental dispatch trials")
    args = parser.parse_args()
    try:
        baseline = json.loads((ROOT / "baseline.json").read_text(encoding="utf-8"))
        if baseline["version"] != 1:
            raise ValueError("unsupported baseline version")
        trials = baseline["trials"]
        if args.include_pilot:
            trials = trials + baseline["pilot_trials"]
        if args.scenario:
            unknown = set(args.scenario) - {trial["scenario"] for trial in trials}
            if unknown:
                parser.error(f"unknown scenarios: {', '.join(sorted(unknown))}")
            trials = [trial for trial in trials if trial["scenario"] in args.scenario]
        results = []
        for trial in trials:
            try:
                results.append(replay(trial))
            except (OSError, ValueError, KeyError) as error:
                raise ValueError(f"{trial['engine']} / {trial['scenario']}: {error}") from error
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result_document("archived_replay", results), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
