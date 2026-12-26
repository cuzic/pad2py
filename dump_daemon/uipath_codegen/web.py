"""ADR W1 (知見297) の生成コードへ埋め込むページ管理。

PAD2PY_WEB_PROFILE は永続プロファイルのディレクトリ、
PAD2PY_WEB_CDP_ENDPOINT は既存 Chromium 系ブラウザーの接続先、
PAD2PY_WEB_HEADLESS=1 はテスト用の非表示起動を指定する。
"""

from .runtime_source import module_body

# 正は runtime/src/pad2py_runtime/web.py。1 ファイルの出力では、既定のプロファイルをそのファイルの隣に置く。
_PACKAGE_PROFILE_BASE = 'getattr(__import__("sys").modules.get("__main__"), "__file__", None) or "workflow.py"'
assert module_body("web").count(_PACKAGE_PROFILE_BASE) == 1, "web.py の既定のプロファイルの場所の式が変わった"
WEB_HELPER_SOURCE = module_body("web").replace(_PACKAGE_PROFILE_BASE, 'globals().get("__file__", "workflow.py")')
