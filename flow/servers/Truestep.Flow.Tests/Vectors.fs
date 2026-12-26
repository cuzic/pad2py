/// Runs the language-independent conformance vectors (`truestep/conformance/vectors`, areas fs and zip) against the F# actions.
///
/// Level: the MCP-level runtime (`Runtime.invoke`: validation, safety, capturePre, guard, run, verify), in process.
/// A vector names a PAD action with PAD parameters; the explicit table `mappings` turns that into calls of F# tools
/// (tool + arguments) and the tool results back into the vector's typed value model (`$path`, `$base64`, ...).
/// A vector without a mapping (no F# tool yet, or an argument the tool lacks) is "notImplemented", never a failure.
/// A vector whose expectation is a guess that the F# behaviour arguably contradicts is listed in `divergences` with the
/// reason: it is reported as "divergent" (and the test insists it still diverges, so the entry cannot go stale).
module Truestep.Flow.Tests.Vectors

open System
open System.Collections.Generic
open System.IO
open System.IO.Compression
open System.Text
open System.Text.Json
open System.Text.Json.Nodes
open System.Threading
open Expecto
open Truestep.Flow.Actions.Dsl
open Truestep.Flow.Actions.Runtime

/// Every action the two servers register (the original three fs actions, the other fs actions, zip).
let allActions : Action list = Truestep.Flow.Fs.Actions.all @ Truestep.Flow.Fs.Extra.all @ Truestep.Flow.Zip.Actions.all
let private byId = allActions |> List.map (fun a -> a.Id, a) |> dict

type Status =
    | Pass
    | Divergent of string
    | NotImplemented of string
    | Fail of string

type Outcome' = { Id: string; Area: string; Status: Status; Tools: string list }

/// A tool call: tool id and arguments. Returns the result object, or the error code.
type Call = string -> (string * JsonNode) list -> Result<JsonObject, string>

exception NotImpl of string

/// ACCEPTED DIVERGENCES: an explicit allowlist of vectors whose expectation is a guess (`provenance: guessed`) that
/// contradicts what the F# action does on purpose. Every entry is reviewed (FI5a round 1, Opus: "agree with the
/// implementation") and must carry its rationale. Do not add an entry without a review; the test fails when an entry starts
/// passing, so the list cannot rot. Revisit when a real-PAD run settles what the vector should say.
let divergences : Map<string, string> =
    Map.ofList
        [ "Compression.UnzipFiles.unzip_blocks_zip_slip",
          "reviewed divergence (FI5a round 1): the vector expects the destination folder to exist after the refusal; zip.extract refuses before it touches the file system, so nothing is created (and nothing is written outside). Strictly safer than creating the folder and then failing; the vector comes from a Python test, not from real PAD, so it does not show what PAD does. pad_action_lib is not changed for this." ]

// ---- value model helpers ----
let private jstr (s: string) : JsonNode = JsonValue.Create s
let private jbool (b: bool) : JsonNode = JsonValue.Create b
let private norm (s: string) = s.Replace('\\', '/')
let private pathv (p: string) : JsonNode = JsonObject([ KeyValuePair("$path", jstr (norm p)) ]) :> JsonNode
let private arr (xs: JsonNode seq) : JsonNode = JsonArray(Array.ofSeq xs) :> JsonNode
let private s (a: JsonObject) (k: string) = a[k].GetValue<string>()
let private strs (a: JsonObject) (k: string) = [ for x in a[k].AsArray() -> x.GetValue<string>() ]
let private has (a: JsonObject) k = a.ContainsKey k
let private get (n: JsonNode) (k: string) : JsonNode = n[k]
let private nth (n: JsonNode) (i: int) : JsonNode = n.AsArray()[i]

let private onlyKeys (a: JsonObject) (known: string list) =
    for kv in a do
        if not (List.contains kv.Key known) then raise (NotImpl(sprintf "parameter %s has no counterpart in the F# tool" kv.Key))

/// Wildcards in a PAD file list are expanded by the adapter (the F# tools take single paths).
let private expand (pattern: string) : string list =
    let name = Path.GetFileName pattern
    if name.Contains '*' || name.Contains '?' then
        let dir = Path.GetDirectoryName pattern
        Directory.GetFiles(dir, name) |> Array.map norm |> Array.sortWith (fun a b -> String.CompareOrdinal(a, b)) |> List.ofArray
    else [ pattern ]

let private seqR (f: 'a -> Result<'b, string>) (xs: 'a list) : Result<'b list, string> =
    let acc = ResizeArray()
    let mutable err = None
    for x in xs do
        if err.IsNone then
            match f x with
            | Ok v -> acc.Add v
            | Error e -> err <- Some e
    match err with Some e -> Error e | None -> Ok(List.ofSeq acc)

let private encodingName (a: JsonObject) (fallback: string) =
    if not (has a "Encoding") then fallback
    else
        match s a "Encoding" with
        | "UTF8" -> "utf-8"
        | other -> raise (NotImpl(sprintf "encoding %s is not mapped" other))

let private lines (t: string) = t.Split([| "\r\n"; "\n" |], StringSplitOptions.None) |> List.ofArray

type Mapping = Call -> JsonObject -> Result<JsonNode, string>

let private pathOf (field: string) (r: JsonObject) = pathv (s r field)

/// PAD action -> the F# tool calls that do the same, and the PAD result built from the tool results.
let mappings : Map<string, Mapping> =
    let m (f: Mapping) = f
    Map.ofList
        [ "File.Copy", m (fun call a ->
            onlyKeys a [ "Files"; "Destination" ]
            strs a "Files" |> List.collect expand |> seqR (fun f ->
                call "fs.copy_file" [ "source", jstr f; "destination", a["Destination"].DeepClone() ]
                |> Result.map (fun r -> if r["skipped"].GetValue<bool>() then None else Some(pathOf "destination" r)))
            |> Result.map (fun rs -> arr (rs |> List.choose id)))
          "File.Delete", m (fun call a ->
            onlyKeys a [ "Files" ]
            strs a "Files" |> List.collect expand |> seqR (fun f -> call "fs.delete_file" [ "path", jstr f ]) |> Result.map (fun _ -> null))
          "File.IfFileExists", m (fun call a ->
            onlyKeys a [ "File" ]
            call "fs.file_exists" [ "path", a["File"].DeepClone() ] |> Result.map (fun r -> jbool (r["exists"].GetValue<bool>())))
          "File.Move", m (fun call a ->
            onlyKeys a [ "Files"; "Destination" ]
            strs a "Files" |> List.collect expand |> seqR (fun f ->
                call "fs.move_file" [ "source", jstr f; "destination", a["Destination"].DeepClone() ] |> Result.map (pathOf "destination"))
            |> Result.map arr)
          "File.ReadTextFromFile", m (fun call a ->
            onlyKeys a [ "File"; "Encoding"; "StoreContentAs" ]
            call "fs.read_text" [ "path", a["File"].DeepClone(); "encoding", jstr (encodingName a "utf-8") ]
            |> Result.map (fun r ->
                let text = r["text"].GetValue<string>()
                if has a "StoreContentAs" && s a "StoreContentAs" = "List" then arr (lines text |> List.map jstr) else jstr text))
          "File.WriteText", m (fun call a ->
            onlyKeys a [ "File"; "TextToWrite"; "Encoding"; "AppendNewLine" ]
            match a["TextToWrite"] with
            | :? JsonValue ->
                // PAD's default encoding is UTF-16 with a byte-order mark; AppendNewLine defaults to true.
                let newline = if has a "AppendNewLine" then a["AppendNewLine"].GetValue<bool>() else true
                call "fs.write_text" [ "path", a["File"].DeepClone(); "text", a["TextToWrite"].DeepClone(); "encoding", jstr (encodingName a "utf-16le"); "appendNewLine", jbool newline ]
                |> Result.map (fun _ -> null)
            | _ -> raise (NotImpl "a data row / list as text is joined by PAD (', '); the join is adapter-level and not mapped"))
          "File.ConvertToBase64", m (fun call a ->
            onlyKeys a [ "File" ]
            call "fs.read_base64" [ "path", a["File"].DeepClone() ] |> Result.map (fun r -> jstr (r["base64"].GetValue<string>())))
          "File.ConvertToBinary", m (fun call a ->
            onlyKeys a [ "File" ]
            call "fs.read_base64" [ "path", a["File"].DeepClone() ] |> Result.map (fun r -> JsonObject([ KeyValuePair("$base64", jstr (r["base64"].GetValue<string>())) ]) :> JsonNode))
          "File.ConvertFromBase64", m (fun call a ->
            onlyKeys a [ "File"; "Base64Text" ]
            call "fs.write_base64" [ "path", a["File"].DeepClone(); "base64", a["Base64Text"].DeepClone() ] |> Result.map (fun _ -> null))
          "File.ConvertFromBinary", m (fun call a ->
            onlyKeys a [ "File"; "BinaryData" ]
            call "fs.write_base64" [ "path", a["File"].DeepClone(); "base64", (get a["BinaryData"] "$base64").DeepClone() ] |> Result.map (fun _ -> null))
          "File.RenameFiles", m (fun _ _ -> raise (NotImpl "rename schemes are name computations (expression-level) plus an Apply step; no F# rename-file tool yet"))
          "File.ReadFromCSVFile", m (fun _ _ -> raise (NotImpl "PAD data tables: no F# csv tool yet"))
          "File.WriteToCSVFile", m (fun _ _ -> raise (NotImpl "PAD data tables: no F# csv tool yet"))
          "Folder.Copy", m (fun call a ->
            onlyKeys a [ "Folder"; "Destination" ]
            call "fs.copy_folder" [ "source", a["Folder"].DeepClone(); "destination", a["Destination"].DeepClone() ] |> Result.map (pathOf "destination"))
          "Folder.Create", m (fun call a ->
            onlyKeys a [ "FolderPath"; "FolderName" ]
            call "fs.create_folder" [ "path", a["FolderPath"].DeepClone(); "name", a["FolderName"].DeepClone() ] |> Result.map (pathOf "path"))
          "Folder.Delete", m (fun call a ->
            onlyKeys a [ "Folder" ]
            call "fs.delete_folder" [ "path", a["Folder"].DeepClone() ] |> Result.map (fun _ -> null))
          "Folder.Empty", m (fun call a ->
            onlyKeys a [ "Folder" ]
            call "fs.empty_folder" [ "path", a["Folder"].DeepClone() ] |> Result.map (fun _ -> null))
          "Folder.GetFiles", m (fun call a ->
            onlyKeys a [ "Folder"; "FileFilter"; "sort_by" ]
            // The tool lists in ascending path order; a descending name sort is the adapter's reversal.
            let descending =
                if not (has a "sort_by") then false
                else
                    match [ for k in a["sort_by"].AsArray() -> (nth k 0).GetValue<string>(), (nth k 1).GetValue<bool>() ] with
                    | [ "Name", d ] -> d
                    | _ -> raise (NotImpl "only a single sort by Name is mapped")
            let args = [ "folder", a["Folder"].DeepClone() ] @ (if has a "FileFilter" then [ "filter", a["FileFilter"].DeepClone() ] else [])
            call "fs.list_files" args
            |> Result.map (fun r ->
                let files = [ for f in r["files"].AsArray() -> pathv (f.GetValue<string>()) ]
                arr (if descending then List.rev files else files)))
          "Folder.GetSubfolders", m (fun call a ->
            onlyKeys a [ "Folder" ]
            call "fs.list_folders" [ "folder", a["Folder"].DeepClone() ] |> Result.map (fun r -> arr [ for f in r["folders"].AsArray() -> pathv (f.GetValue<string>()) ]))
          "Folder.IfFolderExists", m (fun call a ->
            onlyKeys a [ "Folder" ]
            call "fs.folder_exists" [ "path", a["Folder"].DeepClone() ] |> Result.map (fun r -> jbool (r["exists"].GetValue<bool>())))
          "Folder.Move", m (fun call a ->
            onlyKeys a [ "Folder"; "Destination" ]
            call "fs.move_folder" [ "source", a["Folder"].DeepClone(); "destination", a["Destination"].DeepClone() ] |> Result.map (pathOf "destination"))
          "Folder.Rename", m (fun call a ->
            onlyKeys a [ "Folder"; "NewName" ]
            call "fs.rename_folder" [ "path", a["Folder"].DeepClone(); "newName", a["NewName"].DeepClone() ] |> Result.map (pathOf "path"))
          "Compression.ZipFiles", m (fun call a ->
            if has a "Password" then raise (NotImpl "password-protected (encrypted) zip: System.IO.Compression has no encryption, the F# tool has no password")
            onlyKeys a [ "ArchivePath"; "FilesOrFoldersToZip" ]
            call "zip.compress" [ "archive", a["ArchivePath"].DeepClone(); "sources", a["FilesOrFoldersToZip"].DeepClone() ] |> Result.map (pathOf "archive"))
          "Compression.UnzipFiles", m (fun call a ->
            if has a "Password" then raise (NotImpl "password-protected (encrypted) zip: System.IO.Compression has no encryption, the F# tool has no password")
            onlyKeys a [ "ArchivePath"; "DestinationFolder"; "IncludeMask"; "ExcludeMask" ]
            let opt k name = if has a k then [ name, a[k].DeepClone() ] else []
            call "zip.extract" ([ "archive", a["ArchivePath"].DeepClone(); "destination", a["DestinationFolder"].DeepClone() ] @ opt "IncludeMask" "includeMask" @ opt "ExcludeMask" "excludeMask")
            |> Result.map (fun r -> arr [ for f in r["files"].AsArray() -> pathv (f.GetValue<string>()) ])) ]

// ---- files on disk <-> the vector's file model ----
let private plainForm (bytes: byte[]) : JsonNode =
    try JsonObject([ KeyValuePair("text", jstr (UTF8Encoding(false, true).GetString bytes)) ]) :> JsonNode
    with :? DecoderFallbackException -> JsonObject([ KeyValuePair("base64", jstr (Convert.ToBase64String bytes)) ]) :> JsonNode

let private zipForm (p: string) : JsonNode option =
    try
        use z = ZipFile.OpenRead p
        let o = JsonObject()
        for e in z.Entries do
            if e.FullName.EndsWith "/" then o[e.FullName] <- JsonObject([ KeyValuePair("dir", jbool true) ])
            else
                use ms = new MemoryStream()
                (use st = e.Open() in st.CopyTo ms)
                o[e.FullName] <- plainForm (ms.ToArray())
        Some(JsonObject([ KeyValuePair("zip", o :> JsonNode) ]) :> JsonNode)
    with :? InvalidDataException -> None

let private actualFiles (root: string) (expected: JsonNode) : JsonNode =
    let o = JsonObject()
    for p in Directory.GetFiles(root, "*", SearchOption.AllDirectories) do
        let rel = norm (Path.GetRelativePath(root, p))
        let wantsZip = match expected with :? JsonObject as e when e.ContainsKey rel -> (match e[rel] with :? JsonObject as x -> x.ContainsKey "zip" || x.ContainsKey "zip_encrypted" | _ -> false) | _ -> false
        o[rel] <- (match (if wantsZip then zipForm p else None) with Some z -> z | None -> plainForm (File.ReadAllBytes p))
    o :> JsonNode

let private actualDirs (root: string) : JsonNode =
    arr [ for d in Directory.GetDirectories(root, "*", SearchOption.AllDirectories) |> Array.map (fun d -> norm (Path.GetRelativePath(root, d))) |> Array.sortWith (fun a b -> String.CompareOrdinal(a, b)) -> jstr d ]

let private setup (root: string) (items: JsonNode) =
    for it in (match items with null -> [] | x -> [ for i in x.AsArray() -> i.AsObject() ]) do
        let p = Path.Combine(root, it["path"].GetValue<string>())
        if has it "dir" then Directory.CreateDirectory p |> ignore
        else
            Directory.CreateDirectory(Path.GetDirectoryName p) |> ignore
            if has it "zip" then
                if has it "password" then raise (NotImpl "the fixture is an encrypted zip, which this adapter cannot create")
                use z = ZipFile.Open(p, ZipArchiveMode.Create)
                for e in it["zip"].AsObject() do
                    let entry = z.CreateEntry e.Key
                    if not (has (e.Value.AsObject()) "dir") then
                        use st = entry.Open()
                        let bytes = if has (e.Value.AsObject()) "text" then Encoding.UTF8.GetBytes(e.Value["text"].GetValue<string>()) else Convert.FromBase64String(e.Value["base64"].GetValue<string>())
                        st.Write(bytes, 0, bytes.Length)
            elif has it "text" then File.WriteAllBytes(p, UTF8Encoding(false).GetBytes(it["text"].GetValue<string>()))
            else File.WriteAllBytes(p, Convert.FromBase64String(it["base64"].GetValue<string>()))

// ---- running one vector ----
let private runVector (area: string) (v: JsonObject) : Outcome' =
    let id = s v "id"
    let used = ResizeArray<string>()
    let finish status = { Id = id; Area = area; Status = status; Tools = used |> Seq.distinct |> List.ofSeq }
    let root = Path.Combine(Path.GetTempPath(), "truestep-vec-" + Guid.NewGuid().ToString("N"))
    Directory.CreateDirectory root |> ignore
    let rootText = norm root
    let subst (n: JsonNode) = if isNull n then null else JsonNode.Parse((n.ToJsonString().Replace("${ROOT}", rootText)))
    try
        try
            match (match v["onlyOn"] with null -> "" | o -> o.GetValue<string>()), OperatingSystem.IsWindows() with
            | "windows", false -> raise (NotImpl "onlyOn windows")
            | "posix", true -> raise (NotImpl "onlyOn posix")
            | _ -> ()
            let action = s v "action"
            let mapping = match Map.tryFind action mappings with Some f -> f | None -> raise (NotImpl(sprintf "no mapping for %s" action))
            let args = (subst v["args"]).AsObject()
            let expect = (subst v["expect"]).AsObject()
            setup root (subst v["setup"])
            let store = IdempotencyStore()
            let counter = ref 0
            let call : Call =
                fun tool fields ->
                    let act = match byId.TryGetValue tool with | true, a -> a | _ -> raise (NotImpl(sprintf "no F# tool %s" tool))
                    used.Add tool
                    let d = Dictionary<string, JsonElement>()
                    for (k, x) in fields do d[k] <- JsonSerializer.SerializeToElement(x)
                    if requiresCallId act then
                        counter.Value <- counter.Value + 1
                        d[CallIdArg] <- JsonSerializer.SerializeToElement(sprintf "%s#%d" id counter.Value)
                    match invoke store act d CancellationToken.None with
                    | Success o ->
                        let verified = (match act.Verify with Unverifiable _ -> true | Verifiable _ -> (get o["verification"] "status").GetValue<string>() = "Verified")
                        if verified then Ok o else Error(sprintf "NotVerified(%s)" tool)
                    | Failure e -> Error e.Code
            let mapped = mapping call args
            let problems = ResizeArray<string>()
            let unordered = has expect "unordered" && expect["unordered"].GetValue<bool>()
            let sortArr (n: JsonNode) = match n with :? JsonArray as a when unordered -> arr (a |> Seq.map (fun x -> x.DeepClone()) |> Seq.sortBy (fun x -> x.ToJsonString())) | x -> x
            match mapped, (if has expect "error" then (get expect["error"] "code").GetValue<string>() else null) with
            | Ok actual, null ->
                let want = if has expect "result" then expect["result"] else null
                if not (JsonNode.DeepEquals(sortArr actual, sortArr want)) then
                    problems.Add(sprintf "result: expected %s, got %s" (if isNull want then "null" else want.ToJsonString()) (if isNull actual then "null" else actual.ToJsonString()))
            | Ok actual, code -> problems.Add(sprintf "expected error %s, got success %s" code (if isNull actual then "null" else actual.ToJsonString()))
            | Error c, null -> problems.Add(sprintf "expected success, got error %s" c)
            | Error c, code -> if c <> code then problems.Add(sprintf "error code: expected %s, got %s" code c)
            if has expect "files" then
                let got = actualFiles root expect["files"]
                if not (JsonNode.DeepEquals(got, expect["files"])) then problems.Add(sprintf "files: expected %s, got %s" (expect["files"].ToJsonString()) (got.ToJsonString()))
            if has expect "dirs" then
                let got = actualDirs root
                if not (JsonNode.DeepEquals(got, expect["dirs"])) then problems.Add(sprintf "dirs: expected %s, got %s" (expect["dirs"].ToJsonString()) (got.ToJsonString()))
            match problems |> List.ofSeq, Map.tryFind id divergences with
            | [], None -> finish Pass
            | [], Some _ -> finish (Fail "listed in `divergences` but it passes now: remove the entry")
            | ps, None -> finish (Fail(String.Join("; ", ps)))
            | _, Some reason -> finish (Divergent reason)
        with NotImpl why -> finish (NotImplemented why)
    finally
        try Directory.Delete(root, true) with _ -> ()

let vectorsDir =
    let rec up (d: DirectoryInfo) =
        if isNull d then failwith "conformance/vectors not found"
        elif Directory.Exists(Path.Combine(d.FullName, "conformance", "vectors")) then Path.Combine(d.FullName, "conformance", "vectors")
        else up d.Parent
    up (DirectoryInfo AppContext.BaseDirectory)

/// The areas this adapter runs. (text, datetime, variables, xml, hash, expr are pure: expression vectors.)
let areas = [ "fs"; "zip" ]

let results : Lazy<Outcome' list> =
    lazy
        [ for area in areas do
            for f in Directory.GetFiles(Path.Combine(vectorsDir, area), "*.json") |> Array.sortWith (fun a b -> String.CompareOrdinal(a, b)) do
                let doc = JsonNode.Parse(File.ReadAllText f).AsObject()
                for v in doc["vectors"].AsArray() -> runVector area (v.AsObject()) ]

/// The coverage summary (deterministic: sorted by id, no timestamps).
let coverageJson () : string =
    let rs = results.Value |> List.sortWith (fun a b -> String.CompareOrdinal(a.Id, b.Id))
    let count p = rs |> List.filter p |> List.length
    let o = JsonObject()
    o["formatVersion"] <- JsonValue.Create 1
    o["note"] <- jstr "Generated by `dotnet run --project truestep/servers/Truestep.Flow.Tests -- vector-coverage`; a test fails when it is stale. pass = the F# actions give the vector's expectation; divergent = a guessed expectation the F# behaviour contradicts on purpose (reason given); notImplemented = no F# tool yet (not a failure)."
    o["summary"] <-
        JsonObject([ KeyValuePair("total", JsonValue.Create(rs.Length) :> JsonNode)
                     KeyValuePair("pass", JsonValue.Create(count (fun r -> r.Status = Pass)) :> JsonNode)
                     KeyValuePair("divergent", JsonValue.Create(count (function { Status = Divergent _ } -> true | _ -> false)) :> JsonNode)
                     KeyValuePair("notImplemented", JsonValue.Create(count (function { Status = NotImplemented _ } -> true | _ -> false)) :> JsonNode)
                     KeyValuePair("fail", JsonValue.Create(count (function { Status = Fail _ } -> true | _ -> false)) :> JsonNode) ])
    o["vectors"] <-
        arr [ for r in rs ->
                let e = JsonObject()
                e["id"] <- jstr r.Id
                e["area"] <- jstr r.Area
                match r.Status with
                | Pass -> e["status"] <- jstr "pass"
                | Divergent why -> e["status"] <- jstr "divergent"; e["reason"] <- jstr why
                | NotImplemented why -> e["status"] <- jstr "notImplemented"; e["reason"] <- jstr why
                | Fail why -> e["status"] <- jstr "fail"; e["reason"] <- jstr why
                if not r.Tools.IsEmpty && r.Status <> NotImplemented "" then e["tools"] <- arr (r.Tools |> List.map jstr)
                e :> JsonNode ]
    o.ToJsonString(JsonSerializerOptions(WriteIndented = true, Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping))

let coverageFile = Path.GetFullPath(Path.Combine(vectorsDir, "..", "..", "servers", "tests", "vector-coverage.json"))

let vectorTests =
    testList "vectors"
        [ yield! [ for r in results.Value ->
                    testCase r.Id (fun () ->
                        match r.Status with
                        | Fail why -> failtest why
                        | _ -> ()) ]
          yield testCase "vector-coverage.json is what the vectors give now (run `dotnet run --project truestep/servers/Truestep.Flow.Tests -- vector-coverage` to refresh)" (fun () ->
            if OperatingSystem.IsWindows() then skiptest "recorded on POSIX (the case-insensitive rename vector differs on Windows)"
            Expect.equal ((File.ReadAllText coverageFile).Replace("\r\n", "\n")) (coverageJson () + "\n") "vector-coverage.json is stale")
          yield testCase "every fs and zip vector is accounted for: mapped, or listed as not implemented with a reason; no failures" (fun () ->
            let all = results.Value
            Expect.isGreaterThan all.Length 50 "the vectors were found"
            for r in all do
                match r.Status with
                | NotImplemented why -> Expect.isNotEmpty why (r.Id + " has a reason")
                | Divergent why -> Expect.isNotEmpty why (r.Id + " has a reason")
                | _ -> ()) ]

// ---- FI5a: verify / guard of the new actions, driven directly (Pre -> world -> Observe), no MCP in between ----
let private dictOf (fields: (string * JsonNode) list) =
    let d = Dictionary<string, JsonNode>()
    for (k, v) in fields do d[k] <- v
    d :> IDictionary<string, JsonNode>

let private withRoot (body: string -> unit) =
    let root = Path.Combine(Path.GetTempPath(), "truestep-fi5a-" + Guid.NewGuid().ToString("N"))
    Directory.CreateDirectory root |> ignore
    try body root finally (try Directory.Delete(root, true) with _ -> ())

/// A probe for one call: `pre ()` captures Pre, `run ()` executes with it, `observe ()` / `guard ()` look at the world now.
type private Probe(act: Action, fields: (string * JsonNode) list) =
    let v = match act.Verify with Verifiable v -> v | _ -> failwith "not verifiable"
    let values = dictOf fields
    let pre = v.Pre(Args(values, null, CancellationToken.None, act.Args))
    let args () = Args(values, pre, CancellationToken.None, act.Args)
    member _.Run() = match act.Run(args ()) with Ok o -> o | Error e -> failwithf "%s: %s" e.Code e.Message
    member _.Observe() = v.Observe(args ())
    member _.Guard() = v.Guard(args ())
    member _.Try() = act.Run(args ()) |> Result.mapError (fun e -> e.Code)
    member _.Pre = pre
    member _.Rebuild() = v.Rebuild.Value(args ())

let private kind = function Intended _ -> "Intended" | Original _ -> "Original" | Neither _ -> "Neither" | Unobservable _ -> "Unobservable"

let fi5aTests =
    let act id = byId[id]
    let p (path: string) = jstr (norm path)
    testList "fi5a"
        [ testCase "zip.compress: absent -> Original, after run -> Intended, a changed entry -> Neither; guard sees a changed source or archive" (fun () ->
            withRoot (fun root ->
                File.WriteAllText(Path.Combine(root, "a.txt"), "hello")
                let z = Path.Combine(root, "out.zip")
                let probe = Probe(act "zip.compress", [ "archive", p z; "sources", arr [ p (Path.Combine(root, "a.txt")) ]; "comment", null ])
                Expect.equal (kind (probe.Observe())) "Original" "before"
                Expect.isNone (probe.Guard()) "guard ok"
                probe.Run() |> ignore
                Expect.equal (kind (probe.Observe())) "Intended" "after"
                Expect.isSome (probe.Guard()) "the archive now exists: Pre said absent"
                File.Delete z
                (use zf = ZipFile.Open(z, ZipArchiveMode.Create)
                 use w = new StreamWriter(zf.CreateEntry("a.txt").Open()) in w.Write "tampered")
                Expect.equal (kind (probe.Observe())) "Neither" "an entry with another content"
                File.WriteAllText(Path.Combine(root, "a.txt"), "changed after Pre")
                Expect.isSome (probe.Guard()) "source changed"))
          testCase "zip.compress comment: written, and a different archive comment is Neither" (fun () ->
            withRoot (fun root ->
                File.WriteAllText(Path.Combine(root, "a.txt"), "hello")
                let z = Path.Combine(root, "out.zip")
                let probe = Probe(act "zip.compress", [ "archive", p z; "sources", arr [ p (Path.Combine(root, "a.txt")) ]; "comment", jstr "note" ])
                probe.Run() |> ignore
                Expect.equal (kind (probe.Observe())) "Intended" "comment written"
                (use zf = ZipFile.Open(z, ZipArchiveMode.Update) in zf.Comment <- "other")
                Expect.equal (kind (probe.Observe())) "Neither" "another comment"))
          testCase "fs.create_folder name: refused before effect, Original; created under path"  (fun () ->
            withRoot (fun root ->
                for n in [ "a/b"; ".."; "a\\b"; ""; "/abs" ] do
                    let bad = Probe(act "fs.create_folder", [ "path", p root; "name", jstr n ])
                    Expect.equal (bad.Try()) (Error "InvalidArgument") (sprintf "refused: %s" n)
                    Expect.equal (kind (bad.Observe())) "Original" "refused"
                    Expect.equal (Directory.GetDirectories root).Length 0 "nothing created"
                let ok = Probe(act "fs.create_folder", [ "path", p root; "name", jstr "sub" ])
                Expect.equal (kind (ok.Observe())) "Original" "before"
                ok.Run() |> ignore
                Expect.equal (kind (ok.Observe())) "Intended" "after"
                Expect.isTrue (Directory.Exists(Path.Combine(root, "sub"))) "created"))
          testCase "zip.extract: untouched -> Original, extracted -> Intended, a modified file -> Neither, a removed one -> Original, a changed archive fails the guard" (fun () ->
            withRoot (fun root ->
                let z = Path.Combine(root, "in.zip")
                (use zf = ZipFile.Open(z, ZipArchiveMode.Create)
                 use w = new StreamWriter(zf.CreateEntry("a.txt").Open()) in w.Write "hello")
                let probe = Probe(act "zip.extract", [ "archive", p z; "destination", p (Path.Combine(root, "out")); "includeMask", null; "excludeMask", null ])
                Expect.equal (kind (probe.Observe())) "Original" "before"
                probe.Run() |> ignore
                Expect.equal (kind (probe.Observe())) "Intended" "after"
                File.WriteAllText(Path.Combine(root, "out", "a.txt"), "other")
                Expect.equal (kind (probe.Observe())) "Neither" "modified"
                File.Delete(Path.Combine(root, "out", "a.txt"))
                Expect.equal (kind (probe.Observe())) "Original" "removed again: every target is as before Pre (the call cannot be told from one that never ran)"
                File.WriteAllText(z, "not the archive Pre saw")
                Expect.isSome (probe.Guard()) "archive changed"))
          testCase "fs.write_text append: Original / Intended / Neither (extra bytes); fs.write_base64 overwrite" (fun () ->
            withRoot (fun root ->
                let f = Path.Combine(root, "a.txt")
                File.WriteAllText(f, "base")
                let probe = Probe(act "fs.write_text", [ "path", p f; "text", jstr "-more"; "encoding", jstr "utf-8"; "appendNewLine", jbool false; "mode", jstr "Append" ])
                Expect.equal (kind (probe.Observe())) "Original" "before"
                probe.Run() |> ignore
                Expect.equal (File.ReadAllText f) "base-more" "appended"
                Expect.equal (kind (probe.Observe())) "Intended" "after"
                File.AppendAllText(f, "!")
                Expect.equal (kind (probe.Observe())) "Neither" "someone appended more"
                let b = Probe(act "fs.write_base64", [ "path", p f; "base64", jstr (Convert.ToBase64String "new"B) ])
                Expect.equal (kind (b.Observe())) "Original" "before"
                b.Run() |> ignore
                Expect.equal (kind (b.Observe())) "Intended" "after"))
          testCase "fs.move_file and the folder actions: Original before, Intended after, Neither for a half state; guard sees a changed source" (fun () ->
            withRoot (fun root ->
                let a, b = Path.Combine(root, "a.txt"), Path.Combine(root, "b.txt")
                File.WriteAllText(a, "x")
                let mv = Probe(act "fs.move_file", [ "source", p a; "destination", p b; "ifExists", jstr "DoNothing" ])
                Expect.equal (kind (mv.Observe())) "Original" "before"
                mv.Run() |> ignore
                Expect.equal (kind (mv.Observe())) "Intended" "after"
                File.WriteAllText(a, "x") // the source is back: both exist
                Expect.equal (kind (mv.Observe())) "Neither" "both exist"
                Directory.CreateDirectory(Path.Combine(root, "d", "sub")) |> ignore
                File.WriteAllText(Path.Combine(root, "d", "sub", "f.txt"), "f")
                let del = Probe(act "fs.delete_folder", [ "path", p (Path.Combine(root, "d")) ])
                Expect.equal (kind (del.Observe())) "Original" "folder intact"
                File.Delete(Path.Combine(root, "d", "sub", "f.txt"))
                Expect.equal (kind (del.Observe())) "Neither" "half deleted"
                Expect.isSome (del.Guard()) "tree changed since Pre"
                Directory.Delete(Path.Combine(root, "d"), true)
                Expect.equal (kind (del.Observe())) "Intended" "gone"
                Directory.CreateDirectory(Path.Combine(root, "s")) |> ignore
                Directory.CreateDirectory(Path.Combine(root, "dst")) |> ignore
                File.WriteAllText(Path.Combine(root, "s", "f.txt"), "f")
                let mf = Probe(act "fs.move_folder", [ "source", p (Path.Combine(root, "s")); "destination", p (Path.Combine(root, "dst")) ])
                Expect.equal (kind (mf.Observe())) "Original" "before"
                mf.Run() |> ignore
                Expect.equal (kind (mf.Observe())) "Intended" "after"
                Expect.equal ((get (mf.Rebuild()) "destination").GetValue<string>()) (Path.Combine(root, "dst", "s")) "rebuild"))
          testCase "F5a-M1: fs.delete_folder: an identical tree restored after the delete is Neither (identity), and the call's Pre carries the identity" (fun () ->
            withRoot (fun root ->
                let d = Path.Combine(root, "df")
                Directory.CreateDirectory d |> ignore
                File.WriteAllText(Path.Combine(d, "f"), "same")
                let del = Probe(act "fs.delete_folder", [ "path", p d ])
                Expect.isNotNull del.Pre["identity"] "identity recorded"
                del.Run() |> ignore
                Directory.CreateDirectory d |> ignore
                File.WriteAllText(Path.Combine(d, "f"), "same")
                Expect.equal (kind (del.Observe())) "Neither" "a restored copy is not the original folder"))
          testCase "F5a-M2: zip.extract refuses to write through a symlink in the destination, and bad entry names (device names, drive letters)" (fun () ->
            withRoot (fun root ->
                let dest, outside = Path.Combine(root, "dest"), Path.Combine(root, "outside")
                Directory.CreateDirectory dest |> ignore
                Directory.CreateDirectory outside |> ignore
                Directory.CreateSymbolicLink(Path.Combine(dest, "link"), outside) |> ignore
                let mk name (z: string) =
                    use zf = ZipFile.Open(z, ZipArchiveMode.Create)
                    use w = new StreamWriter(zf.CreateEntry(name: string).Open()) in w.Write "pwned"
                for name in [ "link/pwned.txt"; "sub/CON.txt"; "C:evil.txt"; "a/../../x.txt" ] do
                    let z = Path.Combine(root, "z" + string (abs (name.GetHashCode())) + ".zip")
                    mk name z
                    let probe = Probe(act "zip.extract", [ "archive", p z; "destination", p dest; "includeMask", null; "excludeMask", null ])
                    Expect.equal (probe.Try()) (Error "FormatError") ("refused: " + name)
                Expect.isEmpty (Directory.GetFileSystemEntries outside) "nothing written through the link"))
          testCase "F5a-M3: fs.copy_folder into its own subtree is refused before anything is created" (fun () ->
            withRoot (fun root ->
                let src = Path.Combine(root, "s")
                Directory.CreateDirectory(Path.Combine(src, "sub")) |> ignore
                File.WriteAllText(Path.Combine(src, "f"), "x")
                let cp = Probe(act "fs.copy_folder", [ "source", p src; "destination", p (Path.Combine(src, "sub")) ])
                Expect.equal (cp.Try()) (Error "InvalidArgument") "inside source"
                Expect.equal (Directory.GetDirectories(src, "*", SearchOption.AllDirectories).Length) 1 "no folder created"
                let mv = Probe(act "fs.move_folder", [ "source", p src; "destination", p (Path.Combine(src, "sub")) ])
                Expect.equal (mv.Try()) (Error "InvalidArgument") "move too"
                // links are refused for copy (v0)
                let s2 = Path.Combine(root, "s2")
                Directory.CreateDirectory s2 |> ignore
                Directory.CreateSymbolicLink(Path.Combine(s2, "l"), root) |> ignore
                Directory.CreateDirectory(Path.Combine(root, "dst")) |> ignore
                let cp2 = Probe(act "fs.copy_folder", [ "source", p s2; "destination", p (Path.Combine(root, "dst")) ])
                Expect.equal (cp2.Try()) (Error "LinksNotSupported") "link in source"
                // A destination that is a link into the source (and an ancestor link) is refused too
                let s3 = Path.Combine(root, "s3")
                Directory.CreateDirectory(Path.Combine(s3, "sub")) |> ignore
                File.WriteAllText(Path.Combine(s3, "f"), "x")
                let dl = Path.Combine(root, "dl")
                Directory.CreateSymbolicLink(dl, Path.Combine(s3, "sub")) |> ignore
                let cp3 = Probe(act "fs.copy_folder", [ "source", p s3; "destination", p dl ])
                Expect.equal (cp3.Try()) (Error "InvalidArgument") "destination link into source"
                let dl2 = Path.Combine(root, "dl2")
                Directory.CreateSymbolicLink(dl2, s3) |> ignore
                let cp4 = Probe(act "fs.copy_folder", [ "source", p s3; "destination", p (Path.Combine(dl2, "sub")) ])
                Expect.equal (cp4.Try()) (Error "InvalidArgument") "ancestor link into source"
                let mv3 = Probe(act "fs.move_folder", [ "source", p s3; "destination", p dl ])
                Expect.equal (mv3.Try()) (Error "InvalidArgument") "move through link"
                Expect.equal (Directory.GetDirectories(s3, "*", SearchOption.AllDirectories).Length) 1 "no junk inside source"))
          testCase "F5a-M4: fs.rename_folder newName must be a single path component" (fun () ->
            withRoot (fun root ->
                let src = Path.Combine(root, "sub", "r")
                Directory.CreateDirectory src |> ignore
                for bad in [ "../../out"; "a/b"; ".."; "."; ""; "/abs"; "c:x"; "a\\b" ] do
                    let rn = Probe(act "fs.rename_folder", [ "path", p src; "newName", jstr bad ])
                    Expect.equal (rn.Try()) (Error "InvalidArgument") ("refused: " + bad)
                    Expect.equal (kind (rn.Observe())) "Original" "nothing happened"
                Expect.isTrue (Directory.Exists src) "still there"))
          testCase "fs.rename_file: newName must be a single path component; Fail/DoNothing/Overwrite leave Original/Intended/Intended evidence" (fun () ->
            withRoot (fun root ->
                let a = Path.Combine(root, "a.txt")
                File.WriteAllText(a, "a")
                for bad in [ "../out.txt"; "a/b"; ".."; "."; ""; "/abs"; "c:x"; "a\\b" ] do
                    let rn = Probe(act "fs.rename_file", [ "path", p a; "newName", jstr bad; "keepExtension", JsonValue.Create false; "ifExists", jstr "Fail" ])
                    Expect.equal (rn.Try()) (Error "InvalidArgument") ("refused: " + bad)
                    Expect.equal (kind (rn.Observe())) "Original" "nothing happened"
                Expect.isTrue (File.Exists a) "still there"
                let b = Path.Combine(root, "b.txt")
                File.WriteAllText(b, "old")
                let fail = Probe(act "fs.rename_file", [ "path", p a; "newName", jstr "b.txt"; "keepExtension", JsonValue.Create false; "ifExists", jstr "Fail" ])
                Expect.equal (fail.Try()) (Error "DestinationExists") "taken: Fail"
                Expect.equal (kind (fail.Observe())) "Original" "Fail changed nothing"
                let skip = Probe(act "fs.rename_file", [ "path", p a; "newName", jstr "b.txt"; "keepExtension", JsonValue.Create false; "ifExists", jstr "DoNothing" ])
                Expect.isOk (skip.Try()) "taken: DoNothing"
                Expect.equal (kind (skip.Observe())) "Intended" "skip leaves both files"
                let ok = Probe(act "fs.rename_file", [ "path", p a; "newName", jstr "c"; "keepExtension", JsonValue.Create true; "ifExists", jstr "Fail" ])
                Expect.isOk (ok.Try()) "renamed"
                Expect.equal (kind (ok.Observe())) "Intended" "renamed"
                Expect.isTrue (File.Exists(Path.Combine(root, "c.txt"))) "c.txt exists"))
          testCase "fs.copy_file / fs.move_file ifExists=Fail: refused before any effect, evidence says Original" (fun () ->
            withRoot (fun root ->
                let a, b = Path.Combine(root, "a.txt"), Path.Combine(root, "b.txt")
                File.WriteAllText(a, "a"); File.WriteAllText(b, "b")
                for tool, dst in [ "fs.copy_file", "destination"; "fs.move_file", "destination" ] do
                    let pr = Probe(act tool, [ "source", p a; dst, p b; "ifExists", jstr "Fail" ])
                    Expect.equal (pr.Try()) (Error "DestinationExists") tool
                    Expect.equal (kind (pr.Observe())) "Original" (tool + " nothing happened")
                Expect.equal (File.ReadAllText a, File.ReadAllText b) ("a", "b") "both untouched")) ]
