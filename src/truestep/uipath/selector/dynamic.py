"""Extract literal Web selector markup and attribute bindings from supported VB shapes."""

import re

from lxml.etree import XMLSyntaxError

from truestep.uipath.expr import BinOp, FuncCall, Ident, Paren, StringLiteral, parse_vb_expr
from . import is_full_web_selector, is_web_selector, parse_selector

_MARKER = "__pad2py_selector_value_"
_SLOT = re.compile(r"\{([0-9]+)\}")


def _concatenation(expr):
    if isinstance(expr, Paren):
        return _concatenation(expr.inner)
    if isinstance(expr, (StringLiteral, Ident)):
        return [expr]
    if isinstance(expr, BinOp) and expr.op in ("+", "&"):
        left, right = _concatenation(expr.left), _concatenation(expr.right)
        if left and right and (
            expr.op == "&" or any(isinstance(part, StringLiteral) for part in left + right)
        ):
            return left + right
    return []


def web_selector_template(scope: str, expression: str) -> tuple[str, dict[str, str], str | None, bool] | None:
    """Replace variable uses with XML-safe markers, then verify their parsed positions."""
    expr, _ = parse_vb_expr(expression)
    bindings: dict[str, str] = {}
    if _MARKER in scope or _MARKER in expression:
        return None

    def marker(part):
        if not isinstance(part, Ident) or not re.fullmatch(r"[A-Za-z_]\w*", part.name):
            raise ValueError
        token = f"{_MARKER}{len(bindings)}__"
        bindings[token] = part.name
        return token

    is_format = isinstance(expr, FuncCall) and expr.name.casefold() == "string.format"
    try:
        if is_format:
            if len(expr.args) < 2 or not isinstance(expr.args[0], StringLiteral):
                return None
            template = expr.args[0].value
            if "{" in _SLOT.sub("", template) or "}" in _SLOT.sub("", template):
                return None
            full = _SLOT.sub(lambda match: marker(expr.args[int(match[1]) + 1]), template)
            # VB evaluates every formatting argument, even if the template never uses it.
            if {int(slot) for slot in _SLOT.findall(template)} != set(range(len(expr.args) - 1)):
                return None
        else:
            full = "".join(part.value if isinstance(part, StringLiteral) else marker(part)
                           for part in _concatenation(expr))
        if scope and is_full_web_selector(full):
            return None
        selector = scope + full
        if not bindings or not is_web_selector(selector):
            return None
        nodes = parse_selector(selector)
    except (IndexError, ValueError, XMLSyntaxError):
        return None
    for token in bindings:
        if sum(value.count(token) for node in nodes for value in node.attrs.values()) != 1:
            return None
        if any(token in node.tag or any(token in key for key in node.attrs) for node in nodes):
            return None
    return selector, bindings, None if is_format else full, is_format
