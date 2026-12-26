"""uipath2flowir: UiPath project (.xaml files) -> flowir program + conversion report.

    python -m truestep.flow.uipath2flowir <Main.xaml | project-dir> -o <program.json> --report <report.json>

Every ``.xaml`` file is a flow; ``InvokeWorkflowFile`` becomes ``callFlow``. Control flow
(sequence, if, loops, try/catch, retry scope, switch, tree-shaped flowcharts) is converted; VB.NET
expressions are translated into the flowir expression language where an exact or documented
equivalent exists. Every other activity becomes a capability call ``uipath.<activity>``. A construct
that cannot be converted becomes an ``unsupported`` statement and a report item (program.md
section 8); its nested activities are reported as unsupported too.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .convert_common import (
    CONVERTER_VERSION, DEFAULT_LOOP_MAX, slug_secret_id, MAYBE_AFTER_EFFECT_NOTE, Report, Unsupported, dumps, finish_redaction, PLAINTEXT_SECRET_DETAIL, SECRET_EXPR_NOTE, INLINE_CREDENTIAL_REASON, VAR_MARK, OTHER_MARK, conn_credential, has_cred_key, source_strings, own_fields, CREDENTIAL_OUTPUT_DETAIL, lit_int, lit_number, loop_bound, lower_camel,
    lst, op, safe_name, valid_name, var,
)
from truestep.uipath.dsl import parse_workflow_file
from truestep.uipath import expr as vb

TOOL = "uipath"
CONVERTER = f"uipath2flowir {CONVERTER_VERSION}"

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TIMESPAN = re.compile(r"^(?:(\d+)\.)?(\d{1,2}):(\d{2}):(\d{2})(?:\.(\d{1,7}))?$")
_ARG = re.compile(r"^(InArgument|OutArgument|InOutArgument)\((.*)\)$")
_NODE_OUT_NAMES = {"result", "results", "output", "status_code", "response_headers", "chosen_button", "exists",
                   "current_index", "out_value"}
_READER_PREFIXES = ("Read", "ExcelRead", "Get", "Execute", "Lookup", "Deserialize", "Generate", "Build", "Filter",
                    "Join", "Merge", "Sort", "Extract", "Select", "Load", "Http", "Download", "UiElementExists",
                    "Verify", "PathExists", "FileExists", "FolderExists", "IsMatch", "Matches", "Replace",
                    "FormatValue", "TextToLeftRight", "WordRead", "Input")
_READER_OUT_NAMES = {"data_table", "content", "text", "value", "file_path", "output_data_table", "output_text",
                     "output_value", "path", "is_match", "files", "count", "mail_messages", "table", "string_value"}
_SECRET_FIELD = re.compile(r"(password|passphrase|secret|secure_string|secure_connection_string|credential|api_?key|token)", re.I)
_CONN_FIELD = re.compile(r"connection_?string", re.I)
_NOT_SECRET_FIELD = re.compile(r"_(type|name|source)$", re.I)   # credential_type, credential_name, credentials_source
# activities whose password/credential field is an OUTPUT: the variable is assigned from a secret reference
_CRED_OUTPUT_NODES = {"GetSecureCredentialNode", "RequestCredentialNode", "GetUsernamePasswordXNode"}


def _is_secret_field(name: str) -> bool:
    return bool(_SECRET_FIELD.search(name)) and not _NOT_SECRET_FIELD.search(name)
_VB_STRING_LITERAL = re.compile(r'^"(?:[^"]|"")*"$')
_RESOURCE_ARG = (("Excel", "workbook"), ("Word", "document"))
_PRES_CLASSES = {"FindAndReplaceTextInPresentationNode", "InsertTextInPresentationNode", "SavePresentationFileAsNode",
                 "InsertSlideNode", "DeleteSlideNode"}
_SCOPES = {  # class -> (resource kind, resource arg name used by the activities inside, path field, open args)
    "ExcelApplicationScopeNode": ("uipath.excel_workbook", "workbook", "workbook_path"),
    "WordApplicationScopeNode": ("uipath.word_document", "document", "file_name"),
    "PowerPointApplicationScopeNode": ("uipath.powerpoint_presentation", "presentation", "presentation_path"),
}
_LOG_LEVEL = {"trace": "debug", "debug": "debug", "info": "info", "warn": "warn", "warning": "warn", "error": "error", "fatal": "error"}


@dataclass
class Config:
    loop_max: int = DEFAULT_LOOP_MAX


class Local:
    __slots__ = ("name", "type", "ty")

    def __init__(self, name: str, type_: str, ty: str):
        self.name, self.type, self.ty = name, type_, ty


# The converter's type knowledge for raw (non-expression) literal attributes of generic activities, by dataclass
# field name: UiPath arguments declared Boolean / Int32. Everything not listed stays a string.
_BOOL_ARGS = frozenset({
    "overwrite", "overwrite_existing", "override_existing_file", "replace_existing", "is_body_html", "is_draft",
    "use_default_encoding", "recursive", "include_sub_directories", "include_sub_folders", "include_subfolders",
    "create_if_not_exists", "add_headers", "auto_detect_types", "enable_ssl", "mark_as_read", "only_unread_messages",
    "get_attachments", "match_case", "whole_words_only", "keep_extension", "kill_on_timeout", "wait_for_output",
    "use_transaction", "should_quote", "ignore_duplicates", "unicode_support", "skip_unsupported_files",
    "skip_without_permission", "extract_to_a_dedicated_folder", "use_column_header",
})
_INT_ARGS = frozenset({"timeout_ms", "cursor_offset_x", "cursor_offset_y", "decimal_digits", "image_dpi"})


def snake_to_camel(s: str) -> str:
    parts = [p for p in s.split("_") if p]
    return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:]) if parts else s


def map_type(type_args: str, rep: Report | None = None, path: str = "") -> tuple[str, str]:
    """(flowir type, static type family) of a .NET type name as written in the XAML."""
    t = type_args.strip()
    short = re.split(r"[:.]", t)[-1] if not t.startswith(("scg:", "sco:")) else t
    key = short.lower()
    if key in ("string",):
        return "string", "string"
    if key in ("int32", "int64", "int16", "byte", "int", "integer", "long"):
        return "int", "int"
    if key in ("boolean", "bool"):
        return "bool", "bool"
    if key in ("decimal", "double", "single"):
        if rep is not None and key != "decimal":
            rep.assume("double-as-decimal", path, f"{short} mapped to decimal (open-questions 7)")
        return "decimal", "decimal"
    if key == "datatable":
        return "table", "table"
    if key in ("datarow",):
        return "record", "record"
    m = re.match(r"^(?:scg|sco):(?:List|Collection)\((.+)\)$", t)
    if m:
        inner = map_type(m.group(1))[0]
        return (f"list<{inner}>" if inner in ("string", "int", "decimal", "bool", "datetime", "bytes", "record", "table", "any") else "list<any>"), "list"
    return "any", "any"


def type_default(ty: str) -> Any:
    return {"int": lit_int(0), "decimal": lit_int(0), "bool": False}.get(ty)


class UiPathConverter:
    def __init__(self, source: str, files: dict[str, Path], cfg: Config | None = None):
        """``files``: relative posix path (e.g. ``Sub/Foo.xaml``) -> Path."""
        self.cfg = cfg or Config()
        self.source = source
        self.files = files
        self.flow_names: dict[str, str] = {}
        for rel in sorted(files):
            base = safe_name(rel[:-5] if rel.lower().endswith(".xaml") else rel, "flow")
            name, n = base, 2
            while name in self.flow_names.values():
                name, n = f"{base}_{n}", n + 1
            self.flow_names[rel] = name
        self.report = Report(TOOL, CONVERTER, source, safe_name(Path(source).stem or source, "program"))
        self.parsed: dict[str, Any] = {}
        self.sigs: dict[str, dict[str, tuple[str, str]]] = {}   # flow name -> arg -> (direction, flowir type)
        self.notes: list[str] = []
        self.res_n = 0
        # per flow
        self.flow = ""
        self.locals: dict[str, dict[str, Any]] = {}
        self.scopes: list[dict[str, Local]] = []
        self.used: set[str] = set()
        self.resources: list[tuple[str, str]] = []   # (resource name, arg name)
        self.in_catch = 0

    # ------------------------------------------------------------ entry
    def convert(self, entry_rel: str) -> tuple[dict[str, Any], dict[str, Any]]:
        for rel, p in self.files.items():
            try:
                self.parsed[rel] = parse_workflow_file(p)
            except Exception as e:  # parser: library / state machine / broken XML
                self.parsed[rel] = e
        for rel, wf in self.parsed.items():
            if not isinstance(wf, Exception):
                self.sigs[self.flow_names[rel]] = {
                    k: self.arg_sig(v) for k, v in wf.arguments.items()}
        flows: dict[str, Any] = {}
        for rel in sorted(self.files):
            flows[self.flow_names[rel]] = self.convert_flow(rel)
        program: dict[str, Any] = {
            "flowir": "0.1", "name": self.report.program, "culture": "invariant",
            "source": {"tool": TOOL, "converter": CONVERTER, "file": self.source},
            "entry": self.flow_names[entry_rel], "flows": flows,
        }
        r = self.report
        if r.secrets:
            program["secrets"] = sorted(r.secrets)
        r.note("Convention: activities without a dedicated lowering become capability calls named uipath.<activity> "
               "(the parser's node class, lower camel case); argument names are the parser's field names in lower camel case.")
        r.note("Convention: argument directions of such calls are inferred from field names (results are bound with 'bind'); "
               "these calls are 'approximated' until a catalog defines them.")
        r.note("Convention: a .NET Double/Single is mapped to decimal (open-questions 7).")
        return finish_redaction(r, program)

    @staticmethod
    def arg_sig(t: str) -> tuple[str, str]:
        m = _ARG.match(t)
        if not m:
            return "In", map_type(t)[0]
        return {"InArgument": "In", "OutArgument": "Out", "InOutArgument": "InOut"}[m.group(1)], map_type(m.group(2))[0]

    # ------------------------------------------------------------ flows
    def convert_flow(self, rel: str) -> dict[str, Any]:
        name = self.flow_names[rel]
        wf = self.parsed[rel]
        self.flow, self.locals, self.scopes, self.used, self.resources, self.in_catch = name, {}, [{}], set(), [], 0
        root = f"{name}"
        if isinstance(wf, Exception):
            reason = f"workflow file not supported by the parser: {type(wf).__name__}"
            self.report.item(root, rel, "WorkflowFile", "unsupported", "unsupported", reason=reason)
            return {"body": [self.unsupported_stmt(root, rel, reason)]}
        params: dict[str, Any] = {}
        outputs: dict[str, Any] = {}
        for argname, t in wf.arguments.items():
            direction, ftype = self.sigs[name][argname]
            fname = self.declare(argname, ftype, map_type(re.sub(r"^\w+Argument\((.*)\)$", r"\1", t))[1], flow_level=False)
            decl = {"type": ftype}
            if direction in ("In", "InOut"):
                params[fname] = dict(decl)
            if direction in ("Out", "InOut"):
                outputs[fname] = dict(decl)
        flow: dict[str, Any] = {}
        body: list[dict[str, Any]] = []
        self.report.item(root, rel, "WorkflowFile", "converted", "flow")
        top = wf.root
        body += self.node(top, f"{root}/root", root_level=True)
        if params:
            flow["params"] = params
        if outputs:
            flow["outputs"] = outputs
        if self.locals.get(name_key(self)):
            flow["locals"] = self.locals[name_key(self)]
        flow["body"] = body
        return flow

    # ------------------------------------------------------------ variables and scopes
    def declare(self, src: str, ftype: str, ty: str, flow_level: bool = True, init: Any = None) -> str:
        base = safe_name(src, "v")
        fname, n = base, 2
        while fname in self.used:
            fname, n = f"{base}_{n}", n + 1
        if fname != src:
            self.report.assume("variable-renamed", self.flow, f"variable {src!r} declared as {fname!r} (flowir forbids shadowing)", fname)
        self.used.add(fname)
        self.scopes[-1][src] = Local(fname, ftype, ty)
        if flow_level:
            d: dict[str, Any] = {"type": ftype}
            if init is not None:
                d["init"] = init
            self.locals.setdefault(name_key(self), {})[fname] = d
        return fname

    def lookup(self, name: str) -> Local | None:
        for sc in reversed(self.scopes):
            if name in sc:
                return sc[name]
        low = name.lower()
        for sc in reversed(self.scopes):
            for k, v in sc.items():
                if k.lower() == low:
                    return v
        return None

    def declare_variables(self, decls: list[Any], path: str, root_level: bool) -> list[dict[str, Any]]:
        """Declare Sequence/TryCatch variables; returns the assign statements that (re)initialise them."""
        pre: list[dict[str, Any]] = []
        for d in decls:
            ftype, ty = map_type(d.type_arguments, self.report, path)
            default = None
            if d.default is not None:
                try:
                    self.precheck_credentials(d)
                    default = self.default_value(d.default, ty, path)
                except Unsupported as u:
                    self.report.taint(u.taint)
                    fname = self.declare(d.name, ftype, ty)
                    st = self.unsupported_stmt(path, "Variable.Default", f"default of {d.name}: {u.reason}")
                    self.report.item(f"{path}/var/{d.name}", "Variable.Default", "VariableDecl", "unsupported", "unsupported", reason=u.reason)
                    pre.append(st)
                    continue
            elif root_level:
                default = type_default(ty)
            if root_level:
                self.declare(d.name, ftype, ty, init=default)
            else:
                fname = self.declare(d.name, ftype, ty)
                val = default if default is not None else type_default(ty)
                pre.append(self.stmt("assign", path, "Variable", var=fname, value=val))
        return pre

    def default_value(self, text: str, ty: str, path: str) -> Any:
        t = text.strip()
        if t.startswith("[") and t.endswith("]"):
            return self.vb(t[1:-1], path)[0]
        return self.literal_value(text, ty)

    @staticmethod
    def literal_value(text: str, ty: str) -> Any:
        if ty == "string" or ty == "any" or ty == "list":
            return text
        if ty == "int":
            try:
                return lit_int(int(text))
            except ValueError:
                raise Unsupported(f"literal {text!r} is not an integer")
        if ty == "decimal":
            try:
                return lit_number(text)
            except Exception:
                raise Unsupported(f"literal {text!r} is not a number")
        if ty == "bool":
            if text.lower() in ("true", "false"):
                return text.lower() == "true"
            raise Unsupported(f"literal {text!r} is not a boolean")
        return text

    # ------------------------------------------------------------ statement helpers
    def origin(self, path: str, action: str) -> dict[str, Any]:
        return {"tool": TOOL, "file": self.source, "path": path, "action": action}

    def stmt(self, kind: str, path: str, action: str, **fields: Any) -> dict[str, Any]:
        d: dict[str, Any] = {"kind": kind}
        d.update(fields)
        d["origin"] = self.origin(path, action)
        return d

    def unsupported_stmt(self, path: str, action: str, reason: str) -> dict[str, Any]:
        return {"kind": "unsupported", "tool": TOOL, "action": action, "reason": reason, "origin": self.origin(path, action)}

    # ------------------------------------------------------------ expressions
    def vb(self, text: str, path: str) -> tuple[Any, str]:
        tree, _ = vb.parse_vb_expr(text)
        if tree is None:
            raise Unsupported(f"VB expression not parsed: {text[:80]}")
        return self.E(tree)

    def expr(self, e: Any, path: str, want: str | None = None) -> tuple[Any, str]:
        """Expr field (VbExpr | Literal | None) -> (flowir expression, static type)."""
        if e is None:
            return None, "null"
        if isinstance(e, vb_types().VbExpr):
            return self.vb(e.text, path)
        if isinstance(e, vb_types().Literal):
            ty = want or "string"
            return self.literal_value(e.value, ty), ty
        raise Unsupported(f"expression of type {type(e).__name__}")

    def to_str(self, e: Any, ty: str) -> Any:
        if ty in ("string", "null"):
            return e
        if ty in ("int", "decimal", "bool", "datetime"):
            return op("toString", e)
        self.approx("operand of unknown type converted with text(); VB's own formatting of dates, numbers and "
                    "objects is not reproduced")
        return op("text", e)

    def approx(self, note: str) -> None:
        if note not in self.cur_notes:
            self.cur_notes.append(note)

    cur_notes: list[str] = []

    def E(self, n: Any) -> tuple[Any, str]:
        T = vb
        if isinstance(n, T.StringLiteral):
            return n.value, "string"
        if isinstance(n, T.NumberLiteral):
            if isinstance(n.value, int):
                return lit_int(n.value), "int"
            self.report.assume("double-as-decimal", self.flow, f"literal {n.value} (Double) used as decimal")
            return lit_number(n.value), "decimal"
        if isinstance(n, T.BoolLiteral):
            return n.value, "bool"
        if isinstance(n, T.NothingLiteral):
            return None, "null"
        if isinstance(n, T.Paren):
            return self.E(n.inner)
        if isinstance(n, T.Ident):
            return self.ident(n.name)
        if isinstance(n, T.UnaryOp):
            e, ty = self.E(n.operand)
            if n.op == "Not":
                return op("not", e), "bool"
            if n.op == "-":
                return op("neg", e), ty
            return e, ty
        if isinstance(n, T.ArrayLiteral):
            return lst(*[self.E(i)[0] for i in n.items]), "list"
        if isinstance(n, T.InterpolatedString):
            return self.interpolated(n.raw)
        if isinstance(n, T.BinOp):
            return self.binop(n)
        if isinstance(n, T.FuncCall):
            return self.funccall(n)
        if isinstance(n, T.ChainedAccess):
            e, ty = self.E(n.target)
            for i, m in enumerate(n.members):
                args = n.args if (i == len(n.members) - 1 and n.args is not None) else None
                e, ty = self.member(e, ty, m, args)
            return e, ty
        if isinstance(n, T.NewObject):
            raise Unsupported(f"New {n.class_name}(...) in an expression")
        raise Unsupported(f"expression node {type(n).__name__}")

    _CONST = {"string.empty": ("", "string"), "vbcrlf": ("\r\n", "string"), "vblf": ("\n", "string"),
              "vbtab": ("\t", "string"), "environment.newline": ("\r\n", "string"), "vbnewline": ("\r\n", "string")}

    # VB/.NET built-ins from a public-corpus census (names only): `Now` (the current date and
    # time), `Environment` (a .NET class; `Environment.NewLine` is lowered in `_CONST` above),
    # `DateTime`, `StringSplitOptions` and the `System` namespace. None has a lowering, so they
    # are reported as unsupported built-ins instead of the misleading "undeclared variable".
    _VB_BUILTINS = frozenset({"now", "environment", "datetime", "stringsplitoptions", "system"})

    def ident(self, name: str) -> tuple[Any, str]:
        c = self._CONST.get(name.lower())
        if c:
            return c
        parts = name.split(".")
        loc = self.lookup(parts[0])
        if loc is None:
            if parts[0].lower() in self._VB_BUILTINS:
                if len(parts) == 1:
                    raise Unsupported(f"VB/.NET built-in '{parts[0]}' is not supported")
                raise Unsupported(f"VB/.NET built-in '{parts[0]}' is not supported: '{name}'")
            raise Unsupported(f"name '{name}' is not a declared variable or argument")
        e, ty = var(loc.name), loc.ty
        for m in parts[1:]:
            e, ty = self.member(e, ty, m, None)
        return e, ty

    def member(self, e: Any, ty: str, m: str, args: tuple[Any, ...] | None) -> tuple[Any, str]:
        ml = m.lower()
        a = [self.E(x) for x in args] if args is not None else []
        if ty == "error" and ml == "message" and args is None:
            return op("record.get", e, "message"), "string"
        if ml == "tostring" and not a:
            return (e, "string") if ty == "string" else (self.to_str(e, ty), "string")
        if ty in ("string", "any", "null"):
            if ty == "any":
                self.approx("receiver type unknown: assumed to be text")
            if ml == "length" and args is None:
                return op("text.length", e), "int"
            if ml == "toupper" and not a:
                return op("text.upper", e), "string"
            if ml == "tolower" and not a:
                return op("text.lower", e), "string"
            if ml == "trim" and not a:
                return op("text.trim", e), "string"
            if ml in ("contains", "startswith", "endswith") and len(a) == 1:
                return op({"contains": "text.contains", "startswith": "text.startsWith", "endswith": "text.endsWith"}[ml], e, a[0][0]), "bool"
            if ml == "replace" and len(a) == 2:
                return op("text.replace", e, a[0][0], a[1][0]), "string"
            if ml == "indexof" and len(a) == 1:
                return op("text.indexOf", e, a[0][0]), "int"
            if ml == "split" and len(a) == 1:
                return op("text.split", e, a[0][0]), "list"
            if ml == "substring" and len(a) == 2:
                return op("text.substring", e, a[0][0], a[1][0]), "string"
            if ml == "substring" and len(a) == 1:
                return op("text.substring", e, a[0][0], op("sub", op("text.length", e), a[0][0])), "string"
        if ty == "table" and ml in ("rows", "count") and args is None:
            if ml == "rows":
                return e, "table-rows"
            return op("table.rowCount", e), "int"
        if ty == "table-rows" and ml == "count" and args is None:
            return op("table.rowCount", e), "int"
        if ty == "list" and ml == "count" and args is None:
            return op("list.count", e), "int"
        raise Unsupported(f"member '.{m}' on a value of type {ty}")

    def binop(self, n: Any) -> tuple[Any, str]:
        o = n.op
        ol = o.lower()
        a, ta = self.E(n.left)
        b, tb = self.E(n.right)
        num = ("int", "decimal")
        if ol in ("is", "isnot"):
            if tb != "null":
                raise Unsupported("Is/IsNot is supported only against Nothing")
            e = op("isNull", a)
            return (e if ol == "is" else op("not", e)), "bool"
        if o == "&":
            return op("concat", self.to_str(a, ta), self.to_str(b, tb)), "string"
        if o == "+":
            if ta == "string" and tb == "string":
                return op("concat", a, b), "string"
            if ta in num and tb in num:
                return op("add", a, b), "decimal" if "decimal" in (ta, tb) else "int"
            self.approx("operand types unknown: '+' modelled as numeric add")
            return op("add", a, b), "any"
        arith = {"-": "sub", "*": "mul", "/": "div", "\\": "idiv", "mod": "mod"}
        if ol in arith:
            name = arith[ol]
            if not (ta in num and tb in num):
                self.approx("operand types unknown: arithmetic may raise TypeMismatch at run time")
            rt = "decimal" if name == "div" or "decimal" in (ta, tb) else ("int" if ta == tb == "int" else "any")
            return op(name, a, b), rt
        if o == "^":
            raise Unsupported("operator ^ (no power function in v0)")
        if o in ("=", "<>"):
            if tb == "null" or ta == "null":
                e = op("isNull", a if tb == "null" else b)
                return (e if o == "=" else op("not", e)), "bool"
            if ta == "any" or tb == "any" or ta != tb:
                self.approx("operand types unknown or different: VB '=' coercion is not modelled")
            return op("eq" if o == "=" else "ne", a, b), "bool"
        cmp = {"<": "lt", ">": "gt", "<=": "le", ">=": "ge"}
        if o in cmp:
            if ta != tb or ta == "any":
                self.approx("operand types unknown or different: ordering may raise TypeMismatch at run time")
            return op(cmp[o], a, b), "bool"
        logic = {"and": "and", "andalso": "and", "or": "or", "orelse": "or", "xor": "xor"}
        if ol in logic:
            if ta != "bool" or tb != "bool":
                self.approx("operand types unknown: And/Or/Xor assumed to be boolean (VB also has bitwise forms)")
            return op(logic[ol], a, b), "bool"
        raise Unsupported(f"operator {o}")

    def funccall(self, n: Any) -> tuple[Any, str]:
        name = n.name
        nl = name.lower()
        if "." in name and nl not in ("string.isnullorempty", "string.isnullorwhitespace", "string.join", "timespan.fromseconds"):
            first, rest = name.split(".", 1)
            loc = self.lookup(first)
            if loc is not None:
                e, ty = var(loc.name), loc.ty
                segs = rest.split(".")
                for i, m in enumerate(segs):
                    e, ty = self.member(e, ty, m, n.args if i == len(segs) - 1 else None)
                return e, ty
            raise Unsupported(f"call of {name}()")
        args = [self.E(x) for x in n.args]
        def A(i: int) -> Any:
            return args[i][0]
        k = len(args)
        if nl == "cstr" and k == 1:
            return self.to_str(args[0][0], args[0][1]), "string"
        if nl in ("cint", "clng") and k == 1:
            t = args[0][1]
            if t == "string":
                self.approx("CInt/CLng of a string uses parseInt; VB would also parse and round a decimal string")
                return op("parseInt", A(0)), "int"
            if t == "int":
                return A(0), "int"
            return op("toInt", op("math.round", A(0))), "int"
        if nl in ("cdbl", "cdec", "csng") and k == 1:
            self.report.assume("double-as-decimal", self.flow, f"{name} produces decimal")
            return (op("parseDecimal", A(0)) if args[0][1] == "string" else A(0)), "decimal"
        if nl == "isnothing" and k == 1:
            return op("isNull", A(0)), "bool"
        if nl in ("if", "iif") and k == 3:
            return op("cond", A(0), A(1), A(2)), args[1][1] if args[1][1] == args[2][1] else "any"
        if nl == "string.isnullorempty" and k == 1:
            return op("or", op("isNull", A(0)), op("eq", A(0), "")), "bool"
        if nl == "string.isnullorwhitespace" and k == 1:
            return op("or", op("isNull", A(0)), op("eq", op("text.trim", A(0)), "")), "bool"
        if nl == "string.join" and k == 2:
            return op("text.join", A(0), A(1)), "string"
        if nl == "len" and k == 1:
            return op("text.length", A(0)), "int"
        if nl == "ucase" and k == 1:
            return op("text.upper", A(0)), "string"
        if nl == "lcase" and k == 1:
            return op("text.lower", A(0)), "string"
        if nl == "trim" and k == 1:
            return op("text.trim", A(0)), "string"
        raise Unsupported(f"function or indexer {name}()")

    def interpolated(self, raw: str) -> tuple[Any, str]:
        body = raw[2:-1]
        parts: list[Any] = []
        buf = ""
        i = 0
        while i < len(body):
            c = body[i]
            if c == '"' and body[i + 1:i + 2] == '"':
                buf += '"'; i += 2; continue
            if c == "{" and body[i + 1:i + 2] == "{":
                buf += "{"; i += 2; continue
            if c == "}" and body[i + 1:i + 2] == "}":
                buf += "}"; i += 2; continue
            if c == "{":
                depth, j, inq = 1, i + 1, False
                while j < len(body) and depth:
                    ch = body[j]
                    if inq:
                        if ch == '"':
                            if body[j + 1:j + 2] == '"':
                                j += 1
                            else:
                                inq = False
                    elif ch == '"':
                        inq = True
                    elif ch == "{":
                        depth += 1
                    elif ch == "}":
                        depth -= 1
                    j += 1
                inner = body[i + 1:j - 1]
                if re.search(r"(?<![\w\"])[,:](?!\s*\")", inner) and not inner.strip().startswith('"'):
                    pass
                if ":" in inner.replace('":"', "") and re.search(r"\w:\w", inner) is None and ":" in inner:
                    raise Unsupported("interpolation with a format specifier")
                if buf:
                    parts.append(buf); buf = ""
                e, ty = self.vb(inner, "")
                parts.append(self.to_str(e, ty))
                i = j
                continue
            buf += c
            i += 1
        if buf:
            parts.append(buf)
        from .convert_common import literal_concat
        return literal_concat(parts) if parts else "", "string"

    def want_var(self, e: Any, what: str) -> Local:
        if isinstance(e, vb_types().VbExpr) and _IDENT.match(e.text.strip()):
            loc = self.lookup(e.text.strip())
            if loc is not None:
                return loc
            raise Unsupported(f"{what} '{e.text.strip()}' is not a declared variable or argument")
        raise Unsupported(f"{what} is not a plain variable")

    def cond(self, e: Any, path: str) -> Any:
        if e is None:
            raise Unsupported("missing condition")
        v, ty = self.expr(e, path, "bool")
        if ty not in ("bool", "any"):
            raise Unsupported(f"condition has type {ty}, not bool")
        return v

    def timespan_ms(self, e: Any) -> int:
        T = vb_types()
        if isinstance(e, T.Literal):
            m = _TIMESPAN.match(e.value.strip())
            if m:
                d, h, mi, s, frac = m.groups()
                ms = (((int(d or 0) * 24 + int(h)) * 60 + int(mi)) * 60 + int(s)) * 1000
                return ms + (int((frac + "000")[:3]) if frac else 0)
            raise Unsupported(f"time span literal {e.value!r}")
        if isinstance(e, T.VbExpr):
            tree, _ = vb.parse_vb_expr(e.text)
            if isinstance(tree, vb.FuncCall) and len(tree.args) == 1 and isinstance(tree.args[0], vb.NumberLiteral):
                unit = {"timespan.fromseconds": 1000, "timespan.fromminutes": 60000, "timespan.frommilliseconds": 1,
                        "timespan.fromhours": 3600000}.get(tree.name.lower())
                if unit:
                    return int(round(tree.args[0].value * unit))
            if isinstance(tree, vb.NewObject) and tree.class_name.lower() == "timespan" and all(isinstance(x, vb.NumberLiteral) for x in tree.args) and len(tree.args) == 3:
                h, mi, s = (x.value for x in tree.args)
                return int(((h * 60 + mi) * 60 + s) * 1000)
        raise Unsupported("duration is not a literal time span")

    # ------------------------------------------------------------ nodes
    def node(self, n: Any, path: str, root_level: bool = False) -> list[dict[str, Any]]:
        """Converts one activity. Its notes live in its own list (a child never changes the notes of
        its container); an unsupported activity leaves no trace of its partial work."""
        saved_notes, self.cur_notes = self.cur_notes, []
        mark_items, mark_assume = len(self.report.items), len(self.report.assumptions)
        scopes = len(self.scopes)
        res = len(self.resources)
        try:
            self.precheck_credentials(n)
            return self._node(n, path, root_level)
        except Unsupported as u:
            del self.report.items[mark_items:]
            del self.report.assumptions[mark_assume:]
            del self.scopes[scopes:]
            del self.resources[res:]
            self.report.taint(u.taint)
            return self.fail(n, path, u.reason)
        finally:
            self.cur_notes = saved_notes

    def fail(self, n: Any, path: str, reason: str) -> list[dict[str, Any]]:
        action = self.action_name(n)
        self.report.item(path, action, type(n).__name__, "unsupported", "unsupported", reason=reason)
        self.mark(n, path, "unsupported", f"inside unsupported {path}")
        return [self.unsupported_stmt(path, action, reason)]

    @staticmethod
    def action_name(n: Any) -> str:
        c = type(n).__name__
        if c == "UnknownActivityNode":
            return re.sub(r"^\{[^}]*\}", "", n.tag)
        return c[:-4] if c.endswith("Node") else c

    def done(self, n: Any, path: str, emits: str, notes: list[str] | None = None, status: str | None = None) -> None:
        all_notes = [*self.cur_notes, *(notes or [])]
        st = status or ("approximated" if self.cur_notes else "converted")
        self.report.item(path, self.action_name(n), type(n).__name__, st, emits, notes=all_notes or None)

    # generic traversal of nested nodes
    def child_nodes(self, obj: Any, path: str) -> list[tuple[Any, str]]:
        """Directly nested activities of ``obj`` with generic paths (arms are looked through)."""
        out: list[tuple[Any, str]] = []
        if not dataclasses.is_dataclass(obj):
            return out
        for f in dataclasses.fields(obj):
            v = getattr(obj, f.name)
            items = v if isinstance(v, list) else [v]
            for i, x in enumerate(items):
                if x is None or not dataclasses.is_dataclass(x) or isinstance(x, type):
                    continue
                cn = type(x).__name__
                p = f"{path}/{f.name}" + (f"/{i}" if isinstance(v, list) else "")
                if cn.endswith("Node"):
                    out.append((x, p))
                elif cn in ("CatchArm", "SwitchArm", "FlowSwitchArm"):
                    out += self.child_nodes(x, p)
        return out

    def mark(self, n: Any, path: str, status: str, reason: str, stack: tuple[int, ...] = ()) -> None:
        stack = (*stack, id(n))
        for c, p in self.child_nodes(n, path):
            if id(c) in stack:   # a cycle of a flowchart: the node is already reported on this path
                continue
            self.report.item(p, self.action_name(c), type(c).__name__, status, "unsupported" if status == "unsupported" else "none",
                             reason=reason if status == "unsupported" else None,
                             notes=[reason] if status != "unsupported" else None)
            self.mark(c, p, status, reason, stack)

    def block(self, nodes: list[Any], path: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for i, c in enumerate(nodes):
            out += self.node(c, f"{path}/{i}")
        return out

    def _node(self, n: Any, path: str, root_level: bool) -> list[dict[str, Any]]:
        c = type(n).__name__
        h = getattr(self, f"n_{c}", None)
        if h is not None:
            return h(n, path, root_level) if c in ("SequenceNode", "FlowchartNode") else h(n, path)
        if c in _SCOPES:
            return self.n_office_scope(n, path)
        # a node with nested activities that has no dedicated lowering
        if self.child_nodes(n, path):
            raise Unsupported(f"container activity {self.action_name(n)} has no flowir equivalent")
        if c == "UnknownActivityNode":
            raise Unsupported(f"activity {self.action_name(n)} is not recognised by the parser")
        return self.generic_call(n, path)

    # ---- control flow
    def n_SequenceNode(self, n: Any, path: str, root_level: bool = False) -> list[dict[str, Any]]:
        if not root_level:
            self.scopes.append({})
        pre = self.declare_variables(n.variables, path, root_level)
        body = self.block(n.body, f"{path}/body")
        if not root_level:
            self.scopes.pop()
        self.done(n, path, "inline", ["sequence is inlined"] if not root_level else None)
        return [*pre, *body]

    def n_AssignNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        loc = self.want_var(n.target, "assignment target")
        v, ty = self.expr(n.value, path, loc.ty if loc.ty in ("int", "decimal", "bool", "string") else None)
        st = self.stmt("assign", path, "Assign", var=loc.name, value=v)
        self.done(n, path, "assign")
        return [st]

    def n_MultipleAssignNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        out = []
        for i, a in enumerate(n.assignments):
            out += self.n_AssignNode(a, f"{path}/assignments/{i}")
        self.done(n, path, "assign")
        return out

    def n_IfNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        cond = self.cond(n.condition, path)
        st = self.stmt("if", path, "If", cond=cond, then=self.block(n.then_body, f"{path}/then_body"))
        if n.else_body:
            st["else"] = self.block(n.else_body, f"{path}/else_body")
        self.done(n, path, "if")
        return [st]

    def n_IfElseIfV2Node(self, n: Any, path: str) -> list[dict[str, Any]]:
        def build(k: int) -> list[dict[str, Any]]:
            if k >= len(n.else_ifs):
                return self.block(n.else_body, f"{path}/else_body")
            b = n.else_ifs[k]
            bp = f"{path}/else_ifs/{k}"
            cond = self.cond(b.condition, bp)
            st = self.stmt("if", bp, "ElseIf", cond=cond, then=self.block(b.then_body, f"{bp}/then_body"))
            self.report.item(bp, "ElseIf", "IfElseIfBlockNode", "converted", "if")
            rest = build(k + 1)
            if rest:
                st["else"] = rest
            return [st]

        st = self.stmt("if", path, "IfElseIf", cond=self.cond(n.condition, path), then=self.block(n.then_body, f"{path}/then_body"))
        rest = build(0)
        if rest:
            st["else"] = rest
        self.done(n, path, "if")
        return [st]

    def loop_var(self, name: str, ftype: str, ty: str) -> str:
        return self.declare(name, ftype, ty)

    def max_for(self, path: str, what: str, literal: int | None = None) -> int:
        m, d = loop_bound(literal, self.cfg.loop_max)
        if d:
            self.report.assume("loop-max-default", path, f"{what} has no literal iteration count; max chosen by the converter", m)
        elif literal is not None and m < literal:
            self.report.assume("loop-max-clamped", path, f"{what} needs {literal} iterations; max clamped to the converter limit "
                               "(the run ends with a terminal LoopLimitExceeded)", m)
        return m

    def n_ForEachNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        coll, _ = self.expr(n.values, path)
        ftype, ty = map_type(n.type_arguments)
        self.scopes.append({})
        fname = self.loop_var(n.item_var, ftype, ty)
        body = self.block(n.body, f"{path}/body")
        self.scopes.pop()
        st = self.stmt("forEach", path, "ForEach", var=fname, **{"in": coll}, max=self.max_for(path, "ForEach"), body=body)
        self.done(n, path, "forEach")
        return [st]

    def n_RepeatNumberOfTimesXNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        cnt, _ = self.expr(n.number_of_times, path, "int")
        start, _ = self.expr(n.start_at, path, "int") if n.start_at is not None else (lit_int(0), "int")
        literal = None
        if isinstance(cnt, dict) and "$int" in cnt and start == lit_int(0):
            literal = int(cnt["$int"])
        self.scopes.append({})
        fname = self.loop_var(n.item_var, "int", "int")
        body = self.block(n.body, f"{path}/body")
        self.scopes.pop()
        to = op("sub", op("add", start, cnt), lit_int(1))
        st = self.stmt("forRange", path, "RepeatNumberOfTimes", var=fname, **{"from": start, "to": to}, max=self.max_for(path, "RepeatNumberOfTimes", literal), body=body)
        self.done(n, path, "forRange", ["a count of 0 still runs the body once is NOT modelled: forRange needs from <= to" ] if False else None)
        return [st]

    def n_WhileNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        cond = self.cond(n.condition, path)
        st = self.stmt("while", path, "While", cond=cond, max=self.max_for(path, "While"), body=self.block(n.body, f"{path}/body"))
        self.done(n, path, "while")
        return [st]

    def n_DoWhileNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        cond = self.cond(n.condition, path)
        st = self.stmt("while", path, "DoWhile", cond=cond, testAfter=True, max=self.max_for(path, "DoWhile"), body=self.block(n.body, f"{path}/body"))
        self.done(n, path, "while")
        return [st]

    def n_BreakNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        self.done(n, path, "break")
        return [self.stmt("break", path, "Break")]

    def n_ContinueNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        self.done(n, path, "continue")
        return [self.stmt("continue", path, "Continue")]

    def n_ReturnNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        self.done(n, path, "return")
        return [self.stmt("return", path, "Return")]

    def n_SwitchNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        ftype, ty = map_type(n.type_arguments)
        subject, _ = self.expr(n.expression, path, ty if ty != "any" else None)
        arms = n.arms

        def build(k: int) -> list[dict[str, Any]]:
            if k >= len(arms):
                return []
            a = arms[k]
            ap = f"{path}/arms/{k}"
            if a.key is None:
                return self.block(a.body, ap)
            key = self.literal_value(a.key, ty)
            st = self.stmt("if", path, "Case", cond=op("eq", subject, key), then=self.block(a.body, ap))
            rest = build(k + 1)
            if rest:
                st["else"] = rest
            return [st]

        out = build(0)
        self.done(n, path, "if", ["Switch lowered to an if chain"])
        return out

    def n_TryCatchNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        self.scopes.append({})
        pre = self.declare_variables(n.variables, path, False)
        body = [*pre, *self.block(n.try_body, f"{path}/try_body")]
        catches = []
        notes: list[str] = []
        for k, arm in enumerate(n.catches):
            ap = f"{path}/catches/{k}"
            codes = ["*"] if exception_code(arm.exception_type) == "uipath.Exception" else [exception_code(arm.exception_type)]
            if codes != ["*"]:
                notes.append(f"exception type {arm.exception_type} mapped to the error code {codes[0]} (the catalog must declare it); "
                             "the .NET type hierarchy is not modelled: only this exact type is caught")
            self.scopes.append({})
            entry: dict[str, Any] = {"codes": codes}
            if arm.var_name:
                entry["as"] = self.declare(arm.var_name, "record", "error")
            self.in_catch += 1
            try:
                entry["body"] = self.block(arm.body, ap)
            finally:
                self.in_catch -= 1
            self.scopes.pop()
            catches.append(entry)
        fin = self.block(n.finally_body, f"{path}/finally_body") if n.finally_body else None
        self.scopes.pop()
        if not catches and fin is None:
            self.done(n, path, "inline", ["TryCatch without catches or finally is inlined"])
            return body
        st = self.stmt("try", path, "TryCatch", body=body)
        if catches:
            st["catch"] = catches
        if fin is not None:
            st["finally"] = fin
        if catches:
            self.report.assume("catch-before-effect-only", path,
                               "MaybeAfterEffect errors are not handled (program.md section 4.1); the source handled all errors",
                               [c for e in catches for c in e["codes"]])
            notes.append(MAYBE_AFTER_EFFECT_NOTE)
            self.done(n, path, "try", notes, status="approximated")
        else:
            self.done(n, path, "try", notes)
        return [st]

    def n_RetryScopeNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        if n.condition_has_body:
            raise Unsupported("RetryScope with a condition activity")
        def lit(e: Any, default: int) -> int:
            if e is None:
                return default
            v, _ = self.expr(e, path, "int")
            if isinstance(v, dict) and "$int" in v:
                return int(v["$int"])
            raise Unsupported("RetryScope count is not a literal")
        retries = lit(n.number_of_retries, 3)
        if not 1 <= retries <= 100:
            raise Unsupported("RetryScope count outside 1..100")
        delay = self.timespan_ms(n.retry_interval) if n.retry_interval is not None else 3000
        if n.number_of_retries is None:
            self.report.assume("uipath-default", path, "RetryScope NumberOfRetries not set: UiPath default 3 used", 3)
        if n.retry_interval is None:
            self.report.assume("uipath-default", path, "RetryScope RetryInterval not set: UiPath default 3 s used", 3000)
        st = self.stmt("retry", path, "RetryScope", max=retries, delayMs=min(delay, 3_600_000), on=["*"],
                       body=self.block(n.body, f"{path}/body"))
        self.report.assume("catch-before-effect-only", path,
                           "MaybeAfterEffect errors are not retried (program.md section 4.2); the source retried all errors", ["*"])
        self.done(n, path, "retry", ["NumberOfRetries taken as the total number of attempts", MAYBE_AFTER_EFFECT_NOTE],
                  status="approximated")
        return [st]

    def n_ThrowNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        e = n.exception
        if isinstance(e, vb_types().VbExpr):
            tree, _ = vb.parse_vb_expr(e.text)
            if isinstance(tree, vb.NewObject) and len(tree.args) == 1:
                t = tree.class_name.split(".")[-1]
                code = exception_code(tree.class_name)
                msg, ty = self.E(tree.args[0])
                st = self.stmt("throw", path, "Throw", code=code, message=self.to_str(msg, ty))
                self.done(n, path, "throw", [f"exception type {t} raised as the error code {code}, the code a Catch of this type matches"])
                return [st]
        raise Unsupported("Throw of an exception that is not 'New <Type>(message)'")

    def n_RethrowNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        if not self.in_catch:
            raise Unsupported("Rethrow outside a catch")
        self.done(n, path, "rethrow")
        return [self.stmt("rethrow", path, "Rethrow")]

    def n_TerminateWorkflowNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        fields: dict[str, Any] = {"outcome": "failed"}
        if n.reason is not None:
            m, ty = self.expr(n.reason, path)
            fields["message"] = self.to_str(m, ty)
        st = self.stmt("stop", path, "TerminateWorkflow", **fields)
        self.done(n, path, "stop")
        return [st]

    def n_DelayNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        ms = self.timespan_ms(n.duration)
        if not 0 <= ms <= 3_600_000:
            raise Unsupported("Delay outside 0..3600 seconds")
        st = self.stmt("wait", path, "Delay", ms=lit_int(ms))
        self.done(n, path, "wait")
        return [st]

    def n_LogMessageNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        level = _LOG_LEVEL.get((n.level or "info").lower())
        if level is None:
            raise Unsupported(f"log level {n.level!r}")
        m, ty = self.expr(n.message, path)
        st = self.stmt("log", path, "LogMessage", level=level, message=self.to_str(m, ty))
        self.done(n, path, "log", ["Trace/Fatal map to debug/error"] if (n.level or "").lower() in ("trace", "fatal") else None)
        return [st]

    def n_WriteLineNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        m, ty = self.expr(n.text, path)
        st = self.stmt("log", path, "WriteLine", level="info", message=self.to_str(m, ty))
        self.done(n, path, "log", ["output panel text written to the run log"], status="approximated")
        return [st]

    def n_CommentNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        self.report.item(path, "Comment", "CommentNode", "ignored", "none", notes=["annotation without effect"])
        return []

    def n_CommentOutNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        self.report.item(path, "CommentOut", "CommentOutNode", "ignored", "none", notes=["disabled activities do not run"])
        self.mark(n, path, "ignored", "inside a Comment Out (disabled)")
        return []

    def n_InvokeWorkflowFileNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        target = self.resolve_file(n.workflow_file)
        if target is None:
            raise Unsupported(f"workflow file {n.workflow_file} is not part of the project")
        callee = self.flow_names[target]
        sig = self.sigs.get(callee)
        if sig is None:
            raise Unsupported(f"workflow {n.workflow_file} could not be parsed")
        args: dict[str, Any] = {}
        bind: dict[str, str] = {}
        for k, v in n.arguments.items():
            if k not in sig:
                raise Unsupported(f"argument {k} is not declared by {n.workflow_file}")
            direction, _ = sig[k]
            fname = safe_name(k)
            if direction in ("In", "InOut"):
                e, _ = self.expr(v, path)
                args[fname] = e
            if direction in ("Out", "InOut"):
                loc = self.want_var(v, f"output argument {k}")
                bind[loc.name] = fname
        st = self.stmt("callFlow", path, "InvokeWorkflowFile", flow=callee, args=args)
        if bind:
            st["bind"] = bind
        notes = ["ContinueOnError is not modelled"] if n.continue_on_error is not None else None
        self.done(n, path, "callFlow", notes, status="approximated" if notes else None)
        return [st]

    def resolve_file(self, ref: str) -> str | None:
        r = ref.replace("\\", "/").lstrip("./")
        if r in self.files:
            return r
        for rel in self.files:
            if rel.lower() == r.lower() or rel.lower().endswith("/" + r.lower()):
                return rel
        return None

    # ---- flowchart (tree-shaped only)
    def n_FlowchartNode(self, n: Any, path: str, root_level: bool = False) -> list[dict[str, Any]]:
        if not root_level:
            self.scopes.append({})
        pre = self.declare_variables(n.variables, path, root_level)
        seen: set[int] = set()

        def chain(f: Any, p: str) -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            while f is not None:
                if id(f) in seen:
                    raise Unsupported("flowchart has a join or a loop (only tree-shaped flowcharts are structured)")
                seen.add(id(f))
                c = type(f).__name__
                self.precheck_credentials(f)
                if c == "FlowStepNode":
                    out += self.block(f.body, f"{p}/body")
                    self.report.item(p, "FlowStep", c, "converted", "inline")
                    f, p = f.next, f"{p}/next"
                elif c == "FlowDecisionNode":
                    cond = self.cond(f.condition, p)
                    st = self.stmt("if", p, "FlowDecision", cond=cond, then=chain(f.true_branch, f"{p}/true_branch"))
                    els = chain(f.false_branch, f"{p}/false_branch")
                    if els:
                        st["else"] = els
                    self.report.item(p, "FlowDecision", c, "converted", "if")
                    out.append(st)
                    return out
                elif c == "FlowSwitchNode":
                    ftype, ty = map_type(f.type_arguments)
                    subject, _ = self.expr(f.expression, p, ty if ty != "any" else None)

                    def arms(k: int) -> list[dict[str, Any]]:
                        if k >= len(f.arms):
                            return []
                        a = f.arms[k]
                        ap = f"{p}/arms/{k}/node"
                        if a.key is None:
                            return chain(a.node, ap)
                        st = self.stmt("if", p, "FlowSwitchCase", cond=op("eq", subject, self.literal_value(a.key, ty)), then=chain(a.node, ap))
                        rest = arms(k + 1)
                        if rest:
                            st["else"] = rest
                        return [st]

                    out += arms(0)
                    self.report.item(p, "FlowSwitch", c, "converted", "if")
                    return out
                else:
                    raise Unsupported(f"flowchart node {c}")
            return out

        body = chain(n.start, f"{path}/start")
        if not root_level:
            self.scopes.pop()
        self.done(n, path, "inline", ["flowchart structured as nested statements"])
        return [*pre, *body]

    def n_ParallelNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        raise Unsupported("Parallel is not in flowir v0")

    def n_ParallelForEachNode(self, n: Any, path: str) -> list[dict[str, Any]]:
        raise Unsupported("ParallelForEach is not in flowir v0")

    # ---- office scopes (resources)
    def n_office_scope(self, n: Any, path: str) -> list[dict[str, Any]]:
        c = type(n).__name__
        kind, argname, pathfield = _SCOPES[c]
        self.res_n += 1
        rname = safe_name(f"{self.flow}_{n.scope_var}_{self.res_n}")
        act = self.action_name(n)
        self.precheck_credentials(n)
        cap = "uipath." + lower_camel(act)
        open_args = {snake_to_camel(pathfield): self.field_value(getattr(n, pathfield), path)}
        for f in dataclasses.fields(n):
            if f.name in (pathfield, "scope_var", "body", "display_name"):
                continue
            v = getattr(n, f.name)
            if v is None:
                continue
            if _is_secret_field(f.name) and not self.is_variable_ref(v):
                if not self.credential_computed(f.name, v, path):
                    open_args[snake_to_camel(f.name)] = self.secret_ref(path, f.name)
                    continue
            elif self.conn_checked(f.name, v):
                self.check_connection_string(f.name, v, path)
            open_args[snake_to_camel(f.name)] = self.field_value(v, path)
        auto = getattr(n, "auto_save", None)
        save = not (isinstance(auto, str) and auto.strip().lower() == "false")
        self.resources.append((rname, argname))
        body = self.block(n.body, f"{path}/body")
        self.resources.pop()
        st = self.stmt("scope", path, act, resource={"name": rname, "kind": kind},
                       open={"capability": cap + ".open", "args": open_args},
                       close={"capability": cap + ".close", "args": {argname: {"$resource": rname}, "save": save}},
                       body=body)
        self.done(n, path, "scope", [("the scope closes (and saves) the document when left" if save else
                                      "AutoSave is False in the source: the scope closes without saving"),
                                     "close also runs when the scope is left by an error (program.md section 5.1)"
                                     + ("; partial edits are then saved" if save else "")])
        return [st]

    def is_variable_ref(self, v: Any) -> bool:
        T = vb_types()
        return isinstance(v, T.VbExpr) and bool(_IDENT.match(v.text.strip())) and self.lookup(v.text.strip()) is not None

    def is_computed(self, v: Any) -> bool:
        """A value computed at run time (an expression other than a plain string literal): it is not plaintext."""
        T = vb_types()
        if isinstance(v, T.VbExpr):
            return not _VB_STRING_LITERAL.match(v.text.strip())
        if isinstance(v, str):
            t = v.strip()
            return len(t) >= 2 and t.startswith("[") and t.endswith("]") and not _VB_STRING_LITERAL.match(t[1:-1].strip())
        return False

    @staticmethod
    def literal_parts(e: Any) -> list[str | None]:
        """Parts of a flowir string expression: a literal is a str, a pure single variable read is None, anything else
        (call, conditional, ...) is the OTHER_MARK string. Concatenations are flattened."""
        if isinstance(e, str):
            return [e]
        if isinstance(e, dict) and e.get("op") == "concat":
            return [p for a in e["args"] for p in UiPathConverter.literal_parts(a)]
        if isinstance(e, dict) and set(e) == {"var"}:
            return [None]
        return [OTHER_MARK]

    @staticmethod
    def source_text(v: Any) -> str:
        return str(getattr(v, "text", v))

    def credential_parts(self, v: Any, path: str) -> list[str | None]:
        try:
            return self.literal_parts(self.field_value(v, path))
        except Unsupported:
            raise Unsupported(INLINE_CREDENTIAL_REASON, [self.source_text(v)])

    def credential_computed(self, name: str, v: Any, path: str) -> bool:
        """A password-like value. False: a pure literal (also a concatenation of literals): the caller makes a secret
        reference. True: exactly one variable read, kept with a note. Anything else is unsupported, and the whole
        value text is replaced by ``<redacted>`` everywhere."""
        if not self.is_computed(v):
            return False
        parts = self.credential_parts(v, path)
        if all(isinstance(p, str) and OTHER_MARK not in p for p in parts):
            return False
        if parts == [None]:
            self.approx(SECRET_EXPR_NOTE.format(field=name))
            return True
        raise Unsupported(INLINE_CREDENTIAL_REASON, [self.source_text(v)])

    def credentials_bearing(self, v: Any) -> bool:
        """Any source string inside the argument holds a ``key=`` naming pass/password/pwd."""
        return any(has_cred_key(t) for t in source_strings(v))

    def check_connection_string(self, name: str, v: Any, path: str) -> None:
        """Only a password key carrying exactly one variable read passes; a hidden or any other password is inline."""
        bearing = self.credentials_bearing(v)
        marked = "".join(VAR_MARK if p is None else p for p in self.credential_parts(v, path))
        status = conn_credential(marked)
        if status == "inline" or (bearing and (OTHER_MARK in marked or status != "variable")):
            raise Unsupported(INLINE_CREDENTIAL_REASON, source_strings(v))
        if status == "variable":
            self.approx(SECRET_EXPR_NOTE.format(field=name))

    def precheck_credentials(self, n: Any) -> None:
        """The one choke point: runs for EVERY node of every kind (``node`` and each flowchart node) BEFORE any
        per-kind conversion, over the node's own source fields found by a generic walk (``own_fields``), so an
        unsupported credential-bearing activity is reported by template only and a new kind is covered by default."""
        saved = list(self.cur_notes)
        try:
            for name, v in own_fields(n):
                if _is_secret_field(name):
                    if not self.is_variable_ref(v):
                        self.credential_computed(name, v, "")
                elif self.conn_checked(name, v):
                    self.check_connection_string(name, v, "")
        finally:
            self.cur_notes[:] = saved

    def conn_checked(self, name: str, v: Any) -> bool:
        return bool(_CONN_FIELD.search(name)) or self.credentials_bearing(v)

    def secret_ref(self, path: str, field_name: str, output: bool = False) -> dict[str, Any]:
        """A password-like source value is never copied: it becomes a secret reference the user provisions."""
        sid = slug_secret_id(self.report.program, path, field_name)
        self.report.secret(sid)
        if output:
            self.report.assume("secret-to-provision", path, CREDENTIAL_OUTPUT_DETAIL.format(field=field_name, sid=sid), sid)
            return {"$secret": {"id": sid}}
        self.report.assume("secret-to-provision", path, PLAINTEXT_SECRET_DETAIL.format(field=field_name, sid=sid), sid)
        self.approx(f"plaintext value of '{field_name}' replaced by a secret reference")
        return {"$secret": {"id": sid}}

    # ---- generic capability call
    def field_value(self, v: Any, path: str) -> Any:
        T = vb_types()
        if isinstance(v, (T.VbExpr, T.Literal)):
            return self.expr(v, path)[0]
        if isinstance(v, bool):
            return v
        if isinstance(v, int):
            return lit_int(v)
        if isinstance(v, str):
            t = v.strip()
            if len(t) >= 2 and t.startswith("[") and t.endswith("]"):
                return self.vb(t[1:-1], path)[0]   # a bracketed attribute is a VB expression, not text
            return v
        if isinstance(v, dict):
            return {"record": {k: self.field_value(x, path) for k, x in v.items() if x is not None}}
        if isinstance(v, list):
            return lst(*[self.field_value(x, path) for x in v])
        if dataclasses.is_dataclass(v) and not isinstance(v, type):
            return {"record": {snake_to_camel(f.name): self.field_value(getattr(v, f.name), path)
                               for f in dataclasses.fields(v) if getattr(v, f.name) is not None}}
        raise Unsupported(f"argument of type {type(v).__name__}")

    @staticmethod
    def typed_literal(name: str, v: str) -> Any:
        """A raw (non-expression) attribute of a generic activity. Only arguments in the converter's type table
        (``_BOOL_ARGS`` / ``_INT_ARGS``) are typed; any other string stays a string, even ``"true"`` or ``"42"``."""
        t = v.strip()
        if name in _BOOL_ARGS and t.lower() in ("true", "false"):
            return t.lower() == "true"
        if name in _INT_ARGS and re.fullmatch(r"-?\d+", t):
            return lit_int(int(t))
        return v

    def generic_call(self, n: Any, path: str) -> list[dict[str, Any]]:
        T = vb_types()
        c = type(n).__name__
        act = self.action_name(n)
        reader = c.startswith(_READER_PREFIXES)
        args: dict[str, Any] = {}
        bind: dict[str, str] = {}
        guessed: list[str] = []
        as_input: list[str] = []
        pre: list[dict[str, Any]] = []
        if c == "GetPasswordNode" and getattr(n, "protected_password", None) and self.is_variable_ref(n.result):
            # the DPAPI input is never decoded or copied: the result variable is assigned from a secret reference
            loc = self.lookup(n.result.text.strip())
            sid = slug_secret_id(self.report.program, path, "protectedPassword")
            self.report.secret(sid)
            self.report.assume("secret-to-provision", path, "DPAPI-protected value replaced by a secret reference; "
                               f"provision it with `flowir secret set {sid}`", sid)
            st = self.stmt("assign", path, act, var=loc.name, value={"$secret": {"id": sid}})
            self.done(n, path, "assign", ["the DPAPI-protected password is not decoded; provide the value as a secret"],
                      status="approximated")
            return [st]
        for f in dataclasses.fields(n):
            if f.name in ("display_name", "extra_attrs", "has_populated_collections", "has_populated_files"):
                continue
            v = getattr(n, f.name)
            if v is None:
                continue
            arg = snake_to_camel(f.name)
            if _is_secret_field(f.name):
                if self.is_variable_ref(v):
                    loc = self.lookup(v.text.strip())
                    if c in _CRED_OUTPUT_NODES:
                        # an output that receives the credential: the variable is defined from a secret reference
                        pre.append(self.stmt("assign", path, act, var=loc.name, value=self.secret_ref(path, f.name, output=True)))
                        guessed.append(arg)
                        continue
                    # an input variable leaks nothing: normal path (the "passed as inputs" note covers it)
                elif self.credential_computed(f.name, v, path):
                    pass   # variables only: kept as an expression; the variable carries a secret
                else:
                    args[arg] = self.secret_ref(path, f.name)
                    continue
            elif self.conn_checked(f.name, v):
                self.check_connection_string(f.name, v, path)
            if isinstance(v, T.VbExpr) and _IDENT.match(v.text.strip()) and (f.name in _NODE_OUT_NAMES or (reader and f.name in _READER_OUT_NAMES)
                                                                                       or (c in _CRED_OUTPUT_NODES and f.name == "username")):
                loc = self.lookup(v.text.strip())
                if loc is not None:
                    bind[loc.name] = arg
                    guessed.append(arg)
                    continue
            args[arg] = self.typed_literal(f.name, v) if isinstance(v, str) else self.field_value(v, path)
            if isinstance(v, T.VbExpr) and _IDENT.match(v.text.strip()) and self.lookup(v.text.strip()) is not None:
                as_input.append(arg)
        for pref, argname in _RESOURCE_ARG:
            if c.startswith(pref):
                for rname, an in reversed(self.resources):
                    if an == argname:
                        args[argname] = {"$resource": rname}
                        break
        if c in _PRES_CLASSES:
            for rname, an in reversed(self.resources):
                if an == "presentation":
                    args["presentation"] = {"$resource": rname}
                    break
        fields: dict[str, Any] = {"capability": "uipath." + lower_camel(act), "args": args}
        if bind:
            fields["bind"] = bind
        st = self.stmt("call", path, act, **fields)
        notes = ["capability name and argument directions are conventions until a catalog defines them"]
        if guessed:
            notes.append("treated as results: " + ", ".join(sorted(guessed)))
        if as_input:
            notes.append("variables passed as inputs (the source argument direction is not modelled; an output "
                         "would not be assigned): " + ", ".join(sorted(as_input)))
        self.done(n, path, "call", notes, status="approximated")
        return [*pre, st]


def exception_code(type_name: str) -> str:
    """``uipath.<ExceptionTypeName>`` from a .NET type as written in the XAML (program.md section 4)."""
    simple = re.split(r"[:.]", type_name.strip())[-1]
    simple = re.sub(r"[^A-Za-z0-9]", "", simple) or "Error"
    return "uipath." + simple[0].upper() + simple[1:]


def name_key(c: UiPathConverter) -> str:
    return c.flow


_VB_TYPES: Any = None


def vb_types() -> Any:
    global _VB_TYPES
    if _VB_TYPES is None:
        from truestep.uipath.dsl import types as t
        _VB_TYPES = t
    return _VB_TYPES


def find_project(path: Path) -> tuple[str, dict[str, Path], str]:
    """(source name, relative path -> file, entry relative path)."""
    if path.is_file():
        return path.name, {path.name: path}, path.name
    files = {p.relative_to(path).as_posix(): p for p in sorted(path.rglob("*.xaml"))}
    if not files:
        raise SystemExit(f"no .xaml files under {path}")
    entry = None
    pj = path / "project.json"
    if pj.is_file():
        try:
            entry = json.loads(pj.read_text(encoding="utf-8")).get("main")
        except (ValueError, OSError):
            entry = None
    if entry not in files:
        entry = "Main.xaml" if "Main.xaml" in files else sorted(files)[0]
    return path.name, files, entry


def convert_path(path: str | Path, cfg: Config | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    source, files, entry = find_project(Path(path))
    return UiPathConverter(source, files, cfg).convert(entry)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="uipath2flowir", description="Convert a UiPath project (.xaml) to a flowir program.")
    ap.add_argument("input", help="a .xaml file or a project directory")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--loop-max", type=int, default=DEFAULT_LOOP_MAX)
    a = ap.parse_args(argv)
    program, report = convert_path(a.input, Config(a.loop_max))
    Path(a.output).write_text(dumps(program), encoding="utf-8")
    Path(a.report).write_text(dumps(report), encoding="utf-8")
    s = report["summary"]
    print(f"{report['source']['file']}: {s['converted']} converted, {s['approximated']} approximated, "
          f"{s['unsupported']} unsupported, {s['ignored']} ignored", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
