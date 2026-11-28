import argparse
import json
import os
from pathlib import Path

import fault_bench
import user_sim

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description="Run the staged dotrec Gauntlet fault matrix")
mode_group = parser.add_mutually_exclusive_group()
mode_group.add_argument("--baseline", action="store_true", help="Run without recording or JSON prewarming")
mode_group.add_argument("--paired", action="store_true", help="Run both settings consecutively for each case")
mode_group.add_argument("--profile", action="store_true", help="Profile four pairs for each of the three largest prior delays")
parser.add_argument("--repeat", action="store_true", help="Run the paired matrix twice with reversed setting order")
args = parser.parse_args()
if args.repeat and not args.paired:
    parser.error("--repeat requires --paired")
cli = [str(Path.home() / "dotnet" / "dotnet.exe"), str(root / "cli" / "dotrec.dll")]
fault_bench.DOTREC = cli
user_sim.DOTREC = cli
journal_dir = root / "journals"
if not args.baseline:
    journal_dir.mkdir()


def retain_state_timing(summarize):
    def collect(states, rows, result):
        result["state_elapsed_ms"] = [row["elapsedMs"] for row in rows]
        return summarize(states, rows, result)

    return collect


matrix = [
    (name, mode, backend)
    for name, modes in fault_bench.CASES.items()
    for mode in modes
    for backend in fault_bench.BACKENDS
]
if args.profile:
    focus = {("modal", "uia"), ("sometimes-modal", "agent,uia"), ("reject", "uia")}
    matrix = [case for case in matrix if case[0] == "gauntlet-plain" and case[1:] in focus]
    if len(matrix) != len(focus):
        raise SystemExit("Expected all three profile cases")
    os.environ["DOTREC_JOURNAL_TIMING"] = "1"
    fault_bench.summarize = retain_state_timing(fault_bench.summarize)

missing = False
repetitions = 4 if args.profile else 2 if args.repeat else 1
for repetition in range(repetitions):
    for index, (name, mode, backend) in enumerate(matrix):
        graph_path = root / "tests" / "golden" / "real" / (name + ".ir.json")
        graph = fault_bench.load(graph_path)
        settings = (not args.baseline,)
        if args.paired or args.profile:
            # Balance each profiled case across repetitions and the full matrix across backends.
            recorded_first = index % 2 == 1 if args.profile else index % 4 in (1, 2)
            if repetition % 2:
                recorded_first = not recorded_first
            settings = (recorded_first, not recorded_first)
        for recording in settings:
            os.environ["DOTREC_JOURNAL_PREWARM"] = "1" if recording else "0"
            result = fault_bench.replay(name, mode, backend, graph_path, graph, journal=recording)
            if recording and result.get("journal_bytes"):
                suffix = f"-r{repetition + 1}" if repetitions > 1 else ""
                filename = f"{name}-{mode}-{backend.replace(',', '-')}{suffix}.journal.jsonl"
                journal = Path(result["journal"])
                result["journal"] = str(journal.replace(journal_dir / filename))
            elif recording:
                missing = True
            if args.paired or args.profile:
                result["condition"] = "recorded" if recording else "baseline"
            stderr = result.pop("stderr", "")
            if repetitions > 1:
                result["repetition"] = repetition + 1
            if args.profile:
                for name_prefix in ("journal-timing", "journal-write-timing", "journal-warmup-timing"):
                    prefix = name_prefix + ": "
                    values = [line.removeprefix(prefix) for line in stderr.splitlines() if line.startswith(prefix)]
                    if values:
                        payload, = values
                        result[name_prefix.replace("-", "_") + "_ms"] = json.loads(payload)
                if recording and "journal_timing_ms" not in result:
                    missing = True
            print(json.dumps(result, ensure_ascii=False), flush=True)
if missing:
    raise SystemExit("At least one recorded run is missing its journal or requested timing")
