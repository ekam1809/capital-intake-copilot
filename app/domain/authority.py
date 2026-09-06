"""Delegation of authority (DOA) and user directory.

Approval limits are dollar thresholds per DOA level. A human approver can approve a
request only if their level's limit covers the request's approval amount
(base estimate + contingency). AI and system actors have no DOA level by design.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from app.domain.models import Actor, ActorType


@dataclass(frozen=True)
class DOALevel:
    level: str
    title: str
    limit_cad: float | None  # None = unlimited

    def covers(self, amount: float) -> bool:
        return self.limit_cad is None or amount <= self.limit_cad


class DelegationOfAuthority:
    """Ordered DOA levels, lowest limit first."""

    def __init__(self, levels: list[DOALevel], currency: str = "CAD") -> None:
        self.levels = sorted(levels, key=lambda lv: float("inf") if lv.limit_cad is None else lv.limit_cad)
        self.currency = currency
        self._by_level = {lv.level: lv for lv in self.levels}

    @classmethod
    def from_yaml(cls, path: Path) -> DelegationOfAuthority:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        levels = [DOALevel(str(x["level"]), str(x["title"]), x.get("limit_cad")) for x in raw["levels"]]
        return cls(levels, raw.get("currency", "CAD"))

    def get(self, level: str | None) -> DOALevel | None:
        return self._by_level.get(level) if level else None

    def required_level(self, amount: float) -> DOALevel:
        """Lowest DOA level whose limit covers the amount."""
        for lv in self.levels:
            if lv.covers(amount):
                return lv
        return self.levels[-1]

    def can_approve(self, actor: Actor, amount: float) -> tuple[bool, str]:
        if actor.type != ActorType.HUMAN:
            return False, f"{actor.type.value} actors cannot approve funding"
        level = self.get(actor.doa_level)
        if level is None:
            return False, "actor has no delegation-of-authority level"
        if not level.covers(amount):
            req = self.required_level(amount)
            return False, (
                f"amount ${amount:,.0f} exceeds {level.level} ({level.title}) limit "
                f"${level.limit_cad:,.0f}; requires {req.level} ({req.title})"
            )
        return True, f"within {level.level} ({level.title}) authority"


class UserDirectory:
    """Static user directory (stands in for Entra ID groups in the cloud deployment)."""

    def __init__(self, users: dict[str, Actor]) -> None:
        self._users = users

    @classmethod
    def from_yaml(cls, path: Path) -> UserDirectory:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        users = {
            u["id"]: Actor(
                id=u["id"],
                type=ActorType.HUMAN,
                display_name=u.get("name", u["id"]),
                roles=list(u.get("roles", [])),
                doa_level=u.get("doa_level"),
            )
            for u in raw["users"]
        }
        return cls(users)

    def get(self, user_id: str) -> Actor | None:
        return self._users.get(user_id)

    def all(self) -> list[Actor]:
        return list(self._users.values())
