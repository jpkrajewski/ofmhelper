# Copyright (C) 2026 jpkrajewski

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from ofmhelpers.db.session import session_scope

REVEALED_PASSWORD = "revealed-password-7f3a"
INSERT = text("INSERT INTO checked (login_id, secret) VALUES (1, :secret)")


def test_a_constraint_error_never_carries_the_bound_values():
    with session_scope() as s:
        s.execute(
            text("CREATE TEMP TABLE checked (login_id int PRIMARY KEY, secret text)"),
        )
        s.execute(INSERT, {"secret": REVEALED_PASSWORD})
        with pytest.raises(IntegrityError) as raised:
            s.execute(INSERT, {"secret": REVEALED_PASSWORD})
        s.rollback()

    assert "checked_pkey" in str(raised.value)
    assert REVEALED_PASSWORD not in str(raised.value)
    assert "SQL parameters hidden" in str(raised.value)
