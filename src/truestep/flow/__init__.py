"""フローの IR(旧 flowir)と、PAD・UiPath からの変換(pad2flowir・uipath2flowir)。

仕様・カタログ・適合ベクトルはリポジトリ直下の flow/ にある。IR を動かす runner と UI サーバーは
packages/truestep-pywinauto。直接の道(truestep.codegen)はこれを import しない。
"""
