module AgentPipeCliProbe

// Run with the experimental CLI's dotrec-dsl.dll and FSharp.SystemTextJson.dll.
open System
open System.Diagnostics
open System.IO
open System.IO.Pipes
open System.Text.Json
open System.Threading
open System.Threading.Tasks
open DotRec.Ir

let main (argv: string array) =
    let cli =
        match argv with
        | [| path |] -> Path.GetFullPath(path)
        | _ -> failwith "Specify the experimental CLI dotrec.dll"

    let run () =
        let pid = Environment.ProcessId
        let graph: WorkflowGraph =
            { Name = "pipe deadline probe"; Version = 1; Vars = Map.empty; Recoveries = []
              States =
                [ { Id = "S1"; Label = "probe"; Pre = []; Instr = Invoke(XName "probe", [ Edit ])
                    BindsTo = None; Post = []; Forbidden = []; Idempotency = Some NotIdempotent; AbsenceProof = None
                    Wait = Immediate; TimeoutMs = 1000<ms>; Retries = 2; Next = ""; Provenance = None
#if JOURNAL_RUNTIME
                    Persists = None; Status = None
#endif
                  } ] }
        let workspace = Directory.CreateTempSubdirectory("dotrec-pipe-cli-")
#if JOURNAL_RUNTIME
        let mutable journalPath = None
#endif
        try
            let graphFile = Path.Combine(workspace.FullName, "flow.json")
            let traceFile = Path.Combine(workspace.FullName, "trace.json")
            File.WriteAllText(graphFile, DotRec.IrJson.serialize graph)
            let requests = ResizeArray<string>()
            use deadline = new CancellationTokenSource(TimeSpan.FromSeconds(12.0))

            let server =
                task {
                    try
                        let mutable clicks = 0
                        while not deadline.IsCancellationRequested do
                            use pipe = new NamedPipeServerStream($"dotrec_{pid}", PipeDirection.InOut, 1,
                                                                 PipeTransmissionMode.Byte, PipeOptions.Asynchronous)
                            do! pipe.WaitForConnectionAsync(deadline.Token)
                            use reader = new StreamReader(pipe, leaveOpen = true)
                            use writer = new StreamWriter(pipe, leaveOpen = true)
                            let! request = reader.ReadLineAsync(deadline.Token)
                            requests.Add request
                            let response =
                                match request with
                                | "ping" -> Some """{"ok":true}"""
                                | "modal" -> Some """{"modal":false,"dialogs":[]}"""
                                | "resolve\tprobe" | "resolve\tprobe\tinvoke" -> Some """{"ok":false,"error":"not found"}"""
                                | "click\tprobe" ->
                                    clicks <- clicks + 1
                                    if clicks = 1 then Some """{"dispatch":"not_sent","error":"not found"}"""
                                    elif clicks = 2 then None
                                    else failwith "The CLI resent an uncertain click"
                                | _ -> failwithf "Unexpected CLI request: %A" request
                            match response with
                            | Some reply ->
                                do! writer.WriteLineAsync(reply)
                                do! writer.FlushAsync(deadline.Token)
                            | None ->
                                let! endOfStream = reader.ReadLineAsync(deadline.Token)
                                if not (isNull endOfStream) then failwithf "Unexpected second request on connection: %A" endOfStream
                    with :? OperationCanceledException when deadline.IsCancellationRequested -> ()
                }

            let options = ProcessStartInfo("dotnet", UseShellExecute = false)
            options.Environment["DOTREC_AUDIT_DIR"] <- Path.Combine(workspace.FullName, "audit")
            for arg in [ cli; "run-graph"; graphFile; "--pid"; string pid; "--backends"; "agent"; "--trace"; traceFile ] do
                options.ArgumentList.Add arg
#if JOURNAL_RUNTIME
            options.ArgumentList.Add "--journal"
            options.ArgumentList.Add "--journal-values"
            options.RedirectStandardError <- true
#endif
            let clock = Stopwatch.StartNew()
            use child = Process.Start options
#if JOURNAL_RUNTIME
            let stderr = child.StandardError.ReadToEndAsync()
#endif
            try
                if not (child.WaitForExit(10000)) then
                    child.Kill()
                    child.WaitForExit()
                    failwith "CLI did not stop after the Agent reply deadline"
            finally
                deadline.Cancel()
                server.GetAwaiter().GetResult()
            let elapsed = clock.ElapsedMilliseconds
#if JOURNAL_RUNTIME
            let diagnostics = stderr.GetAwaiter().GetResult()
            journalPath <-
                diagnostics.Split('\n', StringSplitOptions.TrimEntries)
                |> Array.tryPick (fun line ->
                    if line.StartsWith("journal: ", StringComparison.Ordinal) then Some (line.Substring(9))
                    else None)
            if journalPath.IsNone then failwithf "CLI did not save a journal: %s" diagnostics
#endif
            if child.ExitCode <> 1 then failwithf "Unexpected CLI exit code: %d" child.ExitCode

            use doc = JsonDocument.Parse(File.ReadAllText traceFile)
            let trace = doc.RootElement.[0]
            let stateElapsed = trace.GetProperty("elapsedMs").GetInt64()
            if stateElapsed < 750L || stateElapsed >= 2000L then
                failwithf "Retry exceeded the state deadline tolerance: %d ms" stateElapsed
            let dispatches = trace.GetProperty("attempts").EnumerateArray() |> Seq.map (fun attempt -> attempt.GetProperty("dispatch")) |> Seq.toList
            let expected (dispatch: JsonElement) kind reason =
                dispatch.GetProperty("kind").GetString() = kind && dispatch.GetProperty("reason").GetString() = reason
            match dispatches with
            | [ first; second ] when expected first "NotSent" "not found" && expected second "MaybeSent" "timeout" -> ()
            | _ -> failwithf "Unexpected trace dispatches: %A" dispatches
            if trace.GetProperty("outcome").GetString() <> "OutcomeUnknown" ||
               trace.GetProperty("redispatch").GetProperty("allowed").GetBoolean() then
                failwithf "Unexpected CLI trace: %s" (trace.GetRawText())
            let clicks = requests |> Seq.filter ((=) "click\tprobe") |> Seq.length
            if clicks <> 2 then failwithf "Expected an initial miss and one retry, got %d clicks" clicks
#if JOURNAL_RUNTIME
            let replayOptions = ProcessStartInfo("dotnet", UseShellExecute = false, RedirectStandardOutput = true)
            for arg in [ cli; "replay"; journalPath.Value; "--graph"; graphFile; "--strict"; "--verify" ] do
                replayOptions.ArgumentList.Add arg
            use replay = Process.Start replayOptions
            let replayStdout = replay.StandardOutput.ReadToEndAsync()
            if not (replay.WaitForExit(10000)) then
                replay.Kill()
                replay.WaitForExit()
                failwith "CLI strict replay did not finish"
            let report = replayStdout.GetAwaiter().GetResult()
            use replayDoc = JsonDocument.Parse report
            let result = replayDoc.RootElement
            let replayed = result.GetProperty("outcomes").[0].GetProperty("outcome")
            if replay.ExitCode <> 0 || result.GetProperty("unusedDispatches").GetArrayLength() <> 0 ||
               JsonSerializer.Serialize(replayed) <> JsonSerializer.Serialize(trace) then
                failwithf "Unexpected strict replay: %s" report
            printfn "PASS strict journal replay reproduced the live trace with no unused dispatches"
#endif
            printfn "PASS CLI elapsed_ms=%d outcome=OutcomeUnknown retry_dispatch=MaybeSent timeout click_requests=%d state_elapsed_ms=%d" elapsed clicks stateElapsed
        finally
#if JOURNAL_RUNTIME
            journalPath |> Option.iter File.Delete
#endif
            workspace.Delete(true)

    run ()
