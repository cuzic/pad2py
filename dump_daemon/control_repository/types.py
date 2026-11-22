"""UI要素リポジトリJSON(`# [ControlRepository][PowerAutomateDesktop]`節)の値の型。

PADクリップボードDSLのテキスト構文(`pad_dsl`)とは完全に独立したJSONフォーマットの
データ構造(知見44で実機確認済み)。`pad_dsl`側はこのJSON節をテキストから切り離すだけで
中身は一切パースしない(両coreの結合点は`_CONTROL_REPOSITORY_MARKER`という区切り文字列
定数のみ)。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import Any

@dataclass(frozen=True)
class ControlRepositorySelectorElement:
    """UI要素セレクタの1階層分の指定(`Elements`配列の1要素、知見44で実機確認済み)。

    `attributes`の内部シェイプ(キー名等)は実機で未確認(今回の実例は常に空配列)のため、
    でっち上げた型でラップせず生のJSON値(`list[dict[str, Any]]`)のまま保持する。
    """

    name: str
    tag: str
    custom_value: str | None
    ignore: bool
    attributes: list[dict[str, Any]]


@dataclass(frozen=True)
class ImageRepositoryEntry:
    """画像リポジトリ(`imgrepo`シンボル)の1エントリ(表示名1つ分)。

    `UIAutomation.IfImage.ExistsOnScreen`等が参照する、実際にスクリーンキャプチャで
    切り出したPNGバイナリそのもの(design/dsl_format_findings.md 知見58・206で実機確認済み)。
    `screenshot_base64`は`# [ControlRepository]`JSON内の`"Screenshot"`フィールドの値を
    そのまま保持する(Base64エンコード済みPNG)——デコードはこの型を使う側の責務とする
    (`decode_screenshot_png()`参照)。
    """

    id: str
    name: str
    screenshot_base64: str
    screenshot_path: str

    @property
    def filename(self) -> str:
        """Return a single filename usable on both Windows and Linux."""
        name = self.name
        filename = f"{name}.png"
        if (
            not name.strip()
            or any(char in '<>:"/\\|?*' or ord(char) < 32 for char in name)
            or PureWindowsPath(filename).is_reserved()
        ):
            raise ValueError(f"画像名をファイル名に変換できません: {name!r}")
        return filename


@dataclass(frozen=True)
class ControlRepositoryEntry:
    """UI要素リポジトリの1エントリ(表示名1つ分)。

    `selectors`は「セレクタの候補」のリストで、各候補はルートから対象要素までの
    `ControlRepositorySelectorElement`のパス(知見44の実例では1階層のみ)。
    """

    name: str
    element_type_name: str
    selectors: list[list[ControlRepositorySelectorElement]]
    automation_protocol: str | None = None



class ControlRepositoryEntries(dict[str, ControlRepositoryEntry]):
    """Flat entries for existing callers, with exact paths for DSL references."""

    def __init__(self) -> None:
        super().__init__()
        self.by_path: dict[tuple[str, ...], ControlRepositoryEntry | None] = {}

    def add(self, path: tuple[str, ...], entry: ControlRepositoryEntry | None) -> None:
        if entry is not None:
            self[entry.name] = entry
        self.by_path[path] = None if path in self.by_path else entry
