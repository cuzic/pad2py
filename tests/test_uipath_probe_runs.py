"""実機 probe の run(XAML・HTML・ロボット出力の 3 つ組)を、生成 Python の Chromium 実行と比べる。

design/evidence/uipath_web_selector_probe の run N は、genN.py(run 1 は gen.py)が作る XAML を
UiPath Robot が pN.html で動かし、AppendLine の出力を results.txt の「run N」に残したもの。
ここでは同じ XAML を変換し、同じ HTML をローカルの HTTP で配って動かし、出力をラベルごとに比べる。

XAML は実行環境に合わせて次だけ差し替える: URL のホスト、出力ファイルの場所、BrowserType="Edge"
(Chromium で動かす)、Catch の `ex.GetType().Name + ": " + ex.Message...`(変換後に Python の例外の型名へ)。
比べないもの: ページのイベントの記録(LOG の行。前の活動の TODO・拒否、イベントの trusted・focus の順、時刻で変わり、
読んだ Get Text の正しさを表さない。知見334)、例外の文言、時間の計測(ms=・end=・MS・T0 の行)、空き容量(free=)、ウィンドウの大きさ(run 28 の S の行。画面の大きさと Playwright の固定の
viewport・headless の document.hidden で変わる。知見323)、NBSP と置換文字の違い、URL のポート。ロボットの例外は ERR かどうかだけ、
生成コードの例外は型が REFUSALS なら ERR、他は crash。REFUSALS の Error は Playwright の例外の基底なので、
strict mode 以外(ページの読み込み失敗など)も refuse に入りうる(今の refuse はすべて意図した拒否)。

ラベルごとの分類:
- match: ロボットと同じ行を出した。
- todo: 変換器がその try ブロックに TODO を出した(変換しなかった)。
- refuse: ロボットは成功し、生成コードは例外になった(知見で決めた「失敗する側」の差。例: 複数一致の strict mode)。
- crash: 生成コードが REFUSALS 以外の例外(NameError など、変換しそこねた式)で落ちた。変換器のバグだが黙ってはずれない。
- wrong: それ以外(値が違う・ロボットの失敗を成功にした・行が無い)。0 でなければ変換の意味がずれている。
"""
import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from dump_daemon.uipath_codegen import generate_python
from dump_daemon.uipath_dsl import parse_workflow_file

PROBE = Path(__file__).resolve().parents[1] / "design/evidence/uipath_web_selector_probe"
# 他の run N は pN.html(知見の各 run の記述)。run 26 は p26.html が無いが、最初の活動で p24.html へ移る。
PAGES = {1: "idx.html", 17: "p17a.html", 18: "p17a.html", 21: "p21j.html"}
STATUS = re.compile(r"^(.+?)\|(OK|ERR)(\|.*)?$")
# run 28 がページから読むウィンドウの大きさ(知見323・335)。headless では Maximize が 800x600、Minimize で hidden に
# ならず、ウィンドウの操作の効果はここでは確かめられない(読みは状態の行だけを比べる)。
WINDOW_SIZE = re.compile(r"^S \S+ \d+x\d+/\d+x\d+ hidden=(?:true|false)$")
CATCH = 'ex.GetType().Name + ": " + ex.Message.Replace(vbCr, " ").Replace(vbLf, " ")'
# 生成コードが「失敗する側」に倒すときの例外(Playwright の strict mode・時間切れ、ヘルパーの明示的な拒否)。
# NameError・AttributeError・TypeError などは変換しそこねた式なので、ロボットの ERR とも一致させない。
REFUSALS = {"Error", "TimeoutError", "RuntimeError", "ValueError", "NotImplementedError"}
# ロボット側の説明できない失敗(比べない)。run 3 の a21 の innertext は SelectorNotFound(最も近い一致 100%)だったが、
# 同じセレクタの aaname・visibleinnertext は直前・直後に成功し、同じ形の run 10 の l2(<div><span>…</span></div>)は読めた。
# 暫定: VM が空いたら a21 を測り直す。生成コードの値は固定して比べる。
# 実行の前に置いたファイル(run 35 の Append Line。実機では実行前に PowerShell で作った。知見340)。
FILES = {35: {"al0.txt": b"", "alk.txt": b"k"}}
ROBOT_ANOMALIES = {3: {"attr-a21-innertext#1": ["attr-a21-innertext|OK|[only child]"]}}

# run: (match, todo, refuse, crash)。変換を広げて数が変わったら、wrong が 0 のままであることを見て更新する。
# run 34 の DelayMS の行は時刻(DateTime.UtcNow)の TODO で todo になる(待つ時間は比べない)。ContinueOnError・WaitVisible の
# 一部の行は、TODO で活動を飛ばした結果がたまたまロボットと同じになり match に数えられる(知見340)。
# run 17・19・20 の refuse は行の無い表の Output Data Table(列が分からない)、run 16 は入れ子の表の Extract Data。
EXPECTED = {
    1: (18, 1, 3, 0), 2: (12, 0, 0, 0), 3: (116, 1, 2, 0), 4: (30, 0, 0, 0), 5: (33, 0, 1, 0),
    6: (21, 0, 3, 0), 7: (27, 0, 3, 0), 8: (4, 0, 18, 0), 9: (11, 1, 1, 0), 10: (138, 3, 0, 0),
    11: (23, 1, 0, 0), 12: (11, 0, 0, 0), 13: (14, 1, 0, 0), 14: (11, 1, 0, 0), 15: (18, 0, 0, 0),
    16: (23, 0, 1, 0), 17: (12, 0, 1, 0), 18: (12, 0, 0, 0), 19: (14, 0, 1, 0), 20: (11, 2, 1, 0),
    21: (7, 0, 0, 0), 22: (6, 0, 0, 0), 23: (8, 0, 0, 0), 24: (16, 4, 0, 0), 25: (14, 2, 0, 0),
    26: (10, 0, 0, 0), 27: (8, 0, 3, 0), 28: (17, 0, 0, 0), 29: (12, 0, 1, 0), 30: (21, 1, 2, 0),
    31: (7, 1, 0, 0), 32: (13, 1, 1, 0), 33: (11, 0, 0, 0), 34: (14, 14, 0, 0), 35: (6, 1, 0, 0),
    39: (33, 0, 0, 0),
}


def _robot_sections():
    sections, current = {}, None
    for line in (PROBE / "results.txt").read_text(encoding="utf-8").split("\n"):
        if match := re.match(r"#+ run (\d+)", line):
            current = sections[int(match[1])] = []
        elif current is not None and not line.startswith("#"):
            current.append(line)
    return sections


def _normalize(lines, refusals=None):
    """refusals を渡すと(生成コード側)、その例外の ERR だけを `label|ERR` にし、他は型名を残す。"""
    out = []
    for line in lines:
        line = line.rstrip("\r")
        if line in ("", "DONE") or line.startswith(("free=", "MS ", "T0 ")) or WINDOW_SIZE.match(line):
            continue
        if (match := STATUS.match(line)) and match[2] == "ERR" and (refusals is None or (match[3] or "|")[1:] in refusals):
            line = f"{match[1]}|ERR"
        # results.txt は run 3 の NBSP(a30 の &nbsp;)を置換文字で残している(記録したときの文字コード)。
        # 生成コードはローカルの HTTP の空きポートで動くので、ページの URL を実機の 8765 に揃える。
        line = re.sub(r"http://127\.0\.0\.1:\d+/", "http://127.0.0.1:8765/", line)
        out.append(re.sub(r"\b(ms|end)=\d+", r"\1=N", line).replace("\xa0", "\ufffd"))
    return out


def _records(lines):
    """状態行(label|OK・label|ERR)で区切り、その前の値の行と合わせる。同じラベルは出現順に #1, #2…。
    ページのイベントの記録(`LOG ` の行)のラベルは除く(番号は数える)。"""
    records, pending, counts = {}, [], {}
    for line in lines:
        if match := STATUS.match(line):
            counts[match[1]] = index = counts.get(match[1], 0) + 1
            if not any(value.startswith("LOG ") for value in pending):
                records[f"{match[1]}#{index}"] = [*pending, line]
            pending = []
        else:
            pending.append(line)
    if pending:
        records["<tail>"] = pending
    return records


def _try_end(lines, start):
    """lines[start] の try: が except 節まで含めて終わる位置。"""
    indent = len(lines[start]) - len(lines[start].lstrip())
    for end in range(start + 1, len(lines)):
        line = lines[end]
        if line.strip() and len(line) - len(line.lstrip()) <= indent and not line.lstrip().startswith("except"):
            return end
    return len(lines)


def _todo_labels(code):
    """自分の行(入れ子の try の中を除く)に TODO がある try ブロックが書くラベル(`'label|OK` の形で書く)。"""
    lines, labels = code.splitlines(), set()
    for i, line in enumerate(lines):
        if line.strip() != "try:":
            continue
        own, j, end = [], i + 1, _try_end(lines, i)
        while j < end:
            if lines[j].strip() == "try:":
                j = _try_end(lines, j)
                continue
            own.append(lines[j])
            j += 1
        if any("TODO" in inner for inner in own):
            labels |= set(re.findall(r"'([^'|]+)\|OK", "\n".join(own)))
    return labels


def _classify(robot, generated, todo):
    result = {"match": [], "todo": [], "refuse": [], "crash": [], "wrong": []}
    for label in sorted(set(robot) | set(generated)):
        expected, actual = robot.get(label), generated.get(label)
        if expected == actual:
            result["match"].append(label)
        elif label.rsplit("#", 1)[0] in todo:
            result["todo"].append(label)
        elif actual and re.search(r"\|ERR\|\w+$", actual[-1]):
            result["crash"].append(label)
        elif expected and actual and (status := STATUS.match(expected[-1])) and status[2] == "OK" \
                and actual[-1].endswith("|ERR"):
            result["refuse"].append(label)
        else:
            result["wrong"].append((label, expected, actual))
    return result


def test_records_and_classification():
    robot = _records(_normalize(["v=[1]", "a|OK", "b|ERR|Timeout: x", "c|OK", "c|OK", "d|OK", "e|ERR|X", "f|OK",
                                 "MS a 12"]))
    assert "g#1" not in _records(["LOG x", "g|OK"]) and _records(["LOG x", "g|OK", "g|OK"]) == {"g#2": ["g|OK"]}
    assert robot["a#1"] == ["v=[1]", "a|OK"] and robot["b#1"] == ["b|ERR"] and robot["c#2"] == ["c|OK"]
    generated = _records(_normalize(["v=[2]", "a|OK", "b|OK", "c|OK", "c|ERR|Error", "d|ERR|NameError",
                                     "e|ERR|NameError", "f|ERR|AttributeError"], REFUSALS))
    code = ("    try:\n        # TODO: x\n        w('d|OK')\n        try:\n            w('f|OK')\n"
            "        except Exception:\n            pass\n    except Exception:\n        w('d|ERR|')\n"
            "    try:\n        w('a|OK')\n")
    assert _todo_labels(code) == {"d"}  # 外側の TODO は入れ子の f に広げない
    result = _classify(robot, generated, _todo_labels(code))
    assert result["match"] == ["c#1"] and result["todo"] == ["d#1"] and result["refuse"] == ["c#2"]
    assert result["crash"] == ["e#1", "f#1"]
    assert [label for label, *_ in result["wrong"]] == ["a#1", "b#1"]


class _Quiet(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PROBE), **kwargs)

    def log_message(self, *args):
        pass


def _convert(n, base, work):
    gen = PROBE / ("gen.py" if n == 1 else f"gen{n}.py")
    xaml, out = work / f"run{n}.xaml", work / f"out{n}.txt"
    subprocess.run([sys.executable, str(gen), str(xaml), PAGES.get(n, f"p{n}.html")], cwd=PROBE, check=True)
    text = xaml.read_text(encoding="utf-8")
    # 書き先を差し替えないと cwd に変な名前のファイルを作る。ホストを差し替えないと実機の URL を開く。
    assert "C:\\pad2py-verify\\out.txt" in text and "http://127.0.0.1:8765/" in text
    assert not re.search(r'Url="(?!http://127\.0\.0\.1:8765/)', text)
    for page in re.findall(r"127\.0\.0\.1:8765/([^\"?]+)", text):
        assert (PROBE / page).is_file() or (n, page) == (26, "p26.html"), page
    catches = text.count(CATCH)
    files = work / f"files{n}"
    files.mkdir(exist_ok=True)
    for name, data in FILES.get(n, {}).items():
        (files / name).write_bytes(data)
    text = (text
            .replace("http://127.0.0.1:8765/", base)
            .replace("C:\\pad2py-verify\\out.txt", str(out))
            .replace("C:\\pad2py-verify\\", str(files) + os.sep)
            .replace(' BrowserType="Edge"', "")
            .replace(CATCH, '""'))
    xaml.write_text(text, encoding="utf-8")
    # Catch の式は .NET の型名を使うので、変換後に Python の例外の型名へ置き換える。
    code, replaced = re.subn(r"\|ERR\|', ''\)", "|ERR|', type(ex).__name__)", generate_python(parse_workflow_file(xaml)))
    assert replaced == catches, (replaced, catches)
    script = work / f"run{n}.py"
    script.write_text(code + "\nMain()\n", encoding="utf-8")
    return code


def _execute(n, work, env):
    script, out = work / f"run{n}.py", work / f"out{n}.txt"
    run = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=600,
                         env={**env, "PAD2PY_WEB_PROFILE": str(work / f"profile{n}")})
    generated = out.read_text(encoding="utf-8").split("\n") if out.exists() else []
    return run, _records(_normalize(generated, REFUSALS))


@pytest.fixture(scope="module")
def probe_runs(tmp_path_factory):
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as driver:
        if not Path(driver.chromium.executable_path).is_file():
            pytest.skip("playwright install chromium is required")
    work = tmp_path_factory.mktemp("probe")
    env = {key: value for key, value in os.environ.items() if key != "PAD2PY_WEB_CDP_ENDPOINT"}
    env["PAD2PY_WEB_HEADLESS"] = "1"
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Quiet)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_port}/"
        codes = {n: _convert(n, base, work) for n in EXPECTED}
        # Chromium の実行だけを並べる(全 run で約 1 分)。
        with ThreadPoolExecutor(8) as pool:
            futures = {n: pool.submit(_execute, n, work, env) for n in EXPECTED}
            yield {n: (*future.result(), codes[n]) for n, future in futures.items()}
    finally:
        server.shutdown()
        server.server_close()


def test_every_robot_run_has_an_expectation():
    assert sorted(_robot_sections()) == sorted(EXPECTED)


@pytest.mark.parametrize("n", sorted(EXPECTED))
def test_probe_run_matches_robot_output(probe_runs, n):
    run, generated, code = probe_runs[n]
    assert run.returncode == 0, run.stderr[-2000:]
    robot = _records(_normalize(_robot_sections()[n]))
    for label, value in ROBOT_ANOMALIES.get(n, {}).items():
        expected, actual = robot.pop(label), generated.pop(label)
        assert expected[-1].endswith("|ERR") and actual == value, (expected, actual)
    result = _classify(robot, generated, _todo_labels(code))
    assert result["wrong"] == []
    assert tuple(len(result[key]) for key in ("match", "todo", "refuse", "crash")) == EXPECTED[n], result
