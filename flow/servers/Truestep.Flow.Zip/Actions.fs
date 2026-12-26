/// zip actions: `zip.compress` (PAD Compression.ZipFiles) and `zip.extract` (Compression.UnzipFiles).
/// Same pattern as the fs server: `capturePre` decides what goes in / comes out, `guard` re-checks right before the
/// effect, `run` executes the plan, `verify` reopens the archive / the extracted files.
/// Password-protected archives are not supported (System.IO.Compression has no encryption); the argument does not exist.
module Truestep.Flow.Zip.Actions

open System
open System.IO
open System.IO.Compression
open System.Security.Cryptography
open System.Text.Json.Nodes
open System.Text.RegularExpressions
open Truestep.Flow.Actions.Schema
open Truestep.Flow.Actions.Dsl
module J = Truestep.Flow.Actions.Json

let private jstr = J.str
let private jbool = J.bool
let private jint = J.int
let private reply = J.reply

type ZipError =
    | FileNotFound of string
    | DirectoryNotFound of string
    /// The archive is not a zip file, or an entry would be written outside the destination (zip-slip).
    | FormatError of string
    | IoError of string

let timing = function IoError _ -> MaybeAfterEffect | _ -> BeforeEffect

let describe = function
    | FileNotFound p -> sprintf "file not found: %s" p
    | DirectoryNotFound p -> sprintf "directory not found: %s" p
    | FormatError m -> m
    | IoError m -> m

let private io (f: unit -> Result<JsonObject, ZipError>) =
    try f () with
    | :? IOException as e -> Error(IoError e.Message)
    | :? UnauthorizedAccessException as e -> Error(IoError e.Message)

let private hex (b: byte[]) = Convert.ToHexString(b).ToLowerInvariant()
let private sha256File (p: string) =
    use f = new FileStream(p, FileMode.Open, FileAccess.Read, FileShare.ReadWrite ||| FileShare.Delete)
    hex (SHA256.HashData f)
let private sha256Stream (s: Stream) = hex (SHA256.HashData s)

let private crcTable =
    Array.init 256 (fun n ->
        let mutable c = uint32 n
        for _ in 0 .. 7 do c <- if c &&& 1u <> 0u then 0xEDB88320u ^^^ (c >>> 1) else c >>> 1
        c)

/// CRC-32 (the zip checksum) and size of a stream, read to the end.
let private crcAndSize (s: Stream) : uint32 * int64 =
    let buf = Array.zeroCreate<byte> 65536
    let mutable crc = 0xFFFFFFFFu
    let mutable size = 0L
    let mutable n = s.Read(buf, 0, buf.Length)
    while n > 0 do
        for i in 0 .. n - 1 do crc <- crcTable[int ((crc ^^^ uint32 buf[i]) &&& 0xFFu)] ^^^ (crc >>> 8)
        size <- size + int64 n
        n <- s.Read(buf, 0, buf.Length)
    ~~~crc, size

let private crcOfFile (p: string) =
    use f = new FileStream(p, FileMode.Open, FileAccess.Read, FileShare.ReadWrite ||| FileShare.Delete)
    crcAndSize f

let private strOf (n: JsonNode) = if isNull n then null else n.GetValue<string>()
let private boolOf (n: JsonNode) = not (isNull n) && n.GetValue<bool>()
let private parentOf (p: string) = Path.GetDirectoryName(Path.GetFullPath p)
let private tmpName (p: string) = p + ".truestep-tmp-" + Guid.NewGuid().ToString("N")
let private nullable (s: string) : JsonNode = if isNull s then null else jstr s

/// Is this entry a symbolic link / junction / reparse point? (The entry itself, never followed.)
let private isLink (p: string) =
    try not (isNull (FileInfo(p).LinkTarget)) || (File.GetAttributes p &&& FileAttributes.ReparsePoint) = FileAttributes.ReparsePoint
    with _ -> false

let private pathComparison = if OperatingSystem.IsWindows() then StringComparison.OrdinalIgnoreCase else StringComparison.Ordinal

/// Is it a readable zip archive? (Opens it and reads the central directory.)
let private isZip (p: string) =
    try (use z = ZipFile.OpenRead p in z.Entries.Count |> ignore); true with :? InvalidDataException -> false

// ---------------------------------------------------------------------------------------------------------------
// zip.compress
// ---------------------------------------------------------------------------------------------------------------

/// What goes into the archive: a file becomes `<file name>`; a folder becomes `<folder name>/<relative path>` for every
/// file, and a `.../` marker for every folder without any content (so empty folders survive).
let private plan (sources: string list) : JsonArray * string list * string option =
    let entries = JsonArray()
    let missing = ResizeArray<string>()
    let mutable problem : string option = None
    let names = Collections.Generic.HashSet<string>(StringComparer.OrdinalIgnoreCase)
    let note (p: string) = if problem.IsNone then problem <- Some p
    let addFile (name: string) (p: string) =
        if not (names.Add name) then note (sprintf "two sources give the same entry name: %s" name)
        let (crc, size) = crcOfFile p
        entries.Add(reply [ "name", jstr name; "kind", jstr "file"; "source", jstr p; "size", jint size; "crc32", jint (int64 crc) ])
    let addDir (name: string) = entries.Add(reply [ "name", jstr (name + "/"); "kind", jstr "dir" ])
    for s in sources do
        let s = s.TrimEnd('/', '\\')
        if File.Exists s then addFile (Path.GetFileName s) s
        elif Directory.Exists s then
            let rec walk (dir: string) (prefix: string) =
                let files = Directory.GetFiles dir |> Array.sortWith (fun a b -> String.CompareOrdinal(a, b))
                // directory links are not followed (no cycles, nothing from outside the tree): refused
                let dirs = Directory.GetDirectories dir |> Array.sortWith (fun a b -> String.CompareOrdinal(a, b))
                if files.Length = 0 && dirs.Length = 0 then addDir prefix
                for f in files do addFile (prefix + "/" + Path.GetFileName f) f
                for d in dirs do
                    if isLink d then note (sprintf "contains a link (not supported in v0): %s" d)
                    else walk d (prefix + "/" + Path.GetFileName d)
            walk s (Path.GetFileName s)
        else missing.Add s
    entries, List.ofSeq missing, problem

let private archive = Arg.path "archive" "作る(または追記する)zip ファイル"
let private sources = Arg.list "sources" "圧縮するファイルまたはフォルダ" Codec.path
let private comment = Arg.optional "comment" "zip のコメント。省略するとコメントは付けない(追記のときは既存のコメントを残す)" Codec.str

let private entryNames (pre: JsonObject) = [ for e in pre["entries"].AsArray() -> strOf e["name"] ]

let private compress =
    action<ZipError> "zip.compress" "ファイルやフォルダを zip に圧縮する(zip があれば追記、同名のエントリは置き換える)" {
        arg archive
        arg sources
        arg comment
        returns (record [ "archive", Path; "entries", ListOf Str ])
        // Entries of the same name in an existing archive are replaced; repeating gives the same archive.
        safety Safety.destructive
        errors describe timing
        capturePre (fun a ->
            let z = a.Get archive
            let (entries, missing, problem) = plan (a.Get sources)
            // names (not CRCs) of what the archive holds now: an append must keep every entry it does not replace
            let old =
                if File.Exists z && isZip z then (use zf = ZipFile.OpenRead z in [ for e in zf.Entries -> e.FullName ]) else []
            reply [ "archiveExisted", jbool (File.Exists z)
                    "problem", nullable (Option.toObj problem)
                    "oldEntries", (JsonArray(old |> List.map jstr |> Array.ofList) :> JsonNode)
                    "archiveSha256", nullable (if File.Exists z then sha256File z else null)
                    "entries", entries :> JsonNode
                    "missing", (JsonArray(missing |> List.map jstr |> Array.ofList) :> JsonNode) ])
        guard (fun a ->
            let z = a.Get archive
            let pre = a.Pre
            if File.Exists z <> boolOf pre["archiveExisted"] then Some(sprintf "existence of %s changed" z)
            elif File.Exists z && sha256File z <> strOf pre["archiveSha256"] then Some(sprintf "content of %s changed" z)
            else
                // every source must still be what Pre measured (size and CRC-32)
                pre["entries"].AsArray()
                |> Seq.tryPick (fun e ->
                    if strOf e["kind"] <> "file" then None
                    else
                        let p = strOf e["source"]
                        if not (File.Exists p) then Some(sprintf "%s vanished" p)
                        else
                            let (crc, size) = crcOfFile p
                            if size <> e["size"].GetValue<int64>() || int64 crc <> e["crc32"].GetValue<int64>() then Some(sprintf "content of %s changed" p) else None))
        verify "zip を開き直し、計画した各エントリが在り、中身を展開して数えたサイズと CRC-32 が元のファイルと同じことを確かめる(フォルダのマーカーは名前)" (fun a ->
            let z = a.Get archive
            let pre = a.Pre
            let existed = boolOf pre["archiveExisted"]
            let ev check = reply [ "check", jstr check; "archive", jstr z; "entries", jint (int64 (pre["entries"].AsArray().Count)) ]
            if not (File.Exists z) then (if existed then Neither(ev "archive-vanished") else Original(ev "archive-absent"))
            elif not (isZip z) then Neither(ev "archive-unreadable")
            else
                use zf = ZipFile.OpenRead z
                let intended =
                    pre["entries"].AsArray()
                    |> Seq.forall (fun e ->
                        let name = strOf e["name"]
                        match zf.GetEntry name with
                        | null -> false
                        | entry ->
                            if strOf e["kind"] = "dir" then true
                            else
                                use s = entry.Open()
                                let (crc, size) = crcAndSize s
                                size = e["size"].GetValue<int64>() && int64 crc = e["crc32"].GetValue<int64>())
                let commentOk = match a.Get comment with Some c -> zf.Comment = c | None -> true
                let planned = Collections.Generic.HashSet<string>(entryNames pre)
                let kept = [ for n in pre["oldEntries"].AsArray() -> n.GetValue<string>() ] |> List.forall (fun n -> planned.Contains n || not (isNull (zf.GetEntry n)))
                if intended && kept && commentOk then Intended(ev "entries-match")
                elif existed && sha256File z = strOf pre["archiveSha256"] then Original(ev "archive-unchanged")
                else Neither(ev "entries-differ"))
        // The archive is built in a temp file and renamed over the target (atomic): it is the old archive or the new one.
        // "Same SHA-256 as Pre (or still absent)" therefore means the call did not take effect.
        originalProvesNotApplied true
        rebuild (fun a -> reply [ "archive", jstr (a.Get archive); "entries", (JsonArray(entryNames a.Pre |> List.map jstr |> Array.ofList) :> JsonNode) ])
        run (fun a ->
            io (fun () ->
                let z = a.Get archive
                let pre = a.Pre
                match pre["missing"].AsArray() |> Seq.tryHead with
                | Some m -> Error(FileNotFound(m.GetValue<string>()))
                | None when not (isNull (strOf pre["problem"])) -> Error(FormatError(strOf pre["problem"]))
                | None ->
                    if not (Directory.Exists(parentOf z)) then Error(DirectoryNotFound(parentOf z))
                    elif boolOf pre["archiveExisted"] && not (isZip z) then Error(FormatError(sprintf "not a zip archive: %s" z))
                    else
                        let tmp = tmpName z
                        try
                            if boolOf pre["archiveExisted"] then File.Copy(z, tmp)
                            let mode = if boolOf pre["archiveExisted"] then ZipArchiveMode.Update else ZipArchiveMode.Create
                            (use zf = ZipFile.Open(tmp, mode)
                             (match a.Get comment with Some c -> zf.Comment <- c | None -> ())
                             for e in pre["entries"].AsArray() do
                                let name = strOf e["name"]
                                if mode = ZipArchiveMode.Update then (match zf.GetEntry name with null -> () | old -> old.Delete())
                                if strOf e["kind"] = "dir" then zf.CreateEntry name |> ignore
                                else zf.CreateEntryFromFile(strOf e["source"], name, CompressionLevel.Optimal) |> ignore)
                            File.Move(tmp, z, true)
                        finally (try File.Delete tmp with _ -> ())
                        Ok(reply [ "archive", jstr z; "entries", (JsonArray(entryNames pre |> List.map jstr |> Array.ofList) :> JsonNode) ])))
    }

// ---------------------------------------------------------------------------------------------------------------
// zip.extract
// ---------------------------------------------------------------------------------------------------------------

let private xArchive = Arg.path "archive" "展開する zip ファイル"
let private xDest = Arg.path "destination" "展開先フォルダ(無ければ作る)"
let private includeMask = Arg.optional "includeMask" "展開するファイル名のマスク(`;` 区切り、`*` と `?`)。省略すると全部" Codec.str
let private excludeMask = Arg.optional "excludeMask" "展開しないファイル名のマスク(`;` 区切り、`*` と `?`)" Codec.str

let private maskMatches (masks: string) (fileName: string) =
    masks.Split(';', StringSplitOptions.RemoveEmptyEntries ||| StringSplitOptions.TrimEntries)
    |> Array.exists (fun m -> Regex.IsMatch(fileName, "^" + Regex.Escape(m).Replace(@"\*", ".*").Replace(@"\?", ".") + "$", RegexOptions.IgnoreCase ||| RegexOptions.CultureInvariant))

let private targetOf (dest: string) (name: string) = Path.GetFullPath(Path.Combine(dest, name))

let private deviceNames = Regex(@"^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\..*)?$", RegexOptions.IgnoreCase ||| RegexOptions.CultureInvariant)

/// Entry names that are refused outright, on every OS (an archive made on Windows must not be extracted unsafely on
/// Linux and vice versa): absolute paths, drive letters, `..` segments, Windows device names. `/` and `\` both split.
let private badName (name: string) : string option =
    let segs = name.Split([| '/'; '\\' |])
    if name.StartsWith "/" || name.StartsWith "\\" || Path.IsPathRooted name then Some "absolute path"
    elif name.Length >= 2 && Char.IsAsciiLetter name[0] && name[1] = ':' then Some "drive letter"
    elif segs |> Array.exists (fun x -> x = "..") then Some "`..` segment"
    elif segs |> Array.exists (fun x -> deviceNames.IsMatch x) then Some "Windows device name"
    elif name.Contains ':' then Some "`:` (drive or alternate data stream)"
    else None

/// No existing component between the destination and the target (the target itself included) may be a symlink,
/// junction or reparse point: a link there would redirect the write outside the destination. Components that do not exist
/// yet are fine (they are created by us as plain directories). Returns the first offending path.
let private linkBelow (dest: string) (target: string) : string option =
    let d = Path.GetFullPath(dest).TrimEnd(Path.DirectorySeparatorChar)
    let rel = Path.GetRelativePath(d, target)
    let mutable cur = d
    let mutable bad = None
    for seg in rel.Split(Path.DirectorySeparatorChar, StringSplitOptions.RemoveEmptyEntries) do
        if bad.IsNone then
            cur <- Path.Combine(cur, seg)
            if (File.Exists cur || Directory.Exists cur) && isLink cur then bad <- Some cur
    bad

/// An entry is safe if its target stays inside the destination (no `..`, no absolute path).
let private inside (dest: string) (target: string) =
    let d = Path.GetFullPath dest
    let d = if d.EndsWith(Path.DirectorySeparatorChar) then d else d + string Path.DirectorySeparatorChar
    target.StartsWith(d, if OperatingSystem.IsWindows() then StringComparison.OrdinalIgnoreCase else StringComparison.Ordinal)

let private extract =
    action<ZipError> "zip.extract" "zip を展開する(同名のファイルは上書き)" {
        arg xArchive
        arg xDest
        arg includeMask
        arg excludeMask
        returns (record [ "files", ListOf Path ])
        safety Safety.destructive
        errors describe timing
        capturePre (fun a ->
            let z = a.Get xArchive
            let dest = a.Get xDest
            let archiveState = if not (File.Exists z) then "missing" elif not (isZip z) then "invalid" else "ok"
            let entries = JsonArray()
            let mutable unsafeName : string = null
            // two entries that land on the same target (duplicate names, or case collisions on Windows) could never both verify
            let seen = Collections.Generic.HashSet<string>(StringComparer.FromComparison pathComparison)
            if archiveState = "ok" then
                use zf = ZipFile.OpenRead z
                for e in zf.Entries do
                    let isDir = e.FullName.EndsWith "/"
                    let fileName = e.Name
                    let selected =
                        if isDir then (a.Get includeMask).IsNone
                        else
                            (match a.Get includeMask with Some m -> maskMatches m fileName | None -> true)
                            && not (match a.Get excludeMask with Some m -> maskMatches m fileName | None -> false)
                    if selected then
                        let target = targetOf dest e.FullName
                        let safe =
                            (badName e.FullName).IsNone && inside dest target && (linkBelow dest target).IsNone
                            && seen.Add((if isDir then target.TrimEnd(Path.DirectorySeparatorChar) else target))
                        if not safe && isNull unsafeName then unsafeName <- e.FullName
                        if safe then
                            let o =
                                if isDir then reply [ "name", jstr e.FullName; "kind", jstr "dir"; "target", jstr target ]
                                else
                                    use s = e.Open()
                                    reply [ "name", jstr e.FullName; "kind", jstr "file"; "target", jstr target; "size", jint e.Length; "sha256", jstr (sha256Stream s) ]
                            // what is at the target now (to tell "extracted" from "still as before")
                            if isDir then o["existed"] <- jbool (Directory.Exists target)
                            else
                                o["existed"] <- jbool (File.Exists target)
                                o["beforeSha256"] <- nullable (if File.Exists target then sha256File target else null)
                            entries.Add o
            reply [ "archiveState", jstr archiveState
                    "archiveSha256", nullable (if archiveState = "ok" then sha256File z else null)
                    "destinationExisted", jbool (Directory.Exists dest)
                    "unsafeEntry", nullable unsafeName
                    "entries", entries :> JsonNode ])
        guard (fun a ->
            let z = a.Get xArchive
            let pre = a.Pre
            if strOf pre["archiveState"] = "ok" && (not (File.Exists z) || sha256File z <> strOf pre["archiveSha256"]) then Some(sprintf "content of %s changed" z)
            else
                pre["entries"].AsArray()
                |> Seq.tryPick (fun e ->
                    let t = strOf e["target"]
                    if (linkBelow (a.Get xDest) t).IsSome then Some(sprintf "a link appeared on the way to %s" t)
                    elif strOf e["kind"] = "dir" then (if Directory.Exists t <> boolOf e["existed"] then Some(sprintf "existence of %s changed" t) else None)
                    elif File.Exists t <> boolOf e["existed"] then Some(sprintf "existence of %s changed" t)
                    elif File.Exists t && sha256File t <> strOf e["beforeSha256"] then Some(sprintf "content of %s changed" t)
                    else None))
        verify "展開した各ファイルを開き直し、サイズと SHA-256 が zip のエントリ(展開前に記録)と同じことを確かめる。展開先フォルダは信頼できない同時実行プロセスから書き込み可能であってはならない(途中ディレクトリのリンク差し替え競合は残余リスク)" (fun a ->
            let pre = a.Pre
            let dest = a.Get xDest
            let n = pre["entries"].AsArray().Count
            let ev check = reply [ "check", jstr check; "entries", jint (int64 n) ]
            let matches (e: JsonNode) =
                let t = strOf e["target"]
                // physically inside the destination: no link on the way
                if (linkBelow dest t).IsSome then false
                elif strOf e["kind"] = "dir" then Directory.Exists t
                else File.Exists t && FileInfo(t).Length = e["size"].GetValue<int64>() && sha256File t = strOf e["sha256"]
            let untouched (e: JsonNode) =
                let t = strOf e["target"]
                if strOf e["kind"] = "dir" then Directory.Exists t = boolOf e["existed"]
                elif boolOf e["existed"] then File.Exists t && sha256File t = strOf e["beforeSha256"]
                else not (File.Exists t)
            let all = pre["entries"].AsArray()
            if Directory.Exists dest && all |> Seq.forall matches then Intended(ev "extracted-match")
            elif not (boolOf pre["destinationExisted"]) && not (Directory.Exists dest) && all |> Seq.forall untouched then Original(ev "nothing-extracted")
            elif all |> Seq.forall untouched then Original(ev "targets-unchanged")
            else Neither(ev "extracted-differ"))
        // Original = every target is exactly as before; a half-extracted archive shows up as Neither. (A crash right after
        // creating `destination` or an intermediate folder still observes as Original, which is fine for the reason that
        // matters: extraction is idempotent (same bytes over the same names), it has no callId and no reconcile, and running
        // it again after Original is harmless.) Limits (v0): no cap on entry count or expanded size (zip bomb), Pre hashes
        // every selected entry once.
        originalProvesNotApplied true
        rebuild (fun a ->
            let files = [ for e in a.Pre["entries"].AsArray() do if strOf e["kind"] = "file" then yield strOf e["target"] ]
            reply [ "files", (JsonArray(files |> List.map jstr |> Array.ofList) :> JsonNode) ])
        run (fun a ->
            io (fun () ->
                let z = a.Get xArchive
                let pre = a.Pre
                match strOf pre["archiveState"] with
                | "missing" -> Error(FileNotFound z)
                | "invalid" -> Error(FormatError(sprintf "not a zip archive: %s" z))
                | _ when not (isNull (strOf pre["unsafeEntry"])) -> Error(FormatError(sprintf "unsafe entry (outside the destination, through a link, a device name, or a duplicate): %s" (strOf pre["unsafeEntry"])))
                | _ ->
                    Directory.CreateDirectory(a.Get xDest) |> ignore
                    use zf = ZipFile.OpenRead z
                    let files = ResizeArray<string>()
                    let mutable bad : string option = None
                    for e in pre["entries"].AsArray() do
                        let t = strOf e["target"]
                        // Re-checked right before every write (no-follow: links are detected, never traversed), also for the
                        // directories we create ourselves. After a partial write this is an IoError (MaybeAfterEffect).
                        if bad.IsNone then
                            match linkBelow (a.Get xDest) t with
                            | Some l -> bad <- Some l
                            | None ->
                                if strOf e["kind"] = "dir" then Directory.CreateDirectory t |> ignore
                                else
                                    Directory.CreateDirectory(Path.GetDirectoryName t) |> ignore
                                    match linkBelow (a.Get xDest) t with
                                    | Some l -> bad <- Some l
                                    | None ->
                                        // Write to a temp file in the same (checked) parent, created exclusively (CreateNew =
                                        // O_EXCL, never follows a link), then rename over the target: rename replaces a final-
                                        // component link instead of following it and breaks hard links. RESIDUAL RISK: the parent
                                        // directories are still resolved by path, so a process that can write to the destination
                                        // can swap an intermediate directory for a link between the check and the write (needs
                                        // openat/O_NOFOLLOW per component). The destination must not be writable by an untrusted
                                        // concurrent process.
                                        let tmp = Path.Combine(Path.GetDirectoryName t, ".truestep-x-" + Guid.NewGuid().ToString("N"))
                                        try
                                            (use src = (zf.GetEntry(strOf e["name"])).Open()
                                             use dst = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write, FileShare.None)
                                             src.CopyTo dst)
                                            File.Move(tmp, t, true)
                                        finally
                                            if File.Exists tmp then File.Delete tmp
                                        files.Add t
                    match bad with
                    | Some l -> Error(IoError(sprintf "a link appeared on the way: %s" l))
                    | None -> Ok(reply [ "files", (JsonArray(files |> Seq.map jstr |> Array.ofSeq) :> JsonNode) ])))
    }

let all : Action list = [ compress; extract ]
