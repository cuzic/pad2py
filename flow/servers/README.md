# flow I/O MCP servers (F# probe)

Each action is defined once in the F# DSL (`Truestep.Flow.Actions/Dsl.fs`); the MCP tool, JSON schemas,
annotations, error codes, `callId` handling and the capability catalog are all derived from it.

- `Truestep.Flow.Actions/` DSL + shared runtime + MCP adapter
- `Truestep.Flow.Fs/` stdio server: `fs.copy_file`, `fs.read_text`, `fs.delete_file` (`Actions.fs`) and 15 more in `Extra.fs`
  (`fs.write_text`, `fs.move_file`, `fs.rename_file`, `fs.write_base64`, `fs.read_base64`, `fs.file_exists`, `fs.folder_exists`, `fs.list_files`,
  `fs.list_folders`, `fs.create_folder` (optional `name`: creates `path`/`name`), `fs.delete_folder`, `fs.empty_folder`, `fs.copy_folder`, `fs.move_folder`, `fs.rename_folder`).
  Reads with nothing to confirm declare `unverifiable`; every other action has `capturePre` / `guard` / `verify` / `rebuild`.
- `Truestep.Flow.Zip/` stdio server: `zip.compress` (optional archive `comment`; appends to an existing archive; verified by reopening it and comparing size + CRC-32 of
  each entry with its source) and `zip.extract` (verified by size + SHA-256 of each extracted file against the archive entry).
  No password support (System.IO.Compression has none), so there is no password field.
- `Truestep.Flow.Tests/` golden runner over `tests/golden/<action-id>/*.json` (goes through a real MCP client),
  plus in-process runtime tests (in-flight duplicates, restart and owner, cancellation, reconcile, observation failures)
- `e2e/client.py` official Python SDK check: `uv run --with mcp python truestep/servers/e2e/client.py`
- `catalog.json` generated (all servers): `dotnet run --project truestep/servers/Truestep.Flow.Tests -- catalog > truestep/servers/catalog.json`
- `tests/vector-coverage.json` generated: `dotnet run --project truestep/servers/Truestep.Flow.Tests -- vector-coverage > truestep/servers/tests/vector-coverage.json`.
  `Truestep.Flow.Tests/Vectors.fs` runs the conformance vectors of the areas fs and zip against the actions through the runtime
  (`Runtime.invoke`), with an explicit PAD action -> tool mapping table. A vector with no tool is `notImplemented` (not a failure);
  a vector whose guessed expectation contradicts the F# behaviour on purpose is `divergent` (reason in `divergences`).

Run tests: `dotnet run --project truestep/servers/Truestep.Flow.Tests`

Safety has two axes: effect (`ReadOnly | Additive | Destructive`) and `idempotent`. The class may depend on the
arguments (`safetyBy worst f`); the catalog and the MCP hints state the worst case. `callId` is required exactly
when the worst case is not idempotent.

Verification (flow spec): every action declares `verify "how" (fun a -> Intended|Original|Neither ev|Unobservable reason)`
(with `capturePre` / `guard` / `rebuild`) or `unverifiable "reason"`; neither or both fails at registration.
`capturePre` is the only place that decides (destination name, what to do); `guard` re-checks right before the effect and fails
`PreconditionChanged` (BeforeEffect) if the world moved; `run` executes what Pre decided and derives nothing from the world.
Every success carries `verification: {status: Verified, evidence}` or `{status: Unverifiable, reason}`; a `run` that succeeded but is
not confirmed returns `VerificationFailed` (MaybeAfterEffect; BeforeEffect for a read-only action). A verifier that cannot look
(throws, times out) is `Unobservable`: the result is Unverifiable with `ObserverFailed: ...`.
A retry of an Unknown callId runs `verify` as the reconcile probe: Intended -> Done; Original -> NotSent (run once more) only if
the action declares `originalProvesNotApplied` AND `run` never reported success; otherwise (and for Neither / Unobservable) OutcomeUnknown.
The journal has an owner (`Owner.current()` = pid@start time): `Restart(isOwnerAlive)` makes only entries of dead owners Unknown.
Fault injection for tests: build the actions from an `FsOps` record (`Truestep.Flow.Fs.Actions.make ops`); the server uses `realOps`. There are no global hooks.

Errors: on failure `structuredContent` is omitted and `{code, message}` is in `_meta["truestep/error"]` and in the text.
Every error case is tagged `BeforeEffect` (not cached, retry is safe) or `MaybeAfterEffect` (a retry gets `OutcomeUnknown`).

## Call journal (durable `callId` store)

Every server keeps a journal per user: `$XDG_STATE_HOME/truestep/journal/<server>/` (default `~/.local/state`; `--journal-dir`
overrides, `--instance <name>` makes `<server>.<name>`). The fingerprint keys (HMAC-SHA256, 32 bytes, file mode 0600) are in
`$XDG_CONFIG_HOME/truestep/keys/journal-keys.json`, never in the state directory. Options: `--journal=none` (no journal: actions
that take a callId are not registered), `--journal-retention-days <n>` (default 7), `--journal-allow-volatile` (tmpfs, tests),
`--journal-allow-short-retention` (under one day, tests). Start-up refuses a directory on a file system that is not known to keep
locks and fsync right, a directory others can write, and a directory that has segments but lost its `journal-id`.

How it works (`Truestep.Flow.Actions/Journal.fs`): one append-only segment per process (`seg-<ULID>.jsonl`, one JSON row per line with a
CRC-32), a `Claimed` row, a `Started` row (with the pre-state) that is fsync'd BEFORE the effect, and a `Finished` row that is
fsync'd BEFORE the reply. The owner of a segment is the process that holds an OS lock (`flock`) on it: a lock that can be taken
means the owner is dead, and a live process adopts the dead segment (copies the newest row of every key, writes an `Adopted` row
as the commit point, deletes the source). Decisions that are not "the owner continues its own call" are made under the short
directory lock (`journal.lock`) after re-reading all segments. The state table of every row and event is in
`Truestep.Flow.Tests/JournalTests.fs` (one case per row id, plus a state x event matrix).
`initialize` reports `_meta["truestep/journal"] = {journalId, retentionDays, retentionFloorDays, level, impl, now}`.
Every action that takes a callId must declare `spawns true|false` (no default); `preVersion` and `durableEffect` are optional.

Tests: `Truestep.Flow.Tests/JournalTests.fs` (in-process; a journal object that is disposed behaves exactly like a dead process),
`Truestep.Flow.Tests/CrashTests.fs` (kill -9 of the real server process at six points, through the test-only `Truestep.Flow.CrashHost`; the
shipped servers contain no fault code, only the `IJournalIo` seam), the golden runner's `restart` step, and
`truestep/tests/test_journal_cli.py` (read-only `truestep-journal list|show`, `truestep/src/truestep/journal_cli.py`).

Not done yet (TODO): Windows (locks, Job Objects for spawned children, `bootId`, DPAPI keys, NTFS/ReFS check: the journal refuses to
start on a non-Linux OS); per-call proof that spawned children have stopped (a tool that declares `spawns true` is never given
`NotSent`, its unconfirmed calls become `Unknown` with `executorsUnproven`); the mutating commands of `truestep-journal`
(`resolve`, `release`, `gc`, `quarantine`, `rotate-key`, `gc-keys`); `_meta["truestep/replayed"]` and the per-call
`_meta["truestep/journal"]`; the runner's `_meta["truestep/run"]` on `Pending` notes; ballast files and `fallocate`; wall-clock jump
detection; a check that `journal.lock` is still the same file and that the directory belongs to the current user.

Windows-only behaviour (cp932 `system-default` via GetACP, case-insensitive `SameFile`, NTFS file id) is not tested on Linux; see flow spec
`system-default` is UTF-8 on non-Windows (pinned by a golden marked `onlyOn: non-windows`).

Typed arguments: declare a handle once (`let source = Arg.path "source" "..."`, `Arg.enumOr<IfExists> ...`, `Arg.optional`,
`Arg.list`, `Arg.int` (int64: any integral JSON number in the int64 range, `1.0` and `1e3` included; a JS client cannot represent integers above 2^53-1, so values beyond that go through `Arg.decimal` as a string), `Arg.decimal` (a string, exactly representable in System.Decimal, strict grammar `^-?[0-9]{1,29}(\.[0-9]{1,28})?$`, no rounding; the scale is kept, so `1.5` and `1.50` are different values to the body and to the idempotency fingerprint), `Arg.dateTime` (RFC 3339 with an offset; fraction at most 7 digits, seconds 00-59, not `-00:00`; the published `pattern` is the validator's grammar; the offset is kept: the same instant in another offset is a different value and a different fingerprint), `Arg.secret`), add it with `arg source`,
read it with `a.Get source`. The handle decides schema, validation and the F# type; a duplicate name, a reserved `callId`
or a default that does not fit fails at registration. A Secret argument is a reference (`{"$secret":{"id","version"}}`) and
cannot be read in `capturePre`; a Pre holding a `$secret` is refused. The catalog (schemaVersion 6) lists, per action, the
verify `timeoutMs`, `settleMs` and `reasonCodes`, and at top level every `unverifiableReasonCodes`. A test fails when
`catalog.json` is stale or goldens and catalog disagree.
