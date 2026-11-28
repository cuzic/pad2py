import json
import os
from pathlib import Path

import replay_bench
import user_sim
from journal_cases import M7_RECORDINGS

root = Path(__file__).resolve().parent
cli = [str(Path.home() / "dotnet" / "dotnet.exe"), str(root / "cli" / "dotrec.dll")]
replay_bench.DOTREC = cli
user_sim.DOTREC = cli
journal_dir = root / "journals"
journal_dir.mkdir()
for index, name in enumerate(M7_RECORDINGS):
    graph = root / "tests" / "golden" / "real" / (name + ".ir.json")
    for journal in ((False, True) if index % 2 == 0 else (True, False)):
        os.environ["DOTREC_JOURNAL_PREWARM"] = "1" if journal else "0"
        result = replay_bench.replay(name, graph, "agent,uia", journal=journal)
        result["condition"] = "recorded" if journal else "baseline"
        if journal and result.get("journal"):
            original = Path(result["journal"])
            retained = original.replace(journal_dir / (name + ".journal.jsonl"))
            result["journal"] = str(retained)
        print(json.dumps(result, ensure_ascii=False), flush=True)
