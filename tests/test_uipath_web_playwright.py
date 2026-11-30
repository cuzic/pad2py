"""知見297: Web W1 の生成とローカル Chromium での実行。"""
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pytest

from dump_daemon.uipath_codegen import generate_python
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


def _classic_target(activity, selector):
    return (
        f'<ui:{activity}.Target><ui:Target Selector={quoteattr(selector)} TimeoutMS="2000"/>'
        f'</ui:{activity}.Target>'
    )


def _open(url, body=""):
    return (
        f'<ui:OpenBrowser Url={quoteattr(url)}><ui:OpenBrowser.Body><ActivityAction>'
        f'<Sequence>{body}</Sequence></ActivityAction></ui:OpenBrowser.Body></ui:OpenBrowser>'
    )


def _run_chromium(tmp_path, monkeypatch, code):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        if not Path(driver.chromium.executable_path).is_file():
            pytest.skip("playwright install chromium is required")
    monkeypatch.setenv("PAD2PY_WEB_HEADLESS", "1")
    monkeypatch.setenv("PAD2PY_WEB_PROFILE", str(tmp_path / "profile"))
    monkeypatch.delenv("PAD2PY_WEB_CDP_ENDPOINT", raising=False)
    script = tmp_path / "web.py"
    script.write_text(code + "\nWeb()\n", encoding="utf-8")
    return subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("suffix, reason", [
    ("<webctrl tag='BUTTON' idx='1'/>", "idx"),
    ("<webctrl tag='IFRAME'/><webctrl tag='BUTTON'/>", "iframe"),
    ("<webctrl tag='BUTTON' id='save*'/>", "wildcard"),
    ("<webctrl aaname='Save'/>", "no mappable"),
])
def test_unconfirmed_selector_clauses_are_todo(suffix, reason):
    result = selector_text_to_playwright("<html title='Demo'/>" + suffix)
    assert not result.expr
    assert reason in result.warnings[-1]


def test_selector_escapes_css_values_and_keeps_css_engine():
    result = selector_text_to_playwright(
        """<html title='Demo'/><webctrl tag='DIV' id='a&quot;b'/><webctrl name='field' aaname='Field'/>"""
    )
    assert result.expr.count(".locator('css=") == 2
    assert r'\\22 ' in result.expr
    assert "aaname" in result.warnings[0]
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
        <title>W1 Form</title><main id="form">
        <input name="message"><output id="result"></output></main>
        <script>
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
    result = _classic_target("GetText", page + "<webctrl id='result'/>")
    code = _workflow(tmp_path, _open(html.as_uri(),
        f'<ui:TypeInto Text="Hello W1">{field}</ui:TypeInto>'
        f'<uix:NClick ClickType="Single" MouseButton="Left" TimeoutMS="2000"><uix:NClick.Target>'
        f'<uix:TargetAnchorable ScopeSelectorArgument={quoteattr(page)} FullSelectorArgument={button}/>'
        f'</uix:NClick.Target></uix:NClick>'
        f'<ui:GetText Text="[result]">{result}</ui:GetText><WriteLine Text="[result]"/>'
    ))
    assert "timeout=_vb_num('2000')" in code
    assert "_web_type_into(_web_select(" in code and "_web_get_text(_web_select(" in code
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
    other.write_text("<title>Other</title>", encoding="utf-8")
    end = tmp_path / "end.html"
    end.write_text("<title>End</title><p id='message'>navigated</p>", encoding="utf-8")
    page = quoteattr("<html title='Start'/>")
    target = _classic_target("GetText", "<html title='End'/><webctrl id='message'/>")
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
    code = _workflow(tmp_path, _open(start.as_uri()) + _open(other.as_uri(), scope) + card)
    run = _run_chromium(tmp_path, monkeypatch, code)
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == "navigated"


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
    code = generate_project_python(entry)
    assert code.count("def _web_context(") == 1
    assert "Next()" in code and "_web_current().goto(" in code
    compile(code, str(entry), "exec")
