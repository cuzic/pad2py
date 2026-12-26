"""Run one golden vector against the Python reference implementation (pad_action_lib).

Shared by `export_vectors.py` (which records the observed behaviour as the
expectation) and by the replay test (which checks that the recorded vectors
still match). See `../vectors/README.md` for the vector format.
"""
from __future__ import annotations

import base64
import dataclasses
import importlib
import io
import json
import locale
import math
import os
import re
import tempfile
import time
import zipfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable

ROOT_TOKEN = "${ROOT}"
_PKG = "truestep_actions"

# Reference environment assumptions (recorded in every vector file under `environment`).
ENVIRONMENT = {"TZ": "UTC", "locale": "C.UTF-8"}


def pin_environment() -> None:
    """Pin the process to ENVIRONMENT so expectations do not depend on the host."""
    os.environ["TZ"] = ENVIRONMENT["TZ"]
    if hasattr(time, "tzset"):
        time.tzset()
    for cat in ("LC_ALL",):
        os.environ[cat] = ENVIRONMENT["locale"]
    try:
        locale.setlocale(locale.LC_ALL, ENVIRONMENT["locale"])
    except locale.Error:  # locale not installed: the reference does not use it
        pass


pin_environment()


def _mod(name: str) -> Any:
    return importlib.import_module(f"{_PKG}.{name}")


# ------------------------------------------------------------- PAD parameter names
# Vectors use the PAD DSL parameter names. The reference library uses snake_case names; the
# default mapping is snake_case -> PascalCase, and the table below lists every parameter whose
# PAD name is not that. A name written in lower case is *adapter-level*: it selects or shapes
# what the adapter calls (PAD expresses it as a different selector or several parameters), it is
# not a PAD parameter.

PAD_PARAM_OVERRIDES: dict[str, dict[str, str]] = {
    "Compression.ZipFiles": {"files_or_folders": "FilesOrFoldersToZip"},
    "Cryptography.HashFromFile": {"path": "File"},
    "Cryptography.HashFromFileWithKey": {"path": "FileToHash"},
    "DateTime.Add": {"value": "DateTime"},
    "DateTime.Subtract": {"subtract_date": "SubstractDate"},  # sic, PAD's spelling
    "File.ConvertFromBase64": {"data": "Base64Text", "path": "File"},
    "File.ConvertFromBinary": {"data": "BinaryData", "path": "File"},
    "File.ConvertToBase64": {"path": "File"},
    "File.ConvertToBinary": {"path": "File"},
    "File.IfFileExists": {"path": "File"},
    "File.ReadFromCSVFile": {"path": "CSVFile"},
    "File.ReadTextFromFile": {"path": "File"},
    "File.WriteText": {"path": "File", "value": "TextToWrite"},
    "File.WriteToCSVFile": {"path": "CSVFile", "table": "VariableToWrite", "encoding": "CsvFileEncoding"},
    "File.RenameFiles": {k: k for k in ("scheme", "names", "directory", "original_name", "new_name", "text", "find",
                                         "replace", "new_extension", "position", "separator", "start", "increment",
                                         "digits", "base_text", "timestamp", "dotnet_format")},
    "Folder.Copy": {"source": "Folder"},
    "Folder.Move": {"source": "Folder"},
    "Folder.Rename": {"folder": "Folder", "new_name": "NewName"},
    "Folder.GetFiles": {"sort_by": "sort_by"},
    "Text.ConvertDateTimeToText": {"value": "DateTime", "format_type": "format_type", "custom_format": "CustomFormat"},
    "Text.ConvertTextToDateTime": {"date_is_in_custom_format": "date_is_in_custom_format"},
    "Text.CreateHTMLContent": {"html_editor": "HtmlEditor"},
    "Text.CropText": {"mode": "mode"},
    "Text.GetSubtext": {"start_index": "start_index", "length": "length"},
    "Text.JoinText": {"items": "List", "delimiter_type": "delimiter_type", "custom_delimiter": "CustomDelimiter"},
    "Text.ParseText": {"is_regex": "IsRegEx", "first_occurrence_only": "first_occurrence_only"},
    "Text.Replace": {"is_regex": "IsRegEx"},
    "Text.SplitText": {"delimiter_type": "delimiter_type", "custom_delimiter": "CustomDelimiter",
                        "split_interval": "split_interval", "is_regex": "IsRegEx"},
    # PositionToAddColumn / PositionToAddRow are PAD's mode enums (note 135: AddColumnMode =
    # BeforeColumnIndex | LastColumn, AddRowMode = BeforeRowIndex | EndOfDataTable); the 0-based
    # position is ColumnIndex / RowIndex. The Append selectors fix the mode (EndOfDataTable /
    # LastColumn: the parameter is not written), the Insert selectors fix BeforeRowIndex /
    # BeforeColumnIndex.
    "Variables.AddColumnToDataTable": {"column": "ColumnName", "table": "DataTable",
                                       "position": "PositionToAddColumn", "index": "ColumnIndex"},
    "Variables.AddItemToList": {"items": "List"},
    "Variables.AddRowToDataTable": {"row": "RowToAdd", "table": "DataTable",
                                    "position": "PositionToAddRow", "index": "RowIndex"},
    "Variables.ClearList": {"items": "List"},
    "Variables.ConvertCustomObjectToJson": {"value": "CustomObject"},
    "Variables.ConvertDataTableToCSV": {"table": "DataTable"},
    "Variables.ConvertJsonToCustomObject": {"json_text": "Json"},
    "Variables.CreateNewDatatable": {"source": "InputTable"},
    "Variables.DecreaseVariable": {"decrement": "DecrementValue"},
    "Variables.DeleteColumnFromDataTable": {"column": "ColumnName", "table": "DataTable"},
    "Variables.DeleteDuplicateRowsFromDataTable": {"table": "DataTable"},
    "Variables.DeleteEmptyRowsFromDataTable": {"table": "DataTable"},
    "Variables.DeleteRowFromDataTable": {"index": "RowIndex", "table": "DataTable"},
    "Variables.FilterDataTable": {"conditions": "FilterParameters", "table": "DataTable"},
    "Variables.FilterList": {"conditions": "FilterParameters", "items": "List"},
    "Variables.FindCommonListItems": {"items": "FirstList", "other": "SecondList"},
    "Variables.FindOrReplaceInDataTable": {"table": "DataTable", "column": "ColumnNameOrIndex"},
    "Variables.GenerateDataTableFromCSV": {"text": "CSVText", "widths": "FixedColumnWidths"},
    "Variables.IncreaseVariable": {"increment": "IncrementValue"},
    "Variables.JoinDataTable": {"first": "FirstDataTable", "second": "SecondDataTable"},
    "Variables.MergeDataTables": {"target": "FirstDataTable", "other": "SecondDataTable"},
    "Variables.MergeLists": {"target": "FirstList", "other": "SecondList"},
    "Variables.ModifyDataTableItem": {"column": "ColumnNameOrIndex", "table": "DataTable"},
    "Variables.RemoveDuplicateItemsFromList": {"items": "List"},
    "Variables.RemoveItemFromList": {"items": "List", "index": "ItemIndex", "all_occurrences": "ItemMatchAllOccurrences"},
    "Variables.RetrieveDataTableColumnIntoList": {"column": "ColumnNameOrIndex", "table": "DataTable"},
    "Variables.ReverseList": {"items": "List"},
    "Variables.SortDataTable": {"column": "ColumnName", "table": "DataTable"},
    "Variables.SortList": {"items": "List", "keys": "keys", "key_descending": "key_descending"},
    "Variables.SubtractLists": {"items": "FirstList", "other": "SecondList"},
    "Variables.TruncateNumber": {"mode": "mode"},
    "XML.ExecuteXPathQuery": {"xml": "XmlDocument", "xpath_query": "XPathQuery", "first_value_only": "FirstValueOnly"},
    "XML.GetXmlElementAttribute": {"xml": "Document", "xpath_query": "XPathQuery"},
    "XML.GetXmlElementValue": {"xml": "Document", "xpath_query": "XPathQuery"},
    "XML.InsertElement": {"xml": "Document", "xpath_query": "XPathQuery", "fragment": "Element"},
    "XML.ReadFromFile": {"path": "File"},
    "XML.RemoveElement": {"xml": "Document", "xpath_query": "XPathQuery"},
    "XML.RemoveElementAttribute": {"xml": "Document", "xpath_query": "XPathQuery"},
    "XML.SetElementAttribute": {"xml": "Document", "xpath_query": "XPathQuery", "value": "AttributeValue"},
    "XML.SetElementValue": {"xml": "Document", "xpath_query": "XPathQuery", "value": "ElementValue"},
    "XML.WriteXmlToFile": {"xml": "Xml", "path": "File", "format_xml": "Indentation"},
    "Operator.Add": {"a": "a", "b": "b"},
    "Operator.Equal": {"a": "a", "b": "b"},
}


def pascal(snake: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in snake.split("_"))


def snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def pad_name(action: str, lib: str) -> str:
    return PAD_PARAM_OVERRIDES.get(action, {}).get(lib) or pascal(lib)


def lib_name(action: str, pad: str) -> str:
    for lib, p in PAD_PARAM_OVERRIDES.get(action, {}).items():
        if p == pad:
            return lib
    return snake(pad)


def is_adapter_level(name: str) -> bool:
    return name[:1].islower()


# --------------------------------------------------------------- table-typed values
# Which arguments / results are PAD DataTables (the reference represents them as a list of row
# dicts; the vector format as {"$table": {"columns": [...], "rows": [[...]]}}). Names are the
# reference's own (lib) names.

TABLE_ARGS: dict[str, list[str]] = {
    "File.WriteToCSVFile": ["table"], "Variables.ConvertDataTableToCSV": ["table"],
    "Variables.CreateNewDatatable": ["source"], "Variables.AddColumnToDataTable": ["table"],
    "Variables.AddRowToDataTable": ["table"],
    "Variables.DeleteRowFromDataTable": ["table"], "Variables.ModifyDataTableItem": ["table"],
    "Variables.DeleteColumnFromDataTable": ["table"],
    "Variables.SortDataTable": ["table"], "Variables.MergeDataTables": ["target", "other"],
    "Variables.DeleteEmptyRowsFromDataTable": ["table"], "Variables.DeleteDuplicateRowsFromDataTable": ["table"],
    "Variables.FindOrReplaceInDataTable": ["table"], "Variables.FilterDataTable": ["table"],
    "Variables.JoinDataTable": ["first", "second"], "Variables.RetrieveDataTableColumnIntoList": ["table"],
}
TABLE_RESULT = {
    "File.ReadFromCSVFile", "Variables.GenerateDataTableFromCSV", "Variables.CreateNewDatatable",
    "Variables.AddColumnToDataTable", "Variables.AddRowToDataTable",
    "Variables.DeleteRowFromDataTable", "Variables.ModifyDataTableItem",
    "Variables.DeleteColumnFromDataTable", "Variables.SortDataTable", "Variables.MergeDataTables",
    "Variables.DeleteEmptyRowsFromDataTable", "Variables.DeleteDuplicateRowsFromDataTable",
    "Variables.FilterDataTable", "Variables.JoinDataTable",
}


# Actions whose result table always has the columns of its first table argument: only these may
# take the columns of an *empty* result from the argument (the reference cannot hold columns
# without rows). For every other action, a result without rows has no derivable columns and the
# export fails, so a vector cannot silently assert invented columns.
# NOTE: MergeDataTables is listed only while the reference has no PAD merge mode that adds
# columns (AddExtraColumns); revisit this entry when merge modes are implemented.
KEEPS_COLUMNS = {
    "Variables.AddRowToDataTable", "Variables.DeleteRowFromDataTable", "Variables.ModifyDataTableItem",
    "Variables.SortDataTable", "Variables.DeleteEmptyRowsFromDataTable",
    "Variables.DeleteDuplicateRowsFromDataTable", "Variables.FilterDataTable", "Variables.CreateNewDatatable",
    "Variables.MergeDataTables", "Variables.FindOrReplaceInDataTable",
}


class TableError(ValueError):
    pass


class HarnessError(Exception):
    """The adapter / encoder was given something it cannot handle (a bug of the vector or of the
    harness). Never an expected action error: run_vector lets it propagate and the export fails."""


def table_node(rows: list[dict[str, Any]], empty_columns: list[str] | None, root: Path | None) -> dict[str, Any]:
    """Encode a list of row dicts as {"$table"}. The columns are those of the rows (first-seen
    order); every row must have exactly these keys (a ragged row raises, it is never padded).
    Only a table without rows takes `empty_columns` (None: columns cannot be derived -> error)."""
    if rows:
        cols = list(rows[0])
        for i, r in enumerate(rows):
            if set(r) != set(cols):
                raise TableError(f"ragged table row {i}: keys {list(r)} != columns {cols}")
    elif empty_columns is not None:
        cols = list(empty_columns)
    else:
        raise TableError("a result table without rows has no derivable columns")
    return {"$table": {"columns": cols, "rows": [[encode_value(r[c], root) for c in cols] for r in rows]}}


# ------------------------------------------------------------------ value codec
# Value model (see README): JSON string / bool / null as is; every number is tagged
# ({"$int"} for every integral value, whatever its Python type; {"$number"} for every other value); {"$datetime"}, {"$base64"}, {"$path"}, {"$table"};
# {"$object": {...}} wraps a custom object that has a key starting with "$". Plain lists and
# objects are lists and custom objects. A bare JSON number is invalid.


def decode_value(value: Any, root: Path) -> Any:
    """JSON value -> Python value. Strings (and $path) may contain ${ROOT}."""
    if isinstance(value, str):
        return value.replace(ROOT_TOKEN, str(root))
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        raise ValueError(f"bare JSON number in a vector: {value!r}")
    if isinstance(value, list):
        return [decode_value(v, root) for v in value]
    if isinstance(value, dict):
        if len(value) == 1:
            ((k, v),) = value.items()
            if k == "$int":
                return int(v)
            if k == "$number":
                return _number_value(v)
            if k == "$datetime":
                return datetime.fromisoformat(v)
            if k == "$base64":
                return base64.b64decode(v)
            if k == "$path":
                return v.replace(ROOT_TOKEN, str(root))
            if k == "$object":
                return {kk: decode_value(vv, root) for kk, vv in v.items()}
            if k == "$table":
                cols = v["columns"]
                return [dict(zip(cols, (decode_value(c, root) for c in row))) for row in v["rows"]]
        if any(k.startswith("$") for k in value):
            raise ValueError(f"reserved key in plain object: {sorted(value)}")
        return {k: decode_value(v, root) for k, v in value.items()}
    raise TypeError(type(value).__name__)


def _number_value(text: str) -> float | Decimal:
    """Python value for a `$number`: a float when that holds exactly the written decimal value
    (the reference's own type for such values), else a Decimal. An integral value is never a
    `$number` (it is `$int`): the tag follows the value, not the type."""
    dec = Decimal(text)
    if dec == dec.to_integral_value():
        raise ValueError(f"integral value {text!r} must be written as $int")
    fl = float(dec)
    return fl if Decimal(repr(fl)) == dec else dec


MAX_FLOAT_DIGITS = 15


def number_text(value: float | Decimal) -> str:
    """Canonical decimal string of a non-integral number (plain notation, no exponent, no
    trailing fractional zeros).

    A float is written as its shortest round-trip decimal; a float that needs more than 15
    significant digits (a binary artefact such as 0.7000000000000002) is refused: no decimal
    implementation can be expected to reproduce it, so the vector must use another input."""
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"non-finite number {value!r} is not representable")
        dec = Decimal(repr(value))
        if len(dec.as_tuple().digits) > MAX_FLOAT_DIGITS:
            raise ValueError(f"float artefact {value!r} (more than {MAX_FLOAT_DIGITS} significant digits)")
    else:
        dec = value
    if not dec.is_finite():
        raise ValueError(f"non-finite number {value!r} is not representable")
    return format(dec.normalize(), "f")


def _iso(dt: datetime) -> str:
    s = dt.isoformat()
    m = re.match(r"^(.*?)(\.\d+)?([+-]\d\d:\d\d)?$", s)
    base, frac, off = m.group(1), m.group(2) or "", m.group(3) or ""  # type: ignore[union-attr]
    return base + frac.rstrip("0").rstrip(".") + off


def encode_value(value: Any, root: Path | None) -> Any:
    """Python value -> JSON value. With `root`, strings that contain it become {"$path"}."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return {"$int": str(value)}
    if isinstance(value, (float, Decimal)):
        # The tag is decided by VALUE: an integral float / Decimal (2.0, Decimal("2")) is $int.
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"non-finite number {value!r} is not representable")
        if isinstance(value, Decimal) and not value.is_finite():
            raise ValueError(f"non-finite number {value!r} is not representable")
        if value == int(value):
            return {"$int": str(int(value))}
        return {"$number": number_text(value)}
    if isinstance(value, (str, Path)):
        s = str(value)
        if root is not None and str(root) in s:
            return {"$path": s.replace(str(root), ROOT_TOKEN).replace("\\", "/")}
        return s
    if isinstance(value, datetime):
        return {"$datetime": _iso(value)}
    if isinstance(value, (bytes, bytearray)):
        return {"$base64": base64.b64encode(bytes(value)).decode("ascii")}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return encode_value({f.name: getattr(value, f.name) for f in dataclasses.fields(value)}, root)
    if isinstance(value, (list, tuple)):
        return [encode_value(v, root) for v in value]
    if isinstance(value, dict):
        enc = {str(k): encode_value(v, root) for k, v in value.items()}
        if len(enc) == 1 and next(iter(enc)).startswith("$") or any(k.startswith("$") for k in enc):
            return {"$object": enc}
        return enc
    raise TypeError(f"cannot encode {type(value).__name__}")


def file_spec(data: bytes) -> dict[str, Any]:
    """Canonical file content: zip -> entries; else utf-8 text if valid, else base64."""
    if data[:2] == b"PK" and zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if any(i.flag_bits & 0x1 for i in infos):
                return {"zip_encrypted": sorted(i.filename for i in infos)}
            return {"zip": {i.filename: ({"dir": True} if i.is_dir() else file_spec(zf.read(i)))
                            for i in sorted(infos, key=lambda i: i.filename)}}
    try:
        return {"text": data.decode("utf-8")}
    except UnicodeDecodeError:
        return {"base64": base64.b64encode(data).decode("ascii")}


def spec_bytes(spec: dict[str, Any]) -> bytes:
    """Build the bytes of a setup file spec (text / base64 / zip, optionally encrypted)."""
    if "text" in spec:
        return spec["text"].encode("utf-8")
    if "base64" in spec:
        return base64.b64decode(spec["base64"])
    if "zip" in spec:
        buf = io.BytesIO()
        password = spec.get("password")

        def write(zf: Any) -> None:
            for name, sub in spec["zip"].items():
                if sub.get("dir"):
                    zf.writestr(name if name.endswith("/") else name + "/", b"")
                else:
                    zf.writestr(name, spec_bytes(sub))

        if password is None:
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                write(zf)
        else:
            import pyzipper

            with pyzipper.AESZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, encryption=pyzipper.WZ_AES) as zf:
                zf.setpassword(password.encode("utf-8"))
                write(zf)
        return buf.getvalue()
    raise ValueError(f"bad file spec: {sorted(spec)}")


def apply_setup(setup: list[dict[str, Any]], root: Path) -> None:
    for item in setup:
        target = root / item["path"]
        if item.get("dir"):
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(spec_bytes(item))


def snapshot(root: Path) -> tuple[dict[str, Any], list[str]]:
    files: dict[str, Any] = {}
    dirs: list[str] = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_dir():
            dirs.append(rel)
        else:
            files[rel] = file_spec(p.read_bytes())
    return files, dirs


# ------------------------------------------------------------------- adapters
# Each adapter takes the decoded kwargs of the vector and returns the (Python)
# result. Parameter names are those of the reference implementation.

Adapter = Callable[[dict[str, Any]], Any]


def _call(module: str, func: str) -> Adapter:
    return lambda kw: getattr(_mod(module), func)(**kw)


def _mutating(module: str, func: str, target: str) -> Adapter:
    """In-place action: the result is the mutated argument."""

    def run(kw: dict[str, Any]) -> Any:
        getattr(_mod(module), func)(**kw)
        return kw[target]

    return run


def _add_or_insert(kw: dict[str, Any], mode_key: str, before: str, end: str, add_fn: str, insert_fn: str) -> Any:
    """AddRowToDataTable / AddColumnToDataTable: the mode enum (PositionToAdd*) picks the
    reference function; the index (RowIndex / ColumnIndex) only goes with the Before* mode."""
    va = _mod("variables_actions")
    kw = dict(kw)
    mode = kw.pop(mode_key, end)
    if mode == before:
        getattr(va, insert_fn)(**kw)
    elif mode == end and "index" not in kw:
        getattr(va, add_fn)(**kw)
    else:
        raise HarnessError(f"bad mode/index combination: {mode!r}, {sorted(kw)}")
    return kw["table"]


def _rename(kw: dict[str, Any]) -> Any:
    fa = _mod("file_actions")
    kw = dict(kw)
    scheme = kw.pop("scheme")
    if scheme == "SetNewName":
        return fa.rename_set_new_name(**kw)
    if scheme == "AddText":
        return fa.rename_add_text(**kw)
    if scheme == "RemoveText":
        return fa.rename_remove_text(**kw)
    if scheme == "ReplaceText":
        return fa.rename_replace_text(**kw)
    if scheme == "ChangeExtension":
        return fa.rename_change_extension(**kw)
    if scheme == "AddDateTime":
        return fa.rename_add_datetime(**kw)
    if scheme == "MakeSequential":
        # `names` are renamed in order with one shared numberer.
        names = kw.pop("names")
        numberer = fa.SequentialNumberer(start=kw.pop("start", 1), increment=kw.pop("increment", 1))
        return [fa.rename_make_sequential(n, numberer, **kw) for n in names]
    if scheme == "Apply":
        return str(fa.apply_rename(**kw))
    raise ValueError(f"unknown rename scheme {scheme!r}")


def _remove_item(kw: dict[str, Any]) -> Any:
    va = _mod("variables_actions")
    kw = dict(kw)
    if "index" in kw:
        va.remove_item_from_list_by_index(**kw)
    else:
        va.remove_item_from_list_by_value(**kw)
    return kw["items"]


def _find_or_replace(kw: dict[str, Any]) -> Any:
    va = _mod("variables_actions")
    kw = dict(kw)
    table = kw.pop("table")
    if "text_to_replace_with" in kw:
        matches = va.find_and_replace_in_datatable_everywhere(table, **kw)
        return {"matches": matches, "table": table}
    return va.find_item_in_datatable_everywhere(table, **kw)


def _generate_table_from_csv(kw: dict[str, Any]) -> Any:
    dt = _mod("datatable")
    if "widths" in kw:
        return dt.datatable_from_fixed_width_csv(**kw)
    return dt.datatable_from_csv_text(**kw)


def _read_csv_file(kw: dict[str, Any]) -> Any:
    return _mod("file_actions").read_from_csv_file(**kw)


def _filter_datatable(kw: dict[str, Any]) -> Any:
    return _mod("variables_actions").filter_datatable(**kw)


ADAPTERS: dict[str, Adapter] = {
    # fs
    "File.Copy": _call("file_actions", "copy_files"),
    "File.Move": _call("file_actions", "move_files"),
    "File.Delete": _call("file_actions", "delete_files"),
    "File.RenameFiles": _rename,
    "File.ConvertToBase64": _call("file_actions", "file_to_base64"),
    "File.ConvertFromBase64": _call("file_actions", "base64_to_file"),
    "File.ConvertToBinary": _call("file_actions", "file_to_binary"),
    "File.ConvertFromBinary": _call("file_actions", "binary_to_file"),
    "File.ReadTextFromFile": _call("file_actions", "read_text_from_file"),
    "File.WriteText": _call("file_actions", "write_text_to_file"),
    "File.ReadFromCSVFile": _read_csv_file,
    "File.WriteToCSVFile": _call("file_actions", "write_to_csv_file"),
    "File.IfFileExists": _call("file_actions", "if_file_exists"),
    "Folder.Copy": _call("folder_actions", "copy_folder"),
    "Folder.Create": _call("folder_actions", "create_folder"),
    "Folder.Delete": _call("folder_actions", "delete_folder"),
    "Folder.Empty": _call("folder_actions", "empty_folder"),
    "Folder.Move": _call("folder_actions", "move_folder"),
    "Folder.Rename": _call("folder_actions", "rename_folder"),
    "Folder.GetFiles": _call("folder_actions", "get_files_in_folder"),
    "Folder.GetSubfolders": _call("folder_actions", "get_subfolders_in_folder"),
    "Folder.IfFolderExists": _call("folder_actions", "if_folder_exists"),
    # zip
    "Compression.ZipFiles": _call("compression_actions", "zip_files"),
    "Compression.UnzipFiles": _call("compression_actions", "unzip_files"),
    # text
    "Text.AppendLine": _call("text_actions", "append_line"),
    "Text.ChangeCase": _call("text_actions", "change_case"),
    "Text.CreateHTMLContent": _call("text_actions", "create_html_content"),
    "Text.Random": _call("text_actions", "create_random_text"),
    "Text.CropText": _call("text_actions", "crop_text"),
    "Text.EscapeForRegularExpression": _call("text_actions", "escape_for_regular_expression"),
    "Text.GetSubtext": _call("text_actions", "get_subtext"),
    "Text.JoinText": _call("text_actions", "join_text"),
    "Text.Pad": _call("text_actions", "pad_text"),
    "Text.ParseText": _call("text_actions", "parse_text"),
    "Text.Replace": _call("text_actions", "replace_text"),
    "Text.SplitText": _call("text_actions", "split_text"),
    "Text.Trim": _call("text_actions", "trim_text"),
    "Text.FromNumber": _call("text_actions", "number_to_text"),
    "Text.ToNumber": _call("text_actions", "text_to_number"),
    "Text.ConvertDateTimeToText": _call("text_actions", "datetime_to_text"),
    "Text.ConvertTextToDateTime": _call("text_actions", "text_to_datetime"),
    # datetime
    "DateTime.GetCurrentDateTime": _call("datetime_actions", "get_current_datetime"),
    "DateTime.Add": _call("datetime_actions", "add_to_datetime"),
    "DateTime.Subtract": _call("datetime_actions", "subtract_dates"),
    # hash
    "Cryptography.HashText": _call("cryptography_actions", "hash_text"),
    "Cryptography.HashTextWithKey": _call("cryptography_actions", "hash_text_with_key"),
    "Cryptography.HashFromFile": _call("cryptography_actions", "hash_from_file"),
    "Cryptography.HashFromFileWithKey": _call("cryptography_actions", "hash_from_file_with_key"),
    # xml
    "XML.ReadFromFile": _call("xml_actions", "read_xml_from_file"),
    "XML.WriteXmlToFile": _call("xml_actions", "write_xml_to_file"),
    "XML.GetXmlElementValue": _call("xml_actions", "get_xml_element_value"),
    "XML.SetElementValue": _call("xml_actions", "set_xml_element_value"),
    "XML.GetXmlElementAttribute": _call("xml_actions", "get_xml_element_attribute"),
    "XML.SetElementAttribute": _call("xml_actions", "set_xml_element_attribute"),
    "XML.RemoveElementAttribute": _call("xml_actions", "remove_xml_element_attribute"),
    "XML.InsertElement": _call("xml_actions", "insert_xml_element"),
    "XML.RemoveElement": _call("xml_actions", "remove_xml_element"),
    "XML.ExecuteXPathQuery": _call("xml_actions", "execute_xpath_query"),
    # variables
    "Variables.TruncateNumber": _call("variables_actions", "truncate_number"),
    "Variables.IncreaseVariable": _call("variables_actions", "increase_variable"),
    "Variables.DecreaseVariable": _call("variables_actions", "decrease_variable"),
    "Variables.AddItemToList": _mutating("variables_actions", "add_item_to_list", "items"),
    "Variables.RemoveItemFromList": _remove_item,
    "Variables.ClearList": _mutating("variables_actions", "clear_list", "items"),
    "Variables.ReverseList": _mutating("variables_actions", "reverse_list", "items"),
    "Variables.MergeLists": _mutating("variables_actions", "merge_lists", "target"),
    "Variables.SubtractLists": _call("variables_actions", "subtract_lists"),
    "Variables.FindCommonListItems": _call("variables_actions", "find_common_list_items"),
    "Variables.RemoveDuplicateItemsFromList": _mutating("variables_actions", "remove_duplicate_items_from_list", "items"),
    "Variables.SortList": _mutating("variables_actions", "sort_list", "items"),
    "Variables.FilterList": _call("variables_actions", "filter_list"),
    "Variables.CreateNewDatatable": _call("variables_actions", "create_new_datatable"),
    "Variables.AddRowToDataTable": lambda kw: _add_or_insert(
        kw, "position", "BeforeRowIndex", "EndOfDataTable", "add_row_to_datatable", "insert_row_to_datatable"),
    "Variables.DeleteRowFromDataTable": _mutating("variables_actions", "delete_row_from_datatable", "table"),
    "Variables.ModifyDataTableItem": _mutating("variables_actions", "modify_datatable_item", "table"),
    "Variables.AddColumnToDataTable": lambda kw: _add_or_insert(
        kw, "position", "BeforeColumnIndex", "LastColumn", "add_column_to_datatable", "insert_column_to_datatable"),
    "Variables.DeleteColumnFromDataTable": _mutating("variables_actions", "delete_column_from_datatable", "table"),
    "Variables.SortDataTable": _mutating("variables_actions", "sort_datatable", "table"),
    "Variables.MergeDataTables": _mutating("variables_actions", "merge_datatables", "target"),
    "Variables.DeleteEmptyRowsFromDataTable": _mutating("variables_actions", "delete_empty_rows_from_datatable", "table"),
    "Variables.DeleteDuplicateRowsFromDataTable": _mutating("variables_actions", "delete_duplicate_rows_from_datatable", "table"),
    "Variables.FindOrReplaceInDataTable": _find_or_replace,
    "Variables.FilterDataTable": _filter_datatable,
    "Variables.JoinDataTable": _call("variables_actions", "join_datatable"),
    "Variables.RetrieveDataTableColumnIntoList": _call("variables_actions", "retrieve_datatable_column_into_list"),
    "Variables.GenerateDataTableFromCSV": _generate_table_from_csv,
    "Variables.ConvertDataTableToCSV": _call("datatable", "datatable_to_csv_text"),
    "Variables.ConvertJsonToCustomObject": _call("variables_actions", "json_to_custom_object"),
    "Variables.ConvertCustomObjectToJson": _call("variables_actions", "custom_object_to_json"),
    # expression operators (not PAD actions; the `+` and `=` operators of PAD expressions)
    "Operator.Add": lambda kw: _mod("expr_runtime").pad_add(kw["a"], kw["b"]),
    "Operator.Equal": lambda kw: _mod("expr_runtime").pad_equal(kw["a"], kw["b"]),
}

SNAPSHOT_AREAS = {"fs", "zip"}


# ------------------------------------------------------------------- errors
# Implementation-neutral error codes (closed enum, see schema.json). The reference raises
# PadActionError subclasses (the PAD [Throws] tag) and a few Python built-ins; both are mapped
# by this explicit table (key: "<module>.<class>"). An exception that is not listed makes the
# exporter / replay fail, so a new reference exception cannot slip into a vector unnoticed.

ERROR_CODES = ["InvalidArgument", "FileNotFound", "DirectoryNotFound", "NotFound", "AlreadyExists",
               "AccessDenied", "IoError", "FormatError", "IndexOutOfRange", "NotSupported"]

ERROR_BY_TYPE: dict[str, str] = {
    "compression_actions.ArchiveExistsInvalidError": "FormatError",
    "compression_actions.ArchiveNotFoundError": "FileNotFound",
    "compression_actions.FileNotFoundError": "FileNotFound",
    "compression_actions.InvalidArchiveError": "FormatError",
    "file_actions.FileNotFoundError": "FileNotFound",
    "folder_actions.FolderNotFoundError": "DirectoryNotFound",
    "folder_actions.InvalidDestinationFolderError": "DirectoryNotFound",
    "file_actions.InvalidDestinationFolderError": "DirectoryNotFound",
    "folder_actions.MoveFolderError": "AlreadyExists",
    "xml_actions.AttributeNotFoundError": "NotFound",
    "xml_actions.XPathNoElementError": "NotFound",
    "xml_actions.ConvertElementError": "FormatError",
    "xml_actions.InvalidXMLError": "FormatError",
    "xml_actions.InvalidXPathError": "InvalidArgument",
    "datetime_actions.CountryOrRegionNotFoundError": "InvalidArgument",
    "text_actions.InvalidRegexError": "InvalidArgument",
    "text_actions.StartIndexOrLengthOutOfRangeError": "IndexOutOfRange",
    "text_actions.TextNotValidDateTimeError": "FormatError",
    "text_actions.TextNotValidNumberError": "FormatError",
}
# Python built-ins carry no PAD tag; their meaning is per vector (exception, vector id) -> code.
ERROR_BY_VECTOR: dict[str, str] = {
    "Variables.GenerateDataTableFromCSV.csv_fixed_width_short_line_raises": "FormatError",
    "Variables.ModifyDataTableItem.table_modify_item_column_index_out_of_range": "IndexOutOfRange",
    "Variables.AddRowToDataTable.table_add_row_list_wrong_length_raises": "InvalidArgument",
}
BUILTIN_ERRORS = {"builtins.ValueError", "builtins.NotImplementedError"}


class UnmappedError(Exception):
    pass


def error_code(exc: BaseException, vec_id: str) -> str:
    key = f"{type(exc).__module__.rsplit('.', 1)[-1]}.{type(exc).__name__}"
    if key in ERROR_BY_TYPE:
        return ERROR_BY_TYPE[key]
    if key in BUILTIN_ERRORS and vec_id in ERROR_BY_VECTOR:
        return ERROR_BY_VECTOR[vec_id]
    raise UnmappedError(f"{vec_id}: reference raised {key} ({exc}); add it to ERROR_BY_TYPE / ERROR_BY_VECTOR")


# ------------------------------------------------------------------- running


def to_lib_args(action: str, args: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in args.items():
        lk = lib_name(action, k)
        if lk in out:
            raise ValueError(f"{action}: two parameters map to {lk}")
        out[lk] = v
    return out


def run_vector(vec: dict[str, Any]) -> dict[str, Any]:
    """Run one vector (ignoring its `expect`); return the observed `expect`."""
    action = vec["action"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(os.path.realpath(tmp))
        apply_setup(vec.get("setup", []), root)
        pad_args = vec["args"]
        # columns of the first table argument: a data table that comes back empty keeps them
        first_cols: list[str] = []
        for lib in TABLE_ARGS.get(action, []):
            node = pad_args.get(pad_name(action, lib))
            if isinstance(node, dict) and "$table" in node:
                first_cols = list(node["$table"]["columns"])
                break
        kwargs = to_lib_args(action, {k: decode_value(v, root) for k, v in pad_args.items()})
        observed: dict[str, Any] = {}
        # Only the reference action runs inside the try: whatever it raises is the observation.
        # Encoding the result happens outside it, so an encoder / harness error (a float
        # artefact, a ragged table, a bad adapter input) fails the export instead of being
        # recorded as the vector's expected error.
        try:
            result = ADAPTERS[action](kwargs)
        except (UnmappedError, HarnessError):
            raise
        except Exception as exc:  # noqa: BLE001 - the error code is the observation
            observed["error"] = {"code": error_code(exc, vec["id"])}
        else:
            if action in TABLE_RESULT:
                observed["result"] = table_node(result, first_cols if action in KEEPS_COLUMNS else None, root)
            elif action == "Variables.FindOrReplaceInDataTable" and isinstance(result, dict):
                enc = encode_value({k: v for k, v in result.items() if k != "table"}, root)
                enc["table"] = table_node(result["table"], first_cols, root)
                observed["result"] = enc
            else:
                observed["result"] = encode_value(result, root)
        if vec["area"] in SNAPSHOT_AREAS:
            files, dirs = snapshot(root)
            observed["files"] = files
            observed["dirs"] = dirs
        return observed


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _tag(v: Any) -> str | None:
    if isinstance(v, dict) and len(v) == 1:
        k = next(iter(v))
        if k.startswith("$"):
            return k
    return None


def values_equal(a: Any, b: Any) -> bool:
    """Type-exact comparison of two encoded values.

    $int: same integer. $number: exactly the same decimal value ("2" equals "2.0"; no tolerance;
    the Python type behind it is not part of the contract). $path: equal after replacing "\\"
    by "/". Different tags never match (an integer is not a `$number`).
    """
    ta, tb = _tag(a), _tag(b)
    if ta != tb:
        return False
    if ta is not None:
        va, vb = a[ta], b[tb]
        if ta == "$int":
            return int(va) == int(vb)
        if ta == "$number":
            return Decimal(va) == Decimal(vb)
        if ta == "$path":
            return va.replace("\\", "/") == vb.replace("\\", "/")
        if ta == "$table":
            return va["columns"] == vb["columns"] and len(va["rows"]) == len(vb["rows"]) and all(
                len(r1) == len(r2) and all(values_equal(x, y) for x, y in zip(r1, r2))
                for r1, r2 in zip(va["rows"], vb["rows"]))
        if ta == "$object":
            return values_equal(va, vb)
        return va == vb  # $datetime, $base64
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(values_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(values_equal(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def matches_expect(expect: dict[str, Any], observed: dict[str, Any]) -> list[str]:
    """Return a list of differences (empty when the observation satisfies `expect`)."""
    diffs: list[str] = []
    if "error" in expect:
        if observed.get("error") != expect["error"]:
            diffs.append(f"error: expected {expect['error']}, got {observed.get('error', observed.get('result'))!r}")
    else:
        if "error" in observed:
            diffs.append(f"expected a result, got error {observed['error']}")
        else:
            exp, got = expect["result"], observed["result"]
            if expect.get("unordered") and isinstance(exp, list) and isinstance(got, list):
                exp, got = sorted(exp, key=_canon), sorted(got, key=_canon)
            if not values_equal(exp, got):
                diffs.append(f"result: expected {exp!r}, got {got!r}")
    for key in ("files", "dirs"):
        if key in expect and expect[key] != observed.get(key):
            diffs.append(f"{key}: expected {expect[key]!r}, got {observed.get(key)!r}")
    return diffs
