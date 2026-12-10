import ast
from functools import lru_cache
import operator as op
from typing import Any, Callable, Dict, Optional

_MAX_EXPRESSION_LENGTH = 1000
_MAX_AST_NODES = 200
_MAX_AST_DEPTH = 32
_MAX_COLLECTION_LENGTH = 100
_MAX_STRING_LENGTH = 10_000
_MAX_ROUND_NDIGITS = 100


class UnsafeExpressionError(ValueError):
    """Raised when an expression uses disallowed syntax, unsafe operations, or exceeds safety limits."""


def _safe_round(number: Any, ndigits: Any = None) -> Any:
    if not isinstance(number, (int, float)):
        raise UnsafeExpressionError('round() expects a numeric first argument')
    if ndigits is None:
        return round(number)
    if not isinstance(ndigits, int) or isinstance(ndigits, bool):
        raise UnsafeExpressionError('round() ndigits must be an integer')
    if abs(ndigits) > _MAX_ROUND_NDIGITS:
        raise UnsafeExpressionError(f'round() ndigits exceeds limit ({_MAX_ROUND_NDIGITS})')
    return round(number, ndigits)


def _safe_add(left: Any, right: Any) -> Any:
    result = op.add(left, right)
    if isinstance(result, str) and len(result) > _MAX_STRING_LENGTH:
        raise UnsafeExpressionError(f'String length exceeds limit ({_MAX_STRING_LENGTH})')
    if isinstance(result, (list, tuple)) and len(result) > _MAX_COLLECTION_LENGTH:
        raise UnsafeExpressionError(f'Collection length exceeds limit ({_MAX_COLLECTION_LENGTH})')
    return result


def _safe_mult(left: Any, right: Any) -> Any:
    if not (isinstance(left, (int, float)) and isinstance(right, (int, float))):
        raise UnsafeExpressionError('Multiplication is only allowed on numeric values')
    return op.mul(left, right)


def _safe_mod(left: Any, right: Any) -> Any:
    if not (isinstance(left, (int, float)) and isinstance(right, (int, float))):
        raise UnsafeExpressionError('Modulo is only allowed on numeric values')
    return op.mod(left, right)


_BINARY_OPS: Dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: _safe_add,
    ast.Sub: op.sub,
    ast.Mult: _safe_mult,
    ast.Div: op.truediv,
    ast.FloorDiv: op.floordiv,
    ast.Mod: _safe_mod,
}

_UNARY_OPS: Dict[type, Callable[[Any], Any]] = {
    ast.UAdd: op.pos,
    ast.USub: op.neg,
    ast.Not: op.not_,
}

_COMPARE_OPS: Dict[type, Callable[[Any, Any], bool]] = {
    ast.Eq: op.eq,
    ast.NotEq: op.ne,
    ast.Lt: op.lt,
    ast.LtE: op.le,
    ast.Gt: op.gt,
    ast.GtE: op.ge,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
    ast.Is: op.is_,
    ast.IsNot: op.is_not,
}

_DEFAULT_FUNCTIONS: Dict[str, Callable[..., Any]] = {
    'min': min,
    'max': max,
    'abs': abs,
    'round': _safe_round,
}


def _check_identifier(name: str, kind: str = 'identifier') -> None:
    if name.startswith('_') or '__' in name:
        raise UnsafeExpressionError(f'Access to private {kind} {name!r} is not allowed')


@lru_cache(maxsize=256)
def _parse_expression(expr: str) -> ast.AST:
    if not isinstance(expr, str):
        raise UnsafeExpressionError('Expression must be a string')
    if len(expr) > _MAX_EXPRESSION_LENGTH:
        raise UnsafeExpressionError(f'Expression length exceeds limit ({_MAX_EXPRESSION_LENGTH})')
    try:
        tree = ast.parse(expr, mode='eval')
    except SyntaxError as exc:
        raise UnsafeExpressionError(f'Invalid expression {expr!r}: {exc}') from exc
    if sum(1 for _ in ast.walk(tree)) > _MAX_AST_NODES:
        raise UnsafeExpressionError(f'Expression exceeds max AST nodes ({_MAX_AST_NODES})')
    return tree.body


class _Evaluator:
    def __init__(
            self,
            name_resolver: Callable[[str], Any],
            namespaces: Dict[str, Callable[[str], Any]],
            functions: Dict[str, Callable[..., Any]],
    ):
        self._name_resolver = name_resolver
        self._namespaces = namespaces
        self._functions = functions

    def eval(self, node: ast.AST, depth: int = 0) -> Any:
        if depth > _MAX_AST_DEPTH:
            raise UnsafeExpressionError(f'Expression nesting exceeds limit ({_MAX_AST_DEPTH})')
        handler = _NODE_HANDLERS.get(type(node))
        if handler is None:
            raise UnsafeExpressionError(f'Unsupported expression syntax: {type(node).__name__}')
        return handler(self, node, depth + 1)

    def _eval_constant(self, node: ast.Constant, _depth: int) -> Any:
        value = node.value
        if value is None or isinstance(value, (int, float, bool)):
            return value
        if isinstance(value, str):
            if len(value) > _MAX_STRING_LENGTH:
                raise UnsafeExpressionError(f'String literal exceeds limit ({_MAX_STRING_LENGTH})')
            return value
        raise UnsafeExpressionError(f'Unsupported constant type: {type(value).__name__}')

    def _eval_binop(self, node: ast.BinOp, depth: int) -> Any:
        op_fn = _BINARY_OPS.get(type(node.op))
        if op_fn is None:
            raise UnsafeExpressionError(f'Unsupported binary operator: {type(node.op).__name__}')
        return op_fn(self.eval(node.left, depth), self.eval(node.right, depth))

    def _eval_unaryop(self, node: ast.UnaryOp, depth: int) -> Any:
        op_fn = _UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise UnsafeExpressionError(f'Unsupported unary operator: {type(node.op).__name__}')
        return op_fn(self.eval(node.operand, depth))

    def _eval_boolop(self, node: ast.BoolOp, depth: int) -> Any:
        if isinstance(node.op, ast.And):
            result: Any = True
            for value in node.values:
                result = self.eval(value, depth)
                if not result:
                    return result
            return result
        if isinstance(node.op, ast.Or):
            result = False
            for value in node.values:
                result = self.eval(value, depth)
                if result:
                    return result
            return result
        raise UnsafeExpressionError(f'Unsupported boolean operator: {type(node.op).__name__}')

    def _eval_compare(self, node: ast.Compare, depth: int) -> bool:
        left = self.eval(node.left, depth)
        for comparator_op, comparator in zip(node.ops, node.comparators):
            op_fn = _COMPARE_OPS.get(type(comparator_op))
            if op_fn is None:
                raise UnsafeExpressionError(f'Unsupported comparison operator: {type(comparator_op).__name__}')
            right = self.eval(comparator, depth)
            if not op_fn(left, right):
                return False
            left = right
        return True

    def _eval_ifexp(self, node: ast.IfExp, depth: int) -> Any:
        if self.eval(node.test, depth):
            return self.eval(node.body, depth)
        return self.eval(node.orelse, depth)

    def _eval_tuple(self, node: ast.Tuple, depth: int) -> tuple:
        if len(node.elts) > _MAX_COLLECTION_LENGTH:
            raise UnsafeExpressionError(f'Tuple length exceeds limit ({_MAX_COLLECTION_LENGTH})')
        return tuple(self.eval(elt, depth) for elt in node.elts)

    def _eval_list(self, node: ast.List, depth: int) -> list:
        if len(node.elts) > _MAX_COLLECTION_LENGTH:
            raise UnsafeExpressionError(f'List length exceeds limit ({_MAX_COLLECTION_LENGTH})')
        return [self.eval(elt, depth) for elt in node.elts]

    def _eval_name(self, node: ast.Name, _depth: int) -> Any:
        _check_identifier(node.id, 'name')
        return self._name_resolver(node.id)

    def _eval_attribute(self, node: ast.Attribute, _depth: int) -> Any:
        _check_identifier(node.attr, 'attribute')
        if not isinstance(node.value, ast.Name):
            raise UnsafeExpressionError('Chained attribute access is not allowed')
        resolver = self._namespaces.get(node.value.id)
        if resolver is None:
            raise UnsafeExpressionError(f'Attribute access on {node.value.id!r} is not allowed')
        return resolver(node.attr)

    def _eval_subscript(self, node: ast.Subscript, depth: int) -> Any:
        if not isinstance(node.value, ast.Name):
            raise UnsafeExpressionError('Subscript access is only allowed on configured namespaces')
        resolver = self._namespaces.get(node.value.id)
        if resolver is None:
            raise UnsafeExpressionError(f'Subscript access on {node.value.id!r} is not allowed')
        slice_node = node.slice
        if hasattr(ast, 'Index') and isinstance(slice_node, ast.Index):
            slice_node = slice_node.value
        key = self.eval(slice_node, depth)
        if not isinstance(key, str):
            raise UnsafeExpressionError('Subscript key must be a string')
        return resolver(key)

    def _eval_call(self, node: ast.Call, depth: int) -> Any:
        if not isinstance(node.func, ast.Name):
            raise UnsafeExpressionError('Only direct calls to allowed functions are permitted')
        if node.keywords or any(isinstance(arg, ast.Starred) for arg in node.args):
            raise UnsafeExpressionError('Keyword and starred arguments are not allowed')
        fn = self._functions.get(node.func.id)
        if fn is None:
            raise UnsafeExpressionError(f'Call to {node.func.id!r} is not allowed')
        return fn(*(self.eval(arg, depth) for arg in node.args))


_NODE_HANDLERS: Dict[type, Callable[[_Evaluator, Any, int], Any]] = {
    ast.Constant: _Evaluator._eval_constant,
    ast.BinOp: _Evaluator._eval_binop,
    ast.UnaryOp: _Evaluator._eval_unaryop,
    ast.BoolOp: _Evaluator._eval_boolop,
    ast.Compare: _Evaluator._eval_compare,
    ast.IfExp: _Evaluator._eval_ifexp,
    ast.Tuple: _Evaluator._eval_tuple,
    ast.List: _Evaluator._eval_list,
    ast.Name: _Evaluator._eval_name,
    ast.Attribute: _Evaluator._eval_attribute,
    ast.Subscript: _Evaluator._eval_subscript,
    ast.Call: _Evaluator._eval_call,
}


def safe_eval(
        expr: str,
        *,
        name_resolver: Callable[[str], Any],
        namespaces: Optional[Dict[str, Callable[[str], Any]]] = None,
        functions: Optional[Dict[str, Callable[..., Any]]] = None,
) -> Any:
    """Safely evaluate a restricted Python expression without using eval()."""
    root = _parse_expression(expr)
    merged_functions = {**_DEFAULT_FUNCTIONS, **(functions or {})}
    return _Evaluator(name_resolver, namespaces or {}, merged_functions).eval(root)
