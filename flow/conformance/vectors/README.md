# Golden vectors

Language-independent test vectors for the PAD actions implemented by the Python
reference (`src/truestep/hostlib/pad_action_lib`). Layout: `<area>/<action>.json`.
Format: `schema.json`. Each file is
`{"formatVersion": 1, "environment": {...}, "vectors": [...]}`.

Areas: `fs` (File.*, Folder.*), `zip`, `text`, `datetime`, `variables`, `xml`,
`hash`, `expr`. `text`, `datetime`, `variables`, `xml`, `hash` and `expr` are
pure: they will become IR expressions, not MCP tools; their vectors are the
expression golden vectors. `http` and `proc` have no vectors yet (network and
process tests are not deterministic).

## Relation to `truestep/servers/tests/golden`

Two golden formats exist on purpose and are not merged:

| | these vectors | `servers/tests/golden` |
|---|---|---|
| level | action semantics (PAD action, PAD parameter names) | MCP call (tool, `callId`, restart) |
| names | `File.Copy`, `FirstLineContainsColumnNames` | `fs.copy_file`, `ifExists` |
| setup / checks | `setup` list, exhaustive `expect.files` / `expect.dirs` | path to text map, partial `files` with `null` = absent |

The optional `capability` field of a vector is the MCP capability name; it is
`null` here. FI1 / FI5 bind PAD actions to capabilities and will generate (or
check) the MCP-level goldens from these vectors. The file-check models differ
on purpose: a vector's `files`/`dirs` are the **complete** tree after the
action, and a runner must compare the complete tree.

## A vector

- `id`, `action` (PAD action name as in the PAD DSL, e.g. `File.Copy`;
  `Operator.Add` / `Operator.Equal` are the `+` and `=` expression operators),
  `capability` (null), `area`, `source` (`<test file>::<test>` the inputs were
  taken from), optional `regexDialect` (`python-re`: the expectation depends on
  Python's `re`; .NET differs, so a .NET runner must not take it as is) and
  optional `onlyOn` (`posix` / `windows`).
- `args`: arguments keyed by **PAD DSL parameter names** (`Files`,
  `Destination`, `IfFileExists`, `FirstLineContainsColumnNames`, ...). The
  reference library uses snake_case names; the mapping is
  `PAD_PARAM_OVERRIDES` in `tools/vector_runner.py` (default: snake_case to
  PascalCase). `action` is `<Module>.<Action>` without the selector suffix the DSL adds
  (`Variables.AddRowToDataTable.AppendRowToDataTable`); the selector is
  implied by the arguments (see the insert selectors below).
  Names were taken from the PAD DSL fixtures (`tests/fixtures/tier1_*.txt`)
  and the findings (note numbers: `cuzic/pad2py design/dsl_format_findings.md@fae21e2`).
  Parameters **not seen in any DSL fixture**, as checked by a script over the
  vector files (a name mentioned in the findings is not an observed DSL line):
  *named in the findings only*: `DateTime.GetCurrentDateTime` Offset /
  TimeZoneLocation / TimeZoneMode; `File.IfFileExists` File (action also in no
  fixture); `Folder.IfFolderExists` Folder (action in no fixture, only
  `Folder.IfFolderExists.Exists` in the findings); `Text.CropText` FromFlag;
  `Text.JoinText` DelimiterTimes / StandardDelimiter; `IsRegEx` of
  `Text.ParseText` / `Text.Replace` / `Text.SplitText`;
  `Variables.FilterList` (action and all parameters in no fixture);
  `Variables.FindOrReplaceInDataTable` ColumnNameOrIndex / TextToReplaceWith /
  UseRegex (the last two are selector dimensions in note 123, not confirmed
  parameter names); `Variables.GenerateDataTableFromCSV` FixedColumnWidths;
  `Variables.RemoveItemFromList` ItemMatchAllOccurrences / Value;
  `XML.GetXmlElementValue` ValueType.
  *Neither in a fixture nor in the findings (inferred)*:
  `File.ReadTextFromFile` StoreContentAs; `CustomFormat` of
  `Text.ConvertDateTimeToText` / `Text.ConvertTextToDateTime`; `CustomDelimiter`
  of `Text.JoinText` / `Text.SplitText`; `Variables.AddColumnToDataTable`
  DefaultValue; `Variables.TruncateNumber` DecimalDigits;
  `XML.ExecuteXPathQuery` FirstValueOnly.
  Insert actions (note 135, VM): there is no `InsertRowIntoDataTable` /
  `InsertColumnIntoDataTable` action. `Variables.AddRowToDataTable`
  (selectors `AppendRowToDataTable` = `PositionToAddRow: EndOfDataTable`, not
  written; `InsertItemToDataTable` = `PositionToAddRow: BeforeRowIndex` and a
  0-based `RowIndex`) and `Variables.AddColumnToDataTable`
  (`AppendColumnToDataTable`; `InsertColumnToDataTable` =
  `PositionToAddColumn: BeforeColumnIndex` and `ColumnIndex`). `PositionToAdd*`
  are the mode enums (`AddRowMode`, `AddColumnMode`), never an index. The
  insert vectors write the enum and the index parameters; a vector without
  `PositionToAdd*` is the Append selector.
  A name that starts in lower case is **adapter-level**: it selects or shapes
  what the adapter calls (PAD uses a different selector or several
  parameters), it is not a PAD parameter (`File.RenameFiles` `scheme`/...,
  `Folder.GetFiles` `sort_by` (PAD: SortBy1..3/SortDescending1..3), `mode`,
  `delimiter_type`, `keys`, `a`/`b` of the operators, ...). Enum values are
  the reference's strings (`UpperCase`, `BeforeName`, ...). `FilterParameters`
  and `JoinParameters` are lists of condition objects (PAD: a data table).
  `${ROOT}` stands for a fresh temporary directory; argument paths use `/`.
- `setup`: synthetic files created under `${ROOT}` first: `{path, text}`,
  `{path, base64}`, `{path, dir: true}`, or `{path, zip: {entry: content}}`
  (a directory entry is `{"dir": true}`; with `password`: AES-encrypted).
- `expect.result` (a value, null allowed) or `expect.error.code`; messages are
  not compared. `expect.unordered`: compare the list as a set. `fs` and `zip`
  vectors also carry `expect.files` (every file under the root afterwards:
  `text` if valid UTF-8, else `base64`; a zip becomes `{"zip": {entry:
  content}}` or `{"zip_encrypted": [names]}`) and `expect.dirs` (every
  directory, sorted). In-place actions return the edited value as `result`.

## Value model

One scheme for args and results; comparison is by value, with int-ness kept.

- JSON string, `true`/`false`, `null`, arrays: as they are.
- Numbers are never bare JSON numbers. **The tag is decided by the value, never by
  the type of the implementation** (normative):
  - an integral value is always `{"$int": "2"}`, whether the implementation holds
    an `int`, a `2.0` double or a `Decimal` 2;
  - a non-integral value is always `{"$number": "1.5"}`: a canonical decimal string
    (plain notation, no exponent, no trailing fractional zeros, so `1.5`, never
    `1.50`), compared by exact decimal value, no tolerance.
  Rationale (notes 86 and 100): PAD shows an integral number without a decimal point
  (`1e2` is `100`, not `100.0`; an integral sum prints as `3`), so the integral/non-integral
  split is a property of the value, and a .NET runner holding a `Decimal` knows the
  tag. **Decimal vs Double is not part of the contract**: an implementation may use
  either, as long as the value matches. `$int` 100 and `$number` 100.0 therefore
  never both occur: `100.0` is not a valid `$number`. A value that is not exactly
  representable in both a decimal and a binary double (a float artefact such as `3.7 - 3` =
  `0.7000000000000002`) is **never frozen**: the exporter refuses a float that needs
  more than 15 significant digits, so the vector uses an exactly representable input
  instead (`truncate_decimal_part` uses 3.75, not the test's 3.7).
- `{"$datetime": "2024-01-02T03:04:05"}`: ISO 8601, fractional seconds only
  when non-zero and without trailing zeros, no offset = unspecified kind.
- `{"$base64": "..."}`: bytes.
- `{"$path": "${ROOT}/dst/a.txt"}`: a path-valued result (always `/`). Only
  for values tagged `$path` does a comparator normalise `\` to `/`.
- `{"$table": {"columns": [...], "rows": [[...]]}}`: a PAD data table. The
  columns of a result are those of the **result** (so a join has the columns of
  both inputs, `Name (2)` for a repeated name; an inserted column is there; a
  deleted one is not). Rows are not padded: a missing cell is a `null` (PAD:
  an empty cell, e.g. the padding of an outer join). Only a result without rows
  has no row to take columns from; for actions that never change the columns
  (filter, sort, delete row, ...) it takes the columns of the first table
  argument, and for any other action the exporter fails instead of inventing
  columns.
- A plain object is a custom object / data row. Keys starting with `$` are
  reserved; a custom object that has one is wrapped as `{"$object": {...}}`.

## Errors

`expect.error.code` is a closed enum (`schema.json`, `errorCode`):
`InvalidArgument`, `FileNotFound`, `DirectoryNotFound`, `NotFound`,
`AlreadyExists`, `AccessDenied`, `IoError`, `FormatError`, `IndexOutOfRange`,
`NotSupported`. The reference's exceptions (PAD `[Throws]` classes and three
Python built-in `ValueError`s) are mapped by `ERROR_BY_TYPE` /
`ERROR_BY_VECTOR` in `tools/vector_runner.py`; an unmapped exception makes the
export fail.

## Provenance

Per vector, default `guessed`.

- `guessed`: the expectation is what the reference does; it was not checked on a
  real PAD for these exact inputs. A server should not freeze it as the
  specification.
- `vm-verified`: the evidence (the complete note sentence(s) in
  `provenance_evidence`, note in `provenance_source`) describes this vector's
  **exact inputs and outcome** (reversed operands, other values and other
  assertions of the same test do not count). The list is the explicit audit
  table `tools/provenance.json` (`vmVerified`: id, note, evidence; and
  `guessedAfterAudit`: former candidates with the reason they are `guessed`).
  The evidence covers the numeric value, and the int-ness where the note says
  so. "decompiled" alone is not verification.

A `vm-verified` vector is guarded twice.

- `provenance.json` records, per vector, `vectorSha256` (the hash of `action`, `capability`, `args`, `setup`,
  `regexDialect` and `expect` as last re-confirmed: the evidence binds inputs
  and outcome together; `hashDefinition` in provenance.json is the version of
  this field list) and `reconfirmedAt` (the full hash of a commit that exists
  in this repository, at which it was re-audited against its note). The
  exporter and `tests/test_conformance_vectors.py` fail when a vm-verified
  vector no longer matches its hash, or when `reconfirmedAt` is not an existing
  commit (the test skips only when git is unavailable or the clone is shallow,
  with the reason). Re-confirmation is per vector: `export_vectors.py --reconfirm
  <id> [--reconfirm <id> ...] --reconfirmed-at <40-hex commit>`. Every changed
  id must be listed (no blanket flag), an id that did not change is refused, and
  the exporter prints the old/new diff of each before it writes. If the reference's output contradicts the VM
  note, do not re-confirm: exclude the vector (`GAPS`) and list it below.
- A vm-verified entry may carry `evidenceExpect`, a result written by hand from
  the note (the join vectors have one). The exporter fails if
  the reference's output differs from it.

The findings evidence (`evidenceFrom: findings`) is checked against
`git show fae21e2:design/dsl_format_findings.md` of a local pad2py clone
(`~/pad2py`, or `$PAD2PY_REPO`), never against its working tree. Without the
clone the check cannot run: the exporter prints a NOTE, and the pytest check is
skipped with a reason that says the evidence was not verified.

## Environment

Expectations were recorded under `TZ=UTC`, `LC_ALL=C.UTF-8` (the runner pins
both, and every file records them in `environment`). They also depend on the
Python version (`re.escape`), lxml (XPath), pyzipper and tzdata
(`GetCurrentDateTime` error vectors); the lock file pins them.

## Regenerating

`uv run python conformance/tools/export_vectors.py` rewrites the files (and
removes stale ones); `--check` reports drift and stale files. The exporter
declares the inputs by hand (they are re-typed from the source tests, nothing
checks them against the test literals; the provenance audit table is what
binds a vector to its evidence); expected outputs are harvested by running the
reference (`tools/vector_runner.py`). `tests/test_conformance_vectors.py`
validates every file against the schema, replays every vector, and checks the
files equal a fresh export (POSIX only). The replay has the same reference
behind it as the export, so its added value is as a template for other
runners; the drift check is what detects reference changes.

## Known gaps (not exported)

Vectors that would freeze a gap of the reference as expected behaviour:

- `Variables.FilterList.list_filter_unsupported_operator_greater_than`: the
  reference raises NotImplementedError; PAD supports GreaterThan.
- `Variables.AddRowToDataTable.table_add_row_list_on_empty_table_raises`: the
  reference cannot track the columns of a table without rows; PAD accepts a
  list row for a table with columns and no rows.

## Not exported

Non-deterministic or environment-dependent: `get_current_datetime` (clock),
`generate_random_number`, `create_random_text` (random pool; only the empty
pool is exported), `shuffle_list`, `get_temp_file_path`, `file_timestamp`,
`get_special_folder`, `get_file_path_part` (root path is OS-specific),
encryption (random salt/IV; hashes are exported), DPAPI, clipboard, `cmd`,
`web`, `database`, `display`, `outlook`, `services`. Binary Office and PDF
areas (excel, word, powerpoint, pdf) need file-format comparison and are not
exported yet. `reverse_text` produces lone surrogates (not representable in
JSON), `recognize_entities_in_text` is not implemented, and
`dotnet_format_to_strftime` is an internal helper, not an action.
`escape_for_regular_expression` is Python `re.escape`; .NET `Regex.Escape`
differs for space and `#`.
