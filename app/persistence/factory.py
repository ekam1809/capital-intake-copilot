"""Choose a store implementation from a database URL."""

from __future__ import annotations

import importlib.util

from app.persistence.base import MemoryStore, Store
from app.persistence.sqlite_store import SqliteStore


def create_store(database_url: str) -> Store:
    """``memory://`` → in-memory; ``sqlite:///path`` → SQLite; anything else → SQLAlchemy.

    SQLite URLs use SQLAlchemy when it is installed and the stdlib store otherwise, so the
    offline demo needs no optional dependencies.
    """
    if database_url.startswith("memory://"):
        return MemoryStore()
    has_sqlalchemy = importlib.util.find_spec("sqlalchemy") is not None
    if database_url.startswith("sqlite:///") and not has_sqlalchemy:
        return SqliteStore(database_url.removeprefix("sqlite:///") or ":memory:")
    if not has_sqlalchemy:
        raise RuntimeError(f"SQLAlchemy is required for {database_url.split(':', 1)[0]} databases")
    from app.persistence.sqlalchemy_store import SqlAlchemyStore

    return SqlAlchemyStore(database_url)
