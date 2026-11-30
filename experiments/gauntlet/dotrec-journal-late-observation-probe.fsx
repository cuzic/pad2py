// Run against the 0100 journal runtime with the observation-order patch applied.
open System
open System.Collections.Concurrent
open System.Diagnostics
open System.Threading
open DotRec.Ir
open DotRec.Journal
open DotRec.Outcome
open DotRec.RunGraph

let run () =
    let origin = DateTimeOffset.UtcNow
    let elapsed = Stopwatch.StartNew()
    let clock: Clock =
        { Now = fun () -> origin + elapsed.Elapsed
          Sleep = Thread.Sleep }
    let events = ConcurrentQueue<Physical>()
    use released = new ManualResetEventSlim(false)
    use started = new ManualResetEventSlim(false)
    use recorded = new ManualResetEventSlim(false)
#if LATE_OBSERVATION_DIAGNOSTICS
    use lateRecorded = new ManualResetEventSlim(false)
#endif
#if ABANDONED_OBSERVATION
    use responded = new ManualResetEventSlim(false)
#endif

    let capture =
        Capture(clock, fun item ->
            events.Enqueue item
            match item with
            | BackendCall call when call.Args = Modal -> recorded.Set()
#if LATE_OBSERVATION_DIAGNOSTICS
            | LateObservationResponse (_, call) when call.Args = Modal -> lateRecorded.Set()
#endif
            | _ -> ())

    let state: State =
        { Id = "S1"; Label = "save"; Pre = []; Instr = Invoke(XName "save", [ Pattern ])
          BindsTo = None; Post = []; Forbidden = []; Idempotency = None; AbsenceProof = None
          Wait = Immediate; TimeoutMs = 500<ms>; Retries = 0; Next = ""; Provenance = None
          Persists = None; Status = None }

    let backend: Backend =
        { Name = "delayed"
          TryDispatch = fun _ _ _ _ ->
              Some { Attempt = { At = origin; Path = UiaPattern; Dispatch = NotSent "ambiguous"; Detail = None }
                     Target = None; Rejected = None; Reason = None; Masked = false }
          TryResolve = fun _ _ _ -> None
          Eval = fun _ -> True, None
          Quiet = fun _ -> True
          Modal = fun () ->
              started.Set()
              if not (released.Wait(TimeSpan.FromSeconds 8.)) then failwith "Probe did not release the backend"
#if ABANDONED_OBSERVATION
              responded.Set()
#endif
              Ok [] }

#if ABANDONED_OBSERVATION
    let verifySnapshot name expected physical =
        let replay = Replay(Strict, origin, physical)
        let actual =
            replay.WithObservationReplay(fun () ->
                withClock replay.Clock (fun () -> runState [ replay.Backend backend.Name ] state))
        if actual <> expected then failwithf "Unexpected %s replay: %A" name actual
        replay.VerifyComplete()
        printfn "%s replay=complete matches_live=true" name
#else
    let replaySnapshot name physical =
        let replay = Replay(Strict, origin, physical)
        try
            withClock replay.Clock (fun () -> runState [ replay.Backend backend.Name ] state) |> ignore
            replay.VerifyComplete()
            printfn "%s replay=complete" name
        with :? ReplayStopped as error ->
            printfn "%s replay=%A" name error.Divergence
#endif

    try
#if ABANDONED_OBSERVATION
        let result =
            capture.WithObservationCapture(fun () ->
                withClock capture.Clock (fun () -> runState [ capture.Wrap backend ] state))
#else
        let result = withClock capture.Clock (fun () -> runState [ capture.Wrap backend ] state)
#endif
        match result with
        | NotDispatched ("ambiguous", _) -> ()
        | _ -> failwithf "Unexpected live outcome: %A" result
        if not started.IsSet || recorded.IsSet then
            failwith "Expected the live runner to stop waiting before the backend returned"
        let before = events.ToArray()
#if OBSERVATION_TIMELINE
        let readTimeline () =
            (capture.Wrap backend).Quiet 0 |> ignore
            match Array.last (events.ToArray()) with
            | BackendCall call -> call.ReplayT.Value, call.ElapsedMs
            | event -> failwithf "Expected a subsequent read: %A" event
        let beforeTime, beforeElapsed = readTimeline ()
#endif
#if LATE_OBSERVATION_FLUSH
        if capture.WaitForLateObservations(25) then failwith "The flush should time out while the backend is held"
        if lateRecorded.IsSet then failwith "The held response was already recorded"
        let release = System.Threading.Tasks.Task.Run(fun () -> released.Set())
        if not (capture.WaitForLateObservations(500)) then failwith "The flush did not collect the released backend"
        release.GetAwaiter().GetResult()
        if not lateRecorded.IsSet then failwith "The flush finished before the diagnostic was recorded"
        printfn "diagnostic_flush blocked=timeout released=recorded"
#else
        released.Set()
#endif
#if ABANDONED_OBSERVATION
        if not (responded.Wait(TimeSpan.FromSeconds 5.)) then failwith "Backend did not respond after release"
#if LATE_OBSERVATION_DIAGNOSTICS
        if not (lateRecorded.Wait(TimeSpan.FromSeconds 5.)) then failwith "Missing diagnostic response"
        if recorded.IsSet then failwith "A late response entered the replay timeline"
#else
        if recorded.Wait(100) then failwith "A late backend response entered the journal"
#endif
        let after = events.ToArray()
#if OBSERVATION_TIMELINE
        let afterTime, _ = readTimeline ()
        let shift = afterTime - beforeTime - beforeElapsed
        printfn "late_completion_timeline_shift_ms=%d" shift
        if shift <> 0L then failwith "Discarded backend response shifted the subsequent read"
        let after = Array.removeAt before.Length after
#endif
        let markers =
            before |> Array.filter (function
                | ObservationAbandoned _ -> true
#if REGRESSION_OBSERVATION
                | ObservationAbandonedAt _ -> true
#endif
                | _ -> false)
        if markers.Length <> 1 then failwith "Expected one abandoned observation"
#if LATE_OBSERVATION_DIAGNOSTICS
        match markers.[0], Array.last after with
        | ObservationAbandonedAt observation, LateObservationResponse (marker, call)
            when marker = observation.Seq && call.Seq > marker && call.ReplayT.IsNone &&
                 call.Args = Modal && call.Result = Dialogs (Ok []) -> ()
        | marker, late -> failwithf "Unexpected marker %A and response %A" marker late
        if before <> Array.take before.Length after || after.Length <> before.Length + 1 then
            failwith "Late completion changed existing journal entries"
        printfn "live=NotDispatched abandoned_markers=1 diagnostic_responses=1"
#else
        if before <> after then failwith "Late completion changed the journal"
        printfn "live=NotDispatched backend_pending_at_return=true abandoned_markers=%d late_entries=0" markers.Length
#endif
        verifySnapshot "before_release" result before
        verifySnapshot "after_release" result after
        let regression = Replay(Regression, origin, after)
#if REGRESSION_OBSERVATION
        let replayed =
            regression.WithObservationReplay(fun () ->
                withClock regression.Clock (fun () -> runState [ regression.Backend backend.Name ] state))
        match result, replayed with
        | NotDispatched (expected, liveTrace), NotDispatched (actual, replayTrace)
            when expected = actual && liveTrace.Attempts = replayTrace.Attempts &&
                 (liveTrace.Evidence |> Option.bind (fun evidence -> evidence.Error)) =
                 (replayTrace.Evidence |> Option.bind (fun evidence -> evidence.Error)) -> ()
        | _ -> failwithf "Unexpected Regression replay: %A" replayed
        if regression.UnusedDispatches.Length <> 0 then failwith "Regression left unused dispatches"
        printfn "regression replay=complete matches_live_outcome=true"

        let replayAtOffset shift =
            let shifted = Replay(Regression, origin, after)
            let replayBackend = shifted.Backend backend.Name
            let shiftedBackend =
                { replayBackend with
                    TryDispatch = fun instr via hwnd target ->
                        let reply = replayBackend.TryDispatch instr via hwnd target
                        shifted.Clock.Sleep shift
                        reply }
            shifted.WithObservationReplay(fun () ->
                withClock shifted.Clock (fun () -> runState [ shiftedBackend ] state))
#if REGRESSION_OBSERVATION_WINDOW
        match replayAtOffset 1 with
        | NotDispatched ("ambiguous", _) -> printfn "regression in_window=complete"
        | actual -> failwithf "Unexpected in-window outcome: %A" actual
        let laterWindow =
            after |> Array.map (function
                | ObservationAbandonedAt observation ->
                    ObservationAbandonedAt { observation with ReplayT = observation.ReplayT + 1L }
                | event -> event)
        let tooEarly = Replay(Regression, origin, laterWindow)
        try
            tooEarly.WithObservationReplay(fun () ->
                withClock tooEarly.Clock (fun () -> runState [ tooEarly.Backend backend.Name ] state)) |> ignore
            failwith "Regression reused an observation before its recorded window"
        with :? ReplayStopped as error ->
            if error.Divergence <> UnrecordedRead (backend.Name, Modal) then reraise ()
            printfn "regression before_window=UnrecordedRead"
        let rejectedShift = 1001
#else
        let rejectedShift = 1
#endif
        try
            replayAtOffset rejectedShift |> ignore
            failwith "Regression reused an observation outside the expected offset"
        with :? ReplayStopped as error ->
            if error.Divergence <> UnrecordedRead (backend.Name, Modal) then reraise ()
            printfn "regression shifted_offset=UnrecordedRead"
#else
        try
            let outcome =
                regression.WithObservationReplay(fun () ->
                    withClock regression.Clock (fun () -> runState [ regression.Backend backend.Name ] state))
            regression.VerifyComplete()
            printfn "regression replay=complete matches_live=%b" (outcome = result)
        with :? ReplayStopped as error ->
            printfn "regression replay=%A" error.Divergence
#endif
#else
        if not (recorded.Wait(TimeSpan.FromSeconds 5.)) then failwith "Late completion was not recorded"
        let after = events.ToArray()
        if after.Length <> before.Length + 1 then failwith "Expected exactly one late backend record"
        printfn "live=NotDispatched backend_pending_at_return=true snapshot_entries=%d late_entries=%d" before.Length (after.Length - before.Length)
        replaySnapshot "before_release" before
        replaySnapshot "after_release" after
#endif
    finally
        released.Set()

run ()

#if REGRESSION_PURPOSE
let verifyPurpose () =
    let purpose = DotRec.JournalContext.Evidence
    let call =
        BackendCall { Seq = 0L; T = 0L; ReplayT = Some 0L; Backend = "modal-probe"
                      Purpose = purpose; Args = Modal; Result = Dialogs (Ok []); ElapsedMs = 0L }
    let replay = Replay(Regression, DateTimeOffset.UnixEpoch, [ call ])
    let backend = replay.Backend "modal-probe"
    try
        backend.Modal () |> ignore
        failwith "Regression reused an evidence read during observation"
    with :? ReplayStopped as error ->
        if error.Divergence <> UnrecordedRead ("modal-probe", Modal) then reraise ()
    use _scope = DotRec.JournalContext.withPurpose purpose
    if backend.Modal () <> Ok [] then failwith "Regression rejected the matching evidence read"
    printfn "regression cross_purpose=UnrecordedRead matching_purpose=complete"

verifyPurpose ()
#endif
