import os

import pytest

import database
import models

pytestmark = pytest.mark.skipif(not os.getenv("DATABASE_URL"), reason="no DATABASE_URL")


@pytest.mark.asyncio
async def test_confirm_is_idempotent_and_counts_once():
    await database.init_pool()
    await database.init_schema()
    async with database.pool.acquire() as con:
        await con.execute(
            "TRUNCATE users, classrooms, memberships, sessions, attendance RESTART IDENTITY")
    await models.upsert_user(1, "Owner", None)
    await models.upsert_user(2, "Stud", None)
    c = await models.create_classroom(1, "Math")
    await models.join_classroom(c["id"], 2)
    s = await models.start_session(c["id"], 1)
    assert await models.confirm(s["id"], 2) is True
    assert await models.confirm(s["id"], 2) is False       # double tap
    stats = await models.session_stats(s["id"])
    assert stats == {"present": 1, "absent": 0, "total": 1}
    await database.close_pool()
