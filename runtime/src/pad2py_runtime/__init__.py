"""pad2py が UiPath のワークフローから出力した Python の実行の部品。

`from pad2py_runtime import vb, web` のように使う。部品のモジュールは要るライブラリで分けてある:
`vb`(標準ライブラリだけ)、`web`(playwright)、`excel`(openpyxl)、`credentials`(pywin32)。
"""

__version__ = "0.1.0"
