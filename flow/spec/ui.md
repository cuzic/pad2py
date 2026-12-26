# UI selectors and expectations

Schemas: [`schema/selectors.schema.json`](schema/selectors.schema.json),
[`schema/expectations.schema.json`](schema/expectations.schema.json). Data tables:
[`data/pad-selector-attributes.json`](data/pad-selector-attributes.json),
[`data/pad-element-tags.json`](data/pad-element-tags.json),
[`data/pad-keys.json`](data/pad-keys.json),
[`data/ui-static-position-vectors.json`](data/ui-static-position-vectors.json). Examples:
`examples/ui/` (a synthetic application, "Gauntlet").

This document specifies how a converted desktop-UI flow (clicks, key presses, waits on a window)
refers to the elements it works on, and how a call that has no business-level result is
confirmed. A program says only **which** element it means (`{"$ui": "Gauntlet/Save button"}`).
Where that element is, and what to look for afterwards, live in two **companion files** that
belong to the environment (application version and language), not to the program:

| File | Content | Made by |
|---|---|---|
| selectors file (`*.selectors.json`) | screens and controls as UI Automation (UIA) selectors | a converter, or by hand |
| expectations file (`*.expectations.json`) | per call position, a small observable condition that confirms the call, and whether a person approved it | a derivation tool from reference runs, or by hand |

Both are read by the **runner**, never by the UI tool server. The runner resolves a reference to
the selector and passes it, with the approved expectation, as ordinary arguments of the tool
call. The server therefore works from its arguments alone, and the run history records
what was used.

> **TODO (adapter specification).** The binding adapters (the `args` vocabulary of a capability
> binding that maps source arguments to tool arguments) are specified separately and are not
> written yet. This document defines only the two pieces the UI needs from them (§1, §3.2):
> the binding's `ui` section and the `{"selector": ...}` argument form. Everything else about
> adapters (enumeration maps, computed arguments, fan-out, partial failure, the full list of
> pass-through codes) is to be added there.

## 1. Companion files and the binding

The binding names both files with their SHA-256 in a `ui` section
([`binding.schema.json`](schema/binding.schema.json)):

```json
"ui": { "selectors":    { "path": "gauntlet.selectors.json",    "sha256": "..." },
        "expectations": { "path": "gauntlet.expectations.json", "sha256": "..." },
        "expectFloorMs": 8000, "maxExpectAlreadyTrue": 0 }
```

- `selectors` is required if the program calls any UI capability. `expectations` and
  `expectFloorMs` are optional (§10); so is `maxExpectAlreadyTrue`, a non-negative integer (§8.2).
  Paths are relative to the binding file.
- Both entries are part of the binding, so they are covered by the binding hash of
  program.md §7: changing either file changes the hash, and a resume is refused with
  `ResumeRefused` / `BindingChanged`. (The generic UI tools run at the lowest assurance level,
  which does not resume; the hash still records in the run file which files were used.)
- The binding schema accepts the `ui` section in the binding version it validates today; the
  binding version number that introduces it is fixed together with the adapter specification.

**Pinning is one step in one direction.** Only the binding holds hashes. A companion file never
contains the hash of another file, of the program or of the program's selectors:

| What is protected | Mechanism | Prevents |
|---|---|---|
| the content of each companion file | the SHA-256 in the binding (check U1) | rewriting or swapping a file after it was pinned |
| the correspondence of expectations to program and selectors | **comparing contents** at load time (check U3): the position exists in the program, `capability` and `target` are equal, and the position's `targetSelector` equals, by JCS (RFC 8785), what the target resolves to in the current selectors file | an expectation applied to another call because positions shifted; a selector name that now points at another element |
| the approval gate | the runner passes an `expect` only for an `approved` position (§9.2) | a `Verified` result from an unapproved expectation |

An edit of the program that leaves a call's position, `capability` and `target` unchanged keeps
its approval. A change that alters any of them is rejected by U3 and the expectations are derived
again.

## 2. The selectors file

```json
{ "flowSelectors": "0.1", "source": {"tool": "pad", "repository": "appmask"},
  "screens": { "Gauntlet": {
      "window": [ {"controlType": "Window", "match": {"Name": {"eq": "Gauntlet"}}} ],
      "controls": {
        "Name field":  { "controlType": "Edit",
                         "path": [ {"controlType": "Edit",
                                    "match": {"ClassName": {"eq": "WindowsForms10.EDIT.app.0.141b42a_r8_ad1"}}} ] },
        "Save button": { "controlType": "Button",
                         "path": [ {"controlType": "Pane", "match": {"ClassName": {"eq": "WindowsForms10.Window.8.app.0.141b42a_r8_ad1"}}},
                                   {"controlType": "Button", "match": {"Name": {"eq": "Save"}}} ] } } } } }
```

### 2.1 Structure

- A **screen** has a `window` selector (a list of steps that finds the top-level window) and
  optional `controls`. A **control** has a `path`: steps that are searched **inside the
  window**, in order, each step in the descendants of the previous one.
- A **step** is `{"controlType"?, "match", "index"?}`. `match` maps attribute names to one
  **condition** `{"<operator>": "<text>"}`; all conditions of a step must hold. `index` selects
  among several matches of the same step (0-based, in UIA tree order).
- Attributes (v0): the UIA properties `Name`, `ClassName`, `AutomationId`, and, **in steps of
  `window` only**, `ProcessName` (the image name without `.exe`, compared case-insensitively;
  it limits the window search to that process). Operators: `eq`, `ne`, `contains`,
  `startsWith`, `endsWith`. Comparisons are ordinal and case-sensitive except `ProcessName`.
- A file that uses another attribute or operator, or puts `ProcessName` in a control path, does
  not validate (check U1: the selectors schema allows only these attributes and operators, and
  `ProcessName` only in `window` steps).

### 2.2 Names and references

Screen and control names are arbitrary non-empty strings. A program refers to them as
`Screen/Control` or `Screen` (§3.1). In a reference, `/` in a name is written `%2F` and `%` is
written `%25`; the keys of the file hold the raw names.

### 2.3 Conversion from Power Automate Desktop

[`data/pad-selector-attributes.json`](data/pad-selector-attributes.json) is the normative
mapping. In short:

| PAD | flow | Remark |
|---|---|---|
| `Name` | `Name` | |
| `Id` | `AutomationId` | |
| `Class` | `ClassName` | |
| `Process` | `ProcessName` | window steps only |
| element tag (`button`, `document`, ...) | `controlType` (**a hint**, §2.4) | |
| `Enabled`, `Visible`, `Password`, `IsDefault`, `Ordinal`, and others | none | dropped when PAD marks the attribute as ignored; if it is not marked ignored the call is `unsupported` |

PAD operators map `EqualTo`→`eq`, `NotEqualTo`→`ne`, `Contains`→`contains`,
`StartsWith`→`startsWith`, `EndsWith`→`endsWith`.

A converter MUST NOT approximate what v0 does not express: a variable inside an attribute value
(`%x%`), a regular expression, an image, a browser selector, an attribute not in the table that is
not marked ignored, or a step with no attribute left. A call that needs any of these is reported
`unsupported` in the conversion report and rejected at load time (program.md §8).

### 2.4 `controlType` is a hint, not a condition

PAD's element tag is not a UIA ControlType (a plain-text editor body is `document` in PAD, `Edit`
in one UIA client and `Document` in another). Matching uses the attributes only.
[`data/pad-element-tags.json`](data/pad-element-tags.json) lists, for each tag verified on a real
machine, the ControlTypes it is known to match. When a step matched an element whose ControlType
is not in the set of its tag, the tool puts `controlTypeMismatch` in the `evidence` of its result.
It is neither a failure nor a tie-breaker. A tag not in the table is converted with no
`controlType`.

### 2.5 Resolution

To **resolve** a reference is to copy the entry of the selectors file into a record
(`$defs/resolved` of the selectors schema):

```json
{ "ref": "Gauntlet/Save button", "window": [ ... ], "path": [ ... ], "controlType": "Button" }
```

A screen reference has `ref` and `window` only. Resolution is deterministic; two resolutions of
the same entry are JCS-equal. The tool finds the element at run time.

- **Ambiguity is an error.** If the `window` steps match more than one window, or the whole
  `path` leads to more than one distinct element and no step has an `index`, the call fails with
  `ElementAmbiguous` (§8). There is no "first match" fallback: PAD takes the first match, flow
  does not, because a wrong target is worse than a stop.
- **A step may match several elements while the path stays unambiguous.** The steps are followed
  from every element the previous step matched, and only the number of distinct elements at the
  end counts. This is needed for real forms: a WinForms window holds a pane of class `P` that
  holds the fields and, inside it, a pane of the same class `P` that holds the buttons, so the
  step `{"ClassName": "P"}` matches both panes, and the path `[P, field]` still names one field.
  A step with `index` takes that element among the combined matches of the step, in discovery
  order (the order of the elements the previous step matched, then UIA tree order).
- No match is `ElementNotFound` (for a wait: `ElementWaitTimeout` when the time ran out, §5.4).

### 2.6 Converter warnings

A converter warns (`VolatileSelector`) about a value that probably changes between runs (an
`AutomationId` that is only digits, a window handle). It warns (`VolatileTitle`) when a window
step compares `Name` with `eq` and the same flow edits or sends keys into that screen, because
the title can change with the state (an editor shows `*Untitled` after a change and later calls
time out). It does not change the value: rewriting to `startsWith` could select another window.

## 3. References in programs

### 3.1 The `$ui` literal

`{"$ui": "Gauntlet/Name field"}` (type `uiElement`) and `{"$ui": "Gauntlet"}` (type `uiScreen`)
are literals ([expressions.md §2](expressions.md)). They are static: no expression builds one,
and they are never evaluated to a string. A `$ui` reference as a call argument, and the
`uiContext` of a call (§4), must exist in the selectors file (check U2).

### 3.2 The `selector` argument form (adapter vocabulary)

In a capability's `args` in the binding, `{"selector": "<source argument>"}` takes the `$ui` the
program passed in that source argument, resolves it in the pinned selectors file (§2.5) and
passes the **resolved record** as a tool argument. It counts as reading the source argument. The
tool argument that carries the element a tool acts on is named `target`. The single exception is
`{"selector": "uiContext"}`, which reads the call's `uiContext` (§4) instead of a source argument
and passes its resolved record as the tool argument **`context`** (`ui.send_keys` takes
`context` and no `target`); it too counts as reading. The names `target` and `context` are fixed
by the generic tools' catalog entries (§5.1).

### 3.3 The target of a call

The **target** of a call is what U3 and the expectations use to identify what the call acts on:

- a call with a `uiContext` (§4): that `uiContext` — whether or not the capability has an
  implicit target, and **even when the call also passes an explicit `$ui`** (the statically
  determined window of §4 wins over the argument). It is `Screen/Control` for the element
  strength and `Screen` for the screen strength, a threaded window (§4.1) and a resolved
  launch (§4.3) always being a `Screen`;
- otherwise, a call with a `$ui` argument that the binding passes with `{"selector": ...}`:
  that `$ui`;
- any other call has no target and no entry in the expectations file.

## 4. Implicit targets and `uiContext`

Some source actions act on "whatever has the keyboard focus" (send keys, press a key). The
focus is process-external state set by an earlier call, which an argument mapping cannot
express, and when the application has died the keys would go to another window. flow
therefore has the **converter** determine the target statically and the **tool** verify it
immediately before sending.

- A source capability with `"implicitTarget": true` in the source catalog
  ([catalog-and-binding.md §4a](catalog-and-binding.md)) MUST be given a `uiContext` on the
  call statement: `"uiContext": {"$ui": "Screen/Control"}` or `{"$ui": "Screen"}`
  ([`program.schema.json`](schema/program.schema.json)). If no strength below can be
  determined, the call is `unsupported` (reason `ImplicitTargetUnresolved`). Check U5.
- Two strengths:

| Strength | `uiContext` | Determined when | The tool checks before it sends |
|---|---|---|---|
| element | `{"$ui": "S/C"}` | the nearest preceding call in the same block that has an element target and `setsFocus: true`, with no focus-moving key sent in between (`{Tab}`, `{Enter}`, any combination with `Alt`, `{F6}`; the list is the `movesFocus` flag of [`data/pad-keys.json`](data/pad-keys.json) plus every `Alt` combination) | the element that has the focus matches the target, and its process is the target window's process |
| screen | `{"$ui": "S"}` | no element is determined, but the preceding screen is. The search goes back in the same block, and from inside a loop may continue in the block before the loop; it never crosses a branch, a sub-flow call or a `try` boundary | the foreground window matches the window selector of the screen, and is of the same process |

- `setsFocus` is a source-catalog flag on calls that move the **text** focus (focus a text
  field). It is not set on `Click`: clicking a button does not move the text focus.
- A converter reports the strength it chose as `approximated` in the conversion report: "PAD
  sends to whatever has the focus; flow sends only while the focus is on X (the foreground
  window is screen S)".
- If a check fails the tool sends nothing and raises `FocusLost` (§8). A **real mouse click**
  (a call that is not a UIA invoke) checks the target and the foreground process the same way;
  a UIA `Invoke` works on a background window and is not checked.

### 4.1 A resolved window passed between calls

Some source programs keep the window a call found in a variable and pass it to later calls
that send keys into it or close it. The converter carries such a value as the **normalized
window record** the finding call returned (§5.7: the window match itself, JCS-stable) — a
stable descriptor, not an opaque handle (catalog-and-binding.md §5, rule 2 forbids handle
arguments on a capability whose worst case is not idempotent, and sending keys is not
idempotent, so the fingerprint and the resume stay sound).

- At run time the record passes through unchanged (a plain `from` entry of the adapter);
  the server re-resolves it just before it acts and applies the screen-strength check (the
  foreground window matches, of the same process) before it sends. A value that is not a
  window record is `InvalidArgument` (`BeforeEffect`).
- A literal integer handle in the source (a hard-coded window number) is reported
  `unsupported` with the reason `VolatileWindowHandle`: numbers are reused, and resolving
  one later could hit another window. A variable that holds an integer at run time is
  `InvalidArgument`.
- Static threading (so U3, the derivation and the approval see the target): the converter
  writes `uiContext` (that screen) on a call that takes such a variable when the variable
  is, **within the same block, on a straight line** — not crossing a branch, a loop, a `try`
  or a sub-flow boundary — assigned **exactly once**, from the finding call's `bind`, the
  finding call's window argument being a `$ui` literal, with **no write** to that variable
  in between and **no `callFlow`** in between (a callee can write a same-named global;
  source variables are shared globally). "Write" means `assign`, another call's `bind` and
  `into`, all of them. One hop only: copies (`b = a`) are not followed in v0. When the
  threading cannot be shown the converter writes no `uiContext` (the call is not
  `unsupported`; it runs without a target and simply gets no Expect). A call with a threaded
  `uiContext` targets it (§3.3). Threading is strict, so the run-time record and the static
  `uiContext` agree by construction; the tool does not match them against each other.

### 4.2 Windows named by title and class

A source call that names its window by title and class, with no repository entry, is
rewritten by the converter: it adds a **synthesized screen** to the selectors file and
passes it as `$ui`. The screen name is `TitleClass Class="<Class>" Title="<Title>"` (an
empty value stays the empty string; deterministic: the same pair reuses the same screen;
on a collision with a repository screen name ` #2`, ` #3`, … is appended). The call's
`Title`/`Class` arguments are **replaced** by the window argument carrying
`{"$ui": "<synthesized screen>"}` (not kept alongside; two sources would drift).

- The synthesized screen's `window` is
  `[{controlType: Window, match: {ClassName eq Class (when non-empty), Name eq Title (when
  non-empty)}}]`. An empty title reads as "any title" (unconfirmed; the conversion report
  says so). `Name` is `eq`, never `contains`: the strict side — a mismatch stops with a
  not-found error.
- Both empty is `unsupported` (it matches every window; statically rejected).
- The conversion report records the synthesis as `approximated` (the screen name, the match,
  the unconfirmed reading of an empty title). Afterwards U2, U3, the derivation and the
  tools work unchanged. The `VolatileTitle` warning (§2.6) applies to synthesized screens too.
- The source catalog lists these capabilities in their **post-rewrite shape** (with the
  window argument, without `Title`/`Class`); a program still passing `Title`/`Class` is
  rejected by program.md §9, 4 (argument names must be in the catalog). The dropped
  arguments are not kept in the schema as silently ignored: they affect the meaning.

### 4.3 An application launch as a target source

The backward search for a `uiContext` (§4: the same block, never crossing a branch, a
sub-flow call or a `try` boundary) treats an application-launch call as a screen source.
The executable name of its literal path argument (normalized as in
catalog-and-binding.md §2.3: base name, a trailing `.exe` stripped, case-insensitive) is
compared against the set of `ProcessName` `eq` values collected from **all steps** of each
screen's `window` (the same normalization; operators other than `eq` are not used).
Exactly one matching screen is that screen (the screen strength). Zero, two or more, a
non-literal path, or no executable name: that launch is skipped and the search continues
further back. (Titles never join: titles are volatile. An application whose launcher and
body are different processes never matches and stays `unsupported` — the safe side.
Synthesized screens carry no `ProcessName` and never match here.)

- The conversion report records the resolution as `approximated`: "the implicit target was
  resolved to the window S of the launched application; keys are sent only while S is in
  the foreground". The tool's screen-strength check (the foreground match and the same
  process) remains the last gate, unchanged.

## 5. The generic UI tools

The UI tools for converted flows are generic: they do not know the application. They are bound
(adapters, TODO above) from the source capabilities and receive their element as a resolved
record.

- Tool names are `ui.<verb>`: `ui.focus_element`, `ui.send_keys`, `ui.wait_element`,
  `ui.press_button`, `ui.click_element`, `ui.run_application`, `ui.get_window`,
  `ui.close_window`, `ui.set_text`. The server identifier (journal directory, lock) is
  `ui`. The two-segment names do not collide with the `ui.<app>.<procedure>` names of typed UI
  procedures of one application (catalog-and-binding.md §2).
- Differences from a typed procedure: the catalog has no `app` and no `expect: {stage,
  conditions}`; it has `expectKinds` (the kinds of `expect` the tool accepts, §7.2). The
  approval stage travels with the call (`expect.provenance`, §9.3) and the gate is the caller.
  The generic tools do not declare `originalProvesNotApplied`.

### 5.1 Arguments

- `target`: the resolved record (§2.5), for `focus_element`, `wait_element`, `press_button`,
  `click_element`, `get_window`, `close_window` and `set_text`. `get_window` and `close_window`
  take a window record (an element path is `InvalidArgument`); `set_text` takes an element
  record. The record may arrive either resolved from a `$ui` argument (a `selector` entry) or
  passed through from a variable that holds a `get_window` result (a plain `from` entry,
  §4.1); the server re-resolves it just before it acts. `send_keys` takes `context` instead
  (§4): the resolved record of the call's `uiContext`, which names the element or window the
  keys must reach; the tool checks it immediately before it sends. `run_application` takes
  neither `target` nor `context`: it names an executable by `path` (§5.6).
- `expect` (optional, declared in the catalog only for tools that accept it): `{ "kind": ...,
  <fields of §7.2>, "provenance": {"position": "<static position>", "state": "approved"} }`.
  **The runner supplies it**, like `callId`: a program or an adapter never writes it, and the
  tool does not read the expectations file. It is an argument, so it is part of the call
  fingerprint. The runner takes the Expect of the file and changes only these fields: it adds
  `provenance`, replaces `withinMs` by the effective window (§10), **replaces an `element`
  reference by the resolved record** of that reference (§2.5), and for `valueEquals` **replaces
  `value.arg`, the name of the source argument, by the name of the tool argument that carries
  it unchanged** (a plain `from` entry of the adapter; otherwise U4 rejects the position). The
  tool therefore works from its arguments alone: `element` is `null` or a resolved record, and
  `value.arg` names a string argument of the same call. (A direct caller may also pass, as
  `element`, the reference string of the call's own target; a reference to any other element must
  be passed as a record.)
- `allow` (for `run_application`) and `ownPids` (for `close_window`) are likewise **supplied
  by the runner**, never written by a program or an adapter (program.md §5): `allow` is the
  launch allowlist of the binding (catalog-and-binding.md §2.3), `ownPids` the pids this run
  started. Like `expect` they are arguments, so they are part of the call fingerprint. A
  direct caller passes `allow` itself (§5.6).
- `send_keys` also takes `text` (§5.3) and an optional `delayMs` (the pause between keystrokes).

### 5.2 Error codes

See §8.

### 5.3 Key syntax

`text` of `ui.send_keys` is written in the PAD notation. The table is
[`data/pad-keys.json`](data/pad-keys.json); each entry has `confidence` (`high`, `medium`,
`uncertain`) because the set of aliases differs between PAD versions.

- Characters outside `{}` are typed as they are. A key is `{Name}`; names are matched
  case-insensitively against the table (`{Enter}`, `{Tab}`, `{F5}`, `{PageDown}`). A literal `{`
  is `{{}`, a literal `}` is `{}}`.
- A **modifier** (`{Control}`, `{Shift}`, `{Alt}`, `{Win}` and the left/right variants) holds the
  key while the **parenthesised group** that must follow it is typed: `{Control}(a)`. A modifier
  not followed by `(` is an error.
- **The tool parses the whole text and translates it to the sender's form before it writes
  `Started` to its journal.** A name that is not in the table, a `{` that is not closed, or a
  modifier without a group is `InvalidArgument` (`BeforeEffect`; nothing was sent). A converter
  checks a literal `text` statically and reports `unsupported` for such a text, with the reason
  `UnknownKeyName` (a name not in the table) or `InvalidKeySyntax` (a `{` or `(` that is not
  closed, a modifier without a group).

### 5.3a `ui.press_button` with `simulate: true` does not wait for Invoke

A UIA `Invoke` on a button whose handler opens a **modal** dialog does not return until the dialog is closed (about a minute,
then a COM error on Windows). The server therefore runs Invoke on a worker thread and waits a bounded time (`INVOKE_WAIT_MS`,
1500 ms). An error Invoke raises within that time is `OutcomeUnknown` as before. If Invoke has not returned by then, the press
**was dispatched**: the server goes on to the expect observation, and **the outcome is decided by the expect**, not by Invoke
returning (a `Verified` or `VerificationFailed` as for any press). Without an expect the result is `Unverifiable` /
`NoValidatedExpect` with `evidence.invokePending: true`. An error Invoke raises after the wait is not reported (the expect
observation is the only truth; the press may be pending in the application). A real click (`simulate: false`) returns at once
and needs none of this.

### 5.4 Waits

`ui.wait_element` is `ReadOnly`, idempotent and takes no `callId`; its verification is
`Unverifiable` (`Declared`). The server probes repeatedly. The catalog declares, for the tool,
`poll: {intervalMs, probeMaxMs}`: the pause between probes and the longest one probe may take
(a probe is a UIA search and takes about 0.1 to 0.6 s on a real application). The wait may
overshoot its timeout by at most one probe. The timeout is the integer argument **`timeoutMs`**
(milliseconds, at least 0; the adapter computes it from the source's seconds). The runner bounds
the wall time of a call to a tool that declares `poll` at `timeoutMs + grace`, where
`grace = probeMaxMs + intervalMs + 1000 ms` (the last term is a fixed slack for the transport),
and cancels the call after that (`Cancelled`, `BeforeEffect`: a wait only reads). The timeout of
the wait itself is `ElementWaitTimeout`.

### 5.5 The tool's own check of `send_keys`

When the context names a **window** (a resolved record with no element path), the tool does
**not** read anything back: it sends and reports `Unverifiable` (`Declared`, with a reason
such as "window context: cannot read back"). Reading the focused child element instead would
risk reading another element's value after the focus moved, so v0 does not do it. With an
approved Expect the combination table (§9.2) still applies, so a window send confirmed by a
title change can be `Verified`.

When the context names an element, then, independent of the companion files, `ui.send_keys`
returns `Verified` only when **all** hold: the
text consists of printable characters only (no `{...}` key), nothing was selected before
the call (`Pre`), the caret was at the end of the text, and the element has the Value pattern.
Then the value must equal the previous value plus the text, otherwise `VerificationFailed`.

- The caret and the selection are read **only where the platform lets them be read**: first the
  UIA Text pattern; failing that, for a classic Win32 `Edit`/`RichEdit` control (class name
  contains `edit`), `EM_GETSEL` and `WM_GETTEXTLENGTH`. A WinForms edit control exposes the
  caret to neither TextPattern nor the Value pattern but does answer `EM_GETSEL`. If the caret
  cannot be read, the tool does not guess: `Unverifiable`.
- Every other case (a special key, a caret not at the end, a selection, no Value pattern) is sent
  and **then** reported `Unverifiable` (`Declared`, with a reason such as "special key: cannot
  be read back"). The tool does not refuse to send because it cannot verify.
- `evidence` never contains the value, only its length and a hash.
- Fields that transform input (maximum length, upper-casing, masks) can make a correct send fail
  the comparison: a known false alarm. A key sequence with `{Enter}` or `{Tab}`, which is most
  real sends, is therefore always `Unverifiable` on its own; an approved expectation (§7)
  confirms it.

### 5.6 `ui.run_application`

Starts an application. Arguments: `path` (required), `commandArgs` (optional), `windowStyle`
(optional), `timeoutMs` (optional), `allow` (supplied by the runner, §5.1).

- `commandArgs` is one verbatim string, passed as is; it is never split (splitting means
  different things on different systems). Absent means no arguments.
- `windowStyle` is `normal`, `minimized` or `maximized`. Absent means the tool default; an
  explicit `null` is `AdapterUnmapped` at the adapter, never silently a default. Only values
  observed of the source product are mapped; an unobserved value is `AdapterUnmapped`, never
  quietly a different behavior.
- `timeoutMs` is the launch-settle wait (default 10000). The tool waits up to that
  long for the process to be alive with the expected image name and a main window
  (any visible top-level window owned by the pid). A process that is alive with
  the right image but shows no window in time is still `Verified`, with
  `evidence.window` false (a console launch has no window to wait for);
  `evidence.window` is true when a window was seen.
- `allow` is the launch allowlist of the binding. The server judges from the passed `allow`
  alone, by the matching rules of catalog-and-binding.md §2.3; no match is `LaunchDenied`
  (`BeforeEffect`, terminal and uncatchable, program.md §4.4). A direct caller passes `allow`
  itself; as with `provenance` (§9.3), what the lowest assurance level guarantees is a call
  that went through the runner. The server keeps no allowlist of its own: one list, passed by
  the runner.
- Path resolution: a `path` containing `\` or `/` is used as is (a relative path resolves
  against the server's working directory and is recorded); otherwise the server searches its
  `PATH`, appending `.exe` when the name has no extension. A path that resolves to nothing is
  `AppNotFound` (`BeforeEffect`); a launch that fails is `LaunchFailed` (`BeforeEffect`); a
  process that dies during the settle wait is `ProcessExitedEarly` (`MaybeAfterEffect`: the
  effect may have happened).
- The launch is a direct child process of the server: the spawn returns the pid, so
  no discovery is needed. The transport MUST NOT terminate launched applications:
  neither the runner's server transport nor the server's launch uses a job object
  (or any other tree-kill scope); teardown stops only the server process itself.
  The application therefore outlives the run — it is still there when the harness
  reads the final state after teardown.
- Result: `{pid}` (required). `evidence` carries `image` and `window` (true when a
  main window was seen during the settle wait).
- Safety: `Destructive`, not idempotent, `requiresCallId`. Verification: the process is alive,
  its image name matches and a main window was seen → `Verified`; alive with the right
  image but no window in time → `Verified` with `window: false`. No `expectKinds`: the
  observation is the check. A launch has no target (§3.3) and no entry in the expectations file.

### 5.7 `ui.get_window`

Waits for a window and returns its normalized record. Arguments: `target` (required, §5.1),
`bringToFront` (optional), `timeoutMs` (optional).

- `target` is a window record; an element path is `InvalidArgument` (`BeforeEffect`).
- The server searches up to `timeoutMs` (`0` means a single search); not found in time is
  `ElementWaitTimeout` (`BeforeEffect`).
- When `bringToFront` is true the server brings the window forward; if the foreground window
  is then not that window, `VerificationFailed`.
- Result: `{window}`, the normalized record of `target` — the window match itself (§4.1),
  JCS-stable, so a resume keeps the same fingerprint.
- Safety: `Additive`, idempotent, no `callId`. Verification: found → `Verified` (the
  observation itself). No `expectKinds`: a derivation writes the position with `expect: null`
  (`none: "VerifiedByTool"`, §7).
- The catalog declares `poll` (`intervalMs`, `probeMaxMs`); the runner bound of §5.4
  (`timeoutMs + grace`, `Cancelled`) applies.

### 5.8 `ui.close_window`

Closes a window politely. Arguments: `target` (required, §5.1), `timeoutMs` (optional),
`ownPids` (supplied by the runner when the binding asks, §5.1).

- The server searches **the current session only** (window enumeration never sees outside
  the session). Unless the match is exactly one window it closes nothing: two or more is
  `ElementAmbiguous` (terminal and uncatchable), zero is `ElementNotFound`.
- Closing is a polite close (`WM_CLOSE`) only; the tool never kills a process. (A kill needs
  its own tool and its own permission; v0 has none.)
- The server waits up to `timeoutMs` (default 5000) for the window to disappear: gone →
  `Verified`; still there → `CloseTimeout` (`MaybeAfterEffect`: the request was sent; a save
  dialog may be up).
- When the binding sets `ui.close.ownPidsOnly` (default false), the runner passes `ownPids`
  — the pids this run's `run_application` calls returned — and the server refuses a target
  whose pid is not listed with `CloseDenied` (`BeforeEffect`, terminal and uncatchable).
- Safety: `Destructive`, idempotent, no `callId` (a re-sent close after the window is gone
  is an error without effect). No `expectKinds`: a derivation writes the position with
  `expect: null` (`none: "VerifiedByTool"`, §7).
- The catalog declares `poll`; the runner bound of §5.4 applies.

### 5.9 `ui.set_text`

Sets the text of a field. Arguments: `target` (required, an element record), `text`
(required), `mode` (optional).

- `mode` is `replace` in v0; any other value is `AdapterUnmapped` at the adapter.
- The tool sets the value through the Value pattern and reads it back: equal → `Verified`,
  different → `VerificationFailed` (`evidence` holds the length and a hash only, never the
  value). Without the Value pattern the tool fails with a `BeforeEffect` error; it never
  falls back to sending keys on its own.
- Fields that transform input (maximum length, upper-casing, masks) can fail a correct set
  the same way as for `send_keys` (§5.5): a known false alarm.
- Safety: `Destructive`, not idempotent, `requiresCallId`. The accepted `expectKinds` are
  the same three as for `send_keys`, so a title change can still yield `Verified` through
  the combination table (§9.2).

## 6. Static positions

The expectations file is keyed by the **static position** of a call: the call position of
program.md §7, **before** any `~` shortening and without the run id, from which every
iteration/attempt selector `"[" n "]"` and every fan-out suffix `"#" k` are removed. Selectors
`.t`/`.e`, `.b`/`.c<k>`/`.f`, `.o`/`.r` and `:<flow>` stay. A static position is never shortened
(it has no length limit). The runner derives the same key from the unshortened position when it
looks a call up. Vectors: [`data/ui-static-position-vectors.json`](data/ui-static-position-vectors.json),
for example `main.2[3].c0.1` → `main.2.c0.1`, `main.4.b.1[3].0` → `main.4.b.1.0`.

A call that runs in a loop, a branch or a `retry` has one static position for all its runs. A
derivation tool in v0 handles only positions that ran exactly once in every reference run (§12).

## 7. The expectations file

```json
{ "flowUiExpectations": "0.1",
  "program": {"name": "gauntlet"},
  "derivation": { "tool": "truestep-expect 0.1", "floorMs": 5000,
                  "runs": [ {"id": "r1", "input": "A", "valuesWindow": true,
                             "events": {"format": "truestep-record-export-jsonl", "sha256": "..."}} ] },
  "positions": {
    "main.3": { "capability": "pad.uiAutomation.pressButton",
                "target": "Gauntlet/Save button",
                "targetSelector": { "ref": "Gauntlet/Save button", "window": [], "path": [] },
                "expect": { "kind": "elementAppears", "scope": "targetWindow",
                            "match": {"name": "Saved"}, "element": null, "withinMs": 5026 },
                "origin": "derived",
                "evidence": {"verb": "name_change", "latencyMs": [20, 26], "cause": "sameProcess",
                             "runs": 2, "proxy": true},
                "approval": {"state": "approved", "by": "reviewer", "at": "2026-11-25T15:54:47Z"} } } }
```

(`window` and `path` are abbreviated; a complete file is `examples/ui/valid/gauntlet.expectations.json`.)

- `positions` is keyed by static position (§6). Each entry has `capability`, `target` (§3.3),
  `targetSelector` (the resolved record of the target at the time the position was written, §2.5),
  `expect` (an Expect, or `null`), `origin` (`derived` | `manual`) and `approval`.
- `derivation.runs[].events.sha256` hashes the recording a derived expectation came from; it is
  provenance and is not checked at load time. `input` is an identifier of the run's input, never
  its value.
- A position with `expect: null` and `origin: derived` has `none`, one of `NoEffectObserved`,
  `EchoOnly`, `NoStableCandidate`, `AlignmentFailed`, `NotDerivable`, `VerifiedByTool`.
  `VerifiedByTool` marks a position whose tool observes its own effect and takes no Expect:
  `get_window` (found) and `close_window` (gone) seek no anchor (§12); a derivation writes
  only the position. `dropped` lists the kinds
  and classes (`unreadable`, `volatile`, `echo`, `unconfirmed`) of candidates a derivation
  discarded, never their text. `evidence.proxy` is always `true` for UI expectations (§10).
- `set_text` is `NotDerivable` in v0: no anchor rule is defined for it (§12), so a derivation
  honestly writes `Unverifiable`. Its own check (the value read back, §5.9) applies
  independently and can still yield `Verified`.
- A person can write an expectation (`"origin": "manual"`, no `evidence`); approval rules are the same.

### 7.1 `Pre` and "appears"

An Expect states a change **relative to the state before the call**. The server captures `Pre`
before it acts and writes it to `Started`:

- for `elementAppears`: whether an element matching `match` exists within `scope`;
- for `windowAppears`: the set of top-level windows of the same process (by UIA `RuntimeId`).

The schema allows no field other than those of §7.2: in particular no "absent before" flag
(a flag that could be set false would let something that was already there confirm the call).

### 7.2 Expect kinds (v0)

| Kind | Fields | Holds when |
|---|---|---|
| `elementAppears` | `scope` (`targetWindow`), `match.name`, `element` (`null` or a `$ui` reference string), `withinMs` | within `withinMs` after the call, `scope` contains an element named `match.name` that was **not** there in `Pre`. `scope` is the top-level window of the target **and the window element itself**, so a title change (an editor's `*Untitled`) qualifies; the **result** evidence (runtime, in the tool's reply; not the `evidence` of the expectations file, which is derivation provenance and never has this field) then has `self: true`. If `element` is set, that element's name is what must become `match.name` |
| `windowAppears` | `match.title`, `withinMs` | within `withinMs` a top-level window of the same process, not in `Pre`'s set, with title **equal** to `match.title` (ordinal, case-sensitive; there is no substring form in v0: a title that varies is volatile and a derivation drops it) appears (a confirmation dialog). The windows of a process include the windows it owns: UI Automation lists a message box or a modal form under its owner, not under the desktop, so a tool looks there too. **Event source (FI26):** where the platform has one, the tool starts a window-event subscription for the process **before** the effect (Windows: a WinEvent hook on `EVENT_OBJECT_CREATE` / `EVENT_OBJECT_SHOW`) and records the title of each top-level window shown from then on; the expect holds when polling finds the window **or** the subscription saw a window with that title. So a dialog answered and closed within a few milliseconds still counts (result evidence `viaEvent: true`). A backend without a subscription polls only, and a window that is gone before the first probe is then not seen (a stop, the safe side) |
| `valueEquals` | `element` (`$ui`), `value: {"arg": "<source argument>"}`, `withinMs` | the value of `element` becomes the value the call received in that argument (in the file `arg` is the name of the **source** argument; the tool receives the name of the tool argument, §5.1). A value literal is never written in the file. An expectation on the call's own target with the call's own text is an echo of the argument and is not derived |

If the condition already holds in `Pre`, the call is still made and its verification is
`Unverifiable` with reason `ExpectAlreadyTrue` (§8.2): the state that confirms it could be left
over from the previous run (a "Saved" label that was never cleared).

### 7.3 Declared kinds

A tool accepts an `expect` only if its catalog action lists the kind in `expectKinds`
(check U4).

### 7.4 Approval

`approval.state` is `proposed`, `approved` or `rejected`. A derivation tool writes only
`proposed`. Only a person turns it into `approved`/`rejected` (a review tool shows the call, the
chosen expectation, the latencies and the number of runs, and the kinds of the dropped
candidates; it writes `by` and `at`). Positions with `expect: null` are approved too ("nothing
is the intent"); unapproved positions are listed as not reviewed in the load report.
Rewriting the file changes its hash; a tool that does so reports the new hash for the binding.

**Carry-over on re-derivation.** A new derivation yields a new `proposed` file. A tool may carry
an approval over to a position whose `target`, `targetSelector` and `expect` **without
`withinMs`** are JCS-equal to the approved one (`evidence` may differ). If `withinMs` became
narrower the difference is shown for a person to decide. A changed wording means the application
changed: a person reviews it.

## 8. Errors and reason codes

### 8.1 Error codes of the UI tools

| Code | Timing | Catchable |
|---|---|---|
| `ElementNotFound`, `ElementWaitTimeout`, `ElementDisabled` | `BeforeEffect` | yes. They are domain codes; the adapter maps them to the source's error names (the names are marked `guessed` where the source documentation does not pin them). `ElementDisabled`: the element to press or click is not enabled; nothing was done |
| `FocusLost`, `ElementAmbiguous` | `BeforeEffect` | **no: terminal and uncatchable** (program.md §4.1; listed in `uncatchableTerminal` of `data/halting-codes.json`). No `catch` arm, not even `*`, matches them, `retry` never retries them, the run ends `failed`. They are flow's own safety refusals, not errors of the source: a converted "on error continue" that skipped the input and then saved would turn a missing value into a `Verified` save |
| `AppNotFound`, `LaunchFailed` | `BeforeEffect` | yes. Domain codes of the launch (§5.6): the path resolves to nothing, the launch failed |
| `LaunchDenied`, `CloseDenied` | `BeforeEffect` | **no: terminal and uncatchable** (program.md §4.1, §4.4). The environment permits no such launch or close (§5.6, §5.8): a fact about the environment, not a failure of the source program, so a converted handler must not skip past it |
| `CloseTimeout`, `ProcessExitedEarly` | `MaybeAfterEffect` | only with a `maybeAfterEffect` arm (program.md §4.1). The close was requested and the window is still there; the launched process died during the settle wait (§5.6, §5.8) |
| `InvalidArgument` | `BeforeEffect` | yes. An unparsable `text` (§5.3), an `expect` the tool does not accept, an element where a window record belongs (or the reverse), a value that is not a window record (§4.1, §5.1) |
| `OutcomeUnknown` | `MaybeAfterEffect` | no (halting). An exception after the tool pressed or sent: the input may or may not have arrived |
| `VerificationFailed` | `MaybeAfterEffect` | no (halting), as in program.md §4.4. The effect may have happened; a person resolves it |
| `InternalError` | as reported | no (halting). An unexpected exception while searching, or while moving the focus, is never reported as `ElementNotFound`. There is no separate "focus failed" code: a focus that the tool moved but that did not take (`ui.focus_element` re-reads it) is `VerificationFailed` |
| `IdempotencyKeyReused`, `InFlight` | `BeforeEffect` | no (halting). The framework codes of program.md §4.4; `InFlight`: the same `callId` is still running in this server |
| `Cancelled` | `BeforeEffect` | as the registry says (program.md §4.4). **Raised by the runner**, not by the server: a polling tool did not answer within `timeoutMs + grace` (§5.4). It is not in the tool's `errors` list |
| `ExpectAlreadyTrueLimit` | `MaybeAfterEffect` | no (halting). **Raised by the runner** (§8.2) after the call that exceeded the configured limit of `ExpectAlreadyTrue` results; that call was made, its result is not recorded |

`ImplicitTargetUnresolved` is a conversion/load result (§4), not a run error.

### 8.2 Reason codes of `Unverifiable`

`NoValidatedExpect` carries `expectState`, one of: `none` (the position is approved with
`expect: null`), `proposed`, `rejected`, `absent` (no file or no entry), `unattested` (an
`expect` without `provenance`, §9.3). The **server** sets `expectState` only for `unattested`:
for every other state it received no `expect` and cannot know why. The **runner** knows the
other four and reports them itself: per UI call in its own run record (`position`, `capability`,
`expectState`, effective `withinMs`), in the load report (U6) and in the counts it prints at the
end of the run. `ExpectAlreadyTrue` is added to the registry
(catalog-and-binding.md §1): the expectation held in `Pre`. A runner counts `ExpectAlreadyTrue`
results and may halt on a configured count (a program restarted without restarting the
application finds the previous run's label on every press): the run then halts with
`ExpectAlreadyTrueLimit` (§8.1) when more calls than the limit ended `ExpectAlreadyTrue`. The
limit is the optional `ui.maxExpectAlreadyTrue` of the binding (§1); a runner may offer a command
line option that overrides it. With no limit the results are only counted.

## 9. Verification at run time

### 9.1 Two levels

1. **The tool's own check**, independent of the files:

   | Tool | Own check |
   |---|---|
   | `ui.focus_element` | re-reads the focus: `Verified` |
   | `ui.send_keys` | §5.5 |
   | `ui.wait_element` | `Unverifiable` (`Declared`) |
   | `ui.press_button`, `ui.click_element` | none: without an `expect` the result is `Unverifiable` (`NoValidatedExpect`, with `expectState`) |
   | `ui.run_application` | the process is alive with the expected image name: `Verified` (§5.6) |
   | `ui.get_window` | found: `Verified` (§5.7) |
   | `ui.close_window` | gone: `Verified` (§5.8) |
   | `ui.set_text` | the value read back equals the text: `Verified`, else `VerificationFailed` (§5.9) |

2. **The state of the position decides only what `expect` the runner passes**:

   | Position | Runner | Result of the `expect` |
   |---|---|---|
   | `approved`, `expect` set | passes `expect` and `provenance` | `Verified` (`evidence` holds `provenance`), `VerificationFailed`, or `Unverifiable` (`ObserverFailed`, `ExpectAlreadyTrue`) |
   | `approved`, `expect: null` | passes nothing | own check (`expectState: none`) |
   | `proposed`, `rejected`, no entry, no file | passes nothing | own check (`expectState`: `proposed`, `rejected`, `absent`) |

### 9.2 Combination

When a call has both an own check and an observed `expect`:

| own ＼ expect | `Verified` | `VerificationFailed` | `Unverifiable` (`ExpectAlreadyTrue`, `ObserverFailed`, `unattested`) | not passed |
|---|---|---|---|---|
| `Verified` | `Verified` | `VerificationFailed` | `Unverifiable` (the expect's reason; `evidence.selfCheck: Verified`) | `Verified` |
| `Unverifiable` | **`Verified`** (`evidence.selfCheck` holds the own reason) | `VerificationFailed` | `Unverifiable` (the expect's reason) | `Unverifiable` (the own reason; for `NoValidatedExpect` with `expectState`) |
| `VerificationFailed` | `VerificationFailed` | `VerificationFailed` | `VerificationFailed` | `VerificationFailed` |

A tool without an own check is the row "`Unverifiable`". An own `Verified` is never lowered by an
observed `Unverifiable`, but the result becomes `Unverifiable` so the weaker part is not hidden.

`VerificationFailed` halts the run (program.md §4.3): the call was made, so the effect may have
happened. A person resolves it.

### 9.3 Provenance and the trust boundary

`expect.provenance` is `{"position": "<static position>", "state": "approved"}`. The tool copies
it into the `evidence` of a `Verified`. The rule: **a generic UI tool's `Verified` means "the
expect it was given was observed"; whether the expect was approved is the caller's (the
runner's) responsibility.** An `expect` without `provenance` is observed but the result is
`Unverifiable` (`NoValidatedExpect`, `expectState: unattested`).

`provenance` is an unauthenticated string. A client that calls the tool directly (an agent over
MCP) can write `"state": "approved"` and obtain a `Verified`. Therefore: **what the Level 0
check guarantees is the result of a call that went through the runner.** A `Verified` of a direct
call is worth as much as its caller. A signature on `provenance` with a key shared between runner
and server is a possible later addition and is not part of v0.

### 9.4 Reconciliation

A resumed or reconciled call (same `callId`) is `Done` only if `Started` recorded `Pre` (the
presence or window set) and the expected thing was **absent** then and **present** now. If `Pre`
was not recorded the answer is `OutcomeUnknown`; so it is when the thing cannot be observed. An
expectations-file Expect is never evidence for `originalProvesNotApplied`: a missing label does
not prove that nothing was saved. (The lowest assurance level never resumes; this is stated for
the levels above it.)

## 10. False negatives and the observation window

A UI expectation is a **proxy**: it is a sign that appears when the business effect happened, not
the effect (a saved file or a database row is confirmed by a call of another domain). `Verified`
means the sign was observed.

- A false negative (the effect happened and the sign did not show or came late) is resolved
  toward stopping: stopping and asking is better than reporting an unconfirmed success as
  confirmed. The measures against it are the time window, recorded latencies, and choosing the
  last state rather than an intermediate one ("Saving...").
- **`withinMs`** of a derived expectation = (the largest observed latency) + `floorMs`; `floorMs`
  is an argument of the derivation (default **5000 ms**) and is recorded in `derivation.floorMs`.
  A person who sees an application that answers slowly has two options: widen the window and
  approve again, or `reject` the position.
- The binding can only **raise** the floor with `ui.expectFloorMs`. The **effective**
  window the runner passes is deterministic (so two runners produce the same calls):
  - a derived expectation: `withinMs − derivation.floorMs + max(derivation.floorMs, expectFloorMs)`;
  - a manual expectation: `withinMs + max(0, expectFloorMs − 5000)`;
  - with no `expectFloorMs`, the value of the file.
- A probe takes up to about half a second, so a window of 5000 ms around a response of 5000 ms
  fails by timing. For slow applications raise `expectFloorMs`; the load report (U6) shows the
  effective windows.
- After a stop caused by a false negative: first resolve the stopped run (where the runner
  supports it), then fix the companion files and the binding; the other order makes the resume
  fail with `BindingChanged`.

## 11. Load-time checks

These extend program.md §9. All are reported before anything runs; U1 to U5 and U7 reject
(U7 warns for a non-literal path), U6 only reports.

| # | Check | On failure |
|---|---|---|
| U1 | Both companion files validate against their schemas (for the selectors file this includes the v0 attributes and operators and `ProcessName` only in `window` steps) and their SHA-256 equals the binding's | reject |
| U2 | Every `$ui` and `uiContext` of the program, and every `element` reference of an expectation, exists in the selectors file; a `$ui` argument is passed with a `selector` entry of the adapter | reject |
| U3 | Each position of the expectations file is a static position of the program; `capability` and `target` (§3.3) are equal to the call's; the position's `targetSelector` JCS-equals the resolution of the target in the current selectors file (`ExpectationsStale`). Done **statically at load time**, before the first call | reject |
| U4 | A tool that receives an `expect` declares the `expect` argument and its kind in `expectKinds` | reject |
| U5 | Every call of a source capability with `implicitTarget: true` has a `uiContext` | reject |
| U6 | Per position of an effectful UI call: the `expectState` counts, the `uiContext` strength counts, the effective `withinMs`; the static lower bound of `Unverifiable` (for example literal sends that contain a special key and have no `expect`). The number of `ExpectAlreadyTrue` is known only at the end of a run | report |
| U7 | For each call bound to `ui.run_application`: the binding has a non-empty `ui.launch.allow` (catalog-and-binding.md §2.3). A literal `path` matches an entry (name, path, arguments; `sha256` is not checked at load time). A non-literal `path` is warned (the server checks at run time) | reject (warn for a non-literal `path`) |

Why U3 rejects: applying an expectation to another call is the worst error, and continuing with
everything silently `Unverifiable` would discard approved confirmations. To proceed, derive
again or remove `expectations` from the binding.

## 12. Reference runs and derivation (informative)

An expectations file is normally derived from **reference runs**: the original flow is run in
its source tool two or more times, one of which has a different input, while a recorder observes
only the target application. A run needs a start mark and its input value (kept locally, the file
holds only an identifier). Value capture is off by default; only `valueEquals` needs a run with
it on.

The derivation reads a neutral event shape (one JSON object per line): `t`, `seq`, `verb`,
`actor`, `subject{name, automationId, className, controlType, processId}`, `causedBy` (the `seq`
of the input event that probably caused this one) with `causeConfidence` (`sameElement`,
`sameProcess`, `timeWindowOnly`), `before` and `after` (`{kind: Text, text}`, `{kind: Empty}`,
`{kind: Masked}` or `{kind: NotRead}`), and `label` (the text of a `mark` event, which can carry
the start mark of a run). A `key` event optionally carries `app: {pid, exe?, title?}`: the
process that received the keys (its pid, with the executable name and the window title when
the recorder knows them). A reader copies it from the recorder's export; the recorder itself
needs no change. A reader for
the export format of **truestep-record** (an open-source recorder) is one implementation of the
input. The rules a derivation tool follows (anchor events by target, drop decorative
elements, classify candidates as `unreadable`, `volatile`, `echo`, `unconfirmed`, `stable`,
choose by cause, kind and latency, prefer "none" over inventing a candidate) are not part of
the file format. Only the file is normative.

A `send_keys` call whose target is a window — a window `$ui`, a threaded record (§4.1), a
synthesized screen (§4.2) or a launch-resolved target (§4.3) — anchors at the first `key`
event after the previous anchor (or the start mark) whose `app.exe`, normalized as in
catalog-and-binding.md §2.3, equals:

1. the executable name of the literal path of the nearest application launch in the same
   block (the §4.3 search; adjacent or not);
2. else the `ProcessName` `eq` value of the screen's window (the §4.3 collection;
   synthesized screens carry no `ProcessName`, so rule 1 only);
3. else the first `key` event after the most recently touched element; none is
   `AlignmentFailed`.

The anchor matches `app.exe` only, never `pid` (§14). Key `count`s are never used: repeated
keys are coalesced and the count is unreliable.

A call with no target (an application launch, a send whose threading failed — defined as the
call having no target, §3.3) gets no position: there is nothing to write it about. The
positions of `get_window` and `close_window` seek no anchor; a derivation writes only the
position (`expect: null`, `none: "VerifiedByTool"`, §7). `set_text` seeks no anchor either
(`none: "NotDerivable"`, §7).

For the last call of a flow there is no next anchor, so the derivation looks for effects only in
a **tail window** after it (default 3000 ms; `truestep-expect derive` and `review` take
`--tail-ms`). For every other call the window ends at the next anchor; an event whose `causedBy`
names the anchor counts wherever it falls.

## 13. Privacy

A derived expectations file may contain only: the `match` text (a label or a window title) of an
approved Expect. Not the text of dropped candidates, not input values, not raw event paths, not
window handles. `valueEquals` states a relation to an argument, never a value. A review tool
should flag a `match` text that contains **any digit** (`digits`; four or more in a row are `digit-run`), a long sentence, an e-mail address, a
substring of a reference-run input, or of the OS user or machine name: a label can hold the
user's data (the logged-in person's name, a customer name read from a database). Such an
expectation is `rejected`. The files belong to the user's project, next to the program.

A label that carries a count or a counter (`状態: 保存済み (1 件)`) is the main false-negative source seen on a real application: two
fresh reference runs both show `(1 件)`, so no derivation can see that the number varies, and the expectation then halts a correct
save from the third save on (and is `ExpectAlreadyTrue` on the second). The Expect vocabulary has no prefix or pattern match
(a name is compared for equality; adding one would widen what `Verified` means), so v0 keeps `Verified` strict and puts the decision with a person:
`truestep-expect derive` marks such a position `[FLAG digits ...]` in its summary, and `review --approve-all` **skips** it (exit 1) until it is
approved by name with `--approve POS --allow-flagged` or rejected. The file format is unchanged (flags are computed, never stored).
A flagged label is right only when the number is a constant of the flow (a step number, a fixed unit); otherwise reject it, and the call is
`Unverifiable` / `NoValidatedExpect`, which is honest.

## 14. Limits

- An expectation is a proxy, not the effect (§10).
- The same label repeated in a loop is `ExpectAlreadyTrue` from the second press on.
- A derivation handles straight-line flows only.
- A flow run twice against one application instance repeats its typing (fields are not cleared; PAD does the same). The runner does not clear or announce
  application state; the `ExpectAlreadyTrue` count is the only sign.
- Until a recorder reports element identity for label events, `elementAppears` matches by name
  and can be satisfied by another element of the same name.
- A send into a field that transforms its input can stop with a false alarm (§5.5).
- Many sends into a window stay `Unverifiable`: there is no stable sign of the effect (the
  title already changed). An approved "none" counts them honestly.
- Which executables may start is the environment's decision, in the binding's `ui.launch.allow`
  (catalog-and-binding.md §2.3); a launch carrying arguments is denied unless an entry allows it.
- With two windows of the same executable in the reference runs, a window anchor can pick the
  wrong window: v0 matches `app.exe` only, never `pid` (§12).
- Whether the final text equals the source tool's text is observed by the test harness, not
  judged by the runner: a window send cannot read back (§5.5).
