/// Shared execution path: argument validation, defaults, callId idempotency, error mapping.
/// Both the MCP adapter and the golden tests go through `invoke` (the latter via a real MCP client).
module Truestep.Flow.Actions.Runtime

open System
open System.Collections.Generic
open System.Text.Json
open System.Text.Json.Nodes
open Truestep.Flow.Actions.Schema
open Truestep.Flow.Actions.Dsl
open Truestep.Flow.Actions.Store

type Outcome =
    | Success of JsonObject
    | Failure of ActionError

/// Name of the extra argument of actions that are not idempotent in some mode.
[<Literal>]
let CallIdArg = "callId"

/// Name of the `_meta` key that carries `{code, message}` of a failed call (structuredContent is omitted on error).
[<Literal>]
let ErrorMetaKey = "truestep/error"

/// Error codes every action can return in addition to its own union cases, with their timing.
let frameworkErrors =
    [ "InvalidArgument", BeforeEffect
      "IdempotencyKeyReused", BeforeEffect
      "PreconditionChanged", BeforeEffect // the world no longer matched what Pre decided; nothing was done
      "InFlight", BeforeEffect
      "OutcomeUnknown", BeforeEffect // returned on a retry; the unknown effect happened on an earlier call
      "Cancelled", BeforeEffect
      "InternalError", MaybeAfterEffect
      "AppliedNoResult", BeforeEffect // a person resolved the call as applied but no result is recorded or rebuildable
      "JournalWriteFailed", BeforeEffect ] // the journal could not make Started durable; nothing was started

/// flow spec: `run` succeeded but the independent observation says otherwise. The effect may have happened.
/// Only verifiable actions can return it. A read-only action has no effect that could have happened, so for it the
/// failure is BeforeEffect (retrying is safe).
let verificationFailedFor (act: Action) = "VerificationFailed", (if act.Safety.Effect = ReadOnly then BeforeEffect else MaybeAfterEffect)

/// Name of the Pre key with a per-call "the original state proves not applied" flag. The runtime ANDs it with what the
/// action declares (`originalProvesNotApplied`): an action whose evidence is weak for THIS call (e.g. a file identity
/// that cannot be trusted on this file system) records false, and a reconcile that sees Original becomes OutcomeUnknown.
/// Absent = true (the declaration alone decides).
[<Literal>]
let PreProvesKey = "originalProvesNotApplied"

/// Name of the result field that carries `{status, evidence | reason + reasonCode}`.
[<Literal>]
let VerificationKey = "verification"

/// Raised by the `started` callback when the store could not make Started durable (nothing was started).
exception private StartFailed of string

let private failWith code timing msg evidence = Failure { Code = code; Message = msg; Timing = timing; Evidence = evidence; Meta = null }
let private fail code timing msg = failWith code timing msg null
let private invalid msg = fail "InvalidArgument" BeforeEffect msg

/// Validate raw arguments; apply defaults. Returns the argument map and the callId (if the action takes one).
let validate (act: Action) (raw: IDictionary<string, JsonElement>) : Result<Dictionary<string, JsonNode> * string option, string> =
    let raw = if isNull raw then Dictionary() :> IDictionary<_, _> else raw
    let takesCallId = requiresCallId act
    let known = set (act.Args |> List.map (fun a -> a.Name))
    match raw.Keys |> Seq.tryFind (fun k -> not (known.Contains k) && not (takesCallId && k = CallIdArg)) with
    | Some k when k = CallIdArg -> Error "unknown argument 'callId' (every mode of this action is idempotent, so it takes no callId)"
    | Some k -> Error(sprintf "unknown argument '%s'" k)
    | None ->
        let callId =
            if not takesCallId then Ok None
            else
                match raw.TryGetValue CallIdArg with
                | true, v when v.ValueKind = JsonValueKind.String && v.GetString().Length > 200 -> Error "callId: at most 200 characters"
                | true, v when v.ValueKind = JsonValueKind.String && v.GetString() <> "" && v.GetString() |> Seq.forall (fun c -> c >= '\u0021' && c <= '\u007e') -> Ok(Some(v.GetString()))
                | true, v when v.ValueKind = JsonValueKind.String && v.GetString() <> "" -> Error "callId: only printable ASCII without spaces (0x21 to 0x7E) is allowed"
                | true, v when v.ValueKind = JsonValueKind.String -> Error "callId: expected a non-empty string"
                | true, v -> Error(sprintf "callId: expected a string, got %A" v.ValueKind)
                | _ -> Error "callId: required argument is missing (this action is not idempotent in some mode)"
        match callId with
        | Error e -> Error e
        | Ok callId ->
            let result = Dictionary<string, JsonNode>()
            let errors =
                act.Args
                |> List.choose (fun a ->
                    match raw.TryGetValue a.Name, a.Default with
                    | (true, v), _ ->
                        let node = JsonNode.Parse(v.GetRawText())
                        match check a.Name a.Ty node with
                        | None -> result[a.Name] <- node; None
                        | err -> err
                    | _, Some d -> result[a.Name] <- (if isNull d then null else d.DeepClone()); None
                    | _, None -> Some(sprintf "%s: required argument is missing" a.Name))
            match errors with
            | [] -> Ok(result, callId)
            | e :: _ -> Error e

/// Who owns an in-flight journal entry: process id + the RAW start time of that process (a reused pid has another one).
/// Raw and stable: Linux `/proc/<pid>/stat` field 22 (clock ticks since boot), Windows `GetProcessTimes` creation
/// FILETIME. NOT `Process.StartTime`: on Linux .NET derives it from a boot time computed per process, so it drifts by
/// ~300 us between processes (measured) and a live owner would look dead to every other process.
/// The owner also carries a host scope (`Scope`: machine + pid namespace, and boot identity), because a pid means
/// nothing on another host or in another PID namespace (a journal on a shared volume): a different host or namespace
/// is "alive" (indeterminate, never reconciled); so is another boot (a boot id is no evidence of death: ids are not
/// guaranteed unique or stable, so reboot liveness is left to the OS lock or lease of the real journal).
/// No scope recorded, or owner text that does not parse: also alive.
/// Fail-closed: dead only in the same scope (same host and boot), for "no such pid" (confirmed, see `startTimeOf`) or a
/// definite start-time mismatch.
/// PROBE: pid + start time is only a fallback. A real journal should hold an OS lock or lease whose release proves the
/// owner is dead (ADR on the journal), because a lock cannot be misread the way a process table can.
module Owner =
    type StartTime =
        | NoSuchProcess
        /// Raw start time, or "na" on a platform without a stable raw value.
        | Started of string
        /// Could not look (access denied, unreadable): the process may well be alive.
        | Indeterminate

    /// Where a pid is meaningful. `Host` = machine name (+ PID namespace inode on Linux); `Boot` = boot identity
    /// (Linux `boot_id`, Windows NtQuerySystemInformation BootTime). An empty field means "unknown".
    type Scope = { Host: string; Boot: string }

    type ScopeVerdict =
        /// Another host, PID namespace or boot, or an unknown part: the pid says nothing, treat as alive.
        | OtherHost
        /// Same host and boot: the pid + start-time check decides.
        | SameBoot

    /// Pure. Unknown on either side, or another boot, is OtherHost (fail-closed).
    let compareScope (recorded: Scope) (current: Scope) : ScopeVerdict =
        if recorded.Host = "" || current.Host = "" || recorded.Host <> current.Host then OtherHost
        elif recorded.Boot = "" || current.Boot = "" then OtherHost
        elif recorded.Boot <> current.Boot then OtherHost
        else SameBoot

    /// Owner text: `pid@start` or `pid@start|host|boot`. Pure. A legacy text without scope has Scope = None.
    let formatOwner (pid: int) (start: string) (scope: Scope option) =
        match scope with
        | Some sc -> sprintf "%d@%s|%s|%s" pid start sc.Host sc.Boot
        | None -> sprintf "%d@%s" pid start

    let parseOwner (owner: string) : (int * string * Scope option) option =
        let head, scope =
            match owner.Split('|') with
            | [| h; host; boot |] -> h, Some { Host = host; Boot = boot }
            | [| h |] -> h, None
            | _ -> "", None
        match head.IndexOf '@' with
        | i when i > 0 ->
            match Int32.TryParse(head.Substring(0, i)) with
            | true, pid -> Some(pid, head.Substring(i + 1), scope)
            | _ -> None
        | _ -> None

    /// Parse the text of `/proc/<pid>/stat`: (state, starttime). Field 2 is "(comm)" and may contain spaces and
    /// parentheses, so everything is read after the LAST ')'. Field 3 is the state, field 22 the start time.
    let parseProcStat (text: string) : (char * string) option =
        let close = text.LastIndexOf ')'
        if close < 0 then None
        else
            let rest = text.Substring(close + 1).Split([| ' '; '\n' |], StringSplitOptions.RemoveEmptyEntries)
            // rest[0] = field 3 (state) ... rest[19] = field 22 (starttime)
            if rest.Length > 19 && rest[0].Length = 1 && rest[19] |> Seq.forall Char.IsDigit then Some(rest[0][0], rest[19]) else None

    module private Win =
        open System.Runtime.InteropServices
        [<DllImport("kernel32.dll", SetLastError = true)>]
        extern nativeint OpenProcess(uint32 access, bool inheritHandle, uint32 pid)
        [<DllImport("kernel32.dll", SetLastError = true)>]
        extern bool GetProcessTimes(nativeint h, int64& creation, int64& exit, int64& kernel, int64& user)
        [<DllImport("kernel32.dll")>]
        extern bool CloseHandle(nativeint h)
        [<DllImport("kernel32.dll", SetLastError = true)>]
        extern bool GetExitCodeProcess(nativeint h, uint32& code)
        [<DllImport("ntdll.dll")>]
        extern int NtQuerySystemInformation(int infoClass, byte[] buf, uint32 len, uint32& retLen)
        /// SystemTimeOfDayInformation = 3; SYSTEM_TIMEOFDAY_INFORMATION starts with BootTime (int64, 100 ns, raw and
        /// stable, unlike "now - uptime"). COMPILE-ONLY on this host.
        let bootTime () : string =
            let buf = Array.zeroCreate<byte> 48
            let mutable ret = 0u
            if NtQuerySystemInformation(3, buf, uint32 buf.Length, &ret) = 0 then string (BitConverter.ToInt64(buf, 0)) else ""
        /// PROCESS_QUERY_LIMITED_INFORMATION. ERROR_INVALID_PARAMETER (87) = no such pid; access denied etc. = Indeterminate.
        /// A process that has exited still opens (and has times) while anyone holds a handle to it, so an exit code other
        /// than STILL_ACTIVE (259) means NoSuchProcess; 259 stays alive (a process may exit with 259: fail-closed).
        /// COMPILE-ONLY on this (Linux) host: not executed here.
        let startTime (pid: int) : StartTime =
            let h = OpenProcess(0x1000u, false, uint32 pid)
            if h = 0n then (if Marshal.GetLastWin32Error() = 87 then NoSuchProcess else Indeterminate)
            else
                try
                    let mutable c, e, k, u = 0L, 0L, 0L, 0L
                    let mutable code = 0u
                    if GetExitCodeProcess(h, &code) && code <> 259u then NoSuchProcess
                    elif GetProcessTimes(h, &c, &e, &k, &u) then Started(string c)
                    else Indeterminate
                finally CloseHandle h |> ignore

    module private Posix =
        [<System.Runtime.InteropServices.DllImport("libc", SetLastError = true)>]
        extern int kill(int pid, int signal)

    /// A missing /proc entry is NOT proof of death: with `hidepid=2` another user's live process is invisible there.
    /// kill(pid, 0) confirms: ESRCH (3) = no such process = dead; EPERM (1) = it exists = alive (Indeterminate);
    /// success or anything else = Indeterminate (fail-closed).
    let private confirmAbsentLinux (pid: int) : StartTime =
        if Posix.kill (pid, 0) = 0 then Indeterminate
        elif System.Runtime.InteropServices.Marshal.GetLastWin32Error() = 3 then NoSuchProcess
        else Indeterminate

    /// A zombie thread-group leader can still have running threads (the leader called pthread_exit): dead only when
    /// /proc/<pid>/task has at most one entry.
    let private onlyLeaderLeft (pid: int) =
        try (IO.Directory.GetDirectories(sprintf "/proc/%d/task" pid)).Length <= 1 with _ -> false

    let startTimeOf (pid: int) : StartTime =
        try
            if OperatingSystem.IsLinux() then
                let path = sprintf "/proc/%d/stat" pid
                if not (IO.File.Exists path) then confirmAbsentLinux pid
                else
                    match (try Some(IO.File.ReadAllText path) with :? IO.FileNotFoundException | :? IO.DirectoryNotFoundException -> None) with
                    | None -> confirmAbsentLinux pid
                    | Some text ->
                        match parseProcStat text with
                        | Some(('Z' | 'X'), _) when onlyLeaderLeft pid -> NoSuchProcess // zombie / dead: it has stopped running
                        | Some(('Z' | 'X'), _) -> Indeterminate // zombie leader, threads still running
                        | Some(_, st) -> Started st
                        | None -> Indeterminate
            elif OperatingSystem.IsWindows() then Win.startTime pid
            else
                try (Diagnostics.Process.GetProcessById pid |> ignore; Started "na") with :? ArgumentException -> NoSuchProcess
        with _ -> Indeterminate

    /// Host scope of THIS process: Linux boot_id + PID namespace inode (a container sharing the journal volume has
    /// another one), Windows machine name + boot time. Unknown parts are "" (then OtherHost: fail-closed).
    let currentScope : Lazy<Scope> =
        lazy
            (try
                let machine = Environment.MachineName
                if OperatingSystem.IsLinux() then
                    let ns = (try (IO.FileInfo "/proc/self/ns/pid").LinkTarget with _ -> null)
                    let boot = (try (IO.File.ReadAllText "/proc/sys/kernel/random/boot_id").Trim() with _ -> "")
                    { Host = (if isNull ns then "" else machine + "/" + ns); Boot = boot }
                elif OperatingSystem.IsWindows() then { Host = machine; Boot = Win.bootTime () }
                else { Host = ""; Boot = "" }
             with _ -> { Host = ""; Boot = "" })

    /// The owner id of a process (None when the process does not exist or cannot be read).
    let ofPid (pid: int) : string option =
        match startTimeOf pid with
        | Started st -> Some(formatOwner pid st (Some currentScope.Value))
        | _ -> None

    let current () =
        let pid = Environment.ProcessId
        match ofPid pid with
        | Some o -> o
        | None -> formatOwner pid "na" (Some currentScope.Value)

    /// Same rule with the current scope and process lookup injectable (tests).
    let isAliveWith (current: Scope) (lookup: int -> StartTime) (owner: string) =
        match parseOwner owner with
        | None -> true // unparseable: indeterminate
        | Some(_, _, None) -> true // no scope recorded: indeterminate
        | Some(pid, recorded, Some sc) ->
            match compareScope sc current with
            | OtherHost -> true
            | SameBoot ->
                match lookup pid with
                | NoSuchProcess -> false
                | Started now -> recorded = "na" || now = "na" || now = recorded
                | Indeterminate -> true

    /// The owner is provably dead only in the same host and boot, and only if no process with that pid exists or it has
    /// another (raw) start time. Another host / PID namespace / boot, no scope, or unparseable text: alive.
    let isAlive (owner: string) = isAliveWith currentScope.Value startTimeOf owner

type private Entry =
    /// Started was recorded before the effect and no Finished has been recorded yet. `owner` is the process that runs it.
    /// `pre` is null until the Started record (with the pre-state) is written.
    | InFlight of fp: string * pre: JsonObject * owner: string
    | Done of fp: string * JsonObject
    /// Started without Finished that will never finish (the owner died, or an error tagged MaybeAfterEffect).
    /// Keeps the pre-state so a retry can reconcile, and WHY it is unknown: `runSucceeded` = `run` itself reported success
    /// (VerificationFailed). Then the effect happened as far as `run` knows, and seeing the original state later proves nothing.
    | Unknown of fp: string * reason: string * pre: JsonObject * runSucceeded: bool

/// In-memory callId store: for tests and for the parts of a server that run without a journal. Nothing survives the
/// process; `Journal.Journal` is the durable store.
/// The journal has an OWNER per in-flight entry (`Owner.current()`): only entries whose owner is provably dead
/// become Unknown (`Restart`). A second live process sharing the journal sees the first one's entry as InFlight and
/// never reconciles it.
/// The lock only protects the dictionary; it is never held while an action runs.
type IdempotencyStore(owner: string) =
    let entries = Dictionary<string, Entry>()
    let gate = obj ()
    // The fingerprint key of this store: random per process (a durable store uses a key that survives restarts).
    let fpKey = Security.Cryptography.RandomNumberGenerator.GetBytes 32
    let fpOf (canonical: string) = Convert.ToHexString(Security.Cryptography.HMACSHA256.HashData(fpKey, Text.Encoding.UTF8.GetBytes canonical))
    let fps = Dictionary<string, string>()
    new() = IdempotencyStore(Owner.current ())
    member _.Owner = owner
    /// What loading the journal does: Started without Finished becomes Unknown, but ONLY if its owner is provably dead.
    /// An entry of a live owner stays InFlight. Returns how many entries became Unknown.
    member _.Restart(isOwnerAlive: string -> bool) : int =
        lock gate (fun () ->
            let mutable n = 0
            for kv in Seq.toArray entries do
                match kv.Value with
                | InFlight(_, null, o) when not (isOwnerAlive o) -> entries.Remove kv.Key |> ignore
                | InFlight(fp, pre, o) when not (isOwnerAlive o) ->
                    entries[kv.Key] <- Unknown(fp, "the server stopped while the call was running", pre, false)
                    n <- n + 1
                | _ -> ()
            n)
    interface ICallStore with
        member _.Facts = null
        member _.ErrorFacts _ = null
        member _.Begin(meta, callId, canonical, canReconcile) =
            let key = meta.Tool + "\u0000" + callId
            let fp = fpOf canonical
            lock gate (fun () ->
                match entries.TryGetValue key with
                | true, InFlight(fp0, _, _) -> if fp0 = fp then Busy else Reused
                | true, Done(fp0, r) -> if fp0 = fp then Cached(r.DeepClone() :?> JsonObject) else Reused
                | true, Unknown(fp0, why, pre, succeeded) ->
                    if fp0 <> fp then Reused
                    elif canReconcile then
                        fps[key] <- fp
                        entries[key] <- InFlight(fp, pre, owner)
                        Reconcile(pre.DeepClone() :?> JsonObject, why, "OwnerDied", succeeded, true)
                    else OutcomeUnknownNow(why, "OwnerDied", "NotReconcilable", null)
                | _ -> fps[key] <- fp; entries[key] <- InFlight(fp, null, owner); Proceed)
        member _.Started(key, pre) =
            lock gate (fun () -> entries[key] <- InFlight(fps[key], pre.DeepClone() :?> JsonObject, owner))
            Ok()
        member _.Complete(key, result) = lock gate (fun () -> entries[key] <- Done(fps[key], result.DeepClone() :?> JsonObject))
        /// BeforeEffect failure: forget the key so the caller can run it again.
        member _.Abandon(key, _) = lock gate (fun () -> entries.Remove key |> ignore)
        /// NotSent: forget the key, then claim it again for the next attempt.
        member _.NotSent(key, _) = lock gate (fun () -> entries[key] <- InFlight(fps[key], null, owner))
        member _.MarkUnknown(key, _, code, _, runSucceeded, _, _) =
            lock gate (fun () ->
                let pre, why = match entries.TryGetValue key with | true, InFlight(_, p, _) when not (isNull p) -> p, code | true, Unknown(_, w, p, _) -> p, w | _ -> JsonObject(), code
                entries[key] <- Unknown(fps[key], (if isNull code then why else code), pre, runSucceeded))

/// The canonical text of the arguments: what the store fingerprints. The arguments are canonicalized by type first, but
/// only so far as the body cannot tell the forms apart (007 = 7, 1.0 = 1 for an int, Z = +00:00, fraction padding, key
/// order, whitespace); 1.5 and 1.50 (scale) and the same instant in different offsets stay different, because the body
/// receives them as different values. An omitted / null optional argument is null here (hence the null guard).
let canonicalArgs (act: Action) (args: Dictionary<string, JsonNode>) =
    let tys = act.Args |> List.map (fun a -> a.Name, a.Ty) |> Map.ofList
    let o = JsonObject()
    for kv in args do o[kv.Key] <- canonicalize tys[kv.Key] kv.Value
    Json.canonical o

// TODO(secret resolution): once a secret reference can be resolved to its value, no result, evidence or error message may
// contain the resolved value (references {id, version} are fine). Add the output check here (and a test that feeds a
// resolved value through run/verify/rebuild) when resolution is introduced. Today no resolved value exists in this layer.
let private verified (evidence: JsonObject) = Json.reply [ "status", Json.str "Verified"; "evidence", evidence :> JsonNode ]

/// Result of running `capturePre` / `guard` / `verify` with a time limit and a cancellation token.
type Guarded<'a> =
    | Got of 'a
    | TimedOut
    | WasCancelled
    | Threw of exn

/// Run `f` on a worker with a time limit. On timeout the token passed to `f` is cancelled (cooperative: a verifier that
/// ignores it keeps running in the background, but the call no longer waits for it).
let guarded (ct: Threading.CancellationToken) (timeoutMs: int) (f: Threading.CancellationToken -> 'a) : Guarded<'a> =
    use linked = Threading.CancellationTokenSource.CreateLinkedTokenSource ct
    let task = Threading.Tasks.Task.Run(fun () -> f linked.Token)
    try
        if task.Wait(timeoutMs, ct) then Got task.Result
        else linked.Cancel(); TimedOut
    with
    | :? OperationCanceledException -> linked.Cancel(); WasCancelled
    | :? AggregateException as ae ->
        match ae.GetBaseException() with
        | :? OperationCanceledException -> if ct.IsCancellationRequested then WasCancelled else TimedOut
        | e -> Threw e

let private describeGuarded what = function
    | TimedOut -> sprintf "%s timed out" what
    | WasCancelled -> sprintf "%s was cancelled" what
    | Threw e -> sprintf "%s failed: %s: %s" what (e.GetType().Name) e.Message
    | Got _ -> what

/// Settle delay, then one observation with time limit. A verifier that throws, times out or is cancelled is Unobservable.
let private observe (act: Action) (v: Verifier) (args: Dictionary<string, JsonNode>) (pre: JsonObject) (ct: Threading.CancellationToken) : Observation =
    if v.SettleMs > 0 && ct.WaitHandle.WaitOne v.SettleMs then Unobservable "cancelled while waiting for the observation to settle"
    else
        match guarded ct v.TimeoutMs (fun t -> v.Observe(Args(args, pre, t, act.Args))) with
        | Got o -> o
        | g -> Unobservable(describeGuarded "the verifier" g)

/// Look at the result of a successful `run` through the action's verifier and attach `verification` to it.
let private verifyResult (act: Action) (args: Dictionary<string, JsonNode>) (pre: JsonObject) (ct: Threading.CancellationToken) (o: JsonObject) : Outcome =
    match act.Verify with
    | Unverifiable reason ->
        o[VerificationKey] <- Json.reply [ "status", Json.str "Unverifiable"; "reasonCode", Json.str (unverifiableCodeName Declared); "reason", Json.str reason ]
        Success o
    | Verifiable v ->
        match observe act v args pre ct with
        | Intended ev -> o[VerificationKey] <- verified ev; Success o
        | Unobservable reason ->
            // The verifier could not look: that contradicts nothing, but nothing was confirmed either.
            o[VerificationKey] <- Json.reply [ "status", Json.str "Unverifiable"; "reasonCode", Json.str (unverifiableCodeName ObserverFailed); "reason", Json.str reason ]
            Success o
        | Original ev | Neither ev as obs ->
            let kind = match obs with Original _ -> "original" | _ -> "neither"
            ev["observed"] <- Json.str kind
            let (code, timing) = verificationFailedFor act
            failWith code timing
                (sprintf "%s: the call succeeded but the result could not be confirmed (observed: %s) %s" act.Id kind (ev.ToJsonString()))
                ev

/// safety check, pre-state capture, write-ahead (`started`), guard, run, verify.
let private execute (act: Action) (args: Dictionary<string, JsonNode>) (ct: Threading.CancellationToken) (started: JsonObject -> unit) (runBegan: bool ref) : Outcome =
    // The class of this call does not need the world, so it is checked (and a failure is BeforeEffect) before any I/O.
    let safety =
        try
            let actual = act.SafetyOf(Args(args, null, ct, act.Args))
            if Safety.atLeastAsStrict act.Safety actual then None
            else Some(fail "InternalError" BeforeEffect (sprintf "%s: definition error, the class of this call is looser than the declared worst case" act.Id))
        with ex -> Some(fail "InternalError" BeforeEffect (sprintf "%s: classifying the call failed: %s: %s" act.Id (ex.GetType().Name) ex.Message))
    match safety with
    | Some f -> f
    | None ->
    let timeout = match act.Verify with Verifiable v -> v.TimeoutMs | Unverifiable _ -> 30000
    let pre =
        match act.Verify with
        | Unverifiable _ -> Ok(JsonObject())
        | Verifiable v ->
            match guarded ct timeout (fun t -> v.Pre(Args(args, null, t, act.Args))) with
            | Got p when hasSecret p -> Error(fail "InternalError" BeforeEffect (sprintf "%s: capturePre returned a Secret reference; Pre is persisted and must never hold secrets" act.Id))
            | Got p -> Ok p
            | WasCancelled -> Error(fail "Cancelled" BeforeEffect "the call was cancelled while the pre-state was captured")
            | g -> Error(fail "InternalError" BeforeEffect (sprintf "%s: %s" act.Id (describeGuarded "capturing the pre-state" g)))
    match pre with
    | Error f -> f
    | Ok pre ->
        if ct.IsCancellationRequested then fail "Cancelled" BeforeEffect "the call was cancelled before it started"
        else
        let startFailure = try started pre; None with StartFailed m -> Some m
        match startFailure with
        | Some m -> fail "JournalWriteFailed" BeforeEffect (sprintf "%s: %s" act.Id m)
        | None ->
        let a = Args(args, pre, ct, act.Args)
        let guardResult =
            match act.Verify with
            | Unverifiable _ -> Ok None
            | Verifiable v ->
                match guarded ct timeout (fun t -> v.Guard(Args(args, pre, t, act.Args))) with
                | Got r -> Ok r
                | WasCancelled -> Error(fail "Cancelled" BeforeEffect "the call was cancelled before the effect")
                | g -> Error(fail "InternalError" BeforeEffect (sprintf "%s: %s" act.Id (describeGuarded "checking the pre-state" g)))
        match guardResult with
        | Error f -> f
        | Ok(Some changed) ->
            fail "PreconditionChanged" BeforeEffect (sprintf "%s: the world no longer matches what was decided before the effect (%s); nothing was done" act.Id changed)
        | Ok None ->
            try
                runBegan.Value <- true
                match act.Run a with
                | Ok o -> verifyResult act args pre ct o
                | Error e -> Failure e
            with
            // A DslError inside `run` (a wrong handle, or any helper raising it) may come after the effect started, and which
            // `a.Get` call sites run depends on the data. Fail closed: MaybeAfterEffect (OutcomeUnknown; a verifier with
            // rebuild can still reconcile). The "definition error" text stays so it is easy to recognise. A DslError in
            // SafetyOf / capturePre / guard really is before the effect and stays BeforeEffect.
            | DslError m -> fail "InternalError" MaybeAfterEffect (sprintf "%s: %s" act.Id m)
            | ex -> fail "InternalError" MaybeAfterEffect (sprintf "%s: %s" (ex.GetType().Name) ex.Message)

let private isVerified (o: JsonObject) = match o[VerificationKey] with :? JsonObject as v -> (match v["status"] with null -> false | s -> s.GetValue<string>() = "Verified") | _ -> false

/// What the store needs to know about one call.
let callMeta (act: Action) (args: Dictionary<string, JsonNode>) (ct: System.Threading.CancellationToken) : CallMeta =
    { Tool = act.Id
      Spawns = defaultArg act.Spawns false
      PreVersion = act.PreVersion
      DurableEffect = act.DurableEffect
      CheckOutput = fun o -> (let c = o.DeepClone().AsObject() in c.Remove VerificationKey |> ignore; (Schema.check "result" act.Returns c).IsNone)
      Rebuild = (match act.Verify with Verifiable v -> v.Rebuild |> Option.map (fun rb -> fun pre -> rb (Args(args, pre, ct, act.Args))) | Unverifiable _ -> None) }

let invoke (store: ICallStore) (act: Action) (raw: IDictionary<string, JsonElement>) (ct: System.Threading.CancellationToken) : Outcome =
    match validate act raw with
    | Error msg -> invalid msg
    | Ok(args, callId) ->
        let cancelled () = fail "Cancelled" BeforeEffect "the call was cancelled before it started"
        match callId with
        | None -> if ct.IsCancellationRequested then cancelled () else execute act args ct ignore (ref false)
        | Some id ->
            let key = act.Id + "\u0000" + id
            let canonical = canonicalArgs act args
            let canReconcile = match act.Verify with Verifiable v -> v.Rebuild.IsSome | Unverifiable _ -> false
            let spawns = defaultArg act.Spawns false
            let meta = callMeta act args ct
            let unknownFailure (why: string) (detail: string) (cause: string) (reason: string) (ev: JsonObject) =
                let meta = JsonObject()
                meta["callId"] <- Json.str id
                meta["tool"] <- Json.str act.Id
                let facts = store.ErrorFacts key
                let ev = if isNull ev then JsonObject() else ev
                if not (isNull facts) then
                    for kv in facts do
                        if kv.Key = "code" then (if cause = "MaybeAfterEffect" && isNull ev["code"] then ev["code"] <- kv.Value.DeepClone())
                        else meta[kv.Key] <- kv.Value.DeepClone()
                if not (isNull cause) then meta["cause"] <- Json.str cause
                if not (isNull reason) then meta["reason"] <- Json.str reason
                Failure { Code = "OutcomeUnknown"; Message = sprintf "callId '%s': an earlier call may or may not have taken effect (%s)%s; it is not run again" id why detail
                          Timing = BeforeEffect; Evidence = ev; Meta = meta }
            // The end of a call that ran (or tried to): record it, then answer.
            let settle (runBegan: bool) (o: Outcome) : Outcome =
                let unproven (e: ActionError) =
                    // The tool may have started processes that outlive `run` and no per-call proof that they stopped can be made
                    // yet (TODO: a per-call lock file on Linux, a nested Job Object on Windows). Without it the key never leaves
                    // flight as "nothing happened": it becomes Unknown and is never run again by a machine decision.
                    let ev = Json.reply [ "code", Json.str "ExecutorsNotStopped"; "after", Json.str e.Code ]
                    store.MarkUnknown(key, "MaybeAfterEffect", "ExecutorsNotStopped", null, (e.Code = fst (verificationFailedFor act)), ev, true)
                    Failure { Code = "InternalError"; Message = sprintf "%s: the call may have started processes whose end cannot be proven; it is recorded as unknown (%s)" act.Id e.Message; Timing = MaybeAfterEffect; Evidence = ev; Meta = null }
                match o with
                | Success r when not spawns || isVerified r -> store.Complete(key, r); o
                | Success r ->
                    unproven { Code = "Unverified"; Message = "the effect was not confirmed by observation"; Timing = MaybeAfterEffect; Evidence = null; Meta = null }
                | Failure e when e.Timing = BeforeEffect && not (spawns && runBegan) -> store.Abandon(key, e.Code); o
                | Failure e when spawns && runBegan -> unproven e
                | Failure e ->
                    store.MarkUnknown(key, (if e.Code = fst (verificationFailedFor act) then "VerificationFailed" else "MaybeAfterEffect"), e.Code, null, (e.Code = fst (verificationFailedFor act)), null, false)
                    o
            let proceed () =
                if ct.IsCancellationRequested then store.Abandon(key, "Cancelled"); cancelled ()
                else
                    let runBegan = ref false
                    let started (pre: JsonObject) = match store.Started(key, pre) with Ok() -> () | Error m -> raise (StartFailed m)
                    match execute act args ct started runBegan with
                    | Failure e as f when e.Code = "JournalWriteFailed" && e.Timing = BeforeEffect -> f
                    | outcome -> settle runBegan.Value outcome
            match store.Begin(meta, id, canonical, canReconcile) with
            | Cached r -> Success r
            | Reused -> fail "IdempotencyKeyReused" BeforeEffect (sprintf "callId '%s' was already used with different arguments" id)
            | Busy -> fail "InFlight" BeforeEffect (sprintf "callId '%s' is still running; retry later" id)
            | JournalFailed m -> fail "JournalWriteFailed" BeforeEffect (sprintf "callId '%s': the journal is not usable: %s" id m)
            | AppliedNoResult -> fail "AppliedNoResult" BeforeEffect (sprintf "callId '%s' was resolved as applied but no result is recorded or can be rebuilt; resolve it again with a result" id)
            | OutcomeUnknownNow(why, cause, reason, ev) -> unknownFailure why "" cause reason ev
            | Reconcile(pre, why, cause, runSucceeded, canNotSend) ->
                // flow spec: ask the verifier what the world looks like now.
                let v = match act.Verify with Verifiable v -> v | Unverifiable _ -> failwith "unreachable"
                let stillUnknown (ev: JsonObject) (detail: string) (reason: string) =
                    store.MarkUnknown(key, null, null, reason, runSucceeded, ev, false)
                    unknownFailure why (sprintf "; %s" detail) cause reason ev
                match observe act v args pre ct with
                | Intended ev ->
                    // Done: the effect happened. Record it and return the result with the evidence.
                    try
                        let r = v.Rebuild.Value(Args(args, pre, ct, act.Args))
                        ev["reconciled"] <- Json.bool true
                        ev["reconciledFrom"] <- Json.str why
                        r[VerificationKey] <- verified ev
                        store.Complete(key, r)
                        Success r
                    with ex ->
                        // Never leave the key InFlight (every retry would be told "InFlight" until a restart).
                        store.MarkUnknown(key, null, null, "RebuildFailed", runSucceeded, null, false)
                        unknownFailure why (sprintf "; rebuilding the result of an effect that was observed failed: %s: %s" (ex.GetType().Name) ex.Message) cause "RebuildFailed" null
                | Original ev ->
                    let provesThisCall = match pre[PreProvesKey] with null -> true | n -> n.GetValue<bool>()
                    // A tool that may leave processes behind proves nothing by the original state (no per-call proof yet).
                    if v.OriginalProvesNotApplied && provesThisCall && not runSucceeded && canNotSend && not spawns then
                        // NotSent: this verifier declares that the original state proves the effect did not happen,
                        // and `run` never reported success. Running again cannot double it.
                        ev["observed"] <- Json.str "original"
                        store.NotSent(key, ev)
                        proceed ()
                    else
                        ev["observed"] <- Json.str "original"
                        stillUnknown ev
                            (if runSucceeded then "the original state was observed but the earlier run had reported success, so this does not prove the effect did not happen"
                             elif not canNotSend then "the original state was observed but the call was released by a person or its executors were never proven stopped, so this does not prove the effect did not happen"
                             elif spawns && v.OriginalProvesNotApplied then "the original state was observed but the tool may have left processes running, so this does not prove the effect did not happen"
                             elif not provesThisCall then "the original state was observed but the evidence for it is weak for this call (see the pre-state), so this does not prove the effect did not happen"
                             else "the original state was observed but this action does not declare that this proves the effect did not happen")
                            "OriginalNotProof"
                | Neither ev ->
                    ev["observed"] <- Json.str "neither"
                    stillUnknown ev (sprintf "the state now is neither the intended nor the original one %s" (ev.ToJsonString())) "Neither"
                | Unobservable reason ->
                    stillUnknown (Json.reply [ "observed", Json.str "unobservable"; "reason", Json.str reason ]) (sprintf "the state could not be observed (%s)" reason) "ObserverFailed"
            | Proceed -> proceed ()
