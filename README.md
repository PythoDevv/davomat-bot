# Davomat Bot

Telegram davomat boti. Ustoz darsni boshlaydi → a'zolarga *"Dars boshlandi. Darsda
ekaningizni tasdiqlang!"* tugma bilan xabar boradi → tasdiqlaganlar darsda hisoblanadi →
ustoz statistikani ko'radi (kim bor / kim yo'q).

Botning o'zida **tugmalar bilan** ham, **Telegram WebApp** orqali ham to'liq ishlaydi.
Superadmin uchun dashboard va qo'llanma boshqaruvi bor. Til: **uz / ru / en** (`.po`).

## Rollar

- **Superadmin** — `SUPERADMIN_IDS` dagi Telegram ID'lar. Dashboard, qo'llanma qo'shish.
- **Ustoz (ega)** — kim "Darsxona ochish" bossa. Dars boshlaydi, statistika, xabar yuboradi.
- **O'quvchi** — deeplink orqali kirgan. "Tasdiqlash" bosadi.

## Talablar

- Python 3.11+
- PostgreSQL
- (ixtiyoriy) Redis — webhook + ko'p worker bo'lganda FSM/throttle uchun

## O'rnatish

```bash
# 1. PostgreSQL baza
createdb davomat        # yoki: psql -c "CREATE DATABASE davomat;"

# 2. Kutubxonalar
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# 3. Sozlamalar
cp .env.example .env
# .env ni to'ldiring: BOT_TOKEN, DATABASE_URL, SUPERADMIN_IDS

# 4. Tarjimalarni kompilyatsiya (main.py o'zi ham startup'da qiladi)
pybabel compile -d locales -D davomat

# 5. Ishga tushirish
python run_polling.py     # eng oddiy: faqat bot, polling, web/webapp kerakmas
#   yoki
python main.py            # to'liq: bot + WebApp/webhook server
```

Baza jadvallari birinchi ishga tushishda avtomatik yaratiladi.
Docker **shart emas** — Dockerfile shunchaki qulaylik uchun.

## Ishlash rejimlari

### `run_polling.py` — eng oddiy (tavsiya, server uchun)

Faqat bot, polling. FastAPI/uvicorn/WebApp umuman ishga tushmaydi. Kerak: `BOT_TOKEN`,
`DATABASE_URL`. Bot ichidagi tugmalar to'liq ishlaydi.

```bash
python run_polling.py
```

### `main.py` — to'liq (WebApp / webhook kerak bo'lsa)

`.env` → `MODE`:

**polling** (public URL kerakmas): `MODE=polling` — bot polling'da, WebApp `http://HOST:PORT` da.

**webhook** (production, `main.py`):

```
MODE=webhook
WEBHOOK_URL=https://sizning-domen.uz
WEBHOOK_SECRET=uzun-tasodifiy-satr
```
Bot `WEBHOOK_URL/webhook/WEBHOOK_SECRET` ga update qabul qiladi.

Katta yuk (≈1M) uchun ko'p worker + Redis:

```
REDIS_URL=redis://localhost:6379/0
```
```bash
uvicorn main:app --host 0.0.0.0 --port 8000 --workers 4
```
> Polling rejimida faqat 1 worker ishlating (polling bitta jarayon bo'lishi kerak).
> Ko'p worker faqat webhook + Redis bilan.

## WebApp

`.env` da `WEBAPP_URL` (public https) qo'ying — u bot menyusidagi "WebApp'ni ochish"
tugmasiga va Telegram WebApp'ga ishlatiladi. WebApp `static/` dan xizmat qilinadi.

## Tarjima (i18n) — `.po` orqali

```bash
# yangi matnlarni ajratib olish
pybabel extract -o locales/davomat.pot .

# har til uchun yangilash
pybabel update -i locales/davomat.pot -d locales -D davomat

# locales/<til>/LC_MESSAGES/davomat.po ni tahrirlang, keyin:
pybabel compile -d locales -D davomat
```

Til qo'shish: `i18n.py` dagi `LANGS` ga qo'shing va `locales/<til>/LC_MESSAGES/davomat.po`
yarating.

## Testlar

```bash
pytest -v                                  # sof mantiq testlari
DATABASE_URL=postgresql://... pytest -v    # baza testi ham (aks holda SKIP)
```

## Docker (ixtiyoriy)

```bash
docker build -t davomat-bot .
docker run --env-file .env -p 8000:8000 davomat-bot
```

## Struktura

```
main.py         FastAPI + bot (polling/webhook)
config.py       .env
database.py     asyncpg pool + schema
models.py       barcha SQL
i18n.py         gettext (.po/.mo) + webapp katalog
broadcast.py    throttled xabar yuborish
bot/            handlers, keyboards, states
web/            FastAPI API + initData auth
static/         WebApp (HTML/JS/CSS)
locales/        tarjimalar (uz/ru/en)
```
