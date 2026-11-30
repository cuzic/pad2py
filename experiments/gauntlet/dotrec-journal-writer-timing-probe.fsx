open System
open System.Diagnostics
open System.IO
open System.Reflection
open System.Security.Cryptography
open System.Text
open DotRec.Journal
let journal = typeof<Physical>.DeclaringType
let flags = BindingFlags.Static ||| BindingFlags.Public ||| BindingFlags.NonPublic
let read = journal.GetMethod("readPhysical", flags)
let write = journal.GetMethod("writePhysical", flags)
let args = fsi.CommandLineArgs |> Array.skip 1
let protectedRun = args |> Array.contains "--protected"
let verifyOnly = args |> Array.contains "--verify-only"
let sources = args |> Array.filter (fun arg -> arg <> "--protected" && arg <> "--verify-only")
for source in sources do
    use reader = File.OpenText source
    let header, rows = read.Invoke(null, [| reader |]) :?> Header * Physical array
    let header, key =
        if protectedRun then { header with KeyId = Some header.RunId }, Array.create 32 7uy
        else header, Array.empty<byte>
    let writeTo (writer: StringWriter) =
        write.Invoke(null, [| writer; header; not protectedRun; key; Set.empty<string>; rows |]) |> ignore
    let save () =
        use writer = new StringWriter()
        writeTo writer
        writer.GetStringBuilder().Length
    if verifyOnly then
        use writer = new StringWriter()
        writeTo writer
        let bytes = Encoding.UTF8.GetBytes(writer.ToString())
        printfn "%s bytes=%d sha256=%s" (Path.GetFileName source) bytes.Length (Convert.ToHexString(SHA256.HashData bytes))
    else
        for _ in 1..50 do save () |> ignore
        let samples =
            Array.init 501 (fun _ ->
                let allocated = GC.GetAllocatedBytesForCurrentThread()
                let started = Stopwatch.GetTimestamp()
                save () |> ignore
                (Stopwatch.GetElapsedTime(started).TotalMilliseconds,
                 GC.GetAllocatedBytesForCurrentThread() - allocated))
        let elapsed = samples |> Array.map fst |> Array.sort
        let allocations = samples |> Array.map snd |> Array.sort
        printfn "%s events=%d median_ms=%.3f p95_ms=%.3f median_allocated_bytes=%d"
            (Path.GetFileName source) rows.Length elapsed.[250] elapsed.[475] allocations.[250]
