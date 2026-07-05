# Davomat Bot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Telegram attendance bot where a teacher starts a lesson and members confirm presence; full in-bot buttons + Telegram WebApp; superadmin dashboard and guide.

**Architecture:** One FastAPI process runs both the web/WebApp layer and the aiogram bot. In `polling` mode the dispatcher runs as an asyncio background task; in `webhook` mode a FastAPI route feeds updates to the dispatcher. PostgreSQL (asyncpg pool) with denormalized counters for O(1) confirm/stats. Bot + WebApp share one gettext `.po` translation source (en/ru/uz).

**Tech Stack:** Python 3.11+, aiogram 3.19, FastAPI, uvicorn, asyncpg, Babel, python-dotenv, pytest. Optional Redis for multi-worker FSM/throttle.

## Global Constraints

- Language of code/comments/commits: English. Bot user-facing strings: translatable via gettext `_()`, default `uz`.
- DB is PostgreSQL only; access via asyncpg with hand-written SQL — no ORM.
- Telegram ids are `BIGINT`. Denormalized counters (`classrooms.member_count`, `sessions.present_count`) are the source for stats — never `COUNT(*)` on the hot path.
- Superadmin identity comes from `SUPERADMIN_IDS` env, never a DB flag.
- WebApp requests are authenticated by validating Telegram `initData` server-side; the user id is derived from validated initData, never trusted from the client body.
- Bot must run in both `polling` and `webhook` (FastAPI) modes, selected by `MODE` env.
- Broadcasts go through the throttled sender in `broadcast.py`; never loop raw `bot.send_message` over members.

---

## File Structure

| File | Responsibility |
|---|---|
| `config.py` | Parse `.env` into a typed `Settings` object |
| `database.py` | asyncpg pool lifecycle + schema/index DDL on startup |
| `models.py` | All SQL query helpers (users, classrooms, sessions, attendance, messages, guide) |
| `i18n.py` | Babel catalog load, `_()` / `gettext(lang, key)`, catalog→dict for WebApp |
| `broadcast.py` | Throttled async sender + queue worker (Telegram rate limits, 429 backoff) |
| `bot/dispatcher.py` | Build `Bot`/`Dispatcher`, attach I18n + FSM storage, include routers |
| `bot/keyboards.py` | Inline keyboard builders (main menu, classroom menu, confirm, language) |
| `bot/states.py` | aiogram FSM `StatesGroup`s for text-input flows |
| `bot/handlers/start.py` | `/start`, deeplink join, main menu, language switch |
| `bot/handlers/classroom.py` | Create classroom, members list, share link |
| `bot/handlers/attendance.py` | Start lesson, confirm callback, stats, end lesson |
| `bot/handlers/messaging.py` | Teacher broadcast to members |
| `bot/handlers/guide.py` | View guide items |
| `bot/handlers/admin.py` | Superadmin: guide CRUD, global counts |
| `web/auth.py` | `initData` HMAC validation → user id |
| `web/api.py` | FastAPI `/api/*` routers (auth, classrooms, sessions, admin, guide, i18n) |
| `web/i18n_routes.py` | `GET /api/i18n/{lang}` |
| `main.py` | FastAPI app, startup/shutdown wiring for polling/webhook, static mount |
| `static/index.html`, `app.js`, `style.css` | WebApp frontend (vanilla JS, CSS/SVG charts) |
| `locales/` | `davomat.pot` + `{en,ru,uz}/LC_MESSAGES/davomat.po` |
| `tests/` | pytest for pure logic (auth, code gen, i18n, stats, confirm) |
| `.env.example`, `requirements.txt`, `README.md`, `Dockerfile` | Ops & docs |

---

## Task 1: Project skeleton — config, DB pool, schema

**Files:**
- Create: `requirements.txt`, `config.py`, `database.py`, `.env.example`, `tests/test_config.py`

**Interfaces:**
- Produces: `config.settings` (`Settings` with `bot_token, mode, database_url, db_pool_min, db_pool_max, redis_url, default_lang, webhook_url, webhook_secret, superadmin_ids: set[int], webapp_url, host, port`); `database.pool` (global `asyncpg.Pool`), `database.init_pool()`, `database.close_pool()`, `database.init_schema()`.

- [ ] **Step 1: Write `requirements.txt`**

```
aiogram==3.19.0
fastapi==0.115.11
uvicorn[standard]==0.34.0
asyncpg==0.30.0
Babel==2.16.0
python-dotenv==1.0.1
pytest==8.3.4
pytest-asyncio==0.24.0
redis==5.2.1
```

- [ ] **Step 2: Write `config.py`**

```python
import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()

def _ids(raw: str) -> set[int]:
    return {int(x) for x in raw.replace(" ", "").split(",") if x}

@dataclass(frozen=True)
class Settings:
    bot_token: str = os.getenv("BOT_TOKEN", "")
    mode: str = os.getenv("MODE", "polling")            # polling | webhook
    database_url: str = os.getenv("DATABASE_URL", "")
    db_pool_min: int = int(os.getenv("DB_POOL_MIN", "5"))
    db_pool_max: int = int(os.getenv("DB_POOL_MAX", "20"))
    redis_url: str = os.getenv("REDIS_URL", "")
    default_lang: str = os.getenv("DEFAULT_LANG", "uz")
    webhook_url: str = os.getenv("WEBHOOK_URL", "")
    webhook_secret: str = os.getenv("WEBHOOK_SECRET", "hook")
    superadmin_ids: frozenset = field(default_factory=lambda: frozenset(_ids(os.getenv("SUPERADMIN_IDS", ""))))
    webapp_url: str = os.getenv("WEBAPP_URL", "")
    host: str = os.getenv("HOST", "0.0.0.0")
    port: int = int(os.getenv("PORT", "8000"))

settings = Settings()
```

- [ ] **Step 3: Write `database.py`** (pool + schema DDL, idempotent)

```python
import asyncpg
from config import settings

pool: asyncpg.Pool | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  tg_id BIGINT PRIMARY KEY,
  full_name TEXT,
  username TEXT,
  language TEXT NOT NULL DEFAULT 'uz',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS classrooms (
  id BIGSERIAL PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  owner_id BIGINT NOT NULL,
  title TEXT NOT NULL,
  member_count INTEGER NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS memberships (
  classroom_id BIGINT NOT NULL,
  user_id BIGINT NOT NULL,
  joined_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (classroom_id, user_id)
);
CREATE TABLE IF NOT EXISTS sessions (
  id BIGSERIAL PRIMARY KEY,
  classroom_id BIGINT NOT NULL,
  started_by BIGINT NOT NULL,
  present_count INTEGER NOT NULL DEFAULT 0,
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  ended_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS attendance (
  session_id BIGINT NOT NULL,
  user_id BIGINT NOT NULL,
  confirmed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (session_id, user_id)
);
CREATE TABLE IF NOT EXISTS messages (
  id BIGSERIAL PRIMARY KEY,
  classroom_id BIGINT NOT NULL,
  sender_id BIGINT NOT NULL,
  text TEXT NOT NULL,
  sent_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS guide_items (
  id BIGSERIAL PRIMARY KEY,
  title TEXT NOT NULL,
  content TEXT NOT NULL,
  media_file_id TEXT,
  position INTEGER NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_classrooms_owner ON classrooms (owner_id);
CREATE INDEX IF NOT EXISTS idx_memberships_user ON memberships (user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_open ON sessions (classroom_id) WHERE ended_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_messages_classroom ON messages (classroom_id, sent_at DESC);
"""

async def init_pool():
    global pool
    pool = await asyncpg.create_pool(
        settings.database_url, min_size=settings.db_pool_min, max_size=settings.db_pool_max
    )

async def init_schema():
    async with pool.acquire() as con:
        await con.execute(SCHEMA)

async def close_pool():
    if pool:
        await pool.close()
```

- [ ] **Step 4: Write `.env.example`**

```
BOT_TOKEN=
MODE=polling
DATABASE_URL=postgresql://davomat:davomat@localhost:5432/davomat
DB_POOL_MIN=5
DB_POOL_MAX=20
REDIS_URL=
DEFAULT_LANG=uz
WEBHOOK_URL=
WEBHOOK_SECRET=hook
SUPERADMIN_IDS=
WEBAPP_URL=
HOST=0.0.0.0
PORT=8000
```

- [ ] **Step 5: Write `tests/test_config.py`**

```python
from config import _ids

def test_ids_parses_and_dedupes():
    assert _ids("111, 222,222") == {111, 222}

def test_ids_empty():
    assert _ids("") == set()
```

- [ ] **Step 6: Run tests**

Run: `pytest tests/test_config.py -v`
Expected: PASS (2 passed)

- [ ] **Step 7: Commit**

```bash
git add requirements.txt config.py database.py .env.example tests/test_config.py
git commit -m "feat: project skeleton — config, asyncpg pool, schema"
```

---

## Task 2: i18n scaffold (en / ru / uz via gettext)

**Files:**
- Create: `i18n.py`, `locales/davomat.pot`, `locales/{en,ru,uz}/LC_MESSAGES/davomat.po`, `tests/test_i18n.py`

**Interfaces:**
- Produces: `i18n.LANGS = ("en","ru","uz")`; `i18n.t(lang: str, key: str) -> str` (returns translation, falls back to key); `i18n.catalog_dict(lang: str) -> dict[str,str]`; `i18n.compile_all()`.

- [ ] **Step 1: Create `locales/davomat.pot`** with the initial message keys

```po
msgid ""
msgstr "Content-Type: text/plain; charset=UTF-8\n"

msgid "menu.my_classrooms"
msgstr ""

msgid "menu.create_classroom"
msgstr ""

msgid "menu.guide"
msgstr ""

msgid "menu.open_webapp"
msgstr ""

msgid "menu.admin"
msgstr ""

msgid "menu.language"
msgstr ""

msgid "attendance.start"
msgstr ""

msgid "attendance.confirm"
msgstr ""

msgid "attendance.broadcast"
msgstr ""

msgid "attendance.confirmed"
msgstr ""

msgid "attendance.stats"
msgstr ""
```

- [ ] **Step 2: Create `locales/uz/LC_MESSAGES/davomat.po`** (translate each key; sample below, fill all keys from the `.pot`)

```po
msgid ""
msgstr "Content-Type: text/plain; charset=UTF-8\n"

msgid "menu.my_classrooms"
msgstr "📚 Darsxonalarim"

msgid "menu.create_classroom"
msgstr "➕ Darsxona ochish"

msgid "menu.guide"
msgstr "📖 Qo'llanma"

msgid "menu.open_webapp"
msgstr "🌐 WebApp'ni ochish"

msgid "menu.admin"
msgstr "🛠 Admin panel"

msgid "menu.language"
msgstr "🌍 Til"

msgid "attendance.start"
msgstr "▶️ Dars boshlandi"

msgid "attendance.confirm"
msgstr "✅ Tasdiqlash"

msgid "attendance.broadcast"
msgstr "Dars boshlandi. Darsda ekaningizni tasdiqlang!"

msgid "attendance.confirmed"
msgstr "✅ Qabul qilindi. Rahmat!"

msgid "attendance.stats"
msgstr "📊 Statistika"
```

- [ ] **Step 3: Create `locales/en/LC_MESSAGES/davomat.po` and `locales/ru/LC_MESSAGES/davomat.po`** with the same keys translated to English and Russian (English sample: `"menu.my_classrooms" -> "📚 My classrooms"`, `"attendance.broadcast" -> "The lesson has started. Please confirm you are in class!"`, etc.; Russian: `"📚 Мои классы"`, `"Урок начался. Подтвердите, что вы на занятии!"`).

- [ ] **Step 4: Write `i18n.py`**

```python
from pathlib import Path
from babel.support import Translations
from babel.messages.pofile import read_po
from babel.messages.mofile import write_mo

LANGS = ("en", "ru", "uz")
_BASE = Path(__file__).parent / "locales"
_cache: dict[str, Translations] = {}

def compile_all():
    for lang in LANGS:
        d = _BASE / lang / "LC_MESSAGES"
        po, mo = d / "davomat.po", d / "davomat.mo"
        if po.exists():
            with po.open("rb") as f:
                catalog = read_po(f)
            with mo.open("wb") as f:
                write_mo(f, catalog)

def t(lang: str, key: str) -> str:
    if lang not in LANGS:
        lang = "uz"
    if lang not in _cache:
        _cache[lang] = Translations.load(_BASE, [lang], domain="davomat")
    return _cache[lang].gettext(key)

def catalog_dict(lang: str) -> dict[str, str]:
    if lang not in LANGS:
        lang = "uz"
    with (_BASE / lang / "LC_MESSAGES" / "davomat.po").open("rb") as f:
        catalog = read_po(f)
    return {m.id: (m.string or m.id) for m in catalog if m.id}
```

- [ ] **Step 5: Write `tests/test_i18n.py`**

```python
import i18n

def test_compile_and_translate():
    i18n.compile_all()
    assert i18n.t("uz", "attendance.confirm") == "✅ Tasdiqlash"
    assert i18n.t("en", "menu.guide") != "menu.guide"   # translated, not the key

def test_unknown_lang_falls_back_to_uz():
    assert i18n.t("fr", "attendance.confirm") == "✅ Tasdiqlash"

def test_catalog_dict_has_keys():
    d = i18n.catalog_dict("uz")
    assert d["attendance.start"] == "▶️ Dars boshlandi"
```

- [ ] **Step 6: Run tests**

Run: `pytest tests/test_i18n.py -v`
Expected: PASS (3 passed)

- [ ] **Step 7: Commit**

```bash
git add i18n.py locales tests/test_i18n.py
git commit -m "feat: gettext i18n scaffold (en/ru/uz)"
```

---

## Task 3: WebApp initData validation (security-critical)

**Files:**
- Create: `web/__init__.py`, `web/auth.py`, `tests/test_auth.py`

**Interfaces:**
- Produces: `web.auth.parse_init_data(init_data: str, bot_token: str) -> dict` (raises `ValueError` if the HMAC is invalid or `auth_date` older than `max_age_seconds=86400`); returns the parsed fields including a decoded `user` dict. `web.auth.user_id_from_init_data(init_data, bot_token) -> int`.

- [ ] **Step 1: Write `tests/test_auth.py`** (build a valid initData with the documented algorithm, assert accept/reject)

```python
import hashlib, hmac, json, time
from urllib.parse import urlencode
import pytest
from web.auth import parse_init_data

BOT_TOKEN = "123:ABC"

def _signed(user: dict, auth_date: int | None = None) -> str:
    auth_date = auth_date or int(time.time())
    fields = {"user": json.dumps(user), "auth_date": str(auth_date)}
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    h = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": h})

def test_valid_init_data_parses():
    data = parse_init_data(_signed({"id": 42, "first_name": "A"}), BOT_TOKEN)
    assert data["user"]["id"] == 42

def test_tampered_hash_rejected():
    raw = _signed({"id": 42}) + "&x=1"  # extra field breaks the hash
    with pytest.raises(ValueError):
        parse_init_data(raw, BOT_TOKEN)

def test_expired_rejected():
    old = int(time.time()) - 90000
    with pytest.raises(ValueError):
        parse_init_data(_signed({"id": 42}, auth_date=old), BOT_TOKEN)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_auth.py -v`
Expected: FAIL (ModuleNotFoundError / ImportError: parse_init_data)

- [ ] **Step 3: Write `web/auth.py`**

```python
import hashlib, hmac, json, time
from urllib.parse import parse_qsl

def parse_init_data(init_data: str, bot_token: str, max_age_seconds: int = 86400) -> dict:
    pairs = dict(parse_qsl(init_data, strict_parsing=False))
    received = pairs.pop("hash", None)
    if not received:
        raise ValueError("no hash")
    check = "\n".join(f"{k}={pairs[k]}" for k in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        raise ValueError("bad hash")
    auth_date = int(pairs.get("auth_date", "0"))
    if max_age_seconds and (time.time() - auth_date) > max_age_seconds:
        raise ValueError("expired")
    if "user" in pairs:
        pairs["user"] = json.loads(pairs["user"])
    return pairs

def user_id_from_init_data(init_data: str, bot_token: str) -> int:
    return int(parse_init_data(init_data, bot_token)["user"]["id"])
```

> Note: `time.time()` in the test uses the real clock, which is correct for an integration-style unit test. `ponytail: 86400s max_age is the floor; tighten if replay window matters.`

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_auth.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: Commit**

```bash
git add web/__init__.py web/auth.py tests/test_auth.py
git commit -m "feat: Telegram WebApp initData HMAC validation"
```

---

## Task 4: models.py — users, classrooms, deeplink codes

**Files:**
- Create: `models.py`, `tests/test_codes.py`

**Interfaces:**
- Produces:
  - `models.gen_code(n=8) -> str` (base62, length n)
  - `async upsert_user(tg_id, full_name, username) -> None`
  - `async get_user(tg_id) -> asyncpg.Record | None`
  - `async set_language(tg_id, lang) -> None`
  - `async create_classroom(owner_id, title) -> asyncpg.Record` (unique `code`)
  - `async get_classroom_by_code(code) -> Record | None`
  - `async get_classroom(cid) -> Record | None`
  - `async join_classroom(cid, user_id) -> bool` (True if newly joined; bumps `member_count`)
  - `async owned_classrooms(owner_id) -> list[Record]`
  - `async joined_classrooms(user_id) -> list[Record]`
  - `async classroom_members(cid) -> list[Record]`

- [ ] **Step 1: Write `tests/test_codes.py`**

```python
from models import gen_code

def test_code_length_and_charset():
    c = gen_code(8)
    assert len(c) == 8
    assert all(ch.isalnum() for ch in c)

def test_codes_differ():
    assert gen_code() != gen_code()   # 62^8 space, collision ~never
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_codes.py -v`
Expected: FAIL (ImportError: gen_code)

- [ ] **Step 3: Write `models.py`** (user + classroom helpers; uses `database.pool`)

```python
import secrets, string
import database

_ALPHABET = string.ascii_letters + string.digits

def gen_code(n: int = 8) -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(n))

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

async def create_classroom(owner_id: int, title: str):
    async with database.pool.acquire() as con:
        for _ in range(5):                       # retry on the astronomically rare code clash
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
            if ins.endswith(" 1"):               # a row was inserted
                await con.execute("UPDATE classrooms SET member_count=member_count+1 WHERE id=$1", cid)
                return True
            return False

async def owned_classrooms(owner_id: int):
    async with database.pool.acquire() as con:
        return await con.fetch("SELECT * FROM classrooms WHERE owner_id=$1 ORDER BY created_at DESC", owner_id)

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
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_codes.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: Commit**

```bash
git add models.py tests/test_codes.py
git commit -m "feat: models — users, classrooms, deeplink codes, membership counters"
```

---

## Task 5: models.py — sessions, attendance, stats (idempotent confirm)

**Files:**
- Modify: `models.py` (append)
- Test: `tests/test_attendance_db.py` (integration; skipped when `DATABASE_URL` unset)

**Interfaces:**
- Produces:
  - `async start_session(cid, by) -> Record` (ends any open session first, opens a new one)
  - `async open_session(cid) -> Record | None`
  - `async confirm(session_id, user_id) -> bool` (True if newly confirmed; bumps `present_count`)
  - `async end_session(session_id) -> None`
  - `async session_stats(session_id) -> dict` (`{present, absent, total}` from counters)
  - `async absent_members(session_id) -> list[Record]`
  - `async log_message(cid, sender_id, text) -> None`

- [ ] **Step 1: Append session/attendance helpers to `models.py`**

```python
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
                await con.execute("UPDATE sessions SET present_count=present_count+1 WHERE id=$1", session_id)
                return True
            return False

async def end_session(session_id: int) -> None:
    async with database.pool.acquire() as con:
        await con.execute("UPDATE sessions SET ended_at=now() WHERE id=$1 AND ended_at IS NULL", session_id)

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
            "INSERT INTO messages (classroom_id, sender_id, text) VALUES ($1,$2,$3)", cid, sender_id, text)
```

- [ ] **Step 2: Write `tests/test_attendance_db.py`** (real Postgres round-trip; verifies confirm idempotency + stats math)

```python
import os, pytest, asyncpg
import database, models

pytestmark = pytest.mark.skipif(not os.getenv("DATABASE_URL"), reason="no DATABASE_URL")

@pytest.mark.asyncio
async def test_confirm_is_idempotent_and_counts_once():
    await database.init_pool(); await database.init_schema()
    async with database.pool.acquire() as con:
        await con.execute("TRUNCATE users, classrooms, memberships, sessions, attendance RESTART IDENTITY")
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
```

- [ ] **Step 3: Run tests**

Run: `DATABASE_URL=postgresql://... pytest tests/test_attendance_db.py -v`
Expected: PASS (or SKIPPED if no test DB is available)

- [ ] **Step 4: Commit**

```bash
git add models.py tests/test_attendance_db.py
git commit -m "feat: sessions + idempotent attendance confirm + O(1) stats"
```

---

## Task 6: bot/dispatcher, keyboards, i18n middleware, /start + language

**Files:**
- Create: `bot/__init__.py`, `bot/dispatcher.py`, `bot/keyboards.py`, `bot/states.py`, `bot/handlers/__init__.py`, `bot/handlers/start.py`

**Interfaces:**
- Consumes: `models.upsert_user/get_user/set_language`, `i18n.t`, `config.settings`.
- Produces: `bot.dispatcher.bot` (`Bot`), `bot.dispatcher.dp` (`Dispatcher` with all routers included), `bot.keyboards.main_menu(lang, is_admin) -> InlineKeyboardMarkup`, `bot.keyboards.language_menu() -> InlineKeyboardMarkup`.
- Language resolution: helper `bot.dispatcher.lang_of(tg_id) -> str` reads `users.language`, falls back to `settings.default_lang`.

- [ ] **Step 1: Write `bot/states.py`**

```python
from aiogram.fsm.state import State, StatesGroup

class CreateClassroom(StatesGroup):
    title = State()

class Broadcast(StatesGroup):
    text = State()

class GuideForm(StatesGroup):
    title = State()
    content = State()
```

- [ ] **Step 2: Write `bot/keyboards.py`**

```python
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from config import settings
from i18n import t

def main_menu(lang: str, is_admin: bool) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=t(lang, "menu.my_classrooms"), callback_data="my_classrooms")],
        [InlineKeyboardButton(text=t(lang, "menu.create_classroom"), callback_data="create_classroom")],
        [InlineKeyboardButton(text=t(lang, "menu.guide"), callback_data="guide")],
        [InlineKeyboardButton(text=t(lang, "menu.language"), callback_data="language")],
    ]
    if settings.webapp_url:
        rows.append([InlineKeyboardButton(text=t(lang, "menu.open_webapp"),
                                          web_app=WebAppInfo(url=settings.webapp_url))])
    if is_admin:
        rows.append([InlineKeyboardButton(text=t(lang, "menu.admin"), callback_data="admin")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def language_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="O'zbekcha", callback_data="setlang:uz"),
        InlineKeyboardButton(text="Русский", callback_data="setlang:ru"),
        InlineKeyboardButton(text="English", callback_data="setlang:en"),
    ]])
```

- [ ] **Step 3: Write `bot/dispatcher.py`**

```python
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from config import settings
import models

bot = Bot(token=settings.bot_token)

def _storage():
    if settings.redis_url:
        from aiogram.fsm.storage.redis import RedisStorage
        return RedisStorage.from_url(settings.redis_url)
    return MemoryStorage()

dp = Dispatcher(storage=_storage())

def is_admin(tg_id: int) -> bool:
    return tg_id in settings.superadmin_ids

async def lang_of(tg_id: int) -> str:
    u = await models.get_user(tg_id)
    return (u["language"] if u else None) or settings.default_lang

def register():
    from bot.handlers import start, classroom, attendance, messaging, guide, admin
    for m in (start, classroom, attendance, messaging, guide, admin):
        dp.include_router(m.router)

register()
```

- [ ] **Step 4: Write `bot/handlers/start.py`** (`/start`, deeplink join, main menu, language switch)

```python
from aiogram import Router, F
from aiogram.filters import CommandStart, CommandObject
from aiogram.types import Message, CallbackQuery
import models
from i18n import t
from bot.dispatcher import is_admin, lang_of
from bot.keyboards import main_menu, language_menu

router = Router()

async def _show_menu(msg: Message):
    lang = await lang_of(msg.chat.id)
    await msg.answer("👋", reply_markup=main_menu(lang, is_admin(msg.chat.id)))

@router.message(CommandStart(deep_link=True))
async def start_deeplink(msg: Message, command: CommandObject):
    await models.upsert_user(msg.from_user.id, msg.from_user.full_name, msg.from_user.username)
    payload = command.args or ""
    if payload.startswith("join_"):
        code = payload[5:]
        c = await models.get_classroom_by_code(code)
        if c:
            joined = await models.join_classroom(c["id"], msg.from_user.id)
            await msg.answer(("✅ " if joined else "ℹ️ ") + c["title"])
    await _show_menu(msg)

@router.message(CommandStart())
async def start(msg: Message):
    await models.upsert_user(msg.from_user.id, msg.from_user.full_name, msg.from_user.username)
    await _show_menu(msg)

@router.callback_query(F.data == "language")
async def language(cb: CallbackQuery):
    await cb.message.edit_text("🌍", reply_markup=language_menu())

@router.callback_query(F.data.startswith("setlang:"))
async def setlang(cb: CallbackQuery):
    lang = cb.data.split(":")[1]
    await models.set_language(cb.from_user.id, lang)
    await cb.message.edit_text("✅", reply_markup=main_menu(lang, is_admin(cb.from_user.id)))
```

- [ ] **Step 5: Manual verification** (no unit test — Telegram round-trip)

Documented check for the executor (run after Task 11 wires `main.py`, or with a scratch polling runner):
1. `/start` → main menu appears in `uz`.
2. Tap **🌍 Til** → choose **English** → menu re-renders in English.
3. Confirm `users.language` updated: `psql -c "SELECT language FROM users WHERE tg_id=<you>"` → `en`.

- [ ] **Step 6: Commit**

```bash
git add bot/__init__.py bot/dispatcher.py bot/keyboards.py bot/states.py bot/handlers/__init__.py bot/handlers/start.py
git commit -m "feat: dispatcher, keyboards, /start, deeplink join, language switch"
```

---

## Task 7: Classroom handlers (create, list, members, share link)

**Files:**
- Create: `bot/handlers/classroom.py`

**Interfaces:**
- Consumes: `models.create_classroom/owned_classrooms/joined_classrooms/get_classroom/classroom_members`, `config.settings` (bot username for deeplink), `bot.states.CreateClassroom`.
- Produces: callback routes `create_classroom`, `my_classrooms`, `open_class:<id>`, `members:<id>`, `share:<id>`. A classroom detail keyboard exposing teacher actions (start lesson, stats, message, members, share).
- Deeplink format: `https://t.me/<bot_username>?start=join_<code>` — resolve `<bot_username>` once via `await bot.get_me()` cached at startup into `bot.dispatcher.BOT_USERNAME`.

- [ ] **Step 1: Add `BOT_USERNAME` cache to `bot/dispatcher.py`**

```python
BOT_USERNAME = ""

async def load_username():
    global BOT_USERNAME
    BOT_USERNAME = (await bot.get_me()).username
```

- [ ] **Step 2: Write `bot/handlers/classroom.py`**

```python
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
import models
from i18n import t
from bot import dispatcher as D
from bot.states import CreateClassroom

router = Router()

def class_menu(lang: str, cid: int, is_owner: bool) -> InlineKeyboardMarkup:
    rows = []
    if is_owner:
        rows += [
            [InlineKeyboardButton(text=t(lang, "attendance.start"), callback_data=f"start_lesson:{cid}")],
            [InlineKeyboardButton(text=t(lang, "attendance.stats"), callback_data=f"stats:{cid}")],
            [InlineKeyboardButton(text="✉️", callback_data=f"msg:{cid}"),
             InlineKeyboardButton(text="👥", callback_data=f"members:{cid}"),
             InlineKeyboardButton(text="🔗", callback_data=f"share:{cid}")],
        ]
    return InlineKeyboardMarkup(inline_keyboard=rows or [[InlineKeyboardButton(text="—", callback_data="noop")]])

@router.callback_query(F.data == "create_classroom")
async def create_start(cb: CallbackQuery, state: FSMContext):
    await state.set_state(CreateClassroom.title)
    await cb.message.answer("Darsxona nomini yuboring:")

@router.message(CreateClassroom.title)
async def create_finish(msg: Message, state: FSMContext):
    await state.clear()
    c = await models.create_classroom(msg.from_user.id, msg.text.strip()[:100])
    link = f"https://t.me/{D.BOT_USERNAME}?start=join_{c['code']}"
    await msg.answer(f"✅ {c['title']}\n🔗 {link}")

@router.callback_query(F.data == "my_classrooms")
async def my_classrooms(cb: CallbackQuery):
    owned = await models.owned_classrooms(cb.from_user.id)
    joined = await models.joined_classrooms(cb.from_user.id)
    rows = [[InlineKeyboardButton(text=f"👑 {c['title']}", callback_data=f"open_class:{c['id']}")] for c in owned]
    rows += [[InlineKeyboardButton(text=f"🎓 {c['title']}", callback_data=f"open_class:{c['id']}")] for c in joined]
    await cb.message.answer("📚", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows or [[InlineKeyboardButton(text="—", callback_data="noop")]]))

@router.callback_query(F.data.startswith("open_class:"))
async def open_class(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    c = await models.get_classroom(cid)
    lang = await D.lang_of(cb.from_user.id)
    is_owner = c and c["owner_id"] == cb.from_user.id
    await cb.message.answer(f"📘 {c['title']} ({c['member_count']})",
                            reply_markup=class_menu(lang, cid, is_owner))

@router.callback_query(F.data.startswith("members:"))
async def members(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    ms = await models.classroom_members(cid)
    text = "👥 " + "\n".join(f"• {m['full_name']}" for m in ms) if ms else "—"
    await cb.message.answer(text[:4000])

@router.callback_query(F.data.startswith("share:"))
async def share(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    c = await models.get_classroom(cid)
    await cb.message.answer(f"🔗 https://t.me/{D.BOT_USERNAME}?start=join_{c['code']}")
```

- [ ] **Step 3: Manual verification**

1. Main menu → **➕ Darsxona ochish** → send "Matematika" → get title + deeplink.
2. Open the deeplink from a second account → "✅ Matematika", membership row created, `member_count=1`.
3. **📚 Darsxonalarim** → classroom appears (👑 for owner, 🎓 for joined).

- [ ] **Step 4: Commit**

```bash
git add bot/handlers/classroom.py bot/dispatcher.py
git commit -m "feat: classroom create/list/members/share with deeplink"
```

---

## Task 8: Attendance handlers + throttled broadcast

**Files:**
- Create: `broadcast.py`, `bot/handlers/attendance.py`
- Test: `tests/test_broadcast.py`

**Interfaces:**
- Consumes: `models.start_session/open_session/confirm/end_session/session_stats/absent_members/classroom_members`, `bot.dispatcher.bot`.
- Produces:
  - `broadcast.send_to(user_ids: list[int], text: str, reply_markup=None) -> int` — throttled sender, returns delivered count; swallows per-user `TelegramForbiddenError`/`TelegramBadRequest`; honors `TelegramRetryAfter`.
  - attendance callbacks: `start_lesson:<cid>`, `confirm:<session_id>`, `stats:<cid>`, `end_lesson:<cid>`.

- [ ] **Step 1: Write `broadcast.py`** (rate-limited fan-out)

```python
import asyncio
from aiogram.exceptions import TelegramRetryAfter, TelegramForbiddenError, TelegramBadRequest
from bot.dispatcher import bot

# ponytail: in-process semaphore + sleep respects Telegram's ~30 msg/s.
# Redis-backed queue is the named upgrade path when one process can't keep up.
_RATE = 25          # messages per second budget
_sem = asyncio.Semaphore(_RATE)

async def _one(uid: int, text: str, reply_markup) -> bool:
    async with _sem:
        try:
            await bot.send_message(uid, text, reply_markup=reply_markup)
            return True
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            return await _one(uid, text, reply_markup)
        except (TelegramForbiddenError, TelegramBadRequest):
            return False
        finally:
            await asyncio.sleep(1 / _RATE)

async def send_to(user_ids: list[int], text: str, reply_markup=None) -> int:
    results = await asyncio.gather(*(_one(u, text, reply_markup) for u in user_ids))
    return sum(results)
```

- [ ] **Step 2: Write `tests/test_broadcast.py`** (monkeypatch `bot.send_message`, assert delivered count skips blocked users)

```python
import asyncio, pytest
import broadcast
from aiogram.exceptions import TelegramForbiddenError

@pytest.mark.asyncio
async def test_send_to_counts_delivered_and_skips_blocked(monkeypatch):
    async def fake_send(uid, text, reply_markup=None):
        if uid == 2:
            raise TelegramForbiddenError(method=None, message="blocked")
        return True
    monkeypatch.setattr(broadcast.bot, "send_message", fake_send)
    delivered = await broadcast.send_to([1, 2, 3], "hi")
    assert delivered == 2      # user 2 blocked the bot
```

- [ ] **Step 3: Run test to verify it fails, then passes after Step 1 exists**

Run: `pytest tests/test_broadcast.py -v`
Expected: PASS (1 passed)

- [ ] **Step 4: Write `bot/handlers/attendance.py`**

```python
from aiogram import Router, F
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
import models, broadcast
from i18n import t
from bot import dispatcher as D

router = Router()

@router.callback_query(F.data.startswith("start_lesson:"))
async def start_lesson(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    c = await models.get_classroom(cid)
    if not c or c["owner_id"] != cb.from_user.id:
        return await cb.answer("⛔", show_alert=True)
    s = await models.start_session(cid, cb.from_user.id)
    members = await models.classroom_members(cid)
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=t("uz", "attendance.confirm"), callback_data=f"confirm:{s['id']}")]])
    # each member is messaged in their own language
    for m in members:
        lang = m["language"] or D.settings.default_lang
        await broadcast.send_to([m["tg_id"]], t(lang, "attendance.broadcast"),
            InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text=t(lang, "attendance.confirm"), callback_data=f"confirm:{s['id']}")]]))
    await cb.message.answer("▶️ ✅")

@router.callback_query(F.data.startswith("confirm:"))
async def confirm(cb: CallbackQuery):
    sid = int(cb.data.split(":")[1])
    lang = await D.lang_of(cb.from_user.id)
    newly = await models.confirm(sid, cb.from_user.id)
    await cb.answer(t(lang, "attendance.confirmed"), show_alert=not newly)

@router.callback_query(F.data.startswith("stats:"))
async def stats(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    s = await models.open_session(cid)
    if not s:
        return await cb.answer("—", show_alert=True)
    st = await models.session_stats(s["id"])
    absent = await models.absent_members(s["id"])
    lines = "\n".join(f"• {a['full_name']}" for a in absent[:50])
    await cb.message.answer(
        f"📊 Darsda: {st['present']} | Yo'q: {st['absent']} / {st['total']}\n\nYo'q:\n{lines or '—'}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="⏹ Dars tugadi", callback_data=f"end_lesson:{cid}")]]))

@router.callback_query(F.data.startswith("end_lesson:"))
async def end_lesson(cb: CallbackQuery):
    cid = int(cb.data.split(":")[1])
    s = await models.open_session(cid)
    if s:
        await models.end_session(s["id"])
    await cb.answer("⏹")
```

> Note: for very large classrooms replace the per-member loop with a single `broadcast.send_to(member_ids, ...)` grouped by language (build one recipient list per language). The loop above is correct and simplest; group when member counts get large.

- [ ] **Step 5: Manual verification**

1. As owner: open classroom → **▶️ Dars boshlandi**.
2. Second account (member) receives "Dars boshlandi. Darsda ekaningizni tasdiqlang!" + **✅ Tasdiqlash**; tap it → alert "Qabul qilindi".
3. Owner → **📊 Statistika** → "Darsda: 1 | Yo'q: 0 / 1". Tap again on the member → still counts 1 (idempotent).
4. **⏹ Dars tugadi** → session closes.

- [ ] **Step 6: Commit**

```bash
git add broadcast.py bot/handlers/attendance.py tests/test_broadcast.py
git commit -m "feat: attendance lesson flow + throttled broadcast"
```

---

## Task 9: Messaging + guide viewing handlers

**Files:**
- Create: `bot/handlers/messaging.py`, `bot/handlers/guide.py`
- Modify: `models.py` (append guide read helpers)

**Interfaces:**
- Consumes: `bot.states.Broadcast`, `models.classroom_members/log_message`, `broadcast.send_to`.
- Produces:
  - `models.list_guide() -> list[Record]`, `models.get_guide(gid) -> Record | None`.
  - messaging callback `msg:<cid>` → FSM prompt → broadcast to members.
  - guide callback `guide` → list; `guide_item:<id>` → show content.

- [ ] **Step 1: Append guide read helpers to `models.py`**

```python
async def list_guide():
    async with database.pool.acquire() as con:
        return await con.fetch("SELECT * FROM guide_items ORDER BY position, id")

async def get_guide(gid: int):
    async with database.pool.acquire() as con:
        return await con.fetchrow("SELECT * FROM guide_items WHERE id=$1", gid)
```

- [ ] **Step 2: Write `bot/handlers/messaging.py`**

```python
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message
from aiogram.fsm.context import FSMContext
import models, broadcast
from bot.states import Broadcast

router = Router()

@router.callback_query(F.data.startswith("msg:"))
async def msg_start(cb: CallbackQuery, state: FSMContext):
    cid = int(cb.data.split(":")[1])
    c = await models.get_classroom(cid)
    if not c or c["owner_id"] != cb.from_user.id:
        return await cb.answer("⛔", show_alert=True)
    await state.set_state(Broadcast.text)
    await state.update_data(cid=cid)
    await cb.message.answer("Xabar matnini yuboring:")

@router.message(Broadcast.text)
async def msg_send(msg: Message, state: FSMContext):
    cid = (await state.get_data())["cid"]
    await state.clear()
    members = await models.classroom_members(cid)
    n = await broadcast.send_to([m["tg_id"] for m in members], f"📢 {msg.text}")
    await models.log_message(cid, msg.from_user.id, msg.text)
    await msg.answer(f"✅ {n} kishiga yuborildi")
```

- [ ] **Step 3: Write `bot/handlers/guide.py`**

```python
from aiogram import Router, F
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
import models

router = Router()

@router.callback_query(F.data == "guide")
async def guide_list(cb: CallbackQuery):
    items = await models.list_guide()
    rows = [[InlineKeyboardButton(text=g["title"], callback_data=f"guide_item:{g['id']}")] for g in items]
    await cb.message.answer("📖", reply_markup=InlineKeyboardMarkup(
        inline_keyboard=rows or [[InlineKeyboardButton(text="—", callback_data="noop")]]))

@router.callback_query(F.data.startswith("guide_item:"))
async def guide_item(cb: CallbackQuery):
    g = await models.get_guide(int(cb.data.split(":")[1]))
    if not g:
        return await cb.answer("—")
    if g["media_file_id"]:
        await cb.message.answer_photo(g["media_file_id"], caption=f"*{g['title']}*\n\n{g['content']}", parse_mode="Markdown")
    else:
        await cb.message.answer(f"*{g['title']}*\n\n{g['content']}", parse_mode="Markdown")
```

- [ ] **Step 4: Manual verification**

1. Owner → open classroom → **✉️** → send "Salom" → members receive "📢 Salom", "✅ N kishiga yuborildi".
2. Main menu → **📖 Qo'llanma** → shows items (empty "—" until Task 10 adds one).

- [ ] **Step 5: Commit**

```bash
git add bot/handlers/messaging.py bot/handlers/guide.py models.py
git commit -m "feat: teacher broadcast messaging + guide viewing"
```

---

## Task 10: Superadmin admin panel (bot) — guide CRUD + counts

**Files:**
- Create: `bot/handlers/admin.py`
- Modify: `models.py` (append guide write helpers + global counts)

**Interfaces:**
- Consumes: `bot.dispatcher.is_admin`, `bot.states.GuideForm`.
- Produces:
  - `models.add_guide(title, content, media_file_id=None) -> Record`, `models.delete_guide(gid) -> None`, `models.global_counts() -> dict` (`users, classrooms, sessions`).
  - admin callbacks: `admin`, `admin_guide_add`, `admin_guide_del:<id>`, `admin_counts`.

- [ ] **Step 1: Append to `models.py`**

```python
async def add_guide(title: str, content: str, media_file_id: str | None = None):
    async with database.pool.acquire() as con:
        return await con.fetchrow(
            "INSERT INTO guide_items (title, content, media_file_id) VALUES ($1,$2,$3) RETURNING *",
            title, content, media_file_id)

async def delete_guide(gid: int) -> None:
    async with database.pool.acquire() as con:
        await con.execute("DELETE FROM guide_items WHERE id=$1", gid)

async def global_counts() -> dict:
    async with database.pool.acquire() as con:
        u = await con.fetchval("SELECT count(*) FROM users")
        c = await con.fetchval("SELECT count(*) FROM classrooms")
        s = await con.fetchval("SELECT count(*) FROM sessions")
    return {"users": u, "classrooms": c, "sessions": s}
```

- [ ] **Step 2: Write `bot/handlers/admin.py`**

```python
from aiogram import Router, F
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
import models
from bot.dispatcher import is_admin
from bot.states import GuideForm

router = Router()

def admin_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Qo'llanma qo'shish", callback_data="admin_guide_add")],
        [InlineKeyboardButton(text="📊 Statistika", callback_data="admin_counts")],
    ])

@router.callback_query(F.data == "admin")
async def admin(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        return await cb.answer("⛔", show_alert=True)
    await cb.message.answer("🛠", reply_markup=admin_kb())

@router.callback_query(F.data == "admin_counts")
async def admin_counts(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        return await cb.answer("⛔", show_alert=True)
    c = await models.global_counts()
    await cb.message.answer(f"👤 {c['users']}\n📘 {c['classrooms']}\n▶️ {c['sessions']}")

@router.callback_query(F.data == "admin_guide_add")
async def guide_add_start(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        return await cb.answer("⛔", show_alert=True)
    await state.set_state(GuideForm.title)
    await cb.message.answer("Sarlavha:")

@router.message(GuideForm.title)
async def guide_add_title(msg: Message, state: FSMContext):
    await state.update_data(title=msg.text.strip())
    await state.set_state(GuideForm.content)
    await msg.answer("Matn:")

@router.message(GuideForm.content)
async def guide_add_content(msg: Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    await models.add_guide(data["title"], msg.text.strip())
    await msg.answer("✅ Qo'shildi")
```

- [ ] **Step 3: Manual verification**

1. As a `SUPERADMIN_IDS` user: main menu shows **🛠 Admin panel**; non-admin does not.
2. **➕ Qo'llanma qo'shish** → title → content → "✅ Qo'shildi".
3. Main menu → **📖 Qo'llanma** → new item appears and opens.
4. **📊 Statistika** → user/classroom/session counts.

- [ ] **Step 4: Commit**

```bash
git add bot/handlers/admin.py models.py
git commit -m "feat: superadmin bot panel — guide CRUD + global counts"
```

---

## Task 11: main.py — polling + webhook wiring, static mount

**Files:**
- Create: `main.py`

**Interfaces:**
- Consumes: `config.settings`, `database.init_pool/init_schema/close_pool`, `i18n.compile_all`, `bot.dispatcher.{bot,dp,load_username}`.
- Produces: `app` (FastAPI). Routes: `POST /webhook/{secret}` (webhook mode), static mount of `static/` at `/`, and (Task 12) `/api`.

- [ ] **Step 1: Write `main.py`**

```python
import asyncio, contextlib
from fastapi import FastAPI, Request, HTTPException
from fastapi.staticfiles import StaticFiles
from aiogram.types import Update
import uvicorn

from config import settings
import database, i18n
from bot.dispatcher import bot, dp, load_username

app = FastAPI()
_poller: asyncio.Task | None = None

@app.on_event("startup")
async def on_startup():
    i18n.compile_all()
    await database.init_pool()
    await database.init_schema()
    await load_username()
    if settings.mode == "webhook":
        await bot.set_webhook(f"{settings.webhook_url}/webhook/{settings.webhook_secret}",
                              drop_pending_updates=True)
    else:
        await bot.delete_webhook(drop_pending_updates=True)
        global _poller
        _poller = asyncio.create_task(dp.start_polling(bot, handle_signals=False))

@app.on_event("shutdown")
async def on_shutdown():
    if _poller:
        _poller.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await _poller
    await database.close_pool()
    await bot.session.close()

@app.post("/webhook/{secret}")
async def webhook(secret: str, request: Request):
    if secret != settings.webhook_secret:
        raise HTTPException(403)
    await dp.feed_update(bot, Update.model_validate(await request.json(), context={"bot": bot}))
    return {"ok": True}

# API routers (Task 12) are included here:
# from web.api import api
# app.include_router(api)

app.mount("/", StaticFiles(directory="static", html=True), name="static")

if __name__ == "__main__":
    uvicorn.run("main:app", host=settings.host, port=settings.port, reload=False)
```

> Note: keep `app.mount("/", ...)` LAST so `/webhook` and `/api` match first. When Task 12 lands, uncomment the two API lines above the mount.

- [ ] **Step 2: Create a placeholder `static/index.html`** so the mount has a directory

```html
<!doctype html><meta charset="utf-8"><title>Davomat</title><p>WebApp loading…</p>
```

- [ ] **Step 3: Manual verification (polling)**

1. `.env`: `MODE=polling`, real `BOT_TOKEN`, `DATABASE_URL`.
2. `python main.py` → logs startup, no webhook.
3. `/start` in Telegram responds. Ctrl-C → clean shutdown (poller cancelled, pool closed).

- [ ] **Step 4: Manual verification (webhook)**

1. `.env`: `MODE=webhook`, `WEBHOOK_URL=https://<public>`, `WEBHOOK_SECRET=<rand>`.
2. `python main.py` → `getWebhookInfo` shows the URL set.
3. `/start` still responds via the FastAPI route.

- [ ] **Step 5: Commit**

```bash
git add main.py static/index.html
git commit -m "feat: main.py — polling + FastAPI webhook wiring, static mount"
```

---

## Task 12: WebApp REST API

**Files:**
- Create: `web/api.py`, `web/i18n_routes.py`
- Modify: `main.py` (include routers before the static mount)

**Interfaces:**
- Consumes: `web.auth.parse_init_data`, `models.*`, `i18n.catalog_dict/LANGS`, `config.settings`.
- Produces: `web.api.api` (APIRouter, prefix `/api`). A dependency `current_user(x_init_data: str = Header(...)) -> int` that validates initData and returns the tg_id; raises `HTTPException(401)` on failure. Endpoints per the spec's REST list. Superadmin guard reuses `settings.superadmin_ids`.

- [ ] **Step 1: Write `web/api.py`**

```python
from fastapi import APIRouter, Header, HTTPException, Body
import models
from config import settings
from web.auth import parse_init_data

api = APIRouter(prefix="/api")

def _uid(init_data: str) -> int:
    try:
        return int(parse_init_data(init_data, settings.bot_token)["user"]["id"])
    except Exception:
        raise HTTPException(401, "bad initData")

async def current_user(x_init_data: str = Header(...)) -> int:
    return _uid(x_init_data)

@api.post("/auth")
async def auth(x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    u = await models.get_user(uid)
    return {"id": uid, "language": (u["language"] if u else settings.default_lang),
            "is_admin": uid in settings.superadmin_ids}

@api.get("/my/classrooms")
async def my_classrooms(x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    owned = await models.owned_classrooms(uid)
    joined = await models.joined_classrooms(uid)
    return {"owned": [dict(r) for r in owned], "joined": [dict(r) for r in joined]}

@api.post("/classrooms")
async def create(title: str = Body(..., embed=True), x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    c = await models.create_classroom(uid, title[:100])
    return dict(c)

@api.get("/classrooms/{cid}")
async def detail(cid: int, x_init_data: str = Header(...)):
    _uid(x_init_data)
    c = await models.get_classroom(cid)
    if not c:
        raise HTTPException(404)
    s = await models.open_session(cid)
    return {"classroom": dict(c), "open_session": dict(s) if s else None,
            "members": [dict(m) for m in await models.classroom_members(cid)]}

@api.post("/classrooms/{cid}/session/start")
async def sstart(cid: int, x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    c = await models.get_classroom(cid)
    if not c or c["owner_id"] != uid:
        raise HTTPException(403)
    return dict(await models.start_session(cid, uid))

@api.post("/classrooms/{cid}/session/end")
async def send(cid: int, x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    c = await models.get_classroom(cid)
    if not c or c["owner_id"] != uid:
        raise HTTPException(403)
    s = await models.open_session(cid)
    if s:
        await models.end_session(s["id"])
    return {"ok": True}

@api.post("/sessions/{sid}/confirm")
async def sconfirm(sid: int, x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    newly = await models.confirm(sid, uid)
    return {"ok": True, "newly": newly}

@api.get("/sessions/{sid}/stats")
async def sstats(sid: int, x_init_data: str = Header(...)):
    _uid(x_init_data)
    return await models.session_stats(sid)

@api.post("/classrooms/{cid}/message")
async def message(cid: int, text: str = Body(..., embed=True), x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    c = await models.get_classroom(cid)
    if not c or c["owner_id"] != uid:
        raise HTTPException(403)
    import broadcast
    members = await models.classroom_members(cid)
    n = await broadcast.send_to([m["tg_id"] for m in members], f"📢 {text}")
    await models.log_message(cid, uid, text)
    return {"sent": n}

@api.get("/admin/overview")
async def overview(x_init_data: str = Header(...)):
    uid = _uid(x_init_data)
    if uid not in settings.superadmin_ids:
        raise HTTPException(403)
    return await models.global_counts()

@api.get("/guide")
async def guide():
    return [dict(g) for g in await models.list_guide()]
```

- [ ] **Step 2: Write `web/i18n_routes.py` and merge into `api`**

```python
from fastapi import HTTPException
import i18n
from web.api import api

@api.get("/i18n/{lang}")
async def i18n_catalog(lang: str):
    if lang not in i18n.LANGS:
        raise HTTPException(404)
    return i18n.catalog_dict(lang)
```

- [ ] **Step 3: Wire routers into `main.py`** (uncomment before the static mount)

```python
from web.api import api
import web.i18n_routes   # noqa: F401  (registers /api/i18n on the same router)
app.include_router(api)
```

- [ ] **Step 4: Manual verification**

1. `curl -H "X-Init-Data: <valid>" localhost:8000/api/auth` → `{id, language, is_admin}`.
2. Bad/missing header → `401`.
3. `curl localhost:8000/api/i18n/uz` → JSON catalog with `attendance.confirm`.

- [ ] **Step 5: Commit**

```bash
git add web/api.py web/i18n_routes.py main.py
git commit -m "feat: WebApp REST API (auth, classrooms, sessions, admin, i18n)"
```

---

## Task 13: WebApp frontend (student / teacher / superadmin)

**Files:**
- Create: `static/index.html`, `static/app.js`, `static/style.css` (replace placeholder)

**Interfaces:**
- Consumes: Telegram WebApp SDK (`window.Telegram.WebApp.initData`), `/api/*`.
- Produces: a single-page WebApp that on load calls `/api/auth`, loads the i18n catalog for the user's language, and renders role-based views. Charts are inline CSS/SVG bars — no chart library.

- [ ] **Step 1: Write `static/index.html`**

```html
<!doctype html>
<html><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Davomat</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<link rel="stylesheet" href="/style.css">
</head><body>
<div id="app">Yuklanmoqda…</div>
<script src="/app.js"></script>
</body></html>
```

- [ ] **Step 2: Write `static/app.js`** (auth, i18n fetch, render views, actions)

```javascript
const TG = window.Telegram.WebApp; TG.expand();
const H = { "Content-Type": "application/json", "X-Init-Data": TG.initData };
let T = {}, me = null;
const $ = (h) => { const d = document.createElement("div"); d.innerHTML = h; return d; };
const app = document.getElementById("app");
const api = (p, opt = {}) => fetch("/api" + p, { headers: H, ...opt }).then(r => r.json());

async function boot() {
  me = await api("/auth");
  T = await fetch("/api/i18n/" + me.language).then(r => r.json());
  render();
}

async function render() {
  const data = await api("/my/classrooms");
  app.innerHTML = `<h2>${T["menu.my_classrooms"] || "Classrooms"}</h2>`;
  const mk = (c, owner) => {
    const el = $(`<div class="card"><b>${owner ? "👑" : "🎓"} ${c.title}</b>
      <span class="muted">${c.member_count} 👥</span></div>`).firstChild;
    el.onclick = () => openClass(c.id, owner);
    app.appendChild(el);
  };
  data.owned.forEach(c => mk(c, true));
  data.joined.forEach(c => mk(c, false));
  const add = $(`<button class="primary">➕</button>`).firstChild;
  add.onclick = async () => {
    const title = prompt(T["menu.create_classroom"] || "Title");
    if (title) { await api("/classrooms", { method: "POST", body: JSON.stringify({ title }) }); render(); }
  };
  app.appendChild(add);
  if (me.is_admin) {
    const d = $(`<button>📊 Dashboard</button>`).firstChild;
    d.onclick = dashboard; app.appendChild(d);
  }
}

async function openClass(cid, owner) {
  const d = await api("/classrooms/" + cid);
  app.innerHTML = `<h2>📘 ${d.classroom.title}</h2>`;
  if (owner) {
    const start = $(`<button class="primary">${T["attendance.start"]}</button>`).firstChild;
    start.onclick = async () => { await api(`/classrooms/${cid}/session/start`, { method: "POST" }); openClass(cid, owner); };
    app.appendChild(start);
    if (d.open_session) {
      const st = await api(`/sessions/${d.open_session.id}/stats`);
      app.appendChild(bar(st.present, st.total));
      const end = $(`<button>⏹</button>`).firstChild;
      end.onclick = async () => { await api(`/classrooms/${cid}/session/end`, { method: "POST" }); openClass(cid, owner); };
      app.appendChild(end);
    }
  } else if (d.open_session) {
    const c = $(`<button class="primary big">${T["attendance.confirm"]}</button>`).firstChild;
    c.onclick = async () => { await api(`/sessions/${d.open_session.id}/confirm`, { method: "POST" }); c.textContent = T["attendance.confirmed"]; c.disabled = true; };
    app.appendChild(c);
  } else {
    app.appendChild($(`<p class="muted">—</p>`).firstChild);
  }
  const back = $(`<button>←</button>`).firstChild; back.onclick = render; app.appendChild(back);
}

function bar(present, total) {
  const pct = total ? Math.round(present / total * 100) : 0;
  return $(`<div class="stat"><div>📊 ${present}/${total}</div>
    <div class="track"><div class="fill" style="width:${pct}%"></div></div></div>`).firstChild;
}

async function dashboard() {
  const o = await api("/admin/overview");
  app.innerHTML = `<h2>📊 Dashboard</h2>
    <div class="card">👤 ${o.users}</div><div class="card">📘 ${o.classrooms}</div><div class="card">▶️ ${o.sessions}</div>`;
  const back = $(`<button>←</button>`).firstChild; back.onclick = render; app.appendChild(back);
}

boot();
```

- [ ] **Step 3: Write `static/style.css`** (Telegram theme vars, responsive, dark/light)

```css
:root { color-scheme: light dark; }
body { font-family: system-ui, sans-serif; margin: 0; padding: 16px;
  background: var(--tg-theme-bg-color, #fff); color: var(--tg-theme-text-color, #111); }
h2 { font-size: 18px; }
.card { padding: 12px; margin: 8px 0; border-radius: 12px;
  background: var(--tg-theme-secondary-bg-color, #f1f1f1); display: flex; justify-content: space-between; }
.muted { opacity: .6; }
button { display: block; width: 100%; padding: 12px; margin: 8px 0; border: 0; border-radius: 12px;
  font-size: 16px; background: var(--tg-theme-secondary-bg-color, #eee); color: inherit; }
button.primary { background: var(--tg-theme-button-color, #2ea6ff); color: var(--tg-theme-button-text-color, #fff); }
button.big { padding: 24px; font-size: 20px; }
.stat { margin: 12px 0; }
.track { height: 14px; border-radius: 7px; background: #8883; overflow: hidden; }
.fill { height: 100%; background: var(--tg-theme-button-color, #2ea6ff); }
```

- [ ] **Step 4: Manual verification**

1. Set `WEBAPP_URL` to the public https serving `static/`; add a menu WebApp button (already in `main_menu`).
2. Open WebApp from the bot → classroom list renders in the user's language.
3. Owner: start lesson → progress bar; member (2nd account): big **Tasdiqlash** button → confirms, disables.
4. Superadmin: **Dashboard** shows counts.

- [ ] **Step 5: Commit**

```bash
git add static/index.html static/app.js static/style.css
git commit -m "feat: WebApp frontend — student/teacher/superadmin, CSS charts"
```

---

## Task 14: Docs, Dockerfile, .env.example polish, end-to-end check

**Files:**
- Create: `README.md`, `Dockerfile`
- Verify: full flow in both modes

- [ ] **Step 1: Write `README.md`** (setup, run polling/webhook, i18n workflow, deploy)

Include: Postgres provisioning (`createdb davomat`), `pip install -r requirements.txt`,
copy `.env.example`→`.env`, fill `BOT_TOKEN`/`DATABASE_URL`/`SUPERADMIN_IDS`, `pybabel compile`
step (or note `main.py` compiles on startup via `i18n.compile_all()`), `python main.py`.
Document `MODE=polling` vs `MODE=webhook` (+`WEBHOOK_URL`, `WEBHOOK_SECRET`, `--workers`, `REDIS_URL`).
i18n edit workflow:

```bash
pybabel extract -o locales/davomat.pot .
pybabel update -i locales/davomat.pot -d locales -D davomat
# edit locales/<lang>/LC_MESSAGES/davomat.po
pybabel compile -d locales -D davomat
```

- [ ] **Step 2: Write `Dockerfile`** (minimal; optional path)

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN pybabel compile -d locales -D davomat || true
CMD ["python", "main.py"]
```

- [ ] **Step 3: Full end-to-end check (polling)**

1. Fresh DB, `MODE=polling`, `python main.py`.
2. Owner account: `/start` → create classroom → share link.
3. Student account: open link → joins.
4. Owner: Dars boshlandi → student gets confirm → taps.
5. Owner: Statistika → present 1 / absent 0. End lesson.
6. Superadmin: admin panel → add guide → counts.
7. WebApp: repeat confirm + dashboard.

- [ ] **Step 4: Run the whole test suite**

Run: `pytest -v`
Expected: all non-DB tests PASS; DB test PASS if `DATABASE_URL` set else SKIPPED.

- [ ] **Step 5: Commit**

```bash
git add README.md Dockerfile
git commit -m "docs: README, Dockerfile, i18n workflow"
```

---

## Self-Review notes (spec coverage)

- Roles (superadmin/owner/student) → Tasks 6/7/8/10, `is_admin` guard, ownership checks. ✓
- Attendance flow (start→broadcast→confirm→stats→end) → Task 8. ✓
- Deeplink join → Task 6 (`start_deeplink`) + Task 7 (share link). ✓
- Messaging → Task 9. ✓
- Guide + admin CRUD → Tasks 9 (view) + 10 (CRUD). ✓
- PostgreSQL + denormalized counters + indexes → Tasks 1/4/5. ✓
- i18n en/ru/uz via .po, bot + webapp one source → Tasks 2/6/12/13. ✓
- polling + FastAPI webhook → Task 11. ✓
- Full WebApp (student/teacher/superadmin dashboard) → Tasks 12/13. ✓
- 1M scale: pool, counters, throttled broadcast, webhook+workers/Redis → Tasks 1/5/8/11. ✓
- initData security → Task 3, enforced in Task 12. ✓
- Docs/run/README → Task 14. ✓
