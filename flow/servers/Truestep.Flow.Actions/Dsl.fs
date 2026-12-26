/// The action DSL: one definition per action; schemas, annotations, catalog and MCP registration derive from it.
module Truestep.Flow.Actions.Dsl

open System
open System.Collections.Generic
open System.Text.Json.Nodes
open Microsoft.FSharp.Reflection
open Truestep.Flow.Actions.Schema

/// Axis 1: what the call does to the world. Ordered: ReadOnly < Additive < Destructive.
type Effect =
    /// Never changes anything.
    | ReadOnly
    /// Only adds (creates a file, sends a message); never loses existing data.
    | Additive
    /// May lose or overwrite existing data.
    | Destructive

/// Two independent axes that map onto MCP's readOnlyHint / destructiveHint / idempotentHint.
/// `Idempotent = true` means repeating the call with the same arguments has no further effect.
type Safety = { Effect: Effect; Idempotent: bool }

module Safety =
    let readOnly = { Effect = ReadOnly; Idempotent = true }
    let additive = { Effect = Additive; Idempotent = true }
    let additiveRepeating = { Effect = Additive; Idempotent = false }
    let destructive = { Effect = Destructive; Idempotent = true }
    let destructiveRepeating = { Effect = Destructive; Idempotent = false }
    /// The stricter of two classes (higher effect, non-idempotent wins). A binding may only move a class this way.
    let join (a: Safety) (b: Safety) = { Effect = max a.Effect b.Effect; Idempotent = a.Idempotent && b.Idempotent }
    /// `a` is at least as strict as `b`.
    let atLeastAsStrict (a: Safety) (b: Safety) = join a b = a

/// flow spec: where the failure happened relative to the effect.
type ErrorTiming =
    /// Nothing happened yet. Not cached; the caller may retry the same callId.
    | BeforeEffect
    /// The effect may have happened. Never re-run blindly: the callId becomes OutcomeUnknown.
    | MaybeAfterEffect

/// flow spec: the result of looking at the world through a path independent from `run`.
/// `Intended` = the requested state is there. `Original` = the state from before the call is still there
/// (the call did not take effect). `Neither` = something else (partial write, someone else changed it, cannot tell).
type Observation =
    | Intended of evidence: JsonObject
    | Original of evidence: JsonObject
    | Neither of evidence: JsonObject
    /// The verifier could not look (it threw, timed out or was cancelled). This is not "a wrong state was observed":
    /// after a successful `run` the result is reported as Unverifiable, and a reconcile stays Unknown.
    | Unobservable of reason: string

/// A definition mistake or a misuse of the typed accessors (never caused by a caller's input).
exception DslError of string

type ArgSpec =
    { Name: string
      Ty: Ty
      Description: string
      /// None = required. Some null = may be omitted (the value is then null / None); only allowed for `Nullable` types.
      Default: JsonNode option }

/// A typed argument handle. It is created ONCE (so the name appears in one place and a misspelled name is a compile
/// error), declared with `arg` in the action, and read with `a.Get handle`. The handle carries its type, so the schema,
/// the validation and the F# value all come from the same definition.
type Arg<'T> =
    { Name: string
      Description: string
      Codec: Codec<'T>
      /// None = required.
      Default: JsonNode option }
    member h.Spec : ArgSpec = { Name = h.Name; Ty = h.Codec.Ty; Description = h.Description; Default = h.Default }

module Arg =
    let required name description (codec: Codec<'T>) : Arg<'T> = { Name = name; Description = description; Codec = codec; Default = None }
    /// May be omitted; `a.Get` then returns the default.
    let withDefault name description (codec: Codec<'T>) (value: 'T) : Arg<'T> =
        { Name = name; Description = description; Codec = codec; Default = Some(codec.Encode value) }
    /// May be omitted or null; `a.Get` returns None then.
    let optional name description (codec: Codec<'T>) : Arg<'T option> =
        { Name = name; Description = description; Codec = Codec.nullable codec; Default = Some null }

    let str name desc = required name desc Codec.str
    let path name desc = required name desc Codec.path
    let int name desc = required name desc Codec.int
    let bool name desc = required name desc Codec.bool
    let decimal name desc = required name desc Codec.decimal
    let dateTime name desc = required name desc Codec.dateTime
    let secret name desc = required name desc Codec.secret
    let choice name desc cases = required name desc (Codec.choice cases)
    let enumOf<'T> name desc : Arg<'T> = required name desc Codec.enumOf<'T>
    let list name desc (codec: Codec<'T>) = required name desc (Codec.list codec)
    /// An object argument; `ty` must be a Record (the value is handed over as a JsonObject).
    let json name desc ty =
        match ty with
        | Record _ -> required name desc (Codec.json ty)
        | _ -> invalidArg "ty" (sprintf "Arg.json '%s': the type must be a Record" name)

    let strOr name desc v = withDefault name desc Codec.str v
    let intOr name desc v = withDefault name desc Codec.int v
    let boolOr name desc v = withDefault name desc Codec.bool v
    let choiceOr name desc cases v = withDefault name desc (Codec.choice cases) v
    let enumOr<'T> name desc (v: 'T) = withDefault name desc Codec.enumOf<'T> v

/// What every action ends with when it fails: a stable code (the union case name) and a message.
/// `Evidence` is null unless the failure carries an observation (VerificationFailed, OutcomeUnknown after a reconcile).
/// `Meta` holds the extra top-level fields of the error (OutcomeUnknown: callId, tool, startedAt, preSummary, cause, reason); null when none.
type ActionError = { Code: string; Message: string; Timing: ErrorTiming; Evidence: JsonObject; Meta: JsonObject }

/// Validated arguments handed to `run`/`verify`. Defaults are already applied and types/enums already checked.
/// `Pre` is what `capturePre` recorded before the effect (an empty object if the action captures nothing;
/// null only while `capturePre` (and the safety classifier) runs).
/// `declared` is the action's own argument list: `Get` compares the handle with it.
type Args(values: IDictionary<string, JsonNode>, pre: JsonObject, ct: System.Threading.CancellationToken, declared: ArgSpec list) =
    member _.Pre : JsonObject = pre
    /// Cancelled when the call is cancelled or when `capturePre` / `guard` / `verify` runs over its time limit.
    /// Long observations (hashing, network reads) must check it.
    member _.Ct : System.Threading.CancellationToken = ct
    /// The typed value of a declared argument: a.Get source, a.Get ifExists.
    /// The handle is compared with the DECLARATION (name, type, default), never with the value, so a mismatch fails the
    /// same way on every call. It raises DslError (message starts with "definition error") for an argument the action
    /// did not declare with `arg` and for a handle whose type or default differs from the declared one. Also a DslError
    /// for a Secret-typed argument while `capturePre` runs (Pre is persisted and must hold no secret).
    /// Contract for action bodies: read every argument with `a.Get` BEFORE the effect starts. A definition error in `run`
    /// is reported as MaybeAfterEffect (fail closed, see Runtime.execute): which call sites run depends on the data, so it
    /// cannot be shown to be before the effect. In SafetyOf / capturePre / guard it is BeforeEffect. Goldens find wrong handles.
    member _.Get(h: Arg<'T>) : 'T =
        match declared |> List.tryFind (fun s -> s.Name = h.Name) with
        | None -> raise (DslError(sprintf "definition error: argument '%s' is not declared by this action (add `arg` for it)" h.Name))
        | Some s ->
            let hs = h.Spec
            let dflt (x: ArgSpec) = x.Default |> Option.map (fun n -> if isNull n then "null" else n.ToJsonString())
            if s.Ty <> hs.Ty || dflt s <> dflt hs then
                raise (DslError(sprintf "definition error: argument '%s' is declared as %A (default %A) but read with a handle of type %A (default %A)" h.Name s.Ty (dflt s) hs.Ty (dflt hs)))
            match values.TryGetValue h.Name with
            | true, n ->
                if isNull pre && tyHasSecret h.Codec.Ty then
                    raise (DslError(sprintf "argument '%s' is a secret and cannot be read while capturePre runs (Pre is persisted)" h.Name))
                h.Codec.Decode n
            | _ -> raise (DslError(sprintf "definition error: argument '%s' has no value (the runtime fills every declared argument)" h.Name))

/// How to confirm an action (every action has exactly one of the two; see ActionBuilder.Run).
type Verifier =
    { /// One short sentence for the catalog: what is observed and how.
      How: string
      /// Runs BEFORE the effect and is recorded in the Started record: the state needed to tell "applied" from
      /// "not applied" later, and any choice that must survive a crash (e.g. the destination name picked).
      Pre: Args -> JsonObject
      /// Runs after Started is written and immediately before `run`: does the world still match what Pre decided on?
      /// Some reason = it does not; the call fails BeforeEffect with `PreconditionChanged`. Pre is the only place where
      /// decisions are made; `run` executes what Pre decided and re-derives nothing from the world.
      Guard: Args -> string option
      /// Looks at the world, independent from `run`'s return value. Uses `a.Pre`.
      Observe: Args -> Observation
      /// Does observing the ORIGINAL state prove the effect did not happen (so a reconcile may run it again)?
      /// Conditions: (a) the observation looks at the very target the effect touches, (b) effects are settled
      /// (no async queue, no eventual consistency, or `SettleMs` covers it), (c) the effect is atomic, and
      /// (d) `run` did not report success (the runtime remembers this; the action cannot declare it).
      /// (a)-(c) are declared here. The pre-state may also withdraw the proof for ONE call (key "originalProvesNotApplied" =
      /// false, e.g. a weak file identity); the runtime ANDs both. Default false: then Original means OutcomeUnknown
      /// on a reconcile.
      OriginalProvesNotApplied: bool
      /// Wait this long before every observation (eventual consistency). 0 = observe at once.
      SettleMs: int
      /// Time limit of `capturePre`, `guard` and `Observe` (each).
      TimeoutMs: int
      /// The result the call would have returned, derived from Args + Pre only. Needed for reconcile
      /// (a retry that finds the intended state returns it). Required unless the action is ReadOnly.
      Rebuild: (Args -> JsonObject) option }

/// Why a successful result says `Unverifiable` (the `reasonCode` of the result; the catalog lists them all).
type UnverifiableCode =
    /// The action cannot be confirmed from this machine (declared with `unverifiable`).
    | Declared
    /// The action is verifiable but the observation failed this time (threw, timed out, was cancelled).
    | ObserverFailed
    /// A UI procedure whose Expect is not validated (UI runtimes only).
    | NoValidatedExpect
    /// A retry returned a recorded result whose effect was not durable and the machine has restarted since.
    | EffectNotDurable
    /// A person said the effect happened (call journal resolution); nothing was observed.
    | HumanAttested

/// (code, what it means), in a fixed order. The catalog and the result schema both come from here.
let unverifiableCodes : (UnverifiableCode * string) list =
    [ Declared, "the action cannot be confirmed from here"
      ObserverFailed, "the action is verifiable but the observation failed this time"
      NoValidatedExpect, "a UI procedure without a validated Expect"
      EffectNotDurable, "a recorded result of an effect that was not durable; the machine restarted since, so the effect may be gone"
      HumanAttested, "a person attested that the effect happened; nothing was observed" ]

let unverifiableCodeName (c: UnverifiableCode) = (fst (FSharpValue.GetUnionFields(c, typeof<UnverifiableCode>))).Name

type VerifySpec =
    | Verifiable of Verifier
    /// Cannot be confirmed from this machine; says why. The result carries status "Unverifiable" and the reason.
    | Unverifiable of reason: string

/// A finished action definition (error type erased so actions of one server fit in one list).
type Action =
    { Id: string
      Description: string
      Args: ArgSpec list
      Returns: Ty
      /// Worst case over all argument values; this is what the catalog and the MCP hints state.
      Safety: Safety
      /// The class of one concrete call (always at most `Safety`).
      SafetyOf: Args -> Safety
      /// Talks to systems outside this machine (http, mail, sql). Becomes openWorldHint.
      OpenWorld: bool
      /// (code, timing) for every error case of the action.
      ErrorCodes: (string * ErrorTiming) list
      Verify: VerifySpec
      /// Can the effect start child processes that outlive `run`? Must be declared (`spawns true|false`) by every action that
      /// takes a callId; None only for idempotent actions (they never use the journal), which count as false.
      Spawns: bool option
      /// Version of what `capturePre` / `verify` / the result shape mean. Bump it when they change: a journal row written
      /// under another version is not reconciled blindly.
      PreVersion: int
      /// The effect is on durable local storage once `run` returned (false for UI / queued effects).
      DurableEffect: bool
      Run: Args -> Result<JsonObject, ActionError> }

/// flow spec: callId is required exactly when some mode of the action is not idempotent.
let requiresCallId (a: Action) = not a.Safety.Idempotent

type Draft<'e> =
    { Args: ArgSpec list
      Returns: Ty option
      Safety: (Safety * (Args -> Safety)) option
      OpenWorld: bool
      Describe: ('e -> string) option
      Timing: ('e -> ErrorTiming) option
      Impl: (Args -> Result<JsonObject, 'e>) option
      VerifyHow: (string * (Args -> Observation)) option
      GuardF: (Args -> string option) option
      OriginalProves: bool
      Settle: int
      Timeout: int
      CapturePre: (Args -> JsonObject) option
      RebuildF: (Args -> JsonObject) option
      NotVerifiable: string option
      SpawnsF: bool option
      PreVersionF: int
      DurableF: bool }

let private errorCase (e: 'e) = (fst (FSharpValue.GetUnionFields(e, typeof<'e>))).Name

type ActionBuilder<'e>(id: string, description: string) =
    member _.Yield(_) : Draft<'e> =
        { Args = []; Returns = None; Safety = None; OpenWorld = false; Describe = None; Timing = None; Impl = None
          VerifyHow = None; GuardF = None; OriginalProves = false; Settle = 0; Timeout = 30000; CapturePre = None; RebuildF = None; NotVerifiable = None
          SpawnsF = None; PreVersionF = 1; DurableF = true }

    /// Declares an argument by its typed handle (`Arg.path "source" "..."`, `Arg.enumOr<IfExists> ...`). The handle decides
    /// type, default and whether it is required; bodies read it with `a.Get handle`.
    [<CustomOperation("arg")>]
    member _.Arg(d: Draft<'e>, h: Arg<'t>) = { d with Args = d.Args @ [ h.Spec ] }

    [<CustomOperation("returns")>]
    member _.Returns(d: Draft<'e>, ty) = { d with Returns = Some ty }

    /// One safety class for every call of the action.
    [<CustomOperation("safety")>]
    member _.Safety(d: Draft<'e>, s: Safety) = { d with Safety = Some(s, (fun _ -> s)) }

    /// The class depends on the arguments: `worst` is what the catalog states, `f` the class of one call.
    [<CustomOperation("safetyBy")>]
    member _.SafetyBy(d: Draft<'e>, worst: Safety, f: Args -> Safety) = { d with Safety = Some(worst, f) }

    /// The action talks to systems outside this machine.
    [<CustomOperation("openWorld")>]
    member _.OpenWorld(d: Draft<'e>, v: bool) = { d with OpenWorld = v }

    /// Message text and timing for each error case. The error CODE is always the union case name.
    [<CustomOperation("errors")>]
    member _.Errors(d: Draft<'e>, describe: 'e -> string, timing: 'e -> ErrorTiming) =
        { d with Describe = Some describe; Timing = Some timing }

    /// Confirm the effect through a path independent from `run`: `how` is the catalog text,
    /// `observe` reads the world (using `a.Pre`) and says Intended / Original / Neither.
    [<CustomOperation("verify")>]
    member _.Verify(d: Draft<'e>, how: string, observe: Args -> Observation) = { d with VerifyHow = Some(how, observe) }

    /// Right before `run`: Some reason when the world no longer matches what Pre decided (fails BeforeEffect,
    /// code PreconditionChanged). Required for every verifiable action that changes things.
    [<CustomOperation("guard")>]
    member _.Guard(d: Draft<'e>, f: Args -> string option) = { d with GuardF = Some f }

    /// Observing the original state proves the effect did not happen (see Verifier.OriginalProvesNotApplied). Default false.
    [<CustomOperation("originalProvesNotApplied")>]
    member _.OriginalProvesNotApplied(d: Draft<'e>, v: bool) = { d with OriginalProves = v }

    [<CustomOperation("settleMs")>]
    member _.SettleMs(d: Draft<'e>, ms: int) = { d with Settle = ms }

    [<CustomOperation("timeoutMs")>]
    member _.TimeoutMs(d: Draft<'e>, ms: int) = { d with Timeout = ms }

    /// Runs before the effect; its result is recorded in the Started record and handed back as `a.Pre`.
    [<CustomOperation("capturePre")>]
    member _.CapturePre(d: Draft<'e>, f: Args -> JsonObject) = { d with CapturePre = Some f }

    /// The result of the call, rebuilt from Args + Pre only (used when a retry finds the intended state).
    [<CustomOperation("rebuild")>]
    member _.Rebuild(d: Draft<'e>, f: Args -> JsonObject) = { d with RebuildF = Some f }

    /// Declares that the effect cannot be confirmed from here. The reason appears in the result and the catalog.
    [<CustomOperation("unverifiable")>]
    member _.Unverifiable(d: Draft<'e>, reason: string) = { d with NotVerifiable = Some reason }

    /// Declares whether the effect can start child processes that outlive `run` (required for every action that takes a callId).
    [<CustomOperation("spawns")>]
    member _.Spawns(d: Draft<'e>, v: bool) = { d with SpawnsF = Some v }

    /// Version of the pre-state / verify / result contract (default 1). Part of every Started row.
    [<CustomOperation("preVersion")>]
    member _.PreVersion(d: Draft<'e>, v: int) = { d with PreVersionF = v }

    /// `false` when the effect is not durable once `run` returned (UI input, queued work). Default true.
    [<CustomOperation("durableEffect")>]
    member _.DurableEffect(d: Draft<'e>, v: bool) = { d with DurableF = v }

    [<CustomOperation("run")>]
    member _.RunOp(d: Draft<'e>, f: Args -> Result<JsonObject, 'e>) = { d with Impl = Some f }

    member _.Run(d: Draft<'e>) : Action =
        let need what = function Some v -> v | None -> failwithf "action %s: missing '%s'" id what
        let impl = need "run" d.Impl
        // Definition-time checks of the arguments (a failure here stops the server at start-up, never a call).
        d.Args |> List.iter (fun a ->
            if String.IsNullOrWhiteSpace a.Name then failwithf "action %s: an argument has an empty name" id
            if a.Name = "callId" then failwithf "action %s: 'callId' is reserved for the idempotency key" id
            match a.Default with
            | Some dv when isNull dv ->
                match a.Ty with
                | Nullable _ -> ()
                | _ -> failwithf "action %s: argument '%s' has a null default but its type is not nullable (use Arg.optional)" id a.Name
            | Some dv ->
                if tyHasSecret a.Ty then failwithf "action %s: argument '%s' is a secret and cannot have a default" id a.Name
                match check a.Name a.Ty dv with
                | Some e -> failwithf "action %s: the default of '%s' does not fit its type (%s)" id a.Name e
                | None -> ()
            | _ -> ())
        match d.Args |> List.countBy (fun a -> a.Name) |> List.tryFind (fun (_, n) -> n > 1) with
        | Some(n, _) -> failwithf "action %s: argument '%s' is declared twice" id n
        | None -> ()
        let describe = d.Describe |> Option.defaultValue (fun e -> sprintf "%A" e)
        let timing = need "errors" d.Timing
        let (worst, safetyOf) = need "safety" d.Safety
        if not worst.Idempotent && d.SpawnsF.IsNone then failwithf "action %s: takes a callId, so it must declare 'spawns true' or 'spawns false' (no default)" id
        let verify =
            match d.VerifyHow, d.NotVerifiable with
            | Some _, Some _ -> failwithf "action %s: declares both 'verify' and 'unverifiable'" id
            | None, None -> failwithf "action %s: must declare 'verify' or 'unverifiable \"reason\"'" id
            | None, Some r when String.IsNullOrWhiteSpace r -> failwithf "action %s: 'unverifiable' needs a reason" id
            | None, Some r ->
                if d.CapturePre.IsSome || d.RebuildF.IsSome then failwithf "action %s: capturePre/rebuild make no sense with 'unverifiable'" id
                Unverifiable r
            | Some(how, observe), None ->
                if worst.Effect <> ReadOnly && d.RebuildF.IsNone then failwithf "action %s: a verifiable action that changes things needs 'rebuild' (reconcile)" id
                if worst.Effect <> ReadOnly && d.GuardF.IsNone then failwithf "action %s: a verifiable action that changes things needs 'guard' (Pre decides, run only executes)" id
                Verifiable
                    { How = how
                      Pre = d.CapturePre |> Option.defaultValue (fun _ -> JsonObject())
                      Guard = d.GuardF |> Option.defaultValue (fun _ -> None)
                      Observe = observe
                      OriginalProvesNotApplied = d.OriginalProves
                      SettleMs = d.Settle
                      TimeoutMs = d.Timeout
                      Rebuild = d.RebuildF }
        // One sample value per error case (payload fields defaulted) to read its timing for the catalog.
        let sample (c: UnionCaseInfo) =
            let fields = [| for f in c.GetFields() -> if f.PropertyType = typeof<string> then box "" else Activator.CreateInstance f.PropertyType |]
            FSharpValue.MakeUnion(c, fields) :?> 'e
        { Id = id
          Description = description
          Args = d.Args
          Returns = need "returns" d.Returns
          Safety = worst
          SafetyOf = safetyOf
          OpenWorld = d.OpenWorld
          Verify = verify
          Spawns = d.SpawnsF
          PreVersion = d.PreVersionF
          DurableEffect = d.DurableF
          ErrorCodes = [ for c in FSharpType.GetUnionCases typeof<'e> -> c.Name, timing (sample c) ]
          Run = fun a -> impl a |> Result.mapError (fun e -> { Code = errorCase e; Message = describe e; Timing = timing e; Evidence = null; Meta = null }) }

/// action<FsError> "fs.copy_file" "description" { arg ...; run ... }
let action<'e> id description = ActionBuilder<'e>(id, description)
