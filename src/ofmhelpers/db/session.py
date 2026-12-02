# Copyright (C) 2026 jpkrajewski

from contextlib import contextmanager
from functools import lru_cache
from threading import Lock
lazy from collections.abc import Iterator

import sqlalchemy
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session, sessionmaker
lazy from sqlalchemy.engine.interfaces import DBAPICursor

from ofmhelpers import acting
from ofmhelpers.config import settings
from ofmhelpers.db.constants import db_constants

_manager_lock = Lock()


class _EngineManager:
    def __init__(self) -> None:
        self._lock = Lock()
        self._engine: Engine | None = None
        self._url: str | None = None

    def get(self, url: str) -> Engine:
        with self._lock:
            if self._engine is not None and url == self._url:
                return self._engine
            engine = sqlalchemy.create_engine(
                url,
                pool_pre_ping=True,
                future=True,
                hide_parameters=True,
            )
            event.listen(engine, "begin", _new_transaction)
            event.listen(
                engine,
                "before_cursor_execute",
                lambda conn, cursor, statement, _parameters, _context, _executemany: (
                    _say_who_acts(conn, cursor, statement)
                ),
            )
            previous = self._engine
            self._engine = engine
            self._url = url
            if previous is not None:
                previous.dispose()
            return engine


@lru_cache(maxsize=1)
def _engine_manager() -> _EngineManager:
    return _EngineManager()


def _get_engine_manager() -> _EngineManager:
    with _manager_lock:
        return _engine_manager()


def get_engine() -> Engine:
    return _get_engine_manager().get(settings.infra.database_url)


def _new_transaction(conn: sqlalchemy.Connection) -> None:
    conn.info.pop(db_constants().stamped, None)


def _say_who_acts(
    conn: sqlalchemy.Connection,
    cursor: DBAPICursor,
    statement: str,
) -> None:
    if conn.info.get(db_constants().stamped) or not statement.lstrip()[
        :6
    ].upper().startswith(
        db_constants().writes,
    ):
        return
    conn.info[db_constants().stamped] = True
    who = acting.current()
    if who is not None:
        mapping = {}
        for k, v in who.model_dump().items():
            mapping[k] = "" if v is None else str(v)
        cursor.execute(
            db_constants().acting_sql,
            mapping,
        )


def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, future=True)


@contextmanager
def session_scope() -> Iterator[Session]:
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
