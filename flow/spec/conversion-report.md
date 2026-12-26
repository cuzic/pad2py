# Conversion report

Schema: [`schema/conversion-report.schema.json`](schema/conversion-report.schema.json).

A converter (`pad2flowir`, `uipath2flowir`) writes a report next to every program it produces
(program.md section 8). The report is JSON, **deterministic** (the same source and options give
the same bytes) and contains no absolute paths and no secret values. A converter MUST NOT drop a
source construct without an item: **every source construct it visits has exactly one item**.

```json
{
  "flowirReport": "0.1",
  "converter": "pad2flowir 0.1.0",
  "source": { "tool": "pad", "file": "daily.txt" },
  "program": "daily",
  "summary": { "items": 12, "converted": 9, "approximated": 1, "unsupported": 2, "ignored": 0,
               "byKind": { "action": { "converted": 7, "approximated": 1, "unsupported": 1, "ignored": 0 } } },
  "items": [
    { "path": "main/3", "action": "Folder.Copy", "kind": "action", "status": "converted", "emits": "call" },
    { "path": "main/4", "action": "GOTO MyLabel", "kind": "keyword", "status": "unsupported", "emits": "unsupported",
      "reason": "GOTO: labels and goto are not in flowir v0" } ],
  "unsupported": [ { "path": "main/4", "action": "GOTO MyLabel", "reason": "GOTO: labels and goto are not in flowir v0" } ],
  "assumptions": [ { "code": "loop-max-default", "path": "main/5", "detail": "...", "value": 100000 } ],
  "secrets": [],
  "notes": [ "Convention: ..." ]
}
```

| Member | Meaning |
|---|---|
| `items` | one per source construct, in source order. `path` is the converter's position of the construct in the source (PAD: `main/<i>/...`; UiPath: `<flow>/<activity path>`; the same text is in the `origin.path` of the statement it produced). `action` is the source action or activity (`Text.Trim`, `If`), `kind` the source construct class, `emits` the flowir statement kind it became (`call`, `if`, `try`, ..., `inline` when it only groups statements, `note` for a comment kept as a statement `note`, `none` when it needs no statement) |
| `status` | `converted`: exact. `approximated`: converted with a stated difference (`notes`: a coercion that had to be assumed, a capability name that no catalog defines yet, ...). `unsupported`: not converted, an `unsupported` statement stands in its place and a runner rejects the program (`reason` is required). `ignored`: a construct without effect (comment, disabled activity) |
| `unsupported` | the unsupported items again (path, action, reason), for readers that only want the gaps |
| `assumptions` | every choice the converter made that the source does not state: an inferred loop limit (`loop-max-default`) or a clamped one (`loop-max-clamped`), retry defaults, a time zone, a renamed variable, a secret to provision. `value` is the value chosen |
| `secrets` | secret ids the program references; provision each (`flowir secret set <id>`) |
| `notes` | conventions that apply to the whole program (naming of capabilities and arguments, typing) |

A converted `catch` or `retry` is always `approximated`: the source handled all errors, the
program handles only `BeforeEffect` ones (program.md §4.1). PAD `ON BLOCK ERROR` modes are lowered
per action (REPEAT ACTION and NEXT ACTION wrap each action of the block on its own; the default
leaves the block); a mode that cannot be expressed exactly (named case on a block, go to label or
beginning of block, mixed modes) is `unsupported`.

A construct that contains other constructs and is unsupported makes all of them unsupported: each
nested construct has its own item (`reason`: `inside unsupported <path>`), so the counts show the
real size of the gap.

`summary` is computed from `items` (`items` = number of entries; the four status counts add up to
it; `byKind` counts by `kind`).

## Secrets in converted output

Two layers keep secrets out of programs and reports:

1. **Structural (conversion time).** Only arguments known to be password/credential parameters (by
   parameter name; a connection-string parameter is also checked for `Password=`/`Pwd=`) are treated
   as secrets. A pure string literal becomes a `$secret` reference (assumption `secret-to-provision`,
   "plaintext password in source; provision as secret"); the item is `approximated`. If the value
   is computed (variable reads such as `%Pw%`, a VB expression), it is **kept as the expression**; the
   item is `approximated` with the note that the variable carries a secret and should be bound to a
   `$secret` at its source. Credential **outputs** (UiPath `GetSecureCredential`, ...) assign the
   password variable from a `$secret` reference (assumption wording: "credential output"); UiPath
   `GetPassword` with a DPAPI input becomes `assign pw <- $secret` (the blob is never copied).
   Secrets cannot be composed into strings in v0, so a value in a password/credential position has exactly two
   accepted shapes (both converters, any expression form): a pure literal (a `$secret` reference plus a
   provision entry; a concatenation of literals counts as a literal) or a pure single variable read (kept,
   with the bind-to-secret note). Any other shape (conditional, concatenation with a variable, function call,
   interpolation mixing, a PAD `%'lit'%` expression, ...) makes the statement `unsupported`: "inline
   credential in connection string/value; move the credential into the binding as a secret". A statement is
   credential-bearing (fail closed by construction; checked for EVERY source node of EVERY kind -- actions,
   SET, conditions, loop bounds, calls, LogMessage/WriteLine/Throw/Assign, variable defaults, unknown
   attributes -- by one generic walk of the node's own fields before any per-kind conversion) when an argument sits in a credential parameter position
   (any value type: text, number, expression, PAD `%...%`) or any source text inside any of its arguments
   (conditionals, calls, nested expressions included) contains a `key=` (whitespace, tabs and newlines allowed before `=`) whose key token (start of the text, after
   `;`, a quote or a bracket) contains `pass` or `pwd` as a substring, case-insensitive (`Jet OLEDB:Database
   Password`, `UserPass`, `PWD`). This over-blocks `passed = 1` or `?bypass=1`; that is loud and accepted. PAD
   comments are checked the same way: a credential-bearing comment becomes the note "comment omitted: contained
   a credential-like key". UiPath annotations are dropped. A number in a
   credential position is a literal. A credential-bearing statement that is not one of the two shapes is
   unsupported, and its `raw`, `reason`, notes and every report field are generated from templates only: no
   argument text appears, and nothing is partially redacted. In every unsupported case the ENTIRE value text
   (the whole connection string for a connection string) is replaced by `<redacted>` wherever it would
   appear (raw, reasons, notes, report, program); no part of it is ever emitted. The `raw` of an
   unrecognised source line that names a credential key (`Password:`, `Pwd=`, ...) is replaced as a whole
   by `<redacted>`.
2. **Safety net (final pass).** Matches only unambiguous secret material in its exact serialized form
   (a DPAPI literal, an encrypted-value token `P'<base64>'`, the bare UiPath DPAPI blob `AQAAANCMnd8BFdERjHoAwE/Cl+s...`); never free text such as `Key: value`. If it
   fires, the item is marked `approximated` with a note and an assumption `secret-redacted` is added;
   text is never altered silently.

Plaintext that is not in a password parameter (for example `SET Pw TO $'''hunter2'''`, or an
`Authorization: Bearer ...` header string) is copied verbatim: the converter does not guess. The
`raw` of an unrecognised source line that names a credential key is replaced as a whole (see above).

## Guarantee and scope

What the converter guarantees:
- (G1) A value in a known credential parameter position never appears in the output, except in the two accepted
  shapes (a `$secret` reference, or a pure single variable read).
- (G2) DPAPI and encrypted-value tokens never appear.
- (G3) A connection-string key whose name contains `pass` or `pwd` (case-insensitive), followed by optional
  whitespace (including tabs and newlines) and `=` inside a single string literal, is detected.

Out of scope: secrets split across concatenations, obfuscated secrets, secrets under key names that do not
contain `pass`/`pwd`, and data flow through variables. Conversion of free text is best-effort. Users must not
keep plaintext credentials in flows.
