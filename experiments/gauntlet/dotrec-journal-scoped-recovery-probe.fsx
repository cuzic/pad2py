// Synthetic Regression journal for the out-of-scope approval fixed in task 0077.
open System
open DotRec.Ir
open DotRec.Journal
open DotRec.Outcome
open DotRec.RunGraph

let origin = DateTimeOffset.UnixEpoch
let selector = AutomationId "btnSave"
let instruction = Invoke(selector, [ Pattern ])
let answer = Invoke(AutomationId "6", [ Pattern ])
let state: State =
    { Id = "S99"; Label = "second confirmation"; Pre = []; Instr = instruction
      BindsTo = None; Post = []; Forbidden = []; Idempotency = None; AbsenceProof = None
      Wait = Immediate; TimeoutMs = 500<ms>; Retries = 0; Next = ""; Provenance = None
      Persists = None; Status = None }
let rule: Recovery =
    { Name = "approve first confirmation"; WhenState = ModalTitle "^Confirm$"
      Actions = [ answer ]; ThenDo = Fail; States = Some [ "S79" ]; Conds = [] }
let dialog: DialogInfo =
    { Title = "Confirm"; Text = "Save?"; Buttons = [ "Yes"; "No" ]; Source = "fake"; Hwnd = Some 42L }

let call seq time purpose args result =
    BackendCall
        { Seq = seq; T = time; ReplayT = Some time; Backend = "uia"; Purpose = purpose
          Args = args; Result = result; ElapsedMs = 0L }
let route time =
    Route (Some
        { Attempt = { At = origin.AddMilliseconds(float time); Path = UiaPattern; Dispatch = Sent; Detail = None }
          Target = None; Rejected = None; Reason = None; Masked = false })
let dispatch = DotRec.JournalContext.Dispatch
let observe = DotRec.JournalContext.Observe
let evidence = DotRec.JournalContext.Evidence
let observations seq time dialogs =
    [ call seq time evidence Modal (Dialogs (Ok dialogs))
      call (seq + 1L) time evidence (Resolve(instruction, Pattern, None)) (route time)
      call (seq + 2L) time evidence (Eval(Enabled selector)) (Condition(True, None))
      call (seq + 3L) time evidence (Eval(Visible selector)) (Condition(True, None)) ]
let physical =
    // The open-dialog reads precede the approval dispatch. Evidence after it sees a closed dialog.
    [ yield call 0L 0L dispatch (Dispatch(instruction, Pattern, None, None)) (route 0L)
      for index in 0L .. 5L do
          yield call (index + 1L) (index * 100L) observe Modal (Dialogs (Ok [ dialog ]))
      yield! observations 7L 500L [ dialog ]
      yield call 11L 500L dispatch (Dispatch(answer, Pattern, None, Some (DotRec.RunBackend.DialogWindow 42L))) (route 500L)
      yield! observations 12L 500L [] ]
let replay = Replay(Regression, origin, physical)
let outcome =
    replay.WithObservationReplay(fun () ->
        withClock replay.Clock (fun () -> runStateWithRecoveries [ replay.Backend "uia" ] [ rule ] state))

let expected = fsi.CommandLineArgs |> Array.last
let trace =
    match outcome with
    | OutcomeUnknown trace -> trace
    | _ -> failwithf "Unexpected outcome: %A" outcome
let recoveries =
    trace.Recoveries
    |> List.collect (fun recovery -> recovery.Actions)
    |> List.map (fun action -> action.Instr, action.Dispatch)
let unused = replay.UnusedDispatches.Length
let suggested = trace.Evidence |> Option.exists (fun evidence -> evidence.SuggestedRecoveries.IsSome)
if (trace.Attempts |> List.map (fun attempt -> attempt.Dispatch)) <> [ Sent ] then
    failwith "Expected exactly one main save dispatch"
match expected with
| "before" when recoveries = [ answer, Sent ] && unused = 0 && not suggested -> ()
| "after" when recoveries.IsEmpty && unused = 1 && suggested -> ()
| _ -> failwithf "Expected scope behavior for %s, got %A" expected (recoveries, unused, suggested)
printfn "%s main=Sent recovery_sends=%d unused_dispatches=%d suggested=%b" expected recoveries.Length unused suggested
