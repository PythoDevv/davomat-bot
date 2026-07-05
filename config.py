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
    superadmin_ids: frozenset = field(
        default_factory=lambda: frozenset(_ids(os.getenv("SUPERADMIN_IDS", "")))
    )
    webapp_url: str = os.getenv("WEBAPP_URL", "")
    host: str = os.getenv("HOST", "0.0.0.0")
    port: int = int(os.getenv("PORT", "8000"))


settings = Settings()
