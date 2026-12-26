"""Lexical patterns shared by PAD clipboard readers."""

import re

_UI_ELEMENT_RE = re.compile(r"appmask(?:\['(?:\\.|[^'\\])*'\])+")
_IMAGE_REPOSITORY_LIST_RE = re.compile(
    r"\[\s*imgrepo(?:\['(?:\\.|[^'\\])*'\])+(?:\s*,\s*imgrepo(?:\['(?:\\.|[^'\\])*'\])+)*\s*\]"
)

# `$'''...'''` を先に試す。`Display.ShowCustomDialog` の CardTemplateJson は `$` なしの
# `'''...'''`(bare)で書かれる。閉じが無い開きは当てはめない(関係ない本文を飲み込まない)。
_CLIPBOARD_TOKEN_RE = re.compile(
    r"\$'''(?P<string>.*?)'''|'''(?P<bare>.*?)'''|/#(?P<comment>(?:\\#/|\\\\|(?!#/).)*)#/"
    rf"|(?P<image_list>{_IMAGE_REPOSITORY_LIST_RE.pattern})|(?P<ui_element>{_UI_ELEMENT_RE.pattern})",
    re.DOTALL,
)
