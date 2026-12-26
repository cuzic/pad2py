# Program

Schema: [`schema/program.schema.json`](schema/program.schema.json).

A program is one JSON document. It is **structured**: no labels, no `goto`, no graphs. Every loop
has an iteration limit and the sub-flow call graph is acyclic, so every run terminates (up to the
time spent in capability calls and `wait`).

## 1. File

```json
{
  "truestepFlow": "0.1",
  "name": "update_prices",
  "culture": "invariant",
  "source": { "tool": "pad", "converter": "pad2flow 0.1.0" },
  "inputs":  { "input": { "type": "string" } },
  "globals": { "rows": { "type": "table" } },
  "entry": "main",
  "flows": {
    "main": { "params": {}, "outputs": {}, "locals": { "r": { "type": "record" } }, "body": [ ... ] }
  }
}
```

| Field | Meaning |
|---|---|
| `truestepFlow` | format version, `"0.1"` |
| `name` | program name (informational; not part of any identity) |
| `culture` | default culture of the expressions: `"invariant"` (default) or `"ja-JP"` (expressions.md §6) |
| `source` | where the program came from (informational) |
| `inputs` | run inputs: variables set by the caller of the run, read-only inside the program |
| `globals` | program-wide variables (the PAD model: sub-flows share variables) |
| `entry` | name of the flow that starts the run |
| `flows` | the flows (UiPath workflows / PAD sub-flows) |
| `secrets` | optional list of secret ids the program uses (redundant with the references; lets a tool list what to provision without walking the program) |

Names (flows, variables, resources, record fields used as identifiers) are 1 to 64 **Unicode code
points** (not UTF-16 units) and contain no whitespace and none of the characters `. [ ] : / ~ % $`
(the characters the call position syntax (§7) uses). The schema pattern is
`^[^\s.\[\]:/~%$]+$` together with `minLength`/`maxLength` (which count code points). PAD sub-flow
names may be Japanese; they are valid as is.

## 2. Flows, variables and scopes

A flow has `params` (inputs, passed by value), `outputs` (returned to the caller), `locals` and a
`body` (a list of statements).

```json
"send_report": {
  "params":  { "to": { "type": "string" } },
  "outputs": { "sent": { "type": "bool" } },
  "locals":  { "body": { "type": "string" } },
  "body": [ ... ]
}
```

A variable declaration is `{ "type": <type>, "init": <expression>? }`. Types are in
expressions.md §1.

Scoping rules (all checked at load time):

1. Three scopes are visible in a flow: run `inputs` (read-only), `globals`, and the flow's own
   `params` + `outputs` + `locals`. A name is declared at most once across all three
   (**no shadowing**). One exception: a name may be declared in both `params` and `outputs` of the
   same flow with the same type. It is then an **inout** variable: one variable, set from the
   argument on entry, and copied back to the caller through `bind` on return (UiPath `InOut`
   arguments). A caller that does not bind it simply discards it.
2. Every variable read or written is declared. Loop variables and catch variables are ordinary
   declared variables of the flow (as in PAD), not new scopes.
3. `params` are read-write inside the flow; assigning them does not change the caller's value.
4. `outputs` start as their `init` (or `null`). On `return` or at the end of the body they are
   copied to the caller's variables named in the `callFlow` statement.
5. `globals` start as their `init` (or `null`) once per run. Locals start as their `init` (or
   `null`) on **every** entry into the flow.
6. Values are immutable. Assignment replaces the value of a variable; there is no aliasing and no
   in-place mutation (`record.with`, `list.append`, `table.addRow` return new values).

## 3. Statements

Every statement is an object with a `kind`. Every statement may carry `note` (a comment) and
`origin` (source location for diagnostics: `{tool, file, line, path, action}`); neither affects
execution.

| `kind` | Fields | Meaning |
|---|---|---|
| `assign` | `var`, `value` | evaluate `value`, store into `var` |
| `call` | `capability`, `args`, `into`?, `bind`? | call a capability (§5) |
| `callFlow` | `flow`, `args`, `bind`? | call a sub-flow; `bind` maps caller variable → callee output |
| `if` | `cond`, `then`, `else`? | `cond` must be `bool`; an `else if` chain is an `if` inside `else` |
| `forEach` | `var`, `in`, `max`, `body` | iterate a list (elements) or a table (rows as records) |
| `forRange` | `var`, `from`, `to`, `step`?, `max`, `body` | integer loop, inclusive `to`, `step` ≠ 0 (default 1) |
| `while` | `cond`, `testAfter`?, `max`, `body` | test `cond` before each iteration; with `"testAfter": true` the body runs first and `cond` is tested after each iteration (do-while); `continue` jumps to the test |
| `break` / `continue` | — | innermost loop only |
| `try` | `body`, `catch`?, `finally`? | handle errors raised in `body`, run cleanup (§4.1); at least one of `catch` and `finally` |
| `retry` | `max`, `on`, `delayMs`?, `body` | re-run `body` on the listed error codes or `"*"` (§4.2) |
| `rethrow` | — | inside a catch arm: raise the caught error again, unchanged (§4.1) |
| `scope` | `resource`, `open`, `close`, `body` | acquire a run-scoped resource, run `body`, always release it (§5.1) |
| `throw` | `code`, `message` | raise a flow error; `code` starts with `Flow.`, or is a source-namespace code (§4) when a converter re-raises a source exception by its type |
| `return` | — | leave the current flow (copy `outputs` to the caller) |
| `stop` | `outcome`, `message`? | end the whole run: `succeeded` or `failed` |
| `wait` | `ms` | pause; `ms` is an `int` expression, 0 ≤ ms ≤ 3 600 000 |
| `log` | `level`, `message` | write to the run log (`debug` / `info` / `warn` / `error`) |
| `unsupported` | `tool`, `action`, `reason`, `raw`? | a source action the converter could not convert; never runs (§8) |

Loop limits:

- `max` is a positive integer literal (≤ 10 000 000), not an expression. When an iteration would
  exceed `max`, the runner raises `LoopLimitExceeded` (BeforeEffect, **terminal and uncatchable**,
  §4.1). The limit exists so that a converted `while` cannot spin forever and so that resume
  positions stay bounded; a converter that cannot infer a limit uses a documented default and
  lists it in the report.
- `forEach` evaluates `in` once, before the first iteration. A table yields each row as a record
  whose fields are the column names.
- `forRange` evaluates `from`, `to`, `step` once. Iterations: `from, from+step, ...` while
  `≤ to` (step > 0) or `≥ to` (step < 0).

What is deliberately absent in v0: `switch` (a converter lowers it to an `if` chain),
`goto`/labels and flowcharts (a converter structures the simple shapes — a retry loop, a
forward jump to the end — and reports the rest as `unsupported`), parallel loops, timers,
in-place mutation, recursion.

## 4. Errors

An error is a value with this shape (also the value a `catch` arm stores into its `as` variable):

```json
{ "code": "FileNotFound", "message": "...", "timing": "BeforeEffect",
  "capability": "fs.read_text", "position": "main.3[2].0" }
```

- `code`: a stable machine identifier of one of three forms. (1) **Native**:
  `^[A-Z][A-Za-z0-9]*(\.[A-Z][A-Za-z0-9]*)*$`. Capability errors use the codes declared in the
  catalog. Expression errors are listed in expressions.md §5. Flow errors (`throw`) start with
  `Flow.`. (2) **PAD source error**: `pad.<module>.<ErrorName>`, `<module>` the lower-camel first
  segment of the PAD action id (`Scripting` → `scripting`, the same segment as in the capability
  name) and `<ErrorName>` PAD's own identifier of the error case (`RunPythonScriptError`):
  `^pad\.[a-z][A-Za-z0-9]*\.[A-Z][A-Za-z0-9]*$`. (3) **UiPath source exception**:
  `uipath.<ExceptionTypeName>`, the simple (namespace-free) .NET type name
  (`System.IO.IOException` → `uipath.IOException`): `^uipath\.[A-Z][A-Za-z0-9]*$`. A converter
  uses one code for one source error everywhere: the code a `catch` arm or `retry.on` lists is the
  code the catalog declares for the capability and the code a converted `throw` of the same
  source exception raises. The source namespace never overlaps the native one (it starts with a
  lower-case letter), so a source code can never be taken for a runner or expression error. There
  is no type hierarchy: an arm for `uipath.IOException` does not catch `uipath.FileNotFoundException`
  (a converter that needs both lists both codes, or uses `"*"`).
- `timing`: `BeforeEffect` — nothing happened, a retry is safe; `MaybeAfterEffect` — the effect may
  have happened. Expression, flow and runner errors are always `BeforeEffect`. A capability error
  has the timing the bound tool's catalog declares for its code (catalog-and-binding.md §2.1).
  For a code the registry (§4.4) lists, the registry's timing wins over the catalog's: the
  registry, not the catalog, decides the timing (and whether the run halts) of its codes.
- `message`: human text, never compared.

### 4.1 `try`

```json
{ "kind": "try",
  "body": [ ... ],
  "catch": [
    { "codes": ["FileNotFound", "DirectoryNotFound"], "as": "err", "body": [ ... ] },
    { "codes": ["*"], "body": [ ... ] } ] }
```

- Arms are tried in order; the first whose `codes` contains the error's code (or `"*"`) runs.
  No match: the error propagates.
- **An arm catches only `BeforeEffect` errors unless it sets `"maybeAfterEffect": true`.** A
  `MaybeAfterEffect` error means "the effect may have happened"; handling it like a plain failure
  is how double sends happen, so the author must opt in, per arm. `codes: ["*"]` without
  `maybeAfterEffect: true` catches every `BeforeEffect` error that is not a halting code, and
  nothing else; `codes: ["*"]` with `maybeAfterEffect: true` also catches `MaybeAfterEffect`
  errors that are not halting codes.
- **`LoopLimitExceeded` is terminal and uncatchable**: no arm catches it, not even `"*"` and not
  an arm that names it; `retry` never retries it. The run ends `failed` (§4.3, terminal), and
  `finally` blocks and scope closes run while it unwinds. Reason: the limit `max` of a loop is
  a safety stop, usually chosen by a converter that could not infer the real bound of a source
  loop; the source program has no such error, so program logic must not depend on it (a converted
  catch-all handler would otherwise silently continue after 100 000 iterations of a runaway
  loop). A `catch` arm or a `retry` `on` list that names `LoopLimitExceeded` is a load-time error
  (§9). The list is in `data/halting-codes.json` under `uncatchableTerminal`.
- **`FocusLost` and `ElementAmbiguous`** (raised by the generic UI tools, ui.md §8) are terminal
  and uncatchable in the same way: no arm matches them, `retry` never retries them, the run ends
  `failed`. They are safety refusals (the keys would go to another window, or the target is not
  unique), and a converted "on error continue" must not skip past them.
- **`LaunchDenied` and `CloseDenied`** (raised by the generic UI tools when the environment
  permits no such launch or close, ui.md §5.6, §5.8) are terminal and uncatchable in the same
  way: no arm matches them, `retry` never retries them, the run ends `failed`. They state a fact
  about the environment, not a failure of the source program, so a converted "on error continue"
  must not skip past them.
- **Halting codes are never caught**, by any arm, not even by `"*"`: `OutcomeUnknown`, `InFlight`,
  `IdempotencyKeyReused`, `VerificationFailed`, `InternalError`, `ResumeRefused`, `ResumeExpired`,
  `SecretUnavailable`, `HandleInvalid`, `ResourceLocked`, `ResourceLost`, `AppliedNoResult`,
  `JournalWriteFailed`, `ExpectAlreadyTrueLimit` (exactly the codes the registry in §4.4 marks halting; the same list is in
  `data/halting-codes.json`). They **freeze** the run (§4.3): the run outcome is `halted`, with the error, and the run stays
  resumable. A human or a richer runtime resolves them; a program cannot.
- **`rethrow`** (`{"kind": "rethrow"}`) is valid only inside the body of a catch arm (also inside
  statements nested in that body, but not inside a sub-flow it calls); it refers to the innermost
  enclosing catch arm. It raises the error that arm caught **unchanged**: code, message, timing,
  capability and position are those of the original error. A `rethrow` outside a catch arm is a
  load-time error. The re-raised error is not offered to the other arms of the same `try`; it
  propagates to the enclosing statements (after this `try`'s `finally`).
- **`finally`** is a block that runs when control leaves the `try` statement (the body or a catch
  arm) by normal completion, by an error that propagates, or by `break`, `continue` or `return`.
  It does **not** run when the run ends by `stop` or **freezes** on a halting error (§4.3: the
  runner does not unwind, so no `finally` block and no scope `close` runs, and the run can be
  resumed). It **does** run when the error is terminal (§4.3: the run ends `failed` and is not
  resumable). After
  the `finally` block completes, the pending exit (the error, `break`, `continue`, `return`)
  continues. If the `finally` block itself raises an error, that error replaces the pending exit.
  `break`, `continue`, `return` and `rethrow` are not allowed directly in a `finally` block
  (load-time error). Its statements have the position selector `.f` (§7).
- The PAD "on error: continue / next action" keeps the protected block body and wraps each action
  of the block in its own `try` with an empty-body arm (conversion-report.md describes the per-action
  wrapping). PAD "repeat action" maps to `retry`.

### 4.2 `retry`

```json
{ "kind": "retry", "max": 3, "delayMs": 2000, "on": ["IoError", "Flow.NotReady"], "body": [ ... ] }
```

Runs `body`; if it raises a **BeforeEffect** error whose code is in `on`, waits `delayMs` and runs
`body` again, at most `max` attempts in total; then the last error propagates. `"*"` in `on`
means any BeforeEffect error that is not a halting code (PAD "repeat on any error", UiPath
`RetryScope` without a condition); it never matches a `MaybeAfterEffect` error. A
`MaybeAfterEffect` error is never retried by `retry` (it propagates): every attempt has its own
call positions (§7), so a retry after a possible effect would be a second, independent call.
Because a resumed run **replays** the attempts that already happened from the run history (§10)
instead of executing them again, the attempt index `[k]` of a position is deterministic: a failed
attempt that was recorded is never sent a second time. A capability that can
reconcile its own unknown outcome does so when the **same** call is sent again with the same
`callId`, i.e. when the run is resumed (catalog-and-binding.md §1), not through `retry`.

A fan-out call (§5.2) whose tool is not idempotent (the tool catalog says `requiresCallId`) is
never retried past its first element: an error from element index > 0 propagates as if `on` did
not match it, not even `"*"` — a retry would re-send from element `#0` with new `callId`s and
repeat effects that already happened. Errors from element `#0`, and from fan-out calls of
idempotent tools, retry normally.

### 4.3 Run outcome and the two kinds of run-ending error

An error that no handler stops (§10.3: the runner knows this when the error is raised, because
handler matching is deterministic; a `finally` block does not stop an error) ends the run in one
of two ways.

1. **Halting errors**: the halting codes of §4.1 (`OutcomeUnknown`,
   `IdempotencyKeyReused`, `InFlight`, `VerificationFailed`, `InternalError`, `ResumeRefused`,
   `ResumeExpired`, `SecretUnavailable`, `HandleInvalid`, `ResourceLocked`, `ResourceLost`,
   `AppliedNoResult`, `JournalWriteFailed`, `ExpectAlreadyTrueLimit`, that is, exactly the codes the registry in §4.4 marks
   halting), and an
   uncaught `MaybeAfterEffect` error (no arm with `maybeAfterEffect` matches). The runner
   **freezes**: it does **not unwind**, runs no `finally` block and no scope `close`, records
   **nothing** for the halting call (not the error, and no later record), and sends nothing more.
   The run outcome is `halted`; the run file keeps the error and its position. Resources are left
   exactly as they are (the server discards the sessions of the run when it ends, without saving,
   §5.1). The run stays **resumable** (§10.7): a resume replays the history up to the halting call,
   which is the frontier (it is sent again with the same `callId`), and re-acquires the scopes
   open at that point (§5.1). A resource that cannot be re-acquired makes the resume halt with
   `ResourceLost` again.
2. **Terminal errors**: every other uncaught error (an uncaught `BeforeEffect` error of an
   ordinary code, expression and flow errors included), and `stop` with outcome `failed`. A
   terminal error is **not resumable**. The runner first writes the outcome `failed` and the error
   to the run file, durably. For an uncaught error it then **unwinds**: every `finally` block and
   every scope `close` between the error and the entry flow runs, in order, and its calls are
   recorded like any call (§10.3). A resume of a `failed` run is refused (`RunFailed`, §10.7), so
   the records written during unwinding can never be taken for a continuation. An error raised
   during unwinding does not replace the run's error and does not freeze the run, whatever its
   code: it is written to the run log, and a halting one ends the unwinding. `stop` does not unwind
   (§4.1, §5.1).

`succeeded` is the end of the entry flow or `stop succeeded`. Only a `halted` run (or one whose
runner was interrupted) can be resumed (§10.7); a `succeeded` or `failed` one cannot. Whoever
wants a failed run done again starts a new run, which repeats the calls with new `callId`s.

### 4.4 Error code registry

All codes that a runner or a program can see, in one place. "Catchable" refers to §4.1 (a
`BeforeEffect` error of a non-halting code can be caught; "halting" codes never can). "Phase" is
when the error is raised: **load** (nothing runs), **run**, or **resume** (while a resumed run is
started or replayed). For a code listed here the registry decides the timing and whether the run
halts; a catalog that declares a different timing for the same code is not rejected, the
registry's value is used (§4).

| Code | Origin | Timing | Catchable | Phase |
|---|---|---|---|---|
| `TypeMismatch`, `NullValue`, `Overflow`, `DivideByZero`, `IndexOutOfRange`, `KeyNotFound`, `FormatError`, `InvalidArgument` | expressions (expressions.md §5); `InvalidArgument` is also a server framework code | BeforeEffect | yes | run (a literal that is wrong is also a load-time error where stated) |
| `LoopLimitExceeded` | runner: a loop would exceed `max` | BeforeEffect | no (terminal) | run |
| `AdapterUnmapped` | runner: a call's arguments cannot be mapped to the bound tool (catalog-and-binding.md §2.2) | BeforeEffect | no (terminal) | run |
| `Flow.<Name>`, and source codes `pad.<module>.<ErrorName>`, `uipath.<TypeName>` raised by a `throw` | `throw` | BeforeEffect | yes | run |
| capability codes declared in the catalog (`FileNotFound`, `pad.scripting.RunPythonScriptError`, ...) | server | as the bound tool's catalog declares | BeforeEffect: yes; MaybeAfterEffect: only with `maybeAfterEffect` | run |
| `ElementNotFound`, `ElementWaitTimeout`, `ElementDisabled` | UI tool (ui.md §8.1) | BeforeEffect | yes | run |
| `FocusLost`, `ElementAmbiguous` | UI tool: a safety refusal (ui.md §8.1) | BeforeEffect | no (terminal) | run |
| `AppNotFound`, `LaunchFailed` | UI tool: domain codes of the launch (ui.md §5.6) | BeforeEffect | yes | run |
| `LaunchDenied`, `CloseDenied` | UI tool: the environment permits no such launch or close (ui.md §5.6, §5.8) | BeforeEffect | no (terminal) | run |
| `CloseTimeout`, `ProcessExitedEarly` | UI tool: the window is still there after the close wait; the launched process died during the settle wait (ui.md §5.6, §5.8) | MaybeAfterEffect | only with `maybeAfterEffect` | run |
| `PreconditionChanged`, `Cancelled` | server framework codes; the runner also raises `Cancelled` when a polling UI tool does not answer within its bound (ui.md §5.4) | BeforeEffect | yes | run |
| `UnsupportedStatement` | runner: the program contains `unsupported` | n/a | no | load |
| `UnsupportedVersion` | runner: a document version it does not implement | n/a | no | load |
| `SecretUnavailable` (reasons `NoSuchId`, `NoSuchVersion`, `KeyUnavailable`, `DecryptFailed`, `NotAllowedHere`) | runner: secrets.md §4 | BeforeEffect | no (halting) | load, or run when a version is pruned or the store is replaced mid-run |
| `OutcomeUnknown` | server: the effect may have happened and could not be reconciled | MaybeAfterEffect | no (halting) | run |
| `InFlight` | server: the same `callId` is still running | BeforeEffect | no (halting) | run |
| `ExpectAlreadyTrueLimit` | runner: more calls than the configured limit ended `ExpectAlreadyTrue` (ui.md §8.2); raised after the call that exceeded it, which was made | MaybeAfterEffect | no (halting) | run |
| `IdempotencyKeyReused` | server: `callId` reused with different arguments | BeforeEffect | no (halting) | run |
| `VerificationFailed` | server: the effect was checked and is wrong | MaybeAfterEffect | no (halting) | run |
| `InternalError` | server or runner bug | as reported | no (halting) | run |
| `HandleInvalid` | runner or server: a handle is not valid (catalog-and-binding.md §5) | BeforeEffect | no (halting) | run |
| `AppliedNoResult` | server: the call was resolved as applied but no result is recorded or rebuildable; the exit is to resolve it with a result and resume, which re-sends the call under the same `callId` | BeforeEffect | no (halting) | run, resume |
| `JournalWriteFailed` | server: the journal could not make the call's `Started` record durable (write failure, no space); nothing was applied; after the cause is fixed a resume re-sends the call under the same `callId` | BeforeEffect | no (halting) | run, resume |
| `ResourceLocked` | server: a lock or process of a lost session cannot be cleared when a session is recreated (§5.1) | BeforeEffect | no (halting) | run, resume |
| `ResourceLost` | server: the session of a resource is gone and cannot be recreated (§5.1), also when a resume re-acquires it | BeforeEffect | no (halting) | run, resume |
| `ResumeRefused` (reasons in the order of §10.7: `RunCompleted`, `RunFailed`, `RunFileMissing`, `ProgramChanged`, `BindingChanged`, `InputsChanged`, `KeyUnavailable`, `L0Server`, `JournalMismatch`, `TzdbMismatch`, `HistoryMissing`, `HistoryUnreadable`, `HistoryCorrupt`, `Diverged`) | runner: §10.7 | n/a | no (halting) | resume (`JournalMismatch` also at a reconnect) |
| `ResumeExpired` | runner: the resume deadline has passed, or the run was abandoned (§10.6, §10.8); checked also before each live call with a `callId` of a resumed run | n/a (nothing is sent) | no (halting) | resume |

On a call with an adapter (catalog-and-binding.md §2.2) the error value carries two extra
fields beside §4's shape, both for display and the run history — handler matching uses `code`
only: `toolCode`, the tool's code before the mapping (present only when the code was mapped; a
passthrough code carries none), and, on a fan-out call (§5.2), `fanOut: {"index": k, "count": n}`
(the failing element and the element count).

`AdapterUnmapped` is terminal and uncatchable like `LoopLimitExceeded` (§4.1): no arm matches it,
not even `"*"` and not an arm that names it; `retry` never retries it; the run ends `failed`
(§4.3, terminal), and `finally` blocks and scope closes run while it unwinds. A `catch` arm or a
`retry` `on` list that names `AdapterUnmapped` is a load-time error (§9). It is listed in
`data/halting-codes.json` under `uncatchableTerminal`.

Load-time violations that are not run errors (undeclared variable, shadowing, cycle in the call
graph, and so on, §9) are reported as a list and nothing runs; they have no code in this
registry.

## 5. Capability calls

```json
{ "kind": "call", "capability": "fs.copy_file",
  "args": { "source": { "var": "input" }, "destination": "archive", "ifExists": "AddSequentialSuffix" },
  "into": "copied", "bind": { "dest": "destination" } }
```

- `capability` is a catalog id. Capability names start in the source namespace (`pad.*`,
  `uipath.*`) and move to a common name (`fs.copy_file`) once PAD and UiPath are known to mean the
  same thing; `ui.<app>.<procedure>` names a typed UI procedure of one application.
- `args` maps the capability's parameter names to expressions. Load time checks: every name exists
  in the source catalog's `inputSchema`, every required parameter is given (§9 A3 states what that
  means for a call with an adapter), the static types fit
  (catalog-and-binding.md §3). **`callId` MUST NOT appear in `args`**: the runner supplies it.
  The same holds for `expect` (ui.md §5.1): the runner supplies it for a UI tool whose catalog
  declares it. The same holds for `allow` and `ownPids` (ui.md §5.1): the runner supplies them
  for the application tools that declare them.
- An argument may be a `$ui` literal (a screen or element of the UI selectors file, ui.md §3.1).
  A call of a capability with `implicitTarget: true` carries a `uiContext` (`{"$ui": ...}`)
  beside `args` (ui.md §4).
- `into` stores the whole result record (without `verification`); `bind` maps a variable to one
  field of the result. Both are optional. For a call with an adapter the result record is exactly
  the adapter's `result` fields (catalog-and-binding.md §2.2); with `fanOut` each field is a list
  (§5.2).
- The runner, for each call: (1) evaluates `args`; (2) maps them through the adapter to tool
  arguments (catalog-and-binding.md §2.2; without an adapter the names are already the tool's)
  and encodes them for the wire (catalog-and-binding.md §3); (3) adds `callId` iff the bound
  tool's catalog says `requiresCallId`; (4) calls the bound tool — one call, or one call per
  element for a fan-out adapter (§5.2); (5) on success, records `verification` in the run log,
  decodes the result and maps it through the adapter; on failure, raises the error with the timing
  the tool's catalog declares (a registry code: the registry's, §4.4), its code mapped to the
  source namespace (§2.2 of catalog-and-binding.md).
- `verification.status = Unverifiable` does not stop the run; the run log records the
  `reasonCode`. A runner MAY offer a policy to halt on `ObserverFailed`. `VerificationFailed` halts.
- Capabilities in the reserved namespace `flow.*` are implemented by the runner itself and need
  no binding. They are ReadOnly and need no `callId`. v0 defines two. Both are
  non-deterministic, so their results are **recorded in the run history** (§10) and a resumed run
  returns the recorded value:
  - `flow.now`: arguments `{ "timeZone"?: string }` (an IANA time zone id; default `"UTC"`);
    result `{ "now": datetime }`, the current instant with the UTC offset the zone has at that
    instant (offset `Z` for UTC). There is no "machine local time": a converter that needs local
    time passes the zone explicitly.
  - `flow.random`: arguments `{ "min": int, "max": int }`, result `{ "value": int }`, uniformly
    distributed over the inclusive range; `min > max` is `InvalidArgument`. The generator is not
    specified (a value is never reproduced from a seed; it is replayed from the history).
  Time and randomness are capabilities, not expression functions, because expressions are pure.

### 5.1 Resources and `scope`

Some flows work with something that lives across several calls: a workbook that stays open while
rows are added, a browser window, a database transaction. A **resource** is such a thing, named by
the program and held by a server for the duration of a `scope`.

```json
{ "kind": "scope",
  "resource": { "name": "wb1", "kind": "office.workbook" },
  "open":  { "capability": "office.excel_open",  "args": { "path": { "var": "path" } } },
  "close": { "capability": "office.excel_close", "args": { "workbook": { "$resource": "wb1" }, "save": false } },
  "body": [
    { "kind": "call", "capability": "office.excel_append_row",
      "args": { "workbook": { "$resource": "wb1" }, "row": { "var": "r" } } } ] }
```

- `resource.name` is unique in the program (load time); `resource.kind` is a lowercase dotted
  identifier. `{"$resource": "wb1"}` is an expression of type `resource:office.workbook`. It is
  valid **only** inside the `body` of the scope that declares `wb1` and **only** as a direct
  argument of a capability call (not stored in a variable, not passed to a sub-flow, not inside an
  operator: load-time errors). The scope is therefore lexical and the resource cannot escape it.
- Execution: (1) the `open` call runs; it must be a catalog action that `acquires` the resource
  kind; (2) the body runs; (3) the `close` call runs whenever the scope is left **except when the run freezes or
  stops**: by normal completion, by an error that a handler stops or that is terminal (§4.3), or
  by `break`, `continue`, `return`. If the scope is left by an error and `close` also fails, the
  original error propagates and the close error is written to the run log; if the scope was left
  normally, the close error propagates. The `close` call must be a catalog action that `releases`
  the kind. When the run **freezes** on a halting error (§4.3) or ends by `stop`, the runner does
  **not** run the program's `close`: the resource is left as it is, the run (if halted) can be
  resumed and the scope is re-acquired then. The server discards the session when the run ends and
  MUST NOT save anything on such an implicit release.
- "Close without saving", "save", and "save as another file" are therefore just different
  `close` arguments (`{"save": false}`, `{"save": true}`, `{"saveAs": "..."}`): a converter maps
  PAD `Close Excel` (store document / don't store / save as) and UiPath `ExcelApplicationScope` to
  these. The edits made through the resource are visible to other programs only after a `close`
  that saves.
- On the wire the runner passes `{"resource": {"run": "<runId>", "kind": "...", "name": "wb1"}}`
  for a `$resource` value. The server keys its session by (`run`, `name`), so the reference is
  stable across a restart of the **runner** and opaque to the program.
- **Idempotency.** A resource-taking call that is not idempotent is allowed (unlike a handle). The
  resource descriptor `{"$resource": {"kind", "name"}}` is part of the call fingerprint
  (catalog-and-binding.md section "Idempotency"), because the same arguments against a different
  resource are a different call. The session itself is not part of the fingerprint.
- **`open` is ensure-session.** An action that `acquires` a resource kind is idempotent by
  construction: it has no `callId` (`requiresCallId: false`) and no journal row. Its meaning is
  "ensure that the session (`run`, `name`) exists": it returns the live session if there is one
  (it never creates a second Excel or browser); otherwise it creates it; and if the session is gone
  because the server restarted, it recreates it only when the catalog declares
  `"reacquirable": true` (the resource holds no state that earlier calls of the scope produced and
  that is not already durable, e.g. a workbook whose edits each call saves, or a stateless
  browser window), and otherwise fails with `ResourceLost`. A catalog whose `acquires` action is
  not `safety.idempotent: true` with `requiresCallId: false` is invalid (§9, 9).
- **What `open` may do.** Because an ensure-session `open` may run again (a
  re-acquire creates the session again), its effects other than creating the session MUST be
  idempotent, and a server declares `reacquirable: true` only if that holds: opening must not run
  macros (no Excel `Auto_Open` / `Workbook_Open`, events disabled), must not perform a request
  with effects (a browser start URL is a plain GET or `about:blank`), and must not create
  persistent artifacts other than lock files (no create-if-missing of a user file, no sequential
  suffix names); otherwise the action is `reacquirable: false`. After a **server** restart a
  process or lock of the lost session (an Excel instance, a browser profile lock, a `~$` owner
  file) may survive. A server that declares `reacquirable: true` MUST bind the processes of a
  session to its own lifetime and reap or take over such leftovers before recreating the session;
  a leftover it cannot clear (a lock held by a live foreign process) is the error `ResourceLocked`
  (BeforeEffect, halting), never a silent read-only session.
- **Resume.** A resumed run replays the history without calling servers (§10), so a session may
  have to exist again before the first live call (a run frozen by a halting error, §4.3, left its
  sessions as they were). At the frontier the runner **re-acquires**, outermost first, every scope
  whose **body** contains the frontier position, by sending the scope's `open` call again with the
  arguments **as they were evaluated when the scope was entered during replay** (not evaluated
  again in the frontier's environment, where variables may have changed), as a plain
  ensure-session call: **no `callId`, no history record, not a replayed call**. A scope whose
  `close` call (`….r`) is the frontier is **not** re-acquired: the `close` is sent with its
  `callId`; the server answers from its journal if the row is `Finished`, else with `ResourceLost`
  if the session is gone. (Re-acquiring first would create a session that the journalled `close`
  never closes.) A scope that is already closed at the frontier is not open and is not
  re-acquired. If the session still exists (only the runner restarted) it is simply
  reused, whatever `reacquirable` says. If the server lost it and `reacquirable` is `false` (e.g. a
  workbook edited in memory until `close`), the call fails with `ResourceLost` and the run halts
  again: a run interrupted inside such a scope after a server restart cannot continue; start a new
  run.
- A server that restarts during a run loses its sessions: the next call that uses one fails with
  `ResourceLost` (BeforeEffect, halting).

### 5.2 Fan-out

An adapter with `fanOut` (catalog-and-binding.md §2.2) expands one call into one tool call per
element of the named source argument, in order; the tool still causes one effect per call. A list
runs once per element; any other value runs once; an empty list runs zero times (each result field
is `[]`, no error). An omitted fan-out argument behaves like an empty list when its entry has no
`ifAbsent`; with `ifAbsent`, the default value expands. Element `k` (0-based) is a call of its own, at the statement's position plus
`#k` (`main.3#2`; inside a retry `main.4[1].0#2`), with its own `callId` (§7). `fanOut` names a
single argument; two lists need a `forEach`.

The runner maps **all** elements before sending the first one: when element `k` does not map,
nothing is sent and the call raises `AdapterUnmapped`. Elements run in order and the first failure
stops the expansion (later elements are not called). The program sees that element's error — its
code mapped (§2.2 of catalog-and-binding.md), its timing kept — at position `…#k`, with
`fanOut: {"index": k, "count": n}` beside `toolCode` (§4.4); no `bind`/`into` happens. A `catch`
arm matches it by its timing as usual (a `BeforeEffect` failure is caught by a `*` arm); a `retry`
never retries past the first element of a non-idempotent tool (§4.2). Uncaught, the ordinary rules
apply (a `BeforeEffect` error ends the run `failed`; a `MaybeAfterEffect` or halting error
freezes it, §4.3).

```json
{ "kind": "callFlow", "flow": "send_report", "args": { "to": { "var": "owner" } }, "bind": { "wasSent": "sent" } }
```

`args` keys are the callee's `params` (all required unless the param has `init`); `bind` maps a
caller variable to a callee output. The call graph of `callFlow` MUST be acyclic (load time). A
UI procedure is **not** a sub-flow: it is a capability (`ui.<app>.<proc>`) and runs inside its
server.

## 7. Call identity (`callId`)

The runner derives `callId` deterministically, so that a resumed run (same `runId`) sends the
same `callId` for the same call and a server can return the recorded result instead of repeating
the effect.

```
callId    = runId "/" position
runId     = "r-" ULID                       ; 26 characters, made by the runner when the run starts;
                                            ; a resume passes the same runId
position  = flow-name *step
step      = "." stmt-index [ selector ]
selector  = "[" iteration "]"               ; forEach / forRange / while iteration, retry attempt
          / ".t" / ".e"                      ; if: then / else branch
          / ".b" / ".c" arm-index / ".f"     ; try: body / catch arm / finally
          / ".b" / ".o" / ".r"               ; scope: body / open call / close call
          / ":" flow-name                    ; callFlow: the callee's body follows
          / "#" index                        ; fan-out element (§5.2), 0-based
stmt-index, iteration, arm-index, index = 0-based decimal
flow-name written with the escaping below
```

- Examples: `r-01JD3Q8M5Z7Y2K4V6W8X0A1B2C/main.3[2].1` (statement 3 of `main` is a loop; its third
  iteration; statement 1 of the body). `.../main.5:send_report.0` (statement 5 calls
  `send_report`; its statement 0). `.../main.4.b.1[3].0` (statement 4 is a `try`; statement 1 of
  its body is a loop).
- Flow names: every UTF-8 byte outside `[A-Za-z0-9_-]` is written as `%XX` with **uppercase**
  hex digits. The encoded position is ASCII.
- If the whole `callId` exceeds 200 characters, the position is replaced by `~` followed by the
  first 32 hex digits (lowercase) of the SHA-256 of the **encoded ASCII** position string; the
  runner logs the full position.
- The `open` and `close` calls of a `scope` have the positions `…<stmt>.o` and `…<stmt>.r`; the
  statements of its body `…<stmt>.b.<i>`. The `open` action is idempotent (§5.1), so it carries no
  `callId`; a re-acquire on resume is not a replayed call and has no position of its own.
- A fan-out call (§5.2) sends one tool call per element; element `k` has the statement's position
  plus `"#" k` (`main.3#2`). The `callId` rule is unchanged (`callId = runId "/" position`). A
  call without fan-out has no `#` suffix. Flow names escape every byte outside `[A-Za-z0-9_-]`,
  so `#` cannot collide with a flow name; the 200-character rule applies as is.
- The **static position** used by the UI expectations file is this position before `~`
  shortening, without the run id and without `[n]` iteration/attempt selectors and `#k` fan-out
  suffixes (ui.md §6).
- Uniqueness within a run follows from the structure: a statement runs more than once only inside
  a loop or a `retry`, and each repetition adds its index. (There is no `goto`.)
- An automatic re-send of the **same** call by the runner (a transport retry) keeps the `callId`.
- Clients other than a runner (an agent calling a tool directly) may send any opaque `callId` of
  1–200 printable ASCII characters (0x21–0x7E); they SHOULD use at least 122 random bits (UUIDv4,
  ULID).
- Resume is allowed only with the same program, binding and inputs, and works by **replaying a
  durable run history**, not by executing the program again from the start (§10). The identity
  checks are:
  - program hash = SHA-256 of the RFC 8785 (JCS) canonical form of the parsed program document
    (so line endings and formatting do not matter);
  - binding hash = the same over the parsed binding document **without its `secrets` member**
    (rotating a secret must not block a resume, secrets.md section 3);
  - inputs: HMAC-SHA-256 (with the runner's own secret key) of the JCS form of the inputs record,
    because inputs may be sensitive.
  All three are recorded in the run file at run start (the HMAC key is the runner's history key
  bundle, §10.2; `inputsKeyId` names it). A mismatch is `ResumeRefused` with reason
  `ProgramChanged`, `BindingChanged` or `InputsChanged`. A changed statement list shifts
  positions, which is why the program hash is part of the condition.

## 8. Unsupported actions and the conversion report

- A converter MUST NOT drop a source action silently. An action it cannot convert becomes an
  `unsupported` statement in place (`tool`, `action`, `reason`, optionally `raw` source text with
  secrets removed) and an entry in the conversion report.
- A runner MUST reject, at load time, a program that contains any `unsupported` statement
  (`UnsupportedStatement`, with every position listed). This keeps "converted with gaps" visible
  and never half-executed.
- The conversion report (`<program>.report.json`; conversion-report.md) lists per source
  action: position, status (`converted` / `approximated` / `unsupported`), and notes such as an
  inferred loop limit, a numeric type change, or a secret that must be provisioned
  (`truestep secret set <id>`).

## 9. Load-time checks

A runner MUST perform all of these before running anything, and report all violations, not only
the first:

1. The program, the binding and the catalogs validate against their schemas; versions supported.
2. No `unsupported` statement.
3. Every capability is in a catalog and bound in the binding (except `flow.*`); the binding's
   safety class is not weaker than the bound tool catalog's (catalog-and-binding.md §2.1); every
   bound server is pinned.
4. Arguments: names, required parameters, no `callId`, static types (catalog-and-binding.md §3).
5. Variables: declared once, no shadowing, types consistent; `inputs` never assigned.
6. `break`/`continue` inside a loop; `callFlow` targets exist, arguments match, graph acyclic.
7. Every `$secret` reference resolves in the binding's secret store and decrypts (secrets.md §5);
   secrets flow only into parameters typed `secret`.
8. Handles flow only to capabilities of the server that produced their kind
   (catalog-and-binding.md §5).
9. `rethrow` only inside a catch arm; `break`, `continue`, `return`, `rethrow` not directly in a
   `finally`; `$resource` references only inside their `scope` body and only as direct call
   arguments; resource names unique; a scope's `open` acquires and its `close` releases the
   declared kind (catalog-and-binding.md §5); a resource-typed parameter receives only a
   resource of that kind; every catalog action that `acquires` a resource kind has
   `safety.idempotent: true` and `requiresCallId: false`.
10. A secret flows to a server only if the binding gives that server `secretStore: true`
    (secrets.md §4).
11. No `catch` arm and no `retry` `on` list names `LoopLimitExceeded` or `AdapterUnmapped`
    (§4.1, §4.4).
12. Literal formats: a literal `format` argument of `toString` / `parseDateTime` is checked
    against the grammar of expressions.md §4.4; a literal that is not valid is a load-time error
    (a non-literal format is checked at run time: `FormatError`). `$number` and `$int` literals have at most
    29 significant digits and lie within the `decimal` range.
13. UI companion files: checks U1 to U7 of ui.md §11 (files validate and match the binding's
    hashes; `$ui` and `uiContext` resolve; the expectations match the program by content;
    `expect`-capable tools declare it; implicit-target calls have a `uiContext`; a launch
    allowlist covers each application launch; a report).

### 9.1 Binding-adapter checks (A1–A12)

Each check is a refusal unless noted; an `any`-typed value is checked at run time by the same
rules. A9 is a warning (a strict mode refuses); A12 is a report (a verified-only mode refuses).

| # | Check | Fails |
|---|---|---|
| A1 | the binding and the adapter files validate against their schemas; each adapter file's SHA-256 matches the binding | refuse |
| A2 | every used capability has an adapter (or binds identically), and its `tool` is in the pinned tool catalog of the bound server | refuse |
| A3 | coverage (catalog-and-binding.md §2.2): each source argument read or ignored, exactly one of the two; every required tool argument produced; no tool argument produced that the tool has not; `callId`, `expect`, `allow` and `ownPids` never produced (the runner supplies them). **Per call site**: when a plain `from` without `ifAbsent` reads a source argument for a required tool argument, the `call`'s `args` writes that source argument | refuse |
| A4 | types: a `from`'s source type against the tool type, `map` values inside the tool's enums, a `const` against the tool schema, an `expr`'s static type | refuse |
| A5 | literal arguments run through `map`/`ignore.when`/`asList` (`AdapterUnmapped` early) | refuse |
| A6 | results: each `result` field declared in the source catalog's `outputSchema`, each `from` a required field of the tool's `outputSchema`. Every field the program `bind`s, and every field it reads by a literal name from an `into` record (`record.get`), is produced by `result` | refuse |
| A7 | errors: every domain code of the tool goes through `map` or `otherwise` (`otherwise` alone satisfies this). Every mapping target declared in the source catalog's `errors` of that capability | refuse |
| A8 | a `catch` arm or `retry.on` code is declared in some catalog, a catchable registry code, or raised by the program's `throw`. `AdapterUnmapped` cannot be written (like `LoopLimitExceeded`) | refuse |
| A9 | unreachable handler: an arm or `retry.on` code that no call in its body can raise under this binding (and no `throw` raises) | **warn** |
| A10 | safety: the binding's `safety` is not weaker than the tool catalog's. Environment policies ("no `Destructive` here") are judged on the effective class | refuse |
| A11 | fan-out: `fanOut` names a source argument, the receiving tool argument is scalar, the source argument's type is `any` | refuse |
| A12 | the count of calls that use `provenance: guessed` adapters | report |

## 10. Run file, run history and resume

A run that may be resumed keeps two durable files, local to the runner, in a `runs/` directory
under the runner's state directory:

- the **run file** `runs/<runId>.json`: what identifies the run (below);
- the **run history** `runs/<runId>.history.jsonl`: an append-only log of every input of the run
  that is not a pure function of the program and its inputs.

Resume is a **deterministic replay**: the runner executes the program again from the start, and
every capability call that has a history entry gets its outcome from the history, without calling
the server. From the first call that has no entry (the **frontier**) calls are live again.

The non-deterministic inputs are exactly the capability calls (servers, and `flow.now` and
`flow.random`). Expressions are pure and the inputs are fixed by the identity check (§7), so the
history is sufficient. It includes the results of **ReadOnly** calls: a branch that depended on
what a read saw earlier takes the same branch on resume.

### 10.1 Run file

JSON, written (and made durable, with its directory) before the first capability call, under an
exclusive OS lock that the runner holds while the run executes. Members: `runId`, `programHash`,
`bindingHash`, `inputsHmac` and `inputsKeyId` (§7), `startedAt`, `maxSkewMs` (§10.6), `journals`
(for each bound server of level L1 or higher, the journal identifier the server reported at
`initialize`), `minRetentionDays` (the smallest retention any bound server reported), `tzdbVersion`
(the version of the bundled time zone database, expressions.md §4.4), and the run `outcome` and
final error when the run ended.

### 10.2 History format

UTF-8 text, one record per line: `<JSON>` TAB `<CRC-32 as 8 lowercase hex digits>` LF, the CRC
(IEEE 802.3, as in zlib `crc32`) taken over the UTF-8 bytes of the JSON. The JSON has no raw TAB
or LF. The file is readable only by the user that runs the runner. Records have a dense `seq`
from 0:

```json
{ "t": "header", "seq": 0, "format": "truestep-history/1", "runId": "r-01JD..." }
{ "t": "call", "seq": 1, "pos": "main.3[0].0", "cap": "mail.send", "fp": "<hex>", "keyId": "01JD...",
  "error": { "code": "ConnectionRefused", "timing": "BeforeEffect", "enc": "<base64>" } }
{ "t": "call", "seq": 2, "pos": "main.3[1].0", "cap": "mail.send", "fp": "<hex>",
  "keyId": "01JD...", "ok": { "resultHmac": "<hex>", "enc": "<base64>" } }
{ "t": "call", "seq": 3, "pos": "main.4", "cap": "flow.now", "fp": "<hex>",
  "keyId": "01JD...", "ok": { "resultHmac": "<hex>", "enc": "<base64>" } }
```

The attempts of a `retry` have their own positions (`[0]` before `[1]`, §7), so seq 1 is attempt 0
and seq 2 is attempt 1. `flow.now` and `flow.random` are recorded like any call, with their
position.

- `pos` is the encoded position (§7). `fp` is the call fingerprint: HMAC-SHA-256, with the history
  HMAC key (below), over the JCS (RFC 8785) form of the encoded arguments, with `callId` removed,
  secrets replaced by their id and resource references by their descriptor. `resultHmac` is the
  same HMAC over the decoded result.
- `enc` is the result (or, for an error, `{message, ...}` of the error beyond `code` and
  `timing`), as the JCS form in UTF-8, **encrypted**: AES-256-GCM with a random 96-bit nonce,
  stored as base64 of `nonce ‖ ciphertext ‖ tag`. The associated data is the UTF-8 of
  `truestep-history/v1` NUL `runId` NUL `pos` NUL `cap` NUL `fp` NUL `keyId`, so a record cannot be
  moved to another position or run. `result` is the decoded result the program sees (without
  `verification`).
- **Adapted calls.** Each fan-out element (§5.2) is one `call` record at its `…#k` position (the
  first record-less position may be mid-expansion). For a call with an adapter: `cap` is the
  capability the program wrote; `fp` fingerprints the mapped **tool** arguments (what is actually
  sent); `ok` holds the decoded **tool** result before the mapping (a replay re-applies the
  mapping — pure, and pinned by the binding hash — and rebuilds the fan-out lists); `error` holds
  the mapped code and timing the program saw (so a replay matches handlers the same way), with
  `toolCode` and `fanOut` inside `enc` (§4.4).
- **Every record that has `enc`, `fp` or `resultHmac` carries `keyId`** (an error record too).
  On resume `fp` and `resultHmac` are recomputed with the key of the **record's** `keyId`, not the
  current key, so a key rotation between the run and its resume never makes a replay `Diverged`.
  `inputsHmac` (§7) is the HMAC under the `truestep-history/v1 hmac` subkey of the key named by
  `inputsKeyId`.
- **Keys.** The runner has a key bundle: one 256-bit random master key per (machine, user) with a
  `keyId` (ULID), protected like the secret-store key (secrets.md §5; own file `runner-keys.json`,
  DPAPI entropy `truestep-runner-key/v1`). The HMAC key is derived from it with HKDF-SHA-256 (empty salt, `info` =
  `truestep-history/v1 hmac`, 32 bytes). The AEAD key is derived **per run**: `info` =
  `truestep-history/v1 aead` NUL `runId`. With a random 96-bit nonce this keeps the number of
  encryptions under one AEAD key far below the 2^32 bound of NIST SP 800-38D; a runner MUST NOT
  write more than 2^32 records for one run. Keys may be rotated; every record names its `keyId`, and old keys stay readable while a
  run needs them. A key that is lost or unreadable makes the history `HistoryUnreadable`.
- The history is encrypted at rest because it contains the data the flow handles, including the
  results of reads. It is not a secret store: it never contains secrets (results never do,
  catalog-and-binding.md "Gaps", item 7).

### 10.3 What is recorded

The history is created (with its header, and with its directory) **before the first capability
call**, so that a missing history is always an error (§10.7). A record is written for every
capability call that completes successfully (also one whose result the program does not use: a
call without `into` or `bind` is recorded too, or the next record would lie after a frontier),
and for an error only under this single rule:

> An error is recorded **iff some handler stops its propagation**: a `catch` arm at **any
> level** (including an arm in a calling flow, across sub-flow calls) that matches the error
> (code, and timing as §4.1 requires), or a `retry` that runs another attempt. The last attempt
> of a `retry` is recorded too when an enclosing `catch` arm will stop it.

The runner knows this before it writes, because handler matching is deterministic. **An error
that ends the run is not recorded**: one that no handler stops, whether it is terminal (the run
is `failed`, §4.3) or halting (the run is `halted`; the codes of §4.1, and any `MaybeAfterEffect`
error without a matching `maybeAfterEffect` arm), whatever its code. Such an error is kept in the
run file only. The `finally` and `close` calls that run while a terminal error unwinds are
ordinary calls and are recorded; that is harmless, because a `failed` run is not resumable. A
halting error freezes the run, so nothing is recorded after it.
Example: in `try { retry(max 2, on [ConnectionRefused]) { mail.send(primary) } } catch BeforeEffect
{ mail.send(backup) }`, the errors of attempts `[0]` and `[1]` are both recorded, before the
`catch` arm runs. A call whose position has no record is, on resume, the frontier: it is executed
live with the same `callId`, and the server decides (a result it recorded, or a reconcile of an
unknown outcome). So a run halted by `OutcomeUnknown` is not replayed into the same halt: its call
is sent again. A run `failed` by a terminal error such as `ConnectionRefused` is not resumed
(§4.3); start a new run.

### 10.4 Writing

For each capability call the runner (1) evaluates and encodes the arguments, (2) sends the call
(a server call), (3) appends the record (if it is to be recorded) and flushes it to stable storage
(fsync; the file and its directory were made durable before the first call), and only then (4)
stores the result in a variable, takes a branch or raises the error. A record is therefore on
disk before anything depends on it. If the runner stops between (2) and (3) the call has no
record and is the frontier on resume. Appends are made under the run file's OS lock.

A last line that does not end with LF, or that ends with LF but whose CRC does not match, is a
torn write: it is
ignored, and the runner **truncates the file to the end of the last good line before appending**
(otherwise the next record would be joined to the torn line). A bad record in the middle, a gap in
`seq` or a CRC mismatch before the last line is corruption (`HistoryCorrupt`). A history cut off
at a line boundary (a restored copy) is not detected.

### 10.5 Replay

After the checks of §10.7 the runner executes the program from the start in **replay mode**:

- a call whose position has a record is **not sent**. The runner compares the capability name,
  the record kind and `fp` with its own; a difference is `ResumeRefused(Diverged)`. Otherwise the
  recorded result (after decrypting it and checking `resultHmac`) is returned, or the recorded
  error is raised, so `retry` and `try` take the same path as in the original run. A replayed
  `retry` attempt does not wait `delayMs`; `wait` does not wait; `log` writes nothing;
  `flow.now` and `flow.random` return the recorded values.
- the **frontier** ends replay. Scopes whose body contains the frontier are re-acquired first,
  outermost first (§5.1); a scope whose `close` is the frontier is not. Calls from then on are executed live and recorded.
- a history that continues after the frontier, or records that are not all used when the program
  ends, are `ResumeRefused(Diverged)`. (A frozen run, §4.3, wrote nothing after its halting call,
  so a correct history never continues after the frontier.)
- a runner MAY re-execute a replayed ReadOnly call live as a check; a different `resultHmac` is
  `Diverged`. The recorded value is never replaced.

### 10.6 Deadline

`resumeDeadline = startedAt + minRetentionDays − margin`, with `margin = min(1 day,
minRetentionDays / 7)`: the time until which the servers still keep the journal rows of the run
(the runner lowers `minRetentionDays` if a later `initialize` reports less). The time used is the
runner's **wall clock plus `max(0, largest skew seen)`**, where `skew = server now − runner wall
clock` is observed at every `initialize` and result and kept in the run file as `maxSkewMs`.
Replayed `flow.now` values are never used for it.

It is checked at the start of a resume **and before every live call that has a `callId` (a
non-idempotent call) in a resumed run**; if it has passed, the call is not sent and the run stops
with `ResumeExpired`. (Otherwise the journal row of a call that was sent before the crash could
have expired and the call would run a second time.)

### 10.7 When a run can be resumed

A resume is allowed for a run that was interrupted (the runner stopped) or `halted` (frozen,
§4.3). It is refused for a run that `succeeded`, that `failed` (a terminal error, §4.3), or was
abandoned past its deadline (§10.8), and for any
run that has a Level-0 server (`L0Server`: a Level-0 runtime does not resume; a new run repeats
everything with new `callId`s). Otherwise a resume takes the run file's lock (a run that is still
running keeps it, and nothing happens) and is checked in this **total order**; the first reason
that applies is reported, and nothing is sent before all of them have passed:

1. a completion summary exists (§10.8): `ResumeRefused(RunCompleted)` (succeeded),
   `ResumeRefused(RunFailed)` (failed) or `ResumeExpired` (abandoned); a run file whose
   `outcome` is `failed` (the summary not yet written): `RunFailed`;
2. no run file: `RunFileMissing`;
3. `ProgramChanged`, `BindingChanged`, `InputsChanged` (in this order; the hashes of §7), then
   `KeyUnavailable` (the key of `inputsHmac` is lost);
4. `L0Server`;
5. `JournalMismatch`: at **every** `initialize` (not only at the start of a resume; also on a
   reconnect or a server restart), the journal identifier of every bound server is compared
   with `journals` in the run file; a different or missing identifier stops the run, so that an
   emptied or replaced journal can never make a finished call run twice;
6. `TzdbMismatch`: the bundled tzdb version differs from `tzdbVersion`;
7. the deadline (§10.6): `ResumeExpired`;
8. the history, read completely before anything runs: `HistoryMissing` (a run file exists but
   the history does not), `HistoryUnreadable` (a key is lost), `HistoryCorrupt` (in this order);
9. `Diverged`, found during replay (replay sends nothing, so it is decided before any send).

All of these are `ResumeRefused` with that `reason`, except `ResumeExpired`. A refusal never
starts a new run implicitly. A **new** run whose `runId` already has a run file, a history or a
summary is refused to start; the runner never overwrites or reuses them. (A runner MAY also
refuse a new run whose `runId` prefix `<runId>/` already appears in a bound server's journal;
that check is runner-internal and not part of the conformance.) The way out of a refusal
is a new run, which repeats every call with new `callId`s; the refusal message lists the `callId`s
that the old run had finished and also those whose journal row is not closed (`Started`, `Unknown`,
`Resolved(Applied)`), so the operator sees what the new run repeats and which call may already have
taken effect.

### 10.8 Retention and completion

The history is kept only while the run can be resumed. When a run **succeeds**, **fails** (§4.3), or is
**abandoned** (not finished and past `resumeDeadline`; found by the runner at the start of any run
or resume, or by an explicit clean-up command, only for runs whose run file lock it can take), the
runner, in this order: (1) writes a small **completion summary** `runs/<runId>.summary.json`
durably (`runId`, `programHash`, result `succeeded`, `failed` or `abandoned`, time; no values); (2) deletes
the history; (3) deletes the run file. The summary is kept. If the runner stops in between, a
resume finds the summary first (§10.7, 1), and the next clean-up removes what is left of that
`runId`. A run that is `halted` or interrupted and has not passed its deadline keeps both files.
