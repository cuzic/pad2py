"""Lexical patterns shared by PAD clipboard readers."""

import re

_UI_ELEMENT_RE = re.compile(r"appmask(?:\['(?:\\.|[^'\\])*'\])+")
_IMAGE_REPOSITORY_LIST_RE = re.compile(
    r"\[\s*imgrepo(?:\['(?:\\.|[^'\\])*'\])+(?:\s*,\s*imgrepo(?:\['(?:\\.|[^'\\])*'\])+)*\s*\]"
)

_CLIPBOARD_TOKEN_RE = re.compile(
    r"\$'''(?P<string>.*?)'''|/#(?P<comment>(?:\\#/|\\\\|(?!#/).)*)#/"
    rf"|(?P<image_list>{_IMAGE_REPOSITORY_LIST_RE.pattern})|(?P<ui_element>{_UI_ELEMENT_RE.pattern})",
    re.DOTALL,
)
