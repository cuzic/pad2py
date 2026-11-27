open System
open System.Diagnostics
open DotRec.Ir
open DotRec.Outcome
open DotRec.RunGraph
open DotRec.UiaLocator

let state selector =
    { Id = "S21"; Label = "save"; Pre = []; Instr = Invoke(selector, [ Pattern ])
      BindsTo = None; Post = []; Forbidden = []; Idempotency = None; AbsenceProof = None
      Wait = Immediate; TimeoutMs = 1200<ms>; Retries = 2; Next = ""; Provenance = None }

#if DISPATCH_BUDGET
let dispatchHandler dispatch = fun _ _ _ _ budget -> dispatch budget
#else
let dispatchHandler dispatch = fun _ _ _ _ -> dispatch (None: (unit -> int) option)
#endif

let runWithFallback fallbackAt description selector dispatchAt =
    let dispatches = ResizeArray<Dispatch>()
    let backend =
        { Name = "uia"
          TryDispatch = dispatchHandler (fun _ ->
              let dispatch = dispatchAt (dispatches.Count + 1)
              dispatches.Add dispatch
              Some { Attempt = { Path = UiaPattern; Dispatch = dispatch; At = DateTimeOffset.UtcNow; Detail = None }
                     Target = None; Rejected = None; Reason = None; Masked = false })
          TryResolve = fun _ _ _ -> None
          Eval = fun _ -> True, None
          Quiet = fun _ -> True
          Modal = fun () -> Ok [] }
    let backends =
        match fallbackAt with
        | None -> [ backend ]
        | Some fallback ->
            [ backend
              { backend with
                  Name = "fallback"
                  TryDispatch = dispatchHandler (fun budget ->
                      fallback dispatches.Count budget
                      |> Option.map (fun dispatch ->
                          dispatches.Add dispatch
                          { Attempt = { Path = InProcEdit; Dispatch = dispatch; At = DateTimeOffset.UtcNow; Detail = None }
                            Target = None; Rejected = None; Reason = None; Masked = false })) } ]
    let outcome = runState backends (state selector)
    let trace, reason =
        match outcome with
        | NotDispatched (reason, trace) -> trace, reason
        | OutcomeUnknown trace -> trace, defaultArg trace.Reason "unknown"
        | Confirmed trace | Refuted trace -> trace, "completed"
    let recordedDispatches = trace.Attempts |> List.map (fun attempt -> attempt.Dispatch)
    if recordedDispatches <> List.ofSeq dispatches then
        failwithf "%s: trace dispatch order %A differs from backend order %A"
            description recordedDispatches dispatches
    let attempts = recordedDispatches.Length
    let sends = recordedDispatches |> List.filter ((=) Sent) |> List.length
    printfn "%s -> %d attempts, %d confirmed sends (%s)" description attempts sends reason
    attempts, sends

let run = runWithFallback None

let mode =
    match fsi.CommandLineArgs |> Array.skip 1 with
#if DISPATCH_BUDGET
    | [| "deadline-non-uia" |] -> "deadline-non-uia"
#endif
    | [| ("baseline" | "retry" | "deadline-overrun" | "deadline-capped" | "mixed-routes") as mode |] -> mode
    | _ -> failwith "Specify baseline, retry, deadline-overrun, deadline-capped, mixed-routes, or deadline-non-uia (requires DISPATCH_BUDGET)"

let expectUiaRetry = mode <> "baseline"

let expect expected actual description =
    if expected <> actual then
        failwithf "%s: expected %A, observed %A" description expected actual

let node id name controlType children =
    { RuntimeId = id; SyntheticId = false; NativeWindowHandle = 0L
      AutomationId = id; Name = name; ControlType = controlType; ClassName = ""
      IsEnabled = true; IsOffscreen = false; Toggle = None; Selected = None; Children = children }

let save = node "btnSave" "保存" "Button" []
let window children = node "gauntlet" "Gauntlet" "Window" children
let automationId = AutomationId "btnSave"
let alternatives = FirstOf [ automationId; XName "保存" ]
let resolveSnapshot selector children =
    match resolve [ window children ] selector with
    | Unique _ -> Sent
    | NotFound reason -> NotSent reason
    | Ambiguous matches -> NotSent (sprintf "ambiguous: %d candidates" matches.Length)
    | Unsupported reason -> failwithf "Unexpected unsupported selector: %s" reason

let expectedAfterMiss = if expectUiaRetry then (2, 1) else (1, 0)
for description, selector in [ "FirstOf target appears", alternatives; "AutomationId target appears", automationId ] do
    let dispatchAt attempt = resolveSnapshot selector (if attempt = 1 then [] else [ save ])
    expect expectedAfterMiss (run description selector dispatchAt) description

let failOnce initial attempt = if attempt = 1 then initial else Sent
expect (2, 1) (run "existing retryable reason" alternatives (failOnce (NotSent "not found"))) "not found"

for reason in [ "no matching alternative: invalid selector"; "no matching element: invalid selector" ] do
    expect (1, 0) (run reason alternatives (failOnce (NotSent reason))) reason

let absenceClock = Stopwatch.StartNew()
let attempts, sends = run "persistent absence" alternatives (fun _ -> resolveSnapshot alternatives [])
let absenceElapsed = absenceClock.ElapsedMilliseconds
expect 0 sends "persistent absence"
expect expectUiaRetry (attempts > 1) "persistent absence retry behavior"
if expectUiaRetry then
    let timeout = int64 (int (state alternatives).TimeoutMs)
    expect true (absenceElapsed >= timeout) "persistent absence reached the deadline"

let appearanceClock = Stopwatch()
let delayedAppearance attempt =
    if attempt = 1 then appearanceClock.Start()
    let children = if appearanceClock.ElapsedMilliseconds >= 220L then [ save ] else []
    resolveSnapshot alternatives children

let delayedAttempts, delayedSends = run "target appears after 220 ms" alternatives delayedAppearance
expect expectUiaRetry (delayedAttempts > 1) "delayed appearance retry behavior"
expect (if expectUiaRetry then 1 else 0) delayedSends "delayed appearance confirmed sends"

let duplicate = { save with RuntimeId = "duplicate" }
let ambiguous _ = resolveSnapshot alternatives [ save; duplicate ]
expect (1, 0) (run "ambiguous target" alternatives ambiguous) "ambiguous target"
expect (1, 0)
    (run "possibly sent action" alternatives (failOnce (MaybeSent "no matching alternative")))
    "possibly sent action"

let afterMiss second attempt =
    match attempt with
    | 1 -> resolveSnapshot alternatives []
    | 2 -> second
    | _ -> Sent

let expectedStopAfterMiss = if expectUiaRetry then (2, 0) else (1, 0)
expect expectedStopAfterMiss
    (run "duplicate targets appear" alternatives (afterMiss (ambiguous 2)))
    "duplicate targets after a miss"
expect expectedStopAfterMiss
    (run "possibly sent after a miss" alternatives (afterMiss (MaybeSent "no matching alternative")))
    "possibly sent after a miss"

if mode = "deadline-overrun" then
    let timeout = int64 (int (state alternatives).TimeoutMs)
    let clock = Stopwatch.StartNew()
    let mutable secondStarted = 0L
    let mutable sentAt = 0L
    let dispatchAt attempt =
        if attempt = 1 then
            Threading.Thread.Sleep 700
            resolveSnapshot alternatives []
        else
            secondStarted <- clock.ElapsedMilliseconds
            Threading.Thread.Sleep(int (max 0L (timeout + 100L - secondStarted)))
            sentAt <- clock.ElapsedMilliseconds
            resolveSnapshot alternatives [ save ]
    expect (2, 1) (run "backend returns after dispatch deadline" alternatives dispatchAt) "in-flight dispatch"
    expect true (secondStarted < timeout && sentAt >= timeout) "dispatch crosses the configured deadline"
    printfn "second attempt started at %d ms, sent at %d ms, configured deadline %d ms" secondStarted sentAt timeout

if mode = "deadline-capped" then
    let timeout = int64 (int (state alternatives).TimeoutMs)
    for alreadyCommitted in [ false; true ] do
        let clock = Stopwatch.StartNew()
        let mutable secondResult = None
        let dispatchAt attempt =
            match attempt with
            | 1 ->
                Threading.Thread.Sleep 600
                resolveSnapshot alternatives []
            | 2 ->
                let started = clock.ElapsedMilliseconds
                expect true (started < timeout) "second attempt starts before the deadline"
                Threading.Thread.Sleep(int (timeout + 20L - started))
                expect true (clock.ElapsedMilliseconds >= timeout) "operation reaches the cutoff"
                let result = if alreadyCommitted then MaybeSent "timeout" else NotSent "timeout"
                secondResult <- Some result
                result
            | _ -> Sent
        let expected = if alreadyCommitted then MaybeSent "timeout" else NotSent "timeout"
        let description = sprintf "deadline-aware backend, already committed=%b" alreadyCommitted
#if DISPATCH_BUDGET
        let mutable fallbackChecks = 0
        let fallback attempt budget =
            expect true (Option.isNone budget) "initial fallback is outside the retry budget"
            fallbackChecks <- fallbackChecks + 1
            expect 1 attempt "fallback may check availability only after the initial miss"
            None
        expect (2, 0) (runWithFallback (Some fallback) description alternatives dispatchAt) description
        expect 1 fallbackChecks description
#else
        expect (2, 0) (run description alternatives dispatchAt) description
#endif
        expect (Some expected) secondResult description

#if DISPATCH_BUDGET
if mode = "deadline-non-uia" then
    let clock = Stopwatch.StartNew()
    let timeout = int64 (int (state alternatives).TimeoutMs)
    let mutable startedAt = None
    let mutable finishedAt = None
    let dispatchAt attempt =
        if attempt = 1 then Threading.Thread.Sleep 400
        resolveSnapshot alternatives []
    let fallback attempt budget =
        match attempt, budget with
        | 1, None -> None
        | 2, Some remaining ->
            let started = clock.ElapsedMilliseconds
            let budgetAtStart = remaining ()
            expect true (started < timeout && budgetAtStart > 0) "fallback begins before deadline"
            startedAt <- Some started
            Threading.Thread.Sleep(int (timeout + 100L - started))
            finishedAt <- Some clock.ElapsedMilliseconds
            let budgetAtEnd = remaining ()
            expect 0 budgetAtEnd "fallback budget is exhausted when it returns"
            printfn "non-UIA fallback received %d ms at entry and %d ms at return" budgetAtStart budgetAtEnd
            Some Sent
        | _ -> failwithf "Unexpected fallback invocation after attempt %d" attempt
    expect (3, 1) (runWithFallback (Some fallback) "in-flight non-UIA fallback" alternatives dispatchAt) "fallback result"
    expect true (finishedAt.Value >= timeout) "fallback returns after deadline"
    printfn "non-UIA fallback started at %d ms, returned Sent at %d ms, configured deadline %d ms"
        startedAt.Value finishedAt.Value timeout

    // Exercise the production Agent adapter with a fake transport.
    let clock = Stopwatch.StartNew()
    let budgetMs = 100
    let remaining () = max 0 (budgetMs - int clock.ElapsedMilliseconds)
    let mutable requests = 0
    let send message =
        requests <- requests + 1
        expect "click\t保存" message "agent dispatch request"
        expect true (remaining () > 0) "agent transport begins inside budget"
        Threading.Thread.Sleep(remaining () + 50)
        expect 0 (remaining ()) "agent transport returns after budget"
        """{"ok":true,"dispatch":"sent"}"""
    let agent = agentBackend send
    let action = Invoke(XName "保存", [ Pattern; Edit ])
    let result = agent.TryDispatch action Edit None None (Some remaining)
    expect (Some Sent) (result |> Option.map (fun response -> response.Attempt.Dispatch)) "agent adapter dispatch"
    expect 1 requests "agent transport is invoked once"
    printfn "production Agent adapter accepted a late response from the fake transport at %d ms" clock.ElapsedMilliseconds
#endif

if mode = "mixed-routes" then
    let missing = NotSent "no matching alternative"
    let denied = NotSent "unsupported control"
    let agentMiss = NotSent "not found"
#if ALL_RETRY_BUDGET
    let agentMissRetryHasBudget = true
#else
    let agentMissRetryHasBudget = false
#endif
    let lateResult = if agentMissRetryHasBudget then NotSent "timeout" else Sent
    for routes, agentReason, slowRetry, expectedDispatches, expectedBudgets in
        [ [ Pattern; Edit ], "unsupported control", false, [ missing; denied ], [ false ]
          [ Edit; Pattern ], "unsupported control", false, [ denied; missing; denied; Sent ], [ false; true ]
          [ Pattern; Edit ], "not found", false, [ missing; agentMiss; Sent ], [ false; agentMissRetryHasBudget ]
          [ Pattern; Edit ], "not found", true, [ missing; agentMiss; lateResult ], [ false; agentMissRetryHasBudget ] ] do
        let budgets = ResizeArray<bool>()
        let clock = Stopwatch.StartNew()
        let timeout = int64 (int (state alternatives).TimeoutMs)
        let agent =
            { agentBackend (fun request ->
                if request = "click\tbtnSave" then
                    System.Text.Json.JsonSerializer.Serialize {| dispatch = "not_sent"; error = agentReason |}
                else
                    """{"ok":false,"error":"not found"}""") with Modal = fun () -> Ok [] }
        let uia =
            { agent with
                Name = "uia"
#if DISPATCH_BUDGET
                TryDispatch = fun _ via _ _ budget ->
#else
                TryDispatch = fun _ via _ _ ->
                    let budget: (unit -> int) option = None
#endif
                    if via <> Pattern then None
                    else
                        budgets.Add(Option.isSome budget)
                        let dispatch =
                            if budgets.Count = 1 then missing
                            elif not slowRetry then Sent
                            else
                                let started = clock.ElapsedMilliseconds
                                expect true (started < timeout) "slow retry starts within deadline"
                                Threading.Thread.Sleep(int (timeout + 100L - started))
                                expect true (clock.ElapsedMilliseconds >= timeout) "slow retry reaches its dispatch point after deadline"
                                if budget |> Option.exists (fun remaining -> remaining () <= 0) then NotSent "timeout"
                                else Sent
                        Some { Attempt = { Path = UiaPattern; Dispatch = dispatch; At = DateTimeOffset.UtcNow; Detail = None }
                               Target = None; Rejected = None; Reason = None; Masked = false } }
        let outcome = runState [ uia; agent ] { state alternatives with Instr = Invoke(alternatives, routes) }
        let trace =
            match outcome with
            | NotDispatched (reason, trace) when not (List.contains Sent expectedDispatches) ->
                expect (if slowRetry then "timeout" else agentReason) reason "mixed route failure reason"
                trace
            | OutcomeUnknown trace when List.contains Sent expectedDispatches -> trace
            | _ -> failwithf "Unexpected outcome with routes %A: %A" routes outcome
        let dispatches = trace.Attempts |> List.map (fun attempt -> attempt.Dispatch)
        expect expectedDispatches dispatches "mixed route dispatch order"
#if DISPATCH_BUDGET
        expect expectedBudgets (Seq.toList budgets) "mixed route dispatch budgets"
#endif
        printfn "PASS routes=%A agent_reason=%s slow_retry=%b uia_budgets=%A dispatches=%A" routes agentReason slowRetry (Seq.toList budgets) dispatches
