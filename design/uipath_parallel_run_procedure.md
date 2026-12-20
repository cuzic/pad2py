# UiPath と生成 Python の並行稼働で結果を比べる手順（手順書だけ、道具は作らない）

2026-12-20 作成。design/uipath_migration_no_cost_todo.md 節 4 の 2 つ目。実業務の 1 つのプロセスを UiPath から
生成 Python へ切り替える前に、同じ入力で両方を動かし、結果が同じことを確かめる。道具は既存のもの
（UiPath Robot、生成コード、diff）だけを使う。比べる道具を作るかは、この手順で何度か回してから決める。

## 0. 対象を選ぶ

- `tools.uipath_todo_rank` で「変換し終えた」単位（生成コードに `# TODO` が無い）から選ぶ。TODO が残る単位は人が
  仕上げてから。TODO のうち実行時に止まるのは条件・反復対象・Switch の式だけで（知見344・346）、ほかの TODO は
  コメントだけでその活動を黙って飛ばす。TODO を残したまま並行稼働しない。
- `# WARNING:` の行（セレクターの属性を無視した、など）は TODO に数えないので、変換し終えた単位にも残る。
  生成コードを `# WARNING:` で検索し、その活動の結果を重点的に比べる。
- 外に作用する活動を先に洗い出す: メール送信、Outlook のメールの既読化・移動・削除、Orchestrator のキュー、
  Web フォームの送信、DB への書き込み（Execute Non Query・Insert・Bulk Insert）、HTTP Client、Start Process・
  Kill Process、Invoke PowerShell・VBScript、Delete File・Move File、共有フォルダへの書き込み、業務システムの更新。
  含むなら 1 で隔離する。二重に処理すると取り消せないものは並行稼働しない。
- Retry Scope と Catch の中に外への作用があるものは特に注意する。System.Exception の Catch と Retry Scope は、
  Python だけで起きた失敗でも Catch に入り、本体を繰り返す（既知の違い）。

## 1. 入力と出力を分ける

- 入力: 入力ファイル・Config（Excel など）・Orchestrator のアセット・メールボックス・Web ページ・画面の状態。両方に同じ
  ものを渡す。ファイルは実行ごとにコピーを 2 つ作り、片方ずつに渡す。メールを既読にする・移すなど入力を使い切る
  プロセスは、実行ごとに入力を元に戻すか、テスト用のメールボックスを 2 つ用意する（先に動かした側が後の側の入力を変える）。
- 引数: 生成した関数の In・InOut 引数は省略でき、省略するか None を渡すと XAML の既定値（無ければ型の既定値）になる
  （知見350）。関数名は x:Class から作る（`Main` とは限らない）。Orchestrator から入力を渡して動かしたときは、同じ値を
  引数名を付けて渡して呼ぶ。C# の式の既定値は変換しない（TODO）。
- 出力: 書き込むファイル・ログ・標準出力・送るメール・更新するデータ。出力先を片方ずつ別のフォルダにする。
  - 出力先が変数や Config なら、その値だけを変える（XAML そのものは変えない）。
  - 相対パスは、Python では実行時のカレントディレクトリが基準になる（知見82）。Python はその単位専用のフォルダを
    カレントにして動かす。
  - 出力先が絶対パスのリテラルなら、両方が同じファイルに書く。Append Line は追記なので、片方を動かしたら出力を退避し、
    元に戻してからもう片方を動かす。
- 外への作用は、テスト用の宛先・テスト環境・読み取りだけの権限に向ける。できなければ、その活動の手前で止めて
  渡そうとした値を記録し、値を比べる（作用そのものは比べない）。

## 2. 動かす

- UiPath: いつもの Robot で、1 の入力・出力の設定で動かす。Robot のログ（Information 以上）を残す。
- Python: 生成コードを Windows で動かす（デスクトップの操作は pywinauto、Web は Playwright）。
  - Python のバージョンと UTF-8 モード（`-X utf8`・`PYTHONUTF8`）を記録し、毎回同じにする。文字コードを指定しない
    ファイルの読み書きは、これで変わる（3.15 から UTF-8 モードが既定、PEP 686）。
  - 生成コードは logging を設定しない。Python の既定では WARNING 未満が出ないので、呼ぶ側で
    `logging.basicConfig(level=logging.INFO, filename=…, encoding="utf-8")` を設定してから関数を呼ぶ（Robot の既定で
    Trace が記録されないのと同じく debug は出さない。`encoding` が無いと、表せない文字の行がファイルに残らない）。
  - Write Line と Message Box は `print` になり、logging には出ない。標準出力もファイルに残し、`PYTHONIOENCODING=utf-8`
    を付ける。Message Box は Python では止まらずに先へ進む。
  - Web: `PAD2PY_WEB_CDP_ENDPOINT` が設定されていないことを確かめる（あると既に開いているブラウザーにつながる）。
    `PAD2PY_WEB_PROFILE` はプロファイルのフォルダ（無ければスクリプトの横の `.pad2py-web`）。永続なので、ログイン状態や
    Cookie が実行をまたいで残る。UiPath 側のブラウザーの状態と揃える（両方ログアウトから始める、など）。
    `PAD2PY_WEB_HEADLESS` は使わない（画面のある状態で UiPath と同じ条件にする）。
- 同じ画面を両方が同時に操作することはできないので、デスクトップ・Web の操作を含むプロセスは順に動かす
  （同じ入力のコピーから）。画面を操作しないプロセスでも、Kill Process や共有の Excel・Outlook が互いに干渉するので、
  同時には動かさない。順に動かす間に入力元のシステムの状態が変わるなら、その差は 3 で除いて記録する。

## 3. 比べる

- テキストの出力ファイル: バイト単位で比べる（`fc /b` か `diff`）。違えば、文字コード（BOM の有無）・改行（CRLF/LF）・
  末尾の改行を先に見る。
  - Encoding も UseDefaultEncoding も無い Append Line を、UiPath は Windows プロジェクトで BOM 付きの UTF-8 で書いた
    （知見340）が、生成コードは文字コードを指定せずに書く（Python の既定。日本語の Windows で UTF-8 モードでなければ
    cp932）。コーパスのこの形は Legacy 時代のプロジェクトだけで、測っていないので変えていない。違いが出たら、その
    プロジェクトの UiPath の出力の文字コードを記録する。
  - Write Text File は、生成コードは常に BOM 無しの UTF-8 で書く。UiPath 側は測っていない。
- Excel・Word・PowerPoint: 生成コードは openpyxl・python-docx・python-pptx で書くので、バイトでは比べられない。
  セルの値・テキストで比べる。数式のセルを読むと、生成コードは計算結果ではなく数式の文字列を読む（`data_only` 無し）。
- ログ: Log Message の Level は Trace→debug・Info→info・Warn→warning・Error→error・Fatal→critical（知見341）。
  メッセージの文面と順序を比べる。時刻・Robot の付ける項目は比べない。Add Log Fields の項目は、Python では
  メッセージの末尾に ` | 名前=値` として付く（UiPath では別の項目）。
- 例外と Catch: 例外の型と文面は同じにならない（.NET と Python）。失敗するかどうか、失敗する前に出した出力に加えて、
  どの Catch に入ったか（Catch の中のログ）と Retry Scope の回数を比べる。Python だけが Catch に入っていたら、
  生成コードの失敗を Catch が隠している。
- 比べないもの（違って当然のもの）: 時刻・経過時間、ウィンドウの大きさ、例外の文面、ログの付帯項目。比べないものを
  決めたら、プロセスごとに書いて残す（tests/test_uipath_probe_runs.py の `_normalize` と同じ考え方）。

## 4. 判断する

- 違いが出たら、どちらが業務として正しいかを業務の担当者が決める。生成コードが違えば、変換器の問題として
  再現する最小の XAML を作り、Web なら tests/test_uipath_probe_runs.py の run、そうでなければ VM の実機測定に足す。
- 同じ入力の組を、業務の通常の変化（月末・空の入力・エラーになる入力）を含めて何回か回し、どれも同じなら切り替える。
  回数と入力の組は業務ごとに決める（ここでは決めない）。
- 切り替えた後もしばらくは UiPath のプロセスを消さずに残し、戻せるようにする。

## 既知の違い（変換し終えた単位にも残る。並行稼働で注意して見るところ）

- Catch: System.Exception の Catch と Retry Scope は、Python だけで起きた失敗（引数名の大文字小文字の違いの TypeError など）も
  捕まえて先へ進む。ほかの型の Catch は変換せず TODO にする（知見348）。どの Catch にも合わない例外のとき、
  .NET は Finally を実行しない（ソースの読み、実機未確認）が、Python は実行する。
- 日時の文字列化: ロボットのカルチャを ja-JP として変換する（`&`・`CStr`・`.ToString`・補間・`.ToString(書式)` の
  `/`・`:`・`tt`・標準の書式 d・T・G、知見349）。UiPath 側の Robot の `CultureInfo.CurrentCulture.Name` を一度 Log Message
  で記録し、ja-JP でなければ日時の文字列はすべて違うと見る（検証用の VM の Robot は Invariant だった）。Windows の
  地域設定で書式を変えていても違う。DateTime 型の変数の初期値（.NET は 0001/01/01 0:00:00）は Python では None で、
  文字列にすると空になる。月や曜日の名前（`MMM`・`ddd`）などは TODO のまま。
- 日付の書式はグレゴリオ暦が前提。Log Message の Message（Object 型）・Caption の無い Message Box・Format Value の
  月や曜日の名前は、日時を ja-JP の形にしていない（知見349）。
- Invoke Workflow File: 呼び出し先の引数名の大文字小文字の違いは TypeError。DateTime の Out の既定値が None。
  Int32 など値型の In 引数に XAML の既定値があり、呼ぶ側が実行時に Nothing になる式を束ねると、UiPath は 0、Python は
  既定値（空とリテラルの Nothing は 0 を渡す、知見350）。
- Web の操作の後の既定の待ち（300ms）は再現していない（知見340）。Python のほうが速く進む。
- Send Hotkey の `Key=" "` を type_keys が捨てる。
