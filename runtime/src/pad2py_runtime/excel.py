"""Excel の部品(openpyxl)。"""

import os
from typing import Any

import openpyxl


class _WorkbookUnconverted(BaseException):  # 生成した TryCatch(except Exception)に捕まらずに止める
    pass


def _workbook_for_write(path: str, sheet: str):
    if os.path.exists(path):
        wb = openpyxl.load_workbook(path)
    elif "\\" in path and os.sep != "\\":
        raise _WorkbookUnconverted(
            f"Write Range/Write Cell: Windows path on this OS, not creating a workbook: {path!r}"
        )
    elif path.lower().endswith(".xlsx"):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        wb = openpyxl.Workbook()
        wb.remove(wb.worksheets[0])  # 新しいブックの唯一のシート(active)
    elif path.lower().endswith((".xlsm", ".xltx", ".xltm")):
        raise _WorkbookUnconverted(
            f"Write Range/Write Cell: creating a workbook other than .xlsx is not supported: {path!r}"
        )
    else:
        raise ValueError(f"Extension of {path!r} is not supported")  # UiPath は ArgumentException
    if sheet in wb.sheetnames:
        return wb, wb[sheet]
    if sheet.lower() in (name.lower() for name in wb.sheetnames):
        raise _WorkbookUnconverted(f"Write Range/Write Cell: sheet name differs only in case (not measured): {sheet!r}")
    return wb, wb.create_sheet(sheet)


def _write_rows(ws: Any, rows: "list[Any]", row: int, column: int, headers: bool) -> None:
    """Write Range: 辞書行を (row, column) のセルから書く。headers なら最初に列の名前の行を書く。"""
    if not rows:
        return
    if headers:
        for j, name in enumerate(list(rows[0].keys())):
            ws.cell(row=row, column=column + j, value=name)
        row += 1
    for i, values in enumerate(rows):
        for j, value in enumerate(values.values()):
            ws.cell(row=row + i, column=column + j, value=value)


# 公開の名前(生成コードは `from pad2py_runtime import excel` で `excel.<名前>` と使う)
WorkbookUnconverted = _WorkbookUnconverted
workbook_for_write = _workbook_for_write
write_rows = _write_rows
