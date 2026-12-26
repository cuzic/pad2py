/// Generic golden-test runner. Every case in tests/golden/<action-id>/*.json is executed through a
/// real MCP client talking to the real Truestep.Flow.Fs stdio server (same code path as production).
///
/// (A read-only action declared `unverifiable` returns status Unverifiable; every other action must return Verified unless the case pins `verification`.)
/// Case file:
///   { "setup": { "a.txt": "text" | {"text": "...", "encoding": "shift_jis"} },   files created under ${ROOT}
///     "input":  { ...tool arguments, may use ${ROOT} and ${CASE} ... },
///     "expect": { "output": {...} }  or  { "error": "ErrorCode", "message": "substring (optional)" },
///     "files":  { "b.txt": "expected content" | null (must not exist) },
///     "setupDirs": ["empty"], "setupZips": { "in.zip": { "a.txt": "text", "d/": null } },     (more fixtures)
///     "dirs": { "d": true | false }, "zips": { "out.zip": { "a.txt": "text", "d/": null } } }  (more checks; a zip is compared by its complete entry list)
///   or "steps": [ { "input": ..., "expect": ... }, ... ] instead of input/expect (sequential calls).
///   A step `{ "restart": true }` stops the server process and starts a new one on the same call journal: what a
///   restarted server answers for a callId it saw before the restart. (A case with a restart step gets its own server processes.)
module Truestep.Flow.Tests.Program

open System
open System.IO
open System.Text
open System.Text.Json
open System.Text.Json.Nodes
open Expecto
open ModelContextProtocol.Client

let goldenDir =
    let rec up (d: DirectoryInfo) =
        if isNull d then failwith "tests/golden not found"
        elif Directory.Exists(Path.Combine(d.FullName, "tests", "golden")) then Path.Combine(d.FullName, "tests", "golden")
        else up d.Parent
    up (DirectoryInfo AppContext.BaseDirectory)

/// One real MCP client per server executable (fs and zip), started on first use. An action id `zip.*` goes to the zip server.
let private clients = Collections.Concurrent.ConcurrentDictionary<string, Lazy<McpClient>>()
let serverOf (actionId: string) = if actionId.StartsWith "zip." then "Truestep.Flow.Zip" else "Truestep.Flow.Fs"

/// Journal directories of the shared servers (one per server, fresh per test run, removed at the end).
let private journalRoot = lazy (Path.Combine(Path.GetTempPath(), "truestep-golden-journal-" + Guid.NewGuid().ToString("N")))

/// Start a server process with its own journal directory (`journalDir`).
let startServer (name: string) (journalDir: string) : McpClient =
    let dll = Path.Combine(AppContext.BaseDirectory, name + ".dll")
    let args = [| dll; "--journal-dir"; journalDir; "--journal-allow-volatile" |]
    let opts = StdioClientTransportOptions(Name = name.ToLowerInvariant(), Command = "dotnet", Arguments = args)
    // The fingerprint key lives under the config directory: keep it with the journal, never in the user's own.
    opts.EnvironmentVariables <- Collections.Generic.Dictionary<string, string | null>(dict [ "XDG_CONFIG_HOME", journalDir + "-config" ])
    McpClient.CreateAsync(new StdioClientTransport(opts)).GetAwaiter().GetResult()

let clientFor (actionId: string) : McpClient =
    let server = serverOf actionId
    clients.GetOrAdd(server, fun name -> lazy (startServer name (Path.Combine(journalRoot.Value, name)))).Value
let disposeClients () =
    for c in clients.Values do
        if c.IsValueCreated then c.Value.DisposeAsync().AsTask().GetAwaiter().GetResult()
    if journalRoot.IsValueCreated then (try Directory.Delete(journalRoot.Value, true) with _ -> ())

let subst (root: string) (case: string) (text: string) =
    let esc (s: string) = JsonEncodedText.Encode(s).ToString()
    text.Replace("${ROOT}", esc root).Replace("${CASE}", esc case)

let runCase (actionId: string) (file: string) =
    let caseName = Path.GetFileNameWithoutExtension file
    let root = Path.Combine(Path.GetTempPath(), "truestep-golden-" + Guid.NewGuid().ToString("N"))
    Directory.CreateDirectory root |> ignore
    // A case with a `restart` step runs against its own server processes (with a journal inside the case's root), so that
    // restarting does not disturb the shared servers other cases are using.
    let own = Collections.Generic.Dictionary<string, McpClient>()
    let stopOwn () =
        for c in own.Values do (try c.DisposeAsync().AsTask().GetAwaiter().GetResult() with _ -> ())
        own.Clear()
    try
        let json = JsonNode.Parse(subst root (actionId + "/" + caseName) (File.ReadAllText file))
        if not (isNull json["onlyOn"]) && json["onlyOn"].GetValue<string>() = "non-windows" && OperatingSystem.IsWindows() then
            skiptest "case pins the non-Windows behaviour"
        for d in (match json["setupDirs"] with null -> [] | s -> [ for x in s.AsArray() -> x.GetValue<string>() ]) do
            Directory.CreateDirectory(Path.Combine(root, d)) |> ignore
        for kv in (match json["setupZips"] with null -> JsonObject() | s -> s.AsObject()) do
            let p = Path.Combine(root, kv.Key)
            Directory.CreateDirectory(Path.GetDirectoryName p) |> ignore
            use z = IO.Compression.ZipFile.Open(p, IO.Compression.ZipArchiveMode.Create)
            for e in kv.Value.AsObject() do
                let entry = z.CreateEntry e.Key
                if not (isNull e.Value) then
                    use w = new StreamWriter(entry.Open(), UTF8Encoding(false))
                    w.Write(e.Value.GetValue<string>())
        for kv in (match json["setup"] with null -> JsonObject() | s -> s.AsObject()) do
            let p = Path.Combine(root, kv.Key)
            Directory.CreateDirectory(Path.GetDirectoryName p) |> ignore
            match kv.Value with
            | :? JsonObject as o ->
                let enc = Encoding.GetEncoding(o["encoding"].GetValue<string>(), EncoderExceptionFallback(), DecoderExceptionFallback())
                let bom = match o["bom"] with null -> false | b -> b.GetValue<bool>()
                let body = enc.GetBytes(o["text"].GetValue<string>())
                File.WriteAllBytes(p, (if bom then Array.append (enc.GetPreamble()) body else body))
            | v -> File.WriteAllText(p, v.GetValue<string>(), UTF8Encoding(false))
        let steps =
            match json["steps"] with
            | null -> [ json ]
            | s -> [ for x in s.AsArray() -> x ]
        let hasRestart = steps |> List.exists (fun st -> not (isNull st["restart"]))
        let clientOf (id: string) =
            if not hasRestart then clientFor id
            else
                let name = serverOf id
                match own.TryGetValue name with
                | true, c -> c
                | _ ->
                    let c = startServer name (Path.Combine(root, ".journal-" + name))
                    own[name] <- c
                    c
        for step in steps do
          if not (isNull step["restart"]) then
            // The server process is stopped (its journal stays) and the next step starts a new one on the same journal.
            stopOwn ()
          else
            let args = Collections.Generic.Dictionary<string, obj>()
            for kv in step["input"].AsObject() do args[kv.Key] <- box (JsonSerializer.Deserialize<JsonElement>(kv.Value.ToJsonString()))
            let res = (clientOf actionId).CallToolAsync(actionId, args).AsTask().GetAwaiter().GetResult()
            let expect = step["expect"]
            let structured = if res.StructuredContent.HasValue then JsonNode.Parse(res.StructuredContent.Value.GetRawText()) else null
            match expect["error"] with
            | null ->
                Expect.isFalse (defaultArg (Option.ofNullable res.IsError) false) (sprintf "unexpected error: %A" structured)
                // flow spec: every success carries `verification`. By default a case only needs status Verified
                // (so the existing cases stay short); a case that lists "verification" in `expect` pins the whole object.
                let verification = structured["verification"]
                Expect.isNotNull verification "result carries verification"
                let body = structured.DeepClone().AsObject()
                body.Remove "verification" |> ignore
                match expect["verification"] with
                | null ->
                    let declaredUnverifiable = Truestep.Flow.Tests.Vectors.allActions |> List.exists (fun a -> a.Id = actionId && (match a.Verify with Truestep.Flow.Actions.Dsl.Unverifiable _ -> true | _ -> false))
                    Expect.equal (verification["status"].GetValue<string>()) (if declaredUnverifiable then "Unverifiable" else "Verified") "verification status"
                | v -> Expect.isTrue (JsonNode.DeepEquals(verification, v)) (sprintf "verification mismatch\n  actual:   %s\n  expected: %s" (verification.ToJsonString()) (v.ToJsonString()))
                Expect.isTrue (JsonNode.DeepEquals(body, expect["output"])) (sprintf "output mismatch\n  actual:   %s\n  expected: %s" (body.ToJsonString()) (expect["output"].ToJsonString()))
            | code ->
                // Error shape (flow spec): no structuredContent; {code, message} in _meta["truestep/error"] and in the text.
                Expect.isTrue (defaultArg (Option.ofNullable res.IsError) false) "expected a tool error"
                Expect.isFalse res.StructuredContent.HasValue "an error must not carry structuredContent"
                let err = res.Meta["truestep/error"]
                Expect.equal (err["code"].GetValue<string>()) (code.GetValue<string>()) "error code (_meta)"
                let text = (res.Content |> Seq.head :?> ModelContextProtocol.Protocol.TextContentBlock).Text
                Expect.isTrue (text.StartsWith(code.GetValue<string>() + ": ")) (sprintf "text content starts with the code: %s" text)
                match expect["message"] with
                | null -> ()
                | m -> Expect.stringContains (err["message"].GetValue<string>()) (m.GetValue<string>()) "error message"
        match json["files"] with
        | null -> ()
        | files ->
            for kv in files.AsObject() do
                let p = Path.Combine(root, kv.Key)
                match kv.Value with
                | null -> Expect.isFalse (File.Exists p) (sprintf "%s should not exist" kv.Key)
                | v ->
                    Expect.isTrue (File.Exists p) (sprintf "%s should exist" kv.Key)
                    Expect.equal ((File.ReadAllText(p, UTF8Encoding(false))).Replace("\r\n", "\n")) (v.GetValue<string>().Replace("\r\n", "\n")) (sprintf "content of %s" kv.Key)
        // "dirs": { "d": true | false } says whether the directory must exist; "zips": { "out.zip": { entry: text | null (a directory marker) } } is the complete entry list.
        match json["dirs"] with
        | null -> ()
        | dirs -> for kv in dirs.AsObject() do Expect.equal (Directory.Exists(Path.Combine(root, kv.Key))) (kv.Value.GetValue<bool>()) (sprintf "directory %s" kv.Key)
        match json["zips"] with
        | null -> ()
        | zips ->
            for kv in zips.AsObject() do
                use z = IO.Compression.ZipFile.OpenRead(Path.Combine(root, kv.Key))
                let actual =
                    [ for e in z.Entries ->
                        e.FullName, (if e.FullName.EndsWith "/" then null else (use r = new StreamReader(e.Open(), UTF8Encoding(false)) in r.ReadToEnd())) ]
                    |> List.sortBy fst
                let expected = [ for e in kv.Value.AsObject() -> e.Key, (if isNull e.Value then null else e.Value.GetValue<string>()) ] |> List.sortBy fst
                Expect.equal actual expected (sprintf "entries of %s" kv.Key)
        // "zipComments": { "out.zip": "comment" } is the archive comment.
        match json["zipComments"] with
        | null -> ()
        | cs ->
            for kv in cs.AsObject() do
                use z = IO.Compression.ZipFile.OpenRead(Path.Combine(root, kv.Key))
                Expect.equal z.Comment (kv.Value.GetValue<string>()) (sprintf "comment of %s" kv.Key)
    finally
        stopOwn ()
        try Directory.Delete(root, true) with _ -> ()

// ---- Runtime semantics that the stateless golden files cannot show (in-process, synthetic actions) ----
open System.Threading
open System.Collections.Generic
open Truestep.Flow.Actions
open Truestep.Flow.Actions.Dsl
open Truestep.Flow.Actions.Schema
open Truestep.Flow.Actions.Runtime

type DemoError = Early | Late

let modeArg = Arg.str "mode" "block | early | late | ok"

let demoAction (entered: ManualResetEventSlim) (gate: ManualResetEventSlim) =
    action<DemoError> "demo.act" "synthetic" {
        arg modeArg
        returns (record [ "done", Bool ])
        spawns false; safety Safety.destructiveRepeating
        unverifiable "synthetic action: nothing outside the process to look at"
        errors (fun e -> sprintf "%A" e) (function Early -> BeforeEffect | Late -> MaybeAfterEffect)
        run (fun a ->
            match a.Get modeArg with
            | "block" -> entered.Set(); gate.Wait(); Ok(Json.reply [ "done", Json.bool true ])
            | "early" -> Error Early
            | "late" -> Error Late
            | _ -> Ok(Json.reply [ "done", Json.bool true ]))
    }

let recordAction =
    action<DemoError> "demo.rec" "synthetic" {
        arg (Arg.json "r" "a record" (record [ "a", Int ]))
        returns (record [ "done", Bool ])
        safety Safety.readOnly
        unverifiable "synthetic"
        errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
        run (fun _ -> Ok(Json.reply [ "done", Json.bool true ]))
    }

let call (store: IdempotencyStore) act (json: string) =
    let d = JsonSerializer.Deserialize<Collections.Generic.Dictionary<string, JsonElement>>(json)
    invoke store act d CancellationToken.None

let code = function Success _ -> "Success" | Failure e -> e.Code

let runtimeTests =
    testList "runtime"
        [ testCase "in-flight duplicate gets InFlight; other keys are not blocked; result is cached afterwards" (fun () ->
            let entered, gate = new ManualResetEventSlim(false), new ManualResetEventSlim(false)
            let act = demoAction entered gate
            let store = IdempotencyStore()
            let first = Threading.Tasks.Task.Run(fun () -> call store act """{"mode":"block","callId":"k"}""")
            entered.Wait()
            Expect.equal (code (call store act """{"mode":"block","callId":"k"}""")) "InFlight" "same key, same args, still running"
            Expect.equal (code (call store act """{"mode":"ok","callId":"k"}""")) "IdempotencyKeyReused" "same key, other args"
            Expect.equal (code (call store act """{"mode":"ok","callId":"other"}""")) "Success" "another key must not wait for the running one"
            gate.Set()
            Expect.equal (code (first.Result)) "Success" "first call finishes"
            Expect.equal (code (call store act """{"mode":"block","callId":"k"}""")) "Success" "cached result")
          testCase "BeforeEffect failure is not cached; MaybeAfterEffect failure makes the retry OutcomeUnknown" (fun () ->
            let act = demoAction (new ManualResetEventSlim(false)) (new ManualResetEventSlim(true))
            let store = IdempotencyStore()
            Expect.equal (code (call store act """{"mode":"early","callId":"e"}""")) "Early" "first"
            Expect.equal (code (call store act """{"mode":"early","callId":"e"}""")) "Early" "retry runs again"
            Expect.equal (code (call store act """{"mode":"late","callId":"l"}""")) "Late" "first"
            Expect.equal (code (call store act """{"mode":"late","callId":"l"}""")) "OutcomeUnknown" "retry must not re-run"
            Expect.equal (code (call store act """{"mode":"ok","callId":"l"}""")) "IdempotencyKeyReused" "other args are still rejected")
          testCase "Started without Finished after a restart becomes OutcomeUnknown" (fun () ->
            let entered, gate = new ManualResetEventSlim(false), new ManualResetEventSlim(false)
            let act = demoAction entered gate
            let store = IdempotencyStore()
            let first = Threading.Tasks.Task.Run(fun () -> call store act """{"mode":"block","callId":"k"}""")
            entered.Wait()
            store.Restart(fun _ -> false) |> ignore // models loading the persisted journal after the owner died
            Expect.equal (code (call store act """{"mode":"block","callId":"k"}""")) "OutcomeUnknown" "do not re-run"
            gate.Set(); first.Wait())
          testCase "a cancelled call does not start" (fun () ->
            let act = demoAction (new ManualResetEventSlim(false)) (new ManualResetEventSlim(true))
            let store = IdempotencyStore()
            use cts = new CancellationTokenSource()
            cts.Cancel()
            let d = JsonSerializer.Deserialize<Collections.Generic.Dictionary<string, JsonElement>>("""{"mode":"ok","callId":"c"}""")
            Expect.equal (code (invoke store act d cts.Token)) "Cancelled" "cancelled"
            Expect.equal (code (call store act """{"mode":"ok","callId":"c"}""")) "Success" "key was released")
          testCase "Record arguments reject extra keys" (fun () ->
            let store = IdempotencyStore()
            Expect.equal (code (call store recordAction """{"r":{"a":1}}""")) "Success" "ok"
            match call store recordAction """{"r":{"a":1,"b":2}}""" with
            | Failure e -> Expect.equal e.Code "InvalidArgument" "code"; Expect.stringContains e.Message "r.b" "names the field"
            | _ -> failtest "expected failure") ]


// ---- flow spec: verify / VerificationFailed / reconcile (in-process; faults come from the FsOps record) ----
module Fs = Truestep.Flow.Fs.Actions
let allActions = Truestep.Flow.Tests.Vectors.allActions

let tmpDir () =
    let d = Path.Combine(Path.GetTempPath(), "truestep-verify-" + Guid.NewGuid().ToString("N"))
    Directory.CreateDirectory d |> ignore
    d

let callWith (store: IdempotencyStore) act (fields: (string * obj) list) =
    let d = Collections.Generic.Dictionary<string, JsonElement>()
    for (k, v) in fields do d[k] <- JsonSerializer.SerializeToElement v
    invoke store act d CancellationToken.None

let copyArgs (dir: string) mode callId =
    [ "source", box (Path.Combine(dir, "a.txt")); "destination", box (Path.Combine(dir, "b.txt")); "ifExists", box mode; "callId", box callId ]

let successOf = function Success o -> o | Failure e -> failtestf "expected success, got %s: %s" e.Code e.Message
let failureOf = function Failure e -> e | Success o -> failtestf "expected failure, got %s" (o.ToJsonString())
let verificationOf (o: JsonObject) = o["verification"].AsObject()
let failCode r = (failureOf r).Code

/// Run `body` with a temp dir holding a.txt = "new".
let withDir (setup: string -> unit) (body: string -> unit) =
    let dir = tmpDir ()
    try
        File.WriteAllText(Path.Combine(dir, "a.txt"), "new")
        setup dir
        body dir
    finally
        try Directory.Delete(dir, true) with _ -> ()

let real = Fs.realOps
/// The fs actions built from faulty ops (the shipped server uses `realOps`; there is no global hook).
let fsWith (ops: Fs.FsOps) = Fs.make ops
let fsReal = fsWith real
let counter () = ref 0
let incr (c: int ref) = c.Value <- c.Value + 1

let verifyTests =
    testSequenced
    <| testList "verify"
        [ testCase "a successful copy carries Verified evidence from reopening the destination" (fun () ->
            withDir ignore (fun dir ->
                let o = successOf (callWith (IdempotencyStore()) fsReal.CopyFile (copyArgs dir "DoNothing" "c1"))
                let v = verificationOf o
                Expect.equal (v["status"].GetValue<string>()) "Verified" "status"
                Expect.equal (v.["evidence"].["check"].GetValue<string>()) "reopen-compare" "how"
                Expect.equal (v.["evidence"].["size"].GetValue<int64>()) 3L "size"
                Expect.equal (v.["evidence"].["sha256"].GetValue<string>().Length) 64 "hash"))
          testCase "VerificationFailed: the destination is corrupted after the copy; MaybeAfterEffect, and the retry is OutcomeUnknown" (fun () ->
            withDir ignore (fun dir ->
                let store = IdempotencyStore()
                let copies = counter ()
                let fs = fsWith { real with Copy = (fun s d ov -> incr copies; real.Copy s d ov; File.AppendAllText(d, "garbage")) }
                let e = failureOf (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))
                Expect.equal e.Code "VerificationFailed" "code"
                Expect.equal e.Timing MaybeAfterEffect "timing"
                Expect.equal (e.Evidence.["check"].GetValue<string>()) "content-differs" "evidence is attached"
                let e2 = failureOf (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))
                Expect.equal e2.Code "OutcomeUnknown" "the corrupt file is neither the intended nor the original state"
                Expect.equal copies.Value 1 "not run again"))
          testCase "VerificationFailed(Original) then retry is OutcomeUnknown, never NotSent (run had reported success)" (fun () ->
            withDir ignore (fun dir ->
                let store = IdempotencyStore()
                let copies = counter ()
                // run reports success but nothing is there yet (e.g. not visible yet)
                let fs = fsWith { real with Copy = (fun _ _ _ -> incr copies) }
                let e = failureOf (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))
                Expect.equal e.Code "VerificationFailed" "first"
                Expect.equal (e.Evidence.["observed"].GetValue<string>()) "original" "the original state was observed"
                let e2 = failureOf (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))
                Expect.equal e2.Code "OutcomeUnknown" "must not re-run"
                Expect.equal copies.Value 1 "run once"
                Expect.stringContains e2.Message "reported success" "says why"))
          testCase "VerificationFailed also fires for a delete that did not delete" (fun () ->
            withDir (fun dir -> File.WriteAllText(Path.Combine(dir, "d.txt"), "x")) (fun dir ->
                let p = Path.Combine(dir, "d.txt")
                // something puts the file back right after the delete
                let fs = fsWith { real with Delete = (fun p -> real.Delete p; File.WriteAllText(p, "back")) }
                let e = failureOf (callWith (IdempotencyStore()) fs.DeleteFile [ "path", box p; "callId", box "d1" ])
                Expect.equal e.Code "VerificationFailed" "code"))
          testCase "read_text success is verified by a stability check" (fun () ->
            withDir ignore (fun dir ->
                let p = Path.Combine(dir, "a.txt")
                let o = successOf (callWith (IdempotencyStore()) fsReal.ReadText [ "path", box p ])
                Expect.equal ((verificationOf o).["evidence"].["check"].GetValue<string>()) "stable-during-read" "check"))
          testCase "read_text: a file changed during the read is VerificationFailed, and BeforeEffect because a read has no effect" (fun () ->
            withDir ignore (fun dir ->
                let p = Path.Combine(dir, "a.txt")
                let fs = fsWith { real with Read = (fun p -> let b = real.Read p in File.AppendAllText(p, "more"); b) }
                let e = failureOf (callWith (IdempotencyStore()) fs.ReadText [ "path", box p ])
                Expect.equal e.Code "VerificationFailed" "code"
                Expect.equal e.Timing BeforeEffect "a read cannot be 'after the effect'"
                Expect.equal (e.Evidence.["check"].GetValue<string>()) "stable-during-read" "check"))
          testCase "the world changes between Pre and the effect (AddSequentialSuffix): PreconditionChanged, BeforeEffect, then exactly one copy" (fun () ->
            withDir (fun dir -> File.WriteAllText(Path.Combine(dir, "b.txt"), "old")) (fun dir ->
                let store = IdempotencyStore()
                let armed = ref true
                let src, b = Path.Combine(dir, "a.txt"), Path.Combine(dir, "b.txt")
                // capturePre hashes the source last; right after it, someone deletes b.txt
                let fs = fsWith { real with Hash = (fun ct p -> let h = real.Hash ct p in (if armed.Value && p = src then armed.Value <- false; File.Delete b); h) }
                let e = failureOf (callWith store fs.CopyFile (copyArgs dir "AddSequentialSuffix" "c1"))
                Expect.equal e.Code "PreconditionChanged" "code"
                Expect.equal e.Timing BeforeEffect "nothing was done"
                Expect.isFalse (File.Exists(Path.Combine(dir, "b (1).txt"))) "nothing copied"
                // the retry makes a fresh decision: b.txt is free now
                let o = successOf (callWith store fs.CopyFile (copyArgs dir "AddSequentialSuffix" "c1"))
                Expect.equal (o["destination"].GetValue<string>()) b "fresh Pre"
                Expect.isFalse (File.Exists(Path.Combine(dir, "b (1).txt"))) "one copy for one callId"))
          testCase "DoNothing decided in Pre, then the destination vanishes: PreconditionChanged (no false VerificationFailed)" (fun () ->
            withDir (fun dir -> File.WriteAllText(Path.Combine(dir, "b.txt"), "old")) (fun dir ->
                let armed = ref true
                let src, b = Path.Combine(dir, "a.txt"), Path.Combine(dir, "b.txt")
                let fs = fsWith { real with Hash = (fun ct p -> let h = real.Hash ct p in (if armed.Value && p = src then armed.Value <- false; File.Delete b); h) }
                Expect.equal (failCode (callWith (IdempotencyStore()) fs.CopyFile (copyArgs dir "DoNothing" "c1"))) "PreconditionChanged" "code"))
          testCase "create-new loses the race for the name: DestinationExists, BeforeEffect, the other writer's file is untouched" (fun () ->
            withDir ignore (fun dir ->
                let b = Path.Combine(dir, "b.txt")
                let store = IdempotencyStore()
                let fs = fsWith { real with Copy = (fun s d ov -> File.WriteAllText(b, "other writer"); real.Copy s d ov) }
                let e = failureOf (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))
                Expect.equal e.Code "DestinationExists" "code"
                Expect.equal e.Timing BeforeEffect "create-new wrote nothing"
                Expect.equal (File.ReadAllText b) "other writer" "untouched"
                // not Unknown: the retry decides afresh (the name is taken now, DoNothing skips)
                let o = successOf (callWith store fsReal.CopyFile (copyArgs dir "DoNothing" "c1"))
                Expect.isTrue (o["skipped"].GetValue<bool>()) "skipped"))
          testCase "a file replaced by one with the same size and mtime is a different file: PreconditionChanged, not deleted" (fun () ->
            withDir (fun dir -> File.WriteAllText(Path.Combine(dir, "d.txt"), "x")) (fun dir ->
                let d = Path.Combine(dir, "d.txt")
                let mtime = File.GetLastWriteTimeUtc d
                let armed = ref true
                // after Pre has asked for the identity, the file is deleted and re-created with the same content and mtime
                let fs = fsWith { real with Identity = (fun p -> let r = real.Identity p in (if armed.Value then armed.Value <- false; File.Delete p; File.WriteAllText(p, "x"); File.SetLastWriteTimeUtc(p, mtime)); r) }
                let e = failureOf (callWith (IdempotencyStore()) fs.DeleteFile [ "path", box d; "callId", box "d1" ])
                Expect.equal e.Code "PreconditionChanged" "code"
                Expect.isTrue (File.Exists d) "the new file was not deleted"))
          testCase "on Linux the file id (device, inode, birth time) differs for a re-created file even when mtime is restored" (fun () ->
            if not (OperatingSystem.IsLinux()) then skiptest "Linux only"
            withDir (fun dir -> File.WriteAllText(Path.Combine(dir, "d.txt"), "x")) (fun dir ->
                let d = Path.Combine(dir, "d.txt")
                let mtime = File.GetLastWriteTimeUtc d
                let id1 = fst (real.Identity d)
                Expect.isNotNull id1 "statx gives an id on this file system"
                File.Delete d; File.WriteAllText(d, "x"); File.SetLastWriteTimeUtc(d, mtime)
                Expect.notEqual (fst (real.Identity d)) id1 "different file"
                Expect.equal (fst (real.Identity d)) (fst (real.Identity d)) "stable"))
          testCase "weak identity: a delete whose run died before the effect is OutcomeUnknown on retry (Original no longer proves not applied), never re-run" (fun () ->
            withDir (fun dir -> File.WriteAllText(Path.Combine(dir, "d.txt"), "x")) (fun dir ->
                let d = Path.Combine(dir, "d.txt")
                let store = IdempotencyStore()
                let deletes = counter ()
                let weak = fsWith { real with Identity = (fun p -> fst (real.Identity p), false); Delete = (fun p -> incr deletes; failwith "died before the effect") }
                Expect.equal (failCode (callWith store weak.DeleteFile [ "path", box d; "callId", box "d1" ])) "InternalError" "first call"
                let e = failureOf (callWith store weak.DeleteFile [ "path", box d; "callId", box "d1" ])
                Expect.equal e.Code "OutcomeUnknown" "weak identity: not provably unapplied"
                Expect.stringContains e.Message "weak" "says why"
                Expect.equal deletes.Value 1 "not run again"
                Expect.isTrue (File.Exists d) "file still there"))
          testCase "strong identity: the same scenario re-runs once (NotSent), when this file system gives a strong identity" (fun () ->
            withDir (fun dir -> File.WriteAllText(Path.Combine(dir, "d.txt"), "x")) (fun dir ->
                let d = Path.Combine(dir, "d.txt")
                let strongOps = { real with Identity = (fun p -> "test:" + fst (real.Identity p), true) }
                let store = IdempotencyStore()
                let before = fsWith { strongOps with Delete = (fun _ -> failwith "died before the effect") }
                Expect.equal (failCode (callWith store before.DeleteFile [ "path", box d; "callId", box "d1" ])) "InternalError" "first call"
                successOf (callWith store (fsWith strongOps).DeleteFile [ "path", box d; "callId", box "d1" ]) |> ignore
                Expect.isFalse (File.Exists d) "deleted by the re-run"))
          testCase "Linux strong identity is an allowlist of file-system magic numbers; everything else is weak" (fun () ->
            for t in [ 0xEF53L; 0x58465342L; 0x9123683EL; 0x01021994L; 0xF2F52010L ] do
                Expect.isTrue (Truestep.Flow.Fs.Actions.linuxStrongFs t) (sprintf "0x%x is on the list" t)
            // nfs 0x6969, cifs 0xFF534D42, smb2 0xFE534D42, fuse 0x65735546, msdos/vfat 0x4d44, exfat 0x2011BAB0, overlayfs 0x794c7630
            for t in [ 0x6969L; 0xFF534D42L; 0xFE534D42L; 0x65735546L; 0x4d44L; 0x2011BAB0L; 0x794c7630L; 0L ] do
                Expect.isFalse (Truestep.Flow.Fs.Actions.linuxStrongFs t) (sprintf "0x%x is weak" t)
            // a sign-extended 32-bit f_type (btrfs) still matches
            Expect.isTrue (Truestep.Flow.Fs.Actions.linuxStrongFs (int64 (int32 0x9123683EL))) "sign extension")
          testCase "the real identity on this host: strong implies an id; identity comes from one call" (fun () ->
            if not (OperatingSystem.IsLinux()) then skiptest "Linux only"
            withDir (fun dir -> File.WriteAllText(Path.Combine(dir, "a.txt"), "x")) (fun dir ->
                let (id, strong) = real.Identity(Path.Combine(dir, "a.txt"))
                if strong then Expect.isNotNull id "strong has an id"))
          testCase "on Linux a symlink's identity is the link's, not the target's" (fun () ->
            if not (OperatingSystem.IsLinux()) then skiptest "Linux only"
            withDir ignore (fun dir ->
                let a, l = Path.Combine(dir, "a.txt"), Path.Combine(dir, "link.txt")
                File.CreateSymbolicLink(l, a) |> ignore
                if isNull (fst (real.Identity a)) then skiptest "no birth time on this file system"
                Expect.notEqual (fst (real.Identity l)) (fst (real.Identity a)) "link != target"
                Expect.equal (fst (real.Identity l)) (fst (real.Identity l)) "stable"))
          testCase "copy: the source changes between Pre and the effect: PreconditionChanged, BeforeEffect, nothing copied" (fun () ->
            withDir ignore (fun dir ->
                // right after Pre has hashed the source, the source is rewritten
                let armed = ref true
                let fs = fsWith { real with Hash = (fun ct p -> let h = real.Hash ct p in (if armed.Value && p.EndsWith "a.txt" then armed.Value <- false; File.WriteAllText(p, "changed")); h) }
                let e = failureOf (callWith (IdempotencyStore()) fs.CopyFile (copyArgs dir "DoNothing" "c1"))
                Expect.equal e.Code "PreconditionChanged" "code"
                Expect.equal e.Timing BeforeEffect "timing"
                Expect.isFalse (File.Exists(Path.Combine(dir, "b.txt"))) "nothing copied"))
          testCase "Pre saw no file: run reports FileNotFound and never deletes (a file that shows up later is safe)" (fun () ->
            withDir ignore (fun dir ->
                let p = Path.Combine(dir, "late.txt")
                let deletes = counter ()
                let fs = fsWith { real with Delete = (fun p -> incr deletes; real.Delete p) }
                Expect.equal (failCode (callWith (IdempotencyStore()) fs.DeleteFile [ "path", box p; "callId", box "d1" ])) "FileNotFound" "code"
                Expect.equal deletes.Value 0 "no delete"))
          testCase "reconcile -> Done: the effect happened but the call died after it; the retry returns the result with evidence and does not copy again" (fun () ->
            withDir ignore (fun dir ->
                let store = IdempotencyStore()
                let copies = counter ()
                let fs = fsWith { real with Copy = (fun s d ov -> incr copies; real.Copy s d ov; failwith "boom after the effect") }
                Expect.equal (failCode (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))) "InternalError" "first call"
                let o = successOf (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))
                let v = verificationOf o
                Expect.equal (v["status"].GetValue<string>()) "Verified" "status"
                Expect.isTrue (v.["evidence"].["reconciled"].GetValue<bool>()) "marked as reconciled"
                Expect.equal (o["destination"].GetValue<string>()) (Path.Combine(dir, "b.txt")) "rebuilt result"
                Expect.equal copies.Value 1 "copied once"
                Expect.equal (code (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))) "Success" "now cached"))
          testCase "reconcile -> NotSent: the effect did not happen (run did not report success); the retry runs it exactly once more" (fun () ->
            withDir ignore (fun dir ->
                let store = IdempotencyStore()
                let before, after = counter (), counter ()
                let fs = fsWith { real with Copy = (fun s d ov -> incr before; (if before.Value = 1 then failwith "boom before the effect"); real.Copy s d ov; incr after) }
                Expect.equal (failCode (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))) "InternalError" "first call"
                Expect.isFalse (File.Exists(Path.Combine(dir, "b.txt"))) "nothing copied"
                let o = successOf (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))
                Expect.isTrue (isNull (verificationOf o).["evidence"].["reconciled"]) "this is a normal run, not a reconcile"
                Expect.equal (before.Value, after.Value) (2, 1) "attempted twice, took effect once"
                Expect.equal (File.ReadAllText(Path.Combine(dir, "b.txt"))) "new" "content"))
          testCase "reconcile -> NotSent for Overwrite: the old destination is still there unchanged" (fun () ->
            withDir (fun dir -> File.WriteAllText(Path.Combine(dir, "b.txt"), "old")) (fun dir ->
                let store = IdempotencyStore()
                let n = counter ()
                let fs = fsWith { real with Copy = (fun s d ov -> incr n; (if n.Value = 1 then failwith "boom before the effect"); real.Copy s d ov) }
                Expect.equal (failCode (callWith store fs.CopyFile (copyArgs dir "Overwrite" "c1"))) "InternalError" "first call"
                successOf (callWith store fs.CopyFile (copyArgs dir "Overwrite" "c1")) |> ignore
                Expect.equal (File.ReadAllText(Path.Combine(dir, "b.txt"))) "new" "overwritten once"
                Expect.equal n.Value 2 "ran twice in total"))
          testCase "reconcile -> OutcomeUnknown: a half-written destination is neither state; no re-run" (fun () ->
            withDir ignore (fun dir ->
                let store = IdempotencyStore()
                let n = counter ()
                let fs = fsWith { real with Copy = (fun _ d _ -> incr n; File.WriteAllText(d, "ne"); failwith "died while writing") }
                Expect.equal (failCode (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))) "InternalError" "first call"
                let e = failureOf (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))
                Expect.equal e.Code "OutcomeUnknown" "retry"
                Expect.isNotNull e.Evidence "carries what was observed"
                Expect.equal (code (callWith store fs.CopyFile (copyArgs dir "DoNothing" "c1"))) "OutcomeUnknown" "and stays unknown"
                Expect.equal n.Value 1 "never re-run"))
          testCase "reconcile with AddSequentialSuffix finds the destination chosen in Started and does not make a second copy" (fun () ->
            withDir (fun dir -> File.WriteAllText(Path.Combine(dir, "b.txt"), "old")) (fun dir ->
                let store = IdempotencyStore()
                let fs = fsWith { real with Copy = (fun s d ov -> real.Copy s d ov; failwith "died after the effect") }
                Expect.equal (failCode (callWith store fs.CopyFile (copyArgs dir "AddSequentialSuffix" "c1"))) "InternalError" "first call"
                let o = successOf (callWith store fsReal.CopyFile (copyArgs dir "AddSequentialSuffix" "c1"))
                Expect.equal (o["destination"].GetValue<string>()) (Path.Combine(dir, "b (1).txt")) "same name as the first attempt"
                Expect.isFalse (File.Exists(Path.Combine(dir, "b (2).txt"))) "no second copy"
                Expect.equal (File.ReadAllText(Path.Combine(dir, "b.txt"))) "old" "original untouched"))
          testCase "reconcile for delete: Done when the file is gone, NotSent when it is still the same file" (fun () ->
            withDir (fun dir -> File.WriteAllText(Path.Combine(dir, "d.txt"), "x"); File.WriteAllText(Path.Combine(dir, "e.txt"), "y")) (fun dir ->
                let store = IdempotencyStore()
                let d, e = Path.Combine(dir, "d.txt"), Path.Combine(dir, "e.txt")
                let after = fsWith { real with Delete = (fun p -> real.Delete p; failwith "died after the effect") }
                Expect.equal (failCode (callWith store after.DeleteFile [ "path", box d; "callId", box "d1" ])) "InternalError" "first call"
                let o = successOf (callWith store after.DeleteFile [ "path", box d; "callId", box "d1" ])
                Expect.isTrue ((verificationOf o).["evidence"].["reconciled"].GetValue<bool>()) "Done by reconcile"
                let before = fsWith { real with Delete = (fun _ -> failwith "died before the effect") }
                Expect.equal (failCode (callWith store before.DeleteFile [ "path", box e; "callId", box "d2" ])) "InternalError" "first call"
                successOf (callWith store fsReal.DeleteFile [ "path", box e; "callId", box "d2" ]) |> ignore
                Expect.isFalse (File.Exists e) "deleted by the re-run"))
          testCase "restart then retry: Started-without-Finished of a dead owner is reconciled instead of staying unknown" (fun () ->
            withDir ignore (fun dir ->
                let store = IdempotencyStore()
                use entered = new ManualResetEventSlim(false)
                use gate = new ManualResetEventSlim(false)
                let blocking = fsWith { real with Copy = (fun s d ov -> real.Copy s d ov; entered.Set(); gate.Wait()) }
                let first = Threading.Tasks.Task.Run(fun () -> callWith store blocking.CopyFile (copyArgs dir "DoNothing" "c1"))
                entered.Wait()
                Expect.equal (store.Restart(fun _ -> false)) 1 "the owner is dead: the entry becomes Unknown"
                let o = successOf (callWith store fsReal.CopyFile (copyArgs dir "DoNothing" "c1"))
                Expect.isTrue ((verificationOf o).["evidence"].["reconciled"].GetValue<bool>()) "Done by reconcile"
                gate.Set(); first.Wait()))
          testCase "an in-flight entry whose owner is alive is never reconciled" (fun () ->
            withDir ignore (fun dir ->
                let store = IdempotencyStore("owner-A")
                use entered = new ManualResetEventSlim(false)
                use gate = new ManualResetEventSlim(false)
                let copies = counter ()
                let blocking = fsWith { real with Copy = (fun s d ov -> incr copies; entered.Set(); gate.Wait(); real.Copy s d ov) }
                let first = Threading.Tasks.Task.Run(fun () -> callWith store blocking.CopyFile (copyArgs dir "DoNothing" "c1"))
                entered.Wait()
                // another process loads the journal: owner-A is alive, so nothing becomes Unknown
                Expect.equal (store.Restart(fun o -> o = "owner-A")) 0 "live owner"
                Expect.equal (code (callWith store blocking.CopyFile (copyArgs dir "DoNothing" "c1"))) "InFlight" "not reconciled, not re-run"
                Expect.equal copies.Value 1 "one effect"
                gate.Set()
                Expect.equal (code first.Result) "Success" "the owner finishes"
                Expect.equal (File.ReadAllText(Path.Combine(dir, "b.txt"))) "new" "content"))
          testCase "Owner.isAlive: this process is alive, the same pid with another start time is not; a bogus owner is alive" (fun () ->
            let me = Owner.current ()
            Expect.isTrue (Owner.isAlive me) "me"
            let pid = me.Split('@').[0]
            Expect.isFalse (Owner.isAlive (Owner.formatOwner (int pid) "1" (Some Owner.currentScope.Value))) "pid reused: other start time"
            Expect.isTrue (Owner.isAlive "garbage") "garbage: indeterminate, alive")
          testCase "Owner: raw start time is stable (this process, twice) and a spawned child is alive until it is killed" (fun () ->
            Expect.equal (Owner.current ()) (Owner.current ()) "stable"
            Expect.equal (Some(Owner.current ())) (Owner.ofPid Environment.ProcessId) "same through the raw path"
            let psi =
                if OperatingSystem.IsWindows() then Diagnostics.ProcessStartInfo("ping", "-n 30 127.0.0.1")
                else Diagnostics.ProcessStartInfo("sleep", "30")
            psi.RedirectStandardOutput <- true
            use child = Diagnostics.Process.Start psi
            let owner = (Owner.ofPid child.Id).Value
            Expect.equal (Owner.ofPid child.Id) (Some owner) "the child's id is stable"
            Expect.isTrue (Owner.isAlive owner) "child alive"
            child.Kill()
            child.WaitForExit()
            Expect.isFalse (Owner.isAlive owner) "child dead")
          testCase "Owner: /proc/<pid>/stat is parsed after the LAST ')' (comm may hold spaces and parentheses)" (fun () ->
            let rest = "S 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 424242 23 24"
            Expect.equal (Owner.parseProcStat ("123 (a b) c) " + rest)) (Some('S', "424242")) "weird comm"
            Expect.equal (Owner.parseProcStat "123 (x) S 1") None "too short"
            Expect.equal (Owner.parseProcStat "no parens") None "garbage")
          testCase "Owner: a nonexistent pid is dead, an unreadable one is not declared dead" (fun () ->
            Expect.isFalse (Owner.isAlive (Owner.formatOwner 2147483646 "5" (Some Owner.currentScope.Value))) "no such pid"
            Expect.isTrue (Owner.isAlive (Owner.formatOwner Environment.ProcessId "na" (Some Owner.currentScope.Value))) "no stable value to compare: alive")
          testCase "Owner scope: another host or PID namespace is alive, another boot is alive too, no scope or unparseable text is alive, same boot asks the pid" (fun () ->
            let here = ({ Host = "m/pidns:[1]"; Boot = "b1" }: Owner.Scope)
            let lookup r = fun (_: int) -> r
            let owner sc = Owner.formatOwner 42 "100" (Some sc)
            // roundtrip
            Expect.equal (Owner.parseOwner (owner here)) (Some(42, "100", Some here)) "roundtrip"
            Expect.equal (Owner.parseOwner "42@100") (Some(42, "100", None)) "legacy without scope"
            let dead = lookup Owner.NoSuchProcess
            let isAlive sc cur lk = Owner.isAliveWith cur lk (owner sc)
            Expect.isTrue (isAlive { here with Host = "other" } here dead) "other host: alive though pid is absent here"
            Expect.isTrue (isAlive { here with Host = "m/pidns:[2]" } here dead) "other PID namespace: alive"
            Expect.isTrue (isAlive { Owner.Scope.Host = ""; Boot = "b1" } here dead) "unknown recorded host: alive"
            Expect.isTrue (isAlive here { Owner.Scope.Host = ""; Boot = "" } dead) "unknown current host: alive"
            Expect.isTrue (isAlive { here with Boot = "" } here dead) "unknown boot: alive"
            Expect.isTrue (isAlive { here with Boot = "b0" } here dead) "same host, other boot: alive (no evidence of death)"
            Expect.isTrue (isAlive { here with Boot = "b0" } here (lookup (Owner.Started "101"))) "other boot, other start: still alive"
            Expect.isTrue (Owner.isAliveWith here dead "42@100") "no scope recorded: alive"
            Expect.isTrue (Owner.isAliveWith here dead "garbage") "unparseable owner: alive"
            Expect.isTrue (Owner.isAliveWith here dead "x@1|a|b") "unparseable pid: alive"
            Expect.isFalse (isAlive here here dead) "same boot, no such pid: dead"
            Expect.isTrue (isAlive here here (lookup (Owner.Started "100"))) "same boot, same start: alive"
            Expect.isFalse (isAlive here here (lookup (Owner.Started "101"))) "same boot, other start: dead"
            Expect.isTrue (isAlive here here (lookup Owner.Indeterminate)) "indeterminate: alive")
          testCase "Owner (Linux): kill(pid, 0) confirms a pid missing from /proc; this process's own scope is known" (fun () ->
            if not (OperatingSystem.IsLinux()) then skiptest "Linux only"
            Expect.equal (Owner.startTimeOf 2147483646) Owner.NoSuchProcess "ESRCH"
            Expect.notEqual Owner.currentScope.Value.Boot "" "boot id"
            Expect.stringContains Owner.currentScope.Value.Host "pid:[" "pid namespace")
          testCase "an unverifiable action says so in the result and cannot be reconciled" (fun () ->
            let act = demoAction (new ManualResetEventSlim(false)) (new ManualResetEventSlim(true))
            let o = successOf (call (IdempotencyStore()) act """{"mode":"ok","callId":"u"}""")
            Expect.equal ((verificationOf o).["status"].GetValue<string>()) "Unverifiable" "status"
            Expect.isNotNull ((verificationOf o)["reason"]) "reason"
            let store = IdempotencyStore()
            Expect.equal (code (call store act """{"mode":"late","callId":"l"}""")) "Late" "first"
            Expect.equal (code (call store act """{"mode":"late","callId":"l"}""")) "OutcomeUnknown" "stays unknown")
          testCase "registration fails for an action without verify or unverifiable, with both, and for a changing one without rebuild or guard" (fun () ->
            Expect.throws (fun () ->
                action<DemoError> "demo.neither" "x" {
                    returns (record [ "done", Bool ]); safety Safety.readOnly
                    errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
                    run (fun _ -> Ok(Json.reply [ "done", Json.bool true ])) } |> ignore) "neither"
            Expect.throws (fun () ->
                action<DemoError> "demo.both" "x" {
                    returns (record [ "done", Bool ]); safety Safety.readOnly
                    verify "how" (fun _ -> Intended(JsonObject()))
                    unverifiable "why"
                    errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
                    run (fun _ -> Ok(Json.reply [ "done", Json.bool true ])) } |> ignore) "both"
            Expect.throws (fun () ->
                action<DemoError> "demo.norebuild" "x" {
                    returns (record [ "done", Bool ]); spawns false; safety Safety.destructiveRepeating
                    verify "how" (fun _ -> Intended(JsonObject()))
                    guard (fun _ -> None)
                    errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
                    run (fun _ -> Ok(Json.reply [ "done", Json.bool true ])) } |> ignore) "changing action without rebuild"
            Expect.throws (fun () ->
                action<DemoError> "demo.noguard" "x" {
                    returns (record [ "done", Bool ]); spawns false; safety Safety.destructiveRepeating
                    verify "how" (fun _ -> Intended(JsonObject()))
                    rebuild (fun _ -> JsonObject())
                    errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
                    run (fun _ -> Ok(Json.reply [ "done", Json.bool true ])) } |> ignore) "changing action without guard")
          testCase "the catalog states per action whether and how it is verifiable; read-only VerificationFailed is BeforeEffect; the verification schema is a oneOf" (fun () ->
            let cat = Catalog.catalog Fs.all
            for a in cat["actions"].AsArray() do
                let v = a["verification"]
                Expect.isTrue (v["verifiable"].GetValue<bool>()) "all fs actions are verifiable"
                Expect.isFalse (String.IsNullOrEmpty(v["how"].GetValue<string>())) "how"
                Expect.isNotNull (v["originalProvesNotApplied"]) "states whether Original proves not-applied"
                Expect.isNotNull (a.["outputSchema"].["properties"].["verification"]) "outputSchema has verification"
                Expect.equal (a.["outputSchema"].["properties"].["verification"].["oneOf"].AsArray().Count) 2 "oneOf: Verified needs evidence, Unverifiable needs reason"
                let vf = a["errors"].AsArray() |> Seq.find (fun e -> e["code"].GetValue<string>() = "VerificationFailed")
                let expected = if a["id"].GetValue<string>() = "fs.read_text" then "BeforeEffect" else "MaybeAfterEffect"
                Expect.equal (vf["timing"].GetValue<string>()) expected "timing depends on the effect class"
                Expect.isTrue (a["errors"].AsArray() |> Seq.exists (fun e -> e["code"].GetValue<string>() = "PreconditionChanged")) "PreconditionChanged listed") ]

// ---- Runtime semantics of reconcile, observation failures and limits (synthetic actions) ----
type Knobs() =
    member val Runs = 0 with get, set
    member val PreCalls = 0 with get, set
    member val Observe : Args -> Observation = (fun _ -> Original(JsonObject())) with get, set
    member val Pre : Args -> JsonObject = (fun _ -> JsonObject()) with get, set
    member val Rebuild : Args -> JsonObject = (fun _ -> Json.reply [ "done", Json.bool true ]) with get, set
    member val Safety : Args -> Safety = (fun _ -> Safety.destructiveRepeating) with get, set

let synth (k: Knobs) (originalProves: bool) (timeout: int) =
    action<DemoError> "demo.syn" "synthetic" {
        arg modeArg
        returns (record [ "done", Bool ])
        spawns false; safetyBy Safety.destructiveRepeating (fun a -> k.Safety a)
        errors (fun e -> sprintf "%A" e) (function Early -> BeforeEffect | Late -> MaybeAfterEffect)
        capturePre (fun a -> k.PreCalls <- k.PreCalls + 1; k.Pre a)
        guard (fun _ -> None)
        verify "synthetic" (fun a -> k.Observe a)
        originalProvesNotApplied originalProves
        timeoutMs timeout
        rebuild (fun a -> k.Rebuild a)
        run (fun a ->
            k.Runs <- k.Runs + 1
            match a.Get modeArg with
            | "late" -> Error Late
            | _ -> Ok(Json.reply [ "done", Json.bool true ]))
    }

let reconcileTests =
    testList "reconcile"
        [ testCase "without originalProvesNotApplied, Original on a retry is OutcomeUnknown; with it, the call runs again" (fun () ->
            let k = Knobs()
            let off = synth k false 5000
            let store = IdempotencyStore()
            Expect.equal (code (call store off """{"mode":"late","callId":"k"}""")) "Late" "first"
            Expect.equal (code (call store off """{"mode":"late","callId":"k"}""")) "OutcomeUnknown" "default: cannot prove it did not happen"
            Expect.equal k.Runs 1 "not re-run"
            let k2 = Knobs()
            let on = synth k2 true 5000
            let store2 = IdempotencyStore()
            Expect.equal (code (call store2 on """{"mode":"late","callId":"k"}""")) "Late" "first"
            k2.Observe <- (fun _ -> Original(JsonObject()))
            Expect.equal (code (call store2 on """{"mode":"late","callId":"k"}""")) "Late" "re-run (and it fails the same way)"
            Expect.equal k2.Runs 2 "run again")
          testCase "a verifier that throws after a successful run gives Unverifiable (ObserverFailed), not VerificationFailed" (fun () ->
            let k = Knobs()
            k.Observe <- (fun _ -> failwith "cannot look")
            let o = successOf (call (IdempotencyStore()) (synth k false 5000) """{"mode":"ok","callId":"k"}""")
            Expect.equal ((verificationOf o).["status"].GetValue<string>()) "Unverifiable" "status"
            Expect.equal ((verificationOf o).["reasonCode"].GetValue<string>()) "ObserverFailed" "reasonCode"
            Expect.stringContains ((verificationOf o).["reason"].GetValue<string>()) "cannot look" "reason")
          testCase "a verify that never returns times out (Unobservable) and sees the cancellation token" (fun () ->
            let k = Knobs()
            let saw = ref false
            k.Observe <- (fun a -> a.Ct.WaitHandle.WaitOne 10000 |> ignore; saw.Value <- a.Ct.IsCancellationRequested; Intended(JsonObject()))
            let sw = Diagnostics.Stopwatch.StartNew()
            let o = successOf (call (IdempotencyStore()) (synth k false 200) """{"mode":"ok","callId":"k"}""")
            Expect.isLessThan sw.ElapsedMilliseconds 5000L "did not wait for the verifier"
            Expect.equal ((verificationOf o).["status"].GetValue<string>()) "Unverifiable" "status"
            Expect.stringContains ((verificationOf o).["reason"].GetValue<string>()) "timed out" "reason"
            Thread.Sleep 100
            Expect.isTrue saw.Value "the verifier was told to stop")
          testCase "Unobservable on a reconcile stays Unknown with the reason" (fun () ->
            let k = Knobs()
            let act = synth k true 5000
            let store = IdempotencyStore()
            Expect.equal (code (call store act """{"mode":"late","callId":"k"}""")) "Late" "first"
            k.Observe <- (fun _ -> Unobservable "network down")
            match call store act """{"mode":"late","callId":"k"}""" with
            | Failure e -> Expect.equal e.Code "OutcomeUnknown" "code"; Expect.equal (e.Evidence["observed"].GetValue<string>()) "unobservable" "evidence"
            | _ -> failtest "expected failure"
            Expect.equal k.Runs 1 "never re-run")
          testCase "a failing capturePre is BeforeEffect (nothing started); the retry runs" (fun () ->
            let k = Knobs()
            k.Pre <- (fun _ -> failwith "cannot read the pre-state")
            let act = synth k false 5000
            let store = IdempotencyStore()
            Expect.equal (code (call store act """{"mode":"ok","callId":"k"}""")) "InternalError" "first"
            Expect.equal k.Runs 0 "run never started"
            k.Pre <- (fun _ -> JsonObject())
            k.Observe <- (fun _ -> Intended(JsonObject()))
            Expect.equal (code (call store act """{"mode":"ok","callId":"k"}""")) "Success" "retry is allowed")
          testCase "capturePre that hangs times out as BeforeEffect and is cancelled; cancellation of the call ends it too" (fun () ->
            let k = Knobs()
            k.Pre <- (fun a -> a.Ct.WaitHandle.WaitOne 10000 |> ignore; a.Ct.ThrowIfCancellationRequested(); JsonObject())
            let act = synth k false 200
            let e = failureOf (call (IdempotencyStore()) act """{"mode":"ok","callId":"k"}""")
            Expect.equal e.Code "InternalError" "timeout"
            Expect.equal e.Timing BeforeEffect "before the effect"
            Expect.equal k.Runs 0 "not run"
            use cts = new CancellationTokenSource(100)
            let d = JsonSerializer.Deserialize<Collections.Generic.Dictionary<string, JsonElement>>("""{"mode":"ok","callId":"k2"}""")
            Expect.equal (code (invoke (IdempotencyStore()) (synth k false 60000) d cts.Token)) "Cancelled" "cancelled while capturing")
          testCase "a throwing rebuild does not leave the key InFlight" (fun () ->
            let k = Knobs()
            let act = synth k false 5000
            let store = IdempotencyStore()
            Expect.equal (code (call store act """{"mode":"late","callId":"k"}""")) "Late" "first"
            k.Observe <- (fun _ -> Intended(JsonObject()))
            k.Rebuild <- (fun _ -> failwith "rebuild broke")
            Expect.equal (code (call store act """{"mode":"late","callId":"k"}""")) "InternalError" "reconcile"
            Expect.equal (code (call store act """{"mode":"late","callId":"k"}""")) "InternalError" "the retry reconciles again, it is not InFlight"
            k.Rebuild <- (fun _ -> Json.reply [ "done", Json.bool true ])
            Expect.equal (code (call store act """{"mode":"late","callId":"k"}""")) "Success" "and finally succeeds")
          testCase "a failing classification is BeforeEffect and happens before any pre-state I/O" (fun () ->
            let k = Knobs()
            k.Safety <- (fun _ -> failwith "cannot classify")
            let e = failureOf (call (IdempotencyStore()) (synth k false 5000) """{"mode":"ok","callId":"k"}""")
            Expect.equal e.Code "InternalError" "code"
            Expect.equal e.Timing BeforeEffect "no effect happened"
            Expect.equal k.PreCalls 0 "capturePre did not run"
            Expect.equal k.Runs 0 "run did not run")
          testCase "only one concurrent reconcile runs; the other gets InFlight" (fun () ->
            let k = Knobs()
            let act = synth k false 5000
            let store = IdempotencyStore()
            Expect.equal (code (call store act """{"mode":"late","callId":"k"}""")) "Late" "first"
            use entered = new ManualResetEventSlim(false)
            use gate = new ManualResetEventSlim(false)
            let observations = counter ()
            k.Observe <- (fun _ -> incr observations; entered.Set(); gate.Wait(); Intended(JsonObject()))
            let t = Threading.Tasks.Task.Run(fun () -> call store act """{"mode":"late","callId":"k"}""")
            entered.Wait()
            Expect.equal (code (call store act """{"mode":"late","callId":"k"}""")) "InFlight" "second retry while reconciling"
            gate.Set()
            Expect.equal (code t.Result) "Success" "the reconcile finishes"
            Expect.equal observations.Value 1 "one reconcile") ]


// ---- FI4a: typed arguments, value types, definition-time checks, catalog <-> golden consistency ----
let private tInt = Arg.int "n" "int64"
let private tDec = Arg.decimal "d" "decimal"
let private tTime = Arg.dateTime "t" "date-time"
let private tList = Arg.list "xs" "list of int" Codec.int
let private tOpt = Arg.optional "o" "optional string" Codec.str
let private tOpt2 = Arg.withDefault "e" "enum with default" Codec.enumOf<DemoError> Late
let private tSecret = Arg.secret "s" "secret ref"
let private undeclared = Arg.str "ghost" "never declared"

let private base' name =
    action<DemoError> name "synthetic" {
        returns (record [ "done", Bool ])
        safety Safety.readOnly
        unverifiable "synthetic"
        errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
        run (fun _ -> Ok(Json.reply [ "done", Json.bool true ]))
    }

let typesAction (seen: ResizeArray<string>) =
    action<DemoError> "demo.types" "synthetic" {
        arg tInt
        arg tDec
        arg tTime
        arg tList
        arg tOpt
        arg tOpt2
        arg tSecret
        returns (record [ "done", Bool ])
        safety Safety.readOnly
        unverifiable "synthetic"
        errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
        run (fun a ->
            seen.Add(sprintf "%d|%s|%s|%A|%A|%A|%s@%s" (a.Get tInt) ((a.Get tDec).ToString(Globalization.CultureInfo.InvariantCulture)) ((a.Get tTime).UtcDateTime.ToString("O")) (a.Get tList) (a.Get tOpt) (a.Get tOpt2) (a.Get tSecret).Id (a.Get tSecret).Version)
            Ok(Json.reply [ "done", Json.bool true ]))
    }

let private okArgs = """{"n":9007199254740993,"d":"-12.50","t":"2026-11-25T09:30:00+09:00","xs":[1,2],"s":{"$secret":{"id":"k","version":"3"}}}"""
let private withField (json: string) (key: string) (value: string) =
    let o = JsonNode.Parse(json).AsObject()
    o[key] <- JsonNode.Parse value
    o.ToJsonString()

let private tryDefine f = try f () |> ignore; None with e -> Some e.Message

let goldenDirs = Directory.GetDirectories goldenDir |> Array.sort

let fi4aTests =
    testList "fi4a"
        [ testCase "typed values round-trip: int64 beyond 2^53, decimal, offset date-time, list, optional omitted, enum default, secret ref" (fun () ->
            let seen = ResizeArray()
            let act = typesAction seen
            Expect.equal (code (call (IdempotencyStore()) act okArgs)) "Success" "valid"
            Expect.equal seen[0] "9007199254740993|-12.50|2026-11-25T00:30:00.0000000Z|[1L; 2L]|None|Late|k@3" "decoded values"
            Expect.equal (code (call (IdempotencyStore()) act (withField okArgs "o" "null"))) "Success" "null is None"
            Expect.equal (code (call (IdempotencyStore()) act (withField okArgs "o" "\"x\""))) "Success" "optional given")
          testCase "each type rejects values of another shape" (fun () ->
            let act = typesAction (ResizeArray())
            let bad key value = Expect.equal (code (call (IdempotencyStore()) act (withField okArgs key value))) "InvalidArgument" (key + "=" + value)
            bad "n" "9223372036854775808"
            bad "n" "1.5"
            bad "n" "\"1\""
            bad "d" "1.5"
            bad "d" "\"1e3\""
            bad "d" "\"\""
            bad "t" "\"2026-11-25T09:30:00\""
            bad "t" "\"2026-11-25\""
            bad "t" "\"2026-13-25T09:30:00Z\""
            bad "xs" "[1,\"a\"]"
            bad "xs" "{}"
            bad "o" "5"
            bad "e" "\"Nope\""
            bad "s" "\"plain-secret-value\""
            bad "s" """{"$secret":{"id":"k"}}"""
            bad "s" """{"$secret":{"id":"k","version":"3"},"extra":1}"""
            bad "s" """{"$secret":{"id":"","version":"3"}}""")
          testCase "JSON Schema is derived from the types" (fun () ->
            let schema = Catalog.inputSchema (typesAction (ResizeArray()))
            let p = schema["properties"]
            Expect.equal ((p["n"].["type"]).GetValue<string>()) "integer" "int"
            Expect.equal (p["n"].["minimum"].GetValue<int64>()) Int64.MinValue "int64 lower bound"
            Expect.equal (p["n"].["maximum"].GetValue<int64>()) Int64.MaxValue "int64 upper bound"
            Expect.equal (p["d"].["pattern"].GetValue<string>()) Schema.DecimalPattern "decimal pattern is the validator's grammar"
            Expect.equal (p["t"].["pattern"].GetValue<string>()) Schema.DateTimePattern "date-time pattern is the validator's grammar"
            Expect.equal (p["d"].["type"].GetValue<string>()) "string" "decimal is a string"
            Expect.equal (p["t"].["format"].GetValue<string>()) "date-time" "date-time"
            Expect.equal (p["xs"].["items"].["type"].GetValue<string>()) "integer" "list items"
            Expect.equal (p["o"].["anyOf"].AsArray().Count) 2 "optional is nullable"
            Expect.equal (p["s"].["required"].[0].GetValue<string>()) "$secret" "secret ref"
            let required = schema["required"].AsArray() |> Seq.map (fun n -> n.GetValue<string>()) |> Set.ofSeq
            Expect.equal required (Set.ofList [ "n"; "d"; "t"; "xs"; "s" ]) "omittable args are not required")
          testCase "definition-time checks: duplicate name, reserved callId, default that does not fit, secret with a default" (fun () ->
            let dup = tryDefine (fun () -> action<DemoError> "demo.dup" "x" { arg tInt; arg (Arg.int "n" "again"); returns (record [ "done", Bool ]); safety Safety.readOnly; unverifiable "x"; errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect); run (fun _ -> Ok(JsonObject())) } |> ignore)
            Expect.isSome dup "duplicate"
            Expect.stringContains dup.Value "declared twice" "message"
            let reserved = tryDefine (fun () -> action<DemoError> "demo.cid" "x" { arg (Arg.str "callId" "no"); returns (record [ "done", Bool ]); safety Safety.readOnly; unverifiable "x"; errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect); run (fun _ -> Ok(JsonObject())) } |> ignore)
            Expect.stringContains reserved.Value "reserved" "callId"
            let badDefault = { Arg.int "n" "x" with Default = Some(Json.str "not a number") }
            let r2 = tryDefine (fun () -> action<DemoError> "demo.def" "x" { arg badDefault; returns (record [ "done", Bool ]); safety Safety.readOnly; unverifiable "x"; errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect); run (fun _ -> Ok(JsonObject())) } |> ignore)
            Expect.stringContains r2.Value "does not fit" "default type"
            let secretDef = { Arg.secret "s" "x" with Default = Some(Json.str "x") }
            let r3 = tryDefine (fun () -> action<DemoError> "demo.sd" "x" { arg secretDef; returns (record [ "done", Bool ]); safety Safety.readOnly; unverifiable "x"; errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect); run (fun _ -> Ok(JsonObject())) } |> ignore)
            Expect.stringContains r3.Value "secret" "secret default")
          testCase "an undeclared handle is a DslError, not a silent default" (fun () ->
            let act = action<DemoError> "demo.ghost" "x" { arg tInt; returns (record [ "done", Bool ]); safety Safety.readOnly; unverifiable "x"; errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect); run (fun a -> a.Get undeclared |> ignore; Ok(JsonObject())) }
            let r = call (IdempotencyStore()) act """{"n":1}"""
            Expect.equal (code r) "InternalError" "reported"
            Expect.stringContains (failureOf r).Message "not declared" "says why")
          testCase "Pre can never hold a secret: reading a Secret arg in capturePre fails, and a Pre containing a secret reference is refused" (fun () ->
            let withPre (f: Args -> JsonObject) =
                action<DemoError> "demo.pre" "x" {
                    arg tSecret
                    returns (record [ "done", Bool ]); spawns false; safety Safety.destructiveRepeating
                    capturePre f
                    guard (fun _ -> None)
                    verify "x" (fun _ -> Intended(JsonObject()))
                    rebuild (fun _ -> JsonObject())
                    errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
                    run (fun a -> a.Get tSecret |> ignore; Ok(Json.reply [ "done", Json.bool true ])) }
            let args = """{"s":{"$secret":{"id":"k","version":"3"}},"callId":"c"}"""
            let r1 = call (IdempotencyStore()) (withPre (fun a -> Json.reply [ "id", Json.str (a.Get tSecret).Id ])) args
            Expect.equal (code r1) "InternalError" "secret read in capturePre"
            Expect.stringContains (failureOf r1).Message "secret" "says why"
            let leak = JsonObject()
            leak[SecretKey] <- JsonObject([ KeyValuePair("id", Json.str "k") ])
            let r2 = call (IdempotencyStore()) (withPre (fun _ -> Json.reply [ "x", (leak :> JsonNode) ])) args
            Expect.equal (code r2) "InternalError" "secret reference inside Pre"
            Expect.equal (code (call (IdempotencyStore()) (withPre (fun _ -> JsonObject())) args)) "Success" "a Pre without secrets is fine; run may read it")
          testCase "catalog: per-action verify timeout, settle time and reason codes; the list of unverifiable reason codes" (fun () ->
            let cat = Catalog.catalog (Fs.all @ [ base' "demo.unv" ])
            let codes = cat["unverifiableReasonCodes"].AsArray() |> Seq.map (fun c -> c["code"].GetValue<string>()) |> List.ofSeq
            Expect.equal codes [ "Declared"; "ObserverFailed"; "NoValidatedExpect"; "EffectNotDurable"; "HumanAttested" ] "all codes listed"
            for a in cat["actions"].AsArray() do
                let v = a["verification"]
                if v["verifiable"].GetValue<bool>() then
                    Expect.equal (v["timeoutMs"].GetValue<int64>()) 30000 "default verify timeout"
                    Expect.equal (v["reasonCodes"].[0].GetValue<string>()) "ObserverFailed" "a verifiable action can only become Unverifiable by ObserverFailed"
                else Expect.equal (v["reasonCodes"].[0].GetValue<string>()) "Declared" "declared")
          testCase "catalog <-> goldens: every action has goldens, every golden dir is an action, every input fits its schema (unless the case expects InvalidArgument)" (fun () ->
            let actions = allActions
            let ids = actions |> List.map (fun a -> a.Id) |> Set.ofList
            let dirs = goldenDirs |> Array.map Path.GetFileName |> Set.ofArray
            Expect.equal (Set.difference ids dirs) Set.empty "an action without goldens"
            Expect.equal (Set.difference dirs ids) Set.empty "goldens of an action that does not exist"
            for a in actions do
                let files = Directory.GetFiles(Path.Combine(goldenDir, a.Id), "*.json")
                Expect.isGreaterThan files.Length 0 (a.Id + " has goldens")
                let schema = Catalog.inputSchema a
                let known = schema["properties"].AsObject() |> Seq.map (fun kv -> kv.Key) |> Set.ofSeq
                let argTy = a.Args |> List.map (fun x -> x.Name, x.Ty) |> Map.ofList
                for f in files do
                    let json = JsonNode.Parse(subst "/r" "c" (File.ReadAllText f))
                    let steps = match json["steps"] with null -> [ json ] | st -> [ for x in st.AsArray() do if isNull x["restart"] then yield x ]
                    for step in steps do
                        let expectInvalid = (match step["expect"] with null -> null | e -> e["error"]) |> fun e -> not (isNull e) && e.GetValue<string>() = "InvalidArgument"
                        let input = step["input"].AsObject()
                        let problem =
                            input |> Seq.tryPick (fun kv ->
                                if kv.Key = Truestep.Flow.Actions.Runtime.CallIdArg then (if requiresCallId a then Truestep.Flow.Actions.Schema.check kv.Key Path kv.Value else Some "callId is not accepted")
                                elif not (known.Contains kv.Key) then Some(sprintf "unknown argument %s" kv.Key)
                                else Truestep.Flow.Actions.Schema.check kv.Key argTy[kv.Key] kv.Value)
                            |> Option.orElse (if requiresCallId a && not (input.ContainsKey Truestep.Flow.Actions.Runtime.CallIdArg) then Some "callId is required" else None)
                            |> Option.orElse (a.Args |> List.tryPick (fun x -> if x.Default.IsNone && not (input.ContainsKey x.Name) then Some(sprintf "%s: required argument is missing" x.Name) else None))
                        if expectInvalid then Expect.isSome problem (sprintf "%s/%s expects InvalidArgument but its input is valid" a.Id (Path.GetFileName f))
                        else Expect.isNone problem (sprintf "%s/%s: input does not fit the schema" a.Id (Path.GetFileName f)))
          testCase "catalog.json is what the code generates now (deterministic; run `dotnet run --project truestep/servers/Truestep.Flow.Tests -- catalog > truestep/servers/catalog.json` to refresh)" (fun () ->
            let gen () = Catalog.toJson (Catalog.catalog allActions) + "\n"
            Expect.equal (gen ()) (gen ()) "two generations are byte-identical"
            let file = Path.GetFullPath(Path.Combine(goldenDir, "..", "..", "catalog.json"))
            Expect.equal ((File.ReadAllText file).Replace("\r\n", "\n")) (gen ()) "catalog.json is stale")
          testCase "decimal: exactness and the strict grammar (no silent rounding, no whitespace, no trailing newline)" (fun () ->
            let act = typesAction (ResizeArray())
            let verdict d = code (call (IdempotencyStore()) act (withField okArgs "d" (JsonValue.Create(d: string).ToJsonString())))
            for d in [ "0"; "-0"; "007"; "1.50"; "-12.5"; "79228162514264337593543950335"; "0.0000000000000000000000000001"; "1234567890123456789012345678.9" ] do
                Expect.equal (verdict d) "Success" ("accepts " + d)
            for d in [ "0.00000000000000000000000000001234"; "1.00000000000000000000000000001"; "12\n"; "\n12"; " 12"; "12 "; "+1"; "1."; ".5"; "1e3"; "١٢"
                       "79228162514264337593543950336"; "100000000000000000000000000000"; "12345678901234567890123456789.5" ] do
                Expect.equal (verdict d) "InvalidArgument" ("rejects " + d.Replace("\n", "\\n"))
            Expect.equal (Schema.tryDecimal "-0.50") (Some -0.50M) "decoded")
          testCase "date-time: strict grammar, edge cases" (fun () ->
            let act = typesAction (ResizeArray())
            let verdict d = code (call (IdempotencyStore()) act (withField okArgs "t" (JsonValue.Create(d: string).ToJsonString())))
            for d in [ "2026-11-25T09:30:00Z"; "2026-11-25T09:30:00.1234567+09:00"; "2026-11-25T09:30:00-05:00"; "2026-02-28T23:59:59+14:00" ] do
                Expect.equal (verdict d) "Success" ("accepts " + d)
            for d in [ "2026-11-25T09:30:00Z\n"; " 2026-11-25T09:30:00Z"; "2026-11-25T09:30:00.12345678Z"; "2026-11-25T09:30:00-00:00"; "2026-12-31T23:59:60Z"
                       "2026-02-30T09:30:00Z"; "2026-11-25T24:00:00Z"; "2026-11-25t09:30:00Z"; "2026-11-25 09:30:00Z"; "2026-11-25T09:30:00+25:00" ] do
                Expect.equal (verdict d) "InvalidArgument" ("rejects " + d.Replace("\n", "\\n"))
            Expect.equal (Schema.tryDateTime "2026-11-25T09:30:00Z" |> Option.map (fun d -> d.Offset)) (Some TimeSpan.Zero) "Z is offset 0")
          testCase "decimal and date-time: the published pattern and the validator are one grammar (same inputs through both, including node's ECMAScript engine)" (fun () ->
            let decimals = [ "0"; "-0"; "1.50"; "12\n"; " 1"; "1e3"; "+1"; ".5"; "1."; "١٢"; "-12.5"; "123456789012345678901234567890" ]
            let times = [ "2026-11-25T09:30:00Z"; "2026-11-25T09:30:00Z\n"; "2026-11-25T09:30:00-00:00"; "2026-11-25T09:30:00.12345678Z"; "2026-11-25T09:30:00"; "2026-11-25T09:30:00+09:00" ]
            let viaValidator (core: string) (xs: string list) = xs |> List.map (fun x -> (Schema.Grammar.validator core).IsMatch x)
            // the published pattern, evaluated by a real ECMAScript engine, when node is on the machine
            let viaNode (pattern: string) (xs: string list) =
                let arr = JsonArray(xs |> List.map (fun x -> JsonValue.Create x :> JsonNode) |> Array.ofList).ToJsonString()
                let script = sprintf "const re=new RegExp(%s);console.log(JSON.stringify(%s.map(x=>re.test(x))))" (JsonValue.Create(pattern).ToJsonString()) arr
                try
                    let psi = Diagnostics.ProcessStartInfo("node", [ "-e"; script ], RedirectStandardOutput = true, UseShellExecute = false)
                    use p = Diagnostics.Process.Start psi
                    let out = p.StandardOutput.ReadToEnd()
                    p.WaitForExit()
                    if p.ExitCode = 0 then Some(JsonSerializer.Deserialize<bool list>(out)) else None
                with _ -> None
            let same name core xs =
                let net = viaValidator core xs
                match viaNode (Schema.Grammar.published core) xs with
                | Some js -> Expect.equal js net (name + ": node (published pattern) and .NET (validator) agree")
                | None -> ()
            same "decimal" Schema.Grammar.decimalCore decimals
            same "date-time" Schema.Grammar.dateTimeCore times
            // and the full validator never accepts what the grammar rejects
            for x in decimals do Expect.isTrue ((Schema.tryDecimal x).IsSome <= (Schema.Grammar.validator Schema.Grammar.decimalCore).IsMatch x) x
            for x in times do Expect.isTrue ((Schema.tryDateTime x).IsSome <= (Schema.Grammar.validator Schema.Grammar.dateTimeCore).IsMatch x) x)
          testCase "int: integral JSON numbers within the int64 range; 1.0 and 1e3 are integers, 1.5 and 1e30 are not" (fun () ->
            let act = typesAction (ResizeArray())
            let verdict v = code (call (IdempotencyStore()) act (withField okArgs "n" v))
            for v in [ "1"; "1.0"; "1e3"; "-9223372036854775808"; "9223372036854775807"; "9223372036854775807.0" ] do
                Expect.equal (verdict v) "Success" ("accepts " + v)
            for v in [ "1.5"; "1e30"; "9223372036854775808"; "-9223372036854775809"; "\"1\""; "true" ] do
                Expect.equal (verdict v) "InvalidArgument" ("rejects " + v))
          testCase "fingerprint is exactly what the body sees: indistinguishable forms (007.50 = 7.50, 7.0 = 7, Z = +00:00, fraction padding, key order, whitespace) are the same call; distinguishable ones (1.5 vs 1.50, another offset) are different" (fun () ->
            let seen = ResizeArray()
            let act =
                action<DemoError> "demo.fp" "x" {
                    arg tDec; arg tTime; arg tInt
                    returns (record [ "done", Bool ]); spawns false; safety Safety.destructiveRepeating
                    guard (fun _ -> None); verify "x" (fun _ -> Intended(JsonObject())); rebuild (fun _ -> JsonObject())
                    errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
                    run (fun a -> seen.Add "x"; Ok(Json.reply [ "done", Json.bool true ])) }
            let store = IdempotencyStore()
            let c d t n = sprintf """{"d":"%s","t":"%s","n":%s,"callId":"c1"}""" d t n
            Expect.equal (code (call store act (c "1.50" "2026-11-25T09:30:00+09:00" "7"))) "Success" "first"
            Expect.equal (code (call store act (c "001.50" "2026-11-25T09:30:00.0+09:00" "7.0"))) "Success" "leading zeros, fraction padding, 7.0: Cached"
            Expect.equal (code (call store act (""" {"n":7,"t":"2026-11-25T09:30:00+09:00","callId":"c1","d":"1.50"} """.Trim()))) "Success" "key order: Cached"
            Expect.equal (code (call store act (""" { "d" : "1.50" , "t":"2026-11-25T09:30:00+09:00", "n" : 7e0, "callId" : "c1" } """))) "Success" "whitespace, 7e0: Cached"
            Expect.equal seen.Count 1 "the effect ran once"
            Expect.equal (code (call store act (c "1.5" "2026-11-25T09:30:00+09:00" "7"))) "IdempotencyKeyReused" "1.5 vs 1.50: the body sees a different scale"
            Expect.equal (code (call store act (c "1.50" "2026-11-25T00:30:00Z" "7"))) "IdempotencyKeyReused" "the same instant in another offset: the body sees a different offset"
            Expect.equal (code (call store act (c "1.50" "2026-11-25T09:30:00+09:00" "8"))) "IdempotencyKeyReused" "a different value"
            let z = IdempotencyStore()
            Expect.equal (code (call z act (c "0" "2026-11-25T00:30:00Z" "7" |> fun x -> x.Replace("c1", "z")))) "Success" "Z first"
            Expect.equal (code (call z act (c "-0" "2026-11-25T00:30:00+00:00" "7" |> fun x -> x.Replace("c1", "z")))) "Success" "-0 = 0 and Z = +00:00: Cached"
            Expect.equal seen.Count 2 "ran once more for z")
          testCase "an omitted or null optional argument works for callIds (no NullReference in the fingerprint); retry with the other form is Cached" (fun () ->
            let ran = ref 0
            let act =
                action<DemoError> "demo.opt" "x" {
                    arg tOpt; arg tOpt2
                    returns (record [ "done", Bool ]); spawns false; safety Safety.destructiveRepeating
                    guard (fun _ -> None); verify "x" (fun _ -> Intended(JsonObject())); rebuild (fun _ -> JsonObject())
                    errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
                    run (fun a -> a.Get tOpt |> ignore; incr ran; Ok(Json.reply [ "done", Json.bool true ])) }
            let store = IdempotencyStore()
            Expect.equal (code (call store act """{"callId":"a"}""")) "Success" "omitted"
            Expect.equal (code (call store act """{"callId":"a","o":null}""")) "Success" "null after omitted: same fingerprint, Cached"
            Expect.equal ran.Value 1 "ran once"
            Expect.equal (code (call store act """{"callId":"b","o":null}""")) "Success" "null first"
            Expect.equal (code (call store act """{"callId":"b"}""")) "Success" "omitted after null: Cached"
            Expect.equal ran.Value 2 "ran once more for b"
            Expect.equal (code (call store act """{"callId":"a","o":"z"}""")) "IdempotencyKeyReused" "a value is a different call")
          testCase "every callId action of the catalog: omitting any omittable argument never throws, and a repeat is not IdempotencyKeyReused" (fun () ->
            let tmp = Path.Combine(Path.GetTempPath(), "truestep-fp-" + Guid.NewGuid().ToString("N"))
            Directory.CreateDirectory tmp |> ignore
            try
                for a in allActions |> List.filter requiresCallId do
                    for f in Directory.GetFiles(Path.Combine(goldenDir, a.Id), "*.json") do
                        let json = JsonNode.Parse(subst tmp "c" (File.ReadAllText f))
                        let steps = match json["steps"] with null -> [ json ] | st -> [ for x in st.AsArray() do if isNull x["restart"] then yield x ]
                        for step in steps do
                            let input = step["input"].AsObject()
                            if input.ContainsKey "callId" then
                                for o in a.Args |> List.filter (fun x -> x.Default.IsSome) do
                                    let omitted = input.DeepClone().AsObject()
                                    omitted.Remove o.Name |> ignore
                                    let nulled = input.DeepClone().AsObject()
                                    nulled[o.Name] <- null
                                    let variants = [ "omitted", omitted ] @ (if isNull o.Default.Value then [ "null", nulled ] else [])
                                    for (how, v) in variants do
                                        v["callId"] <- JsonValue.Create(Guid.NewGuid().ToString("N"))
                                        let store = IdempotencyStore()
                                        let r1 = try call store a (v.ToJsonString()) with e -> failtestf "%s %s %s: %s" a.Id o.Name how (e.GetType().Name)
                                        let r2 = call store a (v.ToJsonString())
                                        Expect.notEqual (code r2) "InvalidArgument" (sprintf "%s %s %s" a.Id o.Name how)
                                        match r2 with Failure e -> Expect.notEqual e.Code "IdempotencyKeyReused" (a.Id + " repeat") | _ -> ()
                                        ignore r1
            finally (try Directory.Delete(tmp, true) with _ -> ()))
          testCase "decimal and date-time Encode: plain notation that passes the type's own grammar, and decodes back to the same value" (fun () ->
            let ds = [ 0M; -0M; 0.00M; 1.50M; -12.5M; 0.0000001M; 1e-28M; -1e-28M; 1E+10M; 79228162514264337593543950335M; -79228162514264337593543950335M; 0.1234567890123456789012345678M; 1234567890123456789012345678.9M ]
            for d in ds do
                let e = Codec.decimal.Encode d
                Expect.isNone (Schema.check "d" Decimal e) (sprintf "%M encodes as %s, which must pass check" d (e.ToJsonString()))
                Expect.equal (Codec.decimal.Decode e) d (sprintf "%M round-trips" d)
                Expect.equal (Decimal.GetBits(Codec.decimal.Decode e) |> Array.item 3 |> fun x -> (x >>> 16) &&& 0xFF) (Decimal.GetBits d |> Array.item 3 |> fun x -> (x >>> 16) &&& 0xFF) (sprintf "%M keeps its scale" d)
            for t in [ DateTimeOffset.Parse "2026-11-25T09:30:00+09:00"; DateTimeOffset.Parse "2026-11-25T00:30:00.1234567Z"; DateTimeOffset.Parse "2026-11-25T00:30:00-05:30" ] do
                let e = Codec.dateTime.Encode t
                Expect.isNone (Schema.check "t" DateTime e) "passes check"
                Expect.equal (Codec.dateTime.Decode e) t "round-trips"
                Expect.equal (Codec.dateTime.Decode e).Offset t.Offset "offset kept"
            // a default that used to encode with an exponent now works at definition time
            Expect.isNone (tryDefine (fun () -> Arg.withDefault "d" "x" Codec.decimal 0.0000001M |> ignore)) "decimalOr 1e-7")
          testCase "tryInt64 decides exactly: no rounding, non-integral numbers are rejected" (fun () ->
            let t (s: string) = Schema.tryInt64 (JsonNode.Parse s)
            for s, v in [ "0", 0L; "-0", 0L; "1.0", 1L; "1e3", 1000L; "1E+3", 1000L; "-9223372036854775808", Int64.MinValue; "9223372036854775807", Int64.MaxValue
                          "9223372036854775807.0", Int64.MaxValue; "922337203685477580.7e1", Int64.MaxValue; "0e-400", 0L; "0.000e999999", 0L ] do
                Expect.equal (t s) (Some v) ("accepts " + s)
            for s in [ "1.5"; "12e-1"; "1.00000000000000000000000000001"; "9223372036854775807.00000000001"; "9223372036854775808"; "-9223372036854775809"; "1e30"; "1e-1"; "1e999999"; "0.1e0" ] do
                Expect.equal (t s) None ("rejects " + s))
          testCase "handle vs declaration: a mismatch fails on every call regardless of the data, in run: MaybeAfterEffect (fail closed), in guard: BeforeEffect (retryable)" (fun () ->
            let mismatch (declared: Arg<'a>) (used: Arg<'b>) =
                action<DemoError> "demo.mm" "x" {
                    arg declared
                    returns (record [ "done", Bool ]); spawns false; safety Safety.destructiveRepeating
                    guard (fun _ -> None); verify "x" (fun _ -> Intended(JsonObject())); rebuild (fun _ -> JsonObject())
                    errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
                    run (fun a -> a.Get used |> ignore; Ok(Json.reply [ "done", Json.bool true ])) }
            let check' name act inputs =
                for input in inputs do
                    let store = IdempotencyStore()
                    let r = call store act input
                    Expect.equal (code r) "InternalError" (name + " " + input)
                    Expect.equal (failureOf r).Timing MaybeAfterEffect (name + " in run is MaybeAfterEffect")
                    Expect.stringContains (failureOf r).Message "definition error" (name + " says so")
                    // fail closed: the key is not blindly re-run; the retry goes to reconcile (this verifier says Intended, so it settles)
                    let r2 = call store act input
                    Expect.equal (code r2) "Success" (name + " retry reconciles (run always throws, so Success can only come from reconcile)")
            check' "choice vs str" (mismatch (Arg.choice "m" "x" [ "a"; "b" ]) (Arg.str "m" "x")) [ """{"m":"a","callId":"c"}"""; """{"m":"b","callId":"c"}""" ]
            check' "optional vs str" (mismatch (Arg.optional "o" "x" Codec.str) (Arg.str "o" "x")) [ """{"callId":"c"}"""; """{"o":"z","callId":"c"}""" ]
            check' "str vs path" (mismatch (Arg.str "p" "x") (Arg.path "p" "x")) [ """{"p":"x","callId":"c"}""" ]
            check' "default differs" (mismatch (Arg.strOr "s" "x" "a") (Arg.strOr "s" "x" "b")) [ """{"callId":"c"}""" ]
            // the same mismatch before the effect (guard / capturePre) is BeforeEffect and the retry runs again
            let inGuard =
                action<DemoError> "demo.mg" "x" {
                    arg (Arg.str "s" "x")
                    returns (record [ "done", Bool ]); spawns false; safety Safety.destructiveRepeating
                    guard (fun a -> a.Get(Arg.path "s" "x") |> ignore; None); verify "x" (fun _ -> Intended(JsonObject())); rebuild (fun _ -> JsonObject())
                    errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect)
                    run (fun _ -> Ok(Json.reply [ "done", Json.bool true ])) }
            let gs = IdempotencyStore()
            let gr = call gs inGuard """{"s":"v","callId":"c"}"""
            Expect.equal (code gr) "InternalError" "guard mismatch"
            Expect.equal (failureOf gr).Timing BeforeEffect "guard mismatch is BeforeEffect"
            Expect.equal (code (call gs inGuard """{"s":"v","callId":"c"}""")) "InternalError" "retry runs again, not OutcomeUnknown"
            // a matching handle with the same declaration (description may differ) works
            Expect.equal (code (call (IdempotencyStore()) (mismatch (Arg.str "s" "one") (Arg.str "s" "another")) """{"s":"v","callId":"c"}""")) "Success" "same declaration")
          testCase "a null default needs a nullable type (definition-time error); Arg.json needs a Record" (fun () ->
            let bad = { Arg.str "x" "x" with Default = Some null }
            let r = tryDefine (fun () -> action<DemoError> "demo.nd" "x" { arg bad; returns (record [ "done", Bool ]); safety Safety.readOnly; unverifiable "x"; errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect); run (fun _ -> Ok(JsonObject())) } |> ignore)
            Expect.stringContains r.Value "not nullable" "null default on a string"
            Expect.isSome (tryDefine (fun () -> Arg.json "j" "x" Str |> ignore)) "Arg.json with a non-record type")
          testCase "every golden's expected output fits the action's declared return type" (fun () ->
            for a in allActions do
                for f in Directory.GetFiles(Path.Combine(goldenDir, a.Id), "*.json") do
                    let json = JsonNode.Parse(subst "/r" "c" (File.ReadAllText f))
                    let steps = match json["steps"] with null -> [ json ] | st -> [ for x in st.AsArray() do if isNull x["restart"] then yield x ]
                    for step in steps do
                        match step["expect"] with
                        | null -> ()
                        | e when not (isNull e["output"]) ->
                            Expect.isNone (Schema.check "output" a.Returns e["output"]) (sprintf "%s/%s: expected output does not fit the return type" a.Id (Path.GetFileName f))
                            match e["verification"] with
                            | null -> ()
                            | v -> Expect.contains [ "Verified"; "Unverifiable" ] (v["status"].GetValue<string>()) "verification status"
                        | _ -> ()) ]

[<EntryPoint>]
let main argv =
    Encoding.RegisterProvider CodePagesEncodingProvider.Instance
    match argv with
    | [| "catalog" |] -> Console.OutputEncoding <- UTF8Encoding(false); Console.Out.Write(Catalog.toJson (Catalog.catalog allActions) + "\n"); 0
    | [| "vector-coverage" |] -> Console.OutputEncoding <- UTF8Encoding(false); Console.Out.Write(Truestep.Flow.Tests.Vectors.coverageJson () + "\n"); 0
    | _ ->
    let tests =
        [ for dir in Directory.GetDirectories goldenDir |> Array.sort ->
            let actionId = Path.GetFileName dir
            testList actionId
                [ for f in Directory.GetFiles(dir, "*.json") |> Array.sort ->
                    testCase (Path.GetFileNameWithoutExtension f) (fun () -> runCase actionId f) ] ]
    let code = runTestsWithCLIArgs [] argv (testList "all" [ testList "golden" tests; runtimeTests; verifyTests; fi4aTests; Truestep.Flow.Tests.JournalTests.journalTests; Truestep.Flow.Tests.CrashTests.crashTests; Truestep.Flow.Tests.Vectors.vectorTests; Truestep.Flow.Tests.Vectors.fi5aTests ])
    disposeClients ()
    code
