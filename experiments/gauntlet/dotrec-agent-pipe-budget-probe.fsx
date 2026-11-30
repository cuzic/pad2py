#load "agent-pipe-budget-probe/AgentPipeBudgetProbe.fs"

AgentPipeBudgetProbe.main (fsi.CommandLineArgs |> Array.skip 1)
