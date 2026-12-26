/// Test-only server host for the crash tests: the real fs actions and the real journal, plus ONE fault chosen on the
/// command line (`--fault <point>`) that kills the process with SIGKILL at that point:
///   before-started-write   the Started row is about to be written (only Claimed is on disk)
///   before-started-sync    Started is written but not yet fsync'd
///   after-effect           `run` returned (the effect happened); Finished is not written
///   after-finished-sync    Finished is durable; the reply has not been sent
///   before-adopted-write   the `Adopted` row (the commit point of an adoption or a compaction) is about to be written
///   after-adopted-sync     `Adopted` is durable; the old segment has not been deleted yet
/// `--compact-bytes <n>` lowers the compaction threshold so a compaction happens during a call.
module Truestep.Flow.CrashHost.Program

open Truestep.Flow.Actions

let private die () = System.Diagnostics.Process.GetCurrentProcess().Kill()

type private KillingIo(inner: Journal.IJournalIo, point: string) =
    interface Journal.IJournalIo with
        member _.Write(fd, data, rowType) =
            if point = "before-started-write" && rowType = "Started" then die ()
            if point = "before-adopted-write" && rowType = "Adopted" then die ()
            inner.Write(fd, data, rowType)
        member _.Sync(fd, rowType) =
            if point = "before-started-sync" && rowType = "Started" then die ()
            inner.Sync(fd, rowType)
            if point = "after-adopted-sync" && rowType = "Adopted" then die ()
            if point = "after-finished-sync" && rowType = "Finished" then die ()

[<EntryPoint>]
let main argv =
    let rec split (acc: string list) (point: string) (compact: int64 option) (rest: string list) =
        match rest with
        | "--fault" :: p :: t -> split acc p compact t
        | "--compact-bytes" :: n :: t -> split acc point (Some(int64 n)) t
        | x :: t -> split (x :: acc) point compact t
        | [] -> List.rev acc, point, compact
    let args, point, compact = split [] "" None (List.ofArray argv)
    let actions =
        (Truestep.Flow.Fs.Actions.all @ Truestep.Flow.Fs.Extra.all)
        |> List.map (fun a ->
            if point = "after-effect" then
                { a with Run = fun x -> (let r = a.Run x in die (); r) }
            else a)
    Host.runWith "truestep-fs" actions (Array.ofList args) (Some(fun io -> KillingIo(io, point) :> Journal.IJournalIo))
        (fun o -> match compact with Some n -> { o with CompactBytes = n } | None -> o)
