# ShareX Hash checker の PAD と Python

Windows Server 2022 の検証 VM で、ShareX 17.1.0 公式ポータブル版を使用した。起動、合成ファイルの指定、ハッシュ種別の準備は [試験コード](trial.py) が行う。PAD フローは既に開かれた ShareX Hash checker の `Check` ボタンが存在するまで待ち、UIA Invoke で押す。対象は実機で観測した `btnStartHashCheck`。結果欄の `txtResult` は検証側が読み、合成ファイルの SHA-256 を Python で独立に計算して照合する。

新規フローを PAD Designer に作成し、Designer のアクション一覧からコピーしたテキストを保存した。そのファイルを既存の厳格変換モードに渡して Python を生成した。

```sh
python -m dump_daemon.pad2py_cli --strict experiments/sharex_oracle/flow-from-designer.txt \
  -o experiments/sharex_oracle/generated.py
```

[Designer の出力](flow-from-designer.txt) · [生成 Python](generated.py)

生成した Python は Windows 実機で実行した。ハッシュチェッカーを合成ファイルで準備し、期待した値が結果欄に現れる前に生成スクリプトを実行した。押下後に UIA で読み取った SHA-256 はファイルから独立計算した値と一致した。[Windows の結果](python-result.json)

PAD Designer 上での実行は未確認。フローの作成とコピーは成功したが、Run の呼び出し後に開始と期待した結果のどちらも観測できなかった。前面でクリックする再試行ではアクションのコピー後に UIA 探索が進まなくなり、試験タスクを停止した。

## 結果欄の事後条件

比較用ハーネスでは PAD と Python に同じ合成入力を渡す。Python 側は操作前後の結果欄から新しく出た SHA-256 だけを観測結果として FCIS に渡す。合成ファイルから計算した値と同じなら確認、別の値なら否定、同じハッシュが操作前から残っている場合は未確認とする。表示形式や大文字小文字だけ変わった場合も、新しいハッシュとして扱わない。

正常、別ファイル、前回表示の3判定を模擬観測で検証し、観測した値から同じ結果を再生した。Windows には、メモ帳で Designer の Run を確認してから ShareX の PAD 実行と Python の3条件を比較する試験を配置済み。今回の実機比較は共有デスクトップを使用中の別の検証が終わるまで待機。

共有デスクトップ解放後の再試験では、メモ帳の対照フローは Designer のアクション一覧の待機で停止。ShareX はアクション一覧からのコピーとチェック画面の準備まで進んだが、PAD の実行完了を観測できず、試験タスクの制限時間で終了した。現時点で同じ合成ファイルを使った PAD と Python の実行結果の比較は未完了。

PAD の試験から分離して、生成 Python の3条件を Windows 上の ShareX 17.1.0 で実行した。正常時は正しいハッシュを確認し、別ファイルは否定、前回と同じハッシュは未確認だった。取得値と元ファイルの SHA-256 を Linux で照合し、3件とも事後判定を厳密再生した。[Windows の再試験証跡](sharex-compare-windows.zip)
