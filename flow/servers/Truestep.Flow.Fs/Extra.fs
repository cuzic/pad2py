/// More fs actions (files and folders). Same pattern as `Actions.fs`: `capturePre` decides, `guard` re-checks right before
/// the effect, `run` executes what Pre decided, `verify` reopens the world through a path independent of `run`.
/// Reads that have nothing to confirm declare `unverifiable`.
module Truestep.Flow.Fs.Extra

open System
open System.IO
open System.Text
open System.Security.Cryptography
open System.Text.Json.Nodes
open Truestep.Flow.Actions.Schema
open Truestep.Flow.Actions.Dsl
module J = Truestep.Flow.Actions.Json

let private jstr = J.str
let private jbool = J.bool
let private jint = J.int
let private reply = J.reply

/// Error code = case name. The names match the codes of the conformance vectors.
type Fs2Error =
    | FileNotFound of string
    | DirectoryNotFound of string
    | AlreadyExists of string
    /// ifExists = Fail and the destination is taken. Nothing was changed (BeforeEffect).
    | DestinationExists of string
    | FormatError of string
    | InvalidArgument of string
    | LinksNotSupported of string
    | IoError of string

/// IoError can come halfway through the effect; everything else is detected before anything is changed.
let timing = function IoError _ -> MaybeAfterEffect | _ -> BeforeEffect

let describe = function
    | FileNotFound p -> sprintf "file not found: %s" p
    | DirectoryNotFound p -> sprintf "directory not found: %s" p
    | AlreadyExists p -> sprintf "already exists: %s" p
    | DestinationExists p -> sprintf "destination already exists: %s" p
    | FormatError m -> m
    | InvalidArgument m -> m
    | LinksNotSupported p -> sprintf "contains a symbolic link or reparse point (not supported in v0): %s" p
    | IoError m -> m

let private io (f: unit -> Result<JsonObject, Fs2Error>) =
    try f () with
    | :? IOException as e -> Error(IoError e.Message)
    | :? UnauthorizedAccessException as e -> Error(IoError e.Message)

let private hex (b: byte[]) = Convert.ToHexString(b).ToLowerInvariant()
let sha256Bytes (b: byte[]) = hex (SHA256.HashData b)
let sha256File (p: string) =
    use f = new FileStream(p, FileMode.Open, FileAccess.Read, FileShare.ReadWrite ||| FileShare.Delete)
    hex (SHA256.HashData f)

/// Is this entry a symbolic link / junction / reparse point? (Checked on the entry itself, never followed.)
let isLink (p: string) =
    try not (isNull (FileInfo(p).LinkTarget)) || (File.GetAttributes p &&& FileAttributes.ReparsePoint) = FileAttributes.ReparsePoint
    with _ -> false

/// One hash of a whole folder tree: every relative path, its kind, and for files the size and SHA-256. A link is hashed as
/// `l:<rel>:<target>` and never followed (no loops, nothing outside the tree is read).
let treeHash (root: string) =
    let lines = ResizeArray<string>()
    let rec walk (dir: string) =
        for p in Directory.EnumerateFileSystemEntries dir do
            let rel = Path.GetRelativePath(root, p).Replace('\\', '/')
            if isLink p then lines.Add(sprintf "l:%s:%s" rel (FileInfo(p).LinkTarget))
            elif Directory.Exists p then (lines.Add("d:" + rel); walk p)
            else lines.Add(sprintf "f:%s:%d:%s" rel (FileInfo(p).Length) (sha256File p))
    walk root
    let sorted = lines |> List.ofSeq |> List.sortWith (fun a b -> String.CompareOrdinal(a, b))
    sha256Bytes (Encoding.UTF8.GetBytes(String.Join("\n", sorted)))

/// The first link anywhere in the tree under `root` (links are not descended into).
let private firstLink (root: string) : string option =
    let rec walk (dir: string) =
        Directory.EnumerateFileSystemEntries dir
        |> Seq.tryPick (fun p -> if isLink p then Some p elif Directory.Exists p then walk p else None)
    walk root

let private pathComparison = if OperatingSystem.IsWindows() then StringComparison.OrdinalIgnoreCase else StringComparison.Ordinal
let private samePath (a: string) (b: string) = String.Equals(Path.GetFullPath a, Path.GetFullPath b, pathComparison)
let private parentOf (p: string) = Path.GetDirectoryName(Path.GetFullPath p)
let private intoFolder (src: string) (dst0: string) = if Directory.Exists dst0 then Path.Combine(dst0, Path.GetFileName src) else dst0
let private strOf (n: JsonNode) = if isNull n then null else n.GetValue<string>()
let private boolOf (n: JsonNode) = not (isNull n) && n.GetValue<bool>()
let private nullable (s: string) : JsonNode = if isNull s then null else jstr s
let private pathList (xs: string seq) = JsonArray(xs |> Seq.map jstr |> Array.ofSeq) :> JsonNode

/// The path with every existing component that is a link resolved (also links in ancestors, and a destination that is
/// itself a link); components that do not exist yet are kept as they are.
let private resolveReal (p: string) : string =
    let rec go (depth: int) (path: string) : string =
        let full = Path.GetFullPath path
        let root = Path.GetPathRoot full
        let mutable cur = root
        for seg in full.Substring(root.Length).Split([| Path.DirectorySeparatorChar; Path.AltDirectorySeparatorChar |], StringSplitOptions.RemoveEmptyEntries) do
            cur <- Path.Combine(cur, seg)
            if depth < 40 && (File.Exists cur || Directory.Exists cur) && isLink cur then
                let t = try FileInfo(cur).LinkTarget with _ -> null
                if not (isNull t) then
                    let abs = if Path.IsPathRooted t then t else Path.Combine(Path.GetDirectoryName cur, t)
                    cur <- go (depth + 1) abs
        cur
    go 0 p

/// Is `inner` the same as `outer` or under it? Both are fully resolved (links followed) first; case-insensitive on Windows.
let private isSameOrUnder (outer: string) (inner: string) =
    let n (p: string) = (resolveReal p).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
    let o, i = n outer, n inner
    String.Equals(o, i, pathComparison) || i.StartsWith(o + string Path.DirectorySeparatorChar, pathComparison)

/// A folder name that is exactly one path component (rename_folder `newName`).
let private validComponent (name: string) =
    not (String.IsNullOrWhiteSpace name) && name <> "." && name <> ".." && not (Path.IsPathRooted name)
    && name.IndexOfAny(Array.append (Path.GetInvalidFileNameChars()) [| '/'; '\\'; ':' |]) < 0

/// Pre decided the call cannot be done (code + message); nothing has been touched when `run` reports it.
let private refusal (code: string) (msg: string) (o: JsonObject) =
    o["refuse"] <- jstr code
    o["refuseMsg"] <- jstr msg
let private refusalOf (pre: JsonObject) : Fs2Error option =
    match strOf pre["refuse"] with
    | null -> None
    | "LinksNotSupported" -> Some(LinksNotSupported(strOf pre["refuseMsg"]))
    | _ -> Some(InvalidArgument(strOf pre["refuseMsg"]))

/// Follow a link at `p` (once, fully) to the real path to write to; a plain path stays as it is.
let private realPath (p: string) =
    try (match FileInfo(p).ResolveLinkTarget true with null -> p | t -> t.FullName) with _ -> p

/// The source is enumerated ONCE into a snapshot (relative directories, relative files) and only that list is copied, so
/// the copy is finite whatever the destination resolves to (it is never re-enumerated while it grows).
let private copyTree (src: string) (dst: string) =
    let dirs = ResizeArray<string>()
    let files = ResizeArray<string>()
    let rec walk (d: string) =
        for f in Directory.GetFiles d do files.Add(Path.GetRelativePath(src, f))
        for sub in Directory.GetDirectories d do
            dirs.Add(Path.GetRelativePath(src, sub))
            walk sub
    walk src
    Directory.CreateDirectory dst |> ignore
    for d in dirs do Directory.CreateDirectory(Path.Combine(dst, d)) |> ignore
    for f in files do File.Copy(Path.Combine(src, f), Path.Combine(dst, f))

let private tmpName (p: string) = p + ".truestep-tmp-" + Guid.NewGuid().ToString("N")

[<RequireQualifiedAccess>]
type WriteMode = Overwrite | Append
[<RequireQualifiedAccess>]
type MoveIfExists = DoNothing | Overwrite | Fail
[<RequireQualifiedAccess>]
type RenameIfExists = Fail | DoNothing | Overwrite

// ---- handles ----
let private folder = Arg.path "folder" "対象のフォルダ"
let private fpath = Arg.path "path" "対象のパス"
let private destFolder = Arg.path "destination" "移動・コピー先の既存フォルダ"

// ---- read-only (nothing to confirm) ----
let private fileExists =
    action<Fs2Error> "fs.file_exists" "ファイルが存在するか調べる" {
        arg fpath
        returns (record [ "exists", Bool ])
        safety Safety.readOnly
        errors describe timing
        unverifiable "読み取りのみ。確認する効果が無い"
        run (fun a -> Ok(reply [ "exists", jbool (File.Exists(a.Get fpath)) ]))
    }

let private folderExists =
    action<Fs2Error> "fs.folder_exists" "フォルダが存在するか調べる" {
        arg fpath
        returns (record [ "exists", Bool ])
        safety Safety.readOnly
        errors describe timing
        unverifiable "読み取りのみ。確認する効果が無い"
        run (fun a -> Ok(reply [ "exists", jbool (Directory.Exists(a.Get fpath)) ]))
    }

let private filter = Arg.strOr "filter" "ファイル名のマスク。`;` 区切りで複数(`*.txt;*.csv`)" "*"

let private recursive = Arg.boolOr "recursive" "サブフォルダも再帰的にたどる(リンクはたどらない)" false
let private sortByChoices = [ "name"; "size"; "modified"; "created" ]
let private sortBy = Arg.choiceOr "sortBy" "並べ替えの基準(同じ値のときはパスの昇順)" sortByChoices "name"
let private descending = Arg.boolOr "descending" "降順にする" false

let private listFiles =
    action<Fs2Error> "fs.list_files" "フォルダのファイルを一覧する(既定は直下のみ・パスの昇順)" {
        arg folder
        arg filter
        arg recursive
        arg sortBy
        arg descending
        returns (record [ "files", ListOf Path ])
        safety Safety.readOnly
        errors describe timing
        unverifiable "読み取りのみ。確認する効果が無い"
        run (fun a ->
            io (fun () ->
                let d = a.Get folder
                if not (Directory.Exists d) then Error(DirectoryNotFound d)
                else
                    let masks = (a.Get filter).Split(';', StringSplitOptions.RemoveEmptyEntries ||| StringSplitOptions.TrimEntries)
                    // Own walk instead of SearchOption.AllDirectories: a linked folder is never descended into (no loops).
                    let rec walk (dir: string) : string seq =
                        seq {
                            yield! masks |> Seq.collect (fun m -> Directory.EnumerateFiles(dir, m))
                            if a.Get recursive then
                                for sub in Directory.EnumerateDirectories dir do
                                    if not (isLink sub) then yield! walk sub }
                    let ordinal = Comparison<string>(fun x y -> String.CompareOrdinal(x, y))
                    let files = walk d |> Seq.distinct |> Array.ofSeq
                    let cmp : Comparison<string> =
                        let by (key: string -> IComparable) =
                            Comparison<string>(fun x y -> match (key x).CompareTo(key y) with 0 -> ordinal.Invoke(x, y) | c -> c)
                        match a.Get sortBy with
                        | "size" -> by (fun p -> FileInfo(p).Length :> IComparable)
                        | "modified" -> by (fun p -> File.GetLastWriteTimeUtc p :> IComparable)
                        | "created" -> by (fun p -> File.GetCreationTimeUtc p :> IComparable)
                        | _ -> ordinal
                    Array.Sort(files, cmp)
                    if a.Get descending then Array.Reverse files
                    Ok(reply [ "files", pathList files ])))
    }

let private listFolders =
    action<Fs2Error> "fs.list_folders" "フォルダ直下のサブフォルダを一覧する(パスの昇順)" {
        arg folder
        returns (record [ "folders", ListOf Path ])
        safety Safety.readOnly
        errors describe timing
        unverifiable "読み取りのみ。確認する効果が無い"
        run (fun a ->
            io (fun () ->
                let d = a.Get folder
                if not (Directory.Exists d) then Error(DirectoryNotFound d)
                else Ok(reply [ "folders", pathList (Directory.EnumerateDirectories d |> Seq.sortWith (fun x y -> String.CompareOrdinal(x, y))) ])))
    }

let private b64Path = Arg.path "path" "読み込むファイル"
let private readBase64 =
    action<Fs2Error> "fs.read_base64" "ファイルのバイト列を Base64 で読み込む" {
        arg b64Path
        returns (record [ "base64", Str ])
        safety Safety.readOnly
        errors describe timing
        // Same cheap check as fs.read_text: size + last write time before and after (no torn read).
        capturePre (fun a ->
            let p = a.Get b64Path
            if File.Exists p then (let i = FileInfo p in reply [ "size", jint i.Length; "mtimeTicks", jint i.LastWriteTimeUtc.Ticks ]) else reply [])
        verify "読み込みの前後でファイルのサイズと更新時刻が変わっていない(読み込み中に書き換えられていない)ことを確かめる" (fun a ->
            let p = a.Get b64Path
            if not (File.Exists p) then Neither(reply [ "check", jstr "file-vanished"; "path", jstr p ])
            else
                let i = FileInfo p
                let ev = reply [ "check", jstr "stable-during-read"; "path", jstr p; "size", jint i.Length ]
                if not (isNull a.Pre["size"]) && a.Pre["size"].GetValue<int64>() = i.Length && a.Pre["mtimeTicks"].GetValue<int64>() = i.LastWriteTimeUtc.Ticks then Intended ev
                else Neither ev)
        run (fun a ->
            io (fun () ->
                let p = a.Get b64Path
                if not (File.Exists p) then Error(FileNotFound p) else Ok(reply [ "base64", jstr (Convert.ToBase64String(File.ReadAllBytes p)) ])))
    }

// ---- fs.write_base64 ----
let private wbPath = Arg.path "path" "書き込むファイル(あれば上書き)"
let private wbData = Arg.str "base64" "書き込むバイト列(Base64)"
let private tryDecode (s: string) = try Some(Convert.FromBase64String s) with :? FormatException -> None

let private writeBase64 =
    action<Fs2Error> "fs.write_base64" "Base64 のバイト列をファイルに書き込む(上書き)" {
        arg wbPath
        arg wbData
        returns (record [ "path", Path; "bytes", Int ])
        safety Safety.destructive
        errors describe timing
        capturePre (fun a ->
            let p = a.Get wbPath
            if File.Exists p then reply [ "existed", jbool true; "sha256", jstr (sha256File p) ] else reply [ "existed", jbool false ])
        guard (fun a ->
            let p = a.Get wbPath
            let pre = a.Pre
            if File.Exists p <> boolOf pre["existed"] then Some(sprintf "existence of %s changed" p)
            elif File.Exists p && sha256File p <> strOf pre["sha256"] then Some(sprintf "content of %s changed" p)
            else None)
        verify "ファイルを開き直し、SHA-256 が書き込んだバイト列と同じことを確かめる" (fun a ->
            let p = a.Get wbPath
            let existed = boolOf a.Pre["existed"]
            match tryDecode (a.Get wbData) with
            | None -> Neither(reply [ "check", jstr "base64-invalid" ])
            | Some want ->
                if not (File.Exists p) then (if existed then Neither(reply [ "check", jstr "vanished"; "path", jstr p ]) else Original(reply [ "check", jstr "absent"; "path", jstr p ]))
                else
                    let sha = sha256File p
                    let ev = reply [ "check", jstr "reopen-compare"; "path", jstr p; "sha256", jstr sha; "bytes", jint (FileInfo(p).Length) ]
                    if sha = sha256Bytes want then Intended ev
                    elif existed && sha = strOf a.Pre["sha256"] then Original ev
                    else Neither ev)
        // The file is written to a temp name and renamed over the target: the target is either the old file or the new one.
        originalProvesNotApplied true
        rebuild (fun a -> reply [ "path", jstr (a.Get wbPath); "bytes", jint (int64 (tryDecode (a.Get wbData) |> Option.map (fun b -> b.Length) |> Option.defaultValue 0)) ])
        run (fun a ->
            io (fun () ->
                let p = a.Get wbPath
                match tryDecode (a.Get wbData) with
                | None -> Error(FormatError "base64 is not valid")
                | Some bytes ->
                    if not (Directory.Exists(parentOf p)) then Error(DirectoryNotFound(parentOf p))
                    else
                        // A link at `path` is resolved first, so the rename replaces the target file, not the link.
                        let p = realPath p
                        let tmp = tmpName p
                        try
                            File.WriteAllBytes(tmp, bytes)
                            File.Move(tmp, p, true)
                        finally (try File.Delete tmp with _ -> ())
                        Ok(reply [ "path", jstr p; "bytes", jint (int64 bytes.Length) ])))
    }

// ---- fs.write_text ----
let private wtPath = Arg.path "path" "書き込むファイル"
let private wtText = Arg.str "text" "書き込む文字列"
let private wtEnc = Arg.choiceOr "encoding" "文字コード" Actions.encodings "utf-8"
let private wtNewLine = Arg.boolOr "appendNewLine" "末尾に改行(CRLF)を足す" false
let private wtMode = Arg.enumOr<WriteMode> "mode" "既存ファイルがあるとき(Overwrite = 置き換える、Append = 末尾に足す)" WriteMode.Overwrite

let private writeText =
    // What this call appends: the byte-order mark (only when the file starts here) and the encoded text.
    let payload (a: Args) =
        let enc = Actions.encodingOf (a.Get wtEnc)
        let body = enc.GetBytes(a.Get wtText + (if a.Get wtNewLine then "\r\n" else ""))
        if boolOf a.Pre["writeBom"] then Array.append (enc.GetPreamble()) body else body
    action<Fs2Error> "fs.write_text" "文字列をファイルに書き込む" {
        arg wtPath
        arg wtText
        arg wtEnc
        arg wtNewLine
        arg wtMode
        returns (record [ "path", Path; "bytes", Int ])
        // Overwrite repeats harmlessly; Append adds the text again on every repeat.
        spawns false // no child process: the effect is in this process
        safetyBy Safety.destructiveRepeating (fun a -> match a.Get wtMode with WriteMode.Overwrite -> Safety.destructive | WriteMode.Append -> Safety.additiveRepeating)
        errors describe timing
        capturePre (fun a ->
            let p = a.Get wtPath
            if File.Exists p then
                let size = FileInfo(p).Length
                reply [ "existed", jbool true; "size", jint size; "sha256", jstr (sha256File p)
                        "writeBom", jbool (a.Get wtMode = WriteMode.Overwrite || size = 0L) ]
            else reply [ "existed", jbool false; "writeBom", jbool true ])
        guard (fun a ->
            let p = a.Get wtPath
            let pre = a.Pre
            if File.Exists p <> boolOf pre["existed"] then Some(sprintf "existence of %s changed" p)
            elif File.Exists p && sha256File p <> strOf pre["sha256"] then Some(sprintf "content of %s changed" p)
            else None)
        verify "ファイルを開き直し、期待するバイト列(上書きは全体、追記は元の内容 + 追記分)と同じことを確かめる" (fun a ->
            let p = a.Get wtPath
            let pre = a.Pre
            let existed = boolOf pre["existed"]
            let add = payload a
            if not (File.Exists p) then (if existed then Neither(reply [ "check", jstr "vanished"; "path", jstr p ]) else Original(reply [ "check", jstr "absent"; "path", jstr p ]))
            else
                let bytes = File.ReadAllBytes p
                let sha = sha256Bytes bytes
                let ev = reply [ "check", jstr "reopen-compare"; "path", jstr p; "sha256", jstr sha; "bytes", jint (int64 bytes.Length) ]
                let intended =
                    match a.Get wtMode with
                    | WriteMode.Overwrite -> bytes.AsSpan().SequenceEqual(ReadOnlySpan add)
                    | WriteMode.Append ->
                        let oldSize = if existed then pre["size"].GetValue<int64>() else 0L
                        int64 bytes.Length = oldSize + int64 add.Length
                        && (not existed || sha256Bytes bytes[.. int oldSize - 1] = strOf pre["sha256"])
                        && bytes.AsSpan(int oldSize).SequenceEqual(ReadOnlySpan add)
                if intended then Intended ev
                elif existed && sha = strOf pre["sha256"] then Original ev
                else Neither ev)
        // Written to a temp name, then renamed over the target (atomic): the file is the old one or the new one.
        originalProvesNotApplied true
        rebuild (fun a -> reply [ "path", jstr (a.Get wtPath); "bytes", jint (int64 (payload a).Length) ])
        run (fun a ->
            io (fun () ->
                let p = a.Get wtPath
                let add = payload a
                if not (Directory.Exists(parentOf p)) then Error(DirectoryNotFound(parentOf p))
                else
                    let p = realPath p
                    let tmp = tmpName p
                    try
                        if a.Get wtMode = WriteMode.Append && boolOf a.Pre["existed"] then
                            File.Copy(p, tmp)
                            use f = new FileStream(tmp, FileMode.Append, FileAccess.Write)
                            f.Write(add, 0, add.Length)
                        else File.WriteAllBytes(tmp, add)
                        File.Move(tmp, p, true)
                    finally (try File.Delete tmp with _ -> ())
                    Ok(reply [ "path", jstr p; "bytes", jint (int64 add.Length) ])))
    }

// ---- fs.move_file ----
let private mvSource = Arg.path "source" "移動元ファイル"
let private mvDest = Arg.path "destination" "移動先(ファイルパス、または既存フォルダ)"
let private mvIfExists = Arg.enumOr<MoveIfExists> "ifExists" "移動先に同名ファイルがあるとき" MoveIfExists.DoNothing

let private moveFile =
    action<Fs2Error> "fs.move_file" "ファイルを移動する(移動元と移動先が同じなら何もしない)" {
        arg mvSource
        arg mvDest
        arg mvIfExists
        returns (record [ "destination", Path; "skipped", Bool ])
        // The source path disappears, and a second call finds no source: not idempotent.
        spawns false // no child process: the effect is in this process
        safety Safety.destructiveRepeating
        errors describe timing
        capturePre (fun a ->
            let src = a.Get mvSource
            let dst = intoFolder src (a.Get mvDest)
            let srcExists = File.Exists src
            let dstExists = File.Exists dst
            let same = srcExists && samePath src dst
            let action =
                if same then "skip"
                elif dstExists && a.Get mvIfExists = MoveIfExists.DoNothing then "skip"
                elif dstExists && a.Get mvIfExists = MoveIfExists.Fail then "fail"
                else "move"
            reply [ "destination", jstr dst; "action", jstr action
                    "srcExisted", jbool srcExists; "srcSha256", nullable (if srcExists then sha256File src else null)
                    "dstExisted", jbool dstExists; "dstSha256", nullable (if dstExists && not same then sha256File dst else null) ])
        guard (fun a ->
            let src = a.Get mvSource
            let pre = a.Pre
            let dst = strOf pre["destination"]
            if File.Exists src <> boolOf pre["srcExisted"] then Some(sprintf "existence of %s changed" src)
            elif File.Exists dst <> boolOf pre["dstExisted"] then Some(sprintf "existence of %s changed" dst)
            elif File.Exists src && sha256File src <> strOf pre["srcSha256"] then Some(sprintf "content of %s changed" src)
            elif strOf pre["action"] = "move" && File.Exists dst && sha256File dst <> strOf pre["dstSha256"] then Some(sprintf "content of %s changed" dst)
            else None)
        verify "移動先を開き直して SHA-256 が移動前の移動元と同じこと、移動元が無いことを確かめる(スキップは移動元が変わっていないこと)" (fun a ->
            let src = a.Get mvSource
            let pre = a.Pre
            let dst = strOf pre["destination"]
            let srcSha = strOf pre["srcSha256"]
            let ev check = reply [ "check", jstr check; "source", jstr src; "destination", jstr dst ]
            if not (boolOf pre["srcExisted"]) then Original(ev "source-was-absent")
            elif strOf pre["action"] = "skip" then
                if File.Exists src && sha256File src = srcSha then Intended(ev "unchanged") else Neither(ev "changed-though-skipped")
            elif strOf pre["action"] = "fail" then
                if File.Exists src && sha256File src = srcSha && File.Exists dst && sha256File dst = strOf pre["dstSha256"] then Original(ev "unchanged")
                else Neither(ev "changed-though-failed")
            else
                let dstIs = File.Exists dst && sha256File dst = srcSha
                let srcThere = File.Exists src
                if dstIs && not srcThere then Intended(ev "moved")
                elif srcThere && sha256File src = srcSha && (if boolOf pre["dstExisted"] then File.Exists dst && sha256File dst = strOf pre["dstSha256"] else not (File.Exists dst)) then Original(ev "source-still-there")
                else Neither(ev "other"))
        // A same-volume move is a rename (atomic, synchronous). Across volumes File.Move is copy + delete, but every partial
        // state (copy made, source not yet deleted) is "source still there" with a changed destination = Neither, never
        // Original, so "source intact and destination untouched" still means it did not happen.
        originalProvesNotApplied true
        rebuild (fun a -> reply [ "destination", jstr (strOf a.Pre["destination"]); "skipped", jbool (strOf a.Pre["action"] = "skip") ])
        run (fun a ->
            io (fun () ->
                let src = a.Get mvSource
                let pre = a.Pre
                let dst = strOf pre["destination"]
                let result skipped = Ok(reply [ "destination", jstr dst; "skipped", jbool skipped ])
                if not (boolOf pre["srcExisted"]) then Error(FileNotFound src)
                elif not (Directory.Exists(parentOf dst)) then Error(DirectoryNotFound(parentOf dst))
                elif strOf pre["action"] = "skip" then result true
                elif strOf pre["action"] = "fail" then Error(DestinationExists dst)
                else
                    // The name appeared between guard and run: nothing happened, say so (BeforeEffect), not IoError.
                    match (try File.Move(src, dst, boolOf pre["dstExisted"]); None
                           with :? IOException when not (boolOf pre["dstExisted"]) && File.Exists dst -> Some(AlreadyExists dst)) with
                    | Some e -> Error e
                    | None -> result false))
    }

// ---- fs.rename_file ----
let private rnPath = Arg.path "path" "名前を変えるファイル"
let private rnName = Arg.str "newName" "新しい名前(ファイル名だけ)"
let private rnKeepExt = Arg.boolOr "keepExtension" "true なら元の拡張子を newName の後ろに付ける(newName は拡張子なしで渡す)" false
let private rnIfExists = Arg.enumOr<RenameIfExists> "ifExists" "同名のファイルが既にあるとき(Fail=失敗、DoNothing=何もしない、Overwrite=上書き)" RenameIfExists.Fail

let private renameFile =
    action<Fs2Error> "fs.rename_file" "ファイルの名前を同じフォルダの中で変える" {
        arg rnPath
        arg rnName
        arg rnKeepExt
        arg rnIfExists
        returns (record [ "path", Path; "skipped", Bool ])
        // After a rename the old path is gone, so a second call finds no source: not idempotent.
        spawns false // no child process: the effect is in this process
        safety Safety.destructiveRepeating
        errors describe timing
        capturePre (fun a ->
            let src = a.Get rnPath
            let name = a.Get rnName
            let srcExists = File.Exists src
            let o = reply [ "srcExisted", jbool srcExists; "srcSha256", nullable (if srcExists then sha256File src else null) ]
            if validComponent name then
                let full = if a.Get rnKeepExt then name + Path.GetExtension src else name
                let target = Path.Combine(parentOf src, full)
                let same = samePath src target
                // A change of letter case only is the same name on a case-insensitive file system: not "taken".
                let taken = (File.Exists target || Directory.Exists target) && not same
                let action =
                    if same && String.Equals(Path.GetFullPath src, Path.GetFullPath target, StringComparison.Ordinal) then "skip"
                    elif not taken then "rename"
                    else
                        match a.Get rnIfExists with
                        | RenameIfExists.Fail -> "fail"
                        | RenameIfExists.DoNothing -> "skip"
                        | RenameIfExists.Overwrite -> "rename"
                o["target"] <- jstr target
                o["targetExisted"] <- jbool taken
                o["targetSha256"] <- nullable (if taken && File.Exists target then sha256File target else null)
                o["action"] <- jstr action
            else
                // newName must be ONE path component, otherwise the "rename" would move the file elsewhere.
                o["target"] <- jstr src
                o["targetExisted"] <- jbool true
                o["targetSha256"] <- null
                o["action"] <- jstr "refused"
                refusal "InvalidArgument" (sprintf "newName must be a single file name, not a path: %s" name) o
            o)
        guard (fun a ->
            let src = a.Get rnPath
            let pre = a.Pre
            let target = strOf pre["target"]
            let taken = boolOf pre["targetExisted"]
            if File.Exists src <> boolOf pre["srcExisted"] then Some(sprintf "existence of %s changed" src)
            elif File.Exists src && sha256File src <> strOf pre["srcSha256"] then Some(sprintf "content of %s changed" src)
            elif strOf pre["action"] = "refused" then None
            elif not (samePath src target) && (File.Exists target || Directory.Exists target) <> taken then Some(sprintf "existence of %s changed" target)
            elif taken && File.Exists target && sha256File target <> strOf pre["targetSha256"] then Some(sprintf "content of %s changed" target)
            else None)
        verify "新しい名前のファイルを開き直して SHA-256 が変更前と同じこと、元の名前が無いことを確かめる(スキップと失敗は元のファイルが変わっていないこと)" (fun a ->
            let src = a.Get rnPath
            let pre = a.Pre
            let target = strOf pre["target"]
            let srcSha = strOf pre["srcSha256"]
            let act = strOf pre["action"]
            let ev check = reply [ "check", jstr check; "path", jstr src; "target", jstr target ]
            if not (boolOf pre["srcExisted"]) then Original(ev "source-was-absent")
            elif act = "refused" then Original(ev "refused")
            elif act = "skip" then
                if File.Exists src && sha256File src = srcSha then Intended(ev "unchanged") else Neither(ev "changed-though-skipped")
            elif act = "fail" then
                if File.Exists src && sha256File src = srcSha && File.Exists target && sha256File target = strOf pre["targetSha256"] then Original(ev "unchanged")
                else Neither(ev "changed-though-failed")
            else
                let tgtIs = File.Exists target && sha256File target = srcSha
                // Case-only rename on a case-insensitive file system: src and target are one entry, told apart by the name.
                let srcGone = not (File.Exists src) || (samePath src target && not (Directory.EnumerateFiles(parentOf src) |> Seq.exists (fun f -> String.Equals(f, Path.GetFullPath src, StringComparison.Ordinal))))
                if tgtIs && srcGone then Intended(ev "renamed")
                elif File.Exists src && sha256File src = srcSha && (if boolOf pre["targetExisted"] then File.Exists target && sha256File target = strOf pre["targetSha256"] else not (File.Exists target)) then Original(ev "source-still-there")
                else Neither(ev "other"))
        // Same reasoning as fs.move_file: one atomic same-folder rename; "source intact and target untouched" means not applied.
        originalProvesNotApplied true
        rebuild (fun a ->
            let skip = strOf a.Pre["action"] = "skip"
            reply [ "path", jstr (if skip then a.Get rnPath else strOf a.Pre["target"]); "skipped", jbool skip ])
        run (fun a ->
            io (fun () ->
                let src = a.Get rnPath
                let pre = a.Pre
                match refusalOf pre with
                | Some e -> Error e
                | None ->
                    let target = strOf pre["target"]
                    if not (boolOf pre["srcExisted"]) then Error(FileNotFound src)
                    elif strOf pre["action"] = "skip" then Ok(reply [ "path", jstr src; "skipped", jbool true ])
                    elif strOf pre["action"] = "fail" then Error(DestinationExists target)
                    else
                        match (try File.Move(src, target, boolOf pre["targetExisted"]); None
                               with :? IOException when not (boolOf pre["targetExisted"]) && (File.Exists target || Directory.Exists target) && not (samePath src target) -> Some(AlreadyExists target)) with
                        | Some e -> Error e
                        | None -> Ok(reply [ "path", jstr target; "skipped", jbool false ])))
    }

// ---- folders ----
let private cfName = Arg.optional "name" "作るフォルダの名前(パスではなく 1 つの名前)。指定すると `path` の下にこの名前のフォルダを作る" Codec.str

/// The folder `fs.create_folder` creates: `path`, or `path`/`name` when a name is given.
let private cfTarget (a: Args) =
    match a.Get cfName with
    | Some n -> Path.Combine(a.Get fpath, n)
    | None -> a.Get fpath

let private createFolder =
    action<Fs2Error> "fs.create_folder" "フォルダを作る(あれば何もしない)。name を指定すると path の下にその名前のフォルダを作る" {
        arg fpath
        arg cfName
        returns (record [ "path", Path; "created", Bool ])
        safety Safety.additive
        errors describe timing
        capturePre (fun a ->
            match a.Get cfName with
            | Some n when not (validComponent n) ->
                let o = reply [ "existed", jbool false; "target", jstr (a.Get fpath) ]
                refusal "InvalidArgument" (sprintf "name must be a single folder name, not a path: %s" n) o
                o
            | _ -> reply [ "existed", jbool (Directory.Exists(cfTarget a)); "target", jstr (cfTarget a) ])
        guard (fun a ->
            if not (isNull (strOf a.Pre["refuse"])) then None
            elif Directory.Exists(cfTarget a) <> boolOf a.Pre["existed"] then Some(sprintf "existence of %s changed" (cfTarget a))
            else None)
        verify "フォルダが存在することを確かめる" (fun a ->
            let p = cfTarget a
            let ev = reply [ "check", jstr "exists"; "path", jstr p ]
            if not (isNull (strOf a.Pre["refuse"])) then Original(reply [ "check", jstr "refused"; "path", jstr p ])
            elif Directory.Exists p then Intended ev
            elif boolOf a.Pre["existed"] then Neither(reply [ "check", jstr "vanished"; "path", jstr p ])
            else Original(reply [ "check", jstr "absent"; "path", jstr p ]))
        originalProvesNotApplied true
        rebuild (fun a -> reply [ "path", jstr (cfTarget a); "created", jbool (not (boolOf a.Pre["existed"])) ])
        run (fun a ->
            io (fun () ->
                match refusalOf a.Pre with
                | Some e -> Error e
                | None ->
                    let p = cfTarget a
                    if File.Exists p then Error(AlreadyExists p)
                    else
                        Directory.CreateDirectory p |> ignore
                        Ok(reply [ "path", jstr p; "created", jbool (not (boolOf a.Pre["existed"])) ])))
    }

/// What Pre records about a folder: whether it exists, the hash of its whole tree, and WHICH folder it is (its own
/// identity: same OS ids and the same strong/weak allowlist as `fs.delete_file`, via `Actions.dirIdentity`). A weak
/// identity withdraws "Original proves not applied" for this call (the runtime ANDs the flag in Pre). The tree hash alone
/// cannot tell the original folder from an identical one that was restored after the delete (sync tool, backup).
let private treePre (p: string) =
    if Directory.Exists p then
        let (id, strong) = Actions.dirIdentity p
        reply [ "existed", jbool true; "tree", jstr (treeHash p); "identity", id :> JsonNode; Truestep.Flow.Actions.Runtime.PreProvesKey, jbool strong ]
    else reply [ "existed", jbool false ]

/// Is the folder at `p` the very one Pre saw? (A Pre without identity, i.e. the folder did not exist, matches anything.)
let private sameFolder (p: string) (pre: JsonObject) =
    isNull pre["identity"] || (let now = fst (Actions.dirIdentity p) in strOf (now["fileId"]) = strOf (pre["identity"]["fileId"]))

let private treeGuard (p: string) (pre: JsonObject) =
    if Directory.Exists p <> boolOf pre["existed"] then Some(sprintf "existence of %s changed" p)
    elif Directory.Exists p && not (sameFolder p pre) then Some(sprintf "%s is not the folder that was seen" p)
    elif Directory.Exists p && treeHash p <> strOf pre["tree"] then Some(sprintf "content of %s changed" p)
    else None

let private deleteFolder =
    action<Fs2Error> "fs.delete_folder" "フォルダを中身ごと削除する" {
        arg fpath
        returns (record [ "deleted", Path ])
        spawns false // no child process: the effect is in this process
        safety Safety.destructiveRepeating // the second call finds nothing: DirectoryNotFound
        errors describe timing
        capturePre (fun a -> treePre (a.Get fpath))
        guard (fun a -> treeGuard (a.Get fpath) a.Pre)
        verify "フォルダがもう存在しないことを確かめる(削除前と同じフォルダ(同一性)・同じ中身のまま残っていれば「未実行」)" (fun a ->
            let p = a.Get fpath
            let existed = boolOf a.Pre["existed"]
            if not (Directory.Exists p) then
                let ev = reply [ "check", jstr "absent"; "path", jstr p ]
                if existed then Intended ev else Original ev
            else
                let ev = reply [ "check", jstr "still-present"; "path", jstr p ]
                // Content AND identity: an identical tree restored after the delete is a different folder (Neither).
                if existed && sameFolder p a.Pre && treeHash p = strOf a.Pre["tree"] then Original ev else Neither ev) // a partly deleted tree is Neither
        // A recursive delete is not atomic: it removes entries one by one, so "still looks like before" is not proof that
        // nothing happened (a crash mid-way leaves a partial tree, and a restore can look identical). Never withdraws
        // a "maybe applied" verdict from the reconcile.
        originalProvesNotApplied false
        rebuild (fun a -> reply [ "deleted", jstr (a.Get fpath) ])
        run (fun a ->
            io (fun () ->
                let p = a.Get fpath
                if not (boolOf a.Pre["existed"]) then Error(DirectoryNotFound p)
                else
                    Directory.Delete(p, true)
                    Ok(reply [ "deleted", jstr p ])))
    }

let private emptyFolder =
    action<Fs2Error> "fs.empty_folder" "フォルダの中身をすべて削除する(フォルダは残す)" {
        arg fpath
        returns (record [ "path", Path ])
        safety Safety.destructive
        errors describe timing
        capturePre (fun a -> treePre (a.Get fpath))
        guard (fun a -> treeGuard (a.Get fpath) a.Pre)
        verify "フォルダが空であることを確かめる(削除前と同じフォルダ・同じ中身のままなら「未実行」)" (fun a ->
            let p = a.Get fpath
            if not (Directory.Exists p) then Neither(reply [ "check", jstr "folder-missing"; "path", jstr p ])
            elif not (Directory.EnumerateFileSystemEntries p |> Seq.isEmpty) then
                let ev = reply [ "check", jstr "not-empty"; "path", jstr p ]
                if boolOf a.Pre["existed"] && sameFolder p a.Pre && treeHash p = strOf a.Pre["tree"] then Original ev else Neither ev
            else Intended(reply [ "check", jstr "empty"; "path", jstr p ]))
        // Not atomic (entry-by-entry removal), see fs.delete_folder.
        originalProvesNotApplied false
        rebuild (fun a -> reply [ "path", jstr (a.Get fpath) ])
        run (fun a ->
            io (fun () ->
                let p = a.Get fpath
                if not (boolOf a.Pre["existed"]) then Error(DirectoryNotFound p)
                else
                    // A link inside is removed as a link (File.Delete / Directory.Delete on the link entry), never followed.
                    for f in Directory.GetFiles p do File.Delete f
                    for d in Directory.GetDirectories p do (if isLink d then Directory.Delete d else Directory.Delete(d, true))
                    Ok(reply [ "path", jstr p ])))
    }

let private cfSource = Arg.path "source" "コピー元フォルダ"
let private copyFolder =
    action<Fs2Error> "fs.copy_folder" "フォルダを中身ごと、コピー先フォルダの下にコピーする(コピー先/フォルダ名)" {
        arg cfSource
        arg destFolder
        returns (record [ "destination", Path ])
        spawns false // no child process: the effect is in this process
        safety Safety.additiveRepeating // the second call finds the target: AlreadyExists
        errors describe timing
        capturePre (fun a ->
            let src = a.Get cfSource
            let target = Path.Combine(a.Get destFolder, Path.GetFileName(src.TrimEnd('/', '\\')))
            let o =
                reply [ "target", jstr target; "targetExisted", jbool (Directory.Exists target || File.Exists target)
                        "srcExisted", jbool (Directory.Exists src); "destExisted", jbool (Directory.Exists(a.Get destFolder))
                        "tree", nullable (if Directory.Exists src then treeHash src else null) ]
            if Directory.Exists src then
                // Copying a folder into itself would recurse without bound (the copy is enumerated while it grows).
                if isSameOrUnder src target then refusal "InvalidArgument" (sprintf "the destination %s is inside the source %s" target src) o
                // v0: links are neither followed nor copied as links; refuse before anything is written.
                else (match firstLink src with Some l -> refusal "LinksNotSupported" l o | None -> ())
            o)
        guard (fun a ->
            let pre = a.Pre
            let target = strOf pre["target"]
            if (Directory.Exists target || File.Exists target) <> boolOf pre["targetExisted"] then Some(sprintf "existence of %s changed" target)
            elif Directory.Exists(a.Get cfSource) <> boolOf pre["srcExisted"] then Some(sprintf "existence of %s changed" (a.Get cfSource))
            elif Directory.Exists(a.Get cfSource) && treeHash (a.Get cfSource) <> strOf pre["tree"] then Some(sprintf "content of %s changed" (a.Get cfSource))
            else None)
        verify "コピー先の中身全体のハッシュ(パス、サイズ、SHA-256)がコピー元と同じことを確かめる" (fun a ->
            let pre = a.Pre
            let target = strOf pre["target"]
            if not (boolOf pre["srcExisted"]) then Original(reply [ "check", jstr "source-was-absent" ])
            elif (refusalOf pre).IsSome then Original(reply [ "check", jstr "refused"; "path", jstr target ])
            elif Directory.Exists target then
                if treeHash target = strOf pre["tree"] then Intended(reply [ "check", jstr "tree-equal"; "path", jstr target ])
                else Neither(reply [ "check", jstr "tree-differs"; "path", jstr target ])
            elif not (File.Exists target) && not (boolOf pre["targetExisted"]) then Original(reply [ "check", jstr "absent"; "path", jstr target ])
            else Neither(reply [ "check", jstr "other"; "path", jstr target ]))
        // A recursive copy is not atomic: a crash leaves a partial target (Neither) and a finished copy can be deleted
        // again by someone else, so "target absent" cannot prove the call did not run.
        originalProvesNotApplied false
        rebuild (fun a -> reply [ "destination", jstr (strOf a.Pre["target"]) ])
        run (fun a ->
            io (fun () ->
                let pre = a.Pre
                let src = a.Get cfSource
                let target = strOf pre["target"]
                if not (boolOf pre["srcExisted"]) then Error(DirectoryNotFound src)
                elif not (boolOf pre["destExisted"]) then Error(DirectoryNotFound(a.Get destFolder))
                elif boolOf pre["targetExisted"] || Directory.Exists target || File.Exists target then Error(AlreadyExists target)
                else
                    match refusalOf pre with
                    | Some e -> Error e
                    | None ->
                        copyTree src target
                        Ok(reply [ "destination", jstr target ])))
    }

/// Observation of a folder move/rename from `src` to `target` (the tree hash and identity recorded in Pre).
let private observeMoved (src: string) (target: string) (pre: JsonObject) =
    let tree = strOf pre["tree"]
    let ev check = reply [ "check", jstr check; "source", jstr src; "destination", jstr target ]
    if not (boolOf pre["existed"]) then Original(ev "source-was-absent")
    elif Directory.Exists target && not (Directory.Exists src) && treeHash target = tree then Intended(ev "moved")
    elif Directory.Exists src && sameFolder src pre && treeHash src = tree && not (boolOf pre["targetExisted"]) && not (Directory.Exists target) then Original(ev "source-still-there")
    else Neither(ev "other")

let private mfSource = Arg.path "source" "移動元フォルダ"
let private moveFolder =
    action<Fs2Error> "fs.move_folder" "フォルダを、移動先フォルダの下に移す(移動先/フォルダ名)" {
        arg mfSource
        arg destFolder
        returns (record [ "destination", Path ])
        spawns false // no child process: the effect is in this process
        safety Safety.destructiveRepeating // the source path disappears; a second call finds nothing
        errors describe timing
        capturePre (fun a ->
            let src = a.Get mfSource
            let target = Path.Combine(a.Get destFolder, Path.GetFileName(src.TrimEnd('/', '\\')))
            let o = treePre src
            o["target"] <- jstr target
            o["targetExisted"] <- jbool (Directory.Exists target || File.Exists target)
            o["destExisted"] <- jbool (Directory.Exists(a.Get destFolder))
            if Directory.Exists src && isSameOrUnder src target then refusal "InvalidArgument" (sprintf "the destination %s is inside the source %s" target src) o
            o)
        guard (fun a ->
            let target = strOf a.Pre["target"]
            if (Directory.Exists target || File.Exists target) <> boolOf a.Pre["targetExisted"] then Some(sprintf "existence of %s changed" target)
            else treeGuard (a.Get mfSource) a.Pre)
        verify "移動先の中身全体のハッシュが移動前の移動元と同じで、移動元が無いことを確かめる" (fun a -> observeMoved (a.Get mfSource) (strOf a.Pre["target"]) a.Pre)
        // Directory.Move is a single rename(2) / MoveFileEx on one volume (atomic) and FAILS across volumes (it does not
        // fall back to copy + delete), so there is no half-moved state. Source intact + target absent = it did not
        // happen, but only if it is the SAME folder (identity in Pre, strong on allowlisted file systems; weak -> Pre
        // sets originalProvesNotApplied=false). The folder's content alone could be a restored copy.
        originalProvesNotApplied true
        rebuild (fun a -> reply [ "destination", jstr (strOf a.Pre["target"]) ])
        run (fun a ->
            io (fun () ->
                let pre = a.Pre
                let src = a.Get mfSource
                let target = strOf pre["target"]
                if not (boolOf pre["existed"]) then Error(DirectoryNotFound src)
                elif not (boolOf pre["destExisted"]) then Error(DirectoryNotFound(a.Get destFolder))
                elif boolOf pre["targetExisted"] then Error(AlreadyExists target)
                else
                    match refusalOf pre with
                    | Some e -> Error e
                    | None ->
                        // The name appeared between guard and run: nothing happened (BeforeEffect), not IoError.
                        match (try Directory.Move(src, target); None
                               with :? IOException when Directory.Exists target || File.Exists target -> Some(AlreadyExists target)) with
                        | Some e -> Error e
                        | None -> Ok(reply [ "destination", jstr target ])))
    }

let private rfPath = Arg.path "path" "名前を変えるフォルダ"
let private rfName = Arg.str "newName" "新しい名前(フォルダ名だけ)"
let private renameFolder =
    action<Fs2Error> "fs.rename_folder" "フォルダの名前を変える(同名のフォルダが既にあれば何もしない)" {
        arg rfPath
        arg rfName
        returns (record [ "path", Path; "skipped", Bool ])
        spawns false // no child process: the effect is in this process
        safety Safety.destructiveRepeating
        errors describe timing
        capturePre (fun a ->
            let src = a.Get rfPath
            let name = a.Get rfName
            let o = treePre src
            if validComponent name then
                let target = Path.Combine(parentOf src, name)
                let targetExisted = Directory.Exists target || File.Exists target
                o["target"] <- jstr target
                o["targetExisted"] <- jbool targetExisted
                o["action"] <- jstr (if targetExisted then "skip" else "rename")
            else
                // newName must be ONE path component: no separators, not . / .., not rooted, no invalid characters (':' too,
                // to rule out drive letters and alternate data streams). Otherwise the "rename" would move the folder.
                o["target"] <- jstr src
                o["targetExisted"] <- jbool true
                o["action"] <- jstr "refused"
                refusal "InvalidArgument" (sprintf "newName must be a single folder name, not a path: %s" name) o
            o)
        guard (fun a ->
            let target = strOf a.Pre["target"]
            if (Directory.Exists target || File.Exists target) <> boolOf a.Pre["targetExisted"] then Some(sprintf "existence of %s changed" target)
            else treeGuard (a.Get rfPath) a.Pre)
        verify "新しい名前のフォルダの中身全体のハッシュが元と同じで、元の名前が無いことを確かめる(スキップは元のフォルダが変わっていないこと)" (fun a ->
            let src = a.Get rfPath
            let act = strOf a.Pre["action"]
            if act = "refused" then Original(reply [ "check", jstr "refused"; "path", jstr src ])
            elif act = "skip" && boolOf a.Pre["existed"] then
                if Directory.Exists src && treeHash src = strOf a.Pre["tree"] then Intended(reply [ "check", jstr "unchanged"; "path", jstr src ]) else Neither(reply [ "check", jstr "changed-though-skipped"; "path", jstr src ])
            else observeMoved src (strOf a.Pre["target"]) a.Pre)
        // Same reasoning as fs.move_folder: one atomic same-volume rename, and "Original" requires the same folder identity.
        originalProvesNotApplied true
        rebuild (fun a ->
            let skip = strOf a.Pre["action"] = "skip"
            reply [ "path", jstr (if skip then a.Get rfPath else strOf a.Pre["target"]); "skipped", jbool skip ])
        run (fun a ->
            io (fun () ->
                let pre = a.Pre
                let src = a.Get rfPath
                match refusalOf pre with
                | Some e -> Error e
                | None ->
                    if not (boolOf pre["existed"]) then Error(DirectoryNotFound src)
                    elif strOf pre["action"] = "skip" then Ok(reply [ "path", jstr src; "skipped", jbool true ])
                    else
                        let target = strOf pre["target"]
                        match (try Directory.Move(src, target); None
                               with :? IOException when Directory.Exists target || File.Exists target -> Some(AlreadyExists target)) with
                        | Some e -> Error e
                        | None -> Ok(reply [ "path", jstr target; "skipped", jbool false ])))
    }

let all : Action list =
    [ fileExists; folderExists; listFiles; listFolders; readBase64; writeBase64; writeText; moveFile; renameFile
      createFolder; deleteFolder; emptyFolder; copyFolder; moveFolder; renameFolder ]
