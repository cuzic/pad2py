"""UiPathのClassic Selector文字列(`<wnd .../><ctrl .../>`形式)を解析し、
pywinautoの検索条件へマッピングする。

design/uipath_xaml_findings.md 知見37(公式ドキュメント調査、VM不使用)の
範囲から出発し、知見38(2026-11-05、pad2py-pad-host VMの実機Notepadで
実際に検証済み)で以下を確定した:

1. **Classic Selector(`WND`/`CTRL`タグ)のみ対応**。Dynamic Selector
   (`{{Value}}`)・Anchor Base・Computer Vision・Modern活動の
   `Fuzzy selector`(知見37)は対象外。Modern の `Strict selector`
   (`FullSelectorArgument`)は、`ScopeSelectorArgument` との連結により
   Classic の1本のセレクタと同じ形になるため、段階A
   (design/adr-uipath-modern-ui.md、知見286)で対応済み——連結自体は
   `uipath_dsl` の責務で、本モジュールは連結後の文字列を受けるだけ。
2. **`cls`→`class_name`・`name`→`title`は実機のUIAツリーと一致することを
   確認済み**(知見38)——実際のNotepadの`Edit`コントロールに対し、
   `class_name='Edit'`は一意にマッチし、その要素の実`name`属性値も
   セレクタの`name='Text Editor'`と完全一致した。
3. **`role`→`control_type`は意図的に未対応のまま**(知見38で確定——
   当初`role`の値をそのまま`control_type`へ渡していたが、実機で
   `role='editable text'`を渡すと`control_type`がpywinautoの有効な
   UIA `ControlType`列挙値と一致せず**`KeyError`で即クラッシュ**すると
   判明した。実UIAの`control_type`は`'Edit'`で、UiPathの`role`値
   `'editable text'`とは文字列として一致しない——知見37が警告していた
   「語彙が一致する保証は無い」を実際に裏付け、かつ単なる不一致ではなく
   ハードクラッシュという最悪の形で確認されたため、`role`は安全側に倒して
   意図的に未対応(unmapped)のままにする)。
4. マッピング対応表に無い属性(`app`/`aaname`/`role`等)は**無言で捨てず**、
   コメントとして残す(他の全モジュールと同じ「データを失わない」方針)。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from lxml import etree

# design/uipath_xaml_findings.md 知見37・38で把握した属性語彙のうち、
# 実機検証(知見38)でも安全と確認できたものだけをマッピングする。
# `role`は意図的にマッピングしない(知見38: control_typeへそのまま渡すと
# 実機でKeyErrorになると確認済み)。それ以外(app/aaname/ctrlname/ctrlid/
# aastate等)も未対応のまま残す。
_WND_ATTR_MAP = {
    "cls": "class_name",
    "title": "title",
}
_CTRL_ATTR_MAP = {
    "automationid": "auto_id",
    "name": "title",
}


@dataclass(frozen=True)
class SelectorNode:
    """セレクタXML中の1ノード(`<wnd .../>`または`<ctrl .../>`)。"""

    tag: str
    attrs: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class MappedNode:
    """1つの`SelectorNode`をpywinauto検索条件へ変換した結果。"""

    kwargs: dict[str, str]
    unmapped: dict[str, str]
    source_tag: str


_OMIT_NS = "urn:uipath-selector-omit"
_MATCHING_NS = "urn:uipath-selector-matching"


def parse_selector(selector_text: str, *, matching: bool = False) -> list[SelectorNode]:
    """セレクタ文字列(`<wnd .../><ctrl .../>`の連鎖)をノード列に分解する。

    この形式は複数のルート要素を持つため単体では妥当なXMLではなく、
    一時的なラッパー要素で包んでからパースする。
    """
    # `omit:name='...'`はUiPathが記録だけして照合には使わない属性。接頭辞が
    # 未宣言だとXMLとして読めないため宣言してから捨てる。
    # matching=True は `matching:name='regex'` などの照合修飾を `matching:name` の属性として残す。
    declared = f' xmlns:matching="{_MATCHING_NS}"' if matching else ""
    wrapped = f'<_root xmlns:omit="{_OMIT_NS}"{declared}>{selector_text}</_root>'
    root = etree.fromstring(wrapped.encode("utf-8"))
    nodes = []
    for child in root:
        if not isinstance(child.tag, str):
            continue
        attrs = {
            k.replace(f"{{{_MATCHING_NS}}}", "matching:"): v
            for k, v in child.attrib.items() if not k.startswith(f"{{{_OMIT_NS}}}")
        }
        nodes.append(SelectorNode(tag=child.tag, attrs=attrs))
    return nodes


def _map_node(node: SelectorNode) -> MappedNode:
    table = _WND_ATTR_MAP if node.tag == "wnd" else _CTRL_ATTR_MAP
    kwargs: dict[str, str] = {}
    unmapped: dict[str, str] = {}
    for key, value in node.attrs.items():
        mapped_key = table.get(key)
        if mapped_key is not None:
            kwargs[mapped_key] = value
        else:
            unmapped[key] = value
    return MappedNode(
        kwargs=kwargs,
        unmapped=unmapped,
        source_tag=node.tag,
    )


def map_selector_nodes(nodes: list[SelectorNode]) -> list[MappedNode]:
    """ノード列をマッピング結果列へ変換する(ノード単位、呼び出し順を保つ)。"""
    return [_map_node(n) for n in nodes]


@dataclass(frozen=True)
class RenderedSelector:
    """`render_pywinauto_chain()`の結果。`expr`は常に非空(マッピング可能な
    属性が1つも無いノードは単に`.child_window()`/`.window()`の呼び出し自体を
    省略するので、最悪の場合でも`Desktop(backend="uia")`までは返す)。
    `warnings`は人間が読むための注意書き(生成コードへコメントとして埋め込む
    想定)。
    """

    expr: str
    warnings: list[str] = field(default_factory=list)


def render_pywinauto_chain(mapped_nodes: list[MappedNode]) -> RenderedSelector:
    """マッピング済みノード列から、pywinautoの検索呼び出し連鎖を組み立てる。

    最初のノードを`Desktop(backend="uia").window(**kwargs)`、以降の
    ノードを`.child_window(**kwargs)`として連結する。マッピング可能な
    属性が1つも無いノードは、その階層を検索条件として表現できない
    (でっち上げるよりは何も指定しない方が安全)ため呼び出し自体を省略し、
    その旨を警告として記録する。
    """
    expr = 'Desktop(backend="uia")'
    warnings: list[str] = []
    for i, mn in enumerate(mapped_nodes):
        if mn.unmapped:
            unmapped_str = ", ".join(f"{k}={v!r}" for k, v in mn.unmapped.items())
            warnings.append(
                f"node {i} ({mn.source_tag}): unmapped selector attributes ignored: "
                f"{unmapped_str}"
            )
        if not mn.kwargs:
            warnings.append(
                f"node {i} ({mn.source_tag}): no mappable attributes — this hierarchy "
                "level could not be represented in the search chain"
            )
            continue
        call = "window" if i == 0 else "child_window"
        kwargs_str = ", ".join(f"{k}={v!r}" for k, v in mn.kwargs.items())
        expr += f".{call}({kwargs_str})"
    return RenderedSelector(expr=expr, warnings=warnings)


def selector_text_to_pywinauto(selector_text: str) -> RenderedSelector:
    """セレクタ文字列から直接`RenderedSelector`を組み立てる便利関数
    (`parse_selector()`→`map_selector_nodes()`→`render_pywinauto_chain()`を
    1回で呼ぶ)。"""
    nodes = parse_selector(selector_text)
    mapped = map_selector_nodes(nodes)
    return render_pywinauto_chain(mapped)


_WEB_APPS = {"chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox"}
# 知見310 で値と照合を測った webctrl 属性。値はエンジンで計算し、完全一致で比べる。
_WEB_ENGINE_ATTRIBUTES = {
    "aria-role": ("attr", "role"),  # HTML の role 属性(暗黙の役割は使わない)
    "tabindex": ("attr", "tabindex"),
    "placeholder": ("attr", "placeholder"),
    "data-testid": ("attr", "data-testid"),
    "isleaf": ("isleaf", "isleaf"),  # 子要素が無ければ 1
    "parentclass": ("parentclass", "parentclass"),  # class 属性を持つ最も近い祖先の class
    "innertext": ("text", "innertext"),  # textContent
    "visibleinnertext": ("visibletext", "visibleinnertext"),  # innerText
}


def is_web_selector(text: str | None) -> bool:
    """ADR W1: 解決後のセレクタの先頭タグで Web を識別する。

    `<webctrl` で始まる部分セレクタも Web とする。Classic の Attach Browser・
    Open Browser などのコンテナの中では、トップレベル(`<html>`)をコンテナが持ち、
    活動は部分セレクタだけを持つ(UiPath「Full versus Partial selectors」)。"""
    return bool(text and re.match(r"\s*<(?:html|webctrl)(?=[\s/>])", text))


def is_full_web_selector(text: str | None) -> bool:
    """トップレベル(`<html>`)から始まる完全な Web セレクタか。部分セレクタは含まない。"""
    return bool(text and re.match(r"\s*<html(?=[\s/>])", text))


def is_window_selector(text: str | None) -> bool:
    """ADR W1: デスクトップのウィンドウセレクタか判別する。"""
    return bool(text and re.match(r"\s*<wnd(?=[\s/>])", text))


def _normalize_url_pattern(value: str) -> str:
    """ワイルドカードを含む url を、照合相手の page.url と同じ規則で正規化する。

    生成コードの `_web_url` は page.url の HTTP(S) のスキームとホストを小文字にし、
    空のパスに / を補う。パターン側もそろえないと、`https://Example.com/*` や
    `https://example.com?x=1` が一致しなくなる（コードレビューの指摘、
    2026-12-01）。ホスト部分にワイルドカードがある場合は、どこまでがホストか
    決められないので変えない。
    """
    match = re.fullmatch(r"(https?)://([^/?#*\s]+)(.*)", value, flags=re.IGNORECASE | re.DOTALL)
    if not match:
        return value
    scheme, authority, suffix = match.groups()
    if suffix and suffix[0] not in "/?#*":
        return value
    credentials, separator, host = authority.rpartition("@")
    if not suffix.startswith(("/", "*")):
        suffix = "/" + suffix
    return f"{scheme.lower()}://{credentials}{separator}{host.lower()}{suffix}"


def _page_condition(value: str | None, *, url: bool = False) -> str:
    """知見299: ワイルドカードは大文字小文字を区別する全体照合。"""
    if value is None or not any(char in value for char in "*?"):
        return repr(value)
    if url:
        value = _normalize_url_pattern(value)
    pattern = "".join({"*": ".*", "?": "."}.get(char, re.escape(char)) for char in value)
    return f"_web_re.compile({pattern!r}, _web_re.DOTALL)"


def _dynamic_page_pattern(value: str, bindings: dict[str, str]) -> str:
    """title の静的な部分の * ? はワイルドカード、差し込んだ値は文字どおりに照合する。

    値の * ? は _web_selector_value が実行時に拒否する(UiPath ではワイルドカードになる。知見322)。
    """
    pattern = "|".join(map(re.escape, bindings))
    chunks: list[str] = []
    start = 0
    for match in [*re.finditer(pattern, value), None]:
        end = match.start() if match else len(value)
        literal = "".join({"*": ".*", "?": "."}.get(char, re.escape(char)) for char in value[start:end])
        if literal:
            chunks.append(repr(literal))
        if match:
            chunks.append(f"_web_re.escape(_web_title_value({bindings[match[0]]}))")
            start = match.end()
    return f"_web_re.compile({' + '.join(chunks)}, _web_re.DOTALL)"


def _css_web_attribute(key: str, value: str) -> str | None:
    """知見299: CSS で等価に表現できる端の * のみを写す。"""
    operator = "="
    if "*" in value or "?" in value:
        if value == "*":
            return f"[{key}]"
        leading, trailing = value.startswith("*"), value.endswith("*")
        value = value.removeprefix("*").removesuffix("*")
        if not (leading or trailing) or not value or "*" in value or "?" in value:
            return None
        operator = "*=" if leading and trailing else "$=" if leading else "^="
    escaped = "".join(
        f"\\{ord(char):x} " if char in '\\"' or ord(char) < 32 else char
        for char in value
    )
    return f'[{key}{operator}"{escaped}"]'


def _web_value_source(value: str, bindings: dict[str, str], *, css: bool = False) -> str:
    if not bindings:
        return repr(value)
    pattern = "|".join(map(re.escape, bindings))
    chunks: list[str] = []
    start = 0
    for match in re.finditer(pattern, value):
        if match.start() > start:
            chunks.append(repr(value[start:match.start()]))
        expression = bindings[match[0]]
        chunks.append(f"_web_css_string({expression})" if css else expression)
        start = match.end()
    if start < len(value) or not chunks:
        chunks.append(repr(value[start:]))
    return " + ".join(chunks)


def selector_text_to_playwright(
    selector_text: str, *, page_only: bool = False, browser_type: str | None = None,
    deadline: str | None = None, require_text_tag: bool = False,
    probe: bool = False, visible: bool = False,
    bindings: dict[str, str] | None = None,
) -> RenderedSelector:
    """知見297: 確認済みの完全一致だけを CSS とページ条件へ写す。

    expr が空なら対象の絞り込みを安全に生成できない。`idx` は知見304(実機)の
    とおり、同じノードの全属性に一致した要素を文書順に 1 から数える(非表示・入れ子も含む)。
    """
    warnings: list[str] = []
    bindings = bindings or {}

    def unsupported(reason: str) -> RenderedSelector:
        return RenderedSelector("", [*warnings, reason])

    # XML の解析は属性値の改行・タブを空白に変えるが、UiPath は変えずに照合する(知見305)。
    if any(
        re.search(r"[\t\n\r]|&#(?:x0*[9adAD]|0*(?:9|10|13));", match[2])
        for match in re.finditer(r"""=\s*(['"])(.*?)\1""", selector_text, re.S)
    ):
        return unsupported("Web selector value with a newline or tab")
    try:
        nodes = parse_selector(selector_text, matching=True)
    except etree.XMLSyntaxError:
        return unsupported("invalid Web selector XML")
    if nodes and nodes[0].tag == "webctrl":
        # 部分セレクタ: 空の `<html>` を補い、囲むブラウザーのスコープのページを対象にする
        # (title も url も無いので下で use_scope=True になる)。祖先のセレクタは連結しない(知見294)。
        nodes = [SelectorNode(tag="html", attrs={}), *nodes]
    if not nodes or nodes[0].tag != "html":
        return unsupported("Web selector must begin with html")
    if page_only != (len(nodes) == 1):
        return unsupported("expected a page selector" if page_only else "no webctrl target")
    for index, node in enumerate(nodes):
        for key, value in node.attrs.items():
            if any(marker in value for marker in bindings):
                allowed_dynamic = {"title", "url"} if index == 0 else {
                    "id", "name", "aria-label", "parentid", "aaname", "tableRow", "tableCol"}
                # 知見324: 差し込んだ title の後ろの * も静的な title と同じワイルドカード。
                if key not in allowed_dynamic or (key != "title" and any(char in value for char in "*?")):
                    return unsupported(f"dynamic Web selector attribute {key!r} is unsupported")
                if key in {"tableRow", "tableCol"} and value not in bindings:
                    return unsupported(f"dynamic Web selector attribute {key!r} is unsupported")
    page = nodes[0].attrs
    app = page.get("app")
    inferred = _WEB_APPS.get(app.casefold()) if app else None
    if browser_type and inferred and browser_type != inferred:
        return unsupported("BrowserType disagrees with html app")
    if app and not inferred:
        warnings.append(f"unknown html app {app!r}")
    args = []
    for key in ("title", "url"):
        value = page.get(key)
        if value is not None and any(marker in value for marker in bindings):
            if any(char in value for char in "*?"):
                args.append(_dynamic_page_pattern(value, bindings))
            else:
                args.append(_web_value_source(value, bindings))
        else:
            args.append(_page_condition(value, url=key == "url"))
    args.append(repr(browser_type))
    if inferred and not browser_type:
        args.append(f"expected_browser_type={inferred!r}")
    if not page_only and page.get("title") is None and page.get("url") is None:
        args.append("use_scope=True")
    if deadline is not None:
        args.append(f"deadline={deadline}")
    if probe:
        args.append("probe=True")
    expr = f"_web_select({', '.join(args)})"
    ancestor_ignored = in_frame = False
    for index, node in enumerate(nodes):
        for key, value in node.attrs.items():
            if node.tag == "html" and key == "app":
                continue
            if ":" in key:
                # 知見326: 測ったのは innertext の regex だけ(値全体を `^` と `$` で挟んで照合)。
                if index == 0 or key != "matching:innertext" or value != "regex" or "innertext" not in node.attrs:
                    return unsupported("unsupported Web wildcard or matching modifier")
                # .NET と JavaScript で意味が変わりうる書き方(エスケープ、`(?`、文字クラスの減算、
                # `]` で始まる文字クラス、POSIX 風の `[:`)は拒否する。
                if any(syntax in node.attrs["innertext"] for syntax in ("\\", "(?", "-[", "[]", "[^]", "[:")):
                    return unsupported("unconfirmed Web regex syntax")
                continue
            if "{{" in value:
                return unsupported("wildcard or dynamic Web selector")
            if ("*" in value or "?" in value) and not (key == "innertext" and "matching:innertext" in node.attrs):
                # 知見326: parentid・innertext・visibleinnertext の `*` `?` も値全体のワイルドカード。
                supported = {"title", "url"} if index == 0 else {
                    "id", "name", "aria-label", "class", "aaname", "parentid", "innertext", "visibleinnertext"}
                if key not in supported or "\\" in value:
                    return unsupported("unsupported Web wildcard or matching modifier")
                if key == "aaname" and value != value.strip():
                    # 前後の空白を UiPath が詰めて照合するかは測っていない(詰めると一致が広がる)。
                    return unsupported("Web aaname wildcard with surrounding spaces is unconfirmed")
                if key in {"parentid", "innertext", "visibleinnertext"} and not value.strip("*"):
                    # 値の無い親・空のテキストに `*` だけの値が一致するかは測っていない。
                    return unsupported(f"Web {key} with only * is unconfirmed")
        idx = node.attrs.get("idx")
        if idx is not None:
            if index == 0 or not re.fullmatch(r"[1-9][0-9]*", idx):
                return unsupported("unsupported Web selector idx value")
            if index > 1 and ancestor_ignored:
                # 無視した属性で親の一致が広がると、数える子孫が UiPath と変わる。
                return unsupported("Web selector idx below a node with ignored attributes")
            if in_frame:
                # iframe の中の文書で数える idx は測っていない。
                return unsupported("Web selector idx inside an iframe is unconfirmed")
        if index == 0:
            if "htmlwindowname" in node.attrs:
                # 知見310: Edge では使えず、html ノードの既定は iexplore.exe になった。
                return unsupported("htmlwindowname is an Internet Explorer selector attribute")
            allowed = {"title", "url", "app"}
        else:
            if node.tag != "webctrl":
                return unsupported(f"Web selector node {node.tag!r} is unsupported")
            tag = node.attrs.get("tag", "").lower()
            if tag == "frame":
                return unsupported("legacy frame Web selector")
            if "tag" in node.attrs and not re.fullmatch(r"[a-z][a-z0-9-]*", tag):
                return unsupported("invalid Web element tag")
            if require_text_tag and index == len(nodes) - 1 and tag in {"textarea", "select"}:
                # 知見334: タグ未指定と INPUT は実行時に要素を見て決める(_web_get_text)。
                return unsupported("Get Text of a TEXTAREA or SELECT is unconfirmed")
            unconfirmed = sorted(node.attrs.keys() & {"href"})
            if unconfirmed:
                return unsupported(f"unconfirmed Web attribute semantics: {', '.join(unconfirmed)}")
            # class は属性値全体の完全一致(大文字小文字を区別、トークン単位ではない。知見304)。
            # aaname は知見305 で測った要素の種類だけエンジンで計算し、それ以外は実行時に例外にする。
            allowed = {"tag", "id", "name", "class", "css-selector", "aria-label", "parentid", "type", "idx", "aaname",
                       "tableRow", "tableCol", "matching:innertext", *_WEB_ENGINE_ATTRIBUTES}
            conditions: list[tuple[str, str, str]] = []
            css = tag
            if "css-selector" in node.attrs:
                if index != 1:
                    return unsupported("absolute Web css-selector after the first webctrl")
                # 知見297・327: ページ全体の CSS の一致を文書順に並べ、tag などで絞る。測った構文
                # (タグ名・class・id の複合と、子孫・子の結合子)だけを通す。class・id は大文字小文字を区別する。
                path = node.attrs["css-selector"].strip()
                compounds = re.split(r"\s*>\s*|\s+", path)
                if not all(re.fullmatch(r"(?:[a-zA-Z][a-zA-Z0-9-]*)?(?:[.#][a-zA-Z_][a-zA-Z0-9_-]*)*", part)
                           and part for part in compounds):
                    return unsupported("unconfirmed Web css-selector syntax")
                frames = [bool(re.match(r"(?i)i?frame(?![a-z0-9-])", part)) for part in compounds]
                # css-selector で選んだ iframe の中へ後続のノードで進む形は測っていない(知見298 は css-selector の無い IFRAME)。
                if any(frames[:-1]) or (index < len(nodes) - 1 and (frames[-1] or tag == "iframe")):
                    return unsupported("iframe Web selector")
                # shortcut: idx の無いときは Playwright の CSS で、open shadow root の中にも一致する。
                # UiPath が shadow root を貫くかは測っていない(body からのパスも同じ)。測ったら揃える。
                css = path + (f":is({tag})" if tag else "")
            for key, value in node.attrs.items():
                if key == "aaname":
                    conditions.append(("aaname", key, value))
                elif key in _WEB_ENGINE_ATTRIBUTES:
                    kind, name = _WEB_ENGINE_ATTRIBUTES[key]
                    if key == "isleaf" and value not in {"0", "1"}:
                        return unsupported("unconfirmed Web isleaf value")
                    if not value and key != "isleaf":
                        return unsupported(f"empty Web {key} value is unconfirmed")
                    if key == "innertext" and "matching:innertext" in node.attrs:
                        conditions.append(("regex", name, value))
                    elif kind == "attr":
                        # 属性の完全一致は CSS で書ける(エンジンを通すと shadow root で失敗する)。
                        css += _css_web_attribute(name, value)
                    else:
                        conditions.append((kind, name, value))
                elif key in {"tableRow", "tableCol"}:
                    # 知見307: 囲むセルの行・列の位置。数字だけを測った。
                    # 差し込んだ値は文字列のまま照合する(0・-1・02 は一致しない。知見324)。
                    if value not in bindings and not re.fullmatch(r"[1-9][0-9]*", value):
                        return unsupported(f"unconfirmed Web {key} value")
                    conditions.append(("table", key, value))
                elif key == "class" and value == "*":
                    continue  # 属性が無い要素にも一致する(知見305)
                elif key == "class" and (not value or _css_web_attribute(key, value) is None):
                    # 空は属性が無い要素にも一致し、`?`・途中の `*` は CSS で表せない(知見305)。
                    conditions.append(("attr", key, value))
                elif key in {"id", "name", "class", "aria-label"}:
                    condition = _css_web_attribute(key, value)
                    if condition is None and value.strip("*"):
                        # `?`・途中の `*` は CSS で表せない。空でない文字を含むので属性の無い要素には一致しない(知見305)。
                        conditions.append(("attr", key, value))
                    elif condition is None:
                        return unsupported("unsupported Web wildcard inside DOM attribute")
                    else:
                        css += condition
            parent_id = node.attrs.get("parentid")
            type_value = node.attrs.get("type")
            if type_value is not None and any(char in type_value for char in "*?"):
                return unsupported("unsupported Web wildcard or matching modifier")
            if idx is not None and node.attrs.keys() - allowed:
                # 無視した属性があると数える母集団が UiPath と変わる。
                return unsupported("Web selector idx with ignored attributes")
            if idx is not None and any(
                value == "*" for key, value in node.attrs.items() if key not in {"class", "aaname"}
            ):
                # id・name などの `*` が属性の無い要素に一致するかは測っていない(class は知見305)。
                return unsupported("Web selector idx with a bare * is unconfirmed")
            nth = f".nth({int(idx) - 1})" if idx is not None else ""
            if not css and parent_id is None and type_value is None and not conditions:
                return unsupported(f"Web selector node {index} has no mappable attributes")
            method = "frame_locator" if tag == "iframe" and index < len(nodes) - 1 else "locator"
            needs_visibility = visible and index == len(nodes) - 1
            if parent_id is not None or type_value is not None or idx is not None or conditions:
                # parentid・type はカスタムエンジンで照合する。idx もここを通し、ネイティブの
                # 文書順で数える(Playwright の CSS は open shadow root の一致を後ろに回すため、
                # エンジンは shadow root があれば例外にする)。
                css_source = _web_value_source(css or "*", bindings, css=True)
                id_source = _web_value_source(parent_id, bindings) if parent_id is not None else "None"
                type_arg = f", {type_value!r}" if type_value is not None or conditions else ""
                if conditions:
                    # 条件は AND。aaname は測っていない要素で例外にするので、ほかの条件で絞ってから計算する。
                    conditions.sort(key=lambda condition: condition[0] == "aaname")
                    # 動的な aaname は実行時の値を差し込む(値の * ? は _web_selector_value が拒否する)。
                    sources = (
                        f"[{kind!r}, {name!r}, "
                        + (f"_web_table_position({bindings[value]})" if kind == "table" and value in bindings
                           else _web_value_source(value, bindings))
                        + "]"
                        for kind, name, value in conditions
                    )
                    type_arg += f", [{', '.join(sources)}]"
                expr += f".{method}(_web_parent_selector({css_source}, {id_source}{type_arg})){nth}"
                if needs_visibility:
                    expr += ".filter(visible=True)"
            else:
                if needs_visibility and not nth:
                    css += ":visible"
                expr += f".{method}({_web_value_source('css=' + css, bindings, css=True)}){nth}"
                if needs_visibility and nth:
                    # 数えるのは非表示も含む全一致。選んだ要素が非表示なら操作の待機で失敗させる。
                    expr += ".filter(visible=True)"
            if (index < len(nodes) - 1 and idx is None and method == "locator"
                    and not ancestor_ignored and not node.attrs.keys() - allowed):
                # 知見328: 途中のノードが複数に一致すると、UiPath は最初の要素の子孫だけを探す。
                # 無視した属性があると最初の要素が変わりうるので、付けずに strict mode で失敗させる。
                expr += ".first"
            in_frame = in_frame or method == "frame_locator"
        ignored = sorted(node.attrs.keys() - allowed)
        ancestor_ignored = ancestor_ignored or bool(ignored)
        if ignored:
            if probe:
                # 存在確認（Element Exists / Check App State）は「1 つ以上あるか」で
                # 判定し、strict mode の歯止めが無い。属性を無視して一致を広げると、
                # 別の要素を見つけて誤って True になるので、TODO にする
                # （コードレビューの指摘、2026-12-01）。
                return unsupported(
                    f"Web selector node {index}: existence check cannot ignore "
                    f"attributes {', '.join(ignored)}"
                )
            warnings.append(f"Web selector node {index}: ignored attributes {', '.join(ignored)}")
    return RenderedSelector(expr, warnings)
