"""Export golden vectors from the pad_action_lib reference implementation.

Usage (from flow/):  uv run python conformance/tools/export_vectors.py [--check] [--reconfirm <id>]... [--reconfirmed-at <commit>]

How it works: CASES below declares the *inputs* of each vector (action, args using the
reference's own names and Python values, synthetic setup files) plus the test it is derived
from. Inputs are hand-declared (they are re-typed from the source tests; nothing checks them
against the test literals); the expected output is harvested by running the Python reference
implementation on them (vector_runner.run_vector). Arguments are renamed to PAD DSL parameter
names and values are encoded with the typed value model of vectors/README.md.

Provenance is per vector and defaults to "guessed". A vector is "vm-verified" only when it is
listed in provenance.json with the evidence sentence(s) that describe its exact inputs and
outcome; vectors audited and kept "guessed" are listed there with the reason. The exporter
refuses to write when a vm-verified vector (action, capability, args, setup, regexDialect, expect) differs from the one last
re-confirmed (provenance.json: vectorSha256 / reconfirmedAt; see hashDefinition). After re-auditing a changed vector
against its note, re-confirm it explicitly and individually:
--reconfirm <id> [--reconfirm <id> ...] --reconfirmed-at <commit existing in this repo>. Vectors listed in GAPS freeze a gap of the reference and are not
exported.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
FLOWIR = HERE.parents[1]
REPO = HERE.parents[2]  # test_pad_action_lib_*.py はリポジトリ直下の tests/ にある
VECTORS = FLOWIR / "conformance" / "vectors"
sys.path.insert(0, str(HERE))
import vector_runner as vr  # noqa: E402

T = "tests/test_pad_action_lib_"
SRC = {"file": T + "file.py", "folder": T + "folder.py", "zip": T + "compression.py", "text": T + "text.py",
       "datetime": T + "datetime.py", "hash": T + "cryptography.py", "xml": T + "xml.py",
       "var": T + "variables.py", "expr": T + "expr_runtime.py"}

CASES: list[dict[str, Any]] = []


def case(cid: str, action: str, area: str, src: str, test: str, args: dict, setup: list | None = None,
         unordered: bool = False) -> None:
    CASES.append(dict(id=cid, action=action, area=area, src=SRC[src], test=test, args=args,
                      setup=setup or [], unordered=unordered))


def f(path: str, text: str) -> dict:
    return {"path": path, "text": text}


def d(path: str) -> dict:
    return {"path": path, "dir": True}


R = vr.ROOT_TOKEN + "/"
B = bytes  # noqa: E731  (Python value; encoded as {"$base64"} by vector_runner.encode_value)
DT = datetime.fromisoformat  # noqa: E731
DEC = Decimal  # noqa: E731

# ------------------------------------------------------------------ fs: File
case("copy_skips_existing_by_default", "File.Copy", "fs", "file", "test_copy_files_skips_existing_by_default",
     {"files": [R + "src/a.txt"], "destination": R + "dst"}, [f("src/a.txt", "new"), f("dst/a.txt", "old")])
case("copy_wildcard_expands_multiple_files", "File.Copy", "fs", "file", "test_copy_files_wildcard_expands_multiple_files",
     {"files": [R + "src/*.txt"], "destination": R + "dst"}, [f("src/a.txt", "a"), f("src/b.txt", "b"), d("dst")], unordered=True)
case("move_is_noop_for_same_destination", "File.Move", "fs", "file", "test_move_files_is_noop_for_same_destination",
     {"files": [R + "a.txt"], "destination": R[:-1]}, [f("a.txt", "a")])
case("delete_missing_raises", "File.Delete", "fs", "file", "test_delete_files_missing_raises_file_not_found",
     {"files": [R + "missing.txt"]})
case("delete_removes_file", "File.Delete", "fs", "file", "test_delete_files_removes_file",
     {"files": [R + "a.txt"]}, [f("a.txt", "a")])
RN = "File.RenameFiles"
case("rename_make_sequential_shared_numberer", RN, "fs", "file", "test_rename_make_sequential_uses_shared_numberer_state",
     {"scheme": "MakeSequential", "names": ["file.txt", "file.txt"], "start": 1, "increment": 1, "digits": 3, "separator": ""})
case("rename_make_sequential_default_separator", RN, "fs", "file", "test_rename_make_sequential_default_separator_is_space",
     {"scheme": "MakeSequential", "names": ["file.txt"], "start": 1, "increment": 1, "digits": 2})
case("rename_make_sequential_new_base_text", RN, "fs", "file", "test_rename_make_sequential_before_name_with_new_base_text",
     {"scheme": "MakeSequential", "names": ["ignored.txt"], "start": 5, "increment": 1, "base_text": "report", "position": "BeforeName", "separator": "_"})
case("rename_add_datetime_after", RN, "fs", "file", "test_rename_add_datetime_converts_dotnet_format_and_inserts_separator",
     {"scheme": "AddDateTime", "original_name": "file.txt", "timestamp": DT("2026-11-06T09:30:00"), "dotnet_format": "yyyyMMdd"})
case("rename_add_datetime_before", RN, "fs", "file", "test_rename_add_datetime_converts_dotnet_format_and_inserts_separator",
     {"scheme": "AddDateTime", "original_name": "file.txt", "timestamp": DT("2026-11-06T09:30:00"), "dotnet_format": "yyyyMMdd", "position": "BeforeName", "separator": "-"})
# test_rename_schemes: only the AddText position names are stated as VM-verified
case("rename_add_text_after", RN, "fs", "file", "test_rename_schemes", {"scheme": "AddText", "original_name": "file.txt", "text": "_v2", "position": "AfterName"})
case("rename_add_text_before", RN, "fs", "file", "test_rename_schemes", {"scheme": "AddText", "original_name": "file.txt", "text": "v2_", "position": "BeforeName"})
case("rename_set_new_name", RN, "fs", "file", "test_rename_schemes", {"scheme": "SetNewName", "original_name": "old.txt", "new_name": "new"})
case("rename_remove_text", RN, "fs", "file", "test_rename_schemes", {"scheme": "RemoveText", "original_name": "file_old.txt", "text": "_old"})
case("rename_replace_text", RN, "fs", "file", "test_rename_schemes", {"scheme": "ReplaceText", "original_name": "file_old.txt", "find": "old", "replace": "new"})
case("rename_change_extension", RN, "fs", "file", "test_rename_schemes", {"scheme": "ChangeExtension", "original_name": "file.txt", "new_extension": "csv"})
case("rename_apply_case_insensitive_noop", RN, "fs", "file", "test_apply_rename_is_case_insensitive_noop_for_same_name",
     {"scheme": "Apply", "directory": R[:-1], "original_name": "File.txt", "new_name": "file.txt"}, [f("File.txt", "x")])
case("rename_apply_do_nothing_skips_existing_target", RN, "fs", "file", "test_apply_rename_do_nothing_skips_existing_target",
     {"scheme": "Apply", "directory": R[:-1], "original_name": "a.txt", "new_name": "b.txt"}, [f("a.txt", "a"), f("b.txt", "b")])
case("to_base64", "File.ConvertToBase64", "fs", "file", "test_base64_round_trip", {"path": R + "a.bin"}, [f("a.bin", "hello bytes")])
case("from_base64", "File.ConvertFromBase64", "fs", "file", "test_base64_round_trip", {"data": "aGVsbG8gYnl0ZXM=", "path": R + "b.bin"})
case("to_binary", "File.ConvertToBinary", "fs", "file", "test_binary_round_trip", {"path": R + "a.bin"}, [{"path": "a.bin", "base64": "AAEC"}])
case("from_binary", "File.ConvertFromBinary", "fs", "file", "test_binary_round_trip", {"data": B(b"\x00\x01\x02"), "path": R + "b.bin"})
case("read_text_default_utf8", "File.ReadTextFromFile", "fs", "file", "test_read_text_from_file_default_utf8", {"path": R + "a.txt"}, [f("a.txt", "hello")])
case("read_text_as_list", "File.ReadTextFromFile", "fs", "file", "test_read_text_from_file_as_list", {"path": R + "a.txt", "store_content_as": "List"}, [f("a.txt", "a\nb\nc")])
case("read_text_missing_raises", "File.ReadTextFromFile", "fs", "file", "test_read_text_from_file_missing_raises", {"path": R + "nonexistent/path.txt"})
case("write_text_default_encoding_utf16", "File.WriteText", "fs", "file", "test_write_text_to_file_default_encoding_is_utf16", {"path": R + "a.txt", "value": "hi", "append_new_line": False})
case("write_text_appends_newline", "File.WriteText", "fs", "file", "test_write_text_to_file_appends_newline_by_default", {"path": R + "a.txt", "value": "hi", "encoding": "UTF8"})
case("write_text_datarow_joins_with_comma_space", "File.WriteText", "fs", "file", "test_write_text_to_file_datarow_joins_with_comma_space", {"path": R + "a.txt", "value": [{"a": 1, "b": 2}], "append_new_line": False, "encoding": "UTF8"})
case("csv_write", "File.WriteToCSVFile", "fs", "file", "test_csv_round_trip", {"path": R + "a.csv", "table": [{"a": "1", "b": "2"}], "encoding": "UTF8"})
case("csv_read", "File.ReadFromCSVFile", "fs", "file", "test_csv_round_trip", {"path": R + "a.csv", "encoding": "UTF8"}, [f("a.csv", "a,b\r\n1,2\r\n")])
case("csv_read_no_header", "File.ReadFromCSVFile", "fs", "file", "test_csv_no_header_uses_column_hash_n_names", {"path": R + "no_header.csv", "encoding": "UTF8", "first_line_contains_column_names": False}, [f("no_header.csv", "1,2,3\n4,5,6\n")])
_t = [{"Column#1": "1", "Column#2": "2", "Column#3": "3"}, {"Column#1": "4", "Column#2": "5", "Column#3": "6"}]
case("csv_write_with_column_names", "File.WriteToCSVFile", "fs", "file", "test_csv_no_header_uses_column_hash_n_names", {"path": R + "out.csv", "table": _t, "encoding": "UTF8", "include_column_names": True})
case("csv_write_without_column_names", "File.WriteToCSVFile", "fs", "file", "test_csv_no_header_uses_column_hash_n_names", {"path": R + "out_no_header.csv", "table": _t, "encoding": "UTF8", "include_column_names": False})
case("if_file_exists_false", "File.IfFileExists", "fs", "file", "test_if_file_exists", {"path": R + "a.txt"})
case("if_file_exists_true", "File.IfFileExists", "fs", "file", "test_if_file_exists", {"path": R + "a.txt"}, [f("a.txt", "x")])

# ---------------------------------------------------------------- fs: Folder
case("copy_recursive_nests_under_destination", "Folder.Copy", "fs", "folder", "test_copy_folder_recursive", {"source": R + "src", "destination": R + "dst"},
     [f("src/a.txt", "a"), f("src/sub/b.txt", "b"), d("dst")])
case("copy_requires_existing_destination", "Folder.Copy", "fs", "folder", "test_copy_folder_requires_existing_destination", {"source": R + "src", "destination": R + "does_not_exist"}, [f("src/a.txt", "a")])
case("create_combines_path_and_name", "Folder.Create", "fs", "folder", "test_create_folder_combines_path_and_name", {"folder_path": R[:-1], "folder_name": "newdir"})
case("delete_is_recursive", "Folder.Delete", "fs", "folder", "test_delete_folder_is_recursive", {"folder": R + "dir"}, [f("dir/sub/f.txt", "x")])
case("delete_missing_raises", "Folder.Delete", "fs", "folder", "test_delete_folder_missing_raises", {"folder": R + "nonexistent/dir"})
case("empty_keeps_folder", "Folder.Empty", "fs", "folder", "test_empty_folder_removes_children_but_keeps_folder", {"folder": R + "dir"}, [f("dir/a.txt", "a"), d("dir/sub")])
case("move_nests_under_destination", "Folder.Move", "fs", "folder", "test_move_folder", {"source": R + "src", "destination": R + "dst"}, [f("src/a.txt", "a"), d("dst")])
case("move_requires_existing_destination", "Folder.Move", "fs", "folder", "test_move_folder_requires_existing_destination", {"source": R + "src", "destination": R + "does_not_exist"}, [d("src")])
case("move_existing_nested_target_raises", "Folder.Move", "fs", "folder", "test_move_folder_existing_nested_target_raises", {"source": R + "src", "destination": R + "dst"}, [d("src"), d("dst/src")])
case("rename", "Folder.Rename", "fs", "folder", "test_rename_folder", {"folder": R + "old", "new_name": "new"}, [d("old")])
case("rename_existing_target_is_silent_noop", "Folder.Rename", "fs", "folder", "test_rename_folder_existing_target_is_silent_noop", {"folder": R + "old", "new_name": "new"}, [d("old"), d("new")])
case("get_files_multiple_masks", "Folder.GetFiles", "fs", "folder", "test_get_files_in_folder_with_multiple_masks", {"folder": R[:-1], "file_filter": "*.txt;*.csv"}, [f("a.txt", "a"), f("b.csv", "b"), f("c.log", "c")], unordered=True)
case("get_files_sorted_by_name_descending", "Folder.GetFiles", "fs", "folder", "test_get_files_in_folder_sorted_by_name_descending", {"folder": R[:-1], "sort_by": [["Name", True]]}, [f("a.txt", "a"), f("b.txt", "b")])
case("get_subfolders", "Folder.GetSubfolders", "fs", "folder", "test_get_subfolders_in_folder", {"folder": R[:-1]}, [d("sub1"), d("sub2"), f("file.txt", "x")], unordered=True)
case("if_folder_exists_true", "Folder.IfFolderExists", "fs", "folder", "test_if_folder_exists", {"folder": R[:-1]})
case("if_folder_exists_false", "Folder.IfFolderExists", "fs", "folder", "test_if_folder_exists", {"folder": R + "missing"})

# ----------------------------------------------------------------------- zip
case("zip_round_trip_zip", "Compression.ZipFiles", "zip", "zip", "test_zip_and_unzip_round_trip", {"archive_path": R + "out.zip", "files_or_folders": [R + "src/a.txt"]}, [f("src/a.txt", "hello")])
case("zip_round_trip_unzip", "Compression.UnzipFiles", "zip", "zip", "test_zip_and_unzip_round_trip", {"archive_path": R + "out.zip", "destination_folder": R + "extracted"},
     [{"path": "out.zip", "zip": {"a.txt": {"text": "hello"}}}], unordered=True)
case("zip_includes_empty_directory_marker", "Compression.ZipFiles", "zip", "zip", "test_zip_includes_empty_directory_marker", {"archive_path": R + "out.zip", "files_or_folders": [R + "src"]}, [d("src/empty")])
case("zip_appends_to_existing_archive", "Compression.ZipFiles", "zip", "zip", "test_zip_appends_to_existing_archive", {"archive_path": R + "out.zip", "files_or_folders": [R + "b.txt"]},
     [f("a.txt", "a"), f("b.txt", "b"), {"path": "out.zip", "zip": {"a.txt": {"text": "a"}}}])
case("zip_existing_invalid_file_raises", "Compression.ZipFiles", "zip", "zip", "test_zip_existing_invalid_file_raises", {"archive_path": R + "out.zip", "files_or_folders": [R + "a.txt"]}, [f("out.zip", "not a zip"), f("a.txt", "a")])
case("zip_missing_source_raises", "Compression.ZipFiles", "zip", "zip", "test_zip_missing_source_raises_and_leaves_archive_untouched", {"archive_path": R + "out.zip", "files_or_folders": [R + "missing.txt"]})
case("zip_with_password", "Compression.ZipFiles", "zip", "zip", "test_zip_and_unzip_with_password", {"archive_path": R + "out.zip", "files_or_folders": [R + "a.txt"], "password": "hunter2"}, [f("a.txt", "secret content")])
case("unzip_with_password", "Compression.UnzipFiles", "zip", "zip", "test_zip_and_unzip_with_password", {"archive_path": R + "out.zip", "destination_folder": R + "extracted", "password": "hunter2"},
     [{"path": "out.zip", "zip": {"a.txt": {"text": "secret content"}}, "password": "hunter2"}], unordered=True)
case("unzip_missing_archive_raises", "Compression.UnzipFiles", "zip", "zip", "test_unzip_missing_archive_raises", {"archive_path": R + "missing.zip", "destination_folder": R + "dest"})
case("unzip_include_exclude_masks", "Compression.UnzipFiles", "zip", "zip", "test_unzip_respects_include_and_exclude_masks", {"archive_path": R + "out.zip", "destination_folder": R + "dest", "include_mask": "*.txt", "exclude_mask": "c.txt"},
     [{"path": "out.zip", "zip": {"a.txt": {"text": "a"}, "b.csv": {"text": "b"}, "c.txt": {"text": "c"}}}], unordered=True)
case("unzip_blocks_zip_slip", "Compression.UnzipFiles", "zip", "zip", "test_unzip_blocks_zip_slip", {"archive_path": R + "evil.zip", "destination_folder": R + "dest"},
     [{"path": "evil.zip", "zip": {"../escaped.txt": {"text": "evil"}}}])

# ---------------------------------------------------------------------- text
def tc(cid, action, test, args):
    case(cid, action, "text", "text", test, args)

tc("append_line", "Text.AppendLine", "test_append_line_uses_windows_newline", {"text": "a", "line_to_append": "b"})
tc("append_line_empty", "Text.AppendLine", "test_append_line_uses_windows_newline", {"text": "a"})
tc("change_case_upper", "Text.ChangeCase", "test_change_case_upper_lower", {"text": "Hello World", "new_case": "UpperCase"})
tc("change_case_lower", "Text.ChangeCase", "test_change_case_upper_lower", {"text": "Hello World", "new_case": "LowerCase"})
tc("change_case_title", "Text.ChangeCase", "test_change_case_title_capitalizes_every_word", {"text": "hELLO wORLD", "new_case": "TitleCase"})
tc("change_case_sentence", "Text.ChangeCase", "test_change_case_sentence_capitalizes_only_first_letter", {"text": "HELLO WORLD", "new_case": "SentenceCase"})
tc("create_html_content_pass_through", "Text.CreateHTMLContent", "test_create_html_content_is_pass_through", {"html_editor": "<b>hi</b>"})
tc("random_empty_pool_is_empty", "Text.Random", "test_create_random_text_empty_pool_returns_empty_string", {"use_upper_case_letters": False, "use_lower_case_letters": False, "use_digits": False, "use_symbols": False})
tc("crop_before_flag", "Text.CropText", "test_crop_text_before_flag", {"text": "hello-world", "mode": "GetTextBeforeFlag", "from_flag": "-"})
tc("crop_after_empty_flag_not_found", "Text.CropText", "test_crop_text_after_flag_with_empty_flag_is_not_found", {"text": "hello-world", "mode": "GetTextAfterFlag", "from_flag": ""})
tc("crop_between_flags", "Text.CropText", "test_crop_text_between_flags", {"text": "<a>middle</a>", "mode": "GetTextBetweenFlags", "from_flag": "<a>", "to_flag": "</a>"})
tc("escape_regex", "Text.EscapeForRegularExpression", "test_escape_for_regular_expression", {"text": "a.b*c"})
tc("subtext_from_position", "Text.GetSubtext", "test_get_subtext_basic", {"text": "hello world", "character_position": 6, "start_index": "CharacterPosition"})
tc("subtext_number_of_chars", "Text.GetSubtext", "test_get_subtext_basic", {"text": "hello", "number_of_chars": 3, "length": "NumberOfChars"})
tc("subtext_start_out_of_range", "Text.GetSubtext", "test_get_subtext_out_of_range_raises", {"text": "hi", "start_index": "CharacterPosition", "character_position": 10})
tc("subtext_length_out_of_range", "Text.GetSubtext", "test_get_subtext_out_of_range_raises", {"text": "hi", "length": "NumberOfChars", "number_of_chars": -1})
tc("join_standard_newline", "Text.JoinText", "test_join_text_standard_newline_is_windows_style", {"items": ["a", "b"], "delimiter_type": "Standard", "standard_delimiter": "NewLine"})
tc("join_delimiter_times", "Text.JoinText", "test_join_text_delimiter_times_repeats_separator", {"items": ["a", "b"], "delimiter_type": "Custom", "custom_delimiter": "-", "delimiter_times": 3})
tc("pad_multichar_truncated", "Text.Pad", "test_pad_text_multichar_padding_is_truncated_to_fit", {"text": "ab", "padding_text": "xy", "total_length": 7})
tc("pad_empty_falls_back_to_space", "Text.Pad", "test_pad_text_empty_padding_falls_back_to_space", {"text": "ab", "padding_text": "", "total_length": 5})
tc("pad_no_change_when_long_enough", "Text.Pad", "test_pad_text_no_change_when_already_long_enough", {"text": "hello world", "total_length": 5})
tc("parse_first_occurrence", "Text.ParseText", "test_parse_text_first_occurrence_only", {"text": "abcabc", "text_to_find": "bc", "first_occurrence_only": True})
tc("parse_all_occurrences", "Text.ParseText", "test_parse_text_all_occurrences", {"text": "abcabc", "text_to_find": "bc", "first_occurrence_only": False})
tc("parse_not_found", "Text.ParseText", "test_parse_text_not_found", {"text": "abc", "text_to_find": "zz", "first_occurrence_only": True})
tc("parse_regex_starting_position", "Text.ParseText", "test_parse_text_regex_starting_position_excludes_earlier_matches", {"text": "aaXaa", "text_to_find": "a+", "is_regex": True, "starting_position": 3, "first_occurrence_only": False})
tc("parse_invalid_regex", "Text.ParseText", "test_parse_text_invalid_regex_raises", {"text": "abc", "text_to_find": "(", "is_regex": True})
tc("replace_empty_find_returns_find", "Text.Replace", "test_replace_text_empty_text_to_find_returns_text_to_find_itself", {"text": "hello", "text_to_find": "", "replace_with": "REPLACED"})
tc("replace_plain", "Text.Replace", "test_replace_text_plain", {"text": "hello world", "text_to_find": "world", "replace_with": "there"})
tc("replace_ignore_case", "Text.Replace", "test_replace_text_ignore_case", {"text": "Hello WORLD", "text_to_find": "world", "replace_with": "there", "ignore_case": True})
tc("replace_regex", "Text.Replace", "test_replace_text_regex", {"text": "a1b2c3", "text_to_find": "\\d", "replace_with": "#", "is_regex": True})
tc("replace_escape_sequences", "Text.Replace", "test_replace_text_escape_sequences", {"text": "a,b", "text_to_find": ",", "replace_with": "\\n", "activate_escape_sequences": True})
tc("split_custom", "Text.SplitText", "test_split_text_standard_delimiter", {"text": "a,b,,c", "delimiter_type": "Custom", "custom_delimiter": ","})
tc("split_number_of_characters", "Text.SplitText", "test_split_text_number_of_characters", {"text": "abcdefg", "delimiter_type": "NumberOfCharacters", "split_interval": 3})
tc("split_regex", "Text.SplitText", "test_split_text_regex", {"text": "a1b22c", "delimiter_type": "Custom", "custom_delimiter": "\\d+", "is_regex": True})
tc("trim_both", "Text.Trim", "test_trim_text_variants", {"text": "  hi  ", "trim_option": "Both"})
tc("trim_from_start", "Text.Trim", "test_trim_text_variants", {"text": "  hi  ", "trim_option": "FromStart"})
tc("trim_to_end", "Text.Trim", "test_trim_text_variants", {"text": "  hi  ", "trim_option": "ToEnd"})
tc("number_to_text_thousands", "Text.FromNumber", "test_number_to_text_with_thousands_separator", {"number": DEC("1234.5"), "decimal_places": 2})
tc("number_to_text_no_thousands", "Text.FromNumber", "test_number_to_text_without_thousands_separator", {"number": DEC("1234.5"), "decimal_places": 1, "use_thousands_separator": False})
tc("text_to_number_strips_thousands", "Text.ToNumber", "test_text_to_number_strips_thousands_separator", {"text": "1,234.50"})
tc("text_to_number_invalid", "Text.ToNumber", "test_text_to_number_invalid_raises", {"text": "not a number"})
tc("datetime_to_text_custom", "Text.ConvertDateTimeToText", "test_datetime_to_text_custom_format", {"value": DT("2024-01-02T03:04:05"), "format_type": "Custom", "custom_format": "yyyy-MM-dd HH:mm:ss"})
tc("datetime_to_text_invalid_format_empty", "Text.ConvertDateTimeToText", "test_datetime_to_text_invalid_format_returns_empty_string", {"value": DT("2024-01-02T00:00:00"), "format_type": "Standard", "standard_format": "not-a-format"})
tc("text_to_datetime_custom", "Text.ConvertTextToDateTime", "test_text_to_datetime_custom_format", {"text": "2024-01-02", "date_is_in_custom_format": True, "custom_format": "yyyy-MM-dd"})
tc("text_to_datetime_invalid", "Text.ConvertTextToDateTime", "test_text_to_datetime_invalid_raises", {"text": "not a date", "date_is_in_custom_format": True, "custom_format": "yyyy-MM-dd"})

# ------------------------------------------------------------------ datetime
def dc(cid, action, test, args):
    case(cid, action, "datetime", "datetime", test, args)

dc("add_seconds", "DateTime.Add", "test_add_to_datetime_simple_units", {"value": DT("2024-01-01T00:00:00"), "time_to_add": 90, "time_unit": "Seconds"})
dc("add_days", "DateTime.Add", "test_add_to_datetime_simple_units", {"value": DT("2024-01-01T00:00:00"), "time_to_add": 2, "time_unit": "Days"})
dc("add_months_clamps_end_of_month", "DateTime.Add", "test_add_to_datetime_months_clamps_end_of_month", {"value": DT("2024-01-31T00:00:00"), "time_to_add": 1, "time_unit": "Months"})
dc("add_years_leap_day", "DateTime.Add", "test_add_to_datetime_years", {"value": DT("2020-02-29T00:00:00"), "time_to_add": 1, "time_unit": "Years"})
dc("subtract_days", "DateTime.Subtract", "test_subtract_dates_days_positive_when_from_date_is_later", {"from_date": DT("2024-01-03T00:00:00"), "subtract_date": DT("2024-01-01T00:00:00"), "time_unit": "Days"})
dc("subtract_hours", "DateTime.Subtract", "test_subtract_dates_hours", {"from_date": DT("2024-01-01T03:00:00"), "subtract_date": DT("2024-01-01T00:00:00"), "time_unit": "Hours"})
dc("current_unknown_zone_raises", "DateTime.GetCurrentDateTime", "test_get_current_datetime_unknown_zone_raises", {"time_zone_mode": "Specific", "offset": "Not/AZone"})
dc("current_windows_unknown_location_raises", "DateTime.GetCurrentDateTime", "test_get_current_datetime_windows_mode_unknown_location_raises", {"time_zone_mode": "Windows", "time_zone_location": "NotARealTimeZone"})

# ---------------------------------------------------------------------- hash
case("hash_text_sha256", "Cryptography.HashText", "hash", "hash", "test_hash_text_sha256", {"text_to_hash": "hello"})
case("hash_text_with_key_hmac", "Cryptography.HashTextWithKey", "hash", "hash", "test_hash_text_with_key_hmac", {"text_to_hash": "hello", "hash_key": "key"})
_h = [{"path": "a.txt", "base64": "aABlAGwAbABvAA=="}]  # "hello" as UTF-16LE without BOM
case("hash_from_file", "Cryptography.HashFromFile", "hash", "hash", "test_hash_from_file_round_trips_through_text_decode", {"path": R + "a.txt"}, _h)
case("hash_from_file_with_key", "Cryptography.HashFromFileWithKey", "hash", "hash", "test_hash_from_file_with_key", {"path": R + "a.txt", "hash_key": "key"}, _h)

# ----------------------------------------------------------------------- xml
S = '<root><item id="1">hello</item><item id="2">world</item></root>'
def xc(cid, action, test, args, setup=None):
    case(cid, action, "xml", "xml", test, args, setup)

xc("write_file", "XML.WriteXmlToFile", "test_read_and_write_xml_round_trip", {"path": R + "a.xml", "xml": S, "format_xml": False})
xc("read_file", "XML.ReadFromFile", "test_read_and_write_xml_round_trip", {"path": R + "a.xml"}, [f("a.xml", S)])
xc("write_rejects_invalid_xml", "XML.WriteXmlToFile", "test_write_xml_rejects_invalid_xml", {"path": R + "a.xml", "xml": "<not valid"})
xc("read_rejects_dtd", "XML.ReadFromFile", "test_read_xml_rejects_dtd", {"path": R + "a.xml"}, [f("a.xml", "<!DOCTYPE root><root/>")])
xc("get_value_text", "XML.GetXmlElementValue", "test_get_xml_element_value_text", {"xml": S, "xpath_query": "//item[@id='1']"})
xc("get_value_numeric", "XML.GetXmlElementValue", "test_get_xml_element_value_numeric", {"xml": "<root><n>42.5</n></root>", "xpath_query": "//n", "value_type": "Numeric"})
xc("get_value_boolean", "XML.GetXmlElementValue", "test_get_xml_element_value_boolean", {"xml": "<root><b>true</b></root>", "xpath_query": "//b", "value_type": "Boolean"})
xc("get_value_convert_error", "XML.GetXmlElementValue", "test_get_xml_element_value_convert_error", {"xml": "<root><n>not-a-number</n></root>", "xpath_query": "//n", "value_type": "Numeric"})
xc("get_value_zero_match_raises", "XML.GetXmlElementValue", "test_get_xml_element_value_zero_match_raises", {"xml": S, "xpath_query": "//missing"})
xc("get_value_invalid_xpath_raises", "XML.GetXmlElementValue", "test_get_xml_element_value_invalid_xpath_raises", {"xml": S, "xpath_query": "///[[["})
xc("set_value_overwrites_text", "XML.SetElementValue", "test_set_xml_element_value_overwrites_text", {"xml": S, "xpath_query": "//item[@id='1']", "value": "changed"})
xc("get_attribute", "XML.GetXmlElementAttribute", "test_get_set_remove_attribute", {"xml": S, "xpath_query": "//item[@id='1']", "attribute_name": "id"})
xc("get_attribute_missing_raises", "XML.GetXmlElementAttribute", "test_get_set_remove_attribute", {"xml": S, "xpath_query": "//item[@id='1']", "attribute_name": "missing"})
xc("set_attribute", "XML.SetElementAttribute", "test_get_set_remove_attribute", {"xml": S, "xpath_query": "//item[@id='1']", "attribute_name": "new-attr", "value": "value"})
xc("remove_attribute", "XML.RemoveElementAttribute", "test_get_set_remove_attribute", {"xml": S, "xpath_query": "//item[@id='1']", "attribute_name": "id"})
xc("remove_attribute_missing_raises", "XML.RemoveElementAttribute", "test_get_set_remove_attribute", {"xml": S, "xpath_query": "//item[@id='1']", "attribute_name": "nonexistent"})
xc("insert_requires_xpath", "XML.InsertElement", "test_insert_xml_element_requires_xpath", {"xml": S, "xpath_query": "", "fragment": "<new/>"})
xc("insert_appends_as_last_child", "XML.InsertElement", "test_insert_xml_element_appends_as_last_child", {"xml": S, "xpath_query": "//root", "fragment": "<new>added</new>"})
xc("insert_zero_match_raises", "XML.InsertElement", "test_insert_xml_element_zero_match_raises", {"xml": S, "xpath_query": "//missing", "fragment": "<new/>"})
xc("remove_element_all_matches", "XML.RemoveElement", "test_remove_xml_element_removes_all_matches", {"xml": S, "xpath_query": "//item"})
xc("remove_element_zero_match_noop", "XML.RemoveElement", "test_remove_xml_element_zero_match_is_silent_noop", {"xml": S, "xpath_query": "//missing"})
xc("xpath_all_matches", "XML.ExecuteXPathQuery", "test_execute_xpath_query_returns_all_matches", {"xml": S, "xpath_query": "//item/text()"})
xc("xpath_first_value_only", "XML.ExecuteXPathQuery", "test_execute_xpath_query_first_value_only", {"xml": S, "xpath_query": "//item/text()", "first_value_only": True})
xc("xpath_zero_match_list", "XML.ExecuteXPathQuery", "test_execute_xpath_query_zero_match_is_not_an_error", {"xml": S, "xpath_query": "//missing"})
xc("xpath_zero_match_first_none", "XML.ExecuteXPathQuery", "test_execute_xpath_query_zero_match_is_not_an_error", {"xml": S, "xpath_query": "//missing", "first_value_only": True})

# ----------------------------------------------------------------- variables
def vc(cid, action, test, args, src="var"):
    case(cid, action, "variables", src, test, args)

vc("truncate_integer_part", "Variables.TruncateNumber", "test_truncate_number_integer_and_decimal_part", {"number": 3.7, "mode": "GetIntegerPart"})
vc("truncate_decimal_part", "Variables.TruncateNumber", "test_truncate_number_integer_and_decimal_part", {"number": 3.75, "mode": "GetDecimalPart"})  # binary-exact input: 3.7 - 3 is the float artefact 0.7000000000000002, which PAD (decimal) does not produce
vc("truncate_round_nth_digit", "Variables.TruncateNumber", "test_truncate_number_round_at_nth_digit", {"number": 3.14159, "mode": "RoundAtNthDecimalDigits", "decimal_digits": 2})
vc("increase", "Variables.IncreaseVariable", "test_increase_decrease_variable", {"value": 5, "increment": 2})
vc("decrease", "Variables.DecreaseVariable", "test_increase_decrease_variable", {"value": 5, "decrement": 2})
vc("list_add_item", "Variables.AddItemToList", "test_add_item_to_list_mutates_in_place", {"items": [1, 2], "item": 3})
vc("list_remove_by_index", "Variables.RemoveItemFromList", "test_remove_item_from_list_by_index_and_value", {"items": ["a", "b", "c"], "index": 1})
vc("list_remove_by_value", "Variables.RemoveItemFromList", "test_remove_item_from_list_by_index_and_value", {"items": ["a", "c"], "value": "a"})
vc("list_remove_first_occurrence", "Variables.RemoveItemFromList", "test_remove_item_from_list_by_value_all_occurrences", {"items": ["a", "b", "a", "c"], "value": "a"})
vc("list_remove_all_occurrences", "Variables.RemoveItemFromList", "test_remove_item_from_list_by_value_all_occurrences", {"items": ["a", "b", "a", "c"], "value": "a", "all_occurrences": True})
vc("list_reverse", "Variables.ReverseList", "test_clear_reverse_shuffle_list", {"items": [1, 2, 3]})
vc("list_clear", "Variables.ClearList", "test_clear_reverse_shuffle_list", {"items": [3, 2, 1]})
vc("list_merge", "Variables.MergeLists", "test_merge_lists_extends_target", {"target": [1, 2], "other": [3, 4]})
vc("list_subtract_case_sensitive", "Variables.SubtractLists", "test_subtract_lists_is_case_sensitive_for_strings", {"items": ["Apple"], "other": ["apple"]})
vc("list_subtract_numeric_string_equals_number", "Variables.SubtractLists", "test_subtract_lists_coerces_numeric_string_and_number_as_equal", {"items": ["1"], "other": [1]})
vc("list_common_case_sensitive", "Variables.FindCommonListItems", "test_find_common_list_items_is_case_sensitive_for_strings", {"items": ["Apple"], "other": ["apple"]})
vc("list_common_numeric_string_equals_number", "Variables.FindCommonListItems", "test_find_common_list_items_coerces_numeric_string_and_number_as_equal", {"items": ["1"], "other": [1]})
vc("list_dedupe_ignore_case", "Variables.RemoveDuplicateItemsFromList", "test_remove_duplicate_items_ignore_case_only_for_all_string_lists", {"items": ["a", "A", "b"], "ignore_case": True})
vc("list_dedupe_ignore_case_mixed_types", "Variables.RemoveDuplicateItemsFromList", "test_remove_duplicate_items_ignore_case_only_for_all_string_lists", {"items": ["a", "A", 1, 1], "ignore_case": True})
vc("list_sort_by_property", "Variables.SortList", "test_sort_list_by_properties", {"items": [{"age": 30, "name": "b"}, {"age": 20, "name": "a"}], "keys": ["age"]})
vc("list_sort_two_keys_mixed_directions", "Variables.SortList", "test_sort_list_by_properties_with_independent_directions",
   {"items": [{"name": "Bob", "age": 30}, {"name": "Alice", "age": 25}, {"name": "Carol", "age": 25}], "keys": ["age", "name"], "key_descending": [False, True]})
vc("table_create_copy", "Variables.CreateNewDatatable", "test_create_new_datatable_is_a_copy", {"source": [{"a": 1}]})
vc("table_add_row_dict", "Variables.AddRowToDataTable", "test_add_delete_modify_row", {"table": [{"a": 1, "b": 2}], "row": {"a": 3, "b": 4}})
vc("table_modify_item", "Variables.ModifyDataTableItem", "test_add_delete_modify_row", {"table": [{"a": 1, "b": 2}], "row_index": 0, "column": "a", "value": 99})
vc("table_delete_row", "Variables.DeleteRowFromDataTable", "test_add_delete_modify_row", {"table": [{"a": 1, "b": 2}, {"a": 3, "b": 4}], "index": 0})
vc("table_modify_item_numeric_column_index", "Variables.ModifyDataTableItem", "test_modify_datatable_item_accepts_numeric_column_index", {"table": [{"a": 1, "b": 2}], "row_index": 0, "column": "1", "value": 99})
vc("table_modify_item_column_index_out_of_range", "Variables.ModifyDataTableItem", "test_modify_datatable_item_numeric_column_index_out_of_range_raises", {"table": [{"a": 1, "b": 2}], "row_index": 0, "column": "5", "value": 99})
# PAD: AddRowToDataTable.InsertItemToDataTable (PositionToAddRow = BeforeRowIndex, 0-based RowIndex)
# RowToAdd is a List<object> in PAD (note 124), assigned by column position: the row is a list.
vc("table_insert_row_before_index", "Variables.AddRowToDataTable", "test_insert_row_to_datatable", {"table": [{"a": 1}, {"a": 3}], "row": [2], "position": "BeforeRowIndex", "index": 1})
vc("table_insert_row_list_at_start", "Variables.AddRowToDataTable", "test_insert_row_to_datatable", {"table": [{"a": 1, "b": 2}], "row": [3, 4], "position": "BeforeRowIndex", "index": 0})
# PAD: AddColumnToDataTable.InsertColumnToDataTable (PositionToAddColumn = BeforeColumnIndex, 0-based ColumnIndex)
vc("table_insert_column", "Variables.AddColumnToDataTable", "test_insert_column_to_datatable", {"table": [{"a": 1, "b": 2}], "column": "new", "position": "BeforeColumnIndex", "index": 1})
vc("table_delete_column_by_index", "Variables.DeleteColumnFromDataTable", "test_delete_column_from_datatable_by_numeric_index", {"table": [{"a": 1, "b": 2, "c": 3}], "column": 1})
vc("table_add_row_list_positional", "Variables.AddRowToDataTable", "test_add_row_to_datatable_with_list_zips_positionally_against_existing_columns", {"table": [{"a": 1, "b": 2}], "row": [3, 4]})
vc("table_add_row_list_on_empty_table_raises", "Variables.AddRowToDataTable", "test_add_row_to_datatable_with_list_on_empty_table_raises_clear_error", {"table": [], "row": [1, 2]})
vc("table_add_row_list_wrong_length_raises", "Variables.AddRowToDataTable", "test_add_row_to_datatable_with_list_wrong_length_raises", {"table": [{"a": 1, "b": 2}], "row": [3, 4, 5]})
FR = "Variables.FindOrReplaceInDataTable"
vc("table_replace_returns_matches", FR, "test_find_and_replace_in_datatable_everywhere_returns_matches_and_mutates_table", {"table": [{"a": "hello", "b": "world"}], "value_to_find": "hello", "text_to_replace_with": "HI"})
vc("table_replace_case_insensitive", FR, "test_find_and_replace_in_datatable_everywhere_case_insensitive_preserves_replacement", {"table": [{"a": "Hello world"}], "value_to_find": "hello", "text_to_replace_with": "HI", "match_case": False})
vc("table_replace_match_case_true", FR, "test_find_and_replace_in_datatable_everywhere_match_case_true_is_case_sensitive", {"table": [{"a": "Hello world"}], "value_to_find": "hello", "text_to_replace_with": "HI", "match_case": True})
vc("table_replace_entire_cell", FR, "test_find_and_replace_in_datatable_everywhere_entire_cell_contents", {"table": [{"a": "apple", "b": "apple"}], "value_to_find": "apple", "text_to_replace_with": "banana", "match_entire_cell_contents": True})
vc("table_replace_regex_case_sensitive", FR, "test_find_and_replace_in_datatable_everywhere_use_regex_is_case_sensitive", {"table": [{"a": "order-123"}, {"a": "ORDER-456"}], "value_to_find": "order-\\d+", "text_to_replace_with": "MATCHED", "use_regex": True})
vc("table_replace_substring_preserves_int", FR, "test_find_and_replace_in_datatable_everywhere_substring_preserves_int_type", {"table": [{"a": 100}], "value_to_find": "100", "text_to_replace_with": "200"})
vc("table_replace_regex_preserves_float", FR, "test_find_and_replace_in_datatable_everywhere_regex_preserves_float_type", {"table": [{"a": 12.5}], "value_to_find": "12\\.5", "text_to_replace_with": "99.75", "use_regex": True})
vc("table_replace_entire_cell_becomes_string", FR, "test_find_and_replace_in_datatable_everywhere_entire_cell_contents_does_not_preserve_type", {"table": [{"a": 100}], "value_to_find": "100", "text_to_replace_with": "200", "match_entire_cell_contents": True})
vc("table_replace_first_match_only", FR, "test_find_and_replace_in_datatable_everywhere_all_matches_false_stops_at_first", {"table": [{"a": "x", "b": "x"}, {"a": "x", "b": "x"}], "value_to_find": "x", "text_to_replace_with": "y", "all_matches": False})
vc("table_replace_column_scoped", FR, "test_find_and_replace_in_datatable_everywhere_column_scoped", {"table": [{"a": "x", "b": "x"}, {"a": "y", "b": "x"}], "value_to_find": "x", "text_to_replace_with": "z", "column": "b"})
vc("table_find_regex_case_sensitive", FR, "test_find_item_in_datatable_everywhere_use_regex_is_case_sensitive", {"table": [{"a": "order-123"}, {"a": "ORDER-456"}], "value_to_find": "order-\\d+", "use_regex": True})
_ft = [{"a": "apple", "b": "banana"}, {"a": "Apple", "b": "cherry"}]
vc("table_find_row_col_pairs", FR, "test_find_item_in_datatable_everywhere_returns_row_col_pairs", {"table": _ft, "value_to_find": "apple", "all_matches": True, "match_case": False, "match_entire_cell_contents": False})
vc("table_find_first_only", FR, "test_find_item_in_datatable_everywhere_all_matches_false_stops_at_first", {"table": _ft, "value_to_find": "apple", "all_matches": False})
vc("table_find_entire_cell", FR, "test_find_item_in_datatable_everywhere_entire_cell_contents", {"table": _ft, "value_to_find": "apple", "match_entire_cell_contents": True})
vc("table_find_no_match", FR, "test_find_item_in_datatable_everywhere_no_match_returns_empty", {"table": [{"a": "apple", "b": "banana"}], "value_to_find": "zzz_nomatch"})
vc("table_find_regex", FR, "test_find_item_in_datatable_everywhere_use_regex", {"table": [{"a": "order-123", "b": "no digits here"}], "value_to_find": "\\d+", "use_regex": True})
vc("table_find_column_scoped", FR, "test_find_item_in_datatable_everywhere_column_scoped", {"table": [{"a": "x", "b": "x"}, {"a": "y", "b": "x"}], "value_to_find": "x", "column": "b"})
vc("table_delete_empty_rows", "Variables.DeleteEmptyRowsFromDataTable", "test_delete_empty_and_duplicate_rows", {"table": [{"a": "", "b": ""}, {"a": "1", "b": "2"}, {"a": "1", "b": "2"}]})
vc("table_delete_duplicate_rows", "Variables.DeleteDuplicateRowsFromDataTable", "test_delete_empty_and_duplicate_rows", {"table": [{"a": "1", "b": "2"}, {"a": "1", "b": "2"}]})
vc("table_add_column_with_default", "Variables.AddColumnToDataTable", "test_add_and_delete_column", {"table": [{"a": 1}], "column": "b", "default_value": 0})
vc("table_delete_column_by_name", "Variables.DeleteColumnFromDataTable", "test_add_and_delete_column", {"table": [{"a": 1, "b": 0}], "column": "a"})
vc("table_sort", "Variables.SortDataTable", "test_sort_datatable", {"table": [{"a": 2}, {"a": 1}], "column": "a"})
vc("table_sort_by_column_index", "Variables.SortDataTable", "test_sort_datatable_by_column_index", {"table": [{"a": "x", "b": 2}, {"a": "y", "b": 1}], "column": 1})
vc("table_merge", "Variables.MergeDataTables", "test_merge_datatables", {"target": [{"a": 1}], "other": [{"a": 2}]})
_j1 = [{"Name": "Alice", "Age": "30"}, {"Name": "Bob", "Age": "25"}]
_j2 = [{"Name": "Alice", "City": "NYC"}, {"Name": "Carol", "City": "LA"}]
_jp = [{"COLUMN 1": "Name", "OPERATOR": "Equal", "COLUMN 2": "Name"}]
vc("table_join_inner", "Variables.JoinDataTable", "test_join_datatable_inner_equal_matches", {"first": _j1, "second": _j2, "join_parameters": _jp, "join_operation": "Inner"})
vc("table_join_left", "Variables.JoinDataTable", "test_join_datatable_left_pads_unmatched_first_rows_with_none", {"first": _j1, "second": _j2, "join_parameters": _jp, "join_operation": "Left"})
vc("table_join_full", "Variables.JoinDataTable", "test_join_datatable_full_also_includes_unmatched_second_rows", {"first": _j1, "second": _j2, "join_parameters": _jp, "join_operation": "Full"})
vc("table_join_no_conditions_cartesian", "Variables.JoinDataTable", "test_join_datatable_no_conditions_is_cartesian_product", {"first": [{"a": 1}, {"a": 2}], "second": [{"b": 10}], "join_parameters": []})
vc("table_join_greater_than_is_lexicographic", "Variables.JoinDataTable", "test_join_datatable_greater_than_compares_as_strings_not_numbers",
   {"first": [{"Value": "9"}], "second": [{"Value": "5"}, {"Value": "10"}, {"Value": "2"}], "join_parameters": [{"COLUMN 1": "Value", "OPERATOR": "GreaterThan", "COLUMN 2": "Value"}], "join_operation": "Inner"})
_fa = [{"Name": "Alice", "Age": "30"}, {"Name": "Bob", "Age": "25"}, {"Name": "Carol", "Age": "30"}]
C = lambda col, op, val, rule="And": {"COLUMN": col, "OPERATOR": op, "VALUE": val, "RULE": rule}  # noqa: E731
FD = "Variables.FilterDataTable"
vc("table_filter_no_conditions", FD, "test_filter_datatable_no_conditions_returns_copy", {"table": [{"a": 1}], "conditions": []})
vc("table_filter_equal", FD, "test_filter_datatable_equal_matches_same_type_values", {"table": _fa, "conditions": [C("Age", "Equal", "30")]})
vc("table_filter_equal_type_mismatch", FD, "test_filter_datatable_equal_type_mismatch_never_matches", {"table": [{"Age": 30}], "conditions": [C("Age", "Equal", "30")]})
vc("table_filter_not_equal_type_mismatch", FD, "test_filter_datatable_not_equal_type_mismatch_always_matches", {"table": [{"Age": 30}], "conditions": [C("Age", "NotEqual", "30")]})
vc("table_filter_contains", FD, "test_filter_datatable_contains_matches_substring", {"table": [{"Name": "Alice"}, {"Name": "Bob"}, {"Name": "Carol"}], "conditions": [C("Name", "Contains", "ob")]})
vc("table_filter_and", FD, "test_filter_datatable_and_combines_consecutive_conditions", {"table": _fa, "conditions": [C("Age", "Equal", "30"), C("Name", "Equal", "Carol")]})
vc("table_filter_or", FD, "test_filter_datatable_or_starts_a_new_and_group", {"table": _fa, "conditions": [C("Name", "Equal", "Bob"), C("Age", "Equal", "30", "Or")]})
vc("table_filter_match_case_true", FD, "test_filter_datatable_match_case_false_ignores_case", {"table": [{"Name": "alice"}], "conditions": [C("Name", "Equal", "Alice")], "match_case": True})
vc("table_filter_match_case_false", FD, "test_filter_datatable_match_case_false_ignores_case", {"table": [{"Name": "alice"}], "conditions": [C("Name", "Equal", "Alice")], "match_case": False})
LC = lambda op, val, rule="And": {"OPERATOR": op, "VALUE": val, "RULE": rule}  # noqa: E731
FL = "Variables.FilterList"
_n = ["Alice", "Bob", "Carol"]
vc("list_filter_no_conditions", FL, "test_filter_list_no_conditions_returns_copy", {"items": [1, 2, 3], "conditions": []})
vc("list_filter_equal_cross_type", FL, "test_filter_list_equal_cross_type_when_not_ignore_case", {"items": ["30", "25"], "conditions": [LC("Equal", 30)], "ignore_case": False})
vc("list_filter_equal_case_sensitive", FL, "test_filter_list_equal_pure_string_when_ignore_case", {"items": ["Alice", "BOB"], "conditions": [LC("Equal", "bob")], "ignore_case": False})
vc("list_filter_equal_ignore_case", FL, "test_filter_list_equal_pure_string_when_ignore_case", {"items": ["Alice", "BOB"], "conditions": [LC("Equal", "bob")], "ignore_case": True})
vc("list_filter_not_equal", FL, "test_filter_list_not_equal_inverts_equal", {"items": ["30", "25"], "conditions": [LC("NotEqual", 30)]})
vc("list_filter_contains", FL, "test_filter_list_contains_and_starts_with_and_ends_with", {"items": _n, "conditions": [LC("Contains", "ob")]})
vc("list_filter_starts_with", FL, "test_filter_list_contains_and_starts_with_and_ends_with", {"items": _n, "conditions": [LC("StartsWith", "Al")]})
vc("list_filter_ends_with", FL, "test_filter_list_contains_and_starts_with_and_ends_with", {"items": _n, "conditions": [LC("EndsWith", "rol")]})
vc("list_filter_not_contains", FL, "test_filter_list_contains_and_starts_with_and_ends_with", {"items": _n, "conditions": [LC("NotContains", "ob")]})
vc("list_filter_is_empty", FL, "test_filter_list_is_empty_and_is_not_empty", {"items": ["", "x", None], "conditions": [LC("IsEmpty", None)]})
vc("list_filter_is_not_empty", FL, "test_filter_list_is_empty_and_is_not_empty", {"items": ["", "x", None], "conditions": [LC("IsNotEmpty", None)]})
vc("list_filter_or", FL, "test_filter_list_or_rule_combines_groups", {"items": _n, "conditions": [LC("Equal", "Alice"), LC("Equal", "Carol", "Or")]})
vc("list_filter_unsupported_operator_greater_than", FL, "test_filter_list_unsupported_operator_raises_not_implemented", {"items": ["1", "2"], "conditions": [LC("GreaterThan", "1")]})
vc("table_column_into_list", "Variables.RetrieveDataTableColumnIntoList", "test_retrieve_column_into_list", {"table": [{"a": 1}, {"a": 2}], "column": "a"})
vc("table_column_into_list_by_index", "Variables.RetrieveDataTableColumnIntoList", "test_retrieve_column_into_list_by_numeric_index", {"table": [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}], "column": "1"})
vc("csv_text_from_table", "Variables.ConvertDataTableToCSV", "test_csv_round_trip", {"table": [{"a": "1", "b": "2"}, {"a": "3", "b": "4"}]})
vc("csv_text_to_table", "Variables.GenerateDataTableFromCSV", "test_csv_round_trip", {"text": "a,b\r\n1,2\r\n3,4\r\n"})
vc("csv_numeric_fields", "Variables.GenerateDataTableFromCSV", "test_csv_read_fields_as_text_false_converts_numeric_fields", {"text": "007,abc\n1,2", "first_line_contains_column_names": False, "read_fields_as_text": False})
vc("csv_decimals_negatives_exponents", "Variables.GenerateDataTableFromCSV", "test_csv_read_fields_as_text_false_handles_decimals_negatives_and_exponents", {"text": "3.14,-5,1e2,abc\r\n", "first_line_contains_column_names": False, "read_fields_as_text": False})
vc("csv_thousands_separator", "Variables.GenerateDataTableFromCSV", "test_csv_read_fields_as_text_false_handles_thousands_separator", {"text": "\"1,000\"\r\n", "first_line_contains_column_names": False, "read_fields_as_text": False})
vc("csv_fields_as_text", "Variables.GenerateDataTableFromCSV", "test_csv_read_fields_as_text_true_keeps_strings", {"text": "007,abc\r\n", "first_line_contains_column_names": False})
vc("csv_trim_fields", "Variables.GenerateDataTableFromCSV", "test_csv_trim_fields_true_strips_whitespace", {"text": " 7 , abc \r\n", "first_line_contains_column_names": False})
vc("csv_no_trim_fields", "Variables.GenerateDataTableFromCSV", "test_csv_trim_fields_false_keeps_whitespace", {"text": " 7 , abc \r\n", "first_line_contains_column_names": False, "trim_fields": False})
vc("csv_trim_header_row", "Variables.GenerateDataTableFromCSV", "test_csv_trim_fields_true_also_trims_header_row", {"text": " Name , Age \r\n Alice , 30 \r\n", "first_line_contains_column_names": True})
vc("csv_fixed_width", "Variables.GenerateDataTableFromCSV", "test_datatable_from_fixed_width_csv_splits_by_character_position", {"text": "AAABBBBBCC\nDDDEEEEEFF", "widths": "3,5,2"})
vc("csv_fixed_width_trims", "Variables.GenerateDataTableFromCSV", "test_datatable_from_fixed_width_csv_trims_and_converts_like_delimited_csv", {"text": "G  H    II", "widths": "3,5,2"})
vc("csv_fixed_width_numeric", "Variables.GenerateDataTableFromCSV", "test_datatable_from_fixed_width_csv_trims_and_converts_like_delimited_csv", {"text": "007BBBBB42", "widths": "3,5,2", "read_fields_as_text": False})
vc("csv_fixed_width_header", "Variables.GenerateDataTableFromCSV", "test_datatable_from_fixed_width_csv_header_row_uses_same_widths", {"text": "COLABCDEHE\nAAABBBBBCC", "widths": "3,5,2", "first_line_contains_column_names": True})
vc("csv_fixed_width_long_line", "Variables.GenerateDataTableFromCSV", "test_datatable_from_fixed_width_csv_long_line_ignores_extra_chars", {"text": "AAABBBBBCCXXXXX", "widths": "3,5,2"})
vc("csv_fixed_width_short_line_raises", "Variables.GenerateDataTableFromCSV", "test_datatable_from_fixed_width_csv_short_line_raises", {"text": "AAABB", "widths": "3,5,2"})
for _i, _w in enumerate(["2,3", "2 3", "2,,3"]):
    vc(f"csv_fixed_width_widths_separator_{_i}", "Variables.GenerateDataTableFromCSV", "test_parse_fixed_column_widths_accepts_comma_or_whitespace_separated", {"text": "ABCDE", "widths": _w})
vc("json_to_object", "Variables.ConvertJsonToCustomObject", "test_json_custom_object_round_trip", {"json_text": "{\"a\": 1, \"b\": [1, 2, 3]}"})
vc("object_to_json", "Variables.ConvertCustomObjectToJson", "test_json_custom_object_round_trip", {"value": {"a": 1, "b": [1, 2, 3]}})

# ------------------------------------------------------- expression operators
def ec(cid, action, test, a, b):
    case(cid, action, "expr", "expr", test, {"a": a, "b": b})

ec("add_two_numbers", "Operator.Add", "test_pad_add_adds_two_numbers", 1, 2)
ec("add_number_and_numeric_string", "Operator.Add", "test_pad_add_coerces_numeric_string_and_number", 1, "2")
ec("add_numeric_string_and_number", "Operator.Add", "test_pad_add_coerces_numeric_string_and_number", "2", 1)
ec("add_two_numeric_strings", "Operator.Add", "test_pad_add_coerces_two_numeric_strings", "1", "2")
ec("add_non_numeric_strings_concat", "Operator.Add", "test_pad_add_concatenates_non_numeric_strings", "a", "b")
ec("add_string_and_number_concat", "Operator.Add", "test_pad_add_falls_back_to_string_concat_when_either_side_is_non_numeric", "a", 1)
ec("add_number_and_string_concat", "Operator.Add", "test_pad_add_falls_back_to_string_concat_when_either_side_is_non_numeric", 1, "a")
ec("add_exponent_is_not_numeric", "Operator.Add", "test_pad_add_treats_exponent_notation_as_non_numeric", 1, "1e2")
ec("add_exponent_is_not_numeric_rev", "Operator.Add", "test_pad_add_treats_exponent_notation_as_non_numeric", "1e2", 1)
ec("add_thousands_separator_numeric", "Operator.Add", "test_pad_add_treats_thousands_separator_as_numeric", 1, "1,000")
ec("add_thousands_separator_numeric_rev", "Operator.Add", "test_pad_add_treats_thousands_separator_as_numeric", "1,000", 1)
ec("add_padded_string_numeric", "Operator.Add", "test_pad_add_treats_whitespace_padded_sign_and_leading_dot_as_numeric", 1, "  5  ")
ec("add_plus_sign_numeric", "Operator.Add", "test_pad_add_treats_whitespace_padded_sign_and_leading_dot_as_numeric", 1, "+5")
ec("add_leading_dot_numeric", "Operator.Add", "test_pad_add_treats_whitespace_padded_sign_and_leading_dot_as_numeric", 1, ".5")
ec("add_boolean_is_not_numeric", "Operator.Add", "test_pad_add_does_not_treat_boolean_as_numeric", 1, True)
ec("add_boolean_is_not_numeric_rev", "Operator.Add", "test_pad_add_does_not_treat_boolean_as_numeric", False, 1)
ec("equal_numeric_string_number", "Operator.Equal", "test_pad_equal_coerces_numeric_string_and_number", "1", 1)
ec("equal_number_numeric_string", "Operator.Equal", "test_pad_equal_coerces_numeric_string_and_number", 1, "1")
ec("equal_case_sensitive", "Operator.Equal", "test_pad_equal_is_case_sensitive_for_strings", "Apple", "apple")
ec("equal_identical_strings", "Operator.Equal", "test_pad_equal_matches_identical_strings", "abc", "abc")
ec("equal_identical_numbers", "Operator.Equal", "test_pad_equal_matches_identical_numbers", 1, 1)
ec("equal_exponent_is_not_numeric", "Operator.Equal", "test_pad_equal_treats_exponent_notation_as_non_numeric", "1e2", 100)
ec("equal_exponent_is_not_numeric_rev", "Operator.Equal", "test_pad_equal_treats_exponent_notation_as_non_numeric", 100, "1e2")
ec("equal_thousands_separator_numeric", "Operator.Equal", "test_pad_equal_treats_thousands_separator_as_numeric", "1,000", 1000)
ec("equal_thousands_separator_numeric_rev", "Operator.Equal", "test_pad_equal_treats_thousands_separator_as_numeric", 1000, "1,000")
ec("equal_padded_string_numeric", "Operator.Equal", "test_pad_equal_treats_whitespace_padded_number_as_numeric", "  5  ", 5)
ec("equal_true_one", "Operator.Equal", "test_pad_equal_boolean_vs_int_uses_python_native_equality", True, 1)
ec("equal_false_zero", "Operator.Equal", "test_pad_equal_boolean_vs_int_uses_python_native_equality", False, 0)

# ------------------------------------------------------------------ machinery
PROVENANCE_FILE = HERE / "provenance.json"
PROV = json.loads(PROVENANCE_FILE.read_text(encoding="utf-8"))
PAD2PY_REPO = Path(os.environ.get("PAD2PY_REPO") or Path.home() / "pad2py")
FINDINGS_PATH = "design/dsl_format_findings.md"
FINDINGS_COMMIT = re.search(r"@([0-9a-f]{7,40})$", PROV["findingsRef"]).group(1)  # type: ignore[union-attr]
# vm-verified ids whose findings evidence could not be checked (pad2py@commit unavailable)
UNVERIFIED: list[str] = []

# Vectors that would freeze a gap of the reference (it raises NotImplementedError, or cannot
# represent what PAD does) as expected behaviour. They are not exported; README lists them.
GAPS: dict[str, str] = {
    "Variables.FilterList.list_filter_unsupported_operator_greater_than":
        "the reference raises NotImplementedError for the GreaterThan operator of FilterList; PAD supports it",
    "Variables.AddRowToDataTable.table_add_row_list_on_empty_table_raises":
        "the reference cannot track the columns of a table without rows and raises ValueError; PAD accepts a list row "
        "for a table that has columns but no rows",
}

REGEX_ACTIONS = {"Text.ParseText", "Text.Replace", "Text.SplitText", "Text.EscapeForRegularExpression"}

_src_cache: dict[str, str] = {}


def _norm(text: str) -> str:
    return re.sub(r"[\s#]+", "", text)


def test_text(src: str, name: str) -> str:
    if src not in _src_cache:
        _src_cache[src] = (REPO / src).read_text(encoding="utf-8")
    text = _src_cache[src]
    m = re.search(rf"^def {re.escape(name)}\(.*?(?=^def |^class |\Z)", text, re.S | re.M)
    if not m:
        raise SystemExit(f"source test not found: {src}::{name}")
    return m.group(0)


def findings_text() -> str | None:
    """The findings document at the pinned commit (`git show <commit>:<path>` in a local pad2py
    clone), never the working tree. None when the clone or the commit is not available."""
    try:
        out = subprocess.run(["git", "-C", str(PAD2PY_REPO), "show", f"{FINDINGS_COMMIT}:{FINDINGS_PATH}"],
                             capture_output=True, check=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.decode("utf-8")


def provenance_of(vid: str, body: str, findings: str | None) -> dict[str, Any]:
    """Per-vector provenance: `guessed` unless the audit table lists the vector with its evidence."""
    entry = PROV["vmVerified"].get(vid)
    if entry is None:
        return {"provenance": "guessed"}
    ev = entry["evidence"]
    haystack = body if entry["evidenceFrom"] == "test-comment" else findings
    if haystack is None:
        UNVERIFIED.append(vid)
    elif _norm(ev) not in _norm(haystack):
        raise SystemExit(f"{vid}: provenance evidence not found in its {entry['evidenceFrom']}")
    return {"provenance": "vm-verified", "provenance_source": f"{PROV['findingsRef']} 知見{entry['note']}",
            "provenance_evidence": ev}


def enc_args(action: str, args: dict[str, Any]) -> dict[str, Any]:
    tables = vr.TABLE_ARGS.get(action, [])
    out = {}
    for k, v in args.items():
        if k in tables and isinstance(v, list):
            out[vr.pad_name(action, k)] = vr.table_node(v, [], None)
        else:
            out[vr.pad_name(action, k)] = vr.encode_value(v, None)
    return out


def build() -> dict[str, list[dict[str, Any]]]:
    UNVERIFIED.clear()
    out: dict[str, list[dict[str, Any]]] = {}
    seen: set[str] = set()
    findings = findings_text()
    ids = {f"{c['action']}.{c['id']}" for c in CASES}
    for sect in ("vmVerified", "guessedAfterAudit"):
        for vid in PROV[sect]:
            if vid not in ids:
                raise SystemExit(f"provenance.json lists unknown vector {vid}")
    for vid in GAPS:
        if vid not in ids:
            raise SystemExit(f"GAPS lists unknown vector {vid}")
    for c in CASES:
        vid = f"{c['action']}.{c['id']}"
        assert vid not in seen, vid
        seen.add(vid)
        if vid in GAPS:
            continue
        for k in c["args"]:  # the name mapping must round-trip
            assert vr.lib_name(c["action"], vr.pad_name(c["action"], k)) == k, (vid, k)
        vec: dict[str, Any] = {"id": vid, "action": c["action"], "capability": None, "area": c["area"],
                               "args": enc_args(c["action"], c["args"]), "setup": c["setup"]}
        if c["action"] in REGEX_ACTIONS or any(k in ("IsRegEx",) for k in vec["args"]):
            vec["regexDialect"] = "python-re"
        observed = vr.run_vector(vec)
        if c["unordered"]:
            observed["unordered"] = True
            observed["result"] = sorted(observed["result"], key=vr._canon)  # stable file content
        vec["expect"] = observed
        entry = PROV["vmVerified"].get(vid)
        if entry and "evidenceExpect" in entry:  # hand-written from the VM note: the reference must agree
            diffs = vr.matches_expect(entry["evidenceExpect"], observed)
            if diffs:
                raise SystemExit(f"{vid}: the reference contradicts the VM evidence ({diffs}); fix the reference "
                                 "or list the vector in GAPS as a known gap")
        vec.update(provenance_of(vid, test_text(c["src"], c["test"]), findings))
        vec["source"] = f"{c['src']}::{c['test']}"
        out.setdefault(f"{c['area']}/{c['action']}.json", []).append(vec)
    return out


def file_text(vecs: list[dict[str, Any]]) -> str:
    doc = {"formatVersion": 1, "environment": vr.ENVIRONMENT, "vectors": vecs}
    return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"


HASHED_FIELDS = ("action", "capability", "args", "setup", "regexDialect", "expect")


def vector_sha256(vec: dict[str, Any]) -> str:
    """Hash of everything that determines the outcome (hash definition 2): action, capability,
    args, setup, regexDialect and expect. Only id/area/provenance*/source metadata is left out."""
    body = {k: vec.get(k) for k in HASHED_FIELDS}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def vm_guard(vectors: list[dict[str, Any]], prov: dict[str, Any]) -> list[str]:
    """Ids of vm-verified vectors whose hashed fields are not the one last re-confirmed
    against its VM evidence (provenance.json: `vectorSha256` and `reconfirmedAt`, the commit of
    the re-audit). A vector without a recorded hash or commit counts as unconfirmed."""
    bad = []
    for v in vectors:
        if v.get("provenance") != "vm-verified":
            continue
        e = prov["vmVerified"].get(v["id"], {})
        if e.get("vectorSha256") != vector_sha256(v) or not re.fullmatch(r"[0-9a-f]{40}", e.get("reconfirmedAt", "")):
            bad.append(v["id"])
    return bad


def commit_exists(commit: str, repo: Path = FLOWIR) -> tuple[bool | None, str]:
    """(True|False, "") when git can tell; (None, reason) when it genuinely cannot (no git, not a
    repository, or a shallow clone that may lack the commit). A well-formed hash that is not in
    a usable repository is False: a fabricated commit must not pass."""
    try:
        shallow = subprocess.run(["git", "-C", str(repo), "rev-parse", "--is-shallow-repository"],
                                 capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"git is not available ({exc})"
    if shallow.returncode != 0:
        return None, "not a git repository"
    r = subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{commit}^{{commit}}"], capture_output=True, timeout=30)
    if r.returncode == 0:
        return True, ""
    if shallow.stdout.strip() == b"true":
        return None, "shallow clone: the commit may be missing from it"
    return False, ""


def _option_values(argv: list[str], name: str) -> list[str]:
    out = []
    for i, a in enumerate(argv):
        if a == name:
            if i + 1 >= len(argv) or argv[i + 1].startswith("--"):
                raise SystemExit(f"{name} needs a value")
            out.append(argv[i + 1])
    return out


def _vector_diff(old: dict[str, Any] | None, new: dict[str, Any]) -> str:
    import difflib

    def dump(v: dict[str, Any] | None) -> list[str]:
        if v is None:
            return []
        body = {k: v.get(k) for k in HASHED_FIELDS}
        return json.dumps(body, ensure_ascii=False, indent=1, sort_keys=True).splitlines()

    return "\n".join(difflib.unified_diff(dump(old), dump(new), "on disk", "new", lineterm="", n=2))


def _on_disk_vectors() -> dict[str, dict[str, Any]]:
    out = {}
    for p in VECTORS.glob("*/*.json"):
        for v in json.loads(p.read_text(encoding="utf-8"))["vectors"]:
            out[v["id"]] = v
    return out


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    check = "--check" in argv
    files = build()
    problems = 0
    vectors = [v for vecs in files.values() for v in vecs]
    changed = vm_guard(vectors, PROV)
    if changed:
        ids = _option_values(argv, "--reconfirm")
        commits = _option_values(argv, "--reconfirmed-at")
        commit = commits[0] if len(commits) == 1 else None
        err = None
        if check:
            err = "--check never re-confirms"
        elif not ids:
            err = "no --reconfirm <id> given"
        elif commit is None or not re.fullmatch(r"[0-9a-f]{40}", commit):
            err = "exactly one --reconfirmed-at <40-hex commit> is required"
        elif set(ids) - set(changed):
            err = f"--reconfirm of unchanged or unknown vector(s): {sorted(set(ids) - set(changed))}"
        elif set(changed) - set(ids):
            err = f"changed vector(s) not listed with --reconfirm: {sorted(set(changed) - set(ids))}"
        else:
            exists, why = commit_exists(commit)
            if exists is not True:
                err = f"commit {commit} {'does not exist in this repository' if exists is False else 'cannot be checked: ' + why}"
        disk = _on_disk_vectors()
        by_id = {v["id"]: v for v in vectors}
        for vid in changed:
            print("VM-VERIFIED VECTOR NOT RE-CONFIRMED", vid)
            print(_vector_diff(disk.get(vid), by_id[vid]))
        if err:
            print(f"refusing ({err}): a vm-verified vector is evidence from a real PAD. After re-auditing each "
                  "listed vector against its note (and its provenance.json `evidenceExpect`), rerun the export "
                  "with --reconfirm <id> (once per vector) --reconfirmed-at <40-hex commit of the audit>")
            return 1
        for vid in changed:
            PROV["vmVerified"][vid]["vectorSha256"] = vector_sha256(by_id[vid])
            PROV["vmVerified"][vid]["reconfirmedAt"] = commit
            PROV["vmVerified"][vid].pop("expectSha256", None)
        PROVENANCE_FILE.write_text(json.dumps(PROV, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"re-confirmed {len(changed)} vm-verified vector(s) at {commit}")
    for v in vectors:
        if v.get("provenance") == "vm-verified":
            c = PROV["vmVerified"].get(v["id"], {}).get("reconfirmedAt", "")
            if "reconfirmedAtNote" not in PROV and re.fullmatch(r"[0-9a-f]{40}", c) and commit_exists(c)[0] is False:
                print("RECONFIRMED-AT COMMIT MISSING", v["id"], c)
                problems += 1
    if UNVERIFIED:
        print(f"NOTE: findings evidence of {len(UNVERIFIED)} vm-verified vector(s) was NOT verified: "
              f"{PAD2PY_REPO} (commit {FINDINGS_COMMIT}) is not available")
    wanted = {rel: file_text(vecs) for rel, vecs in files.items()}
    on_disk = {p.relative_to(VECTORS).as_posix() for p in VECTORS.glob("*/*.json")}
    for rel in sorted(on_disk - set(wanted)):
        if check:
            print("STALE", rel)
            problems += 1
        else:
            (VECTORS / rel).unlink()
            print("removed stale", rel)
    for rel, text in sorted(wanted.items()):
        path = VECTORS / rel
        if check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                print("DIFF", rel)
                problems += 1
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    if not check:
        total = sum(len(v) for v in files.values())
        vm = sum(1 for vs in files.values() for v in vs if v["provenance"] == "vm-verified")
        print(f"wrote {total} vectors in {len(files)} files ({vm} vm-verified, {total - vm} guessed); "
              f"{len(GAPS)} known gaps not exported")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
