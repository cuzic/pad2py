// A replay fixture for the UIA save-button search miss from the Gauntlet trace.
open System
open DotRec.Ir
open DotRec.Journal
open DotRec.Outcome
open DotRec.RunGraph

let origin = DateTimeOffset.UnixEpoch
let selector = FirstOf [ AutomationId "btnSave"; XName "保存" ]
let instruction = Invoke(selector, [ Pattern ])
let state: State =
    { Id = "S21"; Label = "save"; Pre = []; Instr = instruction
      BindsTo = None; Post = []; Forbidden = []; Idempotency = None; AbsenceProof = None
      Wait = Immediate; TimeoutMs = 500<ms>; Retries = 0; Next = ""; Provenance = None
      Persists = None; Status = None }

let call seq time purpose args result =
    BackendCall
        { Seq = seq; T = time; ReplayT = Some time; Backend = "uia"; Purpose = purpose
          Args = args; Result = result; ElapsedMs = 0L }

let route time dispatch =
    Route (Some
        { Attempt = { At = origin.AddMilliseconds time; Path = UiaPattern; Dispatch = dispatch; Detail = None }
          Target = None; Rejected = None; Reason = None; Masked = false })

let dispatch = DotRec.Journal.Dispatch(instruction, Pattern, None, None)
let evidence = DotRec.JournalContext.Evidence
let physical =
    [ call 0L 0L DotRec.JournalContext.Dispatch dispatch (route 0. (NotSent "no matching alternative"))
      // An early terminal decision can collect evidence in the first dispatch epoch.
      call 1L 0L evidence Modal (Dialogs (Ok []))
      call 2L 0L evidence (Resolve(instruction, Pattern, None)) (route 0. (NotSent "no matching alternative"))
      call 3L 0L evidence (Eval(Enabled selector)) (Condition(False, None))
      call 4L 0L evidence (Eval(Visible selector)) (Condition(False, None))
      call 5L 100L DotRec.JournalContext.Dispatch dispatch (route 100. Sent)
      call 6L 100L DotRec.JournalContext.Observe Modal (Dialogs (Ok []))
      call 7L 100L evidence Modal (Dialogs (Ok []))
      call 8L 100L evidence (Resolve(instruction, Pattern, None)) (route 100. Sent)
      call 9L 100L evidence (Eval(Enabled selector)) (Condition(True, None))
      call 10L 100L evidence (Eval(Visible selector)) (Condition(True, None)) ]

let replay = Replay(Regression, origin, physical)
let outcome =
    replay.WithObservationReplay(fun () ->
        withClock replay.Clock (fun () -> runState [ replay.Backend "uia" ] state))
let expected = fsi.CommandLineArgs |> Array.last
let label, attempts =
    match expected, outcome with
    | "before", NotDispatched ("no matching alternative", trace) -> "NotDispatched", trace.Attempts
    | "after", OutcomeUnknown trace -> "OutcomeUnknown", trace.Attempts
    | _ -> failwithf "Unexpected outcome for %s: %A" expected outcome
let sends = attempts |> List.filter (fun attempt -> attempt.Dispatch = Sent) |> List.length
let unused = replay.UnusedDispatches.Length
if expected = "before" && (attempts.Length, sends, unused) <> (1, 0, 1) then
    failwith "The baseline must stop after the miss"
if expected = "after" && (attempts.Length, sends, unused) <> (2, 1, 0) then
    failwith "The candidate must retry once and consume the successful dispatch"
printfn "%s outcome=%s attempts=%d sent=%d unused_dispatches=%d" expected label attempts.Length sends unused
