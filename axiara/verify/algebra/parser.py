"""Restricted safe AST parser for real univariate algebra expressions and predicates.

NO eval(), NO exec(), NO sympy.sympify() on raw strings.
Supports:
- Numbers (integers, decimals, scientific notation)
- Identifiers (variables and parameters, strict regex, no dunders)
- Arithmetic: +, -, *, /, ^ or ** (integer exponent bounded to [-12, 12])
- Unary +, -
- Comparisons: =, ==, !=, <, <=, >, >=
- Boolean connectives: AND, OR, NOT (and &&, ||, !)
- Implicit-safe parentheses and strict depth/node-count limits (DoS protection)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Literal

from axiara.core.errors import ValidationError

MAX_EXPR_LENGTH = 512
MAX_TOKENS = 256
MAX_AST_DEPTH = 32
MAX_AST_NODES = 256
MAX_EXPONENT = 12
MAX_CUMULATIVE_DEGREE = 24
MAX_LITERAL_EXPONENT = 18
MAX_LITERAL_DIGITS = 24


# --- Typed AST Nodes ---


@dataclass(frozen=True)
class Expr:
    pass


@dataclass(frozen=True)
class NumberExpr(Expr):
    value: Fraction


@dataclass(frozen=True)
class VarExpr(Expr):
    name: str


@dataclass(frozen=True)
class UnaryExpr(Expr):
    op: Literal["+", "-"]
    operand: Expr


@dataclass(frozen=True)
class BinaryExpr(Expr):
    op: Literal["+", "-", "*", "/", "^"]
    left: Expr
    right: Expr


@dataclass(frozen=True)
class Formula:
    pass


@dataclass(frozen=True)
class BoolConstFormula(Formula):
    value: bool


@dataclass(frozen=True)
class CompareFormula(Formula):
    op: Literal["=", "!=", "<", "<=", ">", ">="]
    left: Expr
    right: Expr


@dataclass(frozen=True)
class NotFormula(Formula):
    operand: Formula


@dataclass(frozen=True)
class BoolBinaryFormula(Formula):
    op: Literal["AND", "OR"]
    left: Formula
    right: Formula


# --- Tokenizer ---

_TOKEN_SPEC = (
    ("NUMBER", r"(?:\d+\.\d+|\d+)(?:[eE][+-]?\d+)?"),
    ("OP_MULTI", r"==|!=|<=|>=|&&|\|\||\*\*"),
    ("OP_SINGLE", r"[+\-*/^()=<>!]"),
    ("IDENT", r"[A-Za-z_][A-Za-z0-9_]*"),
    ("WS", r"\s+"),
)
_TOKEN_RE = re.compile("|".join(f"(?P<{name}>{pat})" for name, pat in _TOKEN_SPEC))

_RESERVED_KEYWORDS = frozenset({"AND", "OR", "NOT", "TRUE", "FALSE"})
_FORBIDDEN_NAMES = frozenset(
    {
        "eval",
        "exec",
        "import",
        "open",
        "lambda",
        "globals",
        "locals",
        "getattr",
        "setattr",
        "delattr",
        "builtins",
        "os",
        "sys",
        "subprocess",
        "class",
        "def",
    }
)


@dataclass(frozen=True)
class Token:
    kind: str
    value: str
    pos: int


def tokenize(text: str) -> list[Token]:
    if not isinstance(text, str):
        raise ValidationError("ALGEBRA_INVALID_TYPE", "Expression must be a string")
    if not text.strip():
        raise ValidationError("ALGEBRA_EMPTY_EXPR", "Expression cannot be empty")
    if len(text) > MAX_EXPR_LENGTH:
        raise ValidationError("ALGEBRA_EXPR_TOO_LONG", f"Expression exceeds {MAX_EXPR_LENGTH} characters")

    tokens: list[Token] = []
    pos = 0
    for match in _TOKEN_RE.finditer(text):
        if match.start() != pos:
            bad = text[pos : match.start()]
            raise ValidationError("ALGEBRA_INVALID_CHAR", f"Disallowed syntax near '{bad[:16]}'")
        kind = match.lastgroup
        val = match.group()
        pos = match.end()
        if kind == "WS":
            continue
        if kind == "IDENT":
            if val.startswith("_") or "__" in val or val.lower() in _FORBIDDEN_NAMES:
                raise ValidationError("ALGEBRA_FORBIDDEN_IDENT", f"Disallowed identifier '{val}'")
            upper = val.upper()
            if upper in _RESERVED_KEYWORDS:
                tokens.append(Token(kind="KW", value=upper, pos=match.start()))
            else:
                if len(val) > 16:
                    raise ValidationError("ALGEBRA_IDENT_TOO_LONG", f"Identifier '{val}' exceeds 16 chars")
                tokens.append(Token(kind="IDENT", value=val, pos=match.start()))
        elif kind == "OP_MULTI":
            mapped = {
                "==": "=",
                "!=": "!=",
                "<=": "<=",
                ">=": ">=",
                "&&": "AND",
                "||": "OR",
                "**": "^",
            }[val]
            t_kind = "KW" if mapped in ("AND", "OR") else "OP"
            tokens.append(Token(kind=t_kind, value=mapped, pos=match.start()))
        elif kind == "OP_SINGLE":
            if val == "!":
                tokens.append(Token(kind="KW", value="NOT", pos=match.start()))
            else:
                tokens.append(Token(kind="OP", value=val, pos=match.start()))
        elif kind == "NUMBER":
            tokens.append(Token(kind="NUMBER", value=val, pos=match.start()))
        if len(tokens) > MAX_TOKENS:
            raise ValidationError("ALGEBRA_TOO_MANY_TOKENS", f"Expression exceeds {MAX_TOKENS} tokens")

    if pos != len(text):
        raise ValidationError("ALGEBRA_INVALID_CHAR", f"Disallowed trailing syntax near '{text[pos:pos+16]}'")
    return tokens


# --- Recursive-Descent Parser ---


class _Parser:
    def __init__(self, tokens: list[Token], allowed_symbols: frozenset[str] | None = None) -> None:
        self.tokens = tokens
        self.pos = 0
        self.nodes = 0
        self.allowed_symbols = allowed_symbols

    def _bump_node(self) -> None:
        self.nodes += 1
        if self.nodes > MAX_AST_NODES:
            raise ValidationError("ALGEBRA_AST_TOO_LARGE", f"AST exceeds {MAX_AST_NODES} nodes")

    def _check_depth(self, depth: int) -> None:
        if depth > MAX_AST_DEPTH:
            raise ValidationError("ALGEBRA_AST_TOO_DEEP", f"AST nesting exceeds {MAX_AST_DEPTH}")

    def _peek(self) -> Token | None:
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def _consume(self) -> Token:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def ensure_eof(self) -> None:
        if self.pos != len(self.tokens):
            tok = self.tokens[self.pos]
            raise ValidationError("ALGEBRA_UNEXPECTED_TOKEN", f"Unexpected token '{tok.value}' at position {tok.pos}")

    # Formulas
    def parse_formula(self, depth: int = 0) -> Formula:
        self._check_depth(depth)
        return self._parse_or(depth)

    def _parse_or(self, depth: int) -> Formula:
        self._check_depth(depth)
        node = self._parse_and(depth + 1)
        while (tok := self._peek()) and tok.kind == "KW" and tok.value == "OR":
            self._consume()
            right = self._parse_and(depth + 1)
            self._bump_node()
            node = BoolBinaryFormula("OR", node, right)
        return node

    def _parse_and(self, depth: int) -> Formula:
        self._check_depth(depth)
        node = self._parse_not(depth + 1)
        while (tok := self._peek()) and tok.kind == "KW" and tok.value == "AND":
            self._consume()
            right = self._parse_not(depth + 1)
            self._bump_node()
            node = BoolBinaryFormula("AND", node, right)
        return node

    def _parse_not(self, depth: int) -> Formula:
        self._check_depth(depth)
        tok = self._peek()
        if tok and tok.kind == "KW" and tok.value == "NOT":
            self._consume()
            self._bump_node()
            return NotFormula(self._parse_not(depth + 1))
        return self._parse_atom_formula(depth + 1)

    def _parse_atom_formula(self, depth: int) -> Formula:
        self._check_depth(depth)
        tok = self._peek()
        if tok is None:
            raise ValidationError("ALGEBRA_UNEXPECTED_EOF", "Unexpected end of formula")
        if tok.kind == "KW" and tok.value in ("TRUE", "FALSE"):
            self._consume()
            self._bump_node()
            return BoolConstFormula(tok.value == "TRUE")

        # Try parenthesized formula only if it contains a comparison/bool at top level
        if tok.kind == "OP" and tok.value == "(":
            saved_pos = self.pos
            saved_nodes = self.nodes
            try:
                self._consume()
                inner = self.parse_formula(depth + 1)
                closing = self._peek()
                if closing and closing.kind == "OP" and closing.value == ")":
                    self._consume()
                    nxt = self._peek()
                    if nxt is None or (nxt.kind == "KW" and nxt.value in ("AND", "OR")) or (nxt.kind == "OP" and nxt.value == ")"):
                        return inner
            except ValidationError:
                pass
            self.pos = saved_pos
            self.nodes = saved_nodes

        left = self.parse_expr(depth + 1)
        op_tok = self._peek()
        if op_tok is None or op_tok.kind != "OP" or op_tok.value not in ("=", "!=", "<", "<=", ">", ">="):
            raise ValidationError("ALGEBRA_EXPECTED_COMPARISON", "Expected comparison operator (=, !=, <, <=, >, >=)")
        self._consume()
        right = self.parse_expr(depth + 1)
        self._bump_node()
        return CompareFormula(op_tok.value, left, right)  # type: ignore[arg-type]

    # Arithmetic Expressions
    def parse_expr(self, depth: int = 0) -> Expr:
        self._check_depth(depth)
        node = self._parse_term(depth + 1)
        while (tok := self._peek()) and tok.kind == "OP" and tok.value in ("+", "-"):
            self._consume()
            right = self._parse_term(depth + 1)
            self._bump_node()
            node = BinaryExpr(tok.value, node, right)  # type: ignore[arg-type]
        return node

    def _parse_term(self, depth: int) -> Expr:
        self._check_depth(depth)
        node = self._parse_unary(depth + 1)
        while (tok := self._peek()) and tok.kind == "OP" and tok.value in ("*", "/"):
            self._consume()
            right = self._parse_unary(depth + 1)
            self._bump_node()
            node = BinaryExpr(tok.value, node, right)  # type: ignore[arg-type]
        return node

    def _parse_unary(self, depth: int) -> Expr:
        self._check_depth(depth)
        tok = self._peek()
        if tok and tok.kind == "OP" and tok.value in ("+", "-"):
            self._consume()
            self._bump_node()
            return UnaryExpr(tok.value, self._parse_unary(depth + 1))  # type: ignore[arg-type]
        return self._parse_power(depth + 1)

    def _parse_power(self, depth: int) -> Expr:
        self._check_depth(depth)
        base = self._parse_primary(depth + 1)
        tok = self._peek()
        if tok and tok.kind == "OP" and tok.value == "^":
            self._consume()
            exp_node = self._parse_unary(depth + 1)
            # Restrict exponent to bounded integer literal for decidable rational/polynomial fragment
            if isinstance(exp_node, NumberExpr) and exp_node.value.denominator == 1:
                exp_int = int(exp_node.value)
            elif (
                isinstance(exp_node, UnaryExpr)
                and isinstance(exp_node.operand, NumberExpr)
                and exp_node.operand.value.denominator == 1
            ):
                exp_int = -int(exp_node.operand.value) if exp_node.op == "-" else int(exp_node.operand.value)
            else:
                raise ValidationError(
                    "ALGEBRA_UNSUPPORTED_EXPONENT",
                    "Only bounded integer exponents are supported in this algebra fragment",
                )
            if abs(exp_int) > MAX_EXPONENT:
                raise ValidationError(
                    "ALGEBRA_EXPONENT_TOO_LARGE",
                    f"Exponent magnitude exceeds {MAX_EXPONENT}",
                )
            self._bump_node()
            return BinaryExpr("^", base, NumberExpr(Fraction(exp_int)))
        return base

    def _parse_primary(self, depth: int) -> Expr:
        self._check_depth(depth)
        tok = self._peek()
        if tok is None:
            raise ValidationError("ALGEBRA_UNEXPECTED_EOF", "Unexpected end of expression")
        if tok.kind == "NUMBER":
            self._consume()
            self._bump_node()
            raw = tok.value
            # Validate scientific exponent & digit count BEFORE Decimal/Fraction allocation (DoS guard!)
            exp_match = re.search(r"[eE]([+-]?\d+)$", raw)
            if exp_match and abs(int(exp_match.group(1))) > MAX_LITERAL_EXPONENT:
                raise ValidationError("ALGEBRA_NUMBER_TOO_LARGE", "Numeric exponent exceeds safe bounds")
            digits_only = re.sub(r"[^0-9]", "", raw.split("e")[0].split("E")[0])
            if len(digits_only) > MAX_LITERAL_DIGITS:
                raise ValidationError("ALGEBRA_NUMBER_TOO_LARGE", "Numeric literal exceeds digit limit")
            try:
                frac = Fraction(Decimal(raw))
            except Exception as exc:
                raise ValidationError("ALGEBRA_INVALID_NUMBER", f"Invalid numeric literal '{raw}'") from exc
            if abs(frac.numerator) > 10**18 or abs(frac.denominator) > 10**18:
                raise ValidationError("ALGEBRA_NUMBER_TOO_LARGE", "Numeric literal exceeds safe bounds")
            return NumberExpr(frac)
        if tok.kind == "IDENT":
            self._consume()
            # Reject function-call syntax in the polynomial/rational fragment (no arbitrary functions)
            nxt = self._peek()
            if nxt and nxt.kind == "OP" and nxt.value == "(":
                raise ValidationError(
                    "ALGEBRA_UNSUPPORTED_FUNCTION",
                    f"Function call '{tok.value}(...)' is outside the supported rational/polynomial grammar",
                )
            if self.allowed_symbols is not None and tok.value not in self.allowed_symbols:
                raise ValidationError(
                    "ALGEBRA_UNDECLARED_SYMBOL",
                    f"Symbol '{tok.value}' is not declared in the contract",
                )
            self._bump_node()
            return VarExpr(tok.value)
        if tok.kind == "OP" and tok.value == "(":
            self._consume()
            inner = self.parse_expr(depth + 1)
            closing = self._peek()
            if closing is None or closing.kind != "OP" or closing.value != ")":
                raise ValidationError("ALGEBRA_UNMATCHED_PAREN", "Expected closing parenthesis ')'")
            self._consume()
            return inner
        raise ValidationError("ALGEBRA_UNEXPECTED_TOKEN", f"Unexpected token '{tok.value}' at position {tok.pos}")


def _estimate_degree(expr: Expr) -> int:
    if isinstance(expr, NumberExpr):
        return 0
    if isinstance(expr, VarExpr):
        return 1
    if isinstance(expr, UnaryExpr):
        return _estimate_degree(expr.operand)
    if isinstance(expr, BinaryExpr):
        if expr.op in ("+", "-"):
            return max(_estimate_degree(expr.left), _estimate_degree(expr.right))
        if expr.op in ("*", "/"):
            return _estimate_degree(expr.left) + _estimate_degree(expr.right)
        if expr.op == "^" and isinstance(expr.right, NumberExpr) and expr.right.value.denominator == 1:
            return _estimate_degree(expr.left) * max(1, abs(int(expr.right.value)))
    return 1


def _check_formula_degree(formula: Formula) -> None:
    if isinstance(formula, CompareFormula):
        if max(_estimate_degree(formula.left), _estimate_degree(formula.right)) > MAX_CUMULATIVE_DEGREE:
            raise ValidationError("ALGEBRA_DEGREE_TOO_LARGE", f"Cumulative degree exceeds {MAX_CUMULATIVE_DEGREE}")
    elif isinstance(formula, NotFormula):
        _check_formula_degree(formula.operand)
    elif isinstance(formula, BoolBinaryFormula):
        _check_formula_degree(formula.left)
        _check_formula_degree(formula.right)


def parse_expression(text: str, *, allowed_symbols: frozenset[str] | None = None) -> Expr:
    tokens = tokenize(text)
    parser = _Parser(tokens, allowed_symbols=allowed_symbols)
    expr = parser.parse_expr()
    parser.ensure_eof()
    if _estimate_degree(expr) > MAX_CUMULATIVE_DEGREE:
        raise ValidationError("ALGEBRA_DEGREE_TOO_LARGE", f"Cumulative degree exceeds {MAX_CUMULATIVE_DEGREE}")
    return expr


def parse_formula(text: str, *, allowed_symbols: frozenset[str] | None = None) -> Formula:
    tokens = tokenize(text)
    parser = _Parser(tokens, allowed_symbols=allowed_symbols)
    formula = parser.parse_formula()
    parser.ensure_eof()
    _check_formula_degree(formula)
    return formula


def collect_symbols_expr(expr: Expr) -> set[str]:
    if isinstance(expr, NumberExpr):
        return set()
    if isinstance(expr, VarExpr):
        return {expr.name}
    if isinstance(expr, UnaryExpr):
        return collect_symbols_expr(expr.operand)
    if isinstance(expr, BinaryExpr):
        return collect_symbols_expr(expr.left) | collect_symbols_expr(expr.right)
    return set()


def collect_symbols_formula(formula: Formula) -> set[str]:
    if isinstance(formula, BoolConstFormula):
        return set()
    if isinstance(formula, CompareFormula):
        return collect_symbols_expr(formula.left) | collect_symbols_expr(formula.right)
    if isinstance(formula, NotFormula):
        return collect_symbols_formula(formula.operand)
    if isinstance(formula, BoolBinaryFormula):
        return collect_symbols_formula(formula.left) | collect_symbols_formula(formula.right)
    return set()


def collect_denominators_expr(expr: Expr) -> list[Expr]:
    """Collect every subexpression that must be nonzero for the expression to be defined."""
    denoms: list[Expr] = []
    if isinstance(expr, UnaryExpr):
        denoms.extend(collect_denominators_expr(expr.operand))
    elif isinstance(expr, BinaryExpr):
        denoms.extend(collect_denominators_expr(expr.left))
        denoms.extend(collect_denominators_expr(expr.right))
        if expr.op == "/":
            denoms.append(expr.right)
        elif expr.op == "^" and isinstance(expr.right, NumberExpr) and expr.right.value <= 0:
            denoms.append(expr.left)
    return denoms


def collect_denominators_formula(formula: Formula) -> list[Expr]:
    denoms: list[Expr] = []
    if isinstance(formula, CompareFormula):
        denoms.extend(collect_denominators_expr(formula.left))
        denoms.extend(collect_denominators_expr(formula.right))
    elif isinstance(formula, NotFormula):
        denoms.extend(collect_denominators_formula(formula.operand))
    elif isinstance(formula, BoolBinaryFormula):
        denoms.extend(collect_denominators_formula(formula.left))
        denoms.extend(collect_denominators_formula(formula.right))
    return denoms


def format_expr(expr: Expr) -> str:
    if isinstance(expr, NumberExpr):
        return str(expr.value.numerator) if expr.value.denominator == 1 else f"({expr.value.numerator}/{expr.value.denominator})"
    if isinstance(expr, VarExpr):
        return expr.name
    if isinstance(expr, UnaryExpr):
        return f"({expr.op}{format_expr(expr.operand)})"
    if isinstance(expr, BinaryExpr):
        return f"({format_expr(expr.left)} {expr.op} {format_expr(expr.right)})"
    raise TypeError(f"Unknown expr node: {type(expr)}")
