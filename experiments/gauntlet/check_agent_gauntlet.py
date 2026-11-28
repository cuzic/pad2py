"""Replay an Agent-only Gauntlet trial and verify the trace against the save log."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep

from run_dotrec import wait_for_gauntlet


DEADLINE_OBSERVATION_SECONDS = 1.0


def verify_journal(dotnet, cli, graph, trace, diagnostics, env):
    paths = [Path(line.removeprefix("journal: ")) for line in diagnostics.splitlines()
             if line.startswith("journal: ")]
    if len(paths) != 1:
        raise RuntimeError(f"Expected one journal path in CLI diagnostics: {diagnostics}")
    journal = paths[0]
    try:
        replay = subprocess.run(
            [str(dotnet), str(cli), "replay", str(journal), "--graph", str(graph), "--strict", "--verify"],
            capture_output=True, encoding="utf-8", timeout=16, env=env,
        )
        if replay.returncode:
            raise RuntimeError(replay.stdout + replay.stderr)
        report = json.loads(replay.stdout)
        live = json.loads(trace.read_text(encoding="utf-8-sig"))
        assert [state["outcome"] for state in report["outcomes"]] == live
        assert report["unusedDispatches"] == []
        print(f"strict journal replay matched {len(live)} states with no unused dispatches", flush=True)
        with journal.open("rb") as stream:
            kinds = [json.loads(line).get("entry", {}).get("kind") for line in stream]
        clock_batches = kinds.count("ClockBatch")
        journal_stats = {"journal_bytes": journal.stat().st_size, "clock_batches": clock_batches}
        for prefix, key in (("journal-timing: ", "journal_timing_ms"),
                            ("journal-write-timing: ", "journal_write_timing_ms"),
                            ("journal-warmup-timing: ", "journal_warmup_timing_ms")):
            timing_rows = [line.removeprefix(prefix) for line in diagnostics.splitlines()
                           if line.startswith(prefix)]
            if timing_rows:
                timing, = timing_rows
                journal_stats[key] = json.loads(timing)
        gzip_operations = kinds.count("GzipOperation")
        if gzip_operations:
            stats = subprocess.run(
                [str(dotnet), str(cli), "journal-stats", str(journal)],
                capture_output=True, encoding="utf-8", timeout=16, env=env,
            )
            if stats.returncode not in (0, 1):
                raise RuntimeError(stats.stdout + stats.stderr)
            sizes = json.loads(stats.stdout)
            assert sizes["totalBytes"] == journal_stats["journal_bytes"]
            assert sizes["operations"] == len(live)
            journal_stats.update(gzip_operations=gzip_operations, median_operation_bytes=sizes["medianOperationBytes"])
    except Exception:
        journal.replace(trace.with_name("failed-replay.journal.jsonl"))
        raise
    else:
        journal.unlink(missing_ok=True)
        return journal_stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dotnet", "cli", "fixture", "agent", "graph", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--mode", choices=("plain", "late", "reply-timeout", "deadline"), default="plain")
    parser.add_argument("--verify-journal", action="store_true")
    parser.add_argument("--measure-reply-timing", action="store_true",
                        help="Report CLI exit timing even when it outlasts the delayed Agent reply")
    args = parser.parse_args()
    if args.measure_reply_timing and args.mode != "reply-timeout":
        parser.error("--measure-reply-timing requires --mode reply-timeout")
    if sys.platform != "win32":
        parser.error("run in an interactive Windows desktop session")
    dotnet, cli, fixture, agent, graph, output = (
        getattr(args, name).resolve() for name in ("dotnet", "cli", "fixture", "agent", "graph", "output")
    )
    output.mkdir(parents=True)
    count, trace, reply = (output / name for name in ("count.tsv", "trace.json", "reply.tsv"))
    delayed_reply = args.mode == "reply-timeout"
    reply_stats = {}
    deadline_miss = args.mode == "deadline"
    fixture_env = dict(os.environ, DOTNET_STARTUP_HOOKS=str(agent))
    fixture_env.pop("DOTREC_GAUNTLET_DELAY_SAVE_REPLY_LOG", None)
    if delayed_reply:
        fixture_env["DOTREC_GAUNTLET_DELAY_SAVE_REPLY_LOG"] = str(reply)
    runner_env = dict(os.environ, DOTREC_AUDIT_DIR=str(output / "audit"))
    if args.verify_journal:
        runner_env["DOTREC_JOURNAL_RETENTION_DAYS"] = "36500"
    for artifact in (cli, graph, fixture, agent):
        print(f"{artifact.name}={sha256(artifact.read_bytes()).hexdigest()}", flush=True)

    launch = [str(dotnet), str(fixture), "--count-file", str(count)]
    if args.mode != "plain":
        launch.extend(["--mode", "late-button", "--delay-ms", "9000" if deadline_miss else "3200"])
    replay = [str(dotnet), str(cli), "run-graph", str(graph), "--pid"]
    with subprocess.Popen(launch, env=fixture_env) as app:
        try:
            wait_for_gauntlet(app, count)
            replay.extend([str(app.pid), "--backends", "agent", "--trace", str(trace)])
            if not delayed_reply and not deadline_miss:
                replay.append("--accept-unverified")
            if args.verify_journal:
                replay.extend(["--journal", "--journal-values"])
            cli_started = monotonic()
            result = subprocess.run(replay, capture_output=True, encoding="utf-8", timeout=16, env=runner_env)
            cli_elapsed = monotonic() - cli_started
            returned = datetime.now(timezone.utc)
            print(result.stdout + result.stderr, end="", flush=True)
            assert result.returncode == int(delayed_reply or deadline_miss), result.returncode
            if deadline_miss:
                if count.read_bytes():
                    raise AssertionError("A save or wrong operation occurred before the CLI returned")
                candidates = []
                last_missing = None
                until = monotonic() + 8
                query = [str(dotnet), str(cli), "--pid", str(app.pid), "raw", "resolve", "btnSave", "invoke"]
                while monotonic() < until:
                    resolved = subprocess.run(query, capture_output=True, encoding="utf-8", timeout=3, env=runner_env)
                    if resolved.returncode:
                        raise RuntimeError(resolved.stdout + resolved.stderr)
                    observed_at = datetime.now(timezone.utc)
                    candidates = json.loads(resolved.stdout).get("candidates")
                    if not isinstance(candidates, list):
                        raise RuntimeError(f"Agent did not report candidates: {resolved.stdout}")
                    if candidates:
                        button_observed = observed_at
                        break
                    last_missing = observed_at
                    sleep(0.1)
                if last_missing is None or len(candidates) != 1:
                    raise AssertionError("Expected no button after CLI exit, then exactly one button")
                assert returned < last_missing < button_observed
                try:
                    app.wait(timeout=DEADLINE_OBSERVATION_SECONDS)
                except subprocess.TimeoutExpired:
                    observation_finished = datetime.now(timezone.utc)
                else:
                    raise RuntimeError("Gauntlet exited before the post-appearance observation finished")
            if delayed_reply:
                until = monotonic() + 5
                while monotonic() < until:
                    marks = reply.read_text(encoding="utf-8").splitlines() if reply.exists() else []
                    if len(marks) >= 2:
                        break
                    sleep(0.05)
                assert len(marks) == 2, marks
                times = {mark: datetime.fromisoformat(at) for at, mark in (row.split("\t") for row in marks)}
                assert times["reply-delay-start"] < returned
                if not args.measure_reply_timing:
                    assert returned < times["reply-delay-end"]
                reply_stats["cli_returned_before_reply"] = returned < times["reply-delay-end"]
                reply_stats["reply_end_at"] = times["reply-delay-end"].isoformat()
        finally:
            if app.poll() is None:
                app.terminate()
            app.wait(timeout=5)

    journal_stats = verify_journal(dotnet, cli, graph, trace, result.stderr, runner_env) if args.verify_journal else {}

    entered, save = json.loads(trace.read_text(encoding="utf-8-sig"))
    assert entered["outcome"] == "Confirmed"
    attempts = save["attempts"]
    assert attempts and all(attempt["path"] == "InProcEdit" for attempt in attempts)
    misses = attempts[:-1]
    assert bool(misses) == (args.mode != "plain"), attempts
    assert all(attempt["dispatch"] == {"kind": "NotSent", "reason": "not found: btnSave"} for attempt in misses)
    if deadline_miss:
        assert save["outcome"] == "NotDispatched"
        final = attempts[-1]["dispatch"]
        assert final["kind"] == "NotSent" and final["reason"] in ("timeout", "not found: btnSave"), attempts
        assert save["elapsedMs"] >= json.loads(graph.read_bytes())["states"][-1]["timeoutMs"]
        assert not count.read_bytes()
        print(json.dumps(dict(mode=args.mode, exit=result.returncode, attempts=len(attempts),
                              run_elapsed_seconds=cli_elapsed, journal_verified=args.verify_journal,
                              returned_at=returned.isoformat(), last_missing_at=last_missing.isoformat(),
                              button_observed_at=button_observed.isoformat(),
                              observation_finished_at=observation_finished.isoformat(),
                              saves=0, wrong=0, **journal_stats)))
        return 0
    if delayed_reply:
        assert save["outcome"] == "OutcomeUnknown" and save["redispatch"]["allowed"] is False
        assert attempts[-1]["dispatch"] == {"kind": "MaybeSent", "reason": "timeout"}
    else:
        accepted = save["acceptedUnverified"]
        assert accepted is True or accepted == "NoPostcondition"
        assert attempts[-1]["dispatch"] == "Sent"
    events = count.read_text(encoding="utf-8-sig").splitlines()
    assert len(events) == 1, events
    kind, ordinal, saved, source, value = events[0].split("\t")
    assert (kind, ordinal, source, value) == ("save", "1", "btnSave#1", "Yamada"), events
    if delayed_reply:
        assert datetime.fromisoformat(saved) < returned
    print(json.dumps(dict(mode=args.mode, exit=result.returncode, attempts=len(attempts),
                          run_elapsed_seconds=cli_elapsed, journal_verified=args.verify_journal,
                          returned_at=returned.isoformat(), saved_at=saved, saves=1, wrong=0,
                          **reply_stats, **journal_stats)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
