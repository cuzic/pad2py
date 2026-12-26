/// Small helpers over System.Text.Json.Nodes, used by the DSL and by action implementations.
module Truestep.Flow.Actions.Json

open System.Text.Json
open System.Text.Json.Nodes
open Microsoft.FSharp.Reflection

let str (s: string) : JsonNode = JsonValue.Create s
let bool (b: bool) : JsonNode = JsonValue.Create b
let int (i: int64) : JsonNode = JsonValue.Create i

/// Build an output object: reply [ "destination", str path; "skipped", bool false ]
let reply (fields: (string * JsonNode) list) : JsonObject =
    let o = JsonObject()
    for (k, v) in fields do o[k] <- v
    o

/// Convert a default value given in F# (string / int / bool / union case) to JSON.
let ofObj (o: obj) : JsonNode =
    match o with
    | :? string as s -> str s
    | :? bool as b -> bool b
    | :? int as i -> int (int64 i)
    | :? int64 as i -> int i
    | _ when FSharpType.IsUnion(o.GetType()) -> str (fst (FSharpValue.GetUnionFields(o, o.GetType()))).Name
    | _ -> failwithf "unsupported default value %A" o

/// Canonical (key-sorted) text of a JSON node; used to fingerprint arguments.
let rec canonical (n: JsonNode) : string =
    match n with
    | null -> "null"
    | :? JsonObject as o ->
        o |> Seq.sortBy (fun kv -> kv.Key) |> Seq.map (fun kv -> sprintf "%s:%s" (JsonSerializer.Serialize kv.Key) (canonical kv.Value)) |> String.concat "," |> sprintf "{%s}"
    | :? JsonArray as a -> a |> Seq.map canonical |> String.concat "," |> sprintf "[%s]"
    | v -> v.ToJsonString()
