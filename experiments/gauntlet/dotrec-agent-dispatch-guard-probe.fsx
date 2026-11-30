open System
open System.IO
open System.IO.Pipes
open System.Reflection
open System.Threading
open System.Threading.Tasks
open DotRec.Ir
open DotRec.Outcome
open DotRec.RunGraph

let guarded, cli =
    let args = fsi.CommandLineArgs |> Array.skip 1
    match args with
    | [| ("guarded" | "baseline") as mode |] -> mode = "guarded", None
    | [| ("guarded" | "baseline") as mode; path |] ->
        mode = "guarded", Some (Assembly.LoadFrom(Path.GetFullPath(path)))
    | _ -> failwith "Specify guarded or baseline and optionally the candidate CLI dotrec.dll"

let exchange line reply =
    match cli with
    | None -> reply
    | Some assembly ->
        let sendTo = assembly.GetType("Program", throwOnError = true).GetMethod("SendTo", BindingFlags.Static ||| BindingFlags.NonPublic)
        if isNull sendTo then failwith "Could not locate the CLI Agent transport"
        let pid = Environment.ProcessId
        use limit = new CancellationTokenSource(TimeSpan.FromSeconds(8.0))
        use pipe = new NamedPipeServerStream($"dotrec_{pid}", PipeDirection.InOut, 1, PipeTransmissionMode.Byte, PipeOptions.Asynchronous)
        let server =
            task {
                try
                    do! pipe.WaitForConnectionAsync(limit.Token)
                    use reader = new StreamReader(pipe, leaveOpen = true)
                    use writer = new StreamWriter(pipe, leaveOpen = true)
                    let! received = reader.ReadLineAsync(limit.Token)
                    if received <> line then failwithf "Expected %A over the pipe, got %A" line received
                    do! writer.WriteLineAsync(reply: string)
                    do! writer.FlushAsync(limit.Token)
                finally
                    pipe.Dispose()
            }
        let result = sendTo.Invoke(null, [| box pid; box line |]) :?> string
        server.GetAwaiter().GetResult()
        result

let click = Invoke(XName "probe", [ Edit ])
let resolve = "resolve\tprobe"
let mutate = "click\t#c17"

for scenario, initialBudget in [ "expired-at-entry", 0; "expired-during-resolve", 100; "expired-during-response", 100 ] do
    let mutable budget = initialBudget
    let calls = ResizeArray<string>()
    let send line =
        calls.Add line
        match line with
        | "resolve\tprobe" ->
            let response = exchange line """{"candidates":[{"ref":"c17","hwnd":42}]}"""
            if scenario = "expired-during-resolve" then budget <- 0
            response
        | "click\t#c17" ->
            let response = exchange line """{"dispatch":"sent"}"""
            budget <- 0
            response
        | _ -> failwithf "Unexpected Agent request: %s" line
    let result = (agentBackend send).TryDispatch click Edit (Some 42L) None (Some (fun () -> budget))
    let expectedCalls, expectedDispatch =
        match guarded, scenario with
        | true, "expired-at-entry" -> [], NotSent "timeout"
        | true, "expired-during-resolve" -> [ resolve ], NotSent "timeout"
        | _ -> [ resolve; mutate ], Sent
    let dispatch = result |> Option.map (fun response -> response.Attempt.Dispatch)
    if Seq.toList calls <> expectedCalls || dispatch <> Some expectedDispatch then
        failwithf "%s: unexpected calls %A and dispatch %A" scenario calls dispatch
    printfn "PASS %s requests=%A dispatch=%A" scenario (Seq.toList calls) expectedDispatch
