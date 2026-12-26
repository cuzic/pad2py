"""プロジェクト内の `.objects/`(UiPath Object Repository)に保存された
要素記述子を読む(知見295)。"""

from __future__ import annotations

import json
import re
from pathlib import Path

from lxml import etree

UIX_NS = "http://schemas.uipath.com/workflow/activities/uix"
_UTF16_DECLARATION = re.compile(
    br'^(<\?xml\b[^?]*?\bencoding\s*=\s*["\'])utf-16(["\'])', re.IGNORECASE
)


def _metadata(path: Path) -> dict:
    if path.is_symlink():
        return {}
    try:
        parsed = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


class ObjectRepository:
    """XAML の `Reference`(ルートの Library Id と要素 Id の組)を、
    `.metadata`(JSON)の Id で照合する(知見295)。

    `.objects/` 配下の短いディレクトリ名は識別子ではないので使わない。
    索引に入れるのはプロジェクト内のリポジトリだけで、外部パッケージ
    (`.nupkg`)由来の参照や、Id が重複する曖昧な参照は未解決として扱う。
    """

    def __init__(self, project_dir: Path):
        directory = project_dir / ".objects"
        self._elements: dict[str, Path | None] = {}
        if directory.is_symlink():
            return
        root = _metadata(directory / ".metadata")
        library_id = root.get("Id")
        if root.get("Type") != "Library" or not isinstance(library_id, str) or not library_id:
            return
        for path in directory.rglob(".metadata"):
            metadata = _metadata(path)
            element_id = metadata.get("Id")
            if metadata.get("Type") == "Element" and isinstance(element_id, str) and element_id:
                reference = f"{library_id}/{element_id}"
                self._elements[reference] = None if reference in self._elements else path.parent

    def target(self, reference: str) -> dict[str, str] | None:
        directory = self._elements.get(reference)
        if directory is None:
            return None
        data_dir = directory / ".data"
        if data_dir.is_symlink():
            return None
        paths = []
        for name in ("ObjectRepositoryTargetData", "TargetAnchorable"):
            container = data_dir / name
            content = container / ".content"
            if container.is_symlink() or content.is_symlink():
                return None
            if content.is_file():
                paths.append(content)
        if len(paths) != 1:
            return None
        try:
            data = paths[0].read_bytes()
            # Studio はこの `.content` に、UTF-16 と宣言した UTF-8 のバイト列を
            # 書き出す。本当の UTF-16(BOM 付きや NUL を挟んだ宣言)は lxml に任せる。
            data = _UTF16_DECLARATION.sub(br"\g<1>utf-8\2", data, count=1)
            root = etree.fromstring(
                data, parser=etree.XMLParser(resolve_entities=False, no_network=True)
            )
        except (OSError, etree.XMLSyntaxError, ValueError):
            return None
        if root.get("Reference") not in (None, reference):
            return None
        target_tag = f"{{{UIX_NS}}}TargetAnchorable"
        if root.tag == target_tag:
            target = root
        elif root.tag == f"{{{UIX_NS}}}ObjectRepositoryTargetData":
            targets = root.findall(f"{{{UIX_NS}}}ObjectRepositoryTargetData.Data/{target_tag}")
            if len(targets) != 1:
                return None
            target = targets[0]
        else:
            return None
        if target.get("Reference") not in (None, reference):
            return None
        return {
            key: value for key, value in target.attrib.items()
            if key in {"ScopeSelectorArgument", "FullSelectorArgument", "FuzzySelectorArgument", "SearchSteps"}
        }
