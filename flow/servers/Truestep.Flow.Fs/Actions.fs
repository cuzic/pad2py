module Truestep.Flow.Fs.Actions

open System
open System.IO
open System.Text
open System.Threading
open System.Text.Json.Nodes
open System.Runtime.InteropServices
open Truestep.Flow.Actions.Json
open Truestep.Flow.Actions.Schema
open Truestep.Flow.Actions.Dsl

// Error code = case name (stable, machine-readable). Payload = detail for the message.
type FsError =
    | SourceNotFound of string
    | DestinationDirectoryNotFound of string
    | SameFile of string
    | FileNotFound of string
    /// Create-new found the name taken. Nothing was written, so this is BeforeEffect.
    | DestinationExists of string
    | IoError of string

/// flow spec: IoError can happen halfway through the effect (a partly written file), so it is MaybeAfterEffect.
let fsErrorTiming = function
    | SourceNotFound _ | DestinationDirectoryNotFound _ | SameFile _ | FileNotFound _ | DestinationExists _ -> BeforeEffect
    | IoError _ -> MaybeAfterEffect

let describeFsError = function
    | SourceNotFound p -> sprintf "source file not found: %s" p
    | DestinationDirectoryNotFound p -> sprintf "destination directory not found: %s" p
    | SameFile p -> sprintf "source and destination are the same file: %s" p
    | FileNotFound p -> sprintf "file not found: %s" p
    | DestinationExists p -> sprintf "destination already exists (create-new): %s" p
    | IoError m -> m

/// Raised by `FsOps.Copy` (create-new) when the name is already taken. Nothing was written.
exception DestinationExistsException of string

/// Run an I/O body, turning IO exceptions into IoError.
let private io (f: unit -> Result<JsonObject, FsError>) =
    try f () with
    | DestinationExistsException p -> Error(DestinationExists p)
    | :? IOException as e -> Error(IoError e.Message)
    | :? UnauthorizedAccessException as e -> Error(IoError e.Message)

type IfExists = DoNothing | Overwrite | AddSequentialSuffix | Fail

/// The operations that change or hash files, as a record. Production uses `realOps`; tests build the actions with
/// faulty ops (inject a failure, or change the world at a chosen moment). There is no global hook: whoever builds
/// the actions decides, and the shipped server builds them with `realOps`.
type FsOps =
    { /// Copy src to dst. overwrite = false is create-new: DestinationExistsException if the name is taken
      /// (decided atomically by the file system, not by a prior Exists check).
      Copy: string -> string -> bool -> unit
      Delete: string -> unit
      /// All bytes of a file (fs.read_text).
      Read: string -> byte[]
      /// SHA-256 of the whole file, hex. Must check the token between chunks.
      Hash: CancellationToken -> string -> string
      /// SHA-256 of the first and last 64 KiB (identity fallback), hex.
      HashEnds: CancellationToken -> string -> string
      /// Which file is at this path, as the OS says, and whether that id can be trusted to tell two files apart
      /// (see `identityInfo`), from ONE call (one open, so the file cannot be swapped between the two answers).
      /// id = null when the platform has no such notion. strong = false (Weak): the delete's "Original proves not
      /// applied" is withdrawn for this call, so a reconcile that sees the file becomes OutcomeUnknown.
      Identity: string -> string * bool }

/// Hash up to `limit` bytes (all of them if limit < 0) from the current position, in chunks that check the token.
let private hashStream (ct: CancellationToken) (s: Stream) (limit: int64) : string =
    use h = Security.Cryptography.IncrementalHash.CreateHash Security.Cryptography.HashAlgorithmName.SHA256
    let buf = Array.zeroCreate<byte> 65536
    let mutable left = limit
    let mutable fin = false
    while not fin && left <> 0L do
        ct.ThrowIfCancellationRequested()
        let n = s.Read(buf, 0, (if left < 0L then buf.Length else Operators.int (min left (int64 buf.Length))))
        if n = 0 then fin <- true
        else
            h.AppendData(buf, 0, n)
            if left > 0L then left <- left - int64 n
    Convert.ToHexString(h.GetHashAndReset()).ToLowerInvariant()

let private sha256Of (ct: CancellationToken) (p: string) =
    use f = new FileStream(p, FileMode.Open, FileAccess.Read, FileShare.ReadWrite ||| FileShare.Delete)
    hashStream ct f -1L

let private hashEnds (ct: CancellationToken) (p: string) =
    use f = new FileStream(p, FileMode.Open, FileAccess.Read, FileShare.ReadWrite ||| FileShare.Delete)
    let len = f.Length
    let first = hashStream ct f 65536L
    let last =
        if len > 65536L then
            f.Seek(max 65536L (len - 65536L), SeekOrigin.Begin) |> ignore
            hashStream ct f 65536L
        else ""
    first + "/" + last

/// Windows file names are case-insensitive: C:\A.txt and c:\a.txt are the same file.
let private pathComparison = if OperatingSystem.IsWindows() then StringComparison.OrdinalIgnoreCase else StringComparison.Ordinal

/// "a.txt" -> "a (1).txt", "a (2).txt", ... first name that is free.
let private sequentialName (path: string) =
    let dir = IO.Path.GetDirectoryName path
    let stem = IO.Path.GetFileNameWithoutExtension path
    let ext = IO.Path.GetExtension path
    Seq.initInfinite (fun i -> IO.Path.Combine(dir, sprintf "%s (%d)%s" stem (i + 1) ext))
    |> Seq.find (fun p -> not (File.Exists p || Directory.Exists p))

/// "Same file" fingerprint for large inputs: size + last write time (no hashing).
let private sizeAndTime (p: string) =
    let i = FileInfo p
    int64 i.Length, i.LastWriteTimeUtc.Ticks

[<Struct; StructLayout(LayoutKind.Sequential)>]
type private ByHandleFileInfo =
    val mutable FileAttributes: uint32
    val mutable CreationLow: uint32
    val mutable CreationHigh: uint32
    val mutable AccessLow: uint32
    val mutable AccessHigh: uint32
    val mutable WriteLow: uint32
    val mutable WriteHigh: uint32
    val mutable VolumeSerial: uint32
    val mutable SizeHigh: uint32
    val mutable SizeLow: uint32
    val mutable Links: uint32
    val mutable IndexHigh: uint32
    val mutable IndexLow: uint32

/// FILE_ID_INFO (128-bit file id; NTFS and ReFS).
[<Struct; StructLayout(LayoutKind.Sequential)>]
type private FileIdInfo =
    val mutable VolumeSerial: uint64
    val mutable Id0: uint64
    val mutable Id1: uint64

module private Native =
    [<DllImport("kernel32.dll", SetLastError = true)>]
    extern bool GetFileInformationByHandle(nativeint file, ByHandleFileInfo& info)
    [<DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)>]
    extern nativeint CreateFileW(string name, uint32 access, uint32 share, nativeint security, uint32 disposition, uint32 flags, nativeint template)
    /// FileIdInfo = 18.
    [<DllImport("kernel32.dll", SetLastError = true)>]
    extern bool GetFileInformationByHandleEx(nativeint file, int infoClass, FileIdInfo& info, uint32 size)
    /// Same call with a raw buffer, for FileRemoteProtocolInfo = 13 (FILE_REMOTE_PROTOCOL_INFO, 116 bytes).
    [<DllImport("kernel32.dll", EntryPoint = "GetFileInformationByHandleEx", SetLastError = true)>]
    extern bool GetFileInformationByHandleExRaw(nativeint file, int infoClass, byte[] buf, uint32 size)
    [<DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)>]
    extern bool GetVolumeInformationByHandleW(nativeint file, StringBuilder volumeName, uint32 volumeNameSize, uint32& serial, uint32& maxComponent, uint32& flags, StringBuilder fsName, uint32 fsNameSize)
    [<DllImport("kernel32.dll")>]
    extern uint32 GetACP()
    /// Linux statx(2). Unlike stat(2), the layout of `struct statx` (256 bytes) is the same on every architecture.
    [<DllImport("libc", EntryPoint = "statx", SetLastError = true)>]
    extern int statx(int dirfd, string path, int flags, uint32 mask, byte[] buf)
    /// Linux statfs(2). `struct statfs` differs per architecture, but f_type is always the FIRST field (`long`, 8 bytes on
    /// x86_64 / aarch64): only the first 8 bytes are read, from a buffer far larger than any layout (256 bytes).
    [<DllImport("libc", EntryPoint = "statfs", SetLastError = true)>]
    extern int statfs(string path, byte[] buf)

/// Open a file for its identity only: FILE_READ_ATTRIBUTES (0x80), so a file the user may delete but not read still has
/// an identity; FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, so a link is identified as itself.
/// WINDOWS-ONLY, COMPILE-ONLY on the Linux host that built this.
let private openForIdentity (p: string) : Microsoft.Win32.SafeHandles.SafeFileHandle =
    let h = Native.CreateFileW(p, 0x80u, 7u, 0n, 3u, 0x02200000u, 0n)
    if h = -1n then raise (IOException(sprintf "cannot open %s for its identity (error %d)" p (Marshal.GetLastWin32Error())))
    new Microsoft.Win32.SafeHandles.SafeFileHandle(h, true)

/// Strong identity is an ALLOWLIST; everything else is Weak (the same list is in the ADR).
/// Windows: strong only for a LOCAL volume whose file system is NTFS, or ReFS with a non-zero 128-bit id.
/// "Local" = GetFileInformationByHandleEx(FileRemoteProtocolInfo = 13) FAILS with ERROR_INVALID_PARAMETER (87), which
/// is what a local file does; it succeeds for a file on a network redirector (SMB, ...), whose file-system name and
/// ids come from the server (Samba reports "NTFS" while the ids are ext4 inodes that get reused) -> Weak. Any other
/// error also counts as Weak (fail-closed). (GetDriveType = DRIVE_FIXED would need the volume root; this needs none.)
/// FAT/exFAT derive the "file id" from the directory-entry position (re-creation can reuse it): Weak.
/// WINDOWS-ONLY, COMPILE-ONLY.
let private windowsIdentity (p: string) : string * bool =
    use h = openForIdentity p
    let hh = h.DangerousGetHandle()
    let fsName = StringBuilder(64)
    let mutable serial, maxComp, flags = 0u, 0u, 0u
    let fsKnown = Native.GetVolumeInformationByHandleW(hh, null, 0u, &serial, &maxComp, &flags, fsName, 64u)
    let fs = if fsKnown then fsName.ToString() else ""
    let local =
        let buf = Array.zeroCreate<byte> 512
        not (Native.GetFileInformationByHandleExRaw(hh, 13, buf, uint32 buf.Length)) && Marshal.GetLastWin32Error() = 87
    let mutable x = FileIdInfo()
    if Native.GetFileInformationByHandleEx(hh, 18, &x, uint32 (Marshal.SizeOf<FileIdInfo>())) && (x.Id0 <> 0UL || x.Id1 <> 0UL) then
        sprintf "win128:%016x:%016x%016x" x.VolumeSerial x.Id1 x.Id0, (local && (fs = "NTFS" || fs = "ReFS"))
    else
        let mutable info = ByHandleFileInfo()
        if Native.GetFileInformationByHandle(hh, &info) then
            let zero = info.IndexHigh = 0u && info.IndexLow = 0u
            sprintf "win:%08x:%08x%08x" info.VolumeSerial info.IndexHigh info.IndexLow, (local && fs = "NTFS" && not zero)
        else null, false

/// Linux file systems whose (dev, inode, btime) is a strong identity: local, inode numbers are only re-used together
/// with a new birth time. `f_type` magic numbers from linux/magic.h: EXT2/3/4_SUPER_MAGIC 0xEF53, XFS_SUPER_MAGIC
/// 0x58465342 ("XFSB"), BTRFS_SUPER_MAGIC 0x9123683E, TMPFS_MAGIC 0x01021994, F2FS_SUPER_MAGIC 0xF2F52010.
/// Everything else (nfs, cifs, smb2, fuse, vfat, exfat, overlayfs, unknown) is Weak.
let linuxStrongFs (fType: int64) : bool =
    match fType &&& 0xFFFFFFFFL with
    | 0xEF53L | 0x58465342L | 0x9123683EL | 0x01021994L | 0xF2F52010L -> true
    | _ -> false

/// f_type of the file system that holds the directory entry `p` (the directory is asked, not `p`: statfs follows
/// links, and a link lives in its directory's file system). Little-endian 64-bit layout assumed (first 8 bytes).
let private fsTypeOf (p: string) : int64 option =
    let dir = match IO.Path.GetDirectoryName(IO.Path.GetFullPath p) with null | "" -> "/" | d -> d
    let buf = Array.zeroCreate<byte> 256
    if Native.statfs(dir, buf) = 0 then Some(BitConverter.ToInt64(buf, 0)) else None

/// Windows: 128-bit file id (FileIdInfo) where available, else volume serial + 64-bit index (see `windowsIdentity`).
/// Linux: device + inode + BIRTH time (ns) from statx, with AT_SYMLINK_NOFOLLOW (File.Delete removes the link itself, so a
/// link is identified as itself, not as its target). The birth time matters because ext4 re-uses inode numbers after a
/// delete, and .NET's CreationTimeUtc is NOT usable here: on Linux it returns the EARLIER of birth time and mtime
/// (measured: after SetLastWriteTime to an old date, CreationTimeUtc reads back that old date).
/// Null when the platform or file system offers none (macOS, no statx, no btime).
/// Returns (id, strong). Linux: strong only when the containing directory's file system is in `linuxStrongFs` AND btime
/// is present (vfat, exfat, cifs and NFS can report a btime too, but their ids are not stable across delete + restore);
/// Windows see `windowsIdentity`.
let private identityInfo (p: string) : string * bool =
    if OperatingSystem.IsWindows() then windowsIdentity p
    elif OperatingSystem.IsLinux() then
        try
            let buf = Array.zeroCreate<byte> 256
            // AT_FDCWD = -100; flags = AT_SYMLINK_NOFOLLOW (0x100); mask = STATX_BASIC_STATS | STATX_BTIME
            if Native.statx(-100, p, 0x100, 0xfffu, buf) <> 0 then null, false
            elif (BitConverter.ToUInt32(buf, 0) &&& 0x800u) = 0u then null, false // btime not provided
            else
                let ino = BitConverter.ToUInt64(buf, 32)
                let btimeSec, btimeNsec = BitConverter.ToInt64(buf, 80), BitConverter.ToUInt32(buf, 88)
                let devMajor, devMinor = BitConverter.ToUInt32(buf, 136), BitConverter.ToUInt32(buf, 140)
                let strong = (match fsTypeOf p with Some t -> linuxStrongFs t | None -> false)
                sprintf "linux:%x.%x:%x:%d.%09d" devMajor devMinor ino btimeSec btimeNsec, strong
        with :? DllNotFoundException | :? EntryPointNotFoundException -> null, false
    else null, false

let realOps =
    { Copy =
        fun src dst overwrite ->
            if overwrite then File.Copy(src, dst, true)
            else
                // CreateNew is atomic: it fails (and writes nothing) if the name is taken. Once we own the name, copy over it.
                (try (new FileStream(dst, FileMode.CreateNew, FileAccess.Write)).Dispose()
                 with :? IOException when File.Exists dst -> raise (DestinationExistsException dst))
                File.Copy(src, dst, true)
      Delete = File.Delete
      Read = File.ReadAllBytes
      Hash = sha256Of
      HashEnds = hashEnds
      Identity = (fun p -> let (id, strong) = identityInfo p in id, (not (isNull id) && strong)) }

/// "Which file is this" for delete. BCL has no inode API, so `identityInfo` asks the OS (see there). Where that returns
/// nothing, the identity falls back to size + mtime + SHA-256 of the first and last 64 KiB. On Windows the creation time
/// is part of it. Returns the identity and whether it is Strong (see `FsOps.IdentityStrong`); the fallback is Weak.
/// Residual risk (flow spec): a Weak identity can match a different file, so the runtime never lets the original state
/// prove "not applied" for such a call.
let private identityOf (ops: FsOps) (ct: CancellationToken) (p: string) : JsonObject * bool =
    let i = FileInfo p
    let o = reply [ "size", int (int64 i.Length); "mtimeTicks", int i.LastWriteTimeUtc.Ticks ]
    if OperatingSystem.IsWindows() then o["creationTicks"] <- int i.CreationTimeUtc.Ticks
    let (id, strong) = ops.Identity p
    o["fileId"] <- (match id with null -> null | id -> str id)
    if isNull id then o["edgesSha256"] <- str (ops.HashEnds ct p)
    o, (not (isNull id) && strong)

/// Identity of a FOLDER (same OS ids and the same strong/weak allowlist as files: `identityInfo` asks statx / FileIdInfo
/// about the directory entry itself, links not followed). Returns { fileId } (null id = platform offers none) and Strong.
let dirIdentity (p: string) : JsonObject * bool =
    let (id, strong) = identityInfo p
    reply [ "fileId", (match id with null -> null | id -> str id) ], (not (isNull id) && strong)

let private optStr (n: JsonNode) = if isNull n then None else Some(n.GetValue<string>())
let private nullable (o: string option) : JsonNode = match o with Some s -> str s | None -> null

/// Resolve the real destination: an existing folder means "same file name inside it".
let private resolveDst (src: string) (dst0: string) = if Directory.Exists dst0 then IO.Path.Combine(dst0, IO.Path.GetFileName src) else dst0

let encodings = [ "utf-8"; "utf-8-bom"; "shift_jis"; "utf-16le"; "system-default" ]

/// "system-default" is the ANSI code page of the machine, like PAD (cp932 on a Japanese Windows).
/// .NET's Encoding.Default is always UTF-8, so it cannot be used. Needs CodePagesEncodingProvider (see Program.fs).
///   Windows: the system ANSI code page from GetACP (what PAD on .NET Framework uses). NOT the culture's: the user's
///   format culture can differ from the system code page.
///   Elsewhere: UTF-8. Measured on Linux: CultureInfo.TextInfo.ANSICodePage returns 1252 for the invariant and en-US
///   cultures and 932 for ja-JP, i.e. it follows the LANG setting, not any system code page, so it is not a
///   deterministic choice. UTF-8 is (and a golden pins it).
let private systemDefault =
    lazy
        (if OperatingSystem.IsWindows() then Encoding.GetEncoding(Operators.int (Native.GetACP()))
         else UTF8Encoding(false) :> Encoding)

let encodingOf = function
    | "utf-8" -> UTF8Encoding(false) :> Encoding
    | "utf-8-bom" -> UTF8Encoding(true) :> Encoding
    | "shift_jis" -> Encoding.GetEncoding 932
    | "utf-16le" -> UnicodeEncoding(false, true) :> Encoding
    | _ -> systemDefault.Value

// Typed argument handles: the name and the type are written once; a body reads them with `a.Get`.
let private source = Arg.path "source" "コピー元ファイル"
let private destination = Arg.path "destination" "コピー先(ファイルパス、または既存フォルダ)"
let private ifExists = Arg.enumOr<IfExists> "ifExists" "コピー先に同名ファイルがあるとき" DoNothing
let private readPath = Arg.path "path" "読み込むファイル"
let private encoding = Arg.choiceOr "encoding" "文字コード" encodings "utf-8"
let private deletePath = Arg.path "path" "削除するファイル"

type FsActions = { CopyFile: Action; ReadText: Action; DeleteFile: Action }

let private actions (ops: FsOps) : FsActions =
  let copyFile =
    action<FsError> "fs.copy_file" "ファイルをコピーする" {
        arg source
        arg destination
        arg ifExists
        returns (record [ "destination", Path; "skipped", Bool ])
        // DoNothing/Overwrite repeat harmlessly; AddSequentialSuffix creates another file on every repeat.
        // Worst case: Overwrite loses data AND AddSequentialSuffix is not idempotent, so callId is required.
        spawns false // no child process: the effect is in this process
        safetyBy Safety.destructiveRepeating (fun a ->
            match a.Get ifExists with
            | DoNothing | Fail -> Safety.additive
            | Overwrite -> Safety.destructive
            | AddSequentialSuffix -> Safety.additiveRepeating)
        errors describeFsError fsErrorTiming
        // capturePre is the ONLY place where decisions are made: which file is the destination, and what to do
        // ("skip" | "create" | "overwrite"). AddSequentialSuffix picks a free name HERE, so a retry after a crash looks at
        // the same file. The last I/O is the source hash.
        capturePre (fun a ->
            let src = a.Get source
            let dst = resolveDst src (a.Get destination)
            let baseExisted = File.Exists dst
            let chosen, action =
                if not baseExisted then dst, "create"
                else
                    match a.Get ifExists with
                    | DoNothing -> dst, "skip"
                    | Fail -> dst, "fail"
                    | Overwrite -> dst, "overwrite"
                    | AddSequentialSuffix -> sequentialName dst, "create"
            let chosenExisted = File.Exists chosen
            let chosenSha = if chosenExisted then Some(ops.Hash a.Ct chosen) else None
            let srcSha = if File.Exists src then Some(ops.Hash a.Ct src) else None
            reply [ "destination", str chosen
                    "base", str dst
                    "action", str action
                    "baseExisted", bool baseExisted
                    "destinationExisted", bool chosenExisted
                    "destinationSha256", nullable chosenSha
                    "sourceSha256", nullable srcSha
                    "sourceSize", (if File.Exists src then int (FileInfo(src).Length) else null) ])
        // Right before the effect: is the world still what Pre decided on? (existence of the base name and of the chosen
        // name; for overwrite, that the file we are about to replace still has the content Pre saw.)
        guard (fun a ->
            let p = a.Pre
            let b, c = p["base"].GetValue<string>(), p["destination"].GetValue<string>()
            if File.Exists b <> p["baseExisted"].GetValue<bool>() then Some(sprintf "existence of %s changed" b)
            elif File.Exists c <> p["destinationExisted"].GetValue<bool>() then Some(sprintf "existence of %s changed" c)
            elif p["action"].GetValue<string>() = "overwrite" && Some(ops.Hash a.Ct c) <> optStr p["destinationSha256"] then Some(sprintf "content of %s changed" c)
            elif p["action"].GetValue<string>() = "skip" then None
            else
                // the source too: it must still be what Pre hashed (existence, size, SHA-256)
                let src = a.Get source
                let existsNow = File.Exists src
                if existsNow <> not (isNull p["sourceSha256"]) then Some(sprintf "existence of %s changed" src)
                elif not existsNow then None
                elif int64 (FileInfo(src).Length) <> p["sourceSize"].GetValue<int64>() then Some(sprintf "size of %s changed" src)
                elif Some(ops.Hash a.Ct src) <> optStr p["sourceSha256"] then Some(sprintf "content of %s changed" src)
                else None)
        // Independent observation: reopen the destination and compare size + SHA-256 with the source as it was before the call.
        verify "コピー先を開き直し、サイズと SHA-256 をコピー元と比べる(スキップ時はコピー先が変わっていないことを確かめる)" (fun a ->
            let pre = a.Pre
            let dst = pre["destination"].GetValue<string>()
            let skipped = pre["action"].GetValue<string>() = "skip"
            let failed = pre["action"].GetValue<string>() = "fail"
            let existedBefore = pre["destinationExisted"].GetValue<bool>()
            let preDstSha = optStr pre["destinationSha256"]
            let srcSha = optStr pre["sourceSha256"]
            if not (File.Exists dst) then
                // Absent is the original state only if nothing was there before; otherwise someone removed it.
                if existedBefore then Neither(reply [ "check", str "destination-vanished"; "path", str dst ])
                else Original(reply [ "check", str "destination-absent"; "path", str dst ])
            else
                let size, sha = int64 (FileInfo(dst).Length), ops.Hash a.Ct dst
                let evidence check = reply [ "check", str check; "path", str dst; "size", int size; "sha256", str sha ]
                if skipped then
                    if Some sha = preDstSha then Intended(evidence "unchanged") else Neither(evidence "changed-though-skipped")
                elif failed then
                    // Fail refuses before any effect: the destination must still be what Pre saw.
                    if Some sha = preDstSha then Original(evidence "unchanged") else Neither(evidence "changed-though-failed")
                elif Some sha = srcSha && size = pre["sourceSize"].GetValue<int64>() then Intended(evidence "reopen-compare")
                elif existedBefore && Some sha = preDstSha then Original(evidence "destination-unchanged")
                else Neither(evidence "content-differs"))
        // Why Original proves "not applied" here: the destination was decided in Pre and re-checked by `guard` right before
        // the effect; create-new is atomic (the name is ours or the call fails with nothing written); a local copy is
        // synchronous with no queue behind it. So "the chosen path is still absent / still holds Pre's content" means the
        // copy did not happen. (A network share with client-side caching would need a settle delay instead.)
        originalProvesNotApplied true
        rebuild (fun a -> reply [ "destination", str (a.Pre["destination"].GetValue<string>()); "skipped", bool (a.Pre["action"].GetValue<string>() = "skip") ])
        // run executes what Pre decided and re-derives nothing from the world. Only argument validation is checked here.
        run (fun a ->
            io (fun () ->
                let src = a.Get source
                let dst = a.Pre["destination"].GetValue<string>()
                let result p skipped = Ok(reply [ "destination", str p; "skipped", bool skipped ])
                if not (File.Exists src) then Error(SourceNotFound src)
                elif not (Directory.Exists(IO.Path.GetDirectoryName(IO.Path.GetFullPath dst))) then
                    Error(DestinationDirectoryNotFound(IO.Path.GetDirectoryName(IO.Path.GetFullPath dst)))
                elif String.Equals(IO.Path.GetFullPath src, IO.Path.GetFullPath dst, pathComparison) then Error(SameFile src)
                else
                    match a.Pre["action"].GetValue<string>() with
                    | "skip" -> result dst true
                    | "fail" -> Error(DestinationExists dst)
                    | "overwrite" -> ops.Copy src dst true; result dst false
                    | _ -> ops.Copy src dst false; result dst false))
    }

  let readText =
    action<FsError> "fs.read_text" "テキストファイルを文字列として読み込む" {
        arg readPath
        arg encoding
        returns (record [ "text", Str; "length", Int ])
        safety Safety.readOnly
        errors describeFsError fsErrorTiming
        // A read has no effect to confirm. The one thing that can still be checked independently is that the file
        // did not change while it was being read (a torn read): size + last write time before and after.
        capturePre (fun a ->
            let p = a.Get readPath
            if File.Exists p then (let (sz, t) = sizeAndTime p in reply [ "size", int sz; "mtimeTicks", int t ]) else reply [])
        verify "読み込みの前後でファイルのサイズと更新時刻が変わっていない(読み込み中に書き換えられていない)ことを確かめる" (fun a ->
            let p = a.Get readPath
            if not (File.Exists p) then Neither(reply [ "check", str "file-vanished"; "path", str p ])
            else
                let (sz, t) = sizeAndTime p
                let ev = reply [ "check", str "stable-during-read"; "path", str p; "size", int sz ]
                if not (isNull a.Pre["size"]) && a.Pre["size"].GetValue<int64>() = sz && a.Pre["mtimeTicks"].GetValue<int64>() = t then Intended ev
                else Neither ev)
        run (fun a ->
            io (fun () ->
                let p = a.Get readPath
                if not (File.Exists p) then Error(FileNotFound p)
                else
                    let enc = encodingOf (a.Get encoding)
                    let bytes = ops.Read p
                    // Like StreamReader: skip a BOM that matches the chosen encoding.
                    let pre = enc.GetPreamble()
                    let skip = if pre.Length > 0 && bytes.AsSpan().StartsWith(ReadOnlySpan pre) then pre.Length else 0
                    let text = enc.GetString(bytes, skip, bytes.Length - skip)
                    Ok(reply [ "text", str text; "length", int (int64 text.Length) ])))
    }

  let deleteFile =
    action<FsError> "fs.delete_file" "ファイルを削除する" {
        arg deletePath
        returns (record [ "deleted", Path ])
        // A second delete of the same path fails with FileNotFound, so it is not idempotent.
        spawns false // no child process: the effect is in this process
        safety Safety.destructiveRepeating
        errors describeFsError fsErrorTiming
        // Pre-state: did the file exist, and WHICH file it was (identityOf: file id on Windows; birth time, size, mtime and
        // end hashes elsewhere). Size + mtime alone is not an identity: copies, restores and sync tools preserve mtime.
        capturePre (fun a ->
            let p = a.Get deletePath
            if File.Exists p then
                let (identity, strong) = identityOf ops a.Ct p
                // Weak identity withdraws "Original proves not applied" for THIS call (the runtime ANDs the flag).
                reply [ "existed", bool true; "identity", identity :> JsonNode; Truestep.Flow.Actions.Runtime.PreProvesKey, bool strong ]
            else reply [ "existed", bool false ])
        // The file we are about to delete must still be the one Pre saw. (If Pre saw none, run does not delete anything.)
        guard (fun a ->
            let p = a.Get deletePath
            if not (a.Pre["existed"].GetValue<bool>()) then None
            elif not (File.Exists p) then Some(sprintf "%s vanished" p)
            elif not (JsonNode.DeepEquals(fst (identityOf ops a.Ct p), a.Pre["identity"])) then Some(sprintf "%s is not the file that was seen" p)
            else None)
        verify "削除したパスがもう存在しないことを確かめる(削除前と同じファイルが残っていれば「未実行」と判定する)" (fun a ->
            let p = a.Get deletePath
            let existed = a.Pre["existed"].GetValue<bool>()
            if not (File.Exists p) then
                // If it never existed, nothing was deleted: absent is the ORIGINAL state, not the intended one.
                let ev = reply [ "check", str "absent"; "path", str p ]
                if existed then Intended ev else Original ev
            else
                let ev = reply [ "check", str "still-present"; "path", str p; "size", int (int64 (FileInfo(p).Length)) ]
                if existed && JsonNode.DeepEquals(fst (identityOf ops a.Ct p), a.Pre["identity"]) then Original ev else Neither ev)
        // Why Original proves "not applied": the very same file (identity, not size + mtime) is still at the path and
        // File.Delete is synchronous on a local file system. Only for a Strong identity: Pre records the per-call flag
        // (NTFS file id, or Linux statx with birth time); FAT/exFAT/SMB/fallback hash are Weak and the flag is false.
        // Residual risk: between `guard` and `File.Delete` a file can be swapped in (no handle-bound delete yet).
        originalProvesNotApplied true
        rebuild (fun a -> reply [ "deleted", str (a.Get deletePath) ])
        // Pre decided: if no file was there, there is nothing to delete, whatever the world looks like now.
        run (fun a ->
            io (fun () ->
                let p = a.Get deletePath
                if not (a.Pre["existed"].GetValue<bool>()) then Error(FileNotFound p)
                else
                    ops.Delete p
                    Ok(reply [ "deleted", str p ])))
    }
  { CopyFile = copyFile; ReadText = readText; DeleteFile = deleteFile }

let make (ops: FsOps) = actions ops
let list (a: FsActions) = [ a.CopyFile; a.ReadText; a.DeleteFile ]
/// What the shipped server registers.
let all = list (make realOps)
