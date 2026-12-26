/// Everything the outside world sees about an action, derived from its definition.
module Truestep.Flow.Actions.Catalog

open System.Collections.Generic
open System.Text.Json
open System.Text.Json.Nodes
open Truestep.Flow.Actions.Schema
open Truestep.Flow.Actions.Dsl
open Truestep.Flow.Actions.Runtime

let inputSchema (a: Action) : JsonObject =
    let props = JsonObject()
    let required = JsonArray()
    for arg in a.Args do
        let s = toSchema (Some arg.Description) arg.Ty
        arg.Default |> Option.iter (fun d -> if not (isNull d) then s["default"] <- d.DeepClone())
        props[arg.Name] <- s
        if arg.Default.IsNone then required.Add(Json.str arg.Name)
    if requiresCallId a then
        let s = JsonObject()
        s["type"] <- "string"
        s["minLength"] <- 1
        s["description"] <- "Idempotency key chosen by the caller (required because some mode of this action is not idempotent). Same callId + same arguments returns the first result; same callId + different arguments is IdempotencyKeyReused."
        props[CallIdArg] <- s
        required.Add(Json.str CallIdArg)
    let o = JsonObject()
    o["type"] <- "object"
    o["properties"] <- props
    o["required"] <- required
    o["additionalProperties"] <- false
    o

/// Every successful result also carries `verification` (added here, never declared by the action).
/// Exactly one of two shapes: Verified needs `evidence`, Unverifiable needs `reasonCode` and `reason`.
let verificationSchema () : JsonObject =
    let strEnum (v: string) = JsonObject([ KeyValuePair("const", Json.str v) ]) :> JsonNode
    let props = JsonObject()
    props["status"] <- JsonObject([ KeyValuePair("type", Json.str "string" ); KeyValuePair("enum", JsonArray(Json.str "Verified", Json.str "Unverifiable") :> JsonNode) ])
    props["evidence"] <- JsonObject([ KeyValuePair("type", Json.str "object"); KeyValuePair("description", Json.str "What was observed, through a path independent from the call (present when status is Verified).") ])
    props["reasonCode"] <- JsonObject([ KeyValuePair("type", Json.str "string"); KeyValuePair("enum", JsonArray(unverifiableCodes |> List.map (fst >> unverifiableCodeName >> Json.str) |> Array.ofList) :> JsonNode); KeyValuePair("description", Json.str ("Machine-readable cause (present when status is Unverifiable): " + (unverifiableCodes |> List.map (fun (c, m) -> unverifiableCodeName c + " = " + m) |> String.concat "; ") + ".")) ])
    props["reason"] <- JsonObject([ KeyValuePair("type", Json.str "string"); KeyValuePair("description", Json.str "Why the effect cannot be confirmed (present when status is Unverifiable).") ])
    let branch (status: string) (field: string) =
        JsonObject([ KeyValuePair("properties", JsonObject([ KeyValuePair("status", strEnum status) ]) :> JsonNode)
                     KeyValuePair("required", JsonArray(Json.str "status", Json.str field) :> JsonNode) ]) :> JsonNode
    let branch2 (status: string) (f1: string) (f2: string) =
        JsonObject([ KeyValuePair("properties", JsonObject([ KeyValuePair("status", strEnum status) ]) :> JsonNode)
                     KeyValuePair("required", JsonArray(Json.str "status", Json.str f1, Json.str f2) :> JsonNode) ]) :> JsonNode
    let o = JsonObject()
    o["type"] <- "object"
    o["properties"] <- props
    o["required"] <- JsonArray(Json.str "status")
    o["oneOf"] <- JsonArray(branch "Verified" "evidence", branch2 "Unverifiable" "reasonCode" "reason")
    o["additionalProperties"] <- false
    o["description"] <- "flow spec: was the requested intent actually reflected?"
    o

let outputSchema (a: Action) : JsonObject =
    let s = toSchema None a.Returns
    s["properties"].AsObject()[VerificationKey] <- verificationSchema ()
    s["required"].AsArray().Add(Json.str VerificationKey)
    s

let verifiable (a: Action) = match a.Verify with Verifiable _ -> true | Unverifiable _ -> false
let reconcilable (a: Action) = match a.Verify with Verifiable v -> v.Rebuild.IsSome | Unverifiable _ -> false

let effectName = function ReadOnly -> "ReadOnly" | Additive -> "Additive" | Destructive -> "Destructive"
let timingName = function BeforeEffect -> "BeforeEffect" | MaybeAfterEffect -> "MaybeAfterEffect"

/// (readOnlyHint, destructiveHint, idempotentHint, openWorldHint) from the worst-case class.
let annotations (a: Action) =
    a.Safety.Effect = ReadOnly, a.Safety.Effect = Destructive, a.Safety.Idempotent, a.OpenWorld

let catalog (actions: Action list) : JsonObject =
    let arr = JsonArray()
    for a in actions do
        let (ro, de, id, ow) = annotations a
        let errors = a.ErrorCodes @ frameworkErrors @ (if verifiable a then [ verificationFailedFor a ] else []) |> List.distinctBy fst
        let verification =
            match a.Verify with
            | Verifiable v ->
                Json.reply [
                    "verifiable", Json.bool true
                    "how", Json.str v.How
                    "reconcilable", Json.bool (reconcilable a)
                    "originalProvesNotApplied", Json.bool v.OriginalProvesNotApplied
                    "timeoutMs", Json.int (int64 v.TimeoutMs)
                    "settleMs", Json.int (int64 v.SettleMs)
                    "reasonCodes", (JsonArray(Json.str (unverifiableCodeName ObserverFailed)) :> JsonNode) ]
            | Unverifiable r ->
                Json.reply [
                    "verifiable", Json.bool false
                    "reason", Json.str r
                    "reconcilable", Json.bool false
                    "reasonCodes", (JsonArray(Json.str (unverifiableCodeName Declared)) :> JsonNode) ]
        let o = Json.reply [
            "id", Json.str a.Id
            "description", Json.str a.Description
            "safety", (Json.reply [ "effect", Json.str (effectName a.Safety.Effect); "idempotent", Json.bool a.Safety.Idempotent ] :> JsonNode)
            "requiresCallId", Json.bool (requiresCallId a)
            "verification", (verification :> JsonNode)
            "annotations", (Json.reply [ "readOnlyHint", Json.bool ro; "destructiveHint", Json.bool de; "idempotentHint", Json.bool id; "openWorldHint", Json.bool ow ] :> JsonNode)
            "inputSchema", (inputSchema a :> JsonNode)
            "outputSchema", (outputSchema a :> JsonNode)
            "errors", (JsonArray(errors |> List.map (fun (c, t) -> Json.reply [ "code", Json.str c; "timing", Json.str (timingName t) ] :> JsonNode) |> Array.ofList) :> JsonNode) ]
        arr.Add o
    let codes = JsonArray(unverifiableCodes |> List.map (fun (c, m) -> Json.reply [ "code", Json.str (unverifiableCodeName c); "meaning", Json.str m ] :> JsonNode) |> Array.ofList)
    Json.reply [ "schemaVersion", Json.int 6L; "unverifiableReasonCodes", (codes :> JsonNode); "actions", (arr :> JsonNode) ]

let toJson (o: JsonNode) = o.ToJsonString(JsonSerializerOptions(WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping))
