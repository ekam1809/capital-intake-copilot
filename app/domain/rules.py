"""Declarative readiness rules (YAML) for intake checks.

Each rule has an ``id``, a ``check`` type, optional ``when`` condition (see
:mod:`app.domain.conditions`), a ``severity`` (``blocking`` or ``warning``) and a
``message``. Blocking failures route the request back to the requester as exceptions.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.domain.conditions import evaluate, resolve
from app.domain.models import ProjectRequest, ReadinessException


@dataclass(frozen=True)
class Rule:
    id: str
    check: str
    message: str
    severity: str = "blocking"
    when: Mapping[str, Any] | None = None
    params: Mapping[str, Any] = field(default_factory=dict)
    category: str = "general"


@dataclass
class ReadinessResult:
    passed: bool
    exceptions: list[ReadinessException]
    evaluated: list[str]

    @property
    def blocking(self) -> list[ReadinessException]:
        return [e for e in self.exceptions if e.severity == "blocking"]


def build_context(request: ProjectRequest) -> dict[str, Any]:
    """Flatten a request into the dict that rules and scoring conditions read from."""
    ctx = request.model_dump(mode="json")
    ctx["document_types"] = sorted(request.document_types())
    ctx["description_words"] = len(request.description.split())
    ctx["approval_amount"] = request.approval_amount
    return ctx


CheckFn = Callable[[Rule, dict[str, Any]], tuple[bool, str | None]]


def _field_present(rule: Rule, ctx: dict[str, Any]) -> tuple[bool, str | None]:
    path = rule.params["path"]
    value = resolve(ctx, path)
    return value not in (None, "", [], {}), path


def _min_length(rule: Rule, ctx: dict[str, Any]) -> tuple[bool, str | None]:
    path = rule.params["path"]
    value = resolve(ctx, path) or ""
    return len(str(value).split()) >= int(rule.params["min_words"]), path


def _document_present(rule: Rule, ctx: dict[str, Any]) -> tuple[bool, str | None]:
    return rule.params["doc_type"] in ctx["document_types"], "documents"


def _estimate_class_max(rule: Rule, ctx: dict[str, Any]) -> tuple[bool, str | None]:
    cls = resolve(ctx, "estimate.estimate_class")
    return cls is not None and int(cls) <= int(rule.params["max_class"]), "estimate.estimate_class"


def _number_range(rule: Rule, ctx: dict[str, Any]) -> tuple[bool, str | None]:
    path = rule.params["path"]
    value = resolve(ctx, path)
    if value is None:
        return False, path
    lo = rule.params.get("min", float("-inf"))
    hi = rule.params.get("max", float("inf"))
    return lo <= float(value) <= hi, path


def _scope_keywords(rule: Rule, ctx: dict[str, Any]) -> tuple[bool, str | None]:
    """Scope completeness: description must address at least ``min_groups`` scope elements."""
    path = rule.params.get("path", "description")
    text = str(resolve(ctx, path) or "").lower()
    groups: Mapping[str, list[str]] = rule.params["groups"]
    hit = [
        name for name, terms in groups.items() if any(re.search(rf"\b{re.escape(t)}", text) for t in terms)
    ]
    return len(hit) >= int(rule.params["min_groups"]), path


def _assert(rule: Rule, ctx: dict[str, Any]) -> tuple[bool, str | None]:
    return evaluate(rule.params["condition"], ctx), rule.params["condition"].get("path")


CHECKS: dict[str, CheckFn] = {
    "field_present": _field_present,
    "min_words": _min_length,
    "document_present": _document_present,
    "estimate_class_max": _estimate_class_max,
    "number_range": _number_range,
    "scope_keywords": _scope_keywords,
    "assert": _assert,
}


class RuleSet:
    """A loaded, validated set of readiness rules."""

    def __init__(self, rules: list[Rule], version: str = "1") -> None:
        unknown = [r.check for r in rules if r.check not in CHECKS]
        if unknown:
            raise ValueError(f"Unknown check types: {unknown}")
        ids = [r.id for r in rules]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate rule ids")
        self.rules = rules
        self.version = version

    @classmethod
    def from_yaml(cls, path: Path) -> RuleSet:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        rules = []
        for item in raw["rules"]:
            item = dict(item)
            rules.append(
                Rule(
                    id=item.pop("id"),
                    check=item.pop("check"),
                    message=item.pop("message"),
                    severity=item.pop("severity", "blocking"),
                    when=item.pop("when", None),
                    category=item.pop("category", "general"),
                    params=item,
                )
            )
        return cls(rules, version=str(raw.get("version", "1")))

    def evaluate(self, request: ProjectRequest) -> ReadinessResult:
        ctx = build_context(request)
        exceptions: list[ReadinessException] = []
        evaluated: list[str] = []
        for rule in self.rules:
            if not evaluate(rule.when, ctx):
                continue
            evaluated.append(rule.id)
            ok, fld = CHECKS[rule.check](rule, ctx)
            if not ok:
                exceptions.append(
                    ReadinessException(
                        rule_id=rule.id, severity=rule.severity, message=rule.message, field=fld
                    )
                )
        passed = not any(e.severity == "blocking" for e in exceptions)
        return ReadinessResult(passed=passed, exceptions=exceptions, evaluated=evaluated)
