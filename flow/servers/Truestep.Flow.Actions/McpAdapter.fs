/// Registers DSL actions on the official MCP C# SDK as custom McpServerTool instances
/// (no attributes, no source generators, no reflection-derived schemas).
module Truestep.Flow.Actions.McpAdapter

open System.Collections.Generic
open System.Text.Json
open System.Text.Json.Nodes
open System.Threading
open System.Threading.Tasks
open ModelContextProtocol.Protocol
open ModelContextProtocol.Server
open Truestep.Flow.Actions.Dsl
open Truestep.Flow.Actions.Runtime
open Truestep.Flow.Actions.Store

let private toElement (n: JsonNode) = JsonSerializer.SerializeToElement(n)

let toCallResult (outcome: Outcome) : CallToolResult =
    let r = CallToolResult()
    match outcome with
    | Success o ->
        r.StructuredContent <- toElement o
        r.Content <- ResizeArray<ContentBlock>([ TextContentBlock(Text = o.ToJsonString(JsonSerializerOptions(Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping))) :> ContentBlock ])
    | Failure e ->
        // No structuredContent on error (it would not match outputSchema). The stable code travels in _meta
        // and, for clients that only show text, in the text content.
        r.IsError <- true
        let meta = Json.reply [ "code", Json.str e.Code; "message", Json.str e.Message ]
        if not (isNull e.Meta) then (for kv in e.Meta do meta[kv.Key] <- kv.Value.DeepClone())
        if not (isNull e.Evidence) then meta["evidence"] <- e.Evidence.DeepClone()
        r.Meta <- JsonObject([ KeyValuePair(ErrorMetaKey, meta :> JsonNode) ])
        r.Content <- ResizeArray<ContentBlock>([ TextContentBlock(Text = sprintf "%s: %s" e.Code e.Message) :> ContentBlock ])
    r

type ActionTool(act: Action, store: ICallStore) =
    inherit McpServerTool()
    let (ro, de, idem, ow) = Catalog.annotations act
    let proto =
        Tool(
            Name = act.Id,
            Description = act.Description,
            InputSchema = toElement (Catalog.inputSchema act),
            OutputSchema = toElement (Catalog.outputSchema act),
            Annotations = ToolAnnotations(ReadOnlyHint = ro, DestructiveHint = de, IdempotentHint = idem, OpenWorldHint = ow))
    override _.ProtocolTool = proto
    override _.Metadata = System.Collections.Generic.List<obj>() :> System.Collections.Generic.IReadOnlyList<obj>
    override _.InvokeAsync(request: RequestContext<CallToolRequestParams>, ct: CancellationToken) : ValueTask<CallToolResult> =
        let args = request.Params.Arguments
        ValueTask<CallToolResult>(toCallResult (invoke store act args ct))

let tools (store: ICallStore) (actions: Action list) : McpServerTool list =
    [ for a in actions -> ActionTool(a, store) :> McpServerTool ]

/// Outgoing message filter: puts `_meta["truestep/journal"]` (the journal's facts) on the `initialize` result, the one
/// message every (re)connection goes through. Anything else passes unchanged.
let initializeMetaFilter (facts: unit -> JsonObject) : McpMessageFilter =
    McpMessageFilter(fun next ->
        McpMessageHandler(fun ctx ct ->
            match ctx.JsonRpcMessage with
            | :? JsonRpcResponse as resp ->
                match resp.Result with
                | :? JsonObject as o when not (isNull o["serverInfo"]) && not (isNull o["protocolVersion"]) ->
                    let meta =
                        match o["_meta"] with
                        | :? JsonObject as m -> m
                        | _ ->
                            let m = JsonObject()
                            o["_meta"] <- m
                            m
                    meta["truestep/journal"] <- (facts ()).DeepClone()
                | _ -> ()
            | _ -> ()
            next.Invoke(ctx, ct)))
