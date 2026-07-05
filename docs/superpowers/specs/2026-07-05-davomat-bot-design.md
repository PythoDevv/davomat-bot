# Davomat Bot — Design Spec

**Date:** 2026-07-05
**Status:** Approved (design), ready for implementation plan

## Purpose

Telegram attendance bot. A teacher opens a classroom, starts a lesson, and members
confirm "I'm in class". The teacher sees who is present / absent. Everything works
with in-bot buttons AND a full Telegram WebApp. A superadmin manages a global
dashboard and the in-bot guide ("qo'llanma").

## Roles

Roles are contextual except superadmin (global).

| Role | Who | Capabilities |
|---|---|---|
| **Superadmin** | Telegram IDs listed in `SUPERADMIN_IDS` env | Global dashboard, manage guide items, see all data |
| **Teacher / owner** | Any user who presses "Darsxona ochish" | Start lesson, view attendance stats, message members, manage members |
| **Student** | Any user who joins a classroom via deeplink | Confirm attendance |

One person can own classrooms and be a student in others simultaneously. Ownership
is derived from `classrooms.owner_id`; membership from the `memberships` table;
superadmin from env — no DB role flag needed.

## Core attendance flow

```
Teacher opens classroom → taps [Dars boshlandi]
  → creates a session row
  → bot messages every member: "Dars boshlandi. Darsda ekaningizni tasdiqlang!"  [✅ Tasdiqlash]
  → member taps ✅ (or confirms in WebApp) → attendance row created
  → teacher taps [Statistika] → "Darsda: 12 | Yo'q: 3" + present/absent lists
```

- No timer, no schedule. The teacher controls start.
- A session stays open until the teacher starts a new lesson or explicitly ends it
  (`[Dars tugadi]`). Confirmations are accepted while the session is open.
- Absent = a member with no attendance row for that session.

## Data model (PostgreSQL via asyncpg)

Designed for ~1M users. `BIGINT` for Telegram ids, denormalized counters to avoid
`COUNT(*)` over huge tables on hot paths, and explicit indexes on every hot query.

```
users
  tg_id        BIGINT PRIMARY KEY        -- Telegram user id
  full_name    TEXT
  username     TEXT
  language     TEXT NOT NULL DEFAULT 'uz'  -- 'en' | 'ru' | 'uz'
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()

classrooms
  id           BIGSERIAL PRIMARY KEY
  code         TEXT UNIQUE NOT NULL      -- deeplink token, 8-char base62
  owner_id     BIGINT NOT NULL           -- users.tg_id
  title        TEXT NOT NULL
  member_count INTEGER NOT NULL DEFAULT 0  -- denormalized, kept on join/leave
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()

memberships
  classroom_id BIGINT NOT NULL
  user_id      BIGINT NOT NULL
  joined_at    TIMESTAMPTZ NOT NULL DEFAULT now()
  PRIMARY KEY (classroom_id, user_id)    -- composite PK = dedupe + covering index

sessions
  id            BIGSERIAL PRIMARY KEY
  classroom_id  BIGINT NOT NULL
  started_by    BIGINT NOT NULL
  present_count INTEGER NOT NULL DEFAULT 0  -- denormalized confirm counter
  started_at    TIMESTAMPTZ NOT NULL DEFAULT now()
  ended_at      TIMESTAMPTZ                 -- NULL while open

attendance
  session_id   BIGINT NOT NULL
  user_id      BIGINT NOT NULL
  confirmed_at TIMESTAMPTZ NOT NULL DEFAULT now()
  PRIMARY KEY (session_id, user_id)      -- one confirm per member per session

messages
  id           BIGSERIAL PRIMARY KEY     -- broadcast log
  classroom_id BIGINT NOT NULL
  sender_id    BIGINT NOT NULL
  text         TEXT NOT NULL
  sent_at      TIMESTAMPTZ NOT NULL DEFAULT now()

guide_items
  id            BIGSERIAL PRIMARY KEY
  title         TEXT NOT NULL
  content       TEXT NOT NULL
  media_file_id TEXT                     -- optional Telegram file_id
  position      INTEGER NOT NULL DEFAULT 0
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
```

### Indexes & hot-path notes

```
CREATE INDEX ON classrooms (owner_id);                       -- "Darsxonalarim" (owned)
CREATE INDEX ON memberships (user_id);                       -- "Darsxonalarim" (joined)
CREATE INDEX ON sessions (classroom_id) WHERE ended_at IS NULL;  -- find the open session fast
CREATE INDEX ON messages (classroom_id, sent_at DESC);       -- message history
-- memberships PK (classroom_id,user_id) already covers "members of classroom" scans.
-- attendance PK (session_id,user_id) already covers confirm upsert + present scan.
```

- **Confirm** = `INSERT ... ON CONFLICT DO NOTHING`; if a row was inserted,
  `sessions.present_count += 1` in the same transaction. Idempotent under double taps.
- **Stats** = `present = sessions.present_count`, `absent = classrooms.member_count - present`.
  No `COUNT(*)` over `attendance`/`memberships` on the hot path.
- Absent **list** (only when a teacher expands it) = `memberships LEFT JOIN attendance`
  for that session — paginated, off the hot path.

## Architecture & run modes

Single FastAPI process. `python main.py` runs uvicorn.

- `.env` sets `MODE=polling` or `MODE=webhook`.
- **polling**: on FastAPI startup, launch aiogram `dp.start_polling` as an asyncio
  background task; on shutdown, cancel it.
- **webhook**: on startup, call `bot.set_webhook(WEBHOOK_URL + /webhook/{token})`;
  FastAPI route `POST /webhook/{token}` feeds the update into the dispatcher.
- WebApp static files and REST API are served by the same FastAPI app in both modes.

Stack (mirrors local `fast_api_bot`): `aiogram==3.19`, `fastapi`, `uvicorn`,
`asyncpg`, `pydantic`, `python-dotenv`, `Babel` (i18n .po/.mo), optional `redis`
(shared FSM + broadcast throttle when scaling out).

### Config (`.env`)

```
BOT_TOKEN=
MODE=polling                 # or webhook
DATABASE_URL=postgresql://user:pass@localhost:5432/davomat
DB_POOL_MIN=5
DB_POOL_MAX=20               # per process; raise with worker count
REDIS_URL=                   # optional; enables shared FSM + throttle for multi-worker
DEFAULT_LANG=uz              # en | ru | uz
WEBHOOK_URL=                 # public https base, webhook mode only
WEBHOOK_SECRET=              # path token for /webhook/{token}
SUPERADMIN_IDS=111,222       # comma-separated Telegram ids
WEBAPP_URL=                  # public https base for WebApp buttons
HOST=0.0.0.0
PORT=8000
```

## Bot UX (fully usable without WebApp)

- `/start` → main menu: **Darsxonalarim** · **Darsxona ochish** · **Qo'llanma**
  · **WebApp'ni ochish** · (superadmin) **Admin panel**
- `/start join_<code>` deeplink → join classroom, create user profile, confirm.
- Classroom (teacher) menu: **Dars boshlandi** · **Statistika** · **Xabar yuborish**
  · **A'zolar** · **Havolani ulashish** · **Dars tugadi**
- Student sees the confirm button in the lesson-start message and in the classroom view.
- Superadmin **Admin panel**: guide items CRUD, global counts, open WebApp dashboard.

Keyboards: inline for navigation/actions; the confirm button is inline on the
broadcast message. States (aiogram FSM) only where text input is needed (classroom
title, broadcast text, guide item fields).

## WebApp (full)

Served at WebApp base; opened via Telegram WebApp button. Authenticated by validating
Telegram `initData` (HMAC-SHA256 with bot token) on every API call; the server derives
the user id from validated initData — never trusts a client-supplied id.

Views (role-derived from the same identity):

- **Student**: list of joined classrooms; if a session is open, a big **Tasdiqlash**
  button; shows confirmed state.
- **Teacher**: per-classroom panel — start/end lesson, live present/absent lists,
  member list, send message.
- **Superadmin dashboard**: totals (users, classrooms, sessions), attendance rate,
  simple bar charts, drill-down lists.

Frontend: one `index.html` + vanilla JS, no framework. Charts are plain CSS/SVG bars
(no chart library). Telegram WebApp SDK (`telegram-web-app.js`) loaded from Telegram.

### REST API (all under `/api`, initData-authenticated)

```
POST /api/auth            -> validate initData, return {role flags, profile}
GET  /api/my/classrooms   -> classrooms I own and I joined
POST /api/classrooms      -> create classroom (title) -> code
GET  /api/classrooms/{id} -> detail (members, open session)
POST /api/classrooms/{id}/session/start
POST /api/classrooms/{id}/session/end
POST /api/sessions/{id}/confirm       -> student confirms attendance
GET  /api/sessions/{id}/stats         -> present/absent lists + counts
POST /api/classrooms/{id}/message     -> broadcast text
GET  /api/admin/overview  -> superadmin dashboard data (guarded)
GET/POST/PUT/DELETE /api/admin/guide  -> guide CRUD (guarded)
GET  /api/guide           -> public guide items (for /start button too)
GET  /api/i18n/{lang}     -> compiled catalog as JSON (en|ru|uz)
POST /api/user/language   -> persist language choice on users.language
```

## Guide ("qo'llanma")

Superadmin adds/edits/deletes guide items (title + text + optional image) via bot
admin panel or WebApp. `/start` → **Qo'llanma** lists items as buttons; tapping shows
content. Same data via `GET /api/guide`.

## Internationalization (en / ru / uz)

Single translation source: GNU **gettext `.po` files**, so the user can translate by
editing `.po` and recompiling. Default language `uz`.

- **Bot**: aiogram's `I18n` + `FSMI18nMiddleware`. Strings wrapped with `_()`. Language
  resolved per user from `users.language` (falls back to Telegram `language_code`, then
  `DEFAULT_LANG`). A **Til / Язык / Language** menu button lets a user switch; the choice
  is persisted on `users.language`.
- **WebApp**: same catalogs. `GET /api/i18n/{lang}` returns the compiled catalog as JSON
  (Babel reads the `.mo`), so the frontend uses the exact same keys — no second source.
- **Workflow**: `pybabel extract` → `davomat.pot`; `pybabel update` per locale;
  translator edits `locales/<lang>/LC_MESSAGES/davomat.po`; `pybabel compile` → `.mo`.
  README documents these four commands.

```
locales/
  davomat.pot
  en/LC_MESSAGES/davomat.po
  ru/LC_MESSAGES/davomat.po
  uz/LC_MESSAGES/davomat.po   (+ compiled .mo alongside each)
```

## Scale & performance (target ~1M users)

- **PostgreSQL** with an `asyncpg` pool (`DB_POOL_MIN`..`DB_POOL_MAX`). asyncpg caches
  prepared statements; queries are parameterized. Indexes + denormalized counters
  (`member_count`, `present_count`) keep confirm/stats O(1), not O(members).
- **Webhook mode for production.** Update handling is stateless, so run multiple uvicorn
  workers behind the webhook endpoint. When workers > 1, set `REDIS_URL` → aiogram
  `RedisStorage` for shared FSM (default `MemoryStorage` is fine single-process/dev).
- **Broadcasts are the real bottleneck at scale.** Lesson-start notify and teacher
  messages go through a **throttled sender**: an async worker that respects Telegram
  limits (~30 msg/s global, ~1 msg/s per chat), chunks recipients, honors `429
  retry_after`, and drops users who blocked the bot. For very large classrooms the
  broadcast is enqueued (Redis list when available, in-memory queue otherwise) and drained
  by the worker — the teacher's tap returns immediately. `ponytail: in-memory queue is the
  floor; Redis queue is the named upgrade path when one process can't keep up.`
- **Hot reads** (`my/classrooms`, open session, stats) hit indexed lookups only.
- Confirm path: single upsert + counter bump in one transaction; safe under stampede when
  a whole classroom taps at once.

## Repo layout

```
davomad_bot/
  main.py               # FastAPI app, startup wiring for polling/webhook
  config.py             # load .env
  database.py           # asyncpg pool, schema init, migrations
  models.py             # query helpers (users, classrooms, sessions, ...)
  i18n.py               # Babel catalogs, _() setup, catalog->JSON for webapp
  broadcast.py          # throttled sender / queue worker
  bot/
    __init__.py
    dispatcher.py       # Bot, Dispatcher, I18n middleware, register routers
    handlers/
      start.py          # /start, deeplink, main menu, language switch
      classroom.py      # create, members, deeplink share
      attendance.py     # start lesson, confirm, stats, end
      messaging.py      # broadcast
      guide.py          # guide viewing
      admin.py          # superadmin: guide CRUD, counts
    keyboards.py
    states.py
  web/
    api.py              # FastAPI routers under /api
    auth.py             # initData validation
    i18n.py             # GET /api/i18n/{lang}
  static/
    index.html
    app.js
    style.css
  locales/              # gettext .po/.mo (en, ru, uz) + davomat.pot
  .env.example
  requirements.txt
  README.md             # setup, run (polling & webhook), i18n workflow
  Dockerfile            # optional, minimal
```

## Deployment

Primary: provision PostgreSQL → `pip install -r requirements.txt` → fill `.env`
(`DATABASE_URL`, `BOT_TOKEN`) → `pybabel compile` → `python main.py`. Schema is created
on first startup. README documents polling (no public URL) and webhook (https +
`WEBHOOK_URL`, `--workers N`, optional `REDIS_URL`), an optional systemd unit, and the
optional Dockerfile.

## Implementation phases

1. Skeleton: config, asyncpg pool + schema/migrations, i18n scaffold (en/ru/uz),
   main.py (polling+webhook wiring), `/start`, profile creation, language switch.
2. Classrooms: create, deeplink join, membership (+ `member_count`), "Darsxonalarim".
3. Attendance: start lesson → throttled broadcast confirm → confirm upsert → stats → end.
4. Messaging: teacher broadcast to members via throttled sender (logged).
5. Guide + superadmin admin panel in bot (guide CRUD, global counts).
6. WebApp: initData auth, REST API, `/api/i18n`, static frontend (student/teacher/superadmin).
7. Docs & polish: README (+ i18n workflow), .env.example, optional Dockerfile, e2e check.

## Out of scope (YAGNI)

- No timers/schedules for lessons.
- No payment; no per-classroom sub-admins beyond the single owner.
- No chart library; CSS/SVG bars only.
- No ORM; direct asyncpg with hand-written SQL and explicit indexes.
```
