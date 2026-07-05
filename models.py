import secrets
import string

import database

_ALPHABET = string.ascii_letters + string.digits


def gen_code(n: int = 8) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(n))


# ---------- users ----------

async def upsert_user(tg_id: int, full_name: str, username: str | None) -> None:
    async with database.pool.acquire() as con:
        await con.execute(
            """INSERT INTO users (tg_id, full_name, username) VALUES ($1,$2,$3)
               ON CONFLICT (tg_id) DO UPDATE SET full_name=$2, username=$3""",
            tg_id, full_name, username)


async def get_user(tg_id: int):
    async with database.pool.acquire() as con:
        return await con.fetchrow("SELECT * FROM users WHERE tg_id=$1", tg_id)


async def set_language(tg_id: int, lang: str) -> None:
    async with database.pool.acquire() as con:
        await con.execute("UPDATE users SET language=$2 WHERE tg_id=$1", tg_id, lang)


# ---------- classrooms ----------

async def create_classroom(owner_id: int, title: str):
    async with database.pool.acquire() as con:
        for _ in range(5):   # retry on the astronomically rare code clash
            code = gen_code()
            row = await con.fetchrow(
                """INSERT INTO classrooms (code, owner_id, title) VALUES ($1,$2,$3)
                   ON CONFLICT (code) DO NOTHING RETURNING *""", code, owner_id, title)
            if row:
                return row
        raise RuntimeError("could not allocate classroom code")


async def get_classroom_by_code(code: str):
    async with database.pool.acquire() as con:
        return await con.fetchrow("SELECT * FROM classrooms WHERE code=$1", code)


async def get_classroom(cid: int):
    async with database.pool.acquire() as con:
        return await con.fetchrow("SELECT * FROM classrooms WHERE id=$1", cid)


async def join_classroom(cid: int, user_id: int) -> bool:
    async with database.pool.acquire() as con:
        async with con.transaction():
            ins = await con.execute(
                """INSERT INTO memberships (classroom_id, user_id) VALUES ($1,$2)
                   ON CONFLICT DO NOTHING""", cid, user_id)
            if ins.endswith(" 1"):   # a row was inserted
                await con.execute(
                    "UPDATE classrooms SET member_count=member_count+1 WHERE id=$1", cid)
                return True
            return False


async def owned_classrooms(owner_id: int):
    async with database.pool.acquire() as con:
        return await con.fetch(
            "SELECT * FROM classrooms WHERE owner_id=$1 ORDER BY created_at DESC", owner_id)


async def joined_classrooms(user_id: int):
    async with database.pool.acquire() as con:
        return await con.fetch(
            """SELECT c.* FROM classrooms c JOIN memberships m ON m.classroom_id=c.id
               WHERE m.user_id=$1 ORDER BY m.joined_at DESC""", user_id)


async def classroom_members(cid: int):
    async with database.pool.acquire() as con:
        return await con.fetch(
            """SELECT u.* FROM users u JOIN memberships m ON m.user_id=u.tg_id
               WHERE m.classroom_id=$1 ORDER BY u.full_name""", cid)


# ---------- sessions & attendance ----------

async def start_session(cid: int, by: int):
    async with database.pool.acquire() as con:
        async with con.transaction():
            await con.execute(
                "UPDATE sessions SET ended_at=now() WHERE classroom_id=$1 AND ended_at IS NULL", cid)
            return await con.fetchrow(
                "INSERT INTO sessions (classroom_id, started_by) VALUES ($1,$2) RETURNING *", cid, by)


async def open_session(cid: int):
    async with database.pool.acquire() as con:
        return await con.fetchrow(
            "SELECT * FROM sessions WHERE classroom_id=$1 AND ended_at IS NULL "
            "ORDER BY started_at DESC LIMIT 1", cid)


async def confirm(session_id: int, user_id: int) -> bool:
    async with database.pool.acquire() as con:
        async with con.transaction():
            ins = await con.execute(
                """INSERT INTO attendance (session_id, user_id) VALUES ($1,$2)
                   ON CONFLICT DO NOTHING""", session_id, user_id)
            if ins.endswith(" 1"):
                await con.execute(
                    "UPDATE sessions SET present_count=present_count+1 WHERE id=$1", session_id)
                return True
            return False


async def end_session(session_id: int) -> None:
    async with database.pool.acquire() as con:
        await con.execute(
            "UPDATE sessions SET ended_at=now() WHERE id=$1 AND ended_at IS NULL", session_id)


async def session_stats(session_id: int) -> dict:
    async with database.pool.acquire() as con:
        row = await con.fetchrow(
            """SELECT s.present_count, c.member_count
               FROM sessions s JOIN classrooms c ON c.id=s.classroom_id WHERE s.id=$1""", session_id)
    present = row["present_count"]
    total = row["member_count"]
    return {"present": present, "absent": max(total - present, 0), "total": total}


async def absent_members(session_id: int):
    async with database.pool.acquire() as con:
        return await con.fetch(
            """SELECT u.* FROM memberships m
               JOIN sessions s ON s.classroom_id=m.classroom_id
               JOIN users u ON u.tg_id=m.user_id
               LEFT JOIN attendance a ON a.session_id=s.id AND a.user_id=m.user_id
               WHERE s.id=$1 AND a.user_id IS NULL ORDER BY u.full_name""", session_id)


async def log_message(cid: int, sender_id: int, text: str) -> None:
    async with database.pool.acquire() as con:
        await con.execute(
            "INSERT INTO messages (classroom_id, sender_id, text) VALUES ($1,$2,$3)",
            cid, sender_id, text)


# ---------- guide ----------

async def list_guide():
    async with database.pool.acquire() as con:
        return await con.fetch("SELECT * FROM guide_items ORDER BY position, id")


async def get_guide(gid: int):
    async with database.pool.acquire() as con:
        return await con.fetchrow("SELECT * FROM guide_items WHERE id=$1", gid)


async def add_guide(title: str, content: str, media_file_id: str | None = None):
    async with database.pool.acquire() as con:
        return await con.fetchrow(
            "INSERT INTO guide_items (title, content, media_file_id) VALUES ($1,$2,$3) RETURNING *",
            title, content, media_file_id)


async def delete_guide(gid: int) -> None:
    async with database.pool.acquire() as con:
        await con.execute("DELETE FROM guide_items WHERE id=$1", gid)


# ---------- superadmin ----------

async def global_counts() -> dict:
    async with database.pool.acquire() as con:
        u = await con.fetchval("SELECT count(*) FROM users")
        c = await con.fetchval("SELECT count(*) FROM classrooms")
        s = await con.fetchval("SELECT count(*) FROM sessions")
    return {"users": u, "classrooms": c, "sessions": s}
