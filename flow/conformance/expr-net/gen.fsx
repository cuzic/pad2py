// Generates the expression golden vectors of the flowir spec (spec/expressions.md section 7).
//
// The only input of a vector is the flowir expression (JSON). The expected value comes from a small
// reference evaluator in this file whose every operator calls the .NET BCL member that the spec
// names (and checks the argument rules the spec states on top of it). Nothing is written by hand.
//
//   dotnet fsi flowir/conformance/expr-net/gen.fsx > flowir/conformance/expr-net/vectors.json
//
// Keep the output deterministic: no clock, no current culture, invariant formatting of the encoding.
// An unmapped .NET exception fails the generation; it is never silently turned into an error code.
open System
open System.Globalization
open System.Security.Cryptography
open System.Text
open System.Text.RegularExpressions
open System.Text.Json
open System.Text.Json.Nodes

let inv = CultureInfo.InvariantCulture

// ---- flowir error codes (spec/expressions.md section 5) ----
exception FlowErr of string
let err (code: string) : 'a = raise (FlowErr code)

// ---- values: null, string, bool, int64, decimal, DateTimeOffset, byte[], obj list, Map<string,obj>, Tbl ----
type Tbl = { Cols: string list; Rows: obj list list }

let canonicalDecimal (d: decimal) = d.ToString("0.############################", inv)

// ---- flowir literal encoding (spec/expressions.md section 2) ----
let dtText (dt: DateTimeOffset) =
    let f = dt.ToString("yyyy-MM-ddTHH:mm:ss.fffffff", inv).TrimEnd('0').TrimEnd('.')
    let off =
        if dt.Offset = TimeSpan.Zero then "Z"
        else (if dt.Offset < TimeSpan.Zero then "-" else "+") + dt.Offset.Duration().ToString("hh\\:mm", inv)
    f + off

let rec lit (v: obj) : JsonNode =
    let tag (k: string) (s: string) = JsonObject(dict [ k, (JsonValue.Create(s) :> JsonNode) ]) :> JsonNode
    match v with
    | null -> null
    | :? string as s -> JsonValue.Create(s) :> JsonNode
    | :? bool as b -> JsonValue.Create(b) :> JsonNode
    | :? int64 as i -> tag "$int" (string i)
    | :? decimal as d ->
        let s = canonicalDecimal d
        // the tag follows the VALUE: integral (any magnitude) is $int, non-integral is $number
        if s.Contains "." then tag "$number" s else tag "$int" s
    | :? DateTimeOffset as dt -> tag "$datetime" (dtText dt)
    | :? (byte[]) as b -> tag "$base64" (Convert.ToBase64String b)
    | _ -> failwithf "no literal encoding for %s" (v.GetType().FullName)

let parseLit (n: JsonNode) : obj =
    match n with
    | null -> null
    | :? JsonValue as v ->
        (match v.GetValueKind() with
         | JsonValueKind.String -> box (v.GetValue<string>())
         | JsonValueKind.True -> box true
         | JsonValueKind.False -> box false
         | k -> failwithf "bad literal %A" k)
    | _ -> failwith "not a literal"

// ---- helpers ----
let isNum (o: obj) = o :? int64 || o :? decimal
let isAgg (o: obj) = o :? (obj list) || o :? Map<string, obj> || o :? Tbl
let notNull (o: obj) = if isNull o then err "NullValue" else o
let asInt (o: obj) = match notNull o with :? int64 as i -> i | _ -> err "TypeMismatch"
let asStr (o: obj) = match notNull o with :? string as s -> s | _ -> err "TypeMismatch"
let asDec (o: obj) = match notNull o with :? int64 as i -> decimal i | :? decimal as d -> d | _ -> err "TypeMismatch"
let asBool (o: obj) = match notNull o with :? bool as b -> b | _ -> err "TypeMismatch"
let asDto (o: obj) = match notNull o with :? DateTimeOffset as d -> d | _ -> err "TypeMismatch"
let asList (o: obj) = match notNull o with :? (obj list) as l -> l | _ -> err "TypeMismatch"
let asRec (o: obj) = match notNull o with :? Map<string, obj> as r -> r | _ -> err "TypeMismatch"
let asTbl (o: obj) = match notNull o with :? Tbl as t -> t | _ -> err "TypeMismatch"
let asInt32 (code: string) (o: obj) =
    let i = asInt o
    if i < int64 Int32.MinValue || i > int64 Int32.MaxValue then err code else int i

/// Maps the .NET exceptions an operator can raise. `aoor` is the flowir code of ArgumentOutOfRangeException,
/// chosen per operator (there is no default).
let guard (aoor: string) (f: unit -> obj) : obj =
    try f ()
    with
    | :? OverflowException -> err "Overflow"
    | :? DivideByZeroException -> err "DivideByZero"
    | :? FormatException -> err "FormatError"
    | :? ArgumentOutOfRangeException -> err aoor
    | :? ArgumentException -> err "InvalidArgument"

let rec eqv (a: obj) (b: obj) : bool =
    if isNull a || isNull b then isNull a && isNull b
    elif isAgg a || isAgg b then err "TypeMismatch"
    elif isNum a && isNum b then
        match a, b with
        | (:? int64 as x), (:? int64 as y) -> x = y
        | _ -> decimal' a = decimal' b
    else
        match a, b with
        | (:? string as x), (:? string as y) -> String.Equals(x, y, StringComparison.Ordinal)
        | (:? bool as x), (:? bool as y) -> x = y
        | (:? DateTimeOffset as x), (:? DateTimeOffset as y) -> x.Equals y
        | (:? (byte[]) as x), (:? (byte[]) as y) -> x.AsSpan().SequenceEqual(ReadOnlySpan<byte>(y))
        | _ -> false
and decimal' (o: obj) = match o with :? int64 as i -> decimal i | :? decimal as d -> d | _ -> err "TypeMismatch"

let order (a: obj) (b: obj) : int =
    notNull a |> ignore
    notNull b |> ignore
    if isNum a && isNum b then
        match a, b with
        | (:? int64 as x), (:? int64 as y) -> compare x y
        | _ -> Decimal.Compare(decimal' a, decimal' b)
    else
        match a, b with
        | (:? string as x), (:? string as y) -> sign (String.CompareOrdinal(x, y))
        | (:? DateTimeOffset as x), (:? DateTimeOffset as y) -> sign (DateTimeOffset.Compare(x, y))
        | _ -> err "TypeMismatch"

let cmpBy (name: string) (a: obj) (b: obj) : bool =
    match name with
    | "eq" -> eqv a b
    | "ne" -> not (eqv a b)
    | "lt" -> order a b < 0
    | "le" -> order a b <= 0
    | "gt" -> order a b > 0
    | "ge" -> order a b >= 0
    | _ -> err "InvalidArgument"

// ---- format validation (spec/expressions.md section 4.4) ----
/// Custom numeric formats: [prefix] number [suffix]; prefix/suffix are ' ', '-', one '%', or 'quoted text'.
/// number = int [ "." frac ]; int = "#"* "0"* with commas strictly between placeholders; frac = "0"* "#"*.
let checkNumFormat (f: string) =
    let sb = StringBuilder()
    let mutable i = 0
    let mutable percents = 0
    let mutable started = false
    let mutable finished = false
    while i < f.Length do
        let c = f.[i]
        if c = '\'' then
            let j = f.IndexOf('\'', i + 1)
            if j < 0 then err "FormatError"
            if started then finished <- true
            i <- j + 1
        elif c = ' ' || c = '-' then
            if started then finished <- true
            i <- i + 1
        elif c = '%' then
            percents <- percents + 1
            if started then finished <- true
            i <- i + 1
        elif c = '#' || c = '0' || c = '.' || c = ',' then
            if finished then err "FormatError"
            started <- true
            sb.Append c |> ignore
            i <- i + 1
        else err "FormatError"
    if percents > 1 || not started then err "FormatError"
    let num = sb.ToString()
    let ip, fp =
        match num.IndexOf '.' with
        | -1 -> num, None
        | k -> num.Substring(0, k), Some(num.Substring(k + 1))
    if ip.Length = 0 || ip.StartsWith "," || ip.EndsWith "," || ip.Contains ",," then err "FormatError"
    let ipd = ip.Replace(",", "")
    if not (Regex.IsMatch(ipd, "^#*0*$")) || ipd.Length > 28 then err "FormatError"
    match fp with
    | Some p -> if p.Length = 0 || p.Length > 28 || not (Regex.IsMatch(p, "^0*#*$")) then err "FormatError"
    | None -> ()

/// Custom date-time patterns: yyyy MM dd H|HH mm ss f{1,7} zzz, 'quoted', and the literals / : - . , space T.
let checkDtPattern (f: string) =
    let mutable i = 0
    if f.Length = 0 then err "FormatError"
    while i < f.Length do
        let c = f.[i]
        let run =
            let mutable j = i
            while j < f.Length && f.[j] = c do j <- j + 1
            j - i
        match c with
        | 'y' -> (if run <> 4 then err "FormatError"); i <- i + run
        | 'M' | 'd' | 'm' | 's' -> (if run <> 2 then err "FormatError"); i <- i + run
        | 'H' -> (if run > 2 then err "FormatError"); i <- i + run
        | 'f' -> (if run > 7 then err "FormatError"); i <- i + run
        | 'z' -> (if run <> 3 then err "FormatError"); i <- i + run
        | '\'' ->
            let j = f.IndexOf('\'', i + 1)
            if j < 0 then err "FormatError"
            i <- j + 1
        | '/' | ':' | '-' | '.' | ',' | ' ' | 'T' -> i <- i + 1
        | _ -> err "FormatError"

// ---- the Unicode tables the spec pins (section 4.3) ----
let whitespaceList =
    [ 0x0009; 0x000A; 0x000B; 0x000C; 0x000D; 0x0020; 0x0085; 0x00A0; 0x1680 ]
    @ [ 0x2000 .. 0x200A ] @ [ 0x2028; 0x2029; 0x202F; 0x205F; 0x3000 ]
let isSurrogate (i: int) = i >= 0xD800 && i <= 0xDFFF
let upperUnit (c: char) = if Char.IsSurrogate c then c else Char.ToUpperInvariant c
let lowerUnit (c: char) = if Char.IsSurrogate c then c else Char.ToLowerInvariant c
let mapDigest (f: char -> char) =
    let sb = StringBuilder()
    for i in 0..0xFFFF do
        if not (isSurrogate i) then
            let m = int (f (char i))
            if m <> i then sb.Append(sprintf "%04X>%04X\n" i m) |> ignore
    Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(sb.ToString()))).ToLowerInvariant()
let actualWhitespace = [ for i in 0..0xFFFF do if Char.IsWhiteSpace(char i) then yield i ]
if actualWhitespace <> whitespaceList then failwith "the .NET Char.IsWhiteSpace set differs from the set pinned in the spec"
// String.Trim must trim exactly that set
for i in 0..0xFFFF do
    if not (isSurrogate i) then
        let trimmed = ((string (char i)) + "x").Trim() = "x"
        if trimmed <> List.contains i whitespaceList then failwithf "Trim disagrees at U+%04X" i

// ---- reference evaluator ----
let numFormatCulture = inv // numeric custom formats use only '.' ',' and '-': identical in invariant and ja-JP

let rec eval (cul: CultureInfo) (e: JsonNode) : obj =
    match e with
    | null -> null
    | :? JsonValue -> parseLit e
    | :? JsonObject as o ->
        if o.ContainsKey "op" then
            let name = o["op"].GetValue<string>()
            let args = [ for a in o["args"].AsArray() -> a ]
            evalOp cul name args
        elif o.ContainsKey "list" then box [ for a in o["list"].AsArray() -> eval cul a ]
        elif o.ContainsKey "record" then
            box (o["record"].AsObject() |> Seq.map (fun kv -> kv.Key, eval cul kv.Value) |> Map.ofSeq)
        elif o.ContainsKey "$int" then (let t = o["$int"].GetValue<string>()
                  match Int64.TryParse(t, NumberStyles.AllowLeadingSign, inv) with
                  | true, i -> box i
                  | _ -> box (Decimal.Parse(t, NumberStyles.AllowLeadingSign, inv))) // beyond Int64: a decimal value
        elif o.ContainsKey "$number" then box (Decimal.Parse(o["$number"].GetValue<string>(), NumberStyles.Float, inv))
        elif o.ContainsKey "$datetime" then
            box (DateTimeOffset.ParseExact(o["$datetime"].GetValue<string>(), [| "yyyy-MM-ddTHH:mm:ssK"; "yyyy-MM-ddTHH:mm:ss.FFFFFFFK" |], inv, DateTimeStyles.None))
        elif o.ContainsKey "$base64" then box (Convert.FromBase64String(o["$base64"].GetValue<string>()))
        elif o.ContainsKey "$table" then
            let t = o["$table"]
            let cols = [ for c in t["columns"].AsArray() -> c.GetValue<string>() ]
            let rows = [ for r in t["rows"].AsArray() -> [ for c in r.AsArray() -> eval cul c ] ]
            box { Cols = cols; Rows = rows }
        else failwithf "unsupported expression node %s" (o.ToJsonString())
    | _ -> failwith "bad node"

and evalOp (cul: CultureInfo) (name: string) (argNodes: JsonNode list) : obj =
    let ev = eval cul
    // short-circuit and conditional operators
    match name, argNodes with
    | "and", [ a; b ] -> if asBool (ev a) then box (asBool (ev b)) else box false
    | "or", [ a; b ] -> if asBool (ev a) then box true else box (asBool (ev b))
    | "cond", [ c; a; b ] -> if asBool (ev c) then ev a else ev b
    | _ ->
    let args = argNodes |> List.map ev
    let num2 (fi: int64 -> int64 -> int64) (fd: decimal -> decimal -> decimal) a b : obj =
        match notNull a, notNull b with
        | (:? int64 as x), (:? int64 as y) -> guard "Overflow" (fun () -> box (fi x y))
        | _ -> guard "Overflow" (fun () -> box (fd (asDec a) (asDec b)))
    match name, args with
    // ---- arithmetic
    | "add", [ a; b ] -> num2 (fun x y -> Checked.(+) x y) (fun x y -> x + y) a b
    | "sub", [ a; b ] -> num2 (fun x y -> Checked.(-) x y) (fun x y -> x - y) a b
    | "mul", [ a; b ] -> num2 (fun x y -> Checked.(*) x y) (fun x y -> x * y) a b
    | "div", [ a; b ] -> guard "Overflow" (fun () -> box (asDec a / asDec b))
    | "idiv", [ a; b ] -> let x, y = asInt a, asInt b in guard "Overflow" (fun () -> box (x / y))
    | "mod", [ a; b ] -> num2 (fun x y -> x % y) (fun x y -> x % y) a b
    | "neg", [ a ] ->
        (match notNull a with
         | :? int64 as x -> guard "Overflow" (fun () -> box (Checked.(~-) x))
         | _ -> box (-(asDec a)))
    // ---- comparison and logic
    | ("eq" | "ne" | "lt" | "le" | "gt" | "ge"), [ a; b ] -> box (cmpBy name a b)
    | "xor", [ a; b ] -> box (asBool a <> asBool b)
    | "not", [ a ] -> box (not (asBool a))
    | "isNull", [ a ] -> box (isNull a)
    | "coalesce", [ a; b ] -> if isNull a then b else a
    // ---- text
    | "concat", xs -> box (String.Concat(xs |> List.map (fun x -> if isNull x then "" else asStr x)))
    | "text.length", [ s ] -> box (int64 (asStr s).Length)
    | "text.substring", [ s; st; ln ] ->
        let s = asStr s
        let st, ln = asInt32 "IndexOutOfRange" st, asInt32 "IndexOutOfRange" ln
        guard "IndexOutOfRange" (fun () -> box (s.Substring(st, ln)))
    | "text.indexOf", [ s; v ] -> box (int64 ((asStr s).IndexOf(asStr v, StringComparison.Ordinal)))
    | "text.contains", [ s; v ] -> box ((asStr s).Contains(asStr v, StringComparison.Ordinal))
    | "text.startsWith", [ s; v ] -> box ((asStr s).StartsWith(asStr v, StringComparison.Ordinal))
    | "text.endsWith", [ s; v ] -> box ((asStr s).EndsWith(asStr v, StringComparison.Ordinal))
    | "text.replace", [ s; o; n ] -> guard "InvalidArgument" (fun () -> box ((asStr s).Replace(asStr o, asStr n, StringComparison.Ordinal)))
    | "text.trim", [ s ] -> box ((asStr s).Trim())
    | "text.upper", [ s ] -> box (String.map upperUnit (asStr s))
    | "text.lower", [ s ] -> box (String.map lowerUnit (asStr s))
    | "text.split", [ s; sep ] -> box ((asStr s).Split(asStr sep, StringSplitOptions.None) |> Array.map box |> List.ofArray)
    | "text.join", [ sep; l ] -> box (String.Join(asStr sep, asList l |> List.map asStr))
    // ---- conversion and formatting
    | "toString", v :: rest -> toStringOp cul v rest
    | "text", [ v ] -> box (textOf false v)
    | "parseInt", [ s ] ->
        let s = asStr s
        if not (Regex.IsMatch(s, "^[+-]?[0-9]+$")) then err "FormatError"
        guard "Overflow" (fun () -> box (Int64.Parse(s, NumberStyles.AllowLeadingSign, inv)))
    | "parseDecimal", [ s ] ->
        let s = asStr s
        if not (Regex.IsMatch(s, @"^[+-]?(?:[0-9]+(?:,[0-9]+)*(?:\.[0-9]*)?|\.[0-9]+)$")) then err "FormatError"
        guard "Overflow" (fun () -> box (Decimal.Parse(s.Replace(",", ""), NumberStyles.AllowLeadingSign ||| NumberStyles.AllowDecimalPoint, inv)))
    | "parseDateTime", s :: f :: tz -> parseDateTimeOp s f tz
    | "toInt", [ d ] ->
        let d = asDec d
        if d <> Math.Truncate d then err "InvalidArgument"
        if d < -9223372036854775808m || d > 9223372036854775807m then err "Overflow"
        box (int64 d)
    // ---- math
    | "math.round", d :: rest ->
        let d = asDec d
        let digits = match rest with x :: _ -> asInt x | [] -> 0L
        let mode =
            match rest with
            | [ _; m ] -> (match asStr m with "ToEven" -> MidpointRounding.ToEven | "AwayFromZero" -> MidpointRounding.AwayFromZero | _ -> err "InvalidArgument")
            | _ -> MidpointRounding.ToEven
        if digits < 0L || digits > 28L then err "InvalidArgument"
        box (Math.Round(d, int digits, mode))
    | "math.truncate", [ d ] -> box (Math.Truncate(asDec d))
    | "math.floor", [ d ] -> box (Math.Floor(asDec d))
    | "math.ceiling", [ d ] -> box (Math.Ceiling(asDec d))
    | "math.abs", [ a ] ->
        (match notNull a with
         | :? int64 as x -> guard "Overflow" (fun () -> box (Math.Abs x))
         | _ -> box (Math.Abs(asDec a)))
    | ("math.min" | "math.max"), [ a; b ] ->
        (match notNull a, notNull b with
         | (:? int64 as x), (:? int64 as y) -> box (if name = "math.min" then Math.Min(x, y) else Math.Max(x, y))
         | _ -> box (if name = "math.min" then Math.Min(asDec a, asDec b) else Math.Max(asDec a, asDec b)))
    // ---- date and time
    | "date.make", [ y; mo; d; h; mi; s; off ] ->
        let i = asInt32 "InvalidArgument"
        guard "InvalidArgument" (fun () -> box (DateTimeOffset(i y, i mo, i d, i h, i mi, i s, TimeSpan.FromMinutes(float (i off)))))
    | "date.add", [ dt; amount; unit ] ->
        let dt, n = asDto dt, asInt amount
        (match asStr unit with
         | "Years" -> guard "Overflow" (fun () -> box (dt.AddYears(asInt32 "Overflow" amount)))
         | "Months" -> guard "Overflow" (fun () -> box (dt.AddMonths(asInt32 "Overflow" amount)))
         | "Days" -> guard "Overflow" (fun () -> box (dt.AddTicks(Checked.(*) n TimeSpan.TicksPerDay)))
         | "Hours" -> guard "Overflow" (fun () -> box (dt.AddTicks(Checked.(*) n TimeSpan.TicksPerHour)))
         | "Minutes" -> guard "Overflow" (fun () -> box (dt.AddTicks(Checked.(*) n TimeSpan.TicksPerMinute)))
         | "Seconds" -> guard "Overflow" (fun () -> box (dt.AddTicks(Checked.(*) n TimeSpan.TicksPerSecond)))
         | _ -> err "InvalidArgument")
    | "date.diff", [ a; b; unit ] ->
        let a, b = asDto a, asDto b
        let per =
            match asStr unit with
            | "Days" -> TimeSpan.TicksPerDay | "Hours" -> TimeSpan.TicksPerHour
            | "Minutes" -> TimeSpan.TicksPerMinute | "Seconds" -> TimeSpan.TicksPerSecond
            | _ -> err "InvalidArgument"
        box (decimal (a.UtcTicks - b.UtcTicks) / decimal per)
    | "date.part", [ dt; part ] ->
        let dt = asDto dt
        (match asStr part with
         | "Year" -> box (int64 dt.Year) | "Month" -> box (int64 dt.Month) | "Day" -> box (int64 dt.Day)
         | "Hour" -> box (int64 dt.Hour) | "Minute" -> box (int64 dt.Minute) | "Second" -> box (int64 dt.Second)
         | "Millisecond" -> box (int64 dt.Millisecond) | "DayOfWeek" -> box (int64 (int dt.DayOfWeek))
         | "DayOfYear" -> box (int64 dt.DayOfYear) | "OffsetMinutes" -> box (int64 dt.Offset.TotalMinutes)
         | _ -> err "InvalidArgument")
    | "date.date", [ dt ] -> let dt = asDto dt in box (DateTimeOffset(dt.Date, dt.Offset))
    | "date.toOffset", [ dt; off ] ->
        let dt = asDto dt
        guard "InvalidArgument" (fun () -> box (dt.ToOffset(TimeSpan.FromMinutes(float (asInt32 "InvalidArgument" off)))))
    // ---- lists, records, tables
    | "list.count", [ l ] -> box (int64 (asList l).Length)
    | "list.item", [ l; i ] ->
        let l = asList l
        let i = asInt i
        if i < 0L || i >= int64 l.Length then err "IndexOutOfRange" else l.[int i]
    | "list.append", [ l; x ] -> box (asList l @ [ x ])
    | "list.insert", [ l; i; x ] ->
        let l = asList l
        let i = asInt i
        if i < 0L || i > int64 l.Length then err "IndexOutOfRange"
        box (List.take (int i) l @ [ x ] @ List.skip (int i) l)
    | "list.remove", [ l; i ] ->
        let l = asList l
        let i = asInt i
        if i < 0L || i >= int64 l.Length then err "IndexOutOfRange"
        box (List.take (int i) l @ List.skip (int i + 1) l)
    | "list.contains", [ l; x ] -> box (asList l |> List.exists (fun y -> eqv x y))
    | "list.filter", [ l; c; v ] -> let c = asStr c in box (asList l |> List.filter (fun x -> cmpBy c x v))
    | "record.get", [ r; f ] -> (match (asRec r).TryFind(asStr f) with Some v -> v | None -> err "KeyNotFound")
    | "record.has", [ r; f ] -> box ((asRec r).ContainsKey(asStr f))
    | "record.with", [ r; f; v ] -> box ((asRec r).Add(asStr f, v))
    | "table.rowCount", [ t ] -> box (int64 (asTbl t).Rows.Length)
    | "table.columns", [ t ] -> box ((asTbl t).Cols |> List.map box)
    | "table.row", [ t; i ] ->
        let t = asTbl t
        let i = asInt i
        if i < 0L || i >= int64 t.Rows.Length then err "IndexOutOfRange"
        box (List.zip t.Cols t.Rows.[int i] |> Map.ofList)
    | "table.cell", [ t; i; c ] ->
        let t = asTbl t
        let i = asInt i
        if i < 0L || i >= int64 t.Rows.Length then err "IndexOutOfRange"
        (match List.tryFindIndex ((=) (asStr c)) t.Cols with Some k -> t.Rows.[int i].[k] | None -> err "KeyNotFound")
    | "table.addRow", [ t; r ] ->
        let t = asTbl t
        let r = asRec r
        if r |> Map.exists (fun k _ -> not (List.contains k t.Cols)) then err "InvalidArgument"
        box { t with Rows = t.Rows @ [ t.Cols |> List.map (fun c -> match r.TryFind c with Some v -> v | None -> null) ] }
    | "table.column", [ t; c ] ->
        let t = asTbl t
        (match List.tryFindIndex ((=) (asStr c)) t.Cols with
         | Some k -> box (t.Rows |> List.map (fun row -> row.[k]))
         | None -> err "KeyNotFound")
    | "table.rows", [ t ] -> let t = asTbl t in box (t.Rows |> List.map (fun row -> box (List.zip t.Cols row |> Map.ofList)))
    | "table.filter", [ t; c; cmp; v ] ->
        let t = asTbl t
        let cmp = asStr cmp
        (match List.tryFindIndex ((=) (asStr c)) t.Cols with
         | Some k -> box { t with Rows = t.Rows |> List.filter (fun row -> cmpBy cmp row.[k] v) }
         | None -> err "KeyNotFound")
    // ---- bytes
    | "bytes.toBase64", [ b ] -> (match notNull b with :? (byte[]) as b -> box (Convert.ToBase64String b) | _ -> err "TypeMismatch")
    | "bytes.fromBase64", [ s ] ->
        let s = asStr s
        if not (Regex.IsMatch(s, "^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$")) then err "FormatError"
        box (Convert.FromBase64String s)
    | _ -> failwithf "operator %s/%d is not in the reference evaluator" name args.Length

and toStringOp (cul: CultureInfo) (v: obj) (rest: obj list) : obj =
    let fmt = match rest with f :: _ -> Some(asStr f) | [] -> None
    let culArg = match rest with [ _; c ] -> Some(asStr c) | _ -> None
    let useCul =
        match culArg with
        | None -> cul
        | Some "invariant" -> inv
        | Some "ja-JP" -> CultureInfo.GetCultureInfo "ja-JP"
        | Some _ -> err "InvalidArgument"
    match notNull v with
    | :? bool as b -> (if fmt.IsSome then err "InvalidArgument"); box (if b then "True" else "False")
    | :? int64 as i ->
        (match fmt with
         | None -> box (i.ToString(inv))
         | Some f -> checkNumFormat f; box (i.ToString(f, numFormatCulture)))
    | :? decimal as d ->
        (match fmt with
         | None -> box (canonicalDecimal d)
         | Some f -> checkNumFormat f; box (d.ToString(f, numFormatCulture)))
    | :? DateTimeOffset as dt ->
        (match fmt with
         | None | Some "G" -> box (dt.ToString("G", useCul))
         | Some "o" | Some "s" -> box (dt.ToString(fmt.Value, inv))
         | Some f -> checkDtPattern f; box (dt.ToString(f, useCul)))
    | _ -> err "TypeMismatch"

// text(x): total conversion of any data value to a string (spec/expressions.md section 4.4). `nested` is the form used
// inside a list, record or table: strings, datetimes and bytes are quoted, null is "null".
and textOf (nested: bool) (v: obj) : string =
    let quote (s: string) = "\"" + s.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\""
    match v with
    | null -> if nested then "null" else ""
    | :? string as s -> if nested then quote s else s
    | :? bool as b -> if b then "True" else "False"
    | :? int64 as i -> i.ToString(inv)
    | :? decimal as d -> canonicalDecimal d
    | :? DateTimeOffset as dt -> (let t = dt.ToString("o", inv) in if nested then quote t else t)
    | :? (byte[]) as b -> (let t = Convert.ToBase64String b in if nested then quote t else t)
    | :? (obj list) as l -> "[" + String.Join(", ", l |> List.map (textOf true)) + "]"
    | :? Map<string, obj> as m ->
        let keys = m |> Map.toList |> List.map fst |> List.sortWith (fun a b -> String.CompareOrdinal(a, b))
        "{" + String.Join(", ", keys |> List.map (fun k -> quote k + ": " + textOf true m.[k])) + "}"
    | :? Tbl as t ->
        let row (cells: obj list) =
            "{" + String.Join(", ", List.zip t.Cols cells |> List.map (fun (c, x) -> quote c + ": " + textOf true x)) + "}"
        "[" + String.Join(", ", t.Rows |> List.map row) + "]"
    | _ -> err "TypeMismatch"

and parseDateTimeOp (s: obj) (f: obj) (tz: obj list) : obj =
    let s, f = asStr s, asStr f
    checkDtPattern f
    if f.Contains "zzz" then
        if not tz.IsEmpty then err "InvalidArgument"
        guard "Overflow" (fun () -> box (DateTimeOffset.ParseExact(s, f, inv, DateTimeStyles.None)))
    else
        let id = match tz with [ z ] -> asStr z | _ -> err "InvalidArgument"
        let local = guard "Overflow" (fun () -> box (DateTime.ParseExact(s, f, inv, DateTimeStyles.None))) :?> DateTime
        // NOTE: uses the OS zone rules, which a runner MUST NOT do (expressions.md §4.4). The vectors stay in the
        // stable range (UTC, Asia/Tokyo, America/New_York 2024), so the output is unaffected. Do not copy this.
        let zone = try TimeZoneInfo.FindSystemTimeZoneById id with :? TimeZoneNotFoundException -> err "InvalidArgument"
        if zone.IsInvalidTime local || zone.IsAmbiguousTime local then err "InvalidArgument"
        box (DateTimeOffset(local, zone.GetUtcOffset local))

// ---- cases: an id, a flowir expression, an optional culture ----
let op name (args: JsonNode list) : JsonNode =
    JsonObject(dict [ "op", (JsonValue.Create(name: string) :> JsonNode); "args", (JsonArray(Array.ofList args) :> JsonNode) ]) :> JsonNode
let L (v: obj) : JsonNode = lit v
let list (xs: JsonNode list) : JsonNode = JsonObject(dict [ "list", (JsonArray(Array.ofList xs) :> JsonNode) ]) :> JsonNode
let record (kv: (string * JsonNode) list) : JsonNode =
    let o = JsonObject()
    for k, v in kv do o[k] <- v
    JsonObject(dict [ "record", (o :> JsonNode) ]) :> JsonNode
let table (cols: string list) (rows: JsonNode list list) : JsonNode =
    let rs = JsonArray()
    for r in rows do rs.Add(JsonArray(r |> Array.ofList))
    let t = JsonObject()
    t["columns"] <- JsonArray(cols |> List.map (fun c -> JsonValue.Create(c) :> JsonNode) |> Array.ofList)
    t["rows"] <- rs
    JsonObject(dict [ "$table", (t :> JsonNode) ]) :> JsonNode

let d (s: string) = Decimal.Parse(s, NumberStyles.Float, inv)
let dto y m dd h mi s (offMin: int) = DateTimeOffset(y, m, dd, h, mi, s, TimeSpan.FromMinutes(float offMin))
let utc y m dd h mi s = dto y m dd h mi s 0
let I (i: int64) = L i
let S (s: string) = L s
let maxDec = d "79228162514264337593543950335"
let minI = Int64.MinValue
let maxI = Int64.MaxValue

type Case = { Id: string; Expr: JsonNode; Culture: string option }
let case id expr = { Id = id; Expr = expr; Culture = None }
let caseJa id expr = { Id = id; Expr = expr; Culture = Some "ja-JP" }
let toStr v = op "toString" [ v ]
let toStrF v f = op "toString" [ v; S f ]
let joinPipe l = op "text.join" [ S "|"; l ]

let cases = [
    // ---- arithmetic: int64
    case "add.intInt" (op "add" [ I 1L; I 2L ])
    case "add.overflow" (op "add" [ I maxI; I 1L ])
    case "sub.overflow" (op "sub" [ I minI; I 1L ])
    case "mul.overflow" (op "mul" [ I maxI; I 2L ])
    case "neg.minValue" (op "neg" [ I minI ])
    case "abs.minValue" (op "math.abs" [ I minI ])
    case "idiv.truncates" (op "idiv" [ I -7L; I 2L ])
    case "idiv.minValueByMinusOne" (op "idiv" [ I minI; I -1L ])
    case "idiv.byZero" (op "idiv" [ I 1L; I 0L ])
    case "idiv.decimalArgument" (op "idiv" [ L (d "1.5"); I 1L ])
    case "mod.signOfDividend" (op "mod" [ I -7L; I 3L ])
    case "mod.minValueByMinusOne" (op "mod" [ I minI; I -1L ])
    case "mod.byZero" (op "mod" [ I 1L; I 0L ])
    case "mod.decimalSignOfDividend" (op "mod" [ L (d "-7.5"); I 2L ])
    // ---- arithmetic: decimal (96-bit coefficient, scale 0..28, round half to even, overflow)
    case "add.intDecimal" (op "add" [ I 1L; L (d "0.5") ])
    case "mul.decimalIntegralResult" (op "mul" [ L (d "1.5"); I 2L ])
    case "div.intsGiveDecimal" (op "div" [ I 7L; I 2L ])
    case "div.oneThird" (op "div" [ I 1L; I 3L ])
    case "div.twoThirdsRoundsUp" (op "div" [ I 2L; I 3L ])
    case "div.tenThirds29Digits" (op "div" [ I 10L; I 3L ])
    case "div.hundredThirds" (op "div" [ I 100L; I 3L ])
    case "div.bigNumerator" (op "div" [ L maxDec; I 3L ])
    case "div.tieToEvenDown" (op "div" [ L (d "0.0000000000000000000000000001"); I 2L ])
    case "div.tieToEvenUp" (op "div" [ L (d "0.0000000000000000000000000003"); I 2L ])
    case "div.byZero" (op "div" [ I 1L; I 0L ])
    case "mul.tieToEvenDown" (op "mul" [ L (d "0.0000000000000000000000000001"); L (d "0.5") ])
    case "mul.tieToEvenUp" (op "mul" [ L (d "0.0000000000000000000000000003"); L (d "0.5") ])
    case "mul.digitsBeyond28" (op "mul" [ L (d "0.1234567890123456789012345678"); L (d "0.1234567890123456789012345678") ])
    case "mul.decimalOverflow" (op "mul" [ L maxDec; I 2L ])
    case "add.maxPlusOne" (op "add" [ L maxDec; I 1L ])
    case "add.maxPlusTieOdd" (op "add" [ L maxDec; L (d "0.5") ])
    case "add.maxPlusBelowTie" (op "add" [ L maxDec; L (d "0.4") ])
    case "sub.minMinusOne" (op "sub" [ op "neg" [ L maxDec ]; I 1L ])
    case "add.tieToEven" (op "add" [ L (d "7922816251426433759354395033.4"); L (d "0.5") ])
    case "neg.decimal" (op "neg" [ L (d "1.5") ])
    // ---- comparison and logic
    case "eq.datetimeIgnoresOffset" (op "eq" [ L (dto 2024 1 1 9 0 0 540); L (utc 2024 1 1 0 0 0) ])
    case "eq.intDecimal" (op "eq" [ I 1L; op "mul" [ L (d "0.5"); I 2L ] ])
    case "eq.stringIsOrdinal" (op "eq" [ S "a"; S "A" ])
    case "eq.mixedTypesFalse" (op "eq" [ S "1"; I 1L ])
    case "eq.boolInt" (op "eq" [ L true; I 1L ])
    case "eq.nullNull" (op "eq" [ L null; L null ])
    case "eq.nullInt" (op "eq" [ L null; I 0L ])
    case "eq.listsMismatch" (op "eq" [ list [ I 1L ]; list [ I 1L ] ])
    case "eq.listVsInt" (op "eq" [ list [ I 1L ]; I 1L ])
    case "ne.mixedTypesTrue" (op "ne" [ S "1"; I 1L ])
    case "lt.ordinal" (op "lt" [ S "B"; S "a" ])
    case "lt.mixedTypes" (op "lt" [ S "1"; I 2L ])
    case "lt.null" (op "lt" [ L null; I 2L ])
    case "lt.datetimeByInstant" (op "lt" [ L (dto 2024 1 1 9 0 0 540); L (utc 2024 1 1 1 0 0) ])
    case "add.null" (op "add" [ I 1L; L null ])
    case "and.shortCircuit" (op "and" [ L false; op "idiv" [ I 1L; I 0L ] ])
    case "or.shortCircuit" (op "or" [ L true; op "idiv" [ I 1L; I 0L ] ])
    case "cond.onlyChosenBranch" (op "cond" [ L true; I 1L; op "idiv" [ I 1L; I 0L ] ])
    case "coalesce.first" (op "coalesce" [ L null; S "x" ])
    // ---- rounding
    case "round.toEvenDown" (op "math.round" [ L (d "2.5") ])
    case "round.toEvenUp" (op "math.round" [ L (d "3.5") ])
    case "round.negativeToEven" (op "math.round" [ L (d "-2.5") ])
    case "round.awayFromZero" (op "math.round" [ L (d "2.5"); I 0L; S "AwayFromZero" ])
    case "round.negativeAwayFromZero" (op "math.round" [ L (d "-2.5"); I 0L; S "AwayFromZero" ])
    case "round.digits" (op "math.round" [ L (d "1.005"); I 2L ])
    case "round.digits28" (op "math.round" [ L (d "0.12345678901234567890123456785"); I 28L ])
    case "round.digits29" (op "math.round" [ L (d "1.5"); I 29L ])
    case "round.digitsNegative" (op "math.round" [ L (d "15"); I -1L ])
    case "round.badMode" (op "math.round" [ L (d "1.5"); I 0L; S "Up" ])
    case "floor.negative" (op "math.floor" [ L (d "-2.5") ])
    case "ceiling.negative" (op "math.ceiling" [ L (d "-2.5") ])
    case "truncate.negative" (op "math.truncate" [ L (d "-2.5") ])
    case "abs.decimal" (op "math.abs" [ L (d "-2.5") ])
    case "min.mixed" (op "math.min" [ I 2L; L (d "2.5") ])
    case "max.ints" (op "math.max" [ I 2L; I 3L ])
    // ---- text
    case "text.length.surrogatePair" (op "text.length" [ S "a\U0001F600" ])
    case "text.substring.ok" (op "text.substring" [ S "flowir"; I 1L; I 3L ])
    case "text.substring.outOfRange" (op "text.substring" [ S "abc"; I 2L; I 5L ])
    case "text.substring.negative" (op "text.substring" [ S "abc"; I -1L; I 1L ])
    case "text.substring.splitsPair" (op "text.length" [ op "text.substring" [ S "a\U0001F600"; I 1L; I 1L ] ])
    case "text.indexOf.ordinal" (op "text.indexOf" [ S "Straße"; S "ss" ])
    case "text.indexOf.empty" (op "text.indexOf" [ S "ab"; S "" ])
    case "text.contains.empty" (op "text.contains" [ S "ab"; S "" ])
    case "text.replace.ordinal" (op "text.replace" [ S "aAa"; S "a"; S "b" ])
    case "text.replace.emptyOld" (op "text.replace" [ S "abc"; S ""; S "x" ])
    case "text.trim.unicodeSpace" (op "text.trim" [ S "　 x \t" ])
    case "text.trim.nextLine" (op "text.length" [ op "text.trim" [ S "\u0085x " ] ])
    case "text.trim.separatorControlNotSpace" (op "text.length" [ op "text.trim" [ S "\u001Cx\u001F" ] ])
    case "text.trim.zeroWidthNotSpace" (op "text.length" [ op "text.trim" [ S "​x﻿" ] ])
    case "text.trim.mongolianVowelSeparatorNotSpace" (op "text.length" [ op "text.trim" [ S "᠎x" ] ])
    case "text.upper.ascii" (op "text.upper" [ S "abcXYZ" ])
    case "text.upper.sharpSUnchanged" (op "text.upper" [ S "Straße" ])
    case "text.upper.ligatureUnchanged" (op "text.upper" [ S "ﬁ" ])
    case "text.upper.dotlessIUnchanged" (op "text.upper" [ S "ı" ])
    case "text.upper.titlecase" (op "text.upper" [ S "ǅ" ])
    case "text.upper.finalSigma" (op "text.upper" [ S "ς" ])
    case "text.upper.greekAndCyrillic" (op "text.upper" [ S "ωдé" ])
    case "text.upper.supplementaryUnchanged" (op "text.upper" [ S "\U00010428" ])
    case "text.lower.dottedIUnchanged" (op "text.lower" [ S "İ" ])
    case "text.lower.titlecase" (op "text.lower" [ S "ǅ" ])
    case "text.lower.sigmaHasNoContext" (op "text.lower" [ S "ΑΣ" ])
    case "text.lower.ascii" (op "text.lower" [ S "ABCxyz" ])
    case "text.split.keepsEmpty" (op "text.length" [ joinPipe (op "text.split" [ S "a,,b"; S "," ]) ])
    case "text.split.emptySeparator" (joinPipe (op "text.split" [ S "abc"; S "" ]))
    case "text.split.emptySeparatorCount" (op "list.count" [ op "text.split" [ S "abc"; S "" ] ])
    case "text.split.emptyString" (op "list.count" [ op "text.split" [ S ""; S "," ] ])
    case "text.split.multiCharSeparator" (joinPipe (op "text.split" [ S "a--b-c"; S "--" ]))
    case "text.join.empty" (op "text.length" [ joinPipe (list []) ])
    case "text.join.nonString" (joinPipe (list [ S "a"; I 1L ]))
    case "concat.nullCountsAsEmpty" (op "concat" [ S "a"; L null; S "b" ])
    // ---- conversion and formatting: numbers
    case "toString.decimalCanonical" (toStr (op "mul" [ L (d "1.5"); I 2L ]))
    case "toString.decimalBeyondInt64" (toStr (op "add" [ L maxDec; L (d "0.4") ]))
    case "toString.bool" (toStr (L true))
    case "toString.boolWithFormat" (toStrF (L true) "0")
    case "toString.null" (toStr (L null))
    caseJa "toString.intGroupedJa" (toStrF (I 1234567L) "#,##0")
    case "toString.intGroupedInvariant" (toStrF (I 1234567L) "#,##0")
    case "toString.intMinValueGrouped" (toStrF (I minI) "#,##0")
    case "toString.intPadded" (toStrF (I 5L) "0000")
    case "toString.intFraction" (toStrF (I 5L) "0.00")
    case "toString.format.halfAwayFromZero" (toStrF (L (d "2.5")) "0")
    case "toString.format.halfAwayFromZeroNegative" (toStrF (L (d "-2.5")) "0")
    case "toString.format.halfAwayFromZeroFraction" (toStrF (L (d "0.125")) "0.00")
    case "toString.format.binaryLookingTie" (toStrF (L (d "1.005")) "0.00")
    case "toString.format.tenthsTie" (toStrF (L (d "0.25")) "0.0")
    case "toString.format.roundsToZeroHasNoSign" (toStrF (L (d "-0.001")) "0.00")
    case "toString.format.optionalDigitsOfZero" (toStrF (L (d "0.0")) "#.##")
    case "toString.format.optionalIntegerDigit" (toStrF (L (d "0.5")) "#.##")
    case "toString.format.optionalFractionDigits" (toStrF (L (d "1.5")) "0.0#")
    case "toString.format.percent" (toStrF (L (d "0.256")) "0.0%")
    case "toString.format.quotedLiteral" (toStrF (L (d "1234.5")) "'JPY' #,##0")
    case "toString.format.grouping" (toStrF (L (d "1234567.891")) "#,##0.00")
    case "toString.format.maxDecimal" (toStrF (L maxDec) "0.00")
    case "toString.format.standardRejected" (toStrF (L (d "1.5")) "E2")
    case "toString.format.sectionRejected" (toStrF (L (d "1.5")) "0;0")
    case "toString.format.scalingCommaRejected" (toStrF (I 5000L) "#,##0,")
    case "toString.format.twoPointsRejected" (toStrF (L (d "1.5")) "0.0.0")
    case "toString.format.hashAfterZeroRejected" (toStrF (I 5L) "0#")
    case "toString.format.exponentRejected" (toStrF (L (d "1.5")) "0.0E+0")
    case "toString.format.emptyRejected" (toStrF (I 5L) "")
    case "toString.format.letterRejected" (toStrF (I 5L) "0 USD")
    // ---- conversion and formatting: datetime
    case "toString.dateDefaultInvariant" (toStr (L (dto 2024 2 29 9 5 7 540)))
    caseJa "toString.dateDefaultJa" (toStr (L (dto 2024 2 29 9 5 7 540)))
    case "toString.dateGInvariantPattern" (toStrF (L (dto 2024 2 29 9 5 7 540)) "MM/dd/yyyy HH:mm:ss")
    caseJa "toString.dateGJaPattern" (toStrF (L (dto 2024 2 29 9 5 7 540)) "yyyy/MM/dd H:mm:ss")
    caseJa "toString.dateGJaExplicit" (toStrF (L (dto 2024 2 29 9 5 7 540)) "G")
    case "toString.dateGInvariantExplicit" (toStrF (L (dto 2024 2 29 9 5 7 540)) "G")
    caseJa "toString.dateCustomJa" (toStrF (L (dto 2024 2 29 13 5 0 540)) "yyyy/MM/dd HH:mm")
    case "toString.dateRoundTrip" (toStrF (L (dto 2024 2 29 13 5 7 540)) "o")
    case "toString.dateRoundTripUtc" (toStrF (L (utc 2024 2 29 13 5 7)) "o")
    case "toString.dateRoundTripNegativeOffset" (toStrF (L (dto 2024 2 29 13 5 7 -330)) "o")
    case "toString.dateSortable" (toStrF (L (dto 2024 2 29 13 5 7 540)) "s")
    case "toString.dateOffsetSpecifier" (toStrF (L (dto 2024 2 29 13 5 7 540)) "yyyy-MM-ddTHH:mm:sszzz")
    case "toString.dateOffsetSpecifierUtc" (toStrF (L (utc 2024 2 29 13 5 7)) "yyyy-MM-ddTHH:mm:sszzz")
    case "toString.dateFraction" (toStrF (L (dto 2024 2 29 13 5 7 0 |> fun x -> x.AddTicks 1230000L)) "HH:mm:ss.fff")
    case "toString.dateQuoted" (toStrF (L (dto 2024 2 29 13 5 7 540)) "yyyy'年'MM'月'dd'日'")
    case "toString.dateUniversalRejected" (toStrF (L (dto 2024 2 29 13 5 7 540)) "u")
    case "toString.dateLongRejected" (toStrF (L (dto 2024 2 29 13 5 7 540)) "D")
    case "toString.dateKindRejected" (toStrF (L (dto 2024 2 29 13 5 7 540)) "yyyy-MM-ddK")
    case "toString.dateShortYearRejected" (toStrF (L (dto 2024 2 29 13 5 7 540)) "yy/MM/dd")
    case "toString.dateMonthNameRejected" (toStrF (L (dto 2024 2 29 13 5 7 540)) "MMM")
    case "toString.dateEmptyRejected" (toStrF (L (dto 2024 2 29 13 5 7 540)) "")
    // ---- text(x): total conversion of any value
    case "text.string" (op "text" [ S "a\"b\\c" ])
    case "text.null" (op "text" [ L null ])
    case "text.boolTrue" (op "text" [ L true ])
    case "text.boolFalse" (op "text" [ L false ])
    case "text.int" (op "text" [ I -42L ])
    case "text.intMinValue" (op "text" [ I minI ])
    case "text.decimalTrailingZeros" (op "text" [ L (d "1.500") ])
    case "text.decimalIntegral" (op "text" [ L (d "3.0") ])
    case "text.decimalMax" (op "text" [ L maxDec ])
    case "text.decimalSmall" (op "text" [ L (d "-0.0000000000000000000000000001") ])
    case "text.datetime" (op "text" [ L (dto 2024 2 29 9 5 7 540) ])
    case "text.datetimeUtcFraction" (op "text" [ L (utc 2024 2 29 13 5 7 |> fun x -> x.AddTicks 1230000L) ])
    case "text.datetimeNegativeOffset" (op "text" [ L (dto 2024 2 29 13 5 7 -330) ])
    caseJa "text.datetimeJaCultureIgnored" (op "text" [ L (dto 2024 2 29 9 5 7 540) ])
    case "text.bytes" (op "text" [ L ([| 1uy; 2uy; 255uy |]) ])
    case "text.listEmpty" (op "text" [ list [] ])
    case "text.listMixed" (op "text" [ list [ I 1L; S "a,b"; L true; L null; L (d "1.50") ] ])
    case "text.listNested" (op "text" [ list [ list [ I 1L ]; list [] ] ])
    case "text.listQuoting" (op "text" [ list [ S "say \"hi\" \\ now" ] ])
    case "text.listDatetimeAndBytes" (op "text" [ list [ L (utc 2024 2 29 13 5 7); L ([| 0uy |]) ] ])
    case "text.recordSortedByName" (op "text" [ record [ "b", I 2L; "a", S "x"; "B", I 3L ] ])
    case "text.recordEmpty" (op "text" [ record [] ])
    case "text.recordNested" (op "text" [ record [ "k", list [ I 1L; L null ]; "r", record [ "z", L false ] ] ])
    case "text.tableColumnOrder" (op "text" [ table [ "b"; "a" ] [ [ I 1L; S "x" ]; [ L null; L (d "2.5") ] ] ])
    case "text.tableNoRows" (op "text" [ table [ "a" ] [] ])
    case "text.concatOfInterpolation" (op "concat" [ S "row "; op "text" [ I 3L ]; S "/"; op "text" [ L null ] ])
    // ---- parsing
    case "parseInt.plus" (op "parseInt" [ S "+5" ])
    case "parseInt.format" (op "parseInt" [ S "12a" ])
    case "parseInt.whitespace" (op "parseInt" [ S " 1" ])
    case "parseInt.grouping" (op "parseInt" [ S "1,234" ])
    case "parseInt.trailingSign" (op "parseInt" [ S "5-" ])
    case "parseInt.overflow" (op "parseInt" [ S "9223372036854775808" ])
    case "parseInt.minValue" (op "parseInt" [ S "-9223372036854775808" ])
    case "parseInt.empty" (op "parseInt" [ S "" ])
    case "parseDecimal.invariant" (op "parseDecimal" [ S "-1,234.50" ])
    case "parseDecimal.plain" (op "parseDecimal" [ S "+1.5" ])
    case "parseDecimal.noIntegerDigits" (op "parseDecimal" [ S ".5" ])
    case "parseDecimal.noFractionDigits" (op "parseDecimal" [ S "5." ])
    case "parseDecimal.trailingSign" (op "parseDecimal" [ S "1.5-" ])
    case "parseDecimal.whitespace" (op "parseDecimal" [ S " 1" ])
    case "parseDecimal.exponent" (op "parseDecimal" [ S "1e3" ])
    case "parseDecimal.doubleComma" (op "parseDecimal" [ S "1,,2" ])
    case "parseDecimal.leadingComma" (op "parseDecimal" [ S ",1" ])
    case "parseDecimal.trailingComma" (op "parseDecimal" [ S "1," ])
    case "parseDecimal.commaBeforePoint" (op "parseDecimal" [ S "1,.5" ])
    case "parseDecimal.irregularGroups" (op "parseDecimal" [ S "1,23,4" ])
    case "parseDecimal.signOnly" (op "parseDecimal" [ S "-" ])
    case "parseDecimal.empty" (op "parseDecimal" [ S "" ])
    case "parseDecimal.tieToEvenDown" (op "parseDecimal" [ S "0.12345678901234567890123456785" ])
    case "parseDecimal.tieToEvenUp" (op "parseDecimal" [ S "0.12345678901234567890123456775" ])
    case "parseDecimal.aboveTie" (op "parseDecimal" [ S "0.1234567890123456789012345678501" ])
    case "parseDecimal.tinyTieToZero" (op "parseDecimal" [ S "0.00000000000000000000000000005" ])
    case "parseDecimal.tinyTieToTwo" (op "parseDecimal" [ S "0.00000000000000000000000000015" ])
    case "parseDecimal.max" (op "parseDecimal" [ S "79228162514264337593543950335" ])
    case "parseDecimal.overflow" (op "parseDecimal" [ S "79228162514264337593543950336" ])
    case "parseDecimal.overflowTie" (op "parseDecimal" [ S "79228162514264337593543950335.5" ])
    case "parseDecimal.bigIntegerPartDropsFraction" (op "parseDecimal" [ S "7922816251426433759354395033.45" ])
    case "parseDateTime.withOffset" (op "parseDateTime" [ S "2024-01-01T00:00:00+09:00"; S "yyyy-MM-ddTHH:mm:sszzz" ])
    case "parseDateTime.utcLetterRejected" (op "parseDateTime" [ S "2024-01-01T00:00:00Z"; S "yyyy-MM-ddTHH:mm:sszzz" ])
    case "parseDateTime.withZone" (op "parseDateTime" [ S "2024/01/31"; S "yyyy/MM/dd"; S "Asia/Tokyo" ])
    case "parseDateTime.withUtcZone" (op "parseDateTime" [ S "2024/01/31 10:20:30"; S "yyyy/MM/dd HH:mm:ss"; S "UTC" ])
    case "parseDateTime.fraction" (op "parseDateTime" [ S "10:20:30.123"; S "HH:mm:ss.fff"; S "UTC" ] |> fun _ -> op "parseDateTime" [ S "2024-01-01 10:20:30.123"; S "yyyy-MM-dd HH:mm:ss.fff"; S "UTC" ])
    case "parseDateTime.singleDigitHour" (op "parseDateTime" [ S "2024-01-01 9:05"; S "yyyy-MM-dd H:mm"; S "Asia/Tokyo" ])
    case "parseDateTime.twoDigitHourForSingleH" (op "parseDateTime" [ S "2024-01-01 09:05"; S "yyyy-MM-dd H:mm"; S "Asia/Tokyo" ])
    case "parseDateTime.noZone" (op "parseDateTime" [ S "2024/01/31"; S "yyyy/MM/dd" ])
    case "parseDateTime.zoneAndOffset" (op "parseDateTime" [ S "2024-01-01T00:00:00+09:00"; S "yyyy-MM-ddTHH:mm:sszzz"; S "Asia/Tokyo" ])
    case "parseDateTime.unknownZone" (op "parseDateTime" [ S "2024/01/31"; S "yyyy/MM/dd"; S "Nowhere/City" ])
    case "parseDateTime.ambiguousLocalTime" (op "parseDateTime" [ S "2024/11/03 01:30"; S "yyyy/MM/dd HH:mm"; S "America/New_York" ])
    case "parseDateTime.nonexistentLocalTime" (op "parseDateTime" [ S "2024/03/10 02:30"; S "yyyy/MM/dd HH:mm"; S "America/New_York" ])
    case "parseDateTime.summerOffset" (op "parseDateTime" [ S "2024/07/01 12:00"; S "yyyy/MM/dd HH:mm"; S "America/New_York" ])
    case "parseDateTime.shortMonth" (op "parseDateTime" [ S "2024-1-1"; S "yyyy-MM-dd"; S "UTC" ])
    case "parseDateTime.leadingSpace" (op "parseDateTime" [ S " 2024-01-01"; S "yyyy-MM-dd"; S "UTC" ])
    case "parseDateTime.invalidDay" (op "parseDateTime" [ S "2023-02-29"; S "yyyy-MM-dd"; S "UTC" ])
    case "parseDateTime.standardFormatRejected" (op "parseDateTime" [ S "2024-01-01T00:00:00.0000000+09:00"; S "o" ])
    case "parseDateTime.unknownSpecifierRejected" (op "parseDateTime" [ S "24"; S "yy"; S "UTC" ])
    case "toInt.integral" (op "toInt" [ op "mul" [ L (d "1.5"); I 2L ] ])
    case "toInt.fraction" (op "toInt" [ L (d "2.5") ])
    case "toInt.outOfRange" (op "toInt" [ op "mul" [ op "add" [ I maxI; L (d "0.5") ]; I 2L ] ])
    case "toInt.minValue" (op "toInt" [ op "sub" [ op "neg" [ I maxI ]; I 1L ] ])
    // ---- dates
    case "date.make.ok" (op "date.make" [ I 2024L; I 2L; I 29L; I 13L; I 5L; I 7L; I 540L ])
    case "date.make.invalid" (op "date.make" [ I 2023L; I 2L; I 29L; I 0L; I 0L; I 0L; I 0L ])
    case "date.make.monthOutOfRange" (op "date.make" [ I 2024L; I 13L; I 1L; I 0L; I 0L; I 0L; I 0L ])
    case "date.make.offsetTooLarge" (op "date.make" [ I 2024L; I 1L; I 1L; I 0L; I 0L; I 0L; I 841L ])
    case "date.make.utcBeforeYearOne" (op "date.make" [ I 1L; I 1L; I 1L; I 0L; I 0L; I 0L; I 540L ])
    case "date.make.negativeOffset" (op "date.make" [ I 2024L; I 1L; I 1L; I 0L; I 0L; I 0L; I -330L ])
    case "date.add.monthEnd" (op "date.add" [ L (dto 2024 1 31 0 0 0 540); I 1L; S "Months" ])
    case "date.add.leapDayPlusYear" (op "date.add" [ L (dto 2024 2 29 0 0 0 0); I 1L; S "Years" ])
    case "date.add.negativeMonths" (op "date.add" [ L (dto 2024 3 31 0 0 0 0); I -1L; S "Months" ])
    case "date.add.seconds" (op "date.add" [ L (dto 2024 1 1 0 0 0 540); I 90L; S "Seconds" ])
    case "date.add.daysKeepsOffset" (op "date.add" [ L (dto 2024 1 1 0 0 0 540); I 1L; S "Days" ])
    case "date.add.pastYear9999" (op "date.add" [ L (utc 9999 12 31 0 0 0); I 1L; S "Years" ])
    case "date.add.ticksOverflow" (op "date.add" [ L (utc 2024 1 1 0 0 0); I maxI; S "Days" ])
    case "date.add.unknownUnit" (op "date.add" [ L (utc 2024 1 1 0 0 0); I 1L; S "Weeks" ])
    case "date.add.monthsOutOfInt32" (op "date.add" [ L (utc 2024 1 1 0 0 0); I 4294967296L; S "Months" ])
    case "date.diff.hoursFraction" (op "date.diff" [ L (utc 2024 1 1 1 30 0); L (utc 2024 1 1 0 0 0); S "Hours" ])
    case "date.diff.acrossOffsets" (op "date.diff" [ L (dto 2024 1 1 9 0 0 540); L (utc 2024 1 1 0 0 0); S "Seconds" ])
    case "date.diff.negative" (op "date.diff" [ L (utc 2024 1 1 0 0 0); L (utc 2024 1 2 12 0 0); S "Days" ])
    case "date.diff.months" (op "date.diff" [ L (utc 2024 3 1 0 0 0); L (utc 2024 1 1 0 0 0); S "Months" ])
    case "date.part.dayOfWeek" (op "date.part" [ L (dto 2024 2 29 0 0 0 0); S "DayOfWeek" ])
    case "date.part.sundayIsZero" (op "date.part" [ L (dto 2024 3 3 0 0 0 0); S "DayOfWeek" ])
    case "date.part.usesLocalClock" (op "date.part" [ L (dto 2024 1 1 0 30 0 540); S "Day" ])
    case "date.part.dayOfYear" (op "date.part" [ L (utc 2024 12 31 0 0 0); S "DayOfYear" ])
    case "date.part.offsetMinutes" (op "date.part" [ L (dto 2024 1 1 0 0 0 -330); S "OffsetMinutes" ])
    case "date.part.millisecond" (op "date.part" [ L (dto 2024 1 1 0 0 0 0 |> fun x -> x.AddTicks 1234567L); S "Millisecond" ])
    case "date.date.keepsOffset" (op "date.date" [ L (dto 2024 2 29 13 5 7 540) ])
    case "date.toOffset.sameInstant" (op "date.toOffset" [ L (dto 2024 1 1 0 30 0 540); I 0L ])
    case "date.toOffset.tooLarge" (op "date.toOffset" [ L (utc 2024 1 1 0 0 0); I 900L ])
    // ---- lists, records, tables
    case "list.count.literal" (op "list.count" [ list [ I 1L; S "a"; L null ] ])
    case "list.item.ok" (op "list.item" [ list [ I 1L; I 2L ]; I 1L ])
    case "list.item.outOfRange" (op "list.item" [ list [ I 1L ]; I 1L ])
    case "list.item.negative" (op "list.item" [ list [ I 1L ]; I -1L ])
    case "list.append.ok" (joinPipe (op "list.append" [ list [ S "a" ]; S "b" ]))
    case "list.insert.front" (joinPipe (op "list.insert" [ list [ S "b" ]; I 0L; S "a" ]))
    case "list.insert.atCount" (joinPipe (op "list.insert" [ list [ S "a" ]; I 1L; S "b" ]))
    case "list.insert.pastCount" (joinPipe (op "list.insert" [ list [ S "a" ]; I 2L; S "b" ]))
    case "list.remove.middle" (joinPipe (op "list.remove" [ list [ S "a"; S "b"; S "c" ]; I 1L ]))
    case "list.remove.atCount" (joinPipe (op "list.remove" [ list [ S "a" ]; I 1L ]))
    case "list.contains.byEq" (op "list.contains" [ list [ I 1L; S "x" ]; op "mul" [ L (d "0.5"); I 2L ] ])
    case "list.contains.mixedFalse" (op "list.contains" [ list [ S "1" ]; I 1L ])
    case "list.filter.lt" (op "list.count" [ op "list.filter" [ list [ I 1L; I 5L; I 3L ]; S "lt"; I 4L ] ])
    case "list.filter.eqKeepsOrder" (joinPipe (op "list.filter" [ list [ S "a"; S "b"; S "a" ]; S "eq"; S "a" ]))
    case "list.filter.mixedTypesOrdered" (op "list.filter" [ list [ I 1L; S "a" ]; S "lt"; I 4L ])
    case "list.filter.unknownComparison" (op "list.filter" [ list [ I 1L ]; S "like"; I 4L ])
    case "record.get.ok" (op "record.get" [ record [ "a", I 1L ]; S "a" ])
    case "record.get.missing" (op "record.get" [ record [ "a", I 1L ]; S "b" ])
    case "record.with.replaces" (op "record.get" [ op "record.with" [ record [ "a", I 1L ]; S "a"; I 2L ]; S "a" ])
    case "record.has.false" (op "record.has" [ record [ "a", I 1L ]; S "b" ])
    case "table.rowCount.ok" (op "table.rowCount" [ table [ "a"; "b" ] [ [ I 1L; S "x" ]; [ I 2L; S "y" ] ] ])
    case "table.cell.ok" (op "table.cell" [ table [ "a"; "b" ] [ [ I 1L; S "x" ]; [ I 2L; S "y" ] ]; I 1L; S "b" ])
    case "table.cell.missingColumn" (op "table.cell" [ table [ "a" ] [ [ I 1L ] ]; I 0L; S "z" ])
    case "table.cell.rowOutOfRange" (op "table.cell" [ table [ "a" ] [ [ I 1L ] ]; I 1L; S "a" ])
    case "table.addRow.missingFieldIsNull" (op "table.cell" [ op "table.addRow" [ table [ "a"; "b" ] []; record [ "a", I 1L ] ]; I 0L; S "b" ])
    case "table.addRow.unknownColumn" (op "table.addRow" [ table [ "a" ] []; record [ "z", I 1L ] ])
    case "table.column.ok" (joinPipe (op "table.column" [ table [ "a"; "b" ] [ [ S "x"; S "1" ]; [ S "y"; S "2" ] ]; S "b" ]))
    case "table.column.missing" (op "table.column" [ table [ "a" ] []; S "z" ])
    case "table.rows.ok" (op "record.get" [ op "list.item" [ op "table.rows" [ table [ "a" ] [ [ I 7L ]; [ I 8L ] ] ]; I 1L ]; S "a" ])
    case "table.filter.ge" (op "table.rowCount" [ op "table.filter" [ table [ "n" ] [ [ I 1L ]; [ I 5L ]; [ I 9L ] ]; S "n"; S "ge"; I 5L ] ])
    case "table.filter.nullCellOrdered" (op "table.filter" [ table [ "n" ] [ [ L null ] ]; S "n"; S "gt"; I 5L ])
    case "table.filter.nullCellEq" (op "table.rowCount" [ op "table.filter" [ table [ "n" ] [ [ L null ]; [ I 1L ] ]; S "n"; S "eq"; L null ] ])
    // ---- bytes
    case "bytes.toBase64.ok" (op "bytes.toBase64" [ L (Convert.FromBase64String "AQID") ])
    case "bytes.fromBase64.ok" (op "bytes.fromBase64" [ S "AQI=" ])
    case "bytes.fromBase64.missingPadding" (op "bytes.fromBase64" [ S "AQI" ])
    case "bytes.fromBase64.whitespace" (op "bytes.fromBase64" [ S "A Q I=" ])
    case "bytes.fromBase64.urlAlphabet" (op "bytes.fromBase64" [ S "-_8=" ])
]

// ---- informational: the BCL member each operator is defined by ----
let bclOf (e: JsonNode) =
    match e with
    | :? JsonObject as o when o.ContainsKey "op" ->
        (match o["op"].GetValue<string>() with
         | "add" | "sub" | "mul" -> "checked(a op b) on Int64; System.Decimal operators"
         | "div" -> "(decimal)a / (decimal)b"
         | "idiv" -> "a / b on Int64 (truncating, checked)"
         | "mod" -> "a % b"
         | "text.upper" -> "String.map Char.ToUpperInvariant"
         | "text.lower" -> "String.map Char.ToLowerInvariant"
         | "text.trim" -> "String.Trim()"
         | "text.split" -> "String.Split(string, StringSplitOptions.None)"
         | "toString" -> "Int64/Decimal/DateTimeOffset.ToString(format, InvariantCulture or the culture)"
         | "text" -> "Int64/Decimal/DateTimeOffset.ToString(InvariantCulture), Convert.ToBase64String; composites formatted by the spec"
         | "parseInt" -> "Int64.Parse(s, NumberStyles.AllowLeadingSign, InvariantCulture)"
         | "parseDecimal" -> "Decimal.Parse(commas removed, AllowLeadingSign | AllowDecimalPoint, InvariantCulture)"
         | "parseDateTime" -> "DateTimeOffset.ParseExact / DateTime.ParseExact + TimeZoneInfo"
         | "math.round" -> "Math.Round(decimal, digits, MidpointRounding)"
         | n when n.StartsWith "date." -> "DateTimeOffset members"
         | n -> n)
    | _ -> ""

let vectors = JsonArray()
let seen = System.Collections.Generic.HashSet<string>()
for c in cases do
    if not (seen.Add c.Id) then failwithf "duplicate vector id %s" c.Id
    let cul = match c.Culture with Some "ja-JP" -> CultureInfo.GetCultureInfo "ja-JP" | _ -> inv
    let expect =
        try JsonObject(dict [ "result", lit (eval cul c.Expr) ])
        with FlowErr code -> JsonObject(dict [ "error", (JsonObject(dict [ "code", (JsonValue.Create(code) :> JsonNode) ]) :> JsonNode) ])
    let v = JsonObject()
    v["id"] <- JsonValue.Create(c.Id)
    v["expr"] <- c.Expr.DeepClone()
    c.Culture |> Option.iter (fun cu -> v["culture"] <- JsonValue.Create(cu))
    let b = bclOf c.Expr
    if b <> "" then v["bcl"] <- JsonValue.Create(b)
    v["expect"] <- expect
    vectors.Add(v)

// The globalization setup is recorded so that a vector that differs on another machine can be explained.
let ja = CultureInfo.GetCultureInfo "ja-JP"
let sample = dto 2024 2 29 9 5 7 540
let globalization =
    let invariantMode = AppContext.TryGetSwitch("System.Globalization.Invariant") |> function | true, v -> v | _ -> false
    JsonObject(dict [
        "invariantMode", (JsonValue.Create(invariantMode) :> JsonNode)
        "G.invariant", (JsonValue.Create(sample.ToString("G", inv)) :> JsonNode)
        "G.ja-JP", (JsonValue.Create(sample.ToString("G", ja)) :> JsonNode) ])
// The tables are the data files of the spec (UnicodeData 15.1.0); the runtime must agree with them.
let tableDigest (name: string) =
    let path = System.IO.Path.Combine(__SOURCE_DIRECTORY__, "..", "..", "spec", "data", name)
    Convert.ToHexString(SHA256.HashData(System.IO.File.ReadAllBytes path)).ToLowerInvariant()
let upperDigest = tableDigest "unicode-15.1.0-case-upper.txt"
let lowerDigest = tableDigest "unicode-15.1.0-case-lower.txt"
if mapDigest Char.ToUpperInvariant <> upperDigest then failwith "the runtime's upper-case table differs from spec/data/unicode-15.1.0-case-upper.txt"
if mapDigest Char.ToLowerInvariant <> lowerDigest then failwith "the runtime's lower-case table differs from spec/data/unicode-15.1.0-case-lower.txt"
let unicode =
    JsonObject(dict [
        "whitespace", (JsonArray(whitespaceList |> List.map (fun i -> JsonValue.Create(sprintf "%04X" i) :> JsonNode) |> Array.ofList) :> JsonNode)
        "version", (JsonValue.Create("15.1.0") :> JsonNode)
        "upperTableSha256", (JsonValue.Create(upperDigest) :> JsonNode)
        "lowerTableSha256", (JsonValue.Create(lowerDigest) :> JsonNode) ])

let root = JsonObject()
root["formatVersion"] <- JsonValue.Create(1)
root["generator"] <- JsonObject(dict [
    "runtime", (JsonValue.Create(Runtime.InteropServices.RuntimeInformation.FrameworkDescription) :> JsonNode)
    "script", (JsonValue.Create("conformance/expr-net/gen.fsx") :> JsonNode)
    "globalization", (globalization :> JsonNode)
    "unicode", (unicode :> JsonNode) ])
root["vectors"] <- vectors
let opts = JsonSerializerOptions(WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping)
stdout.Write(root.ToJsonString(opts))
stdout.Write("\n")
