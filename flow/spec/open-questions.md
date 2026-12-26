# Open questions (v0)

Not decided in this draft. Each item says what v0 does meanwhile.

## Program

1. **Stable statement ids.** `callId` positions are indices, so inserting a statement shifts the
   positions after it; resume (a replay of the run history keyed by position) therefore requires
   the identical program. A converter-assigned
   stable `sid` per statement would allow resuming a slightly fixed program. v0: indices, resume
   only with the same program hash.
2. **`goto` and flowcharts.** PAD labels/`GOTO` and UiPath flowcharts are graphs. v0 rejects what
   a converter cannot structure. How much structuring (loops from back-edges, a state-machine
   lowering inside one flow) a converter should attempt is open; measure on real flows first.
3. **Catching `MaybeAfterEffect`.** v0 requires an explicit per-arm opt-in. Should the opt-in also
   require a reconcile step (call a read capability) before continuing? Not specified.
4. **Loop limit defaults.** A converted `while` has no natural limit. v0: the converter picks one
   and reports it. A program-level default may be simpler.
5. **Conversion report schema.** Fixed in [conversion-report.md](conversion-report.md) (v0.1); whether it should carry source line numbers (the PAD parser does not keep them) is open.
6. **`switch`.** Lowered to `if` chains in v0. A native `switch` would keep positions shorter and
   closer to the source.

## Values and expressions

7. **`double`.** UiPath uses `Double` widely; v0 has only `decimal`. A converter maps `Double` to
   `decimal` and reports it; results differ for values a double cannot represent exactly
   (`0.1 + 0.2`). Add `double` with `R` round-trip formatting, or keep decimal-only?
8. **`any` and nullability.** `null` is in every type and `any` exists for converter output. A
   stricter v1 (non-null types, no `any`) would move more errors to load time.
9. **Equality of lists, records and tables.** `TypeMismatch` in v0 (.NET compares references).
   Structural equality would need a definition for tables (column order, cell types).
10. **Culture set.** v0 supports `invariant` and `ja-JP`, pins the one culture-dependent pattern
    (`G`) literally, and records ICU samples with the vectors. Which other cultures, and how
    to pin their patterns, is open.
11. **XML, hashing, regular expressions.** Pure, and present in source flows, but not in v0.
    Regular expressions are the hardest: .NET `Regex` is the reference and differs from other
    engines (escape rules, lookbehind, Unicode classes). Probably a capability rather than an
    expression function.
12. **Time zones.** `datetime` always carries an offset; zones appear only in `parseDateTime` and
    `flowir.now` (IANA ids, a bundled tzdb of a declared version recorded per run; resume refuses on a
    version mismatch). A zone-aware `date.inZone` is open.
13. **PAD-compatible functions.** `pad.add`, `pad.eq` exist because PAD coerces. Which other PAD
    behaviours need a `pad.*` function (text to number conversion, date display) is open, and
    should follow VM-verified vectors only.

24. **List and table functions.** v0 has `count/item/append/insert/remove/contains/filter` for lists
    and `rowCount/columns/row/cell/column/rows/filter/addRow` for tables. PAD and UiPath also sort,
    reverse, slice, deduplicate, merge, subtract, join and update cells; those source actions are
    reported as `unsupported` until each has an exact definition and vectors.
25. **Run history size.** The history stores results of calls (program.md §10); large tables make
    it large. Storing only a digest for results the program does not use, or a reference to a
    side file, is open.

## Capabilities and bindings

14. **Catalog gaps** (catalog-and-binding.md §1): server identity, more `x-flowir-type`s,
    per-action version. Source-namespaced names need no `aliases`: a source capability binds to a
    tool through an adapter (catalog-and-binding.md §2.2), and the source catalog declares the
    shape only (§4a).
15. **Handles.** v0 forbids handles in non-idempotent capabilities and makes them non-resumable;
    resources (program.md §5.1) cover the cross-call cases. Whether handles are still needed, and
    whether resources may be passed to sub-flows or stored in variables, is open.
16. **Large tables.** By value up to 16 MiB. Paging or table handles later.
17. **How connections reach servers.** v0 says `initialize` `_meta`; a configuration file passed
    at start-up would also work and is simpler for third-party proxies.
18. **Pinning `http` servers.** Only a self-declared version can be checked. Signed catalogs?
19. **Binding safety stricter than the tool catalog** (catalog-and-binding.md §2.1) changes the
    runner's decisions but not the wire (`callId` is sent iff the tool catalog says so). Is that
    enough, or should a stricter binding make the runner refuse automatic retries entirely?

## Secrets

20. **Remote provisioning.** v0 requires typing secrets on the target machine. An administrator
    encrypting for a machine's public key (enrolment, sealed boxes) would help fleets.
21. **Service accounts.** A runner running as a service user needs the secrets set as that user
    (DPAPI `CurrentUser`). `LocalMachine` scope would let any local user decrypt; not allowed in
    v0.
22. **macOS** and a libsecret key provider.
23. **Secrets in UI procedures.** Typing a password into a window through UI automation exposes
    it to the screen and to accessibility clients. Which UI procedures may accept a `secret`, and
    whether L0 runtimes may, is open.
