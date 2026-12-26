"""Web 操作の部品(Playwright)。"""

import atexit as _web_atexit
import json as _web_json
import os as _web_os
import re as _web_re
import time as _web_time
import warnings as _web_warnings
from collections.abc import Callable as _web_Callable
from contextlib import contextmanager as _web_contextmanager
from pathlib import Path as _web_path
from typing import TYPE_CHECKING as _web_TYPE_CHECKING
from typing import Any as _web_Any
from typing import Literal as _web_Literal
from typing import overload as _web_overload

if _web_TYPE_CHECKING:
    from playwright.sync_api import Locator as _web_Locator
    from playwright.sync_api import Page as _web_Page

# 要素を探す関数(生成コードの `lambda _deadline: ...`)。引数は期限(time.monotonic() の秒)
_web_Find = _web_Callable[[float], "_web_Locator"]

# NOTE: 自分で起動したブラウザーはスクリプト終了時に閉じる。Cookie は永続プロファイルに残る。
_web_driver: _web_Any = None
_web_contexts: _web_Any = None
_web_engine = None
_web_channels = {"Chrome": "chrome", "Edge": "msedge", "Firefox": "firefox"}
_web_page: "_web_Page | None" = None
_web_scopes = []


# Compare both interpretations during every Playwright selector resolution.
# The direct-parent matches are always a subset of the nearest-ID matches.
# `type` is the HTML attribute compared case-sensitively (finding 304, UiPath on a real
# machine); CSS `[type=...]` is ASCII case-insensitive in HTML, so it is checked here.
# `conditions` are UiPath patterns (`*`, `?`, case-sensitive, a missing attribute is '')
# on attributes or on `aaname`, computed only for the element kinds measured in finding 305.
_web_parent_engine = """
(() => {
    function glob(pattern, value) {
        // UiPath wildcards: '*' is any run of characters, '?' is one character.
        const p = Array.from(pattern), v = Array.from(value);
        let row = [true, ...v.map(() => false)];
        for (const char of p) {
            const next = [char === '*' && row[0]];
            for (let i = 1; i <= v.length; i++) {
                next[i] = char === '*' ? row[i] || next[i - 1] : row[i - 1] && (char === '?' || char === v[i - 1]);
            }
            row = next;
        }
        return row[v.length];
    }
    function unconfirmed(element) {
        return new Error('Web selector aaname: value for <' + element.tagName.toLowerCase() + '> is unconfirmed');
    }
    function aaname(element) {
        const tag = element.tagName;
        let value;
        if (tag === 'BUTTON' || tag === 'A') {
            // All descendant text, including hidden spans and SVG titles (finding 305).
            value = element.textContent;
        } else if (tag === 'IMG') {
            value = element.getAttribute('alt') ?? '';
        } else if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') {
            const type = tag === 'INPUT' ? (element.getAttribute('type') ?? '').toLowerCase() : '';
            if (type === 'submit' || type === 'button' || type === 'reset') {
                if (!element.hasAttribute('value')) throw unconfirmed(element);
                value = element.getAttribute('value');
            } else if (type === 'image') {
                value = element.getAttribute('alt') ?? '';
            } else if (tag === 'INPUT' && !['', 'text', 'number', 'checkbox', 'email', 'password', 'tel',
                                             'radio', 'search', 'url', 'date'].includes(type)) {
                // Only these INPUT types were measured (finding 305).
                throw unconfirmed(element);
            } else {
                const labels = element.id ? Array.from(element.ownerDocument.querySelectorAll('label'))
                    .filter(label => label.htmlFor === element.id) : [];
                const title = element.getAttribute('title');
                if (labels.length > 1 || (labels.length && title !== null)) throw unconfirmed(element);
                if (labels.length) {
                    if (labels[0].children.length) throw unconfirmed(element);
                    value = labels[0].textContent;
                } else if (element.closest('label') && title !== null) {
                    throw unconfirmed(element);
                } else {
                    value = title ?? '';
                }
            }
        } else {
            // Own text nodes only (findings 305, 306): measured with children on DIV, LABEL, SPAN,
            // LI and P (<br>). Elements without children use their text.
            const childrenMeasured = ['DIV', 'LABEL', 'SPAN', 'LI', 'H2'].includes(tag) ||
                Array.from(element.children).every(child => child.tagName === 'BR');
            if (!childrenMeasured) throw unconfirmed(element);
            value = Array.from(element.childNodes).filter(node => node.nodeType === 3)
                .map(node => node.data).join('');
        }
        const code = char => String.fromCharCode(char);
        if ([13, 9, 160].some(char => value.includes(code(char)))) throw unconfirmed(element);
        return value.split(code(10)).join(' ');
    }
    // tableRow/tableCol (findings 307, 308): 1-based table.rows index of the enclosing cell's
    // row (thead and tfoot rows count) and cellIndex of the cell (spans are not expanded);
    // '' outside a cell. Nested tables count differently and several tbody were not measured.
    function tablePosition(element, key) {
        const cell = element.closest('td, th');
        if (!cell) return '';
        const table = cell.closest('table');
        const row = cell.parentElement;
        if (!table || row?.tagName !== 'TR' || row.closest('table') !== table ||
            table.parentElement?.closest('table') || table.querySelector('table') || table.tBodies.length > 1 ||
            Array.from(table.rows).some((other, index) => other !== table.querySelectorAll('tr')[index])) {
            // A tfoot written before the tbody makes table.rows differ from document order (unmeasured).
            throw new Error('Web selector ' + key + ': table layout is unconfirmed');
        }
        return String(key === 'tableRow' ? row.rowIndex + 1 : cell.cellIndex + 1);
    }
    // isleaf, parentclass, innertext and visibleinnertext as measured in finding 310.
    // parentclass: the class of the nearest ancestor with a class attribute. Whether an empty
    // class="" ancestor counts was not measured, so both readings must agree on the match.
    function nearestClass(element, skipEmpty) {
        let parent = element.parentElement;
        while (parent && !(parent.hasAttribute('class') && (!skipEmpty || parent.getAttribute('class'))))
            parent = parent.parentElement;
        return parent ? parent.getAttribute('class') : '';
    }
    function parentClassMatches(element, pattern) {
        const matches = [glob(pattern, nearestClass(element, false)), glob(pattern, nearestClass(element, true))];
        if (matches[0] !== matches[1]) {
            throw new Error('Web selector parentclass: an ancestor with an empty class is unconfirmed');
        }
        return matches[0];
    }
    function conditionValue(element, kind, key) {
        if (kind === 'aaname') return aaname(element);
        if (kind === 'table') return tablePosition(element, key);
        if (kind === 'isleaf') return element.childElementCount ? '0' : '1';
        // LF is a space (finding 310)
        if (kind === 'text') return element.textContent.split(String.fromCharCode(10)).join(' ');
        if (kind === 'visibletext') return element.innerText;
        return element.getAttribute(key) ?? '';
    }
    function regexMatches(pattern, value) {
        // JavaScript's '.' does not match CR, U+2028 or U+2029, unlike .NET.
        if ([13, 8232, 8233].some(code => value.includes(String.fromCharCode(code)))) {
            throw new Error('Web selector regex: text with a carriage return or line separator is unconfirmed');
        }
        return new RegExp('^' + pattern + '$').test(value);
    }
    function queryAll(root, encoded) {
        const [css, id, type, conditions] = JSON.parse(encoded.replace(/../g, pair =>
            String.fromCharCode(parseInt(pair, 16))
        ));
        // The native query does not pierce open shadow roots like Playwright CSS.
        if (root.shadowRoot?.childElementCount ||
            Array.from(root.querySelectorAll('*')).some(element => element.shadowRoot?.childElementCount)) {
            throw new Error('Web selector parentid: open shadow root may contain additional candidates');
        }
        const matches = [];
        for (const element of root.querySelectorAll(css)) {
            if (id !== null) {
                const parent = element.parentElement;
                // id is a UiPath pattern like the conditions (finding 326).
                const parentId = parent?.getAttribute('id'), nearestId = parent?.closest('[id]')?.getAttribute('id');
                const direct = parentId != null && glob(id, parentId);
                const nearest = nearestId != null && glob(id, nearestId);
                if (direct !== nearest) {
                    throw new Error('Web selector parentid: direct parent and nearest ID ancestor disagree');
                }
                if (!direct) continue;
            }
            // A missing attribute matches type='' (finding 304).
            if (type !== null && (element.getAttribute('type') ?? '') !== type) continue;
            // 'regex' is innertext with matching:innertext='regex': UiPath wraps the pattern in ^ and $
            // as plain text, so 'a|b' is '^a|b$' (finding 326).
            if (!(conditions ?? []).every(([kind, key, pattern]) => kind === 'parentclass'
                ? parentClassMatches(element, pattern) : kind === 'regex'
                ? regexMatches(pattern, conditionValue(element, 'text', key))
                : glob(pattern, conditionValue(element, kind, key)))) continue;
            matches.push(element);
        }
        return matches;
    }

    // Get Attribute reads the same values that were measured in findings 305-310.
    function attributeValue(element, kind, key) {
        // outerHTML is the DOM serialization, not the page source (finding 340, run 34).
        if (kind === 'outerhtml') return element.outerHTML;
        if (kind === 'parentclass') {
            const value = nearestClass(element, false);
            if (value !== nearestClass(element, true)) {
                throw new Error('Get Attribute parentclass: an ancestor with an empty class is unconfirmed');
            }
            return value;
        }
        // Only text with LF was measured (finding 310); cells were measured, other table elements were not.
        if (kind === 'text' && [9, 13].some(char => element.textContent.includes(String.fromCharCode(char)))) {
            throw new Error('Get Attribute innertext: text with a tab or carriage return is unconfirmed');
        }
        // value was measured only on INPUT without a type attribute (finding 335).
        if (kind === 'attr' && key === 'value' && (element.tagName !== 'INPUT' || element.hasAttribute('type'))) {
            throw new Error('Get Attribute value: an element other than INPUT without a type attribute is unconfirmed');
        }
        if (kind === 'table' && !element.closest('td, th') && element.closest('table')) {
            throw new Error('Get Attribute ' + key + ': a table element that is not in a cell is unconfirmed');
        }
        return conditionValue(element, kind, key);
    }

    return { queryAll, query(root, encoded) { return queryAll(root, encoded)[0]; }, attributeValue };
})()
"""


def _web_selector_value(value: _web_Any):
    if not value:
        # An empty value was not measured on UiPath; it could match an unrelated element.
        raise ValueError("Empty value in dynamic Web selector is unconfirmed")
    if any(char in value for char in ("*", "?", "'", chr(34), "&", "<", ">", chr(10), chr(13), chr(9))):
        raise ValueError("Unsupported XML or wildcard character in dynamic Web selector value")
    if any(ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF or ord(char) in (0xFFFE, 0xFFFF) for char in value):
        raise ValueError("Invalid code point in dynamic Web selector value")
    return value


def _web_format_selector_value(value: _web_Any):
    if type(value) is int:
        # Findings 322, 324: an Int32 argument became its decimal digits (-1 as '-1').
        value = str(value)
    if not isinstance(value, str):
        message = "Web selector String.Format requires a String: .NET formatting and array expansion are unsupported"
        _web_warnings.warn(message, stacklevel=2)
        raise ValueError(message)
    return _web_selector_value(value)


def _web_table_position(value: _web_Any):
    # Finding 324 compared these as text (02 did not match row 2); other shapes were not measured.
    if not _web_re.fullmatch("-?[0-9]+", value):
        raise ValueError("Unconfirmed tableRow or tableCol value in dynamic Web selector")
    return value


def _web_title_value(value: _web_Any):
    # A backslash before a title wildcard may escape it on UiPath (unmeasured, finding 299).
    if chr(92) in value:
        raise ValueError("Backslash in a dynamic Web title with wildcards is unconfirmed")
    return value


def _web_check_selector_concat(value: _web_Any, template: _web_Any, markers: _web_Any, values: _web_Any):
    replacements = dict(zip(markers, values, strict=False))
    pattern = "|".join(map(_web_re.escape, markers))
    expected = _web_re.sub(pattern, lambda match: replacements[match[0]], template)
    if value != expected:
        raise ValueError("VB concatenation changed the structure or values of the dynamic Web selector")
    return values


def _web_css_string(value: _web_Any):
    if any(ord(char) == 0 or 0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ValueError("Invalid code point in Web selector value")
    # Hex escapes with a terminator cannot end a CSS string or add a selector clause.
    return "".join(chr(92) + f"{ord(char):x} " for char in value)


def _web_parent_selector(css: _web_Any, parent_id: _web_Any, type_value: _web_Any = None, conditions: _web_Any = ()):
    payload = _web_json.dumps([css, parent_id, type_value, list(conditions)], ensure_ascii=True).encode("ascii").hex()
    return "pad2py_parentid=" + payload


def _web_context(browser_type: _web_Any):
    global _web_driver, _web_contexts, _web_engine
    endpoint = _web_os.environ.get("PAD2PY_WEB_CDP_ENDPOINT")
    engine = _web_channels.get(browser_type)
    if _web_contexts is not None:
        if engine and engine != _web_engine and not endpoint:
            # 最初の活動が BrowserType を指定せず同梱の Chromium で起動した後に、
            # Chrome/Edge を指定した活動が来ることがある（どの活動が先に動くかで
            # 結果が変わらないように）。同じ Chromium 系なので警告して続ける。
            # Firefox との食い違いや Chrome と Edge の食い違いは従来どおりエラー
            # （コードレビューの指摘、2026-12-01）。
            if _web_engine is None and engine in ("chrome", "msedge"):
                _web_warnings.warn(
                    f"BrowserType {browser_type!r} requested after bundled Chromium was started; "
                    "continuing with bundled Chromium",
                    stacklevel=2,
                )
                return _web_contexts
            raise RuntimeError("Requested BrowserType differs from the active browser")
        return _web_contexts
    from playwright.sync_api import sync_playwright

    if engine is None:
        _web_warnings.warn(f"Unknown BrowserType {browser_type!r}; using Chromium", stacklevel=2)
    _web_driver = sync_playwright().start()
    try:
        _web_driver.selectors.register("pad2py_parentid", _web_parent_engine, content_script=True)
        if endpoint:
            if engine == "firefox":
                raise RuntimeError("CDP is supported only for Chromium-based browsers")
            contexts = _web_driver.chromium.connect_over_cdp(endpoint).contexts
            if not contexts:
                raise RuntimeError("CDP browser has no context")
        else:
            profile = _web_os.environ.get("PAD2PY_WEB_PROFILE")
            if not profile:
                profile = (
                    _web_path(getattr(__import__("sys").modules.get("__main__"), "__file__", None) or "workflow.py")
                    .resolve()
                    .parent
                    / ".pad2py-web"
                )
            browser = _web_driver.firefox if engine == "firefox" else _web_driver.chromium
            options = {"channel": engine} if engine in ("chrome", "msedge") else {}
            contexts = [
                browser.launch_persistent_context(
                    profile, headless=_web_os.environ.get("PAD2PY_WEB_HEADLESS") == "1", **options
                )
            ]
    except BaseException:
        _web_driver.stop()
        raise
    _web_engine = engine
    _web_contexts = contexts
    _web_atexit.register(_web_cleanup, endpoint)
    return contexts


def _web_cleanup(endpoint: _web_Any):
    try:
        if not endpoint:
            _web_contexts[0].close()
    finally:
        _web_driver.stop()


def _web_open(url: _web_Any, browser_type: _web_Any):
    global _web_page
    context = _web_context(browser_type)[0]
    startup_page = None
    if not _web_os.environ.get("PAD2PY_WEB_CDP_ENDPOINT") and _web_page is None:
        if len(context.pages) == 1 and context.pages[0].url == "about:blank":
            startup_page = context.pages[0]
    page = context.new_page()
    page.goto(url)
    if startup_page is not None:
        startup_page.close()
    _web_page = page
    return page


def _web_url(url: _web_Any):
    # Chromium と同じく HTTP(S) のスキーム・ホストを小文字にし、空パスに / を補う。
    match = _web_re.fullmatch(r"(https?)://([^/?#\s]+)(.*)", url or "", flags=_web_re.IGNORECASE)
    if not match:
        return url
    scheme, authority, suffix = match.groups()
    credentials, separator, host = authority.rpartition("@")
    if not suffix.startswith("/"):
        suffix = "/" + suffix
    return f"{scheme.lower()}://{credentials}{separator}{host.lower()}{suffix}"


def _web_matches_value(value: _web_Any, condition: _web_Any):
    if isinstance(condition, _web_re.Pattern):
        return condition.fullmatch(value) is not None
    return value == condition


def _web_title(page: _web_Any, wait_ms: _web_Any = 0):
    # 知見363(推定): 移動の途中、新しい文書の <title> を読む前は空になる。ブラウザーのタブはその間も
    # 前の題を出すので、空なら DOMContentLoaded まで(wait_ms まで)待って読み直す。
    try:
        title = page.title()
    except Exception:
        title = ""
    if not title and wait_ms > 0:
        try:
            page.wait_for_load_state("domcontentloaded", timeout=wait_ms)
            title = page.title()
        except Exception:
            pass
    return title


def _web_matches(contexts: _web_Any, title: _web_Any, url: _web_Any, wait_deadline: _web_Any = None):
    def matches(page, wait_ms):
        return (title is None or _web_matches_value(_web_title(page, wait_ms), title)) and (
            url is None or _web_matches_value(_web_url(page.url), url)
        )

    pages = [page for context in contexts for page in context.pages]
    found = [page for page in pages if matches(page, 0)]
    if found or title is None or wait_deadline is None:
        return found
    # どれも一致しないときだけ、題の空のページの読み込みを期限まで待つ(読み込み中の別のタブで止まらない)。
    for page in pages:
        wait_ms = (wait_deadline - _web_time.monotonic()) * 1000
        if wait_ms > 0 and matches(page, wait_ms):
            found.append(page)
    return found


def _web_deadline(timeout: _web_Any):
    """ページ選択は期限が切れていても最初の照合を一度行う。"""
    return _web_time.monotonic() + max(1, 30000 if timeout is None else timeout) / 1000


def _web_first_action_deadline(deadline: _web_Any):
    """知見297: 1 ms では IPC やフレーム待ちだけで期限切れになる。

    最初の操作の期限は、残り時間と150 msの長い方を採用する。
    150 ms は Chromium で IPC・描画フレームをまたぐ初回試行を確認した下限。
    この猶予は一度だけで、複数ステップの操作も同じ期限を使う。
    Playwright の timeout=0 は無制限なので渡さない。
    """
    now = _web_time.monotonic()
    return max(deadline, now + 0.150)


def _web_remaining(deadline: _web_Any):
    remaining = (deadline - _web_time.monotonic()) * 1000
    if remaining <= 0:
        raise TimeoutError("Web activity deadline expired")
    return max(1, remaining)


class _WebPageNotFound(RuntimeError):
    pass


def _web_check_browser_type(expected_browser_type: _web_Any):
    if (
        expected_browser_type
        and _web_engine
        and _web_channels[expected_browser_type] != _web_engine
        and not _web_os.environ.get("PAD2PY_WEB_CDP_ENDPOINT")
    ):
        raise RuntimeError("html app disagrees with the active browser type")


def _web_matches_until(contexts: _web_Any, title: _web_Any, url: _web_Any, deadline: _web_Any):
    pages = []
    while not pages:
        remaining = deadline - _web_time.monotonic()
        if remaining <= 0:
            break
        _web_time.sleep(min(0.05, remaining))
        pages = _web_matches(contexts, title, url)
    return pages


@_web_overload
def _web_select(
    title: _web_Any,
    url: _web_Any,
    browser_type: _web_Any,
    *,
    expected_browser_type: _web_Any = None,
    use_scope: bool = False,
    timeout: _web_Any = None,
    deadline: _web_Any = None,
    open_url: _web_Any = None,
    open_url_unresolved: bool = False,
    probe: bool = False,
    track_open: _web_Literal[False] = False,
) -> "_web_Page": ...


@_web_overload
def _web_select(
    title: _web_Any,
    url: _web_Any,
    browser_type: _web_Any,
    *,
    expected_browser_type: _web_Any = None,
    use_scope: bool = False,
    timeout: _web_Any = None,
    deadline: _web_Any = None,
    open_url: _web_Any = None,
    open_url_unresolved: bool = False,
    probe: bool = False,
    track_open: _web_Literal[True],
) -> "tuple[_web_Page, bool]": ...


def _web_select(
    title: _web_Any,
    url: _web_Any,
    browser_type: _web_Any,
    *,
    expected_browser_type: _web_Any = None,
    use_scope: bool = False,
    timeout: _web_Any = None,
    deadline: _web_Any = None,
    open_url: _web_Any = None,
    open_url_unresolved: bool = False,
    probe: bool = False,
    track_open: bool = False,
) -> "_web_Page | tuple[_web_Page, bool]":
    global _web_page
    if deadline is not None:
        _web_require_bound_scope()
    contexts = _web_context(browser_type)
    _web_check_browser_type(expected_browser_type)
    element_lookup = deadline is not None
    if use_scope and _web_scopes and title is None and url is None:
        return _web_current()
    if timeout is not None:
        deadline = _web_deadline(timeout)
    if isinstance(url, str):
        url = _web_url(url)
    # 期限の無い 1 回の照合も、移動の途中の空の題は最大 30 秒待つ。probe(要素があるか)は待たない。
    wait_deadline = None if probe else (deadline if deadline is not None else _web_deadline(None))
    pages = _web_matches(contexts, title, url, wait_deadline)
    if not pages and deadline is not None and not probe:
        pages = _web_matches_until(contexts, title, url, deadline)
    if not pages and open_url is not None:
        page = _web_open(open_url(), browser_type)
        return (page, True) if track_open else page
    if len(pages) != 1:
        reason = "; launch URL could not be converted" if not pages and open_url_unresolved else ""
        error = RuntimeError if pages else _WebPageNotFound
        raise error(f"Web page selector matched {len(pages)} pages (expected 1){reason}")
    if not element_lookup:
        _web_page = pages[0]
    return (pages[0], False) if track_open else pages[0]


def _web_require_bound_scope():
    if _web_scopes and _web_scopes[-1] is None:
        raise RuntimeError("Modern Use Browser scope has no bound page")


def _web_current() -> "_web_Page":
    _web_require_bound_scope()
    page = _web_scopes[-1] if _web_scopes else _web_page
    if page is None or page.is_closed():
        raise RuntimeError("No current Web page; open or attach a browser first")
    return page


def _web_action(find: _web_Find, method: _web_Any, *, timeout: _web_Any = None, **options: _web_Any):
    deadline = _web_deadline(timeout)
    locator = find(deadline)
    deadline = _web_first_action_deadline(deadline)
    return getattr(locator, method)(timeout=_web_remaining(deadline), **options)


def _web_get_attribute(find: _web_Find, kind: _web_Any, key: _web_Any, *, timeout: _web_Any = None):
    deadline = _web_deadline(timeout)
    locator = find(deadline)
    deadline = _web_first_action_deadline(deadline)
    return locator.evaluate(
        "(element, [kind, key]) => (" + _web_parent_engine + ").attributeValue(element, kind, key)",
        [kind, key],
        timeout=_web_remaining(deadline),
    )


def _web_click(
    find: _web_Find,
    method: _web_Any,
    *,
    timeout: _web_Any = None,
    cursor: _web_Any = None,
    events: _web_Any = ("mousemove", "mousedown", "mouseup", "click"),
    **options: _web_Any,
) -> None:
    if cursor is None:
        _web_action(find, method, timeout=timeout, **options)
        return
    # Classic CursorPosition: an offset from a corner or the center of the element's
    # border box (finding 306). Playwright's `position` is relative to the padding box.
    anchor, dx, dy = cursor
    fx = {"TopLeft": 0, "BottomLeft": 0, "TopRight": 1, "BottomRight": 1, "Center": 0.5}[anchor]
    fy = {"TopLeft": 0, "TopRight": 0, "BottomLeft": 1, "BottomRight": 1, "Center": 0.5}[anchor]
    deadline = _web_deadline(timeout)
    locator = find(deadline)
    deadline = _web_first_action_deadline(deadline)
    if method == "dispatch_event":
        # SimulateClick sends untrusted mouse events with the offset as coordinates (findings 307, 311, 312).
        rect = locator.evaluate(
            "element => { const r = element.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; }",
            timeout=_web_remaining(deadline),
        )
        point = {"clientX": rect[0] + rect[2] * fx + dx, "clientY": rect[1] + rect[3] * fy + dy}
        for event in events:
            locator.dispatch_event(
                event, {**point, "bubbles": True, "cancelable": True, "detail": 1}, timeout=_web_remaining(deadline)
            )
        return
    locator.scroll_into_view_if_needed(timeout=_web_remaining(deadline))
    box = locator.bounding_box(timeout=_web_remaining(deadline))
    if box is None:
        raise RuntimeError("Web Click target has no layout box")
    locator.page.mouse.click(
        box["x"] + box["width"] * fx + dx,
        box["y"] + box["height"] * fy + dy,
        button=options.get("button", "left"),
        click_count=2 if method == "dblclick" else 1,
    )


_web_special_keys = {
    "enter": "Enter",
    "back": "Backspace",
    "tab": "Tab",
    "del": "Delete",
    "ins": "Insert",
    "esc": "Escape",
    "up": "ArrowUp",
    "down": "ArrowDown",
    "left": "ArrowLeft",
    "right": "ArrowRight",
    "home": "Home",
    "end": "End",
    "pgup": "PageUp",
    "pgdn": "PageDown",
    "ctrl": "Control",
    "shift": "Shift",
    "alt": "Alt",
    "f1": "F1",
    "f4": "F4",
    "f8": "F8",
    "f12": "F12",  # only the measured function keys
}


def _web_special_key_parts(text: _web_Any):
    # Classic Type Into (finding 306): [k(x)] press, [d(x)] down, [u(x)] up, key names are
    # case-insensitive, "[[" is a literal "[", any other "[" or unknown key name is an error.
    parts, chars, i = [], [], 0
    while i < len(text):
        if text.startswith("[[", i):
            chars.append("[")
            i += 2
        elif text[i] == "[":
            kind, key, length = _web_special_key(text, i)
            if chars:
                parts.append(("t", "".join(chars)))
                chars = []
            parts.append((kind, key))
            i += length
        else:
            chars.append(text[i])
            i += 1
    if chars:
        parts.append(("t", "".join(chars)))
    _web_check_held_keys(parts)
    return parts


def _web_special_key(text: _web_Any, i: _web_Any):
    """`text[i:]` の先頭の [k(x)]・[d(x)]・[u(x)] を (種類, キー, 長さ) にする。"""
    match = _web_re.match(r"\[([kdu])\(([^()\[\]]*)\)\]", text[i:], _web_re.IGNORECASE)
    key = _web_special_keys.get(match[2].lower()) if match else None
    if match is None or key is None:
        raise ValueError(f"UiPath special keys syntax error at text position {i}")
    if key in ("Alt", "F1", "F4", "F12"):
        # 知見334: 実機では Alt・F1・F4・F12 の後のキーがページに届かなかった(ブラウザーの画面が
        # 受け取ったとみられる)。Playwright はページにだけ送るので、結果が違う。
        raise ValueError(f"Typing {key} acts on the browser window in UiPath and is unsupported")
    if match[1].lower() != "k" and key not in ("Control", "Shift"):
        raise ValueError(f"Holding {key} is unconfirmed")  # only Ctrl and Shift were held
    return match[1].lower(), key, len(match[0])


def _web_check_held_keys(parts: _web_Any):
    held = set()
    for kind, value in parts:
        if kind == "d":
            held.add(value)
        elif kind == "u":
            held.discard(value)
        elif kind == "t" and held and not all(char.isascii() and char.isalpha() for char in value):
            raise ValueError("Typing a non-letter while a special key is held is unconfirmed")
    if held:
        # UiPath keeps the key down for later activities (finding 309); that is not reproduced.
        raise ValueError("A key left held after Type Into is unsupported")


def _web_type_keys(locator: _web_Any, parts: _web_Any, delay: _web_Any, deadline: _web_Any):
    locator.focus(timeout=_web_remaining(deadline))
    keyboard, held = locator.page.keyboard, []
    try:
        _web_press_parts(keyboard, parts, delay, held)
    finally:
        # Never leave a modifier down when typing fails part way.
        for key in reversed(held):
            keyboard.up(key)


def _web_press_parts(keyboard: _web_Any, parts: _web_Any, delay: _web_Any, held: _web_Any):
    for kind, value in parts:
        if kind == "k":
            keyboard.press(value)
        elif kind == "d":
            keyboard.down(value)
            held.append(value)
        elif kind == "u":
            keyboard.up(value)
            if value in held:
                held.remove(value)
        elif held:
            # A held Shift turns "y" into "Y" in UiPath; Playwright needs the key code for that.
            for char in value:
                keyboard.press("Key" + char.upper(), delay=delay or 0)
        else:
            keyboard.type(value, delay=delay or 0)


_web_simulate_type_js = """(element, [text, clearFirst]) => {
    // Measured on plain INPUTs only; refuse other targets and fields the user could not edit.
    const textInput = element.tagName === 'INPUT' &&
        ['', 'text', 'search', 'email', 'tel', 'url', 'password', 'number']
            .includes(element.getAttribute('type') ?? '');
    if (!(textInput || element.tagName === 'TEXTAREA') || element.disabled || element.readOnly) {
        throw new Error('SimulateType target is not an editable text field');
    }
    // The prototype setter keeps frameworks that track the value (React) in step.
    const setValue = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element), 'value').set;
    element.focus();
    if (clearFirst) {
        // Modern Simulate with EmptyFieldMode SingleLine first commits the empty value (finding 311).
        setValue.call(element, '');
        element.dispatchEvent(new Event('change', { bubbles: true }));
    }
    let value = '';
    for (const char of text) {
        element.dispatchEvent(new KeyboardEvent('keydown', { key: char, bubbles: true, cancelable: true }));
        value += char;
        setValue.call(element, value);
        element.dispatchEvent(new InputEvent('input', { data: char, inputType: 'insertText', bubbles: true }));
    }
    if (!text) setValue.call(element, '');
    if (text || !clearFirst) element.dispatchEvent(new Event('change', { bubbles: true }));
}"""


def _web_type_into(
    find: _web_Find,
    text: _web_Any,
    *,
    click_before: _web_Any = False,
    clear: _web_Any = False,
    delay: _web_Any = None,
    timeout: _web_Any = None,
    simulate: _web_Any = False,
    special_keys: _web_Any = False,
    literal_keys: _web_Any = False,
    events: _web_Any = False,
) -> None:
    if (
        (simulate or not special_keys)
        and not literal_keys
        and any(token in text.lower() for token in ("[k(", "[d(", "[u("))
    ):
        raise RuntimeError("UiPath special-key notation is unsupported in Web Type Into")
    deadline = _web_deadline(timeout)
    locator = find(deadline)
    deadline = _web_first_action_deadline(deadline)
    if simulate and (literal_keys or events):
        # Classic SimulateType (finding 307): replace the value with untrusted keydown and input
        # events per character, then change. No click, also with ClickBeforeTyping (finding 308).
        locator.evaluate(_web_simulate_type_js, [text, bool(clear and events)], timeout=_web_remaining(deadline))
        return
    if simulate:
        locator.fill(text, timeout=_web_remaining(deadline))
        return
    if click_before:
        locator.click(timeout=_web_remaining(deadline))
    if clear:
        if locator.evaluate("element => element.tagName", timeout=_web_remaining(deadline)) == "TEXTAREA":
            # UiPath left most of a multi-line TEXTAREA in place (finding 309).
            raise RuntimeError("Type Into EmptyField on a TEXTAREA is unsupported")
        for key in ("End", "Shift+Home", "Delete"):
            locator.press(key, timeout=_web_remaining(deadline))
    if special_keys:
        # 知見314: UiPath はクリックと消去を済ませてから表記の誤りで失敗する。
        _web_type_keys(locator, _web_special_key_parts(text), delay, deadline)
        return
    locator.press_sequentially(text, delay=delay, timeout=_web_remaining(deadline))


def _web_get_text(
    find: _web_Find,
    *,
    timeout: _web_Any = None,
    content: _web_Any = False,
    trim: _web_Any = False,
    input_value: _web_Any = False,
) -> str:
    deadline = _web_deadline(timeout)
    locator = find(deadline)
    deadline = _web_first_action_deadline(deadline)
    if content:
        # Classic Get Text returns textContent as is, also for hidden elements (finding 306).
        locator.wait_for(state="attached", timeout=_web_remaining(deadline))
        tag, kind, attribute, value = locator.evaluate(
            "e => [e.tagName.toUpperCase(), e.getAttribute('type'), e.getAttribute('value'), e.value]",
            timeout=_web_remaining(deadline),
        )
        if tag in ("INPUT", "TEXTAREA", "SELECT"):
            # 知見334: Classic Get Text は text 型の INPUT の value を返した(属性と値が同じものだけ測った)。
            # value 属性の無い空の INPUT(型なし・text・number)は空文字(value・textContent のどちらの読み方でも同じ)。
            if (
                input_value
                and tag == "INPUT"
                and (
                    kind in (None, "", "text")
                    and attribute == value
                    or kind in (None, "text", "number")
                    and attribute is None
                    and value == ""
                )
            ):
                return value
            raise NotImplementedError(f"Get Text of a {tag} element is unconfirmed")
        text = locator.text_content(timeout=_web_remaining(deadline))
        return text.strip() if trim else text
    locator.wait_for(state="visible", timeout=_web_remaining(deadline))
    return locator.inner_text(timeout=_web_remaining(deadline))


def _web_browser_page(page: _web_Any):
    # UiBrowser 変数(Browser 型)は 1 つのタブ = Playwright の Page を指す。
    if page is None or page.is_closed():
        raise RuntimeError("UiBrowser variable does not refer to an open page")
    return page


_web_window_before_minimize = {}


def _web_window_state(page: _web_Any, state: _web_Any):
    # Maximize/Minimize/Restore Window with Window=[browser.Element] (finding 323, UiPath on a real
    # machine): the browser window of the tab. Restore of a minimized window returns to the state
    # it had before minimizing, as UiPath did; a window minimized elsewhere is unconfirmed.
    if type(page).__name__ != "Page":
        raise NotImplementedError("Window state: the Window is not a UiBrowser tab")
    page = _web_browser_page(page)
    try:
        session = page.context.new_cdp_session(page)
    except Exception as error:
        raise NotImplementedError("Window state needs a Chromium browser (CDP)") from error
    try:
        window = session.send("Browser.getWindowForTarget")["windowId"]
        current = session.send("Browser.getWindowBounds", {"windowId": window})["bounds"]["windowState"]
        if state == "restore":
            if current == "minimized":
                if window not in _web_window_before_minimize:
                    raise NotImplementedError("Restore Window: state before minimizing is unknown")
                state = _web_window_before_minimize.pop(window)
            else:
                state = "normal"
        elif state == "minimized" and current != "minimized":
            _web_window_before_minimize[window] = current
        if state != "minimized":
            _web_window_before_minimize.pop(window, None)
        session.send("Browser.setWindowBounds", {"windowId": window, "bounds": {"windowState": state}})
    finally:
        try:
            session.detach()
        except Exception:
            pass  # A closed tab already ended the session; keep the original error.


def _web_close_tab():
    _web_close_page(_web_current())


def _web_close_page(page: _web_Any):
    global _web_page
    if not page.is_closed():
        page.close()
    if _web_page is page:
        # 順序だけで別タブを選ばない。候補が一つなら現在ページに戻す。
        pages = [candidate for context in _web_contexts for candidate in context.pages]
        _web_page = pages[0] if len(pages) == 1 else None


def _web_toggle(find: _web_Find, *, timeout: _web_Any = None):
    deadline = _web_deadline(timeout)
    locator = find(deadline)
    deadline = _web_first_action_deadline(deadline)
    checked = locator.is_checked(timeout=_web_remaining(deadline))
    locator.set_checked(not checked, timeout=_web_remaining(deadline))


def _web_extract_table(find: _web_Find, columns: _web_Any, *, timeout: _web_Any = None) -> "list[dict[str, _web_Any]]":
    """知見299: 1行のヘッダーと矩形の HTML 表だけを辞書行へ変換する。"""
    deadline = _web_deadline(timeout)
    locator = find(deadline)
    deadline = _web_first_action_deadline(deadline)
    return locator.evaluate(
        """(table, columns) => {
            if (table.tagName !== 'TABLE' || table.querySelector('table') ||
                table.tFoot || !table.tHead || table.tHead.rows.length !== 1 ||
                table.querySelector('[rowspan], [colspan]')) {
                throw new Error('Extract Table Data requires a simple HTML table');
            }
            const header = Array.from(table.tHead.rows[0].cells);
            if (header.length !== columns.length ||
                header.some((cell, index) => cell.tagName !== 'TH' ||
                          cell.innerText.trim() !== columns[index][0])) {
                throw new Error('Extract Table Data header does not match the metadata');
            }
            return Array.from(table.tBodies).flatMap(body =>
                Array.from(body.rows, row => {
                    const cells = Array.from(row.cells);
                    if (cells.length !== columns.length || cells.some(cell =>
                        cell.tagName !== 'TD' || cell.getClientRects().length === 0)) {
                        throw new Error('Extract Table Data requires visible rectangular data rows');
                    }
                    return Object.fromEntries(columns.map(([, name], index) =>
                        [name, cells[index].innerText]));
                }));
        }""",
        columns,
        timeout=_web_remaining(deadline),
    )


_web_extract_data_js = """(table, [useNames, keepEmpty, check, mark]) => {
    // findings 315-316: a grid of innerText values, spans copied, rows in table.rows order.
    if (table.tagName !== 'TABLE') return {unsupported: 'a target that is not a TABLE'};
    if (table.querySelector('table')) return {unsupported: 'a nested table'};
    const rows = Array.from(table.rows), grid = rows.map(() => []);
    // finding 320: the robot takes the next page once anything under the target changed since the last read,
    // even a text node replaced by the same text; an unchanged target is not a new page.
    if (check !== null && table.pad2pyExtract === check && !table.pad2pyDirty) return {same: true};
    if (table.pad2pyObserver) table.pad2pyObserver.disconnect();
    table.pad2pyExtract = mark;
    table.pad2pyDirty = false;
    table.pad2pyObserver = new MutationObserver(() => { table.pad2pyDirty = true; });
    table.pad2pyObserver.observe(table, {childList: true, subtree: true, characterData: true});
    for (const [r, row] of rows.entries()) {
        let c = 0;
        for (const cell of row.cells) {
            if (cell.rowSpan === 0) return {unsupported: 'rowspan=0'};
            while (grid[r][c] !== undefined) c++;
            const item = {value: cell.innerText.trim(), th: cell.tagName === 'TH', cell};
            for (let i = 0; i < cell.rowSpan && r + i < rows.length; i++)
                for (let j = 0; j < cell.colSpan; j++) grid[r + i][c + j] = item;
            c += cell.colSpan;
        }
    }
    const isHeader = cells => cells.length > 0 && cells.every(item => item === undefined || item.th);
    let headerCount = 0;
    while (headerCount < grid.length && isHeader(grid[headerCount])) headerCount++;
    if (grid.slice(headerCount).some(isHeader)) return {unsupported: 'a header row after data rows'};
    const width = Math.max(0, ...grid.map(cells => cells.length));
    const header = grid.slice(0, headerCount);
    if (header.some(cells => cells.some(
        item => item && rows.indexOf(item.cell.parentElement) + item.cell.rowSpan > headerCount)))
        return {unsupported: 'a header cell spanning into data rows'};
    if (header.length > 1 && header.some(
        cells => cells.length < width || cells.some(item => !item || item.cell.rowSpan > 1 || !item.value)))
        return {unsupported: 'a multi-row header with rowspan or empty cells'};
    const columns = [], seen = new Set();
    for (let c = 0; c < width; c++) {
        let name = useNames ? header.map(cells => cells[c] ? cells[c].value : '').join(' ') : '';
        if (!name) name = 'Column-' + c;
        if (seen.has(name)) {
            name = name + '1';
            if (seen.has(name)) return {unsupported: 'a column name repeated more than twice'};
        }
        seen.add(name);
        columns.push(name);
    }
    let data = grid.slice(headerCount).map(cells => columns.map((_, c) => cells[c] ? cells[c].value : ''));
    let keep = columns.map(() => true);
    if (!keepEmpty) {
        if (!data.length) return {unsupported: 'get_empty_columns=0 without data rows'};
        keep = columns.map((_, c) => data.some(values => values[c] !== ''));
    }
    return {columns: columns.filter((_, c) => keep[c]), rows: data.map(values => values.filter((_, c) => keep[c]))};
}"""


_web_extract_list_js = """(root, [spec, check, mark]) => {
    // findings 317-318: each step picks direct children by tag and the exact class string;
    // idx is the n-th such child, no idx is every such child.
    const step = (elements, [tag, cls, idx]) => elements.flatMap(element => {
        const kids = Array.from(element.children).filter(kid => kid.tagName.toLowerCase() === tag &&
            (cls === null || kid.getAttribute('class') === cls));
        return idx === null ? kids : kids.slice(idx - 1, idx);
    });
    const value = (element, attr) => element === undefined ? '' :
        attr === 'href' ? (typeof element.href === 'string' ? element.href : '') : element.innerText;
    const rows = [], found_rows = spec.row.reduce(step, [root]);
    // finding 320: the robot takes the next page once anything under the target changed since the last read,
    // even a text node replaced by the same text; an unchanged target is not a new page.
    if (check !== null && root.pad2pyExtract === check && !root.pad2pyDirty) return {same: true};
    if (root.pad2pyObserver) root.pad2pyObserver.disconnect();
    root.pad2pyExtract = mark;
    root.pad2pyDirty = false;
    root.pad2pyObserver = new MutationObserver(() => { root.pad2pyDirty = true; });
    root.pad2pyObserver.observe(root, {childList: true, subtree: true, characterData: true});
    for (const row of found_rows) {
        const found = spec.columns.map(column => column.path.reduce(step, [row])[0]);
        if (spec.first_column_rows && found[0] === undefined) continue;
        rows.push(spec.columns.flatMap((column, c) => column.fields.map(([, attr]) => value(found[c], attr))));
    }
    // finding 317: a list extraction without rows gave a table without columns.
    return {columns: rows.length ? spec.columns.flatMap(column => column.fields.map(([name]) => name)) : [], rows};
}"""


_web_extract_marks = iter(range(1, 1 << 62))


def _web_extract_data_page(
    find: _web_Find,
    names: _web_Any,
    empty_columns: _web_Any,
    deadline: _web_Any,
    list_spec: _web_Any = None,
    previous: _web_Any = None,
):
    """Read one page. After Next, return None while nothing under the target changed since previous was read."""
    check = None if previous is None else previous["mark"]
    locator = find(deadline)
    mark = next(_web_extract_marks)
    if list_spec is not None:
        page = locator.evaluate(_web_extract_list_js, [list_spec, check, mark], timeout=_web_remaining(deadline))
    else:
        page = locator.evaluate(
            _web_extract_data_js, [names, empty_columns, check, mark], timeout=_web_remaining(deadline)
        )
    if page.get("same"):
        return None
    page["mark"] = mark
    if "unsupported" in page:
        raise NotImplementedError("Extract Data on " + page["unsupported"] + " is unmeasured")
    return page


def _web_extract_data_swallowed(error: _web_Any):
    # ContinueOnError hides what the robot reported in runs 17-18: a missing element or a timeout.
    if isinstance(error, (TimeoutError, _WebPageNotFound)):
        return True
    from playwright.sync_api import TimeoutError as playwright_timeout

    return isinstance(error, playwright_timeout)


def _web_extract_data(
    find: _web_Find,
    previous: _web_Any,
    *,
    list_spec: _web_Any = None,
    names: _web_Any = True,
    empty_columns: _web_Any = True,
    max_results: _web_Any = 0,
    next_link: _web_Any = None,
    simulate_click: _web_Any = True,
    delay_between_pages: _web_Any = None,
    continue_on_error: _web_Any = False,
    timeout: _web_Any = None,
):
    """Classic Extract Structured Data of an HTML table or a list (findings 315-318).

    UiPath merges the rows into an existing DataTable by column name and keeps the first
    max_results rows in total. With a next link it clicks it (SimulateClick) and waits until
    the target changes; a missing link or unchanged rows are an error, which
    ContinueOnError swallows while keeping the rows read so far.
    """
    max_results = int(max_results)
    if previous is not None and not (isinstance(previous, list) and all(isinstance(row, dict) for row in previous)):
        raise NotImplementedError("Extract Data into a DataTable that is not a list of dict rows")
    if previous and next_link is not None:
        raise NotImplementedError("Extract Data paging into a DataTable that already has rows is unmeasured")
    pages = []
    try:
        deadline = _web_first_action_deadline(_web_deadline(timeout))
        page = _web_extract_data_page(find, names, empty_columns, deadline, list_spec)
        pages.append(page)
        while next_link is not None and not (max_results and sum(len(p["rows"]) for p in pages) >= max_results):
            _web_time.sleep(1.3)  # finding 321: the robot clicked Next about 1.3 s after reading a page
            if simulate_click:  # finding 316: True or omitted sends untrusted events, False a real click
                _web_click(next_link, "dispatch_event", cursor=("Center", 0, 0), timeout=timeout)
            else:
                _web_click(next_link, "click", timeout=timeout)
            # finding 321: the robot waits DelayBetweenPagesMS (about 300 ms when unset) after the click,
            # then up to TimeoutMS for the target to change.
            _web_time.sleep((300 if delay_between_pages is None else delay_between_pages) / 1000.0)
            page = _web_extract_data_changed(find, names, empty_columns, list_spec, page, _web_deadline(timeout))
            pages.append(page)
    except Exception as error:
        if not (continue_on_error and _web_extract_data_swallowed(error)):
            raise
    return _web_extract_data_merge(previous, pages, max_results)


def _web_extract_data_changed(
    find: _web_Find, names: _web_Any, empty_columns: _web_Any, list_spec: _web_Any, page: _web_Any, deadline: _web_Any
):
    """次のページへ移ったあと、対象が変わるまで読み直す。"""
    while True:
        try:
            current = _web_extract_data_page(find, names, empty_columns, deadline, list_spec, page)
        except NotImplementedError:
            raise
        except Exception:
            current = None  # the page may be navigating
        if current is not None:
            return current  # finding 318: the robot also takes the first re-created rows, e.g. a Loading row
        if deadline - _web_time.monotonic() <= 0:
            raise TimeoutError("Extract Data: the table did not change after clicking the next link")
        _web_time.sleep(0.1)


def _web_extract_data_merge(previous: _web_Any, pages: _web_Any, max_results: _web_Any):
    """読んだページの行を、前の DataTable に列の名前で足す。"""
    columns = [name for row in (previous or [])[:1] for name in row]
    for page in pages:
        columns += [name for name in page["columns"] if name not in columns]
    if len({name.lower() for name in columns}) != len(columns):
        raise NotImplementedError("Extract Data merging column names that differ only in case is unmeasured")
    rows = [{name: row.get(name, "") for name in columns} for row in previous or []]
    for page in pages:
        rows += [
            {name: dict(zip(page["columns"], values, strict=False)).get(name, "") for name in columns}
            for values in page["rows"]
        ]
    return rows[:max_results] if max_results else rows


def _web_wait(find: _web_Find, state: _web_Any, *, timeout: _web_Any = None):
    """知見298: 複数一致時の UiPath の規則は未確認。存在判定は1件以上とする。

    first は有無の判定にだけ使い、要素を操作しない。毎回ページから検索し、
    遷移後に HTML 条件が外れた場合も対象全体の消滅として扱う。
    """
    deadline = _web_first_action_deadline(_web_deadline(timeout))
    expected = state in ("attached", "visible")
    while True:
        try:
            found = bool(find(deadline).first.count())
        except _WebPageNotFound:
            found = False
        if found == expected:
            return True
        remaining = deadline - _web_time.monotonic()
        if remaining <= 0:
            return False
        _web_time.sleep(min(0.05, remaining))


def _web_find_element(find: _web_Find, *, continue_on_error: _web_Any = False, timeout: _web_Any = None):
    # finding 321: hidden elements count; a missing one is an error after the timeout.
    if not _web_wait(find, "attached", timeout=timeout) and not continue_on_error:
        raise TimeoutError("Find Element: the element did not appear before the timeout")


@_web_contextmanager
def _web_scope(page: _web_Any, *, close: _web_Any = False, close_if_opened: _web_Any = False):
    if close_if_opened:
        page, close = page
    _web_scopes.append(page)
    try:
        yield
        if close:
            _web_close_page(page)
    finally:
        _web_scopes.pop()


# 公開の名前(生成コードは `from pad2py_runtime import web` で `web.<名前>` と使う)
selector_value = _web_selector_value
format_selector_value = _web_format_selector_value
table_position = _web_table_position
title_value = _web_title_value
check_selector_concat = _web_check_selector_concat
css_string = _web_css_string
parent_selector = _web_parent_selector
context = _web_context
cleanup = _web_cleanup
open_browser = _web_open
url = _web_url
matches_value = _web_matches_value
title = _web_title
matches = _web_matches
deadline = _web_deadline
first_action_deadline = _web_first_action_deadline
remaining = _web_remaining
WebPageNotFound = _WebPageNotFound
check_browser_type = _web_check_browser_type
matches_until = _web_matches_until
select = _web_select
require_bound_scope = _web_require_bound_scope
current = _web_current
action = _web_action
get_attribute = _web_get_attribute
click = _web_click
special_key_parts = _web_special_key_parts
special_key = _web_special_key
check_held_keys = _web_check_held_keys
type_keys = _web_type_keys
press_parts = _web_press_parts
type_into = _web_type_into
get_text = _web_get_text
browser_page = _web_browser_page
window_state = _web_window_state
close_tab = _web_close_tab
close_page = _web_close_page
toggle = _web_toggle
extract_table = _web_extract_table
extract_data_page = _web_extract_data_page
extract_data_swallowed = _web_extract_data_swallowed
extract_data = _web_extract_data
extract_data_changed = _web_extract_data_changed
extract_data_merge = _web_extract_data_merge
wait = _web_wait
find_element = _web_find_element
scope = _web_scope
