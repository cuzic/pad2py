"""UI要素リポジトリJSON(`# [ControlRepository][PowerAutomateDesktop]`節)のパース。

PADのクリップボードコピーで、フロー(サブフロー)内のアクション群を一括選択してコピーすると、
クリップボードテキストの末尾に`# [ControlRepository][PowerAutomateDesktop]`という区切り行に
続けて、参照先のUI要素リポジトリ全体(`appmask`シンボルの中身)がJSONとしてまるごと含まれる
(知見44で実機確認済み)。`pad_dsl`側のDSLテキスト解析とは完全に独立したフォーマットであり、
このモジュールは`pad_dsl`パッケージの型に一切依存しない。
"""
from __future__ import annotations

import base64
import json
import re
from typing import Any

from ..pad_clipboard_syntax import _CLIPBOARD_TOKEN_RE
from .types import ControlRepositoryEntry, ControlRepositorySelectorElement, ImageRepositoryEntry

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


def _walk_repository_controls(node: dict[str, Any]) -> list[dict[str, Any]]:
    entries = [node] if "Selectors" in node else []
    for child in node.get("Controls") or []:
        entries.extend(_walk_repository_controls(child))
    return entries


def _build_control_repository_entry(node: dict[str, Any]) -> ControlRepositoryEntry:
    selectors: list[list[ControlRepositorySelectorElement]] = []
    for selector in node.get("Selectors") or []:
        path = [
            ControlRepositorySelectorElement(
                name=element.get("Name", ""),
                tag=element.get("Tag", ""),
                custom_value=element.get("CustomValue"),
                ignore=bool(element.get("Ignore", False)),
                attributes=element.get("Attributes") or [],
            )
            for element in selector.get("Elements") or []
        ]
        selectors.append(path)
    return ControlRepositoryEntry(
        name=node.get("Name", ""),
        element_type_name=node.get("ElementTypeName", ""),
        selectors=selectors,
    )


def parse_control_repository(text: str) -> dict[str, dict[str, ControlRepositoryEntry]]:
    """`# [ControlRepository][PowerAutomateDesktop]`セクション(知見44)をパースする。

    戻り値: `{シンボル名(例: "appmask"): {表示名(例: "Start Button"): ControlRepositoryEntry}}`。
    該当セクションが無い入力(単独アクションのコピー等)に対しては空の辞書を返す。
    """
    _, repo_text = _split_control_repository(text)
    if repo_text is None or not repo_text.strip():
        return {}

    data = json.loads(repo_text)
    result: dict[str, dict[str, ControlRepositoryEntry]] = {}
    for symbol in data.get("ControlRepositorySymbols") or []:
        symbol_name = symbol.get("Name", "")
        # `Repository`自体が文字列化されたJSON(二重エンコード)であることに注意。
        inner = json.loads(symbol["Repository"])
        entries: dict[str, ControlRepositoryEntry] = {}
        for screen in inner.get("Screens") or []:
            for node in _walk_repository_controls(screen):
                entry = _build_control_repository_entry(node)
                entries[entry.name] = entry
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
    """
    _, repo_text = _split_control_repository(text)
    if repo_text is None or not repo_text.strip():
        return {}

    data = json.loads(repo_text)
    symbol = data.get("ImageRepositorySymbol")
    if not symbol:
        return {}

    # `Repository`自体が文字列化されたJSON(二重エンコード)であることに注意
    # (`ControlRepositorySymbols`と同じ構造、知見44)。
    inner = json.loads(symbol["Repository"])
    entries: dict[str, ImageRepositoryEntry] = {}
    for image in inner.get("Images") or []:
        entry = ImageRepositoryEntry(
            id=image.get("Id", ""),
            name=image.get("Name", ""),
            screenshot_base64=image.get("Screenshot", ""),
            screenshot_path=image.get("ScreenshotPath", ""),
        )
        entries[entry.name] = entry
    return entries


def decode_screenshot_png(entry: ImageRepositoryEntry) -> bytes:
    """`ImageRepositoryEntry.screenshot_base64`をデコードしたPNGバイナリを返す。"""
    return base64.b64decode(entry.screenshot_base64)

