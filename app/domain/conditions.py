"""Tiny declarative condition language shared by readiness rules and risk scoring.

A condition is a mapping such as::

    {path: attributes.water_crossings, op: gt, value: 0}
    {all: [{...}, {...}]}
    {any: [{...}, {...}]}
    {not: {...}}

Paths are dotted lookups into a plain ``dict`` context. Missing paths resolve to ``None``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

_MISSING = object()


def resolve(context: Mapping[str, Any], path: str) -> Any:
    """Resolve a dotted path (``estimate.amount_cad``) against nested dicts/objects."""
    current: Any = context
    for part in path.split("."):
        if current is None:
            return None
        current = current.get(part, None) if isinstance(current, Mapping) else getattr(current, part, None)
    return current


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, int | float):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _cmp(fn: Callable[[float, float], bool]) -> Callable[[Any, Any], bool]:
    def inner(actual: Any, expected: Any) -> bool:
        a, e = _num(actual), _num(expected)
        return a is not None and e is not None and fn(a, e)

    return inner


OPERATORS: dict[str, Callable[[Any, Any], bool]] = {
    "eq": lambda a, e: a == e,
    "ne": lambda a, e: a != e,
    "gt": _cmp(lambda a, e: a > e),
    "gte": _cmp(lambda a, e: a >= e),
    "lt": _cmp(lambda a, e: a < e),
    "lte": _cmp(lambda a, e: a <= e),
    "in": lambda a, e: a in (e or []),
    "not_in": lambda a, e: a not in (e or []),
    "truthy": lambda a, _e: bool(a),
    "falsy": lambda a, _e: not bool(a),
    "present": lambda a, _e: a not in (None, "", [], {}),
    "absent": lambda a, _e: a in (None, "", [], {}),
    "contains": lambda a, e: a is not None and e in a,
}


class ConditionError(ValueError):
    """Raised for malformed conditions in YAML configuration."""


def evaluate(condition: Mapping[str, Any] | None, context: Mapping[str, Any]) -> bool:
    """Evaluate a condition against ``context``. ``None``/empty means always true."""
    if not condition:
        return True
    if "all" in condition:
        return all(evaluate(c, context) for c in condition["all"])
    if "any" in condition:
        return any(evaluate(c, context) for c in condition["any"])
    if "not" in condition:
        return not evaluate(condition["not"], context)
    if "path" not in condition:
        raise ConditionError(f"Condition needs 'path' (or all/any/not): {dict(condition)}")
    op = condition.get("op", "truthy")
    if op not in OPERATORS:
        raise ConditionError(f"Unknown operator '{op}'")
    actual = resolve(context, condition["path"])
    return OPERATORS[op](actual, condition.get("value"))
