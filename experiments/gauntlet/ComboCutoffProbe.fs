module ComboCutoffProbe

open System
open System.Diagnostics
open System.Threading
open DotRec.Ir
open DotRec.Outcome
open DotRec.Uia.Backend

let run (argv: string array) =
    let pid, mode =
        match argv with
        | [| pid; ("1" | "2" | "3" | "worker-timeout" | "provider-timeout" | "provider-commit-timeout" | "graph-uncapped" | "graph-capped") as mode |] -> int pid, mode
        | _ -> failwith "Specify the ComboBox fixture PID and check 1, 2, 3, worker-timeout, provider-timeout, provider-commit-timeout, graph-uncapped, or graph-capped"

    let runCheck deniedCheck =
        let mutable checks = 0
        let canStart () =
            checks <- checks + 1
            checks < deniedCheck
        use backend = new Backend()
        let result = backend.Act(5000, pid, AutomationId "cmbKind", Action.SetValue "至急", canStart = canStart)
        if checks <> deniedCheck || result.Dispatch <> NotSent "timeout" || result.Detail <> Some "ComboBox SelectionItem" then
            failwithf "Unexpected result: checks=%d dispatch=%A detail=%A" checks result.Dispatch result.Detail
        printfn "PASS checks=%d dispatch=NotSent timeout" checks

    let runWorkerTimeout () =
        use entered = new ManualResetEventSlim(false)
        use release = new ManualResetEventSlim(false)
        use backend = new Backend()
        let mutable checks = 0
        let canStart () =
            if Interlocked.Increment(&checks) = 2 then
                entered.Set()
                release.Wait()
            true
        let clock = Stopwatch.StartNew()
        try
            let result = backend.Act(2500, pid, AutomationId "cmbKind", Action.SetValue "至急", canStart = canStart)
            let elapsed = clock.ElapsedMilliseconds
            if not entered.IsSet || result.Dispatch <> NotSent "timeout" || result.Detail <> Some "ComboBox SelectionItem" then
                failwithf "Unexpected worker result: entered=%b dispatch=%A detail=%A" entered.IsSet result.Dispatch result.Detail
            printfn "PASS worker-timeout elapsed_ms=%d dispatch=NotSent timeout" elapsed
        finally
            release.Set()
            // Keep the process alive for the worker's collapse operation after cancellation.
            Thread.Sleep 1500

    let runProviderTimeout label expectedDispatch =
        use backend = new Backend()
        let clock = Stopwatch.StartNew()
        let result = backend.Act(2500, pid, AutomationId "cmbKind", Action.SetValue "至急",
                                 canStart = (fun () -> clock.ElapsedMilliseconds < 2500L))
        let returnedAt = DateTimeOffset.UtcNow.ToString("O")
        if result.Dispatch <> expectedDispatch || result.Detail <> Some "ComboBox SelectionItem" then
            failwithf "Unexpected provider result: dispatch=%A detail=%A" result.Dispatch result.Detail
        printfn "PASS %s elapsed_ms=%d returned_at=%s dispatch=%A" label clock.ElapsedMilliseconds returnedAt result.Dispatch
        // Allow the timed-out provider to return and the worker to attempt cleanup.
        Thread.Sleep 3500

    let runGraphCheck capped =
        use backend = new Backend()
        let selector = AutomationId "cmbKind"
        let state: State =
            { Id = "S1"; Label = "choose urgency"; Pre = []
              Instr = Instr.SetValue(selector, Lit "至急", [ Pattern; Model ])
              BindsTo = None; Post = []; Forbidden = []; Idempotency = Some NotIdempotent; AbsenceProof = None
              Wait = Immediate; TimeoutMs = 1800<ms>; Retries = 0; Next = ""; Provenance = None }
        let realUia = DotRec.Uia.RunGraphBackend.forState backend pid state
        let mutable searches = 0
        let mutable firstDispatchAt = DateTimeOffset.MinValue
        let mutable retryReturnedAt = DateTimeOffset.MinValue
        let uia =
            { realUia with
                Modal = fun () -> Ok []
                TryResolve = fun _ _ _ -> None
                TryDispatch = fun instr via hwnd recovery budget ->
                    if via <> Pattern then None
                    else
                        searches <- searches + 1
                        if searches = 1 then
                            firstDispatchAt <- DateTimeOffset.UtcNow
                            Thread.Sleep 1200
                            Some { Attempt = { Path = UiaPattern; Dispatch = NotSent "no matching element"
                                               At = DateTimeOffset.UtcNow; Detail = None }
                                   Target = None; Rejected = None; Reason = None; Masked = false }
                        else
                            if Option.isSome budget <> capped then failwith "Unexpected retry deadline contract"
                            let result = realUia.TryDispatch instr via hwnd recovery budget
                            retryReturnedAt <- DateTimeOffset.UtcNow
                            result }
        let mutable agentDispatches = 0
        let agent =
            { DotRec.RunGraph.agentBackend (fun request ->
                  if request.StartsWith("control.set\t", StringComparison.Ordinal) then
                      agentDispatches <- agentDispatches + 1
                  """{"dispatch":"not_sent","error":"not found"}""") with Modal = fun () -> Ok [] }
        let clock = Stopwatch.StartNew()
        let outcome = DotRec.RunGraph.runState [ uia; agent ] state
        let elapsed = clock.ElapsedMilliseconds
        let trace =
            match outcome with
            | NotDispatched ("timeout", trace) when capped -> trace
            | OutcomeUnknown trace when not capped -> trace
            | _ -> failwithf "Unexpected mixed workflow outcome: %A" outcome
        let expected = if capped then NotSent "timeout" else Sent
        let dispatches = trace.Attempts |> List.map (fun attempt -> attempt.Dispatch)
        if searches <> 2 || agentDispatches <> 1 ||
           dispatches <> [ NotSent "no matching element"; NotSent "not found"; expected ] then
            failwithf "Unexpected mixed workflow attempts: %A" trace.Attempts
        // The workflow timer starts before the first dispatch when there are no preconditions.
        let latestDeadline = firstDispatchAt.AddMilliseconds(float (int state.TimeoutMs))
        printfn "PASS %s elapsed_ms=%d dispatch=%A agent_requests=%d latest_deadline_at=%s uia_returned_at=%s"
            mode elapsed expected agentDispatches (latestDeadline.ToString("O")) (retryReturnedAt.ToString("O"))
        Thread.Sleep 1500

    match mode with
    | "worker-timeout" -> runWorkerTimeout ()
    | "provider-timeout" -> runProviderTimeout mode (NotSent "timeout")
    | "provider-commit-timeout" -> runProviderTimeout mode (MaybeSent "timeout")
    | "graph-uncapped" -> runGraphCheck false
    | "graph-capped" -> runGraphCheck true
    | check -> runCheck (int check)

#if !INTERACTIVE
[<EntryPoint>]
let main argv =
    run argv
    0
#endif
