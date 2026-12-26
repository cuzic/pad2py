"""知見297: Web W1 の生成とローカル Chromium での実行。"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
import time
import json
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pytest

from dump_daemon.uipath_codegen import generate_python
from dump_daemon.uipath_codegen.web import WEB_HELPER_SOURCE
from dump_daemon.uipath_dsl import parse_workflow_file
from dump_daemon.uipath_selector import selector_text_to_playwright


def _workflow(tmp_path, body):
    path = tmp_path / "Web.xaml"
    path.write_text(
        '<Activity x:Class="Web" xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'xmlns:ui="http://schemas.uipath.com/workflow/activities" '
        'xmlns:uix="http://schemas.uipath.com/workflow/activities/uix">'
        f'<Sequence>{body}</Sequence></Activity>', encoding="utf-8",
    )
    code = generate_python(parse_workflow_file(path))
    compile(code, str(path), "exec")
    return code


def _classic_target(activity, selector, timeout=2000):
    return (
        f'<ui:{activity}.Target><ui:Target Selector={quoteattr(selector)} TimeoutMS="{timeout}"/>'
        f'</ui:{activity}.Target>'
    )


def _open(url, body=""):
    return (
        f'<ui:OpenBrowser Url={quoteattr(url)}><ui:OpenBrowser.Body><ActivityAction>'
        f'<Sequence>{body}</Sequence></ActivityAction></ui:OpenBrowser.Body></ui:OpenBrowser>'
    )


def _run_chromium(tmp_path, monkeypatch, code, *, entry="Web()"):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        if not Path(driver.chromium.executable_path).is_file():
            pytest.skip("playwright install chromium is required")
    monkeypatch.setenv("PAD2PY_WEB_HEADLESS", "1")
    monkeypatch.setenv("PAD2PY_WEB_PROFILE", str(tmp_path / "profile"))
    monkeypatch.delenv("PAD2PY_WEB_CDP_ENDPOINT", raising=False)
    script = tmp_path / "web.py"
    script.write_text(code + f"\n{entry}\n", encoding="utf-8")
    # Chromium の起動・プロファイル終了を含む。活動自身の期限は生成コードで検証する。
    return subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=75)


@pytest.mark.parametrize("suffix, reason", [
    ("<webctrl tag='BUTTON' idx='0'/>", "idx value"),
    ("<webctrl id='a' autocapitalize='off'/><webctrl tag='BUTTON' idx='2'/>", "idx below a node with ignored attributes"),
    ("<webctrl tag='IFRAME' id='f'/><webctrl tag='BUTTON' idx='2'/>", "idx inside an iframe"),
    ("<webctrl tag='BUTTON' autocapitalize='off' idx='2'/>", "idx with ignored attributes"),
    ("<webctrl tag='BUTTON' id='*' idx='2'/>", "idx with a bare *"),
    ("<webctrl tag='FRAME'/><webctrl tag='BUTTON'/>", "legacy frame"),
    ("<webctrl tag='BUTTON' id='**'/>", "wildcard"),
    ("<webctrl autocapitalize='off'/>", "no mappable"),
])
def test_unconfirmed_selector_clauses_are_todo(suffix, reason):
    result = selector_text_to_playwright("<html title='Demo'/>" + suffix)
    assert not result.expr
    assert reason in result.warnings[-1]


def test_selector_escapes_css_values_and_keeps_css_engine():
    result = selector_text_to_playwright(
        """<html title='Demo'/><webctrl tag='DIV' id='a&quot;b'/><webctrl name='field' autocapitalize='off'/>"""
    )
    assert result.expr.count(".locator('css=") == 2
    assert r'\\22 ' in result.expr
    assert "autocapitalize" in result.warnings[0]
    compile(result.expr, "<selector>", "eval")


def test_unsupported_scope_retains_body(tmp_path):
    code = _workflow(tmp_path, '<ui:OpenBrowser Hidden="True" Url="https://example.test">'
        '<ui:OpenBrowser.Body><ActivityAction><WriteLine Text="kept"/></ActivityAction>'
        '</ui:OpenBrowser.Body></ui:OpenBrowser>')
    assert "if False:\n        print(_vb_cstr('kept'))" in code
    assert "sync_playwright" not in code


def test_generated_workflow_changes_dom_and_waits_for_delayed_button(tmp_path, monkeypatch):
    html = tmp_path / "demo.html"
    html.write_text("""<!doctype html>
        <title>Loading</title><main id="form">
        <input name="message"><output id="result"></output></main>
        <script>
        setTimeout(() => document.title = 'W1 Form', 400);
        setTimeout(() => {
            const button = document.createElement('button');
            button.id = 'submit';
            button.textContent = 'Submit';
            button.onclick = () => document.querySelector('output').textContent =
                document.querySelector('input').value;
            document.querySelector('main').append(button);
        }, 750);
        </script>""", encoding="utf-8")
    page = "<html title='W1 Form'/>"
    field = _classic_target("TypeInto", page + "<webctrl tag='MAIN' id='form'/><webctrl name='message'/>")
    button = quoteattr("<webctrl tag='BUTTON' id='submit' css-selector='body&gt;main&gt;button'/>")
    result = _classic_target("GetText", page + "<webctrl tag='OUTPUT' id='result'/>")
    code = _workflow(tmp_path, _open(html.as_uri(),
        f'<ui:TypeInto Text="Hello W1">{field}</ui:TypeInto>'
        f'<uix:NClick ClickType="Single" MouseButton="Left" TimeoutMS="2000" InteractionMode="DebuggerApi"><uix:NClick.Target>'
        f'<uix:TargetAnchorable ScopeSelectorArgument={quoteattr(page)} FullSelectorArgument={button}/>'
        f'</uix:NClick.Target></uix:NClick>'
        f'<ui:GetText Text="[result]">{result}</ui:GetText><WriteLine Text="[result]"/>'
    ))
    assert "timeout=_vb_num('2000')" in code
    assert "_web_type_into(lambda _deadline: _web_select(" in code
    assert "_web_get_text(lambda _deadline: _web_select(" in code
    assert "pywinauto" not in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "Hello W1"


@pytest.mark.parametrize("failure", ["strict mode violation", "matched 0 pages", "matched 2 pages"])
def test_generated_workflow_rejects_ambiguous_dom_or_page(tmp_path, monkeypatch, failure):
    html = tmp_path / "duplicates.html"
    html.write_text("<title>W1 Tabs</title><button>A</button><button>B</button>", encoding="utf-8")
    title = "Missing" if failure == "matched 0 pages" else "W1 Tabs"
    target = _classic_target("Click", f"<html title='{title}'/><webctrl tag='BUTTON'/>")
    click = f"<ui:Click>{target}</ui:Click>"
    body = _open(html.as_uri(), click) if failure != "matched 2 pages" else (
        _open(html.as_uri()) + _open(html.as_uri(), click)
    )
    run = _run_chromium(tmp_path, monkeypatch, _workflow(tmp_path, body))
    assert run.returncode != 0
    assert failure in run.stderr


def test_scoped_navigation_uses_innermost_page(tmp_path, monkeypatch):
    start = tmp_path / "start.html"
    start.write_text("<title>Start</title>", encoding="utf-8")
    other = tmp_path / "other.html"
    other.write_text("<title>Other</title><p id='message'>outer remains</p>", encoding="utf-8")
    end = tmp_path / "end.html"
    end.write_text("<title>End</title><p id='message'>navigated</p>", encoding="utf-8")
    page = quoteattr("<html title='Start'/>")
    target = _classic_target("GetText", "<html title='End'/><webctrl tag='P' id='message'/>")
    scope = (
        f'<ui:BrowserScope Selector={page}><ui:BrowserScope.Body><ActivityAction><Sequence>'
        f'<uix:NGoToUrl Url={quoteattr(end.as_uri())}/>'
        f'</Sequence></ActivityAction></ui:BrowserScope.Body></ui:BrowserScope>'
    )
    end_page = quoteattr("<html title='End'/>")
    card = (
        f'<uix:NApplicationCard OpenMode="Never" CloseMode="Never">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Selector={end_page}/>'
        f'</uix:NApplicationCard.TargetApp><uix:NApplicationCard.Body><ActivityAction><Sequence>'
        f'<ui:GetText Text="[message]">{target}</ui:GetText><WriteLine Text="[message]"/>'
        f'</Sequence></ActivityAction></uix:NApplicationCard.Body></uix:NApplicationCard>'
    )
    outer = _classic_target("GetText", "<html title='Other'/><webctrl tag='P' id='message'/>")
    verify_outer = f'<ui:GetText Text="[outer]">{outer}</ui:GetText><WriteLine Text="[outer]"/>'
    code = _workflow(tmp_path, _open(start.as_uri()) + _open(other.as_uri(), scope + verify_outer) + card)
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "outer remains\nnavigated"


def test_project_emits_one_shared_page_manager(tmp_path):
    from dump_daemon.uipath_codegen import generate_project_python

    _workflow(tmp_path, _open("https://example.test") +
        '<ui:InvokeWorkflowFile WorkflowFileName="Next.xaml"/>')
    entry = tmp_path / "Web.xaml"
    next_path = tmp_path / "Next.xaml"
    next_path.write_text(
        entry.read_text(encoding="utf-8").split("<Sequence>", 1)[0].replace('x:Class="Web"', 'x:Class="Next"')
        + '<Sequence><ui:NavigateTo Url="https://example.test/next"/></Sequence></Activity>',
        encoding="utf-8",
    )
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")  # 知見341: 呼び出し先はプロジェクトの直下から
    code = generate_project_python(entry)
    assert code.count("def _web_context(") == 1
    assert "Next()" in code and "_web_current().goto(" in code
    compile(code, str(entry), "exec")


def test_partial_desktop_selector_matches_pre_w1_output(tmp_path):
    """031a2e9 の Desktop 呼び出しとセレクタ警告を保持する。"""
    selector = "<ctrl name='OK' role='push button' />"
    click = _classic_target("Click", selector)
    typing = _classic_target("TypeInto", selector)
    get = _classic_target("GetText", selector)
    code = _workflow(tmp_path, f'<ui:Click>{click}</ui:Click>'
        f'<ui:TypeInto Text="x">{typing}</ui:TypeInto>'
        f'<ui:GetText Text="[output]">{get}</ui:GetText>')
    assert code.count("# WARNING: node 0 (ctrl): unmapped selector attributes ignored: role='push button'") == 3
    chain = 'Desktop(backend="uia").window(title=\'OK\')'
    assert f"{chain}.click_input()" in code
    assert f"{chain}.type_keys(_pywinauto_type_keys_escape(_vb_cstr('x')))" in code
    assert f"output = {chain}.window_text()" in code
    assert "_web_" not in code


@pytest.mark.parametrize("tag", ["textarea", "select"])
def test_get_text_of_textarea_or_select_is_todo(tmp_path, tag):
    target = _classic_target("GetText", f"<html title='Demo'/><webctrl tag='{tag}' id='field'/>")
    code = _workflow(tmp_path, f'<ui:GetText Text="[value]">{target}</ui:GetText>')
    assert "Get Text of a TEXTAREA or SELECT is unconfirmed" in code
    assert "_web_get_text(" not in code


@pytest.mark.parametrize("selector, expected", [
    ("<webctrl id='d' />", "div text"),
    ("<webctrl id='t1' />", "v-noattr"),
    ("<webctrl tag='INPUT' type='text' id='t2' />", "v-attr"),
    ("<webctrl id='typed' />", "NotImplementedError: Get Text of a INPUT element is unconfirmed"),
    ("<webctrl id='novalue' />", ""),
    ("<webctrl id='num' />", ""),
    ("<webctrl id='textempty' />", ""),
    ("<webctrl id='numtyped' />", "NotImplementedError: Get Text of a INPUT element is unconfirmed"),
    ("<webctrl id='cb' />", "NotImplementedError: Get Text of a INPUT element is unconfirmed"),
    ("<webctrl id='ta' />", "NotImplementedError: Get Text of a TEXTAREA element is unconfirmed"),
])
def test_classic_get_text_reads_text_input_values_and_refuses_other_form_controls(tmp_path, monkeypatch, selector, expected):
    """知見334: Classic Get Text は text 型の INPUT の value を返した(run 1・2)。タグ未指定のノードは
    実行時に要素を見て、値と属性が食い違う INPUT・ほかの型・TEXTAREA・SELECT は例外にする。"""
    page = tmp_path / "form.html"
    page.write_text('<title>f</title><div id="d">div text</div><input id="t1" value="v-noattr">'
                    '<input id="t2" type="text" value="v-attr"><input id="typed" value="a">'
                    '<input id="novalue"><input id="num" type="number"><input id="textempty" type="text"><input id="numtyped" type="number"><input id="cb" type="checkbox" value="on"><textarea id="ta">x</textarea>'
                    '<script>document.getElementById("typed").value = "b"; document.getElementById("numtyped").value = "3"</script>', encoding="utf-8")
    target = _classic_target("GetText", selector, timeout=1000)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    if expected.startswith("NotImplementedError"):
        assert run.returncode != 0 and expected in run.stderr
    else:
        assert run.returncode == 0, run.stderr
        assert run.stdout.strip() == expected


@pytest.mark.parametrize("suffix, reason", [
    ("<webctrl tag='MAIN'/><webctrl css-selector='body&gt;main&gt;button'/>", "after the first"),
    ("<webctrl tag='A' href='http://example.test/a'/>", "href"),
])
def test_unconfirmed_selector_constraints_never_broaden_search(suffix, reason):
    result = selector_text_to_playwright("<html title='Demo'/>" + suffix)
    assert not result.expr
    assert reason in result.warnings[-1]


def test_web_typing_spends_one_deadline():
    from types import SimpleNamespace

    from dump_daemon.uipath_codegen.web import WEB_HELPER_SOURCE

    env = {}
    exec(WEB_HELPER_SOURCE, env)
    now = 0.0
    timeouts = []

    def action(*args, timeout, **kwargs):
        nonlocal now
        timeouts.append(timeout)
        now += 0.045

    def find(deadline):
        nonlocal now
        assert deadline == 0.180
        now += 0.015
        # evaluate は消去前に要素の種類を確かめる(TEXTAREA は知見309 で拒否)。
        return SimpleNamespace(click=action, press=action, press_sequentially=action,
                               evaluate=lambda *args, timeout: action(timeout=timeout) or "INPUT")

    env["_web_time"] = SimpleNamespace(monotonic=lambda: now)
    with pytest.raises(TimeoutError, match="deadline expired"):
        env["_web_type_into"](find, "test", click_before=True, clear=True, timeout=180)
    assert timeouts == pytest.approx([165, 120, 75, 30])


@pytest.fixture
def demo_origin():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/entry":
                self.send_response(302)
                self.send_header("Location", "/")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            if self.path == "/start":
                self.wfile.write(b"<title>Home</title><a id='go' href='/slow'>go</a>")
                return
            if self.path == "/hang":  # 題の無いまま読み込みが終わらないタブ
                self.wfile.write(b"<!DOCTYPE html>" + b" " * 4096)
                self.wfile.flush()
                time.sleep(8)
                return
            if self.path == "/slow":  # 移動は確定したが <title> はまだ届いていない間をつくる
                self.wfile.write(b"<!DOCTYPE html>" + b" " * 4096)
                self.wfile.flush()
                time.sleep(1.5)
                self.wfile.write(b"<title>Home</title><p id='result'>slow</p>")
                return
            self.wfile.write(b"<title>Home</title><p id='result'>home</p>")

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize("suffix", ["", "#f"])
def test_root_url_normalization(tmp_path, monkeypatch, demo_origin, suffix):
    expected = demo_origin.upper() + suffix
    target = _classic_target("GetText", f"<html url='{expected}'/><webctrl tag='P' id='result'/>")
    body = f'<ui:GetText Text="[result]">{target}</ui:GetText><WriteLine Text="[result]"/>'
    code = _workflow(tmp_path, _open(expected, body))
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web(); print(_web_current().url)")
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == ["home", demo_origin + "/" + suffix]


@pytest.mark.parametrize("pages, explicit, has_url", [(0, False, True), (1, True, True), (2, True, True), (0, True, False), (1, True, False), (2, True, False)])
def test_if_not_open_binds_only_one_matching_page(tmp_path, monkeypatch, demo_origin, pages, explicit, has_url):
    old = tmp_path / "existing.html"
    old.write_text("<title>Home</title><p id='result'>existing</p>", encoding="utf-8")
    selector = quoteattr("<html title='Home'/>")
    target = _classic_target("GetText", "<html/><webctrl tag='P' id='result'/>")
    mode = ' OpenMode="IfNotOpen"' if explicit else ""
    url = f" Url={quoteattr(demo_origin)}" if has_url else ""
    code = _workflow(tmp_path, _open(old.as_uri()) * pages + (
        f'<uix:NApplicationCard{mode} CloseMode="Never">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Selector={selector}{url}/></uix:NApplicationCard.TargetApp>'
        '<uix:NApplicationCard.Body><ActivityAction><Sequence>'
        f'<ui:GetText Text="[result]">{target}</ui:GetText><WriteLine Text="[result]"/>'
        '</Sequence></ActivityAction></uix:NApplicationCard.Body></uix:NApplicationCard>'
    ))
    assert "Inferred, not confirmed: IfNotOpen matches only the page selector" in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web(); print(_web_current().url)")
    if pages > 1 or (pages == 0 and not has_url):
        assert run.returncode != 0
        assert f"matched {pages} pages" in run.stderr
    else:
        assert run.returncode == 0, run.stderr
        assert run.stdout.splitlines() == (["existing", old.as_uri()] if pages else ["home", demo_origin + "/"])


def test_if_not_open_without_selector_condition_leaves_no_helper_in_non_web_body(tmp_path):
    code = _workflow(tmp_path, (
        '<uix:NApplicationCard OpenMode="IfNotOpen" CloseMode="Never">'
        '<uix:NApplicationCard.TargetApp><uix:TargetApp Selector="&lt;html app=&quot;chrome.exe&quot;/&gt;" Url="https://example.test/"/></uix:NApplicationCard.TargetApp>'
        '<uix:NApplicationCard.Body><ActivityAction><WriteLine Text="kept"/></ActivityAction></uix:NApplicationCard.Body>'
        '</uix:NApplicationCard>'
    ))
    assert "requires a page selector condition" in code
    assert "_web_scope(" not in code
    assert "sync_playwright" not in code


def test_web_first_action_timeout_is_monotonic():
    from types import SimpleNamespace

    from dump_daemon.uipath_codegen.web import WEB_HELPER_SOURCE

    env = {}
    exec(WEB_HELPER_SOURCE, env)
    budgets = []
    for timeout in (-1, 0, 1, 19, 25, 40, 150, 300):
        env["_web_time"] = SimpleNamespace(monotonic=lambda: 0)
        deadline = env["_web_deadline"](timeout)
        env["_web_time"] = SimpleNamespace(monotonic=lambda: 0.004)
        budgets.append(env["_web_remaining"](env["_web_first_action_deadline"](deadline)))
    assert budgets == pytest.approx([150] * 7 + [296])
    assert budgets == sorted(budgets)


@pytest.mark.parametrize("url", ["http://example.test?q", "https://example.test/a?c"])
def test_question_mark_in_page_url_is_a_wildcard(url):
    rendered = selector_text_to_playwright(f"<html url='{url}'/>", page_only=True)
    assert "_web_re.compile(" in rendered.expr
    compile(rendered.expr, "<url selector>", "eval")


@pytest.mark.parametrize("present", [False, True])
@pytest.mark.parametrize("timeout", [0, 2])
def test_short_element_timeout_attempts_click(tmp_path, monkeypatch, present, timeout):
    html = tmp_path / "short.html"
    button = """<button onclick="document.title='Clicked'">OK</button>""" if present else ""
    html.write_text("<title>Before</title>" + button, encoding="utf-8")
    target = _classic_target("Click", "<html title='Before'/><webctrl tag='BUTTON'/>", timeout=timeout)
    code = _workflow(tmp_path, _open(html.as_uri(), f'<ui:Click>{target}</ui:Click>'))
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web(); print(_web_current().title())")
    if present:
        assert run.returncode == 0, run.stderr
        assert run.stdout.strip() == "Clicked"
    else:
        assert run.returncode != 0
        assert "Locator.click: Timeout 150ms exceeded" in run.stderr or "waiting for locator" in run.stderr


def test_unsupported_modern_browser_launch_keeps_body_executable(tmp_path, capsys):
    code = _workflow(tmp_path, '''
        <uix:NApplicationCard OpenMode="Always">
          <uix:NApplicationCard.TargetApp>
            <uix:TargetApp Url="[Unsupported()]" />
          </uix:NApplicationCard.TargetApp>
          <uix:NApplicationCard.Body><ActivityAction><WriteLine Text="kept" /></ActivityAction></uix:NApplicationCard.Body>
        </uix:NApplicationCard>
    ''')
    # URL を持つカードを認識させつつ、起動先の式は変換できない形にする。
    assert "# TODO:" in code
    assert "_web_scope(" not in code and "sync_playwright" not in code
    env = {}
    exec(code, env)
    env["Web"]()
    assert capsys.readouterr().out.strip() == "kept"


def test_element_lookup_leaves_current_page_for_unscoped_navigation(tmp_path, monkeypatch):
    first = tmp_path / "first.html"
    first.write_text("<title>First</title><p>first page</p>", encoding="utf-8")
    second = tmp_path / "second.html"
    second.write_text("<title>Second</title><p>second page</p>", encoding="utf-8")
    end = tmp_path / "end.html"
    end.write_text("<title>End</title>", encoding="utf-8")
    target = _classic_target("GetText", "<html title='First'/><webctrl tag='P'/>")
    code = _workflow(tmp_path, _open(first.as_uri()) + _open(second.as_uri()) +
        f'<ui:GetText Text="[value]">{target}</ui:GetText>'
        f'<ui:NavigateTo Url={quoteattr(end.as_uri())}/>'
        f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>')
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "first page"


@pytest.mark.parametrize("operation", ["navigation", "unqualified_locator", "qualified_locator"])
def test_unbound_modern_browser_does_not_touch_existing_tab(tmp_path, monkeypatch, operation):
    bank = tmp_path / "bank.html"
    bank.write_text("<title>Bank</title><button onclick=\"document.title='Clicked'\">OK</button>", encoding="utf-8")
    other = tmp_path / "other.html"
    other.write_text("<title>Other</title>", encoding="utf-8")
    if operation == "navigation":
        web_child = f'<uix:NGoToUrl Url={quoteattr(other.as_uri())}/>'
    else:
        root = "<html/>" if operation == "unqualified_locator" else "<html title='Bank'/>"
        target = _classic_target("Click", root + "<webctrl tag='BUTTON'/>")
        web_child = f'<ui:Click>{target}</ui:Click>'
    card = (
        '<uix:NApplicationCard OpenMode="Always" CloseMode="Never">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp FilePath="chrome.exe" Url={quoteattr(other.as_uri())}/>'
        '</uix:NApplicationCard.TargetApp><uix:NApplicationCard.Body><ActivityAction><Sequence>'
        f'<WriteLine Text="kept"/>{web_child}'
        '</Sequence></ActivityAction></uix:NApplicationCard.Body></uix:NApplicationCard>'
    )
    code = _workflow(tmp_path, _open(bank.as_uri()) + card)
    run = _run_chromium(tmp_path, monkeypatch, code, entry="""try:
    Web()
except RuntimeError as error:
    print(error)
    print(_web_current().url)
    print(_web_current().title())
else:
    raise AssertionError("Unbound operation succeeded")
""")
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == [
        "kept", "Modern Use Browser scope has no bound page", bank.as_uri(), "Bank",
    ]


@pytest.mark.parametrize("uses_web", [False, True])
def test_browser_card_scope_accounts_for_invoked_workflow(tmp_path, uses_web):
    from dump_daemon.uipath_codegen import generate_project_python

    call = '<ui:InvokeWorkflowFile WorkflowFileName="Next.xaml"/>'
    _workflow(tmp_path, (
        '<uix:NApplicationCard OpenMode="Always" CloseMode="Never">'
        '<uix:NApplicationCard.TargetApp><uix:TargetApp Url="[Unsupported()]"/></uix:NApplicationCard.TargetApp>'
        f'<uix:NApplicationCard.Body><ActivityAction>{call}</ActivityAction></uix:NApplicationCard.Body>'
        '</uix:NApplicationCard>'
    ))
    entry = tmp_path / "Web.xaml"
    header = entry.read_text(encoding="utf-8").split("<Sequence>", 1)[0]
    next_body = '<ui:NavigateTo Url="https://example.test/next"/>' if uses_web else '<WriteLine Text="kept"/>'
    (tmp_path / "Next.xaml").write_text(
        header.replace('x:Class="Web"', 'x:Class="Next"') + f"<Sequence>{next_body}</Sequence></Activity>",
        encoding="utf-8",
    )
    (tmp_path / "project.json").write_text("{}", encoding="utf-8")  # 知見341: 呼び出し先はプロジェクトの直下から
    code = generate_project_python(entry)
    assert ("    with _web_scope(None):" in code) is uses_web
    assert ("def _web_context(" in code) is uses_web
    compile(code, str(entry), "exec")


def test_empty_always_card_opens_page_for_later_never_card(tmp_path, monkeypatch, demo_origin):
    url = quoteattr(demo_origin)
    selector = quoteattr("<html title='Home'/>")
    target = _classic_target("GetText", "<html/><webctrl tag='P' id='result'/>")
    code = _workflow(tmp_path, (
        '<uix:NApplicationCard OpenMode="Always" CloseMode="Never">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Url={url} Selector={selector}/></uix:NApplicationCard.TargetApp>'
        '</uix:NApplicationCard>'
        '<uix:NApplicationCard OpenMode="Never" CloseMode="Never">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Selector={selector}/></uix:NApplicationCard.TargetApp>'
        '<uix:NApplicationCard.Body><ActivityAction><Sequence>'
        f'<ui:GetText Text="[result]">{target}</ui:GetText><WriteLine Text="[result]"/>'
        '</Sequence></ActivityAction></uix:NApplicationCard.Body>'
        '</uix:NApplicationCard>'
    ))
    assert "with _web_scope(_web_open(" in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "home"


@pytest.mark.parametrize("timeout, found", [(None, True), ("", True), ("5", True), ("0.3", False)])
def test_never_card_waits_for_page_until_timeout(tmp_path, monkeypatch, timeout, found):
    """知見363(実機 run 52): OpenMode=Never は Timeout(秒、既定 30)までページを探し直す。"""
    late = tmp_path / "late.html"
    late.write_text("<title>Start</title><p id='result'>late</p>"
                    "<script>setTimeout(() => document.title = 'Late', 1500)</script>", encoding="utf-8")
    target = _classic_target("GetText", "<html/><webctrl tag='P' id='result'/>")
    attr = "" if timeout is None else f' Timeout="{timeout}"'
    code = _workflow(tmp_path, (
        '<uix:NApplicationCard OpenMode="Always" CloseMode="Never">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Url={quoteattr(late.as_uri())}/></uix:NApplicationCard.TargetApp>'
        '</uix:NApplicationCard>'
        f'<uix:NApplicationCard OpenMode="Never" CloseMode="Never"{attr}>'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Selector={quoteattr("<html title=\'Late\'/>")}/></uix:NApplicationCard.TargetApp>'
        '<uix:NApplicationCard.Body><ActivityAction><Sequence>'
        f'<ui:GetText Text="[result]">{target}</ui:GetText><WriteLine Text="[result]"/>'
        '</Sequence></ActivityAction></uix:NApplicationCard.Body>'
        '</uix:NApplicationCard>'
    ))
    expected = "30000" if not timeout else f"_vb_num({timeout!r}) * 1000"
    assert f"timeout={expected})" in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    if found:
        assert run.returncode == 0, run.stderr
        assert run.stdout.strip() == "late"
    else:
        assert run.returncode != 0 and "matched 0 pages" in run.stderr


def test_card_after_click_finds_page_whose_title_is_still_loading(tmp_path, monkeypatch, demo_origin):
    """知見363(推定): クリックで移った直後、新しい文書の <title> を読む前は Playwright の題が空になる。
    ブラウザーのタブは前の題を出し続けるので、Url の無い IfNotOpen のカードもそのページに結び付く。"""
    selector = quoteattr("<html title='Home'/>")
    click = _classic_target("Click", "<html/><webctrl tag='A' id='go'/>")
    target = _classic_target("GetText", "<html/><webctrl tag='P' id='result'/>")
    code = _workflow(tmp_path, (
        '<uix:NApplicationCard OpenMode="Always" CloseMode="Never">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Url={quoteattr(demo_origin + "/start")} Selector={selector}/></uix:NApplicationCard.TargetApp>'
        f'<uix:NApplicationCard.Body><ActivityAction><Sequence><ui:Click>{click}</ui:Click></Sequence></ActivityAction></uix:NApplicationCard.Body>'
        '</uix:NApplicationCard>'
        '<uix:NApplicationCard OpenMode="IfNotOpen" CloseMode="Never">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Selector={selector}/></uix:NApplicationCard.TargetApp>'
        '<uix:NApplicationCard.Body><ActivityAction><Sequence>'
        f'<ui:GetText Text="[result]">{target}</ui:GetText><WriteLine Text="[result]"/>'
        '</Sequence></ActivityAction></uix:NApplicationCard.Body>'
        '</uix:NApplicationCard>'
    ))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "slow"


def test_loading_tab_does_not_delay_card_that_matches_another_page(tmp_path, monkeypatch, demo_origin):
    """知見363 のレビュー: 題の空のページを待つのは、どのページも一致しないときだけ(期限まで)。"""
    selector = quoteattr("<html title='Home'/>")
    target = _classic_target("GetText", "<html/><webctrl tag='P' id='result'/>")
    code = _workflow(tmp_path, (
        '<uix:NApplicationCard OpenMode="Always" CloseMode="Never">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Url={quoteattr(demo_origin)} Selector={selector}/></uix:NApplicationCard.TargetApp>'
        '</uix:NApplicationCard>'
        '<uix:NApplicationCard OpenMode="Never" CloseMode="Never" Timeout="2">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Selector={selector}/></uix:NApplicationCard.TargetApp>'
        '<uix:NApplicationCard.Body><ActivityAction><Sequence>'
        f'<ui:GetText Text="[result]">{target}</ui:GetText><WriteLine Text="[result]"/>'
        '</Sequence></ActivityAction></uix:NApplicationCard.Body>'
        '</uix:NApplicationCard>'
        '<uix:NApplicationCard OpenMode="Never" CloseMode="Never" Timeout="1">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Selector={quoteattr("<html title=\'None\'/>")}/></uix:NApplicationCard.TargetApp>'
        '</uix:NApplicationCard>'
    ))
    run = _run_chromium(tmp_path, monkeypatch, code, entry=f"""import time
_start = time.monotonic()
_web_context(None)[0].new_page().goto({demo_origin + "/hang"!r}, wait_until="commit")
try:
    Web()
except RuntimeError as error:
    print(error)
print(time.monotonic() - _start < 6)
""")
    assert run.returncode == 0, run.stderr
    assert run.stdout.split("\n")[:3] == ["home", "Web page selector matched 0 pages (expected 1)", "True"]


def _w2_target(prefix, activity, selector, timeout=2000):
    if prefix == "ui":
        return _classic_target(activity, "<html/>" + selector, timeout)
    return (f'<uix:{activity}.Target><uix:TargetAnchorable ScopeSelectorArgument="&lt;html/&gt;" '
            f'FullSelectorArgument={quoteattr(selector)}/></uix:{activity}.Target>')


@pytest.mark.parametrize("prefix", ["ui", "uix"])
def test_w2_element_actions_and_iframe(tmp_path, monkeypatch, prefix):
    inner = tmp_path / "inner.html"
    inner.write_text("""<iframe srcdoc="<button aria-label='Hover me' onmouseover=&quot;this.textContent='hovered'&quot;>idle</button>"></iframe>""", encoding="utf-8")
    page = tmp_path / "iframe.html"
    page.write_text('''<title>W2</title>
      <iframe src="inner.html"></iframe>
      <select id="choices"><option>A</option><option>B</option></select>
      <input id="check" type="checkbox" onchange="document.querySelector('p').textContent += this.checked ? '1' : '0'">
      <p id="status">initial</p><div id="parent"><span id="target">target text<span hidden>hidden text</span></span></div><div><span>other</span></div>
    ''', encoding="utf-8")

    def activity(name, selector, attrs="", output=""):
        name = "N" + name if prefix == "uix" else name
        target = _w2_target(prefix, name, selector)
        result = (f'<{prefix}:{name}.Result><OutArgument>[{output}]</OutArgument></{prefix}:{name}.Result>'
                  if output else "")
        return f'<{prefix}:{name} {attrs}>{target}{result}</{prefix}:{name}>'

    status = _classic_target("GetText", "<html/><webctrl tag='P' id='status'/>")
    hover_text = _classic_target("GetText", "<html/><webctrl tag='IFRAME'/><webctrl tag='IFRAME'/><webctrl tag='BUTTON' aria-label='Hover me'/>")
    body = activity("Hover", "<webctrl tag='IFRAME'/><webctrl tag='IFRAME'/><webctrl tag='BUTTON' aria-label='Hover me'/>")
    body += activity("SelectItem", "<webctrl tag='SELECT' id='choices'/>", 'Item="B"')
    body += "".join(activity("Check", "<webctrl tag='INPUT' id='check'/>", f'Action="{action}"')
                    for action in ("Check", "Uncheck", "Toggle"))
    body += activity("GetAttribute", "<webctrl tag='SPAN' id='target'/>", 'Attribute="visibleinnertext"', "attr")
    body += (f'<ui:GetText Text="[state]">{status}</ui:GetText><WriteLine Text="[state]"/>'
             f'<ui:GetText Text="[hovered]">{hover_text}</ui:GetText><WriteLine Text="[hovered]"/>'
             '<WriteLine Text="[attr]"/>')
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    for marker in (".frame_locator(", "'hover'", "'select_option'", "'check'", "'uncheck'",
                   "_web_toggle(lambda", "attr = _web_action(", ".frame_locator('css=iframe').frame_locator("):
        assert marker in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry=(
        "Web(); print(_web_current().locator('#choices').input_value())"))
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == ["initial101", "hovered", "target text", "B"]


def test_w2_waits_for_appearance_and_disappearance(tmp_path, monkeypatch):
    page = tmp_path / "wait.html"
    page.write_text("""<title>W2 wait</title><main></main><script>
      setTimeout(() => document.querySelector('main').innerHTML = '<p id="later">present</p>', 400);
      setTimeout(() => document.querySelector('#later')?.remove(), 1100);
    </script>""", encoding="utf-8")
    selector = "<webctrl tag='P' id='later'/>"
    classic = _classic_target("UiElementExists", "<html/>" + selector)
    modern = _w2_target("uix", "NCheckState", selector)
    body = (f'<ui:UiElementExists Exists="[exists]">{classic}</ui:UiElementExists><WriteLine Text="[exists]"/>'
            f'<uix:NCheckState Mode="WaitDisappear" Timeout="2">{modern}'
            '<uix:NCheckState.IfExists><WriteLine Text="gone"/></uix:NCheckState.IfExists>'
            '<uix:NCheckState.IfNotExists><WriteLine Text="timeout"/></uix:NCheckState.IfNotExists>'
            '</uix:NCheckState>'
            f'<uix:NCheckState Timeout="0">{modern}'
            '<uix:NCheckState.IfExists><WriteLine Text="unexpected"/></uix:NCheckState.IfExists>'
            '<uix:NCheckState.IfNotExists><WriteLine Text="missing"/></uix:NCheckState.IfNotExists>'
            '</uix:NCheckState>')
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    assert "'attached'" in code and "'hidden'" in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == ["True", "gone", "missing"]


@pytest.mark.parametrize("modern", [False, True])
def test_w2_navigation_is_bound_to_page(tmp_path, monkeypatch, modern):
    first = tmp_path / "first.html"
    first.write_text("""<title>First</title><script>
      const n = Number(sessionStorage.getItem('visits') || '0') + 1;
      sessionStorage.setItem('visits', n);
      document.title = 'First' + n;
    </script>""", encoding="utf-8")
    second = tmp_path / "second.html"
    second.write_text("<title>Second</title>", encoding="utf-8")
    if modern:
        back = '<uix:NNavigateBrowser DisplayName="Navigate Browser - Go Back"/>'
        refresh = '<uix:NNavigateBrowser Action="Refresh"/>'
        close = '<uix:NNavigateBrowser Action="CloseTab"/>'
    else:
        back, refresh, close = "<ui:GoBack/>", "<ui:RefreshBrowser/>", "<ui:CloseTab/>"
    code = _workflow(tmp_path, _open(first.as_uri(),
        f'<ui:NavigateTo Url={quoteattr(second.as_uri())}/>{back}{refresh}')
        + close)
    assert "_web_current().go_back()" in code
    assert "_web_current().reload()" in code
    assert "_web_close_tab()" in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="""original_close = _web_close_tab
def _web_close_tab():
    print(_web_current().title())
    original_close()
Web()
print(sum(len(context.pages) for context in _web_contexts))""")
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == ["First3", "0"]


def test_w2_unknown_attribute_and_unsupported_state_selector_remain_todo(tmp_path):
    target = _classic_target("GetAttribute", "<html/><webctrl tag='INPUT'/>")
    state = _w2_target("uix", "NCheckState", "<webctrl tag='DIV' autocapitalize='x' idx='1'/>")
    code = _workflow(tmp_path, (
        f'<ui:GetAttribute Attribute="checked">{target}'
        '<ui:GetAttribute.Result><OutArgument>[value]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
        f'<uix:NCheckState>{state}'
        '<uix:NCheckState.IfExists><WriteLine Text="yes"/></uix:NCheckState.IfExists>'
        '<uix:NCheckState.IfNotExists><WriteLine Text="no"/></uix:NCheckState.IfNotExists></uix:NCheckState>'
    ))
    assert "Web attribute 'checked' mapping unconfirmed" in code
    assert "Web selector: Web selector idx with ignored attributes" in code
    assert code.count("if False:") == 2
    assert "print(_vb_cstr('yes'))" in code and "print(_vb_cstr('no'))" in code


def test_w2_missing_page_explains_unresolved_launch_url(tmp_path, monkeypatch):
    selector = quoteattr("<html title='Missing'/>")
    code = _workflow(tmp_path, (
        '<uix:NApplicationCard OpenMode="IfNotOpen" CloseMode="Never">'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Selector={selector} Url="[Unsupported()]"/></uix:NApplicationCard.TargetApp>'
        '</uix:NApplicationCard>'
    ))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "matched 0 pages (expected 1); launch URL could not be converted" in run.stderr


def test_w2_partial_desktop_selector_keeps_legacy_calls(tmp_path):
    selector = "<ctrl name='OK'/>"
    body = ""
    for name, args in (("Hover", ""), ("SelectItem", 'Item="OK"'), ("UiElementExists", 'Exists="[present]"')):
        target = _classic_target(name, selector)
        body += f'<ui:{name} {args}>{target}</ui:{name}>'
    code = _workflow(tmp_path, body)
    chain = 'Desktop(backend="uia").window(title=\'OK\')'
    assert f"{chain}.click_input(button='move')" in code
    assert f"{chain}.select(_vb_cstr('OK'))" in code
    assert f"present = {chain}.exists()" in code
    assert "sync_playwright" not in code


def _w2_state(title, selector, label, *, visibility=None, vanish=False, timeout="0"):
    scope = quoteattr(f"<html title='{title}'/>")
    attrs = f' Visibility="{visibility}"' if visibility is not None else ""
    mode = ' Mode="WaitDisappear"' if vanish else ""
    return (
        f'<uix:NCheckState Timeout="{timeout}"{mode}>'
        '<uix:NCheckState.Target>'
        f'<uix:TargetAnchorable ScopeSelectorArgument={scope} FullSelectorArgument={quoteattr(selector)}{attrs}/>'
        '</uix:NCheckState.Target>'
        f'<uix:NCheckState.IfExists><WriteLine Text="{label}: yes"/></uix:NCheckState.IfExists>'
        f'<uix:NCheckState.IfNotExists><WriteLine Text="{label}: no"/></uix:NCheckState.IfNotExists>'
        '</uix:NCheckState>'
    )


def test_w2_page_absence_is_a_state_and_title_change_is_disappearance(tmp_path, monkeypatch):
    page = tmp_path / "wait-page.html"
    page.write_text(
        """<title>Original</title><p id='target'>text</p>
        <button onclick="setTimeout(() => document.title = 'New', 350)">Change page title</button>""",
        encoding="utf-8",
    )
    selector = "<webctrl tag='P' id='target'/>"
    missing = _classic_target("UiElementExists", "<html title='Missing'/>" + selector, timeout=0)
    timer = _classic_target("Click", "<html/><webctrl tag='BUTTON'/>")
    body = (
        f'<ui:UiElementExists Exists="[found]">{missing}</ui:UiElementExists><WriteLine Text="[found]"/>'
        + _w2_state("Missing", selector, "appearance")
        + _w2_state("Missing", selector, "already absent", vanish=True)
        + f'<ui:Click>{timer}</ui:Click>'
        + _w2_state("Original", selector, "title changed", vanish=True, timeout="3")
    )
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == ["False", "appearance: no", "already absent: yes", "title changed: yes"]


def test_w2_wait_multiple_elements_and_visibility_modes(tmp_path, monkeypatch):
    page = tmp_path / "visibility.html"
    page.write_text(
        "<title>Visibility</title><button hidden>A</button><button>B</button>"
        "<div id='hidden' style='display:none'>hidden</div>", encoding="utf-8",
    )
    hidden = "<webctrl tag='DIV' id='hidden'/>"
    multi = "<webctrl tag='BUTTON'/>"
    classic_multi = _classic_target("UiElementExists", "<html/>" + multi, timeout=0)
    classic_hidden = _classic_target("UiElementExists", "<html/>" + hidden, timeout=0)
    body = (
        f'<ui:UiElementExists Exists="[found]">{classic_multi}</ui:UiElementExists><WriteLine Text="[found]"/>'
        f'<ui:UiElementExists Exists="[found]">{classic_hidden}</ui:UiElementExists><WriteLine Text="[found]"/>'
        + _w2_state("Visibility", multi, "any visible")
        + _w2_state("Visibility", hidden, "interactive", visibility="Interactive")
        + _w2_state("Visibility", hidden, "none", visibility="None")
        + _w2_state("Visibility", hidden, "hide", vanish=True)
    )
    run = _run_chromium(tmp_path, monkeypatch, _workflow(tmp_path, _open(page.as_uri(), body)))
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == [
        "True", "True", "any visible: yes", "interactive: no", "none: yes", "hide: yes",
    ]


def test_w2_unconfirmed_attribute_and_visibility_are_todo(tmp_path):
    attribute = _classic_target("GetAttribute", "<html/><webctrl tag='B'/>")
    code = _workflow(tmp_path,
        f'<ui:GetAttribute Attribute="htmlwindowname">{attribute}'
        '<ui:GetAttribute.Result><OutArgument>[value]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
        + _w2_state("Visibility", "<webctrl tag='P'/>", "full", visibility="FullyVisible")
    )
    assert "Web attribute 'htmlwindowname' mapping unconfirmed" in code
    # 実機で使っていない綴り(innerText は DOM の innerText と紛らわしい)は変換しない。
    other = _workflow(tmp_path, f'<ui:GetAttribute Attribute="innerText">{attribute}'
                      '<ui:GetAttribute.Result><OutArgument>[value]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>')
    assert "Web attribute 'innerText' mapping unconfirmed" in other
    assert "unsupported Modern options (Visibility)" in code
    assert code.count("if False:") == 2


def test_w2_get_attribute_reads_measured_values(tmp_path, monkeypatch):
    # 知見305〜310 の値(実機との一致は tests/test_uipath_probe_runs.py)。測っていない形は実行時の例外:
    # 空の class の祖先で値が変わる parentclass、セルでない表の要素、タブを含む innertext。
    page = tmp_path / "attrs.html"
    page.write_text('<title>A</title><div class="p1"><div class=""><button id="b">Go <b>x</b></button></div></div>'
                    '<div class="p2"><span id="s">s</span></div><table><tr id="r"><td>a</td><td id="c">v</td></tr></table>'
                    '<p id="t">a\tb</p><input id="v1" value="orig"><input id="v2"><input id="v3" type="text" value="t">'
                    '<script>document.getElementById("v1").value = "typed"</script>', encoding="utf-8")

    def run(*reads):
        body = ""
        for selector, attribute in reads:
            target = _classic_target("GetAttribute", "<html/>" + selector)
            body += (f'<ui:GetAttribute Attribute="{attribute}">{target}'
                     '<ui:GetAttribute.Result><OutArgument>[value]</OutArgument></ui:GetAttribute.Result></ui:GetAttribute>'
                     '<WriteLine Text="[value]"/>')
        code = _workflow(tmp_path, _open(page.as_uri(), body))
        assert "value = _web_get_attribute(" in code
        return _run_chromium(tmp_path, monkeypatch, code)

    ok = run(("<webctrl tag='BUTTON' id='b'/>", "aaname"), ("<webctrl tag='SPAN' id='s'/>", "parentclass"),
             ("<webctrl tag='TD' id='c'/>", "tableCol"), ("<webctrl tag='BUTTON' id='b'/>", "isleaf"))
    assert ok.returncode == 0, ok.stderr
    assert ok.stdout.splitlines() == ["Go x", "p2", "2", "0"]
    # 知見335: value は入力後の値ではなく属性の値、属性が無ければ空。
    value = run(("<webctrl tag='INPUT' id='v1'/>", "value"), ("<webctrl tag='INPUT' id='v2'/>", "value"))
    assert value.returncode == 0, value.stderr
    assert value.stdout.splitlines() == ["orig", ""]
    for read, message in ((("<webctrl tag='BUTTON' id='b'/>", "parentclass"), "an ancestor with an empty class"),
                          (("<webctrl tag='TR' id='r'/>", "tableRow"), "a table element that is not in a cell"),
                          (("<webctrl tag='P' id='t'/>", "innertext"), "text with a tab or carriage return"),
                          (("<webctrl tag='INPUT' id='v3'/>", "value"), "other than INPUT without a type attribute")):
        failed = run(read)
        assert failed.returncode != 0 and message in failed.stderr, failed.stderr[-500:]


def test_w2_existence_does_not_treat_ambiguous_page_as_not_found(tmp_path, monkeypatch):
    page = tmp_path / "duplicate.html"
    page.write_text("<title>Duplicate</title><button>OK</button>", encoding="utf-8")
    target = _classic_target("UiElementExists", "<html title='Duplicate'/><webctrl tag='BUTTON'/>", timeout=0)
    code = _workflow(tmp_path, _open(page.as_uri()) + _open(page.as_uri())
                     + f'<ui:UiElementExists Exists="[found]">{target}</ui:UiElementExists>')
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "matched 2 pages" in run.stderr


# 2026-12-01。実例の構造をもとに再構成。ライセンス未確認の原文は使用しない。
# Generic: https://github.com/dariiing/Flight-Finder-Automation/blob/bcfc74d2dfa4db1e625819ef8e50a280b52b52ed/Find%20flight.xaml
# Generic Result 確認: https://github.com/bogdanripa/Order-Food-Now/blob/c9946bbe2edc2114e797fe6bacbabf7a87cc4cb3/Pick%20Options.xaml
# Extract: https://github.com/DamiaNeoDon/RPA_Uipath/blob/8054f06f4c2e8c37bbaea5333e7394793cdb4686/VariablesInDescriptorsDynamicUnifiedTargets_/Main.xaml
def _w3_table_activity(*, limit="0", child="", tag="TABLE"):
    metadata = (
        "<extract-table get_columns_name='1' get_empty_columns='1' columns_name_source='Longest'>"
        "<column name='Product' attr='text'/><column name='Price' attr='text'/></extract-table>"
    )
    settings = (
        "<Table xmlns:xsi='http://www.w3.org/2001/XMLSchema-instance' Type='Table'>"
        "<Column xsi:type='DataColumn' ReferenceName='Product' ReferenceIdx='0' Name='Item'>"
        "<Format xsi:type='TextColumnFormat'/></Column>"
        "<Column xsi:type='DataColumn' ReferenceName='Price' ReferenceIdx='1' Name='Price'>"
        "<Format xsi:type='TextColumnFormat'/></Column></Table>"
    )
    return (
        f'<uix:NExtractData DataTable="[data]" AppendResults="False" LimitExtractionTo="Rows" MaximumResults="{limit}" '
        f'ExtractMetadata={quoteattr(metadata)} ExtractDataSettings={quoteattr(settings)}>'
        + _w2_target("uix", "NExtractData", f"<webctrl tag='{tag}' id='orders'/>")
        + child + "</uix:NExtractData>"
    )


def test_w3_extract_dictionary_rows_and_generic_attribute(tmp_path, monkeypatch):
    page = tmp_path / "orders.html"
    page.write_text(
        "<title>W3 Orders 42</title><p id='label'>Ready<span hidden>ignored</span></p>"
        "<table id='orders'><thead><tr><th>Product</th><th>Price</th></tr></thead>"
        "<tbody><tr><td>Tea</td><td>100</td></tr><tr><td>Coffee</td><td>200</td></tr></tbody></table>",
        encoding="utf-8",
    )
    title_selector = quoteattr("<html title='W3 Orders ??'/>")
    label_selector = quoteattr("<webctrl tag='P' id='label*'/>")
    generic = (
        '<uix:NGetAttributeGeneric x:TypeArguments="x:String" Attribute="visibleInnerText" Result="[label]">'
        '<uix:NGetAttributeGeneric.Target><uix:TargetAnchorable '
        f'ScopeSelectorArgument={title_selector} '
        f'FullSelectorArgument={label_selector}/>'
        '</uix:NGetAttributeGeneric.Target></uix:NGetAttributeGeneric>'
    )
    code = _workflow(tmp_path, _open(
        page.as_uri(), generic + '<WriteLine Text="[label]"/>' + _w3_table_activity() + '<WriteLine Text="[data]"/>',
    ))
    assert "label = _web_action(" in code
    assert "data = _web_extract_table(" in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    import ast
    label, data = run.stdout.splitlines()
    assert label == "Ready"
    assert ast.literal_eval(data) == [{"Item": "Tea", "Price": "100"}, {"Item": "Coffee", "Price": "200"}]


def test_w3_wildcards_match_whole_values_case_sensitively(tmp_path, monkeypatch):
    page = tmp_path / "wildcard.html"
    page.write_text("<title>Orders 42</title><button id='item42done'>OK</button>", encoding="utf-8")

    def exists(selector):
        target = _classic_target("UiElementExists", selector, timeout=0)
        return f'<ui:UiElementExists Exists="[found]">{target}</ui:UiElementExists><WriteLine Text="[found]"/>'

    root = "<html title='Orders ??'/>"
    by_url = quoteattr(page.as_uri().replace("wildcard.html", "wild?ard.*"))
    selectors = [
        root + "<webctrl tag='BUTTON' id='*42*'/>",
        f"<html url={by_url}/><webctrl id='*done'/>",
        "<html title='orders ??'/><webctrl id='item*'/>",
        "<html title='Orders ?'/><webctrl id='item*'/>",
        root + "<webctrl id='ITEM*'/>",
        root + "<webctrl id='*other*'/>",
    ]
    code = _workflow(tmp_path, _open(page.as_uri(), "".join(map(exists, selectors))))
    assert ".compile(" in code and "id*=" in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == ["True", "True", "False", "False", "False", "False"]


def test_w3_unconfirmed_extraction_generic_and_patterns_are_todo(tmp_path):
    generic = (
        '<uix:NGetAttributeGeneric x:TypeArguments="x:Int32" Attribute="visibleInnerText">'
        + _w2_target("uix", "NGetAttributeGeneric", "<webctrl tag='P'/>")
        + '<uix:NGetAttributeGeneric.Result><OutArgument>[value]</OutArgument></uix:NGetAttributeGeneric.Result>'
        '</uix:NGetAttributeGeneric>'
    )
    table = _w3_table_activity(limit="10", child='<uix:NExtractData.NextLink><uix:TargetAnchorable/></uix:NExtractData.NextLink>')
    code = _workflow(tmp_path, generic + table)
    assert "TypeArguments='x:Int32'" in code
    assert "NextLink, extraction limit" in code
    assert "_web_extract_table(" not in code
    assert not selector_text_to_playwright("<html title='A*'/><webctrl id='**'/>").expr
    assert not selector_text_to_playwright(r"<html title='A\*'/><webctrl id='a'/>").expr


def _w4_card(target, body="", *, options="", properties=""):
    return (
        f"<uix:NApplicationCard {options}>{properties}"
        f"<uix:NApplicationCard.TargetApp>{target}</uix:NApplicationCard.TargetApp>"
        "<uix:NApplicationCard.Body><ActivityAction><Sequence>"
        f"{body}</Sequence></ActivityAction></uix:NApplicationCard.Body>"
        "</uix:NApplicationCard>"
    )


def _w4_target_app(url, title):
    return f"<uix:TargetApp Selector={quoteattr(f'<html title={quoteattr(title)}/>')} Url={quoteattr(url)}/>"


@pytest.mark.parametrize(("close_mode", "reuse", "closed", "never_open"), [
    ("Always", True, True, False),
    ("Never", False, False, False),
    ("IfOpenedByAppBrowser", True, False, False),
    ("IfOpenedByAppBrowser", False, True, False),
    (None, False, True, False),
    (None, True, False, True),
])
def test_w4a_close_mode_leaves_unrelated_pages_open(tmp_path, monkeypatch, close_mode, reuse, closed, never_open):
    other = tmp_path / "other.html"
    other.write_text("<title>Other</title>", encoding="utf-8")
    page = tmp_path / "demo.html"
    page.write_text("<title>Demo</title><p>reached</p>", encoding="utf-8")
    options = f'CloseMode="{close_mode}"' if close_mode else ""
    if never_open:
        options += ' OpenMode="Never"'
    target = _classic_target("GetText", "<html/><webctrl tag='P'/>")
    card = _w4_card(
        _w4_target_app(page.as_uri(), "Demo"),
        f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>',
        options=options,
    )
    code = _workflow(tmp_path, _open(other.as_uri()) + (_open(page.as_uri()) if reuse else "") + card)
    assert "# TODO: Modern Use Browser" not in code
    can_close = not never_open and close_mode != "Never"
    assert ("CloseMode closes only the bound tab after successful completion" in code) is can_close
    run = _run_chromium(tmp_path, monkeypatch, code, entry=(
        "Web(); print(','.join(sorted(p.title() for p in _web_contexts[0].pages)))"
    ))
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == ["reached", "Other" if closed else "Demo,Other"]


def test_w4a_property_elements_and_runtime_vb_url(tmp_path, monkeypatch):
    page = tmp_path / "dynamic.html"
    page.write_text("<title>Dynamic</title>", encoding="utf-8")
    target = (
        '<uix:TargetApp Selector="&lt;html title=\'Dynamic\'/&gt;">'
        '<uix:TargetApp.Url><InArgument x:TypeArguments="x:String">[launchUrl]'
        '</InArgument></uix:TargetApp.Url></uix:TargetApp>'
    )
    properties = (
        '<uix:NApplicationCard.OpenMode><InArgument x:TypeArguments="uix:NAppOpenMode">'
        '<CSharpValue>UiPath.UIAutomationNext.Enums.NAppOpenMode.Always</CSharpValue>'
        '</InArgument></uix:NApplicationCard.OpenMode>'
        '<uix:NApplicationCard.CloseMode><InArgument x:TypeArguments="uix:NAppCloseMode">'
        '<Literal Value="Never"/></InArgument></uix:NApplicationCard.CloseMode>'
    )
    set_url = (
        '<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[launchUrl]</OutArgument></Assign.To>'
        f'<Assign.Value><InArgument x:TypeArguments="x:String">{page.as_uri()}</InArgument></Assign.Value></Assign>'
    )
    code = _workflow(tmp_path, set_url + _w4_card(target, properties=properties))
    assert "with _web_scope(_web_open(_vb_cstr(launchUrl), None)):" in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web(); print(_web_current().title())")
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "Dynamic"


def test_w4a_dynamic_enum_is_todo(tmp_path):
    prop = (
        '<uix:NApplicationCard.OpenMode><InArgument>[chosenMode]</InArgument>'
        '</uix:NApplicationCard.OpenMode>'
    )
    code = _workflow(tmp_path, _w4_card(_w4_target_app("https://example.test/", "Demo"), properties=prop))
    assert "requires a supported OpenMode" in code
    assert "with _web_scope(" not in code


@pytest.mark.parametrize(("mode", "card_mode"), [
    ("DebuggerApi", None), ("HardwareEvents", None), ("Simulate", None),
    ("SameAsCard", "Simulate"), (None, "DebuggerApi"), (None, "Simulate"),
])
def test_w4b_web_input_changes_dom(tmp_path, monkeypatch, mode, card_mode):
    simulate = mode == "Simulate" or card_mode == "Simulate"
    debugger_api = mode == "DebuggerApi" or card_mode == "DebuggerApi"
    page = tmp_path / "inputs.html"
    page.write_text("""
        <title>Inputs</title>
        <button id="button" onclick="document.querySelector('#status').textContent = 'clicked'">Click</button>
        <input id="text" value="pre"
          oninput="document.querySelector('#status').textContent += ':' + this.value"
          onkeydown="if (event.key === 'Tab' && event.ctrlKey && event.shiftKey) {
            event.preventDefault(); document.querySelector('#status').textContent += ':ctrl-shift-tab';
          }">
        <p id="status"></p>
    """, encoding="utf-8")
    click = _w2_target("uix", "NClick", "<webctrl tag='BUTTON' id='button'/>")
    typing = _w2_target("uix", "NTypeInto", "<webctrl tag='INPUT' id='text'/>")
    shortcut = _w2_target("uix", "NKeyboardShortcuts", "<webctrl tag='INPUT' id='text'/>")
    options = 'CloseMode="Never"' + (f' InteractionMode="{card_mode}"' if card_mode else "")
    activity_mode = f' InteractionMode="{mode}"' if mode else ""
    empty_field = ' EmptyFieldMode="None"' if not simulate else ""
    shortcut_mode = "" if card_mode == "DebuggerApi" else ' InteractionMode="DebuggerApi"'
    body = (
        f'<uix:NClick{activity_mode}>{click}</uix:NClick>'
        f'<uix:NTypeInto{activity_mode}{empty_field} Text="abc">{typing}</uix:NTypeInto>'
        f'<uix:NKeyboardShortcuts{shortcut_mode} Shortcuts="[d(hk)][d(ctrl)d(shift)][k(tab)][u(shift)u(ctrl)][u(hk)]">'
        f'{shortcut}</uix:NKeyboardShortcuts>'
    )
    code = _workflow(tmp_path, _w4_card(_w4_target_app(page.as_uri(), "Inputs"), body, options=options))
    assert ("'dispatch_event', type=\"click\"" in code) is simulate
    assert ("simulate=True, events=True" in code) is simulate
    assert ("without physical mouse or keyboard input" in code) is (mode == "HardwareEvents")
    assert ("replays UiPath's keydown/input/change events" in code) is simulate
    assert ("per-character Playwright events" in code) is debugger_api
    assert "'press', key='Control+Shift+Tab'" in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry=(
        'Web(); print(_web_current().locator("#status").inner_text()); '
        'print(_web_current().locator("#text").input_value())'
    ))
    assert run.returncode == 0, run.stderr
    # 知見311: Simulate は 1 文字ずつ input を送り、既存の値を置き換える。
    # 知見312: ClickBeforeMode を省くとクリックしてから入力するので、カーソルは値の末尾になる。
    status = "clicked:a:ab:abc" if simulate else "clicked:prea:preab:preabc"
    assert run.stdout.splitlines() == [f"{status}:ctrl-shift-tab", "abc" if simulate else "preabc"]


def test_w4b_unresolved_inheritance_and_simulate_hotkeys_are_todo(tmp_path):
    click = _w2_target("uix", "NClick", "<webctrl tag='BUTTON'/>")
    keys = _w2_target("uix", "NKeyboardShortcuts", "<webctrl tag='INPUT'/>")
    code = _workflow(tmp_path, (
        f'<uix:NClick InteractionMode="SameAsCard">{click}</uix:NClick>'
        f'<uix:NKeyboardShortcuts InteractionMode="Simulate" Shortcuts="[d(hk)][k(enter)][u(hk)]">'
        f'{keys}</uix:NKeyboardShortcuts>'
    ))
    assert "SameAsCard requires a literal card InteractionMode" in code
    assert "Simulate hotkey semantics are unconfirmed" in code


def test_w4b_card_without_mode_and_simulate_preserve_text_convert(tmp_path):
    """知見311: 入力方式の無い Use Browser は trusted の入力、Simulate は EmptyFieldMode=None でも置き換える。"""
    target = _w4_target_app("https://example.test/", "Demo")
    typing = _w2_target("uix", "NTypeInto", "<webctrl tag='INPUT'/>")
    body = f'<uix:NTypeInto Text="abc">{typing}</uix:NTypeInto>'
    preserve = f'<uix:NTypeInto Text="abc" EmptyFieldMode="None">{typing}</uix:NTypeInto>'
    code = _workflow(tmp_path, _w4_card(target, body) + _w4_card(
        target, preserve, options='InteractionMode="Simulate"',
    ))
    assert "uses the Use Browser default input" in code
    assert code.count("_web_type_into(lambda") == 2
    assert "# TODO" not in code


def test_w4a_body_exception_keeps_bound_tab_open(tmp_path, monkeypatch):
    page = tmp_path / "exception.html"
    page.write_text("<title>Exception</title>", encoding="utf-8")
    missing = _classic_target("Click", "<html/><webctrl tag='BUTTON' id='missing'/>", timeout=1)
    code = _workflow(tmp_path, _w4_card(
        _w4_target_app(page.as_uri(), "Exception"),
        f"<ui:Click>{missing}</ui:Click>",
        options='OpenMode="Always" CloseMode="Always"',
    ))
    run = _run_chromium(tmp_path, monkeypatch, code, entry="""from playwright.sync_api import TimeoutError
try:
    Web()
except TimeoutError:
    assert not _web_scopes
    print(_web_current().title())
else:
    raise AssertionError("Missing target was clicked")
""")
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "Exception"


@pytest.mark.parametrize(("indirect", "activity"), [
    (False, "Click"), (True, "Click"), (False, "UiElementExists"), (True, "UiElementExists"),
    (False, "CheckState"), (True, "CheckState"),
])
def test_w4c_parentid_agrees_or_raises_before_using_result(tmp_path, monkeypatch, indirect, activity):
    page = tmp_path / "parent.html"
    button = '<button onclick="document.title = \'clicked\'">OK</button>'
    candidates = button + (f"<section>{button}</section>" if indirect else "")
    page.write_text(f'<title>Demo</title><main id="box">{candidates}</main>', encoding="utf-8")
    selector = "<webctrl tag='BUTTON' parentid='box'/>"
    target = _classic_target(activity, "<html/>" + selector)
    if activity == "CheckState":
        body = _w2_state("Demo", selector, "found", visibility="Interactive")
    elif activity == "Click":
        body = f"<ui:Click>{target}</ui:Click>"
    else:
        body = f'<ui:UiElementExists Exists="[present]">{target}</ui:UiElementExists><WriteLine Text="[present]"/>'
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    assert "_web_parent_selector('button', 'box')" in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="""try:
    Web()
except Exception as error:
    print(error)
print(_web_current().title())
""")
    assert run.returncode == 0, run.stderr
    if indirect:
        assert "direct parent and nearest ID ancestor disagree" in run.stdout
        assert run.stdout.splitlines()[-1] == "Demo"
        assert not {"True", "found: yes", "found: no"}.intersection(run.stdout.splitlines())
    else:
        expected = {"Click": ["clicked"], "UiElementExists": ["True", "Demo"], "CheckState": ["found: yes", "Demo"]}
        assert run.stdout.splitlines() == expected[activity]


@pytest.mark.parametrize(("markup", "selector_type", "expected"), [
    ('<input id="field" type="text" value="original">', "text", "changed"),
    ('<input id="field" value="original">', "text", "missing"),
    ('<input id="field" type="Text" value="original">', "text", "missing"),
    ('<input id="field" value="original">', "", "changed"),
    ('<input id="field" type="" value="original">', "", "changed"),
    ('<input id="field" type="text" value="original">', "", "missing"),
])
def test_type_matches_the_html_attribute_case_sensitively(tmp_path, monkeypatch, markup, selector_type, expected):
    """知見304(UiPath 実機): `type` は HTML 属性の値を大文字小文字を区別して比べる。
    属性の無い要素は `type=''` に一致し、`type='text'` には一致しない(DOM プロパティは見ない)。"""
    page = tmp_path / "type.html"
    page.write_text(f"<title>Demo</title>{markup}", encoding="utf-8")
    selector = f"<webctrl tag='INPUT' type='{selector_type}' id='field'/>"
    target = _classic_target("TypeInto", "<html/>" + selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:TypeInto Text="changed">{target}</ui:TypeInto>'))
    run = _run_chromium(tmp_path, monkeypatch, code, entry="""try:
    Web()
except Exception as error:
    print(type(error).__name__)
print(_web_current().locator('#field').input_value())
""")
    assert run.returncode == 0, run.stderr
    lines = run.stdout.strip().splitlines()
    if expected == "missing":
        assert lines[-1] == "original" and len(lines) == 2
    else:
        # Classic の Type Into は既定(EmptyField=False)で既存の値を消さない。
        assert len(lines) == 1 and "changed" in lines[0]


def test_partial_webctrl_selector_targets_enclosing_browser_page(tmp_path, monkeypatch):
    """Classic のコンテナ内の部分セレクタ(`<html>` 無し)は、囲むブラウザーのページを対象にする。
    以前はデスクトップ扱いで「対応する属性が無い」TODO になっていた。"""
    page = tmp_path / "partial.html"
    page.write_text(
        '<title>Partial</title><input id="q"><button id="go" '
        'onclick="document.title = document.querySelector(\'#q\').value">Go</button>',
        encoding="utf-8",
    )
    field = _classic_target("TypeInto", "<webctrl id='q' tag='INPUT' />")
    button = _classic_target("Click", "<webctrl id='go' tag='BUTTON' />")
    code = _workflow(tmp_path, _open(page.as_uri(),
        f'<ui:TypeInto Text="typed">{field}</ui:TypeInto><ui:Click>{button}</ui:Click>'))
    assert "use_scope=True" in code
    assert "no mappable attributes" not in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().title())")
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "typed"


def _w4_full_target(activity, full, scope=None):
    scope_attr = f" ScopeSelectorArgument={quoteattr(scope)}" if scope is not None else ""
    return (
        f'<uix:{activity}.Target><uix:TargetAnchorable FullSelectorArgument={quoteattr(full)}'
        f'{scope_attr}/></uix:{activity}.Target>'
    )


@pytest.mark.parametrize("style", ["literal", "format", "plus", "ampersand"])
def test_w4d_full_selector_targets_its_own_page(tmp_path, monkeypatch, style):
    from html import escape

    current, other = tmp_path / "current.html", tmp_path / "other.html"
    current.write_text("<title>Current</title><button onclick='document.title = \"wrong\"'>Wrong</button>")
    value = r'Control \ name [x] É'
    other.write_text(
        f'<title>Other</title><button id="{escape(value, quote=True)}" '
        f'onclick="document.title = \'clicked\'">Correct</button>'
        '<button onclick="document.title = \'wrong\'">Other</button>',
        encoding="utf-8",
    )
    root = "<html title='Other'/>"
    scope = None
    if style == "format":
        full = f'[String.Format("{root}<webctrl tag=\'BUTTON\' id=\'{{0}}\'/>", selected)]'
    elif style in ("plus", "ampersand"):
        op = "+" if style == "plus" else "&"
        full = f'["<webctrl tag=\'BUTTON\' id=\'" {op} selected {op} "\'/>"]'
        scope = root
    else:
        full = root + "<webctrl tag='BUTTON' id='" + escape(value, quote=True) + "'/>"
    target = _w4_full_target("NClick", full, scope)
    body = f'<uix:NClick InteractionMode="DebuggerApi">{target}</uix:NClick>'
    code = _workflow(tmp_path, _open(other.as_uri()) + _w4_card(
        _w4_target_app(current.as_uri(), "Current"), body, options='OpenMode="Always" CloseMode="Never"',
    ))
    assert "_web_select('Other'" in code
    assert ("_web_css_string(_web_values[0])" in code) is (style != "literal")
    assert ("_vb_add(_vb_add(" in code) is (style == "plus")
    run = _run_chromium(tmp_path, monkeypatch, f"selected = {value!r}\n" + code, entry=(
        "Web(); print(','.join(sorted(p.title() for p in _web_contexts[0].pages)))"
    ))
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "Current,clicked"


@pytest.mark.parametrize("expression", [
    """[String.Format("<webctrl {0}='field' tag='INPUT'/>", variable)]""",
    """[String.Format("<webctrl tag='{0}'/>", variable)]""",
    """[String.Format("<webctrl id='{0:000}' tag='INPUT'/>", variable)]""",
    """[GetSelector(variable)]""",
])
def test_w4d_unconfirmed_dynamic_selector_shapes_stay_todo(tmp_path, expression):
    target = _w4_full_target("NClick", expression, "<html title='Demo'/>")
    code = _workflow(tmp_path, f'<uix:NClick InteractionMode="DebuggerApi">{target}</uix:NClick>')
    assert "# TODO: Click" in code
    assert "_web_click(lambda" not in code


def test_classic_dynamic_web_selector_with_aaname(tmp_path, monkeypatch):
    """知見322(実機 run 27): Classic の String.Format・連結のセレクタも値を差し込み、
    aaname は前後の空白を含めて完全一致で照合する。値の * は変換では例外にする。"""
    page = tmp_path / "dyn.html"
    page.write_text("""<title>p27</title><div id="d1">      INV123        </div><button>@alice</button>
      <table><tr><td>   A1   </td><td>     VIN9     </td></tr><tr><td>A2</td><td>     VIN8     </td></tr></table>""",
                    encoding="utf-8")
    q = chr(34)

    def exists(value, expression):
        assign = (f'<Assign><Assign.To><OutArgument x:TypeArguments="x:String">[v]</OutArgument></Assign.To>'
                  f'<Assign.Value><InArgument x:TypeArguments="x:String">[{q}{value}{q}]</InArgument>'
                  '</Assign.Value></Assign>')
        target = _classic_target("UiElementExists", f"[{expression}]", timeout=0)
        return (f'{assign}<ui:UiElementExists Exists="[found]">{target}</ui:UiElementExists>'
                '<WriteLine Text="[found]"/>')

    def refused(value):
        return (f'<TryCatch><TryCatch.Try>{exists(value, pad)}</TryCatch.Try><TryCatch.Catches>'
                '<Catch x:TypeArguments="s:Exception" xmlns:s="clr-namespace:System;assembly=mscorlib">'
                '<ActivityAction x:TypeArguments="s:Exception"><ActivityAction.Argument>'
                '<DelegateInArgument x:TypeArguments="s:Exception" Name="ex"/></ActivityAction.Argument>'
                '<WriteLine Text="[ex.Message]"/></ActivityAction></Catch></TryCatch.Catches></TryCatch>')

    pad = f"String.Format({q}<webctrl aaname='      {{0}}        ' tag='DIV' />{q}, v)"
    bare = f"String.Format({q}<webctrl aaname='{{0}}' tag='DIV' />{q}, v)"
    concat = f"{q}<webctrl aaname='{q} + v + {q}' tag='BUTTON' />{q}"
    cell = f"String.Format({q}<webctrl aaname='     {{0}}     ' tableCol='2' tableRow='1' idx='1' />{q}, v)"
    body = "".join([
        exists("INV123", pad), exists("INV123", bare), exists("@alice", concat), exists("@bob", concat),
        exists("VIN9", cell), exists("VIN8", cell),
        *(refused(value) for value in ("INV*", "")),
    ])
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    assert "# TODO" not in code.split("def Web")[1]
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == [
        "True", "False", "True", "False", "True", "False",
        "Unsupported XML or wildcard character in dynamic Web selector value",
        "Empty value in dynamic Web selector is unconfirmed",
    ]


def test_classic_dynamic_table_row_and_title_wildcard(tmp_path, monkeypatch):
    """知見324(実機 run 29): String.Format の Int32 を差し込んだ tableRow は文字列として照合し
    (0・-1・02・範囲外は見つからない)、title の「変数 + *」は変数の値で始まるタイトルに一致する。"""
    page = tmp_path / "p29.html"
    page.write_text("""<title>p29 dyn</title><table id="t"><tr><td>A1</td><td>B1</td></tr>
      <tr><td>A2</td><td>B2</td></tr><tr><td>A3</td><td>B3</td></tr></table><div id="d1">D1</div>""",
                    encoding="utf-8")
    q = chr(34)

    def assign(name, value):
        return (f'<Assign><Assign.To><OutArgument>[{name}]</OutArgument></Assign.To>'
                f'<Assign.Value><InArgument>[{value}]</InArgument></Assign.Value></Assign>')

    def guarded(inner):
        return (f'<TryCatch><TryCatch.Try><Sequence>{inner}</Sequence></TryCatch.Try><TryCatch.Catches>'
                '<Catch x:TypeArguments="s:Exception" xmlns:s="clr-namespace:System;assembly=mscorlib">'
                '<ActivityAction x:TypeArguments="s:Exception"><ActivityAction.Argument>'
                '<DelegateInArgument x:TypeArguments="s:Exception" Name="ex"/></ActivityAction.Argument>'
                '<WriteLine Text="[ex.Message]"/></ActivityAction></Catch></TryCatch.Catches></TryCatch>')

    def text(expression):
        target = _classic_target("GetValue", f"[{expression}]", timeout=0)
        return guarded(f'<ui:GetValue>{target}<ui:GetValue.Value><OutArgument>[t]</OutArgument>'
                       '</ui:GetValue.Value></ui:GetValue><WriteLine Text="[t]"/>')

    def exists(expression):
        target = _classic_target("UiElementExists", f"[{expression}]", timeout=0)
        return guarded(f'<ui:UiElementExists Exists="[found]">{target}</ui:UiElementExists><WriteLine Text="[found]"/>')

    row = f"String.Format({q}<webctrl id='t' tag='TABLE' /><webctrl tableRow='{{0}}' tag='TD' tableCol='1' />{q}, n)"
    row_text = f"{q}<webctrl id='t' tag='TABLE' /><webctrl tableRow='{q} + v + {q}' tag='TD' tableCol='1' />{q}"
    title = f"{q}<html title='{q} + v + {q}*' /><webctrl id='d1' tag='DIV' />{q}"
    body = "".join([
        *(assign("n", n) + text(row) for n in ("2", "3", "0", "-1", "9")),
        assign("n", "0") + exists(row),
        *(assign("v", f"{q}{v}{q}") + text(row_text) for v in ("2", "02", " 2")),
        assign("v", f"{q}p29{q}") + text(title),
        *(assign("v", f"{q}{v}{q}") + exists(title) for v in ("p29", "P29", "zz", "p2.", "p2*", "p29\\", "")),
    ])
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    assert "# TODO" not in code.split("def Web")[1]
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    lines = [line.split(":")[0] for line in run.stdout.splitlines() if line and not line.startswith((" ", "Call log"))]
    missing = "Locator.wait_for"
    assert lines == [
        "A2", "A3", missing, missing, missing, "False", "A2", missing,
        "Unconfirmed tableRow or tableCol value in dynamic Web selector",
        "D1", "True", "False", "False", "False",  # p2. の . は文字どおり
        "Unsupported XML or wildcard character in dynamic Web selector value",
        "Backslash in a dynamic Web title with wildcards is unconfirmed",
        # 空の title は UiPath では title='*' として一致した(失敗する側に倒す)
        "Empty value in dynamic Web selector is unconfirmed",
    ]


@pytest.mark.parametrize("with_scroll", [False, True])
def test_w4d_property_arguments_and_scroll_to_web_element(tmp_path, monkeypatch, with_scroll):
    current, destination = tmp_path / "current.html", tmp_path / "destination.html"
    current.write_text("<title>Current</title>")
    destination.write_text("""
        <title>Destination</title><div style="height: 2400px"></div>
        <select id="choice" onkeydown="if(event.key==='Enter') document.title = this.value">
          <option>First</option><option>Second</option>
        </select>
    """, encoding="utf-8")
    nav = (
        "<uix:NGoToUrl><uix:NGoToUrl.Url><InArgument>[destination]</InArgument>"
        "</uix:NGoToUrl.Url></uix:NGoToUrl>"
    )
    selector = "<html title='Destination'/><webctrl tag='SELECT' id='choice'/>"
    scroll = (
        '<uix:NMouseScroll InteractionMode="HardwareEvents" Direction="Up" MovementUnits="10" ActivityExtra="x">'
        "<uix:NMouseScroll.VerifyOptions/>"
        + _w4_full_target("NMouseScroll", selector).replace(" FullSelectorArgument=", ' MainExtra="x" FullSelectorArgument=')
        + "<uix:NMouseScroll.SearchedElement><uix:SearchedElement>"
        + _w4_full_target("SearchedElement", selector).replace(" FullSelectorArgument=", ' SearchExtra="x" FullSelectorArgument=')
        + "<uix:SearchedElement.Timeout><InArgument/></uix:SearchedElement.Timeout>"
        "</uix:SearchedElement></uix:NMouseScroll.SearchedElement></uix:NMouseScroll>"
    )
    select = (
        "<uix:NSelectItem><uix:NSelectItem.Item><InArgument>[choice]</InArgument></uix:NSelectItem.Item>"
        + _w4_full_target("NSelectItem", selector) + "</uix:NSelectItem>"
    )
    keys = (
        '<uix:NKeyboardShortcuts InteractionMode="DebuggerApi"><uix:NKeyboardShortcuts.Shortcuts>'
        '<InArgument>["[d(hk)][k(enter)][u(hk)]"]</InArgument></uix:NKeyboardShortcuts.Shortcuts>'
        + _w4_full_target("NKeyboardShortcuts", selector) + "</uix:NKeyboardShortcuts>"
    )
    code = _workflow(tmp_path, _open(current.as_uri(), nav + (scroll if with_scroll else "") + select + keys))
    assert ("'scroll_into_view_if_needed'" in code) is with_scroll
    if with_scroll:
        assert "can scroll against Direction" in code
        assert "VerifyOptions (execution verification)" in code
        assert "ignored: ActivityExtra, MainExtra" in code
        assert "ignored: SearchExtra" in code
    assert "_web_current().goto(_vb_cstr(destination))" in code
    assert "label=_vb_cstr(choice)" in code
    assert "'press', key='Enter'" in code
    prefix = f"destination = {destination.as_uri()!r}\nchoice = 'Second'\n"
    run = _run_chromium(tmp_path, monkeypatch, prefix + code, entry="""original_action = _web_action
def _web_action(find, method, **options):
    if method == "select_option":
        print(_web_current().evaluate("scrollY > 0"))
    return original_action(find, method, **options)
Web()
print(_web_current().title())
""")
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == [str(with_scroll), "Second"]


@pytest.mark.parametrize("selected", ["Sub*", "Sub?", "'", '"', "&amp;", "<", ">", "\n", "\r"])
def test_w4d_selector_rejects_xml_and_wildcard_characters_before_lookup(tmp_path, monkeypatch, selected):
    page = tmp_path / "ambiguous.html"
    page.write_text(
        '<title>Untouched</title><button id="&amp;amp;" onclick="document.title = \'wrong\'">A</button>'
        '<button id="&amp;" onclick="document.title = \'wrong\'">B</button>',
        encoding="utf-8",
    )
    full = """[String.Format("<webctrl tag='BUTTON' id='{0}'/>", selected)]"""
    target = _w4_full_target("NClick", full, "<html/>")
    code = _workflow(tmp_path, _open(page.as_uri(), f'<uix:NClick InteractionMode="DebuggerApi">{target}</uix:NClick>'))
    run = _run_chromium(tmp_path, monkeypatch, f"selected = {selected!r}\n" + code, entry="""try:
    Web()
except ValueError as error:
    print(error)
print(_web_current().title())
""")
    assert run.returncode == 0, run.stderr
    assert run.stdout.splitlines() == [
        "Unsupported XML or wildcard character in dynamic Web selector value", "Untouched",
    ]


def test_w4d_dynamic_page_condition_rejects_wildcards_during_existence_check(tmp_path, monkeypatch):
    page = tmp_path / "exists.html"
    page.write_text('<title>Submit</title><button>Click</button>', encoding="utf-8")
    target = _w4_full_target(
        "NCheckState", """[String.Format("<html title='{0}'/><webctrl tag='BUTTON'/>", selected)]""",
    )
    body = (
        '<uix:NCheckState Timeout="0">' + target
        + '<uix:NCheckState.IfExists><WriteLine Text="yes"/></uix:NCheckState.IfExists>'
        '<uix:NCheckState.IfNotExists><WriteLine Text="no"/></uix:NCheckState.IfNotExists></uix:NCheckState>'
    )
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    run = _run_chromium(tmp_path, monkeypatch, 'selected = "Sub*"\n' + code)
    assert run.returncode != 0
    assert "Unsupported XML or wildcard character" in run.stderr
    assert run.stdout == ""


@pytest.mark.parametrize(("style", "selected", "message"), [
    ("plus", 5, "could not convert string to float"),
    ("format", 5.25, ".NET formatting and array expansion are unsupported"),
    ("format", ["field"], ".NET formatting and array expansion are unsupported"),
])
def test_w4d_selector_uses_vb_plus_and_checks_format_argument_type(tmp_path, monkeypatch, style, selected, message):
    page = tmp_path / "types.html"
    page.write_text('<title>Types</title><button id="5">Test</button>', encoding="utf-8")
    full = (
        """["<webctrl tag='BUTTON' id='" + selected + "'/>"]""" if style == "plus"
        else """[String.Format("<webctrl tag='BUTTON' id='{0}'/>", selected)]"""
    )
    target = _w4_full_target("NClick", full, "<html/>")
    code = _workflow(tmp_path, _open(page.as_uri(), f'<uix:NClick InteractionMode="DebuggerApi">{target}</uix:NClick>'))
    run = _run_chromium(tmp_path, monkeypatch, f"selected = {selected!r}\n" + code)
    assert run.returncode != 0
    assert message in run.stderr
    if style == "format":
        assert "UserWarning" in run.stderr


def test_w4d_literal_in_argument_keeps_brackets(tmp_path):
    body = (
        '<uix:NGoToUrl><uix:NGoToUrl.Url><InArgument x:TypeArguments="x:String">'
        '<Literal x:TypeArguments="x:String" Value="[abc]"/>'
        '</InArgument></uix:NGoToUrl.Url></uix:NGoToUrl>'
    )
    code = _workflow(tmp_path, body)
    assert "_web_current().goto(_vb_cstr('[abc]'))" in code


@pytest.mark.parametrize(("activity", "argument", "todo"), [
    ("NSelectItem", '<uix:NSelectItem.Item><InArgument>[value]</InArgument></uix:NSelectItem.Item>',
     'Select Item with unsupported Modern options (Item property element)'),
    ("NSetText", '<uix:NSetText.Text><InArgument>[value]</InArgument></uix:NSetText.Text>',
     'Set Text with unsupported Modern options (Text property element)'),
    ("NKeyboardShortcuts", '', 'Keyboard Shortcuts with unsupported Modern options (Shortcuts format)'),
])
def test_w4d_desktop_argument_generated_output_matches_pre_w4cd(tmp_path, activity, argument, todo):
    # Snapshot of the generated function at 8df9d31 (4903de2~1).
    options = ' Shortcuts="[&quot;[d(hk)][k(enter)][u(hk)]&quot;]"' if not argument else ""
    target = _w4_full_target(activity, "<wnd cls='Edit'/>", "<wnd app='notepad.exe'/>")
    code = _workflow(tmp_path, f"<uix:{activity}{options}>{argument}{target}</uix:{activity}>")
    assert code.strip() == (
        "def Web():\n"
        "    # NOTE: Modern target — FuzzySelector/Image fallback (SearchSteps=(not set)) not reproduced; strict selector only\n"
        f"    # TODO: {todo}\n"
        "    pass"
    )


@pytest.mark.parametrize("parentid", [False, True])
def test_w4c_parentid_existence_does_not_silently_skip_open_shadow_dom(tmp_path, monkeypatch, parentid):
    page = tmp_path / "shadow.html"
    page.write_text("""
        <div id="host"></div>
        <script>
        document.getElementById("host").attachShadow({mode: "open"}).innerHTML =
            '<main id="box"><button>Button</button></main>';
        </script>
    """, encoding="utf-8")
    attr = " parentid='box'" if parentid else ""
    target = _classic_target("UiElementExists", f"<html/><webctrl tag='BUTTON'{attr}/>")
    body = f'<ui:UiElementExists Exists="[present]">{target}</ui:UiElementExists><WriteLine Text="[present]"/>'
    run = _run_chromium(tmp_path, monkeypatch, _workflow(tmp_path, _open(page.as_uri(), body)))
    if parentid:
        assert run.returncode != 0
        assert "open shadow root may contain additional candidates" in run.stderr
        assert run.stdout == ""
    else:
        assert run.returncode == 0, run.stderr
        assert run.stdout.strip() == "True"


def test_classic_send_hotkey_to_partial_web_selector(tmp_path, monkeypatch):
    """Classic の SendHotkey も Web セレクタなら Playwright で送る(以前は Modern だけ)。"""
    page = tmp_path / "hotkey.html"
    page.write_text(
        '<title>Keys</title><input id="q" onkeydown="if (event.key === \'Enter\') '
        'document.title = \'entered:\' + this.value">',
        encoding="utf-8",
    )
    field = _classic_target("TypeInto", "<webctrl id='q' tag='INPUT' />")
    hotkey = _classic_target("SendHotkey", "<webctrl id='q' tag='INPUT' />")
    code = _workflow(tmp_path, _open(page.as_uri(),
        f'<ui:TypeInto Text="abc">{field}</ui:TypeInto>'
        f'<ui:SendHotkey Key="enter" KeyModifiers="None" Activate="True" ClickBeforeTyping="False" '
        f'EmptyField="False" SendWindowMessages="False" DelayBefore="100">{hotkey}</ui:SendHotkey>'))
    assert "key='Enter'" in code
    assert "no mappable attributes" not in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().title())")
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "entered:abc"


def test_ui_browser_variable_binds_open_attach_and_close(tmp_path, monkeypatch):
    """UiBrowser 変数(Browser 型)は 1 つのタブ = Page。Open Browser の出力で受け取り、
    Attach Browser の入力・Navigate To・Close Tab の Browser で同じタブを指す。"""
    first = tmp_path / "first.html"
    first.write_text('<title>First</title><input id="q">', encoding="utf-8")
    second = tmp_path / "second.html"
    second.write_text("<title>Second</title>", encoding="utf-8")
    field = _classic_target("TypeInto", "<webctrl id='q' tag='INPUT' />")
    path = tmp_path / "Web.xaml"
    path.write_text(
        '<Activity x:Class="Web" xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'xmlns:ui="http://schemas.uipath.com/workflow/activities">'
        '<Sequence><Sequence.Variables>'
        '<Variable x:TypeArguments="ui:Browser" Name="b" /><Variable x:TypeArguments="ui:Browser" Name="b2" />'
        '</Sequence.Variables>'
        f'<ui:OpenBrowser Url={quoteattr(first.as_uri())} UiBrowser="[b]"><ui:OpenBrowser.Body><ActivityAction>'
        '<Sequence /></ActivityAction></ui:OpenBrowser.Body></ui:OpenBrowser>'
        '<ui:BrowserScope Browser="[b]" UiBrowser="[b2]"><ui:BrowserScope.Body><ActivityAction><Sequence>'
        f'<ui:TypeInto Text="kept">{field}</ui:TypeInto>'
        '</Sequence></ActivityAction></ui:BrowserScope.Body></ui:BrowserScope>'
        '<WriteLine Text="[b2.Equals(b).ToString]" />'
        f'<ui:NavigateTo Browser="[b]" Url={quoteattr(second.as_uri())} />'
        '<ui:CloseTab Browser="[b]" />'
        '<TryCatch><TryCatch.Try>'
        f'<ui:NavigateTo Browser="[b]" Url={quoteattr(second.as_uri())} />'
        '</TryCatch.Try><TryCatch.Catches><Catch x:TypeArguments="s:Exception" '
        'xmlns:s="clr-namespace:System;assembly=mscorlib"><ActivityAction x:TypeArguments="s:Exception">'
        '<ActivityAction.Argument><DelegateInArgument x:TypeArguments="s:Exception" Name="ex" />'
        '</ActivityAction.Argument><WriteLine Text="[ex.Message]" /></ActivityAction></Catch>'
        '</TryCatch.Catches></TryCatch>'
        '</Sequence></Activity>', encoding="utf-8",
    )
    code = generate_python(parse_workflow_file(path))
    compile(code, str(path), "exec")
    assert "UiBrowser" not in "\n".join(l for l in code.splitlines() if l.strip().startswith("# TODO"))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip().splitlines() == ["True", "UiBrowser variable does not refer to an open page"]


def test_partial_webctrl_selector_outside_browser_scope_is_refused(tmp_path):
    """部分セレクタは Attach/Open Browser の中だけで有効。外やデスクトップのスコープの中では
    開いているページを勝手に使わず TODO にする(独立レビューの指摘)。"""
    click = _classic_target("Click", "<webctrl id='ok' tag='BUTTON' />")
    path = tmp_path / "Web.xaml"
    path.write_text(
        '<Activity x:Class="Web" xmlns="http://schemas.microsoft.com/netfx/2009/xaml/activities" '
        'xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml" '
        'xmlns:ui="http://schemas.uipath.com/workflow/activities"><Sequence>'
        f'<ui:Click>{click}</ui:Click>'
        "<ui:BrowserScope Selector=\"&lt;html title='A' /&gt;\"><ui:BrowserScope.Body><ActivityAction><Sequence>"
        "<ui:WindowScope Selector=\"&lt;wnd app='notepad.exe' /&gt;\"><ui:WindowScope.Body><ActivityAction>"
        f'<Sequence><ui:Click>{click}</ui:Click></Sequence>'
        '</ActivityAction></ui:WindowScope.Body></ui:WindowScope>'
        '</Sequence></ActivityAction></ui:BrowserScope.Body></ui:BrowserScope>'
        '</Sequence></Activity>', encoding="utf-8",
    )
    code = generate_python(parse_workflow_file(path))
    compile(code, str(path), "exec")
    assert code.count("partial Web selector outside Attach Browser / Open Browser") == 2
    assert "_web_click(lambda" not in code


@pytest.mark.parametrize("value, simulated", [("True", True), ("False", False)])
def test_classic_simulate_click_uses_dom_click(tmp_path, monkeypatch, value, simulated):
    """Classic の SimulateClick=True は Modern の Simulate と同じく DOM の click を送る。
    覆われたボタンでも押せる(通常のクリックは前面の要素に当たって失敗する)。"""
    page = tmp_path / "simulate.html"
    page.write_text(
        '<title>S</title><button id="b" onclick="document.title=\'clicked\'">B</button>'
        '<div style="position:fixed;inset:0;background:white"></div>',
        encoding="utf-8",
    )
    click = _classic_target("Click", "<webctrl id='b' tag='BUTTON' />")
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:Click SimulateClick="{value}">{click}</ui:Click>'))
    assert ("'dispatch_event', type=\"click\"" in code) is simulated
    assert "Click Web input options" not in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().title())")
    if simulated:
        assert run.returncode == 0, run.stderr
        assert run.stdout.strip() == "clicked"
    else:
        assert run.returncode != 0


def test_classic_simulate_click_expression_remains_todo(tmp_path):
    click = _classic_target("Click", "<webctrl id='b' tag='BUTTON' />")
    code = _workflow(tmp_path, _open("https://example.com", f'<ui:Click SimulateClick="[flag]">{click}</ui:Click>'))
    assert "# TODO: Click Web input options ['SimulateClick']" in code


def test_idx_counts_document_order_including_hidden_and_nested(tmp_path, monkeypatch):
    """知見304(UiPath 実機): idx は同じ属性に一致した要素を文書順に 1 から数える。
    非表示の要素も、別の要素の中に入れ子になった要素も数える。"""
    page = tmp_path / "idx.html"
    page.write_text(
        '<title>idx</title><section>'
        '<button class="a">A1</button><button class="a" style="display:none">A2hidden</button>'
        '<span><button class="a">A3nested</button></span><button class="a">A4</button></section>'
        '<div class="m">M1outer<div class="m">M2inner</div></div><div class="m">M3</div>',
        encoding="utf-8",
    )
    body = ""
    for selector in ("<webctrl tag='BUTTON' class='a' idx='3' />", "<webctrl tag='BUTTON' class='a' idx='4' />",
                     "<webctrl tag='DIV' class='m' idx='2' />", "<webctrl tag='DIV' class='m' idx='3' />"):
        target = _classic_target("GetText", selector)
        body += f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    assert ".nth(2)" in code and "idx" not in "".join(l for l in code.splitlines() if "# TODO" in l)
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip().splitlines() == ["A3nested", "A4", "M2inner", "M3"]


def test_classic_get_text_reads_the_hidden_element_selected_by_idx(tmp_path, monkeypatch):
    """知見304・306: UiPath は非表示の要素も idx で数え、Classic の Get Text はその
    textContent を返す(次の表示要素にずれない)。"""
    page = tmp_path / "hidden.html"
    page.write_text('<title>h</title><button class="a">A1</button>'
                    '<button class="a" style="display:none">A2hidden</button><button class="a">A3</button>',
                    encoding="utf-8")
    target = _classic_target("GetText", "<webctrl tag='BUTTON' class='a' idx='2' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "A2hidden"


def test_idx_refuses_pages_with_open_shadow_roots(tmp_path, monkeypatch):
    """Playwright の CSS は open shadow root の一致を文書順の後ろに回すので、idx を数えると
    別の要素を黙って選びうる。カスタムエンジンで数え、shadow root があれば例外にする(レビューの指摘)。"""
    page = tmp_path / "shadow.html"
    page.write_text(
        '<title>s</title><button class="a">L1</button><div id="h"></div><button class="a">L2</button>'
        '<script>document.getElementById("h").attachShadow({mode:"open"}).innerHTML='
        '\'<button class="a">S1</button>\'</script>',
        encoding="utf-8",
    )
    target = _classic_target("GetText", "<webctrl tag='BUTTON' class='a' idx='2' />", timeout=1000)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "open shadow root" in run.stderr
    assert "L2" not in run.stdout


def test_measured_aaname_class_wildcards_and_css_path_idx(tmp_path, monkeypatch):
    """知見305(UiPath 実機)の照合規則を実ブラウザーで再現する。"""
    page = tmp_path / "p3.html"
    page.write_text(
        '<title>p3</title><div><div>R1a</div><div>R1b</div></div><div><div>R2a<div>R2deep</div></div></div>'
        '<section><button>Save <b>All</b> now</button><button aria-label="Close">X</button>'
        '<label for="age">Age</label><input id="age" value="v-age"><input aria-label="Search" value="v-aria">'
        '<input id="t" title="Titled" value="v-title">'
        '<input type="submit" value="Next" onclick="document.title=&quot;next&quot;; return false">'
        '<div id="d">x <span>y</span> z</div><div id="ws">  a   b\n   c  </div>'
        '<p id="w1" class="ab-12">A</p><p id="w2" class="ab-3">B</p><p id="w3">C</p><p id="w4" class="">D</p>'
        '<span>s0</span><span aria-label="s1">S1</span><span aria-label="s2">S2</span>'
        '</section>',
        encoding="utf-8",
    )
    probes = [
        "<webctrl css-selector='body&gt;div&gt;div' tag='DIV' idx='3' />",
        "<webctrl tag='BUTTON' aaname='Save All now' />",
        "<webctrl tag='INPUT' aaname='Age' />",
        "<webctrl tag='INPUT' aaname='Titled' />",
        "<webctrl tag='INPUT' aaname='Next' />",
        "<webctrl tag='DIV' aaname='x  z' />",
        "<webctrl tag='DIV' aaname='  a   b    c  ' />",
        "<webctrl tag='P' class='ab-?' />",
        "<webctrl tag='P' class='a*2' />",
        "<webctrl tag='P' class='*' idx='3' />",
        "<webctrl tag='P' class='' idx='2' />",
        # id などの `?`・途中の `*`(run 1 の id-wild)。属性の無い要素は母集団に入らない。
        "<webctrl tag='P' id='w?' idx='2' />",
        "<webctrl tag='SPAN' aria-label='s?' idx='2' />",
        "<webctrl tag='P' id='w*3' />",
    ]
    body = ""
    for selector in probes:
        if "aaname='Next'" in selector:
            body += f'<ui:Click>{_classic_target("Click", selector, timeout=1000)}</ui:Click>'
        elif "INPUT" in selector:
            body += f'<ui:TypeInto Text="!">{_classic_target("TypeInto", selector, timeout=1000)}</ui:TypeInto>'
        else:
            target = _classic_target("GetText", selector, timeout=1000)
            body += f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    assert "# TODO" not in "".join(line for line in code.splitlines() if "Web selector" in line)
    run = _run_chromium(tmp_path, monkeypatch, code, entry="""Web()
page = _web_current()
print(page.locator('#age').input_value(), page.locator('#t').input_value(), page.title())
""")
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip().splitlines() == [
        # Classic の Get Text は textContent(知見306)。
        "R2aR2deep", "Save All now", "x y z", "  a   b", "   c  ", "B", "A", "C", "D", "B", "S2", "C", "!v-age !v-title next",
    ]


@pytest.mark.parametrize("markup, selector", [
    ('<input aria-label="Search">', "<webctrl tag='INPUT' aaname='Search' />"),
    ('<button>  padded  </button>', "<webctrl tag='BUTTON' aaname='padded' />"),
    ('<button>Go</button>', "<webctrl tag='BUTTON' aaname='go' />"),
])
def test_aaname_does_not_use_aria_label_trim_or_ignore_case(tmp_path, monkeypatch, markup, selector):
    """知見305: aria-label は aaname にならず、照合は前後の空白を詰めず大文字小文字を区別する。"""
    page = tmp_path / "an.html"
    page.write_text(f"<title>an</title>{markup}", encoding="utf-8")
    target = _classic_target("Click", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f"<ui:Click>{target}</ui:Click>"))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "TimeoutError" in run.stderr


def test_aaname_of_unmeasured_element_kind_fails_loudly(tmp_path, monkeypatch):
    """測っていない要素(子要素を持つ TD など)の aaname は推測せず例外にする。"""
    page = tmp_path / "an.html"
    page.write_text('<title>an</title><table><tr><td><b>Log</b> Out</td></tr></table>', encoding="utf-8")
    target = _classic_target("Click", "<webctrl tag='TD' aaname=' Out' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f"<ui:Click>{target}</ui:Click>"))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "aaname: value for <td> is unconfirmed" in run.stderr


def test_classic_type_into_special_keys_match_uipath(tmp_path, monkeypatch):
    """知見306(UiPath 実機): [k()] は押下、[d()]/[u()] は押し続け・離す(Shift 中の y は Y)、
    キー名は大文字小文字を区別せず、[[ は文字の [、] はそのまま。入力は先頭から。"""
    page = tmp_path / "keys.html"
    page.write_text(
        '<title>keys</title><form onsubmit="document.title=\'submitted\';return false"><input id="i1"></form>'
        '<input id="i2"><input id="i3" value="sel"><input id="i4"><input id="i5"><input id="i6" value="orig">'
        '<input id="i7">',
        encoding="utf-8",
    )
    body = ""
    for field, text in (("i1", "ab[k(enter)]cd"), ("i2", "x[d(shift)]y[u(shift)]z"),
                        ("i3", "[d(ctrl)]a[u(ctrl)]X"), ("i4", "a[k(tab)]b"), ("i6", "zz"), ("i7", "a]b[[c[K(END)]")):
        target = _classic_target("TypeInto", f"<webctrl id='{field}' tag='INPUT' />")
        body += f'<ui:TypeInto Text={quoteattr("[" + chr(34) + text + chr(34) + "]")}>{target}</ui:TypeInto>'
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    assert "special_keys=True" in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="""Web()
page = _web_current()
print(page.title(), *(page.locator('#i' + str(n)).input_value() for n in range(1, 8)))
""")
    assert run.returncode == 0, run.stderr
    assert run.stdout.split() == ["submitted", "abcd", "xYz", "X", "a", "b", "zzorig", "a]b[c"]


@pytest.mark.parametrize("text", ["a[b]c", "[k(space)]", "[k(a)]"])
def test_classic_type_into_rejects_what_uipath_rejects(tmp_path, monkeypatch, text):
    """知見306: エスケープしない [ と、知らないキー名は UiPath でもエラーになる。"""
    page = tmp_path / "keys.html"
    page.write_text('<title>keys</title><input id="i1">', encoding="utf-8")
    target = _classic_target("TypeInto", "<webctrl id='i1' tag='INPUT' />")
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:TypeInto Text={quoteattr("[" + chr(34) + text + chr(34) + "]")}>{target}</ui:TypeInto>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "special keys syntax error" in run.stderr


BOX_SELECTOR = "<webctrl id='box' />"


@pytest.mark.parametrize("position, offset, expected", [
    ("TopLeft", (10, 5), "10,5"), ("Center", None, "117,67"), ("Center", (10, 0), "127,67"),
    ("BottomRight", (-5, -5), "229,129"), ("TopLeft", (0, 0), "0,0"),
])
def test_classic_click_cursor_position_uses_the_border_box(tmp_path, monkeypatch, position, offset, expected):
    """知見306(UiPath 実機): CursorPosition は border box(枠線を含む)の角・中心からのオフセット。"""
    page = tmp_path / "box.html"
    page.write_text(
        '<title>box</title><style>#box{position:absolute;left:300px;top:300px;width:200px;height:100px;'
        'border:10px solid #888;padding:7px}</style><div id="box">box</div>'
        '<script>box.addEventListener("click", e => { const r = box.getBoundingClientRect();'
        'document.title = Math.round(e.clientX - r.left) + "," + Math.round(e.clientY - r.top); });</script>',
        encoding="utf-8",
    )
    offsets = "" if offset is None else f' OffsetX="{offset[0]}" OffsetY="{offset[1]}"'
    click = (f'<ui:Click><ui:Click.CursorPosition><ui:CursorPosition Position="{position}"{offsets} />'
             f'</ui:Click.CursorPosition>{_classic_target("Click", BOX_SELECTOR)}</ui:Click>')
    code = _workflow(tmp_path, _open(page.as_uri(), click))
    assert "# TODO" not in "".join(line for line in code.splitlines() if "Click" in line)
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().title())")
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == expected


@pytest.mark.parametrize("raw, expected", [
    ("%[abc]", "[abc]"), ("%%x", "%%x"), ("50%", "50%"), ("a%[b", "a%[b"), ("%[k(end)]q", "%[k(end)]q"),
])
def test_percent_prefixed_literal_matches_uipath(raw, expected):
    """知見306(実機の AppendLine): 式に見えるリテラルは `%[...]` で保存され、`%` を除いた文字列になる。"""
    from dump_daemon.uipath_dsl.types import Literal
    from dump_daemon.uipath_dsl.xaml_tree import _parse_expr

    assert _parse_expr(raw) == Literal(value=expected)


@pytest.mark.parametrize("value", ["a&#xA;b", "a&#9;b", "a\tb", "a&#13;b"])
def test_selector_values_with_newline_or_tab_are_refused(value):
    """XML の属性値正規化で改行・タブが空白に変わるため、照合値を確定できない(知見305 レビュー)。"""
    from dump_daemon.uipath_selector import selector_text_to_playwright

    rendered = selector_text_to_playwright(f"<html /><webctrl tag='DIV' aaname='{value}' />")
    assert not rendered.expr


@pytest.mark.parametrize("text", ["a[b]c", "%[k(space)]", "%[d(ctrl)]a1[u(ctrl)]", "%[k(f2)]", "%[d(alt)]f[u(alt)]", "%[d(shift)]ab",
                                  "%[k(alt)]", "%[k(F1)]", "%[k(f4)]", "a[k(f12)]"])
def test_classic_type_into_literal_with_unsupported_special_keys_is_todo(tmp_path, text):
    """リテラルなら UiPath でも失敗する入力・未測定の入力は生成時に TODO にする(知見306)。"""
    page = tmp_path / "keys.html"
    target = _classic_target("TypeInto", "<webctrl id='i1' tag='INPUT' />")
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:TypeInto Text={quoteattr(text)}>{target}</ui:TypeInto>'))
    assert "# TODO: Type Into Web special keys" in code
    assert "_web_type_into(lambda" not in code


def test_classic_type_into_releases_held_keys_after_an_error(tmp_path, monkeypatch):
    """式の値が途中で例外になっても、後の操作に修飾キーを残さない。"""
    page = tmp_path / "keys.html"
    page.write_text('<title>keys</title><input id="i1"><input id="i2">', encoding="utf-8")
    body = (
        f'<TryCatch><TryCatch.Try><ui:TypeInto Text="[&quot;[d(shift)]a[k(space)]&quot;]">'
        + _classic_target("TypeInto", "<webctrl id='i1' tag='INPUT' />") + '</ui:TypeInto></TryCatch.Try>'
        '<TryCatch.Catches><Catch x:TypeArguments="s:Exception" xmlns:s="clr-namespace:System;assembly=mscorlib">'
        '<ActivityAction x:TypeArguments="s:Exception"><Sequence /></ActivityAction></Catch></TryCatch.Catches></TryCatch>'
        + '<ui:TypeInto Text="cd">' + _classic_target("TypeInto", "<webctrl id='i2' tag='INPUT' />") + '</ui:TypeInto>'
    )
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    assert "# TODO" not in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="""Web()
page = _web_current()
print(page.locator('#i2').input_value())
""")
    assert run.returncode == 0, run.stderr
    assert run.stdout.split() == ["cd"], (run.stdout, run.stderr[-2000:])


def test_classic_type_into_empty_field_on_textarea_fails_loudly(tmp_path, monkeypatch):
    """知見309: UiPath は複数行の TEXTAREA を消しきれなかった。"""
    page = tmp_path / "ta.html"
    page.write_text('<title>t</title><textarea id="ta">line1\nline2</textarea>', encoding="utf-8")
    target = _classic_target("TypeInto", "<webctrl id='ta' tag='TEXTAREA' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:TypeInto EmptyField="True" Text="new">{target}</ui:TypeInto>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "EmptyField on a TEXTAREA is unsupported" in run.stderr

def test_aaname_of_a_childless_heading_still_uses_its_own_text(tmp_path, monkeypatch):
    """子要素の無い要素は種類を問わず直下のテキスト(知見305 から変えない)。候補に H2 があっても失敗しない。"""
    page = tmp_path / "an.html"
    page.write_text('<title>an</title><h2 class="t">Other</h2><div class="t" onclick="document.title=\'ok\'">X</div>',
                    encoding="utf-8")
    target = _classic_target("Click", "<webctrl class='t' aaname='X' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f"<ui:Click>{target}</ui:Click>"))
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().title())")
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "ok"


TABLE_PAGE = (
    '<title>t</title><table><tr><th>H1</th><th>H2</th><th>H3</th></tr>'
    '<tr><td>r1c1</td><td>r1c2</td><td>r1c3</td></tr><tr><td>r2c1</td><td colspan="2">r2c23</td></tr>'
    '<tr><td><div>d31</div></td><td><div>d32</div></td><td>r3c3</td></tr></table>'
    '<table><tbody><tr><td>x11</td><td>x12</td></tr><tr><td>x21</td><td>x22</td></tr></tbody></table>'
)


@pytest.mark.parametrize("selector, expected", [
    ("<webctrl tag='TD' tableRow='2' tableCol='3' />", "r1c3"),
    ("<webctrl tag='TD' tableRow='1' tableCol='1' />", "x11"),
    ("<webctrl tag='TH' tableRow='1' tableCol='2' />", "H2"),
    ("<webctrl tag='TD' tableRow='3' tableCol='2' />", "r2c23"),
    ("<webctrl tag='DIV' tableRow='4' tableCol='2' />", "d32"),
    ("<webctrl tag='TD' tableRow='2' idx='2' />", "r1c2"),
    ("<webctrl tag='TD' tableRow='2' tableCol='1' idx='2' />", "x21"),
    ("<webctrl tag='TD' tableRow='2' tableCol='1' aaname='x21' />", "x21"),
])
def test_table_row_and_col_match_uipath(tmp_path, monkeypatch, selector, expected):
    """知見307(UiPath 実機 run 7 の Get Text と同じ結果)。"""
    page = tmp_path / "table.html"
    page.write_text(TABLE_PAGE, encoding="utf-8")
    target = _classic_target("GetText", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == expected


@pytest.mark.parametrize("selector", ["<webctrl tag='TD' tableRow='3' tableCol='3' />", "<webctrl tag='DIV' tableRow='3' tableCol='2' />"])
def test_table_position_not_found_like_uipath(tmp_path, monkeypatch, selector):
    """知見307: UiPath でも SelectorNotFound になった位置は見つからない。"""
    page = tmp_path / "table.html"
    page.write_text(TABLE_PAGE, encoding="utf-8")
    target = _classic_target("GetText", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "unconfirmed" not in run.stderr




@pytest.mark.parametrize("position, offset, expected", [
    ("TopLeft", (10, 5), "10,5 false"), ("Center", None, "117,67 false"), ("BottomRight", (-5, -5), "229,129 false"),
])
def test_classic_simulate_click_puts_the_offset_into_the_event(tmp_path, monkeypatch, position, offset, expected):
    """知見307(UiPath 実機 run 7): SimulateClick は位置を合成イベントの座標に入れる(isTrusted は false)。"""
    page = tmp_path / "box.html"
    page.write_text(
        '<title>box</title><style>#box{position:absolute;left:300px;top:300px;width:200px;height:100px;'
        'border:10px solid #888;padding:7px}</style><div id="box">box</div>'
        '<script>box.addEventListener("click", e => { const r = box.getBoundingClientRect();'
        'document.title = Math.round(e.clientX - r.left) + "," + Math.round(e.clientY - r.top) + " " + e.isTrusted; });</script>',
        encoding="utf-8",
    )
    offsets = "" if offset is None else f' OffsetX="{offset[0]}" OffsetY="{offset[1]}"'
    click = (f'<ui:Click SimulateClick="True"><ui:Click.CursorPosition><ui:CursorPosition Position="{position}"{offsets} />'
             f'</ui:Click.CursorPosition>{_classic_target("Click", BOX_SELECTOR)}</ui:Click>')
    code = _workflow(tmp_path, _open(page.as_uri(), click))
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().title())")
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == expected


def test_classic_simulate_type_and_empty_field_match_uipath(tmp_path, monkeypatch):
    """知見306・307: SimulateType は EmptyField に関係なく置き換え、特殊キー表記は文字のまま。
    EmptyField=True(SimulateType なし)は End・Shift+Home・Delete で消してから入力する。"""
    page = tmp_path / "simtype.html"
    page.write_text('<title>s</title>' + "".join(f'<input id="s{n}" value="orig">' for n in range(1, 5)), encoding="utf-8")
    cases = (("s1", 'SimulateType="True" EmptyField="True"', "new"), ("s2", 'SimulateType="True"', "new"),
             ("s3", 'SimulateType="True"', "a[k(enter)]b"), ("s4", 'EmptyField="True"', "new"))
    body = "".join(
        f'<ui:TypeInto {attrs} Text={quoteattr(text)}>{_classic_target("TypeInto", f"<webctrl id={chr(39)}{field}{chr(39)} tag={chr(39)}INPUT{chr(39)} />")}</ui:TypeInto>'
        for field, attrs, text in cases
    )
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    assert "# TODO" not in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="""Web()
page = _web_current()
print(*(page.locator('#s' + str(n)).input_value() for n in range(1, 5)))
""")
    assert run.returncode == 0, run.stderr
    assert run.stdout.split() == ["new", "new", "a[k(enter)]b", "new"]


def test_classic_simulate_type_sends_events_like_uipath(tmp_path, monkeypatch):
    """知見307・308: 1 文字ごとに keydown・input、最後に change。ClickBeforeTyping でもクリックしない。"""
    page = tmp_path / "ev.html"
    page.write_text(
        '<title>e</title><input id="c1" value="orig"><script>const log = [];'
        'for (const t of ["mousedown", "click", "keydown", "input", "change"]) c1.addEventListener(t, e => {'
        'log.push(t + ":" + c1.value); document.title = log.join(" "); });</script>',
        encoding="utf-8",
    )
    target = _classic_target("TypeInto", "<webctrl id='c1' tag='INPUT' />")
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:TypeInto SimulateType="True" ClickBeforeTyping="True" Text="ne">{target}</ui:TypeInto>'))
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().title())")
    assert run.returncode == 0, run.stderr
    assert run.stdout.split() == ["keydown:orig", "input:n", "keydown:n", "input:ne", "change:ne"]


@pytest.mark.parametrize("selector, expected", [
    ("<webctrl tag='TD' tableRow='3' tableCol='1' />", "f1"),
    ("<webctrl tag='TD' tableRow='2' tableCol='1' idx='2' />", "b22"),
    ("<webctrl tag='TD' tableRow='1' tableCol='2' idx='2' />", "c13"),
])
def test_table_position_with_sections_and_spans_matches_uipath(tmp_path, monkeypatch, selector, expected):
    """知見308(実機 run 8): thead・tfoot の行も表の行番号に数え、rowspan・colspan は展開しない。"""
    page = tmp_path / "t.html"
    page.write_text(
        '<title>t</title><table><thead><tr><th>h1</th><th>h2</th></tr></thead><tbody><tr><td>a11</td><td>a12</td></tr>'
        '</tbody><tfoot><tr><td>f1</td><td>f2</td></tr></tfoot></table>'
        '<table><tr><td rowspan="2">b-rs</td><td>b12</td></tr><tr><td>b22</td></tr></table>'
        '<table><tr><td colspan="2">c-cs</td><td>c13</td></tr></table>', encoding="utf-8")
    target = _classic_target("GetText", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == expected


def test_table_position_in_nested_tables_fails_loudly(tmp_path, monkeypatch):
    """知見308: 入れ子の表では外側の列番号が cellIndex と合わない(outer2 は 3)。"""
    page = tmp_path / "t.html"
    page.write_text('<title>t</title><table><tr><td><table><tr><td>inner</td></tr></table></td><td>outer2</td></tr></table>',
                    encoding="utf-8")
    target = _classic_target("GetText", "<webctrl tag='TD' tableCol='2' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "table layout is unconfirmed" in run.stderr


@pytest.mark.parametrize("html", [
    '<div id="c1" contenteditable="true">orig</div>', '<select id="c1"><option>orig</option></select>',
    '<input id="c1" value="orig" disabled>', '<input id="c1" value="orig" readonly>',
])
def test_classic_simulate_type_refuses_unmeasured_targets(tmp_path, monkeypatch, html):
    page = tmp_path / "s.html"
    page.write_text('<title>s</title>' + html, encoding="utf-8")
    target = _classic_target("TypeInto", "<webctrl id='c1' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:TypeInto SimulateType="True" Text="new">{target}</ui:TypeInto>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "not an editable text field" in run.stderr


def test_table_with_tfoot_before_tbody_fails_loudly(tmp_path, monkeypatch):
    page = tmp_path / "t.html"
    page.write_text('<title>t</title><table><tfoot><tr><td>f1</td></tr></tfoot><tbody><tr><td>b1</td></tr></tbody></table>',
                    encoding="utf-8")
    target = _classic_target("GetText", "<webctrl tag='TD' tableRow='1' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "table layout is unconfirmed" in run.stderr


ATTRIBUTE_PAGE = (
    '<title>a</title><div id="r1" role="button">R1</div><button id="r2">R2</button><h2 id="r4">R4</h2>'
    '<div id="r5" role="tab">R5</div><div id="r7">R7</div><div id="l2"><span>child</span></div>'
    '<div class="p1 x"><button id="pc1">PC1</button></div><div class="p1"><span><button id="pc2">PC2</button></span></div>'
    '<div><button id="pc3">PC3</button></div><div id="t1" tabindex="0">T1</div>'
    '<div id="dt1" data-testid="sendDM">DT1</div>'
    '<div id="g5">shown<span style="display:none">HIDDEN</span>tail</div>'
)


@pytest.mark.parametrize("selector, expected", [
    ("<webctrl tag='DIV' aria-role='button' />", "R1"),
    ("<webctrl tag='DIV' isleaf='1' idx='2' />", "R5"),
    ("<webctrl tag='DIV' isleaf='1' idx='3' />", "R7"),
    ("<webctrl tag='BUTTON' parentclass='p1 x' />", "PC1"),
    ("<webctrl tag='BUTTON' parentclass='p1' />", "PC2"),
    ("<webctrl tag='DIV' tabindex='0' />", "T1"),
    ("<webctrl tag='DIV' data-testid='sendDM' />", "DT1"),
    ("<webctrl tag='DIV' innertext='shownHIDDENtail' />", "shownHIDDENtail"),
    ("<webctrl tag='DIV' visibleinnertext='showntail' />", "shownHIDDENtail"),
])
def test_selector_attributes_match_uipath(tmp_path, monkeypatch, selector, expected):
    """知見310(UiPath 実機 run 10 の Get Text と同じ結果)。"""
    page = tmp_path / "a.html"
    page.write_text(ATTRIBUTE_PAGE, encoding="utf-8")
    target = _classic_target("GetText", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'))
    assert "WARNING: Web selector" not in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == expected


@pytest.mark.parametrize("selector", [
    "<webctrl tag='BUTTON' aria-role='button' />", "<webctrl tag='H2' aria-role='heading' />",
    "<webctrl tag='DIV' innertext='showntail' />",
])
def test_selector_attributes_not_found_like_uipath(tmp_path, monkeypatch, selector):
    """知見310: 暗黙の役割には一致せず、innertext は非表示のテキストも含めて比べる。"""
    page = tmp_path / "a.html"
    page.write_text(ATTRIBUTE_PAGE, encoding="utf-8")
    target = _classic_target("GetText", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0


def test_htmlwindowname_is_refused():
    from dump_daemon.uipath_selector import selector_text_to_playwright

    assert not selector_text_to_playwright("<html htmlwindowname='WI-Update' /><webctrl id='a' />").expr


@pytest.mark.parametrize("ignore_hidden", ["True", "False"])
def test_get_full_text_returns_text_content(tmp_path, monkeypatch, ignore_hidden):
    """知見310: Get Full Text は IgnoreHidden に関係なく textContent を返す。"""
    page = tmp_path / "f.html"
    page.write_text('<title>f</title><div id="g5">shown<span style="display:none">HIDDEN</span>tail</div>', encoding="utf-8")
    target = _classic_target("GetFullText", "<webctrl id='g5' tag='DIV' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(),
        f'<ui:GetFullText IgnoreHidden="{ignore_hidden}">{target}<ui:GetFullText.Text><OutArgument x:TypeArguments="x:String">[value]</OutArgument>'
        '</ui:GetFullText.Text></ui:GetFullText><WriteLine Text="[value]"/>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "shownHIDDENtail"


def test_innertext_compares_line_feeds_as_spaces(tmp_path, monkeypatch):
    """知見310: innertext は textContent の改行を空白にした値(g1 の Get Attribute)。"""
    page = tmp_path / "a.html"
    page.write_text('<title>a</title><button onclick="document.title=\'ok\'">\n  Save\n</button>', encoding="utf-8")
    target = _classic_target("Click", "<webctrl tag='BUTTON' innertext='   Save ' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f"<ui:Click>{target}</ui:Click>"))
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().title())")
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "ok"


def test_plain_attribute_selector_still_works_with_a_shadow_root(tmp_path, monkeypatch):
    page = tmp_path / "a.html"
    page.write_text('<title>a</title><x-a></x-a><div data-testid="t">T</div>'
                    '<script>document.querySelector("x-a").attachShadow({mode: "open"}).innerHTML = "<b>s</b>";</script>',
                    encoding="utf-8")
    target = _classic_target("GetText", "<webctrl tag='DIV' data-testid='t' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "T"


def test_parentclass_ignores_an_empty_class_that_does_not_change_the_match(tmp_path, monkeypatch):
    page = tmp_path / "a.html"
    page.write_text('<title>a</title><section class=""><div>X</div></section><div class="p"><div>Y</div></div>', encoding="utf-8")
    target = _classic_target("GetText", "<webctrl tag='DIV' parentclass='p' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "Y"


def test_get_full_text_keeps_the_target_timeout(tmp_path):
    target = _classic_target("GetFullText", "<webctrl id='g5' tag='DIV' />", timeout=500)
    code = _workflow(tmp_path, _open("about:blank",
        f'<ui:GetFullText>{target}<ui:GetFullText.Text><OutArgument x:TypeArguments="x:String">[value]</OutArgument>'
        '</ui:GetFullText.Text></ui:GetFullText>'))
    assert "timeout=_vb_num('500')" in code


MODERN_EVENT_PAGE = (
    '<title>m</title><div id="box" style="width:200px;height:100px">box</div>'
    + "".join(f'<input id="i{n}" value="orig">' for n in range(1, 5))
    + '<div id="log"></div><script>const log = []; const L = s => { log.push(s); document.getElementById("log").textContent = log.join(" "); };'
    'for (const t of ["mousemove", "mousedown", "mouseup", "click"]) box.addEventListener(t, e => { if (t !== "mousemove" || !log.some(x => x.startsWith("box:mousemove"))) L("box:" + t + ":" + e.isTrusted); });'
    'for (const el of document.querySelectorAll("input")) for (const t of ["mousedown", "keydown", "change"])'
    ' el.addEventListener(t, e => L(el.id + ":" + t + ":" + el.value));</script>'
)


def _modern_card(page, mode, body):
    selector = quoteattr("<html title='m'/>")
    return (
        f'<uix:NApplicationCard OpenMode="Always" CloseMode="Never"{mode}>'
        f'<uix:NApplicationCard.TargetApp><uix:TargetApp Selector={selector} Url={quoteattr(page.as_uri())}/></uix:NApplicationCard.TargetApp>'
        f'<uix:NApplicationCard.Body><ActivityAction><Sequence>{body}</Sequence></ActivityAction></uix:NApplicationCard.Body></uix:NApplicationCard>'
    )


def _modern_target(activity, selector):
    return (f'<uix:{activity}.Target><uix:TargetAnchorable FullSelectorArgument={quoteattr(selector)} '
            f'ScopeSelectorArgument={quoteattr("<html title=" + chr(39) + "m" + chr(39) + " />")} /></uix:{activity}.Target>')


def test_modern_simulate_click_and_type_match_uipath(tmp_path, monkeypatch):
    """知見311(実機 run 11): Simulate の Click は untrusted の mousemove・mousedown・mouseup・click、
    Type Into は EmptyFieldMode・ClickBeforeMode に関係なく値を置き換え、クリックしない。"""
    page = tmp_path / "m.html"
    page.write_text(MODERN_EVENT_PAGE, encoding="utf-8")
    body = f'<uix:NClick>{_modern_target("NClick", "<webctrl id=" + chr(39) + "box" + chr(39) + " />")}</uix:NClick>'
    for field, attrs in (("i1", 'ClickBeforeMode="None" EmptyFieldMode="SingleLine"'),
                         ("i2", 'ClickBeforeMode="Single" EmptyFieldMode="SingleLine"'),
                         ("i3", 'ClickBeforeMode="None" EmptyFieldMode="None"')):
        sel = "<webctrl id=" + chr(39) + field + chr(39) + " />"
        body += f'<uix:NTypeInto ActivateBefore="True" {attrs} Text="ab">{_modern_target("NTypeInto", sel)}</uix:NTypeInto>'
    code = _workflow(tmp_path, _modern_card(page, ' InteractionMode="Simulate"', body))
    assert "# TODO" not in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().locator('#log').text_content())")
    assert run.returncode == 0, run.stderr
    assert run.stdout.split() == [
        "box:mousemove:false", "box:mousedown:false", "box:mouseup:false", "box:click:false",
        "i1:change:", "i1:keydown:", "i1:keydown:a", "i1:change:ab",
        "i2:change:", "i2:keydown:", "i2:keydown:a", "i2:change:ab",
        "i3:keydown:orig", "i3:keydown:a", "i3:change:ab",
    ]


def test_modern_default_card_input_and_special_keys(tmp_path, monkeypatch):
    """知見311: InteractionMode の無い Use Browser は trusted の入力。特殊キーは Classic と同じ。"""
    page = tmp_path / "m.html"
    page.write_text(MODERN_EVENT_PAGE, encoding="utf-8")
    sel = "<webctrl id=" + chr(39) + "i4" + chr(39) + " />"
    body = (f'<uix:NClick>{_modern_target("NClick", "<webctrl id=" + chr(39) + "box" + chr(39) + " />")}</uix:NClick>'
            f'<uix:NTypeInto ActivateBefore="True" EmptyFieldMode="SingleLine" Text="a[k(enter)]b">{_modern_target("NTypeInto", sel)}</uix:NTypeInto>')
    code = _workflow(tmp_path, _modern_card(page, "", body))
    assert "# TODO" not in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().locator('#log').text_content(), _web_current().locator('#i4').input_value())")
    assert run.returncode == 0, run.stderr
    events = run.stdout.split()
    assert events[:4] == ["box:mousemove:true", "box:mousedown:true", "box:mouseup:true", "box:click:true"]
    assert events[-1] == "ab" and "i4:change:a" in events


def test_modern_simulate_special_keys_are_todo(tmp_path):
    page = tmp_path / "m.html"
    sel = "<webctrl id=" + chr(39) + "i4" + chr(39) + " />"
    code = _workflow(tmp_path, _modern_card(page, ' InteractionMode="Simulate"',
        f'<uix:NTypeInto ActivateBefore="True" Text="a[k(enter)]b">{_modern_target("NTypeInto", sel)}</uix:NTypeInto>'))
    assert "Simulate cannot type special keys" in code


def test_modern_type_into_defaults_click_and_clear(tmp_path, monkeypatch):
    """知見312(実機 run 12): 属性を省いた Web の NTypeInto はクリックしてから 1 行を消して入力する。"""
    page = tmp_path / "m.html"
    page.write_text(MODERN_EVENT_PAGE, encoding="utf-8")
    sel = "<webctrl id=" + chr(39) + "i1" + chr(39) + " />"
    code = _workflow(tmp_path, _modern_card(page, "", f'<uix:NTypeInto Text="new">{_modern_target("NTypeInto", sel)}</uix:NTypeInto>'))
    assert "click_before=True" in code and "clear=True" in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().locator('#i1').input_value())")
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "new"


def test_modern_get_text_is_trimmed_text_content(tmp_path, monkeypatch):
    """知見312: Modern の Get Text は textContent の前後の空白を除いた値(非表示の要素も読む)。"""
    page = tmp_path / "m.html"
    page.write_text('<title>m</title><div id="g1">  a   b\n   c  </div><div id="gh" style="display:none">hiddenself</div>', encoding="utf-8")
    body = "".join(
        f'<uix:NGetText TextString="[t{n}]">{_modern_target("NGetText", "<webctrl id=" + chr(39) + n + chr(39) + " tag=" + chr(39) + "DIV" + chr(39) + " />")}</uix:NGetText>'
        for n in ("g1", "gh")
    ) + '<WriteLine Text="[t g1 + &quot;|&quot; + tgh]"/>'.replace("t g1", "tg1")
    code = _workflow(tmp_path, _modern_card(page, "", body))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.rstrip("\n") == "a   b\n   c|hiddenself"


def test_modern_lowercase_special_key_check_in_simulate(tmp_path):
    page = tmp_path / "m.html"
    sel = "<webctrl id=" + chr(39) + "i4" + chr(39) + " />"
    code = _workflow(tmp_path, _modern_card(page, ' InteractionMode="Simulate"',
        f'<uix:NTypeInto Text="a[K(enter)]b">{_modern_target("NTypeInto", sel)}</uix:NTypeInto>'))
    assert "Simulate cannot type special keys" in code


def test_modern_brackets_follow_the_classic_special_key_rules(tmp_path, monkeypatch):
    """知見313(実機 run 13): Modern でも `a[[b` は `a[b`、単独の `[` は UiPath でもエラー。"""
    page = tmp_path / "m.html"
    page.write_text(MODERN_EVENT_PAGE, encoding="utf-8")
    sel = "<webctrl id=" + chr(39) + "i1" + chr(39) + " />"
    stray = _workflow(tmp_path, _modern_card(page, "", f'<uix:NTypeInto Text="x[1] item">{_modern_target("NTypeInto", sel)}</uix:NTypeInto>'))
    assert "# TODO: Type Into Web special keys" in stray
    code = _workflow(tmp_path, _modern_card(page, "", f'<uix:NTypeInto Text="a[[b">{_modern_target("NTypeInto", sel)}</uix:NTypeInto>'))
    run = _run_chromium(tmp_path, monkeypatch, code, entry="Web()\nprint(_web_current().locator('#i1').input_value())")
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "a[b"


def test_modern_secure_text_is_typed_literally_and_bad_expressions_fail_after_clearing(tmp_path, monkeypatch):
    """知見314(実機 run 15): SecureText は `[[` もそのまま入力する。式の単独 `[` は消去の後で失敗する。"""
    page = tmp_path / "m.html"
    page.write_text(MODERN_EVENT_PAGE, encoding="utf-8")
    q = "&quot;"
    sel = lambda n: "<webctrl id=" + chr(39) + n + chr(39) + " />"
    body = (f'<uix:NTypeInto SecureText="[{q}a[[b{q}]" IsPassword="True">{_modern_target("NTypeInto", sel("i1"))}</uix:NTypeInto>'
            f'<uix:NTypeInto Text="[{q}x[1] y{q} &amp; {q}{q}]">{_modern_target("NTypeInto", sel("i2"))}</uix:NTypeInto>')
    code = _workflow(tmp_path, _modern_card(page, "", body))
    entry = ("try:\n    Web()\nexcept ValueError as error:\n    print('error', error)\n"
             "print(_web_current().locator('#i1').input_value(), repr(_web_current().locator('#i2').input_value()))")
    run = _run_chromium(tmp_path, monkeypatch, code, entry=entry)
    assert run.returncode == 0, run.stderr
    lines = run.stdout.strip().splitlines()
    assert lines[0].startswith("error")
    assert lines[-1] == "a[[b ''"


def test_card_default_input_mode_is_not_extended_to_keyboard_shortcuts(tmp_path):
    page = tmp_path / "m.html"
    sel = "<webctrl id=" + chr(39) + "i1" + chr(39) + " />"
    code = _workflow(tmp_path, _modern_card(page, "",
        f'<uix:NKeyboardShortcuts Shortcuts="[d(hk)][k(enter)][u(hk)]">{_modern_target("NKeyboardShortcuts", sel)}</uix:NKeyboardShortcuts>'))
    assert "Use Browser without InteractionMode is unmeasured" in code


EXTRACT_PROBE = Path(__file__).resolve().parent.parent / "design/evidence/uipath_web_selector_probe"
EXTRACT_TABLE = "<extract-table get_columns_name='1' get_empty_columns='1' columns_name_source='Longest' />"


def _measured_table(text):
    """results.txt の Output Data Table の出力(行は CRLF、セル内の改行は LF)を辞書行へ。"""
    header, *rows = text.split("\r\n")[:-1]
    names = header.split(",")
    return [dict(zip(names, row.split(","))) for row in rows]


def _extract(selector, *, max_results=100, options="", attrs=""):
    meta = quoteattr(options or EXTRACT_TABLE)
    return (f'<ui:ExtractData DataTable="[dt]" ExtractMetadata={meta} MaxNumberOfResults="{max_results}" '
            f'DelayBetweenPagesMS="{{x:Null}}" NextLinkSelector="{{x:Null}}" {attrs}>'
            f'{_classic_target("ExtractData", selector, 500)}</ui:ExtractData>')


def test_extract_data_table_matches_the_robot(tmp_path, monkeypatch):
    """知見315(実機 run 16): Classic の Extract Structured Data の HTML 表。"""
    page = EXTRACT_PROBE / "p16.html"
    body = ('<Sequence><Sequence.Variables><Variable x:TypeArguments="x:Object" Name="dt" /></Sequence.Variables>'
            + _extract("<webctrl id='t1' tag='TABLE' />", attrs='ContinueOnError="True"') + "</Sequence>")
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    assert "dt = _web_extract_data(" in code and "continue_on_error=True" in code
    cases = {
        "t1": ("#t1", {}, "Name,Age,Column-2,Link\r\nAlice Smith,30,x,A\r\nBob,,y,B\r\nCarol-span,Carol-span,z,w\r\nDan\nLee,40,,\r\n"),
        "t4": ("#t4", {}, "A,Empty,Column-2,B\r\n1,,,2\r\n3,,,4\r\n"),
        "t5": ("#t5", {}, "K,V,W\r\nk1,v1,w1\r\nk1,v2,w2\r\nk3,v3,w3\r\n"),
        "t6": ("#t6", {}, "H,X\r\nr1,a\r\nr2,b\r\nF,f\r\n"),
        "t8": ("#t8", {}, "P,Q\r\np1,q1\r\n"),
        "t9": ("#t9", {}, "Column-0,Column-1\r\nh1,h2\r\nv1,v2\r\n"),
        "t10": ("#t10", {}, "Group G1,Group Long header\r\na,b\r\n"),
        "t11": ("#t11", {}, "S\r\nshown\r\nhidden\r\ntxt\r\n"),
        "t3": ("#t3", {}, "Dup,Dup1,Other\r\n1,2,3\r\n"),
        "t1-max2": ("#t1", {"max_results": 2}, "Name,Age,Column-2,Link\r\nAlice Smith,30,x,A\r\nBob,,y,B\r\n"),
        "t4-noempty": ("#t4", {"empty_columns": False}, "A,B\r\n1,2\r\n3,4\r\n"),
        "t1-nonames": ("#t1", {"names": False}, "Column-0,Column-1,Column-2,Column-3\r\nAlice Smith,30,x,A\r\nBob,,y,B\r\nCarol-span,Carol-span,z,w\r\nDan\nLee,40,,\r\n"),
    }
    entry = ["Web()", "import json", "results = {}"]
    for label, (css, options, _) in cases.items():
        entry.append(f"results[{label!r}] = _web_extract_data(lambda d: _web_current().locator({css!r}), None, **{options!r})")
    entry += [
        "merged = _web_extract_data(lambda d: _web_current().locator('#t9'), None)",
        "results['merge'] = _web_extract_data(lambda d: _web_current().locator('#t1'), merged, max_results=3)",
        "try:\n    _web_extract_data(lambda d: _web_current().locator('#t7'), None)\nexcept NotImplementedError as error:\n    results['t7'] = str(error)",
        "print(json.dumps(results))",
    ]
    run = _run_chromium(tmp_path, monkeypatch, code, entry="\n".join(entry))
    assert run.returncode == 0, run.stderr
    results = json.loads(run.stdout.strip().splitlines()[-1])
    for label, (_, _, measured) in cases.items():
        assert results[label] == _measured_table(measured), label
    assert results["merge"] == _measured_table(
        "Column-0,Column-1,Name,Age,Column-2,Link\r\nh1,h2,,,,\r\nv1,v2,,,,\r\n,,Alice Smith,30,x,A\r\n")
    assert "nested table" in results["t7"]


def test_extract_data_next_link_and_continue_on_error_match_the_robot(tmp_path, monkeypatch):
    """知見316(実機 run 17・18): ページ送りと ContinueOnError。"""
    first = (EXTRACT_PROBE / "p17a.html").as_uri()
    js = (EXTRACT_PROBE / "p17j.html").as_uri()
    nl = quoteattr("<webctrl id='next' tag='A' />")
    body = ('<Sequence><Sequence.Variables><Variable x:TypeArguments="x:Object" Name="dt" /></Sequence.Variables>'
            + _extract("<webctrl id='t' tag='TABLE' />", attrs='SimulateClick="True" ContinueOnError="True"').replace(
                'NextLinkSelector="{x:Null}"', f"NextLinkSelector={nl}") + "</Sequence>")
    code = _workflow(tmp_path, _open(first, body))
    assert "next_link=lambda _deadline:" in code
    table = "lambda d: _web_current().locator('#t')"
    entry = "\n".join([
        "Web()", "import json", "page = _web_current()", "out = {'web-label': page.locator('#label').inner_text()}",
        f"page.goto({first!r})",
        f"out['coe-nav'] = dt_after = _web_extract_data({table}, None, next_link=lambda d: page.locator('#next'), continue_on_error=True, timeout=500)",
        "out['label'] = page.locator('#label').inner_text()",
        f"page.goto({first!r})",
        f"out['max3'] = _web_extract_data({table}, None, max_results=3, next_link=lambda d: page.locator('#next'), timeout=500)",
        "out['label-max3'] = page.locator('#label').inner_text()",
        f"page.goto({js!r})",
        f"out['js-max4'] = _web_extract_data({table}, None, max_results=4, next_link=lambda d: page.locator('#jsnext'), timeout=500)",
        f"page.goto({js!r})",
        f"out['coe-js'] = _web_extract_data({table}, None, next_link=lambda d: page.locator('#jsnext'), continue_on_error=True, timeout=500)",
        f"page.goto({js!r})",
        f"try:\n    _web_extract_data({table}, None, next_link=lambda d: page.locator('#jsnext'), timeout=500)\nexcept TimeoutError:\n    out['js-err'] = True",
        "missing = lambda d: page.locator('#nope')",
        "out['coe-missing-fresh'] = _web_extract_data(missing, None, continue_on_error=True, timeout=500)",
        "out['coe-missing-prefilled'] = _web_extract_data(missing, [{'Name': 'a1', 'Val': '1'}], continue_on_error=True, timeout=500)",
        "try:\n    _web_extract_data(missing, None, timeout=500)\nexcept Exception:\n    out['coe-false-missing'] = True",
        "print(json.dumps(out))",
    ])
    run = _run_chromium(tmp_path, monkeypatch, code, entry=entry)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    assert out["coe-nav"] == _measured_table("Name,Val\r\na1,1\r\na2,2\r\nb1,3\r\nb2,4\r\nc1,5\r\n")
    assert out["label"] == out["web-label"] == "page-c"
    assert out["max3"] == _measured_table("Name,Val\r\na1,1\r\na2,2\r\nb1,3\r\n")
    assert out["label-max3"] == "page-b"
    assert out["js-max4"] == _measured_table("Name,Val\r\nj1,1\r\nj2,2\r\nj3,3\r\nj4,4\r\n")
    assert out["coe-js"] == _measured_table("Name,Val\r\nj1,1\r\nj2,2\r\nj3,3\r\nj4,4\r\nj5,5\r\n")
    assert out["js-err"] and out["coe-false-missing"]
    assert out["coe-missing-fresh"] == []
    assert out["coe-missing-prefilled"] == [{"Name": "a1", "Val": "1"}]


def _w(tag, cls=None, idx=None):
    return f"<webctrl tag='{tag}'" + (f" class='{cls}'" if cls else "") + (f" idx='{idx}'" if idx else "") + "/>"


def _col(name, chain, attr="text", extra=""):
    return f"<column exact='1' name='{name}' attr='{attr}'{extra}>{chain}</column>"


def test_extract_data_list_matches_the_robot(tmp_path, monkeypatch):
    """知見317・318(実機 run 19・20): リスト抽出の段は直接の子要素を tag と class の完全一致で選ぶ。"""
    t_col = _col("T", _w("div", "card") + _w("a", "t", 1), extra=" name2='U' attr2='href'")
    p_col = _col("P", _w("div", "card") + _w("span", "p", 1))
    cases = {
        "r1-b1": ("p19.html", "r1", _col("B", _w("div", "it") + _w("b", idx=1)), "B\r\nc2\r\ndirect3\r\n"),
        "r1-b2": ("p19.html", "r1", _col("B", _w("div", "it") + _w("b", idx=2)), "\r\n"),
        "r1-self": ("p19.html", "r1", _col("B", _w("div", "it")), "B\r\nc2\r\nnested3direct3\r\n"),
        "r1-anydiv": ("p19.html", "r1", _col("B", _w("div")), "B\r\nc2\r\nnested3direct3\r\no4\r\n"),
        "r2-div2-p": ("p19.html", "r2", _col("P", _w("div", idx=2) + _w("p")), "P\r\nb-p1\r\n"),
        "r2-div-p1": ("p19.html", "r2", _col("P", _w("div") + _w("p", idx=1)), "P\r\na-p1\r\nb-p1\r\nc-p1\r\n"),
        "r2-div-p2": ("p19.html", "r2", _col("P", _w("div") + _w("p", idx=2)), "P\r\na-p2\r\n"),
        "r3-ul1-li": ("p19.html", "r3", _col("S", _w("ul", "L", 1) + _w("li") + _w("span", idx=1)), "S\r\nx1\r\nx2\r\n"),
        "r3-ul-li1": ("p19.html", "r3", _col("S", _w("ul", "L") + _w("li", idx=1) + _w("span", idx=1)), "S\r\nx1\r\ny1\r\n"),
        "r4-tp": ("p19.html", "r4", t_col + p_col, "T,U,P\r\nC1,{base}/c1,10\r\nC2,{base}/c2,\r\nC4,{base}/c4,40\r\n"),
        "r4-pt": ("p19.html", "r4", p_col + t_col, "P,T,U\r\n10,C1,{base}/c1\r\n30,,\r\n40,C4,{base}/c4\r\n"),
        "r4-row": ("p19.html", "r4", "<row exact='1'>" + _w("div", "card") + "</row>" + t_col + p_col,
                   "T,U,P\r\nC1,{base}/c1,10\r\nC2,{base}/c2,\r\n,,30\r\nC4,{base}/c4,40\r\n"),
        "class-a": ("p20.html", "r5", _col("C", _w("div", "a") + _w("i", idx=1)), "C\r\na\r\n"),
        "class-ab": ("p20.html", "r5", _col("C", _w("div", "a b") + _w("i", idx=1)), "C\r\nab\r\n"),
        "class-ab-space": ("p20.html", "r5", _col("C", _w("div", "a b ") + _w("i", idx=1)), "C\r\nab-space\r\n"),
        "text": ("p20.html", "r6", _col("T", _w("div", "it")), "T\r\nlead and trail bold\r\nhidden-row\r\n"),
        "span-full": ("p20.html", "r6", _col("T", _w("div", "it") + _w("span", idx=1), attr="fulltext"), "T\r\nlead and trail \r\nhidden-row\r\n"),
        "two-repeats": ("p20.html", "r7", _col("S", _w("ul") + _w("li") + _w("span", idx=1)), "S\r\nx1\r\nx2\r\ny1\r\n"),
    }
    from dump_daemon.uipath_codegen import _extract_list_spec
    import lxml.etree
    entry = ["Web()", "import json", "out = {}"]
    for label, (page, root, columns, _) in cases.items():
        spec = _extract_list_spec(lxml.etree.fromstring("<extract>" + columns + "</extract>"))
        assert isinstance(spec, dict), (label, spec)
        uri = (EXTRACT_PROBE / page).as_uri()
        entry += [f"_web_current().goto({uri!r})",
                  f"out[{label!r}] = _web_extract_data(lambda d: _web_current().locator('#{root}'), None, list_spec={spec!r})"]
    entry.append("print(json.dumps(out))")
    listing = "<extract>" + cases["r4-tp"][2] + "</extract>"
    body = ('<Sequence><Sequence.Variables><Variable x:TypeArguments="x:Object" Name="dt" /></Sequence.Variables>'
            + _extract("<webctrl id='r4' tag='DIV' />", options=listing) + "</Sequence>")
    code = _workflow(tmp_path, _open((EXTRACT_PROBE / "p19.html").as_uri(), body))
    assert "list_spec=" in code
    run = _run_chromium(tmp_path, monkeypatch, code, entry="\n".join(entry))
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    base = EXTRACT_PROBE.as_uri().split("/design/")[0].replace("file://", "file://")
    for label, (_, _, _, measured) in cases.items():
        expected = _measured_table(measured.replace("{base}", "file://")) if measured != "\r\n" else []
        got = [{k: (v.split("/")[-2] if v.startswith("file://") and False else v) for k, v in row.items()} for row in out[label]]
        if "{base}" in measured:
            # The robot served the page over HTTP; here the links resolve against the file URL.
            got = [{k: ("file:///" + v.rsplit("/", 1)[-1] if v.startswith("file://") else v) for k, v in row.items()} for row in got]
            expected = _measured_table(measured.replace("{base}/", "file:///"))
        assert got == expected, label


def test_extract_data_list_shapes_that_returned_no_rows_stay_todo():
    """知見318: <row> と同じ要素で終わる列・<row> と違う先頭の列は、ロボットでは 0 行だった。"""
    from dump_daemon.uipath_codegen import _extract_list_spec
    import lxml.etree
    same = "<row exact='1'>" + _w("ul", idx=1) + _w("li") + _w("span", idx=1) + "</row>" + _col("S", _w("ul", idx=1) + _w("li") + _w("span", idx=1))
    other = "<row exact='1'>" + _w("ul", idx=2) + _w("li") + "</row>" + _col("S", _w("ul", idx=1) + _w("li") + _w("span", idx=1))
    for columns in (same, other):
        assert isinstance(_extract_list_spec(lxml.etree.fromstring("<extract>" + columns + "</extract>")), str)
    assert isinstance(_extract_list_spec(lxml.etree.fromstring("<extract>" + _col("C", "<webctrl tag='div' id='x'/>") + "</extract>")), str)


def test_extract_data_paging_reads_recreated_rows_and_simulate_click(tmp_path, monkeypatch):
    """知見318(実機 run 21): Loading の行も 1 ページとして読む。SimulateClick=False は本物のクリック。"""
    js = (EXTRACT_PROBE / "p21j.html").as_uri()
    code = _workflow(tmp_path, _open(js, ""))
    table = "lambda d: _web_current().locator('#t')"
    nxt = "lambda d: _web_current().locator('#jsnext')"
    entry = "\n".join([
        "Web()", "import json", "out = {}",
        f"out['true'] = _web_extract_data({table}, None, next_link={nxt}, continue_on_error=True, timeout=3000)",
        "out['log-true'] = _web_current().locator('#log').inner_text()",
        f"_web_current().goto({js!r})",
        f"out['false'] = _web_extract_data({table}, None, next_link={nxt}, simulate_click=False, continue_on_error=True, timeout=3000)",
        "out['log-false'] = _web_current().locator('#log').inner_text()",
        "print(json.dumps(out))",
    ])
    run = _run_chromium(tmp_path, monkeypatch, code, entry=entry)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    measured = _measured_table("Name,Val\r\nj1,1\r\nj2,2\r\nLoading,\r\nLoading,\r\nj5,5\r\n")
    # 知見321: クリック前後の待ちを実機に合わせたので、2 つのタイマーで描き直すページでも実機と同じ行になる。
    assert out["true"] == measured and out["false"] == measured
    assert set(out["log-true"].split()) == {"d:false", "u:false", "click:false"}
    assert set(out["log-false"].split()) == {"d:true", "u:true", "click:true"}


def test_extract_data_continue_on_error_hides_only_missing_elements(tmp_path, monkeypatch):
    page = (EXTRACT_PROBE / "p16.html").as_uri()
    code = _workflow(tmp_path, _open(page, ""))
    entry = "\n".join([
        "Web()", "out = []",
        "for css, prev, link in (('#list', None, None), ('#t1', [{'a': '1'}], (lambda d: _web_current().locator('#t1')))):",
        "    try:\n        _web_extract_data(lambda d: _web_current().locator(css), prev, next_link=link, continue_on_error=True, timeout=500)",
        "    except NotImplementedError as error:\n        out.append(str(error))",
        "print(out)",
    ])
    run = _run_chromium(tmp_path, monkeypatch, code, entry=entry)
    assert run.returncode == 0, run.stderr
    assert "not a TABLE" in run.stdout and "already has rows" in run.stdout


def test_extract_data_desktop_stays_todo(tmp_path):
    code = _workflow(tmp_path, _extract("<wnd cls='AVL_AVView' /><ctrl role='table' />"))
    assert "# TODO: Extract Structured Data outside a Web page is unmeasured" in code


def test_new_data_table_default_is_an_empty_list_only_for_extract_data(tmp_path):
    body = ('<Sequence><Sequence.Variables>'
            '<Variable xmlns:sd="clr-namespace:System.Data;assembly=System.Data" x:TypeArguments="sd:DataTable" Default="[New DataTable()]" Name="dt" />'
            '<Variable xmlns:sd="clr-namespace:System.Data;assembly=System.Data" x:TypeArguments="sd:DataTable" Default="[New System.Data.DataTable]" Name="b" />'
            '</Sequence.Variables>' + _open("https://example.test", _extract("<webctrl id='t' tag='TABLE' />")) + '</Sequence>')
    code = _workflow(tmp_path, body)
    # 知見350: Extract Data の出力先でない DataTable の式は変換できず TODO(前は式を文字列にしていた)
    assert "dt = []" in code and "b = None" in code and "New System.Data.DataTable" in code


def test_extract_data_run22_inplace_paging_idx_with_class_and_missing_href(tmp_path, monkeypatch):
    """知見319(実機 run 22)。ページ送りの判定は知見320。"""
    from dump_daemon.uipath_codegen import _extract_list_spec
    import lxml.etree
    page = (EXTRACT_PROBE / "p22.html").as_uri()
    specs = {
        "y-idx1": _col("P", _w("div", "it") + _w("p", "y", 1)),
        "y-idx2": _col("P", _w("div", "it") + _w("p", "y", 2)),
        "x-idx1": _col("P", _w("div", "it") + _w("p", "x", 1)),
        "href": _col("H", _w("div", "it") + _w("a", idx=1), "href") + _col("T", _w("div", "it") + _w("a", idx=1)),
        "max1": _col("P", _w("div", "it") + _w("p", "y", 1)),
        "none": _col("P", _w("div", "it") + _w("p", "z", 1)),
    }
    code = _workflow(tmp_path, _open(page, ""))
    entry = ["Web()", "import json", "out = {}", "root = lambda d: _web_current().locator('#r8')"]
    for label, columns in specs.items():
        spec = _extract_list_spec(lxml.etree.fromstring("<extract>" + columns + "</extract>"))
        extra = ", max_results=1" if label == "max1" else ""
        entry.append(f"out[{label!r}] = _web_extract_data(root, None, list_spec={spec!r}{extra})")
        if label == "none":
            entry.append(f"out['none-merge'] = _web_extract_data(root, [{{'Q': 'q'}}], list_spec={spec!r})")
    entry += [
        "out['inplace'] = _web_extract_data(lambda d: _web_current().locator('#t'), None, "
        "next_link=lambda d: _web_current().locator('#next'), continue_on_error=True, timeout=1000)",
        "out['label'] = _web_current().locator('#label').inner_text()",
        "print(json.dumps(out))",
    ]
    run = _run_chromium(tmp_path, monkeypatch, code, entry="\n".join(entry))
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout.strip().splitlines()[-1])
    assert out["y-idx1"] == [{"P": "a2"}, {"P": "b1"}]
    assert out["y-idx2"] == [{"P": "a3"}]
    assert out["x-idx1"] == [{"P": "a1"}, {"P": "b2"}]
    assert out["href"][0] == {"H": "", "T": "nohref"} and out["href"][1]["H"].endswith("/h")
    assert out["max1"] == [{"P": "a2"}]
    assert out["none"] == [] and out["none-merge"] == [{"Q": "q"}]
    assert out["inplace"] == [{"Name": f"i{n}"} for n in range(1, 7)] and out["label"] == "p2"


def test_extract_data_paging_takes_a_text_node_replaced_by_the_same_text(tmp_path, monkeypatch):
    """知見320(実機 run 23): 前回読んだ後に対象の下で何か変われば、同じ文字でも次のページとして読む。"""
    page = tmp_path / "same.html"
    page.write_text(
        "<table id='t'><tr><th>Name</th></tr><tr><td id='c'>i1</td></tr></table><a id='next' href='#'>Next</a>"
        "<script>let n = 0; next.onclick = e => { e.preventDefault(); if (n++ === 0) c.textContent = 'i1'; };"
        "</script>"
    )
    code = _workflow(tmp_path, _open(page.as_uri(), ""))
    entry = "\n".join([
        "Web()",
        "import json",
        "print(json.dumps(_web_extract_data(lambda d: _web_current().locator('#t'), None, "
        "next_link=lambda d: _web_current().locator('#next'), continue_on_error=True, timeout=1000)))",
    ])
    run = _run_chromium(tmp_path, monkeypatch, code, entry=entry)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout.strip().splitlines()[-1]) == [{"Name": "i1"}, {"Name": "i1"}]


def test_find_element_waits_for_the_dom_and_matches_the_robot(tmp_path, monkeypatch):
    """知見321(実機 run 24〜26): WaitVisible が False・未設定なら非表示でも見つかり、無ければ時間切れでエラー、ContinueOnError で続行。"""
    page = tmp_path / "find.html"
    page.write_text("<div id='hid' style='display:none'>h</div><script>setTimeout(() => {"
                    " const d = document.createElement('div'); d.id = 'late'; document.body.appendChild(d); }, 400);"
                    "</script>", encoding="utf-8")

    def find(el, extra="", timeout=2000):
        return (f'<ui:WaitUiElementAppear WaitVisible="False" WaitActive="True"{extra}>'
                f"{_classic_target('WaitUiElementAppear', f'<webctrl id={el!r} />', timeout)}</ui:WaitUiElementAppear>")
    unset = (f'<ui:WaitUiElementAppear WaitVisible="{{x:Null}}">'
             f"{_classic_target('WaitUiElementAppear', '<webctrl id=\'hid\' />')}</ui:WaitUiElementAppear>")
    body = (find("late") + '<WriteLine Text="late"/>' + find("hid") + unset + '<WriteLine Text="hid"/>'
            + find("nosuch", ' ContinueOnError="True"', 300) + '<WriteLine Text="swallowed"/>'
            + find("nosuch", "", 300) + '<WriteLine Text="unexpected"/>')
    code = _workflow(tmp_path, _open(page.as_uri(), body))
    assert "_web_find_element(" in code and "continue_on_error=True" in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.stdout.splitlines() == ["late", "hid", "swallowed"]
    assert run.returncode != 0 and "Find Element: the element did not appear" in run.stderr


def test_find_element_wait_visible_stays_todo(tmp_path):
    body = (f'<ui:WaitUiElementAppear WaitVisible="True">'
            f"{_classic_target('WaitUiElementAppear', '<webctrl id=\"x\" />')}</ui:WaitUiElementAppear>")
    code = _workflow(tmp_path, _open("http://127.0.0.1/", body))
    assert "# TODO: Find Element with unsupported options (WaitVisible" in code


def test_extract_data_paging_waits_the_delay_then_the_timeout_after_the_click(tmp_path, monkeypatch):
    """知見321(実機 run 25): DelayBetweenPagesMS はクリックの後に待ち、そこから TimeoutMS まで変化を待つ。"""
    page = tmp_path / "slow.html"
    page.write_text(
        "<table id='t'><tr><th>Name</th></tr><tr><td id='c'>i1</td></tr></table><a id='next' href='#'>Next</a>"
        "<script>let n = 0; next.onclick = e => { e.preventDefault();"
        " if (n++ === 0) setTimeout(() => { c.textContent = 'i2'; }, 1500); };</script>"
    )
    code = _workflow(tmp_path, _open(page.as_uri(), ""))
    entry = "\n".join([
        "Web()",
        "import json",
        "print(json.dumps(_web_extract_data(lambda d: _web_current().locator('#t'), None, "
        "next_link=lambda d: _web_current().locator('#next'), continue_on_error=True, timeout=800, "
        "delay_between_pages=1000)))",
    ])
    run = _run_chromium(tmp_path, monkeypatch, code, entry=entry)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout.strip().splitlines()[-1]) == [{"Name": "i1"}, {"Name": "i2"}]


@pytest.mark.parametrize(("mode", "names"), [
    ("st", ["i1", "i2", "Loading", "Loading", "Loading", "Loading", "i5", "i6"]),
    ("st2", ["i1", "i2", "Loading", "Loading", "Loading", "Loading", "i3", "i4", "i5", "i6"]),
])
def test_extract_data_paging_matches_run23_loading_pages(tmp_path, monkeypatch, mode, names):
    """知見320・321(実機 run 23): Loading を挟むページでも、クリックの間合いを含めて実機と同じ行を読む。"""
    page = (EXTRACT_PROBE / "p23.html").as_uri() + "?m=" + mode
    code = _workflow(tmp_path, _open(page, ""))
    entry = "\n".join([
        "Web()", "import json",
        "print(json.dumps(_web_extract_data(lambda d: _web_current().locator('#t'), None, "
        "next_link=lambda d: _web_current().locator('#next'), continue_on_error=True, timeout=3000)))",
    ])
    run = _run_chromium(tmp_path, monkeypatch, code, entry=entry)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout.strip().splitlines()[-1]) == [{"Name": name} for name in names]


def test_window_state_of_ui_browser(tmp_path, monkeypatch):
    """知見323(実機 run 28): Window=[browser.Element] はタブのブラウザーのウィンドウ。最小化から
    Restore すると最小化する前の状態に戻る。"""
    page = tmp_path / "win.html"
    page.write_text("<title>win</title>", encoding="utf-8")
    states = "".join(
        f'<ui:{activity}Window Window="[browser.Element{suffix}]"/><WriteLine Text="{activity}"/>'
        for activity, suffix in (("Restore", ""), ("Maximize", ".getTopLevelWindow()"), ("Minimize", ""),
                                 ("Restore", ""), ("Restore", ""))
    )
    code = _workflow(tmp_path, (
        f'<ui:OpenBrowser Url={quoteattr(page.as_uri())} UiBrowser="[browser]"><ui:OpenBrowser.Body>'
        f'<ActivityAction><Sequence>{states}</Sequence></ActivityAction></ui:OpenBrowser.Body></ui:OpenBrowser>'
    ))
    assert "# TODO" not in code.split("def Web")[1]
    assert code.count("_web_window_state(browser, ") == 5
    # 各操作の後のウィンドウの状態を CDP で読んで出力する。
    probe = (
        "_original = _web_window_state\n"
        "def _web_window_state(page, state):\n"
        "    _original(page, state)\n"
        "    session = page.context.new_cdp_session(page)\n"
        "    window = session.send('Browser.getWindowForTarget')['windowId']\n"
        "    print(session.send('Browser.getWindowBounds', {'windowId': window})['bounds']['windowState'])\n"
        "    session.detach()\n"
    )
    run = _run_chromium(tmp_path, monkeypatch, code + "\n" + probe)
    assert run.returncode == 0, run.stderr
    assert run.stdout.split() == [
        "normal", "Restore", "maximized", "Maximize", "minimized", "Minimize",
        "maximized", "Restore", "normal", "Restore",
    ]


def test_window_state_with_other_window_values_stays_todo(tmp_path):
    code = _workflow(tmp_path, '<ui:MaximizeWindow Window="[window]"/>'
                               '<ui:MaximizeWindow Window="[browser.Element]" ContinueOnError="True"/>')
    assert code.count("# TODO: MaximizeWindow") == 2


def test_window_state_refuses_values_that_are_not_tabs():
    namespace = {}
    exec(compile(WEB_HELPER_SOURCE, "web", "exec"), namespace)
    with pytest.raises(NotImplementedError, match="not a UiBrowser tab"):
        namespace["_web_window_state"](None, "maximized")


@pytest.mark.parametrize("selector", [
    "<html url='M0*' /><webctrl id='x' />",  # url の正規化とワイルドカードの組み合わせは測っていない
    "<html /><webctrl tableRow='1M0' tag='TD' />",  # 値の一部だけを差し込む行番号
    "<html /><webctrl tableRow='M0*' tag='TD' />",
])
def test_dynamic_web_selector_refusals(selector):
    from dump_daemon.uipath_selector import selector_text_to_playwright

    rendered = selector_text_to_playwright(selector, bindings={"M0": "_web_values[0]"})
    assert rendered.expr == ""
    assert "dynamic Web selector attribute" in rendered.warnings[-1]


WILDCARD_PAGE = Path(__file__).parent.parent.joinpath(
    "design/evidence/uipath_web_selector_probe/p31.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("selector, expected", [
    # 知見326(実機 run 30・31): innertext・visibleinnertext・parentid の `*` `?` は値全体のワイルドカード。
    ("<webctrl tag='SPAN' innertext='*10 ent*' />", "Show 10 entries"),
    ("<webctrl tag='SPAN' innertext='?how 2*' />", "show 20 entries"),
    ("<webctrl tag='SPAN' innertext='show*' />", "show 20 entries"),
    ("<webctrl tag='P' innertext='*hid*' />", "vishidend"),
    ("<webctrl tag='P' visibleinnertext='vis*' />", "vishidend"),
    ("<webctrl tag='DIV' class='hero' innertext='*Show*' />", "Show 10 entriesshow 20 entries"),
    ("<webctrl tag='P' innertext='*sp*' />", "  sp  "),
    ("<webctrl parentid='ui-panel-*-content' tag='SPAN' />", "TQWL1/WL2"),
    ("<webctrl parentid='ui-panel-?-content' tag='I' />", "P7"),
    ("<webctrl parentid='Ui-panel-*' tag='B' />", "P9"),
    # matching:innertext='regex' は `^` + 値 + `$` の照合(大文字小文字を区別)。
    ("<webctrl tag='BUTTON' innertext='^StartX$' matching:innertext='regex' />", "StartX"),
    ("<webctrl tag='BUTTON' innertext='Start.' matching:innertext='regex' />", "StartX"),
    ("<webctrl tag='BUTTON' innertext='Start' matching:innertext='regex' idx='2' />", "Start"),
    ("<webctrl tag='DIV' class='g2' /><webctrl tag='BUTTON' innertext='^Start' matching:innertext='regex' />", "Start"),
    ("<webctrl tag='BUTTON' innertext='Start|xStart' matching:innertext='regex' idx='2' />", "StartX"),
    ("<webctrl tag='BUTTON' innertext='Start|xStart' matching:innertext='regex' idx='3' />", "xStart"),
    ("<webctrl tag='P' innertext='a b' matching:innertext='regex' />", "a\nb"),
    ("<webctrl tag='P' innertext=' *sp *' matching:innertext='regex' />", "  sp  "),
    ("<webctrl tag='P' innertext='a.b' matching:innertext='regex' />", "a\nb"),
])
def test_wildcards_and_regex_match_uipath(tmp_path, monkeypatch, selector, expected):
    page = tmp_path / "w.html"
    page.write_text(WILDCARD_PAGE, encoding="utf-8")
    target = _classic_target("GetText", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'))
    assert "TODO" not in code and "WARNING: Web selector" not in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.rstrip("\n") == expected


@pytest.mark.parametrize("selector, error", [
    ("<webctrl tag='SPAN' innertext='*SHOW*' />", "Timeout"),
    ("<webctrl tag='SPAN' innertext='10 ent*' />", "Timeout"),
    ("<webctrl tag='P' visibleinnertext='*hid*' />", "Timeout"),
    ("<webctrl parentid='ui-panel-?-content' tag='SPAN' />", "Timeout"),
    ("<webctrl parentid='ui-PANEL-*' tag='B' />", "Timeout"),
    ("<webctrl tag='BUTTON' innertext='tart' matching:innertext='regex' />", "Timeout"),
    ("<webctrl tag='BUTTON' innertext='RESET' matching:innertext='regex' />", "Timeout"),
    ("<webctrl tag='BUTTON' innertext='^Stop$' matching:innertext='regex' />", "Timeout"),
    ("<webctrl tag='P' innertext='sp' matching:innertext='regex' />", "Timeout"),
    # UiPath は 3 件の一致の最初(Round 1)を返したが、変換は複数一致を曖昧として失敗させる(既存の設計)。
    ("<webctrl tag='BUTTON' innertext='(Round.*|Start|Reset)' matching:innertext='regex' />", "strict mode violation"),
])
def test_wildcards_and_regex_not_found_like_uipath(tmp_path, monkeypatch, selector, error):
    page = tmp_path / "w.html"
    page.write_text(WILDCARD_PAGE, encoding="utf-8")
    target = _classic_target("GetText", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText>'))
    assert "TODO" not in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert error in run.stderr


@pytest.mark.parametrize("selector, expected", [
    ("<webctrl tag='SPAN' innertext='*SHOW*' />", "False"),
    ("<webctrl tag='SPAN' innertext='*10 ent*' />", "True"),
    ("<webctrl parentid='ui-panel-?-content' tag='SPAN' />", "False"),
    ("<webctrl parentid='ui-panel-*-content' tag='SPAN' />", "True"),
    ("<webctrl tag='BUTTON' innertext='^Stop$' matching:innertext='regex' />", "False"),
    ("<webctrl tag='BUTTON' innertext='Start.' matching:innertext='regex' />", "True"),
])
def test_wildcards_and_regex_element_exists_like_uipath(tmp_path, monkeypatch, selector, expected):
    """知見326(実機 run 30 の Element Exists)。"""
    page = tmp_path / "w.html"
    page.write_text(WILDCARD_PAGE, encoding="utf-8")
    target = _classic_target("UiElementExists", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(),
        f'<ui:UiElementExists Exists="[found]">{target}</ui:UiElementExists><WriteLine Text="[found]"/>'))
    assert "TODO" not in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == expected


@pytest.mark.parametrize("body, error", [
    # 直接の親と ID を持つ最も近い祖先で、ワイルドカードの結果が違う。
    ('<div id="p-1"><div><b>x</b></div></div>', "direct parent and nearest ID ancestor disagree"),
    ('<p id="r"></p><script>document.getElementById("r").textContent = "a" + String.fromCharCode(13) + "b";</script>',
     "carriage return"),
])
def test_wildcard_parentid_and_regex_fail_when_unconfirmed(tmp_path, monkeypatch, body, error):
    page = tmp_path / "w.html"
    page.write_text("<title>w</title>" + body, encoding="utf-8")
    selector = ("<webctrl parentid='p-*' tag='B' />" if "<b>" in body
                else "<webctrl tag='P' innertext='a.b' matching:innertext='regex' />")
    target = _classic_target("GetText", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert error in run.stderr


@pytest.mark.parametrize("suffix, reason", [
    ("<webctrl tag='B' innertext='x' matching:innertext='exact' />", "matching modifier"),
    ("<webctrl tag='B' innertext='x' matching:innertext='fuzzy' />", "matching modifier"),
    ("<webctrl tag='B' id='x' matching:id='regex' />", "matching modifier"),
    ("<webctrl tag='B' matching:innertext='regex' />", "matching modifier"),
    ("<webctrl tag='B' innertext='a\\d' matching:innertext='regex' />", "regex syntax"),
    ("<webctrl tag='B' innertext='(?i)a' matching:innertext='regex' />", "regex syntax"),
    ("<webctrl tag='B' innertext='[a-z-[b]]' matching:innertext='regex' />", "regex syntax"),
    ("<webctrl tag='B' innertext='a\\*' />", "wildcard"),
    ("<webctrl tag='B' innertext='[]a]' matching:innertext='regex' />", "regex syntax"),
    ("<webctrl tag='B' innertext='[^]a]' matching:innertext='regex' />", "regex syntax"),
    ("<webctrl tag='B' innertext='[[:alpha:]]' matching:innertext='regex' />", "regex syntax"),
    ("<webctrl tag='B' innertext='*' />", "only *"),
    ("<webctrl tag='B' parentid='**' />", "only *"),
    ("<webctrl tag='B' visibleinnertext='*' />", "only *"),
    ("<webctrl tag='B' innertext='{{v}}' matching:innertext='regex' />", "wildcard or dynamic"),
    ("<webctrl tag='B' innertext='x' fuzzylevel:innertext='0.5' />", "invalid Web selector XML"),
])
def test_unmeasured_matching_modifiers_are_todo(suffix, reason):
    rendered = selector_text_to_playwright("<html title='t' />" + suffix)
    assert not rendered.expr
    assert any(reason in warning for warning in rendered.warnings)


def test_matching_modifier_on_html_node_or_with_bound_value_is_todo():
    rendered = selector_text_to_playwright("<html title='t' matching:title='regex' /><webctrl tag='B' />")
    assert not rendered.expr
    rendered = selector_text_to_playwright(
        "<html title='t' /><webctrl tag='B' innertext='M0' matching:innertext='regex' />", bindings={"M0": "_web_values[0]"})
    assert not rendered.expr


CSS_PAGE = Path(__file__).parent.parent.joinpath(
    "design/evidence/uipath_web_selector_probe/p32.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("selector, expected", [
    # 知見327(実機 run 32): ページ全体の CSS の一致を tag で絞り、文書順に数える。
    ("<webctrl css-selector='div.focused.pending' tag='DIV' />", "A1"),
    ("<webctrl css-selector='div.focused.running' tag='DIV' />", "A2"),
    ("<webctrl css-selector='.pending' tag='P' />", "P1"),
    ("<webctrl css-selector='div.focused span' tag='SPAN' />", "S1"),
    ("<webctrl css-selector='#a2' tag='DIV' />", "A2"),
    ("<webctrl css-selector='.cell &gt; div' tag='DIV' />", "S1"),
    ("<webctrl css-selector='span' tag='SPAN' idx='2' />", "S2"),
    ("<webctrl css-selector=' body div.other span ' tag='SPAN' />", "S2"),
    ("<webctrl css-selector='div.focused span' tag='SPAN' idx='1' />", "S1"),
    ("<webctrl css-selector='BODY&gt;DIV&gt;SPAN' tag='SPAN' />", "S2"),
])
def test_general_css_selector_matches_uipath(tmp_path, monkeypatch, selector, expected):
    page = tmp_path / "c.html"
    page.write_text(CSS_PAGE, encoding="utf-8")
    target = _classic_target("GetText", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'))
    assert "TODO" not in code and "WARNING: Web selector" not in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == expected


@pytest.mark.parametrize("selector, expected", [
    ("<webctrl css-selector='div.focused iframe' tag='IFRAME' />", "True"),
    ("<webctrl css-selector='DIV.FOCUSED.PENDING' tag='DIV' />", "False"),
    ("<webctrl css-selector='DIV.focused.pending' tag='DIV' />", "True"),
    ("<webctrl css-selector='div.focused.pending' tag='SPAN' />", "False"),
])
def test_general_css_selector_element_exists_like_uipath(tmp_path, monkeypatch, selector, expected):
    page = tmp_path / "c.html"
    page.write_text(CSS_PAGE, encoding="utf-8")
    target = _classic_target("UiElementExists", selector, timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(),
        f'<ui:UiElementExists Exists="[found]">{target}</ui:UiElementExists><WriteLine Text="[found]"/>'))
    assert "TODO" not in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == expected


@pytest.mark.parametrize("suffix, reason", [
    ("<webctrl css-selector='div:not(.a)' tag='DIV' />", "css-selector syntax"),
    ("<webctrl css-selector='div, span' tag='DIV' />", "css-selector syntax"),
    ("<webctrl css-selector='div[x]' tag='DIV' />", "css-selector syntax"),
    ("<webctrl css-selector='div + span' tag='SPAN' />", "css-selector syntax"),
    ("<webctrl css-selector='&gt; div' tag='DIV' />", "css-selector syntax"),
    ("<webctrl css-selector='div.focused iframe span' tag='SPAN' />", "iframe"),
    ("<webctrl css-selector='body&gt;iframe' /><webctrl tag='SPAN' />", "iframe"),
    ("<webctrl css-selector='div.focused iframe' tag='IFRAME' /><webctrl tag='SPAN' />", "iframe"),
    ("<webctrl css-selector='div.focused #f1' tag='IFRAME' /><webctrl tag='SPAN' />", "iframe"),
])
def test_unmeasured_css_selector_is_todo(suffix, reason):
    rendered = selector_text_to_playwright("<html title='t' />" + suffix)
    assert not rendered.expr
    assert any(reason in warning for warning in rendered.warnings)


def test_general_css_selector_with_several_matches_fails(tmp_path, monkeypatch):
    """実機 run 32 の c-multi は最初の A1 を返したが、変換は複数一致を曖昧として失敗させる。"""
    page = tmp_path / "c.html"
    page.write_text(CSS_PAGE, encoding="utf-8")
    target = _classic_target("GetText", "<webctrl css-selector='div.focused' tag='DIV' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText>'))
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "strict mode violation" in run.stderr


IDX_PAGE = (Path(__file__).parents[1] / "design/evidence/uipath_web_selector_probe/p33.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("parent, child, expected", [
    # 実機 run 33(知見328): 途中のノードが複数に一致すると、最初の要素の子孫だけを探す。
    ("tag='DIV' class='grp'", "tag='SPAN' idx='1'", "A1"),
    ("tag='DIV' class='grp'", "tag='SPAN' idx='3'", None),
    ("tag='DIV' class='grp'", "tag='SPAN' idx='5'", None),
    ("tag='DIV' class='grp'", "tag='SPAN' id='b2'", None),
    ("tag='DIV' id='g2'", "tag='SPAN' idx='2'", "B2"),
    ("tag='DIV' class='grp' idx='2'", "tag='SPAN' idx='1'", "B1"),
    ("tag='DIV' class='nest'", "tag='SPAN' idx='2'", "X2"),
    ("tag='DIV' class='nest'", "tag='SPAN' idx='4'", "X4"),
    ("tag='DIV' class='nest'", "tag='SPAN' idx='5'", None),
    ("tag='DIV' class='z'", "tag='SPAN' idx='1'", None),
    ("tag='DIV' class='z'", "tag='SPAN'", None),
])
def test_nodes_below_a_multiply_matched_node_search_only_the_first(tmp_path, monkeypatch, parent, child, expected):
    page = tmp_path / "i.html"
    page.write_text(IDX_PAGE, encoding="utf-8")
    target = _classic_target("GetText", f"<webctrl {parent} /><webctrl {child} />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText><WriteLine Text="[value]"/>'))
    assert "TODO" not in code and "WARNING: Web selector" not in code
    run = _run_chromium(tmp_path, monkeypatch, code)
    if expected is None:
        assert run.returncode != 0 and "Timeout" in run.stderr, run.stderr
    else:
        assert run.returncode == 0, run.stderr
        assert run.stdout.strip() == expected


def test_node_with_ignored_attributes_keeps_strict_mode_for_its_descendants(tmp_path, monkeypatch):
    """無視した属性(autocapitalize)で最初の親が UiPath と変わりうるので、.first を付けず複数一致で失敗させる。"""
    page = tmp_path / "i.html"
    page.write_text(IDX_PAGE, encoding="utf-8")
    target = _classic_target("GetText", "<webctrl tag='DIV' class='grp' autocapitalize='off' /><webctrl tag='SPAN' />", timeout=500)
    code = _workflow(tmp_path, _open(page.as_uri(), f'<ui:GetText Text="[value]">{target}</ui:GetText>'))
    [line] = [line for line in code.splitlines() if "_web_get_text(lambda" in line]
    assert ".first" not in line and "locator" in line
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode != 0
    assert "strict mode violation" in run.stderr


def test_aaname_wildcard_with_surrounding_spaces_is_todo():
    result = selector_text_to_playwright("<html title='Demo'/><webctrl tableRow='1' aaname='   *   '/>")
    assert not result.expr
    assert "surrounding spaces" in result.warnings[-1]
