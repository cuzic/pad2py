// Repack a value journal with the experimental native writer and check its logical records.
open System.IO
open System.Reflection
open DotRec.Journal

let journal = typeof<Physical>.DeclaringType
let flags = BindingFlags.Static ||| BindingFlags.Public ||| BindingFlags.NonPublic
let read = journal.GetMethod("readPhysical", flags)
let write = journal.GetMethod("writePhysical", flags)

let repack source destination =
    use reader = File.OpenText source
    let header, events = read.Invoke(null, [| reader |]) :?> Header * Physical array
    if header.KeyId.IsSome then failwith "This probe repacks only value journals"

    do
        use stream = new FileStream(destination, FileMode.CreateNew, FileAccess.Write)
        use writer = new StreamWriter(stream)
        write.Invoke(null, [| writer; header; true; Array.empty<byte>; Set.empty<string>; events |]) |> ignore

    use packed = File.OpenText destination
    let recoveredHeader, recovered = read.Invoke(null, [| packed |]) :?> Header * Physical array
    if recoveredHeader <> header || recovered <> events then failwith "Repacked journal did not round-trip"
    printfn "PASS events=%d original=%d packed=%d" events.Length (FileInfo(source).Length) (FileInfo(destination).Length)

match fsi.CommandLineArgs |> Array.skip 1 with
| [| source; destination |] -> repack source destination
| _ -> failwith "Specify the source journal and a new destination path"
