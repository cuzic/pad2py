// Run with references to the candidate dotrec-dsl.dll and FSharp.SystemTextJson.dll.
open System
open System.Diagnostics
open System.IO
open System.IO.Pipes
open System.Reflection
open System.Text
open System.Threading
open System.Threading.Tasks
open DotRec.Ir
open DotRec.Outcome
open DotRec.RunGraph

let cli =
    match fsi.CommandLineArgs |> Array.skip 1 with
    | [| path |] -> Assembly.LoadFrom(Path.GetFullPath(path))
    | _ -> failwith "Specify the candidate CLI dotrec.dll"

let sendTo = cli.GetType("Program", throwOnError = true).GetMethod("SendTo", BindingFlags.Static ||| BindingFlags.NonPublic)
if isNull sendTo then failwith "Could not locate the CLI Agent transport"

let run replyLost throughGraph =
    let pid = Environment.ProcessId
    use ready = new CancellationTokenSource(TimeSpan.FromSeconds(8.0))
    use pipe = new NamedPipeServerStream($"dotrec_{pid}", PipeDirection.InOut, 1, PipeTransmissionMode.Byte, PipeOptions.Asynchronous)
    let reply = """{"ok":true,"dispatch":"sent"}"""
    let budgetMs = 1000L
    let clock = Stopwatch()
    let remaining () = int (max 0L (budgetMs - clock.ElapsedMilliseconds))

    let server =
        task {
            try
                do! pipe.WaitForConnectionAsync(ready.Token)
                use reader = new StreamReader(pipe, Encoding.UTF8, false, 4096, true)
                use writer = new StreamWriter(pipe, UTF8Encoding(false), 4096, true)
                let! request = reader.ReadLineAsync(ready.Token)
                let receivedAt = clock.ElapsedMilliseconds
                if request <> "click\tprobe" || receivedAt >= budgetMs then
                    failwithf "Unexpected request %A at %d ms" request receivedAt
                do! Task.Delay(remaining () + 150, ready.Token)
                if not replyLost then
                    do! writer.WriteLineAsync(reply)
                    do! writer.FlushAsync(ready.Token)
                return receivedAt
            finally
                pipe.Dispose()
        }

    let requests = ResizeArray<string>()
    let send (line: string) =
        requests.Add line
        match line with
        | "click\tprobe" when requests.Count = 1 -> sendTo.Invoke(null, [| box pid; box line |]) :?> string
        | ("resolve\tprobe" | "resolve\tprobe\tinvoke") when throughGraph -> """{"ok":false,"error":"not found"}"""
        | _ -> failwithf "Unexpected Agent request: %s" line
    let agent = agentBackend send
    let action = Invoke(XName "probe", [ Edit ])
    let state =
        { Id = "S1"; Label = "probe"; Pre = []; Instr = action
          BindsTo = None; Post = []; Forbidden = []; Idempotency = None; AbsenceProof = None
          Wait = Immediate; TimeoutMs = 1000<ms>; Retries = 2; Next = ""; Provenance = None }
    clock.Start()
    let result =
        if throughGraph then
            let backend = { agent with Modal = fun () -> Ok [] }
            match runState [ backend ] state with
            | OutcomeUnknown { Attempts = [ attempt ]; Redispatch = Some { Allowed = false } } -> Some attempt.Dispatch
            | outcome -> failwithf "Unexpected workflow outcome: %A" outcome
        else
            agent.TryDispatch action Edit None None (Some remaining)
            |> Option.map (fun response -> response.Attempt.Dispatch)
    let returnedAt = clock.ElapsedMilliseconds
    let receivedAt = server.GetAwaiter().GetResult()
    let dispatch =
        match replyLost, result with
        | false, Some Sent -> "Sent"
        | true, Some (MaybeSent _) -> "MaybeSent"
        | _ -> failwithf "Unexpected Agent result at %d ms: %A" returnedAt result
    if returnedAt <= budgetMs then
        failwithf "Agent returned before the delayed server closed at %d ms" returnedAt
    let diagnostics = requests |> Seq.skip 1 |> Seq.toList
    let isDiagnostic line = line = "resolve\tprobe" || line = "resolve\tprobe\tinvoke"
    if requests[0] <> "click\tprobe" || not (List.forall isDiagnostic diagnostics) || (not throughGraph && not diagnostics.IsEmpty) then
        failwithf "Unexpected Agent requests: %A" requests
    printfn "PASS graph=%b reply_lost=%b request_ms=%d returned_ms=%d budget_ms=%d dispatch=%s clicks=1 diagnostics=%d"
        throughGraph replyLost receivedAt returnedAt budgetMs dispatch diagnostics.Length

run false false
run true false
run true true
