/// Value types of the DSL, the JSON Schema generated from them (hand-written, no reflection on F# types),
/// the validator for the same types, and `Codec`s that tie a type to its F# value.
module Flowir.Actions.Schema

open System
open System.Collections.Generic
open System.Globalization
open System.Numerics
open System.Text.Json
open System.Text.Json.Nodes
open System.Text.RegularExpressions
open Microsoft.FSharp.Reflection

type Ty =
    | Str
    /// A file-system path (string, non-empty). Tagged "x-flowir-type":"path" in the schema.
    | Path
    /// 64-bit signed integer (a JSON integer in the int64 range).
    | Int
    /// Decimal number carried as a JSON STRING (`"-12.50"`), so no binary floating point ever touches it.
    | Decimal
    /// ISO 8601 / RFC 3339 date-time WITH an offset (`2026-11-25T09:30:00+09:00` or `...Z`). A value without an offset is rejected.
    | DateTime
    | Bool
    | Enum of string list
    | Record of (string * Ty) list
    | ListOf of Ty
    /// The value or JSON null.
    | Nullable of Ty
    /// A REFERENCE to a secret: `{"$secret":{"id":"...","version":"..."}}`. Never the value; resolution is not part of the DSL.
    | Secret

let record fields = Record fields

/// enumOf<IfExists> : the cases of a payload-free union become the allowed strings.
let enumOf<'T> : Ty = Enum [ for c in FSharpType.GetUnionCases typeof<'T> -> c.Name ]

/// The key of a secret reference object.
[<Literal>]
let SecretKey = "$secret"

/// The grammar of the string-carried types. ONE source: the published JSON Schema `pattern` is `^core$` (ECMAScript:
/// `$` matches only at the very end), and the validator compiles the SAME core as `\Acore\z` (in .NET `$` would also
/// match before a final newline). So the validator never accepts what the schema rejects (the pattern is wider: e.g. 29 nines, 2026-02-30, +15:00, hour 24).
module Grammar =
    /// Up to 29 integer digits and 28 fractional digits (what System.Decimal can hold); exactness is checked separately.
    let decimalCore = @"-?[0-9]{1,29}(\.[0-9]{1,28})?"
    /// RFC 3339 date-time with an offset: fraction of at most 7 digits (the .NET tick), seconds 00-59 (no leap second),
    /// and no `-00:00` ("offset unknown").
    let dateTimeCore = @"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,7})?(Z|\+[0-9]{2}:[0-9]{2}|-(?!00:00)[0-9]{2}:[0-9]{2})"
    /// The `pattern` published in the JSON Schema.
    let published (core: string) = "^" + core + "$"
    let validator (core: string) = Regex(@"\A" + core + @"\z", RegexOptions.CultureInvariant)

let private decimalRegex = Grammar.validator Grammar.decimalCore
let private dateTimeRegex = Grammar.validator Grammar.dateTimeCore
let DecimalPattern = Grammar.published Grammar.decimalCore
let DateTimePattern = Grammar.published Grammar.dateTimeCore

/// Strict decimal parse: the grammar above AND exactly representable (no silent rounding past 28 digits).
let tryDecimal (s: string) : decimal option =
    if not (decimalRegex.IsMatch s) then None
    else
        match Decimal.TryParse(s, NumberStyles.AllowLeadingSign ||| NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture) with
        | true, d ->
            let body = if s.StartsWith "-" then s.Substring 1 else s
            let ip, fp = match body.IndexOf '.' with -1 -> body, "" | i -> body.Substring(0, i), body.Substring(i + 1)
            let ip' = match ip.TrimStart '0' with "" -> "0" | t -> t
            let expected = if fp = "" then ip' else ip' + "." + fp
            if (abs d).ToString(CultureInfo.InvariantCulture) = expected then Some d else None
        | _ -> None

let private dateTimeFormats = [| "yyyy-MM-dd'T'HH:mm:ssK"; "yyyy-MM-dd'T'HH:mm:ss.FFFFFFFK" |]

/// Strict date-time parse: the grammar above AND a real calendar date / time / offset.
let tryDateTime (s: string) : DateTimeOffset option =
    if not (dateTimeRegex.IsMatch s) then None
    else
        match DateTimeOffset.TryParseExact(s, dateTimeFormats, CultureInfo.InvariantCulture, DateTimeStyles.None) with
        | true, d -> Some d
        | _ -> None

let private intRegex = Regex(@"\A(-?)([0-9]+)(?:\.([0-9]+))?(?:[eE]([+-]?[0-9]+))?\z", RegexOptions.CultureInvariant)

/// An integral JSON number within the int64 range (`1`, `1.0` and `1e3` are all accepted; `1.5` and `1e30` are not).
/// Decided exactly from the number's own text (BigInteger), never through a rounding type.
let tryInt64 (n: JsonNode) : int64 option =
    match n with
    | :? JsonValue as j when j.GetValueKind() = JsonValueKind.Number ->
        let m = intRegex.Match(j.ToJsonString())
        if not m.Success then None
        else
            let frac = m.Groups[3].Value
            let digits = (m.Groups[2].Value + frac).TrimStart '0'
            let exp = (if m.Groups[4].Success then (match BigInteger.TryParse m.Groups[4].Value with | true, e when abs e < 100000I -> Some(int e) | _ -> None) else Some 0)
            let signed (v: BigInteger) = let v = if m.Groups[1].Value = "-" then -v else v in if v >= BigInteger Int64.MinValue && v <= BigInteger Int64.MaxValue then Some(int64 v) else None
            if digits = "" then Some 0L
            else
                match exp with
                | None -> None
                | Some e ->
                    let shift = e - frac.Length
                    if shift >= 0 then (if shift > 25 then None else signed (BigInteger.Parse digits * BigInteger.Pow(10I, shift)))
                    elif -shift > digits.Length then None
                    else
                        let keep, dropped = digits.Substring(0, digits.Length + shift), digits.Substring(digits.Length + shift)
                        if dropped |> Seq.forall ((=) '0') then (if keep = "" then Some 0L else signed (BigInteger.Parse keep)) else None
    | _ -> None

/// Fingerprint forms: the lossless text of the value the body receives (Decimal keeps its scale, DateTime keeps its
/// offset), in plain notation (never an exponent) so it passes its own grammar.
let private canonicalDecimal (d: decimal) = (if d = 0M then abs d else d).ToString(CultureInfo.InvariantCulture)
let private canonicalDateTime (d: DateTimeOffset) = d.ToString("yyyy-MM-dd'T'HH:mm:ss.FFFFFFFK", CultureInfo.InvariantCulture)

let rec toSchema (desc: string option) (ty: Ty) : JsonObject =
    let o = JsonObject()
    match ty with
    | Str -> o["type"] <- "string"
    | Path ->
        o["type"] <- "string"
        o["minLength"] <- 1
        o["x-flowir-type"] <- "path"
    | Int ->
        o["type"] <- "integer"
        o["minimum"] <- Int64.MinValue
        o["maximum"] <- Int64.MaxValue
        o["x-flowir-type"] <- "int64"
    | Decimal ->
        o["type"] <- "string"
        o["pattern"] <- DecimalPattern
        o["x-flowir-type"] <- "decimal"
    | DateTime ->
        o["type"] <- "string"
        o["format"] <- "date-time"
        o["pattern"] <- DateTimePattern
        o["x-flowir-type"] <- "datetime"
    | Bool -> o["type"] <- "boolean"
    | Enum cases ->
        o["type"] <- "string"
        o["enum"] <- JsonArray(cases |> List.map (fun c -> JsonValue.Create c :> JsonNode) |> Array.ofList)
    | Record fields ->
        o["type"] <- "object"
        let props = JsonObject()
        for (k, t) in fields do props[k] <- toSchema None t
        o["properties"] <- props
        o["required"] <- JsonArray(fields |> List.map (fst >> fun k -> JsonValue.Create k :> JsonNode) |> Array.ofList)
        o["additionalProperties"] <- false
    | ListOf t ->
        o["type"] <- "array"
        o["items"] <- toSchema None t
    | Nullable t ->
        let inner = toSchema None t
        let nul = JsonObject()
        nul["type"] <- "null"
        o["anyOf"] <- JsonArray(inner :> JsonNode, nul :> JsonNode)
    | Secret ->
        let str = JsonObject()
        str["type"] <- "string"
        str["minLength"] <- 1
        let inner = JsonObject()
        let ip = JsonObject()
        ip["id"] <- str
        ip["version"] <- str.DeepClone()
        inner["type"] <- "object"
        inner["properties"] <- ip
        inner["required"] <- JsonArray(JsonValue.Create "id" :> JsonNode, JsonValue.Create "version" :> JsonNode)
        inner["additionalProperties"] <- false
        let props = JsonObject()
        props[SecretKey] <- inner
        o["type"] <- "object"
        o["properties"] <- props
        o["required"] <- JsonArray(JsonValue.Create SecretKey :> JsonNode)
        o["additionalProperties"] <- false
        o["x-flowir-type"] <- "secret"
    desc |> Option.iter (fun d -> o["description"] <- d)
    o

/// Does the type contain a secret reference anywhere?
let rec tyHasSecret = function
    | Secret -> true
    | Record fs -> fs |> List.exists (snd >> tyHasSecret)
    | ListOf t | Nullable t -> tyHasSecret t
    | _ -> false

/// Does a JSON value contain a secret reference object anywhere (key "$secret")?
let rec hasSecret (n: JsonNode) : bool =
    match n with
    | :? JsonObject as o -> o |> Seq.exists (fun kv -> kv.Key = SecretKey || hasSecret kv.Value)
    | :? JsonArray as a -> a |> Seq.exists hasSecret
    | _ -> false

let private isString (v: JsonNode) = match v with :? JsonValue as j -> j.GetValueKind() = JsonValueKind.String | _ -> false

/// Validate a JSON value against a type. `None` = valid, `Some message` = the first problem.
let rec check (path: string) (ty: Ty) (v: JsonNode) : string option =
    let bad what = Some(sprintf "%s: expected %s" path what)
    match ty, v with
    | Nullable _, null -> None
    | Nullable t, _ -> check path t v
    | _, null -> bad "a value, got null"
    | Str, _ when isString v -> None
    | Path, _ when isString v -> if String.IsNullOrEmpty(v.GetValue<string>()) then bad "a non-empty path" else None
    | Int, _ when (tryInt64 v).IsSome -> None
    | Decimal, _ when isString v ->
        if (tryDecimal (v.GetValue<string>())).IsSome then None
        else bad "a decimal string like \"-12.50\" (at most 29 integer and 28 fractional digits, exactly representable, no spaces)"
    | DateTime, _ when isString v ->
        if (tryDateTime (v.GetValue<string>())).IsSome then None
        else bad "an RFC 3339 date-time with an offset, like \"2026-11-25T09:30:00+09:00\" (fraction at most 7 digits, seconds 00-59, not -00:00)"
    | Bool, (:? JsonValue as j) when (let k = j.GetValueKind() in k = JsonValueKind.True || k = JsonValueKind.False) -> None
    | Enum cases, _ when isString v ->
        let s = v.GetValue<string>()
        if List.contains s cases then None else bad (sprintf "one of [%s], got '%s'" (String.concat ", " cases) s)
    | ListOf t, (:? JsonArray as a) ->
        a |> Seq.mapi (fun i x -> check (sprintf "%s[%d]" path i) t x) |> Seq.tryPick id
    | Secret, (:? JsonObject as o) ->
        match o[SecretKey] with
        | :? JsonObject as inner when o.Count = 1 && inner.Count = 2 && isString inner["id"] && isString inner["version"]
                                      && inner["id"].GetValue<string>() <> "" && inner["version"].GetValue<string>() <> "" -> None
        | _ -> bad "a secret reference {\"$secret\":{\"id\":\"...\",\"version\":\"...\"}}"
    | Record fs, (:? JsonObject as o) ->
        match o |> Seq.tryFind (fun kv -> not (fs |> List.exists (fun (k, _) -> k = kv.Key))) with
        | Some extra -> Some(sprintf "%s.%s: unknown field" path extra.Key)
        | None ->
            fs |> List.tryPick (fun (k, t) -> if o.ContainsKey k then check (path + "." + k) t o[k] else Some(sprintf "%s.%s: missing" path k))
    | Str, _ -> bad "a string"
    | Path, _ -> bad "a path string"
    | Int, _ -> bad "an integer in the int64 range"
    | Decimal, _ -> bad "a decimal string"
    | DateTime, _ -> bad "an ISO 8601 date-time string"
    | Bool, _ -> bad "a boolean"
    | Enum _, _ -> bad "a string (enum)"
    | ListOf _, _ -> bad "an array"
    | Secret, _ -> bad "a secret reference object"
    | Record _, _ -> bad "an object"

/// A value in canonical form, so that equal typed values give equal text (used for the idempotency fingerprint):
/// the lossless text of the value the body sees: Decimal keeps its scale (1.5 differs from 1.50), DateTime keeps its offset,
/// Int is a plain integer (1 = 1.0 = 1e0). Only what the body cannot tell apart is merged (leading zeros, -0, Z = +00:00, fraction padding). `v` must already pass `check`.
let rec canonicalize (ty: Ty) (v: JsonNode) : JsonNode =
    match ty, v with
    | _, null -> null
    | Nullable t, _ -> canonicalize t v
    | Int, _ -> (match tryInt64 v with Some i -> JsonValue.Create i :> JsonNode | None -> v.DeepClone())
    | Decimal, _ -> (match tryDecimal (v.GetValue<string>()) with Some d -> JsonValue.Create(canonicalDecimal d) :> JsonNode | None -> v.DeepClone())
    | DateTime, _ -> (match tryDateTime (v.GetValue<string>()) with Some d -> JsonValue.Create(canonicalDateTime d) :> JsonNode | None -> v.DeepClone())
    | ListOf t, (:? JsonArray as a) -> JsonArray(a |> Seq.map (canonicalize t) |> Array.ofSeq) :> JsonNode
    | Record fs, (:? JsonObject as o) ->
        let r = JsonObject()
        for kv in o do
            r[kv.Key] <- (match fs |> List.tryFind (fun (k, _) -> k = kv.Key) with Some(_, t) -> canonicalize t kv.Value | None -> (match kv.Value with null -> null | x -> x.DeepClone()))
        r :> JsonNode
    | _ -> v.DeepClone()

/// A reference to a secret. Only the reference; the value is resolved elsewhere and never enters the DSL.
type SecretRef = { Id: string; Version: string }

/// A type together with how a JSON value of it becomes an F# value (and back, for defaults).
/// `Decode` is only called on a value that already passed `check` for `Ty`.
type Codec<'T> = { Ty: Ty; Decode: JsonNode -> 'T; Encode: 'T -> JsonNode }

module Codec =
    let private s (x: string) : JsonNode = JsonValue.Create x
    let str : Codec<string> = { Ty = Str; Decode = (fun n -> n.GetValue<string>()); Encode = s }
    let path : Codec<string> = { str with Ty = Path }
    let int : Codec<int64> = { Ty = Int; Decode = (fun n -> (tryInt64 n).Value); Encode = fun i -> JsonValue.Create i }
    let bool : Codec<bool> = { Ty = Bool; Decode = (fun n -> n.GetValue<bool>()); Encode = fun b -> JsonValue.Create b }
    let decimal : Codec<decimal> =
        { Ty = Decimal
          Decode = (fun n -> (tryDecimal (n.GetValue<string>())).Value)
          Encode = fun d -> s (canonicalDecimal d) }
    let dateTime : Codec<DateTimeOffset> =
        { Ty = DateTime
          Decode = (fun n -> (tryDateTime (n.GetValue<string>())).Value)
          Encode = fun d -> s (canonicalDateTime d) }
    /// A string restricted to a fixed list of values.
    let choice (cases: string list) : Codec<string> = { str with Ty = Enum cases }
    /// A payload-free union as an enum: the case names are the allowed strings.
    let enumOf<'T> : Codec<'T> =
        let cases = FSharpType.GetUnionCases typeof<'T>
        { Ty = enumOf<'T>
          Decode = (fun n ->
            let name = n.GetValue<string>()
            FSharpValue.MakeUnion(cases |> Array.find (fun c -> c.Name = name), [||]) :?> 'T)
          Encode = fun v -> s (fst (FSharpValue.GetUnionFields(box v, typeof<'T>))).Name }
    let list (c: Codec<'T>) : Codec<'T list> =
        { Ty = ListOf c.Ty
          Decode = (fun n -> [ for x in n.AsArray() -> c.Decode x ])
          Encode = fun xs -> JsonArray(xs |> List.map c.Encode |> Array.ofList) :> JsonNode }
    /// The value or null. `None` is JSON null.
    let nullable (c: Codec<'T>) : Codec<'T option> =
        { Ty = Nullable c.Ty
          Decode = (fun n -> if isNull n then None else Some(c.Decode n))
          Encode = function None -> null | Some v -> c.Encode v }
    let secret : Codec<SecretRef> =
        { Ty = Secret
          Decode = (fun n -> let i = n[SecretKey] in { Id = i["id"].GetValue<string>(); Version = i["version"].GetValue<string>() })
          Encode = fun r -> JsonObject([ KeyValuePair(SecretKey, JsonObject([ KeyValuePair("id", s r.Id); KeyValuePair("version", s r.Version) ]) :> JsonNode) ]) :> JsonNode }
    /// An object checked against a record type, handed over as raw JSON.
    let json (ty: Ty) : Codec<JsonObject> = { Ty = ty; Decode = (fun n -> n.AsObject()); Encode = fun o -> o.DeepClone() }
