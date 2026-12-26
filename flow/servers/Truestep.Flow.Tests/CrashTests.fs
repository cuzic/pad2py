/// kill -9 tests: the real fs server runs as a child process (the test-only crash host), is killed at a chosen point of a
/// call, started again on the same journal directory and sent the same callId again.
module Truestep.Flow.Tests.CrashTests

open System
open System.IO
open System.Collections.Generic
open System.Text.Json
open System.Text.Json.Nodes
open Expecto
open ModelContextProtocol.Client
open Truestep.Flow.Actions.Journal

let private hostDll = Path.Combine(AppContext.BaseDirectory, "Truestep.Flow.CrashHost.dll")

let private startWith (journalDir: string) (fault: string) (compactBytes: int) : McpClient =
    let args = [| yield hostDll; yield "--journal-dir"; yield journalDir; yield "--journal-allow-volatile"
                  if fault <> "" then yield! [ "--fault"; fault ]
                  if compactBytes > 0 then yield! [ "--compact-bytes"; string compactBytes ] |]
    let opts = StdioClientTransportOptions(Name = "crash-host", Command = "dotnet", Arguments = args)
    opts.EnvironmentVariables <- Dictionary<string, string | null>(dict [ "XDG_CONFIG_HOME", journalDir + "-config" ])
    McpClient.CreateAsync(new StdioClientTransport(opts)).GetAwaiter().GetResult()

let private start (journalDir: string) (fault: string) : McpClient = startWith journalDir fault 0

type private Reply =
    | Ok of JsonNode
    | Err of code: string * message: string
    | Died

let private call (c: McpClient) (tool: string) (json: string) : Reply =
    let args = Collections.Generic.Dictionary<string, obj>()
    for kv in (JsonNode.Parse json).AsObject() do args[kv.Key] <- box (JsonSerializer.Deserialize<JsonElement>(kv.Value.ToJsonString()))
    try
        let r = c.CallToolAsync(tool, args).AsTask().GetAwaiter().GetResult()
        if defaultArg (Option.ofNullable r.IsError) false then
            let e = r.Meta["truestep/error"]
            Err(e["code"].GetValue<string>(), e["message"].GetValue<string>())
        else Ok(JsonNode.Parse(r.StructuredContent.Value.GetRawText()))
    with _ -> Died

let private rowTypes (dir: string) (callId: string) =
    [ for f in Directory.GetFiles(dir, "seg-*.jsonl") |> Array.sort do
        let bytes = Posix.readFrom f 0L
        let mutable start = 0
        for i in 0 .. bytes.Length - 1 do
            if bytes[i] = 10uy then
                match decodeLine (Array.sub bytes start (i - start)) (i - start) with
                | Some r when not (isNull r["callId"]) && r["callId"].GetValue<string>() = callId -> yield r["t"].GetValue<string>()
                | _ -> ()
                start <- i + 1 ]

/// Kill at `fault` during a delete, restart, retry the same callId; returns (the reply of the retry, whether the file still exists, journal row types).
let private scenario (fault: string) =
    let root = Path.Combine(Path.GetTempPath(), "truestep-crash-" + Guid.NewGuid().ToString("N"))
    Directory.CreateDirectory root |> ignore
    let journal = Path.Combine(root, "journal")
    let file = Path.Combine(root, "victim.txt")
    File.WriteAllText(file, "x")
    let input = JsonObject([ KeyValuePair("path", JsonValue.Create file :> JsonNode); KeyValuePair("callId", JsonValue.Create "crash-1" :> JsonNode) ]).ToJsonString()
    try
        let first =
            let c = start journal fault
            try call c "fs.delete_file" input
            finally (try c.DisposeAsync().AsTask().GetAwaiter().GetResult() with _ -> ())
        Expect.equal first Died "the first server was killed before it could answer"
        let c2 = start journal ""
        try
            let retry = call c2 "fs.delete_file" input
            // the same callId again: whatever it answered, nothing may run a second time
            let again = call c2 "fs.delete_file" input
            retry, again, File.Exists file, rowTypes journal "crash-1"
        finally (try c2.DisposeAsync().AsTask().GetAwaiter().GetResult() with _ -> ())
    finally (try Directory.Delete(root, true) with _ -> ())

/// Several servers in a row on one journal directory, each with a fault (and a compaction threshold; 0 = the default).
/// Every server but the last is expected to die: the first on the call, the others while starting up or during the call.
/// The last one (fault "") answers the same callId twice. Returns (retry, again, file exists, row types).
let private chain (steps: (string * int) list) =
    let root = Path.Combine(Path.GetTempPath(), "truestep-crash-" + Guid.NewGuid().ToString("N"))
    Directory.CreateDirectory root |> ignore
    let journal = Path.Combine(root, "journal")
    let file = Path.Combine(root, "victim.txt")
    File.WriteAllText(file, "x")
    let input = JsonObject([ KeyValuePair("path", JsonValue.Create file :> JsonNode); KeyValuePair("callId", JsonValue.Create "crash-1" :> JsonNode) ]).ToJsonString()
    let dispose (c: McpClient) = try c.DisposeAsync().AsTask().GetAwaiter().GetResult() with _ -> ()
    try
        for fault, compact in steps do
            // a server that is killed while starting up never gets a client
            match (try Some(startWith journal fault compact) with _ -> None) with
            | None -> ()
            | Some c ->
                try
                    let r = call c "fs.delete_file" input
                    Expect.equal r Died (sprintf "the server with fault '%s' was killed before it could answer" fault)
                finally dispose c
        let c = start journal ""
        try
            let retry = call c "fs.delete_file" input
            let again = call c "fs.delete_file" input
            retry, again, File.Exists file, rowTypes journal "crash-1"
        finally dispose c
    finally (try Directory.Delete(root, true) with _ -> ())

let private isSuccess = function Ok _ -> true | _ -> false

let crashTests =
    testList "crash (kill -9 of the real server process)"
        [ testCase "--journal=none registers only the actions that never need a callId; a refused directory stops the server with a non-zero exit" (fun () ->
            let root = Path.Combine(Path.GetTempPath(), "truestep-none-" + Guid.NewGuid().ToString("N"))
            Directory.CreateDirectory root |> ignore
            try
                let opts = StdioClientTransportOptions(Name = "none", Command = "dotnet", Arguments = [| hostDll; "--journal=none" |])
                let c = McpClient.CreateAsync(new StdioClientTransport(opts)).GetAwaiter().GetResult()
                try
                    let names = c.ListToolsAsync().AsTask().GetAwaiter().GetResult() |> Seq.map (fun t -> t.Name) |> Set.ofSeq
                    Expect.contains names "fs.read_text" "an idempotent tool stays"
                    Expect.isFalse (names.Contains "fs.delete_file") "a tool that needs a callId is not offered without a journal"
                finally c.DisposeAsync().AsTask().GetAwaiter().GetResult()
                // a directory that others can write is refused
                let bad = Path.Combine(root, "bad")
                Directory.CreateDirectory bad |> ignore
                File.SetUnixFileMode(bad, UnixFileMode.UserRead ||| UnixFileMode.UserWrite ||| UnixFileMode.UserExecute ||| UnixFileMode.OtherWrite)
                let psi = Diagnostics.ProcessStartInfo("dotnet", [ hostDll; "--journal-dir"; bad; "--journal-allow-volatile" ])
                psi.RedirectStandardError <- true
                psi.Environment["XDG_CONFIG_HOME"] <- Path.Combine(root, "cfg")
                use p = Diagnostics.Process.Start psi
                let err = p.StandardError.ReadToEnd()
                p.WaitForExit()
                Expect.equal p.ExitCode 1 "refused"
                Expect.stringContains err "writable by others" "says why"
            finally (try Directory.Delete(root, true) with _ -> ()))
          testCase "killed before Started is written: only Claimed is on disk, the retry runs the delete once" (fun () ->
            let retry, again, exists, rows = scenario "before-started-write"
            Expect.isTrue (isSuccess retry) (sprintf "retry: %A" retry)
            Expect.isFalse exists "the file is gone"
            Expect.isTrue (isSuccess again) "a second retry gets the recorded result"
            Expect.equal (List.length (rows |> List.filter ((=) "Finished"))) 1 (sprintf "one Finished: %A" rows))
          testCase "killed after Started was written but before its fsync (the page cache keeps the row, so this is the same disk state as a kill right after the fsync; the unsynced case is forged in-process): the original state is seen and the tool proves it, so the retry runs (NotSent)" (fun () ->
            let retry, _, exists, rows = scenario "before-started-sync"
            Expect.isTrue (isSuccess retry) (sprintf "retry: %A" retry)
            Expect.isFalse exists "the file is gone"
            Expect.contains rows "NotSent" (sprintf "reconciled as not sent: %A" rows))
          testCase "killed after the effect and before Finished: the retry reconciles to Done without deleting again" (fun () ->
            let retry, _, exists, rows = scenario "after-effect"
            Expect.isTrue (isSuccess retry) (sprintf "retry: %A" retry)
            Expect.isFalse exists "the file is gone"
            Expect.contains rows "Reconciling" (sprintf "reconcile: %A" rows)
            Expect.isFalse (List.contains "NotSent" rows) "the intended state was seen: not run again"
            match retry with
            | Ok o -> (let ev = o["verification"]["evidence"] in Expect.isTrue (ev["reconciled"].GetValue<bool>()) "Done through the reconcile")
            | _ -> ())
          testCase "killed after Finished is durable and before the reply: the retry gets the recorded result" (fun () ->
            let retry, again, exists, rows = scenario "after-finished-sync"
            Expect.isTrue (isSuccess retry) (sprintf "retry: %A" retry)
            Expect.isTrue (isSuccess again) "again"
            Expect.isFalse exists "the file is gone"
            // the recorded result was served: no reconcile and no second attempt happened
            Expect.isFalse (List.exists (fun t -> t = "Reconciling" || t = "NotSent") rows) (sprintf "answered from the record: %A" rows)
            Expect.contains rows "Finished" "Finished is the state")
          testCase "killed during an adoption before its commit row (Adopted): the next server adopts again and the call is reconciled once" (fun () ->
            let retry, again, exists, rows = chain [ "after-effect", 0; "before-adopted-write", 0 ]
            Expect.isTrue (isSuccess retry) (sprintf "retry: %A" retry)
            Expect.isTrue (isSuccess again) "again"
            Expect.isFalse exists "the file is gone"
            Expect.isFalse (List.contains "NotSent" rows) (sprintf "the effect was seen, not run again: %A" rows))
          testCase "killed right after the Adopted row of an adoption is durable (the source not yet deleted): the next server settles it" (fun () ->
            let retry, again, exists, rows = chain [ "after-effect", 0; "after-adopted-sync", 0 ]
            Expect.isTrue (isSuccess retry) (sprintf "retry: %A" retry)
            Expect.isTrue (isSuccess again) "again"
            Expect.isFalse exists "the file is gone"
            Expect.isFalse (List.contains "NotSent" rows) (sprintf "not run again: %A" rows))
          testCase "killed during a compaction before its commit row: the old segment is still the truth, the retry gets the recorded result" (fun () ->
            let retry, again, exists, rows = chain [ "before-adopted-write", 900 ]
            Expect.isTrue (isSuccess retry) (sprintf "retry: %A" retry)
            Expect.isTrue (isSuccess again) "again"
            Expect.isFalse exists "the file is gone"
            Expect.isFalse (List.exists (fun t -> t = "Reconciling" || t = "NotSent") rows) (sprintf "answered from the record: %A" rows))
          testCase "killed during a compaction after its commit row, before the old segment is deleted: the retry gets the recorded result" (fun () ->
            let retry, again, exists, rows = chain [ "after-adopted-sync", 900 ]
            Expect.isTrue (isSuccess retry) (sprintf "retry: %A" retry)
            Expect.isTrue (isSuccess again) "again"
            Expect.isFalse exists "the file is gone"
            Expect.isFalse (List.exists (fun t -> t = "Reconciling" || t = "NotSent") rows) (sprintf "answered from the record: %A" rows)) ]
