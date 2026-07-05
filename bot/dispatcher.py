from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from config import settings
import models

bot = Bot(token=settings.bot_token)

BOT_USERNAME = ""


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


async def load_username():
    global BOT_USERNAME
    BOT_USERNAME = (await bot.get_me()).username


def register():
    from bot.handlers import start, classroom, attendance, messaging, guide, admin
    for m in (start, classroom, attendance, messaging, guide, admin):
        dp.include_router(m.router)


register()
