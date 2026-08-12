import ast
import operator
from collections.abc import Callable

from app.constants import RiskTier
from app.skills.base import BaseSkill

ALLOWED_OPS: dict[type, Callable[..., float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Constant):
        # Reject bool (True/False) and any non-numeric constant (None, str, ...)
        # instead of silently coercing them to 0.
        if isinstance(node.value, bool) or not isinstance(node.value, int | float):
            raise ValueError("non-numeric constant")
        return float(node.value)
    if isinstance(node, ast.BinOp):
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        op = ALLOWED_OPS.get(type(node.op))
        if op is None:
            raise ValueError("Disallowed op")
        return op(left, right)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval_node(node.operand)
    raise ValueError("Disallowed expression")


class MathEvalSafeSkill(BaseSkill):
    name = "math_eval_safe"
    description = "Evaluate a safe math expression (numbers and + - * / // **)"
    examples = ["Calculate 2 + 3", "What is 10 * 5?"]
    risk_tier = RiskTier.READ_ONLY
    args_schema = {"expression": "math expression string"}
    category = "reasoning"
    output_schema = {"required_keys": ["expression", "result"]}
    cacheable = True
    cache_ttl = 60

    def execute(self, args: dict) -> dict:
        expr = (args.get("expression") or "").strip()
        if not expr:
            return {"error": "expression required"}
        try:
            tree = ast.parse(expr, mode="eval")
            result = _eval_node(tree.body)
            return {"expression": expr, "result": result}
        except (ValueError, SyntaxError, ZeroDivisionError) as e:
            return {"error": str(e)}
