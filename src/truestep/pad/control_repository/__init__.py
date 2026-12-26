"""UI要素リポジトリJSON(`# [ControlRepository][PowerAutomateDesktop]`節)のパース。

PADのクリップボードコピーで、フロー(サブフロー)内のアクション群を一括選択してコピーすると、
クリップボードテキストの末尾に`# [ControlRepository][PowerAutomateDesktop]`という区切り行に
続けて、参照先のUI要素リポジトリ全体(`appmask`シンボルの中身)がJSONとしてまるごと含まれる
(知見44で実機確認済み)。`pad_dsl`側のDSLテキスト解析とは完全に独立したフォーマットであり、
このモジュールは`pad_dsl`パッケージの型に一切依存しない。
"""
from __future__ import annotations

import base64
from io import BytesIO
import json
import re
from struct import error as StructError
from typing import Any

from truestep.pad.clipboard_syntax import _CLIPBOARD_TOKEN_RE
from .types import (
    ControlRepositoryEntries,
    ControlRepositoryEntry,
    ControlRepositorySelectorElement,
    ImageRepositoryEntry,
)

# design/dsl_format_findings.md 知見44(実機検証済み)——フロー内のアクション群を一括選択して
# コピーすると、クリップボードテキストの末尾にこの区切り行から始まるUI要素リポジトリ全体の
# JSONが同梱される。`pad_dsl.parse_dsl()`はこの行以降を通常のDSLレコード列から除外し
# (除外しないとJSON各行がデタラメな`RawRecord`の山になってしまう)、こちらの
# `parse_control_repository()`で別途パースする。
_CONTROL_REPOSITORY_MARKER = "# [ControlRepository][PowerAutomateDesktop]"


_CLIPBOARD_BOUNDARIES = re.compile(
    rf"(?s:{_CLIPBOARD_TOKEN_RE.pattern})"
    rf"|(?P<marker>^[ \t]*{re.escape(_CONTROL_REPOSITORY_MARKER)}[ \t]*(?=\r?$))"
    r"|^[ \t]*#[^\r\n]*",
    re.MULTILINE,
)


def _split_control_repository(text: str) -> tuple[str, str | None]:
    """`# [ControlRepository][PowerAutomateDesktop]`セクションをDSL本体から切り離す。

    区切り行が無ければ`(text, None)`を返す(知見38-43の、1〜4アクションだけを
    個別にコピーしたケース)。
    """
    if _CONTROL_REPOSITORY_MARKER in text:
        for match in _CLIPBOARD_BOUNDARIES.finditer(text):
            if match.group("marker") is not None:
                return text[:match.start()], text[match.end():]
    return text, None


def _parse_repository_object(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, str):
        raise ValueError(f"{label}: JSON 文字列が必要です")

    def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError(f"{label}: JSON キー {key!r} が重複しています")
            result[key] = item
        return result

    try:
        data = json.loads(value, object_pairs_hook=unique_keys)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label}: JSON を読み込めません ({exc.msg}, {exc.lineno} 行)") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{label}: JSON オブジェクトが必要です")
    return data


def _repository_items(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    items = data.get(key)
    if items is None:
        return []
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError(f"{key}: JSON オブジェクトの配列が必要です")
    return items


def _index_repository_controls(
    node: dict[str, Any], parent_path: tuple[str, ...], entries: ControlRepositoryEntries,
) -> None:
    name = node.get("Name", "")
    if not isinstance(name, str):
        raise ValueError("ControlRepository.Name: 文字列が必要です")
    path = (*parent_path, name)
    entry = _build_control_repository_entry(node) if "Selectors" in node else None
    entries.add(path, entry)
    for child in _repository_items(node, "Controls"):
        _index_repository_controls(child, path, entries)


def _build_control_repository_entry(node: dict[str, Any]) -> ControlRepositoryEntry:
    protocol = node.get("AutomationProtocol")
    if protocol is not None and not isinstance(protocol, str):
        raise ValueError("ControlRepository.AutomationProtocol: 文字列が必要です")
    raw_selectors = _repository_items(node, "Selectors")
    declared_count = node.get("SelectorCount")
    if declared_count is not None and (
        type(declared_count) is not int or declared_count != len(raw_selectors)
    ):
        raise ValueError(
            f"ControlRepository.SelectorCount: {node.get('Name')!r} の宣言値 "
            f"{declared_count!r} が実際の候補数 {len(raw_selectors)} と一致しません"
        )
    selectors: list[list[ControlRepositorySelectorElement]] = []
    for selector in raw_selectors:
        if (
            any(selector.get(flag, False) is not False for flag in (
                "Ignore", "IsCustom", "IsImageBased", "IsPlaceholderSelector", "IsWindowsInstance",
            ))
            or selector.get("CustomSelector") not in (None, "")
            or selector.get("Properties") not in (None, [])
        ):
            # Keep the unsupported alternative in place so codegen cannot
            # widen the selector by dropping it or using its element chain.
            selectors.append([])
            continue
        path = []
        for element in _repository_items(selector, "Elements"):
            ignored = element.get("Ignore", False)
            if not isinstance(ignored, bool):
                raise ValueError("ControlRepository.Elements.Ignore: 真偽値が必要です")
            path.append(ControlRepositorySelectorElement(
                name=element.get("Name", ""),
                tag=element.get("Tag", ""),
                custom_value=element.get("CustomValue"),
                ignore=ignored,
                attributes=_repository_items(element, "Attributes"),
            ))
        selectors.append(path)
    return ControlRepositoryEntry(
        name=node.get("Name", ""),
        element_type_name=node.get("ElementTypeName", ""),
        selectors=selectors,
        automation_protocol=protocol,
    )


def parse_control_repository(text: str) -> dict[str, dict[str, ControlRepositoryEntry]]:
    """`# [ControlRepository][PowerAutomateDesktop]`セクション(知見44)をパースする。

    戻り値: `{シンボル名(例: "appmask"): {表示名(例: "Start Button"): ControlRepositoryEntry}}`。
    該当セクションが無い入力(単独アクションのコピー等)に対しては空の辞書を返す。
    """
    _, repo_text = _split_control_repository(text)
    if repo_text is None or not repo_text.strip():
        return {}

    data = _parse_repository_object(repo_text, "ControlRepository")
    result: dict[str, dict[str, ControlRepositoryEntry]] = {}
    for symbol in _repository_items(data, "ControlRepositorySymbols"):
        symbol_name = symbol.get("Name", "")
        if not isinstance(symbol_name, str):
            raise ValueError("ControlRepositorySymbols.Name: 文字列が必要です")
        if symbol_name in result:
            raise ValueError(f"ControlRepositorySymbols.Name: {symbol_name!r} が重複しています")
        # `Repository`自体が文字列化されたJSON(二重エンコード)であることに注意。
        inner = _parse_repository_object(symbol.get("Repository"), "ControlRepositorySymbols.Repository")
        entries = ControlRepositoryEntries()
        for screen in _repository_items(inner, "Screens"):
            _index_repository_controls(screen, (), entries)
        result[symbol_name] = entries
    return result


def parse_image_repository(text: str) -> dict[str, ImageRepositoryEntry]:
    """`# [ControlRepository][PowerAutomateDesktop]`セクション内の`ImageRepositorySymbol`
    (`imgrepo`シンボル、design/dsl_format_findings.md 知見58・206で実機確認済み)をパースする。

    `ControlRepositorySymbols`(`appmask`、複数シンボルをリストで持つ)とは異なり、
    `ImageRepositorySymbol`は単一オブジェクトとして直列化される——実機キャプチャで
    確認できた`"Name": "imgrepo"`という固定名もそのまま返り値のキーには使わず、
    呼び出し側が`Images`パラメータの`imgrepo['<表示名>']`参照を素直に解決できるよう
    `{表示名: ImageRepositoryEntry}`の辞書を直接返す(`ControlRepositorySymbols`側の
    シンボル名ごとのネストは`appmask`以外のシンボル名が実機で確認されていないため、
    ここでも同じく単純化している)。該当セクションが無い入力・`ImageRepositorySymbol`
    フィールド自体が無い入力に対しては空の辞書を返す。
    シンボル名が明示されている場合は `imgrepo` と一致する必要がある。
    """
    _, repo_text = _split_control_repository(text)
    if repo_text is None or not repo_text.strip():
        return {}

    data = _parse_repository_object(repo_text, "ControlRepository")
    symbol = data.get("ImageRepositorySymbol")
    if symbol is None:
        return {}
    if not isinstance(symbol, dict):
        raise ValueError("ImageRepositorySymbol: JSON オブジェクトが必要です")
    if symbol.get("Name", "imgrepo") != "imgrepo":
        raise ValueError("ImageRepositorySymbol.Name: 'imgrepo' が必要です")

    # `Repository`自体が文字列化されたJSON(二重エンコード)であることに注意
    # (`ControlRepositorySymbols`と同じ構造、知見44)。
    inner = _parse_repository_object(symbol.get("Repository"), "ImageRepositorySymbol.Repository")
    entries: dict[str, ImageRepositoryEntry] = {}
    for image in _repository_items(inner, "Images"):
        name = image.get("Name", "")
        if not isinstance(name, str):
            raise ValueError("Images.Name: 文字列が必要です")
        if name in entries:
            raise ValueError(f"Images.Name: {name!r} が重複しています")
        entry = ImageRepositoryEntry(
            id=image.get("Id", ""),
            name=name,
            screenshot_base64=image.get("Screenshot", ""),
            screenshot_path=image.get("ScreenshotPath", ""),
        )
        entries[entry.name] = entry
    return entries


def decode_screenshot_png(entry: ImageRepositoryEntry) -> bytes:
    """Decode and validate an embedded PNG while preserving its original bytes."""
    from PIL import Image

    try:
        if not isinstance(entry.screenshot_base64, str):
            raise ValueError("Screenshot: Base64 文字列が必要です")
        encoded = re.sub(r"[ \t\r\n]+", "", entry.screenshot_base64)
        data = base64.b64decode(encoded, validate=True)
        with Image.open(BytesIO(data), formats=["PNG"]) as image:
            image.verify()
        with Image.open(BytesIO(data), formats=["PNG"]) as image:
            image.load()
    except (OSError, ValueError, SyntaxError, StructError, Image.DecompressionBombError) as exc:
        raise ValueError(f"画像 {entry.name!r} を PNG として読み込めません: {exc}") from exc
    return data
