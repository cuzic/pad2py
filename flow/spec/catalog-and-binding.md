# Capabilities: catalog and binding

Schemas: [`schema/catalog.schema.json`](schema/catalog.schema.json),
[`schema/binding.schema.json`](schema/binding.schema.json).

A program calls **capabilities** by name. A **catalog** describes what a capability is. A
**binding** says which MCP server tool implements it in one environment. Changing the binding
switches implementations without touching the program.

## 1. Catalog

A server generates its catalog from its action definitions (one definition per action; the MCP
tool, its schemas, annotations, error codes and catalog entry are all derived from it). The set of
catalogs is the list of capabilities of the specification. A catalog is **per server** (the file
`servers/catalog.json` is the catalog of the one F# file-system server); catalogs are not aggregated
into one document, and a binding names the catalog of each server it uses.

```json
{ "schemaVersion": 6,
  "unverifiableReasonCodes": [ { "code": "Declared", "meaning": "..." }, ... ],
  "actions": [
    { "id": "fs.copy_file",
      "description": "...",
      "safety": { "effect": "Destructive", "idempotent": false },
      "requiresCallId": true,
      "verification": { "verifiable": true, "how": "...", "reconcilable": true, "originalProvesNotApplied": true,
                        "timeoutMs": 30000, "settleMs": 0, "reasonCodes": ["ObserverFailed"] },
      "annotations": { "readOnlyHint": false, "destructiveHint": true, "idempotentHint": false, "openWorldHint": false },
      "inputSchema": { ... }, "outputSchema": { ... },
      "errors": [ { "code": "SourceNotFound", "timing": "BeforeEffect" }, ... ] } ] }
```

| Field | Rule |
|---|---|
| `unverifiableReasonCodes` (top level) | the reason codes an `Unverifiable` result can carry (`Declared`, `ObserverFailed`, `NoValidatedExpect`, `EffectNotDurable`, `HumanAttested`), each with a `meaning` |
| `verification.timeoutMs`, `settleMs`, `reasonCodes` | how long the verifier may take, how long it waits for the effect to settle, and the codes it can report (`ObserverFailed` when verifiable, `Declared` when not) |
| value types of `inputSchema`/`outputSchema` | besides `string`/`boolean`/enum: `Int` (`integer`, Int64 bounds, `x-flowir-type: int64`), `Decimal` (canonical string, `decimal`), `DateTime` (`date-time` string, `datetime`), `ListOf` (`array`), `Nullable` (`anyOf` the inner schema and `null`), `Secret` (`{"$secret": {id, version}}`, `secret`) |
| `safety.effect` | `ReadOnly` < `Additive` (only adds) < `Destructive` (may lose data). The **worst case** over all argument values |
| `safety.idempotent` | repeating with the same arguments has no further effect. Worst case |
| `requiresCallId` | true exactly when the worst case is not idempotent. Then `callId` is a required string parameter; otherwise passing one is `InvalidArgument`. Exception: a source catalog (§4a) declares `requiresCallId` but carries no `callId` parameter — it declares the shape only, and the entry is never called unbound |
| `verification` | `{verifiable: true, how, reconcilable, originalProvesNotApplied}` or `{verifiable: false, reason}`. Every action declares one |
| `annotations` | MCP hints derived from `safety`; informational. A runner never trusts a server's self-declared hints |
| `inputSchema` / `outputSchema` | JSON Schema; unknown arguments are rejected (`additionalProperties: false`). `outputSchema` contains `verification` |
| `errors` | every code the action can return, each `BeforeEffect` or `MaybeAfterEffect`, including the framework codes (`InvalidArgument`, `IdempotencyKeyReused`, `InFlight`, `OutcomeUnknown`, `PreconditionChanged`, `Cancelled`, `InternalError`, `VerificationFailed`, `HandleInvalid`, `ResourceLost`, `ResourceLocked`, `AppliedNoResult`, `JournalWriteFailed`; the halting ones are listed in `data/halting-codes.json`) |

**Result and errors on the wire.** A success has `structuredContent` matching `outputSchema`,
including `verification: {status: "Verified", evidence}` or
`{status: "Unverifiable", reasonCode, reason}` (`reasonCode`: `Declared`, `ObserverFailed`,
`NoValidatedExpect`, `EffectNotDurable`, `HumanAttested`). A failure has `isError: true`, no `structuredContent`, and
`{code, message}` in `_meta["flowir/error"]` and in the text content. An `OutcomeUnknown` adds, at the top level of the same object, `callId`, `tool`, `startedAt`, `cause`, `reason` and
(when a pre-state was recorded) `preSummary`; `evidence` holds only observed facts.

**Reason codes** (`reasonCode` of an `Unverifiable` result; the closed list):

| Code | Meaning |
|---|---|
| `Declared` | the action cannot be confirmed from here |
| `ObserverFailed` | the action is verifiable but the observation failed this time |
| `NoValidatedExpect` | a UI call without an approved Expect. Carries `expectState`: `none` (approved as "no expectation"), `proposed`, `rejected`, `absent` (no file or entry), `unattested` (an `expect` without `provenance`, ui.md §9.3). A server sets only `unattested`; the runner knows and reports the other states (ui.md §8.2) |
| `ExpectAlreadyTrue` | the Expect already held before the call (ui.md §7.2); the call was made, the sign proves nothing |
| `EffectNotDurable` | a recorded result of an effect that was not durable |
| `HumanAttested` | a person attested the effect; nothing was observed |

**Idempotency** (summary; the server side is specified with the call journal). With the same
`callId` and the same arguments a server returns the recorded result; with different arguments
`IdempotencyKeyReused`; while the first call runs `InFlight`; after a crash with unknown outcome
it reconciles through its `verify` (`Done` / `NotSent` / `OutcomeUnknown`). Arguments are
compared by a keyed fingerprint (HMAC-SHA256 of the canonical JSON, RFC 8785, with `callId`
removed, secrets replaced by their id and resource references replaced by their descriptor
`{"$resource": {"kind", "name"}}`); argument values are never stored. The runner also records
every call outcome, including BeforeEffect failures that a server does not journal, in its own
run history (program.md §10), which is what makes a resume a replay.

UI procedures (`ui.<app>.<proc>`) use the same catalog shape plus `app` and
`expect: {stage, conditions}`. **Exception: the generic UI tools** (`ui.<verb>`, server `ui`, used
for converted flows; ui.md §5) have no `app` and no `expect: {stage, conditions}`. They declare
`expectKinds` instead; the approval stage travels in the call's `expect.provenance` and the
caller is the gate.

### Gaps of the current catalog (`schemaVersion` 6) — to close in the next catalog version

1. No server identity: the catalog does not say which server/version produced it. Add
   `server: {name, version}` at top level so a binding can check that a catalog belongs to the
   pinned server.
2. `x-flowir-type` is the only link to flowir types and only `path` exists. Add `secret`,
   `datetime`, `table`, `bytes`, `connection`, `handle:<kind>` (§3).
3. No per-action `version` / `preVersion`: needed to detect that a recorded call was made by an
   incompatible implementation.
4. Capability names: the current fs server uses common names (`fs.*`); the source-namespaced names
   (`pad.file.copy`, ...) are not present yet. A catalog will need `aliases` or the binding must
   map several capability names to one tool.
5. `description` / `how` are free text in one language; fine, but not normative.
6. `errors` has no description per code and no list of `unverifiable` reasons.
7. No `secret` parameters and no rule that results must not contain secrets.

`catalog.schema.json` validates the current `schemaVersion` 6 catalog as is and allows these
fields as optional, so adding them is not a breaking change.

## 2. Binding

```json
{ "flowirBinding": "0.2",
  "name": "office-pc-07",
  "catalogs": [ { "path": "catalogs/pad.catalog.json", "sha256": "..." },
                { "path": "catalogs/fs.catalog.json", "sha256": "..." } ],
  "adapters": [ { "path": "adapters/pad-fs.adapters.json", "sha256": "..." } ],
  "servers": {
    "fs": { "transport": "stdio", "command": ["flowir-fs"], "version": "0.1.0", "sha256": "...",
            "secretStore": false } },
  "capabilities": {
    "fs.copy_file": { "server": "fs", "tool": "fs.copy_file" },
    "pad.file.copy": { "server": "fs", "tool": "fs.copy_file", "adapter": "pad.file.copy/fs.copy_file" },
    "pad.file.delete": { "server": "fs", "tool": "fs.delete_file", "adapter": "pad.file.delete/fs.delete_file",
                         "safety": { "effect": "Destructive", "idempotent": false } } },
  "connections": {
    "crm": { "server": "sql", "config": { "dsn": "Server=db01;Database=crm" },
             "credentials": { "password": { "$secret": { "id": "crm.password" } } } } },
  "secrets": { "store": "office-pc-07.secrets.json" } }
```

| Field | Rule |
|---|---|
| `catalogs` | catalog files with their SHA-256. The runner reads capabilities only from these |
| `adapters` | adapter files (adapters.schema.json) with their SHA-256 (§2.2). The binding hash covers them (program.md §7), so changing an adapter refuses a resume with `BindingChanged` |
| `servers.<name>` | how to start or reach the server: `stdio` (`command`, `env`, `cwd`) or `http` (`url`) |
| `servers.<name>.version` + `sha256` | **pin**. For `stdio`, `sha256` is the hash of the executable file (`command[0]` resolved) or of the package; the runner checks it before starting. For `http`, the runner checks `version` against `serverInfo.version` of `initialize` (weaker: self-declared) |
| `capabilities.<cap>` | `server`, `tool` (the MCP tool name), optional `adapter` (`"<capability>/<tool>"`, naming the entry in the pinned adapter files), optional `safety` |
| `capabilities.<cap>.safety` | may only be **stricter** than the **tool** catalog: effect may go up (`Additive` → `Destructive`), `idempotent` may go from `true` to `false`, never the other way (load-time check). The runner uses the stricter class for its own decisions (no transport-level re-send of a non-idempotent call; environment policies such as "no `Destructive` capability here"). The wire does not change: `callId` is sent iff the tool catalog says `requiresCallId` |
| `connections` | named connections (§4) |
| `secrets` | where the encrypted secret values are (secrets.md) |
| `ui` | the pinned UI companion files `selectors` and `expectations` (`{path, sha256}`), the optional `expectFloorMs` (ui.md §1), and the optional launch allowlist and close scope (§2.3). The binding hash covers it |

### 2.1 Which catalog decides what

A bound source capability (say `pad.file.copy` on `fs.copy_file`) is described by two catalogs.
The **source** catalog decides the **shape**, the bound **tool** catalog decides the **behavior**:

| Matter | Decided by | Reason |
|---|---|---|
| capability name, argument names and types, result fields, the error codes a program may write (`catch`, `retry.on`, `throw`) | the source catalog (`pad.*`, `uipath.*`) | the shape of what the converter emits; independent of what it binds to |
| whether `callId` is sent (`requiresCallId`), `safety`, `verification`, the **timing** of errors | the bound **tool** catalog | the tool causes the effect, confirms it and keeps the journal; only it knows the timing |
| how the two map to each other | the adapter (§2.2) | — |
| stricter safety, server, version, connection | the binding | the environment's policy (§2) |

The `safety`, `requiresCallId`, `verification` and error timings of a **source** catalog entry are
therefore **not used** once the capability is bound (source catalogs declare them strictly only
because the converter does not know them, §4a). The effective safety class of a bound capability
is the stricter of the tool catalog's class and the binding's `safety`. The runner derives a
`callId` for every call position (program.md §7) and **sends it iff the tool catalog says
`requiresCallId`**. A capability that is not bound is refused at load time (program.md §9), so the
unused source declarations never affect a run.

### 2.2 Adapters

An **adapter** maps one source capability to one tool, declaratively: a fixed vocabulary plus the
existing flowir expressions (expressions.md; pure). An adapter carries no code, and no path or
character-encoding meaning (paths are the server's: the runner may drive a server on another
machine). One adapter holds `capability`, `tool`, `args`, `ignore`, `result`, `errors`, `fanOut`
and `provenance`. Adapter files are shared per source–server pair (`adapters/<source>-<server>.adapters.json`),
pinned by SHA-256 from the binding; a binding holds no inline adapter.

| Entry | Form | Meaning |
|---|---|---|
| `args.<tool arg>` | `{"from": "<source arg>"}` | pass through (a rename) |
| 〃 | `from` with `"map": [[source value, tool value], ...]` | map an enum. Keys are arbitrary scalar literals (an array of pairs, so booleans work too); compared with `eq` (expressions.md; ordinal for strings). A tool value of `null` means **do not send** that tool argument (only for an optional tool argument; the tool default applies). A value missing from the table is `AdapterUnmapped`. Note: `null` on the **tool** side means "do not send"; on the source side of `map`, and in `ignore.when`, it means the value `null` |
| 〃 | `from` with `"ifAbsent": <literal>` | the value when the program did not pass that argument (the source default; knowledge, so covered by `provenance`) |
| 〃 | `from` with `"asList": true` | a list passes as is, a scalar is wrapped in a one-element list. `null` is `AdapterUnmapped` |
| 〃 | `{"const": <literal>}` | a constant |
| 〃 | `{"expr": <expression>}` | a flowir expression. `{"var": "X"}` reads **source argument X** (program variables are not visible). Pure, OS-independent computation only |
| 〃 | `{"selector": "<source argument>"}` | the resolved selector of a `$ui` argument (ui.md §3.2) |
| `ignore.<source arg>` | `{"when": [values, ...]}` | a source argument the tool has not. Dropped only when the value is one of the listed values (or the argument is absent). Any other value is `AdapterUnmapped` (never silently change the meaning) |
| 〃 | `{"always": true, "reason": "..."}` | an argument that does not affect the meaning (display formatting and the like). Reported as an approximation at load time |
| `result.<source field>` | `{"from": "<tool result field>"}` only (no `const`, no `expr`) | rename a result field. A call with an adapter sees **exactly the `result` fields** as its result record (`verification` excluded; with `fanOut` each field is a list; `{}` without `result`). `into` takes this record, `bind` takes its fields. `from` is limited to **required** fields of the tool's `outputSchema`, so mapping the result cannot fail after the effect happened. `verification` is never mapped (the runner records it per call, program.md §5) |
| `errors.map` | `{"<tool code>": "<source code>", ...}` | map error codes (below) |
| `errors.otherwise` | `"<source code>"` | where a domain code with no entry goes |
| `fanOut` | `"<source argument>"` | call the tool once per element of that argument (program.md §5). With `fanOut`, **every** `result` field is the list of the per-call values (a one-element list for a scalar input). An omitted argument behaves like an empty list when its entry has no `ifAbsent`; with `ifAbsent`, the default value expands |
| `provenance` | `"guessed"` \| `"vm-verified"` | whether the mapping (enum names, error names, defaults) was confirmed against the real source product. Load-time report counts the calls that use `guessed` adapters (program.md §9) |

**Evaluation order, and absent arguments.** A `from` evaluates (1) the source argument's value,
(2) else `ifAbsent`, (3) then `asList`, (4) then `map` (an `ifAbsent` value passes through `map`
too). A value that is still absent, with no `ifAbsent`, means that tool argument is **not sent**
(the tool default applies). Inside an `expr`, `{"var"}` of an absent source argument is `null`.
`ignore.when` also drops an absent argument.

Evaluation runs after the program's expressions fixed the source argument values, before the §3
wire conversion.

**Coverage.** Every source argument the program can pass (the source catalog's `inputSchema`) is
either read by at least one `from`/`expr` (a `selector` entry reads its source argument too) or
listed in `ignore`, **exactly one of the two**: an argument that is both read and ignored, and an
argument that goes nowhere, are refused. Every **required** tool argument is produced by a
`from` (with or without `ifAbsent`), `const`, `expr` or `selector` entry, and no entry produces a
tool argument the tool has not, or `callId`, `expect`, `allow` or `ownPids` (the runner supplies
them). On top of that, **per call
site**: when a plain `from` without `ifAbsent` (or a `selector` other than `uiContext`) reads a
source argument for a required tool argument, the `call`'s `args` must write that source argument
(its value counts as present; a `null` fails in the §3 type conversion with a `BeforeEffect`
error). A passed argument that is neither read nor ignored raises `AdapterUnmapped`.

When source and tool share the name and the shape (a common `fs.copy_file` bound to the same-named
tool), the adapter is omitted (identity).

**Errors: codes are mapped, timing is kept.** A tool error seen through an adapter keeps the
**timing the tool catalog declares**, except that a code listed in the registry (program.md §4.4)
takes its timing (and whether it halts) from the registry; the catalog's value is not used. The
program-visible `code` is: a **passthrough** code unchanged (the list in
`data/passthrough-codes.json`: every named registry code except the row of catalog-declared
capability codes); any other (domain) code through `errors.map`, else `errors.otherwise`. A domain
code with neither, on a source-namespaced capability, is refused at load time (an `otherwise`
alone satisfies this). A mapped error carries `toolCode` (the tool's code before the mapping; for
display and the run history — matching uses `code`); a code that passes through unchanged carries
none. A mapping target must be declared in the source catalog's `errors` of that capability.

**Unmappable values: `AdapterUnmapped`.** A value missing from `map`, a value missing from
`ignore.when`, `null` to `asList`, and a failing `expr` (all before anything is sent; the result
side cannot fail) raise **`AdapterUnmapped`** (the runner, `BeforeEffect`, terminal and
uncatchable, program.md §4.4). Its message names the capability, the argument, the value and the
adapter. It is uncatchable because it is not the source program's failure but the fact that this
environment has no such meaning — a catch-all handler must not swallow it and continue with a
changed meaning. It does not halt because fixing it means changing the binding, and a changed
binding refuses a resume with `BindingChanged` (program.md §7), so a frozen run could never resume.
Literal argument values are mapped at load time, so a literal that cannot map is refused before
anything runs (program.md §9).

Third-party servers are used only for `ReadOnly` tools, or behind an own proxy server that keeps
the call journal (a third-party tool that sends mail or writes a database is never called
directly). The proxy is an ordinary server in `servers`.

### 2.3 UI launch allowlist and close scope

Starting applications and closing windows are permitted by the environment, in the binding's
`ui` section. Both are additive optional keys; the binding stays `flowirBinding: "0.2"`:

```json
"ui": { "selectors": {"path": "...", "sha256": "..."},
        "launch": {"allow": [{"name": "notepad", "args": "none"}]},
        "close": {"ownPidsOnly": false} }
```

- `launch.allow` is a list of entries `{"name"?, "path"?, "sha256"?, "args"?}`. At least one
  of `name` (an executable base name) and `path` (a full path) is required. `args` is `"none"`
  or `"any"`; absent means `"none"`: a launch carrying arguments is denied unless an entry
  allows it.
- **Normalization.** An executable name is the base name with a trailing `.exe` stripped,
  compared case-insensitively (`C:\Windows\System32\notepad.exe` → `notepad`). `name` is
  compared in this form; `path` is compared with separators folded to `\`, case-insensitively.
- **Matching** (the same at the load-time check U7 and at run time): an entry matches a launch
  when its `name` (if present) equals the normalized executable name, its `path` (if present)
  equals the normalized resolved path, and its `args` permits the arguments (`"none"` denies a
  non-empty `commandArgs`). `sha256`, when present, is compared against the hash of the
  resolved executable at run time only — never at load time, which runs on another machine.
- `close.ownPidsOnly` (optional, default false): when true the runner passes the pids this run
  started (`ownPids`) to every window close, and the server refuses any other window
  (ui.md §5.8).
- Both entries are part of the binding, so they are covered by the binding hash like the
  companion files (ui.md §1): changing them refuses a resume with `BindingChanged`.

## 3. Types on the wire

MCP arguments and results are plain JSON. The runner converts between flowir values and the
JSON the tool's schema expects, guided by the JSON Schema `type` and `x-flowir-type`:

| Schema | flowir type | Wire |
|---|---|---|
| `string` | `string` | JSON string; a string with an unpaired surrogate is `InvalidArgument` (BeforeEffect) before the call (expressions.md §1) |
| `string`, `x-flowir-type: path` | `string` | JSON string (native separators; the server normalises) |
| `integer` | `int` | JSON number; \|v\| > 2^53 − 1 is `InvalidArgument` before the call |
| `number` | `decimal` | JSON number written as the canonical decimal string (receivers using binary doubles may lose digits; a server that needs exact decimals declares `string` + `x-flowir-type: decimal`) |
| `boolean` | `bool` | JSON boolean |
| `string`, `x-flowir-type: decimal` | `decimal` | the canonical string of the value: no trailing fractional zeros, an integral value without a point (`"3"`, `"1.5"`; never `"3.0"`), because a runner's value has no observable scale (expressions.md §2) |
| `string`, `x-flowir-type: datetime` | `datetime` | ISO 8601 with offset as in the `$datetime` literal (`Z` or `±HH:MM`) |
| `string`, `contentEncoding: base64` | `bytes` | base64 |
| `object`, `x-flowir-type: table` | `table` | `{"columns": [...], "rows": [[...]]}`, cells as plain JSON |
| `object`, `x-flowir-type: secret` | `secret` | `{"$secret": {"id", "version"}}` (secrets.md §4) |
| `object`, `x-flowir-type: resource:<kind>` | `resource:<kind>` | `{"resource": {"run", "kind", "name"}}` (§5) |
| `string`, `x-flowir-type: connection` | `string` | the connection name (§4) |
| `string`, `x-flowir-type: handle:<kind>` | `handle:<kind>` | the opaque handle string (§5) |
| `object` | `record` | JSON object |
| `array` | `list<…>` | JSON array |

Static checks at load time use the same table; `any` is accepted everywhere and checked at run
time.

## 4. Connections

A program names a connection (`"connection": "crm"`); the binding says what it is. Server
addresses, account names and credentials therefore never appear in a program. The runner passes
the connection to the server as the connection name; the server receives the connection
definitions (including `$secret` references, never plaintext) at start-up from the runner, in the
`flowir/connections` field of the `initialize` request's `_meta`. A connection whose credentials
change destination (another tenant, another database) gets a **new connection name and new secret
ids** (secrets.md §3).

## 4a. Source catalogs (`pad.*`, `uipath.*`)

Converted programs call capabilities in the source namespaces. Until a server implements an
action, `catalogs/pad.catalog.json` and `catalogs/uipath.catalog.json` list every capability the
converters can emit (`python -m flowir.source_catalog` generates them from the converters' action
tables and their corpus; `--check` fails when they are stale). A runner checks capability names
and argument names against them at load time (program.md §9, 3). They are valid catalogs and
declare everything the converter does not know **strictly**: `Destructive`, not idempotent,
not verifiable, and every failure `MaybeAfterEffect` (generic error code
`pad.<module>.ActionFailed` / `uipath.ActivityFailed`, plus the named PAD error cases the corpus
uses). These strict declarations are not used once the capability is bound: the bound tool catalog
decides `safety`, `requiresCallId`, `verification` and error timing (§2.1), so a converted `catch`
or `retry` handler matches a bound failure by the tool's timing. The source entry declares the
shape only: its `inputSchema` carries no `callId` (a program never writes one, program.md §5); an
action the converter calls with `into` (a condition action, whose boolean the converter reads from
the result field `result`) declares `result: boolean` in its `outputSchema`; an argument named
`Files` keeps the `any` type (a binding may fan it out to one tool call per element, §2.2).
`aliases` holds the source action id. PAD actions outside the corpus are not listed until they are
converted once.

UI actions carry optional flags (ui.md §4, §5): `implicitTarget` (acts on whatever has the focus:
the call needs a `uiContext`), `setsFocus` (moves the text focus to its target; **not** set on
`Click`), `expectKinds` and `poll` `{intervalMs, probeMaxMs}`. A wait for an element is
`ReadOnly`, idempotent, without `callId`, `unverifiable "Declared"`. A generic UI tool takes its
element as the argument `target`, except `ui.send_keys`, which takes `context` (ui.md §3.2),
and `ui.run_application`, which takes no element (ui.md §5.6); a
tool that declares `poll` takes its timeout as `timeoutMs` (ui.md §5.4). The runner-raised codes
`Cancelled` and `ExpectAlreadyTrueLimit` are not listed in a tool's `errors` (ui.md §8.1).

## 5. Handles across calls

Some resources live across calls: an opened workbook, a mail session, a long query cursor.

- **Default: no handles.** v0 capabilities SHOULD be self-contained when the work is one-shot:
  `office.excel.read_range` takes a path and opens, reads and closes. This is slower for many small
  calls, but it keeps every call independently verifiable and resumable. Work that spans several
  calls on one workbook, browser or window (open, edit many times, close with "save" or "don't
  save"; two browser windows) uses a **resource** instead (below). A self-contained capability
  that saves the file on every call is *not* equivalent to "edit in memory, close without saving".
- **Connections** (DB, mail, HTTP base + credentials) are binding entries named by the program
  (§4), not handles.
- **When a handle is needed** (a large workbook edited cell by cell), it is an opaque string of
  type `handle:<kind>` (`handle:office.workbook`) minted by the server: valid only within that
  server process and that run, never written in a program literal, never persisted by the runner.
  Rules:
  1. A handle may be passed only to capabilities of the same server (load-time check by kind,
     run-time `HandleInvalid`).
  2. A capability whose worst case is **not idempotent MUST NOT take a handle** argument in v0:
     its fingerprint would differ after a restart (the handle is new), turning a legitimate resume
     into `IdempotencyKeyReused`, and the effect could not be reconciled without the handle.
  3. On resume, handles from before the interruption are gone; a call using one fails with
     `HandleInvalid` (halting). A program that needs handles is therefore not resumable across a
     server restart in v0.
  4. Opening and closing are explicit capability calls; a server closes all handles of a run when
     the session ends.
- **Resources** (program.md §5.1) are the alternative for cross-call state that must be usable by
  non-idempotent calls and survive a restart of the runner. A resource is named by the program
  (`{"$resource": "wb1"}`), not minted by the server, and the server keys its session by (run id,
  name), so the reference is the same after the runner restarts and enters the call fingerprint as
  its descriptor. Catalog declarations:
  - an action that opens a session has `"resource": {"acquires": "<kind>", "reacquirable": <bool>}`
    and is **ensure-session** by (run, name): idempotent, `requiresCallId: false`, no journal row;
    it returns the live session if one exists, else creates it (after a server restart only if
    `reacquirable`, else `ResourceLost`);
    (`reacquirable: true` when the server can recreate the session after losing it, without losing
    any state that earlier calls of the scope produced; a workbook edited in memory until close is
    **not** reacquirable). `reacquirable: true` also requires that every effect of the open other
    than creating the session is idempotent (no auto-run macros, no request with effects, no
    persistent artifacts beyond lock files) and that the server reaps or takes over a surviving
    process or lock of a lost session before recreating it (else `ResourceLocked`), program.md
    §5.1. An `acquires` action MUST be `safety.idempotent: true` with `requiresCallId: false`
    (checked at load time, program.md §9, 9);
  - an action that closes it has `"resource": {"releases": "<kind>"}`;
  - an action that uses it has a parameter with `x-flowir-type: resource:<kind>`.
  A server MUST NOT save or commit anything when it discards a session because the run ended
  without a `close` (a halted run, which freezes without unwinding, program.md §4.3, or a `stop`). After a restart of the **server** its sessions are
  gone and the next call using one fails with `ResourceLost` (BeforeEffect, halting); a resume
  re-acquires the scope (a plain ensure-session call, not a replayed call), or halts with
  `ResourceLost`, as program.md §5.1 states.
- **Large tables** are passed by value in v0 (a capability result of up to 16 MiB of JSON).
  Paging or table handles are an open question.
