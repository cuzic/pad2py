module AgentPipeBudgetProbe

open System
open System.Diagnostics
open System.IO
open System.IO.Pipes
open System.Reflection
open System.Threading
open System.Threading.Tasks
open DotRec.Ir
open DotRec.Outcome
open DotRec.RunGraph

#if !JOURNAL_RUNTIME
let main (argv: string array) =
    let cli =
        match argv with
        | [| path |] -> Assembly.LoadFrom(Path.GetFullPath(path))
        | _ -> failwith "Specify the experimental CLI dotrec.dll"

    let sendWithin = cli.GetType("Program", true).GetMethod("SendToWithin", BindingFlags.Static ||| BindingFlags.NonPublic)
    if isNull sendWithin then failwith "Expected the deadline-aware CLI Agent transport"

    let run scenario openServer reply budgetMs expected throughGraph =
        let socketId = Environment.ProcessId
        let expectedLine = "click\tprobe"
        let clock = Stopwatch()
        let remaining () = max 0 (budgetMs - int clock.ElapsedMilliseconds)
        use limit = new CancellationTokenSource(TimeSpan.FromSeconds(8.0))
        use pipe =
            if openServer then
                new NamedPipeServerStream($"dotrec_{socketId}", PipeDirection.InOut, 1, PipeTransmissionMode.Byte, PipeOptions.Asynchronous)
            else null

        let server =
            task {
                if not (isNull pipe) then
                    do! pipe.WaitForConnectionAsync(limit.Token)
                    use reader = new StreamReader(pipe, leaveOpen = true)
                    let! request = reader.ReadLineAsync(limit.Token)
                    if request <> expectedLine then failwithf "Unexpected request %A" request
                    if reply then
                        use writer = new StreamWriter(pipe, leaveOpen = true)
                        do! writer.WriteLineAsync("""{"dispatch":"sent"}""")
                        do! writer.FlushAsync(limit.Token)
                    return true
                else return false
            }

        let mutable boundedRequests = 0
        let mutable initialRequests = 0
        let budgetedSend = Func<string, Func<int>, string>(fun line remaining ->
            boundedRequests <- boundedRequests + 1
            if boundedRequests <> 1 then failwithf "Unexpected bounded request: %A" line
            sendWithin.Invoke(null, [| box socketId; box line; box remaining |]) :?> string)
        let send line =
            match line with
            | "click\tprobe" when throughGraph ->
                initialRequests <- initialRequests + 1
                """{"dispatch":"not_sent","error":"not found"}"""
            | ("resolve\tprobe" | "resolve\tprobe\tinvoke") when throughGraph ->
                """{"ok":false,"error":"not found"}"""
            | _ -> failwithf "Unexpected unbounded request: %A" line
        let agent = { agentBackendWithBudget send budgetedSend with Modal = fun () -> Ok [] }
        let action = Invoke(XName "probe", [ Pattern; Edit ])
        let state =
            { Id = "S1"; Label = "probe"; Pre = []; Instr = action
              BindsTo = None; Post = []; Forbidden = []; Idempotency = Some NotIdempotent; AbsenceProof = None
              Wait = Immediate; TimeoutMs = budgetMs * 1<ms>; Retries = 2; Next = ""; Provenance = None }
        let mutable searches = 0
        let uia =
            { agent with
                Name = "uia"
                TryResolve = fun _ _ _ -> None
                TryDispatch = fun _ via _ _ _ ->
                    if via <> Pattern then None
                    else
                        searches <- searches + 1
                        if searches = 1 then Thread.Sleep 150
                        Some { Attempt = { Path = UiaPattern; Dispatch = NotSent "no matching element"
                                           At = DateTimeOffset.UtcNow; Detail = None }
                               Target = None; Rejected = None; Reason = None; Masked = false } }
        clock.Start()
        let dispatch =
            if throughGraph then
                match runState [ uia; agent ] state with
                | OutcomeUnknown { Attempts = [ miss; initial; retry; final ]; Redispatch = Some { Allowed = false } }
                    when miss.Dispatch = NotSent "no matching element" &&
                         initial.Dispatch = NotSent "not found" && retry.Dispatch = miss.Dispatch ->
                    Some final.Dispatch
                | outcome -> failwithf "Unexpected workflow outcome: %A" outcome
            else
                agent.TryDispatch action Edit None None (Some remaining)
                |> Option.map (fun response -> response.Attempt.Dispatch)
        let elapsed = clock.ElapsedMilliseconds
        let received = server.GetAwaiter().GetResult()
        if received <> openServer || dispatch <> Some expected || elapsed > int64 budgetMs + 700L then
            failwithf "%s: elapsed=%d ms received=%b dispatch=%A" scenario elapsed received dispatch
        if throughGraph && (searches <> 2 || initialRequests <> 1 || boundedRequests <> 1) then
            failwithf "Unexpected call totals: UIA=%d initial=%d bounded=%d" searches initialRequests boundedRequests
        printfn "PASS %s elapsed_ms=%d request_received=%b dispatch=%A" scenario elapsed received expected

    run "expired-at-entry" false false 0 (NotSent "timeout") false
    run "connection-timeout" false false 300 (NotSent "timeout") false
    run "reply-timeout" true false 500 (MaybeSent "timeout") false
    run "reply-in-time" true true 500 Sent false
    run "workflow-reply-timeout" true false 1000 (MaybeSent "timeout") true
#endif

#if !INTERACTIVE
[<EntryPoint>]
let entryPoint argv =
    match argv with
    | [| "--cli-entry"; cli |] -> AgentPipeCliProbe.main [| cli |]
#if JOURNAL_RUNTIME
    | _ -> failwith "Use --cli-entry <dotrec.dll> with the journal runtime"
#else
    | _ -> main argv
#endif
    0
#endif
