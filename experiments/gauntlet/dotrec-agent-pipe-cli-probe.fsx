#load "agent-pipe-budget-probe/AgentPipeCliProbe.fs"

AgentPipeCliProbe.main (fsi.CommandLineArgs |> Array.skip 1)
