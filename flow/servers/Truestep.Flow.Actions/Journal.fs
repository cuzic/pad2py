/// The durable call journal: per server and per user, append-only segments (one per process), a write-ahead `Started`
/// record before every effect and a `Finished` record before every reply. Linux only for now; the Windows parts are
/// stubs that refuse to start (TODO markers below).
///
/// Layout of a journal directory:
///   journal-id        written once (ULID), never changed: a different directory is a different journal
///   retention-log     JSON lines {retentionDays, since}: every setting this directory has been run with
///   journal.lock      short exclusive lock around every decision that is not "the owner continues its own call"
///   seg-<ULID>.jsonl  one segment per process; only its process appends; others read it
///   seg-<ULID>.exec   executor lock of the segment (shared while the process lives; children inherit it)
///   catalog.json      copy of the server's catalog (for the command line tool)
/// A line is `<JSON> TAB <CRC-32 of the JSON bytes, 8 hex digits> LF`.
module Truestep.Flow.Actions.Journal

open System
open System.IO
open System.Text
open System.Collections.Generic
open System.Text.Json
open System.Text.Json.Nodes
open System.Runtime.InteropServices
open System.Security.Cryptography
open Truestep.Flow.Actions.Store

/// The directory cannot be used safely; the server must not start.
exception JournalError of string

// ---------------------------------------------------------------------------------------------------------------
// Small pieces: CRC-32, ULID, JSON helpers
// ---------------------------------------------------------------------------------------------------------------

let private crcTable =
    Array.init 256 (fun n ->
        let mutable c = uint32 n
        for _ in 0 .. 7 do
            c <- if c &&& 1u <> 0u then 0xEDB88320u ^^^ (c >>> 1) else c >>> 1
        c)

/// CRC-32 (IEEE 802.3), the same value as Python's `zlib.crc32`.
let crc32 (data: byte[]) (len: int) : uint32 =
    let mutable c = 0xFFFFFFFFu
    for i in 0 .. len - 1 do
        c <- crcTable[int ((c ^^^ uint32 data[i]) &&& 0xFFu)] ^^^ (c >>> 8)
    c ^^^ 0xFFFFFFFFu

let private crockford = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

/// 26-character ULID: 48 bit milliseconds + 80 random bits.
let newUlid (now: DateTimeOffset) : string =
    let ms = uint64 (now.ToUnixTimeMilliseconds())
    let rnd = RandomNumberGenerator.GetBytes 10
    let sb = StringBuilder()
    for i in 9 .. -1 .. 0 do sb.Append(crockford[int ((ms >>> (i * 5)) &&& 31UL)]) |> ignore
    // 80 random bits = 16 groups of 5 bits
    let mutable acc = 0UL
    let mutable bits = 0
    for b in rnd do
        acc <- (acc <<< 8) ||| uint64 b
        bits <- bits + 8
        while bits >= 5 do
            bits <- bits - 5
            sb.Append(crockford[int ((acc >>> bits) &&& 31UL)]) |> ignore
            acc <- acc &&& ((1UL <<< bits) - 1UL)
    sb.ToString()

let private getS (r: JsonObject) (k: string) : string = match r[k] with null -> null | n -> n.GetValue<string>()
let private getI (r: JsonObject) (k: string) : int64 = match r[k] with null -> 0L | n -> n.GetValue<int64>()
let private getB (r: JsonObject) (k: string) : bool = match r[k] with null -> false | n -> n.GetValue<bool>()
let private setS (r: JsonObject) (k: string) (v: string) = if not (isNull v) then r[k] <- JsonValue.Create v
let private setI (r: JsonObject) (k: string) (v: int64) = r[k] <- JsonValue.Create v
let private setB (r: JsonObject) (k: string) (v: bool) = r[k] <- JsonValue.Create v
let private setJ (r: JsonObject) (k: string) (v: JsonNode) = if not (isNull v) then r[k] <- v.DeepClone()
let private jstr (s: string) : JsonValue = JsonValue.Create s
let private iso (t: DateTimeOffset) = t.UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss.fff'Z'")
let private parseTime (s: string) = DateTimeOffset.Parse(s, Globalization.CultureInfo.InvariantCulture, Globalization.DateTimeStyles.AssumeUniversal)

let private rowType (r: JsonObject) = getS r "t"
let private rowRev (r: JsonObject) = getI r "rev"

/// Rows that the owner's fsync makes durable: a bad line before one of them cannot be a plain torn tail.
let private fsyncClass = set [ "Segment"; "Started"; "Finished"; "Unknown"; "Resolved"; "Adopted"; "Pending"; "Expired" ]
/// Types that decide the state of a key (the others are notes).
let private stateTypes = set [ "Claimed"; "Started"; "Finished"; "Unknown"; "Reconciling"; "NotSent"; "Resolved"; "Abandoned"; "Expired" ]
let private inFlightTypes = set [ "Claimed"; "NotSent"; "Started"; "Reconciling" ]

let encodeRow (r: JsonObject) : byte[] =
    let json = Encoding.UTF8.GetBytes(r.ToJsonString())
    let crc = (crc32 json json.Length).ToString("x8")
    Array.concat [ json; [| 9uy |]; Encoding.ASCII.GetBytes crc; [| 10uy |] ]

/// None for a line whose CRC does not match or that is not a JSON object.
let decodeLine (line: byte[]) (len: int) : JsonObject option =
    let mutable tab = -1
    for i in len - 1 .. -1 .. 0 do
        if tab < 0 && line[i] = 9uy then tab <- i
    if tab < 0 || len - tab - 1 <> 8 then None
    else
        let crcText = Encoding.ASCII.GetString(line, tab + 1, 8)
        if (crc32 line tab).ToString("x8") <> crcText then None
        else
            try
                match JsonNode.Parse(ReadOnlySpan<byte>(line, 0, tab)) with
                | :? JsonObject as o when not (isNull o["t"]) -> Some o
                | _ -> None
            with _ -> None

// ---------------------------------------------------------------------------------------------------------------
// POSIX layer. Raw file descriptors on purpose: .NET's own FileStream takes advisory locks on Unix, which would fight
// with the segment locks, and a lock must belong to ONE open file description that we control.
// ---------------------------------------------------------------------------------------------------------------

module Posix =
    [<DllImport("libc", EntryPoint = "open", SetLastError = true)>]
    extern int sys_open(string path, int flags, int mode)
    [<DllImport("libc", EntryPoint = "close")>]
    extern int sys_close(int fd)
    [<DllImport("libc", EntryPoint = "write", SetLastError = true)>]
    extern nativeint sys_write(int fd, byte[] buf, nativeint count)
    [<DllImport("libc", EntryPoint = "pread", SetLastError = true)>]
    extern nativeint sys_pread(int fd, byte[] buf, nativeint count, int64 offset)
    [<DllImport("libc", EntryPoint = "fsync", SetLastError = true)>]
    extern int sys_fsync(int fd)
    [<DllImport("libc", EntryPoint = "flock", SetLastError = true)>]
    extern int sys_flock(int fd, int op)
    [<DllImport("libc", EntryPoint = "link", SetLastError = true)>]
    extern int sys_link(string oldPath, string newPath)
    [<DllImport("libc", EntryPoint = "rename", SetLastError = true)>]
    extern int sys_rename(string oldPath, string newPath)
    [<DllImport("libc", EntryPoint = "unlink", SetLastError = true)>]
    extern int sys_unlink(string path)

    let O_RDONLY, O_WRONLY, O_RDWR = 0, 1, 2
    let O_CREAT, O_EXCL, O_APPEND, O_CLOEXEC = 0x40, 0x80, 0x400, 0x80000
    let LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8
    let EEXIST, EINTR = 17, 4

    let errno () = Marshal.GetLastWin32Error()

    let openFd (path: string) (flags: int) (mode: int) : int =
        let fd = sys_open (path, flags ||| O_CLOEXEC, mode)
        if fd < 0 then raise (IOException(sprintf "open %s failed (errno %d)" path (errno ()))) else fd

    /// An fd opened WITHOUT close-on-exec (children must inherit it: the executor lock).
    let openFdInherit (path: string) (flags: int) (mode: int) : int =
        let fd = sys_open (path, flags, mode)
        if fd < 0 then raise (IOException(sprintf "open %s failed (errno %d)" path (errno ()))) else fd

    let closeFd (fd: int) = if fd >= 0 then sys_close fd |> ignore

    let writeAll (fd: int) (data: byte[]) =
        let mutable off = 0
        while off < data.Length do
            let chunk = if off = 0 then data else Array.sub data off (data.Length - off)
            let n = int (sys_write (fd, chunk, nativeint chunk.Length))
            if n < 0 then
                if errno () <> EINTR then raise (IOException(sprintf "write failed (errno %d)" (errno ())))
            else off <- off + n

    let fsyncFd (fd: int) =
        let mutable fin = false
        while not fin do
            if sys_fsync fd = 0 then fin <- true
            elif errno () <> EINTR then raise (IOException(sprintf "fsync failed (errno %d)" (errno ())))

    /// `true` when the lock was taken without waiting.
    let tryLock (fd: int) (shared: bool) : bool = sys_flock (fd, (if shared then LOCK_SH else LOCK_EX) ||| LOCK_NB) = 0
    let unlock (fd: int) = sys_flock (fd, LOCK_UN) |> ignore

    /// Everything of a file from `offset` (empty when it does not exist).
    let readFrom (path: string) (offset: int64) : byte[] =
        let fd = sys_open (path, O_RDONLY ||| O_CLOEXEC, 0)
        if fd < 0 then Array.empty
        else
            try
                use ms = new MemoryStream()
                let buf = Array.zeroCreate<byte> 65536
                let mutable fin = false
                let mutable pos = offset
                while not fin do
                    let n = int (sys_pread (fd, buf, nativeint buf.Length, pos))
                    if n < 0 && errno () = EINTR then ()
                    elif n <= 0 then fin <- true
                    else ms.Write(buf, 0, n); pos <- pos + int64 n
                ms.ToArray()
            finally sys_close fd |> ignore

    let fsyncDir (dir: string) =
        let fd = openFd dir O_RDONLY 0
        try fsyncFd fd finally closeFd fd

    /// Creates `target` with the content of `tmp` only if `target` does not exist. True if this call created it.
    let linkIfAbsent (tmp: string) (target: string) : bool =
        if sys_link (tmp, target) = 0 then true
        elif errno () = EEXIST then false
        else raise (IOException(sprintf "link %s failed (errno %d)" target (errno ())))

// ---------------------------------------------------------------------------------------------------------------
// The I/O seam. The server uses `DefaultIo`; the crash test host wraps it to die at chosen points.
// ---------------------------------------------------------------------------------------------------------------

type IJournalIo =
    /// Append one complete encoded row with a single write.
    abstract Write: fd: int * data: byte[] * rowType: string -> unit
    /// Make everything written to `fd` durable.
    abstract Sync: fd: int * rowType: string -> unit

type DefaultIo() =
    interface IJournalIo with
        member _.Write(fd, data, _) = Posix.writeAll fd data
        member _.Sync(fd, _) = Posix.fsyncFd fd

// ---------------------------------------------------------------------------------------------------------------
// Options, file system check, keys
// ---------------------------------------------------------------------------------------------------------------

type Options =
    { Dir: string
      /// Directory of `journal-keys.json` (`<config>/truestep/keys`).
      KeysDir: string
      /// Server identity as written in the Segment row (the journal directory name).
      Server: string
      RetentionDays: float
      AllowVolatile: bool
      AllowShortRetention: bool
      /// Free space needed before a Started record is written.
      MinFreeBytes: int64
      /// A segment above this size is compacted.
      CompactBytes: int64
      /// `L0` | `L1` | `io`
      Level: string
      Runtime: string
      Version: string
      /// Written to the journal directory so the command line tool can read output schemas.
      CatalogJson: string
      /// How long a decision waits for the directory lock before the call is told InFlight.
      LockWaitMs: int
      Clock: unit -> DateTimeOffset
      Io: IJournalIo }

let private xdg (envName: string) (fallback: string) =
    match Environment.GetEnvironmentVariable envName with
    | null | "" -> Path.Combine(Environment.GetFolderPath Environment.SpecialFolder.UserProfile, fallback)
    | v -> v

let defaultOptions (server: string) : Options =
    { Dir = Path.Combine(xdg "XDG_STATE_HOME" ".local/state", "truestep", "journal", server)
      KeysDir = Path.Combine(xdg "XDG_CONFIG_HOME" ".config", "truestep", "keys")
      Server = server
      RetentionDays = 7.0
      AllowVolatile = false
      AllowShortRetention = false
      MinFreeBytes = 4L * 1024L * 1024L
      CompactBytes = 16L * 1024L * 1024L
      Level = "io"
      Runtime = "truestep-fsharp"
      Version = "0.1.0"
      CatalogJson = null
      LockWaitMs = 10000
      Clock = fun () -> DateTimeOffset.UtcNow
      Io = DefaultIo() }

/// (mount point, file system type, mount options + super options) of the mount that holds `path`, from mountinfo.
let private mountOf (path: string) : (string * string * string) option =
    try
        let full = Path.GetFullPath path
        File.ReadAllLines "/proc/self/mountinfo"
        |> Array.choose (fun line ->
            let sep = line.IndexOf " - "
            if sep < 0 then None
            else
                let pre = line.Substring(0, sep).Split(' ')
                let post = line.Substring(sep + 3).Split(' ')
                if pre.Length < 6 || post.Length < 3 then None
                else
                    let mp = pre[4].Replace("\\040", " ")
                    let inside = full = mp || full.StartsWith(if mp.EndsWith "/" then mp else mp + "/")
                    if inside then Some(mp, post[0], pre[5] + "," + post[2]) else None)
        |> Array.sortByDescending (fun (mp, _, _) -> mp.Length)
        |> Array.tryHead
    with _ -> None

let private allowedFs = set [ "ext2"; "ext3"; "ext4"; "xfs"; "btrfs"; "f2fs"; "zfs" ]

/// Local file systems whose locks and fsync are known to be right. Anything else is refused.
let private checkFileSystem (opts: Options) (dir: string) =
    match mountOf dir with
    | None -> raise (JournalError(sprintf "cannot determine the file system of %s" dir))
    | Some(_, fstype, mopts) ->
        if fstype = "tmpfs" || fstype = "ramfs" then
            if not opts.AllowVolatile then
                raise (JournalError(sprintf "%s is on %s: a restart loses the journal and a call could run twice (use --journal-allow-volatile only for tests)" dir fstype))
        elif not (allowedFs.Contains fstype) then
            raise (JournalError(sprintf "%s is on file system '%s', which is not known to keep locks and fsync correct" dir fstype))
        elif mopts.Contains "nobarrier" || mopts.Contains "data=writeback" then
            raise (JournalError(sprintf "%s is mounted with options that weaken fsync (%s)" dir mopts))

let private freeBytes (dir: string) : int64 =
    match mountOf dir with
    | Some(mp, _, _) -> (try DriveInfo(mp).AvailableFreeSpace with _ -> Int64.MaxValue)
    | None -> Int64.MaxValue

/// The per-user HMAC keys. A key is created once (hard-link publication: of two racing processes one key wins).
type KeyStore(dir: string) =
    let path = Path.Combine(dir, "journal-keys.json")
    let mutable keys : (string * byte[]) list = []
    let mutable readable = true
    let load () =
        try
            if not (File.Exists path) then keys <- []
            else
                let mode = File.GetUnixFileMode path
                let bad = UnixFileMode.GroupRead ||| UnixFileMode.GroupWrite ||| UnixFileMode.GroupExecute ||| UnixFileMode.OtherRead ||| UnixFileMode.OtherWrite ||| UnixFileMode.OtherExecute
                if mode &&& bad <> enum 0 then
                    readable <- false
                    keys <- []
                else
                    let o = JsonNode.Parse(File.ReadAllText path).AsObject()
                    keys <- [ for k in o["keys"].AsArray() -> getS (k.AsObject()) "keyId", Convert.FromBase64String(getS (k.AsObject()) "key") ]
        with _ ->
            readable <- false
            keys <- []
    member _.Load() = load ()
    /// False when the file exists but may not be trusted (wrong permissions, unreadable): no key is used then.
    member _.Readable = readable
    /// Creates the key file when there is none (and the directory). Returns the keys.
    member _.EnsureKey(now: DateTimeOffset) =
        if not (File.Exists path) then
            Directory.CreateDirectory(dir, UnixFileMode.UserRead ||| UnixFileMode.UserWrite ||| UnixFileMode.UserExecute) |> ignore
            let tmp = Path.Combine(dir, ".tmp-" + newUlid now)
            let o = JsonObject()
            let arr = JsonArray()
            let k = JsonObject()
            setS k "keyId" (newUlid now)
            setS k "createdAt" (iso now)
            setS k "key" (Convert.ToBase64String(RandomNumberGenerator.GetBytes 32))
            arr.Add k
            o["keys"] <- arr
            let opts = FileStreamOptions(Mode = FileMode.CreateNew, Access = FileAccess.Write, UnixCreateMode = (UnixFileMode.UserRead ||| UnixFileMode.UserWrite))
            (use fs = new FileStream(tmp, opts)
             let bytes = Encoding.UTF8.GetBytes(o.ToJsonString())
             fs.Write(bytes, 0, bytes.Length)
             fs.Flush true)
            try Posix.linkIfAbsent tmp path |> ignore
            finally (try File.Delete tmp with _ -> ())
            Posix.fsyncDir dir
        load ()
    member _.Current : (string * byte[]) option = match List.tryLast keys with Some k -> Some k | None -> None
    member _.Find(keyId: string) : byte[] option = keys |> List.tryFind (fun (id, _) -> id = keyId) |> Option.map snd

// ---------------------------------------------------------------------------------------------------------------
// Segments as read from disk
// ---------------------------------------------------------------------------------------------------------------

type private Corruption =
    | Clean
    /// Bad lines only after the last fsync-class row (a power cut in the middle of writing).
    | TailDamage
    /// Bad lines before a valid fsync-class row: medium damage, nothing about its keys can be trusted.
    | MidDamage

type private SegState(name: string, path: string) =
    member _.Name = name
    member _.Path = path
    member val Offset = 0L with get, set
    /// Rows that count (copied rows only after their `Adopted` row was seen).
    member val Rows = ResizeArray<JsonObject>()
    member val Pending = Dictionary<string, ResizeArray<JsonObject>>()
    member val AdoptedFrom = HashSet<string>()
    member val Header : JsonObject = null with get, set
    member val LineNo = 0 with get, set
    member val BadLines = ResizeArray<int>()
    member val FsyncLines = ResizeArray<int>()
    member s.Corruption : Corruption =
        let bads = s.BadLines |> Seq.filter (fun n -> n < s.LineNo) |> Seq.toList
        match bads with
        | [] -> Clean
        | first :: _ ->
            let after = s.FsyncLines |> Seq.filter (fun n -> n > first) |> Seq.toList
            match after with
            | [] -> TailDamage
            | [ only ] when only = s.LineNo -> TailDamage
            | _ -> MidDamage
    /// Apply one valid row, in file order.
    member s.Add(r: JsonObject) =
        s.LineNo <- s.LineNo + 1
        let t = rowType r
        if fsyncClass.Contains t then s.FsyncLines.Add s.LineNo
        match t with
        | "Segment" -> s.Header <- r
        | "Adopted" ->
            let from = getS r "from"
            s.AdoptedFrom.Add from |> ignore
            match s.Pending.TryGetValue from with
            | true, rows -> s.Rows.AddRange rows; s.Pending.Remove from |> ignore
            | _ -> ()
        | _ ->
            match getS r "adoptedFrom" with
            | null -> s.Rows.Add r
            | from ->
                if s.AdoptedFrom.Contains from then s.Rows.Add r
                else
                    if not (s.Pending.ContainsKey from) then s.Pending[from] <- ResizeArray()
                    s.Pending[from].Add r
    member s.AddBad() =
        s.LineNo <- s.LineNo + 1
        s.BadLines.Add s.LineNo
    /// Read what was appended since the last time. An unterminated last chunk is not consumed (it may still be written).
    member s.ReadMore() =
        let bytes = Posix.readFrom path s.Offset
        let mutable start = 0
        for i in 0 .. bytes.Length - 1 do
            if bytes[i] = 10uy then
                let line = Array.sub bytes start (i - start)
                match (if line.Length = 0 then None else decodeLine line line.Length) with
                | Some r -> s.Add r
                | None -> s.AddBad()
                start <- i + 1
        s.Offset <- s.Offset + int64 start

/// What the effective rows of all segments say about one key.
type private KeyView =
    { Row: JsonObject
      Seg: string
      /// Segments (that count) with any row for this key.
      Segs: HashSet<string> }

/// What a call carries from Claimed to its last row: the facts written into every state row of the attempt.
type private Ctx =
    { Key: string
      Tool: string
      CallId: string
      Fp: string
      KeyId: string
      Attempt: int64
      StartedAt: string
      Reopened: bool
      Impl: JsonObject
      PreVersion: int
      RetentionDays: float
      Spawns: bool
      DurableEffect: bool
      mutable Rev: int64
      mutable Pre: JsonObject
      mutable Cause: string
      mutable Code: string
      mutable RunSucceeded: bool
      mutable Released: JsonNode
      mutable ExecutorsUnproven: bool }

/// Retention floor: the smallest `retentionDays` that was in force at any time in the last W days, where W is the
/// largest retentionDays ever logged. `log` is (retentionDays, since) in file order.
let retentionFloor (now: DateTimeOffset) (log: (float * DateTimeOffset) list) : float option =
    match log with
    | [] -> None
    | _ ->
        let w = log |> List.map fst |> List.max
        let windowStart = now - TimeSpan.FromDays w
        let arr = List.toArray log
        [ for i in 0 .. arr.Length - 1 do
            let (days, since) = arr[i]
            let until = if i + 1 < arr.Length then snd arr[i + 1] else now
            if until >= windowStart then yield days ]
        |> function [] -> None | xs -> Some(List.min xs)

let private bootId () =
    try (File.ReadAllText "/proc/sys/kernel/random/boot_id").Trim() with _ -> ""

type private OwnSeg =
    { Name: string
      Path: string
      Fd: int
      ExecFd: int
      ExecName: string
      mutable Size: int64 }

// ---------------------------------------------------------------------------------------------------------------
// The journal
// ---------------------------------------------------------------------------------------------------------------

/// The complete lines of the retention log as (since, retentionDays). A last line without its newline (a power cut
/// during the append) is ignored, like a torn tail of a segment; so is a last line that does not parse.
let readLogLines (path: string) : (DateTimeOffset * float) list =
    let text = File.ReadAllText path
    let parts = text.Split('\n')
    // The last part is either empty (the file ends with a newline) or a torn line: never consumed.
    let complete = parts.[.. parts.Length - 2]
    [ for l in complete do
        // A torn line that a later append closed with a newline is skipped as well.
        match (try (let o = (JsonNode.Parse(l: string)).AsObject() in Some(parseTime (getS o "since"), o["retentionDays"].GetValue<float>())) with _ -> None) with
        | Some x -> yield x
        | None -> () ]

type Journal private (opts: Options, journalId: string, keys: KeyStore, dirLockFd: int) =
    let dir = opts.Dir
    let io = opts.Io
    let now () = opts.Clock()
    let dirMutex = obj ()
    let wMutex = obj ()
    let ixMutex = obj ()
    let segs = Dictionary<string, SegState>()
    let inflight = Dictionary<string, Ctx>()
    /// Our own segment(s): the current one and, after a failed fsync, segments we keep locked until nothing is in flight.
    let ownNames = HashSet<string>()
    let retired = ResizeArray<OwnSeg>()
    let mutable own : OwnSeg = Unchecked.defaultof<OwnSeg>
    let mutable view = Dictionary<string, KeyView>()
    let mutable annotations = Dictionary<string, JsonObject>()
    let mutable corruptKeys = HashSet<string>()
    let mutable dirty = true
    /// Finished records that could not be written yet (retried on the next call).
    let unwritten = Dictionary<string, JsonObject>()
    /// Set when a write or fsync to the current segment failed: nothing more is written there until a rotation works.
    let mutable poisoned = false
    /// Calls that were closed in memory while no segment could take the `Abandoned` row; written when a new segment exists.
    let toAbandon = Dictionary<string, Ctx * string>()
    let mutable disposed = false
    /// startedAt / preSummary of the row an OutcomeUnknown answer is about, taken by `ErrorFacts` once.
    let errorFacts = Dictionary<string, JsonObject>()

    let keyOf (tool: string) (callId: string) = tool + "\000" + callId

    // ---- rows -------------------------------------------------------------------------------------------------

    let newRow (t: string) (rev: int64) (tool: string) (callId: string) : JsonObject =
        let r = JsonObject()
        setI r "v" 1L
        setS r "t" t
        if rev >= 0L then setI r "rev" rev
        setS r "tool" tool
        setS r "callId" callId
        setS r "at" (iso (now ()))
        r

    /// Fill a state row from the call context (the carried-over items).
    let stateRow (t: string) (c: Ctx) : JsonObject =
        c.Rev <- c.Rev + 1L
        let r = newRow t c.Rev c.Tool c.CallId
        setS r "fp" c.Fp
        setS r "keyId" c.KeyId
        setI r "attempt" c.Attempt
        setS r "startedAt" c.StartedAt
        r["impl"] <- c.Impl.DeepClone()
        setI r "preVersion" (int64 c.PreVersion)
        r["retentionDays"] <- JsonValue.Create c.RetentionDays
        setB r "reopened" c.Reopened
        r

    let withSpawns (r: JsonObject) (c: Ctx) = setB r "spawns" c.Spawns

    let withUnknownFacts (r: JsonObject) (c: Ctx) =
        setJ r "pre" c.Pre
        setS r "cause" c.Cause
        setS r "code" c.Code
        setB r "runSucceeded" c.RunSucceeded
        setJ r "released" c.Released
        if c.ExecutorsUnproven then setB r "executorsUnproven" true

    // ---- own segment ------------------------------------------------------------------------------------------

    let segName (u: string) = "seg-" + u + ".jsonl"

    let removeStaleTmp () =
        let mutable removed = false
        for f in Directory.GetFiles(dir, "tmp-*") do
            let fd = Posix.sys_open (f, Posix.O_RDONLY ||| Posix.O_CLOEXEC, 0)
            if fd >= 0 then
                try
                    if Posix.tryLock fd false then (try File.Delete f; removed <- true with _ -> ())
                finally Posix.closeFd fd
        if removed then (try Posix.fsyncDir dir with _ -> ())

    /// Create a segment: temporary name, lock, Segment row, fsync, rename, fsync of the directory. Nothing is written
    /// before all of that is durable.
    /// With `defer`, the file stays under its temporary name and is not renamed: `publishSegment` does that later.
    let createSegmentWith (defer: bool) (execName: string) : OwnSeg =
        let u = newUlid (now ())
        let name = segName u
        let finalPath = Path.Combine(dir, name)
        let tmpPath = Path.Combine(dir, "tmp-" + u + ".jsonl")
        let execName = if isNull execName then "seg-" + u + ".exec" else execName
        let execPath = Path.Combine(dir, execName)
        // The executor lock: held shared while we live. TODO(spawning tools): a tool that starts child processes must hand
        // them a duplicate of this descriptor without close-on-exec, so the lock outlives the server for as long as a
        // child lives (that is the proof "no executor is left" an adoption needs). Until a tool declares `spawns true`
        // the descriptor is close-on-exec: no unrelated child (a test host, a shell) may hold the lock by accident.
        let execFd = Posix.openFd execPath (Posix.O_RDWR ||| Posix.O_CREAT) 0o600
        if not (Posix.tryLock execFd true) then (Posix.closeFd execFd; raise (JournalError "cannot take the executor lock of a new segment"))
        let fd = Posix.openFd tmpPath (Posix.O_WRONLY ||| Posix.O_APPEND ||| Posix.O_CREAT ||| Posix.O_EXCL) 0o600
        try
            if not (Posix.tryLock fd false) then raise (JournalError "cannot lock a new segment")
            let h = JsonObject()
            setI h "v" 1L
            setS h "t" "Segment"
            setS h "at" (iso (now ()))
            setI h "schema" 1L
            setS h "server" opts.Server
            h["impl"] <- JsonObject([ KeyValuePair("runtime", jstr opts.Runtime :> JsonNode); KeyValuePair("version", jstr opts.Version :> JsonNode); KeyValuePair("level", jstr opts.Level :> JsonNode) ])
            setS h "journalId" journalId
            // Diagnostics only: never a proof of life or death.
            setI h "pid" (int64 Environment.ProcessId)
            setS h "host" Environment.MachineName
            setS h "bootId" (bootId ())
            setS h "execLock" execName
            // TODO(windows): jobName, jobSession and the Job Object that binds spawned children.
            let data = encodeRow h
            io.Write(fd, data, "Segment")
            io.Sync(fd, "Segment")
            if not defer then
                if Posix.sys_rename (tmpPath, finalPath) <> 0 then raise (IOException(sprintf "rename failed (errno %d)" (Posix.errno ())))
                Posix.fsyncDir dir
            let st = SegState(name, finalPath)
            st.Add h
            st.Offset <- int64 data.Length
            segs[name] <- st
            ownNames.Add name |> ignore
            { Name = name; Path = finalPath; Fd = fd; ExecFd = execFd; ExecName = execName; Size = int64 data.Length }
        with _ ->
            Posix.closeFd fd
            Posix.closeFd execFd
            (try File.Delete tmpPath with _ -> ())
            reraise ()

    let createSegment (execName: string) : OwnSeg = createSegmentWith false execName

    let tmpPathOf (s: OwnSeg) = Path.Combine(dir, "tmp-" + s.Name.Substring("seg-".Length))

    /// Append to the current segment (writer mutex held). The row is part of the in-memory state afterwards.
    let appendOwn (r: JsonObject) (durable: bool) =
        let t = rowType r
        let data = encodeRow r
        if poisoned then raise (IOException "the journal segment failed earlier and has not been replaced; nothing more is written to it")
        try
            io.Write(own.Fd, data, t)
            if durable then io.Sync(own.Fd, t)
        with _ ->
            poisoned <- true
            reraise ()
        own.Size <- own.Size + int64 data.Length
        lock ixMutex (fun () ->
            let st = segs[own.Name]
            st.Add r
            st.Offset <- st.Offset + int64 data.Length
            dirty <- true)

    // ---- reading everything -----------------------------------------------------------------------------------

    /// Dir lock held. Read what other processes appended, forget segments that vanished, rebuild the key view.
    let refresh () =
        lock ixMutex (fun () ->
            let present = HashSet<string>(Directory.GetFiles(dir, "seg-*.jsonl") |> Array.map Path.GetFileName)
            for gone in [ for n in segs.Keys do if not (present.Contains n) && not (ownNames.Contains n) then yield n ] do
                segs.Remove gone |> ignore
                dirty <- true
            for n in present do
                if not (ownNames.Contains n) then
                    if not (segs.ContainsKey n) then segs[n] <- SegState(n, Path.Combine(dir, n))
                    let st = segs[n]
                    let before = st.Offset
                    st.ReadMore()
                    if st.Offset <> before then dirty <- true
            if dirty then
                let adopted = HashSet<string>()
                for s in segs.Values do adopted.UnionWith s.AdoptedFrom
                let v = Dictionary<string, KeyView>()
                let ann = Dictionary<string, JsonObject>()
                let corrupt = HashSet<string>()
                for s in segs.Values |> Seq.sortBy (fun s -> s.Name) do
                    if not (adopted.Contains s.Name) then
                        for r in s.Rows do
                            let t = rowType r
                            let key = keyOf (getS r "tool") (getS r "callId")
                            if s.Corruption = MidDamage then corrupt.Add key |> ignore
                            if stateTypes.Contains t then
                                match v.TryGetValue key with
                                | true, cur ->
                                    cur.Segs.Add s.Name |> ignore
                                    if rowRev r > rowRev cur.Row then v[key] <- { cur with Row = r; Seg = s.Name }
                                | _ -> v[key] <- { Row = r; Seg = s.Name; Segs = HashSet [ s.Name ] }
                            elif t = "Pending" then
                                match ann.TryGetValue key with
                                | true, a when getI a "pseq" >= getI r "pseq" -> ()
                                | _ -> ann[key] <- r
                view <- v
                annotations <- ann
                corruptKeys <- corrupt
                dirty <- false)

    let lookup (key: string) : KeyView option = lock ixMutex (fun () -> match view.TryGetValue key with | true, x -> Some x | _ -> None)

    // ---- the directory lock -----------------------------------------------------------------------------------

    /// Process-local mutex first, then the OS lock; both are held only while a decision is made (never during an effect).
    let withDirLock (f: unit -> 'a) : 'a option =
        let deadline = DateTime.UtcNow.AddMilliseconds(float opts.LockWaitMs)
        if not (Threading.Monitor.TryEnter(dirMutex, opts.LockWaitMs)) then None
        else
            try
                let mutable got = Posix.tryLock dirLockFd false
                while not got && DateTime.UtcNow < deadline do
                    Threading.Thread.Sleep 5
                    got <- Posix.tryLock dirLockFd false
                if not got then None
                else
                    try Some(f ())
                    finally Posix.unlock dirLockFd
            finally Threading.Monitor.Exit dirMutex

    // ---- adoption ---------------------------------------------------------------------------------------------

    let execNameOf (st: SegState) = if isNull st.Header then null else getS st.Header "execLock"

    /// Copy what must survive from a dead segment into ours (dir lock held, A locked). True when A is gone afterwards.
    let adopt (a: SegState) : bool =
        let aPath = a.Path
        let aFd = Posix.sys_open (aPath, Posix.O_RDONLY ||| Posix.O_CLOEXEC, 0)
        if aFd < 0 then true // already gone
        else
            let execName = execNameOf a
            let execPath = if isNull execName then null else Path.Combine(dir, execName)
            let execFd = if isNull execPath || not (File.Exists execPath) then -1 else Posix.sys_open (execPath, Posix.O_RDWR ||| Posix.O_CLOEXEC, 0)
            try
                // Both locks must be free: the process is gone AND every child that inherited the executor lock.
                if not (Posix.tryLock aFd false) then false
                elif execFd >= 0 && not (Posix.tryLock execFd false) then false
                else
                    // Read A to its end now that we hold its lock.
                    a.ReadMore()
                    lock ixMutex (fun () -> dirty <- true)
                    refresh ()
                    let name = a.Name
                    let already = lock ixMutex (fun () -> segs.Values |> Seq.exists (fun s -> s.AdoptedFrom.Contains name))
                    if already then
                        (try File.Delete aPath with _ -> ())
                        true
                    else
                        let damaged = a.Corruption = TailDamage
                        let rows = ResizeArray<JsonObject>()
                        let tag (r: JsonObject) =
                            setS r "adoptedFrom" name
                            r
                        let others (v: KeyView) = v.Segs |> Seq.exists (fun s -> s <> name)
                        let expiredFor (r: JsonObject) (v: KeyView) =
                            let e = newRow "Expired" (rowRev r + 1L) (getS r "tool") (getS r "callId")
                            for k in [ "fp"; "keyId"; "attempt"; "startedAt"; "impl"; "preVersion"; "retentionDays"; "reopened" ] do setJ e k r[k]
                            tag e
                        let keysOfA = lock ixMutex (fun () -> [ for kv in view do if kv.Value.Seg = name then yield kv.Key, kv.Value ])
                        for (key, v) in keysOfA do
                            let r = v.Row
                            let copyBumped (t: string) =
                                let c = r.DeepClone().AsObject()
                                setS c "t" t
                                setI c "rev" (rowRev r + 1L)
                                setS c "at" (iso (now ()))
                                c
                            let corruptUnknown (c: JsonObject) =
                                if damaged then setS c "reason" "SegmentCorrupt"
                                c
                            match rowType r with
                            | "Started" ->
                                let c = copyBumped "Unknown"
                                setS c "cause" "OwnerDied"
                                setB c "runSucceeded" false
                                rows.Add(tag (corruptUnknown c))
                            | "Reconciling" -> rows.Add(tag (corruptUnknown (copyBumped "Unknown")))
                            | "Unknown" when damaged -> rows.Add(tag (corruptUnknown (r.DeepClone().AsObject())))
                            | "Claimed" when getB r "reopened" -> rows.Add(tag (copyBumped "Abandoned"))
                            | "Claimed" -> if others v then rows.Add(expiredFor r v)
                            | "NotSent" ->
                                let c = copyBumped "Abandoned"
                                setB c "reopened" true
                                rows.Add(tag c)
                            | "Abandoned" when getB r "reopened" -> rows.Add(tag (r.DeepClone().AsObject()))
                            | "Abandoned" -> if others v then rows.Add(expiredFor r v)
                            | _ -> rows.Add(tag (r.DeepClone().AsObject()))
                            // A note on the surviving row comes along.
                            match lock ixMutex (fun () -> match annotations.TryGetValue key with | true, n -> Some n | _ -> None) with
                            | Some n when getI n "onRev" = rowRev r -> rows.Add(tag (n.DeepClone().AsObject()))
                            | _ -> ()
                        // `Adopted` records of A move along while their source still exists (otherwise its old rows come back).
                        let carried = [ for x in a.AdoptedFrom do if File.Exists(Path.Combine(dir, x)) then yield x ]
                        lock wMutex (fun () ->
                            for r in rows do appendOwn r false
                            for x in carried do
                                let ad = newRow "Adopted" -1L null null
                                setS ad "from" x
                                setI ad "count" 0L
                                appendOwn ad true
                            let ad = newRow "Adopted" -1L null null
                            setS ad "from" name
                            setI ad "count" (int64 rows.Count)
                            appendOwn ad true) // the commit point
                        (try File.Delete aPath with _ -> ())
                        // The executor lock file goes when no segment names it any more.
                        if not (isNull execPath) then
                            let stillNamed = lock ixMutex (fun () -> segs.Values |> Seq.exists (fun s -> s.Name <> name && execNameOf s = execName))
                            if not stillNamed then (try File.Delete execPath with _ -> ())
                        Posix.fsyncDir dir
                        lock ixMutex (fun () -> segs.Remove name |> ignore; dirty <- true)
                        true
            finally
                Posix.closeFd execFd
                Posix.closeFd aFd

    /// Adopt every dead segment that is not medium-damaged. Dir lock held.
    let adoptAllDead () =
        refresh ()
        let names = lock ixMutex (fun () -> [ for s in segs.Values do if not (ownNames.Contains s.Name) && s.Corruption <> MidDamage then yield s.Name ])
        for n in names do
            match lock ixMutex (fun () -> match segs.TryGetValue n with | true, s -> Some s | _ -> None) with
            | Some s -> adopt s |> ignore
            | None -> ()
        refresh ()

    // ---- compaction ---------------------------------------------------------------------------------------------

    /// Dir lock held. Rewrite our segment into a new one, keeping only what still matters.
    let compactLocked () =
        // The writer mutex is held from the snapshot of the rows to copy until the switch: our own rows (appended under
        // the writer mutex alone) must not slip in between and be lost with the old segment.
        lock wMutex (fun () ->
            if retired.Count = 0 && not poisoned then
                refresh ()
                let old = own
                let oldSt = segs[old.Name]
                let nowT = now ()
                let expired (r: JsonObject) =
                    let days = match r["retentionDays"] with null -> opts.RetentionDays | n -> n.GetValue<float>()
                    let at = let a = getS r "at" in if isNull a then nowT else min nowT (parseTime a)
                    at + TimeSpan.FromDays days <= nowT
                let keep = ResizeArray<JsonObject>()
                let viewSnap, annSnap = lock ixMutex (fun () -> Seq.toArray view, Dictionary<string, JsonObject>(annotations))
                for kv in viewSnap do
                    let v = kv.Value
                    if v.Seg = old.Name then
                        let r = v.Row
                        let t = rowType r
                        let others = v.Segs |> Seq.exists (fun s -> s <> old.Name)
                        let terminal = t = "Finished" || t = "Resolved" || t = "Abandoned"
                        if terminal && expired r then
                            if others then
                                let e = newRow "Expired" (rowRev r + 1L) (getS r "tool") (getS r "callId")
                                for k in [ "fp"; "keyId"; "attempt"; "startedAt"; "impl"; "preVersion"; "retentionDays"; "reopened" ] do setJ e k r[k]
                                keep.Add e
                        elif t = "Expired" && expired r && not others then ()
                        else
                            keep.Add(r.DeepClone().AsObject())
                            match annSnap.TryGetValue kv.Key with
                            | true, n when getI n "onRev" = rowRev r -> keep.Add(n.DeepClone().AsObject())
                            | _ -> ()
                let carried = [ for x in oldSt.AdoptedFrom do if File.Exists(Path.Combine(dir, x)) then yield x ]
                let fresh = createSegmentWith true old.ExecName
                let freshTmp = tmpPathOf fresh
                let rollback (unknownDir: bool) =
                    // Not committed: the old segment stays the truth. A new segment that is still visible under its final
                    // name is first moved back to the temporary name; only if all of that is durable is the old one healthy.
                    own <- old
                    poisoned <- unknownDir
                    ownNames.Remove fresh.Name |> ignore
                    lock ixMutex (fun () -> segs.Remove fresh.Name |> ignore)
                    Posix.closeFd fresh.Fd
                    Posix.closeFd fresh.ExecFd
                    (try File.Delete freshTmp with _ -> ())
                    (try Posix.fsyncDir dir with _ -> poisoned <- true)
                let mutable published = false
                try
                    own <- fresh
                    for r in keep do
                        setS r "adoptedFrom" old.Name
                        appendOwn r false
                    for x in carried do
                        let ad = newRow "Adopted" -1L null null
                        setS ad "from" x
                        setI ad "count" 0L
                        appendOwn ad true
                    let ad = newRow "Adopted" -1L null null
                    setS ad "from" old.Name
                    setI ad "count" (int64 keep.Count)
                    appendOwn ad true // all rows durable, still under the temporary name (invisible to readers)
                    // The commit point: the atomic rename, then the directory.
                    if Posix.sys_rename (freshTmp, fresh.Path) <> 0 then raise (IOException(sprintf "rename failed (errno %d)" (Posix.errno ())))
                    published <- true
                    Posix.fsyncDir dir
                with _ ->
                    if published then
                        // Whether the directory entry is durable is unknown: take the name away again, durably, or else
                        // never write to the old segment again (a surviving new one would hide its later rows).
                        let undone = (try (if Posix.sys_rename (fresh.Path, freshTmp) <> 0 then failwith "rename back") ; true with _ -> false)
                        rollback (not undone)
                    else rollback false
                    reraise ()
                (try File.Delete old.Path with _ -> ())
                Posix.fsyncDir dir
                ownNames.Remove old.Name |> ignore
                lock ixMutex (fun () -> segs.Remove old.Name |> ignore; dirty <- true)
                Posix.closeFd old.Fd
                Posix.closeFd old.ExecFd // the new segment holds the same executor lock file
                )

    let maybeCompact () =
        if own.Size > opts.CompactBytes && retired.Count = 0 then
            withDirLock compactLocked |> ignore

    // ---- failure of the segment: rotate -----------------------------------------------------------------------

    /// After a failed fsync nothing more is written to the segment (the state of its pages is unknown). A new segment is
    /// created; the old one stays locked (it may hold keys that are still in flight) until nothing in flight is left.
    let rotateAfterFailure () =
        let old = own
        let fresh = createSegment null
        retired.Add old
        own <- fresh
        poisoned <- false

    let releaseRetiredIfIdle () =
        lock ixMutex (fun () ->
            if retired.Count > 0 && inflight.Count = 0 then
                for r in retired do
                    Posix.closeFd r.Fd
                    Posix.closeFd r.ExecFd
                retired.Clear())

    // ---- the state machine ------------------------------------------------------------------------------------

    let currentImpl () =
        JsonObject([ KeyValuePair("runtime", jstr opts.Runtime :> JsonNode); KeyValuePair("version", jstr opts.Version :> JsonNode); KeyValuePair("level", jstr opts.Level :> JsonNode) ])

    let hmac (key: byte[]) (text: string) = Convert.ToHexString(HMACSHA256.HashData(key, Encoding.UTF8.GetBytes text))

    let ctxFromRow (r: JsonObject) (key: string) : Ctx =
        { Key = key
          Tool = getS r "tool"
          CallId = getS r "callId"
          Fp = getS r "fp"
          KeyId = getS r "keyId"
          Attempt = getI r "attempt"
          StartedAt = getS r "startedAt"
          Reopened = getB r "reopened"
          Impl = (match r["impl"] with :? JsonObject as o -> o.DeepClone().AsObject() | _ -> currentImpl ())
          PreVersion = int (getI r "preVersion")
          RetentionDays = (match r["retentionDays"] with null -> opts.RetentionDays | n -> n.GetValue<float>())
          Spawns = getB r "spawns"
          DurableEffect = true
          Rev = rowRev r
          Pre = (match r["pre"] with :? JsonObject as o -> o.DeepClone().AsObject() | _ -> null)
          Cause = getS r "cause"
          Code = getS r "code"
          RunSucceeded = getB r "runSucceeded"
          Released = (match r["released"] with null -> null | n -> n.DeepClone())
          ExecutorsUnproven = getB r "executorsUnproven" }

    /// A new attempt: Claimed (the key is ours, still in flight). Dir lock held.
    let claim (meta: CallMeta) (callId: string) (fp: string) (keyId: string) (prev: JsonObject) (attempt: int64) (reopened: bool) : unit =
        let key = keyOf meta.Tool callId
        let rev = if isNull prev then 0L else rowRev prev
        let c =
            { Key = key; Tool = meta.Tool; CallId = callId; Fp = fp; KeyId = keyId; Attempt = attempt
              StartedAt = iso (now ()); Reopened = reopened; Impl = currentImpl (); PreVersion = meta.PreVersion
              RetentionDays = opts.RetentionDays; Spawns = meta.Spawns; DurableEffect = meta.DurableEffect
              Rev = rev; Pre = null; Cause = null; Code = null; RunSucceeded = false; Released = null; ExecutorsUnproven = false }
        let row = stateRow "Claimed" c
        lock wMutex (fun () -> appendOwn row false)
        lock ixMutex (fun () -> inflight[key] <- c)

    let writePending (key: string) (r: JsonObject) (fp: string) (keyId: string) =
        let seq = match lock ixMutex (fun () -> match annotations.TryGetValue key with | true, n -> getI n "pseq" | _ -> 0L) with n -> n + 1L
        let p = newRow "Pending" -1L (getS r "tool") (getS r "callId")
        setI p "onRev" (rowRev r)
        setI p "pseq" seq
        setS p "fp" fp
        setS p "keyId" keyId
        // TODO: runId / programSha256 / inputsHmac from the caller's `_meta["truestep/run"]` once the runner sends it.
        lock wMutex (fun () -> appendOwn p true)

    let unknownText (r: JsonObject) =
        match getS r "cause" with
        | "OwnerDied" -> "the server stopped while the call was running"
        | _ -> (match getS r "code" with null -> getS r "cause" | c -> c)

    /// The decision for a call, with the dir lock held.
    let decide (meta: CallMeta) (callId: string) (canonical: string) (canReconcile: bool) : BeginResult =
        let key = keyOf meta.Tool callId
        refresh ()
        if corruptKeys.Contains key then
            OutcomeUnknownNow("a segment holding rows of this call is damaged", "SegmentCorrupt", "SegmentCorrupt", null)
        else
        // A row of a dead owner is taken over first; a live one means InFlight.
        let mutable cur = lookup key
        let mutable busy = false
        match cur with
        | Some v when inFlightTypes.Contains(rowType v.Row) ->
            if ownNames.Contains v.Seg then busy <- true
            else
                match lock ixMutex (fun () -> match segs.TryGetValue v.Seg with | true, s -> Some s | _ -> None) with
                | Some s ->
                    if adopt s then (refresh (); cur <- lookup key) else busy <- true
                | None -> ()
        | _ -> ()
        if busy then Busy
        else
        let cur = cur
        let nowKey = keys.Current
        match nowKey with
        | None -> JournalFailed "no usable fingerprint key (the key file is missing or has wrong permissions)"
        | Some(curKeyId, curKey) ->
        let fpNow = hmac curKey canonical
        let fresh (prev: JsonObject) =
            let attempt = if isNull prev then 0L else getI prev "attempt" + 1L
            claim meta callId fpNow curKeyId prev attempt false
            Proceed
        let reopenAttempt (prev: JsonObject) =
            claim meta callId fpNow curKeyId prev (getI prev "attempt" + 1L) true
            Proceed
        match cur with
        | None -> fresh null
        | Some v ->
            let r = v.Row
            let t = rowType r
            match t with
            | "Expired" -> fresh r
            | "Abandoned" ->
                if not (getB r "reopened") then fresh r
                elif opts.Level = "L0" then
                    OutcomeUnknownNow("the call was closed by a person as not applied; start a new run to do it again", "ResolvedNotApplied", "ResolvedNotApplied", null)
                else
                    claim meta callId fpNow curKeyId r (getI r "attempt" + 1L) true
                    Proceed
            | "Finished" | "Unknown" | "Resolved" ->
                match keys.Find(getS r "keyId") with
                | None ->
                    // The key of this row is lost: the arguments cannot be compared. Note it, answer OutcomeUnknown.
                    writePending key r fpNow curKeyId
                    OutcomeUnknownNow("the key that fingerprinted this call is not available", "KeyUnavailable", "KeyUnavailable", JsonObject([ KeyValuePair("recorded", jstr t :> JsonNode) ]))
                | Some kb ->
                    if hmac kb canonical <> getS r "fp" then Reused
                    else
                        match t with
                        | "Finished" ->
                            let result = (r["result"] :?> JsonObject).DeepClone().AsObject()
                            if int (getI r "preVersion") <> meta.PreVersion && not (meta.CheckOutput result) then
                                OutcomeUnknownNow("the recorded result was written by another version of the tool and no longer fits its output", "ImplMismatch", "ImplMismatch", null)
                            elif not (match r["durableEffect"] with null -> meta.DurableEffect | n -> n.GetValue<bool>()) && getS r "bootId" <> bootId () then
                                result["verification"] <-
                                    JsonObject([ KeyValuePair("status", jstr "Unverifiable" :> JsonNode)
                                                 KeyValuePair("reasonCode", jstr "EffectNotDurable" :> JsonNode)
                                                 KeyValuePair("reason", jstr "the effect was not durable and the machine restarted since" :> JsonNode) ])
                                Cached result
                            else Cached result
                        | "Unknown" ->
                            let why = unknownText r
                            let sticky = getS r "reason"
                            if not canReconcile || sticky = "SegmentCorrupt" then
                                OutcomeUnknownNow(why, getS r "cause", (if sticky = "SegmentCorrupt" then "SegmentCorrupt" else "NotReconcilable"), null)
                            else
                                let implOf = r["impl"] :?> JsonObject
                                let mismatch =
                                    isNull implOf || getS implOf "runtime" <> opts.Runtime || getS implOf "level" <> opts.Level
                                    || int (getI r "preVersion") <> meta.PreVersion
                                if mismatch then
                                    if sticky <> "ImplMismatch" then
                                        let c = ctxFromRow r key
                                        let row = stateRow "Unknown" c
                                        withSpawns row c
                                        withUnknownFacts row c
                                        setS row "reason" "ImplMismatch"
                                        lock wMutex (fun () -> appendOwn row true)
                                    OutcomeUnknownNow(why, getS r "cause", "ImplMismatch", null)
                                else
                                    // Reconcile: Reconciling (the key is ours while we look).
                                    let c = ctxFromRow r key
                                    let c = { c with DurableEffect = meta.DurableEffect }
                                    let row = stateRow "Reconciling" c
                                    withSpawns row c
                                    withUnknownFacts row c
                                    lock wMutex (fun () -> appendOwn row false)
                                    lock ixMutex (fun () -> inflight[key] <- c)
                                    let canNotSend = isNull c.Released && not c.ExecutorsUnproven
                                    Reconcile((if isNull c.Pre then JsonObject() else c.Pre.DeepClone().AsObject()), why, c.Cause, c.RunSucceeded, canNotSend)
                        | _ -> // Resolved
                            if getS r "decision" = "NotApplied" then
                                if opts.Level = "L0" then
                                    OutcomeUnknownNow("a person closed this call as not applied; start a new run to do it again", "ResolvedNotApplied", "ResolvedNotApplied", null)
                                else
                                    claim meta callId fpNow curKeyId r (getI r "attempt" + 1L) true
                                    Proceed
                            else
                                // Applied by a person: the result is rebuilt from the recorded Pre (pure), or recorded with the decision.
                                let recorded = match r["result"] with :? JsonObject as o -> Some(o.DeepClone().AsObject()) | _ -> None
                                let pre = match r["pre"] with :? JsonObject as o -> o.DeepClone().AsObject() | _ -> null
                                let build =
                                    if getS r "origin" = "Finished" then Ok recorded
                                    else
                                        match meta.Rebuild with
                                        | Some rb when not (isNull pre) -> (try Ok(Some(rb pre)) with ex -> Error ex)
                                        | _ -> Ok recorded
                                match build with
                                | Error ex ->
                                    OutcomeUnknownNow(sprintf "rebuilding the result failed: %s" ex.Message, "RebuildFailed", "RebuildFailed", null)
                                | Ok None -> AppliedNoResult
                                | Ok(Some result) ->
                                    result["verification"] <-
                                        JsonObject([ KeyValuePair("status", jstr "Unverifiable" :> JsonNode)
                                                     KeyValuePair("reasonCode", jstr "HumanAttested" :> JsonNode)
                                                     KeyValuePair("reason", jstr (match getS r "note" with null -> "attested by a person" | n -> n) :> JsonNode) ])
                                    let c = ctxFromRow r key
                                    let row = stateRow "Finished" c
                                    row["result"] <- result.DeepClone()
                                    setS row "bootId" (bootId ())
                                    setB row "durableEffect" meta.DurableEffect
                                    lock wMutex (fun () -> appendOwn row true)
                                    Cached result
            | _ -> Busy // an in-flight row that is ours

    // ---- startup ---------------------------------------------------------------------------------------------

    member _.JournalId = journalId

    /// What `initialize` reports (`_meta["truestep/journal"]`).
    member this.FactsJson : JsonObject =
        let log =
            try readLogLines (Path.Combine(dir, "retention-log")) |> List.map (fun (since, d) -> d, since) with _ -> []
        let floor = retentionFloor (now ()) log |> Option.defaultValue opts.RetentionDays
        let o = JsonObject()
        setS o "journalId" journalId
        o["retentionDays"] <- JsonValue.Create opts.RetentionDays
        o["retentionFloorDays"] <- JsonValue.Create floor
        setS o "level" opts.Level
        o["impl"] <- currentImpl ()
        setS o "now" (iso (now ()))
        o

    /// All keys of rows, for the read-only listing in tests and tools: (tool, callId, type of the last row).
    member this.Snapshot() : (string * string * string) list =
        match withDirLock (fun () -> refresh (); lock ixMutex (fun () -> [ for kv in view -> getS kv.Value.Row "tool", getS kv.Value.Row "callId", rowType kv.Value.Row ])) with
        | Some l -> l
        | None -> []

    /// The last row of a key (a copy), for tests.
    member this.LastRow(tool: string, callId: string) : JsonObject option =
        withDirLock (fun () -> refresh (); lookup (keyOf tool callId) |> Option.map (fun v -> v.Row.DeepClone().AsObject())) |> Option.bind id

    member this.SegmentNames : string list = lock ixMutex (fun () -> [ for n in segs.Keys -> n ] |> List.sort)

    member this.OwnSegment = own.Name

    member this.Compact() = withDirLock compactLocked |> ignore

    /// Unwritten Finished rows are retried (a previous write failed). Returns how many are still open.
    member private this.RetryUnwritten() =
        if lock ixMutex (fun () -> unwritten.Count) > 0 then
            for kv in lock ixMutex (fun () -> Seq.toArray unwritten) do
                try
                    lock wMutex (fun () -> (if poisoned then rotateAfterFailure ()); appendOwn kv.Value true)
                    lock ixMutex (fun () -> unwritten.Remove kv.Key |> ignore)
                    lock ixMutex (fun () -> inflight.Remove kv.Key |> ignore)
                with _ -> ()
            releaseRetiredIfIdle ()

    member this.InFlightCount = lock ixMutex (fun () -> inflight.Count)
    member this.UnwrittenCount = lock ixMutex (fun () -> unwritten.Count)

    interface ICallStore with
        member this.Facts = this.FactsJson

        member this.ErrorFacts key =
            lock ixMutex (fun () -> match errorFacts.TryGetValue key with | true, f -> errorFacts.Remove key |> ignore; f | _ -> null)

        member this.Begin(meta, callId, canonical, canReconcile) =
            this.RetryUnwritten()
            try
                // After a failed write the segment is never used again: get a new one first, or refuse the call.
                lock wMutex (fun () ->
                    if poisoned then rotateAfterFailure ()
                    for kv in Seq.toArray toAbandon do
                        let c, code = kv.Value
                        let r = stateRow "Abandoned" c
                        setS r "code" code
                        appendOwn r false
                        toAbandon.Remove kv.Key |> ignore)
                releaseRetiredIfIdle ()
                let decideAndNote () =
                    let r = decide meta callId canonical canReconcile
                    match r with
                    | OutcomeUnknownNow _ | Reconcile _ ->
                        let key = keyOf meta.Tool callId
                        match lookup key with
                        | Some v ->
                            let f = JsonObject()
                            (match v.Row["startedAt"] with null -> () | n -> f["startedAt"] <- n.DeepClone())
                            // The code of the error the effect may have followed (flow spec: evidence.code). The caller moves it into evidence.
                            (match v.Row["code"] with null -> () | n -> f["code"] <- n.DeepClone())
                            // The recorded pre-state; rows without one (Finished, a Resolved that came from a Finished) have nothing to show.
                            (match v.Row["pre"] with
                             | :? JsonObject as p ->
                                let text = p.ToJsonString()
                                f["preSummary"] <-
                                    if text.Length <= 4096 then p.DeepClone()
                                    else JsonObject([ KeyValuePair("truncated", JsonValue.Create true :> JsonNode); KeyValuePair("text", jstr (text.Substring(0, 4096)) :> JsonNode) ]) :> JsonNode
                             | _ -> ())
                            lock ixMutex (fun () ->
                                // Bounded: entries are normally taken or dropped when the call ends; this only caps a pathological pile-up.
                                if errorFacts.Count >= 1024 then errorFacts.Clear()
                                errorFacts[key] <- f)
                        | None -> ()
                    | _ -> ()
                    r
                match withDirLock decideAndNote with
                | None -> Busy
                | Some r -> r
            with
            | :? IOException as ex -> JournalFailed ex.Message
            | JournalError m -> JournalFailed m

        member this.Started(key, pre) =
            let c = lock ixMutex (fun () -> inflight[key])
            // The free space gate: later rows (Finished, Unknown) must not fail for lack of room.
            if freeBytes dir < opts.MinFreeBytes then
                let r = stateRow "Abandoned" c
                (try lock wMutex (fun () -> appendOwn r false) with _ -> ())
                lock ixMutex (fun () -> inflight.Remove key |> ignore)
                Error "not enough free space for the journal; nothing was started"
            else
                c.Pre <- pre.DeepClone().AsObject()
                let row = stateRow "Started" c
                withSpawns row c
                setJ row "pre" c.Pre
                try
                    lock wMutex (fun () -> appendOwn row true)
                    Ok()
                with ex ->
                    // The segment may be damaged: never write to it again. Close the call in a new segment.
                    try
                        lock wMutex (fun () -> rotateAfterFailure ())
                        let ab = stateRow "Abandoned" c
                        lock wMutex (fun () -> appendOwn ab false)
                    with _ -> lock wMutex (fun () -> toAbandon[key] <- (c, "JournalWriteFailed"))
                    lock ixMutex (fun () -> inflight.Remove key |> ignore)
                    releaseRetiredIfIdle ()
                    Error(sprintf "could not make the Started record durable: %s" ex.Message)

        member this.Complete(key, result) =
            let c = lock ixMutex (fun () -> inflight[key])
            let row = stateRow "Finished" c
            row["result"] <- result.DeepClone()
            setS row "bootId" (bootId ())
            setB row "durableEffect" c.DurableEffect
            match result["verification"] with
            | :? JsonObject as v when (match v["evidence"] with :? JsonObject as e -> getB e "reconciled" | _ -> false) -> setB row "reconciled" true
            | _ -> ()
            try
                lock wMutex (fun () -> appendOwn row true)
                lock ixMutex (fun () -> inflight.Remove key |> ignore; errorFacts.Remove key |> ignore)
                releaseRetiredIfIdle ()
            with ex ->
                // The result is in hand and is returned; the record is rewritten in a fresh segment, and the key stays
                // in flight (memory) until that works.
                try
                    lock wMutex (fun () -> rotateAfterFailure (); appendOwn row true)
                    lock ixMutex (fun () -> inflight.Remove key |> ignore; errorFacts.Remove key |> ignore)
                    releaseRetiredIfIdle ()
                with _ -> lock ixMutex (fun () -> unwritten[key] <- row)
            // Finished is durable (or queued in `unwritten`) by now. A failed compaction leaves the old segment authoritative
            // (compactLocked restores it), so it is not a failed Finished write and must not rotate or rewrite the row.
            try maybeCompact () with _ -> ()

        member this.Abandon(key, code) =
            match lock ixMutex (fun () -> match inflight.TryGetValue key with | true, c -> Some c | _ -> None) with
            | None -> ()
            | Some c ->
                let row = stateRow "Abandoned" c
                setS row "code" code
                (try lock wMutex (fun () -> appendOwn row false) with _ -> ())
                lock ixMutex (fun () -> inflight.Remove key |> ignore; errorFacts.Remove key |> ignore)
                releaseRetiredIfIdle ()

        member this.NotSent(key, evidence) =
            let c = lock ixMutex (fun () -> errorFacts.Remove key |> ignore; inflight[key])
            let ns = stateRow "NotSent" c
            setJ ns "evidence" evidence
            setB ns "spawns" c.Spawns
            lock wMutex (fun () -> appendOwn ns false)
            // The next attempt: Claimed, reopened. The key stays in flight the whole time.
            let c2 = { c with Attempt = c.Attempt + 1L; Reopened = true; StartedAt = iso (now ()); Impl = currentImpl (); Pre = null; Cause = null; Code = null; RunSucceeded = false; Released = null; ExecutorsUnproven = false }
            let cl = stateRow "Claimed" c2
            lock wMutex (fun () -> appendOwn cl false)
            lock ixMutex (fun () -> inflight[key] <- c2)

        member this.MarkUnknown(key, cause, code, reason, runSucceeded, evidence, executorsUnproven) =
            match lock ixMutex (fun () -> match inflight.TryGetValue key with | true, c -> Some c | _ -> None) with
            | None -> ()
            | Some c ->
                if not (isNull cause) then c.Cause <- cause
                if not (isNull code) then c.Code <- code
                c.RunSucceeded <- runSucceeded
                if executorsUnproven then c.ExecutorsUnproven <- true
                let row = stateRow "Unknown" c
                withSpawns row c
                withUnknownFacts row c
                setS row "reason" reason
                setJ row "evidence" evidence
                try
                    lock wMutex (fun () -> appendOwn row true)
                    lock ixMutex (fun () -> inflight.Remove key |> ignore)
                    releaseRetiredIfIdle ()
                with _ ->
                    try
                        lock wMutex (fun () -> rotateAfterFailure (); appendOwn row true)
                        lock ixMutex (fun () -> inflight.Remove key |> ignore)
                    with _ -> lock ixMutex (fun () -> unwritten[key] <- row)

    interface IDisposable with
        /// Closing the descriptors releases the locks: to every other process this is exactly a death.
        member this.Dispose() =
            if not disposed then
                disposed <- true
                if inflight.Count > 0 || unwritten.Count > 0 then
                    eprintfn "flow journal: closing with %d call(s) still in flight and %d record(s) not written; they will be reconciled by the next process" inflight.Count unwritten.Count
                for r in retired do (Posix.closeFd r.Fd; Posix.closeFd r.ExecFd)
                if not (isNull (box own)) then (Posix.closeFd own.Fd; Posix.closeFd own.ExecFd)
                Posix.closeFd dirLockFd

    /// Open (and create) the journal of this server for this user and start our segment.
    static member Open(opts: Options) : Journal =
        if not (OperatingSystem.IsLinux()) then
            // TODO(windows): LockFileEx locks, FlushFileBuffers, named Job Objects, DPAPI-protected keys, NTFS/ReFS check.
            raise (JournalError "the durable call journal is implemented for Linux only; on this OS it cannot start")
        if opts.RetentionDays < 1.0 && not opts.AllowShortRetention then
            raise (JournalError "the retention is under one day: the window in which a retry is recognised would be empty (--journal-allow-short-retention is for tests)")
        let dir = opts.Dir
        let existed = Directory.Exists dir
        if not existed then
            let parent = Path.GetDirectoryName(Path.GetFullPath dir)
            Directory.CreateDirectory(dir, UnixFileMode.UserRead ||| UnixFileMode.UserWrite ||| UnixFileMode.UserExecute) |> ignore
            Posix.fsyncDir dir
            if not (isNull parent) && Directory.Exists parent then Posix.fsyncDir parent
        let mode = File.GetUnixFileMode dir
        if mode &&& (UnixFileMode.GroupWrite ||| UnixFileMode.OtherWrite) <> enum 0 then
            raise (JournalError(sprintf "%s is writable by others: a Finished row could be forged" dir))
        checkFileSystem opts dir
        let keys = KeyStore(opts.KeysDir)
        keys.EnsureKey(opts.Clock())
        let lockFd = Posix.openFd (Path.Combine(dir, "journal.lock")) (Posix.O_RDWR ||| Posix.O_CREAT) 0o600
        // Initialisation happens under the directory lock so two servers starting together agree.
        let deadline = DateTime.UtcNow.AddSeconds 10.0
        while not (Posix.tryLock lockFd false) do
            if DateTime.UtcNow > deadline then (Posix.closeFd lockFd; raise (JournalError "cannot take the directory lock to start"))
            Threading.Thread.Sleep 5
        let mutable journal : Journal = Unchecked.defaultof<Journal>
        try
            let hasSegments = Directory.GetFiles(dir, "seg-*.jsonl").Length > 0
            let idPath = Path.Combine(dir, "journal-id")
            if not (File.Exists idPath) then
                if hasSegments then raise (JournalError "this directory has segments but no journal-id: it is not the journal it was; refusing to start")
                let tmp = Path.Combine(dir, "tmp-" + newUlid (opts.Clock()) + ".id")
                File.WriteAllText(tmp, newUlid (opts.Clock()) + "\n")
                (use fs = new FileStream(tmp, FileMode.Open, FileAccess.ReadWrite) in fs.Flush true)
                (try Posix.linkIfAbsent tmp idPath |> ignore finally (try File.Delete tmp with _ -> ()))
                Posix.fsyncDir dir
            let journalId = (File.ReadAllText idPath).Trim()
            let logPath = Path.Combine(dir, "retention-log")
            if not (File.Exists logPath) && hasSegments then
                raise (JournalError "this directory has segments but no retention-log: refusing to start")
            let last =
                if File.Exists logPath then
                    readLogLines logPath |> List.tryLast |> Option.map snd
                else None
            if last <> Some opts.RetentionDays then
                let existedLog = File.Exists logPath
                let torn = existedLog && (let t = File.ReadAllText logPath in t.Length > 0 && not (t.EndsWith "\n"))
                let line = (if torn then "\n" else "") + JsonObject([ KeyValuePair("retentionDays", JsonValue.Create opts.RetentionDays :> JsonNode); KeyValuePair("since", jstr (iso (opts.Clock())) :> JsonNode) ]).ToJsonString() + "\n"
                let fd = Posix.openFd logPath (Posix.O_WRONLY ||| Posix.O_APPEND ||| Posix.O_CREAT) 0o600
                try
                    Posix.writeAll fd (Encoding.UTF8.GetBytes line)
                    Posix.fsyncFd fd
                finally Posix.closeFd fd
                if not existedLog then Posix.fsyncDir dir
            if not (isNull opts.CatalogJson) then
                let tmp = Path.Combine(dir, "tmp-" + newUlid (opts.Clock()) + ".catalog")
                File.WriteAllText(tmp, opts.CatalogJson)
                File.Move(tmp, Path.Combine(dir, "catalog.json"), true)
            journal <- new Journal(opts, journalId, keys, lockFd)
            journal.Start()
        with _ ->
            Posix.unlock lockFd
            Posix.closeFd lockFd
            reraise ()
        Posix.unlock lockFd
        journal

    /// Called by `Open` with the directory lock held.
    member private this.Start() =
        removeStaleTmp ()
        own <- createSegment null
        adoptAllDead ()
        if own.Size > opts.CompactBytes then compactLocked ()
