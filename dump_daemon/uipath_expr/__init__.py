"""UiPath XAML中の`[...]`角括弧式(`uipath_dsl.types.VbExpr`の中身)をLarkで
構文解析するモジュール。design/uipath_vb_expression_mapping.mdで実機確認
(知見2・5・14・30・32・36)した構文の範囲——フルVB.NET文法ではなく、実機で
受理されると確認できた演算子・関数呼び出し・リテラルのみ——をカバーする。

`dump_daemon.pad_expr`(PAD用)と同じ設計方針を踏襲する:

1. **演算子の優先順位は公開仕様に基づく(実機の混在式での評価順は未検証)**。
   design/uipath_vb_expression_mapping.md知見32・36で確認したのは「各演算子が
   単独で`[...]`式として受理され、変換無しで直列化される」ことだけで、
   異なる優先順位の演算子を括弧無しで混在させた式が実機でどう評価されるかは
   実機確認していない。以下の優先順位はMicrosoft Learn「Operator
   Precedence - Visual Basic」(`learn.microsoft.com/en-us/dotnet/visual-basic/
   language-reference/operators/operator-precedence`)の現行版に基づく
   (高い順: `^` > 単項`+`/`-` > `*`/`/` > `\\`(整数除算) > `Mod` >
   二項`+`/`-` > `&` > 比較(`=`/`<>`/`<`/`>`/`<=`/`>=`/`Is`/`IsNot`) >
   `Not` > `And`/`AndAlso` > `Or`/`OrElse` > `Xor`、`Xor`が論理/ビット演算子
   群の中で最も緩い)。2026-11-05: 文法の実装がこの並び(`And`>`Or`>`Xor`)と
   逆(`Or`>`Xor`>`And`の順に外側から内側へネストしていた)になっていた
   実装バグを発見・修正した——`And`/`Or`/`Xor`を括弧無しで混在させる実機
   データが知見32・36のいずれにも無かったため、長らく未検出だった
   (`tests/test_uipath_expr.py`の`test_and_or_xor_relative_precedence_matches_official_vb_spec`
   参照)。
2. **フォールバック方針**: この文法が対応していない入力(文字列補間
   `$"..."`の中身・未対応の関数・構文エラー)に遭遇した場合、構造化を
   諦めて`tree=None`とし元のテキストをそのまま保持する——構文解析の失敗で
   テキストを失うことは絶対に無い(`pad_expr`・`pad_codegen`と同じ
   「でっち上げない」方針)。
3. **キーワード演算子は大文字小文字を区別しない**: VB.NET自体が言語全体で
   大文字小文字を区別しない仕様であり、知見30のREFrameworkテンプレート
   実例(`[SystemException is Nothing]`、小文字の`is`)でも確認済み——
   Studioの自動整形を経ない外部ソースではキーワードの大文字小文字が
   揺れうる。
4. **文字列補間`$"...{expr}..."`の中身は、この文法(Lark)のレクサ自体は
   解析しない**: `$"..."`全体を1つの不透明な`InterpolatedString`
   アトムとして文字列のまま保持する。`INTERP_STRING`トークンの正規表現
   (下記`_GRAMMAR`定義参照)は、`{expr}`内部にネストしたVB文字列リテラル
   (例: `If(age = 1, "", "s")`の`""`/`"s"`)と、補間文字列自身の`""`
   エスケープを区別できない——`{`で始まるかどうかを見ない単純な
   正規表現では、レクサの時点でこの2つの意味論的に別物な`"`の使われ方を
   判別不能。**この限界は知見66で解消した**: Larkに渡す前に
   `_prescan_interpolated_strings()`が`{`/`}`の深さとネストしたクォート
   状態を追跡する専用の状態機械(`_find_interp_string_span()`)で
   `$"..."`の正しい境界を自前で確定し、見つかった区間を不透明な
   プレースホルダ(`$"INTERP<n>"`)へ一時的に置き換えてからLarkへ渡す
   ——Lark自身の正規表現は書き換えず、前処理1段で区別不能問題を回避する。
   パース後、`_ExprTransformer`がプレースホルダを元の生テキストへ
   戻して`InterpolatedString.raw`に格納するため、`uipath_codegen/
   render.py`側(知見65)の`{`/`}`状態機械がそのまま`{expr}`内の
   ネストした文字列リテラルも含めて正しく分割・コード生成できる
   (知見65の時点で既にこの能力は実装済みだったが、レクサ側がそもそも
   境界を誤検出していたため到達できなかった)。境界が最後まで
   見つからない(閉じる`"`が無い等)場合は置き換えずに元のテキストを
   そのまま残し、Larkの構文エラー→`(None, raw_text)`という既存の
   安全なフォールバックに委ねる——でっち上げた置換はしない。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Union

from lark import Lark, Transformer
from lark.exceptions import LarkError

_GRAMMAR = r"""
?expr: xor_expr

?xor_expr: or_expr
         | xor_expr _XOR or_expr -> xor_

?or_expr: and_expr
        | or_expr _OR and_expr     -> or_
        | or_expr _ORELSE and_expr -> orelse_

?and_expr: not_expr
         | and_expr _AND not_expr     -> and_
         | and_expr _ANDALSO not_expr -> andalso_

?not_expr: comparison
         | _NOT not_expr -> not_

?comparison: concat
           | concat comp_op concat -> comparison

comp_op: EQ | NE | LE | GE | LT | GT | IS | ISNOT

?concat: add_expr
       | concat _AMP add_expr -> concat_

?add_expr: mod_expr
         | add_expr _PLUS mod_expr  -> add
         | add_expr _MINUS mod_expr -> sub

?mod_expr: intdiv_expr
         | mod_expr _MOD intdiv_expr -> mod_

?intdiv_expr: muldiv_expr
            | intdiv_expr _BACKSLASH muldiv_expr -> intdiv_

?muldiv_expr: unary_expr
            | muldiv_expr _STAR unary_expr  -> mul
            | muldiv_expr _SLASH unary_expr -> div

?unary_expr: power_expr
           | _MINUS unary_expr -> neg
           | _PLUS unary_expr  -> pos

?power_expr: postfix
           | postfix _CARET unary_expr -> pow_

// 知見118: `in_Config("x").ToString.ToLower.Equals("yes")`のような、関数
// 呼び出し結果へのメンバ/メソッドアクセスの連鎖。既存の`IDENT`トークンの
// 正規表現(ドット区切りを1トークンとして貪欲マッチする)の都合上、
// `.`以降の連続するメンバ名は(間に`(`が現れるまで)1つのIDENTトークンに
// まとめて吸収される——`members`タプルへの分割は`_ExprTransformer`側で
// 文字列を`.`で割って行う(文法側では単一トークンのまま)。
?postfix: atom
        | postfix "." IDENT "(" arglist ")" -> chained_call
        | postfix "." IDENT                 -> chained_access
        | postfix "(" arglist ")"           -> invoke

?atom: IDENT "(" arglist ")" -> func_call
     | IDENT                 -> ident
     | CHAR                  -> char_lit
     | STRING                -> string_lit
     | _FUNCTION "(" IDENT ")" expr -> lambda_
     | INTERP_STRING         -> interp_string
     | NUMBER                -> number_lit
     | TRUE                  -> true_lit
     | FALSE                 -> false_lit
     | NOTHING                -> nothing_lit
     | "(" expr ")"          -> paren
     | "{" arglist "}"       -> array_lit
     | _NEW IDENT "(" ")" "{" arglist "}" -> new_array_lit
     | _NEW IDENT "(" expr ("," expr)* ")" -> new_object
     | _NEW IDENT "(" _OF IDENT ("," IDENT)* ")" -> new_generic
     | _NEW IDENT "(" _OF IDENT ("," IDENT)* ")" _FROM "{" arglist "}" -> new_generic_from

arglist: [expr ("," expr)*]

// ルールエイリアス自体で演算子の種類が確定するトークンはアンダースコア始まりに
// して構文木から除外する(pad_exprと同じLark慣習)。比較演算子はcomp_opが
// どの種類かを判定するために必要なので除外しない。
_PLUS.1: "+"
_MINUS.1: "-"
_STAR.1: "*"
_SLASH.1: "/"
_BACKSLASH.1: "\\"
_CARET.1: "^"
_AMP.1: "&"
NE.2: "<>"
LE.2: "<="
GE.2: ">="
LT.1: "<"
GT.1: ">"
EQ.1: "="
ISNOT.3: /IsNot\b/i
IS.2: /Is\b/i
_ANDALSO.3: /AndAlso\b/i
_AND.2: /And\b/i
_ORELSE.3: /OrElse\b/i
_OR.2: /Or\b/i
_XOR.2: /Xor\b/i
_NOT.2: /Not\b/i
_MOD.2: /Mod\b/i
TRUE.2: /True\b/i
FALSE.2: /False\b/i
NOTHING.2: /Nothing\b/i
_NEW.2: /New\b/i
_OF.2: /Of\b/i
_FROM.2: /From\b/i
_FUNCTION.3: /Function\b/i

INTERP_STRING.3: /\$"([^"]|"")*"/
CHAR.2: /"([^"]|"")"[cC](?![A-Za-z0-9_])/
STRING.1: /"([^"]|"")*"/
// 知見366: 指数(1E3)と型文字(10L・3R・1.5D など)。記号の型文字(% & @ ! #)は `&` 演算子と紛れるので扱わない。
// 先読みは型文字の後ろだけ(`3And 1`・`10Mod 3` は数字と演算子に分ける、レビュー 4949746)
NUMBER.1: /(\d+\.\d+|\d+)([eE][+-]?\d+)?((?i:UI|UL|US|[SILDFR])(?![A-Za-z0-9_]))?/
IDENT.0: /[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*/

%import common.WS
%ignore WS
"""

_PARSER = Lark(_GRAMMAR, start="expr", parser="lalr")


@dataclass(frozen=True)
class BinOp:
    """2項演算子(`comp_op`の中身・`&`・`+`/`-`・`Mod`・`\\`・`*`/`/`・`^`・
    `And`/`AndAlso`/`Or`/`OrElse`/`Xor`)。`op`は正規化済みの演算子文字列
    (大文字小文字はVB側の表記のまま保持、例: `"Mod"`)。"""

    op: str
    left: "ExprNode"
    right: "ExprNode"


@dataclass(frozen=True)
class UnaryOp:
    """前置単項演算子。`Not`・単項`-`・単項`+`。"""

    op: str
    operand: "ExprNode"


@dataclass(frozen=True)
class Paren:
    """元のテキストに明示的に書かれた丸括弧(`pad_expr.Paren`と同じ:
    優先順位の仮定に関わらず、実在した丸括弧の事実そのものを保持する)。"""

    inner: "ExprNode"


@dataclass(frozen=True)
class FuncCall:
    """関数呼び出し(`CStr(x)`/`CInt(x)`/`CDbl(x)`/`CBool(x)`/`IsNothing(x)`/
    三項演算子`If(cond, t, f)`/`String.IsNullOrEmpty(x)`等、知見32・36で
    実機確認済みの形)。三項`If`は構文上は単なる3引数の関数呼び出しとして
    扱う(知見36で確認した通りXAML上も特別な要素にはならず`[...]`内の
    通常の関数呼び出し構文のまま)。`name`はドット区切りの静的メソッド名
    (`String.IsNullOrEmpty`)も含みうる。"""

    name: str
    args: tuple["ExprNode", ...]


@dataclass(frozen=True)
class Ident:
    """変数参照、またはドット区切りのメンバ/静的クラス参照
    (`String.IsNullOrEmpty`のクラス部分等、関数呼び出しの対象ではない
    単独の参照として出現した場合)。"""

    name: str


@dataclass(frozen=True)
class ChainedAccess:
    """知見118: `target.Member1.Member2...MemberN`(引数なし、`args`は
    `None`)、または`target.Member1...MemberN(args)`(末尾のみ引数付き
    呼び出し、`args`はタプル)。`target`は`Ident`(静的クラス参照)とは違い
    任意の式——`FuncCall`の結果に対するメンバアクセス(`in_Config("x").
    ToString`等)が確認済みの唯一の実例。`members`は`.`区切りの各セグ
    メントを文字列として保持する(個々のセグメントの意味論——プロパティか
    メソッドか——は`uipath_codegen/render.py`側が確認済みの語彙と照合して
    判断する、でっち上げ回避)。"""

    target: "ExprNode"
    members: tuple[str, ...]
    args: tuple["ExprNode", ...] | None


@dataclass(frozen=True)
class StringLiteral:
    """文字列リテラル。`value`はVB側の`""`エスケープを`"`1個に正規化済み
    (知見36)。"""

    value: str
    char: bool = False  # `"x"c`(Char のリテラル)。値は 1 文字の文字列


@dataclass(frozen=True)
class Invoke:
    """`x(0)("列")` の 2 段目以降の呼び出し(関数呼び出し・添字の結果をさらに呼ぶ)。"""

    target: "ExprNode"
    args: tuple["ExprNode", ...]


@dataclass(frozen=True)
class Lambda:
    """`Function(r) 式`(1 引数のラムダ式。LINQ の Select などの引数)。"""

    param: str
    body: "ExprNode"


@dataclass(frozen=True)
class InterpolatedString:
    """文字列補間`$"...{expr}..."`(知見36)。モジュールdocstring参照の通り、
    `{expr}`の中身は解析せず`raw`に生テキストをそのまま保持する(既知の限界)。
    """

    raw: str


@dataclass(frozen=True)
class NumberLiteral:
    value: float | int
    # 型文字(大文字に揃えたもの)。"" は無し。D(Decimal)・F(Single)は生成コードに同じ型が無いので描画で止める。
    type_char: str = ""


@dataclass(frozen=True)
class BoolLiteral:
    value: bool


@dataclass(frozen=True)
class NothingLiteral:
    """VBの`Nothing`(知見36: Pythonの`None`に対応)。"""


@dataclass(frozen=True)
class ArrayLiteral:
    """配列/コレクションリテラル`{a, b, c}`(design/uipath_xaml_findings.md
    知見5、design/uipath_vb_expression_mapping.md「確認済み」表。Python
    `[a, b, c]`に対応)。"""

    items: tuple["ExprNode", ...]


@dataclass(frozen=True)
class NewObject:
    """知見148: `New ClassName(arg1, arg2, ...)`というVB.NETの一般的な
    オブジェクト構築構文(`New Exception("message")`、`Manyakarthik/
    210701152-CS19P21-ARPA`の`Throw.Exception`属性で発見)——知見125の
    `New Integer() {...}`配列構築構文とは別の、未確認だった構文領域。
    `class_name`は完全修飾でない場合もある生のクラス名の文字列
    (ドット区切りの完全修飾名もそのまま保持、分解しない)。少なくとも
    1個の引数を要求する(`uipath_expr`文法上、引数無し`New X()`は
    知見125の配列構築構文の空括弧部分と構文的に区別できないため——
    実機確認済みの範囲でも常に1個以上の引数を持つため実害は無い)。
    どのクラス名が安全に変換できるかは`uipath_codegen`側の確認済み
    許可リストに委ねる(でっち上げた任意クラスの変換はしない)。"""

    class_name: str
    args: tuple["ExprNode", ...]
    # `New Dictionary(Of String, Object)` の型引数(引数無しの総称型構築)。
    type_args: tuple[str, ...] = ()
    # コレクション初期化子 `From {a, b}` の項目(知見371)。None は `From` 無し
    from_items: tuple["ExprNode", ...] | None = None


ExprNode = Union[
    BinOp,
    UnaryOp,
    Paren,
    FuncCall,
    Ident,
    ChainedAccess,
    StringLiteral,
    InterpolatedString,
    NumberLiteral,
    BoolLiteral,
    NothingLiteral,
    ArrayLiteral,
    NewObject,
    Invoke,
    Lambda,
]


def _unescape_vb_string(raw: str) -> str:
    """`"He said ""hi"" today"`形式(両端の`"`込み)を`He said "hi" today`
    (中身のみ、`""`→`"`に正規化)へ変換する(知見36)。"""
    inner = raw[1:-1]
    return inner.replace('""', '"')


class _ExprTransformer(Transformer):
    def __init__(self, interp_placeholders: dict[str, str] | None = None):
        super().__init__()
        self._interp_placeholders = interp_placeholders or {}

    def ident(self, children: list) -> Ident:
        (tok,) = children
        return Ident(name=str(tok))

    def string_lit(self, children: list) -> StringLiteral:
        (tok,) = children
        return StringLiteral(value=_unescape_vb_string(str(tok)))

    def char_lit(self, children: list) -> StringLiteral:
        (tok,) = children
        return StringLiteral(value=_unescape_vb_string(str(tok)[:-1]), char=True)

    def invoke(self, children: list) -> "Invoke":
        target, args = children
        return Invoke(target=target, args=tuple(args))

    def lambda_(self, children: list) -> "Lambda":
        param, body = children
        return Lambda(param=str(param), body=body)

    def interp_string(self, children: list) -> InterpolatedString:
        (tok,) = children
        raw = self._interp_placeholders.get(str(tok), str(tok))
        return InterpolatedString(raw=raw)

    def number_lit(self, children: list) -> NumberLiteral:
        (tok,) = children
        m = re.fullmatch(r"([\d.]+(?:[eE][+-]?\d+)?)([A-Za-z]*)", str(tok))
        digits, type_char = m.group(1), m.group(2).upper()
        is_float = "." in digits or "e" in digits.lower()
        if type_char in ("S", "I", "L", "US", "UI", "UL"):
            if is_float:
                # VB では整数の型文字を小数・指数に付けられない(コンパイルエラー)。
                raise ValueError(f"integral type character on a floating literal: {tok}")
            return NumberLiteral(value=int(digits), type_char=type_char)
        value: float | int = float(digits) if is_float or type_char == "R" else int(digits)
        if value == float("inf"):
            raise ValueError(f"literal overflows Double: {tok}")
        return NumberLiteral(value=value, type_char=type_char)

    def true_lit(self, children: list) -> BoolLiteral:
        return BoolLiteral(value=True)

    def false_lit(self, children: list) -> BoolLiteral:
        return BoolLiteral(value=False)

    def nothing_lit(self, children: list) -> NothingLiteral:
        return NothingLiteral()

    def paren(self, children: list) -> Paren:
        (inner,) = children
        return Paren(inner=inner)

    def array_lit(self, children: list) -> ArrayLiteral:
        (items,) = children
        return ArrayLiteral(items=tuple(items))

    def new_array_lit(self, children: list) -> ArrayLiteral:
        """知見125: `New Integer() {1, 2, 3}`というVB.NETの明示的配列構築
        構文(知見122で発見・保留)。要素型名(`Integer`等)はPythonの
        動的型付けリストに対応先が無く、既存の`{a, b, c}`(`array_lit`)
        同様に型情報を保持しない`ArrayLiteral`へそのまま帰着させる——
        値そのもの(要素リスト)の意味論は`{...}`形と完全に同じであり、
        でっち上げた型変換ロジックは追加しない。"""
        _type_name, items = children
        return ArrayLiteral(items=tuple(items))

    def new_object(self, children: list) -> NewObject:
        """知見148: `New ClassName(arg1, arg2, ...)`。"""
        class_name_tok, *args = children
        return NewObject(class_name=str(class_name_tok), args=tuple(args))

    def new_generic(self, children: list) -> NewObject:
        class_name_tok, *type_toks = children
        return NewObject(class_name=str(class_name_tok), args=(), type_args=tuple(map(str, type_toks)))

    def new_generic_from(self, children: list) -> NewObject:
        class_name_tok, *type_toks, items = children
        return NewObject(class_name=str(class_name_tok), args=(), type_args=tuple(map(str, type_toks)),
                         from_items=tuple(items))

    def func_call(self, children: list) -> FuncCall:
        name_tok, args = children
        return FuncCall(name=str(name_tok), args=tuple(args))

    def chained_access(self, children: list) -> ChainedAccess:
        target, member_tok = children
        return ChainedAccess(target=target, members=tuple(str(member_tok).split(".")), args=None)

    def chained_call(self, children: list) -> ChainedAccess:
        target, member_tok, args = children
        return ChainedAccess(
            target=target, members=tuple(str(member_tok).split(".")), args=tuple(args)
        )

    def arglist(self, children: list) -> list:
        """知見118: `arglist: [expr ("," expr)*]`の`[...]`(Larkの
        maybe_placeholders既定動作)は、引数0個の場合に空リストではなく
        単一の`None`プレースホルダ子を生成する——`Foo()`のような引数無し
        呼び出しが`FuncCall(args=(None,))`という壊れた木になる、本来は
        別件の`ChainedAccess`実装中に偶然発見した既存のバグ。VB式の
        引数が実際にPythonの`None`になることは無い(`Nothing`は
        `NothingLiteral()`に正規化される)ため、このケースのみ安全に
        空リストへ変換できる。"""
        if children == [None]:
            return []
        return list(children)

    def comp_op(self, children: list) -> str:
        (tok,) = children
        return str(tok)

    def comparison(self, children: list) -> BinOp:
        left, op, right = children
        return BinOp(op=op, left=left, right=right)

    def or_(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="Or", left=left, right=right)

    def orelse_(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="OrElse", left=left, right=right)

    def xor_(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="Xor", left=left, right=right)

    def and_(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="And", left=left, right=right)

    def andalso_(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="AndAlso", left=left, right=right)

    def not_(self, children: list) -> UnaryOp:
        (operand,) = children
        return UnaryOp(op="Not", operand=operand)

    def concat_(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="&", left=left, right=right)

    def add(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="+", left=left, right=right)

    def sub(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="-", left=left, right=right)

    def mod_(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="Mod", left=left, right=right)

    def intdiv_(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="\\", left=left, right=right)

    def mul(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="*", left=left, right=right)

    def div(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="/", left=left, right=right)

    def pow_(self, children: list) -> BinOp:
        left, right = children
        return BinOp(op="^", left=left, right=right)

    def neg(self, children: list) -> UnaryOp:
        (operand,) = children
        return UnaryOp(op="-", operand=operand)

    def pos(self, children: list) -> UnaryOp:
        (operand,) = children
        return UnaryOp(op="+", operand=operand)


def render_expr(node: ExprNode) -> str:
    """構文木から、元のVB式テキストに意味的に同等な可読テキストを再構成する。

    `pad_expr.render_expr()`と同じ方針: `BinOp`/`UnaryOp`は優先順位の仮定に
    基づいて括弧を補ったりせず、常に`"{left} {op} {right}"`の並びをそのまま
    出力する——丸括弧は`Paren`ノード(元のテキストに実在した丸括弧)からしか
    出力されないため、優先順位の仮定が実機の挙動と食い違っていてもテキストの
    往復には影響しない。**ただし`pad_expr`と異なり文字単位の完全一致は
    保証しない**——`result="ok"`が`result = "ok"`のように、演算子の前後に
    常に半角スペースを1つ挿入する(元のテキストにスペースが無くても挿入
    する)ため、空白の有無までは往復しない。実際に`design/uipath_vb_expression_mapping.md`
    で確認済みの式全件で検証済み(空白を除けば完全一致)。
    """
    if isinstance(node, Ident):
        return node.name
    if isinstance(node, StringLiteral):
        return '"' + node.value.replace('"', '""') + '"' + ("c" if node.char else "")
    if isinstance(node, Invoke):
        return f"{render_expr(node.target)}({', '.join(render_expr(a) for a in node.args)})"
    if isinstance(node, Lambda):
        return f"Function({node.param}) {render_expr(node.body)}"
    if isinstance(node, InterpolatedString):
        return node.raw
    if isinstance(node, NumberLiteral):
        return str(node.value) + node.type_char
    if isinstance(node, BoolLiteral):
        return "True" if node.value else "False"
    if isinstance(node, NothingLiteral):
        return "Nothing"
    if isinstance(node, ArrayLiteral):
        items = ", ".join(render_expr(i) for i in node.items)
        return "{" + items + "}"
    if isinstance(node, NewObject):
        if node.type_args:
            return f"New {node.class_name}(Of {', '.join(node.type_args)})"
        args = ", ".join(render_expr(a) for a in node.args)
        return f"New {node.class_name}({args})"
    if isinstance(node, Paren):
        return f"({render_expr(node.inner)})"
    if isinstance(node, UnaryOp):
        return f"{node.op} {render_expr(node.operand)}"
    if isinstance(node, FuncCall):
        args = ", ".join(render_expr(a) for a in node.args)
        return f"{node.name}({args})"
    if isinstance(node, ChainedAccess):
        members = ".".join(node.members)
        if node.args is None:
            return f"{render_expr(node.target)}.{members}"
        args = ", ".join(render_expr(a) for a in node.args)
        return f"{render_expr(node.target)}.{members}({args})"
    if isinstance(node, BinOp):
        return f"{render_expr(node.left)} {node.op} {render_expr(node.right)}"
    raise TypeError(f"Unsupported expr node: {node!r}")


def _find_interp_string_span(text: str, start: int) -> int | None:
    """`text[start:start+2] == '$"'`を前提に、この補間文字列リテラルの
    終端(閉じる`"`の次のインデックス)を返す(知見66)。

    `{`/`}`の深さを追跡し、深さ0の間の`"`は補間文字列自身の境界/`""`
    エスケープとして、深さ1以上(`{expr}`の内部)の間の`"`はネストした
    VB文字列リテラルの開始/終了として扱う——`uipath_codegen/render.py`
    の`_split_interpolated_string`(知見65)と同じ発想だが、あちらは
    既に境界が確定した生テキストの分割用、こちらはLarkに渡す前の
    境界検出そのものが目的という違いがある。閉じる`"`が最後まで
    見つからない場合は`None`を返す(呼び出し側は置換せずLarkの構文
    エラー任せの既存フォールバックへ委ねる)。
    """
    n = len(text)
    i = start + 2
    depth = 0
    in_nested_quote = False
    while i < n:
        c = text[i]
        if depth == 0:
            if c == '"':
                if i + 1 < n and text[i + 1] == '"':
                    i += 2
                    continue
                return i + 1
            if c == "{":
                if i + 1 < n and text[i + 1] == "{":
                    i += 2
                    continue
                depth = 1
                i += 1
                continue
            if c == "}" and i + 1 < n and text[i + 1] == "}":
                i += 2
                continue
            i += 1
            continue
        if in_nested_quote:
            if c == '"':
                if i + 1 < n and text[i + 1] == '"':
                    i += 2
                    continue
                in_nested_quote = False
            i += 1
            continue
        if c == '"':
            in_nested_quote = True
            i += 1
            continue
        if c == "{":
            depth += 1
            i += 1
            continue
        if c == "}":
            depth -= 1
            i += 1
            continue
        i += 1
    return None


def _prescan_interpolated_strings(text: str) -> tuple[str, dict[str, str]]:
    """Larkに渡す前に`$"..."`区間を`_find_interp_string_span`で境界確定
    し、不透明なプレースホルダ`$"INTERP<n>"`へ一時的に置き換える(知見66)。

    既存の`INTERP_STRING`トークンの正規表現はこの関数が確定した境界を
    信頼してそのまま丸ごとマッチするだけでよくなる(プレースホルダの中身
    は`"`を含まないため、`{expr}`内のネストした文字列リテラルと混同する
    余地が無い)。境界が確定できなかった`$"`はそのまま残し、Larkの構文
    エラー→既存の安全なフォールバックに委ねる。
    """
    placeholders: dict[str, str] = {}
    out: list[str] = []
    i = 0
    n = len(text)
    counter = 0
    while i < n:
        if text[i] == "$" and i + 1 < n and text[i + 1] == '"':
            end = _find_interp_string_span(text, i)
            if end is not None:
                placeholder = f'$"INTERP{counter}"'
                placeholders[placeholder] = text[i:end]
                out.append(placeholder)
                counter += 1
                i = end
                continue
        out.append(text[i])
        i += 1
    return "".join(out), placeholders


def parse_vb_expr(text: str) -> tuple[ExprNode | None, str]:
    """`uipath_dsl.types.VbExpr.text`(`[...]`角括弧を除いた中身)をパースする。

    戻り値は`(構文木, テキスト)`。構文解析に成功した場合は`render_expr()`で
    再構成したテキストを返す(空白の挿入を除き元のテキストと意味的に
    同等——`render_expr()`のdocstring参照)。この文法が
    まだ対応していない入力に遭遇して`Lark`が構文エラーを出した場合は、
    構造化を諦めて`tree=None`を返し、テキストはそのまま素通しする——
    構文解析の失敗でテキストそのものを失うことは無い(`pad_expr`と同じ
    フォールバック方針)。

    Larkに渡す前に`_prescan_interpolated_strings()`で`$"..."`区間を
    プレースホルダへ置き換える(知見66、モジュールdocstring点4参照)。
    """
    processed_text, interp_placeholders = _prescan_interpolated_strings(text)
    try:
        parse_tree = _PARSER.parse(processed_text)
        node = _ExprTransformer(interp_placeholders).transform(parse_tree)
    except LarkError:
        return None, text
    return node, render_expr(node)
