"""SymPy calculations and answer checks."""

import ast
import re
from typing import Literal

import sympy as sp
from sympy.polys.polyerrors import PolynomialError

MAX_DEGREE = 12
MAX_CONSTANT_EXPONENT = 256


def _parse_polynomial(source: str, variable: sp.Symbol) -> sp.Poly:
    """Read a small arithmetic expression without evaluating Python code."""
    if len(source) > 200:
        raise ValueError("Expression is too long")
    source = source.replace("^", "**").strip()
    tree = ast.parse(source, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 60:
        raise ValueError("Expression has too many terms")

    def polynomial(value):
        return sp.Poly(value, variable, domain=sp.QQ)

    def read(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            literal = ast.get_source_segment(source, node)
            if not re.fullmatch(r"(?:[0-9]{1,16}(?:\.[0-9]{0,16})?|\.[0-9]{1,16})", literal):
                raise ValueError("Unsupported number")
            return polynomial(sp.Rational(literal))
        if isinstance(node, ast.Name) and node.id == variable.name:
            return polynomial(variable)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            operand = read(node.operand)
            return -operand if isinstance(node.op, ast.USub) else operand
        if not isinstance(node, ast.BinOp):
            raise ValueError("Unsupported expression")

        left, right = read(node.left), read(node.right)
        if isinstance(node.op, ast.Add):
            result = left + right
        elif isinstance(node.op, ast.Sub):
            result = left - right
        elif isinstance(node.op, ast.Mult) and left.degree() + right.degree() <= MAX_DEGREE:
            result = left * right
        elif isinstance(node.op, ast.Div) and right.degree() == 0:
            result = left.mul_ground(1 / right.LC())
        elif isinstance(node.op, ast.Pow) and right.degree() <= 0:
            exponent = right.LC()
            max_exp = MAX_CONSTANT_EXPONENT if left.degree() <= 0 else MAX_DEGREE
            if not exponent.is_Integer or abs(exponent) > max_exp:
                raise ValueError("Unsupported exponent")
            power = int(exponent)
            if left.is_zero and power <= 0:
                raise ValueError("Undefined power")
            if left.degree() <= 0:
                result = polynomial(left.LC() ** power)
            elif power >= 0 and left.degree() * power <= MAX_DEGREE:
                result = left ** power
            else:
                raise ValueError("Unsupported polynomial power")
        else:
            raise ValueError("Unsupported operation")
        if any(max(abs(int(c.p)).bit_length(), int(c.q).bit_length()) > 256 for c in result.all_coeffs()):
            raise ValueError("Coefficients are too large")
        return result

    return read(tree.body)


Operation = Literal[
    "evaluate",
    "simplify",
    "expand",
    "factor",
    "solve_real",
    "solve_complex",
    "differentiate",
    "integrate",
]


def calculate(operation: Operation, expression: str, variable: str) -> dict:
    """Use SymPy to compute an exact answer for an arithmetic or polynomial problem.

    Args:
        operation: One of evaluate, simplify, expand, factor, solve_real, solve_complex,
            differentiate, or integrate (indefinite integral). Use solve_real unless
            complex or imaginary solutions are explicitly requested.
        expression: Raw arithmetic or one-variable polynomial using exact numbers, +, -,
            explicit *, division by a constant, and integer powers (do not wrap in
            solve() or diff()). For solve_real or solve_complex, give both sides separated by =.
        variable: The single-letter variable used in the expression, or x for arithmetic.
    """
    unsupported = {"status": "unsupported", "detail": "No result was verified by SymPy."}
    if not re.fullmatch(r"[a-zA-Z]", variable) or len(expression) > 200:
        return unsupported

    symbol = sp.Symbol(variable)
    try:
        if operation in ("solve_real", "solve_complex"):
            left, right = expression.split("=")
            equation = _parse_polynomial(left, symbol) - _parse_polynomial(right, symbol)
            if equation.degree() > 4:
                return unsupported
            domain = sp.S.Reals if operation == "solve_real" else sp.S.Complexes
            result = sp.solveset(equation.as_expr(), symbol, domain=domain)
            if isinstance(result, sp.ConditionSet):
                return unsupported
        else:
            polynomial = _parse_polynomial(expression, symbol)
            if operation in ("evaluate", "simplify", "expand"):
                result = polynomial.as_expr()
            elif operation == "factor" and polynomial.degree() <= 6:
                result = sp.factor(polynomial.as_expr())
            elif operation == "differentiate":
                result = polynomial.diff().as_expr()
            elif operation == "integrate":
                return {"status": "verified", "latex": sp.latex(polynomial.integrate().as_expr()) + " + C"}
            else:
                return unsupported
        return {"status": "verified", "latex": sp.latex(result)}
    except (ValueError, SyntaxError, ArithmeticError, PolynomialError, NotImplementedError):
        return unsupported
