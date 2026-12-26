/// The seam between the shared execution path (`Runtime.invoke`) and the callId store: the in-memory store (tests, tools
/// without a journal) and the durable journal both implement it.
module Truestep.Flow.Actions.Store

open System.Text.Json.Nodes

/// What the store needs to know about the tool of a call.
type CallMeta =
    { Tool: string
      Spawns: bool
      PreVersion: int
      DurableEffect: bool
      /// Does a recorded result of an older preVersion still fit the tool's current output schema?
      CheckOutput: JsonObject -> bool
      /// Pure: the result of the call from Args + Pre only (None when the action cannot reconcile). A person's "it was
      /// applied" is turned into a result with it.
      Rebuild: (JsonObject -> JsonObject) option }

type BeginResult =
    /// The caller owns the key (Claimed written) and runs the call: capturePre, Started, guard, run, verify.
    | Proceed
    | Cached of JsonObject
    | Reused
    /// InFlight: a live owner, a lock that could not be taken in time.
    | Busy
    /// OutcomeUnknown; `why` is the human text, `cause` / `reason` the enumerations of the contract, `evidence` extra facts.
    | OutcomeUnknownNow of why: string * cause: string * reason: string * evidence: JsonObject
    /// The entry was Unknown and the action can verify: the caller now owns the entry again and must settle it with
    /// Complete (Done), NotSent (only when `canNotSend`) or MarkUnknown (still unknown).
    | Reconcile of pre: JsonObject * why: string * cause: string * runSucceeded: bool * canNotSend: bool
    | AppliedNoResult
    | JournalFailed of string

type ICallStore =
    /// `canonical` is the canonical text of the arguments (callId excluded); the store fingerprints it with its own key.
    /// startedAt and preSummary of the recorded call, for the OutcomeUnknown error (null when there is nothing to say). Taken once.
    abstract ErrorFacts: key: string -> JsonObject
    abstract Begin: meta: CallMeta * callId: string * canonical: string * canReconcile: bool -> BeginResult
    /// The Started record (pre-state included) is durable when this returns Ok. Error = nothing was started (BeforeEffect).
    abstract Started: key: string * pre: JsonObject -> Result<unit, string>
    abstract Complete: key: string * result: JsonObject -> unit
    /// A BeforeEffect failure (Claimed or Started so far): the key is free again.
    abstract Abandon: key: string * code: string -> unit
    /// Reconcile found "not applied" and the tool proves it: NotSent, then a new attempt is claimed (still in flight).
    abstract NotSent: key: string * evidence: JsonObject -> unit
    abstract MarkUnknown: key: string * cause: string * code: string * reason: string * runSucceeded: bool * evidence: JsonObject * executorsUnproven: bool -> unit
    /// Facts for the `initialize` result (`_meta["truestep/journal"]`), null when there is no journal.
    abstract Facts: JsonObject
