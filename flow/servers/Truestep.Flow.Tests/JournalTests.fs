/// Tests of the durable call journal. `Dispose` of a journal closes its descriptors without writing anything: to every other
/// journal object that is exactly a process death (the locks go away, the segment stays). The kill -9 tests of the real server
/// process are in Truestep.Flow.CrashTests.
module Truestep.Flow.Tests.JournalTests

open System
open System.IO
open System.Text
open System.Text.Json
open System.Text.Json.Nodes
open System.Threading
open System.Collections.Generic
open Expecto
open Truestep.Flow.Actions
open Truestep.Flow.Actions.Dsl
open Truestep.Flow.Actions.Schema
open Truestep.Flow.Actions.Store
open Truestep.Flow.Actions.Runtime
open Truestep.Flow.Actions.Journal

// ---------------------------------------------------------------------------------------------------------------
// Environment
// ---------------------------------------------------------------------------------------------------------------

type Env() =
    let root = Path.Combine(Path.GetTempPath(), "truestep-jt-" + Guid.NewGuid().ToString("N"))
    let mutable offset = TimeSpan.Zero
    do Directory.CreateDirectory root |> ignore
    member _.Root = root
    member _.Dir = Path.Combine(root, "journal")
    member _.Keys = Path.Combine(root, "keys")
    member _.Advance(t: TimeSpan) = offset <- offset + t
    member e.Options(f: Options -> Options) : Options =
        { defaultOptions "t" with
            Dir = e.Dir
            KeysDir = e.Keys
            AllowVolatile = true
            AllowShortRetention = true
            LockWaitMs = 300
            Clock = (fun () -> DateTimeOffset.UtcNow + offset) }
        |> f
    member e.OpenWith(f: Options -> Options) : Journal = Journal.Open(e.Options f)
    member e.Open() : Journal = e.OpenWith id
    interface IDisposable with
        member _.Dispose() = try Directory.Delete(root, true) with _ -> ()

let private dying (j: Journal) = (j :> IDisposable).Dispose()

/// Every valid row of every segment file, in file order (segments by name).
let allRows (env: Env) : (string * JsonObject) list =
    [ for f in Directory.GetFiles(env.Dir, "seg-*.jsonl") |> Array.sort do
        let bytes = Posix.readFrom f 0L
        let mutable start = 0
        for i in 0 .. bytes.Length - 1 do
            if bytes[i] = 10uy then
                match decodeLine (Array.sub bytes start (i - start)) (i - start) with
                | Some r -> yield Path.GetFileName f, r
                | None -> ()
                start <- i + 1 ]

let typesOf (env: Env) (callId: string) : string list =
    allRows env |> List.filter (fun (_, r) -> not (isNull r["callId"]) && r["callId"].GetValue<string>() = callId) |> List.map (fun (_, r) -> r["t"].GetValue<string>())

let private s (r: JsonObject) (k: string) = match r[k] with null -> null | n -> n.GetValue<string>()

// ---------------------------------------------------------------------------------------------------------------
// A synthetic action over a fake world
// ---------------------------------------------------------------------------------------------------------------

type World() =
    member val Files = Collections.Concurrent.ConcurrentDictionary<string, string>()
    member val RunCount = 0 with get, set
    member val PreFails = false with get, set
    member val GuardFails = false with get, set
    member val RunThrows = false with get, set
    member val RunSkipsEffect = false with get, set
    member val VerifyUnobservable = false with get, set
    member val RebuildThrows = false with get, set
    member val OnRun : (unit -> unit) = ignore with get, set

type JErr = Boom

let nameArg = Arg.str "n" "name"

let mkAction (w: World) (id: string) (spawnsV: bool) (originalProves: bool) (pv: int) (durable: bool) =
    action<JErr> id "synthetic" {
        arg nameArg
        returns (record [ "done", Bool ])
        safety Safety.destructiveRepeating
        spawns spawnsV
        preVersion pv
        durableEffect durable
        capturePre (fun _ -> if w.PreFails then failwith "capturePre failed" else Json.reply [ "x", Json.bool true ])
        guard (fun _ -> if w.GuardFails then Some "the world changed" else None)
        verify "the fake world" (fun a ->
            if w.VerifyUnobservable then Unobservable "cannot look"
            else
                match w.Files.TryGetValue(a.Get nameArg) with
                | true, "done" -> Intended(JsonObject())
                | true, _ -> Neither(JsonObject())
                | _ -> Original(JsonObject()))
        originalProvesNotApplied originalProves
        rebuild (fun _ -> if w.RebuildThrows then failwith "rebuild failed" else Json.reply [ "done", Json.bool true ])
        errors (fun e -> sprintf "%A" e) (fun _ -> MaybeAfterEffect)
        run (fun a ->
            lock w (fun () -> w.RunCount <- w.RunCount + 1)
            w.OnRun()
            if w.RunThrows then failwith "boom"
            if not w.RunSkipsEffect then w.Files[a.Get nameArg] <- "done"
            Ok(Json.reply [ "done", Json.bool true]))
    }

/// A tool that cannot be reconciled (no verify, no rebuild).
let mkPlain (w: World) (id: string) =
    action<JErr> id "synthetic, unverifiable" {
        arg nameArg
        returns (record [ "done", Bool ])
        safety Safety.destructiveRepeating
        spawns false
        unverifiable "nothing to look at"
        errors (fun e -> sprintf "%A" e) (fun _ -> MaybeAfterEffect)
        run (fun a ->
            w.RunCount <- w.RunCount + 1
            if w.RunThrows then failwith "boom"
            w.Files[a.Get nameArg] <- "done"
            Ok(Json.reply [ "done", Json.bool true]))
    }

let private parseArgs (json: string) = JsonSerializer.Deserialize<Dictionary<string, JsonElement>>(json)

let call (j: Journal) (act: Action) (json: string) : Outcome = invoke (j :> ICallStore) act (parseArgs json) CancellationToken.None

let code = function Success _ -> "Success" | Failure e -> e.Code
let failOf = function Failure e -> e | Success _ -> failtest "expected a failure"
/// A top-level field of `_meta["truestep/error"]` of an OutcomeUnknown (cause, reason, callId, tool, startedAt).
let metaOf (o: Outcome) (k: string) = match (failOf o).Meta with null -> null | m -> (match m[k] with null -> null | n -> n.GetValue<string>())
let evOf (o: Outcome) (k: string) = match (failOf o).Evidence with null -> null | e -> (match e[k] with null -> null | n -> n.GetValue<string>())

let private prep (act: Action) (json: string) =
    match validate act (parseArgs json) with
    | Ok(args, Some id) -> args, id
    | other -> failtestf "bad seed arguments: %A" other

/// Begin + Started: the state of a process that was killed after Started and before its effect.
let seedStarted (j: Journal) (act: Action) (json: string) =
    let args, id = prep act json
    let st = j :> ICallStore
    match st.Begin(callMeta act args CancellationToken.None, id, canonicalArgs act args, true) with
    | Proceed ->
        match st.Started(act.Id + "\000" + id, Json.reply [ "x", Json.bool true ]) with
        | Ok() -> ()
        | Error m -> failtest m
    | other -> failtestf "seed: expected Proceed, got %A" other

/// Begin only: Claimed, nothing more.
let seedClaimed (j: Journal) (act: Action) (json: string) =
    let args, id = prep act json
    match (j :> ICallStore).Begin(callMeta act args CancellationToken.None, id, canonicalArgs act args, true) with
    | Proceed -> ()
    | other -> failtestf "seed: expected Proceed, got %A" other

let lr (j: Journal) (tool: string) (id: string) : JsonObject = (j.LastRow(tool, id)).Value
let lastT (j: Journal) (tool: string) (id: string) : string =
    let r = lr j tool id
    r["t"].GetValue<string>()
let vstr (o: JsonObject) (k: string) : string =
    let v = o["verification"]
    v[k].GetValue<string>()

let private jnum (n: float) : JsonNode = JsonValue.Create n
let private jint (n: int64) : JsonNode = JsonValue.Create n
let private jstrN (x: string) : JsonNode = JsonValue.Create x
let private jbool (b: bool) : JsonNode = JsonValue.Create b

/// A state row as the journal would have written it (right key, right fingerprint) for hand-made scenarios.
let forgeRow (env: Env) (act: Action) (json: string) (t: string) (rev: int64) (extra: (string * JsonNode) list) : JsonObject =
    let args, id = prep act json
    let ks = KeyStore(env.Keys)
    ks.Load()
    let (kid, key) = ks.Current.Value
    let fp = Convert.ToHexString(Security.Cryptography.HMACSHA256.HashData(key, Encoding.UTF8.GetBytes(canonicalArgs act args)))
    let r = JsonObject()
    r["v"] <- jint 1L
    r["t"] <- jstrN t
    r["rev"] <- jint rev
    r["tool"] <- jstrN act.Id
    r["callId"] <- jstrN id
    r["at"] <- jstrN (DateTimeOffset.UtcNow.UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss.fff'Z'"))
    r["fp"] <- jstrN fp
    r["keyId"] <- jstrN kid
    r["attempt"] <- jint 0L
    r["startedAt"] <- jstrN (DateTimeOffset.UtcNow.UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss.fff'Z'"))
    r["impl"] <- JsonObject([ KeyValuePair("runtime", jstrN "truestep-fsharp"); KeyValuePair("version", jstrN "0.1.0"); KeyValuePair("level", jstrN "io") ])
    r["preVersion"] <- jint (int64 act.PreVersion)
    r["retentionDays"] <- jnum 7.0
    r["reopened"] <- jbool false
    r["spawns"] <- jbool false
    for (k, v) in extra do r[k] <- v.DeepClone()
    r

/// A segment nobody holds a lock on (a dead process's segment) with these rows after its header.
let forgeSegment (env: Env) (rows: JsonObject list) : string =
    let jid = (File.ReadAllText(Path.Combine(env.Dir, "journal-id"))).Trim()
    let u = newUlid DateTimeOffset.UtcNow
    let h = JsonObject()
    h["v"] <- jint 1L
    h["t"] <- jstrN "Segment"
    h["at"] <- jstrN (DateTimeOffset.UtcNow.UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss.fff'Z'"))
    h["journalId"] <- jstrN jid
    h["server"] <- jstrN "t"
    let name = "seg-" + u + ".jsonl"
    File.WriteAllBytes(Path.Combine(env.Dir, name), Array.concat [ encodeRow h; Array.concat (rows |> List.map encodeRow) ])
    name

let pre () = [ "pre", (Json.reply [ "x", Json.bool true ] :> JsonNode) ]

/// Run a test body in a fresh environment.
let tc (name: string) (body: Env -> unit) = testCase name (fun () -> use env = new Env() in body env)

let A = """{"n":"a","callId":"c1"}"""
let B = """{"n":"b","callId":"c1"}"""

// ---------------------------------------------------------------------------------------------------------------
// A call journal that fails or kills on demand (the seam `IJournalIo`)
// ---------------------------------------------------------------------------------------------------------------

type FlakyIo(inner: IJournalIo) =
    member val FailSync : (string -> bool) = (fun _ -> false) with get, set
    interface IJournalIo with
        member _.Write(fd, data, t) = inner.Write(fd, data, t)
        member this.Sync(fd, t) = if this.FailSync t then raise (IOException "injected fsync failure") else inner.Sync(fd, t)

// ---------------------------------------------------------------------------------------------------------------
// The state table of the call journal, one case per row (state x event). The ids are the rows of the table in the
// contract; `unimplementedRows` lists the rows that need the command line tool.
// ---------------------------------------------------------------------------------------------------------------

let unimplementedRows = [ "H1"; "H2" ]
/// Every row id of the table, in order. A test below checks that each is either covered here or listed as unimplemented.
let allRowIds =
    [ "G1"; "G2"; "G3"; "G4"; "O1"; "D1"; "D2"; "D3"; "D4"; "K1"; "K2"; "K3"; "F1"; "N1"; "N2"; "N3"; "N4"; "N5"; "N6"; "N7"; "N10"; "N11"; "N8"; "N9"
      "J1"; "U1"; "U2"; "U3"; "R1"; "R2"; "R3"; "R4"; "V1"; "V2"; "V6"; "V7"; "V3"; "V4"; "V5"; "H1"; "H2"; "T1"; "T2" ]

let coveredRows = HashSet<string>()
let row (id: string) (name: string) (body: Env -> unit) =
    coveredRows.Add id |> ignore
    tc (sprintf "%s: %s" id name) body

let w0 () = World()

let tableTests =
    [ row "G1" "no callId / empty / not printable ASCII / too long / callId on an idempotent tool: InvalidArgument, nothing written" (fun env ->
        use j = env.Open()
        let act = mkAction (w0 ()) "demo.j" false false 1 true
        for bad in [ """{"n":"a"}"""; """{"n":"a","callId":""}"""; """{"n":"a","callId":"has space"}"""; """{"n":"a","callId":"é"}"""; """{"n":"a","callId":5}"""
                     sprintf """{"n":"a","callId":"%s"}""" (String('x', 201)) ] do
            Expect.equal (code (call j act bad)) "InvalidArgument" bad
        Expect.equal (code (call j act (sprintf """{"n":"a","callId":"%s"}""" (String('x', 200))))) "Success" "200 printable characters are fine"
        let idem = action<JErr> "demo.idem" "x" { arg nameArg; returns (record [ "done", Bool ]); safety Safety.readOnly; unverifiable "x"; errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect); run (fun _ -> Ok(Json.reply [ "done", Json.bool true ])) }
        Expect.equal (code (call j idem """{"n":"a","callId":"c"}""")) "InvalidArgument" "an idempotent tool takes no callId"
        Expect.equal (j.Snapshot().Length) 1 "only the one good call is in the journal")

      row "G2" "a Secret argument that is not a reference: InvalidArgument" (fun env ->
        use j = env.Open()
        let sec = Arg.secret "pw" "a secret"
        let act = action<JErr> "demo.sec" "x" { arg sec; returns (record [ "done", Bool ]); safety Safety.destructiveRepeating; spawns false; unverifiable "x"; errors (fun e -> sprintf "%A" e) (fun _ -> BeforeEffect); run (fun _ -> Ok(Json.reply [ "done", Json.bool true ])) }
        Expect.equal (code (call j act """{"pw":"plain text","callId":"c"}""")) "InvalidArgument" "plain secret"
        Expect.equal (j.Snapshot().Length) 0 "nothing written")

      row "G3" "the key has rows in a damaged segment: OutcomeUnknown(SegmentCorrupt)" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        // Medium damage: a bad line, then valid fsync-class rows after it.
        let good = forgeRow env act A "Finished" 1L [ "result", (Json.reply [ "done", Json.bool true ] :> JsonNode) ]
        let other = forgeRow env act """{"n":"z","callId":"c9"}""" "Finished" 1L [ "result", (Json.reply [ "done", Json.bool true ] :> JsonNode) ]
        let name = forgeSegment env [ good ]
        let path = Path.Combine(env.Dir, name)
        File.AppendAllText(path, "this line is damaged\n")
        File.WriteAllBytes(path, Array.append (File.ReadAllBytes path) (Array.concat [ encodeRow other; encodeRow other ]))
        let r = call j act A
        Expect.equal (code r) "OutcomeUnknown" "G3"
        Expect.equal (metaOf r "reason") "SegmentCorrupt" "reason"
        Expect.equal w.RunCount 0 "nothing ran")

      row "G4" "the directory lock cannot be taken in time: InFlight" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        let fd = Posix.openFd (Path.Combine(env.Dir, "journal.lock")) Posix.O_RDWR 0
        Expect.isTrue (Posix.tryLock fd false) "the test holds the lock"
        try
            Expect.equal (code (call j act A)) "InFlight" "G4"
            Expect.equal w.RunCount 0 "nothing ran"
        finally Posix.closeFd fd
        Expect.equal (code (call j act A)) "Success" "after the lock is free the call goes through")

      row "O1" "a live owner (Claimed, Started, or Reconciling; own or another process): InFlight, no reconcile" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false true 1 true
        use other = env.Open()
        use mine = env.Open()
        seedClaimed other act A
        Expect.equal (code (call mine act A)) "InFlight" "Claimed, other process"
        Expect.equal (code (call other act A)) "InFlight" "Claimed, same process"
        seedStarted other act """{"n":"b","callId":"c2"}"""
        Expect.equal (code (call mine act """{"n":"b","callId":"c2"}""")) "InFlight" "Started, other process"
        Expect.equal (code (call mine act """{"n":"b","callId":"c2"}""")) "InFlight" "and still, the verifier was not asked"
        // Reconciling: an Unknown row whose retry is blocked inside the verifier.
        let entered = new ManualResetEventSlim(false)
        let gate = new ManualResetEventSlim(false)
        let wr = w0 ()
        let slow =
            action<JErr> "demo.slow" "x" {
                arg nameArg
                returns (record [ "done", Bool ]); safety Safety.destructiveRepeating; spawns false
                guard (fun _ -> None)
                verify "slow" (fun _ -> entered.Set(); gate.Wait(); Original(JsonObject()))
                rebuild (fun _ -> Json.reply [ "done", Json.bool true ])
                errors (fun e -> sprintf "%A" e) (fun _ -> MaybeAfterEffect)
                run (fun _ -> failwith "boom") }
        Expect.equal (code (call other slow """{"n":"q","callId":"c3"}""")) "InternalError" "run threw: Unknown(MaybeAfterEffect)"
        let t = Threading.Tasks.Task.Run(fun () -> call other slow """{"n":"q","callId":"c3"}""")
        entered.Wait()
        Expect.equal (code (call mine slow """{"n":"q","callId":"c3"}""")) "InFlight" "Reconciling, other process"
        gate.Set()
        Expect.equal (code t.Result) "OutcomeUnknown" "the reconcile finishes"
        ignore wr)

      row "D1" "Claimed whose owner died: reopened=false is 'no row' (a new call), reopened=true is an Abandoned(reopened) (V7 / V6)" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        // reopened = false
        seedClaimed j act A
        dying j
        use y = env.Open()
        Expect.equal (code (call y act A)) "Success" "the dead Claimed is no state: the call runs"
        Expect.equal w.RunCount 1 "ran once"
        // reopened = true, retried by the server that is live when the segment turns up dead (retry path, not start-up)
        let act2 = mkAction w "demo.j2" false false 1 true
        let seg = forgeSegment env [ forgeRow env act2 """{"n":"r","callId":"c5"}""" "Claimed" 1L [ "reopened", jbool true; "attempt", jint 1L ] ]
        Expect.equal (code (call y act2 """{"n":"r","callId":"c5"}""")) "Success" "V7 on an io server: a new attempt"
        Expect.isFalse (File.Exists(Path.Combine(env.Dir, seg))) "the dead segment was adopted and is gone"
        use l0 = (dying y; env.OpenWith(fun o -> { o with Level = "L0" }))
        let seg2 = forgeSegment env [ forgeRow env act2 """{"n":"r","callId":"c6"}""" "Claimed" 1L [ "reopened", jbool true; "attempt", jint 1L ] ]
        let r = call l0 act2 """{"n":"r","callId":"c6"}"""
        Expect.equal (code r) "OutcomeUnknown" "V6 on an L0 server"
        Expect.equal (metaOf r "reason") "ResolvedNotApplied" "reason"
        ignore seg2)

      row "D2" "NotSent whose owner died: Abandoned(reopened), then V7 (io) or V6 (L0)" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        forgeSegment env [ forgeRow env act A "NotSent" 1L [ "reopened", jbool false ] ] |> ignore
        Expect.equal (code (call j act A)) "Success" "io: runs again"
        Expect.equal w.RunCount 1 "once"
        let w2 = w0 ()
        let act2 = mkAction w2 "demo.k" false false 1 true
        use l0 = env.OpenWith(fun o -> { o with Level = "L0" })
        forgeSegment env [ forgeRow env act2 A "NotSent" 1L [] ] |> ignore
        Expect.equal (metaOf (call l0 act2 A) "reason") "ResolvedNotApplied" "L0: closed"
        Expect.equal w2.RunCount 0 "never ran")

      row "D3" "Started whose owner died: Unknown(OwnerDied), then the reconcile: effect seen -> Done; original with proof -> NotSent and run; without proof -> OutcomeUnknown" (fun env ->
        // (a) the effect happened
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use x = env.Open()
        seedStarted x act A
        w.Files["a"] <- "done"
        dying x
        use y = env.Open()
        let r = call y act A
        Expect.equal (code r) "Success" "D3 -> U3 -> R1: Done"
        Expect.equal w.RunCount 0 "not run again"
        Expect.contains (typesOf env "c1") "Reconciling" "a Reconciling row was written"
        // (b) original, tool proves it: runs again
        let wb = w0 ()
        let actb = mkAction wb "demo.pb" false true 1 true
        use x2 = env.Open()
        seedStarted x2 actb """{"n":"p","callId":"c2"}"""
        dying x2
        use y2 = env.Open()
        Expect.equal (code (call y2 actb """{"n":"p","callId":"c2"}""")) "Success" "R3"
        Expect.equal wb.RunCount 1 "ran once"
        // (c) original, no proof declared
        let wc = w0 ()
        let actc = mkAction wc "demo.pc" false false 1 true
        use x3 = env.Open()
        seedStarted x3 actc """{"n":"p","callId":"c3"}"""
        dying x3
        use y3 = env.Open()
        let rc = call y3 actc """{"n":"p","callId":"c3"}"""
        Expect.equal (code rc) "OutcomeUnknown" "R4"
        Expect.equal (metaOf rc "cause") "OwnerDied" "cause"
        Expect.equal (metaOf rc "reason") "OriginalNotProof" "reason"
        Expect.equal wc.RunCount 0 "not run")

      row "D4" "Reconciling whose owner died: Unknown again with the same cause" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        forgeSegment env [ forgeRow env act A "Reconciling" 2L [ "cause", jstrN "VerificationFailed"; "runSucceeded", jbool true; "pre", (Json.reply [ "x", Json.bool true ] :> JsonNode) ] ] |> ignore
        let r = call j act A
        Expect.equal (code r) "OutcomeUnknown" "run succeeded earlier: the original state proves nothing"
        Expect.equal (metaOf r "cause") "VerificationFailed" "the cause carried over"
        Expect.equal w.RunCount 0 "not run")

      row "K1" "Finished and the key is lost: OutcomeUnknown(KeyUnavailable), nothing returned, a Pending note, the state unchanged" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        (use j = env.Open() in Expect.equal (code (call j act A)) "Success" "first")
        File.Delete(Path.Combine(env.Keys, "journal-keys.json"))
        use j2 = env.Open()
        let r = call j2 act A
        Expect.equal (code r) "OutcomeUnknown" "K1"
        Expect.equal (metaOf r "reason") "KeyUnavailable" "reason"
        Expect.contains (typesOf env "c1") "Pending" "a note was written"
        Expect.equal (lastT j2 "demo.j" "c1") "Finished" "the state is still Finished"
        Expect.equal w.RunCount 1 "not run again")

      row "K2" "Unknown and the key is lost: OutcomeUnknown(KeyUnavailable), no reconcile" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use x = env.Open()
        seedStarted x act A
        dying x
        File.Delete(Path.Combine(env.Keys, "journal-keys.json"))
        use y = env.Open()
        w.Files["a"] <- "done" // would reconcile to Done if it were allowed to look
        let r = call y act A
        Expect.equal (metaOf r "reason") "KeyUnavailable" "K2"
        Expect.equal w.RunCount 0 "")

      row "K3" "Resolved and the key is lost: OutcomeUnknown(KeyUnavailable)" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j0 = env.Open()
        forgeSegment env [ forgeRow env act A "Resolved" 3L [ "decision", jstrN "Applied" ] ] |> ignore
        dying j0
        File.Delete(Path.Combine(env.Keys, "journal-keys.json"))
        use y = env.Open()
        Expect.equal (metaOf (call y act A) "reason") "KeyUnavailable" "K3")

      row "F1" "same callId, different arguments: IdempotencyKeyReused for Finished, Unknown and Resolved" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        Expect.equal (code (call j act A)) "Success" "first"
        Expect.equal (code (call j act B)) "IdempotencyKeyReused" "Finished"
        seedStarted j act """{"n":"u","callId":"c7"}"""
        dying j
        use y = env.Open()
        Expect.equal (code (call y act """{"n":"v","callId":"c7"}""")) "IdempotencyKeyReused" "Unknown"
        forgeSegment env [ forgeRow env act """{"n":"r","callId":"c8"}""" "Resolved" 1L [ "decision", jstrN "Applied" ] ] |> ignore
        Expect.equal (code (call y act """{"n":"s","callId":"c8"}""")) "IdempotencyKeyReused" "Resolved")

      row "N1" "no row: Claimed, Started (durable before the effect), Finished" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        let seen = ref []
        w.OnRun <- (fun () -> seen.Value <- typesOf env "c1")
        Expect.equal (code (call j act A)) "Success" "N1"
        Expect.equal seen.Value [ "Claimed"; "Started" ] "at the moment of the effect Started was on disk"
        Expect.equal (typesOf env "c1") [ "Claimed"; "Started"; "Finished" ] "the sequence")

      row "N2" "capturePre fails: Abandoned, the key is free" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        w.PreFails <- true
        let r = call j act A
        Expect.equal (code r) "InternalError" "the failure"
        Expect.equal (failOf r).Timing BeforeEffect "before the effect"
        Expect.equal (typesOf env "c1") [ "Claimed"; "Abandoned" ] "rows"
        w.PreFails <- false
        Expect.equal (code (call j act A)) "Success" "a retry runs")

      row "N3" "run succeeded and verify agrees: Finished before the reply" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        let r = call j act A
        Expect.equal (code r) "Success" "N3"
        Expect.equal (lastT j "demo.j" "c1") "Finished" "recorded"
        Expect.equal (code (call j act A)) "Success" "a retry gets the recorded result"
        Expect.equal w.RunCount 1 "once")

      row "N4" "run succeeded but verify disagrees: VerificationFailed, Unknown(VerificationFailed, runSucceeded)" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false true 1 true
        use j = env.Open()
        w.RunSkipsEffect <- true
        let r = call j act A
        Expect.equal (code r) "VerificationFailed" "N4"
        let last = (lr j "demo.j" "c1")
        Expect.equal (s last "t") "Unknown" "state"
        Expect.equal (s last "cause") "VerificationFailed" "cause"
        Expect.isTrue (last["runSucceeded"].GetValue<bool>()) "runSucceeded"
        // the original state seen later proves nothing: run reported success
        let r2 = call j act A
        Expect.equal (code r2) "OutcomeUnknown" "R4"
        Expect.equal w.RunCount 1 "never run again")

      row "N5" "BeforeEffect failure after Started (guard): Abandoned; a retry runs" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        w.GuardFails <- true
        let r = call j act A
        Expect.equal (code r) "PreconditionChanged" "N5"
        Expect.equal (typesOf env "c1") [ "Claimed"; "Started"; "Abandoned" ] "rows"
        w.GuardFails <- false
        Expect.equal (code (call j act A)) "Success" "the retry runs"
        Expect.equal w.RunCount 1 "once")

      row "N6" "run fails after the effect may have started: Unknown(MaybeAfterEffect); the retry reconciles" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        w.RunThrows <- true
        Expect.equal (code (call j act A)) "InternalError" "N6"
        Expect.equal (s (lr j "demo.j" "c1") "cause") "MaybeAfterEffect" "cause"
        w.Files["a"] <- "done"
        Expect.equal (code (call j act A)) "Success" "reconciled: Done"
        Expect.equal w.RunCount 1 "run was not repeated")

      row "N6b" "OutcomeUnknown of a MaybeAfterEffect carries callId, tool, startedAt and evidence.code" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        w.RunThrows <- true
        Expect.equal (code (call j act A)) "InternalError" "the run threw"
        let r = call j act A
        Expect.equal (code r) "OutcomeUnknown" "the retry cannot prove the effect"
        Expect.equal (metaOf r "cause") "MaybeAfterEffect" "cause"
        Expect.equal (metaOf r "callId") "c1" "callId"
        Expect.equal (metaOf r "tool") "demo.j" "tool"
        Expect.isNotNull (metaOf r "startedAt") "startedAt"
        Expect.equal (evOf r "code") "InternalError" "evidence.code is the code of the original error"
        Expect.isNull (metaOf r "code") "code is not duplicated at the top level")

      row "N7" "fsync of Started fails: JournalWriteFailed, no effect, the segment is abandoned and a new one used" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        let io = FlakyIo(DefaultIo())
        use j = env.OpenWith(fun o -> { o with Io = io })
        let first = j.OwnSegment
        io.FailSync <- (fun t -> t = "Started")
        let r = call j act A
        Expect.equal (code r) "JournalWriteFailed" "N7"
        Expect.equal (failOf r).Timing BeforeEffect "BeforeEffect"
        Expect.equal w.RunCount 0 "no effect"
        Expect.notEqual j.OwnSegment first "a new segment"
        io.FailSync <- (fun _ -> false)
        Expect.equal (code (call j act A)) "Success" "the retry runs"
        // the closed state is Abandoned even though the old segment still holds a Started row
        Expect.equal w.RunCount 1 "once")

      row "N8" "fsync of Finished fails: the result is still returned; the record is rewritten (or kept in memory and retried)" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        let io = FlakyIo(DefaultIo())
        use j = env.OpenWith(fun o -> { o with Io = io })
        io.FailSync <- (fun t -> t = "Finished")
        // fails in the old segment, then in the new segment too: the row stays in memory
        let r = call j act A
        Expect.equal (code r) "Success" "the result is returned"
        Expect.equal j.UnwrittenCount 1 "the record is pending"
        Expect.equal j.InFlightCount 1 "and the key is still in flight"
        io.FailSync <- (fun _ -> false)
        Expect.equal (code (call j act """{"n":"z","callId":"c2"}""")) "Success" "the next call retries the write"
        Expect.equal j.UnwrittenCount 0 "written"
        Expect.equal (lastT j "demo.j" "c1") "Finished" "")

      row "N9" "a torn last line of a dead segment is as if it was never written (a torn Started: no effect)" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        let claimed = forgeRow env act A "Claimed" 1L []
        let started = forgeRow env act A "Started" 2L (pre ())
        let name = forgeSegment env [ claimed ]
        let torn = encodeRow started
        File.WriteAllBytes(Path.Combine(env.Dir, name), Array.append (File.ReadAllBytes(Path.Combine(env.Dir, name))) (Array.sub torn 0 (torn.Length / 2)))
        Expect.equal (code (call j act A)) "Success" "the torn Started never counted: the call is new"
        Expect.equal w.RunCount 1 "ran")

      row "N10" "not enough free space before Started: JournalWriteFailed, nothing started, Abandoned" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.OpenWith(fun o -> { o with MinFreeBytes = Int64.MaxValue })
        let r = call j act A
        Expect.equal (code r) "JournalWriteFailed" "N10"
        Expect.equal (failOf r).Timing BeforeEffect "BeforeEffect"
        Expect.equal w.RunCount 0 "no effect"
        Expect.equal (typesOf env "c1") [ "Claimed"; "Abandoned" ] "rows")

      row "N11" "a tool that may spawn children: no per-call proof yet, so the key becomes Unknown(executorsUnproven), never NotSent" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.sp" true true 1 true
        use j = env.Open()
        // verified success is fine
        Expect.equal (code (call j act A)) "Success" "a confirmed effect finishes"
        // an unconfirmed outcome is not
        w.RunSkipsEffect <- true
        let r = call j act """{"n":"x","callId":"c2"}"""
        Expect.equal (code r) "InternalError" "N11"
        Expect.equal (failOf r).Timing MaybeAfterEffect "MaybeAfterEffect"
        Expect.equal (evOf r "code") "ExecutorsNotStopped" "evidence.code"
        let last = (lr j "demo.sp" "c2")
        Expect.isTrue (last["executorsUnproven"].GetValue<bool>()) "executorsUnproven on the row"
        // the original state is observed, the tool declares originalProvesNotApplied: still no NotSent
        let r2 = call j act """{"n":"x","callId":"c2"}"""
        Expect.equal (code r2) "OutcomeUnknown" "R4"
        Expect.equal (metaOf r2 "reason") "OriginalNotProof" "reason"
        Expect.equal w.RunCount 2 "no second run of c2"
        // the effect becomes visible: Done
        w.Files["x"] <- "done"
        Expect.equal (code (call j act """{"n":"x","callId":"c2"}""")) "Success" "Intended: Done"
        (let r = lr j "demo.sp" "c2" in Expect.isTrue (r["reconciled"].GetValue<bool>()) "reconciled"))

      row "J1" "Finished, same arguments: the recorded result; non-durable effect after a reboot is Unverifiable(EffectNotDurable); an older preVersion is checked against the output schema" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        Expect.equal (code (call j act A)) "Success" "first"
        Expect.equal (code (call j act A)) "Success" "second"
        Expect.equal w.RunCount 1 "once"
        // not durable and another boot
        let actN = mkAction w "demo.nd" false false 1 false
        let res = Json.reply [ "done", Json.bool true; "verification", (Json.reply [ "status", Json.str "Verified"; "evidence", (JsonObject() :> JsonNode) ] :> JsonNode) ]
        forgeSegment env [ forgeRow env actN A "Finished" 1L [ "result", (res :> JsonNode); "bootId", jstrN "another-boot"; "durableEffect", jbool false ] ] |> ignore
        match call j actN A with
        | Success o -> Expect.equal (vstr o "reasonCode") "EffectNotDurable" "dropped to Unverifiable"
        | f -> failtestf "%A" f
        // another preVersion, result still fits: returned; result no longer fits: ImplMismatch
        let act2 = mkAction w "demo.pv" false false 2 true
        forgeSegment env [ forgeRow env act2 A "Finished" 1L [ "result", (res :> JsonNode); "preVersion", jint 1L ] ] |> ignore
        Expect.equal (code (call j act2 A)) "Success" "result fits the schema"
        let bad = Json.reply [ "other", Json.str "shape"; "verification", (Json.reply [ "status", Json.str "Verified"; "evidence", (JsonObject() :> JsonNode) ] :> JsonNode) ]
        let act3 = mkAction w "demo.pw" false false 2 true
        forgeSegment env [ forgeRow env act3 A "Finished" 1L [ "result", (bad :> JsonNode); "preVersion", jint 1L ] ] |> ignore
        Expect.equal (metaOf (call j act3 A) "reason") "ImplMismatch" "no longer fits")

      row "U1" "Unknown and the tool cannot reconcile: OutcomeUnknown(NotReconcilable)" (fun env ->
        let w = w0 ()
        let act = mkPlain w "demo.plain"
        use j = env.Open()
        w.RunThrows <- true
        Expect.equal (code (call j act A)) "InternalError" "first"
        w.RunThrows <- false
        let r = call j act A
        Expect.equal (code r) "OutcomeUnknown" "U1"
        Expect.equal (metaOf r "reason") "NotReconcilable" "reason"
        Expect.equal w.RunCount 1 "")

      row "U2" "Unknown written by another implementation (level or preVersion): OutcomeUnknown(ImplMismatch), one row only" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false true 1 true
        use j = env.Open()
        let l0 = JsonObject([ KeyValuePair("runtime", jstrN "truestep-fsharp"); KeyValuePair("version", jstrN "0.1.0"); KeyValuePair("level", jstrN "L0") ])
        forgeSegment env [ forgeRow env act A "Unknown" 2L (pre () @ [ "cause", jstrN "OwnerDied"; "runSucceeded", jbool false; "impl", (l0 :> JsonNode) ]) ] |> ignore
        let r = call j act A
        Expect.equal (metaOf r "reason") "ImplMismatch" "U2"
        let n1 = (typesOf env "c1").Length
        Expect.equal (metaOf (call j act A) "reason") "ImplMismatch" "again"
        Expect.equal (typesOf env "c1").Length n1 "the second retry wrote nothing"
        Expect.equal w.RunCount 0 "")

      row "U3" "Unknown, same arguments, reconcilable: Reconciling is written and the verifier is asked" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        w.RunThrows <- true
        call j act A |> ignore
        w.RunThrows <- false
        call j act A |> ignore
        Expect.contains (typesOf env "c1") "Reconciling" "U3")

      row "R1" "Reconciling and the intended state is seen: Done with reconciled=true, Finished" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        w.RunThrows <- true
        call j act A |> ignore
        w.RunThrows <- false
        w.Files["a"] <- "done"
        Expect.equal (code (call j act A)) "Success" "R1"
        let last = (lr j "demo.j" "c1")
        Expect.equal (s last "t") "Finished" "state"
        Expect.isTrue (last["reconciled"].GetValue<bool>()) "reconciled"
        Expect.equal w.RunCount 1 "")

      row "R2" "rebuild throws while reconciling: OutcomeUnknown(RebuildFailed), BeforeEffect, Unknown again" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        w.RunThrows <- true
        call j act A |> ignore
        w.RunThrows <- false
        w.Files["a"] <- "done"
        w.RebuildThrows <- true
        let r = call j act A
        Expect.equal (code r) "OutcomeUnknown" "R2"
        Expect.equal (metaOf r "reason") "RebuildFailed" "reason"
        Expect.equal (failOf r).Timing BeforeEffect "BeforeEffect"
        Expect.equal (s (lr j "demo.j" "c1") "t") "Unknown" "Unknown")

      row "R3" "original state and the tool proves it: NotSent, a new attempt (attempt+1, reopened), Started, Finished" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false true 1 true
        use j = env.Open()
        w.RunThrows <- true
        call j act A |> ignore
        w.RunThrows <- false
        Expect.equal (code (call j act A)) "Success" "R3"
        Expect.equal (typesOf env "c1") [ "Claimed"; "Started"; "Unknown"; "Reconciling"; "NotSent"; "Claimed"; "Started"; "Finished" ] "rows"
        let last = (lr j "demo.j" "c1")
        Expect.equal (last["attempt"].GetValue<int64>()) 1L "attempt"
        Expect.isTrue (last["reopened"].GetValue<bool>()) "reopened")

      row "R4" "original without proof / neither / unobservable: OutcomeUnknown with the matching reason, Unknown again" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        w.RunThrows <- true
        call j act A |> ignore
        w.RunThrows <- false
        Expect.equal (metaOf (call j act A) "reason") "OriginalNotProof" "original"
        w.Files["a"] <- "something else"
        Expect.equal (metaOf (call j act A) "reason") "Neither" "neither"
        w.VerifyUnobservable <- true
        Expect.equal (metaOf (call j act A) "reason") "ObserverFailed" "unobservable"
        Expect.equal (s (lr j "demo.j" "c1") "t") "Unknown" "still Unknown"
        Expect.equal w.RunCount 1 "")

      row "V1" "Resolved(NotApplied) on a server that is not L0: one new attempt (attempt+1, reopened)" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        forgeSegment env [ forgeRow env act A "Resolved" 3L [ "decision", jstrN "NotApplied"; "attempt", jint 0L ] ] |> ignore
        Expect.equal (code (call j act A)) "Success" "V1"
        let last = (lr j "demo.j" "c1")
        Expect.equal (last["attempt"].GetValue<int64>()) 1L "attempt"
        Expect.isTrue (last["reopened"].GetValue<bool>()) "reopened"
        Expect.equal w.RunCount 1 "")

      row "V2" "Resolved(NotApplied) on an L0 server: OutcomeUnknown(ResolvedNotApplied), never run" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.OpenWith(fun o -> { o with Level = "L0" })
        forgeSegment env [ forgeRow env act A "Resolved" 3L [ "decision", jstrN "NotApplied" ] ] |> ignore
        Expect.equal (metaOf (call j act A) "reason") "ResolvedNotApplied" "V2"
        Expect.equal w.RunCount 0 "")

      row "V6" "reopened Abandoned on an L0 server: ResolvedNotApplied" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.OpenWith(fun o -> { o with Level = "L0" })
        forgeSegment env [ forgeRow env act A "Abandoned" 4L [ "reopened", jbool true ] ] |> ignore
        Expect.equal (metaOf (call j act A) "reason") "ResolvedNotApplied" "V6")

      row "V7" "reopened Abandoned on a server that is not L0: a new attempt, reopened carried" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        forgeSegment env [ forgeRow env act A "Abandoned" 4L [ "reopened", jbool true; "attempt", jint 1L ] ] |> ignore
        Expect.equal (code (call j act A)) "Success" "V7"
        let last = (lr j "demo.j" "c1")
        Expect.equal (last["attempt"].GetValue<int64>()) 2L "attempt"
        Expect.isTrue (last["reopened"].GetValue<bool>()) "reopened carried")

      row "V3" "Resolved(Applied): the result is rebuilt from Pre (HumanAttested) and written as Finished; origin Finished just returns the recorded result" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        forgeSegment env [ forgeRow env act A "Resolved" 3L (pre () @ [ "decision", jstrN "Applied"; "note", jstrN "seen on screen" ]) ] |> ignore
        match call j act A with
        | Success o ->
            Expect.equal (vstr o "reasonCode") "HumanAttested" "HumanAttested"
            Expect.equal (vstr o "reason") "seen on screen" "the note"
        | f -> failtestf "%A" f
        Expect.equal (s (lr j "demo.j" "c1") "t") "Finished" "Finished"
        Expect.equal w.RunCount 0 "never run"
        let res = Json.reply [ "done", Json.bool true ]
        forgeSegment env [ forgeRow env act """{"n":"o","callId":"c2"}""" "Resolved" 3L [ "decision", jstrN "Applied"; "origin", jstrN "Finished"; "result", (res :> JsonNode) ] ] |> ignore
        Expect.equal (code (call j act """{"n":"o","callId":"c2"}""")) "Success" "origin Finished")

      row "V4" "Resolved(Applied) and rebuild throws: OutcomeUnknown(RebuildFailed), the row stays Resolved" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        w.RebuildThrows <- true
        forgeSegment env [ forgeRow env act A "Resolved" 3L (pre () @ [ "decision", jstrN "Applied" ]) ] |> ignore
        Expect.equal (metaOf (call j act A) "reason") "RebuildFailed" "V4"
        Expect.equal (s (lr j "demo.j" "c1") "t") "Resolved" "still Resolved")

      row "V5" "Resolved(Applied), no rebuild and no result: AppliedNoResult" (fun env ->
        let w = w0 ()
        let act = mkPlain w "demo.plain"
        use j = env.Open()
        forgeSegment env [ forgeRow env act A "Resolved" 3L [ "decision", jstrN "Applied" ] ] |> ignore
        let r = call j act A
        Expect.equal (code r) "AppliedNoResult" "V5"
        Expect.equal (failOf r).Timing BeforeEffect "BeforeEffect")

      row "T1" "Finished past its retention: compaction drops it (an Expired note when an older row may remain elsewhere); the callId is new again" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.OpenWith(fun o -> { o with RetentionDays = 1.0 })
        Expect.equal (code (call j act A)) "Success" "first"
        Expect.equal (code (call j act """{"n":"keep","callId":"c2"}""")) "Success" "another key"
        env.Advance(TimeSpan.FromDays 0.5)
        j.Compact()
        Expect.equal (code (call j act A)) "Success" "not expired yet: recorded result"
        Expect.equal w.RunCount 2 "no re-run"
        env.Advance(TimeSpan.FromDays 1.0)
        j.Compact()
        Expect.isNone (j.LastRow("demo.j", "c1")) "the row is gone"
        Expect.equal (code (call j act A)) "Success" "a new call"
        Expect.equal w.RunCount 3 "ran again")

      row "T2" "Unknown never expires" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.OpenWith(fun o -> { o with RetentionDays = 1.0 })
        w.RunThrows <- true
        call j act A |> ignore
        env.Advance(TimeSpan.FromDays 30.0)
        j.Compact()
        Expect.equal (s (lr j "demo.j" "c1") "t") "Unknown" "kept")

      testCase "H1/H2: resolve and release need the command line tool: not implemented here (listed, not silently skipped)" (fun () ->
        Expect.equal unimplementedRows [ "H1"; "H2" ] "the rows without an implementation") ]

/// Run last: every row of the table is either covered by a case above or listed as unimplemented.
let tableCoverage =
    testCase "the state table: every row id has a case or is listed as unimplemented" (fun () ->
        // `row` registers its id when the list is built; the unimplemented ids are listed statically. Nothing here may
        // depend on another test having run first (Expecto runs tests in parallel).
        let missing = allRowIds |> List.filter (fun id -> not (coveredRows.Contains id) && not (List.contains id unimplementedRows))
        Expect.isEmpty missing (sprintf "rows without a case: %A" missing))

// ---------------------------------------------------------------------------------------------------------------
// The state x event matrix: every state a key can be in, retried with the same and with different arguments
// ---------------------------------------------------------------------------------------------------------------

type private Setup = Env -> World -> Action -> Journal -> unit

let matrixTests =
    // state name, how to reach it (journal `j` is the one that will receive the retry), (same-args outcome code, same-args reason), different-args outcome code
    let states : (string * (Env -> World -> Action -> Journal -> unit) * (string * string) * string) list =
        [ "none", (fun _ _ _ _ -> ()), ("Success", null), "Success"
          "Claimed (owner died)", (fun env _ act _ -> (let x = env.Open() in seedClaimed x act A; dying x)), ("Success", null), "Success"
          "Finished", (fun _ _ act j -> call j act A |> ignore), ("Success", null), "IdempotencyKeyReused"
          "Unknown", (fun _ w act j -> w.RunThrows <- true; call j act A |> ignore; w.RunThrows <- false), ("OutcomeUnknown", "OriginalNotProof"), "IdempotencyKeyReused"
          "Abandoned", (fun _ w act j -> w.GuardFails <- true; call j act A |> ignore; w.GuardFails <- false), ("Success", null), "Success"
          "Resolved(Applied)", (fun env _ act _ -> forgeSegment env [ forgeRow env act A "Resolved" 3L (pre () @ [ "decision", jstrN "Applied" ]) ] |> ignore), ("Success", null), "IdempotencyKeyReused"
          "Resolved(NotApplied)", (fun env _ act _ -> forgeSegment env [ forgeRow env act A "Resolved" 3L [ "decision", jstrN "NotApplied" ] ] |> ignore), ("Success", null), "IdempotencyKeyReused"
          "Expired", (fun env _ act _ -> forgeSegment env [ forgeRow env act A "Expired" 3L [] ] |> ignore), ("Success", null), "Success" ]
    [ for (name, setup, (sameCode, sameReason), diffCode) in states do
        yield tc (sprintf "matrix [%s] retried with the same arguments" name) (fun env ->
            let w = w0 ()
            let act = mkAction w "demo.j" false false 1 true
            use j = env.Open()
            setup env w act j
            let r = call j act A
            Expect.equal (code r) sameCode name
            if not (isNull sameReason) then Expect.equal (metaOf r "reason") sameReason name)
        yield tc (sprintf "matrix [%s] retried with other arguments" name) (fun env ->
            let w = w0 ()
            let act = mkAction w "demo.j" false false 1 true
            use j = env.Open()
            setup env w act j
            Expect.equal (code (call j act B)) diffCode name) ]

// ---------------------------------------------------------------------------------------------------------------
// Behaviour beyond the table: concurrency, adoption, compaction, start-up refusals, facts
// ---------------------------------------------------------------------------------------------------------------

let behaviourTests =
    [ testCase "crc32 matches the reference value; rows round-trip; a damaged byte is detected" (fun () ->
        let data = Encoding.ASCII.GetBytes "123456789"
        Expect.equal (crc32 data data.Length) 0xCBF43926u "the standard check value"
        let r = JsonObject([ KeyValuePair("t", JsonValue.Create "Started" :> JsonNode); KeyValuePair("x", JsonValue.Create "tab\tand\nnewline and あ" :> JsonNode) ])
        let line = encodeRow r
        Expect.equal line[line.Length - 1] 10uy "ends with LF"
        Expect.equal (Array.filter ((=) 10uy) line).Length 1 "no other LF: newlines are escaped"
        let body = Array.sub line 0 (line.Length - 1)
        Expect.isSome (decodeLine body body.Length) "round trip"
        let bad = Array.copy body
        bad[3] <- bad[3] + 1uy
        Expect.isNone (decodeLine bad bad.Length) "a changed byte fails the CRC")
      testCase "the line vectors shared with the Python tool: same CRC, same decoding" (fun () ->
        let rec up (d: DirectoryInfo) =
            if isNull d then failwith "conformance/journal not found"
            elif File.Exists(Path.Combine(d.FullName, "conformance", "journal", "line-vectors.json")) then Path.Combine(d.FullName, "conformance", "journal", "line-vectors.json")
            else up d.Parent
        let doc = JsonNode.Parse(File.ReadAllText(up (DirectoryInfo AppContext.BaseDirectory)))
        for v in doc["lines"].AsArray() do
            let body = Encoding.UTF8.GetBytes(v["json"].GetValue<string>())
            Expect.equal ((crc32 body body.Length).ToString("x8")) (v["crc32"].GetValue<string>()) "crc"
            let line = Array.concat [ body; [| 9uy |]; Encoding.ASCII.GetBytes(v["crc32"].GetValue<string>()) ]
            Expect.isSome (decodeLine line line.Length) "decodes")
      testCase "ulid is 26 Crockford characters and sorts by time" (fun () ->
        let a = newUlid (DateTimeOffset.UtcNow)
        let b = newUlid (DateTimeOffset.UtcNow.AddSeconds 5.0)
        Expect.equal a.Length 26 "length"
        Expect.isTrue (a |> Seq.forall (fun c -> "0123456789ABCDEFGHJKMNPQRSTVWXYZ".Contains c)) "alphabet"
        Expect.isTrue (String.CompareOrdinal(a, b) < 0) "sorts by time")
      testCase "retention floor: the smallest setting in force within the last W days" (fun () ->
        let now = DateTimeOffset.Parse "2026-11-25T00:00:00Z"
        let d n = now.AddDays(float -n)
        Expect.equal (retentionFloor now []) None "empty"
        Expect.equal (retentionFloor now [ 7.0, d 100 ]) (Some 7.0) "one entry"
        // 7 -> 2 -> 7: the 2 was in force 3 days ago and records written then expire after 2 days: the floor stays 2
        Expect.equal (retentionFloor now [ 7.0, d 100; 2.0, d 4; 7.0, d 3 ]) (Some 2.0) "recent dip"
        Expect.equal (retentionFloor now [ 7.0, d 100; 2.0, d 30; 7.0, d 20 ]) (Some 7.0) "old dip, outside the window")
      tc "facts: journalId, retention, floor, level (the content of _meta[truestep/journal])" (fun env ->
        use j = env.Open()
        let f = (j :> ICallStore).Facts
        Expect.equal (f["journalId"].GetValue<string>()).Length 26 "journalId"
        Expect.equal (f["retentionDays"].GetValue<float>()) 7.0 "retentionDays"
        Expect.equal (f["retentionFloorDays"].GetValue<float>()) 7.0 "floor"
        Expect.equal (f["level"].GetValue<string>()) "io" "level"
        Expect.isNotNull f["now"] "now"
        let id = f["journalId"].GetValue<string>()
        dying j
        use j2 = env.OpenWith(fun o -> { o with RetentionDays = 3.0 })
        let f2 = (j2 :> ICallStore).Facts
        Expect.equal (f2["journalId"].GetValue<string>()) id "the same journal"
        Expect.equal (f2["retentionDays"].GetValue<float>()) 3.0 "lowered now"
        Expect.equal (f2["retentionFloorDays"].GetValue<float>()) 3.0 "the floor drops at once")
      tc "a call finished before a restart is answered from the journal after it (no second effect)" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        (use j = env.Open() in Expect.equal (code (call j act A)) "Success" "first")
        use j2 = env.Open()
        Expect.equal (code (call j2 act A)) "Success" "after the restart"
        Expect.equal w.RunCount 1 "the effect ran once")
      tc "the same new callId sent concurrently to two processes and many threads runs the effect once" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        w.OnRun <- (fun () -> Thread.Sleep 30)
        use a = env.Open()
        use b = env.OpenWith(fun o -> { o with LockWaitMs = 5000 })
        let results =
            [| for i in 0 .. 11 -> Threading.Tasks.Task.Run(fun () -> code (call (if i % 2 = 0 then a else b) act A)) |]
            |> Array.map (fun t -> t.Result)
        Expect.equal w.RunCount 1 "one effect"
        Expect.isTrue (results |> Array.exists ((=) "Success")) "one of them got the result"
        Expect.isTrue (results |> Array.forall (fun c -> c = "Success" || c = "InFlight")) (sprintf "the others are told InFlight or get the recorded result: %A" results))
      tc "start-up adopts dead segments: the dead segment is gone and its rows are in ours; a second start does not change the state" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use x = env.Open()
        seedStarted x act A
        let deadName = x.OwnSegment
        dying x
        use y = env.Open()
        Expect.isFalse (File.Exists(Path.Combine(env.Dir, deadName))) "adopted and deleted"
        Expect.equal (s (lr y "demo.j" "c1") "t") "Unknown" "Unknown(OwnerDied)"
        Expect.equal (s (lr y "demo.j" "c1") "cause") "OwnerDied" "cause"
        Expect.contains (allRows env |> List.map (fun (_, r) -> s r "t")) "Adopted" "the commit row"
        dying y
        use z = env.Open()
        Expect.equal (s (lr z "demo.j" "c1") "t") "Unknown" "still")
      tc "an adoption that crashed after its commit row but before deleting the source: the source is ignored and removed next time" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use x = env.Open()
        seedStarted x act A
        dying x
        use y = env.Open()
        // put the dead segment back as if the delete had not happened
        let rows = allRows env |> List.filter (fun (_, r) -> s r "callId" = "c1" && s r "t" = "Started") |> List.map snd
        let back = forgeSegment env rows
        Expect.equal (s (lr y "demo.j" "c1") "t") "Unknown" "the revived Started does not count"
        dying y
        use z = env.Open()
        Expect.isFalse (File.Exists(Path.Combine(env.Dir, back))) "removed by the next start-up"
        Expect.equal (s (lr z "demo.j" "c1") "t") "Unknown" "Unknown")
      tc "a live process's segment is never adopted (its lock is held)" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use x = env.Open()
        seedStarted x act A
        use y = env.Open()
        Expect.isTrue (File.Exists(Path.Combine(env.Dir, x.OwnSegment))) "still there"
        Expect.equal (code (call y act A)) "InFlight" "live owner")
      tc "compaction keeps the state of every key and the journal still answers the same afterwards" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.OpenWith(fun o -> { o with CompactBytes = 1L })
        for i in 1 .. 6 do call j act (sprintf """{"n":"n%d","callId":"k%d"}""" i i) |> ignore
        w.RunThrows <- true
        call j act """{"n":"u","callId":"ku"}""" |> ignore
        w.RunThrows <- false
        let before = j.OwnSegment
        j.Compact()
        Expect.notEqual j.OwnSegment before "a new segment"
        Expect.isFalse (File.Exists(Path.Combine(env.Dir, before))) "the old one is gone"
        Expect.equal (j.Snapshot().Length) 7 "all keys"
        Expect.equal (code (call j act """{"n":"n3","callId":"k3"}""")) "Success" "recorded result"
        Expect.equal w.RunCount 7 "no re-run"
        Expect.equal (s (lr j "demo.j" "ku") "t") "Unknown" "the Unknown survived")
      tc "compaction after every call with many parallel calls: every success has a durable Finished and nothing runs again after a restart" (fun env ->
        // Regression: compaction used to copy from a view built before it held the writer mutex, so rows another thread
        // appended in between (Started, Finished) were lost with the old segment, and a restart ran the effect again.
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        w.OnRun <- (fun () -> Thread.Sleep 1)
        let rounds, calls = 8, 48
        for round in 1 .. rounds do
            use j = env.OpenWith(fun o -> { o with CompactBytes = 1L; LockWaitMs = 20000 })
            let ids = [| for i in 1 .. calls -> sprintf "r%d-%d" round i |]
            let json (id: string) = sprintf """{"n":"%s","callId":"%s"}""" id id
            let results = ids |> Array.map (fun id -> id, Threading.Tasks.Task.Run(fun () -> code (call j act (json id)))) |> Array.map (fun (id, t) -> id, t.Result)
            for id, c in results do
                Expect.equal c "Success" (sprintf "%s answered" id)
                Expect.equal (s (lr j "demo.j" id) "t") "Finished" (sprintf "%s: the last row is Finished, durable" id)
            (j :> IDisposable).Dispose()
            // restart: every call is answered from its record, no effect runs again
            let runs = w.RunCount
            use j2 = env.OpenWith(fun o -> { o with LockWaitMs = 20000 })
            for id in ids do Expect.equal (code (call j2 act (json id))) "Success" (sprintf "%s after the restart" id)
            Expect.equal w.RunCount runs (sprintf "round %d: nothing ran again after the restart" round)
        Expect.equal w.RunCount (rounds * calls) "every call ran exactly once")
      tc "after a failed fsync the segment is never written again: calls are refused until a new segment can be made" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        let io = FlakyIo(DefaultIo())
        use j = env.OpenWith(fun o -> { o with Io = io })
        let first = j.OwnSegment
        // the Started fsync fails, and so does the fsync of the replacement segment
        io.FailSync <- (fun t -> t = "Started" || t = "Segment")
        Expect.equal (code (call j act A)) "JournalWriteFailed" "the first call"
        let size = FileInfo(Path.Combine(env.Dir, first)).Length
        Expect.equal (code (call j act """{"n":"z","callId":"c2"}""")) "JournalWriteFailed" "refused while no segment can be made"
        Expect.equal w.RunCount 0 "nothing ran"
        Expect.equal (FileInfo(Path.Combine(env.Dir, first)).Length) size "nothing more was written to the failed segment"
        io.FailSync <- (fun _ -> false)
        Expect.equal (code (call j act A)) "Success" "a new segment works again"
        Expect.notEqual j.OwnSegment first "it is a new one")
      tc "a failed commit fsync of a compaction leaves no new segment: a finished call does not run again after a restart" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        let io = FlakyIo(DefaultIo())
        let k1 = """{"n":"a","callId":"k1"}"""
        let k2 = """{"n":"b","callId":"k2"}"""
        let segs () = Directory.GetFiles(env.Dir, "seg-*.jsonl")
        let tmps () = Directory.GetFiles(env.Dir, "tmp-*")
        let first =
            use j = env.OpenWith(fun o -> { o with Io = io })
            let first = j.OwnSegment
            Expect.equal (code (call j act k1)) "Success" "k1"
            // at the failing commit fsync, snapshot the new segment (path and bytes), as a crash could keep it
            let snap = ref None
            io.FailSync <- (fun t ->
                if t = "Adopted" then
                    let p =
                        Directory.GetFiles(env.Dir, "*.jsonl")
                        |> Array.filter (fun f -> Path.GetFileName f <> first)
                        |> Array.sortBy Path.GetFileName |> Array.last
                    // the journal holds a lock on the file that .NET readers honour; a child `cat` does not
                    let copy = p + ".snap"
                    use pr = Diagnostics.Process.Start(Diagnostics.ProcessStartInfo("/bin/sh", [ "-c"; "cat \"$1\" > \"$2\""; "sh"; p; copy ]))
                    pr.WaitForExit()
                    snap.Value <- Some (p, File.ReadAllBytes copy)
                    File.Delete copy
                t = "Adopted")
            Expect.throws (fun () -> j.Compact()) "the commit fsync fails"
            io.FailSync <- (fun _ -> false)
            Expect.isSome snap.Value "the new segment was seen at the commit fsync"
            Expect.equal (segs ()).Length 1 "no new segment survives"
            Expect.equal (tmps ()).Length 0 "no temporary segment survives"
            Expect.equal (code (call j act k2)) "Success" "k2"
            dying j
            // crash replay: the unlink of the failed new segment was lost, so the file is back under the name it had
            File.WriteAllBytes(fst snap.Value.Value, snd snap.Value.Value)
            first
        // a temporary segment that a crash left behind is ignored and removed
        File.WriteAllText(Path.Combine(env.Dir, "tmp-01ARZ3NDEKTSV4RRFFQ69G5FAW.jsonl"), "{\"v\":1,\"t\":\"Adopted\",\"from\":\"" + first + "\"}\n")
        use j2 = env.Open()
        Expect.equal (tmps ()).Length 0 "stale temporary removed at start"
        Expect.equal (code (call j2 act k1)) "Success" "k1 again"
        Expect.equal (code (call j2 act k2)) "Success" "k2 again"
        Expect.equal w.RunCount 2 "neither ran again after the restart")
      tc "a torn last line of retention-log is ignored like a torn segment tail; the next start appends after it" (fun env ->
        (use j = env.Open() in ())
        let log = Path.Combine(env.Dir, "retention-log")
        File.AppendAllText(log, "{\"retentionDays\":3.0,\"si")
        use j2 = env.Open()
        Expect.isNotNull j2.FactsJson "starts"
        dying j2
        use j3 = env.OpenWith(fun o -> { o with RetentionDays = 9.0 })
        Expect.isNotNull j3.FactsJson "starts again after the line was closed and a new setting appended")
      tc "start-up refuses: segments without journal-id; a group-writable directory; a retention under a day" (fun env ->
        use j = env.Open()
        dying j
        File.Delete(Path.Combine(env.Dir, "journal-id"))
        let e1 = Expect.throws (fun () -> env.Open() |> ignore) "no journal-id"
        ignore e1
        // restore
        File.WriteAllText(Path.Combine(env.Dir, "journal-id"), "01ARZ3NDEKTSV4RRFFQ69G5FAV\n")
        File.SetUnixFileMode(env.Dir, UnixFileMode.UserRead ||| UnixFileMode.UserWrite ||| UnixFileMode.UserExecute ||| UnixFileMode.GroupWrite)
        Expect.throws (fun () -> env.Open() |> ignore) "group writable"
        File.SetUnixFileMode(env.Dir, UnixFileMode.UserRead ||| UnixFileMode.UserWrite ||| UnixFileMode.UserExecute)
        Expect.throws (fun () -> env.OpenWith(fun o -> { o with RetentionDays = 0.5; AllowShortRetention = false }) |> ignore) "short retention")
      tc "a key file that others can read is not used: calls fail closed" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        (use j = env.Open() in ())
        File.SetUnixFileMode(Path.Combine(env.Keys, "journal-keys.json"), UnixFileMode.UserRead ||| UnixFileMode.UserWrite ||| UnixFileMode.OtherRead)
        use j2 = env.Open()
        Expect.equal (code (call j2 act A)) "JournalWriteFailed" "no usable key"
        Expect.equal w.RunCount 0 "")
      tc "the key file is created 0600 in a 0700 directory" (fun env ->
        (use j = env.Open() in ())
        let f = Path.Combine(env.Keys, "journal-keys.json")
        Expect.equal (File.GetUnixFileMode f) (UnixFileMode.UserRead ||| UnixFileMode.UserWrite) "file mode"
        Expect.equal (File.GetUnixFileMode env.Keys) (UnixFileMode.UserRead ||| UnixFileMode.UserWrite ||| UnixFileMode.UserExecute) "directory mode")
      tc "a segment is only appended to by its process and each line has a valid CRC" (fun env ->
        let w = w0 ()
        let act = mkAction w "demo.j" false false 1 true
        use j = env.Open()
        call j act A |> ignore
        for f in Directory.GetFiles(env.Dir, "seg-*.jsonl") do
            let text = Posix.readFrom f 0L
            let lines = (Array.filter ((=) 10uy) text).Length
            Expect.equal (allRows env |> List.filter (fun (n, _) -> n = Path.GetFileName f)).Length lines "every line decodes")
      tc "an unreadable (non-journal) catalog copy is written for the command line tool" (fun env ->
        use j = env.OpenWith(fun o -> { o with CatalogJson = "{\"x\":1}" })
        Expect.equal (File.ReadAllText(Path.Combine(env.Dir, "catalog.json"))) "{\"x\":1}" "copy") ]

let journalTests =
    testList "journal" [ testList "state table" (tableTests @ [ tableCoverage ]); testList "state x event matrix" matrixTests; testList "behaviour" behaviourTests ]
